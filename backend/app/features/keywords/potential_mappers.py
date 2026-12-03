"""Rij van `customer_keyword_potential` + PRT, Search Console, Ahrefs, kansen en de CTR-curve →
`KeywordPotentialOverview`.

Pure functies (op `ahrefs.is_configured()` na). De Ahrefs-stand komt uit dezelfde rij
(`ahrefs_*`), zie `services/potential_collect.py`. De aannames en eigen doelen/uren komen uit de rij (verdraagzaam voor lege of
ongeldige JSON: een ongeldige waarde geldt als niet ingesteld); de rest wordt bij het lezen
berekend met `services/potential_compute.py`. Zonder eigen keuze volgt de soort klant het
webshop-vinkje uit het klantprofiel (leeg of uit = "leads").
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Sequence

from app.db.models import CustomerKeywordPotential, CustomerWebsite
from app.features.customers.rankings import STATE_MESSAGES as PRT_STATE_MESSAGES
from app.features.keywords.mappers import customer_domain
from app.features.keywords.potential_schemas import (
    CLIENT_VALUE_MAX,
    DEFAULT_CTR_MODE,
    DEFAULT_LEAD_TO_CLIENT,
    DEFAULT_VISIT_TO_LEAD,
    AssumptionSources,
    AssumptionsOut,
    CurveInfo,
    KeywordPotentialOverview,
    PotentialRow,
    SourceState,
    SourceStates,
    Totals,
)
from app.features.keywords.services import potential_collect, potential_compute

NO_VALUE_MESSAGE = ("Vul de waarde van een nieuwe klant in bij de aannames om het potentieel in euro's "
                    "te zien.")
NO_VALUE_MESSAGE_WEBSHOP = "Vul de gemiddelde orderwaarde in bij de aannames om het potentieel in euro's te zien."
NO_PRT_MESSAGES: dict[str, str] = {
    **PRT_STATE_MESSAGES,
    "error": "De posities konden niet worden opgehaald uit ProRankTracker. Probeer het later opnieuw.",
}
PRT_STATES = ("ok", "not_configured", "not_tracked", "error")


def _fraction(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= 1 else None


def _money(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value <= CLIENT_VALUE_MAX else None


def stored_assumptions(row: CustomerKeywordPotential | None) -> dict[str, Any]:
    """Alleen de geldige, zelf ingestelde aannames uit de rij."""
    raw = row.assumptions if row is not None and isinstance(row.assumptions, Mapping) else {}
    out: dict[str, Any] = {}
    for name in ("visit_to_lead", "lead_to_client"):
        value = _fraction(raw.get(name))
        if value is not None:
            out[name] = value
    value = _money(raw.get("client_value_eur"))
    if value is not None:
        out["client_value_eur"] = value
    if raw.get("ctr_mode") in ("own", "standard"):
        out["ctr_mode"] = raw["ctr_mode"]
    if raw.get("business_model") in ("leads", "webshop"):
        out["business_model"] = raw["business_model"]
    return out


def profile_business_model(customer: CustomerWebsite | None) -> str:
    """De soort klant uit het klantprofiel: "webshop" met het webshop-vinkje, anders "leads"."""
    return "webshop" if customer is not None and customer.launch_is_webshop else "leads"


def no_value_message(business_model: str) -> str:
    return NO_VALUE_MESSAGE_WEBSHOP if business_model == "webshop" else NO_VALUE_MESSAGE


def assumptions_of(row: CustomerKeywordPotential | None,
                   customer: CustomerWebsite | None = None) -> AssumptionsOut:
    """De aannames zoals gebruikt, met per aanname de bron ("default"/"profile" of "custom")."""
    stored = stored_assumptions(row)
    return AssumptionsOut(
        visit_to_lead=stored.get("visit_to_lead", DEFAULT_VISIT_TO_LEAD),
        lead_to_client=stored.get("lead_to_client", DEFAULT_LEAD_TO_CLIENT),
        client_value_eur=stored.get("client_value_eur"),
        ctr_mode=stored.get("ctr_mode", DEFAULT_CTR_MODE),
        business_model=stored.get("business_model", profile_business_model(customer)),
        sources=AssumptionSources(**{name: "custom" for name in stored}),
    )


def overrides_of(row: CustomerKeywordPotential | None) -> dict[str, dict[str, Any]]:
    """`{keyword_key: {target?, hours?}}`; lege of ongeldige regels vallen weg."""
    raw = row.overrides if row is not None and isinstance(row.overrides, Mapping) else {}
    out: dict[str, dict[str, Any]] = {}
    for key, value in raw.items():
        clean = potential_compute.clean_override(value)
        if clean:
            out[str(key)] = clean
    return out


def _count(items: Sequence[PotentialRow], source: str) -> int:
    return sum(1 for item in items if source in item.sources)


def source_states(
    customer: CustomerWebsite,
    row: CustomerKeywordPotential | None,
    items: Sequence[PotentialRow],
    prt_state: str,
    prt_message: str | None,
    gsc: Mapping[str, Any],
    opportunities_state: str,
) -> SourceStates:
    """Per bron de toestand, een melding en het aantal rijen met die bron."""
    ahrefs_state, ahrefs_message, _rows = potential_collect.ahrefs_state(row, customer)
    has_ahrefs = row is not None and ahrefs_state == "ok"
    return SourceStates(
        prt=SourceState(state=prt_state, message=prt_message, keywords=_count(items, "prt")),
        gsc=SourceState(state=gsc.get("state") or "error", message=gsc.get("message"), keywords=_count(items, "gsc")),
        ahrefs=SourceState(state=ahrefs_state, message=ahrefs_message, keywords=_count(items, "ahrefs")),
        opportunities=SourceState(
            state=opportunities_state,
            message=potential_collect.OPPORTUNITIES_NONE_MESSAGE if opportunities_state == "none" else None,
            keywords=_count(items, "opportunity"),
        ),
        ahrefs_fetched_at=row.ahrefs_fetched_at if has_ahrefs else None,
        ahrefs_units=int(row.ahrefs_units or 0) if has_ahrefs else 0,
    )


NO_GSC: dict[str, Any] = {"state": "not_configured", "message": None, "queries": []}


def to_overview(
    customer: CustomerWebsite,
    row: CustomerKeywordPotential | None,
    prt: tuple[str, list[dict[str, Any]], str | None],
    curve: Mapping[str, Any],
    *,
    gsc: Mapping[str, Any] | None = None,
    opportunities: tuple[str, list[dict[str, Any]]] = ("none", []),
    fetched_at: datetime | None = None,
) -> KeywordPotentialOverview:
    """Het antwoord van GET en de PATCH-endpoints.

    `gsc` zoals `potential_collect.gsc_queries`; `opportunities` = `(state, new_page-kansen)`.
    De Ahrefs-rijen komen uit `row`.
    """
    assumptions = assumptions_of(row, customer)
    curve_info = CurveInfo.model_validate(dict(curve))
    prt_state, prt_rows, prt_message = prt
    if prt_state not in PRT_STATES:
        prt_state = "error"
    gsc = gsc if gsc is not None else NO_GSC
    has_value = assumptions.client_value_eur is not None
    overview = KeywordPotentialOverview(
        customer_domain=customer_domain(customer),
        prt_state=prt_state,
        prt_message=None if prt_state == "ok" else (prt_message or NO_PRT_MESSAGES.get(prt_state)),
        has_value=has_value,
        value_message=None if has_value else no_value_message(assumptions.business_model),
        assumptions=assumptions,
        curve=curve_info,
        fetched_at=fetched_at,
    )
    prt_usable = prt_rows if prt_state == "ok" else []
    if prt_state == "ok" and not potential_compute.merge_prt(prt_usable):
        # Wel gevolgd, maar geen bruikbare zoekwoorden.
        overview.prt_state = "not_tracked"
        overview.prt_message = NO_PRT_MESSAGES["not_tracked"]

    _ahrefs_state, _ahrefs_message, ahrefs_rows = potential_collect.ahrefs_state(row, customer)
    gsc_queries = list(gsc.get("queries") or []) if gsc.get("state") == "ok" else []
    is_brand = potential_collect.brand_check(customer, dict(gsc), ahrefs_rows)
    opportunities_state, new_pages = opportunities
    merged = potential_compute.merge_sources(prt_usable, gsc_queries, ahrefs_rows, new_pages, is_brand=is_brand)
    items = potential_compute.calculate(merged, curve_info.values, assumptions, overrides_of(row))
    overview.source_states = source_states(customer, row, items, overview.prt_state, overview.prt_message, gsc,
                                           opportunities_state)
    if not items:
        overview.state = "no_prt"
        overview.totals = Totals()
        return overview
    overview.rows = items
    overview.pages = potential_compute.pages(items)
    overview.totals = potential_compute.totals(items)
    overview.kpis = potential_compute.kpis(items)
    overview.example = potential_compute.example(items, assumptions)
    return overview
