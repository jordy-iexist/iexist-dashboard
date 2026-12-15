"""Het register van Automatische scans met de echte startfuncties van de features
(features/scan_schedules/services/registry.py) op in-memory SQLite.

Het inplannen van de Celery-taken en de koppelingen zijn nep; er gaat niets naar buiten.
"""
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.features.launch_checklist.services import issues  # noqa: F401 - vóór rules_* (kringverwijzing)
from app.core.start_blocked import StartBlocked
from app.db.models import (
    Base,
    CompetitorAnalysis,
    CompetitorAnalysisKeyword,
    CustomerCompetitorOverview,
    CustomerWebsite,
    LaunchScan,
    MonthlyReport,
)
from app.features.competitor_analysis.services import proposal
from app.features.launch_checklist.services import scan_start
from app.features.monthly_report import router as monthly_router
from app.features.scan_schedules.services.registry import REGISTRY
from app.services import ahrefs as ahrefs_package
from app.services.ahrefs import client as ahrefs
from app.services.anthropic import client as anthropic_client
from app.worker.tasks import (
    refresh_keyword_competitors_task,
    run_competitor_analysis_task,
    run_geo_scan_task,
    run_launch_scan_task,
    run_monthly_report_task,
)

USER = "user-1"
EDITOR = "user-2"
CID = "klant-1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.db = self.Session()
        self.addCleanup(self.db.close)
        self.db.add(CustomerWebsite(id=CID, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                                    created_by=USER, created_at=_now(), updated_at=_now()))
        self.db.commit()
        self.customer = self.db.get(CustomerWebsite, CID)
        self.delays = {}
        for task in (run_launch_scan_task, run_geo_scan_task, refresh_keyword_competitors_task,
                     run_competitor_analysis_task, run_monthly_report_task):
            mock = Mock()
            self.delays[task.name] = mock
            self._patch(task, "delay", mock)
        self._patch(scan_start, "validate_external_url", Mock())
        self._patch(ahrefs, "is_configured", Mock(return_value=True))
        self._patch(ahrefs_package, "is_configured", Mock(return_value=True))
        self._patch(anthropic_client, "is_configured", Mock(return_value=True))
        self._patch(proposal, "organic_rows", Mock(return_value=("ok", [], None)))
        self._patch(proposal.ahrefs, "limits_and_usage", Mock(return_value={}))

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def start(self, scan_type):
        return REGISTRY[scan_type].start(self.db, self.customer, EDITOR)

    def add_scan(self, scan_id, phase, status="completed", **fields):
        now = _now()
        self.db.add(LaunchScan(id=scan_id, customer_website_id=CID, phase=phase, status=status,
                               base_url="https://www.klant.nl/", created_by=USER, created_at=now, updated_at=now,
                               **fields))
        self.db.commit()


class LaunchPhaseTests(_Base):
    def test_nulmeting_uses_settings_of_previous_nulmeting(self):
        self.add_scan("oud", 1, max_pages=200, vitals_max_pages=30)
        ref = self.start("seo_phase1")
        scan = self.db.get(LaunchScan, ref)
        self.assertEqual((scan.phase, scan.status, scan.max_pages, scan.vitals_max_pages, scan.created_by),
                         (1, "pending", 200, 30, EDITOR))
        self.delays[run_launch_scan_task.name].assert_called_once_with(ref)
        self.assertEqual(REGISTRY["seo_phase1"].status_of(self.db, ref), ("running", None))

    def test_nulmeting_defaults_without_previous(self):
        scan = self.db.get(LaunchScan, self.start("seo_phase1"))
        self.assertEqual((scan.max_pages, scan.vitals_max_pages), (500, 100))

    def test_busy_while_a_scan_runs(self):
        self.add_scan("loopt", 2, status="inventory")
        with self.assertRaises(StartBlocked) as ctx:
            self.start("seo_phase1")
        self.assertTrue(ctx.exception.busy)
        self.assertEqual((ctx.exception.status_code, ctx.exception.message),
                         (409, "Er loopt al een scan voor deze klant."))

    def test_geo_without_nulmeting_is_blocked(self):
        with self.assertRaises(StartBlocked) as ctx:
            self.start("seo_phase2")
        self.assertFalse(ctx.exception.busy)
        self.assertEqual(ctx.exception.message, "Voer eerst een voltooide fase-1 scan (nulmeting) uit.")

    def test_geo_starts_from_nulmeting(self):
        self.add_scan("nul", 1, max_pages=300)
        scan = self.db.get(LaunchScan, self.start("seo_phase2"))
        self.assertEqual((scan.phase, scan.source_scan_id, scan.max_pages), (2, "nul", 300))

    def test_status_and_link(self):
        self.add_scan("klaar", 1)
        self.add_scan("kapot", 1, status="failed", error_message="Site onbereikbaar.")
        self.add_scan("weg", 1, status="canceled")
        spec = REGISTRY["seo_phase1"]
        self.assertEqual(spec.status_of(self.db, "klaar"), ("completed", None))
        self.assertEqual(spec.status_of(self.db, "kapot"), ("failed", "Site onbereikbaar."))
        self.assertEqual(spec.status_of(self.db, "weg")[0], "failed")
        self.assertEqual(spec.status_of(self.db, "bestaat-niet")[0], "failed")
        self.assertEqual(spec.link(self.db, CID, "klaar"), f"/dashboard/livegang/seo-geo/{CID}/nulmeting")
        self.assertEqual(REGISTRY["seo_phase4"].link(self.db, CID, None), f"/dashboard/livegang/seo-geo/{CID}/kwartaal")


