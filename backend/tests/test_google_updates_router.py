"""Endpoints van Google-updates (features/google_updates/router, services/overview en mappers).

In-memory SQLite; `sync_feed`, `summarize_pending` en `measure_update` zijn in de router vervangen,
dus geen aanroepen naar Google, Search Console of Claude. "Nu" staat vast op 7 december 2026 06:30
UTC en de vertraging van Search Console op 3 dagen.
"""
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, GoogleUpdate
from app.db.session import get_db
from app.features.google_updates import router as router_module
from app.features.google_updates.router import router
from app.features.google_updates.services import impact
from app.services.google_search_status import GoogleSearchStatusError

USER = "user-1"
API = "/api/google-updates"
NOW = datetime(2026, 12, 7, 6, 30, tzinfo=timezone.utc)
TODAY = date(2026, 12, 7)
DOC = "https://developers.google.com/search/updates/core-updates"
NOV_START = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
NOV_END = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)


def _impact_row(cid, state, clicks=None, before=None, delta=None, name=None):
    return {"customer_id": cid, "customer_name": name or f"Klant {cid}", "state": state, "clicks": clicks,
            "clicks_before": before, "delta_pct": delta, "note": None}


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)

        self.sync = Mock(return_value={"state": "ok"})
        self.summarize = Mock(return_value={"state": "ok"})
        self.measure = Mock(return_value="ok")
        patches = [
            patch.object(impact.settings, "gsc_data_lag_days", 3),
            patch.object(router_module, "_now", return_value=NOW),
            patch.object(router_module, "sync_feed", self.sync),
            patch.object(router_module, "summarize_pending", self.summarize),
            patch.object(router_module, "measure_update", self.measure),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        self.app = FastAPI()
        self.app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        self.app.dependency_overrides[get_db] = override_db
        self.app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(self.app)

    def add(self, id, *, title=None, kind="core", status="done", announced_at=None, started_at=None,
            ended_at=None, notes=None, last_seen_at=NOW, created_at=NOW, **fields):
        with self.Session() as db:
            db.add(GoogleUpdate(
                id=id, title=title or f"Update {id}", kind=kind, status=status, announced_at=announced_at,
                started_at=started_at, ended_at=ended_at, notes=notes if notes is not None else [],
                last_seen_at=last_seen_at, created_at=created_at, updated_at=created_at, **fields,
            ))
            db.commit()

    def add_november(self, **fields):
        self.add("nov", title="November 2026 core update", started_at=NOV_START, ended_at=NOV_END, **fields)

    def add_december(self, **fields):
        self.add("dec", title="December 2026 core update", status="announced",
                 announced_at=datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc),
                 notes=[{"when": "2026-12-03T15:00:00+00:00", "status": "SERVICE_INFORMATION",
                         "text": f"Preannounced the December 2026 core update <{DOC}>."}], **fields)

    def overview(self, update=None, expect=200):
        query = f"?update={update}" if update else ""
        response = self.client.get(f"{API}/overview{query}")
        self.assertEqual(response.status_code, expect, response.text)
        return response.json()

    def selected(self, update=None):
        return self.overview(update)["selected"]


