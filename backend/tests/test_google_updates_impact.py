"""Klikken per klant rond een Google-update (features/google_updates/services/impact.py).

In-memory SQLite; `_clicks` (het maandrapport), `gsc.is_configured` en `cached_sites` zijn
vervangen, dus geen aanroepen naar Search Console. De vertraging van Search Console staat vast
op 3 dagen.
"""
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CustomerWebsite, GoogleUpdate
from app.features.google_updates.services import impact
from app.features.monthly_report.schemas import Metric
from app.services.search_console.client import SearchConsoleServiceError

USER = "user-1"
NOW = datetime(2026, 12, 7, 6, 30, tzinfo=timezone.utc)
# November 2026 core update: gestart 10 nov, afgerond 24 nov (UTC-tijden midden op de dag).
NOV_START = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
NOV_END = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)


def _update(id="nov", *, kind="core", status="done", started_at=NOV_START, ended_at=NOV_END, **fields):
    return GoogleUpdate(id=id, title=f"Update {id}", kind=kind, status=status, started_at=started_at,
                        ended_at=ended_at, notes=[], created_at=NOW, updated_at=NOW, **fields)


class _LagMixin:
    def setUp(self):
        patcher = patch.object(impact.settings, "gsc_data_lag_days", 3)
        patcher.start()
        self.addCleanup(patcher.stop)


# --- window_for ----------------------------------------------------------------------------

class WindowTest(_LagMixin, unittest.TestCase):
    def test_example_from_the_plan(self):
        window = impact.window_for(_update(), date(2026, 12, 7))
        self.assertEqual((window.current_start, window.current_end), (date(2026, 11, 10), date(2026, 12, 4)))
        self.assertEqual(window.days, 25)
        self.assertEqual((window.previous_start, window.previous_end), (date(2026, 10, 13), date(2026, 11, 6)))
        self.assertFalse(window.final)

    def test_final_from_ceiling(self):
        self.assertFalse(impact.window_for(_update(), date(2026, 12, 10)).final)
        window = impact.window_for(_update(), date(2026, 12, 11))
        self.assertEqual(window.current_end, date(2026, 12, 8))
        self.assertTrue(window.final)
        # Later groeit het venster niet meer.
        later = impact.window_for(_update(), date(2027, 1, 20))
        self.assertEqual(later, window)

    def test_rolling_without_end(self):
        window = impact.window_for(_update(status="rolling", ended_at=None), date(2026, 12, 1))
        self.assertEqual((window.current_start, window.current_end), (date(2026, 11, 10), date(2026, 11, 28)))
        self.assertEqual(window.days, 19)
        # 19 dagen → 3 weken terug.
        self.assertEqual((window.previous_start, window.previous_end), (date(2026, 10, 20), date(2026, 11, 7)))
        self.assertFalse(window.final)

    def test_ceiling_after_six_weeks_without_end(self):
        window = impact.window_for(_update(status="rolling", ended_at=None), date(2027, 1, 31))
        self.assertEqual(window.current_end, date(2026, 12, 21))
        self.assertEqual(window.days, impact.MAX_OPEN_DAYS)
        self.assertTrue(window.final)
        self.assertEqual(window.previous_start, date(2026, 11, 10) - timedelta(days=42))

    def test_exactly_three_days_and_two_days(self):
        window = impact.window_for(_update(), date(2026, 11, 15))
        self.assertEqual((window.current_start, window.current_end, window.days),
                         (date(2026, 11, 10), date(2026, 11, 12), 3))
        self.assertEqual((window.previous_start, window.previous_end), (date(2026, 11, 3), date(2026, 11, 5)))
        self.assertIsNone(impact.window_for(_update(), date(2026, 11, 14)))

    def test_no_start_date(self):
        self.assertIsNone(impact.window_for(_update(status="announced", started_at=None, ended_at=None),
                                            date(2026, 12, 7)))

    def test_weekdays_match(self):
        for offset in range(0, 70):
            today = date(2026, 11, 15) + timedelta(days=offset)
            for update in (_update(), _update(status="rolling", ended_at=None)):
                window = impact.window_for(update, today)
                self.assertEqual(window.previous_start.weekday(), window.current_start.weekday())
                self.assertEqual(window.previous_end.weekday(), window.current_end.weekday())
                self.assertEqual((window.previous_end - window.previous_start).days + 1, window.days)
                self.assertLess(window.previous_end, window.current_start)

    def test_timezone_amsterdam(self):
        # 23:30 UTC op 9 november is 00:30 op 10 november in Amsterdam.
        late = datetime(2026, 11, 9, 23, 30, tzinfo=timezone.utc)
        window = impact.window_for(_update(started_at=late), date(2026, 12, 7))
        self.assertEqual(window.current_start, date(2026, 11, 10))
        # Naïef (zoals uit SQLite) geldt als UTC.
        naive = impact.window_for(_update(started_at=late.replace(tzinfo=None)), date(2026, 12, 7))
        self.assertEqual(naive.current_start, date(2026, 11, 10))


