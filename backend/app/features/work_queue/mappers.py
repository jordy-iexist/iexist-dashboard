from typing import Any

from sqlalchemy.orm import Session

from app.db.models import CustomerWebsite, LaunchContentPage, User, WorkItem
from app.features.launch_checklist.services.checklist_view import latest_completed_scan
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.golive_checklist import MONITOR_PHASE
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.proposals.services.state import (
    CHOICE_VRAAG,
    CHOICES,
    STATUS_ANSWERED,
    extension_pending_keys,
    latest_items_by_card,
    open_items_by_card,
)
from app.features.site_changes.services.sources import path_of
from app.features.work_queue.schemas import (
    AnalysisLink,
    BoardColumn,
    BoardCustomer,
    BoardResponse,
    BoardTotals,
    BoardUser,
    Card,
    CardDetail,
    CardItem,
    CardPoints,
    ScanLink,
    SearchConsoleLink,
    SiteChangesLink,
    UserOption,
    WorkCardProposal,
)
from app.features.work_queue.services.board import BoardData
from app.features.work_queue.services.sources_site_changes import POINT_GROUPS
from app.features.work_queue.services.sync import scope_of
from app.features.work_queue.services.types import (
    BOARD_STATUSES,
    EFFORT_MEDIUM,
    EFFORTS,
    KIND_TECHNIEK,
    KINDS,
    SEVERITIES,
    SEVERITY_MEDIUM,
    SOURCE_ANALYSIS,
    SOURCE_SCAN,
    SOURCE_SEARCH_CONSOLE,
    SOURCE_SITE_CHANGES,
    score,
    unit_for,
)

COLUMN_LABELS: dict[str, str] = {
    "kans": "Kans",
    "voorstel": "In voorstel",
    "todo": "Te doen",
    "doing": "Bezig",
    "review": "Review",
    "done": "Klaar deze week",
}

# Fases met een eigen sectie in de scan (de monitor is fase 6).
SCAN_PHASES = frozenset({1, 2, 3, 4, MONITOR_PHASE})


def display_name(email: str | None) -> str | None:
    """Weergavenaam: het deel van het e-mailadres vóór de @ (zelfde regel als
    `site_changes.mappers.user_names`)."""
    return (email or "").split("@", 1)[0] or None


def user_name_map(db: Session, ids: set[str | None]) -> dict[str, str]:
    wanted = {user_id for user_id in ids if user_id}
    if not wanted:
        return {}
    return {
        user_id: display_name(email) or email
        for user_id, email in db.query(User.id, User.email).filter(User.id.in_(sorted(wanted)))
    }


def to_card_proposal(proposal: Any, item: Any) -> WorkCardProposal:
    """Het open voorstel van een kaart; `choice` alleen bij status answered."""
    answered = proposal.status == STATUS_ANSWERED
    choice = item.choice if answered and item.choice in CHOICES else None
    return WorkCardProposal(
        id=proposal.id,
        status=proposal.status,
        choice=choice,
        open_question=answered and item.choice == CHOICE_VRAAG and item.resolved_at is None,
    )


def item_group(item: dict[str, Any]) -> str | None:
    """`ref.group` van een item op een paginakaart; anders None."""
    ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
    group = ref.get("group")
    return group if group in POINT_GROUPS else None


def card_pending_keys(card: WorkItem, items: list[Any] | None, open_item: tuple[Any, Any] | None) -> list[str]:
    """De punten op de kaart (in de volgorde van de momentopname) die in een lopende aanvulling
    van het open voorstel zitten en buiten de scope van de kaart vallen."""
    if card.source != SOURCE_SITE_CHANGES or items is None or open_item is None:
        return []
    pending = set(extension_pending_keys(*open_item))
    if not pending:
        return []
    scope = scope_of(card) or set()
    keys = [str(item.get("key") or "") for item in items if isinstance(item, dict)]
    return list(dict.fromkeys(key for key in keys if key in pending and key not in scope))


