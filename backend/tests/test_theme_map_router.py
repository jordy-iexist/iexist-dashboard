"""Endpoints van Zoekwoorden › Themakaart (features/keywords/theme_router.py) en de mapper.

In-memory SQLite; de taak (`run_keyword_theme_map_task.delay`) en `is_configured` van Ahrefs zijn
vervangen: geen netwerk en geen Celery.
"""
import unittest
import uuid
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
    CustomerCompetitorOverview as Scan,
    CustomerKeywordThemeMap as Row,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.keywords import gap_mappers, theme_mappers
from app.features.keywords import theme_router as router_module
from app.features.keywords.schemas import Heatmap, Snapshot, SnapshotCompetitor, SourceInfo, Sources, Summary
from app.features.keywords.theme_router import router
from app.features.keywords.theme_schemas import (
    AdjacentPair,
    DomainDistribution,
    ExpansionItem,
    Segment,
    Theme,
    ThemeDetail,
    ThemeMapOverview,
    ThemeMapSnapshot,
)
from app.worker.tasks import run_keyword_theme_map_task

USER = "user-1"
TOP5 = ["a.nl", "b.nl", "c.nl", "d.nl", "e.nl"]
ESTIMATE = 6 * 150 * 14


def _now():
    return datetime.now(timezone.utc)


def scan_snapshot(top5):
    ok = SourceInfo(state="ok")
    competitors = [SnapshotCompetitor(domain=d, origin="ahrefs", in_top5=True) for d in top5]
    competitors.append(SnapshotCompetitor(domain="weg.nl", origin="ahrefs", in_top5=False))
    return Snapshot(sources=Sources(ahrefs=ok, prt=ok, claude=ok, profile=ok), competitors=competitors,
                    heatmap=Heatmap(state="ok"), summary=Summary(state="skipped")).model_dump(mode="json")