# --- pending_state -------------------------------------------------------------------------

class PendingStateTest(_LagMixin, unittest.TestCase):
    def test_announced(self):
        update = _update(status="announced", started_at=None, ended_at=None)
        self.assertEqual(impact.pending_state(update, date(2026, 12, 7)), ("not_started", None))
        # Ook "announced" met een (geplande) startdatum wordt niet gemeten.
        self.assertEqual(impact.pending_state(_update(status="announced", ended_at=None), date(2026, 12, 7)),
                         ("not_started", None))

    def test_rolling_without_start(self):
        update = _update(status="rolling", started_at=None, ended_at=None)
        self.assertEqual(impact.pending_state(update, date(2026, 12, 7)), ("not_started", None))

    def test_discover(self):
        self.assertEqual(impact.pending_state(_update(kind="discover"), date(2026, 12, 7)), ("not_applicable", None))

    def test_too_early_with_date(self):
        update = _update(status="rolling", ended_at=None)
        # Start 10 nov: 3 meetdagen (10-12 nov) zijn er met 3 dagen vertraging op 15 nov.
        self.assertEqual(impact.pending_state(update, date(2026, 11, 10)), ("too_early", date(2026, 11, 15)))
        self.assertEqual(impact.pending_state(update, date(2026, 11, 14)), ("too_early", date(2026, 11, 15)))
        self.assertIsNone(impact.pending_state(update, date(2026, 11, 15)))

    def test_measurable(self):
        self.assertIsNone(impact.pending_state(_update(), date(2026, 12, 7)))


# --- classify ------------------------------------------------------------------------------

