"""De wekelijkse meting van het scherm AI-zichtbaarheid (features/ai_visibility/worker/weekly.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. De ProRankTracker-client en
`run_ai_visibility_task.delay` zijn nep; `prt_enrich.resolve_url` en `services/runs` zijn echt.
Geen netwerk en geen Celery. De taak draait direct via `.run()`.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, CustomerAiVisibility as Row, CustomerWebsite
from app.features.ai_visibility.services import runs
from app.features.ai_visibility.worker import weekly
from app.services.proranktracker.client import ProRankTrackerServiceError

USER = "user-1"
OVERVIEW = {"urls": [
    {"url_id": 101, "url": "https://www.gevolgd.nl/"},
    {"url_id": 102, "url": "tweede.nl"},
    "geen dict",
]}
DATA = {"state": "ok", "prompts": []}


def _now():
    return datetime.now(timezone.utc)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(weekly, "SessionLocal", self.Session)
        self._patch(weekly.settings, "ai_visibility_weekly_enabled", True)
        self.configured = self._patch(weekly.prt, "is_configured", Mock(return_value=True))
        self.report = self._patch(weekly.prt, "visibility_report", Mock(return_value=OVERVIEW))
        self.delay = self._patch(weekly.run_ai_visibility_task, "delay", Mock())

        self.tracked = self.add_customer("Gevolgd", "https://gevolgd.nl/")
        self.other = self.add_customer("Niet gevolgd", "https://anders.nl/")

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add_customer(self, name, base_url):
        customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=customer_id, name=name, base_url=base_url, domain=base_url,
                                   created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()
        return customer_id

    def add_row(self, customer_id, status, *, updated_at=None, **fields):
        now = _now()
        with self.Session() as db:
            db.add(Row(customer_website_id=customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=updated_at or now, **fields))
            db.commit()

    def get(self, customer_id):
        with self.Session() as db:
            return db.get(Row, customer_id)

    def run_task(self):
        return weekly.run_ai_visibility_weekly_task.run()

    def assert_nothing_done(self):
        self.delay.assert_not_called()
        self.assertIsNone(self.get(self.tracked))
        self.assertIsNone(self.get(self.other))


class StopTest(_Base):
    def test_kill_switch_off(self):
        weekly.settings.ai_visibility_weekly_enabled = False
        result = self.run_task()
        self.assertEqual(result["state"], "disabled")
        self.report.assert_not_called()
        self.assert_nothing_done()

    def test_prt_not_configured(self):
        self.configured.return_value = False
        result = self.run_task()
        self.assertEqual(result["state"], "not_configured")
        self.report.assert_not_called()
        self.assert_nothing_done()

    def test_prt_error(self):
        self.report.side_effect = ProRankTrackerServiceError("Timeout bij verbinden met ProRankTracker.",
                                                             code="timeout")
        result = self.run_task()
        self.assertEqual((result["state"], result["queued"]), ("prt_error", []))
        self.assert_nothing_done()

    def test_unexpected_overview(self):
        self.report.return_value = None  # geen dict: geen `.get`
        result = self.run_task()
        self.assertEqual(result["state"], "prt_error")
        self.assert_nothing_done()


class DispatchTest(_Base):
    def test_creates_row_for_tracked_customer_only(self):
        result = self.run_task()
        self.assertEqual((result["state"], result["queued"]), ("ok", [self.tracked]))
        self.report.assert_called_once_with()  # één overzicht, zonder url_id
        self.delay.assert_called_once_with(self.tracked)
        row = self.get(self.tracked)
        self.assertEqual((row.status, row.created_by), ("pending", runs.SYSTEM_USER))
        self.assertIsNone(self.get(self.other))  # niet gevolgd: geen rij

    def test_customer_switched_off_is_not_queued(self):
        second = self.add_customer("Tweede", "https://tweede.nl/")
        with self.Session() as db:
            db.get(CustomerWebsite, self.tracked).ai_visibility_weekly_enabled = False
            db.commit()
        self.add_row(self.tracked, "completed", data=DATA)
        result = self.run_task()
        self.assertEqual((result["state"], result["queued"]), ("ok", [second]))
        self.delay.assert_called_once_with(second)
        self.assertEqual(self.get(self.tracked).status, "completed")  # ongemoeid

    def test_new_customer_is_switched_on_by_default(self):
        with self.Session() as db:
            self.assertTrue(db.get(CustomerWebsite, self.tracked).ai_visibility_weekly_enabled)

    def test_customer_without_base_url_skipped(self):
        empty = self.add_customer("Leeg", "")
        result = self.run_task()
        self.assertEqual(result["queued"], [self.tracked])
        self.assertIsNone(self.get(empty))

    def test_completed_and_failed_rows_to_pending(self):
        second = self.add_customer("Tweede", "http://tweede.nl")
        self.add_row(self.tracked, "completed", data=DATA, suggestions={"items": []})
        self.add_row(second, "failed", error_message="Oude fout.", data=DATA)
        result = self.run_task()
        self.assertEqual(sorted(result["queued"]), sorted([self.tracked, second]))
        self.assertEqual({c.args[0] for c in self.delay.call_args_list}, {self.tracked, second})
        self.assertEqual(self.delay.call_count, 2)
        for customer_id in (self.tracked, second):
            row = self.get(customer_id)
            self.assertEqual((row.status, row.error_message, row.data), ("pending", None, DATA))
            self.assertEqual(row.created_by, USER)  # bestaande rij: maker blijft
        self.assertEqual(self.get(self.tracked).suggestions, {"items": []})

    def test_none_row_to_pending(self):
        self.add_row(self.tracked, "none", suggestions={"items": []})
        self.assertEqual(self.run_task()["queued"], [self.tracked])
        self.assertEqual(self.get(self.tracked).status, "pending")

    def test_active_run_skipped(self):
        second = self.add_customer("Tweede", "https://tweede.nl/")
        self.add_row(self.tracked, "running", data=DATA)
        self.add_row(second, "pending")
        result = self.run_task()
        self.assertEqual((result["queued"], sorted(result["skipped_active"])),
                         ([], sorted([self.tracked, second])))
        self.delay.assert_not_called()
        self.assertEqual(self.get(self.tracked).status, "running")
        self.assertEqual(self.get(second).status, "pending")

    def test_stale_run_recovered_and_queued(self):
        self.add_row(self.tracked, "running", updated_at=_now() - timedelta(hours=1))
        result = self.run_task()
        self.assertEqual(result["queued"], [self.tracked])
        self.assertEqual(self.get(self.tracked).status, "pending")

    def test_enqueue_error_marks_failed_and_continues(self):
        second = self.add_customer("Tweede", "https://tweede.nl/")

        def delay(customer_id):
            if customer_id == self.tracked:
                raise ConnectionError("Redis niet bereikbaar")

        self.delay.side_effect = delay
        result = self.run_task()
        self.assertEqual((result["state"], result["not_queued"], result["queued"]), ("ok", [self.tracked], [second]))
        row = self.get(self.tracked)
        self.assertEqual((row.status, row.error_message), ("failed", runs.NOT_QUEUED_MESSAGE))
        self.assertEqual(self.get(second).status, "pending")


class ScheduleTest(unittest.TestCase):
    def test_beat_entry_and_route(self):
        from app.worker.celery_app import celery_app

        entry = celery_app.conf.beat_schedule["ai-zichtbaarheid-wekelijks"]
        self.assertEqual(entry["task"], "app.worker.tasks.run_ai_visibility_weekly_task")
        self.assertEqual(celery_app.conf.task_routes[entry["task"]], {"queue": "default"})
        self.assertIn(entry["task"], celery_app.tasks)


if __name__ == "__main__":
    unittest.main()
