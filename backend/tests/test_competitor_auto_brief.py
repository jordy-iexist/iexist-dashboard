"""Briefs automatisch na de concurrentieanalyse (`auto_brief`, worker/analysis.py `_complete`).

SQLite in een tijdelijke map; `SessionLocal` is vervangen, de brieftaak (`delay`) en
`is_configured` van Claude zijn nep. Geen netwerk.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import (
    Base,
    CompetitorAnalysis,
    CompetitorAnalysisKeyword,
    ContentBrief,
    CustomerWebsite,
)
from app.features.competitor_analysis.schemas import Sources
from app.features.competitor_analysis.services import brief_start
from app.features.competitor_analysis.worker import analysis
from app.worker.tasks import run_content_brief_task

USER = "user-1"
CREATOR = "user-maker"


def _now():
    return datetime.now(timezone.utc)


class AutoBriefTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(analysis, "SessionLocal", self.Session)
        self.configured = self._patch(analysis.claude, "is_configured", Mock(return_value=True))
        self.delay = self._patch(run_content_brief_task, "delay", Mock())
        self._patch(analysis, "_finish_vitals", Mock())

        self.customer_id, self.analysis_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://klant.nl/", domain="klant.nl",
                                   created_by=USER, created_at=_now(), updated_at=_now()))
            db.add(CompetitorAnalysis(id=self.analysis_id, customer_website_id=self.customer_id, created_by=CREATOR,
                                      status="analyzing", country="nl", top_n=10, modules=["serp"], total_keywords=3,
                                      auto_brief=True, created_at=_now(), updated_at=_now()))
            for index, (keyword, status) in enumerate([("dak lekt", "completed"), ("dakgoot", "completed"),
                                                       ("dakkapel", "failed")]):
                db.add(CompetitorAnalysisKeyword(id=f"k{index}", analysis_id=self.analysis_id, sort_order=index,
                                                 keyword=keyword, keyword_key=keyword, status=status,
                                                 created_at=_now(), updated_at=_now()))
            db.commit()

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def run_(self, auto_brief=True):
        run = analysis._Run(
            analysis_id=self.analysis_id, country="nl", top_n=10, exclude_aggregators=True, modules=["serp"],
            customer_root="klant.nl", customer_domain="klant.nl", keywords=[], sources=Sources(), warnings=[],
            auto_brief=auto_brief, created_by=CREATOR,
        )
        analysis._complete(run, lambda: None)
        with self.Session() as db:
            row = db.get(CompetitorAnalysis, self.analysis_id)
            briefs = db.query(ContentBrief).order_by(ContentBrief.keyword_id).all()
            return row, briefs

    def test_briefs_start_for_completed_keywords(self):
        row, briefs = self.run_()
        self.assertEqual(row.status, "completed")
        self.assertEqual([(b.keyword_id, b.status, b.created_by, b.customer_website_id) for b in briefs],
                         [("k0", "pending", CREATOR, self.customer_id), ("k1", "pending", CREATOR, self.customer_id)])
        self.assertEqual(self.delay.call_count, 2)
        self.assertEqual(row.warnings, [])

    def test_load_reads_auto_brief_and_creator(self):
        with self.Session() as db:
            db.query(CompetitorAnalysis).update({"status": "pending"})
            db.commit()
        run = analysis._load(self.analysis_id)
        self.assertEqual((run.auto_brief, run.created_by), (True, CREATOR))

    def test_existing_brief_is_skipped(self):
        with self.Session() as db:
            db.add(ContentBrief(id="b0", keyword_id="k0", analysis_id=self.analysis_id,
                                customer_website_id=self.customer_id, status="completed", created_by=USER,
                                created_at=_now(), updated_at=_now()))
            db.commit()
        row, briefs = self.run_()
        self.assertEqual([(b.keyword_id, b.status) for b in briefs], [("k0", "completed"), ("k1", "pending")])
        self.assertEqual(self.delay.call_count, 1)
        self.assertEqual(row.warnings, [])

    def test_without_auto_brief_nothing_happens(self):
        row, briefs = self.run_(auto_brief=False)
        self.assertEqual((row.status, briefs), ("completed", []))
        self.delay.assert_not_called()

    def test_without_claude_gives_warning(self):
        self.configured.return_value = False
        row, briefs = self.run_()
        self.assertEqual((row.status, briefs), ("completed", []))
        self.assertEqual(row.warnings, [analysis.AUTO_BRIEF_NOT_CONFIGURED_WARNING])

    def test_queue_error_becomes_warning_and_analysis_stays_completed(self):
        self.delay.side_effect = ConnectionError("redis weg")
        row, briefs = self.run_()
        self.assertEqual(row.status, "completed")
        self.assertEqual([b.status for b in briefs], ["failed", "failed"])
        detail = brief_start.MESSAGES["not_queued"]
        self.assertEqual(row.warnings, [
            analysis.AUTO_BRIEF_FAILED_WARNING.format(keyword="dak lekt", detail=detail),
            analysis.AUTO_BRIEF_FAILED_WARNING.format(keyword="dakgoot", detail=detail),
        ])


if __name__ == "__main__":
    unittest.main()