class ClassifyTest(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(impact.classify(100, None), ("no_baseline", None))
        self.assertEqual(impact.classify(None, None), ("no_baseline", None))
        self.assertEqual(impact.classify(10, 49), ("low_volume", None))
        self.assertEqual(impact.classify(70, 100), ("down", -30.0))
        self.assertEqual(impact.classify(150, 100), ("up", 50.0))
        self.assertEqual(impact.classify(103, 100), ("flat", 3.0))
        self.assertEqual(impact.classify(None, 100), ("down", -100.0))

    def test_boundaries(self):
        self.assertEqual(impact.classify(50, 50), ("flat", 0.0))  # precies de minimale voorperiode
        self.assertEqual(impact.classify(90, 100), ("down", -10.0))
        self.assertEqual(impact.classify(110, 100), ("up", 10.0))
        self.assertEqual(impact.classify(91, 100), ("flat", -9.0))
        self.assertEqual(impact.classify(109, 100), ("flat", 9.0))
        # Eerst afronden op 1 decimaal: -9,99 wordt -10,0 en telt als gedaald.
        self.assertEqual(impact.classify(1901, 2112), ("down", -10.0))
        self.assertEqual(impact.classify(2323, 2112), ("up", 10.0))


# --- measure_update en measure_due --------------------------------------------------------

def _ok(value, previous):
    return Metric(state="ok", value=value, previous=previous)


class _DbBase(_LagMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.db = self.Session()
        self.addCleanup(self.db.close)
        self.metrics: dict[str, Metric] = {}

        self.is_configured = self._patch(impact.gsc, "is_configured", Mock(return_value=True))
        self.cached_sites = self._patch(impact, "cached_sites", Mock(return_value=[]))
        self.clicks = self._patch(impact, "_clicks", Mock(side_effect=self._fake_clicks))

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def _fake_clicks(self, customer, spans):
        result = self.metrics[customer.base_url]
        if isinstance(result, Exception):
            raise result
        return result

    def add_customer(self, name, metric):
        cid = str(uuid.uuid4())
        base_url = f"https://{cid}.nl/"
        self.db.add(CustomerWebsite(id=cid, name=name, base_url=base_url, domain=f"{cid}.nl",
                                    created_by=USER, created_at=NOW, updated_at=NOW))
        self.db.commit()
        self.metrics[base_url] = metric
        return cid

    def add_update(self, update):
        self.db.add(update)
        self.db.commit()
        return update

    def reload(self, update_id):
        self.db.expire_all()
        return self.db.get(GoogleUpdate, update_id)


class MeasureUpdateTest(_DbBase):
    def test_mixed_customers(self):
        ids = {
            "Daler": self.add_customer("Daler", _ok(70, 100)),
            "Grote daler": self.add_customer("Grote daler", _ok(40, 100)),
            "Stijger": self.add_customer("Stijger", _ok(150, 100)),
            "kleine stijger": self.add_customer("kleine stijger", _ok(120, 100)),
            "Gelijk": self.add_customer("Gelijk", _ok(100, 100)),
            "Weinig": self.add_customer("Weinig", _ok(10, 20)),
            "nieuw": self.add_customer("nieuw", _ok(30, None)),
            "Zonder property": self.add_customer("Zonder property", Metric(state="no_property", message="x")),
            "Geen toegang": self.add_customer("Geen toegang", Metric(state="property_inaccessible", message="x")),
            "Fout": self.add_customer("Fout", Metric(state="error", message="Search Console-fout: boem")),
            "Token": self.add_customer("Token", Metric(state="token_expired", message="Token verlopen.")),
        }
        update = self.add_update(_update())

        state = impact.measure_update(self.db, update, today=date(2026, 12, 7), now=NOW)

        self.assertEqual(state, "ok")
        update = self.reload("nov")
        self.assertEqual(update.impact_state, "ok")
        self.assertIsNone(update.impact_message)
        self.assertEqual(impact.as_utc(update.impact_measured_at), NOW)
        self.assertEqual(update.impact_window, {"current": ["2026-11-10", "2026-12-04"],
                                                "previous": ["2026-10-13", "2026-11-06"],
                                                "final": False, "measurable_from": None})
        names = [row["customer_name"] for row in update.impact]
        self.assertEqual(names, ["Grote daler", "Daler", "Stijger", "kleine stijger", "Gelijk",
                                 "Fout", "Geen toegang", "nieuw", "Token", "Weinig", "Zonder property"])
        rows = {row["customer_name"]: row for row in update.impact}
        self.assertEqual(rows["Grote daler"], {"customer_id": ids["Grote daler"], "customer_name": "Grote daler",
                                               "state": "down", "clicks": 40, "clicks_before": 100,
                                               "delta_pct": -60.0, "note": None})
        self.assertEqual((rows["Stijger"]["state"], rows["Stijger"]["delta_pct"]), ("up", 50.0))
        self.assertEqual((rows["Gelijk"]["state"], rows["Gelijk"]["delta_pct"]), ("flat", 0.0))
        self.assertEqual((rows["Weinig"]["state"], rows["Weinig"]["clicks"], rows["Weinig"]["clicks_before"],
                          rows["Weinig"]["delta_pct"]), ("low_volume", 10, 20, None))
        self.assertEqual((rows["nieuw"]["state"], rows["nieuw"]["clicks_before"]), ("no_baseline", None))
        self.assertEqual(rows["Zonder property"]["state"], "no_property")
        self.assertEqual(rows["Geen toegang"]["state"], "property_inaccessible")
        self.assertEqual((rows["Fout"]["state"], rows["Fout"]["note"]), ("error", "Search Console-fout: boem"))
        self.assertEqual((rows["Token"]["state"], rows["Token"]["note"]), ("error", "Token verlopen."))
        counts = {}
        for row in update.impact:
            counts[row["state"]] = counts.get(row["state"], 0) + 1
        self.assertEqual(counts, {"down": 2, "up": 2, "flat": 1, "low_volume": 1, "no_baseline": 1,
                                  "no_property": 1, "property_inaccessible": 1, "error": 2})

        # De threads krijgen losse waarden (geen ORM-object) en de juiste periodes.
        self.assertEqual(self.clicks.call_count, 11)
        customer, spans = self.clicks.call_args[0]
        self.assertNotIsInstance(customer, CustomerWebsite)
        self.assertEqual(spans, {"current": (date(2026, 11, 10), date(2026, 12, 4)),
                                 "previous": (date(2026, 10, 13), date(2026, 11, 6))})

    def test_error_keeps_previous_measured_row(self):
        kept = self.add_customer("Fout nu", Metric(state="error", message="Timeout"))
        fresh = self.add_customer("Nooit gemeten", Metric(state="error", message="Timeout"))
        was_no_property = self.add_customer("Was zonder property", Metric(state="error", message="Timeout"))
        old_row = {"customer_id": kept, "customer_name": "Fout nu", "state": "down", "clicks": 50,
                   "clicks_before": 100, "delta_pct": -50.0, "note": None}
        update = self.add_update(_update(impact=[
            old_row,
            {"customer_id": was_no_property, "customer_name": "Was zonder property", "state": "no_property",
             "clicks": None, "clicks_before": None, "delta_pct": None, "note": None},
        ]))

        impact.measure_update(self.db, update, today=date(2026, 12, 7), now=NOW)

        rows = {row["customer_id"]: row for row in self.reload("nov").impact}
        self.assertEqual(rows[kept], old_row)
        self.assertEqual((rows[fresh]["state"], rows[fresh]["note"]), ("error", "Timeout"))
        self.assertEqual(rows[was_no_property]["state"], "error")
        self.assertEqual(self.reload("nov").impact[0]["customer_id"], kept)  # daler bovenaan

    def test_exception_in_clicks_does_not_break_the_round(self):
        broken = self.add_customer("Kapot", RuntimeError("stuk"))
        fine = self.add_customer("Goed", _ok(100, 100))
        update = self.add_update(_update())

        with self.assertLogs(impact.logger, level="ERROR"):
            state = impact.measure_update(self.db, update, today=date(2026, 12, 7), now=NOW)

        self.assertEqual(state, "ok")
        rows = {row["customer_id"]: row for row in self.reload("nov").impact}
        self.assertEqual(rows[fine]["state"], "flat")
        self.assertEqual(rows[broken]["state"], "error")
        self.assertEqual(rows[broken]["note"], impact.GSC_MESSAGES["unexpected"])

    def _old_measurement(self):
        old_impact = [{"customer_id": "c1", "customer_name": "Klant", "state": "down", "clicks": 1,
                       "clicks_before": 100, "delta_pct": -99.0, "note": None}]
        old_window = {"current": ["2026-11-10", "2026-11-30"], "previous": ["2026-10-20", "2026-11-09"],
                      "final": False, "measurable_from": None}
        old_at = datetime(2026, 12, 3, 6, 30, tzinfo=timezone.utc)
        self.add_customer("Klant", _ok(100, 100))
        update = self.add_update(_update(impact=old_impact, impact_window=old_window, impact_state="ok",
                                         impact_measured_at=old_at))
        return update, old_impact, old_window, old_at

    def assert_old_kept(self, update, old_impact, old_window, old_at):
        self.assertEqual(update.impact, old_impact)
        self.assertEqual(update.impact_window, old_window)
        self.assertEqual(impact.as_utc(update.impact_measured_at), old_at)
        self.clicks.assert_not_called()

    def test_search_console_not_configured_keeps_old_numbers(self):
        update, *old = self._old_measurement()
        self.is_configured.return_value = False

        state = impact.measure_update(self.db, update, today=date(2026, 12, 7), now=NOW)

        self.assertEqual(state, "not_configured")
        update = self.reload("nov")
        self.assertEqual(update.impact_state, "not_configured")
        self.assertEqual(update.impact_message, impact.GSC_MESSAGES["not_configured"])
        self.assert_old_kept(update, *old)
        self.cached_sites.assert_not_called()

    def test_token_expired_and_other_error_keep_old_numbers(self):
        update, *old = self._old_measurement()
        self.cached_sites.side_effect = SearchConsoleServiceError("verlopen", code="token_expired")
        self.assertEqual(impact.measure_update(self.db, update, today=date(2026, 12, 7), now=NOW), "token_expired")
        self.assert_old_kept(self.reload("nov"), *old)

        self.cached_sites.side_effect = SearchConsoleServiceError("Timeout bij verbinden.", code="timeout")
        with self.assertLogs(impact.logger, level="WARNING"):
            state = impact.measure_update(self.db, self.reload("nov"), today=date(2026, 12, 7), now=NOW)
        self.assertEqual(state, "error")
        update = self.reload("nov")
        self.assertEqual(update.impact_message, "Timeout bij verbinden.")
        self.assert_old_kept(update, *old)

    def test_announced_does_no_calls(self):
        old_impact = [{"customer_id": "c1", "customer_name": "Klant", "state": "flat", "clicks": 1,
                       "clicks_before": 1, "delta_pct": 0.0, "note": None}]
        self.add_customer("Klant", _ok(100, 100))
        update = self.add_update(_update("dec", status="announced", started_at=None, ended_at=None,
                                         impact=old_impact))

        state = impact.measure_update(self.db, update, today=date(2026, 12, 7), now=NOW)

        self.assertEqual(state, "not_started")
        update = self.reload("dec")
        self.assertEqual(update.impact_state, "not_started")
        self.assertEqual(update.impact, old_impact)
        self.assertIsNone(update.impact_window)
        self.assertIsNone(update.impact_measured_at)
        self.clicks.assert_not_called()
        self.is_configured.assert_not_called()
        self.cached_sites.assert_not_called()

    def test_discover_and_too_early(self):
        self.add_update(_update("feb", kind="discover"))
        self.assertEqual(impact.measure_update(self.db, self.reload("feb"), today=date(2026, 12, 7), now=NOW),
                         "not_applicable")
        self.add_update(_update("new", status="rolling", started_at=datetime(2026, 12, 5, 10, tzinfo=timezone.utc),
                                ended_at=None))
        self.assertEqual(impact.measure_update(self.db, self.reload("new"), today=date(2026, 12, 7), now=NOW),
                         "too_early")
        update = self.reload("new")
        self.assertEqual(update.impact_window, {"current": None, "previous": None, "final": False,
                                                "measurable_from": "2026-12-10"})
        self.assertIsNone(update.impact)
        self.clicks.assert_not_called()
        self.is_configured.assert_not_called()

    def test_no_customers(self):
        update = self.add_update(_update())
        self.assertEqual(impact.measure_update(self.db, update, today=date(2026, 12, 7), now=NOW), "ok")
        update = self.reload("nov")
        self.assertEqual(update.impact, [])
        self.assertEqual(update.impact_state, "ok")


class MeasureDueTest(_DbBase):
    def setUp(self):
        super().setUp()
        self.add_customer("Klant", _ok(80, 100))

    def due(self, today):
        return impact.measure_due(self.db, today=today, now=datetime.combine(today, datetime.min.time(),
                                                                             tzinfo=timezone.utc))

    def test_mixed_round(self):
        self.add_update(_update("rolling", status="rolling", started_at=datetime(2026, 11, 20, 9, tzinfo=timezone.utc),
                                ended_at=None))
        self.add_update(_update("dec", status="announced", started_at=None, ended_at=None))
        self.add_update(_update("feb", kind="discover", started_at=datetime(2026, 2, 5, tzinfo=timezone.utc),
                                ended_at=datetime(2026, 2, 27, tzinfo=timezone.utc)))
        self.add_update(_update("mar", started_at=datetime(2026, 3, 27, tzinfo=timezone.utc),
                                ended_at=datetime(2026, 4, 8, tzinfo=timezone.utc)))

        counts = self.due(date(2026, 12, 7))

        self.assertEqual(counts, {"measured": 1, "pending": 2, "skipped": 1, "failed": 0})
        rolling = self.reload("rolling")
        self.assertEqual(rolling.impact_state, "ok")
        self.assertEqual(rolling.impact[0]["state"], "down")
        self.assertEqual(rolling.impact_window["current"], ["2026-11-20", "2026-12-04"])
        self.assertEqual(self.reload("dec").impact_state, "not_started")
        self.assertEqual(self.reload("feb").impact_state, "not_applicable")
        old = self.reload("mar")
        self.assertIsNone(old.impact_state)
        self.assertIsNone(old.impact)
        self.assertEqual(self.clicks.call_count, 1)

    def test_finished_update_until_final(self):
        self.add_update(_update())  # plafond 8 dec

        self.assertEqual(self.due(date(2026, 12, 7))["measured"], 1)
        self.assertFalse(self.reload("nov").impact_window["final"])
        self.assertEqual(self.due(date(2026, 12, 10))["measured"], 1)
        self.assertFalse(self.reload("nov").impact_window["final"])
        self.assertEqual(self.due(date(2026, 12, 11))["measured"], 1)
        update = self.reload("nov")
        self.assertTrue(update.impact_window["final"])
        self.assertEqual(update.impact_window["current"], ["2026-11-10", "2026-12-08"])
        calls = self.clicks.call_count

        self.assertEqual(self.due(date(2026, 12, 12)), {"measured": 0, "pending": 0, "skipped": 1, "failed": 0})
        self.assertEqual(self.clicks.call_count, calls)

    def test_grace_period_for_missed_round(self):
        self.add_update(_update())  # plafond 8 dec, nooit gemeten
        # Laatste dag met cijfers 16 dec = 8 dagen na het plafond: te oud.
        self.assertEqual(self.due(date(2026, 12, 19))["skipped"], 1)
        self.assertIsNone(self.reload("nov").impact_state)
        # 15 dec = 7 dagen na het plafond: nog één keer, definitief.
        self.assertEqual(self.due(date(2026, 12, 18))["measured"], 1)
        self.assertTrue(self.reload("nov").impact_window["final"])

    def test_stops_calling_google_after_token_expired(self):
        self.add_update(_update("a", status="rolling", ended_at=None,
                                started_at=datetime(2026, 11, 18, tzinfo=timezone.utc)))
        self.add_update(_update("b", status="rolling", ended_at=None,
                                started_at=datetime(2026, 11, 20, tzinfo=timezone.utc)))
        self.cached_sites.side_effect = SearchConsoleServiceError("verlopen", code="token_expired")

        counts = self.due(date(2026, 12, 7))

        self.assertEqual(counts, {"measured": 0, "pending": 0, "skipped": 0, "failed": 2})
        self.assertEqual(self.cached_sites.call_count, 1)
        self.clicks.assert_not_called()
        for update_id in ("a", "b"):
            update = self.reload(update_id)
            self.assertEqual(update.impact_state, "token_expired")
            self.assertEqual(update.impact_message, impact.GSC_MESSAGES["token_expired"])

    def test_error_state_is_measured_again(self):
        # Een eerdere ronde faalde (venster nog niet definitief opgeslagen): opnieuw meten.
        self.add_update(_update(impact_state="error", impact_message="x"))
        self.assertEqual(self.due(date(2026, 12, 11))["measured"], 1)
        self.assertEqual(self.reload("nov").impact_state, "ok")


if __name__ == "__main__":
    unittest.main()


class MeasureDueTimeLimitTest(unittest.TestCase):
    """De tijdslimiet van de taak stopt de ronde; hij telt niet als een mislukte update."""

    def test_soft_time_limit_is_not_swallowed(self) -> None:
        from celery.exceptions import SoftTimeLimitExceeded

        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        db = sessionmaker(bind=engine, autoflush=False)()
        self.addCleanup(db.close)
        db.add(GoogleUpdate(
            id="u1", title="Test core update", kind="core", status="rolling",
            started_at=datetime(2026, 11, 10, 18, 0, tzinfo=timezone.utc), notes=[],
            # SQLite kent now() niet: de tijden zelf zetten.
            created_at=datetime(2026, 11, 10, 18, 0, tzinfo=timezone.utc),
            updated_at=datetime(2026, 11, 10, 18, 0, tzinfo=timezone.utc),
        ))
        db.commit()
        with patch.object(impact, "measure_update", side_effect=SoftTimeLimitExceeded()):
            with self.assertRaises(SoftTimeLimitExceeded):
                impact.measure_due(db, today=date(2026, 12, 7), now=datetime(2026, 12, 7, 6, 30, tzinfo=timezone.utc))
