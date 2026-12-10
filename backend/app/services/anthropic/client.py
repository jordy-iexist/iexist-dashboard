"""Claude-client (officiële `anthropic`-SDK, 2.x op httpx2), gedeeld door features.

Eén ingang: `parse_structured` stuurt een system- en gebruikersprompt naar Claude en
geeft een gevalideerd Pydantic-object terug, plus het tokenverbruik. Fouten worden
vertaald naar `AnthropicServiceError` met een `code`.

Gekozen aanroep: `client.beta.messages.create` met server-side fallbacks
(`betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`) en het JSON-schema
in `output_config.format`, niet `client.messages.parse`. Waarom:

- Fallbacks gaan wel samen met gestructureerde uitvoer: `client.beta.messages.parse`
  accepteert in SDK 2.12 zowel `fallbacks` als `output_format` (signatuur geïnspecteerd),
  en `fallbacks` werkt op hetzelfde verzoek, inclusief `output_config`.
- Maar `parse` valideert de JSON al binnen de SDK-aanroep. Bij afgekapte uitvoer
  (`stop_reason == "max_tokens"`) of een weigering halverwege gooit hij een kale pydantic-
  `ValidationError`, nog voordat wij `stop_reason` kunnen lezen. De documentatie vraagt
  juist om eerst `stop_reason` te controleren. Daarom bouwen we het schema met de publieke
  helper `anthropic.transform_schema` (precies wat `parse` intern doet), lezen eerst
  `stop_reason` en valideren daarna zelf met `output_model.model_validate_json`.

Met `fallbacks="default"` draait Anthropic een door de veiligheidsclassifier geweigerd
verzoek opnieuw op een aanbevolen model (vanaf Opus 5.5: Opus 5 / Opus 4.8; vanaf Sonnet 5.5
bijvoorbeeld Sonnet 5). `AnthropicResult.model` is dan het model dat werkelijk antwoordde;
reken de kosten met dat model.

Model: elke feature geeft `model=resolve_model("<functie>")` mee (`app/services/ai_models.py`,
in te stellen op Instellingen › Bureau › AI-modellen). Zonder `model=` geldt `DEFAULT_MODEL`
(Sonnet 5.5). Kent Anthropic het gevraagde model niet (404, of een 400 over het model), dan
volgt één herhaling met `DEFAULT_MODEL` (`call_with_model_fallback`), met een waarschuwing in
de log. Dat geldt voor `parse_structured`, `create_text` en de agent-loop (`app/agents/base.py`).

Tweede ingang: `create_text` voor vrije tekst (blogs, landingspagina's). Die gooit niet bij
afkappen of weigeren, maar geeft `stop_reason` en `incomplete_reason` terug, zodat de aanroeper
zelf kan doorschrijven of melden.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, TypeVar

import anthropic
import pydantic
from pydantic import BaseModel

from app.core.config import settings
from app.services.ai_models import DEFAULT_MODEL

logger = logging.getLogger(__name__)
T = TypeVar("T")

FALLBACK_BETA = "server-side-fallback-2026-07-01"
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
MAX_RETRIES = 1
# Vanaf deze max_tokens streamt `create_text` (anders loopt een lange generatie tegen de HTTP-timeout).
STREAM_ABOVE_MAX_TOKENS = 16000

# Tarieven in USD per miljoen tokens. `cache_write` is de prijs van een 5-minuten-cache-
# write; `cache_read` die van een cache-hit. Opus 5 / Opus 4.8 en Sonnet 5 staan erin omdat
# server-side fallbacks daarop kunnen uitkomen.
PRICES_PER_MTOK: dict[str, dict[str, float]] = {
    "claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_write": 5.0, "cache_read": 0.20},
    "claude-opus-5": {"input": 5.0, "output": 25.0, "cache_write": 6.25, "cache_read": 0.50},
    "claude-opus-4-8": {"input": 5.0, "output": 25.0, "cache_write": 6.25, "cache_read": 0.50},
    "claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_write": 2.5, "cache_read": 0.10},
    "claude-sonnet-5": {"input": 2.0, "output": 10.0, "cache_write": 2.5, "cache_read": 0.20},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01},
}

# Claude `stop_reason` → de afkap-redenen die de aanroepers al kenden (uit de OpenAI-tijd).
INCOMPLETE_REASONS = {"max_tokens": "max_output_tokens", "refusal": "content_filter"}

_USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


class AnthropicServiceError(Exception):
    def __init__(self, message: str, code: str = "anthropic_error"):
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class AnthropicResult:
    """Antwoord van één aanroep: het gevalideerde object, het verbruik en het model dat antwoordde.

    `fallback_used`: er antwoordde een ander model dan gevraagd (server-side fallback na een
    weigering, of de herhaling met `DEFAULT_MODEL` omdat het gevraagde model onbekend was).
    """

    parsed: BaseModel
    usage: dict[str, int] = field(default_factory=dict)
    model: str = ""
    fallback_used: bool = False


@dataclass(frozen=True)
class TextResult:
    """Antwoord van `create_text`.

    `text`: het laatste niet-lege tekstblok ("" als er geen is). `incomplete_reason`:
    "max_output_tokens" (afgekapt op max_tokens), "content_filter" (geweigerd) of None.
    `fallback_used`: zie `AnthropicResult`.
    """

    text: str
    stop_reason: str | None = None
    incomplete_reason: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    model: str = ""
    fallback_used: bool = False


def is_configured() -> bool:
    return bool(settings.anthropic_api_key.strip())


def _make_client(*, timeout: float | None = None, max_retries: int | None = None) -> anthropic.Anthropic:
    """Nieuwe client. Zonder `timeout`/`max_retries`: `settings.anthropic_timeout_seconds` en
    `MAX_RETRIES` (het gedrag van de worker-taken)."""
    # Altijd een expliciete sleutel: een kale `Anthropic()` pakt ook andere credentials op
    # (ANTHROPIC_AUTH_TOKEN, een `ant auth login`-profiel).
    return anthropic.Anthropic(
        api_key=settings.anthropic_api_key.strip(),
        timeout=settings.anthropic_timeout_seconds if timeout is None else timeout,
        max_retries=MAX_RETRIES if max_retries is None else max_retries,
    )


def _status_detail(exc: anthropic.APIStatusError) -> str:
    return f"HTTP {exc.status_code}: {str(exc.message)[:300]}"


def _translate_error(exc: anthropic.AnthropicError) -> AnthropicServiceError:
    """Vertaal een SDK-uitzondering naar een `AnthropicServiceError`, van specifiek naar algemeen."""
    if isinstance(exc, anthropic.AuthenticationError):
        return AnthropicServiceError("Anthropic weigert de API-key (ongeldig of ingetrokken).", "unauthorized")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return AnthropicServiceError(
            f"Anthropic staat deze aanvraag niet toe ({_status_detail(exc)}).", "forbidden"
        )
    if isinstance(exc, anthropic.RateLimitError):
        # Ook een bereikte maandlimiet (spend cap) is een 429.
        return AnthropicServiceError(
            f"Anthropic-limiet bereikt, probeer het later opnieuw ({_status_detail(exc)}).", "rate_limited"
        )
    if isinstance(exc, (anthropic.APITimeoutError, anthropic.RequestTimeoutError)):
        return AnthropicServiceError("Timeout bij wachten op Claude.", "timeout")
    if isinstance(exc, anthropic.APIConnectionError):
        return AnthropicServiceError("Kon geen verbinding maken met Anthropic.", "connection_error")
    if isinstance(exc, anthropic.NotFoundError):
        return AnthropicServiceError(
            f"Model of endpoint niet gevonden bij Anthropic ({_status_detail(exc)}).", "anthropic_error"
        )
    if isinstance(exc, anthropic.BadRequestError):
        return AnthropicServiceError(f"Ongeldig verzoek aan Claude ({_status_detail(exc)}).", "anthropic_error")
    if isinstance(exc, anthropic.APIStatusError):
        return AnthropicServiceError(f"Anthropic-fout ({_status_detail(exc)}).", "anthropic_error")
    return AnthropicServiceError(f"Anthropic-fout: {type(exc).__name__}.", "anthropic_error")


def _is_model_error(exc: anthropic.APIStatusError) -> bool:
    """404, of een 400 waarvan de melding over het model gaat."""
    if isinstance(exc, anthropic.NotFoundError):
        return True
    if not isinstance(exc, anthropic.BadRequestError):
        return False
    texts = [str(getattr(exc, "message", "") or "")]
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            texts.append(str(error.get("message") or ""))
    return any("model" in text.lower() for text in texts)


def call_with_model_fallback(call: Callable[[str], T], model: str) -> tuple[T, str]:
    """Roep `call(model)` aan; kent Anthropic het model niet, dan één keer `call(DEFAULT_MODEL)`.

    Geeft `(resultaat, gebruikt_model)`. Alleen bij een ander model dan `DEFAULT_MODEL`; andere
    fouten gaan ongewijzigd door (de aanroeper vertaalt ze met `_translate_error`).
    """
    try:
        return call(model), model
    except (anthropic.NotFoundError, anthropic.BadRequestError) as exc:
        if model == DEFAULT_MODEL or not _is_model_error(exc):
            raise
        logger.warning(
            "Claude-model %r niet beschikbaar (%s); opnieuw met %s.", model, _status_detail(exc), DEFAULT_MODEL
        )
        return call(DEFAULT_MODEL), DEFAULT_MODEL


def incomplete_reason(stop_reason: str | None) -> str | None:
    """`max_tokens` → "max_output_tokens", `refusal` → "content_filter", anders None."""
    return INCOMPLETE_REASONS.get(stop_reason or "")


def _require_configured() -> None:
    if not is_configured():
        raise AnthropicServiceError(
            "Claude is niet gekoppeld: ANTHROPIC_API_KEY ontbreekt in de backend-configuratie.",
            code="not_configured",
        )


def _usage(usage: Any) -> dict[str, int]:
    """Tokentellers van het antwoord; cache-tellers alleen als de API ze meestuurt."""
    result: dict[str, int] = {}
    for name in _USAGE_FIELDS:
        value = getattr(usage, name, None)
        if isinstance(value, int):
            result[name] = value
    return result


def _fallback_used(usage: Any) -> bool:
    return any(getattr(entry, "type", None) == "fallback_message" for entry in getattr(usage, "iterations", None) or [])


def _output_text(content: Any) -> str | None:
    texts = [block.text for block in content or [] if getattr(block, "type", None) == "text" and block.text.strip()]
    return texts[-1] if texts else None


def parse_structured(
    *,
    system: str,
    prompt: str,
    output_model: type[BaseModel],
    effort: str = "medium",
    max_tokens: int = 16000,
    model: str | None = None,
    client: Any = None,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> AnthropicResult:
    """Vraag Claude om een antwoord in de vorm van `output_model` en valideer het.

    `effort` regelt hoe diep het model nadenkt (`low`/`medium`/`high`/`xhigh`/`max`); thinking
    staat op dit model altijd aan en telt mee in `max_tokens`. `model`: None = `DEFAULT_MODEL`;
    geef `resolve_model("<functie>")` mee. `client` is alleen voor tests.

    `timeout` (seconden) en `max_retries`: None = `settings.anthropic_timeout_seconds` en
    `MAX_RETRIES`. Een synchroon endpoint kiest hier een kortere grens en geen herkansing,
    zodat de gebruiker niet minutenlang wacht. Gelden alleen voor een eigen client (niet
    als `client` is meegegeven).

    Eisen aan `output_model` (het schema gaat via `anthropic.transform_schema` naar de API):
    - Elk object krijgt `additionalProperties: false`; extra velden kan Claude dus niet sturen.
    - Velden met een default zijn niet `required`: Claude mag ze weglaten. Wil je een veld
      altijd terug, geef het dan geen default (een nullable veld: `x: str | None`, zonder `= None`).
    - Numerieke grenzen (`ge`/`le`/`gt`/`lt`/`multiple_of`), `min_length`/`max_length`/`pattern`
      op strings en `min_items` groter dan 1 / `max_items` op lijsten worden NIET afgedwongen:
      de SDK verplaatst ze naar de veldbeschrijving. Pydantic controleert ze achteraf wel, dus
      een overschrijding wordt een `invalid_output`-fout. Gebruik ze niet; valideer zelf na afloop.
    - Gebruik `Literal[...]`/`Enum` voor vaste keuzes (wordt een `enum` en wel afgedwongen).
    - Ondersteunde stringformaten: date-time, time, date, duration, email, hostname, uri,
      ipv4, ipv6, uuid; andere formaten worden een hint in de beschrijving.
    - Geneste modellen, lijsten en `X | None` mogen; de root moet een object (BaseModel) zijn.
    - Veldbeschrijvingen (`Field(description=...)`) gaan mee naar het model: gebruik ze als instructie.
    """
    if effort not in EFFORT_LEVELS:
        raise ValueError(f"Onbekend effort-niveau: {effort!r}")
    _require_configured()

    chosen_model = model or DEFAULT_MODEL
    output_format = {"type": "json_schema", "schema": anthropic.transform_schema(output_model)}
    owns_client = client is None
    api = client or _make_client(timeout=timeout, max_retries=max_retries)

    def call(use_model: str) -> Any:
        return api.beta.messages.create(
            model=use_model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": effort, "format": output_format},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )

    try:
        response, used_model = call_with_model_fallback(call, chosen_model)
    except anthropic.AnthropicError as exc:
        raise _translate_error(exc) from exc
    finally:
        if owns_client:
            api.close()

    # Eerst `stop_reason`, pas daarna de inhoud.
    if response.stop_reason == "refusal":
        category = getattr(getattr(response, "stop_details", None), "category", None)
        detail = f" (categorie: {category})" if category else ""
        raise AnthropicServiceError(f"Claude weigerde dit verzoek{detail}.", code="refusal")
    if response.stop_reason == "max_tokens":
        raise AnthropicServiceError(
            f"Het antwoord van Claude is afgekapt op max_tokens={max_tokens}; verhoog de limiet of verlaag effort.",
            code="max_tokens",
        )

    text = _output_text(response.content)
    if text is None:
        raise AnthropicServiceError("Claude gaf geen tekstantwoord terug.", code="invalid_output")
    try:
        parsed = output_model.model_validate_json(text)
    except pydantic.ValidationError as exc:
        raise AnthropicServiceError(
            f"Het antwoord van Claude past niet in {output_model.__name__} ({exc.error_count()} fout(en)).",
            code="invalid_output",
        ) from exc

    return AnthropicResult(
        parsed=parsed,
        usage=_usage(response.usage),
        model=str(response.model or used_model),
        fallback_used=_fallback_used(response.usage) or used_model != chosen_model,
    )


def create_text(
    *,
    system: str,
    prompt: str | list[dict[str, Any]],
    model: str | None = None,
    effort: str = "medium",
    max_tokens: int = 16000,
    stream: bool | None = None,
    timeout: float | None = None,
    max_retries: int | None = None,
    client: Any = None,
) -> TextResult:
    """Vrije tekst van Claude: één user-bericht, antwoord = het laatste niet-lege tekstblok.

    `prompt`: een string, of een lijst Claude-contentblokken. `model`: None = `DEFAULT_MODEL`;
    geef `resolve_model("<functie>")` mee. Thinking staat altijd aan en telt mee in `max_tokens`.

    `stream`: None = streamen zodra `max_tokens` > `STREAM_ABOVE_MAX_TOKENS` (de SDK eist dat
    voor grote waarden, en zo loopt een lange generatie niet tegen de HTTP-timeout). Het
    resultaat is hetzelfde (`get_final_message`).

    Gooit niet bij afkappen of weigeren: kijk naar `incomplete_reason`. Wel een
    `AnthropicServiceError` bij SDK-fouten, en `code="not_configured"` zonder sleutel.
    `timeout`/`max_retries`/`client`: als bij `parse_structured`.
    """
    if effort not in EFFORT_LEVELS:
        raise ValueError(f"Onbekend effort-niveau: {effort!r}")
    _require_configured()

    chosen_model = model or DEFAULT_MODEL
    use_stream = max_tokens > STREAM_ABOVE_MAX_TOKENS if stream is None else bool(stream)
    owns_client = client is None
    api = client or _make_client(timeout=timeout, max_retries=max_retries)

    def call(use_model: str) -> Any:
        params: dict[str, Any] = {
            "model": use_model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {"effort": effort},
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }
        if use_stream:
            with api.beta.messages.stream(**params) as live:
                return live.get_final_message()
        return api.beta.messages.create(**params)

    try:
        response, used_model = call_with_model_fallback(call, chosen_model)
    except anthropic.AnthropicError as exc:
        raise _translate_error(exc) from exc
    finally:
        if owns_client:
            api.close()

    stop_reason = getattr(response, "stop_reason", None)
    return TextResult(
        text=_output_text(response.content) or "",
        stop_reason=stop_reason,
        incomplete_reason=incomplete_reason(stop_reason),
        usage=_usage(response.usage),
        model=str(response.model or used_model),
        fallback_used=_fallback_used(response.usage) or used_model != chosen_model,
    )


def list_model_ids(*, client: Any = None) -> list[str]:
    """Model-id's uit de Models API (`client.models.list()`, pagineert zelf).

    Gooit `AnthropicServiceError` zonder sleutel of bij een SDK-fout. Cachen doet
    `ai_models.available_models`.
    """
    _require_configured()
    owns_client = client is None
    api = client or _make_client(timeout=30.0, max_retries=0)
    try:
        return [str(item.id) for item in api.models.list() if getattr(item, "id", None)]
    except anthropic.AnthropicError as exc:
        raise _translate_error(exc) from exc
    finally:
        if owns_client:
            api.close()


def cost_usd(usage: dict[str, Any], model: str | None = None) -> float:
    """Kosten in USD van één aanroep; onbekend model geeft 0.0.

    Rekent cache-writes tegen het 5-minutentarief. Bij een server-side fallback telt
    `usage` alleen de poging die antwoordde (geef dan `AnthropicResult.model` mee).
    `model`: None = `DEFAULT_MODEL`.
    """
    prices = PRICES_PER_MTOK.get(model or DEFAULT_MODEL)
    if not prices:
        return 0.0
    total = (
        usage.get("input_tokens", 0) * prices["input"]
        + usage.get("output_tokens", 0) * prices["output"]
        + (usage.get("cache_creation_input_tokens") or 0) * prices["cache_write"]
        + (usage.get("cache_read_input_tokens") or 0) * prices["cache_read"]
    )
    return round(total / 1_000_000, 6)
