"""Modelregister (resolve_model), terugval op het standaardmodel en Instellingen › AI-modellen.

Database: SQLite in het geheugen met alleen `ai_model_settings`. Geen echte API-aanroepen.
"""
import importlib.util
import logging
import pathlib
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import anthropic
import httpx2
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import AIModelSetting
from app.db.session import get_db
from app.features.settings.router import router as settings_router
from app.services import ai_models
from app.services.ai_models import DEFAULT_MODEL
from app.services.anthropic import client as claude
from app.services.anthropic.client import AnthropicServiceError

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
SETTINGS = SimpleNamespace(anthropic_api_key="test-key", anthropic_timeout_seconds=300.0)


def _memory_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, NOW.isoformat))
    AIModelSetting.__table__.create(engine)
    return sessionmaker(bind=engine)


def _reset_caches():
    ai_models.invalidate_cache()
    ai_models._available_cache = None
    ai_models._available_cache_until = 0.0
    ai_models._warned.clear()


class ResolveModelTest(unittest.TestCase):
    def setUp(self):
        self.Session = _memory_db()
        patcher = patch.object(ai_models, "SessionLocal", self.Session)
        patcher.start()
        self.addCleanup(patcher.stop)
        _reset_caches()
        self.addCleanup(_reset_caches)

    def _save(self, key, model):
        with self.Session() as db:
            db.merge(AIModelSetting(function_key=key, model=model))
            db.commit()
        ai_models.invalidate_cache()

    def test_registry(self):
        keys = [f.key for f in ai_models.FUNCTIONS]
        self.assertEqual(len(keys), len(set(keys)))
        for key in ("blog_text", "landing_page", "seo_meta", "page_types", "launch_nulmeting", "launch_geo",
                    "launch_quarterly", "launch_content_analysis", "fix_prompt", "schema_markup",
                    "competitor_analysis", "content_brief", "monthly_report", "proposal", "competitor_overview",
                    "keyword_detail", "keyword_research", "customer_profile", "ai_visibility", "google_updates",
                    "competitor_monitor", "launch_ai_review", "content_page_topics", "content_page_rewrite"):
            self.assertIn(key, ai_models.FUNCTION_KEYS)
        self.assertTrue(all(len(f.key) <= 50 for f in ai_models.FUNCTIONS))

    def test_no_row_gives_default(self):
        self.assertEqual(ai_models.resolve_model("blog_text"), DEFAULT_MODEL)

    def test_valid_row(self):
        self._save("competitor_analysis", "claude-opus-5-5")
        self.assertEqual(ai_models.resolve_model("competitor_analysis"), "claude-opus-5-5")
        self.assertEqual(ai_models.resolve_model("blog_text"), DEFAULT_MODEL)

    def test_gpt_row_is_rejected_with_warning(self):
        self._save("blog_text", "gpt-6-luna")
        with self.assertLogs("app.services.ai_models", level="WARNING") as logs:
            self.assertEqual(ai_models.resolve_model("blog_text"), DEFAULT_MODEL)
        self.assertIn("gpt-6-luna", logs.output[0])

    def test_empty_row_gives_default(self):
        self._save("blog_text", "   ")
        self.assertEqual(ai_models.resolve_model("blog_text"), DEFAULT_MODEL)

    def test_db_error_gives_default(self):
        def broken():
            raise OperationalError("select", {}, Exception("db weg"))

        with patch.object(ai_models, "SessionLocal", broken), \
                self.assertLogs("app.services.ai_models", level="WARNING"):
            self.assertEqual(ai_models.resolve_model("seo_meta"), DEFAULT_MODEL)

    def test_unknown_key_raises(self):
        with self.assertRaises(ValueError):
            ai_models.resolve_model("bestaat_niet")

    def test_cache_until_invalidated(self):
        self._save("seo_meta", "claude-opus-5-5")
        self.assertEqual(ai_models.resolve_model("seo_meta"), "claude-opus-5-5")
        with self.Session() as db:
            db.merge(AIModelSetting(function_key="seo_meta", model="claude-haiku-5-5"))
            db.commit()
        self.assertEqual(ai_models.resolve_model("seo_meta"), "claude-opus-5-5")  # nog uit de cache
        ai_models.invalidate_cache()
        self.assertEqual(ai_models.resolve_model("seo_meta"), "claude-haiku-5-5")


# ---------------------------------------------------------------------------------------------
# Terugval in de client
# ---------------------------------------------------------------------------------------------


