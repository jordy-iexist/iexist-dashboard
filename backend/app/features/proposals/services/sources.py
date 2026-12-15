"""De feiten per kaart voor de opdracht aan Claude (voorstel voor de klant).

`card_facts(db, card)` leest de bron van één kaart en geeft een `CardFacts`: soort, titel, aantal
items en de feiten uit de bron als (label, waarde)-paren, plus hooguit `MAX_EXAMPLES`
voorbeelden (meestal pagina's). De waarden zijn ruwe tekst: de agent maakt ze veilig (`_safe`)
en markeert ze in de opdracht als gegevens.

Per bron (zie hoe `work_queue/services/sources_*.py` de `ref` per item vult):
- scan: `LaunchScanIssue` via `ref.issue_ids` (er kunnen oude rijen bij zitten: de nieuwste open
  rij telt, anders de nieuwste): probleem en advies van de kaart, per voorbeeld de pagina en wat
  `details` over de huidige waarde zegt;
- analysis: het zoekwoord (positie, zoekvolume, doelpagina) en per voorbeeld een verbeterpunt
  (`CompetitorAnalysisAction`);
- search_console: per voorbeeld de getallen uit `ref` (zoekopdracht, positie, vertoningen,
  klikken, gemiste klikken, advies) en title en meta description uit `LaunchScanPage` als een
  scan van de klant die pagina heeft;
- site_changes (paginakaart): geen voorbeelden maar de gekozen punten (`points`, hooguit
  `MAX_POINTS`; `MAX_EXAMPLES` geldt hier niet), elk met soort (actiepunt, tekstvoorstel of
  sectie), huidige en voorgestelde tekst en bij een actiepunt het probleem en het advies, uit
  `content_entries`. Zonder keuze tellen alle punten op de kaart;
- manual: titel, notitie en soort.

Ontbreekt de bronrij, dan blijven titel en soort van de kaart over. `collect_facts` vangt een
fout bij één kaart af (logregel, terugval op titel en soort), zodat het voorstel doorgaat.
Leest alleen; commit niet.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.db.models import (
    CompetitorAnalysisAction,
    CompetitorAnalysisKeyword,
    LaunchScan,
    LaunchScanIssue,
    LaunchScanPage,
    WorkItem,
)
from app.features.customers.search_console_insights import ADVICE as SEARCH_CONSOLE_ADVICE
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.proposals.services.state import MAX_POINTS
from app.features.site_changes.services.changes import KIND_ISSUE
from app.features.site_changes.services.sources import content_entries, path_of
from app.features.work_queue.services.types import (
    SOURCE_ANALYSIS,
    SOURCE_MANUAL,
    SOURCE_SCAN,
    SOURCE_SEARCH_CONSOLE,
    SOURCE_SITE_CHANGES,
)

logger = logging.getLogger(__name__)

# Hooguit zoveel voorbeelden (pagina's, verbeterpunten) per kaart; het totaal staat erbij.
MAX_EXAMPLES = 3
# Hooguit zoveel tekens per waarde; de agent kapt nog eens af.
MAX_VALUE_CHARS = 400
# Uit `details` hooguit zoveel bewijsregels of lijstwaarden.
MAX_DETAIL_ITEMS = 3

STATUS_OPEN = "open"
_EPOCH = datetime.min.replace(tzinfo=timezone.utc)

# Sleutels in `LaunchScanIssue.details` die de huidige waarde laten zien, met hun label.
DETAIL_LABELS: tuple[tuple[str, str], ...] = (
    ("title", "huidige paginatitel"),
    ("meta_description", "huidige meta description"),
    ("h1", "huidige H1"),
    ("canonical", "huidige canonical"),
    ("value", "huidige waarde"),
    ("length", "lengte in tekens"),
    ("word_count", "aantal woorden"),
    ("missing", "zonder alt-tekst"),
    ("total", "afbeeldingen in totaal"),
    ("status", "statuscode"),
    ("response_time_ms", "reactietijd in ms"),
    ("ttfb_ms", "tijd tot eerste byte in ms"),
    ("rating", "beoordeling"),
    ("metric", "meting"),
    ("blocked_for", "geblokkeerd voor"),
    ("evidence", "bevinding"),
)


@dataclass
class Example:
    """Eén voorbeeld bij een kaart: een label (meestal het pad) en de feiten erbij."""

    label: str
    facts: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class PointFacts:
    """Eén gekozen punt van een paginakaart: de itemsleutel, de groep (scan, suggestion,
    section), een label en de feiten erbij."""

    key: str
    group: str
    label: str
    facts: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class CardFacts:
    """De feiten van één kaart voor de opdracht. `source` en `kind` zoals op de kaart;
    `item_count` is het totaal, `examples` hooguit `MAX_EXAMPLES` daarvan. `points` alleen bij
    een paginakaart (dan is `item_count` het aantal gekozen punten)."""

    source: str
    kind: str
    title: str
    item_count: int = 0
    facts: list[tuple[str, str]] = field(default_factory=list)
    examples: list[Example] = field(default_factory=list)
    points: list[PointFacts] = field(default_factory=list)


# --- hulpjes ------------------------------------------------------------------------


def _text(value: Any, limit: int = MAX_VALUE_CHARS) -> str:
    """Tekst op één regel, afgekapt; lege waarden worden ""."""
    if value is None or isinstance(value, bool):
        return ""
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _number(value: Any) -> str:
    """Getal in Nederlandse schrijfwijze: 1240 → "1.240", 4.25 → "4,3"; geen getal → ""."""
    if isinstance(value, bool) or value is None:
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number == int(number):
        return f"{int(number):,}".replace(",", ".")
    return f"{number:.1f}".replace(".", ",")


def _add(facts: list[tuple[str, str]], label: str, value: Any) -> None:
    text = _text(value)
    if text:
        facts.append((label, text))


def _items(card: WorkItem) -> list[dict[str, Any]]:
    return [item for item in (card.items or []) if isinstance(item, dict)]


def _ref(item: dict[str, Any]) -> dict[str, Any]:
    ref = item.get("ref")
    return ref if isinstance(ref, dict) else {}


def _ts(value: datetime | None) -> datetime:
    return as_utc(value) if value is not None else _EPOCH


def _item_label(item: dict[str, Any]) -> str:
    url = item.get("url")
    if url:
        return path_of(str(url))
    return _text(item.get("title")) or "Hele site"


def _page_key(url: str) -> str:
    """`url_key` zonder "www.", zodat dezelfde pagina met en zonder www gelijk is."""
    key = url_key(url)
    return key[4:] if key.startswith("www.") else key


def _detail_value(value: Any) -> str:
    """Een waarde uit `details` als korte tekst: lijsten worden hooguit drie waarden."""
    if isinstance(value, (list, tuple)):
        parts = [_text(part, 160) for part in value[:MAX_DETAIL_ITEMS] if isinstance(part, (str, int, float))]
        parts = [part for part in parts if part]
        return "; ".join(parts)
    if isinstance(value, dict):
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _number(value)
    return _text(value)


def detail_facts(details: Any) -> list[tuple[str, str]]:
    """Wat `LaunchScanIssue.details` over de huidige waarde zegt, als (label, waarde)."""
    if not isinstance(details, dict):
        return []
    facts: list[tuple[str, str]] = []
    for key, label in DETAIL_LABELS:
        if key in details:
            _add(facts, label, _detail_value(details.get(key)))
    return facts


# --- per bron -----------------------------------------------------------------------


def _newest_row(rows: list[LaunchScanIssue]) -> LaunchScanIssue | None:
    """De nieuwste open rij; zonder open rij de nieuwste."""
    if not rows:
        return None
    ordered = sorted(rows, key=lambda row: (_ts(row.created_at), row.id), reverse=True)
    return next((row for row in ordered if row.status == STATUS_OPEN), ordered[0])


def _scan(db: Session, card: WorkItem, facts: CardFacts) -> None:
    items = _items(card)[:MAX_EXAMPLES]
    wanted = sorted({str(i) for item in items for i in (_ref(item).get("issue_ids") or []) if i})
    rows = db.query(LaunchScanIssue).filter(LaunchScanIssue.id.in_(wanted)).all() if wanted else []
    by_id = {row.id: row for row in rows}
    first: LaunchScanIssue | None = None
    for item in items:
        row = _newest_row([by_id[i] for i in (_ref(item).get("issue_ids") or []) if i in by_id])
        if row is None:
            continue
        first = first or row
        facts.examples.append(Example(label=_item_label(item), facts=detail_facts(row.details)))
    if first is not None:
        _add(facts.facts, "probleem", first.title)
        _add(facts.facts, "omschrijving", first.description)
        _add(facts.facts, "advies", first.recommendation)


def _analysis(db: Session, card: WorkItem, facts: CardFacts) -> None:
    items = _items(card)
    refs = [_ref(item) for item in items]
    keyword_id = next((ref.get("keyword_id") for ref in refs if ref.get("keyword_id")), None)
    keyword = db.get(CompetitorAnalysisKeyword, str(keyword_id)) if keyword_id else None
    if keyword is not None:
        _add(facts.facts, "zoekwoord", keyword.keyword)
        _add(facts.facts, "huidige positie in Google", _number(keyword.own_position))
        _add(facts.facts, "zoekopdrachten per maand", _number(keyword.volume))
        if keyword.target_url:
            _add(facts.facts, "doelpagina", path_of(keyword.target_url))
    action_ids = [str(ref.get("action_id") or item.get("key")) for ref, item in zip(refs, items)
                  if ref.get("action_id") or item.get("key")][:MAX_EXAMPLES]
    actions = {
        action.id: action
        for action in db.query(CompetitorAnalysisAction).filter(CompetitorAnalysisAction.id.in_(action_ids)).all()
    } if action_ids else {}
    for action_id in action_ids:
        action = actions.get(action_id)
        if action is None:
            continue
        example = Example(label=_text(action.title, 200) or "Verbeterpunt")
        _add(example.facts, "uitleg", action.description)
        facts.examples.append(example)


def _scan_pages(db: Session, customer_id: str, urls: list[str]) -> dict[str, Any]:
    """Pagina-sleutel → nieuwste `LaunchScanPage` (title, meta description) uit een scan van de klant."""
    paths: set[str] = set()
    for url in urls:
        path = urlparse(url).path or "/"
        paths |= {path, path.rstrip("/") or "/", path.rstrip("/") + "/"}
    if not paths:
        return {}
    rows = (
        db.query(LaunchScanPage.url, LaunchScanPage.title, LaunchScanPage.meta_description, LaunchScan.created_at)
        .join(LaunchScan, LaunchScan.id == LaunchScanPage.scan_id)
        .filter(LaunchScan.customer_website_id == customer_id, LaunchScanPage.path.in_(sorted(paths)))
        .all()
    )
    found: dict[str, Any] = {}
    for row in sorted(rows, key=lambda r: _ts(r.created_at), reverse=True):
        if not (row.title or row.meta_description):
            continue
        found.setdefault(_page_key(row.url), row)
    return found


def _search_console(db: Session, card: WorkItem, facts: CardFacts) -> None:
    items = _items(card)[:MAX_EXAMPLES]
    pages = _scan_pages(db, card.customer_website_id, [str(item.get("url")) for item in items if item.get("url")])
    for item in items:
        ref = _ref(item)
        example = Example(label=_item_label(item))
        _add(example.facts, "zoekopdracht", ref.get("query") or item.get("title"))
        _add(example.facts, "gemiddelde positie", _number(ref.get("position")))
        _add(example.facts, "vertoningen in 28 dagen", _number(ref.get("impressions")))
        _add(example.facts, "klikken in 28 dagen", _number(ref.get("clicks")))
        _add(example.facts, "gemiste klikken (schatting)", _number(ref.get("missed_clicks")))
        _add(example.facts, "advies", SEARCH_CONSOLE_ADVICE.get(str(ref.get("advice_code") or ""), ""))
        page = pages.get(_page_key(str(item.get("url")))) if item.get("url") else None
        if page is not None:
            _add(example.facts, "huidige paginatitel", page.title)
            _add(example.facts, "huidige meta description", page.meta_description)
        facts.examples.append(example)


# Groep van een punt → soort in woorden voor het model.
POINT_KINDS: dict[str, str] = {
    "scan": "verbeterpunt uit onze controle",
    "suggestion": "tekstvoorstel",
    "section": "herschreven sectie",
}


def _site_changes(db: Session, card: WorkItem, facts: CardFacts, point_keys: list[str] | None = None) -> None:
    """De gekozen punten van een paginakaart (`point_keys`; zonder: alle items op de kaart)."""
    items = _items(card)
    if items and items[0].get("url"):
        _add(facts.facts, "pagina", path_of(str(items[0]["url"])))
    by_item = {str(item.get("key")): item for item in items if item.get("key")}
    keys = list(dict.fromkeys(point_keys)) if point_keys else list(by_item)
    keys = keys[:MAX_POINTS]
    facts.item_count = len(keys)
    if not keys:
        return
    _pages, entries = content_entries(db, card.customer_website_id)
    by_key = {entry.key: entry for entry in entries}
    for key in keys:
        item = by_item.get(key) or {}
        entry = by_key.get(key)
        group = str(_ref(item).get("group") or ("scan" if entry is not None and entry.kind == KIND_ISSUE
                                                 else "suggestion"))
        if entry is None:
            # Bron weg (bijv. intussen afgerond): alleen wat op de kaart staat.
            point = PointFacts(key=key, group=group, label=_text(item.get("title"), 200) or "Punt")
            _add(point.facts, "soort", POINT_KINDS.get(group, ""))
            facts.points.append(point)
            continue
        if entry.kind == KIND_ISSUE:
            label = entry.field("item_label") or entry.field("title") or "Verbeterpunt"
            point = PointFacts(key=key, group=group, label=_text(label, 200))
            _add(point.facts, "soort", POINT_KINDS.get(group, ""))
            _add(point.facts, "probleem", entry.field("description") or entry.field("title"))
            _add(point.facts, "advies", entry.field("rationale"))
            issues = entry.source.issues if entry.source is not None else []
            row = _newest_row([issue for issue in issues
                               if not (isinstance(issue.details, dict) and issue.details.get("source") == "ai")])
            if row is not None:
                point.facts.extend(detail_facts(row.details))
        else:
            label = entry.field("title") or entry.field("item_label") or "Tekstvoorstel"
            point = PointFacts(key=key, group=group, label=_text(label, 200))
            _add(point.facts, "soort", POINT_KINDS.get(group, ""))
            _add(point.facts, "onderdeel", entry.field("item_label"))
            _add(point.facts, "huidige tekst", entry.field("current_value"))
            _add(point.facts, "voorgestelde tekst", entry.field("approved_value") or entry.field("proposed_value"))
            _add(point.facts, "waarom", entry.field("rationale"))
        facts.points.append(point)


def _manual(card: WorkItem, facts: CardFacts) -> None:
    _add(facts.facts, "notitie", card.note)


# --- ingangen -----------------------------------------------------------------------


def fallback_facts(title: str | None, kind: str | None, source: str = "") -> CardFacts:
    """Alleen titel en soort: als de kaart of de bronrij weg is."""
    return CardFacts(source=source, kind=kind or "", title=title or "")


def card_facts(db: Session, card: WorkItem, point_keys: list[str] | None = None) -> CardFacts:
    """De feiten van één kaart uit zijn bron (zie de module-uitleg). `point_keys`: de gekozen
    punten van een paginakaart (zonder: alle). Kan een fout gooien."""
    facts = CardFacts(source=card.source, kind=card.kind or "", title=card.title or "",
                      item_count=int(card.item_count or 0))
    if card.source == SOURCE_SCAN:
        _scan(db, card, facts)
    elif card.source == SOURCE_ANALYSIS:
        _analysis(db, card, facts)
    elif card.source == SOURCE_SEARCH_CONSOLE:
        _search_console(db, card, facts)
    elif card.source == SOURCE_SITE_CHANGES:
        _site_changes(db, card, facts, point_keys)
    elif card.source == SOURCE_MANUAL:
        _manual(card, facts)
    return facts


def collect_facts(db: Session, cards: Iterable[tuple]) -> dict[str, CardFacts]:
    """Sleutel → feiten, voor (sleutel, kaart of None, titel, soort[, gekozen punten]). Zonder
    kaart, of bij een fout in de bron, de terugval op titel en soort. Een fout wordt gelogd en
    teruggedraaid."""
    result: dict[str, CardFacts] = {}
    for key, card, title, kind, *rest in cards:
        point_keys = rest[0] if rest else None
        if card is None:
            result[key] = fallback_facts(title, kind)
            continue
        try:
            result[key] = card_facts(db, card, point_keys)
        except Exception:  # noqa: BLE001 - één kaart mag het voorstel niet laten mislukken
            logger.exception("Voorstel: feiten van kaart %s niet gelezen; terugval op titel en soort", card.id)
            db.rollback()
            result[key] = fallback_facts(title, kind)
    return result


__all__ = ["MAX_EXAMPLES", "CardFacts", "Example", "PointFacts", "card_facts", "collect_facts", "fallback_facts"]