class OverviewTest(_Base):
    def test_empty(self):
        body = self.overview()
        self.assertEqual(body["updates"], [])
        self.assertIsNone(body["selected"])
        self.assertIsNone(body["checked_at"])
        self.assertFalse(body["feed_stale"])
        self.assertFalse(body["active"])
        self.assertEqual(datetime.fromisoformat(body["generated_at"]), NOW)

    def test_newest_first_and_default_is_newest(self):
        self.add_november()
        self.add_december()
        body = self.overview()
        self.assertEqual([u["id"] for u in body["updates"]], ["dec", "nov"])
        self.assertEqual(set(body["updates"][0]), {"id", "title", "kind", "status", "announced_at",
                                                    "started_at", "ended_at"})
        self.assertEqual(body["selected"]["id"], "dec")
        self.assertFalse(body["active"])

    def test_rolling_update_is_chosen_over_newest(self):
        self.add_november()
        self.add("spam", kind="spam", status="rolling", started_at=datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc))
        self.add_december()
        body = self.overview()
        self.assertEqual([u["id"] for u in body["updates"]], ["dec", "spam", "nov"])
        self.assertEqual(body["selected"]["id"], "spam")
        self.assertTrue(body["active"])

    def test_update_param_and_unknown_id(self):
        self.add_november()
        self.add_december()
        self.assertEqual(self.selected("nov")["id"], "nov")
        response = self.client.get(f"{API}/overview?update=bestaat-niet")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Deze update bestaat niet (meer).")

    def test_day_number_in_amsterdam(self):
        # 29 nov 23:30 UTC is 30 nov 00:30 in Amsterdam: dag 1 is 30 november, 7 december is dag 8.
        self.add("roll", status="rolling", started_at=datetime(2026, 11, 29, 23, 30, tzinfo=timezone.utc))
        self.assertEqual(self.selected()["day_number"], 8)

    def test_no_day_number_when_not_rolling(self):
        self.add_november()
        self.assertIsNone(self.selected("nov")["day_number"])

    def test_detail_fields(self):
        self.add_december()
        detail = self.selected("dec")
        self.assertEqual(detail["source_url"], "https://status.search.google.com/incidents/dec")
        self.assertEqual(detail["doc_url"], DOC)
        self.assertEqual(detail["notes"], [{"when": "2026-12-03T15:00:00Z",
                                            "text": f"Preannounced the December 2026 core update <{DOC}>."}])

    def test_doc_url_prefers_summary_source(self):
        self.add_december(summary={"about": "Over", "guidance": [], "sources": ["https://developers.google.com/a"]},
                          summary_state="ok")
        self.assertEqual(self.selected("dec")["doc_url"], "https://developers.google.com/a")

    def test_no_doc_url(self):
        self.add_november()
        self.assertIsNone(self.selected("nov")["doc_url"])

    def test_feed_stale(self):
        self.add_november(last_seen_at=NOW - timedelta(days=1))
        body = self.overview()
        self.assertFalse(body["feed_stale"])
        self.assertEqual(datetime.fromisoformat(body["checked_at"]), NOW - timedelta(days=1))

        self.add_december(last_seen_at=NOW - timedelta(days=3))
        body = self.overview()
        # checked_at is de hoogste last_seen_at.
        self.assertEqual(datetime.fromisoformat(body["checked_at"]), NOW - timedelta(days=1))
        self.assertFalse(body["feed_stale"])

    def test_feed_stale_when_old_or_never_seen(self):
        self.add_november(last_seen_at=NOW - timedelta(days=2, minutes=1))
        self.assertTrue(self.overview()["feed_stale"])

    def test_feed_stale_without_last_seen(self):
        self.add_november(last_seen_at=None)
        body = self.overview()
        self.assertIsNone(body["checked_at"])
        self.assertTrue(body["feed_stale"])


class SummaryTest(_Base):
    SUMMARY = {"about": "Een brede core update.", "guidance": ["Schrijf voor mensen."],
               "sources": [DOC], "model": "claude-sonnet-5-5", "generated_at": "2026-12-04T06:30:00+00:00"}

    def test_none(self):
        self.add_november()
        self.assertEqual(self.selected()["summary"], {"state": "none", "message": None, "about": None,
                                                      "guidance": [], "sources": [], "generated_at": None})

    def test_ok(self):
        self.add_november(summary=self.SUMMARY, summary_state="ok")
        summary = self.selected()["summary"]
        self.assertEqual(summary["state"], "ok")
        self.assertEqual(summary["about"], "Een brede core update.")
        self.assertEqual(summary["guidance"], ["Schrijf voor mensen."])
        self.assertEqual(summary["sources"], [DOC])
        self.assertEqual(datetime.fromisoformat(summary["generated_at"]),
                         datetime(2026, 12, 4, 6, 30, tzinfo=timezone.utc))

    def test_error_with_old_summary_shows_old_summary(self):
        self.add_november(summary=self.SUMMARY, summary_state="error", summary_message="Claude gaf een fout.")
        summary = self.selected()["summary"]
        self.assertEqual((summary["state"], summary["about"]), ("ok", "Een brede core update."))

    def test_error_without_summary(self):
        self.add_november(summary_state="error", summary_message="De samenvatting kon niet worden gemaakt.")
        summary = self.selected()["summary"]
        self.assertEqual((summary["state"], summary["message"]),
                         ("error", "De samenvatting kon niet worden gemaakt."))
        self.assertIsNone(summary["about"])

    def test_not_configured_without_summary(self):
        self.add_november(summary_state="not_configured", summary_message="Claude is niet ingesteld.")
        summary = self.selected()["summary"]
        self.assertEqual((summary["state"], summary["message"]), ("not_configured", "Claude is niet ingesteld."))


