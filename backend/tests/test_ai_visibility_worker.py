"""De taak van het scherm AI-zichtbaarheid (features/ai_visibility/worker/refresh.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. De ProRankTracker-client is nep (de
fixtures uit test_ai_visibility_compute); `prt_enrich` en de rekenregels zijn echt. Claude is nep
(`FakeClaude` uit test_ai_visibility_analyze voor de analyse, `FakeAdvice` uit
test_ai_visibility_advice voor het advies) en staat standaard uit. Geen netwerk.
De taak draait direct via `.run(...)`.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, CustomerAiVisibility as Row, CustomerCompetitorOverview, CustomerWebsite
from app.features.ai_visibility.mappers import to_detail, to_response
from app.features.ai_visibility.services import advice, analyze
from app.features.ai_visibility.worker import refresh as worker
from app.services.anthropic.client import AnthropicServiceError
from app.services.proranktracker.client import ProRankTrackerServiceError
from tests.test_ai_visibility_advice import FakeAdvice
from tests.test_ai_visibility_analyze import FakeClaude
from tests.test_ai_visibility_compute import OVERVIEW, QUOTA, RECORDS, REPORT, URL_ID

USER = "user-1"
SUGGESTIONS = {"generated_at": "2026-12-01T00:00:00+00:00", "model": "claude-sonnet-5-5",
               "items": [{"prompt": "Vraag?", "topic": "Dienst", "reason": None}],
               "sources": {"keywords": 1, "queries": 0, "existing_prompts": 2}}


def fake_report(url_id=None, **kwargs):
    return REPORT if url_id is not None else OVERVIEW


def fake_records(url_id, prompt, **kwargs):
    assert url_id == URL_ID
    pid = next(p["prompt_id"] for p in REPORT["urls"][0]["prompts"] if p["prompt"] == prompt)
    return RECORDS[pid]


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(worker, "SessionLocal", self.Session)
        self.configured = self._patch(worker.prt, "is_configured", Mock(return_value=True))
        self.report = self._patch(worker.prt, "visibility_report", Mock(side_effect=fake_report))
        self.records = self._patch(worker.prt, "prompt_records", Mock(side_effect=fake_records))
        self.quota = self._patch(worker.prt, "quota", Mock(return_value=QUOTA))
        self.fake = FakeClaude()
        self.advice_fake = FakeAdvice()
        self.advice_calls = Mock(side_effect=self.advice_fake)
        self.claude = self._patch(analyze.claude, "parse_structured", Mock(side_effect=self._claude))
        self.claude_configured = self._patch(analyze.claude, "is_configured", Mock(return_value=False))

        self.customer_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://www.klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=now, updated_at=now))
            db.commit()

    def _claude(self, **kwargs):
        """Eén nep-`parse_structured` voor analyse en advies (dezelfde client-module)."""
        if kwargs.get("output_model") is advice.AdviceOut:
            return self.advice_calls(**kwargs)
        return self.fake(**kwargs)

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add_row(self, status="pending", **fields):
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=now, **fields))
            db.commit()

    def get(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def run_task(self):
        self.assertEqual(worker.run_ai_visibility_task.run(self.customer_id), self.customer_id)
        return self.get()


class RunTest(_Base):
    def test_ok_run(self):
        self.add_row(suggestions=SUGGESTIONS)
        row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("completed", None))
        self.assertIsNotNone(row.started_at)
        self.assertIsNotNone(row.completed_at)
        self.assertEqual(row.suggestions, SUGGESTIONS)  # niet aangeraakt
        self.assertEqual(self.records.call_count, 2)
        self.assertEqual(self.report.call_args_list[1].args, (URL_ID,))

        response = to_response(row)
        self.assertEqual(response.status, "completed")
        data = response.data
        self.assertEqual((data.state, data.url, data.brand, data.own_domain), ("ok", "http://klant.nl", "Klant", "klant.nl"))
        self.assertEqual(data.quota.model_dump(), QUOTA)
        self.assertEqual((data.kpis.mentioned.count, data.kpis.mentioned.total, data.kpis.cited.count),
                         (2, 5, 1))
        self.assertEqual(len(data.prompts), 2)
        self.assertNotIn("answer_text", str(row.data))  # antwoordteksten staan alleen in `answers`
        detail = to_detail(row, 101)
        self.assertEqual(detail.platforms[0].answer_text, "Antwoord AIO")
        self.assertTrue(detail.platforms[0].links[0].is_own)  # www.klant.nl telt als eigen domein

        runs = row.history["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual((runs[0]["mentioned"], runs[0]["total"]), (2, 5))
        self.assertEqual(runs[0]["sov"]["klant.nl"], 12.5)
        # De dagreeks uit `trend` ([50, 75] en een prompt die nooit gezien is) staat in data én history.
        self.assertEqual([d["value"] for d in row.history["daily"]], [25.0, 37.5])
        self.assertEqual(row.history["daily"], row.data["daily"])
        self.assertEqual(data.reliability, None)
        self.assertIn("Nog te weinig gegevens", data.reliability_message)
        self.assertEqual([s.domain for s in data.sources][:2], ["concurrent.nl", "andere.nl"])

    def test_history_one_per_day(self):
        # Oude vorm (een lijst met regels) wordt gelezen en omgezet.
        today = datetime.now(timezone.utc).date().isoformat()
        self.add_row(history=[{"date": "2026-01-01", "mentioned": 9}, {"date": today, "mentioned": 9}])
        row = self.run_task()
        self.assertEqual([(h["date"], h["mentioned"]) for h in row.history["runs"]], [("2026-01-01", 9), (today, 2)])

    def test_daily_grows_over_runs(self):
        # Een eerdere dagreeks blijft staan en wordt aangevuld; de datum komt uit de leeftijd van de records.
        old = [{"date": "2026-01-01", "value": 12.0}]
        self.add_row(history={"runs": [], "daily": old})
        self.records.side_effect = lambda url_id, prompt, **kw: [
            {**r, "last_updated_hours_ago": "6"} for r in fake_records(url_id, prompt)
        ]
        row = self.run_task()
        daily = row.history["daily"]
        self.assertEqual(daily[0], old[0])
        self.assertEqual([d["value"] for d in daily[1:]], [25.0, 37.5])
        self.assertEqual(row.data["daily"], daily)

    def test_not_tracked(self):
        self.report.side_effect = lambda url_id=None, **kw: {"urls": [OVERVIEW["urls"][0]]}
        self.add_row(answers={"101": {"oud": True}}, history=[{"date": "2026-01-01"}])
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.assertEqual((row.data["state"], row.data["kpis"], row.data["quota"]), ("not_tracked", None, QUOTA))
        self.assertEqual(row.answers, {})
        self.assertEqual(row.history, {"runs": [{"date": "2026-01-01"}], "daily": []})  # geen regel zonder cijfers
        self.records.assert_not_called()

    def test_not_configured(self):
        self.configured.return_value = False
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.data["state"]), ("completed", "not_configured"))
        self.report.assert_not_called()
        self.quota.assert_not_called()

    def test_quota_error_does_not_fail(self):
        self.quota.side_effect = ProRankTrackerServiceError("kapot", code="prt_error")
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.data["state"], row.data["quota"]), ("completed", "ok", None))

    def test_prt_error_keeps_previous_data(self):
        previous = {"state": "ok", "fetched_at": "2026-12-01T00:00:00+00:00", "prompts": []}
        self.add_row(status="pending", data=previous, answers={"1": {}}, history=[{"date": "2026-12-01"}])
        self.records.side_effect = ProRankTrackerServiceError("ProRankTracker-fout: limiet", code="prt_error")
        row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_message,
                         "ProRankTracker-data niet opgehaald: ProRankTracker-fout: limiet. Probeer het later opnieuw.")
        self.assertEqual((row.data, row.answers, row.history), (previous, {"1": {}}, [{"date": "2026-12-01"}]))

    def test_unexpected_shape(self):
        self.records.side_effect = TypeError("onverwachte vorm")
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("failed", worker.UNEXPECTED_MESSAGE))

    def test_timeout_and_internal_error(self):
        self.add_row()
        with patch.object(worker, "_run", side_effect=SoftTimeLimitExceeded()):
            row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("failed", worker.TIMEOUT_MESSAGE))

        with self.Session() as db:
            db.get(Row, self.customer_id).status = "pending"
            db.commit()
        with patch.object(worker, "_run", side_effect=RuntimeError("geheim")):
            row = self.run_task()
        self.assertEqual(row.error_message, worker.INTERNAL_MESSAGE.format(detail="RuntimeError"))

    def test_not_pending_does_nothing(self):
        self.add_row(status="completed")
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.report.assert_not_called()

    def test_without_claude_run_succeeds(self):
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.data["analysis_state"]), ("completed", "unavailable"))
        self.assertIn("ANTHROPIC_API_KEY", row.data["analysis_message"])
        self.assertEqual(row.data["competitors"], [])
        self.assertIsNone(row.ai_usage)
        self.claude.assert_not_called()

    def test_no_row(self):
        self.assertEqual(worker.run_ai_visibility_task.run(self.customer_id), self.customer_id)
        self.assertIsNone(self.get())
        self.report.assert_not_called()


class AnalysisTest(_Base):
    def setUp(self):
        super().setUp()
        self.claude_configured.return_value = True

    def test_cache_over_two_runs(self):
        suggestions = {**SUGGESTIONS, "items": [{"prompt": "Vraag?", "topic": "Koffiekar huren", "reason": None}]}
        self.add_row(suggestions=suggestions, ai_usage={"calls": 1, "input_tokens": 500, "output_tokens": 50,
                                                        "cost_usd": 0.1})
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.assertEqual(self.claude.call_count, 3)  # twee prompts en het advies
        self.assertEqual(self.advice_calls.call_count, 1)
        self.assertIn("- Koffiekar huren", self.fake.prompts[0])  # onderwerp uit het promptvoorstel in de lijst
        # Analyse, advies en verbruik in dezelfde eind-UPDATE als data; het voorstel-verbruik blijft meetellen.
        self.assertEqual(len(row.analysis["answers"]), 4)
        self.assertEqual(row.analysis["topics"], {"101": "Koffiekar huren", "102": "Koffiekar huren"})
        self.assertEqual(row.ai_usage, {"calls": 4, "input_tokens": 3500, "output_tokens": 650, "cost_usd": 0.112})
        self.assertEqual(len(row.data["advice"]["items"]), 3)
        self.assertEqual(row.data["advice_state"], "ok")
        self.assertTrue(row.analysis["advice_input_hash"])
        data = to_response(row).data
        self.assertEqual(data.analysis_state, "ok")
        self.assertEqual(data.kpis.sentiment.model_dump(), {"value": 100.0, "label": "positief", "count": 3})
        self.assertEqual(data.kpis.avg_position.model_dump(), {"value": 2.0, "source": "analysis"})
        self.assertEqual([(c.name, c.is_own, c.in_google_top10) for c in data.competitors],
                         [("Concurrent", False, None), ("Klant", True, None), ("Andere", False, None)])
        self.assertEqual([t.topic for t in data.topics], ["Koffiekar huren"])
        detail = to_detail(row, 101)
        self.assertEqual((detail.platforms[0].position, detail.platforms[0].brands_count,
                          detail.platforms[0].traits), (2, 2, ["persoonlijk", "snel"]))

        # Tweede run met dezelfde antwoorden: geen nieuwe aanroepen, verbruik ongewijzigd.
        with self.Session() as db:
            db.get(Row, self.customer_id).status = "pending"
            db.commit()
        first_advice, first_hash = row.data["advice"], row.analysis["advice_input_hash"]
        row = self.run_task()
        self.assertEqual((row.status, self.claude.call_count), ("completed", 3))
        self.assertEqual(row.ai_usage["calls"], 4)
        # Zelfde meting: het advies gaat ongewijzigd mee, zonder aanroep.
        self.assertEqual((row.data["advice"], row.analysis["advice_input_hash"]), (first_advice, first_hash))
        self.assertEqual(row.data["advice_state"], "ok")
        self.assertEqual(len(row.analysis["answers"]), 4)
        self.assertEqual(row.data["analysis_state"], "ok")

    def test_claude_error_keeps_run(self):
        self.claude.side_effect = AnthropicServiceError("Claude is overbelast.", code="rate_limited")
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("completed", None))
        self.assertEqual(row.data["analysis_state"], "unavailable")
        self.assertIn("Claude is overbelast", row.data["analysis_message"])
        self.assertEqual(row.data["kpis"]["mentioned"]["count"], 2)  # de PRT-cijfers staan er gewoon
        self.assertEqual(row.analysis["answers"], {})
        self.assertIsNone(row.ai_usage)
        self.assertEqual((row.data["advice"], row.data["advice_state"]), (None, "unavailable"))

    def test_google_top10_from_overview(self):
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerCompetitorOverview(
                customer_website_id=self.customer_id, status="completed", created_by=USER, created_at=now,
                updated_at=now, raw={"top10": {"concurrent.nl": {"keywords": ["koffiekar"]}}}))
            db.commit()
        self.add_row()
        row = self.run_task()
        by_name = {c["name"]: c["in_google_top10"] for c in row.data["competitors"]}
        self.assertEqual(by_name, {"Concurrent": True, "Klant": False, "Andere": False})
        self.assertIn("Andere wordt in", row.data["competitors_note"])

    def test_not_tracked_keeps_analysis(self):
        self.report.side_effect = lambda url_id=None, **kw: {"urls": [OVERVIEW["urls"][0]]}
        previous = {"answers": {"x": {"brands": []}}, "topics": {"101": "Koffiekar huren"}}
        self.add_row(analysis=previous)
        row = self.run_task()
        self.assertEqual((row.status, row.data["state"], row.analysis), ("completed", "not_tracked", previous))
        self.claude.assert_not_called()


class AdviceTest(_Base):
    def setUp(self):
        super().setUp()
        self.claude_configured.return_value = True

    def rerun(self, **analysis_changes):
        with self.Session() as db:
            row = db.get(Row, self.customer_id)
            row.status = "pending"
            if analysis_changes:
                row.analysis = {**row.analysis, **analysis_changes}
            db.commit()
        return self.run_task()

    def test_advice_in_final_update(self):
        self.add_row()
        row = self.run_task()
        items = to_response(row).data.advice.items
        self.assertEqual([i.kind for i in items], ["links", "content", "techniek"])
        self.assertEqual(row.ai_usage["calls"], 3)  # twee prompts en het advies
        self.assertIn("<concurrenten_volgens_ai>", self.advice_fake.prompts[0])

    def test_error_keeps_previous_advice(self):
        self.add_row()
        first = self.run_task().data["advice"]
        self.advice_calls.side_effect = AnthropicServiceError("Claude is overbelast.", code="rate_limited")
        row = self.rerun(advice_input_hash="andere-invoer")  # invoer anders: nieuwe aanroep nodig
        self.assertEqual(self.advice_calls.call_count, 2)
        self.assertEqual((row.status, row.data["advice"], row.data["advice_state"]),
                         ("completed", first, "unavailable"))
        self.assertIn("Het vorige advies blijft staan", row.data["advice_message"])
        self.assertEqual(row.analysis["advice_input_hash"], "andere-invoer")  # volgende keer opnieuw
        self.assertEqual(row.ai_usage["calls"], 3)  # de mislukte aanroep telt niet

    def test_skipped_without_time(self):
        self.add_row()
        with patch.object(worker, "SOFT_TIME_LIMIT", 0):
            row = self.run_task()
        self.advice_calls.assert_not_called()
        self.assertEqual((row.status, row.data["advice"], row.data["advice_state"]),
                         ("completed", None, "unavailable"))
        self.assertEqual(row.data["analysis_state"], "ok")
        self.assertIsNone(row.analysis["advice_input_hash"])

    def test_not_tracked_no_advice(self):
        self.report.side_effect = lambda url_id=None, **kw: {"urls": [OVERVIEW["urls"][0]]}
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.data["state"], row.data["advice"]), ("not_tracked", None))
        self.advice_calls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
