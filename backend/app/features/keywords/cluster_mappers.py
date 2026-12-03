"""Rij van `customer_keyword_clusters` omzetten naar `ClustersOverview`.

Pure functies. De weergave komt uit `cluster_compute.build_view(data, resolved, tasks)`: de
keuzes van de specialist (opgelost, taak) worden daar op de ruwe run-uitkomst toegepast. Tijdens
een run (`pending`/`running`) en na een mislukte run staat `data` van de vorige geslaagde run nog
in de rij, zodat het scherm niet leeg wordt. Een lege of ongeldige `data`, of data van een andere
`RAW_VERSION` (van vóór de indeling op onderwerp), geldt als afwezig: het scherm vraagt dan om
opnieuw te berekenen.
"""
from __future__ import annotations

import logging
from typing import Any

from pydantic import ValidationError

from app.core.config import settings
from app.db.models import CustomerKeywordClusters
from app.features.competitor_analysis.mappers import _choice
from app.features.keywords.cluster_schemas import ClustersOverview, ClustersStatus
from app.features.keywords.services.cluster_compute import RAW_VERSION, build_view, empty_view
from app.features.launch_checklist.services.scan_recovery import as_utc

logger = logging.getLogger(__name__)

__all__ = ["resolved_of", "tasks_of", "to_overview"]


def resolved_of(row: CustomerKeywordClusters | None) -> list[str]:
    """De opgeloste issue-sleutels (verdraagzaam voor een lege of ongeldige kolom)."""
    value = row.resolved if row is not None else None
    return [str(k) for k in value if k] if isinstance(value, list) else []


def tasks_of(row: CustomerKeywordClusters | None) -> dict[str, str]:
    """issue_key → id van de WorkItem-kaart (verdraagzaam voor een lege of ongeldige kolom)."""
    value = row.tasks if row is not None else None
    return {str(k): str(v) for k, v in value.items() if k and v} if isinstance(value, dict) else {}


def _has_data(row: CustomerKeywordClusters | None) -> bool:
    return (row is not None and isinstance(row.data, dict) and row.data.get("version") == RAW_VERSION
            and isinstance(row.data.get("clusters"), list))


def to_overview(row: CustomerKeywordClusters | None) -> ClustersOverview:
    """Het antwoord voor één klant; geen rij = `none` met lege lijsten."""
    status: ClustersStatus = "none" if row is None else (_choice(row.status, ClustersStatus) or "failed")
    has_data = _has_data(row)
    head: dict[str, Any] = {
        "status": status,
        "error_message": row.error_message if row is not None else None,
        "started_at": as_utc(row.started_at) if row is not None else None,
        "completed_at": as_utc(row.completed_at) if row is not None else None,
        "ahrefs_units": int(row.ahrefs_units or 0) if has_data else None,
        "max_units": settings.ahrefs_clusters_max_units,
    }
    view = build_view(row.data if has_data else None, resolved_of(row), tasks_of(row))
    try:
        return ClustersOverview.model_validate({**head, **view})
    except ValidationError:
        # Ruwe data in een onverwachte vorm (bijv. van een oudere versie): toon geen resultaat
        # in plaats van een 500.
        logger.warning("Clusters %s: opgeslagen data past niet in het contract",
                       row.customer_website_id if row is not None else "-", exc_info=True)
        return ClustersOverview.model_validate({**head, **empty_view(), "ahrefs_units": None})
