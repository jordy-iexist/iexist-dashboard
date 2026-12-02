"""Rij van `customer_keyword_gaps` + klant + concurrentenscan omzetten naar `ContentGapOverview`.

Pure functies (op `ahrefs.is_configured()` en de instellingen na). Verdraagzaam voor een lege
of ongeldige `data`: die geldt als afwezig. Ook de gedeelde regels voor router en worker staan
hier: welke concurrenten de content gap gebruikt (`scan_top5`), wanneer starten geblokkeerd is
(`blocked_of`) en de effectieve lijst na de keuzes van de specialist (`effective_gap`: het
AI-filter met de teruggezette zoekwoorden uit `overrides`). Die lijst gebruiken ook de router
(selectie controleren) en Zoekwoordkansen (`opportunity_keywords`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.db.models import CustomerCompetitorOverview, CustomerKeywordGap, CustomerWebsite
from app.features.competitor_analysis.mappers import _choice, _model
from app.features.customers.rankings import keyword_key
from app.features.keywords.gap_schemas import (
    MIN_COMPETITORS,
    OTHER_TOPIC_ID,
    OTHER_TOPIC_NAME,
    ContentGapOverview,
    GapBlockedReason,
    GapExcludedKeyword,
    GapExclusion,
    GapKeywordRow,
    GapRest,
    GapRestored,
    GapSnapshot,
    GapStatus,
    GapTopicStat,
)
from app.features.keywords.services.gap_compute import sort_keywords
from app.features.keywords.mappers import BLOCKED_MESSAGES as SCAN_BLOCKED_MESSAGES
from app.features.keywords.mappers import customer_domain, snapshot_of as scan_snapshot_of
from app.features.keywords.schemas import COUNTRY, TOP_COMPETITORS
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.services import ahrefs

BLOCKED_MESSAGES: dict[str, str] = {
    "ahrefs_not_configured": SCAN_BLOCKED_MESSAGES["ahrefs_not_configured"],
    "no_scan": "Er is nog geen voltooide concurrentenscan voor deze klant. Haal eerst de concurrenten op "
               "bij Zoekwoorden › Concurrenten.",
    "too_few_competitors": f"De concurrentenscan heeft minder dan {MIN_COMPETITORS} concurrenten in de top 5. "
                           "Voeg concurrenten toe bij Zoekwoorden › Concurrenten en ververs de scan.",
}


EXCLUDE_LABELS: dict[str, str] = {
    "vacatures": "Vacatures",
    "zelf_doen": "Zelf doen",
    "gratis": "Gratis tools",
    "merknaam_concurrent": "Merknamen van concurrenten",
    "ander_land_taal": "Andere landen en talen",
    "geen_dienst": "Past niet bij de diensten",
}


def gap_snapshot_of(row: CustomerKeywordGap | None) -> GapSnapshot | None:
    return _model(GapSnapshot, row.data) if row is not None else None


def overrides_of(row: CustomerKeywordGap | None) -> set[str]:
    """De teruggezette sleutels (`{"<keyword_key>": true}`); ongeldig of leeg = geen."""
    raw = row.overrides if row is not None else None
    if not isinstance(raw, dict):
        return set()
    return {keyword_key(k) for k, v in raw.items() if v is True and keyword_key(k)}


def selection_of(row: CustomerKeywordGap | None) -> list[str]:
    """De opgeslagen selectie (keyword-keys, ontdubbeld); ongeldig of leeg = geen."""
    raw = row.selection if row is not None else None
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(keyword_key(k) for k in raw if isinstance(k, str) and keyword_key(k)))


@dataclass
class GapView:
    """De content gap na de keuzes van de specialist.

    `keywords`: de uitgewerkte relevante plus de weer meegetelde (zonder uitwerking: zonder
    cijfers), volume aflopend. `pending`: relevant maar niet uitgewerkt. `excluded`: huidig
    uitgesloten. `restored`: door Claude uitgesloten en weer meegeteld (allemaal ook in
    `keywords`). Volgorde van `pending`, `excluded` en `restored`: die van de kandidaten.
    """

    keywords: list[GapKeywordRow] = field(default_factory=list)
    pending: list[GapRest] = field(default_factory=list)
    excluded: list[GapRest] = field(default_factory=list)
    restored: list[GapRest] = field(default_factory=list)

    @property
    def keys(self) -> set[str]:
        return {k.key for k in self.keywords}


def effective_gap(snapshot: GapSnapshot, overrides: set[str]) -> GapView:
    """Pas de teruggezette zoekwoorden toe op het resultaat (één plek voor overzicht, router en
    Zoekwoordkansen). Een uitgewerkt zoekwoord dat Claude uitsloot (het was bij de run al
    teruggezet) en nu niet meer is teruggezet, valt weer uit `keywords`. Resultaten van vóór het
    AI-filter krijgen hun sleutel uit `keyword_key`."""
    worked: dict[str, GapKeywordRow] = {}
    for keyword in snapshot.keywords:
        row = GapKeywordRow(**keyword.model_dump())
        row.key = row.key or keyword_key(row.keyword)
        worked.setdefault(row.key, row)
    view = GapView()
    for rest in snapshot.others:
        rest = rest.model_copy(update={"key": rest.key or keyword_key(rest.keyword)})
        if rest.reason is None:
            if rest.key not in worked:
                view.pending.append(rest)
            continue
        if rest.key not in overrides:
            view.excluded.append(rest)
            worked.pop(rest.key, None)
            continue
        view.restored.append(rest)
        row = worked.get(rest.key)
        if row is None:
            worked[rest.key] = GapKeywordRow(
                keyword=rest.keyword, key=rest.key, competitors_count=rest.competitors_count,
                positions={domain: None for domain in snapshot.competitors}, restored=True,
            )
        else:
            row.restored = True
    view.keywords = sort_keywords(list(worked.values()))
    return view


def opportunity_keywords(row: CustomerKeywordGap | None, snapshot: GapSnapshot) -> list[GapKeywordRow]:
    """De gap-zoekwoorden voor Zoekwoordkansen: de opgeslagen selectie als die (nog) iets
    oplevert, anders alle relevante (ook de weer meegetelde); uitgesloten nooit."""
    view = effective_gap(snapshot, overrides_of(row))
    selected = set(selection_of(row)) & view.keys
    if not selected:
        return view.keywords
    return [k for k in view.keywords if k.key in selected]


def topic_stats(snapshot: GapSnapshot, view: GapView) -> list[GapTopicStat]:
    """Per onderwerp het aantal relevante zoekwoorden en de som van de bekende volumes; zonder
    onderwerp onder "Overig" (alleen als er zulke zijn). Volume aflopend, Overig laatst; leeg
    zonder AI-filter."""
    if not snapshot.ai_applied:
        return []
    stats = {t.id: GapTopicStat(id=t.id, name=t.name, service=t.service) for t in snapshot.topics}
    other = GapTopicStat(id=OTHER_TOPIC_ID, name=OTHER_TOPIC_NAME, service=None)
    for topic_id, volume in [(k.topic_id, k.volume) for k in view.keywords] + \
                            [(r.topic_id, None) for r in view.pending]:
        stat = stats.get(topic_id) if topic_id is not None else None
        stat = stat or other
        stat.count += 1
        stat.volume += int(volume or 0)
    out = sorted((s for s in stats.values() if s.count > 0 and s.id != OTHER_TOPIC_ID),
                 key=lambda s: (-s.volume, -s.count))
    return out + ([other] if other.count > 0 else [])


def exclusions_of(view: GapView) -> list[GapExclusion]:
    """De huidig uitgesloten zoekwoorden per reden, meeste eerst."""
    groups: dict[str, GapExclusion] = {}
    for rest in view.excluded:
        group = groups.get(rest.reason)
        if group is None:
            group = groups[rest.reason] = GapExclusion(reason=rest.reason, label=EXCLUDE_LABELS[rest.reason],
                                                       example=rest.keyword)
        group.count += 1
        group.keywords.append(GapExcludedKeyword(keyword=rest.keyword, key=rest.key,
                                                 competitors_count=rest.competitors_count))
    return sorted(groups.values(), key=lambda g: -g.count)


def scan_top5(scan: CustomerCompetitorOverview | None, domain: str) -> list[str] | None:
    """De vijf (`in_top5`) uit een voltooide concurrentenscan voor dit klantdomein en land, in
    de volgorde van de scan. None = geen bruikbare scan.

    Een scan die opnieuw loopt telt mee zolang zijn vorige momentopname er nog staat: die
    wordt pas aan het eind van een run vervangen.
    """
    if scan is None or not domain or scan.completed_at is None:
        return None
    if scan.target != domain or (scan.country or COUNTRY) != COUNTRY:
        return None
    snapshot = scan_snapshot_of(scan)
    if snapshot is None:
        return None
    top5 = list(dict.fromkeys(c.domain for c in snapshot.competitors if c.in_top5 and c.domain))
    return top5[:TOP_COMPETITORS]


def blocked_of(
    customer: CustomerWebsite, scan: CustomerCompetitorOverview | None
) -> tuple[GapBlockedReason, str] | None:
    """Waarom starten niet kan, met de melding; None als het wel kan."""
    if not ahrefs.is_configured():
        return "ahrefs_not_configured", BLOCKED_MESSAGES["ahrefs_not_configured"]
    top5 = scan_top5(scan, customer_domain(customer))
    if top5 is None:
        return "no_scan", BLOCKED_MESSAGES["no_scan"]
    if len(top5) < MIN_COMPETITORS:
        return "too_few_competitors", BLOCKED_MESSAGES["too_few_competitors"]
    return None


def is_stale(
    row: CustomerKeywordGap | None,
    snapshot: GapSnapshot | None,
    scan: CustomerCompetitorOverview | None,
    domain: str,
) -> bool:
    """De concurrentenscan is na deze content gap vernieuwd (of het klantdomein is gewijzigd)."""
    if row is None or snapshot is None:
        return False
    if snapshot.customer_domain != domain:
        return True
    scan_completed = as_utc(scan.completed_at) if scan is not None else None
    source = as_utc(row.source_completed_at)
    return scan_completed is not None and (source is None or scan_completed > source)


def to_overview(
    row: CustomerKeywordGap | None,
    customer: CustomerWebsite,
    scan: CustomerCompetitorOverview | None,
) -> ContentGapOverview:
    """Het antwoord voor één klant; zonder resultaat een lege lijst en de huidige vijf."""
    domain = customer_domain(customer)
    blocked = blocked_of(customer, scan)
    snapshot = gap_snapshot_of(row)
    status: GapStatus = "idle" if row is None else (_choice(row.status, GapStatus) or "failed")
    base: dict[str, Any] = dict(
        status=status,
        error=row.error_message if row is not None else None,
        blocked=blocked[0] if blocked else None,
        has_result=snapshot is not None,
        customer_domain=domain,
        units=int(row.ahrefs_units or 0) if row is not None else 0,
        max_units=int(settings.ahrefs_content_gap_max_units),
        started_at=as_utc(row.started_at) if row is not None else None,
        completed_at=as_utc(row.completed_at) if row is not None else None,
        stale=is_stale(row, snapshot, scan, domain),
    )
    if snapshot is None:
        return ContentGapOverview(**base, competitors=scan_top5(scan, domain) or [])
    view = effective_gap(snapshot, overrides_of(row))
    keys = view.keys
    return ContentGapOverview(
        **base,
        competitors=list(snapshot.competitors),
        found=snapshot.found,
        keywords=view.keywords,
        ai_applied=snapshot.ai_applied,
        relevant=max(0, snapshot.found - len(view.excluded)),
        excluded_count=len(view.excluded),
        topics=topic_stats(snapshot, view),
        exclusions=exclusions_of(view),
        restored=[GapRestored(keyword=r.keyword, key=r.key, competitors_count=r.competitors_count,
                              reason=r.reason, label=EXCLUDE_LABELS[r.reason]) for r in view.restored],
        note=snapshot.note,
        selection=[k for k in selection_of(row) if k in keys],
        warnings=list(snapshot.warnings),
    )
