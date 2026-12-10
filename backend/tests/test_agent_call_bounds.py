"""Agent-loop op Claude: begrensde client per aanroep, tool-loop, afbeeldingen en afkap-redenen.

Geen echte API-aanroepen: `_make_client` levert een nepclient met `.beta.messages.create`.
"""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import anthropic
import httpx2
from celery.exceptions import SoftTimeLimitExceeded

from app.agents import base
from app.agents.base import Agent, image_part, run_agent, text_part
from app.agents.tools import tool
from app.core.config import settings
from app.features.launch_checklist.services.scan_recovery import STALE_SCAN_AFTER
from app.services.ai_models import DEFAULT_MODEL
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError

REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _usage(input_tokens=100, output_tokens=20, **extra):
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens, **extra)


def _text(text):
    return SimpleNamespace(type="text", text=text)


def _tool_use(call_id, name, arguments):
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=arguments)


def _response(content, stop_reason="end_turn", model="claude-sonnet-5-5", usage=None):
    return SimpleNamespace(content=content, stop_reason=stop_reason, model=model, usage=usage or _usage())


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(copy.copy(kwargs))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def close(self):
        self.closed = True


@tool("lookup", "Zoek iets op.", {"q": {"type": "string"}}, ["q"])
def lookup(ctx, q):
    return {"found": q, "ctx": ctx}


@tool("broken", "Gaat altijd mis.")
def broken(ctx):
    raise RuntimeError("stuk")


