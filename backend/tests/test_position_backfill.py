"""Posities terugvullen uit de PRT-geschiedenis (`urls/history`), het automatisch starten en de taak.

Alles tegen in-memory SQLite met nep-PRT (`organic_rows` en `prt.url_history` vervangen); Redis en
Celery zijn nep. Er gaat niets naar buiten.
"""
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerKeywordPosition, CustomerWebsite
from app.db.session import get_db
from app.features.agency_overview.services import rank_snapshots
from app.features.customers.positions_router import router
from app.features.customers.services import position_history
from app.features.customers.services.position_history import (
    PositionRow,
    backfill_customer,
    history_to_positions,
    rows_to_positions,
    store_positions,
)
from app.features.customers.worker import backfill as backfill_worker
from app.services.proranktracker.client import ProRankTrackerServiceError

NOW = datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 17)


def _term(name, history, *, ai=0, url_id=7, term_id=1, engine="Google.nl", location="Netherlands"):
    return {"name": name, "engine": engine, "location": location, "term_type": "organic", "is_ai_term": ai,
            "localmonthlysearches": "90", "url_term_id": term_id, "url_id": url_id, "rank": 5,
            "weekagorank": 6, "monthagorank": 7, "matchedurl": "https://klant.nl/a/",
            "rankhistory": [
                {"checked": day, "rank": rank, "rank_status": "not_ranked" if rank == 501 else "ranked",
                 "title": None, "matched_url": url}
                for day, rank, url in history
            ]}


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False)


def _customer(db, url="https://klant.nl/"):
    cid = str(uuid.uuid4())
    db.add(CustomerWebsite(id=cid, name="Klant", base_url=url, domain=url, created_by="u",
                           created_at=NOW, updated_at=NOW))
    db.commit()
    return cid


class HistoryParseTest(unittest.TestCase):
    def test_not_ranked_and_values(self):
        terms = [
            _term("Webdesign Harderwijk", [("2026-12-15", 501, ""), ("2026-12-16", 4, "https://klant.nl/a/"),
                                           ("2026-12-17", "NTH", None)]),
            _term("ai prompt", [("2026-12-16", 1, "")], ai=1),
        ]
        by_day = history_to_positions(terms)
        self.assertEqual(sorted(by_day), [date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17)])
        first = by_day[date(2026, 12, 15)][0]
        self.assertEqual((first.keyword, first.position, first.url, first.volume, first.prt_url_term_id),
                         ("Webdesign Harderwijk", None, None, 90, 1))
        self.assertIsNone(first.week_ago_position)
        self.assertEqual(by_day[date(2026, 12, 16)][0].position, 4)
        self.assertEqual(by_day[date(2026, 12, 16)][0].url, "https://klant.nl/a/")
        self.assertIsNone(by_day[date(2026, 12, 17)][0].position)
        self.assertEqual(sum(len(v) for v in by_day.values()), 3)  # AI-term valt af

    def test_ranked_501_without_status_is_none(self):
        term = _term("a", [])
        term["rankhistory"] = [{"checked": "2026-12-16", "rank": 501, "matched_url": ""}]
        self.assertIsNone(history_to_positions([term])[date(2026, 12, 16)][0].position)

    def test_same_series_key_as_daily_rows(self):
        term = _term("Webdesign  Harderwijk", [("2026-12-16", 4, "")])
        daily = rows_to_positions([term])[0]
        backfill = history_to_positions([term])[date(2026, 12, 16)][0]
        self.assertEqual((daily.keyword, daily.location, daily.engine),
                         (backfill.keyword, backfill.location, backfill.engine))

    def test_period_bounds(self):
        term = _term("a", [("2026-01-01", 3, ""), ("2026-02-01", 4, "")])
        by_day = history_to_positions([term], first=date(2026, 1, 15), last=date(2026, 3, 1))
        self.assertEqual(list(by_day), [date(2026, 2, 1)])


