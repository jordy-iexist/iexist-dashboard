"""Celery-taak: de AI-zichtbaarheid van één klant vernieuwen (knop Vernieuwen).

Statussen op `customer_ai_visibility`: pending → running → completed, of failed met een
melding. Elke stap werkt `updated_at` bij (het levensteken voor het herstel van vastgelopen runs
in de router). Bij een fout blijven `data`, `answers` en `history` van de vorige geslaagde run
staan: het resultaat wordt pas aan het eind in één UPDATE geschreven. `suggestions` raakt de
taak nooit aan. Alleen GET-aanvragen naar ProRankTracker (kosten niets).

1. Atomair claimen (`pending` → `running`, `started_at`); een tweede aflevering doet niets.
2. `visibility_report()` en de site zoeken met `resolve_url`. Geen token = `completed` met
   `state: not_configured`; site niet in AI-tracking = `completed` met `state: not_tracked`.
3. `visibility_report(url_id)` en de snapshot (`build_snapshot`).
4. Per prompt `prompt_records`, verwerkt met `parse_records`; na elke prompt een heartbeat.
   De leeftijd van de records (`last_updated_hours_ago`) bepaalt de datum van de dagreeks.
5. `quota()` voor de melding in Prompts beheren (een fout daarin laat de run niet falen).
6. Claude leest de antwoorden die nog niet in de cache (`analysis`) staan (`services/analyze.py`);
   een fout of een ontbrekende sleutel laat de run niet falen (`data.analysis_state`).
7. `data` en `answers` met `services/compute.build_data` (met de vorige `history` voor de
   tijdlijn, de analyse en de domeinen in de Google top 10 uit het concurrentenoverzicht),
   daarna `history`: een regel voor deze run en de bijgewerkte dagreeks.
8. Het advies (`services/advice.py`) in `data.advice`: alleen een nieuwe Claude-aanroep als de
   samenvatting van de meting veranderd is (hash in `analysis.advice_input_hash`), anders het
   vorige advies. Heeft de taak te weinig tijd over, of lukt het niet, dan blijft het vorige advies.
9. Eén eind-UPDATE met `data`, `answers`, `history`, `analysis` en het opgetelde `ai_usage`
   (analyse plus advies).

Geen sleutels of klantgegevens in logregels en foutmeldingen.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from celery.exceptions import SoftTimeLimitExceeded
from celery.utils.log import get_task_logger

from app.db.models import CustomerAiVisibility as Row, CustomerCompetitorOverview, CustomerWebsite
from app.db.session import SessionLocal
from app.features.ai_visibility.schemas import ACTIVE_STATUSES
from app.features.ai_visibility.services import advice as advice_service
from app.features.ai_visibility.services import analyze as analyze_service
from app.features.ai_visibility.services import compute
from app.features.competitor_analysis.schemas import AiUsage
from app.features.customers.profile import CustomerProfile, parse_profile
from app.features.customers.rankings import host_of
from app.features.launch_checklist.services import prt_enrich
from app.services.proranktracker import client as prt
from app.services.proranktracker.client import ProRankTrackerServiceError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

# Tijdslimieten van de taak; het advies kijkt hoeveel tijd er nog over is.
SOFT_TIME_LIMIT = 540
TIME_LIMIT = 600
SAFETY_SECONDS = 30.0  # marge voor de eind-UPDATE na het advies

TIMEOUT_MESSAGE = "Het vernieuwen van de AI-zichtbaarheid duurde te lang en is afgebroken. Probeer het opnieuw."
GONE_MESSAGE = "De klant bestaat niet meer."
PRT_MESSAGE = "ProRankTracker-data niet opgehaald: {detail} Probeer het later opnieuw."
UNEXPECTED_MESSAGE = "Onverwacht antwoord van ProRankTracker. Probeer het later opnieuw."
INTERNAL_MESSAGE = ("Het vernieuwen van de AI-zichtbaarheid is gestopt door een interne fout ({detail}). "
                    "Probeer het opnieuw.")


class _Failed(Exception):
    """De run kan niet verder; de tekst is de melding voor de gebruiker."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- database ------------------------------------------------------------------------------


