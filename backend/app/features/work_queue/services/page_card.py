"""De open paginakaart "Content verbeteren /pad" van één pagina in de werkvoorraad.

Gedeeld door de contentpagina (fase 3, `launch_checklist/content_page_router.py`) en
`GET /api/work-queue/page-card` (Aanpassingen en contentpagina: "Voorstel maken"). Een
paginakaart is een `WorkItem` met bron `site_changes` en `group_key == url_key(url)`; per klant
en groep is er hooguit één open kaart (unieke sleutel op `active_key`).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.models import WorkItem
from app.features.launch_checklist.services.discovery import url_key
from app.features.work_queue.services.sources_site_changes import site_changes_adapter
from app.features.work_queue.services.sync import apply_groups
from app.features.work_queue.services.types import ACTIVE_STATUSES, SOURCE_SITE_CHANGES

logger = logging.getLogger(__name__)


def _find(db: Session, customer_id: str, ukey: str) -> WorkItem | None:
    return (
        db.query(WorkItem)
        .filter(
            WorkItem.customer_website_id == customer_id,
            WorkItem.source == SOURCE_SITE_CHANGES,
            WorkItem.group_key == ukey,
            WorkItem.status.in_(ACTIVE_STATUSES),
        )
        .first()
    )


def find_page_card(db: Session, customer_id: str, url: str) -> WorkItem | None:
    """De open paginakaart van deze pagina, of None.

    Staat er nog geen kaart (het bord is sinds de scan niet geopend), dan wordt alleen de bron
    Aanpassingen van deze klant gesynchroniseerd, zoals `GET /work-queue/board` dat doet, en
    gecommit. Een fout daarbij wordt teruggedraaid en gelogd; dan is er geen kaart (None).
    """
    if not (url or "").strip():
        return None
    ukey = url_key(url.strip())
    found = _find(db, customer_id, ukey)
    if found is not None:
        return found
    try:
        groups = site_changes_adapter.collect(db, {customer_id})
        if not any(group.group_key == ukey for group in groups):
            return None
        apply_groups(db, groups, sources={SOURCE_SITE_CHANGES}, customer_ids={customer_id},
                     now=datetime.now(timezone.utc))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Paginakaart in de werkvoorraad bijwerken mislukt")
        return None
    return _find(db, customer_id, ukey)