def to_card_points(card: WorkItem, items: list[Any] | None, pending: list[str] | None = None) -> CardPoints | None:
    """Aantallen per groep op een paginakaart (bron site_changes); None bij andere bronnen of
    zonder momentopname. `pending`: de punten in een lopende aanvulling (`card_pending_keys`)."""
    if card.source != SOURCE_SITE_CHANGES or items is None:
        return None
    rows = [item for item in items if isinstance(item, dict)]
    counts = {group: 0 for group in POINT_GROUPS}
    for item in rows:
        group = item_group(item)
        if group is not None:
            counts[group] += 1
    scope = scope_of(card)
    in_scope = sum(1 for item in rows if str(item.get("key") or "") in scope) if scope else None
    return CardPoints(**counts, in_scope=in_scope, pending=len(pending) if pending else None)


def to_card(
    card: WorkItem,
    customer_names: dict[str, str],
    user_names: dict[str, str],
    proposals: dict[str, tuple[Any, Any]] | None = None,
    page_items: dict[str, list[Any]] | None = None,
    last_proposals: dict[str, tuple[Any, Any]] | None = None,
) -> Card:
    """`proposals`: kaart-id → (voorstel, open onderdeel), uit `open_items_by_card`. Zonder, of
    als de kaart er niet in staat, is `proposal` null. `page_items`: kaart-id → items van de
    paginakaarten (voor `points`); zonder blijft `points` null. `last_proposals`: kaart-id →
    (voorstel, onderdeel) uit `latest_items_by_card`, voor `last_proposal` als de kaart niet in
    een open onderdeel zit."""
    open_item = (proposals or {}).get(card.id)
    page = (page_items or {}).get(card.id)
    last_item = (last_proposals or {}).get(card.id) if open_item is None else None
    count = int(card.item_count or 0)
    severity = card.severity if card.severity in SEVERITIES else SEVERITY_MEDIUM
    effort = card.effort if card.effort in EFFORTS else EFFORT_MEDIUM
    return Card(
        id=card.id,
        customer_id=card.customer_website_id,
        customer_name=customer_names.get(card.customer_website_id, ""),
        source=card.source,
        kind=card.kind if card.kind in KINDS else KIND_TECHNIEK,
        title=card.title,
        item_count=count,
        unit=unit_for(card.source, count),
        severity=severity,
        effort=effort,
        score=score(severity, effort),
        status=card.status,
        position=float(card.position),
        assignee_id=card.assignee_id,
        assignee_name=user_names.get(card.assignee_id) if card.assignee_id else None,
        has_note=bool(card.note and card.note.strip()),
        resolved_by_source=bool(card.resolved_by_source),
        done_at=as_utc(card.done_at),
        created_at=as_utc(card.created_at),
        proposal=to_card_proposal(*open_item) if open_item is not None else None,
        last_proposal=to_card_proposal(*last_item) if last_item is not None else None,
        points=to_card_points(card, page, card_pending_keys(card, page, open_item)),
    )


def to_board(data: BoardData) -> BoardResponse:
    user_names = {uid: display_name(email) or email for uid, email in data.user_emails.items()}
    columns = [
        BoardColumn(
            status=status,
            label=COLUMN_LABELS[status],
            count=len(data.columns[status]),
            cards=[to_card(card, data.customer_names, user_names, data.proposals, data.page_items,
                           data.last_proposals)
                   for card in data.columns[status]],
        )
        for status in BOARD_STATUSES
    ]
    return BoardResponse(
        week_start=data.week_start,
        columns=columns,
        totals=BoardTotals(
            **{status: len(data.columns[status]) for status in BOARD_STATUSES},
            unassigned=data.unassigned,
        ),
        customers=[BoardCustomer(id=cid, name=name, open_count=count) for cid, name, count in data.customers],
        users=[
            BoardUser(id=uid, name=display_name(email) or email, email=email, open_count=count)
            for uid, email, count in data.users
        ],
    )


def _items(card: WorkItem) -> list[dict[str, Any]]:
    return [item for item in (card.items or []) if isinstance(item, dict)]


def to_card_item(item: dict[str, Any]) -> CardItem:
    url = item.get("url") or None
    severity = item.get("severity")
    return CardItem(
        key=str(item.get("key") or ""),
        title=str(item.get("title") or ""),
        url=url,
        path=path_of(url) if url else None,
        severity=severity if severity in SEVERITIES else None,
        group=item_group(item),
        type_key=item_type_key(item),
    )


