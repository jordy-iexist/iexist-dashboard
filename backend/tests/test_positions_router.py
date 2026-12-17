"""Endpoints van het scherm Posities (features/customers/positions_router).

In-memory SQLite; ProRankTracker (`organic_rows`) is vervangen, dus geen netwerk.
"""
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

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
from app.features.customers.services import position_gsc, position_history
from app.features.customers.services.position_history import PositionRow, local_today, store_positions

USER = "user-1"
NOW = datetime.now(timezone.utc)


def _term(name, rank, month="NTH", volume="100"):
    return {"name": name, "rank": rank, "weekagorank": "NTH", "monthagorank": month,
            "matchedurl": "https://klant.nl/", "engine": "Google.nl", "location": "Nederland",
            "term_type": "organic", "is_ai_term": 0, "localmonthlysearches": volume, "url_term_id": 7}


class PositionsRouterTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        # Het automatisch terugvullen nooit echt inplannen (Redis/Celery); zie test_position_backfill.
        backfills = patch.object(rank_snapshots, "_start_backfills")
        self.start_backfills = backfills.start()
        self.addCleanup(backfills.stop)
        self.customer = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer, name="Klant A", base_url="https://klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=NOW, updated_at=NOW))
            db.commit()
        patcher = patch.object(position_history.prt, "is_configured", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)
        self.url = f"/api/customers/{self.customer}/positions"

    def test_get_empty(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["state"], "not_tracked")
        self.assertEqual(body["days"], 30)
        self.assertEqual(body["keywords"], [])
        self.assertEqual(body["depth_limit"], {"since": "2026-12-16", "depth": 30})
        self.assertEqual(body["summary"], {"keywords": 0, "avg_position": None, "avg_position_delta": None,
                                           "top3": 0, "top3_delta": None, "top10": 0, "up": 0, "down": 0})

    def test_get_filled(self):
        today = date(2026, 12, 17)
        with self.Session() as db:
            store_positions(db, self.customer, [PositionRow("een", 9, volume=10)], today - timedelta(days=30))
            store_positions(db, self.customer, [PositionRow("een", 3, volume=10, url="https://klant.nl/x/"),
                                                PositionRow("twee", None, volume=90)], today)
            db.commit()
        body = self.client.get(self.url, params={"days": 90}).json()
        self.assertEqual((body["state"], body["days"], body["first_date"]), ("ok", 90, "2026-11-17"))
        self.assertEqual([k["keyword"] for k in body["keywords"]], ["twee", "een"])
        een = body["keywords"][1]
        self.assertEqual((een["position"], een["delta_30"], een["delta_source"], een["tracker"]), (3, 6, "own", "prt"))
        self.assertEqual((een["delta_30_min"], een["delta_7_min"]), (False, False))
        self.assertEqual(een["ago_30"], {"date": "2026-11-17", "position": 9})
        self.assertIsNone(een["ago_7"])
        twee = body["keywords"][0]
        self.assertEqual((twee["position"], twee["delta_30"], twee["ago_30"]), (None, None, None))
        self.assertEqual(body["depth_limit"], {"since": "2026-12-16", "depth": 30})
        self.assertEqual(een["series"], [{"date": "2026-11-17", "position": 9}, {"date": "2026-12-17", "position": 3}])
        self.assertEqual(body["summary"]["up"], 1)
        self.assertEqual(len(body["average_series"]), 31)

    def test_invalid_days(self):
        self.assertEqual(self.client.get(self.url, params={"days": 7}).status_code, 422)

    def test_unknown_customer(self):
        self.assertEqual(self.client.get("/api/customers/onbekend/positions").status_code, 404)
        self.assertEqual(self.client.post("/api/customers/onbekend/positions/refresh").status_code, 404)

    def test_refresh_fetches_this_customer(self):
        with patch.object(rank_snapshots, "organic_rows",
                          return_value=("ok", [_term("een", "4", "8"), _term("twee", "NTH", volume="500")], None)) as rows:
            response = self.client.post(f"{self.url}/refresh")
        self.assertEqual(response.status_code, 200)
        rows.assert_called_once_with("https://klant.nl/")
        body = response.json()
        self.assertEqual(body["state"], "ok")
        self.assertEqual([k["keyword"] for k in body["keywords"]], ["twee", "een"])
        een = body["keywords"][1]
        self.assertEqual((een["checked_at"], een["delta_30"], een["delta_source"]),
                         (local_today().isoformat(), 4, "prt"))
        with self.Session() as db:
            self.assertEqual(db.query(CustomerKeywordPosition).count(), 2)

    def test_refresh_error_keeps_history_with_message(self):
        with self.Session() as db:
            store_positions(db, self.customer, [PositionRow("een", 3)], local_today())
            db.commit()
        with patch.object(rank_snapshots, "organic_rows",
                          return_value=("error", [], "Posities niet opgehaald uit ProRankTracker: Timeout.")):
            body = self.client.post(f"{self.url}/refresh").json()
        self.assertEqual(body["state"], "ok")
        self.assertIn("Timeout", body["message"])
        self.assertEqual(len(body["keywords"]), 1)

    def test_search_console_endpoint(self):
        answer = {"state": "ok", "message": None, "days": 28,
                  "keywords": {"een|Nederland|Google.nl": {"position": 45.3, "impressions": 6, "clicks": 0}}}
        with patch("app.features.customers.positions_router.positions_search_console",
                   return_value=answer) as fetch:
            response = self.client.get(f"{self.url}/search-console")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), answer)
        self.assertEqual(fetch.call_args.args[1].id, self.customer)

    def test_search_console_not_configured_is_200(self):
        with patch.object(position_gsc.gsc, "is_configured", return_value=False):
            response = self.client.get(f"{self.url}/search-console")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual((body["state"], body["days"], body["keywords"]), ("not_configured", 28, {}))
        self.assertIn("GSC_CLIENT_ID", body["message"])

    def test_search_console_unknown_customer(self):
        self.assertEqual(self.client.get("/api/customers/onbekend/positions/search-console").status_code, 404)

    def test_refresh_error_without_history(self):
        with patch.object(rank_snapshots, "organic_rows",
                          return_value=("error", [], "Posities niet opgehaald uit ProRankTracker: Timeout.")):
            body = self.client.post(f"{self.url}/refresh").json()
        self.assertEqual(body["state"], "error")
        self.assertIn("Timeout", body["message"])


if __name__ == "__main__":
    unittest.main()