class KeywordTests(_Base):
    def test_keyword_competitors_full_refresh(self):
        ref = self.start("keyword_competitors")
        self.assertEqual(ref, CID)
        self.delays[refresh_keyword_competitors_task.name].assert_called_once_with(CID, "full")
        row = self.db.get(CustomerCompetitorOverview, CID)
        self.assertEqual((row.status, row.created_by), ("pending", EDITOR))
        spec = REGISTRY["keyword_competitors"]
        self.assertEqual(spec.status_of(self.db, ref), ("running", None))
        with self.assertRaises(StartBlocked) as ctx:
            self.start("keyword_competitors")
        self.assertTrue(ctx.exception.busy)
        row.status = "completed"
        self.db.commit()
        self.assertEqual(spec.status_of(self.db, ref), ("completed", None))
        self.assertEqual(spec.link(self.db, CID, ref), f"/dashboard/klanten/{CID}/zoekwoorden/concurrenten")

    def test_content_gap_blocked_without_scan(self):
        with self.assertRaises(StartBlocked) as ctx:
            self.start("content_gap")
        self.assertFalse(ctx.exception.busy)
        self.assertIn("concurrentenscan", ctx.exception.message)


class CompetitorAnalysisTests(_Base):
    def add_analysis(self, status="completed", created_at=None, keywords=(("seo bureau", None),)):
        analysis = CompetitorAnalysis(
            id=f"an-{status}-{len(keywords)}", customer_website_id=CID, created_by=USER, status=status,
            country="be", top_n=5, exclude_aggregators=False, modules=["serp", "onpage"], auto_brief=True,
            created_at=created_at or _now(), updated_at=_now())
        self.db.add(analysis)
        for index, (keyword, target) in enumerate(keywords):
            self.db.add(CompetitorAnalysisKeyword(
                id=f"{analysis.id}-kw{index}", analysis_id=analysis.id, sort_order=index, keyword=keyword,
                keyword_key=keyword, target_url=target, status="completed", created_at=_now(), updated_at=_now()))
        self.db.commit()
        return analysis.id

    def test_repeat_takes_over_settings_of_last_completed(self):
        self.add_analysis(keywords=(("seo bureau", "https://www.klant.nl/seo/"), ("sea bureau", None)),
                          created_at=_now() - timedelta(days=1))
        self.add_analysis(status="failed", keywords=(("anders", None),))
        ref = self.start("competitor_analysis")
        new = self.db.get(CompetitorAnalysis, ref)
        self.assertEqual((new.status, new.country, new.top_n, new.exclude_aggregators, new.modules, new.auto_brief,
                          new.created_by), ("pending", "be", 5, False, ["serp", "onpage"], True, EDITOR))
        keywords = (self.db.query(CompetitorAnalysisKeyword)
                    .filter(CompetitorAnalysisKeyword.analysis_id == ref)
                    .order_by(CompetitorAnalysisKeyword.sort_order).all())
        self.assertEqual([(k.keyword, k.target_url) for k in keywords],
                         [("seo bureau", "https://www.klant.nl/seo/"), ("sea bureau", None)])
        self.delays[run_competitor_analysis_task.name].assert_called_once_with(ref)
        spec = REGISTRY["competitor_analysis"]
        self.assertEqual(spec.link(self.db, CID, ref), f"/dashboard/klanten/{CID}/analyses/{ref}")

    def test_without_previous_analysis(self):
        with self.assertRaises(StartBlocked) as ctx:
            self.start("competitor_analysis")
        self.assertIn("Nog geen concurrentieanalyse", ctx.exception.message)
        self.assertFalse(ctx.exception.busy)

    def test_busy_while_analysis_runs(self):
        self.add_analysis()
        self.add_analysis(status="serp")
        with self.assertRaises(StartBlocked) as ctx:
            self.start("competitor_analysis")
        self.assertTrue(ctx.exception.busy)


class MonthlyReportTests(_Base):
    def setUp(self):
        super().setUp()
        self._patch(monthly_router, "today_local", Mock(return_value=date(2026, 12, 2)))

    def add_report(self, status):
        self.db.add(MonthlyReport(id=f"r-{status}", customer_website_id=CID, month="2026-11", status=status,
                                  created_by=USER, created_at=_now(), updated_at=_now()))
        self.db.commit()

    def test_starts_previous_month(self):
        ref = self.start("monthly_report")
        row = self.db.get(MonthlyReport, ref)
        self.assertEqual((row.month, row.status, row.created_by), ("2026-11", "pending", EDITOR))
        self.delays[run_monthly_report_task.name].assert_called_once_with(ref)
        self.assertEqual(REGISTRY["monthly_report"].link(self.db, CID, ref),
                         f"/dashboard/klanten/{CID}/maandrapport?maand=2026-11")

    def test_existing_report_is_skipped(self):
        self.add_report("completed")
        with self.assertRaises(StartBlocked) as ctx:
            self.start("monthly_report")
        self.assertFalse(ctx.exception.busy)
        self.assertEqual(ctx.exception.message, "Rapport van november 2026 bestaat al")

    def test_draft_report_may_start(self):
        self.add_report("draft")
        self.assertEqual(self.start("monthly_report"), "r-draft")
        self.assertEqual(self.db.get(MonthlyReport, "r-draft").status, "pending")

    def test_running_report_is_busy(self):
        self.add_report("writing")
        with self.assertRaises(StartBlocked) as ctx:
            self.start("monthly_report")
        self.assertTrue(ctx.exception.busy)

    def test_without_claude(self):
        anthropic_client.is_configured.return_value = False
        with self.assertRaises(StartBlocked) as ctx:
            self.start("monthly_report")
        self.assertEqual(ctx.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