class ImpactTest(_Base):
    WINDOW = {"current": ["2026-11-10", "2026-12-04"], "previous": ["2026-10-13", "2026-11-06"],
              "final": False, "measurable_from": None}
    ROWS = [
        _impact_row("a", "down", 80, 100, -20.0),
        _impact_row("b", "down", 70, 100, -30.0),
        _impact_row("c", "up", 130, 100, 30.0),
        _impact_row("d", "flat", 100, 100, 0.0),
        _impact_row("e", "low_volume", 10, 20),
        _impact_row("f", "no_property"),
    ]

    def impact(self, update=None):
        return self.selected(update)["impact"]

    def assert_empty(self, data):
        self.assertEqual(data["rows"], [])
        self.assertEqual(data["counts"], {"down": 0, "up": 0, "flat": 0, "unmeasured": 0})
        self.assertIsNone(data["window"])
        self.assertFalse(data["provisional"])

    def test_not_started_for_announced(self):
        self.add_december()
        data = self.impact()
        self.assertEqual(data["state"], "not_started")
        self.assertIsNone(data["measurable_from"])
        self.assert_empty(data)

    def test_not_applicable_for_discover(self):
        self.add("disc", kind="discover", started_at=datetime(2026, 2, 5, 9, 0, tzinfo=timezone.utc),
                 ended_at=datetime(2026, 2, 20, 9, 0, tzinfo=timezone.utc))
        data = self.impact()
        self.assertEqual(data["state"], "not_applicable")
        self.assert_empty(data)

    def test_too_early_with_date(self):
        self.add("roll", status="rolling", started_at=datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc))
        data = self.impact()
        self.assertEqual(data["state"], "too_early")
        # Start 5 dec + 2 dagen (3 meetdagen) + 3 dagen vertraging.
        self.assertEqual(data["measurable_from"], "2026-12-10")
        self.assert_empty(data)

    def test_not_measured(self):
        self.add_november()
        data = self.impact()
        self.assertEqual((data["state"], data["message"], data["measured_at"]), ("not_measured", None, None))
        self.assert_empty(data)

    def test_stale_pending_state_counts_as_not_measured(self):
        # Opgeslagen als "too_early", maar inmiddels meetbaar en nog niet gemeten.
        self.add_november(impact_state="too_early",
                          impact_window={"current": None, "previous": None, "final": False,
                                         "measurable_from": "2026-11-15"})
        data = self.impact()
        self.assertEqual(data["state"], "not_measured")
        self.assertIsNone(data["measurable_from"])
        self.assertIsNone(data["window"])

    def test_ok_with_counts_window_and_provisional(self):
        measured = datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)
        self.add_november(impact=self.ROWS, impact_state="ok", impact_window=self.WINDOW,
                          impact_measured_at=measured)
        data = self.impact()
        self.assertEqual(data["state"], "ok")
        self.assertEqual(data["counts"], {"down": 2, "up": 1, "flat": 1, "unmeasured": 2})
        self.assertEqual([row["customer_id"] for row in data["rows"]], ["a", "b", "c", "d", "e", "f"])
        self.assertEqual(data["rows"][0], {"customer_id": "a", "customer_name": "Klant a", "state": "down",
                                           "clicks": 80, "clicks_before": 100, "delta_pct": -20.0, "note": None})
        self.assertEqual(data["window"], {"current_start": "2026-11-10", "current_end": "2026-12-04",
                                          "previous_start": "2026-10-13", "previous_end": "2026-11-06",
                                          "days": 25})
        self.assertTrue(data["provisional"])
        self.assertEqual(datetime.fromisoformat(data["measured_at"]), measured)
        self.assertIsNone(data["measurable_from"])

    def test_final_window_is_not_provisional(self):
        self.add_november(impact=self.ROWS, impact_state="ok", impact_window={**self.WINDOW, "final": True})
        self.assertFalse(self.impact()["provisional"])

    def test_error_keeps_old_rows(self):
        self.add_november(impact=self.ROWS[:1], impact_state="token_expired",
                          impact_message="De Search Console-koppeling is verlopen.", impact_window=self.WINDOW)
        data = self.impact()
        self.assertEqual((data["state"], data["message"]),
                         ("token_expired", "De Search Console-koppeling is verlopen."))
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["counts"]["down"], 1)

    def test_error_without_rows(self):
        self.add_november(impact_state="error", impact_message="Er ging iets mis.")
        data = self.impact()
        self.assertEqual((data["state"], data["message"]), ("error", "Er ging iets mis."))
        self.assert_empty(data)


