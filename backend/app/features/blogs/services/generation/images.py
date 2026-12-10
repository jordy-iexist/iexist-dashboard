"""Hero-afbeelding bij blogs: blijft op OpenAI (Claude maakt geen afbeeldingen).

Hoofdpad: de Images API (model/size/quality van de gebruiker). Terugval: de Responses API
met de `image_generation`-tool. Beide gebruiken alleen de bureausleutel `OPENAI_API_KEY`.
"""
import base64

from app.core.config import settings
from app.services.openai import (
    OpenAINotConfiguredError,
    create_image,
    create_image_response,
    download_binary,
)


def _mime_type_from_format(raw_format: str | None) -> str:
    normalized = (raw_format or "").strip().lower()
    if normalized in {"jpeg", "jpg"}:
        return "image/jpeg"
    if normalized == "webp":
        return "image/webp"
    return "image/png"


def _mime_type_from_url(url: str) -> str:
    lowered = url.lower()
    if lowered.endswith(".jpg") or lowered.endswith(".jpeg"):
        return "image/jpeg"
    if lowered.endswith(".webp"):
        return "image/webp"
    return "image/png"


def _generate_blog_image_with_responses_api(
    prompt: str,
    *,
    size: str | None = None,
    output_format: str | None = None,
    output_compression: int | None = None,
) -> tuple[bytes, str, str | None]:
    fmt = (output_format or settings.openai_image_output_format or "").strip().lower()
    compression = (
        output_compression
        if output_compression is not None
        else settings.openai_image_output_compression
    )
    output_options: dict = {}
    if fmt:
        output_options["output_format"] = fmt
    if fmt in {"jpeg", "webp"} and compression is not None:
        output_options["output_compression"] = compression

    tools_with_size = [
        {
            "type": "image_generation",
            "size": size or settings.openai_image_size,
            **output_options,
        }
    ]
    tools_without_size = [
        {
            "type": "image_generation",
            **output_options,
        }
    ]
    attempts = [tools_with_size, tools_without_size]
    response = None
    last_error: Exception | None = None

    for tools in attempts:
        try:
            response = create_image_response(
                model=settings.openai_image_responses_model,
                input=prompt,
                tools=tools,
                tool_choice={"type": "image_generation"},
            )
            break
        except Exception as exc:
            last_error = exc
            message = str(exc).lower()
            if "unknown parameter" in message and "size" in message:
                continue
            raise

    if response is None:
        raise ValueError(f"Responses API call mislukt: {last_error}")

    outputs = getattr(response, "output", None) or []
    for output in outputs:
        if getattr(output, "type", None) != "image_generation_call":
            continue

        image_base64 = getattr(output, "result", None)
        if not image_base64:
            continue

        image_bytes = base64.b64decode(image_base64)
        mime_type = _mime_type_from_format(getattr(output, "output_format", None))
        revised_prompt = getattr(output, "revised_prompt", None)
        return image_bytes, mime_type, revised_prompt

    raise ValueError("Responses API gaf geen image_generation output terug.")


def _generate_blog_image_with_images_api(
    prompt: str,
    *,
    size: str | None = None,
    model: str | None = None,
    quality: str | None = None,
    output_format: str | None = None,
    output_compression: int | None = None,
) -> tuple[bytes, str, str | None]:
    effective_quality = quality or settings.openai_image_quality
    response = create_image(
        model=model or settings.openai_image_model,
        prompt=prompt,
        size=size or settings.openai_image_size,
        n=1,
        quality=effective_quality if effective_quality != "auto" else None,
        output_format=output_format or settings.openai_image_output_format,
        output_compression=(
            output_compression
            if output_compression is not None
            else settings.openai_image_output_compression
        ),
    )

    data = response.data or []
    first = data[0] if data else None
    if not first:
        raise ValueError("Images API gaf geen data terug.")

    b64_json = getattr(first, "b64_json", None)
    revised_prompt = getattr(first, "revised_prompt", None)
    output_format = getattr(first, "output_format", None)
    if b64_json:
        return (
            base64.b64decode(b64_json),
            _mime_type_from_format(output_format),
            revised_prompt,
        )

    image_url = getattr(first, "url", None)
    if not image_url:
        raise ValueError("Images API gaf geen b64_json of url terug.")

    image_response = download_binary(str(image_url), timeout=60.0)
    header_content_type = image_response.headers.get("content-type", "")
    mime_type = (
        header_content_type.split(";")[0].strip().lower()
        if header_content_type.startswith("image/")
        else _mime_type_from_url(str(image_url))
    )
    return image_response.content, mime_type, revised_prompt


def generate_blog_image(
    prompt: str,
    *,
    size: str | None = None,
    model: str | None = None,
    quality: str | None = None,
    output_format: str | None = None,
    output_compression: int | None = None,
) -> tuple[bytes, str, str | None]:
    errors: list[str] = []

    # Images API is primary so user-configured model/size/quality take effect.
    try:
        return _generate_blog_image_with_images_api(
            prompt,
            size=size,
            model=model,
            quality=quality,
            output_format=output_format,
            output_compression=output_compression,
        )
    except OpenAINotConfiguredError:
        # Zonder sleutel heeft de terugval ook geen zin.
        raise
    except Exception as exc:
        errors.append(str(exc))

    # Responses API fallback honours size/output format only (no custom model/quality).
    try:
        return _generate_blog_image_with_responses_api(
            prompt,
            size=size,
            output_format=output_format,
            output_compression=output_compression,
        )
    except Exception as exc:
        errors.append(str(exc))

    raise ValueError(
        "Image generatie mislukt. Images API fout: "
        f"{errors[0] if errors else 'onbekend'}. "
        "Responses API fout: "
        f"{errors[1] if len(errors) > 1 else 'onbekend'}."
    )
