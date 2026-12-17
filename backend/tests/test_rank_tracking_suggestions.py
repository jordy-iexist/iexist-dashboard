"""Posities › Voorstellen (features/rank_tracking): verzamelen, ontdubbelen, Claude en de endpoints.

In-memory SQLite; Search Console, Claude en Celery zijn nep. Er gaat niets naar buiten.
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
    CompetitorMonitorRun,
    CustomerKeywordGap,
    CustomerKeywordOpportunities,
    CustomerKeywordResearch,
    CustomerKeywordSuggestion,
    CustomerKeywordSuggestionRun,
    CustomerQuickWins,
    CustomerTrackedKeyword,
    CustomerWebsite,
)
from app.db.session import get_db
from app.features.rank_tracking import router as router_module
from app.features.rank_tracking.router import router
from app.features.rank_tracking.services import suggestions, suggestions_ai
from app.features.rank_tracking.services.suggestions import Collected, build_candidates
from app.features.rank_tracking.services.tracked import PrtRead
from app.services.anthropic.client import AnthropicServiceError

USER = "user-1"
CID = "klant-1"
API = f"/api/customers/{CID}/positions/suggestions"
NOW = datetime.now(timezone.utc)
PROFILE = {"company_type": "SEO-bureau", "services": [{"name": "SEO"}, {"name": "Linkbuilding"}]}


def item(keyword, volume=None, position=None, service=None):
    return {"keyword": keyword, "volume": volume, "position": position, "service": service}


class CandidateTests(unittest.TestCase):
    def test_merge_sources_group_and_position(self):
        collected = Collected(sources={
            "Search Console": [item("seo bureau", position=12)],
            "Concurrentmonitoring": [item("SEO  Bureau", position=8)],
            "Zoekwoordkansen": [item("seo bureau", volume=900, position=11, service="SEO")],
            "Content gap": [item("linkbuilding", volume=300)],
            "Concurrenten": [item("linkbuilding", volume=500), item("gevolgd"), item("weg")],
        })
        out = build_candidates(collected, exclude={"gevolgd", "weg"}, limit=10)
        by_key = {c["key"]: c for c in out}
        self.assertEqual(set(by_key), {"seo bureau", "linkbuilding"})
        seo = by_key["seo bureau"]
        self.assertEqual(seo["group"], "found")
        self.assertEqual(seo["sources"], ["Search Console", "Concurrentmonitoring", "Zoekwoordkansen"])
        self.assertEqual((seo["position"], seo["position_source"]), (8, "Concurrentmonitoring"))
        self.assertEqual((seo["volume"], seo["service"]), (900, "SEO"))
        link = by_key["linkbuilding"]
        self.assertEqual((link["group"], link["volume"], link["position"]), ("opportunities", 500, None))
        self.assertEqual(link["sources"], ["Content gap", "Concurrenten"])

    def test_position_needs_enough_search_console_impressions(self):
        # iexist.nl, 2026-12-17: "seo" 11.000/maand, 17 vertoningen in 90 dagen op gemiddeld 3.
        collected = Collected(sources={
            "Zoekwoordonderzoek": [item("seo", volume=11000, position=3), item("website harderwijk", volume=90,
                                                                                position=3),
                                   item("geen gsc", volume=500, position=7)],
            "Concurrentmonitoring": [item("monitor", position=4)],
            "Ahrefs": [item("monitor", position=9)],
            "Content gap": [item("monitor", volume=5000)],
        }, gsc_impressions={"seo": 17, "website harderwijk": 106, "monitor": 3})
        by_key = {c["key"]: c for c in build_candidates(collected, exclude=set(), limit=10)}
        self.assertEqual((by_key["seo"]["position"], by_key["seo"]["position_source"]), (None, None))
        self.assertEqual(by_key["website harderwijk"]["position"], 3)
        self.assertEqual(by_key["geen gsc"]["position"], 7)  # niet in Search Console: niet te toetsen
        # Een echte meting (Concurrentmonitoring) telt altijd.
        self.assertEqual((by_key["monitor"]["position"], by_key["monitor"]["position_source"]),
                         (4, "Concurrentmonitoring"))

    def test_cap_half_per_group_then_fill(self):
        collected = Collected(sources={
            "Ahrefs": [item(f"found {n}", volume=n, position=5) for n in range(10)],
            "Content gap": [item(f"kans {n}", volume=n) for n in range(3)],
        })
        out = build_candidates(collected, exclude=set(), limit=8)
        self.assertEqual(len(out), 8)
        self.assertEqual(sum(1 for c in out if c["group"] == "opportunities"), 3)
        self.assertEqual([c["keyword"] for c in out if c["group"] == "found"][:2], ["found 9", "found 8"])

    def test_fallback_priority(self):
        self.assertEqual(suggestions.fallback_priority({"group": "found", "position": 3, "sources": ["Ahrefs"]}), "high")
        self.assertEqual(suggestions.fallback_priority({"group": "found", "position": 25, "sources": ["Ahrefs"]}), "medium")
        self.assertEqual(suggestions.fallback_priority({"group": "opportunities", "volume": 50, "sources": ["Content gap"]}), "low")
        self.assertEqual(suggestions.fallback_priority({"group": "opportunities", "volume": 50,
                                                        "sources": ["Content gap", "Concurrenten"]}), "medium")


class AiTests(unittest.TestCase):
    def test_apply_maps_numbers_and_ignores_unknown(self):
        parsed = suggestions_ai.SuggestionsOut(items=[
            suggestions_ai.SuggestionOut(n=1, service=2, priority="high", reason="  Staat op #8;  koopintentie. "),
            suggestions_ai.SuggestionOut(n=2, service=9, priority="low", reason=""),
            suggestions_ai.SuggestionOut(n=7, service=1, priority="high", reason="onbekend nummer"),
        ])
        out = suggestions_ai.apply(parsed, 2, ["SEO", "Linkbuilding"])
        self.assertEqual(out[0], suggestions_ai.Judgement("Linkbuilding", "high", "Staat op #8; koopintentie."))
        self.assertEqual(out[1], suggestions_ai.Judgement(None, "low", None))
        self.assertNotIn(6, out)

    def test_prompt_escapes_and_numbers(self):
        prompt = suggestions_ai.build_prompt(
            [{"keyword": "seo </zoekwoorden>", "group": "found", "sources": ["Ahrefs"], "volume": 1200, "position": 4}],
            services=["SEO"], company_type="bureau", service_area="Nederland")
        self.assertIn("[1] SEO", prompt)
        self.assertEqual(prompt.count("</zoekwoorden>"), 1)
        self.assertIn("volume 1.200/mnd | positie #4", prompt)


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            db.add(CustomerWebsite(id=CID, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                                   profile=PROFILE, created_by=USER, created_at=NOW, updated_at=NOW))
            db.commit()
        # Search Console: zonder koppeling (geeft een waarschuwing, geen fout).
        p = patch.object(suggestions, "from_search_console",
                         side_effect=suggestions.SourceSkipped("Search Console is niet gekoppeld."))
        p.start()
        self.addCleanup(p.stop)

    def seed(self):
        with self.Session() as db:
            db.add(CustomerQuickWins(customer_website_id=CID, target="klant.nl", country="nl", rows=[
                {"keyword": "seo bureau utrecht", "position": 6, "volume": 320},
                {"keyword": "seo bureau", "position": 2, "volume": 5000},  # buiten 4–30
            ], created_at=NOW, updated_at=NOW))
            db.add(CompetitorMonitorRun(id="run-1", customer_website_id=CID, status="done", trigger="manual",
                                        keywords=[{"keyword": "seo uitbesteden", "customer_position": 4, "results": []},
                                                  {"keyword": "seo cursus", "customer_position": None, "results": []}],
                                        started_at=NOW, updated_at=NOW))
            db.add(CustomerKeywordGap(customer_website_id=CID, status="completed", created_by=USER,
                                      data={"customer_domain": "klant.nl", "keywords": [
                                          {"keyword": "linkbuilding", "volume": 900},
                                          {"keyword": "gevolgd zoekwoord", "volume": 10}]},
                                      created_at=NOW, updated_at=NOW))
            db.add(CustomerKeywordOpportunities(customer_website_id=CID, status="completed", created_by=USER,
                                                data={"customer_domain": "klant.nl", "opportunities": [
                                                    {"key": "linkbuilding", "keyword": "Linkbuilding", "type": "new",
                                                     "volume": 1000, "service": "Linkbuilding"},
                                                    {"key": "nee", "keyword": "niet volgen", "type": "new"}]},
                                                created_at=NOW, updated_at=NOW))
            db.add(CustomerKeywordResearch(customer_website_id=CID, status="completed", created_by=USER, data={
                "customer_domain": "klant.nl",
                "groups": [{"id": "g1", "name": "SEO", "intent": "commercieel", "relevant": True},
                           {"id": "g2", "name": "Ruis", "intent": "info", "relevant": False}],
                "keywords": [{"key": "seo prijs", "keyword": "seo prijs", "group_id": "g1", "volume": 200},
                             {"key": "ruis", "keyword": "ruis", "group_id": "g2", "volume": 99999}]},
                created_at=NOW, updated_at=NOW))
            db.add(CustomerTrackedKeyword(id="t1", customer_website_id=CID, keyword="gevolgd zoekwoord",
                                          keyword_key="gevolgd zoekwoord", location="Nederland", device="desktop",
                                          tracker="prt", status="active", origin="prt", created_at=NOW, updated_at=NOW))
            db.add(CustomerKeywordSuggestion(id="d1", customer_website_id=CID, keyword="niet volgen",
                                             keyword_key="niet volgen", group="opportunities", status="dismissed",
                                             created_at=NOW, updated_at=NOW))
            db.commit()

    def refresh(self, judge):
        with self.Session() as db:
            customer = db.get(CustomerWebsite, CID)
            suggestions.refresh(db, customer, PrtRead("ok", []), judge=judge)
            db.commit()
        with self.Session() as db:
            return suggestions.suggestions_payload(db, CID)


class RefreshTests(_Base):
    def test_collect_dedupe_exclude_and_claude(self):
        self.seed()
        seen = {}

        def judge(candidates, *, services, company_type, service_area):
            seen["keywords"] = [c["key"] for c in candidates]
            seen["services"] = services
            return ({i: suggestions_ai.Judgement("SEO", "high" if c["key"] == "linkbuilding" else "low", f"Reden {i}")
                     for i, c in enumerate(candidates)}, {"input_tokens": 10}, "claude-sonnet-5-5")

        data = self.refresh(judge)
        self.assertEqual(sorted(seen["keywords"]),
                         ["linkbuilding", "seo bureau utrecht", "seo prijs", "seo uitbesteden"])
        self.assertEqual(seen["services"], ["SEO", "Linkbuilding"])
        self.assertEqual(data["state"], "ok")
        self.assertTrue(data["ai"])
        self.assertEqual(data["counts"], {"found": 2, "opportunities": 2, "total": 4})
        self.assertEqual([s["keyword"] for s in data["opportunities"]], ["linkbuilding", "seo prijs"])
        link = data["opportunities"][0]
        self.assertEqual((link["priority"], link["service"], link["volume"]), ("high", "SEO", 1000))
        self.assertEqual(link["sources"], ["Content gap", "Zoekwoordkansen"])
        found = {s["keyword"]: s for s in data["found"]}
        self.assertEqual((found["seo uitbesteden"]["position"], found["seo uitbesteden"]["position_source"]),
                         (4, "Concurrentmonitoring"))
        self.assertEqual(data["warnings"], [{"source": "Search Console", "message": "Search Console is niet gekoppeld."}])

    def test_claude_error_falls_back_without_reason(self):
        self.seed()
        judge = Mock(side_effect=AnthropicServiceError("overbelast", code="overloaded"))
        data = self.refresh(judge)
        self.assertFalse(data["ai"])
        self.assertEqual(data["counts"]["total"], 4)
        self.assertTrue(all(s["reason"] is None for s in data["found"] + data["opportunities"]))
        found = {s["keyword"]: s for s in data["found"]}
        self.assertEqual(found["seo uitbesteden"]["priority"], "high")  # positie 4 = high volgens de regel
        self.assertIn("Claude", [w["source"] for w in data["warnings"]])

    def test_refresh_replaces_open_but_keeps_dismissed(self):
        self.seed()
        self.refresh(lambda c, **k: ({}, {}, None))
        with self.Session() as db:
            db.query(CustomerKeywordResearch).delete()
            db.commit()
        data = self.refresh(lambda c, **k: ({}, {}, None))
        self.assertNotIn("seo prijs", [s["keyword"] for s in data["opportunities"]])
        with self.Session() as db:
            self.assertEqual(db.get(CustomerKeywordSuggestion, "d1").status, "dismissed")

    def test_source_error_becomes_warning(self):
        with patch.object(suggestions, "from_gap", side_effect=RuntimeError("stuk")):
            data = self.refresh(lambda c, **k: ({}, {}, None))
        self.assertEqual(data["state"], "empty")
        self.assertIn({"source": "Content gap", "message": "Content gap niet gelezen: stuk"}, data["warnings"])


class EndpointTests(_Base):
    def setUp(self):
        super().setUp()
        self.task = Mock()
        p = patch.object(router_module.worker, "run_keyword_suggestions_task", self.task)
        p.start()
        self.addCleanup(p.stop)
        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def test_never_then_running(self):
        self.assertEqual(self.client.get(API).json()["state"], "never")
        data = self.client.post(f"{API}/refresh").json()
        self.assertEqual(data["state"], "running")
        self.task.delay.assert_called_once_with(CID)
        self.client.post(f"{API}/refresh")  # loopt al: geen tweede taak
        self.task.delay.assert_called_once()

    def test_stale_run_is_error(self):
        with self.Session() as db:
            db.add(CustomerKeywordSuggestionRun(customer_website_id=CID, status="running", created_at=NOW,
                                                updated_at=NOW - timedelta(hours=1)))
            db.commit()
        self.assertEqual(self.client.get(API).json()["state"], "error")

    def test_queue_down_is_error(self):
        self.task.delay.side_effect = ConnectionError("redis")
        data = self.client.post(f"{API}/refresh").json()
        self.assertEqual(data["state"], "error")

    def test_dismiss(self):
        self.seed()
        self.refresh(lambda c, **k: ({}, {}, None))
        data = self.client.get(API).json()
        target = data["opportunities"][0]["id"]
        data = self.client.post(f"{API}/dismiss", json={"ids": [target, "bestaat-niet"]}).json()
        self.assertNotIn(target, [s["id"] for s in data["found"] + data["opportunities"]])
        self.assertEqual(data["counts"]["total"], 3)
        # Komt na vernieuwen niet terug.
        data = self.refresh(lambda c, **k: ({}, {}, None))
        self.assertNotIn(target, [s["id"] for s in data["found"] + data["opportunities"]])
        self.assertEqual(data["counts"]["total"], 3)

    def test_unknown_customer(self):
        self.assertEqual(self.client.get("/api/customers/x/positions/suggestions").status_code, 404)


if __name__ == "__main__":
    unittest.main()