def _claim(customer_id: str) -> bool:
    """`pending` → `running` in één update; False als de rij niet (meer) op `pending` staat."""
    now = _now()
    with SessionLocal() as db:
        count = db.query(Row).filter(
            Row.customer_website_id == customer_id, Row.status == "pending",
        ).update({"status": "running", "started_at": now, "updated_at": now}, synchronize_session=False)
        db.commit()
        return count == 1


def _update(customer_id: str, **fields: Any) -> None:
    """Werk de rij bij (altijd `updated_at`), maar alleen zolang de run actief is."""
    fields["updated_at"] = _now()
    with SessionLocal() as db:
        db.query(Row).filter(
            Row.customer_website_id == customer_id, Row.status.in_(ACTIVE_STATUSES),
        ).update(fields, synchronize_session=False)
        db.commit()


def _finish(customer_id: str, usage: AiUsage | None, **fields: Any) -> None:
    """De eind-UPDATE (alleen zolang de run actief is). `usage` wordt opgeteld bij `ai_usage` zoals
    dat nu in de rij staat (de rij is vergrendeld, zodat een promptvoorstel tussendoor niet verloren gaat)."""
    fields["updated_at"] = _now()
    with SessionLocal() as db:
        query = db.query(Row).filter(Row.customer_website_id == customer_id, Row.status.in_(ACTIVE_STATUSES))
        if usage is not None:
            row = query.with_for_update().first()
            if row is None:
                return
            fields["ai_usage"] = analyze_service.total_usage(row.ai_usage, usage)
        query.update(fields, synchronize_session=False)
        db.commit()


def _heartbeat(customer_id: str) -> None:
    _update(customer_id)


def _fail(customer_id: str, message: str) -> None:
    try:
        _update(customer_id, status="failed", error_message=message[:1000])
    except Exception:  # noqa: BLE001 - laatste poging; niets meer aan te doen
        logger.exception("AI-zichtbaarheid %s: status 'failed' niet opgeslagen", customer_id)


@dataclass
class _Context:
    base_url: str
    brand: str
    own_domain: str
    history: Any
    analysis: Any = None
    topics: list[str] = field(default_factory=list)  # vaste lijst onderwerpen voor de analyse
    google_top10: set[str] | None = None
    profile: CustomerProfile = field(default_factory=CustomerProfile)
    advice: Any = None  # `data.advice` van de vorige geslaagde run
    advice_hash: str | None = None  # `analysis.advice_input_hash`


def _load(customer_id: str) -> _Context:
    with SessionLocal() as db:
        row = db.get(Row, customer_id)
        customer = db.get(CustomerWebsite, customer_id)
        if row is None or customer is None:
            raise _Failed(GONE_MESSAGE)
        base_url = str(customer.base_url or "")
        own_domain = host_of(base_url) or host_of(customer.domain)
        overview = db.get(CustomerCompetitorOverview, customer_id)
        profile = parse_profile(customer.profile)
        services = [s.name for s in profile.services if s.name]
        data = row.data if isinstance(row.data, dict) else {}
        analysis = row.analysis if isinstance(row.analysis, dict) else {}
        return _Context(
            base_url=base_url,
            brand=str(customer.name or ""),
            own_domain=own_domain,
            history=row.history,
            analysis=row.analysis,
            topics=analyze_service.topic_choices(row.suggestions, services, row.analysis),
            google_top10=compute.google_top10_domains(overview.raw if overview else None, own_domain),
            profile=profile,
            advice=data.get("advice"),
            advice_hash=str(analysis.get("advice_input_hash") or "") or None,
        )


# --- ophalen en berekenen (ook los van de database te gebruiken) -------------------------------


def _quota() -> dict[str, int] | None:
    try:
        return compute.quota_of(prt.quota())
    except ProRankTrackerServiceError as exc:
        logger.warning("AI-zichtbaarheid: quotum niet opgehaald (%s)", exc.code)
        return None


