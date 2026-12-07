"""Celery-taken van Monitoring (features/competitor_monitor/worker/run.py) op in-memory SQLite.

De wekelijkse ronde start alleen de klanten die volgens `is_due` aan de beurt zijn; de klant-run
komt terug via een retry zolang DataForSEO nog niet klaar is en zet fouten op `failed`.
"""
import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CompetitorMonitorRun, CompetitorMonitorSettings, CustomerWebsite
from app.features.competitor_monitor.services import runner
from app.features.competitor_monitor.worker import run as worker
from app.services.dataforseo import DataForSeoServiceError

USER = "user-1"
NOW = datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)
SETTINGS = SimpleNamespace(competitor_monitor_enabled=True, competitor_monitor_weekday=1)


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        rows = [("wekelijks", "weekly", True), ("maandelijks", "monthly", True), ("uit", "off", True),
                ("leeg", "weekly", False)]
        with self.Session() as db:
            for cid, frequency, has_keywords in rows:
                db.add(CustomerWebsite(id=cid, name=cid, base_url=f"https://{cid}.nl/", domain=f"{cid}.nl",
                                       created_by=USER, created_at=NOW, updated_at=NOW))
                db.add(CompetitorMonitorSettings(
                    customer_website_id=cid, frequency=frequency,
                    keywords=[{"keyword": "seo", "source": "manual"}] if has_keywords else [],
                    created_at=NOW, updated_at=NOW))
            db.commit()
        self.apply_async = Mock()
        self.today = date(2026, 12, 7)
        patches = [
            patch.object(worker, "SessionLocal", self.Session),
            patch.object(worker, "settings", SETTINGS),
            patch.object(worker, "today_local", lambda now: self.today),
            patch.object(worker, "_now", return_value=NOW),
            patch.object(worker.dataforseo, "is_configured", return_value=True),
            patch.object(worker.run_competitor_monitor_task, "apply_async", self.apply_async),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def runs(self):
        with self.Session() as db:
            return {run.customer_website_id: run.trigger for run in db.query(CompetitorMonitorRun).all()}


class DispatchTests(_Base):
    def test_first_monday_starts_weekly_and_monthly_spread(self):
        result = worker.run_competitor_monitor_dispatch_task.run()
        self.assertEqual(result["state"], "ok")
        self.assertEqual(sorted(result["queued"]), ["maandelijks", "wekelijks"])
        self.assertEqual(self.runs(), {"maandelijks": "scheduled", "wekelijks": "scheduled"})
        countdowns = [call.kwargs["countdown"] for call in self.apply_async.call_args_list]
        self.assertEqual(countdowns, [0, worker.SPREAD_SECONDS])

    def test_second_monday_only_weekly(self):
        self.today = date(2026, 12, 14)
        result = worker.run_competitor_monitor_dispatch_task.run()
        self.assertEqual(result["queued"], ["wekelijks"])

    def test_not_a_monday_starts_nothing(self):
        self.today = date(2026, 12, 8)
        self.assertEqual(worker.run_competitor_monitor_dispatch_task.run()["queued"], [])
        self.apply_async.assert_not_called()

    def test_active_run_is_skipped(self):
        with self.Session() as db:
            db.add(CompetitorMonitorRun(id="r", customer_website_id="wekelijks", status="serps", trigger="manual",
                                        started_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc)))
            db.commit()
        result = worker.run_competitor_monitor_dispatch_task.run()
        self.assertEqual(result["skipped_active"], ["wekelijks"])
        self.assertEqual(result["queued"], ["maandelijks"])

    def test_disabled_and_not_configured(self):
        with patch.object(worker, "settings", SimpleNamespace(competitor_monitor_enabled=False,
                                                              competitor_monitor_weekday=1)):
            self.assertEqual(worker.run_competitor_monitor_dispatch_task.run()["state"], "disabled")
        with patch.object(worker.dataforseo, "is_configured", return_value=False):
            self.assertEqual(worker.run_competitor_monitor_dispatch_task.run()["state"], "not_configured")
        self.apply_async.assert_not_called()


class RunTaskTests(_Base):
    def setUp(self):
        super().setUp()
        with self.Session() as db:
            db.add(CompetitorMonitorRun(id="run-1", customer_website_id="wekelijks", status="queued",
                                        trigger="manual", started_at=NOW, updated_at=NOW))
            db.commit()

    def status(self):
        with self.Session() as db:
            run = db.get(CompetitorMonitorRun, "run-1")
            return run.status, run.error

    def test_wait_becomes_retry_with_countdown(self):
        retry = Mock(return_value=RuntimeError("retry"))
        with patch.object(runner, "advance", return_value=runner.Step("wait", 90)), \
                patch.object(worker.run_competitor_monitor_task, "retry", retry):
            with self.assertRaises(RuntimeError):
                worker.run_competitor_monitor_task.run("run-1")
        self.assertEqual(retry.call_args.kwargs["countdown"], 90)

    def test_run_error_fails_with_message(self):
        with patch.object(runner, "advance", side_effect=runner.RunError("Kies eerst zoekwoorden.")):
            self.assertEqual(worker.run_competitor_monitor_task.run("run-1"), {"state": "failed"})
        self.assertEqual(self.status(), ("failed", "Kies eerst zoekwoorden."))

    def test_dataforseo_error_fails_with_message(self):
        error = DataForSeoServiceError("Het tegoed bij DataForSEO is op.", code="payment_required")
        with patch.object(runner, "advance", side_effect=error), self.assertLogs(worker.logger, "WARNING"):
            worker.run_competitor_monitor_task.run("run-1")
        self.assertEqual(self.status(), ("failed", "Het tegoed bij DataForSEO is op."))

    def test_unexpected_error(self):
        with patch.object(runner, "advance", side_effect=ValueError("x")), self.assertLogs(worker.logger, "ERROR"):
            worker.run_competitor_monitor_task.run("run-1")
        self.assertEqual(self.status(), ("failed", runner.MESSAGES["unexpected"]))

    def test_finished_run_is_skipped(self):
        with self.Session() as db:
            db.get(CompetitorMonitorRun, "run-1").status = "done"
            db.commit()
        advance = Mock()
        with patch.object(runner, "advance", advance):
            self.assertEqual(worker.run_competitor_monitor_task.run("run-1"), {"state": "skipped"})
        advance.assert_not_called()


if __name__ == "__main__":
    unittest.main()
