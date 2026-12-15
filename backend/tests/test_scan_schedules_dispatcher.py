"""De planner van Automatische scans (features/scan_schedules/services/dispatcher.py) op
in-memory SQLite, met een nep-register: er start geen echte scan.
"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.start_blocked import StartBlocked
from app.db.models import Base, CustomerWebsite, Notification, ScanSchedule
from app.features.scan_schedules.services import dispatcher
from app.features.scan_schedules.services.registry import ScanSpec
from app.features.scan_schedules.services.timing import as_utc
from app.features.scan_schedules.worker import dispatch as worker

USER = "user-1"
EDITOR = "user-2"
CID = "klant-1"
# Maandag 14 december 2026, 06:00 in Amsterdam.
PLANNED = datetime(2026, 12, 14, 5, 0, tzinfo=timezone.utc)
NEXT_WEEK = PLANNED + timedelta(days=7)


def _spec(start, status_of=None, key="seo_phase1", label="Nulmeting"):
    return ScanSpec(
        key=key, label=label, group="seo_geo", allowed_cadences=("weekly",), default_cadence="weekly",
        default_weekday=0, default_day_of_month=None, cost_hint=None,
        availability=lambda db, customer: None, start=start,
        status_of=status_of or Mock(return_value=("running", None)),
        link=lambda db, cid, ref: f"/dashboard/klanten/{cid}/test" + (f"/{ref}" if ref else ""),
    )


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        self.add_customer(CID, auto=True)
        self.start = Mock(return_value="scan-1")
        self.status_of = Mock(return_value=("running", None))
        self.registry = {"seo_phase1": _spec(self.start, self.status_of)}

    def add_customer(self, cid, *, auto):
        with self.Session() as db:
            db.add(CustomerWebsite(id=cid, name=f"Klant {cid}", base_url=f"https://{cid}.nl/", domain=f"{cid}.nl",
                                   auto_scans_enabled=auto, created_by=USER, created_at=PLANNED, updated_at=PLANNED))
            db.commit()

    def add_schedule(self, *, customer=CID, scan_type="seo_phase1", enabled=True, next_run_at=PLANNED, **fields):
        with self.Session() as db:
            row = ScanSchedule(id=f"{customer}-{scan_type}", customer_website_id=customer, scan_type=scan_type,
                               enabled=enabled, cadence="weekly", weekday=0, time_of_day="06:00",
                               next_run_at=next_run_at, updated_by=EDITOR, created_at=PLANNED, updated_at=PLANNED,
                               **fields)
            db.add(row)
            db.commit()
            return row.id

    def schedule(self, schedule_id=f"{CID}-seo_phase1"):
        with self.Session() as db:
            return db.get(ScanSchedule, schedule_id)

    def notifications(self):
        with self.Session() as db:
            return db.query(Notification).order_by(Notification.created_at).all()

    def dispatch(self, now):
        return dispatcher.dispatch_due(self.Session, now, registry=self.registry)

    def check(self, now):
        return dispatcher.check_queued(self.Session, now, registry=self.registry)


class StartTests(_Base):
    def test_started_becomes_queued_and_moves_to_next_moment(self):
        self.add_schedule()
        result = self.dispatch(PLANNED + timedelta(minutes=2))
        self.assertEqual(result.queued, [f"{CID}-seo_phase1"])
        args = self.start.call_args.args
        self.assertEqual((args[1].id, args[2]), (CID, EDITOR))  # created_by = updated_by van de planning
        row = self.schedule()
        self.assertEqual((row.last_status, row.last_ref_id, row.retry_until), ("queued", "scan-1", None))
        self.assertEqual(as_utc(row.next_run_at), NEXT_WEEK)
        self.assertEqual(as_utc(row.last_run_at), PLANNED + timedelta(minutes=2))
        self.assertEqual(self.notifications(), [])

    def test_without_updated_by_uses_customer_creator(self):
        self.add_schedule()
        with self.Session() as db:
            db.get(ScanSchedule, f"{CID}-seo_phase1").updated_by = None
            db.commit()
        self.dispatch(PLANNED)
        self.assertEqual(self.start.call_args.args[2], USER)

    def test_not_due_yet(self):
        self.add_schedule()
        self.assertEqual(self.dispatch(PLANNED - timedelta(minutes=1)).queued, [])
        self.start.assert_not_called()

    def test_long_missed_moment_does_not_catch_up(self):
        self.add_schedule(next_run_at=PLANNED - timedelta(days=21))
        self.dispatch(PLANNED + timedelta(hours=1))
        self.assertEqual(self.start.call_count, 1)
        self.assertEqual(as_utc(self.schedule().next_run_at), NEXT_WEEK)

    def test_master_switch_off_starts_nothing(self):
        self.add_customer("uit", auto=False)
        self.add_schedule(customer="uit")
        result = self.dispatch(PLANNED)
        self.assertEqual(result.queued, [])
        self.start.assert_not_called()
        self.assertEqual(as_utc(self.schedule("uit-seo_phase1").next_run_at), PLANNED)  # blijft bewaard

    def test_disabled_schedule_never_starts(self):
        self.add_schedule(enabled=False)
        self.dispatch(PLANNED + timedelta(days=30))
        self.start.assert_not_called()

    def test_customer_without_rows_does_nothing(self):
        self.assertEqual(self.dispatch(PLANNED).as_dict(),
                         {"queued": [], "retrying": [], "skipped": [], "failed": [], "completed": []})
        self.start.assert_not_called()


class BusyTests(_Base):
    def test_busy_retries_until_12_hours_after_planned_then_skips(self):
        self.add_schedule()
        self.start.side_effect = StartBlocked("running", "Er loopt al een scan voor deze klant.", busy=True)

        result = self.dispatch(PLANNED)
        self.assertEqual(result.retrying, [f"{CID}-seo_phase1"])
        row = self.schedule()
        self.assertEqual(as_utc(row.retry_until), PLANNED + timedelta(hours=12))
        self.assertEqual(as_utc(row.next_run_at), PLANNED)
        self.assertIsNone(row.last_status)

        self.dispatch(PLANNED + timedelta(hours=11, minutes=45))
        row = self.schedule()
        self.assertEqual(as_utc(row.retry_until), PLANNED + timedelta(hours=12))  # niet verschoven
        self.assertEqual(self.notifications(), [])

        result = self.dispatch(PLANNED + timedelta(hours=12))
        self.assertEqual(result.skipped, [f"{CID}-seo_phase1"])
        row = self.schedule()
        self.assertEqual((row.last_status, row.retry_until), ("skipped", None))
        self.assertIn("Er loopt al een scan voor deze klant.", row.last_message)
        self.assertEqual(as_utc(row.next_run_at), NEXT_WEEK)
        [note] = self.notifications()
        self.assertEqual((note.kind, note.title, note.customer_website_id),
                         ("scan_skipped", "Nulmeting overgeslagen", CID))
        self.assertIn("Er loopt al een scan", note.body)
        self.assertEqual(self.start.call_count, 3)

    def test_busy_then_free_starts_on_retry(self):
        self.add_schedule()
        self.start.side_effect = [StartBlocked("running", "Bezet.", busy=True), "scan-2"]
        self.dispatch(PLANNED)
        self.dispatch(PLANNED + timedelta(minutes=15))
        row = self.schedule()
        self.assertEqual((row.last_status, row.last_ref_id, row.retry_until), ("queued", "scan-2", None))
        self.assertEqual(as_utc(row.next_run_at), NEXT_WEEK)  # vanaf het geplande moment


class BlockedTests(_Base):
    def test_other_block_skips_immediately_with_notification(self):
        self.add_schedule()
        self.start.side_effect = StartBlocked("no_phase1", "Voer eerst een voltooide fase-1 scan (nulmeting) uit.")
        result = self.dispatch(PLANNED)
        self.assertEqual(result.skipped, [f"{CID}-seo_phase1"])
        row = self.schedule()
        self.assertEqual((row.last_status, row.last_message, row.retry_until),
                         ("skipped", "Voer eerst een voltooide fase-1 scan (nulmeting) uit.", None))
        self.assertEqual(as_utc(row.next_run_at), NEXT_WEEK)
        [note] = self.notifications()
        self.assertEqual((note.kind, note.link), ("scan_skipped", f"/dashboard/klanten/{CID}/test"))

    def test_unexpected_error_fails_without_stopping_others(self):
        self.add_customer("klant-2", auto=True)
        self.add_schedule()
        self.add_schedule(customer="klant-2")
        self.start.side_effect = [RuntimeError("kapot"), "scan-2"]
        with self.assertLogs(dispatcher.logger, "ERROR"):
            result = self.dispatch(PLANNED)
        self.assertEqual(len(result.failed), 1)
        self.assertEqual(len(result.queued), 1)
        statuses = sorted(self.schedule(i).last_status for i in (f"{CID}-seo_phase1", "klant-2-seo_phase1"))
        self.assertEqual(statuses, ["failed", "queued"])
        [note] = self.notifications()
        self.assertEqual(note.kind, "scan_failed")


class QueuedTests(_Base):
    def setUp(self):
        super().setUp()
        self.add_schedule(next_run_at=NEXT_WEEK, last_status="queued", last_ref_id="scan-1", last_run_at=PLANNED)

    def test_running_stays_queued(self):
        self.check(PLANNED + timedelta(minutes=15))
        self.assertEqual(self.schedule().last_status, "queued")
        self.status_of.assert_called_once()
        self.assertEqual(self.notifications(), [])

    def test_completed_gives_notification(self):
        self.status_of.return_value = ("completed", None)
        result = self.check(PLANNED + timedelta(minutes=30))
        self.assertEqual(result.completed, [f"{CID}-seo_phase1"])
        row = self.schedule()
        self.assertEqual((row.last_status, row.last_message), ("completed", None))
        self.assertEqual(as_utc(row.next_run_at), NEXT_WEEK)
        [note] = self.notifications()
        self.assertEqual((note.kind, note.title, note.link),
                         ("scan_completed", "Nulmeting voltooid", f"/dashboard/klanten/{CID}/test/scan-1"))
        # een tweede tik maakt geen tweede melding
        self.check(PLANNED + timedelta(minutes=45))
        self.assertEqual(len(self.notifications()), 1)

    def test_failed_gives_notification_with_reason(self):
        self.status_of.return_value = ("failed", "De site gaf een time-out.")
        self.check(PLANNED + timedelta(minutes=30))
        row = self.schedule()
        self.assertEqual((row.last_status, row.last_message), ("failed", "De site gaf een time-out."))
        [note] = self.notifications()
        self.assertEqual((note.kind, note.title, note.body),
                         ("scan_failed", "Nulmeting mislukt", "De site gaf een time-out."))

    def test_checked_even_when_master_switch_is_off(self):
        with self.Session() as db:
            db.get(CustomerWebsite, CID).auto_scans_enabled = False
            db.commit()
        self.status_of.return_value = ("completed", None)
        self.check(PLANNED + timedelta(minutes=30))
        self.assertEqual(self.schedule().last_status, "completed")


class WorkerTaskTests(_Base):
    def test_disabled_by_emergency_brake(self):
        self.add_schedule()
        with patch.object(worker.settings, "scan_schedules_enabled", False), \
             patch.object(worker, "dispatch_due") as dispatch_due:
            result = worker.run_scan_schedules_dispatch_task.run()
        self.assertEqual(result["state"], "disabled")
        dispatch_due.assert_not_called()

    def test_runs_dispatch_and_check(self):
        with patch.object(worker.settings, "scan_schedules_enabled", True), \
             patch.object(worker, "SessionLocal", self.Session), \
             patch.object(worker, "dispatch_due") as dispatch_due, \
             patch.object(worker, "check_queued") as check_queued:
            result = worker.run_scan_schedules_dispatch_task.run()
        self.assertEqual(result["state"], "ok")
        dispatch_due.assert_called_once()
        check_queued.assert_called_once()

    def test_soft_time_limit_is_caught(self):
        from celery.exceptions import SoftTimeLimitExceeded

        with patch.object(worker.settings, "scan_schedules_enabled", True), \
             patch.object(worker, "dispatch_due", side_effect=SoftTimeLimitExceeded()), \
             patch.object(worker, "check_queued") as check_queued:
            result = worker.run_scan_schedules_dispatch_task.run()
        self.assertEqual(result["state"], "timeout")
        check_queued.assert_not_called()


if __name__ == "__main__":
    unittest.main()
