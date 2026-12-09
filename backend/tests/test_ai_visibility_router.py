"""Endpoints van het scherm AI-zichtbaarheid (features/ai_visibility/router.py) en de mapper.

In-memory SQLite; de taak (`run_ai_visibility_task.delay`) is vervangen en het promptvoorstel
(`suggest.gather`/`suggest.suggest`) is nep: geen netwerk, geen Celery en geen Claude. De
opgeslagen data komt uit de echte rekenregels (`compute.build_data`). "Maak taken" maakt echte
kaarten op de werkvoorraad, in dezelfde wegwerpdatabase.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerAiVisibility as Row, CustomerWebsite, WorkItem
from app.db.session import get_db
from app.features.ai_visibility import router as router_module
from app.features.ai_visibility.router import router
from app.features.ai_visibility.services import advice as advice_service
from app.features.ai_visibility.services import suggest as suggest_service
from app.features.ai_visibility.services.suggest import SuggestError, SuggestInput, SuggestResult
from app.features.customers.profile import CustomerProfile
from app.worker.tasks import run_ai_visibility_task
from tests.test_ai_visibility_compute import build

USER = "user-1"
SUGGESTIONS = {
    "generated_at": "2026-12-03T10:00:00+00:00", "model": "claude-sonnet-5-5",
    "items": [{"prompt": "Welk bedrijf verhuurt koffiekarren in Utrecht?", "topic": "Koffiekar", "reason": "Regio."}],
    "sources": {"keywords": 3, "queries": 2, "existing_prompts": 2},
}


def _now():
    return datetime.now(timezone.utc)


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://klant.nl/",
                                   domain="klant.nl", gsc_property="sc-domain:klant.nl", created_by=USER,
                                   created_at=_now(), updated_at=_now(),
                                   profile={"service_area": "Utrecht", "services": [{"name": "Koffiekar"}]}))
            db.commit()

        self.delay = self._patch(run_ai_visibility_task, "delay", Mock())

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)
        self.data, self.answers = build()

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add_row(self, status="completed", *, updated_at=None, **fields):
        now = _now()
        fields.setdefault("data", self.data)
        fields.setdefault("answers", self.answers)
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=updated_at or now, **fields))
            db.commit()

    def row(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def url(self, suffix="", customer_id=None):
        return f"/api/ai-visibility/customers/{customer_id or self.customer_id}{suffix}"

    def assert_error(self, response, status, detail):
        self.assertEqual((response.status_code, response.json()["detail"]), (status, detail))


class GetTest(_Base):
    def test_none_without_row(self):
        self.assertEqual(self.client.get(self.url()).json(), {
            "status": "none", "error_message": None, "started_at": None, "completed_at": None,
            "updated_at": None, "data": None, "suggestions": None,
        })

    def test_contract(self):
        self.add_row(started_at=_now(), completed_at=_now(), suggestions=SUGGESTIONS)
        body = self.client.get(self.url()).json()
        self.assertEqual(set(body), {"status", "error_message", "started_at", "completed_at", "updated_at", "data",
                                     "suggestions"})
        self.assertEqual(body["status"], "completed")
        self.assertTrue(body["completed_at"].endswith("Z") or body["completed_at"].endswith("+00:00"))
        data = body["data"]
        self.assertEqual(set(data), {"state", "message", "fetched_at", "url", "brand", "own_domain", "quota",
                                     "platforms_tracked", "kpis", "platforms", "prompts", "sources", "daily",
                                     "timeline", "reliability", "reliability_message", "competitors",
                                     "competitors_note", "topics", "analysis_state", "analysis_message",
                                     "advice", "advice_state", "advice_message"})
        self.assertEqual(set(data["timeline"]), {"mentioned_weeks", "sov_lines", "sov_weeks"})
        self.assertEqual(set(data["sources"][0]), {"domain", "share", "prompts", "is_own"})
        self.assertEqual(set(data["kpis"]), {"share_of_voice", "mentioned", "cited", "avg_position", "sentiment"})
        self.assertEqual(data["kpis"]["share_of_voice"],
                         {"value": 12.5, "best_competitor": {"domain": "concurrent.nl", "value": 37.5}})
        self.assertIsNone(data["kpis"]["sentiment"])
        self.assertEqual(set(data["platforms"][0]), {"key", "label", "mentioned", "cited", "total", "top_competitor",
                                                     "trend_week"})
        prompt = data["prompts"][0]
        self.assertEqual(set(prompt), {"prompt_id", "prompt", "location", "lang", "badge", "summary", "platforms"})
        self.assertEqual(set(prompt["platforms"][0]), {"key", "tracked", "mentioned", "cited", "rank"})
        self.assertEqual(body["suggestions"], SUGGESTIONS)

    def test_invalid_data_is_hidden(self):
        self.add_row(data={"state": "onbekend"}, suggestions={"items": "rommel"})
        body = self.client.get(self.url()).json()
        self.assertEqual((body["status"], body["data"], body["suggestions"]), ("completed", None, None))

    def test_stale_run_recovered(self):
        self.add_row(status="running", updated_at=_now() - timedelta(minutes=20))
        body = self.client.get(self.url()).json()
        self.assertEqual((body["status"], body["error_message"]), ("failed", router_module.MESSAGES["stale"]))
        self.assertEqual(body["data"]["state"], "ok")  # vorige meting blijft staan

    def test_active_run_not_recovered(self):
        self.add_row(status="running")
        self.assertEqual(self.client.get(self.url()).json()["status"], "running")

    def test_unknown_customer(self):
        self.assert_error(self.client.get(self.url(customer_id="bestaat-niet")), 404, "Klant niet gevonden.")


class RefreshTest(_Base):
    def test_creates_pending_row(self):
        response = self.client.post(self.url("/refresh"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "pending")
        self.delay.assert_called_once_with(self.customer_id)
        self.assertEqual(self.row().created_by, USER)

    def test_from_completed_keeps_data(self):
        self.add_row(error_message="oud")
        body = self.client.post(self.url("/refresh")).json()
        self.assertEqual((body["status"], body["error_message"], body["data"]["state"]), ("pending", None, "ok"))

    def test_from_suggestion_only_row(self):
        self.add_row(status="none", data=None, answers=None, suggestions=SUGGESTIONS)
        body = self.client.post(self.url("/refresh")).json()
        self.assertEqual((body["status"], body["suggestions"]), ("pending", SUGGESTIONS))

    def test_conflict_while_running(self):
        self.add_row(status="running")
        self.assert_error(self.client.post(self.url("/refresh")), 409, router_module.MESSAGES["running"])
        self.delay.assert_not_called()

    def test_stale_run_can_restart(self):
        self.add_row(status="running", updated_at=_now() - timedelta(minutes=20))
        self.assertEqual(self.client.post(self.url("/refresh")).json()["status"], "pending")

    def test_queue_unreachable(self):
        self.delay.side_effect = RuntimeError("redis weg")
        self.assert_error(self.client.post(self.url("/refresh")), 503, router_module.MESSAGES["not_queued"])
        self.assertEqual(self.row().status, "failed")

    def test_unknown_customer(self):
        self.assertEqual(self.client.post(self.url("/refresh", customer_id="x")).status_code, 404)


class PromptDetailTest(_Base):
    def test_detail(self):
        self.add_row()
        response = self.client.get(self.url("/prompts/101"))
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(set(body), {"prompt_id", "prompt", "fetched_at", "platforms"})
        self.assertEqual([p["platform"] for p in body["platforms"]], ["aio", "aim", "chatgpt"])
        self.assertEqual(set(body["platforms"][0]), {"platform", "label", "tracked", "mentioned", "cited", "rank",
                                                     "rank_yesterday", "rank_week_ago", "rank_month_ago",
                                                     "measured_yesterday", "measured_week_ago", "measured_month_ago",
                                                     "analyzed", "sentiment", "traits", "position", "brands_count",
                                                     "answer_text", "mention_sentences", "links"})
        self.assertEqual(set(body["platforms"][0]["links"][0]), {"url", "title", "rank", "kind", "is_own"})

    def test_not_found(self):
        self.assertEqual(self.client.get(self.url("/prompts/101")).status_code, 404)  # geen rij
        self.add_row()
        self.assert_error(self.client.get(self.url("/prompts/555")), 404, router_module.MESSAGES["prompt"])
        self.assertEqual(self.client.get(self.url("/prompts/101", customer_id="x")).status_code, 404)


class SuggestionsTest(_Base):
    def setUp(self):
        super().setUp()
        self.configured = self._patch(suggest_service.claude, "is_configured", Mock(return_value=True))
        self.gather = self._patch(suggest_service, "gather", Mock(side_effect=self._gather))
        self.suggest = self._patch(suggest_service, "suggest", Mock(return_value=SuggestResult(
            suggestions=SUGGESTIONS, usage={"input_tokens": 1000, "output_tokens": 500}, model="claude-sonnet-5-5")))

    def _gather(self, site, profile, *, brand, domain, stored_data=None):
        return SuggestInput(brand=brand, domain=domain, profile=profile or CustomerProfile())

    def test_creates_row_and_saves(self):
        response = self.client.post(self.url("/prompt-suggestions"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), SUGGESTIONS)
        site, profile = self.gather.call_args.args
        self.assertEqual((site.base_url, site.gsc_property), ("https://klant.nl/", "sc-domain:klant.nl"))
        self.assertEqual(profile.service_area, "Utrecht")
        self.assertEqual(self.gather.call_args.kwargs, {"brand": "Klant", "domain": "klant.nl", "stored_data": None})
        row = self.row()
        self.assertEqual((row.status, row.suggestions, row.data), ("none", SUGGESTIONS, None))
        self.assertEqual((row.ai_usage["calls"], row.ai_usage["input_tokens"]), (1, 1000))
        self.assertEqual(self.client.get(self.url()).json()["status"], "none")

    def test_existing_row_keeps_run(self):
        self.add_row(status="running")
        self.assertEqual(self.client.post(self.url("/prompt-suggestions")).status_code, 200)
        row = self.row()
        self.assertEqual((row.status, row.suggestions), ("running", SUGGESTIONS))
        self.assertEqual(self.gather.call_args.kwargs["stored_data"]["state"], "ok")

    def test_not_configured(self):
        self.configured.return_value = False
        self.assert_error(self.client.post(self.url("/prompt-suggestions")), 503,
                          suggest_service.MESSAGES["not_configured"])
        self.gather.assert_not_called()

    def test_claude_error(self):
        self.suggest.side_effect = SuggestError(suggest_service.MESSAGES["timeout"], "claude_error")
        self.assert_error(self.client.post(self.url("/prompt-suggestions")), 502, suggest_service.MESSAGES["timeout"])
        self.assertIsNone(self.row())

    def test_busy(self):
        slots = router_module._SUGGESTION_SLOTS
        slots.acquire()
        slots.acquire()
        try:
            self.assert_error(self.client.post(self.url("/prompt-suggestions")), 429, router_module.MESSAGES["busy"])
        finally:
            slots.release()
            slots.release()

    def test_unknown_customer(self):
        self.assertEqual(self.client.post(self.url("/prompt-suggestions", customer_id="x")).status_code, 404)


ADVICE_TEXTS = [
    ("Maak het profiel op concurrent.nl compleet (meest geciteerde bron) – met reviews en prijsindicatie.", "links"),
    ("Schrijf een pagina over koffiekar huren in Utrecht.", "content"),
    ("Voeg structured data toe. " + "Lang " * 60, "techniek"),
]


def advice_data(data, texts=ADVICE_TEXTS):
    items = [{"key": advice_service.item_key(text), "text": text, "kind": kind} for text, kind in texts]
    return {**data, "advice": {"items": items, "generated_at": "2026-12-03T10:00:00+00:00",
                               "model": "claude-sonnet-5-5"}, "advice_state": "ok"}


class AdviceTasksTest(_Base):
    def cards(self):
        with self.Session() as db:
            return {c.id: c for c in db.query(WorkItem).all()}

    def post(self, customer_id=None):
        return self.client.post(self.url("/advice/tasks", customer_id=customer_id))

    def test_creates_cards_and_saves_ids(self):
        self.add_row(data=advice_data(self.data))
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()["data"]["advice"]["items"]
        self.assertEqual(set(items[0]), {"key", "text", "kind", "task_id"})
        cards = self.cards()
        self.assertEqual(len(cards), 3)
        self.assertEqual(self.row().tasks, {i["key"]: i["task_id"] for i in items})
        for item, (text, kind) in zip(items, ADVICE_TEXTS):
            card = cards[item["task_id"]]
            # Komt binnen als kans (nog niet ingepland), met standaard ernst en moeite.
            self.assertEqual((card.customer_website_id, card.source, card.kind, card.status, card.created_by),
                             (self.customer_id, "manual", kind, "kans", USER))
            self.assertEqual((card.severity, card.effort), ("middel", "middel"))
            self.assertTrue(card.note.startswith(text.strip()))
            self.assertIn("Uit AI-zichtbaarheid (advies van 03-12-2026).", card.note)
        self.assertEqual(cards[items[0]["task_id"]].title, ADVICE_TEXTS[0][0])
        long_title = cards[items[2]["task_id"]].title
        self.assertTrue(long_title.endswith("…"))
        self.assertLessEqual(len(long_title), router_module.TASK_TITLE_CHARS)
        # GET geeft dezelfde task_id's.
        self.assertEqual(self.client.get(self.url()).json()["data"]["advice"]["items"], items)

    def test_second_click_no_duplicates(self):
        self.add_row(data=advice_data(self.data))
        first = self.post().json()["data"]["advice"]["items"]
        second = self.post().json()["data"]["advice"]["items"]
        self.assertEqual(first, second)
        self.assertEqual(len(self.cards()), 3)
        # Ook na inplannen (kans → Te doen) telt de kaart als "op het bord".
        with self.Session() as db:
            db.get(WorkItem, first[0]["task_id"]).status = "todo"
            db.commit()
        self.assertEqual(self.post().json()["data"]["advice"]["items"], first)
        self.assertEqual(len(self.cards()), 3)

    def test_removed_card_recreated(self):
        self.add_row(data=advice_data(self.data))
        items = self.post().json()["data"]["advice"]["items"]
        removed = items[1]["task_id"]
        with self.Session() as db:
            db.get(WorkItem, removed).status = "removed"
            db.commit()
        # Een verwijderde kaart telt niet als "op het bord".
        self.assertIsNone(self.client.get(self.url()).json()["data"]["advice"]["items"][1]["task_id"])
        again = self.post().json()["data"]["advice"]["items"]
        self.assertEqual(len(self.cards()), 4)
        self.assertNotIn(again[1]["task_id"], (None, removed))
        self.assertEqual((again[0]["task_id"], again[2]["task_id"]), (items[0]["task_id"], items[2]["task_id"]))
        self.assertEqual(self.row().tasks[items[1]["key"]], again[1]["task_id"])

    def test_new_advice_keeps_existing_cards(self):
        # Na nieuw advies houdt een gelijk punt zijn kaart; alleen het nieuwe punt krijgt er een.
        self.add_row(data=advice_data(self.data))
        first = self.post().json()["data"]["advice"]["items"]
        with self.Session() as db:
            db.get(Row, self.customer_id).data = advice_data(self.data, [ADVICE_TEXTS[0], ("Nieuw punt.", "content")])
            db.commit()
        items = self.post().json()["data"]["advice"]["items"]
        self.assertEqual(items[0]["task_id"], first[0]["task_id"])
        self.assertEqual(len(self.cards()), 4)
        self.assertEqual(len(self.row().tasks), 4)

    def test_no_advice(self):
        self.assert_error(self.post(), 409, router_module.MESSAGES["no_advice"])  # geen rij
        self.add_row()
        self.assert_error(self.post(), 409, router_module.MESSAGES["no_advice"])  # data zonder advies
        self.assertEqual(self.cards(), {})

    def test_unknown_customer(self):
        self.assert_error(self.post(customer_id="bestaat-niet"), 404, "Klant niet gevonden.")


if __name__ == "__main__":
    unittest.main()
