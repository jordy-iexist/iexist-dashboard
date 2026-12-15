"""Endpoints van Automatische scans en de meldingen (features/scan_schedules) op in-memory SQLite.

Koppelingen (Ahrefs, Claude, ProRankTracker, DataForSEO) zijn nep; er start geen scan. De noodremmen
van de vaste rondes staan in de tests aan.
"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import (
    Base,
    CompetitorAnalysis,
    CompetitorMonitorSettings,
    CustomerAiVisibility,
    CustomerKeywordResearch,
    CustomerWebsite,
    LaunchScan,
    Notification,
    ScanSchedule,
    User,
)
from app.db.session import get_db
from app.features.scan_schedules import notifications_router, router as router_module
from app.features.scan_schedules.services import schedules as schedules_service
from app.features.scan_schedules.services.timing import as_utc
from app.core.config import settings
from app.services import ahrefs as ahrefs_package
from app.services import dataforseo
from app.services.ahrefs import client as ahrefs
from app.services.anthropic import client as anthropic_client
from app.services.proranktracker import client as prt

USER = "user-1"
CID = "klant-1"
API = "/api/scan-schedules/customers"
# Dinsdag 15 december 2026, 10:00 UTC.
NOW = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
ORDER = ["seo_phase1", "seo_phase2", "seo_phase3", "seo_phase4", "keyword_competitors", "content_gap",
         "competitor_analysis", "monthly_report"]


def _body(**fields):
    body = {"enabled": True, "cadence": "weekly", "weekday": 0, "day_of_month": None, "time_of_day": "06:00"}
    body.update(fields)
    return body


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with self.Session() as db:
            db.add(User(id=USER, email="jan@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW))
            db.add(CustomerWebsite(id=CID, name="Klant Een", base_url="https://klant.nl/", domain="klant.nl",
                                   created_by=USER, created_at=NOW, updated_at=NOW))
            db.commit()
        self.ahrefs = Mock(return_value=True)
        self.claude = Mock(return_value=True)
        self.prt = Mock(return_value=True)
        self.dataforseo = Mock(return_value=True)
        for p in (patch.object(settings, "sitemap_monitor_enabled", True),
                  patch.object(settings, "ai_visibility_weekly_enabled", True),
                  patch.object(settings, "competitor_monitor_enabled", True),
                  patch.object(dataforseo, "is_configured", self.dataforseo),
                  patch.object(ahrefs, "is_configured", self.ahrefs),
                  patch.object(ahrefs_package, "is_configured", self.ahrefs),
                  patch.object(anthropic_client, "is_configured", self.claude),
                  patch.object(prt, "is_configured", self.prt),
                  patch.object(schedules_service, "_now", Mock(return_value=NOW))):
            p.start()
            self.addCleanup(p.stop)

        app = FastAPI()
        app.include_router(router_module.router)
        app.include_router(notifications_router.router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def add(self, *rows):
        with self.Session() as db:
            for row in rows:
                db.add(row)
            db.commit()

    def add_nulmeting(self):
        self.add(LaunchScan(id="scan-1", customer_website_id=CID, phase=1, status="completed",
                            base_url="https://klant.nl/", max_pages=500, vitals_max_pages=100, created_by=USER,
                            created_at=NOW, updated_at=NOW))

    def get(self):
        response = self.client.get(f"{API}/{CID}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def item(self, body, scan_type):
        return next(item for item in body["schedules"] if item["scan_type"] == scan_type)

    def put(self, scan_type="seo_phase1", **fields):
        return self.client.put(f"{API}/{CID}/{scan_type}", json=_body(**fields))

    def row(self, scan_type="seo_phase1"):
        with self.Session() as db:
            return (db.query(ScanSchedule)
                    .filter(ScanSchedule.customer_website_id == CID, ScanSchedule.scan_type == scan_type).first())


class GetTests(_Base):
    def test_defaults_without_rows(self):
        body = self.get()
        self.assertEqual((body["customer_website_id"], body["auto_scans_enabled"], body["timezone"]),
                         (CID, False, "Europe/Amsterdam"))
        self.assertEqual([item["scan_type"] for item in body["schedules"]], ORDER)
        for item in body["schedules"]:
            self.assertFalse(item["enabled"])
            self.assertIsNone(item["next_run_at"])
            self.assertIsNone(item["last_status"])
            self.assertEqual(item["time_of_day"], "06:00")
        phase1 = self.item(body, "seo_phase1")
        self.assertEqual((phase1["label"], phase1["group"], phase1["cadence"], phase1["weekday"],
                          phase1["day_of_month"]), ("Nulmeting", "seo_geo", "weekly", 0, None))
        self.assertEqual(phase1["allowed_cadences"], ["weekly", "biweekly", "monthly", "quarterly"])
        phase4 = self.item(body, "seo_phase4")
        self.assertEqual((phase4["cadence"], phase4["weekday"], phase4["day_of_month"]), ("quarterly", None, 1))
        report = self.item(body, "monthly_report")
        self.assertEqual((report["cadence"], report["day_of_month"], report["allowed_cadences"], report["group"]),
                         ("monthly", 2, ["monthly"], "reporting"))
        self.assertEqual(report["cost_hint"], "Eén Claude-aanroep")
        self.assertEqual(self.item(body, "keyword_competitors")["label"], "Zoekwoorden › Concurrenten")

    def test_availability(self):
        body = self.get()
        self.assertTrue(self.item(body, "seo_phase1")["available"])
        self.assertEqual(self.item(body, "seo_phase2")["unavailable_reason"], "Voer eerst een nulmeting uit")
        self.assertEqual(self.item(body, "competitor_analysis")["unavailable_reason"], "Nog geen concurrentieanalyse")
        self.assertTrue(self.item(body, "keyword_competitors")["available"])
        self.ahrefs.return_value = False
        self.claude.return_value = False
        body = self.get()
        self.assertEqual(self.item(body, "keyword_competitors")["unavailable_reason"], "Ahrefs niet gekoppeld")
        self.assertEqual(self.item(body, "content_gap")["unavailable_reason"], "Ahrefs niet gekoppeld")
        self.assertEqual(self.item(body, "monthly_report")["unavailable_reason"], "Claude niet gekoppeld")
        self.add_nulmeting()
        self.assertTrue(self.item(self.get(), "seo_phase2")["available"])

    def test_fixed_rounds(self):
        body = self.get()
        self.assertEqual([f["key"] for f in body["fixed"]], ["sitemap_monitor", "ai_visibility", "competitor_monitor"])
        self.assertTrue(all(f["description"] == "Uit" and not f["enabled"] for f in body["fixed"]))
        self.add_nulmeting()
        with self.Session() as db:
            db.get(CustomerWebsite, CID).sitemap_monitor_enabled = True
            db.add(CompetitorMonitorSettings(customer_website_id=CID, frequency="monthly", keywords=[],
                                             created_at=NOW, updated_at=NOW))
            db.commit()
        fixed = {f["key"]: f for f in self.get()["fixed"]}
        self.assertEqual(fixed["sitemap_monitor"]["description"], "Dagelijks om 05:00")
        self.assertEqual(fixed["sitemap_monitor"]["link"], f"/dashboard/livegang/seo-geo/{CID}/monitor")
        self.assertEqual(fixed["competitor_monitor"]["description"], "Maandelijks · eerste maandag 06:00")
        self.assertEqual(fixed["competitor_monitor"]["link"], f"/dashboard/klanten/{CID}/monitoring")
        self.assertEqual(fixed["ai_visibility"]["link"], f"/dashboard/klanten/{CID}/ai-zichtbaarheid")

    def test_unknown_customer_and_scan_type(self):
        self.assertEqual(self.client.get(f"{API}/onbekend").status_code, 404)
        self.assertEqual(self.client.put(f"{API}/onbekend", json={"enabled": True}).status_code, 404)
        self.assertEqual(self.client.put(f"{API}/onbekend/seo_phase1", json=_body()).status_code, 404)
        response = self.client.put(f"{API}/{CID}/livegang", json=_body())
        self.assertEqual((response.status_code, response.json()["detail"]), (404, "Onbekende soort scan."))

    def test_last_run_and_link(self):
        self.add(ScanSchedule(id="s1", customer_website_id=CID, scan_type="competitor_analysis", enabled=False,
                              cadence="weekly", weekday=0, time_of_day="06:00", last_status="completed",
                              last_ref_id="an-1", last_run_at=NOW, created_at=NOW, updated_at=NOW))
        item = self.item(self.get(), "competitor_analysis")
        self.assertEqual((item["last_status"], item["last_link"]),
                         ("completed", f"/dashboard/klanten/{CID}/analyses/an-1"))
        self.assertTrue(item["last_run_at"].startswith("2026-12-15T10:00:00"))
        self.assertTrue(item["last_run_at"].endswith(("Z", "+00:00")))


class PutScheduleTests(_Base):
    def test_enable_weekly_sets_next_run(self):
        response = self.put(weekday=0, time_of_day="06:15")
        self.assertEqual(response.status_code, 200, response.text)
        row = self.row()
        self.assertEqual((row.enabled, row.cadence, row.weekday, row.day_of_month, row.updated_by),
                         (True, "weekly", 0, None, USER))
        # maandag 21 dec 06:15 Amsterdam = 05:15 UTC
        self.assertEqual(as_utc(row.next_run_at), datetime(2026, 12, 21, 5, 15, tzinfo=timezone.utc))
        item = self.item(response.json(), "seo_phase1")
        self.assertTrue(item["enabled"])
        self.assertIsNone(item["next_run_at"])  # hoofdschakelaar staat nog uit

    def test_validation_400(self):
        cases = [
            (dict(cadence="weekly", weekday=None), "weekdag"),
            (dict(cadence="biweekly", weekday=7), "weekdag"),
            (dict(cadence="monthly", weekday=None, day_of_month=None), "dag van de maand"),
            (dict(cadence="quarterly", weekday=None, day_of_month=29), "dag van de maand"),
            (dict(cadence="daily"), "ritme"),
            (dict(time_of_day="06:10"), "kwartier"),
            (dict(time_of_day="25:00"), "kwartier"),
        ]
        for fields, word in cases:
            response = self.put(**fields)
            self.assertEqual(response.status_code, 400, fields)
            self.assertIn(word, response.json()["detail"], fields)
        self.assertIsNone(self.row())

    def test_monthly_report_only_monthly(self):
        response = self.put("monthly_report", cadence="weekly")
        self.assertEqual(response.status_code, 400)
        self.assertIn("maandelijks", response.json()["detail"])
        response = self.put("monthly_report", cadence="monthly", weekday=None, day_of_month=2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(as_utc(self.row("monthly_report").next_run_at),
                         datetime(2027, 1, 2, 5, 0, tzinfo=timezone.utc))

    def test_day_fields_are_normalized(self):
        self.put(cadence="monthly", weekday=3, day_of_month=28)
        row = self.row()
        self.assertEqual((row.weekday, row.day_of_month), (None, 28))
        self.put(cadence="weekly", weekday=3, day_of_month=28)
        row = self.row()
        self.assertEqual((row.weekday, row.day_of_month), (3, None))

    def test_cannot_enable_when_unavailable(self):
        response = self.put("seo_phase2")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"],
                         "Deze scan kan nog niet automatisch draaien: Voer eerst een nulmeting uit.")
        self.assertIsNone(self.row("seo_phase2"))
        # uitgeschakeld opslaan mag wel
        self.assertEqual(self.put("seo_phase2", enabled=False).status_code, 200)

    def test_competitor_analysis_needs_previous_analysis(self):
        self.assertEqual(self.put("competitor_analysis").status_code, 400)
        self.add(CompetitorAnalysis(id="an-1", customer_website_id=CID, created_by=USER, status="completed",
                                    country="nl", modules=["serp"], created_at=NOW, updated_at=NOW))
        self.assertEqual(self.put("competitor_analysis").status_code, 200)

    def test_disable_clears_next_run_and_retry(self):
        self.put()
        with self.Session() as db:
            row = db.get(ScanSchedule, self.row().id)
            row.retry_until = NOW + timedelta(hours=3)
            db.commit()
        self.put(enabled=False)
        row = self.row()
        self.assertEqual((row.enabled, row.next_run_at, row.retry_until), (False, None, None))

    def test_resave_without_change_keeps_retry(self):
        self.put()
        with self.Session() as db:
            row = db.get(ScanSchedule, self.row().id)
            row.retry_until = NOW + timedelta(hours=3)
            row.next_run_at = NOW - timedelta(hours=1)
            db.commit()
        self.put()
        row = self.row()
        self.assertEqual(as_utc(row.retry_until), NOW + timedelta(hours=3))
        self.assertEqual(as_utc(row.next_run_at), NOW - timedelta(hours=1))

    def test_biweekly_gets_anchor(self):
        self.put(cadence="biweekly", weekday=0)
        row = self.row()
        self.assertEqual(str(row.anchor_date), "2026-12-21")
        self.assertEqual(as_utc(row.next_run_at), datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc))
        self.put(cadence="weekly", weekday=0)
        self.assertIsNone(self.row().anchor_date)

    def test_validation_422_for_wrong_types(self):
        self.assertEqual(self.client.put(f"{API}/{CID}/seo_phase1", json={"enabled": True}).status_code, 422)


class MasterSwitchTests(_Base):
    def test_toggle_and_next_run_visible(self):
        self.put()
        response = self.client.put(f"{API}/{CID}", json={"enabled": True})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["auto_scans_enabled"])
        item = self.item(body, "seo_phase1")
        self.assertTrue(item["next_run_at"].startswith("2026-12-21T05:00:00"))
        self.assertIsNone(self.item(body, "seo_phase2")["next_run_at"])  # staat uit
        body = self.client.put(f"{API}/{CID}", json={"enabled": False}).json()
        self.assertFalse(body["auto_scans_enabled"])
        self.assertIsNone(self.item(body, "seo_phase1")["next_run_at"])
        self.assertTrue(self.row().enabled)  # instelling blijft bewaard

    def test_turning_on_recomputes_from_now(self):
        self.put()
        with self.Session() as db:
            row = db.get(ScanSchedule, self.row().id)
            row.next_run_at = NOW - timedelta(days=21)  # lang gemist
            row.retry_until = NOW - timedelta(days=20)
            db.commit()
        self.client.put(f"{API}/{CID}", json={"enabled": True})
        row = self.row()
        self.assertEqual(as_utc(row.next_run_at), datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc))
        self.assertIsNone(row.retry_until)

    def test_turning_on_again_keeps_next_run(self):
        self.put()
        self.client.put(f"{API}/{CID}", json={"enabled": True})
        with self.Session() as db:
            row = db.get(ScanSchedule, self.row().id)
            row.next_run_at = NOW - timedelta(minutes=5)  # staat op het punt te draaien
            db.commit()
        self.client.put(f"{API}/{CID}", json={"enabled": True})
        self.assertEqual(as_utc(self.row().next_run_at), NOW - timedelta(minutes=5))


class FixedTests(_Base):
    """De drie vaste rondes: velden in GET en `PUT …/fixed/{key}`."""

    def fixed(self, body=None):
        return {f["key"]: f for f in (body or self.get())["fixed"]}

    def put_fixed(self, key, value):
        return self.client.put(f"{API}/{CID}/fixed/{key}", json={"value": value})

    def add_visibility(self, status="completed"):
        self.add(CustomerAiVisibility(customer_website_id=CID, status=status, created_by=USER,
                                      created_at=NOW, updated_at=NOW))

    def customer(self):
        with self.Session() as db:
            return db.get(CustomerWebsite, CID)

    def monitor(self):
        with self.Session() as db:
            return db.get(CompetitorMonitorSettings, CID)

    def test_new_fields_defaults(self):
        fixed = self.fixed()
        sitemap, ai, monitor = fixed["sitemap_monitor"], fixed["ai_visibility"], fixed["competitor_monitor"]
        self.assertEqual((sitemap["control"], sitemap["value"], sitemap["options"]), ("toggle", "off", ["on", "off"]))
        self.assertEqual((sitemap["available"], sitemap["unavailable_reason"]),
                         (False, "Voer eerst een nulmeting uit"))
        # AI-zichtbaarheid staat per klant standaard aan, maar draait pas na een eerste meting.
        self.assertEqual((ai["control"], ai["value"], ai["enabled"], ai["description"]),
                         ("toggle", "on", False, "Uit"))
        self.assertEqual(ai["unavailable_reason"],
                         "Nog niet gemeten: staat de site in de AI-tracking van ProRankTracker?")
        self.assertEqual((monitor["control"], monitor["value"], monitor["options"], monitor["available"],
                          monitor["unavailable_reason"]),
                         ("frequency", "off", ["weekly", "monthly", "off"], True, None))
        self.assertEqual(monitor["link"], f"/dashboard/klanten/{CID}/monitoring")

    def test_availability_reasons(self):
        self.add_nulmeting()
        self.add_visibility("none")
        fixed = self.fixed()
        self.assertTrue(fixed["sitemap_monitor"]["available"])
        self.assertFalse(fixed["ai_visibility"]["available"])  # status "none" = alleen een voorstel
        with self.Session() as db:
            db.get(CustomerAiVisibility, CID).status = "completed"
            db.commit()
        fixed = self.fixed()
        self.assertEqual((fixed["ai_visibility"]["available"], fixed["ai_visibility"]["enabled"]), (True, True))
        self.assertEqual(fixed["ai_visibility"]["description"], "Wekelijks op maandag om 05:00")

        self.prt.return_value = False
        self.dataforseo.return_value = False
        fixed = self.fixed()
        self.assertEqual(fixed["ai_visibility"]["unavailable_reason"], "ProRankTracker niet gekoppeld")
        self.assertEqual(fixed["competitor_monitor"]["unavailable_reason"], "DataForSEO niet gekoppeld")
        self.assertEqual(fixed["ai_visibility"]["value"], "on")  # de stand blijft, los van de koppeling

        settings.sitemap_monitor_enabled = False
        settings.ai_visibility_weekly_enabled = False
        settings.competitor_monitor_enabled = False
        fixed = self.fixed()
        self.assertEqual(fixed["sitemap_monitor"]["unavailable_reason"],
                         "Staat uit voor alle klanten (SITEMAP_MONITOR_ENABLED)")
        self.assertEqual(fixed["ai_visibility"]["unavailable_reason"],
                         "Staat uit voor alle klanten (AI_VISIBILITY_WEEKLY_ENABLED)")
        self.assertEqual(fixed["competitor_monitor"]["unavailable_reason"],
                         "Staat uit voor alle klanten (COMPETITOR_MONITOR_ENABLED)")

    def test_sitemap_without_website(self):
        with self.Session() as db:
            db.get(CustomerWebsite, CID).base_url = ""
            db.commit()
        self.assertEqual(self.fixed()["sitemap_monitor"]["unavailable_reason"], "Deze klant heeft geen website-adres")

    def test_put_sitemap_on_and_off(self):
        self.add_nulmeting()
        response = self.put_fixed("sitemap_monitor", "on")
        self.assertEqual(response.status_code, 200, response.text)
        item = self.fixed(response.json())["sitemap_monitor"]
        self.assertEqual((item["value"], item["enabled"], item["description"]), ("on", True, "Dagelijks om 05:00"))
        self.assertTrue(self.customer().sitemap_monitor_enabled)
        self.assertNotEqual(as_utc(self.customer().updated_at), NOW)

        item = self.fixed(self.put_fixed("sitemap_monitor", "off").json())["sitemap_monitor"]
        self.assertEqual((item["value"], item["enabled"], item["description"]), ("off", False, "Uit"))
        self.assertFalse(self.customer().sitemap_monitor_enabled)

    def test_put_ai_visibility(self):
        self.add_visibility()
        item = self.fixed(self.put_fixed("ai_visibility", "off").json())["ai_visibility"]
        self.assertEqual((item["value"], item["enabled"], item["description"]), ("off", False, "Uit"))
        self.assertFalse(self.customer().ai_visibility_weekly_enabled)
        response = self.put_fixed("ai_visibility", "on")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.fixed(response.json())["ai_visibility"]["enabled"], True)
        self.assertTrue(self.customer().ai_visibility_weekly_enabled)

    def test_put_competitor_monitor_suggests_keywords(self):
        self.add(CustomerKeywordResearch(
            customer_website_id=CID, status="completed", created_by=USER, created_at=NOW, updated_at=NOW,
            data={"customer_domain": "klant.nl",
                  "groups": [{"id": "g1", "name": "SEO", "intent": "commercieel", "relevant": True}],
                  "keywords": [{"key": f"seo {i}", "keyword": f"seo {i}", "volume": 100 - i, "group_id": "g1"}
                               for i in range(3)]},
        ))
        response = self.put_fixed("competitor_monitor", "weekly")
        self.assertEqual(response.status_code, 200, response.text)
        item = self.fixed(response.json())["competitor_monitor"]
        self.assertEqual((item["value"], item["enabled"], item["description"]),
                         ("weekly", True, "Wekelijks op maandag om 06:00"))
        row = self.monitor()
        self.assertEqual((row.frequency, row.updated_by), ("weekly", USER))
        self.assertEqual([k["keyword"] for k in row.keywords], ["seo 0", "seo 1", "seo 2"])

        item = self.fixed(self.put_fixed("competitor_monitor", "monthly").json())["competitor_monitor"]
        self.assertEqual((item["value"], item["description"]), ("monthly", "Maandelijks · eerste maandag 06:00"))
        item = self.fixed(self.put_fixed("competitor_monitor", "off").json())["competitor_monitor"]
        self.assertEqual((item["value"], item["enabled"], item["description"]), ("off", False, "Uit"))
        self.assertEqual(len(self.monitor().keywords), 3)  # de lijst blijft bewaard

    def test_invalid_values_400(self):
        self.add_nulmeting()
        for key, value, word in (("sitemap_monitor", "weekly", "aan of uit"), ("ai_visibility", "true", "aan of uit"),
                                 ("competitor_monitor", "on", "Wekelijks"), ("competitor_monitor", "daily", "Wekelijks")):
            response = self.put_fixed(key, value)
            self.assertEqual(response.status_code, 400, (key, value))
            self.assertIn(word, response.json()["detail"], (key, value))
        self.assertFalse(self.customer().sitemap_monitor_enabled)
        self.assertIsNone(self.monitor())
        self.assertEqual(self.client.put(f"{API}/{CID}/fixed/sitemap_monitor", json={}).status_code, 422)

    def test_enable_while_unavailable_400_but_disable_allowed(self):
        response = self.put_fixed("sitemap_monitor", "on")
        self.assertEqual((response.status_code, response.json()["detail"]),
                         (400, "Sitemap-monitor kan nog niet aan: Voer eerst een nulmeting uit."))
        self.assertFalse(self.customer().sitemap_monitor_enabled)

        response = self.put_fixed("ai_visibility", "on")  # nog nooit gemeten
        self.assertEqual(response.status_code, 400)
        self.assertIn("Nog niet gemeten", response.json()["detail"])

        self.dataforseo.return_value = False
        response = self.put_fixed("competitor_monitor", "weekly")
        self.assertEqual((response.status_code, response.json()["detail"]),
                         (400, "Concurrentmonitoring kan nog niet aan: DataForSEO niet gekoppeld."))
        self.assertIsNone(self.monitor())

        # Uitzetten mag altijd, ook als de ronde niet beschikbaar is.
        with self.Session() as db:
            db.get(CustomerWebsite, CID).sitemap_monitor_enabled = True
            db.add(CompetitorMonitorSettings(customer_website_id=CID, frequency="weekly", keywords=[],
                                             created_at=NOW, updated_at=NOW))
            db.commit()
        for key in ("sitemap_monitor", "ai_visibility", "competitor_monitor"):
            response = self.put_fixed(key, "off")
            self.assertEqual(response.status_code, 200, (key, response.text))
            self.assertEqual(self.fixed(response.json())[key]["value"], "off")
        self.assertFalse(self.customer().sitemap_monitor_enabled)
        self.assertFalse(self.customer().ai_visibility_weekly_enabled)
        self.assertEqual(self.monitor().frequency, "off")

    def test_independent_of_master_switch(self):
        self.add_nulmeting()
        self.put_fixed("sitemap_monitor", "on")
        body = self.client.put(f"{API}/{CID}", json={"enabled": False}).json()
        self.assertTrue(self.fixed(body)["sitemap_monitor"]["enabled"])
        self.assertTrue(self.customer().sitemap_monitor_enabled)
        body = self.client.put(f"{API}/{CID}", json={"enabled": True}).json()
        self.assertTrue(body["auto_scans_enabled"])
        self.assertTrue(self.fixed(body)["sitemap_monitor"]["enabled"])
        self.assertTrue(self.customer().sitemap_monitor_enabled)

    def test_unknown_customer_and_key_404(self):
        self.assertEqual(self.client.put(f"{API}/onbekend/fixed/sitemap_monitor", json={"value": "on"}).status_code,
                         404)
        response = self.put_fixed("livegang", "on")
        self.assertEqual((response.status_code, response.json()["detail"]), (404, "Onbekende vaste ronde."))


class NotificationTests(_Base):
    def add_note(self, note_id, created_at, customer=CID):
        self.add(Notification(id=note_id, customer_website_id=customer, kind="scan_completed",
                              title="Nulmeting voltooid", body="Klaar.", link=f"/dashboard/x/{note_id}",
                              created_at=created_at))

    def test_list_unread_and_seen(self):
        body = self.client.get("/api/notifications").json()
        self.assertEqual(body, {"items": [], "unread": 0})
        self.add_note("n1", NOW - timedelta(hours=2))
        self.add_note("n2", NOW - timedelta(hours=1), customer=None)
        body = self.client.get("/api/notifications").json()
        self.assertEqual(body["unread"], 2)
        self.assertEqual([item["id"] for item in body["items"]], ["n2", "n1"])
        first = body["items"][1]
        self.assertEqual((first["customer_website_id"], first["customer_name"], first["kind"], first["link"]),
                         (CID, "Klant Een", "scan_completed", "/dashboard/x/n1"))
        self.assertIsNone(body["items"][0]["customer_name"])

        response = self.client.post("/api/notifications/seen")
        self.assertEqual((response.status_code, response.json()), (200, {"unread": 0}))
        self.assertEqual(self.client.get("/api/notifications").json()["unread"], 0)

        self.add_note("n3", datetime.now(timezone.utc) + timedelta(minutes=1))
        body = self.client.get("/api/notifications").json()
        self.assertEqual((body["unread"], len(body["items"])), (1, 3))

    def test_limit_30(self):
        for index in range(35):
            self.add_note(f"n{index:02d}", NOW - timedelta(minutes=index))
        body = self.client.get("/api/notifications").json()
        self.assertEqual((len(body["items"]), body["unread"]), (30, 35))
        self.assertEqual(body["items"][0]["id"], "n00")


if __name__ == "__main__":
    unittest.main()
