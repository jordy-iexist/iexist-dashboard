"""Actiepunten per hoofdregel van de scanlijst: velden in de respons, filter `issue_group`, CSV-export.

De groep wordt bij het uitlezen afgeleid uit `scan_catalog`; er wordt niets van opgeslagen.
Database: SQLite in het geheugen met alleen de benodigde tabellen.
"""
import csv
import io
import unittest
import uuid
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import CustomerCategory, CustomerWebsite, LaunchMondayTopic, LaunchScan, LaunchScanIssue
from app.db.session import get_db
from app.features.launch_checklist.router import router
from app.features.launch_checklist.services.scan_catalog import entry_for

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
UNKNOWN = "onbekend_type_xyz"


class IssueGroupsRouterTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, NOW.isoformat))
        for model in (CustomerCategory, CustomerWebsite, LaunchScan, LaunchScanIssue, LaunchMondayTopic):
            model.__table__.create(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.addCleanup(self.db.close)

        customer_id = str(uuid.uuid4())
        self.db.add(CustomerWebsite(
            id=customer_id, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
            created_by="user-1", created_at=NOW, updated_at=NOW,
        ))
        self.scan = LaunchScan(
            id=str(uuid.uuid4()), customer_website_id=customer_id, phase=1, status="completed",
            base_url="https://www.klant.nl/", total_urls=0, inventoried_urls=0, failed_urls=0, max_pages=500,
            vitals_max_pages=0, vitals_total=0, vitals_measured=0, created_by="user-1",
            created_at=NOW, updated_at=NOW,
        )
        self.db.add(self.scan)
        # Bewust door elkaar: ernst en documentvolgorde lopen niet gelijk op.
        for issue_type, severity, path in (
            ("title_missing", "laag", "/a/"),
            (UNKNOWN, "hoog", "/b/"),
            ("h1_multiple", "middel", "/c/"),
            ("h1_missing", "hoog", "/d/"),
            ("h1_missing", "hoog", "/e/"),
            ("fetch_error", "middel", "/f/"),
        ):
            self.db.add(LaunchScanIssue(
                id=str(uuid.uuid4()), scan_id=self.scan.id, issue_type=issue_type, category="on-page",
                severity=severity, title=f"{issue_type} op {path}", description="d",
                url=f"https://www.klant.nl{path}", status="open", created_at=NOW, updated_at=NOW,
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
        self.url = f"/api/launch-checklist/scans/{self.scan.id}/issues"

    def get(self, **params):
        response = self.client.get(self.url, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_groups_carry_catalog_fields_in_document_order(self):
        groups = self.get()["groups"]
        self.assertEqual([g["issue_type"] for g in groups],
                         ["fetch_error", "title_missing", "h1_missing", "h1_multiple", UNKNOWN])
        h1 = next(g for g in groups if g["issue_type"] == "h1_multiple")
        self.assertEqual(
            {k: h1[k] for k in ("code", "group", "group_label", "section", "section_label")},
            {"code": "O3.2", "group": "O3", "group_label": "H1", "section": "on-page", "section_label": "On-page"},
        )
        self.assertEqual(h1["rank"], entry_for("h1_multiple").rank)

    def test_issues_carry_catalog_fields(self):
        issues = {i["issue_type"]: i for i in self.get()["issues"]}
        item = issues["h1_missing"]
        self.assertEqual(
            {k: item[k] for k in ("code", "issue_group", "issue_group_label", "section", "section_label")},
            {"code": "O3.1", "issue_group": "O3", "issue_group_label": "H1",
             "section": "on-page", "section_label": "On-page"},
        )

    def test_unknown_type_falls_under_overig(self):
        data = self.get()
        group = next(g for g in data["groups"] if g["issue_type"] == UNKNOWN)
        self.assertEqual((group["group"], group["group_label"], group["section_label"]), ("X", "Overig", "Overig"))
        issue = next(i for i in data["issues"] if i["issue_type"] == UNKNOWN)
        self.assertEqual((issue["issue_group"], issue["issue_group_label"]), ("X", "Overig"))

    def test_code_label_is_text_of_the_check(self):
        data = self.get()
        groups = {g["issue_type"]: g for g in data["groups"]}
        issues = {i["issue_type"]: i for i in data["issues"]}
        self.assertEqual(groups["h1_missing"]["code_label"], "H1 ontbreekt (geen H1 op de pagina)")
        self.assertEqual(issues["h1_missing"]["code_label"], "H1 ontbreekt (geen H1 op de pagina)")
        self.assertEqual(issues["fetch_error"]["code_label"], "Pagina geeft 5xx-fout of geen antwoord")
        # Onder "Overig" hoort geen controle uit de scanlijst.
        self.assertIsNone(groups[UNKNOWN]["code_label"])
        self.assertIsNone(issues[UNKNOWN]["code_label"])

    def test_code_label_on_main_rule_is_text_of_main_rule(self):
        self.db.add(LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=self.scan.id, issue_type="canonical_mismatch", category="techniek",
            severity="middel", title="t", description="d", url="https://www.klant.nl/g/", status="open",
            created_at=NOW, updated_at=NOW,
        ))
        self.db.commit()
        group = next(g for g in self.get()["groups"] if g["issue_type"] == "canonical_mismatch")
        self.assertEqual((group["code"], group["code_label"]), ("T5", "Canonical wijst naar andere URL"))

    def test_open_by_severity_counts_only_open(self):
        h1 = [i for i in self.db.query(LaunchScanIssue).all() if i.issue_type == "h1_missing"]
        h1[0].status = "opgelost"
        self.db.add(LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=self.scan.id, issue_type="h1_missing", category="on-page",
            severity="laag", title="t", description="d", url="https://www.klant.nl/g/", status="open",
            created_at=NOW, updated_at=NOW,
        ))
        self.db.commit()
        groups = {g["issue_type"]: g for g in self.get()["groups"]}
        group = groups["h1_missing"]
        self.assertEqual((group["count"], group["open"]), (3, 2))
        self.assertEqual(group["open_by_severity"], {"hoog": 1, "middel": 0, "laag": 1})
        self.assertEqual(sum(group["open_by_severity"].values()), group["open"])
        self.assertEqual(groups["title_missing"]["open_by_severity"], {"hoog": 0, "middel": 0, "laag": 1})

    def test_filter_on_issue_group(self):
        data = self.get(issue_group="O3")
        self.assertEqual(data["total"], 3)
        self.assertEqual({i["issue_type"] for i in data["issues"]}, {"h1_missing", "h1_multiple"})
        # De zijbalk blijft de hele scan tonen.
        self.assertEqual(len(data["groups"]), 5)

        self.assertEqual({i["issue_type"] for i in self.get(issue_group="X")["issues"]}, {UNKNOWN})
        self.assertEqual(self.get(issue_group="Q9")["total"], 0)

    def test_issue_type_filter_still_works(self):
        data = self.get(issue_type="h1_multiple")
        self.assertEqual([i["issue_type"] for i in data["issues"]], ["h1_multiple"])

    def test_export_has_code_and_group_in_document_order(self):
        response = self.client.get(f"/api/launch-checklist/scans/{self.scan.id}/export?kind=issues")
        self.assertEqual(response.status_code, 200, response.text)
        text = response.content.decode("utf-8").lstrip("﻿")
        rows = list(csv.reader(io.StringIO(text), delimiter=";"))
        self.assertEqual(rows[0], ["Ernst", "Categorie", "Code", "Groep", "Type", "Titel", "URL", "Beschrijving",
                                   "Aanbeveling", "Status"])
        self.assertEqual([r[2] for r in rows[1:]], ["T1.1", "O1.1", "O3.1", "O3.1", "O3.2", "X"])
        self.assertEqual([r[3] for r in rows[1:]][-2:], ["H1", "Overig"])


if __name__ == "__main__":
    unittest.main()
