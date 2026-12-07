"""De dagelijkse taak van Google-updates (features/google_updates/worker/tasks.py).

`SessionLocal`, `sync_feed`, `summarize_pending` en `measure_due` zijn in de taakmodule vervangen:
geen netwerk, niets naar Google of Claude. De taak draait direct via `.run()`.
"""
import unittest
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, Mock, patch

from celery.exceptions import SoftTimeLimitExceeded

from app.features.google_updates.worker import tasks as worker
from app.services.google_search_status import GoogleSearchStatusError

FEED = {"state": "ok", "seen": 10, "created": 0, "changed": 1, "skipped": 3}
SUMMARIES = {"state": "ok", "due": 1, "summarized": 1, "not_configured": 0, "errors": 0, "remaining": 0}
MEASURED = {"measured": 1, "pending": 2, "skipped": 7, "failed": 0}


class TaskTest(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock(name="db")
        session = MagicMock(name="SessionLocal")
        session.return_value.__enter__.return_value = self.db
        self.sync = Mock(return_value=FEED)
        self.summarize = Mock(return_value=SUMMARIES)
        self.measure = Mock(return_value=MEASURED)
        patches = [
            patch.object(worker, "SessionLocal", session),
            patch.object(worker, "sync_feed", self.sync),
            patch.object(worker, "summarize_pending", self.summarize),
            patch.object(worker, "measure_due", self.measure),
            patch.object(worker.settings, "google_updates_enabled", True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_disabled(self):
        with patch.object(worker.settings, "google_updates_enabled", False):
            self.assertEqual(worker.refresh_google_updates_task.run(), {"state": "disabled"})
        self.sync.assert_not_called()
        self.summarize.assert_not_called()
        self.measure.assert_not_called()

    def test_runs_all_three_steps(self):
        result = worker.refresh_google_updates_task.run()
        self.assertEqual(result, {"state": "ok", "feed": FEED, "summaries": SUMMARIES,
                                  "impact": {"state": "ok", **MEASURED}})
        self.sync.assert_called_once()
        now = self.sync.call_args.kwargs["now"]
        self.assertEqual(now.tzinfo, timezone.utc)
        self.assertEqual(self.summarize.call_args.kwargs, {"now": now, "limit": worker.SUMMARY_LIMIT})
        self.assertEqual(worker.SUMMARY_LIMIT, 5)
        kwargs = self.measure.call_args.kwargs
        self.assertEqual(kwargs["now"], now)
        self.assertIsInstance(kwargs["today"], date)
        self.assertEqual(kwargs["today"], worker.today_local(now))

    def test_today_is_amsterdam_date(self):
        # 23:30 UTC op 6 december is al 7 december in Amsterdam.
        fixed = datetime(2026, 12, 6, 23, 30, tzinfo=timezone.utc)
        with patch.object(worker, "datetime") as fake:
            fake.now.return_value = fixed
            worker.refresh_google_updates_task.run()
        self.assertEqual(self.measure.call_args.kwargs["today"], date(2026, 12, 7))

    def test_feed_error_does_not_stop_the_rest(self):
        self.sync.side_effect = GoogleSearchStatusError("De statuspagina van Google reageert niet.", code="timeout")
        result = worker.refresh_google_updates_task.run()
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["feed"], {"state": "failed", "code": "timeout",
                                          "message": "De statuspagina van Google reageert niet."})
        self.summarize.assert_called_once()
        self.measure.assert_called_once()
        self.assertEqual(result["impact"]["state"], "ok")

    def test_unexpected_errors_do_not_stop_the_rest(self):
        self.sync.side_effect = RuntimeError("stuk")
        self.summarize.side_effect = RuntimeError("ook stuk")
        with self.assertLogs(worker.logger, level="ERROR"):
            result = worker.refresh_google_updates_task.run()
        self.assertEqual(result["feed"], {"state": "failed"})
        self.assertEqual(result["summaries"], {"state": "failed"})
        self.measure.assert_called_once()
        self.assertEqual(result["impact"], {"state": "ok", **MEASURED})

    def test_measure_error(self):
        self.measure.side_effect = RuntimeError("stuk")
        with self.assertLogs(worker.logger, level="ERROR"):
            result = worker.refresh_google_updates_task.run()
        self.assertEqual((result["state"], result["impact"]), ("ok", {"state": "failed"}))
        self.assertEqual(result["feed"], FEED)

    def test_soft_time_limit(self):
        self.summarize.side_effect = SoftTimeLimitExceeded()
        result = worker.refresh_google_updates_task.run()
        self.assertEqual(result, {"state": "timeout", "feed": FEED, "summaries": None, "impact": None})
        self.measure.assert_not_called()


class ScheduleTest(unittest.TestCase):
    def test_task_name_and_limits(self):
        task = worker.refresh_google_updates_task
        self.assertEqual(task.name, "google_updates.refresh")
        self.assertEqual((task.soft_time_limit, task.time_limit), (worker.SOFT_TIME_LIMIT, worker.TIME_LIMIT))
        self.assertLess(task.soft_time_limit, task.time_limit)

    def test_beat_route_and_autodiscover(self):
        from app.worker.celery_app import celery_app

        entry = celery_app.conf.beat_schedule["google-updates-dagelijks"]
        self.assertEqual(entry["task"], "google_updates.refresh")
        self.assertEqual(entry["schedule"].hour, {6})
        self.assertEqual(entry["schedule"].minute, {30})
        self.assertEqual(celery_app.conf.timezone, "Europe/Amsterdam")
        self.assertEqual(celery_app.conf.task_routes["google_updates.refresh"],
                         celery_app.conf.task_routes["agency_overview.refresh_rank_snapshots"])
        self.assertIn("google_updates.refresh", celery_app.tasks)

    def test_exported_from_worker_tasks(self):
        from app.worker import tasks

        self.assertIs(tasks.refresh_google_updates_task, worker.refresh_google_updates_task)
        self.assertIn("refresh_google_updates_task", tasks.__all__)


if __name__ == "__main__":
    unittest.main()
