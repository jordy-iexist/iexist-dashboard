"""Endpoints van Zoekwoorden › Zoekwoordkansen (features/keywords/opportunity_router.py) en de mapper.

In-memory SQLite; de taak (`run_keyword_opportunities_task.delay`) en `is_configured` van
Ahrefs en Claude zijn vervangen: geen netwerk en geen Celery.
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
    CustomerKeywordGap as Gap,
    CustomerKeywordOpportunities as Row,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.keywords import opportunity_mappers
from app.features.keywords import opportunity_router as router_module
from app.features.keywords.gap_schemas import GapKeyword, GapSnapshot
from app.features.keywords.opportunity_router import router
from app.features.keywords.opportunity_schemas import (
    KeywordOpportunitiesOverview,
    OpportunityItem,
    OpportunitySnapshot,
    Variant,
)
from app.worker.tasks import run_keyword_opportunities_task

USER = "user-1"


def _now():
    return datetime.now(timezone.utc)


def snapshot(**fields):
    items = [
        # Veel verkeer, maar moeilijk en zonder waarde.
        OpportunityItem(key="dakkapel", keyword="dakkapel", type="new_page", volume=4000, traffic_potential=9000,
                        kd=80, sources=["gap"]),
        # Weinig verkeer, makkelijk, met pagina en dienst.
        OpportunityItem(key="dak lekt", keyword="dak lekt", type="quick_win", position=12, volume=500,
                        traffic_potential=600, kd=5, cpc_eur=4.0, url="https://klant.nl/a", service="Daklekkage",
                        sources=["ahrefs", "prt"], merged_by="parent_topic",
                        variants=[Variant(keyword="daklekkage", volume=300), Variant(keyword="lekkend dak")]),
        OpportunityItem(key="dakgoot", keyword="dakgoot", type="lost", position=19, previous_position=8,
                        volume=300, traffic_potential=350, kd=20, url="https://klant.nl/g", merged_by="ai",
                        variants=[Variant(keyword="dakgoten")], sources=["prt"]),
        OpportunityItem(key="zinkwerk", keyword="zinkwerk", type="improve", position=33, volume=50, kd=30,
                        url="https://klant.nl/z", sources=["ahrefs"]),
    ]
    data = dict(customer_domain="klant.nl", customer_dr=30, found=9, opportunities=items,
                has_profile_services=True, gap_available=True, warnings=["Let op."])
    data.update(fields)
    return OpportunitySnapshot(**data).model_dump(mode="json")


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

        self.ahrefs = self._patch(opportunity_mappers.ahrefs, "is_configured", Mock(return_value=True))
        self.claude = self._patch(opportunity_mappers.claude, "is_configured", Mock(return_value=True))
        self.delay = self._patch(run_keyword_opportunities_task, "delay", Mock())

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

    def add_row(self, status="completed", *, updated_at=None, data="default", **fields):
        now = _now()
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=updated_at or now, data=snapshot() if data == "default" else data, **fields))
            db.commit()

    def add_gap(self, completed_at):
        now = _now()
        with self.Session() as db:
            db.add(Gap(customer_website_id=self.customer_id, status="completed", created_by=USER, created_at=now,
                       updated_at=now, completed_at=completed_at,
                       data=GapSnapshot(customer_domain="klant.nl", competitors=["a.nl", "b.nl"],
                                        keywords=[GapKeyword(keyword="dakkapel")]).model_dump(mode="json")))
            db.commit()

    def add_brief(self, keyword_key, *, status="completed", updated_at=None):
        analysis_id, keyword_id = str(uuid.uuid4()), str(uuid.uuid4())
        with self.Session() as db:
            db.add(CompetitorAnalysis(id=analysis_id, customer_website_id=self.customer_id, created_by=USER,
                                      status="completed", country="nl", top_n=10, modules=["serp"], total_keywords=1,
                                      created_at=_now(), updated_at=_now()))
            db.add(CompetitorAnalysisKeyword(id=keyword_id, analysis_id=analysis_id, keyword=keyword_key,
                                             keyword_key=keyword_key, status="completed", created_at=_now(),
                                             updated_at=_now()))
            db.add(ContentBrief(id=str(uuid.uuid4()), keyword_id=keyword_id, analysis_id=analysis_id,
                                customer_website_id=self.customer_id, status=status, created_by=USER,
                                created_at=_now(), updated_at=updated_at or _now()))
            db.commit()
        return analysis_id, keyword_id

    def add_running_analysis(self, *keyword_keys, status="serp", auto_brief=True, customer_id=None,
                             created_at=None, updated_at=None):
        """Een analyse (standaard lopend, met `auto_brief`) zonder brief-rijen; geeft de id's terug."""
        analysis_id = str(uuid.uuid4())
        keyword_ids = [str(uuid.uuid4()) for _ in keyword_keys]
        with self.Session() as db:
            db.add(CompetitorAnalysis(id=analysis_id, customer_website_id=customer_id or self.customer_id,
                                      created_by=USER, status=status, auto_brief=auto_brief, country="nl",
                                      top_n=10, modules=["serp"], total_keywords=len(keyword_keys),
                                      created_at=created_at or _now(), updated_at=updated_at or _now()))
            for order, (key, keyword_id) in enumerate(zip(keyword_keys, keyword_ids)):
                db.add(CompetitorAnalysisKeyword(id=keyword_id, analysis_id=analysis_id, sort_order=order,
                                                 keyword=key, keyword_key=key, status="pending",
                                                 created_at=_now(), updated_at=_now()))
            db.commit()
        return analysis_id, keyword_ids

    def add_customer(self):
        customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=customer_id, name="Ander", base_url="https://ander.nl/", domain="ander.nl",
                                   created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()
        return customer_id

    def row(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def url(self, suffix="", customer_id=None):
        return f"/api/keywords/customers/{customer_id or self.customer_id}/opportunities{suffix}"

    def get(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200, response.text)
        return KeywordOpportunitiesOverview.model_validate(response.json())

    def start(self):
        return self.client.post(self.url("/start"))

    def patch_weights(self, **weights):
        return self.client.patch(self.url("/weights"), json=weights)

    def assert_error(self, response, status, detail):
        self.assertEqual((response.status_code, response.json()["detail"]), (status, detail))


class GetTest(_Base):
    def test_idle_without_row(self):
        body = self.get()
        self.assertEqual((body.status, body.blocked, body.has_result, body.customer_domain),
                         ("idle", None, False, "klant.nl"))
        self.assertEqual(body.weights.model_dump(), {"traffic": 40, "feasibility": 35, "value": 25})
        self.assertEqual((body.opportunities, body.merged_example, body.units, body.max_units),
                         ([], None, 0, 5000))
        self.assertEqual(body.counts.model_dump(), {"all": 0, "quick_win": 0, "new_page": 0, "improve": 0, "lost": 0})
        self.assertEqual((body.gap_available, body.has_profile_services, body.stale), (False, False, False))
        self.assertIsNotNone(body.brief_estimate)
        self.assertGreater(body.brief_estimate.ahrefs_units_per_keyword, 0)
        self.assertGreater(body.brief_estimate.claude_usd_per_keyword, 0)
        self.assertEqual(body.max_brief_keywords, 10)

    def test_contract_field_names(self):
        self.add_row()
        data = self.client.get(self.url()).json()
        self.assertEqual(set(data), {
            "status", "error", "blocked", "has_result", "customer_domain", "customer_dr", "weights", "kpis",
            "counts", "opportunities", "merged_example", "has_profile_services", "gap_available", "stale",
            "gap_selection_changed", "brief_estimate", "max_brief_keywords", "warnings", "units", "max_units", "started_at", "completed_at",
        })
        self.assertEqual(set(data["opportunities"][0]), {
            "key", "keyword", "type", "position", "previous_position", "url", "volume", "traffic_potential", "kd",
            "cpc_eur", "parent_topic", "service", "variants", "merged_by", "components", "score", "action", "brief",
            "sources",
        })
        self.assertEqual(set(data["kpis"]), {"opportunities", "quick_wins", "extra_traffic", "estimated_value_eur"})
        self.assertEqual(set(data["brief_estimate"]), {"ahrefs_units_per_keyword", "claude_usd_per_keyword"})

    def test_blocked_without_ahrefs(self):
        self.ahrefs.return_value = False
        body = self.get()
        self.assertEqual((body.blocked, body.brief_estimate), ("ahrefs_not_configured", None))

    def test_with_result_scores_and_tiles(self):
        self.add_row(ahrefs_units=1234, completed_at=_now(), started_at=_now())
        body = self.get()
        self.assertEqual((body.status, body.has_result, body.units, body.customer_dr), ("completed", True, 1234, 30))
        self.assertEqual(body.counts.model_dump(), {"all": 4, "quick_win": 1, "new_page": 1, "improve": 1, "lost": 1})
        scores = [o.score for o in body.opportunities]
        self.assertEqual(scores, sorted(scores, reverse=True))
        first = body.opportunities[0]
        self.assertEqual((first.key, first.action), ("dak lekt", "optimize"))
        self.assertEqual(body.kpis.opportunities, 4)
        self.assertEqual(body.kpis.quick_wins, 1)
        # Extra verkeer: dak lekt (500 × (0,072 − 0,013)) + dakgoot (300 × (0,072 − 0,005)).
        self.assertEqual(body.kpis.extra_traffic, round(500 * 0.059 + 300 * 0.067))
        self.assertEqual(body.kpis.estimated_value_eur, round(500 * 0.059 * 4.0))
        self.assertEqual(body.merged_example.model_dump(),
                         {"method": "parent_topic", "keyword": "dak lekt", "variants": ["daklekkage", "lekkend dak"]})
        self.assertEqual((body.has_profile_services, body.gap_available, body.warnings), (True, True, ["Let op."]))
        later = [o for o in body.opportunities if o.score < 50]
        self.assertTrue(all(o.action == "later" for o in later))

    def test_brief_of_keyword_newest_wins(self):
        self.add_row()
        self.add_brief("dak lekt", status="failed", updated_at=_now() - timedelta(days=1))
        analysis_id, keyword_id = self.add_brief("dak lekt", status="brief")
        body = self.get()
        by_key = {o.key: o for o in body.opportunities}
        self.assertEqual(by_key["dak lekt"].brief.model_dump(),
                         {"status": "brief", "analysis_id": analysis_id, "keyword_id": keyword_id})
        self.assertIsNone(by_key["dakgoot"].brief)

    def test_stale_when_gap_is_newer(self):
        self.add_gap(completed_at=_now())
        self.add_row(source_gap_completed_at=_now() - timedelta(days=2))
        self.assertTrue(self.get().stale)

    def test_not_stale_when_gap_unchanged(self):
        done = _now() - timedelta(days=1)
        self.add_gap(completed_at=done)
        self.add_row(source_gap_completed_at=done)
        self.assertFalse(self.get().stale)

    def test_gap_available_without_result(self):
        self.add_gap(completed_at=_now())
        self.assertTrue(self.get().gap_available)

    def test_stuck_run_becomes_failed_and_keeps_result(self):
        self.add_row(status="grouping", updated_at=_now() - timedelta(minutes=16))
        body = self.get()
        self.assertEqual((body.status, body.error, body.has_result),
                         ("failed", router_module.MESSAGES["stale"], True))

    def test_running_recently_stays(self):
        self.add_row(status="enriching", updated_at=_now() - timedelta(minutes=5), data=None)
        body = self.get()
        self.assertEqual((body.status, body.has_result), ("enriching", False))

    def test_unknown_customer(self):
        self.assert_error(self.client.get(self.url(customer_id="bestaat-niet")), 404,
                          router_module.MESSAGES["customer"])


class BriefFromRunningAnalysisTest(_Base):
    """`brief.status == "analysis"`: er loopt een analyse met `auto_brief` voor het zoekwoord."""

    def briefs(self):
        return {o.key: o.brief for o in self.get().opportunities}

    def test_running_auto_brief_analysis_gives_status_analysis(self):
        self.add_row()
        analysis_id, (lekt_id, goot_id) = self.add_running_analysis("dak lekt", "dakgoot", status="fetching")
        briefs = self.briefs()
        self.assertEqual(briefs["dak lekt"].model_dump(),
                         {"status": "analysis", "analysis_id": analysis_id, "keyword_id": lekt_id})
        self.assertEqual(briefs["dakgoot"].model_dump(),
                         {"status": "analysis", "analysis_id": analysis_id, "keyword_id": goot_id})
        self.assertIsNone(briefs["zinkwerk"])

    def test_every_active_status_counts(self):
        self.add_row()
        for status in ("pending", "serp", "fetching", "analyzing"):
            with self.subTest(status=status):
                self.add_running_analysis("dak lekt", status=status)
                self.assertEqual(self.briefs()["dak lekt"].status, "analysis")
                with self.Session() as db:
                    db.query(CompetitorAnalysisKeyword).delete()
                    db.query(CompetitorAnalysis).delete()
                    db.commit()

    def test_running_analysis_without_auto_brief_does_not_count(self):
        self.add_row()
        self.add_running_analysis("dak lekt", auto_brief=False)
        self.assertIsNone(self.briefs()["dak lekt"])

    def test_finished_analysis_does_not_count(self):
        self.add_row()
        for status in ("completed", "failed", "canceled"):
            self.add_running_analysis("dak lekt", status=status)
        self.assertIsNone(self.briefs()["dak lekt"])

    def test_running_analysis_goes_before_older_brief(self):
        self.add_row()
        self.add_brief("dak lekt", status="completed")
        analysis_id, (keyword_id,) = self.add_running_analysis("dak lekt")
        self.assertEqual(self.briefs()["dak lekt"].model_dump(),
                         {"status": "analysis", "analysis_id": analysis_id, "keyword_id": keyword_id})

    def test_newest_running_analysis_wins(self):
        self.add_row()
        self.add_running_analysis("dak lekt", created_at=_now() - timedelta(minutes=5))
        newest, (keyword_id,) = self.add_running_analysis("dak lekt")
        self.assertEqual((self.briefs()["dak lekt"].analysis_id, self.briefs()["dak lekt"].keyword_id),
                         (newest, keyword_id))

    def test_other_customer_does_not_count(self):
        self.add_row()
        self.add_running_analysis("dak lekt", customer_id=self.add_customer())
        self.assertIsNone(self.briefs()["dak lekt"])

    def test_stuck_analysis_becomes_failed_and_does_not_count(self):
        self.add_row()
        stuck, _ = self.add_running_analysis("dak lekt", status="analyzing",
                                             created_at=_now() - timedelta(hours=2),
                                             updated_at=_now() - timedelta(minutes=31))
        self.assertIsNone(self.briefs()["dak lekt"])
        with self.Session() as db:
            self.assertEqual(db.get(CompetitorAnalysis, stuck).status, "failed")


class StartTest(_Base):
    def test_start_creates_pending_row(self):
        response = self.start()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "pending")
        self.delay.assert_called_once_with(self.customer_id)
        row = self.row()
        self.assertEqual((row.status, row.created_by), ("pending", USER))

    def test_restart_after_failed_keeps_result_and_weights(self):
        self.add_row(status="failed", error_message="Kapot.", weights={"traffic": 20, "feasibility": 40, "value": 40})
        body = KeywordOpportunitiesOverview.model_validate(self.start().json())
        self.assertEqual((body.status, body.error, body.has_result), ("pending", None, True))
        self.assertEqual(body.weights.traffic, 20)
        self.delay.assert_called_once()

    def test_start_from_idle_row_with_weights(self):
        self.assertEqual(self.patch_weights(traffic=50, feasibility=25, value=25).status_code, 200)
        self.assertEqual(self.start().status_code, 200)
        self.assertEqual(self.row().status, "pending")

    def test_400_when_blocked(self):
        self.ahrefs.return_value = False
        self.assert_error(self.start(), 400, opportunity_mappers.BLOCKED_MESSAGES["ahrefs_not_configured"])
        self.delay.assert_not_called()
        self.assertIsNone(self.row())

    def test_400_without_website(self):
        with self.Session() as db:
            db.get(CustomerWebsite, self.customer_id).base_url = ""
            db.commit()
        self.assert_error(self.start(), 400, opportunity_mappers.NO_WEBSITE_MESSAGE)

    def test_409_while_running(self):
        self.add_row(status="collecting")
        self.assert_error(self.start(), 409, router_module.MESSAGES["running"])
        self.delay.assert_not_called()
        self.assertEqual(self.row().status, "collecting")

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