class BackfillCustomerTest(unittest.TestCase):
    def setUp(self):
        self.Session = _session()
        with self.Session() as db:
            self.cid = _customer(db)
        self.calls = []
        self.fail = False

        def fake_history(url_id, date_from, date_to, *, client=None):
            self.calls.append((url_id, date_from, date_to))
            if self.fail:
                raise ProRankTrackerServiceError("kapot", code="prt_error")
            start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
            days = []
            day = start
            while day <= end:
                days.append((day.isoformat(), 501 if day.day % 2 else 3, ""))
                day += timedelta(days=1)
            return [_term("seo bureau", days, url_id=url_id)]

        rows = [_term("seo bureau", [], url_id=7), _term("b", [], url_id=7, term_id=2), _term("c", [], url_id=8)]
        for p in (
            patch.object(position_history, "organic_rows", return_value=("ok", rows, None)),
            patch.object(position_history.prt, "url_history", side_effect=fake_history),
            patch.object(position_history.time, "sleep"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def rows(self):
        with self.Session() as db:
            return db.query(CustomerKeywordPosition).order_by(CustomerKeywordPosition.date).all()

    def test_blocks_per_url_and_rows_per_day(self):
        with self.Session() as db:
            result = backfill_customer(db, self.cid, days=200, today=TODAY, client=Mock())
            db.commit()
        # Twee URL's (meeste termen eerst), elk in blokken van 90 dagen: 90 + 90 + 20.
        first = TODAY - timedelta(days=199)
        self.assertEqual([c[0] for c in self.calls], [7, 7, 7, 8, 8, 8])
        self.assertEqual(self.calls[0][1:], (first.isoformat(), (first + timedelta(days=89)).isoformat()))
        self.assertEqual(self.calls[2][2], TODAY.isoformat())
        self.assertEqual((result["state"], result["urls"], result["requests"], result["days"]), ("ok", 2, 6, 200))
        self.assertEqual(result["first_date"], first.isoformat())
        rows = self.rows()
        # Dezelfde term via twee URL's valt samen tot één rij per dag.
        self.assertEqual(len(rows), 200)
        self.assertTrue(all(r.source == "backfill" and r.tracker == "prt" for r in rows))
        self.assertEqual({r.position for r in rows}, {None, 3})

    def test_does_not_overwrite_daily_rows(self):
        with self.Session() as db:
            store_positions(db, self.cid, [PositionRow("seo bureau", 1, "Netherlands", "Google.nl")], TODAY)
            db.commit()
            backfill_customer(db, self.cid, days=3, today=TODAY, client=Mock())
            db.commit()
        rows = self.rows()
        self.assertEqual(len(rows), 3)
        today_row = rows[-1]
        self.assertEqual((today_row.date, today_row.position, today_row.source), (TODAY, 1, "daily"))

    def test_error_stores_nothing(self):
        self.fail = True
        with self.Session() as db:
            result = backfill_customer(db, self.cid, days=30, today=TODAY, client=Mock())
            db.commit()
        self.assertEqual(result["state"], "error")
        self.assertIn("kapot", result["message"])
        self.assertEqual(self.rows(), [])

    def test_not_tracked(self):
        with patch.object(position_history, "organic_rows", return_value=("not_tracked", [], None)), \
                self.Session() as db:
            result = backfill_customer(db, self.cid, today=TODAY, client=Mock())
        self.assertEqual(result["state"], "not_tracked")
        self.assertEqual(self.calls, [])


class AutoBackfillTest(unittest.TestCase):
    def setUp(self):
        self.Session = _session()
        with self.Session() as db:
            self.a = _customer(db, "https://a.nl/")
            self.b = _customer(db, "https://b.nl/")
        self.claimed = set()

        def claim(customer_id):
            if customer_id in self.claimed:
                return False
            self.claimed.add(customer_id)
            return True

        self.apply_async = Mock()
        for p in (
            patch.object(backfill_worker, "_claim", side_effect=claim),
            patch.object(backfill_worker.backfill_positions_task, "apply_async", self.apply_async),
        ):
            p.start()
            self.addCleanup(p.stop)

    def test_refresh_starts_backfill_once_and_skips_customers_with_backfill(self):
        with self.Session() as db:
            store_positions(db, self.b, [PositionRow("x", 3)], TODAY - timedelta(days=40), source="backfill")
            db.commit()

        def rows(base_url):
            return "ok", [{"name": "x", "rank": "3", "term_type": "organic", "is_ai_term": 0}], None

        with patch.object(rank_snapshots, "organic_rows", side_effect=rows), self.Session() as db:
            rank_snapshots.refresh_all(db, now=NOW)
            rank_snapshots.refresh_customer(db, self.a, now=NOW)
            rank_snapshots.refresh_all(db, now=NOW)
        self.assertEqual([c.args[0] for c in self.apply_async.call_args_list], [(self.a, 365)])

    def test_schedule_never_raises(self):
        self.apply_async.side_effect = RuntimeError("redis weg")
        self.assertFalse(backfill_worker.schedule_backfill(self.a))

    def test_task_registered_and_routed(self):
        from app.worker import tasks
        from app.worker.celery_app import celery_app

        self.assertEqual(backfill_worker.backfill_positions_task.name, "customers.backfill_positions")
        self.assertIn("customers.backfill_positions", celery_app.tasks)
        self.assertEqual(celery_app.conf.task_routes["customers.backfill_positions"], {"queue": "default"})
        self.assertIs(tasks.backfill_positions_task, backfill_worker.backfill_positions_task)

    def test_task_commits(self):
        with patch.object(backfill_worker, "SessionLocal", self.Session), \
                patch.object(backfill_worker, "backfill_customer",
                             return_value={"state": "ok", "days": 2, "rows": 4}) as run:
            result = backfill_worker.backfill_positions_task.run(self.a, 30)
        self.assertEqual(result["state"], "ok")
        self.assertEqual(run.call_args.kwargs["days"], 30)


class BackfillEndpointTest(unittest.TestCase):
    def setUp(self):
        self.Session = _session()
        with self.Session() as db:
            self.cid = _customer(db)
        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: "u"
        self.client = TestClient(app)

    def test_start_and_unknown_customer(self):
        with patch.object(backfill_worker, "schedule_backfill", side_effect=[True, False]) as schedule:
            self.assertEqual(self.client.post(f"/api/customers/{self.cid}/positions/backfill").json(),
                             {"started": True, "message": None})
            body = self.client.post(f"/api/customers/{self.cid}/positions/backfill").json()
            self.assertFalse(body["started"])
            self.assertEqual(self.client.post("/api/customers/x/positions/backfill").status_code, 404)
        self.assertEqual(schedule.call_count, 2)


if __name__ == "__main__":
    unittest.main()
