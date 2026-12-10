"""Herbruikbare agent-loop op de Claude Messages API met een eigen tool-loop.

Een agent = instructies + een set tools. `run_agent` laat het model tools
aanroepen tot het een eindantwoord geeft of `max_steps` bereikt is. Tools
krijgen een `context` mee (bv. db-sessie + scan_id) en kunnen dus alleen bij
de data die de aanroeper toestaat.

Met `output_schema` geeft de agent zijn eindantwoord als JSON volgens dat
schema (structured output, `output_config.format`); `AgentRunResult.parsed()`
levert dan de dict. `input` mag ook een lijst content-onderdelen zijn
(`text_part` / `image_part`).

Hoe de loop werkt (Claude Messages API, `client.beta.messages.create` met server-side
fallbacks zoals `parse_structured`):
- `system` = de instructies; `tools` = `Tool.schema()`; top-level `cache_control`, zodat de
  vaste tools + systeemprompt + eerdere stappen uit de cache komen.
- `stop_reason == "tool_use"`: de hele `response.content` (ook denkblokken) gaat ongewijzigd
  terug als assistant-bericht, en alle `tool_result`-blokken samen in één user-bericht
  (mislukte of onbekende tools met `is_error`).
- Laatste stap: `tool_choice = none`, zodat er een eindantwoord komt.
- Kent Anthropic `agent.model` niet, dan draait de rest op `DEFAULT_MODEL`
  (`call_with_model_fallback`); `AgentRunResult.model` is het model dat het laatst antwoordde.
- Elke aanroep is begrensd (`launch_scan_ai_timeout_seconds` / `launch_scan_ai_max_retries`),
  zodat `on_step` als levensteken blijft werken.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

import anthropic
from celery.exceptions import SoftTimeLimitExceeded

from app.agents.tools import Tool
from app.core.config import settings
from app.services.anthropic.client import (
    EFFORT_LEVELS,
    FALLBACK_BETA,
    AnthropicServiceError,
    _make_client,
    _translate_error,
    call_with_model_fallback,
    incomplete_reason,
    is_configured,
)

logger = logging.getLogger(__name__)

MAX_TOOL_OUTPUT_CHARS = 12_000
TRACE_PREVIEW_CHARS = 600
# Thinking telt mee in max_tokens: daaronder blijft er voor het antwoord te weinig over.
MIN_MAX_TOKENS = 8000


@dataclass
class Agent:
    name: str
    instructions: str
    tools: list[Tool]
    model: str
    max_steps: int = 8
    # Inclusief thinking; `run_agent` gebruikt minstens `MIN_MAX_TOKENS`.
    max_output_tokens: int = 6000
    # Claude-effort: low/medium/high/xhigh/max. None of onbekend = "low".
    reasoning_effort: str | None = "low"
    # JSON-schema voor het eindantwoord (alle velden verplicht, additionalProperties false).
    # Gaat via `anthropic.transform_schema`: niet-ondersteunde grenzen (minimum, maxLength, …)
    # worden een hint in de beschrijving. None = vrije tekst.
    output_schema: dict[str, Any] | None = None


@dataclass
class AgentRunResult:
    output: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    # Opgeteld over alle stappen; input = gewone + cache-write + cache-read tokens.
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    stopped_reason: str = "completed"
    # Reden waarom het eindantwoord is afgekapt: "max_output_tokens" (stop_reason max_tokens) of
    # "content_filter" (weigering); None = volledig. Alleen informatief: `run_agent` gedraagt
    # zich er niet anders door, de aanroeper beslist of een afgekapt antwoord bruikbaar is.
    incomplete_reason: str | None = None

    def parsed(self) -> dict[str, Any]:
        """Eindantwoord als dict (voor agents met `output_schema`)."""
        try:
            data = json.loads(self.output or "")
        except ValueError as exc:
            raise ValueError(f"Agent gaf geen geldig JSON-antwoord ({self.stopped_reason}).") from exc
        if not isinstance(data, dict):
            raise ValueError("Agent gaf geen JSON-object terug.")
        return data

    def to_trace(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "steps": self.steps,
            "usage": {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens},
            "stopped_reason": self.stopped_reason,
        }


def _serialize(value: Any) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)
    if len(text) > MAX_TOOL_OUTPUT_CHARS:
        text = text[:MAX_TOOL_OUTPUT_CHARS] + "…(ingekort)"
    return text


def text_part(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def image_part(url: str, detail: str = "low") -> dict[str, Any]:
    """Afbeelding via URL (Anthropic haalt hem zelf op). `detail` bestaat bij Claude niet en wordt
    genegeerd; de parameter blijft voor bestaande aanroepers."""
    del detail
    return {"type": "image", "source": {"type": "url", "url": url}}


def _to_block(part: dict[str, Any]) -> dict[str, Any]:
    """Eén content-onderdeel als Claude-blok; oude OpenAI-vormen worden omgezet."""
    kind = part.get("type")
    if kind == "input_text":
        return text_part(str(part.get("text") or ""))
    if kind == "input_image":
        return image_part(str(part.get("image_url") or ""))
    return part


def _user_content(input: str | list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    if isinstance(input, str):
        return input
    return [_to_block(part) for part in input]


def _effort(value: str | None) -> str:
    return value if value in EFFORT_LEVELS else "low"


def _last_text(content: Any) -> str:
    texts = [
        block.text for block in content or []
        if getattr(block, "type", None) == "text" and (getattr(block, "text", "") or "").strip()
    ]
    return texts[-1].strip() if texts else ""


def _add_usage(result: AgentRunResult, usage: Any) -> None:
    if usage is None:
        return
    result.input_tokens += sum(
        int(getattr(usage, name, 0) or 0)
        for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    result.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)


def run_agent(
    agent: Agent,
    *,
    user_id: str,
    input: str | list[dict[str, Any]],
    context: Any,
    on_step: Callable[[], Any] | None = None,
) -> AgentRunResult:
    """Draai de agent tot een eindantwoord of `max_steps`.

    `on_step` wordt na elk antwoord van het model aangeroepen (bijv. een levensteken voor de scan).
    `user_id` wordt niet meer gebruikt (Claude draait op de bureausleutel); blijft voor de aanroepers.
    SDK-fouten worden `AnthropicServiceError`; zonder sleutel `code="not_configured"`.
    """
    del user_id
    if not is_configured():
        raise AnthropicServiceError(
            "Claude is niet gekoppeld: ANTHROPIC_API_KEY ontbreekt in de backend-configuratie.",
            code="not_configured",
        )

    tools_by_name = {t.name: t for t in agent.tools}
    tool_schemas = [t.schema() for t in agent.tools]
    output_config: dict[str, Any] = {"effort": _effort(agent.reasoning_effort)}
    if agent.output_schema is not None:
        output_config["format"] = {
            "type": "json_schema",
            "schema": anthropic.transform_schema(agent.output_schema),
        }
    max_tokens = max(agent.max_output_tokens, MIN_MAX_TOKENS)

    model = agent.model
    result = AgentRunResult(output="", model=model)
    messages: list[dict[str, Any]] = [{"role": "user", "content": _user_content(input)}]

    # Eén modelaanroep begrenzen: tussen twee levenstekens (on_step) mag niet de
    # SDK-standaard van ~30 min zitten, anders ziet de herstelcheck de scan als vastgelopen.
    client = _make_client(
        timeout=settings.launch_scan_ai_timeout_seconds,
        max_retries=settings.launch_scan_ai_max_retries,
    )
    try:
        for step in range(agent.max_steps):
            last_step = step == agent.max_steps - 1
            params: dict[str, Any] = {
                "max_tokens": max_tokens,
                "system": agent.instructions,
                # Kopie: latere stappen voegen berichten toe aan `messages`.
                "messages": list(messages),
                "output_config": output_config,
                "cache_control": {"type": "ephemeral"},
                "betas": [FALLBACK_BETA],
                "fallbacks": "default",
            }
            if tool_schemas:
                params["tools"] = tool_schemas
                # Laatste stap: geen tools meer, dwing een eindantwoord af.
                params["tool_choice"] = {"type": "none"} if last_step else {"type": "auto"}

            response, model = call_with_model_fallback(
                lambda use_model: client.beta.messages.create(model=use_model, **params), model
            )
            if on_step is not None:
                on_step()
            _add_usage(result, getattr(response, "usage", None))
            result.model = str(getattr(response, "model", None) or model)

            stop_reason = getattr(response, "stop_reason", None)
            content = list(getattr(response, "content", None) or [])
            calls = [block for block in content if getattr(block, "type", None) == "tool_use"]

            if stop_reason == "pause_turn":
                # Alleen bij server-tools; ongewijzigd terugsturen hervat de beurt.
                messages.append({"role": "assistant", "content": content})
                continue
            if stop_reason != "tool_use" or not calls:
                # Eindantwoord (ook bij afkappen of weigeren: dan geen tools uitvoeren).
                result.output = _last_text(content)
                result.stopped_reason = "completed"
                result.incomplete_reason = incomplete_reason(stop_reason)
                return result

            # Model-output (incl. denkblokken) ongewijzigd terug in de context.
            messages.append({"role": "assistant", "content": content})
            tool_results: list[dict[str, Any]] = []
            for call in calls:
                arguments = call.input if isinstance(call.input, dict) else {}
                tool = tools_by_name.get(call.name)
                is_error = False
                if tool is None:
                    output: Any = {"error": f"Onbekende tool: {call.name}"}
                    is_error = True
                else:
                    try:
                        output = tool.run(context, arguments)
                    except SoftTimeLimitExceeded:  # time-out van de Celery-taak: niet aan het model teruggeven
                        raise
                    except Exception as exc:  # tool-fout terug naar het model
                        logger.warning("Agent %s tool %s faalde: %s", agent.name, call.name, exc)
                        output = {"error": str(exc)}
                        is_error = True
                serialized = _serialize(output)
                block: dict[str, Any] = {"type": "tool_result", "tool_use_id": call.id, "content": serialized}
                if is_error:
                    block["is_error"] = True
                tool_results.append(block)
                result.steps.append({
                    "step": step + 1,
                    "tool": call.name,
                    "arguments": arguments,
                    "output_preview": serialized[:TRACE_PREVIEW_CHARS],
                })
            # Alle resultaten samen in één user-bericht.
            messages.append({"role": "user", "content": tool_results})
    except anthropic.AnthropicError as exc:
        raise _translate_error(exc) from exc
    finally:
        client.close()

    result.stopped_reason = "max_steps"
    return result
