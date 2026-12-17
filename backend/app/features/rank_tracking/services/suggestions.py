"""Posities › Voorstellen: zoekwoorden die het volgen waard zijn, de specialist kiest.

`collect` leest alleen wat al bewaard is, plus Search Console (gratis); er gaat niets naar betaalde
API's. Mislukt een bron, dan komt er een waarschuwing `{source, message}` en gaan de andere door.

Groep **found** (de site wordt er al op gevonden):
- "Search Console": zoektermen met genoeg vertoningen op positie ≤ 30 die niet in ProRankTracker
  staan (`search_console_insights.untracked`, 90 dagen);
- "Ahrefs": de bewaarde quick wins (`customer_quick_wins`) op positie 4–30;
- "Concurrentmonitoring": zoekwoorden uit de laatste geslaagde monitoringrun (DataForSEO) waarop de
  klant in de top 10 staat.

Groep **opportunities** (kansen): "Content gap", "Zoekwoordkansen", "Zoekwoordonderzoek" (alleen
relevante groepen) en "Concurrenten" (zoekwoorden uit de concurrentieanalyses).

Positie: van de eerste bron in `POSITION_ORDER` die er een heeft, behalve als Search Console
laat zien dat de site maar een fractie van de zoekopdrachten als vertoning krijgt (dan is het een
lokaal of gepersonaliseerd gemiddelde, geen echte plek; zie `rankings.gsc_position_credible`).

Daarna (`build_candidates`): ontdubbelen op `keyword_key` (bronnen samengevoegd; een zoekwoord dat
in een found-bron staat is found), al gevolgde zoekwoorden en "Niet volgen" eruit, en een plafond
(`RANK_TRACKING_SUGGESTIONS_MAX`, de helft per groep en de rest aangevuld) vóór Claude. Claude
(`suggestions_ai.judge`) kiest per voorstel een dienst, prioriteit en reden; mislukt dat, dan
gelden de vaste regels (`fallback_priority`) zonder reden en `ai = False`.

`save` vervangt de open voorstellen; "added" en "dismissed" blijven staan (dismissed komt nooit
terug; added komt alleen terug als het zoekwoord niet meer gevolgd wordt). De functies committen
niet.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import (
    CompetitorAnalysis,
    CompetitorAnalysisKeyword,
    CompetitorMonitorRun,
    CustomerKeywordGap,
    CustomerKeywordOpportunities,
    CustomerKeywordResearch,
    CustomerKeywordSuggestion,
    CustomerKeywordSuggestionRun,
    CustomerQuickWins,
    CustomerWebsite,
)
from app.features.customers.profile import parse_profile
from app.features.customers.rankings import gsc_position_credible, keyword_key
from app.features.rank_tracking.services import suggestions_ai
from app.features.rank_tracking.services.tracked import PrtRead, live_rows

logger = logging.getLogger(__name__)

FOUND, OPPORTUNITIES = "found", "opportunities"
# Volgorde van de labels op het scherm.
SOURCE_ORDER: tuple[str, ...] = (
    "Search Console", "Ahrefs", "Concurrentmonitoring",
    "Content gap", "Zoekwoordkansen", "Zoekwoordonderzoek", "Concurrenten",
)
FOUND_SOURCES = frozenset({"Search Console", "Ahrefs", "Concurrentmonitoring"})
# Welke bron de positie levert als meerdere bronnen er een hebben (de verste eerst).
POSITION_ORDER: tuple[str, ...] = (
    "Concurrentmonitoring", "Ahrefs", "Search Console",
    "Zoekwoordkansen", "Zoekwoordonderzoek", "Content gap", "Concurrenten",
)
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}
QUICK_WIN_MAX_POSITION = 30
MONITOR_TOP = 10
SEARCH_CONSOLE_DAYS = 90
SEARCH_CONSOLE_ROWS = 5000
COMPETITOR_KEYWORDS_LIMIT = 300
# Een run die zo lang niets van zich laat horen, is vastgelopen.
STALE_AFTER = timedelta(minutes=15)

MESSAGES = {
    "never": "Er zijn nog geen voorstellen verzameld. Klik op Vernieuwen.",
    "stale": "Het verzamelen van de voorstellen is vastgelopen. Probeer het opnieuw.",
    "unexpected": "Het verzamelen van de voorstellen is mislukt door een onverwachte fout.",
    "no_queue": "De taak kon niet worden gestart (wachtrij niet bereikbaar). Probeer het later opnieuw.",
    "claude_off": "Claude is niet ingesteld: de voorstellen staan er zonder reden en dienst.",
    "claude_error": "Claude kon de voorstellen niet ordenen ({detail}); ze staan er zonder reden.",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: datetime | None) -> str | None:
    stamp = _aware(value)
    return stamp.isoformat() if stamp else None


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None


def _position(value: Any) -> int | None:
    rank = _int(value)
    return rank if rank is not None and 1 <= rank <= 100 else None


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _item(keyword: Any, *, volume: Any = None, position: Any = None, service: Any = None) -> dict[str, Any] | None:
    text = _text(keyword)
    if not keyword_key(text):
        return None
    service_text = _text(service) or None
    volume_value = _int(volume)
    return {
        "keyword": text,
        "volume": volume_value if volume_value is not None and volume_value >= 0 else None,
        "position": _position(position),
        "service": service_text,
    }


# --- bronnen ----------------------------------------------------------------------------------


def from_search_console(customer: CustomerWebsite, prt: PrtRead, impressions: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """Zoektermen met vertoningen die niet in PRT staan (90 dagen). Gooit bij een fout."""
    from app.features.customers.search_console_insights import untracked
    from app.features.launch_checklist.services.gsc_enrich import periods, resolve_property
    from app.services.search_console import client as gsc
    from app.services.search_console import sites as gsc_sites

    if not gsc.is_configured():
        raise SourceSkipped("Search Console is niet gekoppeld.")
    base_url = str(customer.base_url or "")
    site_url, _ = resolve_property(customer.gsc_property, base_url, gsc_sites.cached_sites())
    if not site_url:
        raise SourceSkipped("Deze site staat niet in Search Console.")
    start, end = periods(None, SEARCH_CONSOLE_DAYS)["current"]
    queries = gsc.search_analytics(site_url, start, end, dimensions=("query",), row_limit=SEARCH_CONSOLE_ROWS)
    if impressions is not None:
        for row in queries or []:
            text = row.get("query") or next(iter(row.get("keys") or []), None)
            key = keyword_key(text)
            if key:
                impressions[key] = impressions.get(key, 0) + (_int(row.get("impressions")) or 0)
    prt_ok = prt.state == "ok"
    section = untracked(queries, SEARCH_CONSOLE_DAYS, "ok" if prt_ok else "not_tracked", prt.rows if prt_ok else [])
    return [item for item in (_item(row.get("query"), position=row.get("position"))
                              for row in section.get("rows") or []) if item]


def from_quick_wins(db: Session, customer: CustomerWebsite) -> list[dict[str, Any]]:
    record = db.get(CustomerQuickWins, customer.id)
    out = []
    for row in (record.rows if record else None) or []:
        if not isinstance(row, dict):
            continue
        rank = _position(row.get("position"))
        if rank is None or not 4 <= rank <= QUICK_WIN_MAX_POSITION:
            continue
        item = _item(row.get("keyword"), volume=row.get("volume"), position=rank)
        if item:
            out.append(item)
    return out


def from_monitor(db: Session, customer: CustomerWebsite) -> list[dict[str, Any]]:
    run = (
        db.query(CompetitorMonitorRun)
        .filter(CompetitorMonitorRun.customer_website_id == customer.id, CompetitorMonitorRun.status == "done")
        .order_by(CompetitorMonitorRun.started_at.desc())
        .first()
    )
    out = []
    for serp in (run.keywords if run else None) or []:
        if not isinstance(serp, dict):
            continue
        rank = _position(serp.get("customer_position"))
        if rank is None or rank > MONITOR_TOP:
            continue
        item = _item(serp.get("keyword"), position=rank)
        if item:
            out.append(item)
    return out


def from_gap(db: Session, customer: CustomerWebsite) -> list[dict[str, Any]]:
    record = db.get(CustomerKeywordGap, customer.id)
    data = record.data if record and isinstance(record.data, dict) else {}
    return [item for item in (
        _item(row.get("keyword"), volume=row.get("volume"), position=row.get("own_position"))
        for row in data.get("keywords") or [] if isinstance(row, dict)
    ) if item]


def from_opportunities(db: Session, customer: CustomerWebsite) -> list[dict[str, Any]]:
    record = db.get(CustomerKeywordOpportunities, customer.id)
    data = record.data if record and isinstance(record.data, dict) else {}
    return [item for item in (
        _item(row.get("keyword"), volume=row.get("volume"), position=row.get("position"), service=row.get("service"))
        for row in data.get("opportunities") or [] if isinstance(row, dict)
    ) if item]


def from_research(db: Session, customer: CustomerWebsite) -> list[dict[str, Any]]:
    record = db.get(CustomerKeywordResearch, customer.id)
    data = record.data if record and isinstance(record.data, dict) else {}
    groups = {g.get("id"): g for g in data.get("groups") or [] if isinstance(g, dict)}
    out = []
    for row in data.get("keywords") or []:
        if not isinstance(row, dict):
            continue
        group = groups.get(row.get("group_id")) or {}
        if group.get("relevant") is False:
            continue
        item = _item(row.get("keyword"), volume=row.get("volume"), position=row.get("position"),
                     service=group.get("service"))
        if item:
            out.append(item)
    return out


def from_competitors(db: Session, customer: CustomerWebsite) -> list[dict[str, Any]]:
    rows = (
        db.query(CompetitorAnalysisKeyword)
        .join(CompetitorAnalysis, CompetitorAnalysis.id == CompetitorAnalysisKeyword.analysis_id)
        .filter(CompetitorAnalysis.customer_website_id == customer.id)
        .order_by(CompetitorAnalysis.created_at.desc(), CompetitorAnalysisKeyword.sort_order)
        .limit(COMPETITOR_KEYWORDS_LIMIT)
        .all()
    )
    return [item for item in (_item(row.keyword, volume=row.volume, position=row.own_position) for row in rows)
            if item]


class SourceSkipped(Exception):
    """Een bron die niet gelezen kan worden om een bekende reden (melding voor de gebruiker)."""


@dataclass
class Collected:
    # label → rijen `{keyword, volume, position, service}`
    sources: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    warnings: list[dict[str, str]] = field(default_factory=list)
    # keyword_key → vertoningen in Search Console (SEARCH_CONSOLE_DAYS); leeg zonder Search Console.
    gsc_impressions: dict[str, int] = field(default_factory=dict)


def collect(db: Session, customer: CustomerWebsite, prt: PrtRead) -> Collected:
    """Alle bronnen lezen; een fout in een bron wordt een waarschuwing."""
    readers: list[tuple[str, Callable[[], list[dict[str, Any]]]]] = [
        ("Search Console", lambda: from_search_console(customer, prt, impressions=out.gsc_impressions)),
        ("Ahrefs", lambda: from_quick_wins(db, customer)),
        ("Concurrentmonitoring", lambda: from_monitor(db, customer)),
        ("Content gap", lambda: from_gap(db, customer)),
        ("Zoekwoordkansen", lambda: from_opportunities(db, customer)),
        ("Zoekwoordonderzoek", lambda: from_research(db, customer)),
        ("Concurrenten", lambda: from_competitors(db, customer)),
    ]
    out = Collected()
    for label, read in readers:
        try:
            out.sources[label] = read()
        except SourceSkipped as exc:
            out.warnings.append({"source": label, "message": str(exc)})
        except Exception as exc:  # noqa: BLE001 - één bron mag de rest niet tegenhouden
            logger.warning("Voorstellen: bron %s mislukt voor klant %s (%s)", label, customer.id, type(exc).__name__)
            detail = str(exc).strip()[:200] or type(exc).__name__
            out.warnings.append({"source": label, "message": f"{label} niet gelezen: {detail}"})
    return out


# --- samenvoegen ------------------------------------------------------------------------------


def fallback_priority(candidate: dict[str, Any]) -> str:
    """Zonder Claude: found op positie ≤ 10 = high, overige found = medium; een kans = medium bij
    twee of meer bronnen of een volume vanaf 500, anders low."""
    if candidate["group"] == FOUND:
        position = candidate.get("position")
        return "high" if position is not None and position <= 10 else "medium"
    if len(candidate["sources"]) >= 2 or (candidate.get("volume") or 0) >= 500:
        return "medium"
    return "low"


def _rank(candidate: dict[str, Any]) -> tuple:
    return (-len(candidate["sources"]), -(candidate.get("volume") or 0), candidate["key"])


def build_candidates(collected: Collected, *, exclude: set[str], limit: int) -> list[dict[str, Any]]:
    """Ontdubbelen, uitsluiten en afkappen (zie de moduledocstring)."""
    merged: dict[str, dict[str, Any]] = {}
    positions: dict[str, dict[str, int]] = {}
    for label in SOURCE_ORDER:
        for item in collected.sources.get(label) or []:
            key = keyword_key(item["keyword"])
            if not key or key in exclude:
                continue
            candidate = merged.setdefault(key, {
                "key": key, "keyword": item["keyword"], "sources": [], "volume": None,
                "service": None, "position": None, "position_source": None,
            })
            if label not in candidate["sources"]:
                candidate["sources"].append(label)
            if item.get("volume") is not None and (candidate["volume"] is None or item["volume"] > candidate["volume"]):
                candidate["volume"] = item["volume"]
            if candidate["service"] is None and item.get("service"):
                candidate["service"] = item["service"]
            if item.get("position") is not None:
                positions.setdefault(key, {}).setdefault(label, item["position"])

    for key, candidate in merged.items():
        candidate["group"] = FOUND if FOUND_SOURCES & set(candidate["sources"]) else OPPORTUNITIES
        shown = collected.gsc_impressions.get(key)
        for label in POSITION_ORDER:
            if label not in positions.get(key, {}):
                continue
            # Toets aan Search Console: met maar een fractie van de zoekopdrachten als vertoning
            # staat de site niet echt op die plek (lokale/gepersonaliseerde uitslagen, zie
            # `gsc_position_credible`). Concurrentmonitoring is een echte meting en telt altijd.
            if (label != "Concurrentmonitoring" and shown is not None
                    and not gsc_position_credible(shown, candidate["volume"], SEARCH_CONSOLE_DAYS)):
                continue
            candidate["position"], candidate["position_source"] = positions[key][label], label
            break

    found = sorted((c for c in merged.values() if c["group"] == FOUND), key=_rank)
    chances = sorted((c for c in merged.values() if c["group"] == OPPORTUNITIES), key=_rank)
    half = limit // 2
    chosen = found[:half] + chances[:limit - min(half, len(found))]
    if len(chosen) < limit:
        chosen += found[half:half + limit - len(chosen)]
    return chosen[:limit]


@dataclass
class Ordered:
    candidates: list[dict[str, Any]]
    ai: bool
    warning: dict[str, str] | None = None
    usage: dict[str, Any] | None = None
    model: str | None = None


def order(candidates: list[dict[str, Any]], customer: CustomerWebsite, *, judge: Callable[..., Any] | None = None) -> Ordered:
    """Dienst, prioriteit en reden van Claude; bij een fout de vaste regels zonder reden."""
    from app.services.anthropic import client as claude
    from app.services.anthropic.client import AnthropicServiceError

    for candidate in candidates:
        candidate["priority"] = fallback_priority(candidate)
        candidate["reason"] = None
    if not candidates:
        return Ordered(candidates, ai=False)
    if judge is None:
        if not claude.is_configured():
            return Ordered(candidates, ai=False, warning={"source": "Claude", "message": MESSAGES["claude_off"]})
        judge = suggestions_ai.judge
    profile = parse_profile(customer.profile)
    services = [service.name for service in profile.services if service.name]
    try:
        judgements, usage, model = judge(candidates, services=services, company_type=profile.company_type,
                                         service_area=profile.service_area)
    except AnthropicServiceError as exc:
        logger.warning("Voorstellen: Claude-fout voor klant %s (%s)", customer.id, exc.code)
        return Ordered(candidates, ai=False,
                       warning={"source": "Claude", "message": MESSAGES["claude_error"].format(detail=exc)})
    if not judgements:
        return Ordered(candidates, ai=False, warning={"source": "Claude", "message": MESSAGES["claude_error"].format(
            detail="geen bruikbaar antwoord")}, usage=usage, model=model)
    for index, judgement in judgements.items():
        candidate = candidates[index]
        candidate["priority"] = judgement.priority
        candidate["reason"] = judgement.reason
        candidate["service"] = judgement.service
    return Ordered(candidates, ai=True, usage=usage, model=model)


# --- opslaan en lezen -------------------------------------------------------------------------


def excluded_keys(db: Session, customer_id: str) -> set[str]:
    """Wat niet (meer) voorgesteld wordt: gevolgde zoekwoorden en "Niet volgen"."""
    keys = {row.keyword_key for row in live_rows(db, customer_id)}
    keys |= {key for (key,) in db.query(CustomerKeywordSuggestion.keyword_key).filter(
        CustomerKeywordSuggestion.customer_website_id == customer_id,
        CustomerKeywordSuggestion.status == "dismissed",
    )}
    return keys


def save(db: Session, customer_id: str, candidates: list[dict[str, Any]], *, now: datetime) -> None:
    """De open voorstellen vervangen door `candidates` (geordend). Flusht."""
    existing = {row.keyword_key: row for row in db.query(CustomerKeywordSuggestion).filter(
        CustomerKeywordSuggestion.customer_website_id == customer_id)}
    wanted = set()
    for candidate in candidates:
        key = candidate["key"]
        row = existing.get(key)
        if row is not None and row.status == "dismissed":
            continue
        wanted.add(key)
        if row is None:
            row = CustomerKeywordSuggestion(id=str(uuid.uuid4()), customer_website_id=customer_id,
                                            keyword_key=key, created_at=now)
            db.add(row)
        row.keyword = candidate["keyword"]
        row.group = candidate["group"]
        row.reason = candidate.get("reason")
        row.service = candidate.get("service")
        row.priority = candidate.get("priority") or "medium"
        row.sources = list(candidate["sources"])
        row.volume = candidate.get("volume")
        row.position = candidate.get("position")
        row.position_source = candidate.get("position_source")
        row.status = "open"
        row.generated_at = now
        row.updated_at = now
    for key, row in existing.items():
        if row.status == "open" and key not in wanted:
            db.delete(row)
    db.flush()


def start_run(db: Session, customer_id: str, *, now: datetime | None = None) -> bool:
    """Zet de staat op running. False als er al een (niet vastgelopen) run loopt. Flusht."""
    now = now or _now()
    run = db.get(CustomerKeywordSuggestionRun, customer_id)
    if run is not None and run.status == "running" and now - (_aware(run.updated_at) or now) < STALE_AFTER:
        return False
    if run is None:
        run = CustomerKeywordSuggestionRun(customer_website_id=customer_id, created_at=now)
        db.add(run)
    run.status, run.message, run.started_at, run.updated_at = "running", None, now, now
    db.flush()
    return True


def fail_run(db: Session, customer_id: str, message: str, *, now: datetime | None = None) -> None:
    now = now or _now()
    run = db.get(CustomerKeywordSuggestionRun, customer_id)
    if run is None:
        run = CustomerKeywordSuggestionRun(customer_website_id=customer_id, created_at=now)
        db.add(run)
    run.status, run.message, run.updated_at = "error", message, now
    db.flush()


def refresh(db: Session, customer: CustomerWebsite, prt: PrtRead, *, judge: Callable[..., Any] | None = None,
            now: datetime | None = None) -> None:
    """Verzamelen, ordenen en opslaan; de staat wordt ok. Flusht, commit niet."""
    now = now or _now()
    collected = collect(db, customer, prt)
    candidates = build_candidates(collected, exclude=excluded_keys(db, customer.id),
                                  limit=settings.rank_tracking_suggestions_max)
    ordered = order(candidates, customer, judge=judge)
    save(db, customer.id, ordered.candidates, now=now)
    run = db.get(CustomerKeywordSuggestionRun, customer.id)
    if run is None:
        run = CustomerKeywordSuggestionRun(customer_website_id=customer.id, created_at=now)
        db.add(run)
    warnings = list(collected.warnings) + ([ordered.warning] if ordered.warning else [])
    run.status, run.message, run.warnings, run.ai = "ok", None, warnings, ordered.ai
    run.ai_usage = {"usage": ordered.usage, "model": ordered.model} if ordered.usage else None
    run.generated_at, run.updated_at = now, now
    db.flush()


def suggestion_out(row: CustomerKeywordSuggestion) -> dict[str, Any]:
    sources = [label for label in SOURCE_ORDER if label in (row.sources or [])]
    return {
        "id": row.id,
        "keyword": row.keyword,
        "reason": row.reason,
        "service": row.service,
        "priority": row.priority if row.priority in PRIORITY_RANK else "medium",
        "sources": sources,
        "volume": row.volume,
        "position": row.position,
        "position_source": row.position_source,
    }


def _sort_key(row: CustomerKeywordSuggestion) -> tuple:
    return (PRIORITY_RANK.get(row.priority, 1), row.volume is None, -(row.volume or 0), row.keyword_key)


def suggestions_payload(db: Session, customer_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Het antwoord van GET …/positions/suggestions."""
    now = now or _now()
    run = db.get(CustomerKeywordSuggestionRun, customer_id)
    tracked = {row.keyword_key for row in live_rows(db, customer_id)}
    rows = [row for row in db.query(CustomerKeywordSuggestion).filter(
        CustomerKeywordSuggestion.customer_website_id == customer_id,
        CustomerKeywordSuggestion.status == "open",
    ) if row.keyword_key not in tracked]
    rows.sort(key=_sort_key)
    found = [suggestion_out(r) for r in rows if r.group == FOUND]
    chances = [suggestion_out(r) for r in rows if r.group != FOUND]

    message = None
    if run is None:
        state, message = "never", MESSAGES["never"]
    elif run.status == "running":
        if now - (_aware(run.updated_at) or now) >= STALE_AFTER:
            state, message = "error", MESSAGES["stale"]
        else:
            state = "running"
    elif run.status == "error":
        state, message = "error", run.message or MESSAGES["unexpected"]
    else:
        state = "ok" if rows else "empty"
    return {
        "state": state,
        "message": message,
        "generated_at": _iso(run.generated_at) if run else None,
        "ai": bool(run.ai) if run else False,
        "warnings": [w for w in (run.warnings if run else None) or [] if isinstance(w, dict)],
        "counts": {"found": len(found), "opportunities": len(chances), "total": len(found) + len(chances)},
        "found": found,
        "opportunities": chances,
    }


def dismiss(db: Session, customer_id: str, ids: list[str], *, now: datetime | None = None) -> int:
    """"Niet volgen": status dismissed (komt niet terug). Alleen voorstellen van deze klant."""
    now = now or _now()
    rows = db.query(CustomerKeywordSuggestion).filter(
        CustomerKeywordSuggestion.customer_website_id == customer_id,
        CustomerKeywordSuggestion.id.in_(list(ids) or [""]),
    ).all()
    for row in rows:
        row.status, row.updated_at = "dismissed", now
    db.flush()
    return len(rows)


__all__ = [
    "Collected",
    "SOURCE_ORDER",
    "build_candidates",
    "collect",
    "dismiss",
    "excluded_keys",
    "fail_run",
    "fallback_priority",
    "order",
    "refresh",
    "save",
    "start_run",
    "suggestions_payload",
]
