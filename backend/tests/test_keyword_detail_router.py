"""Endpoints van Zoekwoorden › Zoekwoorddetail (features/keywords/detail_router.py) en de mapper.

In-memory SQLite; de taak (`run_keyword_detail_task.delay`) en `is_configured` van Ahrefs en
Claude zijn vervangen: geen netwerk en geen Celery.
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
    CompetitorAnalysis,
    CompetitorAnalysisKeyword,
    ContentBrief,
    CustomerKeywordDetail as Row,
    CustomerKeywordOpportunities,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.keywords import detail_mappers, detail_router
from app.features.keywords.detail_router import router
from app.features.keywords.detail_schemas import KeywordDetailData, KeywordDetailOverview, Metrics
from app.features.keywords.opportunity_schemas import OpportunityItem, OpportunitySnapshot, Variant
from app.worker.tasks import run_keyword_detail_task

USER = "user-1"


def _now():
    return datetime.now(timezone.utc)


def data(volume=1200, kd=35):
    return KeywordDetailData(metrics=Metrics(volume=volume, kd=kd, kd_label="gemiddeld")).model_dump(mode="json")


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

        self.ahrefs = self._patch(detail_router.ahrefs, "is_configured", Mock(return_value=True))
        self.claude = self._patch(detail_mappers.claude, "is_configured", Mock(return_value=True))
        self.delay = self._patch(run_keyword_detail_task, "delay", Mock())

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

    def add_row(self, keyword="seo bureau", status="completed", *, updated_at=None, row_data="default", **fields):
        row_id = str(uuid.uuid4())
        now = _now()
        with self.Session() as db:
            db.add(Row(id=row_id, customer_website_id=self.customer_id, keyword=keyword,
                       keyword_key=" ".join(keyword.split()).casefold(), country="nl", status=status,
                       created_by=USER, created_at=now, updated_at=updated_at or now,
                       data=data() if row_data == "default" else row_data, **fields))
            db.commit()
        return row_id

    def rows(self):
        with self.Session() as db:
            return db.query(Row).order_by(Row.created_at).all()

    def url(self, suffix="", customer_id=None):
        return f"/api/keywords/customers/{customer_id or self.customer_id}/keyword-details{suffix}"

    def get(self, keyword="seo bureau"):
        response = self.client.get(self.url(), params={"zoekwoord": keyword})
        self.assertEqual(response.status_code, 200, response.text)
        return KeywordDetailOverview.model_validate(response.json())

    def start(self, keyword="seo bureau"):
        return self.client.post(self.url("/start"), json={"keyword": keyword})


class GetTest(_Base):
    def test_idle_without_row(self):
        body = self.get("  SEO   Bureau ")
        self.assertEqual((body.status, body.keyword, body.keyword_key, body.country),
                         ("idle", "SEO Bureau", "seo bureau", "nl"))
        self.assertEqual((body.customer_name, body.customer_domain, body.data, body.error),
                         ("Klant", "klant.nl", None, None))
        self.assertEqual((body.opportunity_rank, body.brief, body.ahrefs_units), (None, None, None))
        self.assertTrue(body.ai_configured)
        self.assertIsNotNone(body.brief_estimate)

    def test_contract_field_names(self):
        self.add_row()
        body = self.client.get(self.url(), params={"zoekwoord": "seo bureau"}).json()
        self.assertEqual(set(body), {
            "status", "keyword", "keyword_key", "country", "error", "started_at", "completed_at", "ahrefs_units",
            "customer_name", "customer_domain", "opportunity_rank", "brief", "brief_estimate", "ai_configured",
            "data",
        })
        self.assertEqual(set(body["data"]) - {"warnings"}, {
            "metrics", "history", "season", "intent", "serp", "top10", "median", "feasibility", "ai",
        })
        self.assertEqual(body["data"]["metrics"]["volume"], 1200)

    def test_missing_keyword_and_customer(self):
        self.assertEqual(self.client.get(self.url()).status_code, 400)
        self.assertEqual(self.client.get(self.url(customer_id="onbekend"), params={"zoekwoord": "x"}).status_code,
                         404)

    def test_stale_run_becomes_failed_and_keeps_data(self):
        self.add_row(status="collecting", updated_at=_now() - timedelta(minutes=30))
        body = self.get()
        self.assertEqual(body.status, "failed")
        self.assertIn("onderbroken", body.error)
        self.assertEqual(body.data.metrics.volume, 1200)

    def test_opportunity_rank_and_brief(self):
        items = [
            OpportunityItem(key="dakkapel", keyword="dakkapel", type="new_page", volume=4000,
                            traffic_potential=9000, kd=80),
            OpportunityItem(key="seo uitbesteden", keyword="seo uitbesteden", type="quick_win", position=12,
                            volume=500, traffic_potential=600, kd=5, cpc_eur=4.0,
                            variants=[Variant(keyword="SEO bureau")]),
        ]
        snapshot = OpportunitySnapshot(customer_domain="klant.nl", customer_dr=30, opportunities=items)
        analysis_id, keyword_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerKeywordOpportunities(customer_website_id=self.customer_id, status="completed",
                                                data=snapshot.model_dump(mode="json"), created_by=USER,
                                                created_at=_now(), updated_at=_now()))
            db.add(CompetitorAnalysis(id=analysis_id, customer_website_id=self.customer_id, created_by=USER,
                                      status="completed", country="nl", top_n=10, modules=["serp"],
                                      total_keywords=1, created_at=_now(), updated_at=_now()))
            db.add(CompetitorAnalysisKeyword(id=keyword_id, analysis_id=analysis_id, keyword="seo bureau",
                                             keyword_key="seo bureau", status="completed", created_at=_now(),
                                             updated_at=_now()))
            db.add(ContentBrief(id=str(uuid.uuid4()), keyword_id=keyword_id, analysis_id=analysis_id,
                                customer_website_id=self.customer_id, status="completed", created_by=USER,
                                created_at=_now(), updated_at=_now()))
            db.commit()
        body = self.get("seo bureau")
        ranks = {self.get("dakkapel").opportunity_rank, body.opportunity_rank}
        self.assertEqual(ranks, {1, 2})  # beide staan in de lijst (variant telt mee)
        self.assertEqual((body.brief.status, body.brief.analysis_id, body.brief.keyword_id),
                         ("completed", analysis_id, keyword_id))
        self.assertIsNone(self.get("onbekend").opportunity_rank)

    def test_brief_status_analysis_while_auto_brief_analysis_runs(self):
        old_analysis, old_keyword = str(uuid.uuid4()), str(uuid.uuid4())
        analysis_id, keyword_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.Session() as db:
            # Een oudere, afgeronde brief voor hetzelfde zoekwoord.
            db.add(CompetitorAnalysis(id=old_analysis, customer_website_id=self.customer_id, created_by=USER,
                                      status="completed", country="nl", top_n=10, modules=["serp"],
                                      total_keywords=1, created_at=_now() - timedelta(days=3), updated_at=_now()))
            db.add(CompetitorAnalysisKeyword(id=old_keyword, analysis_id=old_analysis, keyword="seo bureau",
                                             keyword_key="seo bureau", status="completed", created_at=_now(),
                                             updated_at=_now()))
            db.add(ContentBrief(id=str(uuid.uuid4()), keyword_id=old_keyword, analysis_id=old_analysis,
                                customer_website_id=self.customer_id, status="completed", created_by=USER,
                                created_at=_now(), updated_at=_now()))
            # De lopende analyse met auto_brief ("Content brief maken").
            db.add(CompetitorAnalysis(id=analysis_id, customer_website_id=self.customer_id, created_by=USER,
                                      status="serp", auto_brief=True, country="nl", top_n=10, modules=["serp"],
                                      total_keywords=1, created_at=_now(), updated_at=_now()))
            db.add(CompetitorAnalysisKeyword(id=keyword_id, analysis_id=analysis_id, keyword="SEO bureau",
                                             keyword_key="seo bureau", status="pending", created_at=_now(),
                                             updated_at=_now()))
            db.commit()
        body = self.get("SEO  Bureau")
        self.assertEqual(body.brief.model_dump(),
                         {"status": "analysis", "analysis_id": analysis_id, "keyword_id": keyword_id})
        self.assertIsNone(self.get("dakkapel").brief)

        with self.Session() as db:  # analyse klaar: weer de bestaande brief
            db.get(CompetitorAnalysis, analysis_id).status = "completed"
            db.commit()
        self.assertEqual(self.get("seo bureau").brief.model_dump(),
                         {"status": "completed", "analysis_id": old_analysis, "keyword_id": old_keyword})


class StartTest(_Base):
    def test_start_creates_pending_row_and_enqueues(self):
        response = self.start("  SEO Bureau ")
        self.assertEqual(response.status_code, 200, response.text)
        body = KeywordDetailOverview.model_validate(response.json())
        self.assertEqual((body.status, body.keyword, body.keyword_key, body.data), ("pending", "SEO Bureau",
                                                                                     "seo bureau", None))
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.delay.assert_called_once_with(rows[0].id)

    def test_refresh_keeps_old_data(self):
        row_id = self.add_row(status="completed", completed_at=_now() - timedelta(days=3), ahrefs_units=700)
        response = self.start("seo bureau")
        self.assertEqual(response.status_code, 200, response.text)
        body = KeywordDetailOverview.model_validate(response.json())
        self.assertEqual(body.status, "pending")
        self.assertEqual(body.data.metrics.volume, 1200)  # oude data blijft staan
        self.assertIsNotNone(body.completed_at)
        self.delay.assert_called_once_with(row_id)
        self.assertEqual(len(self.rows()), 1)

    def test_running_gives_409(self):
        self.add_row(status="crawling")
        response = self.start("SEO bureau")
        self.assertEqual(response.status_code, 409)
        self.delay.assert_not_called()

    def test_stale_run_can_restart(self):
        self.add_row(status="advising", updated_at=_now() - timedelta(minutes=30))
        self.assertEqual(self.start().status_code, 200)
        self.delay.assert_called_once()

    def test_validation(self):
        self.assertEqual(self.start("   ").status_code, 400)
        self.assertEqual(self.start("a, b").status_code, 400)
        self.assertEqual(self.start("x" * 201).status_code, 400)
        self.assertEqual(self.client.post(self.url("/start", customer_id="onbekend"),
                                          json={"keyword": "x"}).status_code, 404)
        self.delay.assert_not_called()

    def test_without_ahrefs_503(self):
        self.ahrefs.return_value = False
        self.assertEqual(self.start().status_code, 503)
        self.assertEqual(self.rows(), [])

    def test_queue_down_503_and_failed(self):
        self.delay.side_effect = RuntimeError("redis weg")
        self.assertEqual(self.start().status_code, 503)
        self.assertEqual(self.rows()[0].status, "failed")


class RecentTest(_Base):
    def test_recent_newest_first_with_numbers(self):
        self.add_row("oud", updated_at=_now() - timedelta(days=2), row_data=data(volume=10, kd=5))
        self.add_row("nieuw", status="failed", row_data=None)
        self.add_row("midden", updated_at=_now() - timedelta(days=1), completed_at=_now())
        response = self.client.get(self.url("/recent"))
        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()["items"]
        self.assertEqual([i["keyword"] for i in items], ["nieuw", "midden", "oud"])
        self.assertEqual(set(items[0]), {"keyword", "keyword_key", "status", "completed_at", "volume", "kd"})
        self.assertEqual((items[0]["status"], items[0]["volume"]), ("failed", None))
        self.assertEqual((items[2]["volume"], items[2]["kd"]), (10, 5))

    def test_recent_max_20(self):
        for i in range(25):
            self.add_row(f"zoekwoord {i}", updated_at=_now() - timedelta(minutes=i))
        items = self.client.get(self.url("/recent")).json()["items"]
        self.assertEqual(len(items), 20)
        self.assertEqual(items[0]["keyword"], "zoekwoord 0")


if __name__ == "__main__":
    unittest.main()