def item_type_key(item: dict[str, Any]) -> str | None:
    """`ref.type` (c3-sleutel) van een item op een paginakaart; anders None."""
    ref = item.get("ref") if isinstance(item.get("ref"), dict) else {}
    value = ref.get("type")
    return str(value) if isinstance(value, str) and value else None


def content_page_ids(db: Session, customer_id: str) -> dict[str, str]:
    """`url_key` → id van de `LaunchContentPage` in de laatste voltooide fase 3-scan (bij
    dubbele URL-sleutels de eerst aangemaakte pagina)."""
    scan = latest_completed_scan(db, customer_id, 3)
    if scan is None:
        return {}
    rows = (
        db.query(LaunchContentPage.id, LaunchContentPage.url)
        .filter(LaunchContentPage.scan_id == scan.id)
        .order_by(LaunchContentPage.created_at, LaunchContentPage.id)
        .all()
    )
    result: dict[str, str] = {}
    for page_id, url in rows:
        if url:
            result.setdefault(url_key(url), page_id)
    return result


def content_page_id(db: Session, customer_id: str, ukey: str | None) -> str | None:
    """Id van de `LaunchContentPage` met deze `url_key` in de laatste voltooide fase 3-scan."""
    if not ukey:
        return None
    return content_page_ids(db, customer_id).get(ukey)


def source_link(
    card: WorkItem, db: Session | None = None,
) -> ScanLink | AnalysisLink | SearchConsoleLink | SiteChangesLink | None:
    """Gestructureerde verwijzing naar de bron; de frontend bouwt er de route van. Null bij een
    eigen taak, of als de momentopname de benodigde verwijzing mist. Met `db` krijgt een
    paginakaart ook `content_page_id`."""
    items = _items(card)
    first = items[0] if items else {}
    ref = first.get("ref") if isinstance(first.get("ref"), dict) else {}
    customer_id = card.customer_website_id

    if card.source == SOURCE_SCAN:
        # Niet op `scan_id`: die kan verouderd zijn; de fase wijst naar de juiste sectie.
        try:
            phase = int(ref.get("phase"))
        except (TypeError, ValueError):
            return None
        if phase not in SCAN_PHASES or not card.group_key:
            return None
        return ScanLink(customer_id=customer_id, phase=phase, issue_type=card.group_key)
    if card.source == SOURCE_ANALYSIS:
        analysis_id, keyword_id = ref.get("analysis_id"), ref.get("keyword_id")
        if not analysis_id:
            return None
        return AnalysisLink(customer_id=customer_id, analysis_id=str(analysis_id), keyword_id=str(keyword_id or ""))
    if card.source == SOURCE_SEARCH_CONSOLE:
        return SearchConsoleLink(customer_id=customer_id)
    if card.source == SOURCE_SITE_CHANGES:
        url = ref.get("page_url") or first.get("url") or ""
        page_id = content_page_id(db, customer_id, card.group_key) if db is not None else None
        return SiteChangesLink(customer_id=customer_id, url=str(url), content_page_id=page_id)
    return None


def to_card_detail(db: Session, card: WorkItem) -> CardDetail:
    customer = db.get(CustomerWebsite, card.customer_website_id)
    customer_names = {card.customer_website_id: customer.name if customer is not None else ""}
    names = user_name_map(db, {card.assignee_id, card.done_by, card.created_by})
    items = _items(card)
    open_items = open_items_by_card(db, [card.id])
    base = to_card(card, customer_names, names, open_items, {card.id: items}, latest_items_by_card(db, [card.id]))
    scope = scope_of(card)
    return CardDetail(
        **base.model_dump(),
        note=card.note,
        items=[to_card_item(item) for item in items],
        scope_keys=list(dict.fromkeys(str(key) for key in card.scope_keys if key)) if scope else None,
        pending_keys=card_pending_keys(card, items, open_items.get(card.id)),
        source_link=source_link(card, db),
        done_by_name=names.get(card.done_by) if card.done_by else None,
        created_by_name=names.get(card.created_by) if card.created_by else None,
    )


def to_user_options(db: Session) -> list[UserOption]:
    users = [
        UserOption(id=user_id, name=display_name(email) or email or "", email=email or "")
        for user_id, email in db.query(User.id, User.email).all()
    ]
    users.sort(key=lambda user: (user.name.casefold(), user.email.casefold(), user.id))
    return users