class Out(BaseModel):
    ok: bool


def _response(text='{"ok": true}', stop_reason="end_turn", model=DEFAULT_MODEL):
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_creation_input_tokens=None,
                            cache_read_input_tokens=None, iterations=None)
    content = [SimpleNamespace(type="thinking", thinking="")]
    if text is not None:
        content.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(content=content, stop_reason=stop_reason, stop_details=None, usage=usage, model=model)


class _Stream:
    def __init__(self, owner, kwargs):
        self.owner, self.kwargs = owner, kwargs

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.owner._next(self.kwargs, "stream")


class FakeClient:
    def __init__(self, *items):
        self.items = list(items)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(
            create=lambda **kw: self._next(kw, "create"),
            stream=lambda **kw: _Stream(self, kw),
        ))

    def _next(self, kwargs, how):
        self.calls.append((how, kwargs))
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _not_found(model="claude-foo"):
    return anthropic.NotFoundError(
        f"model: {model}", response=httpx2.Response(404, request=REQUEST),
        body={"type": "error", "error": {"type": "not_found_error", "message": f"model: {model}"}},
    )


def _bad_request(message):
    return anthropic.BadRequestError(
        message, response=httpx2.Response(400, request=REQUEST),
        body={"type": "error", "error": {"type": "invalid_request_error", "message": message}},
    )


class ModelFallbackTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(claude, "settings", SETTINGS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_parse_structured_retries_once_with_default_on_404(self):
        fake = FakeClient(_not_found(), _response())
        with self.assertLogs("app.services.anthropic.client", level="WARNING"):
            result = claude.parse_structured(system="s", prompt="p", output_model=Out, model="claude-foo", client=fake)
        self.assertEqual([kw["model"] for _, kw in fake.calls], ["claude-foo", DEFAULT_MODEL])
        self.assertEqual(result.model, DEFAULT_MODEL)
        self.assertTrue(result.fallback_used)
        self.assertTrue(result.parsed.ok)

    def test_create_text_retries_once_with_default_on_404(self):
        fake = FakeClient(_not_found(), _response(text="Hallo"))
        with self.assertLogs("app.services.anthropic.client", level="WARNING"):
            result = claude.create_text(system="s", prompt="p", model="claude-foo", client=fake)
        self.assertEqual([kw["model"] for _, kw in fake.calls], ["claude-foo", DEFAULT_MODEL])
        self.assertEqual(result.text, "Hallo")
        self.assertEqual(result.model, DEFAULT_MODEL)
        self.assertTrue(result.fallback_used)

    def test_bad_request_about_model_also_falls_back(self):
        fake = FakeClient(_bad_request("model: unknown model 'claude-oops'"), _response(text="x"))
        with self.assertLogs("app.services.anthropic.client", level="WARNING"):
            claude.create_text(system="s", prompt="p", model="claude-oops", client=fake)
        self.assertEqual(len(fake.calls), 2)

    def test_other_bad_request_is_not_retried(self):
        fake = FakeClient(_bad_request("messages: text content blocks must be non-empty"))
        with self.assertRaises(AnthropicServiceError):
            claude.create_text(system="s", prompt="p", model="claude-opus-5-5", client=fake)
        self.assertEqual(len(fake.calls), 1)

    def test_default_model_is_not_retried(self):
        fake = FakeClient(_not_found(DEFAULT_MODEL))
        with self.assertRaises(AnthropicServiceError):
            claude.create_text(system="s", prompt="p", client=fake)
        self.assertEqual(len(fake.calls), 1)

    def test_fallback_failure_is_translated(self):
        fake = FakeClient(_not_found(), _not_found(DEFAULT_MODEL))
        with self.assertLogs("app.services.anthropic.client", level="WARNING"), \
                self.assertRaises(AnthropicServiceError):
            claude.create_text(system="s", prompt="p", model="claude-foo", client=fake)


class CreateTextTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(claude, "settings", SETTINGS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_request_and_result(self):
        fake = FakeClient(_response(text="Tekst", model="claude-opus-5-5"))
        result = claude.create_text(system="sys", prompt="vraag", model="claude-opus-5-5", effort="high",
                                    max_tokens=8000, client=fake)
        ((how, kw),) = fake.calls
        self.assertEqual(how, "create")
        self.assertEqual(kw["model"], "claude-opus-5-5")
        self.assertEqual(kw["system"], "sys")
        self.assertEqual(kw["messages"], [{"role": "user", "content": "vraag"}])
        self.assertEqual(kw["output_config"], {"effort": "high"})
        self.assertEqual(kw["max_tokens"], 8000)
        self.assertEqual(kw["betas"], [claude.FALLBACK_BETA])
        self.assertEqual(kw["fallbacks"], "default")
        for forbidden in ("temperature", "thinking"):
            self.assertNotIn(forbidden, kw)
        self.assertEqual(result.text, "Tekst")
        self.assertEqual(result.stop_reason, "end_turn")
        self.assertIsNone(result.incomplete_reason)
        self.assertEqual(result.usage, {"input_tokens": 10, "output_tokens": 5})
        self.assertFalse(result.fallback_used)

    def test_streams_for_large_max_tokens_or_on_request(self):
        fake = FakeClient(_response(text="a"), _response(text="b"), _response(text="c"))
        claude.create_text(system="s", prompt="p", max_tokens=32000, client=fake)
        claude.create_text(system="s", prompt="p", max_tokens=4000, stream=True, client=fake)
        claude.create_text(system="s", prompt="p", max_tokens=32000, stream=False, client=fake)
        self.assertEqual([how for how, _ in fake.calls], ["stream", "stream", "create"])

    def test_stop_reasons_map_to_incomplete_reason(self):
        for stop_reason, expected in (("max_tokens", "max_output_tokens"), ("refusal", "content_filter"),
                                      ("end_turn", None)):
            with self.subTest(stop_reason=stop_reason):
                result = claude.create_text(system="s", prompt="p",
                                            client=FakeClient(_response(text="half", stop_reason=stop_reason)))
                self.assertEqual(result.incomplete_reason, expected)
                self.assertEqual(result.text, "half")

    def test_missing_text_is_empty_string(self):
        result = claude.create_text(system="s", prompt="p", client=FakeClient(_response(text=None)))
        self.assertEqual(result.text, "")

    def test_not_configured(self):
        with patch.object(claude, "settings", SimpleNamespace(anthropic_api_key=" ", anthropic_timeout_seconds=1)):
            with self.assertRaises(AnthropicServiceError) as ctx:
                claude.create_text(system="s", prompt="p", client=FakeClient())
        self.assertEqual(ctx.exception.code, "not_configured")

    def test_unknown_effort(self):
        with self.assertRaises(ValueError):
            claude.create_text(system="s", prompt="p", effort="minimal", client=FakeClient())

    def test_list_model_ids(self):
        fake = SimpleNamespace(models=SimpleNamespace(list=lambda: [SimpleNamespace(id="claude-sonnet-5-5"),
                                                                    SimpleNamespace(id="claude-opus-5-5")]))
        self.assertEqual(claude.list_model_ids(client=fake), ["claude-sonnet-5-5", "claude-opus-5-5"])


# ---------------------------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------------------------


class AIModelEndpointsTest(unittest.TestCase):
    def setUp(self):
        self.Session = _memory_db()
        patcher = patch.object(ai_models, "SessionLocal", self.Session)
        patcher.start()
        self.addCleanup(patcher.stop)
        _reset_caches()
        self.addCleanup(_reset_caches)
        self.api_models = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]
        patcher = patch.object(claude, "list_model_ids", side_effect=lambda: list(self.api_models))
        self.list_ids = patcher.start()
        self.addCleanup(patcher.stop)

        app = FastAPI()
        app.include_router(settings_router)

        def override_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: "user-1"
        self.client = TestClient(app)

    def _by_key(self, payload):
        return {f["key"]: f for f in payload["functions"]}

    def test_get_defaults(self):
        res = self.client.get("/api/settings/ai-models")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["default_model"], DEFAULT_MODEL)
        self.assertEqual(data["available_models"], self.api_models)
        self.assertEqual(data["available_models_source"], "api")
        self.assertEqual([f["key"] for f in data["functions"]], [f.key for f in ai_models.FUNCTIONS])
        self.assertEqual(data["groups"][0], "Content")
        blog = self._by_key(data)["blog_text"]
        self.assertEqual(blog, {"key": "blog_text", "label": "Blogtekst", "group": "Content", "model": None,
                                "effective_model": DEFAULT_MODEL, "valid": True})

    def test_put_saves_clears_and_validates(self):
        res = self.client.put("/api/settings/ai-models", json={"models": {
            "competitor_analysis": "  claude-opus-5-5 ",
            "blog_text": "claude-foo",
            "seo_meta": "gpt-6-luna",
        }})
        self.assertEqual(res.status_code, 200)
        by_key = self._by_key(res.json())
        self.assertEqual(by_key["competitor_analysis"]["model"], "claude-opus-5-5")
        self.assertTrue(by_key["competitor_analysis"]["valid"])
        self.assertEqual(by_key["blog_text"]["effective_model"], "claude-foo")
        self.assertFalse(by_key["blog_text"]["valid"])  # niet in de lijst van Anthropic
        self.assertEqual(by_key["seo_meta"]["effective_model"], DEFAULT_MODEL)
        self.assertFalse(by_key["seo_meta"]["valid"])

        with self.Session() as db:
            row = db.get(AIModelSetting, "competitor_analysis")
            self.assertEqual((row.model, row.updated_by), ("claude-opus-5-5", "user-1"))
        # Cache is geleegd: resolve_model ziet de nieuwe keuze meteen.
        self.assertEqual(ai_models.resolve_model("competitor_analysis"), "claude-opus-5-5")

        res = self.client.put("/api/settings/ai-models", json={"models": {"competitor_analysis": "", "blog_text": None}})
        self.assertEqual(res.status_code, 200)
        by_key = self._by_key(res.json())
        self.assertIsNone(by_key["competitor_analysis"]["model"])
        self.assertIsNone(by_key["blog_text"]["model"])
        self.assertEqual(by_key["seo_meta"]["model"], "gpt-6-luna")  # niet meegestuurd: blijft staan
        with self.Session() as db:
            self.assertIsNone(db.get(AIModelSetting, "competitor_analysis"))
        self.assertEqual(ai_models.resolve_model("competitor_analysis"), DEFAULT_MODEL)

    def test_put_unknown_key_is_422_and_saves_nothing(self):
        res = self.client.put("/api/settings/ai-models", json={"models": {
            "blog_text": "claude-opus-5-5", "bestaat_niet": "claude-opus-5-5",
        }})
        self.assertEqual(res.status_code, 422)
        with self.Session() as db:
            self.assertIsNone(db.get(AIModelSetting, "blog_text"))

    def test_static_list_when_api_fails(self):
        self.list_ids.side_effect = AnthropicServiceError("geen sleutel", code="not_configured")
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.client.put("/api/settings/ai-models", json={"models": {"blog_text": "claude-foo"}})
        data = self.client.get("/api/settings/ai-models").json()
        self.assertEqual(data["available_models_source"], "static")
        self.assertEqual(data["available_models"], list(ai_models.STATIC_AVAILABLE_MODELS))
        # Zonder lijst uit de API telt elke claude-naam als geldig.
        self.assertTrue(self._by_key(data)["blog_text"]["valid"])

    def test_available_models_are_cached(self):
        self.client.get("/api/settings/ai-models")
        self.client.get("/api/settings/ai-models")
        self.assertEqual(self.list_ids.call_count, 1)