class BrokenRowTest(_Base):
    def test_broken_json_gives_no_500(self):
        self.add(
            "kapot", kind="raar", status="vreemd", started_at=NOV_START, ended_at=NOV_END,
            notes="geen lijst", summary=["geen", "dict"], summary_state="ok", summary_message=5,
            impact={"geen": "lijst"}, impact_state="onbekend", impact_window="kapot",
        )
        detail = self.selected()
        self.assertEqual((detail["kind"], detail["status"]), ("other", "done"))
        self.assertEqual(detail["notes"], [])
        self.assertEqual(detail["summary"]["state"], "none")
        self.assertEqual(detail["impact"]["state"], "error")
        self.assertIsNone(detail["impact"]["window"])

    def test_odd_values_inside_json(self):
        self.add(
            "raar", started_at=NOV_START, ended_at=NOV_END,
            notes=[None, "tekst", {"when": "gisteren", "text": "Released."}, {"text": ""}],
            summary={"about": None, "guidance": "geen lijst", "sources": [5, DOC], "generated_at": "nooit"},
            summary_state="error", summary_message=None,
            impact=[None, {"customer_id": 5}, {"customer_id": "c", "state": "raar", "clicks": "veel",
                                               "delta_pct": "x", "customer_name": None}],
            impact_state="ok", impact_window={"current": ["2026-11-10"], "previous": None, "final": "ja"},
        )
        detail = self.selected()
        self.assertEqual(detail["notes"], [{"when": None, "text": "Released."}])
        self.assertEqual(detail["summary"]["state"], "error")
        self.assertEqual(detail["doc_url"], DOC)
        impact_data = detail["impact"]
        self.assertEqual(impact_data["rows"], [{"customer_id": "c", "customer_name": "", "state": "error",
                                                "clicks": None, "clicks_before": None, "delta_pct": None,
                                                "note": None}])
        self.assertEqual(impact_data["counts"], {"down": 0, "up": 0, "flat": 0, "unmeasured": 1})
        self.assertIsNone(impact_data["window"])
        self.assertFalse(impact_data["provisional"])

    def test_fallback_when_mapping_fails(self):
        self.add_november()
        with patch("app.features.google_updates.services.overview.to_detail", side_effect=RuntimeError("stuk")):
            with self.assertLogs("app.features.google_updates.services.overview", level="ERROR"):
                detail = self.selected()
        self.assertEqual(detail["id"], "nov")
        self.assertEqual(detail["summary"]["state"], "error")
        self.assertEqual(detail["impact"]["state"], "error")


class StatusTest(_Base):
    def status(self):
        response = self.client.get(f"{API}/status")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_inactive(self):
        self.add_november()
        self.add_december()
        self.assertEqual(self.status(), {"active": False, "update_id": None, "title": None})

    def test_active(self):
        self.add("roll", title="Spam update", kind="spam", status="rolling",
                 started_at=datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc))
        self.assertEqual(self.status(), {"active": True, "update_id": "roll", "title": "Spam update"})

    def test_rolling_older_than_45_days_is_not_active(self):
        self.add("oud", status="rolling", started_at=datetime(2026, 10, 22, 9, 0, tzinfo=timezone.utc))  # 46 dagen
        self.add_november()
        self.assertEqual(self.status()["active"], False)
        body = self.overview()
        self.assertFalse(body["active"])
        # Geen lopende uitrol meer: de nieuwste update is gekozen.
        self.assertEqual(body["selected"]["id"], "nov")

    def test_rolling_45_days_is_still_active(self):
        self.add("oud", status="rolling", started_at=datetime(2026, 10, 23, 9, 0, tzinfo=timezone.utc))  # 45 dagen
        self.assertTrue(self.status()["active"])