@dataclass
class Fetched:
    """Wat er uit ProRankTracker komt: `empty` (state not_configured / not_tracked) of de snapshot
    met de records per prompt."""

    empty: dict[str, Any] | None = None
    snapshot: dict[str, Any] = field(default_factory=dict)
    details: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    quota: dict[str, int] | None = None
    measured_hours_ago: float | None = None

    def build(self, *, brand: str, own_domain: str, history: Any = None, analysis: Any = None,
              google_top10: set[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        if self.empty is not None:
            return self.empty, {}
        return compute.build_data(self.snapshot, self.details, brand=brand, own_domain=own_domain, quota=self.quota,
                                  history=history, measured_hours_ago=self.measured_hours_ago, analysis=analysis,
                                  google_top10=google_top10)


def fetch(base_url: str, *, brand: str, own_domain: str, heartbeat: Callable[[], None] | None = None) -> Fetched:
    """Alles ophalen uit ProRankTracker voor één site. Gooit `_Failed` bij een fout van
    ProRankTracker (de vorige data blijft dan staan); zonder token of zonder tracking een `Fetched`
    met `empty` (state not_configured / not_tracked)."""
    beat = heartbeat or (lambda: None)
    if not prt.is_configured():
        return Fetched(empty=compute.empty_data("not_configured", brand=brand, own_domain=own_domain))
    try:
        overview = prt.visibility_report()
        urls = [u for u in overview.get("urls") or [] if isinstance(u, dict)]
        entry = prt_enrich.resolve_url(base_url, urls)
        if entry is None:
            return Fetched(empty=compute.empty_data("not_tracked", brand=brand, own_domain=own_domain, quota=_quota()))
        url_id = int(entry["url_id"])
        snapshot = prt_enrich.build_snapshot(entry, prt.visibility_report(url_id))
        beat()

        details: dict[int, list[dict[str, Any]]] = {}
        hours: list[float] = []
        for prompt in snapshot.get("prompts") or []:
            prompt_id, text = prompt["prompt_id"], str(prompt.get("prompt") or "")
            if not any(p.get("status") in prt_enrich.TRACKED_STATUSES for p in prompt["platforms"].values()):
                continue  # op geen enkel platform gevolgd: geen records nodig
            records = prt.prompt_records(url_id, text)
            details[prompt_id] = prt_enrich.parse_records(records, prompt_id, text, own_domain)
            hours.extend(compute.hours_ago(records))
            beat()
        quota = _quota()
    except ProRankTrackerServiceError as exc:
        if exc.code == "not_configured":
            return Fetched(empty=compute.empty_data("not_configured", brand=brand, own_domain=own_domain))
        raise _Failed(PRT_MESSAGE.format(detail=str(exc).rstrip(".") + ".")) from exc
    except (AttributeError, KeyError, TypeError, ValueError) as exc:  # onverwachte vorm van het antwoord
        raise _Failed(UNEXPECTED_MESSAGE) from exc

    return Fetched(snapshot=snapshot, details=details, quota=quota,
                   measured_hours_ago=statistics.median(hours) if hours else None)


def collect(
    base_url: str, *, brand: str, own_domain: str, heartbeat: Callable[[], None] | None = None,
    history: Any = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(`data`, `answers`) uit ProRankTracker voor één site, zonder Claude-analyse (zie `fetch`).
    `history` is de opgeslagen `history` (voor de tijdlijn)."""
    return fetch(base_url, brand=brand, own_domain=own_domain, heartbeat=heartbeat).build(
        brand=brand, own_domain=own_domain, history=history)


def collect_analyzed(
    base_url: str, *, brand: str, own_domain: str, heartbeat: Callable[[], None] | None = None,
    history: Any = None, analysis: Any = None, topics: list[str] | None = None,
    google_top10: set[str] | None = None, client: Any = None,
) -> tuple[dict[str, Any], dict[str, Any], analyze_service.AnalyzeResult | None]:
    """(`data`, `answers`, analyse) zoals `collect`, met de Claude-analyse van de nieuwe antwoorden
    (`analysis` = de opgeslagen cache). Zonder cijfers (not_configured / not_tracked) geen analyse
    (None; de cache blijft dan ongewijzigd). Ook los van de database te gebruiken (proefscripts)."""
    fetched = fetch(base_url, brand=brand, own_domain=own_domain, heartbeat=heartbeat)
    if fetched.empty is not None:
        data, answers = fetched.build(brand=brand, own_domain=own_domain, history=history)
        return data, answers, None
    _, answers = fetched.build(brand=brand, own_domain=own_domain, history=history)
    result = analyze_service.analyze(answers, analysis, brand=brand, own_domain=own_domain, topics=topics,
                                     heartbeat=heartbeat, client=client)
    data, answers = fetched.build(brand=brand, own_domain=own_domain, history=history, analysis=result.analysis,
                                  google_top10=google_top10)
    return data, answers, result


# --- de taak -------------------------------------------------------------------------------


def _sum_usage(a: AiUsage | None, b: AiUsage | None) -> AiUsage | None:
    if a is None or b is None:
        return a or b
    return AiUsage(calls=a.calls + b.calls, input_tokens=a.input_tokens + b.input_tokens,
                   output_tokens=a.output_tokens + b.output_tokens, cost_usd=round(a.cost_usd + b.cost_usd, 6))


def _run(customer_id: str, started: float | None = None) -> None:
    """`started` is `time.monotonic()` bij de start van de taak (voor de tijd die het advies nog heeft)."""
    started = time.monotonic() if started is None else started
    ctx = _load(customer_id)
    data, answers, result = collect_analyzed(
        ctx.base_url, brand=ctx.brand, own_domain=ctx.own_domain, heartbeat=lambda: _heartbeat(customer_id),
        history=ctx.history, analysis=ctx.analysis, topics=ctx.topics, google_top10=ctx.google_top10,
    )
    history = compute.merge_history(ctx.history, compute.history_entry(data), daily=data.get("daily"))
    fields: dict[str, Any] = {"status": "completed", "data": data, "answers": answers, "history": history,
                              "completed_at": _now(), "error_message": None}
    usage = None
    if result is not None:
        _heartbeat(customer_id)
        seconds_left = SOFT_TIME_LIMIT - (time.monotonic() - started) - SAFETY_SECONDS
        advice = advice_service.make_advice(data, answers, ctx.profile, previous=ctx.advice,
                                            previous_hash=ctx.advice_hash, seconds_left=seconds_left)
        advice.apply(data)
        fields["analysis"] = {**result.analysis, "advice_input_hash": advice.input_hash}
        usage = _sum_usage(result.usage, advice.usage)
    _finish(customer_id, usage, **fields)


@celery_app.task(
    bind=True,
    name="app.worker.tasks.run_ai_visibility_task",
    soft_time_limit=SOFT_TIME_LIMIT,
    time_limit=TIME_LIMIT,
)
def run_ai_visibility_task(self, customer_id: str) -> str:
    """Vernieuwt de AI-zichtbaarheid van één klant (zie de module-docstring)."""
    started = time.monotonic()
    if not _claim(customer_id):
        logger.info("AI-zichtbaarheid %s niet gestart: niet gevonden of niet meer 'pending'.", customer_id)
        return customer_id
    try:
        _run(customer_id, started)
    except SoftTimeLimitExceeded:
        logger.warning("AI-zichtbaarheid %s: tijdslimiet bereikt.", customer_id)
        _fail(customer_id, TIMEOUT_MESSAGE)
    except _Failed as exc:
        logger.warning("AI-zichtbaarheid %s mislukt: %s", customer_id, exc)
        _fail(customer_id, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.exception("AI-zichtbaarheid %s onverwacht mislukt", customer_id)
        _fail(customer_id, INTERNAL_MESSAGE.format(detail=type(exc).__name__))
    return customer_id
