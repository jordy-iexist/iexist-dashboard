"""Metatitel en -omschrijving per pagina via Claude (`parse_structured`).

Het model staat bureaubreed op Instellingen › Bureau › AI-modellen (functie `seo_meta`).
"""
from typing import Any

from pydantic import BaseModel, Field

from app.features.seo_meta.services.types import MetaSuggestion
from app.services.ai_models import resolve_model
from app.services.anthropic import parse_structured

SYSTEM_PROMPT = (
    "Je bent een senior SEO-copywriter. "
    "Schrijf heldere, natuurlijke en klikwaardige metadata in het Nederlands."
)

# Korte taak: weinig denkwerk. De denkruimte telt mee in max_tokens.
SEO_META_EFFORT = "low"
SEO_META_MAX_TOKENS = 4000


class MetaSuggestionOutput(BaseModel):
    """Antwoord van Claude; dezelfde sleutels als het oude JSON-contract (`title`, `description`)."""

    title: str = Field(description="De voorgestelde meta title (alleen de tekst).")
    description: str = Field(description="De voorgestelde meta description (alleen de tekst).")


def _normalize_text(value: object) -> str:
    return " ".join(str(value or "").strip().split())


def _trim_to_limit(value: str, max_chars: int) -> str:
    normalized = _normalize_text(value)
    if len(normalized) <= max_chars:
        return normalized
    trimmed = normalized[:max_chars].rstrip()
    if " " in trimmed:
        trimmed = trimmed.rsplit(" ", 1)[0].strip()
    return trimmed


def _fallback_title(*, current_title: str | None, h1: str | None, path: str) -> str:
    for candidate in [current_title, h1]:
        normalized = _normalize_text(candidate)
        if normalized:
            return normalized

    slug = path.strip("/").split("/")[-1]
    if slug:
        return slug.replace("-", " ").replace("_", " ").strip().title()
    return "Pagina"


def _fallback_description(
    *,
    current_description: str | None,
    content_excerpt: str | None,
    fallback_title: str,
) -> str:
    for candidate in [current_description, content_excerpt]:
        normalized = _normalize_text(candidate)
        if normalized:
            return normalized
    return f"Informatie over {fallback_title}."


def generate_meta_suggestion(
    *,
    title_max_chars: int,
    description_max_chars: int,
    page_url: str,
    path: str,
    current_title: str | None,
    current_description: str | None,
    h1: str | None,
    content_excerpt: str | None,
    model: str | None = None,
    client: Any = None,
) -> MetaSuggestion:
    """Vraag Claude om een title en description; daarna terugval en inkorten tot de limieten.

    `model`: None = `resolve_model("seo_meta")`. `client` is alleen voor tests. Gooit
    `AnthropicServiceError` bij een API-fout of een onbruikbaar antwoord.
    """
    prompt = (
        "Genereer een SEO meta title en meta description.\n"
        f"- Doel URL: {page_url}\n"
        f"- Pad: {path}\n"
        f"- Huidige title: {current_title or '(leeg)'}\n"
        f"- Huidige description: {current_description or '(leeg)'}\n"
        f"- Eerste H1: {h1 or '(geen)'}\n"
        f"- Content samenvatting: {content_excerpt or '(geen)'}\n"
        f"- Lengte title: maximaal {title_max_chars} tekens\n"
        f"- Lengte description: maximaal {description_max_chars} tekens\n"
        "- Vermijd clickbait en onwaarheden."
    )

    result = parse_structured(
        system=SYSTEM_PROMPT,
        prompt=prompt,
        output_model=MetaSuggestionOutput,
        effort=SEO_META_EFFORT,
        max_tokens=SEO_META_MAX_TOKENS,
        model=model or resolve_model("seo_meta"),
        client=client,
    )
    parsed = result.parsed

    raw_title = _normalize_text(parsed.title)
    raw_description = _normalize_text(parsed.description)

    if not raw_title:
        raw_title = _fallback_title(
            current_title=current_title,
            h1=h1,
            path=path,
        )
    if not raw_description:
        raw_description = _fallback_description(
            current_description=current_description,
            content_excerpt=content_excerpt,
            fallback_title=raw_title,
        )

    final_title = _trim_to_limit(raw_title, title_max_chars)
    final_description = _trim_to_limit(raw_description, description_max_chars)

    if not final_title:
        raise ValueError("Kon geen bruikbare meta title genereren.")
    if not final_description:
        raise ValueError("Kon geen bruikbare meta description genereren.")

    return MetaSuggestion(
        title=final_title,
        description=final_description,
    )