# ---------------------------------------------------------------------------------------------
# Migratie 0071: welke rijen er uit de env komen
# ---------------------------------------------------------------------------------------------


class MigrationSeedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0071_ai_model_settings.py"
        spec = importlib.util.spec_from_file_location("migration_0071", path)
        cls.migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.migration)

    def test_revision_chain(self):
        self.assertEqual((self.migration.revision, self.migration.down_revision), ("0071", "0070"))

    def test_defaults_only_seed_competitor_analysis(self):
        self.assertEqual(self.migration.seed_rows({}),
                         [{"function_key": "competitor_analysis", "model": "claude-opus-5-5"}])

    def test_env_values_that_differ_are_seeded(self):
        rows = self.migration.seed_rows({
            "ANTHROPIC_MODEL": "claude-sonnet-5-5",
            "CONTENT_BRIEF_MODEL": "claude-opus-5-5",
            "RESEARCH_MODEL": " ",
            "LAUNCH_SCAN_AI_REVIEW_MODEL": "claude-haiku-5-5",
            "OPENAI_BLOG_MODEL": "gpt-6-luna",
        })
        self.assertEqual(rows, [
            {"function_key": "content_brief", "model": "claude-opus-5-5"},
            {"function_key": "launch_ai_review", "model": "claude-haiku-5-5"},
        ])
        keys = {key for _, _, key in self.migration.ENV_SEED}
        self.assertTrue(keys <= ai_models.FUNCTION_KEYS)


if __name__ == "__main__":
    unittest.main()
