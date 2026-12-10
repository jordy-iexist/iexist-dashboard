"""Eén status per checklistpunt in fase 3 en 4: de handmatige status op het punt zet de
actiepunten (per pagina) van dat punt mee, zoals fase 2 al deed met `geo_<punt>`.

De werkvoorraad, de Monday-push en de CSV-export lezen de actiepunten; die moeten gelijk
lopen met de checklist. Database: SQLite in het geheugen met alleen de benodigde tabellen.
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
    LaunchScan,
    LaunchScanIssue,
)
from app.db.session import get_db
from app.features.launch_checklist.router import router
from app.features.launch_checklist.services.issues import checklist_issue_status, geo_issue_status

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


class ChecklistIssueStatusTest(unittest.TestCase):
    def test_old_name_still_points_to_the_same_mapping(self):
        self.assertIs(geo_issue_status, checklist_issue_status)

    def test_mapping(self):
        self.assertEqual(checklist_issue_status("open", "afgerond", linked=False), "opgelost")
        self.assertEqual(checklist_issue_status("doorgezet", "afgerond", linked=True), "opgelost")
        self.assertEqual(checklist_issue_status("open", "nvt", linked=False), "genegeerd")
        self.assertEqual(checklist_issue_status("opgelost", "nvt", linked=False), "genegeerd")
        self.assertEqual(checklist_issue_status("opgelost", "open", linked=False), "open")
        self.assertEqual(checklist_issue_status("genegeerd", None, linked=True), "doorgezet")
        self.assertIsNone(checklist_issue_status("genegeerd", "nvt", linked=False))
        self.assertIsNone(checklist_issue_status("doorgezet", None, linked=True))


class _RouterBase(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, NOW.isoformat))
        for model in (CustomerCategory, CustomerWebsite, LaunchScan, LaunchScanIssue, LaunchChecklistState):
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

    def add_scan(self, phase, *, status="completed", period=None, minutes=0):
        scan = LaunchScan(
            id=str(uuid.uuid4()), customer_website_id=self.customer_id, phase=phase, status=status,
            period=period, checklist={"items": {}}, base_url="https://www.klant.nl/", total_urls=0,
            inventoried_urls=0, failed_urls=0, max_pages=500, vitals_max_pages=0, vitals_total=0,
            vitals_measured=0, created_by="user-1", created_at=NOW + timedelta(minutes=minutes),
            updated_at=NOW + timedelta(minutes=minutes),
        )
        self.db.add(scan)
        self.db.commit()
        return scan

    def add_issue(self, scan, issue_type, *, url=None, status="open", linked=False):
        issue = LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=scan.id, issue_type=issue_type, category="content",
            severity="middel", title="t", description="d", url=url, status=status,
            external_provider="monday" if linked else None, external_item_id="m-1" if linked else None,
            created_at=NOW, updated_at=NOW,
        )
        self.db.add(issue)
        self.db.commit()
        return issue.id

    def statuses(self, ids):
        self.db.expire_all()
        return [self.db.get(LaunchScanIssue, i).status for i in ids]

    def patch(self, path, body):
        response = self.client.patch(f"{self.base}{path}", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()


class ContentChecklistSyncTest(_RouterBase):
    def setUp(self):
        super().setUp()
        self.scan = self.add_scan(3)
        self.pages = [
            self.add_issue(self.scan, "c3_headings", url="https://www.klant.nl/a/"),
            self.add_issue(self.scan, "c3_headings", url="https://www.klant.nl/b/", status="opgelost"),
            self.add_issue(self.scan, "c3_headings", url="https://www.klant.nl/c/", linked=True, status="doorgezet"),
        ]
        self.other = self.add_issue(self.scan, "c3_faq", url="https://www.klant.nl/a/")

    def test_done_closes_every_page_of_the_item_only(self):
        item = self.patch("/content-checklist/c3_headings", {"manual_status": "afgerond"})
        self.assertEqual(item["manual_status"], "afgerond")
        self.assertEqual(self.statuses(self.pages), ["opgelost"] * 3)
        self.assertEqual(self.statuses([self.other]), ["open"])

    def test_nvt_ignores_and_reopen_restores_open_or_forwarded(self):
        self.patch("/content-checklist/c3_headings", {"manual_status": "nvt"})
        self.assertEqual(self.statuses(self.pages), ["genegeerd"] * 3)
        self.patch("/content-checklist/c3_headings", {"manual_status": "open"})
        self.assertEqual(self.statuses(self.pages), ["open", "open", "doorgezet"])

    def test_back_to_automatic_reopens_too(self):
        self.patch("/content-checklist/c3_headings", {"manual_status": "afgerond"})
        self.patch("/content-checklist/c3_headings", {"manual_status": None})
        self.assertEqual(self.statuses(self.pages), ["open", "open", "doorgezet"])

    def test_note_only_changes_no_issue(self):
        self.patch("/content-checklist/c3_headings", {"note": "Wacht op klant"})
        self.assertEqual(self.statuses(self.pages), ["open", "opgelost", "doorgezet"])

    def test_older_scan_is_left_alone(self):
        old = self.add_scan(3, minutes=-60)
        old_issue = self.add_issue(old, "c3_headings", url="https://www.klant.nl/a/")
        self.patch("/content-checklist/c3_headings", {"manual_status": "afgerond"})
        self.assertEqual(self.statuses([old_issue]), ["open"])

    def test_analyzing_scan_and_last_completed_scan_both_follow(self):
        # Tijdens een AI-analyse toont de checklist de lopende scan, de werkvoorraad de laatst voltooide.
        newer = self.add_scan(3, status="analyzing", minutes=30)
        newer_issue = self.add_issue(newer, "c3_headings", url="https://www.klant.nl/a/")
        self.patch("/content-checklist/c3_headings", {"manual_status": "afgerond"})
        self.assertEqual(self.statuses([newer_issue, *self.pages]), ["opgelost"] * 4)


class QuarterlyChecklistSyncTest(_RouterBase):
    def setUp(self):
        super().setUp()
        self.q3 = self.add_scan(4, period="2026-Q3", minutes=-90 * 24 * 60)
        self.q4 = self.add_scan(4, period="2026-Q4")
        self.q3_issue = self.add_issue(self.q3, "c4_new_pages", url="https://www.klant.nl/oud/")
        self.q4_pages = [
            self.add_issue(self.q4, "c4_new_pages", url="https://www.klant.nl/nieuw/"),
            self.add_issue(self.q4, "c4_new_pages", url="https://www.klant.nl/nieuw-2/", linked=True,
                           status="doorgezet"),
        ]
        # Fase-1 regels in dezelfde scan horen niet bij het checklistpunt.
        self.q4_rule = self.add_issue(self.q4, "status_4xx", url="https://www.klant.nl/kapot/")
        self.q4_schema = self.add_issue(self.q4, "c4_schema_validation", url="https://www.klant.nl/nieuw/")

    def test_done_closes_the_issues_of_that_round_only(self):
        item = self.patch("/quarterly-checklist/c4_new_pages?period=2026-Q4", {"manual_status": "afgerond"})
        self.assertEqual(item["manual_status"], "afgerond")
        self.assertEqual(self.statuses(self.q4_pages), ["opgelost", "opgelost"])
        self.assertEqual(self.statuses([self.q3_issue, self.q4_rule, self.q4_schema]), ["open"] * 3)

    def test_other_round(self):
        self.patch("/quarterly-checklist/c4_new_pages?period=2026-Q3", {"manual_status": "nvt"})
        self.assertEqual(self.statuses([self.q3_issue]), ["genegeerd"])
        self.assertEqual(self.statuses(self.q4_pages), ["open", "doorgezet"])

    def test_reopen(self):
        self.patch("/quarterly-checklist/c4_new_pages?period=2026-Q4", {"manual_status": "nvt"})
        self.patch("/quarterly-checklist/c4_new_pages?period=2026-Q4", {"manual_status": "open"})
        self.assertEqual(self.statuses(self.q4_pages), ["open", "doorgezet"])

    def test_round_without_scan_changes_nothing(self):
        self.patch("/quarterly-checklist/c4_new_pages?period=2027-Q1", {"manual_status": "afgerond"})
        self.assertEqual(self.statuses([self.q3_issue, *self.q4_pages]), ["open", "open", "doorgezet"])

    def test_failed_scan_of_the_round_is_not_used(self):
        failed = self.add_scan(4, status="failed", period="2026-Q4", minutes=10)
        failed_issue = self.add_issue(failed, "c4_new_pages", url="https://www.klant.nl/nieuw/")
        self.patch("/quarterly-checklist/c4_new_pages?period=2026-Q4", {"manual_status": "afgerond"})
        self.assertEqual(self.statuses([failed_issue]), ["open"])
        self.assertEqual(self.statuses(self.q4_pages), ["opgelost", "opgelost"])


class GeoChecklistSyncTest(_RouterBase):
    def test_phase_2_still_syncs_its_geo_issue(self):
        scan = self.add_scan(2)
        issue = self.add_issue(scan, "geo_sitemap_xml")
        self.patch("/checklist/sitemap_xml", {"manual_status": "afgerond"})
        self.assertEqual(self.statuses([issue]), ["opgelost"])


if __name__ == "__main__":
    unittest.main()