class AgentLoopTest(unittest.TestCase):
    def setUp(self):
        self.factory_kwargs = []
        self.fake = None
        for target, value in ((base, "is_configured"),):
            patcher = patch.object(target, value, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _run(self, agent, responses, **kwargs):
        self.fake = FakeClient(responses)

        def factory(**factory_kwargs):
            self.factory_kwargs.append(factory_kwargs)
            return self.fake

        with patch.object(base, "_make_client", side_effect=factory):
            return run_agent(agent, user_id="u", context=kwargs.pop("context", "ctx"),
                             input=kwargs.pop("input", "hoi"), **kwargs)

    # --- grenzen ---------------------------------------------------------------------------

    def test_worst_case_stays_well_under_stale_threshold(self):
        # Eén aanroep (incl. herhaling) blijft ruim onder de grens van de herstelcheck.
        worst = (1 + settings.launch_scan_ai_max_retries) * settings.launch_scan_ai_timeout_seconds
        self.assertLessEqual(worst, 10 * 60)
        self.assertLess(worst * 2, STALE_SCAN_AFTER.total_seconds())

    def test_run_agent_uses_bounded_client(self):
        agent = Agent(name="t", instructions="", tools=[], model="claude-sonnet-5-5")
        result = self._run(agent, [_response([_text("klaar")])])
        self.assertEqual(result.output, "klaar")
        self.assertEqual(self.factory_kwargs, [{
            "timeout": settings.launch_scan_ai_timeout_seconds,
            "max_retries": settings.launch_scan_ai_max_retries,
        }])
        self.assertTrue(self.fake.closed)

    def test_bounded_client_really_has_those_limits(self):
        with patch.object(claude, "settings", SimpleNamespace(
            anthropic_api_key="test-key", anthropic_timeout_seconds=300.0,
        )):
            real = claude._make_client(timeout=settings.launch_scan_ai_timeout_seconds,
                                       max_retries=settings.launch_scan_ai_max_retries)
        try:
            self.assertEqual(real.timeout, settings.launch_scan_ai_timeout_seconds)
            self.assertEqual(real.max_retries, settings.launch_scan_ai_max_retries)
        finally:
            real.close()

    def test_old_env_names_still_work(self):
        from app.core.config import Settings

        with patch.dict("os.environ", {"LAUNCH_SCAN_OPENAI_TIMEOUT_SECONDS": "120",
                                       "LAUNCH_SCAN_OPENAI_MAX_RETRIES": "0"}, clear=False):
            loaded = Settings()
        self.assertEqual(loaded.launch_scan_ai_timeout_seconds, 120.0)
        self.assertEqual(loaded.launch_scan_ai_max_retries, 0)

    def test_not_configured_raises_without_call(self):
        agent = Agent(name="t", instructions="", tools=[], model="claude-sonnet-5-5")
        with patch.object(base, "is_configured", return_value=False), \
                patch.object(base, "_make_client") as factory:
            with self.assertRaises(AnthropicServiceError) as ctx:
                run_agent(agent, user_id="u", input="hoi", context=None)
        self.assertEqual(ctx.exception.code, "not_configured")
        factory.assert_not_called()

    # --- verzoek ---------------------------------------------------------------------------

    def test_request_shape(self):
        schema = {"type": "object", "properties": {"a": {"type": "string"}},
                  "required": ["a"], "additionalProperties": False}
        agent = Agent(name="t", instructions="Doe het.", tools=[lookup], model="claude-opus-5-5",
                      max_output_tokens=1500, reasoning_effort="medium", output_schema=schema)
        result = self._run(agent, [_response([_text('{"a": "x"}')], model="claude-opus-5-5")])
        self.assertEqual(result.parsed(), {"a": "x"})
        (call,) = self.fake.calls
        self.assertEqual(call["model"], "claude-opus-5-5")
        self.assertEqual(call["system"], "Doe het.")
        self.assertEqual(call["max_tokens"], 8000)  # minstens 8000: thinking telt mee
        self.assertEqual(call["output_config"]["effort"], "medium")
        self.assertEqual(call["output_config"]["format"],
                         {"type": "json_schema", "schema": anthropic.transform_schema(schema)})
        self.assertEqual(call["cache_control"], {"type": "ephemeral"})
        self.assertEqual(call["betas"], [claude.FALLBACK_BETA])
        self.assertEqual(call["fallbacks"], "default")
        self.assertEqual(call["tools"], [{
            "name": "lookup", "description": "Zoek iets op.",
            "input_schema": {"type": "object", "properties": {"q": {"type": "string"}},
                             "required": ["q"], "additionalProperties": False},
        }])
        self.assertEqual(call["tool_choice"], {"type": "auto"})
        for forbidden in ("temperature", "thinking", "instructions", "input"):
            self.assertNotIn(forbidden, call)

    def test_no_tools_sends_no_tool_fields_and_unknown_effort_becomes_low(self):
        agent = Agent(name="t", instructions="", tools=[], model="claude-sonnet-5-5",
                      max_output_tokens=20000, reasoning_effort="minimal")
        self._run(agent, [_response([_text("x")])])
        (call,) = self.fake.calls
        self.assertNotIn("tools", call)
        self.assertNotIn("tool_choice", call)
        self.assertEqual(call["output_config"], {"effort": "low"})
        self.assertEqual(call["max_tokens"], 20000)

    def test_image_parts_become_url_image_blocks(self):
        agent = Agent(name="t", instructions="", tools=[], model="claude-sonnet-5-5")
        url = "https://klant.nl/a.png"
        self._run(agent, [_response([_text("ok")])],
                  input=[text_part("Kijk hiernaar"), image_part(url, detail="high")])
        self.assertEqual(self.fake.calls[0]["messages"], [{"role": "user", "content": [
            {"type": "text", "text": "Kijk hiernaar"},
            {"type": "image", "source": {"type": "url", "url": url}},
        ]}])

    def test_legacy_openai_parts_are_converted(self):
        agent = Agent(name="t", instructions="", tools=[], model="claude-sonnet-5-5")
        self._run(agent, [_response([_text("ok")])], input=[
            {"type": "input_text", "text": "a"},
            {"type": "input_image", "image_url": "https://x.nl/b.png", "detail": "low"},
        ])
        self.assertEqual(self.fake.calls[0]["messages"][0]["content"], [
            {"type": "text", "text": "a"},
            {"type": "image", "source": {"type": "url", "url": "https://x.nl/b.png"}},
        ])

    # --- tool-loop -------------------------------------------------------------------------

    def test_tool_loop_appends_assistant_content_and_one_user_message(self):
        agent = Agent(name="t", instructions="", tools=[lookup, broken], model="claude-sonnet-5-5")
        first_content = [
            SimpleNamespace(type="thinking", thinking="", signature="sig"),
            _tool_use("call_1", "lookup", {"q": "seo", "extra": "weg"}),
            _tool_use("call_2", "bestaat_niet", {}),
            _tool_use("call_3", "broken", {}),
        ]
        result = self._run(agent, [
            _response(first_content, stop_reason="tool_use", usage=_usage(100, 10, cache_read_input_tokens=50)),
            _response([_text("  klaar  ")], usage=_usage(200, 30)),
        ])
        self.assertEqual(result.output, "klaar")
        self.assertIsNone(result.incomplete_reason)
        self.assertEqual((result.input_tokens, result.output_tokens), (350, 40))
        self.assertEqual(len(self.fake.calls), 2)

        messages = self.fake.calls[1]["messages"]
        self.assertEqual(len(messages), 3)
        self.assertEqual(messages[0], {"role": "user", "content": "hoi"})
        self.assertEqual(messages[1], {"role": "assistant", "content": first_content})
        self.assertIs(messages[1]["content"][0], first_content[0])  # denkblok ongewijzigd
        self.assertEqual(messages[2]["role"], "user")
        results = messages[2]["content"]
        self.assertEqual([r["tool_use_id"] for r in results], ["call_1", "call_2", "call_3"])
        self.assertTrue(all(r["type"] == "tool_result" and isinstance(r["content"], str) for r in results))
        self.assertNotIn("is_error", results[0])
        self.assertIn('"found": "seo"', results[0]["content"])
        self.assertTrue(results[1]["is_error"])
        self.assertIn("Onbekende tool", results[1]["content"])
        self.assertTrue(results[2]["is_error"])
        self.assertIn("stuk", results[2]["content"])

        self.assertEqual([s["tool"] for s in result.steps], ["lookup", "bestaat_niet", "broken"])
        self.assertEqual(result.steps[0]["step"], 1)
        self.assertEqual(result.steps[0]["arguments"], {"q": "seo", "extra": "weg"})
        trace = result.to_trace()
        self.assertEqual(set(trace), {"model", "steps", "usage", "stopped_reason"})

    def test_last_step_sends_tool_choice_none(self):
        agent = Agent(name="t", instructions="", tools=[lookup], model="claude-sonnet-5-5", max_steps=2)
        result = self._run(agent, [
            _response([_tool_use("c1", "lookup", {"q": "a"})], stop_reason="tool_use"),
            _response([_text("eind")]),
        ])
        self.assertEqual([c["tool_choice"] for c in self.fake.calls], [{"type": "auto"}, {"type": "none"}])
        self.assertEqual(result.output, "eind")
        self.assertEqual(result.stopped_reason, "completed")

    def test_max_steps_when_model_keeps_calling_tools(self):
        agent = Agent(name="t", instructions="", tools=[lookup], model="claude-sonnet-5-5", max_steps=2)
        result = self._run(agent, [
            _response([_tool_use("c1", "lookup", {"q": "a"})], stop_reason="tool_use"),
            _response([_tool_use("c2", "lookup", {"q": "b"})], stop_reason="tool_use"),
        ])
        self.assertEqual(result.stopped_reason, "max_steps")

    def test_max_tokens_stop_gives_incomplete_reason(self):
        agent = Agent(name="t", instructions="", tools=[lookup], model="claude-sonnet-5-5")
        # Ook met een (afgekapte) tool-aanroep erbij: niet uitvoeren, eindigen.
        result = self._run(agent, [_response(
            [_text('{"half": '), _tool_use("c1", "lookup", {"q": "a"})], stop_reason="max_tokens",
        )])
        self.assertEqual(result.incomplete_reason, "max_output_tokens")
        self.assertEqual(result.output, '{"half":')
        self.assertEqual(result.steps, [])
        self.assertEqual(len(self.fake.calls), 1)

    def test_refusal_gives_content_filter(self):
        agent = Agent(name="t", instructions="", tools=[], model="claude-sonnet-5-5")
        result = self._run(agent, [_response([], stop_reason="refusal")])
        self.assertEqual(result.incomplete_reason, "content_filter")
        self.assertEqual(result.output, "")

    def test_soft_time_limit_propagates(self):
        @tool("slow", "Duurt te lang.")
        def slow(ctx):
            raise SoftTimeLimitExceeded()

        agent = Agent(name="t", instructions="", tools=[slow], model="claude-sonnet-5-5")
        with self.assertRaises(SoftTimeLimitExceeded):
            self._run(agent, [_response([_tool_use("c1", "slow", {})], stop_reason="tool_use")])
        self.assertTrue(self.fake.closed)

    # --- fouten en terugval ----------------------------------------------------------------

    def test_unknown_model_falls_back_to_default_for_rest_of_run(self):
        not_found = anthropic.NotFoundError(
            "model: claude-foo", response=httpx2.Response(404, request=REQUEST),
            body={"type": "error", "error": {"type": "not_found_error", "message": "model: claude-foo"}},
        )
        agent = Agent(name="t", instructions="", tools=[lookup], model="claude-foo")
        with self.assertLogs("app.services.anthropic.client", level="WARNING"):
            result = self._run(agent, [
                not_found,
                _response([_tool_use("c1", "lookup", {"q": "a"})], stop_reason="tool_use", model=DEFAULT_MODEL),
                _response([_text("ok")], model=DEFAULT_MODEL),
            ])
        self.assertEqual([c["model"] for c in self.fake.calls], ["claude-foo", DEFAULT_MODEL, DEFAULT_MODEL])
        self.assertEqual(result.model, DEFAULT_MODEL)
        self.assertEqual(result.output, "ok")

    def test_sdk_error_is_translated(self):
        agent = Agent(name="t", instructions="", tools=[], model="claude-sonnet-5-5")
        error = anthropic.RateLimitError("te veel", response=httpx2.Response(429, request=REQUEST), body=None)
        with self.assertRaises(AnthropicServiceError) as ctx:
            self._run(agent, [error])
        self.assertEqual(ctx.exception.code, "rate_limited")
        self.assertTrue(self.fake.closed)

    def test_records_serving_model(self):
        # Server-side fallback na een weigering: het antwoordende model telt.
        agent = Agent(name="t", instructions="", tools=[], model="claude-opus-5-5")
        result = self._run(agent, [_response([_text("ok")], model="claude-opus-5")])
        self.assertEqual(result.model, "claude-opus-5")


if __name__ == "__main__":
    unittest.main()