def theme_snapshot(domain="klant.nl"):
    return ThemeMapSnapshot(
        customer_domain=domain, competitors=TOP5[:3], has_profile_services=True,
        themes=[Theme(id="t1", name="Webdesign", service="Webdesign", color_index=0),
                Theme(id="t2", name="Hosting", service=None, color_index=1)],
        distribution=[DomainDistribution(domain=domain, is_customer=True, total_traffic=100,
                                         segments=[Segment(theme_id="t1", share_pct=80),
                                                   Segment(theme_id=None, share_pct=20)])],
        details=[ThemeDetail(theme_id="t1", name="Webdesign", service="Webdesign", customer_pages=6,
                             customer_keywords=12, strong_competitors=2, competitor_count=3, status="sterk"),
                 ThemeDetail(theme_id="t2", name="Hosting", service=None, status="geen_dienst",
                             deepest={"domain": "a.nl", "pages": 5}, competitor_count=3, strong_competitors=1)],
        adjacent=[AdjacentPair(a_theme_id="t1", a_name="Webdesign", b_theme_id="t2", b_name="Hosting", both=1,
                               strong_in_a=2, total=3)],
        expansion=[ExpansionItem(theme_id="t2", name="Hosting", pages_suggested=5, has_service=False, adjacent=False,
                                 value_level=3, score=30, status="geen_dienst")],
        expansion_note="Hosting hoort bij geen dienst.",
    ).model_dump(mode="json")


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://www.klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

        self.ahrefs = self._patch(gap_mappers.ahrefs, "is_configured", Mock(return_value=True))
        self.delay = self._patch(run_keyword_theme_map_task, "delay", Mock())

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add_scan(self, top5=TOP5, *, completed_at="now", target="klant.nl"):
        now = _now()
        with self.Session() as db:
            db.add(Scan(customer_website_id=self.customer_id, status="completed", target=target, country="nl",
                        data=scan_snapshot(top5), created_by=USER, created_at=now, updated_at=now,
                        completed_at=now if completed_at == "now" else completed_at))
            db.commit()

    def add_row(self, status="completed", *, updated_at=None, data="default", **fields):
        now = _now()
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=updated_at or now, data=theme_snapshot() if data == "default" else data,
                       **fields))
            db.commit()

    def set_profile(self, profile):
        with self.Session() as db:
            db.get(CustomerWebsite, self.customer_id).profile = profile
            db.commit()

    def row(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def url(self, suffix="", customer_id=None):
        return f"/api/keywords/customers/{customer_id or self.customer_id}/theme-map{suffix}"

    def get(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200, response.text)
        return ThemeMapOverview.model_validate(response.json())

    def start(self):
        return self.client.post(self.url("/start"))

    def assert_error(self, response, status, detail):
        self.assertEqual((response.status_code, response.json()["detail"]), (status, detail))


class GetTest(_Base):
    def test_idle_without_scan(self):
        body = self.get()
        self.assertEqual((body.customer_id, body.domain, body.status, body.error_message),
                         (self.customer_id, "klant.nl", "idle", None))
        self.assertEqual(body.blocked.model_dump(),
                         {"reason": "no_scan", "message": theme_mappers.BLOCKED_MESSAGES["no_scan"]})
        self.assertEqual((body.competitors, body.snapshot, body.ahrefs_units, body.unit_estimate, body.stale),
                         ([], None, None, ESTIMATE, False))
        self.assertFalse(body.has_profile_services)

    def test_contract_field_names(self):
        self.add_scan()
        self.add_row(ahrefs_units=12345, completed_at=_now(), source_scan_completed_at=_now() + timedelta(seconds=5))
        data = self.client.get(self.url()).json()
        self.assertEqual(set(data), {
            "customer_id", "domain", "status", "error_message", "started_at", "completed_at", "ahrefs_units",
            "unit_estimate", "blocked", "stale", "has_profile_services", "competitors", "snapshot",
        })
        snapshot = data["snapshot"]
        self.assertEqual(set(snapshot), {
            "customer_domain", "competitors", "has_profile_services", "themes", "distribution", "details", "kpis",
            "adjacent", "expansion", "expansion_note", "sample",
        })
        self.assertEqual(set(snapshot["themes"][0]), {"id", "name", "service", "color_index"})
        self.assertEqual(set(snapshot["distribution"][0]), {"domain", "is_customer", "total_traffic", "segments"})
        self.assertEqual(set(snapshot["distribution"][0]["segments"][0]), {"theme_id", "share_pct"})
        self.assertEqual(set(snapshot["details"][0]), {
            "theme_id", "name", "service", "customer_pages", "customer_keywords", "strong_competitors",
            "competitor_count", "deepest", "status",
        })
        self.assertEqual(snapshot["details"][1]["deepest"], {"domain": "a.nl", "pages": 5})
        self.assertEqual(set(snapshot["kpis"]), {"customer_themes", "customer_strong", "competitor_themes", "gaps",
                                                 "fitting_expansions"})
        self.assertEqual(set(snapshot["adjacent"][0]), {"a_theme_id", "a_name", "b_theme_id", "b_name", "both",
                                                        "strong_in_a", "total"})
        self.assertEqual(set(snapshot["expansion"][0]), {"theme_id", "name", "pages_suggested", "has_service",
                                                         "adjacent", "value_level", "score", "status"})
        self.assertEqual(set(snapshot["sample"]), {"keywords_per_domain", "branded_excluded", "ai_used"})
        self.assertEqual((data["status"], data["ahrefs_units"], data["blocked"], data["stale"], data["competitors"]),
                         ("completed", 12345, None, False, TOP5))

    def test_blocked_reasons(self):
        self.add_scan(top5=["a.nl"])
        body = self.get()
        self.assertEqual(body.blocked.reason, "too_few_competitors")
        self.assertEqual((body.competitors, body.unit_estimate), (["a.nl"], 2 * 150 * 14))
        self.ahrefs.return_value = False
        self.assertEqual(self.get().blocked.reason, "ahrefs_not_configured")

    def test_profile_services(self):
        self.set_profile({"services": [{"name": "Webdesign"}]})
        self.assertTrue(self.get().has_profile_services)

    def test_stale_when_scan_is_newer(self):
        self.add_scan()
        self.add_row(source_scan_completed_at=_now() - timedelta(days=2))
        self.assertTrue(self.get().stale)

    def test_not_stale_when_scan_unchanged(self):
        done = _now() - timedelta(days=1)
        self.add_scan(completed_at=done)
        self.add_row(source_scan_completed_at=done)
        self.assertFalse(self.get().stale)

    def test_stale_when_domain_changed(self):
        self.add_row(data=theme_snapshot(domain="oud.nl"))
        self.assertTrue(self.get().stale)

    def test_stuck_run_becomes_failed_and_keeps_snapshot(self):
        self.add_row(status="grouping", updated_at=_now() - timedelta(minutes=16))
        body = self.get()
        self.assertEqual((body.status, body.error_message), ("failed", router_module.MESSAGES["stale"]))
        self.assertIsNotNone(body.snapshot)

    def test_running_recently_stays_and_shows_previous_snapshot(self):
        self.add_row(status="collecting", updated_at=_now() - timedelta(minutes=5))
        body = self.get()
        self.assertEqual(body.status, "collecting")
        self.assertEqual(body.snapshot.expansion_note, "Hosting hoort bij geen dienst.")

    def test_unknown_customer(self):
        self.assert_error(self.client.get(self.url(customer_id="bestaat-niet")), 404,
                          router_module.MESSAGES["customer"])


class StartTest(_Base):
    def setUp(self):
        super().setUp()
        self.add_scan()

    def test_start_creates_pending_row(self):
        response = self.start()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "pending")
        self.delay.assert_called_once_with(self.customer_id)
        row = self.row()
        self.assertEqual((row.status, row.created_by), ("pending", USER))

    def test_restart_after_failed_keeps_snapshot(self):
        self.add_row(status="failed", error_message="Kapot.")
        body = ThemeMapOverview.model_validate(self.start().json())
        self.assertEqual((body.status, body.error_message), ("pending", None))
        self.assertIsNotNone(body.snapshot)
        self.delay.assert_called_once()

    def test_409_while_running(self):
        self.add_row(status="collecting")
        self.assert_error(self.start(), 409, router_module.MESSAGES["running"])
        self.delay.assert_not_called()
        self.assertEqual(self.row().status, "collecting")

    def test_409_when_blocked(self):
        with self.Session() as db:
            db.query(Scan).delete()
            db.commit()
        self.assert_error(self.start(), 409, theme_mappers.BLOCKED_MESSAGES["no_scan"])
        self.delay.assert_not_called()
        self.assertIsNone(self.row())

    def test_503_without_ahrefs(self):
        self.ahrefs.return_value = False
        self.assert_error(self.start(), 503, theme_mappers.BLOCKED_MESSAGES["ahrefs_not_configured"])
        self.assertIsNone(self.row())

    def test_stuck_run_can_be_restarted(self):
        self.add_row(status="pending", updated_at=_now() - timedelta(minutes=20))
        self.assertEqual(self.start().status_code, 200)
        self.assertEqual(self.row().status, "pending")
        self.delay.assert_called_once()

    def test_503_without_queue(self):
        self.add_row(status="completed")
        self.delay.side_effect = ConnectionError("redis weg")
        with self.assertLogs(router_module.logger, "ERROR"):
            response = self.start()
        self.assert_error(response, 503, router_module.MESSAGES["not_queued"])
        row = self.row()
        self.assertEqual((row.status, row.error_message), ("failed", router_module.MESSAGES["not_queued"]))
        self.assertIsNotNone(row.data)  # het vorige resultaat blijft staan


if __name__ == "__main__":
    unittest.main()