class RefreshTest(_Base):
    def test_refresh_returns_overview(self):
        def fake_sync(db, *, now):
            db.add(GoogleUpdate(id="nov", title="November 2026 core update", kind="core", status="done",
                                started_at=NOV_START, ended_at=NOV_END, notes=[], last_seen_at=now,
                                created_at=now, updated_at=now))
            db.commit()
            return {"state": "ok"}

        self.sync.side_effect = fake_sync
        response = self.client.post(f"{API}/refresh")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["selected"]["id"], "nov")
        self.assertEqual(datetime.fromisoformat(body["checked_at"]), NOW)
        self.assertEqual(self.sync.call_args.kwargs, {"now": NOW})
        self.assertEqual(self.summarize.call_args.kwargs, {"now": NOW, "limit": 2})

    def test_refresh_keeps_chosen_update(self):
        self.add_november()
        self.add_december()
        self.assertEqual(self.client.post(f"{API}/refresh?update=nov").json()["selected"]["id"], "nov")
        # Een onbekend id geeft de standaardkeuze, geen 404.
        response = self.client.post(f"{API}/refresh?update=weg")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["selected"]["id"], "dec")

    def test_feed_error_gives_502_with_sentence(self):
        self.sync.side_effect = GoogleSearchStatusError("De statuspagina van Google reageert niet.", code="timeout")
        response = self.client.post(f"{API}/refresh")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"], "De statuspagina van Google reageert niet.")
        self.summarize.assert_not_called()

    def test_summary_error_still_200(self):
        self.add_november()
        self.summarize.side_effect = RuntimeError("Claude stuk")
        with self.assertLogs(router_module.logger, level="ERROR"):
            response = self.client.post(f"{API}/refresh")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["selected"]["id"], "nov")


class MeasureTest(_Base):
    def test_measure_calls_measure_update_and_returns_overview(self):
        self.add_november()
        self.add_december()

        def fake_measure(db, update, *, today, now):
            update.impact = [_impact_row("a", "down", 80, 100, -20.0)]
            update.impact_state = "ok"
            update.impact_window = ImpactTest.WINDOW
            update.impact_measured_at = now
            db.commit()
            return "ok"

        self.measure.side_effect = fake_measure
        response = self.client.post(f"{API}/nov/measure")
        self.assertEqual(response.status_code, 200, response.text)
        self.measure.assert_called_once()
        args, kwargs = self.measure.call_args
        self.assertEqual(args[1].id, "nov")
        self.assertEqual(kwargs, {"today": TODAY, "now": NOW})
        body = response.json()
        # De gemeten update is gekozen, niet de nieuwste (december).
        self.assertEqual(body["selected"]["id"], "nov")
        self.assertEqual(body["selected"]["impact"]["state"], "ok")
        self.assertEqual(body["selected"]["impact"]["counts"]["down"], 1)

    def test_measure_unknown_update(self):
        response = self.client.post(f"{API}/weg/measure")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Deze update bestaat niet (meer).")
        self.measure.assert_not_called()

    def test_routes_are_plain_functions(self):
        # Gewone def: FastAPI draait ze in een thread, het meten blokkeert de event loop niet.
        import inspect

        for name in ("get_overview", "get_status", "refresh", "measure"):
            self.assertFalse(inspect.iscoroutinefunction(getattr(router_module, name)), name)


class AuthTest(_Base):
    def test_requires_user(self):
        del self.app.dependency_overrides[require_user_id]
        self.assertEqual(self.client.get(f"{API}/overview").status_code, 401)
        self.assertEqual(self.client.get(f"{API}/status").status_code, 401)
        self.assertEqual(self.client.post(f"{API}/refresh").status_code, 401)
        self.assertEqual(self.client.post(f"{API}/nov/measure").status_code, 401)


if __name__ == "__main__":
    unittest.main()
