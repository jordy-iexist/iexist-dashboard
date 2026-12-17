"""Bron 'site_changes' van de werkvoorraad: de paginakaart "Content verbeteren /pad", één groep
per klant per pagina (`group_key` = `url_key`).

Op de kaart staat al het fase 3-werk voor die pagina (`content_entries`), elk item met een
`ref.group`:
- `scan`: actiepunten `c3_*` met een URL uit de laatste voltooide fase 3-scan. Een actiepunt
  telt mee als het open is (status open, zonder beslissing), minstens één rij heeft die geen
  AI-spiegel is (`details.source == "ai"`; die staat al als voorstel op de kaart), en geen rij
  naar Monday is doorgezet (`external_item_id` of status 'doorgezet'). Itemsleutel:
  `issue_source_key` (zoals in Aanpassingen).
- `suggestion`: AI-tekstvoorstellen met status open of goedgekeurd (een goedgekeurde rij
  waarvan de bron weg is telt mee); doorgevoerd en afgewezen tellen niet.
- `section`: overgenomen secties uit fase 3 › pagina › Verbeteren (`SECTION_REWRITE_ITEM`),
  met dezelfde regels als een voorstel.

Ernst: de hoogste ernst van de actiepunten, anders middel. Moeite: klein als er alleen
voorstellen en secties zijn, anders middel (één stap zwaarder bij veel items).

Scope (`WorkItem.scope_keys`, gezet bij een voorstel): de sync telt dan alleen die sleutels om te
bepalen of de kaart nog open is (zie `sync.apply_groups`); de rest blijft als kans staan.

Afronden gebeurt in Aanpassingen: naar Klaar slepen wordt geweigerd zolang er op de pagina
(binnen de scope) nog iets open staat (anders gebeurt er niets; de sync rondt de kaart dan zelf
af), en terugzetten wordt altijd geweigerd. Verwijderen schrijft niets terug: de punten blijven
open in Aanpassingen en de sync onderdrukt ze op sleutel.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.db.models import LaunchContentSuggestion, LaunchScan, LaunchScanIssue, SiteChange, WorkItem
from app.features.launch_checklist.services.page_sections import SECTION_REWRITE_ITEM
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.site_changes.services.changes import APPROVED, KIND_ISSUE, KIND_SUGGESTION, OPEN, Entry
from app.features.site_changes.services.sources import (
    CONTENT_ISSUE_PREFIX,
    PageInfo,
    content_entries,
    is_ai_issue,
    path_of,
)
from app.features.work_queue.services.types import (
    EFFORT_MEDIUM,
    EFFORT_SMALL,
    KIND_CONTENT,
    SEVERITIES,
    SEVERITY_MEDIUM,
    SOURCE_SITE_CHANGES,
    Group,
    Item,
    WorkQueueConflict,
    effort_for_count,
    severity_rank,
)

OPEN_STATUSES = frozenset({OPEN, APPROVED})
REOPEN_MESSAGE = "Heropenen gebeurt in Aanpassingen: heropen daar een voorstel, dan komt de kaart vanzelf terug."

# `ref.group` per item.
GROUP_SCAN = "scan"
GROUP_SUGGESTION = "suggestion"
GROUP_SECTION = "section"
POINT_GROUPS: tuple[str, ...] = (GROUP_SCAN, GROUP_SUGGESTION, GROUP_SECTION)

ISSUE_OPEN = "open"
ISSUE_FORWARDED = "doorgezet"


def group_title(path: str) -> str:
    return f"Content verbeteren {path}"


def _type_key(entry: Entry) -> str:
    """item_key (voorstel) of issue_type (actiepunt), uit de bron of de rij."""
    if entry.source is not None:
        return entry.source.type_key or ""
    ref = entry.row.source_ref if entry.row is not None and isinstance(entry.row.source_ref, dict) else {}
    return str(ref.get("type") or "")


def point_group(entry: Entry) -> str:
    """`scan`, `suggestion` of `section`."""
    if entry.kind == KIND_ISSUE:
        return GROUP_SCAN
    return GROUP_SECTION if _type_key(entry) == SECTION_REWRITE_ITEM else GROUP_SUGGESTION


def _issue_counts(entry: Entry) -> bool:
    """Een actiepunt telt mee: open, minstens één rij die geen AI-spiegel is en open staat, en
    niets naar Monday doorgezet."""
    if entry.status != OPEN or entry.source is None:
        return False
    rows: list[LaunchScanIssue] = entry.source.issues
    if any(row.external_item_id or row.status == ISSUE_FORWARDED for row in rows):
        return False
    return any(not is_ai_issue(row) and row.status == ISSUE_OPEN for row in rows)


def is_open(entry: Entry) -> bool:
    """Of een punt op de paginakaart hoort (zie de moduledocstring)."""
    if entry.kind == KIND_SUGGESTION:
        return entry.status in OPEN_STATUSES
    if entry.kind == KIND_ISSUE:
        return _type_key(entry).startswith(CONTENT_ISSUE_PREFIX) and _issue_counts(entry)
    return False


def _severity(value: str | None) -> str | None:
    return value if value in SEVERITIES else None


def _item(entry: Entry, page: PageInfo) -> Item:
    group = point_group(entry)
    if group == GROUP_SCAN:
        title = entry.field("item_label") or entry.field("title") or "Verbeterpunt"
        severity = _severity(entry.field("severity"))
    else:
        title = entry.field("title") or entry.field("item_label") or "Voorstel"
        severity = None
    ref = {"page_url": page.url, "group": group}
    # c3-sleutel (`issue_type` of `item_key`): de contentpagina opent het punt met `?punt=`. Telt
    # niet mee in de vingerafdruk (alleen sleutels en ernst).
    type_key = _type_key(entry)
    if type_key:
        ref["type"] = type_key
    return Item(
        key=entry.key,
        title=str(title),
        url=page.url,
        severity=severity,
        ref=ref,
    )


def candidate_customers(db: Session, customer_ids: set[str] | None) -> set[str]:
    """Klanten die open punten kunnen hebben (vier lichte queries voor alle klanten).

    Ja als de laatste voltooide fase 3-scan een voorstel op een pagina met bronstatus 'open'
    heeft (ook een goedgekeurd voorstel staat in de bron op 'open') of een sectie met bronstatus
    'overgenomen' (een overgenomen sectie is open in Aanpassingen; ook goedgekeurd blijft ze
    'overgenomen'), of een open actiepunt `c3_*` met een URL, of als er een goedgekeurde
    beslissing over een voorstel is.
    """
    scans = db.query(LaunchScan.id, LaunchScan.customer_website_id, LaunchScan.created_at).filter(
        LaunchScan.phase == 3, LaunchScan.status == "completed")
    approved = db.query(SiteChange.customer_website_id).filter(
        SiteChange.source_kind == KIND_SUGGESTION, SiteChange.status == APPROVED)
    if customer_ids is not None:
        scans = scans.filter(LaunchScan.customer_website_id.in_(sorted(customer_ids)))
        approved = approved.filter(SiteChange.customer_website_id.in_(sorted(customer_ids)))

    latest: dict[str, tuple] = {}
    for scan_id, customer_id, created_at in scans.all():
        order = (as_utc(created_at), scan_id)
        if customer_id not in latest or order > latest[customer_id]:
            latest[customer_id] = order
    found: set[str] = {row[0] for row in approved.distinct().all()}
    scan_owner = {order[1]: customer_id for customer_id, order in latest.items()}
    if scan_owner:
        found |= {
            scan_owner[row[0]]
            for row in db.query(LaunchContentSuggestion.scan_id)
            .filter(
                LaunchContentSuggestion.scan_id.in_(sorted(scan_owner)),
                LaunchContentSuggestion.content_page_id.isnot(None),
                or_(
                    LaunchContentSuggestion.status == "open",
                    and_(LaunchContentSuggestion.item_key == SECTION_REWRITE_ITEM,
                         LaunchContentSuggestion.status == "overgenomen"),
                ),
            )
            .distinct()
            .all()
        }
        found |= {
            scan_owner[row[0]]
            for row in db.query(LaunchScanIssue.scan_id)
            .filter(
                LaunchScanIssue.scan_id.in_(sorted(scan_owner)),
                LaunchScanIssue.issue_type.like(f"{CONTENT_ISSUE_PREFIX}%"),
                LaunchScanIssue.url.isnot(None),
                LaunchScanIssue.url != "",
                LaunchScanIssue.status == ISSUE_OPEN,
            )
            .distinct()
            .all()
        }
    return found


def open_entries(db: Session, customer_id: str) -> tuple[dict[str, PageInfo], dict[str, list[Entry]]]:
    """De pagina's en per `url_key` de punten die op de paginakaart horen."""
    pages, entries = content_entries(db, customer_id)
    by_page: dict[str, list[Entry]] = defaultdict(list)
    for entry in entries:
        if is_open(entry):
            by_page[entry.url_key].append(entry)
    return pages, by_page