class WeightsTest(_Base):
    def test_patch_without_row_creates_idle_row(self):
        response = self.patch_weights(traffic=50, feasibility=30, value=20)
        self.assertEqual(response.status_code, 200, response.text)
        body = KeywordOpportunitiesOverview.model_validate(response.json())
        self.assertEqual((body.status, body.has_result), ("idle", False))
        self.assertEqual(body.weights.model_dump(), {"traffic": 50, "feasibility": 30, "value": 20})
        row = self.row()
        self.assertEqual((row.status, row.weights, row.created_by),
                         ("idle", {"traffic": 50, "feasibility": 30, "value": 20}, USER))
        self.delay.assert_not_called()

    def test_patch_changes_order_immediately(self):
        self.add_row()
        default = [o.key for o in self.get().opportunities]
        self.assertEqual(default[0], "dak lekt")
        body = KeywordOpportunitiesOverview.model_validate(
            self.patch_weights(traffic=100, feasibility=0, value=0).json())
        self.assertEqual(body.opportunities[0].key, "dakkapel")  # meeste traffic potential
        self.assertEqual(body.opportunities[0].score, 100)
        self.assertEqual([o.key for o in self.get().opportunities][0], "dakkapel")

    def test_patch_during_run_keeps_status_and_heartbeat(self):
        beat = _now() - timedelta(minutes=3)
        self.add_row(status="enriching", updated_at=beat)
        response = self.patch_weights(traffic=34, feasibility=33, value=33)
        self.assertEqual(response.status_code, 200)
        row = self.row()
        self.assertEqual(row.status, "enriching")
        self.assertEqual(row.updated_at.replace(tzinfo=timezone.utc), beat)

    def test_422_when_sum_is_not_100(self):
        for weights in ({"traffic": 50, "feasibility": 35, "value": 25},
                        {"traffic": 101, "feasibility": 0, "value": -1},
                        {"traffic": 40.5, "feasibility": 35, "value": 24.5}):
            with self.subTest(weights=weights):
                self.assertEqual(self.client.patch(self.url("/weights"), json=weights).status_code, 422)
        self.assertIsNone(self.row())

    def test_unknown_customer(self):
        response = self.client.patch(self.url("/weights", customer_id="bestaat-niet"),
                                     json={"traffic": 40, "feasibility": 35, "value": 25})
        self.assert_error(response, 404, router_module.MESSAGES["customer"])


if __name__ == "__main__":
    unittest.main()
