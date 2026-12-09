"""Zoekwoorden › stappen (features/keywords/steps_router.py en services/steps.py).

In-memory SQLite; `is_configured` van Ahrefs is vervangen, Search Console en het inplannen van
Celery-taken zijn vervangen door nepfuncties die niet aangeroepen mogen worden. Geen netwerk.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from celery.app.task import Task
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import (
    Base,
    CompetitorMonitorRun,
    CompetitorMonitorSettings,
    CustomerCompetitorOverview,
    CustomerKeywordDetail,
    CustomerKeywordGap,
    CustomerKeywordOpportunities,
    CustomerKeywordResearch,
    CustomerKeywordThemeMap,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.keywords import research_mappers
from app.features.keywords.schemas import Heatmap, Snapshot, SnapshotCompetitor, SourceInfo, Sources, Summary
from app.features.keywords.services import steps
from app.features.keywords.steps_router import router
from app.features.keywords.steps_schemas import STEP_ORDER, StepsOverview

USER = "user-1"
PROFILE = {"company_type": "Dakdekkersbedrijf", "services": [{"name": "Dakreparatie"}, {"name": "Dakisolatie"}]}


def _now():
    return datetime.now(timezone.utc)


def scan_data(*top5, basis="ahrefs", run_id=None, run_at=None):
    ok = SourceInfo(state="ok")
    return Snapshot(
        overlap_basis=basis, tracked_sample=3 if basis != "ahrefs" else 0, monitor_run_id=run_id,
        monitor_run_at=run_at, sources=Sources(ahrefs=ok, prt=ok, claude=ok, profile=ok),
        competitors=[SnapshotCompetitor(domain=d, origin="ahrefs", in_top5=True) for d in top5],
        heatmap=Heatmap(state="ok"), summary=Summary(state="skipped"),
    ).model_dump(mode="json")


def monitor_keywords(count=3):
    return [{"keyword": f"zoekwoord {i}", "customer_position": None, "customer_url": None,
             "results": [{"position": 1, "url": f"https://rivaal{i}.nl/", "domain": f"rivaal{i}.nl", "title": None}]}
            for i in range(count)]


class _Base(unittest.TestCase):
    profile = PROFILE
    base_url = "https://www.klant.nl/"

    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.cid = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.cid, name="Klant", base_url=self.base_url, domain="klant.nl",
                                   profile=self.profile, created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

        self.ahrefs = self._patch(steps.ahrefs, "is_configured", Mock(return_value=True))
        # Search Console mag niet geraadpleegd worden (netwerkaanroep) en er mag niets ingepland worden.
        self.gsc = self._patch(research_mappers, "gsc_state", Mock(side_effect=AssertionError("Search Console")))
        self.apply_async = self._patch(Task, "apply_async", Mock(side_effect=AssertionError("taak ingepland")))
        self.flushes = 0

        def count_flush(*_args):
            self.flushes += 1

        event.listen(self.Session, "before_flush", count_flush)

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

    def add(self, model, **fields):
        now = _now()
        values = dict(customer_website_id=self.cid, created_by=USER, created_at=now, updated_at=now)
        values.update(fields)
        with self.Session() as db:
            db.add(model(**values))
            db.commit()

    def add_monitor_run(self, run_id, *, status="done", finished=None, updated=None, keywords=None):
        finished = finished or _now() - timedelta(days=2)
        with self.Session() as db:
            db.add(CompetitorMonitorRun(
                id=run_id, customer_website_id=self.cid, status=status, trigger="manual",
                keywords=monitor_keywords() if keywords is None else keywords, stats={},
                started_at=finished - timedelta(minutes=10),
                finished_at=finished if status in ("done", "failed") else None, updated_at=updated or finished))
            db.commit()
        return finished

    def add_settings(self, *, frequency="weekly", keywords=2):
        with self.Session() as db:
            db.add(CompetitorMonitorSettings(
                customer_website_id=self.cid, frequency=frequency, domain_judgments={}, created_at=_now(),
                updated_at=_now(), keywords=[{"keyword": f"zoekwoord {i}", "source": "manual"} for i in range(keywords)]))
            db.commit()

    def get(self) -> StepsOverview:
        self.flushes = 0
        response = self.client.get(f"/api/keywords/customers/{self.cid}/steps")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.flushes, 0, "de GET mag niets wegschrijven")
        body = StepsOverview.model_validate(response.json())
        self.assertEqual([s.key for s in body.steps], list(STEP_ORDER))
        return body

    @staticmethod
    def by_key(body: StepsOverview):
        return {s.key: s for s in body.steps}


class EmptyCustomerTest(_Base):
    profile = {"company_type": "Dakdekker"}

    def test_new_customer(self):
        body = self.get()
        found = self.by_key(body)
        self.assertEqual(body.next, "profile")
        self.assertEqual({k: s.state for k, s in found.items()}, {
            "profile": "todo", "research": "blocked", "monitoring": "todo", "competitors": "todo",
            "content_gap": "blocked", "theme_map": "blocked", "opportunities": "todo", "detail": "todo",
        })
        self.assertEqual((found["profile"].count, found["profile"].detail), (0, steps.NO_SERVICES_DETAIL))
        self.assertEqual(found["research"].blocked_by, "profile")
        self.assertEqual((found["content_gap"].blocked_by, found["theme_map"].blocked_by), ("competitors", "competitors"))
        self.assertEqual((found["monitoring"].count, found["monitoring"].detail), (0, steps.NO_KEYWORDS_DETAIL))
        self.assertEqual({k for k, s in found.items() if s.optional}, {"theme_map", "detail"})
        self.assertEqual((found["detail"].count, found["detail"].completed_at), (0, None))
        self.assertTrue(all(s.completed_at is None for s in body.steps))
        self.gsc.assert_not_called()

    def test_gsc_property_counts_as_research_source(self):
        with self.Session() as db:
            db.get(CustomerWebsite, self.cid).gsc_property = "sc-domain:klant.nl"
            db.commit()
        found = self.by_key(self.get())
        self.assertEqual((found["research"].state, found["research"].blocked_by), ("todo", None))

    def test_flush_counter_sees_writes(self):
        # Controle van de testopzet: een schrijfactie telt wel mee.
        self.flushes = 0
        self.add(CustomerKeywordThemeMap, status="idle")
        self.assertGreater(self.flushes, 0)

    def test_unknown_customer(self):
        response = self.client.get("/api/keywords/customers/onbekend/steps")
        self.assertEqual((response.status_code, response.json()["detail"]), (404, "Klant niet gevonden."))

    def test_without_ahrefs(self):
        self.ahrefs.return_value = False
        found = self.by_key(self.get())
        self.assertEqual((found["competitors"].state, found["competitors"].detail), ("todo", steps.NO_AHREFS_DETAIL))
        self.assertEqual((found["opportunities"].detail, found["research"].state), (steps.NO_AHREFS_DETAIL, "todo"))


class StatesTest(_Base):
    def test_profile_done_and_research_next(self):
        body = self.get()
        found = self.by_key(body)
        self.assertEqual((found["profile"].state, found["profile"].count, found["profile"].detail),
                         ("done", 2, "2 diensten"))
        self.assertEqual((found["research"].state, body.next), ("todo", "research"))

    def test_every_state(self):
        now = _now()
        research_done = now - timedelta(days=10)
        gap_done = now - timedelta(days=5)
        scan_done = now - timedelta(days=20)
        self.add(CustomerKeywordResearch, status="completed", completed_at=research_done,
                 data={"customer_domain": "klant.nl"}, source_gap_completed_at=research_done - timedelta(days=1))
        self.add_settings(frequency="off", keywords=2)
        finished = self.add_monitor_run("run-1", finished=now - timedelta(days=3))
        self.add(CustomerCompetitorOverview, status="completed", completed_at=scan_done, target="klant.nl",
                 country="nl", data=scan_data("a.nl", "b.nl", "c.nl"))
        # De content gap draait opnieuw (vorig resultaat blijft), de themakaart mislukte, de
        # kansen lopen al een half uur zonder levensteken.
        self.add(CustomerKeywordGap, status="enriching", completed_at=gap_done, updated_at=now - timedelta(minutes=1),
                 data={"customer_domain": "klant.nl"})
        self.add(CustomerKeywordThemeMap, status="failed", error_message="Fout.")
        self.add(CustomerKeywordOpportunities, status="collecting", updated_at=now - timedelta(minutes=30))
        for index, days in enumerate((4, 1)):
            self.add(CustomerKeywordDetail, id=str(uuid.uuid4()), keyword=f"kw {index}", keyword_key=f"kw {index}",
                     status="completed", completed_at=now - timedelta(days=days))
        self.add(CustomerKeywordDetail, id=str(uuid.uuid4()), keyword="bezig", keyword_key="bezig",
                 status="collecting")

        body = self.get()
        found = self.by_key(body)
        self.assertEqual({k: s.state for k, s in found.items()}, {
            "profile": "done", "research": "done", "monitoring": "done", "competitors": "done",
            "content_gap": "running", "theme_map": "failed", "opportunities": "failed", "detail": "done",
        })
        self.assertEqual(found["research"].detail, steps.RESEARCH_STALE_DETAIL)
        self.assertEqual(found["research"].completed_at, research_done)
        self.assertEqual((found["monitoring"].detail, found["monitoring"].count), (steps.FREQUENCY_OFF_DETAIL, 2))
        self.assertEqual(found["monitoring"].completed_at, finished)
        self.assertEqual(found["competitors"].detail, steps.SCAN_AHREFS_DETAIL.format(date=steps.format_date(finished)))
        self.assertIn("Nog niet op basis van Monitoring: vernieuw om de controle van ", found["competitors"].detail)
        self.assertEqual(found["content_gap"].completed_at, gap_done)
        self.assertEqual(found["theme_map"].detail, steps.FAILED_DETAIL)
        self.assertEqual(found["opportunities"].detail, steps.STALE_DETAIL)
        self.assertEqual((found["detail"].count, found["detail"].completed_at), (2, now - timedelta(days=1)))
        # De eerste niet-optionele stap die niet klaar is (ook "bezig" telt).
        self.assertEqual(body.next, "content_gap")

        # Niets weggeschreven: de vastgelopen kansen staan nog op "collecting".
        with self.Session() as db:
            self.assertEqual(db.get(CustomerKeywordOpportunities, self.cid).status, "collecting")

    def test_all_done_has_no_next(self):
        done = _now() - timedelta(days=1)
        self.add(CustomerKeywordResearch, status="completed", completed_at=done, data={"customer_domain": "klant.nl"},
                 source_gap_completed_at=done)
        self.add_settings()
        self.add_monitor_run("run-1")
        self.add(CustomerCompetitorOverview, status="completed", completed_at=done, target="klant.nl", country="nl",
                 data=scan_data("a.nl", "b.nl", basis="monitor", run_id="run-1", run_at=_now() - timedelta(days=2)))
        self.add(CustomerKeywordGap, status="completed", completed_at=done, data={"customer_domain": "klant.nl"})
        self.add(CustomerKeywordOpportunities, status="completed", completed_at=done)
        body = self.get()
        found = self.by_key(body)
        self.assertIsNone(body.next)
        self.assertEqual((found["theme_map"].state, found["detail"].state), ("todo", "todo"))  # optioneel
        self.assertEqual(found["competitors"].detail, steps.SCAN_MONITOR_DETAIL)
        self.assertIsNone(found["monitoring"].detail)
        self.assertIsNone(found["research"].detail)


class MonitoringTest(_Base):
    def test_running_and_interrupted(self):
        self.add_settings()
        self.add_monitor_run("oud")
        self.add_monitor_run("bezig", status="serps", finished=_now(), updated=_now() - timedelta(minutes=5))
        found = self.by_key(self.get())
        self.assertEqual(found["monitoring"].state, "running")
        self.assertIsNotNone(found["monitoring"].completed_at)  # de vorige geslaagde controle

        with self.Session() as db:
            db.get(CompetitorMonitorRun, "bezig").updated_at = _now() - timedelta(hours=1)
            db.commit()
        found = self.by_key(self.get())
        self.assertEqual((found["monitoring"].state, found["monitoring"].detail), ("failed", steps.STALE_DETAIL))
        with self.Session() as db:
            self.assertEqual(db.get(CompetitorMonitorRun, "bezig").status, "serps")  # niets hersteld

    def test_todo_details(self):
        self.add_settings(frequency="off", keywords=0)
        found = self.by_key(self.get())
        self.assertEqual((found["monitoring"].state, found["monitoring"].detail), ("todo", steps.NO_KEYWORDS_DETAIL))
        with self.Session() as db:
            db.get(CompetitorMonitorSettings, self.cid).keywords = [{"keyword": "dak", "source": "manual"}]
            db.commit()
        found = self.by_key(self.get())
        self.assertEqual((found["monitoring"].detail, found["monitoring"].count), (steps.FREQUENCY_OFF_DETAIL, 1))
        with self.Session() as db:
            db.get(CompetitorMonitorSettings, self.cid).frequency = "weekly"
            db.commit()
        self.add_monitor_run("mislukt", status="failed")
        found = self.by_key(self.get())
        self.assertEqual((found["monitoring"].state, found["monitoring"].detail), ("todo", steps.MONITOR_FAILED_DETAIL))


class CompetitorsTest(_Base):
    def add_scan(self, **fields):
        values = dict(status="completed", completed_at=_now() - timedelta(days=1), target="klant.nl", country="nl")
        values.update(fields)
        self.add(CustomerCompetitorOverview, **values)

    def test_newer_monitor_run(self):
        used = _now() - timedelta(days=10)
        self.add_monitor_run("run-1", finished=used)
        newer = _now() - timedelta(days=1)
        self.add_monitor_run("run-2", finished=newer)
        self.add_scan(data=scan_data("a.nl", "b.nl", basis="monitor", run_id="run-1", run_at=used))
        found = self.by_key(self.get())
        self.assertEqual(found["competitors"].detail, steps.SCAN_NEWER_DETAIL.format(date=steps.format_date(newer)))

    def test_old_or_small_run_gives_no_ahrefs_hint(self):
        self.add_monitor_run("oud", finished=_now() - timedelta(days=50))
        self.add_scan(data=scan_data("a.nl", "b.nl"))
        self.assertIsNone(self.by_key(self.get())["competitors"].detail)
        self.add_monitor_run("klein", keywords=monitor_keywords(2))
        self.assertIsNone(self.by_key(self.get())["competitors"].detail)

    def test_content_gap_blocked_without_scan_or_with_too_few(self):
        self.add_scan(status="collecting", completed_at=None, updated_at=_now())
        found = self.by_key(self.get())
        self.assertEqual(found["competitors"].state, "running")
        self.assertEqual((found["content_gap"].state, found["content_gap"].blocked_by, found["content_gap"].detail),
                         ("blocked", "competitors", None))

        with self.Session() as db:
            row = db.get(CustomerCompetitorOverview, self.cid)
            row.status, row.completed_at, row.data = "completed", _now(), scan_data("a.nl")
            db.commit()
        found = self.by_key(self.get())
        self.assertEqual((found["content_gap"].state, found["content_gap"].detail),
                         ("blocked", steps.TOO_FEW_COMPETITORS_DETAIL))
        self.assertEqual(found["theme_map"].state, "blocked")

        with self.Session() as db:
            db.get(CustomerCompetitorOverview, self.cid).data = scan_data("a.nl", "b.nl")
            db.commit()
        found = self.by_key(self.get())
        self.assertEqual((found["content_gap"].state, found["theme_map"].state), ("todo", "todo"))

    def test_get_never_refreshes_or_recovers(self):
        # Verlopen momentopname (de GET van Concurrenten zou een verversing inplannen) en een
        # vastgelopen run bij de themakaart: allebei blijven ze ongewijzigd.
        old = _now() - timedelta(days=90)
        self.add_scan(completed_at=old, updated_at=old, data=scan_data("a.nl", "b.nl"))
        stale = _now() - timedelta(hours=2)
        self.add(CustomerKeywordThemeMap, status="grouping", updated_at=stale)
        found = self.by_key(self.get())
        self.assertEqual(found["competitors"].state, "done")
        self.assertEqual((found["theme_map"].state, found["theme_map"].detail), ("failed", steps.STALE_DETAIL))
        self.apply_async.assert_not_called()
        with self.Session() as db:
            scan = db.get(CustomerCompetitorOverview, self.cid)
            self.assertEqual(scan.status, "completed")
            self.assertEqual(scan.updated_at.replace(tzinfo=timezone.utc), old)
            self.assertEqual(db.get(CustomerKeywordThemeMap, self.cid).status, "grouping")


class PureTest(unittest.TestCase):
    def test_format_date_in_dutch_time(self):
        self.assertEqual(steps.format_date(datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)), "01-01-2027")
        self.assertEqual(steps.format_date(datetime(2026, 7, 1, 12, 0)), "01-07-2026")

    def test_one_service(self):
        found = {s.key: s for s in steps.build_steps(steps.StepInputs(services=1)).steps}
        self.assertEqual(found["profile"].detail, "1 dienst")


if __name__ == "__main__":
    unittest.main()