def _groups_for(db: Session, customer_id: str) -> list[Group]:
    pages, by_page = open_entries(db, customer_id)
    groups: list[Group] = []
    for ukey, members in sorted(by_page.items()):
        page = pages.get(ukey) or PageInfo(url=members[0].page_url, path=path_of(members[0].page_url))
        items = [_item(entry, page) for entry in members]
        order = {group: index for index, group in enumerate(POINT_GROUPS)}
        items.sort(key=lambda item: (order[item.ref["group"]], item.title, item.key))
        scan_severities = [item.severity for item in items if item.ref["group"] == GROUP_SCAN and item.severity]
        has_scan = any(item.ref["group"] == GROUP_SCAN for item in items)
        groups.append(Group(
            customer_id=customer_id,
            source=SOURCE_SITE_CHANGES,
            group_key=ukey,
            title=group_title(page.path or path_of(page.url)),
            kind=KIND_CONTENT,
            severity=max(scan_severities, key=severity_rank) if scan_severities else SEVERITY_MEDIUM,
            items=items,
            # Een klaarstaand tekstvoorstel doorvoeren is klein werk; een actiepunt uitzoeken niet.
            effort=effort_for_count(EFFORT_MEDIUM if has_scan else EFFORT_SMALL, len(items)),
        ))
    return groups


