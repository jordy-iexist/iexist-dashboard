"""Een content brief aanmaken en inplannen: gedeeld door de router en de analyse-worker.

- `create_and_enqueue_brief`: starten, of na `failed` hervatten vanaf de mislukte stap (staat
  de brief er al, dan alleen het concept). Gebruikt door `POST …/brief` en door de
  concurrentieanalyse met `auto_brief` (Zoekwoorden › Zoekwoordkansen, "Briefs maken").
- `enqueue_brief`: de taak inplannen; lukt dat niet, dan `failed` met een melding. Ook
  gebruikt door de router voor "Tekst opnieuw schrijven" (`concept_only`) en "Brief opnieuw
  maken" (`rebuild`: nieuwe brief én nieuwe tekst, ook als er al een brief staat).
- `recover_stale_brief`: een actieve brief zonder levensteken op `failed` zetten.

Gooit `BriefStartError` met een `code` uit `MESSAGES`; de router vertaalt die naar een
HTTP-code, de worker naar een waarschuwing. Commit zelf (zoals de router altijd deed). Geen
logregels op foutniveau: de aanroeper beslist wat een fout is.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import CompetitorAnalysis, CompetitorAnalysisKeyword, ContentBrief as ContentBriefRow
from app.features.competitor_analysis.schemas import ACTIVE_BRIEF_STATUSES
from app.features.launch_checklist.services.scan_recovery import is_older_than
from app.services.anthropic import client as anthropic_client

# De taak heeft een harde limiet van 10 minuten; daarna loopt er zeker niets meer.
STALE_BRIEF_AFTER = timedelta(minutes=15)

MESSAGES: dict[str, str] = {
    "customer": "Klant niet gevonden.",
    "analysis": "Analyse niet gevonden.",
    "keyword": "Zoekwoord niet gevonden in deze analyse.",
    "no_brief": "Er is nog geen content brief voor dit zoekwoord.",
    "not_completed": "Dit zoekwoord is nog niet klaar in de analyse; een content brief kan pas daarna.",
    "not_configured": "Claude is niet gekoppeld: ANTHROPIC_API_KEY ontbreekt in de backend-configuratie.",
    "running": "Er wordt al aan deze content brief geschreven. Wacht tot die klaar is.",
    "exists": "De content brief voor dit zoekwoord bestaat al. Gebruik \"Brief opnieuw maken\" voor een nieuwe "
              "brief, of \"Tekst opnieuw schrijven\" voor alleen een nieuwe concepttekst.",
    "concept_without_brief": "Er is nog geen brief om een concept op te baseren; maak eerst de content brief.",
    "not_queued": "De content brief kon niet worden ingepland: de takenwachtrij is niet bereikbaar. "
                  "Probeer het later opnieuw.",
    "stale": "Het schrijven is onderbroken (bijvoorbeeld door een herstart van de server). Probeer het opnieuw.",
}


class BriefStartError(Exception):
    """Starten kan niet; `code` is een sleutel uit `MESSAGES`."""

    def __init__(self, code: str):
        super().__init__(MESSAGES[code])
        self.code = code
        self.message = MESSAGES[code]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def find_brief(db: Session, keyword_id: str) -> ContentBriefRow | None:
    return db.query(ContentBriefRow).filter(ContentBriefRow.keyword_id == keyword_id).first()


def recover_stale_brief(db: Session, row: ContentBriefRow, *, now: datetime | None = None) -> bool:
    """Zet een actieve brief zonder levensteken (ouder dan `STALE_BRIEF_AFTER`) op `failed`."""
    if row.status not in ACTIVE_BRIEF_STATUSES or not is_older_than(row.updated_at, STALE_BRIEF_AFTER, now=now):
        return False
    row.status = "failed"
    row.error_message = MESSAGES["stale"]
    row.updated_at = now or _now()
    db.commit()
    return True


def restart_brief(db: Session, row: ContentBriefRow) -> None:
    row.status = "pending"
    row.error_message = None
    row.updated_at = _now()
    db.commit()


def enqueue_brief(db: Session, row: ContentBriefRow, *, concept_only: bool, rebuild: bool = False) -> None:
    """Plan de taak in; lukt dat niet, dan `failed` met een melding en `BriefStartError("not_queued")`
    (met de oorspronkelijke fout als `__cause__`).

    `rebuild` gaat alleen mee als hij waar is: zo blijft het bericht voor de gewone gevallen
    gelijk aan dat van vóór deze optie.
    """
    from app.worker.tasks import run_content_brief_task  # voorkom circulaire import

    options = {"concept_only": concept_only, **({"rebuild": True} if rebuild else {})}
    try:
        run_content_brief_task.delay(row.id, **options)
    except Exception as exc:  # noqa: BLE001 - bijv. Redis niet bereikbaar
        row.status = "failed"
        row.error_message = MESSAGES["not_queued"]
        row.updated_at = _now()
        db.commit()
        raise BriefStartError("not_queued") from exc


def create_and_enqueue_brief(
    db: Session,
    analysis: CompetitorAnalysis,
    keyword: CompetitorAnalysisKeyword,
    user_id: str,
) -> ContentBriefRow:
    """Start de brief van één zoekwoord (of hervat na `failed`) en plan de taak in.

    Volgorde van controleren (zoals het endpoint altijd deed): zoekwoord nog niet klaar
    (`not_completed`) → Claude niet ingesteld (`not_configured`) → een lopende brief
    (`running`) of een afgeronde (`exists`) → inplannen (`not_queued`).
    """
    if keyword.status != "completed":
        raise BriefStartError("not_completed")
    if not anthropic_client.is_configured():
        raise BriefStartError("not_configured")

    row = find_brief(db, keyword.id)
    if row is not None:
        recover_stale_brief(db, row)
        if row.status in ACTIVE_BRIEF_STATUSES:
            raise BriefStartError("running")
        if row.status != "failed":
            raise BriefStartError("exists")
        restart_brief(db, row)
    else:
        now = _now()
        row = ContentBriefRow(
            id=str(uuid.uuid4()),
            keyword_id=keyword.id,
            analysis_id=analysis.id,
            customer_website_id=analysis.customer_website_id,
            status="pending",
            created_by=user_id,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError as exc:  # tegelijk gestart: de andere aanvraag won
            db.rollback()
            raise BriefStartError("running") from exc

    enqueue_brief(db, row, concept_only=row.brief is not None)
    return row
