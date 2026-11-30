"""Endpoints van Zoekwoorden › Zoekwoordonderzoek (features/keywords/research_router.py) en de mapper.

In-memory SQLite; de taak (`run_keyword_research_task.delay`), `is_configured` van Ahrefs en
Search Console en de lijst Search Console-properties zijn vervangen: geen netwerk en geen Celery.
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
    CustomerKeywordGap as Gap,
    CustomerKeywordOpportunities as Opportunities,
    CustomerKeywordResearch as Row,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.keywords import research_mappers
from app.features.keywords.gap_schemas import GapKeyword, GapSnapshot
from app.features.keywords.opportunity_schemas import OpportunityItem, OpportunitySnapshot
from app.features.keywords.research_router import router
from app.features.keywords.research_schemas import (
    KeywordResearchOverview,
    ResearchGroup,
    ResearchKeyword,
    ResearchSnapshot,
)
from app.worker.tasks import run_keyword_research_task

USER = "user-1"
DONE = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)


def _now():
    return datetime.now(timezone.utc)


def snapshot(**fields):
    data = dict(
        customer_domain="klant.nl", customer_dr=25, competitors=["a.nl", "b.nl"],
        groups=[ResearchGroup(id="g1", name="Dakkapel", intent="commercieel", service="Dakkapellen"),
                ResearchGroup(id="g2", name="Dakkennis", intent="informatief"),
                ResearchGroup(id="merk", name="Merk Klant", intent="merk")],
        keywords=[ResearchKeyword(key="dakkapel", keyword="dakkapel", volume=2000, kd=20, position=6,
                                  url="https://klant.nl/dakkapel", sources=["gap", "seed"], group_id="g1"),
                  ResearchKeyword(key="dakkapel kosten", keyword="dakkapel kosten", volume=500, kd=20,
                                  sources=["seed"], group_id="g1"),
                  ResearchKeyword(key="wat is een dakkapel", keyword="wat is een dakkapel", volume=300,
                                  sources=["gsc"], group_id="g2"),
                  ResearchKeyword(key="klant", keyword="klant", position=1, sources=["gsc"], group_id="merk")],
        warnings=["Let op."], sources_used=["gap", "gsc", "seed"], gsc_available=True, has_profile_services=True,
    )
    data.update(fields)
    return ResearchSnapshot(**data).model_dump(mode="json")


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://www.klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=_now(), updated_at=_now(),
                                   profile={"services": [{"name": "Dakkapellen"}]}))
            db.commit()

        self.ahrefs = self._patch(research_mappers.ahrefs, "is_configured", Mock(return_value=True))
        self.gsc = self._patch(research_mappers.gsc, "is_configured", Mock(return_value=False))
        self.sites = self._patch(research_mappers.gsc_sites, "cached_sites", Mock(return_value=[]))
        self.delay = self._patch(run_keyword_research_task, "delay", Mock())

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

    def set_customer(self, **fields):
        with self.Session() as db:
            customer = db.get(CustomerWebsite, self.customer_id)
            for name, value in fields.items():
                setattr(customer, name, value)
            db.commit()

    def add_row(self, status="completed", *, updated_at=None, data="default", **fields):
        now = _now()
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=updated_at or now, data=snapshot() if data == "default" else data, **fields))
            db.commit()

    def add_gap(self, completed_at=DONE):
        with self.Session() as db:
            db.add(Gap(customer_website_id=self.customer_id, status="completed", created_by=USER, created_at=_now(),
                       updated_at=_now(), completed_at=completed_at,
                       data=GapSnapshot(customer_domain="klant.nl", competitors=["a.nl", "b.nl"],
                                        keywords=[GapKeyword(keyword="dakkapel")]).model_dump(mode="json")))
            db.commit()

    def add_opportunities(self, completed_at=DONE):
        with self.Session() as db:
            db.add(Opportunities(
                customer_website_id=self.customer_id, status="completed", created_by=USER, created_at=_now(),
                updated_at=_now(), completed_at=completed_at,
                data=OpportunitySnapshot(customer_domain="klant.nl", opportunities=[
                    OpportunityItem(key="dak", keyword="dak", type="quick_win", position=12)]).model_dump(mode="json")))
            db.commit()

    def row(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def url(self, suffix="", customer_id=None):
        return f"/api/keywords/customers/{customer_id or self.customer_id}/research{suffix}"

    def get(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200, response.text)
        return KeywordResearchOverview.model_validate(response.json())

    def start(self):
        return self.client.post(self.url("/start"))

    def patch_edits(self, body):
        return self.client.patch(self.url("/edits"), json=body)

    def assert_error(self, response, status, detail):
        self.assertEqual((response.status_code, response.json()["detail"]), (status, detail))


class GetTest(_Base):
    def test_idle_without_row(self):
        body = self.get()
        self.assertEqual((body.status, body.blocked, body.has_result, body.customer_domain),
                         ("idle", None, False, "klant.nl"))
        self.assertEqual((body.groups, body.units, body.max_units, body.stale), ([], 0, 6000, False))
        self.assertEqual((body.has_profile_services, body.gsc_available, body.sources_used), (True, False, []))
        self.assertEqual(body.kpis.model_dump(), {"keywords": 0, "groups": 0, "volume": 0, "top10": 0,
                                                  "top10_pct": 0, "included_groups": 0, "included_keywords": 0})

    def test_unknown_customer(self):
        self.assertEqual(self.client.get(self.url(customer_id="nope")).status_code, 404)

    def test_contract_field_names(self):
        self.add_row()
        data = self.client.get(self.url()).json()
        self.assertEqual(set(data), {
            "status", "error", "blocked", "has_result", "customer_domain", "customer_dr", "competitors",
            "sources_used", "gsc_available", "has_profile_services", "stale", "kpis", "groups", "warnings", "units",
            "max_units", "started_at", "completed_at",
        })
        self.assertEqual(set(data["kpis"]), {"keywords", "groups", "volume", "top10", "top10_pct", "included_groups",
                                             "included_keywords"})
        group = data["groups"][0]
        self.assertEqual(set(group), {"id", "name", "intent", "relevant", "service", "included", "priority",
                                      "priority_auto", "priority_overridden", "count", "volume", "top10", "landing",
                                      "keywords"})
        self.assertEqual(set(group["landing"]), {"kind", "url", "label", "count"})
        self.assertEqual(set(group["keywords"][0]), {"key", "keyword", "volume", "kd", "intents", "position", "url",
                                                     "best_competitor", "sources", "moved"})

    def test_with_result(self):
        self.add_row(ahrefs_units=1234, started_at=_now(), completed_at=_now())
        body = self.get()
        self.assertEqual((body.status, body.has_result, body.units, body.customer_dr, body.competitors),
                         ("completed", True, 1234, 25, ["a.nl", "b.nl"]))
        self.assertEqual((body.sources_used, body.gsc_available, body.warnings), (["gap", "gsc", "seed"], True,
                                                                                  ["Let op."]))
        self.assertEqual([g.id for g in body.groups], ["g1", "g2", "merk"])
        self.assertEqual((body.groups[0].included, body.groups[0].landing.label), (True, "/dakkapel verbeteren"))
        self.assertEqual((body.groups[2].included, body.groups[2].priority), (False, None))
        self.assertEqual(body.kpis.model_dump(), {"keywords": 4, "groups": 3, "volume": 2800, "top10": 2,
                                                  "top10_pct": 50, "included_groups": 2, "included_keywords": 3})

    def test_invalid_data_counts_as_no_result(self):
        self.add_row(data={"onzin": True})
        body = self.get()
        self.assertEqual((body.status, body.has_result, body.groups), ("completed", False, []))


class BlockedTest(_Base):
    def test_ahrefs_not_configured(self):
        self.ahrefs.return_value = False
        self.assertEqual(self.get().blocked, "ahrefs_not_configured")
        self.assert_error(self.start(), 400, research_mappers.BLOCKED_MESSAGES["ahrefs_not_configured"])

    def test_no_sources(self):
        self.set_customer(profile={})
        self.assertEqual(self.get().blocked, "no_sources")
        self.assert_error(self.start(), 400, research_mappers.BLOCKED_MESSAGES["no_sources"])
        self.delay.assert_not_called()

    def test_each_source_unblocks(self):
        self.set_customer(profile={})
        self.add_gap()
        self.assertIsNone(self.get().blocked)
        with self.Session() as db:
            db.query(Gap).delete()
            db.commit()
        self.add_opportunities()
        self.assertIsNone(self.get().blocked)
        with self.Session() as db:
            db.query(Opportunities).delete()
            db.commit()
        self.set_customer(gsc_property="sc-domain:klant.nl")
        body = self.get()
        self.assertEqual((body.blocked, body.gsc_available), (None, True))

    def test_gsc_auto_property_and_doubt(self):
        self.set_customer(profile={})
        self.gsc.return_value = True
        self.sites.return_value = [{"site_url": "sc-domain:klant.nl", "permission": "siteOwner"}]
        self.assertIsNone(self.get().blocked)
        self.sites.side_effect = RuntimeError("Google plat")  # bij twijfel niet blokkeren
        self.assertIsNone(self.get().blocked)

    def test_gap_for_other_domain_does_not_count(self):
        self.set_customer(profile={})
        self.add_gap()
        self.set_customer(base_url="https://ander.nl/")
        self.assertEqual(self.get().blocked, "no_sources")


class StaleTest(_Base):
    def test_gap_or_opportunities_completed_after_run(self):
        self.add_row(source_gap_completed_at=DONE, source_opportunities_completed_at=DONE)
        self.add_gap(DONE)
        self.add_opportunities(DONE)
        self.assertFalse(self.get().stale)
        with self.Session() as db:
            db.get(Opportunities, self.customer_id).completed_at = DONE + timedelta(hours=1)
            db.commit()
        self.assertTrue(self.get().stale)

    def test_new_gap_after_run_without_gap(self):
        self.add_row()
        self.add_gap(DONE)
        self.assertTrue(self.get().stale)

    def test_other_domain(self):
        self.add_row()
        self.set_customer(base_url="https://ander.nl/")
        self.assertTrue(self.get().stale)


class StartTest(_Base):
    def test_creates_pending_and_enqueues(self):
        response = self.start()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "pending")
        self.delay.assert_called_once_with(self.customer_id)
        self.assertEqual((self.row().status, self.row().created_by), ("pending", USER))

    def test_restart_clears_edits_keeps_result(self):
        self.add_row(edits={"groups": {"g1": {"included": False}}, "moves": {"dakkapel": "g2"}})
        response = self.start()
        self.assertEqual(response.status_code, 200, response.text)
        row = self.row()
        self.assertEqual((row.status, row.edits), ("pending", None))
        self.assertTrue(response.json()["has_result"])

    def test_running_gives_409(self):
        self.add_row(status="enriching")
        self.assert_error(self.start(), 409, "Het zoekwoordonderzoek loopt al. Wacht tot dat klaar is.")
        self.delay.assert_not_called()

    def test_stale_run_is_recovered_then_started(self):
        self.add_row(status="collecting", updated_at=_now() - timedelta(minutes=30))
        self.assertEqual(self.start().status_code, 200)
        self.delay.assert_called_once()

    def test_get_recovers_stale_run(self):
        self.add_row(status="grouping", updated_at=_now() - timedelta(minutes=30))
        body = self.get()
        self.assertEqual(body.status, "failed")
        self.assertIn("onderbroken", body.error)

    def test_queue_down_gives_503(self):
        self.delay.side_effect = RuntimeError("redis weg")
        response = self.start()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.row().status, "failed")

    def test_without_website(self):
        self.set_customer(base_url="")
        self.assertEqual(self.start().status_code, 400)


class EditsTest(_Base):
    def test_409_without_result(self):
        self.assert_error(self.patch_edits({"groups": {"g1": {"included": False}}}), 409,
                          "Er is nog geen resultaat van het zoekwoordonderzoek om aan te passen.")
        self.add_row(data=None)
        self.assertEqual(self.patch_edits({}).status_code, 409)

    def test_included_and_priority_only_given_fields(self):
        self.add_row(status="completed", updated_at=DONE)
        response = self.patch_edits({"groups": {"g1": {"priority": "laag"}, "merk": {"included": True}}})
        self.assertEqual(response.status_code, 200, response.text)
        groups = {g["id"]: g for g in response.json()["groups"]}
        self.assertEqual((groups["g1"]["priority"], groups["g1"]["priority_overridden"], groups["g1"]["included"]),
                         ("laag", True, True))
        self.assertTrue(groups["merk"]["included"])
        # Alleen `included` wijzigen laat de prioriteit staan; null zet terug naar automatisch.
        self.patch_edits({"groups": {"g1": {"included": False}}})
        self.assertEqual(self.row().edits["groups"]["g1"], {"included": False, "priority": "laag"})
        response = self.patch_edits({"groups": {"g1": {"priority": None, "included": None}}})
        groups = {g["id"]: g for g in response.json()["groups"]}
        self.assertEqual((groups["g1"]["priority_overridden"], groups["g1"]["included"]), (False, True))
        self.assertNotIn("g1", self.row().edits["groups"])
        self.assertEqual(self.row().updated_at.replace(tzinfo=timezone.utc), DONE)  # levensteken ongemoeid

    def test_moves(self):
        self.add_row()
        response = self.patch_edits({"moves": {"dakkapel kosten": "g2"}})
        groups = {g["id"]: g for g in response.json()["groups"]}
        self.assertEqual((groups["g1"]["count"], groups["g2"]["count"]), (1, 2))
        moved = {k["key"]: k["moved"] for k in groups["g2"]["keywords"]}
        self.assertEqual(moved, {"dakkapel kosten": True, "wat is een dakkapel": False})
        # Terug naar de eigen groep (of null) haalt de verplaatsing weg.
        self.patch_edits({"moves": {"dakkapel kosten": "g1"}})
        self.assertEqual(self.row().edits["moves"], {})
        self.patch_edits({"moves": {"dakkapel kosten": "g2"}})
        self.patch_edits({"moves": {"dakkapel kosten": None}})
        self.assertEqual(self.row().edits["moves"], {})

    def test_unknown_group_or_keyword_gives_422(self):
        self.add_row()
        self.assert_error(self.patch_edits({"groups": {"g9": {"included": True}}}), 422, "Onbekende groep: g9.")
        self.assert_error(self.patch_edits({"moves": {"bestaat niet": "g1"}}), 422,
                          "Onbekend zoekwoord: bestaat niet.")
        self.assert_error(self.patch_edits({"moves": {"dakkapel": "g9"}}), 422, "Onbekende groep: g9.")
        self.assertEqual(self.patch_edits({"groups": {"g1": {"priority": "superhoog"}}}).status_code, 422)
        self.assertIsNone(self.row().edits)


if __name__ == "__main__":
    unittest.main()
