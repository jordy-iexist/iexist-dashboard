import re
import uuid

from celery.utils.log import get_task_logger

from app.db.models import Job, LandingPage, LandingPageGenerationSettings, LandingPageRow, LandingPageUpload
from app.db.session import SessionLocal
from app.features.customers.services import (
    CUSTOMER_WEBSITE_META_FIELD,
    resolve_customer_website_id,
)
from app.features.landing_pages.services.generation.csv import (
    build_landing_page_prompt,
    normalize_landing_page_prompt_template,
)
from app.features.landing_pages.services.generation.claude import (
    LandingPageOutputValidationError,
    effective_landing_page_max_output_tokens,
    effective_landing_page_reasoning_effort,
    generate_landing_page,
    validate_landing_page_output,
    LandingPageGenerationResult,
)
from app.services.anthropic import AnthropicServiceError
from app.worker._common import PermanentTaskError
from app.worker.celery_app import celery_app

logger = get_task_logger(__name__)

# Claude-fouten die een herhaling niet oplost (geen/ongeldige sleutel, geen toegang).
# rate_limited/timeout/connection_error mogen wel opnieuw.
NON_RETRYABLE_CLAUDE_CODES = frozenset({"not_configured", "unauthorized", "forbidden"})


def _parse_requested_length(row_data: dict) -> int | None:
    raw_length = str(row_data.get("lengte", "") or "").strip()
    if not raw_length:
        return None
    match = re.search(r"\d[\d.,]*", raw_length)
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group(0))
    return int(digits) if digits else None


@celery_app.task(
    bind=True,
    name="app.worker.tasks.generate_landing_page_task",
    autoretry_for=(Exception,),
    dont_autoretry_for=(PermanentTaskError,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_kwargs={"max_retries": 3},
)
def generate_landing_page_task(self, job_id: str):
    """Generate a landing page for a specific job."""
    upload_id = ""
    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            raise PermanentTaskError(f"Job {job_id} niet gevonden.")

        if str(job.status or "").lower() == "canceled":
            logger.info("Job %s was canceled before start, skipping.", job_id)
            return

        landing_page_row = (
            db.query(LandingPageRow)
            .filter(LandingPageRow.id == job.landing_page_row_id)
            .first()
            if job.landing_page_row_id
            else None
        )
        if not landing_page_row:
            raise PermanentTaskError(f"Landingspagina rij voor job {job_id} niet gevonden.")

        row_data = landing_page_row.data
        if not isinstance(row_data, dict):
            raise PermanentTaskError(f"Landingspagina data voor job {job_id} is ongeldig.")

        upload_id = str(landing_page_row.upload_id or "").strip()
        if not upload_id:
            raise PermanentTaskError(f"Upload id ontbreekt voor job {job_id}.")

        upload = db.query(LandingPageUpload).filter(LandingPageUpload.id == upload_id).first()
        template = upload.template if upload else ""
        prompt_template = normalize_landing_page_prompt_template(template)

        created_by = str(job.created_by or "").strip() or None
        if not created_by:
            created_by = str(getattr(upload, "created_by", "") or "").strip() or None
        if not created_by:
            raise PermanentTaskError(f"Gebruiker ontbreekt voor landingspagina generatie job {job_id}.")

        job.status = "processing"
        db.commit()

        user_gen_settings: LandingPageGenerationSettings | None = (
            db.query(LandingPageGenerationSettings)
            .filter(LandingPageGenerationSettings.user_id == created_by)
            .first()
            if created_by
            else None
        )

        prompt = build_landing_page_prompt(row_data, prompt_template)
        effective_reasoning_effort = effective_landing_page_reasoning_effort(
            user_gen_settings.reasoning_effort if user_gen_settings else None
        )
        effective_max_output_tokens = effective_landing_page_max_output_tokens(
            user_gen_settings.max_output_tokens if user_gen_settings else None
        )
        requested_length = _parse_requested_length(row_data)
        db.refresh(job)
        if str(job.status or "").lower() == "canceled":
            logger.info("Job %s was canceled before Claude call, skipping.", job_id)
            return
        logger.info(
            "Generating landing page for job %s with reasoning_effort=%s max_output_tokens=%s",
            job_id,
            effective_reasoning_effort,
            effective_max_output_tokens,
        )
        try:
            generation_result: LandingPageGenerationResult = generate_landing_page(
                prompt,
                system_prompt=user_gen_settings.system_prompt if user_gen_settings else None,
                reasoning_effort=effective_reasoning_effort,
                max_output_tokens=effective_max_output_tokens,
            )
        except AnthropicServiceError as claude_exc:
            if claude_exc.code in NON_RETRYABLE_CLAUDE_CODES:
                raise PermanentTaskError(claude_exc.message) from claude_exc
            raise
        raw_content = generation_result.text
        logger.info(
            "Landing page generated for job %s: attempts=%s was_continued=%s",
            job_id,
            generation_result.attempts,
            generation_result.was_continued,
        )
        try:
            meta_title, meta_description, slug, body_markdown = validate_landing_page_output(
                raw_content,
                requested_length=requested_length,
            )
        except LandingPageOutputValidationError as exc:
            logger.error(
                "Landing page validation failed for job %s: %s chars=%s words=%s",
                job_id,
                exc,
                len(raw_content),
                len(raw_content.split()),
            )
            raise
        logger.info(
            "Validated landing page output for job %s: chars=%s words=%s",
            job_id,
            len(raw_content),
            len(body_markdown.split()),
        )

        # Cancel kan tijdens de (lange) Claude-call binnengekomen zijn:
        # niets opslaan als de job inmiddels geannuleerd is.
        db.refresh(job)
        if str(job.status or "").lower() == "canceled":
            logger.info("Job %s was canceled during Claude call, discarding result.", job_id)
            return

        landing_page_id = str(uuid.uuid4())
        # Her-valideren: de klant kan verwijderd zijn tussen upload en afronding.
        customer_website_id = resolve_customer_website_id(
            db, row_data.get(CUSTOMER_WEBSITE_META_FIELD)
        )
        new_landing_page = LandingPage(
            id=landing_page_id,
            job_id=job_id,
            content=body_markdown,
            meta_title=meta_title,
            meta_description=meta_description,
            slug=slug,
            created_by=created_by,
            customer_website_id=customer_website_id,
        )
        db.add(new_landing_page)
        db.commit()

        job.status = "completed"
        db.commit()

        logger.info("Successfully generated landing page for job %s", job_id)
    except Exception as exc:
        logger.error("Failed to generate landing page for job %s: %s", job_id, exc)
        retries = int(getattr(self.request, "retries", 0) or 0)
        max_retries = int(getattr(self, "max_retries", 0) or 0)
        will_retry = not isinstance(exc, PermanentTaskError) and retries < max_retries
        try:
            db.rollback()
            job_err = db.query(Job).filter(Job.id == job_id).first()
            if job_err and str(job_err.status or "").lower() != "canceled":
                job_err.status = "pending" if will_retry else "failed"
                job_err.error = str(exc)[:2000]
                db.commit()
        except Exception as status_exc:
            logger.error(
                "Kon jobstatus niet bijwerken voor job %s na fout: %s",
                job_id,
                status_exc,
            )
        raise
    finally:
        db.close()
