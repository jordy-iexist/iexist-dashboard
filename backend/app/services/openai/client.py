"""OpenAI, alleen nog voor de hero-afbeelding bij blogs (Claude maakt geen afbeeldingen).

Alle tekst-AI loopt via Claude (`app/services/anthropic`). Hier gebruikt alles de
bureausleutel `OPENAI_API_KEY`; een sleutel per gebruiker bestaat niet meer.
"""
import httpx
from openai import OpenAI

from app.core.config import settings

OPENAI_NOT_CONFIGURED_MESSAGE = (
    "OpenAI is niet gekoppeld (OPENAI_API_KEY ontbreekt); nodig voor blogafbeeldingen."
)


class OpenAINotConfiguredError(ValueError):
    """`OPENAI_API_KEY` ontbreekt: afbeeldingen maken kan niet (opnieuw proberen helpt niet)."""

    def __init__(self) -> None:
        super().__init__(OPENAI_NOT_CONFIGURED_MESSAGE)


def is_openai_configured() -> bool:
    return bool(str(settings.openai_api_key or "").strip())


def _build_openai_client() -> OpenAI:
    api_key = str(settings.openai_api_key or "").strip()
    if not api_key:
        raise OpenAINotConfiguredError()
    return OpenAI(api_key=api_key)


def create_image_response(
    *,
    model: str,
    input: str,
    tools: list[dict[str, object]],
    tool_choice: dict[str, object] | None = None,
):
    """Responses API met de `image_generation`-tool (terugval als de Images API faalt)."""
    payload: dict[str, object] = {"model": model, "input": input, "tools": tools}
    if tool_choice is not None:
        payload["tool_choice"] = tool_choice
    client = _build_openai_client()
    return client.responses.create(**payload)


def create_image(
    *,
    model: str,
    prompt: str,
    size: str,
    n: int = 1,
    quality: str | None = None,
    output_format: str | None = None,
    output_compression: int | None = None,
):
    client = _build_openai_client()
    payload: dict = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "n": n,
    }
    if quality:
        payload["quality"] = quality
    normalized_format = (output_format or "").strip().lower()
    if normalized_format:
        payload["output_format"] = normalized_format
    # output_compression only applies to jpeg/webp, not png.
    if output_compression is not None and normalized_format in {"jpeg", "webp"}:
        payload["output_compression"] = output_compression
    return client.images.generate(**payload)


def download_binary(url: str, *, timeout: float = 60.0) -> httpx.Response:
    response = httpx.get(str(url), timeout=timeout)
    response.raise_for_status()
    return response
