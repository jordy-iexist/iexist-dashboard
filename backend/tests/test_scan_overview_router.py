"""Fasebalk boven de SEO/GEO-scan: `GET /customers/{id}/scan-overview`.

De voortgang moet gelijk zijn aan die van de checklist-schermen (fase 2, 3, 4) en het
klantenoverzicht; de monitorstand aan de sitemap-monitor-endpoint. Het endpoint mag niets
schrijven (ook geen herstel van een vastgelopen monitor-run).
Database: SQLite in het geheugen met alleen de benodigde tabellen.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import (
    CustomerCategory,
    CustomerWebsite,
    LaunchChecklistState,
    LaunchMondayTopic,
    LaunchScan,
    LaunchScanIssue,
    LaunchSitemapSnapshot,
)
from app.db.session import get_db
from app.features.launch_checklist.router import router

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


class ScanOverviewRouterTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, NOW.isoformat))
        for model in (CustomerCategory, CustomerWebsite, LaunchScan, LaunchScanIssue, LaunchChecklistState,
                      LaunchSitemapSnapshot, LaunchMondayTopic):
            model.__table__.create(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.addCleanup(self.db.close)

        self.customer_id = str(uuid.uuid4())
        self.db.add(CustomerWebsite(
            id=self.customer_id, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
            created_by="user-1", created_at=NOW, updated_at=NOW,
        ))
        self.db.commit()

        app = FastAPI()
        app.include_router(router)

        def override_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: "user-1"
        self.client = TestClient(app)
        self.base = f"/api/launch-checklist/customers/{self.customer_id}"

    # --- hulpjes -------------------------------------------------------------

    def add_scan(self, phase, *, status="completed", checklist=None, period=None, minutes=0, updated_at=None):
        scan = LaunchScan(
            id=str(uuid.uuid4()), customer_website_id=self.customer_id, phase=phase, status=status,
            period=period, checklist=checklist, base_url="https://www.klant.nl/", total_urls=0,
            inventoried_urls=0, failed_urls=0, max_pages=500, vitals_max_pages=0, vitals_total=0,
            vitals_measured=0, created_by="user-1", created_at=NOW + timedelta(minutes=minutes),
            updated_at=updated_at or NOW + timedelta(minutes=minutes),
        )
        self.db.add(scan)
        self.db.commit()
        return scan

    def add_state(self, item_key, manual_status, period=""):
        self.db.add(LaunchChecklistState(
            id=str(uuid.uuid4()), customer_website_id=self.customer_id, item_key=item_key, period=period,
            manual_status=manual_status, updated_at=NOW,
        ))
        self.db.commit()

    def add_issue(self, scan, status):
        self.db.add(LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=scan.id, issue_type="title_missing", category="on-page",
            severity="hoog", title="t", description="d", status=status, created_at=NOW, updated_at=NOW,
        ))
        self.db.commit()

    def get(self, path=""):
        response = self.client.get(f"{self.base}{path}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def overview(self):
        return self.get("/scan-overview")

    # --- tests ---------------------------------------------------------------

    def test_new_customer_has_no_phases_and_monitor_off(self):
        self.assertEqual(self.overview(), {
            "geo": None, "content": None, "quarterly": None,
            "monitor": {"enabled": False, "open_issues": 0},
        })

    def test_unknown_customer_gives_404(self):
        response = self.client.get(f"/api/launch-checklist/customers/{uuid.uuid4()}/scan-overview")
        self.assertEqual(response.status_code, 404)

    def test_progress_matches_checklist_endpoints(self):
        self.add_scan(2, checklist={"items": {}})
        self.add_state("sitemap_xml", "afgerond")
        self.add_state("about_page", "nvt")
        self.add_scan(3, checklist={"items": {}}, minutes=1)
        self.add_state("c3_faq", "afgerond")
        self.add_scan(4, checklist={"items": {}}, period="2026-Q3", minutes=2)
        self.add_scan(4, checklist={"items": {}}, period="2026-Q4", minutes=3)
        self.add_state("c4_proranktracker", "afgerond", period="2026-Q4")
        self.add_state("c4_monthly_report", "afgerond", period="2026-Q3")  # andere ronde: telt niet

        data = self.overview()
        geo = self.get("/checklist")
        content = self.get("/content-checklist")
        quarterly = self.get("/quarterly-checklist?period=2026-Q4")
        self.assertEqual(data["geo"], {"done": geo["done"], "total": geo["total"]})
        self.assertEqual(data["content"], {"done": content["done"], "total": content["total"]})
        self.assertEqual(data["quarterly"],
                         {"done": quarterly["done"], "total": quarterly["total"], "period": "2026-Q4"})
        self.assertEqual(data["geo"]["done"], 1)
        self.assertEqual(data["content"]["done"], 1)
        self.assertEqual(data["quarterly"]["done"], 1)

        # Zelfde cijfers als het klantenoverzicht (gedeelde hulpfunctie).
        response = self.client.get("/api/launch-checklist/customers")
        self.assertEqual(response.status_code, 200, response.text)
        item = response.json()["customers"][0]
        self.assertEqual((item["checklist_progress"]["done"], item["checklist_progress"]["total"]),
                         (data["geo"]["done"], data["geo"]["total"]))
        self.assertEqual((item["content_progress"]["done"], item["content_progress"]["total"]),
                         (data["content"]["done"], data["content"]["total"]))
        self.assertEqual((item["quarterly_progress"]["done"], item["quarterly_progress"]["total"]),
                         (data["quarterly"]["done"], data["quarterly"]["total"]))
        self.assertEqual(item["quarterly_period"], "2026-Q4")

    def test_geo_from_manual_states_without_scan(self):
        self.add_state("sitemap_xml", "afgerond")
        data = self.overview()
        self.assertIsNotNone(data["geo"])
        self.assertEqual(data["geo"]["done"], 1)
        self.assertIsNone(data["content"])

    def test_running_scans_do_not_count(self):
        self.add_scan(2, status="inventory", checklist={"items": {}})
        self.add_scan(4, status="fetching", period="2026-Q4", minutes=1)
        data = self.overview()
        self.assertIsNone(data["geo"])
        self.assertIsNone(data["quarterly"])

    def test_monitor_counts_open_issues_and_writes_nothing(self):
        customer = self.db.get(CustomerWebsite, self.customer_id)
        customer.sitemap_monitor_enabled = True
        self.db.commit()
        # Een al lang stilliggende monitor-run: de sitemap-monitor-endpoint zou die herstellen.
        stale_at = NOW - timedelta(days=2)
        monitor = self.add_scan(6, status="fetching", updated_at=stale_at)
        for status in ("open", "open", "opgelost", "genegeerd"):
            self.add_issue(monitor, status)

        self.assertEqual(self.overview()["monitor"], {"enabled": True, "open_issues": 2})

        self.db.expire_all()
        row = self.db.get(LaunchScan, monitor.id)
        self.assertEqual(row.status, "fetching")
        self.assertEqual(row.updated_at.replace(tzinfo=timezone.utc), stale_at)


if __name__ == "__main__":
    unittest.main()
