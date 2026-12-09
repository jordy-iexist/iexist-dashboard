"""De Search Console-property van een klant voor het maandrapport.

Gedeeld door de tegel Bezoekers uit Google (`collect._clicks`) en de klikken per zoekwoord en
per maand (`positions.py`). Gooit geen fouten van Search Console: een mislukte bepaling geeft
een `Metric` met de toestand en de melding.
"""
from __future__ import annotations

from typing import Any

from app.db.models import CustomerWebsite
from app.features.customers.search_console_insights import STATE_MESSAGES as GSC_MESSAGES
from app.features.launch_checklist.services.gsc_enrich import resolve_property
from app.features.monthly_report.schemas import Metric
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError


def gsc_failed(exc: SearchConsoleServiceError, **extra: Any) -> Metric:
    """Tegel bij een fout van Search Console; alleen bekende codes krijgen een eigen toestand."""
    if exc.code in ("not_configured", "token_expired"):
        return Metric(state=exc.code, message=GSC_MESSAGES[exc.code], **extra)
    return Metric(state="error", message=str(exc)[:500], **extra)


def gsc_property(customer: CustomerWebsite) -> tuple[str | None, str | None, Metric | None]:
    """`(property, bron, None)`, of `(None, None, tegel)` als er geen property te bepalen is.

    Bron is "manual" (gekozen bij de klant) of "auto" (gevonden in de lijst van het account).
    """
    if not gsc.is_configured():
        return None, None, Metric(state="not_configured", message=GSC_MESSAGES["not_configured"])
    try:
        sites = gsc_sites.cached_sites()
    except SearchConsoleServiceError as exc:
        return None, None, gsc_failed(exc)
    site_url, source = resolve_property(customer.gsc_property, str(customer.base_url or ""), sites)
    if not site_url:
        return None, None, Metric(state="no_property", message=GSC_MESSAGES["no_property"])
    return site_url, source, None


__all__ = ["gsc_failed", "gsc_property"]