class SiteChangesAdapter:
    """Koppeling tussen het fase 3-werk per pagina in Aanpassingen en de werkvoorraad."""

    source = SOURCE_SITE_CHANGES

    def collect(self, db: Session, customer_ids: set[str] | None = None) -> list[Group]:
        """Open groepen; na een bulkcontrole per klant met punten een paar queries."""
        if customer_ids is not None and not customer_ids:
            return []
        groups: list[Group] = []
        for customer_id in sorted(candidate_customers(db, set(customer_ids) if customer_ids is not None else None)):
            groups.extend(_groups_for(db, customer_id))
        return groups

    def complete(self, db: Session, card: WorkItem, user_id: str | None, now: datetime) -> None:
        """Weigert zolang er op de pagina (binnen de scope van de kaart) iets open staat; anders niets."""
        _pages, by_page = open_entries(db, card.customer_website_id)
        scope = set(card.scope_keys or [])
        if scope:
            # Punten in een lopende aanvulling van een voorstel tellen mee.
            from app.features.proposals.services.state import pending_scope_keys

            scope |= pending_scope_keys(db, [card.id]).get(card.id, set())
        count = sum(1 for entry in by_page.get(card.group_key or "", []) if not scope or entry.key in scope)
        if count == 1:
            raise WorkQueueConflict(
                "Op deze pagina staat nog 1 punt open in Aanpassingen. Rond het daar af; "
                "de kaart gaat dan vanzelf naar Klaar."
            )
        if count:
            raise WorkQueueConflict(
                f"Op deze pagina staan nog {count} punten open in Aanpassingen. Rond ze daar af; "
                "de kaart gaat dan vanzelf naar Klaar."
            )

    def reopen(self, db: Session, card: WorkItem, user_id: str | None, now: datetime) -> None:
        raise WorkQueueConflict(REOPEN_MESSAGE)

    def dismiss(self, db: Session, card: WorkItem, user_id: str | None, now: datetime) -> None:
        """Niets terugschrijven: de punten blijven open in Aanpassingen; de sync onderdrukt de
        items van de verwijderde kaart op sleutel."""
        return None


site_changes_adapter = SiteChangesAdapter()
