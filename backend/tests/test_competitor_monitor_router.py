"""Endpoints van Monitoring (features/competitor_monitor/router.py) op in-memory SQLite.

DataForSEO-configuratie en het inplannen van de Celery-taak zijn nep; er gaat niets naar buiten.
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
    CompetitorMonitorChange,
    CompetitorMonitorRun,
    CompetitorMonitorSettings,
    CustomerCompetitorOverview,
    CustomerKeywordResearch,
    CustomerWebsite,
    WorkItem,
)
from app.db.session import get_db
from app.features.competitor_monitor import router as router_module
from app.features.competitor_monitor.router import router
from app.services import dataforseo

USER = "user-1"
CID = "klant-1"
OTHER = "klant-2"
API = "/api/competitor-monitor/customers"
NOW = datetime.now(timezone.utc)


def _research_data():
    groups = [{"id": "g1", "name": "SEO", "intent": "commercieel", "relevant": True},
              {"id": "g2", "name": "Merk", "intent": "merk", "relevant": True}]
    keywords = [{"key": f"seo {i}", "keyword": f"seo {i}", "volume": 1000 - i, "group_id": "g1"} for i in range(25)]
    keywords.append({"key": "klant", "keyword": "klant", "volume": 99999, "group_id": "g2"})
    return {"customer_domain": "klant.nl", "groups": groups, "keywords": keywords}


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            for cid, domain in ((CID, "klant.nl"), (OTHER, "ander.nl")):
                db.add(CustomerWebsite(id=cid, name=cid, base_url=f"https://www.{domain}/", domain=domain,
                                       created_by=USER, created_at=NOW, updated_at=NOW))
            db.commit()

        self.task = Mock()
        self.configured = Mock(return_value=True)
        for p in (patch.object(router_module, "run_competitor_monitor_task", self.task),
                  patch.object(dataforseo, "is_configured", self.configured)):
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

    def add(self, *rows):
        with self.Session() as db:
            for row in rows:
                db.add(row)
            db.commit()

    def add_research(self):
        self.add(CustomerKeywordResearch(customer_website_id=CID, status="completed", data=_research_data(),
                                         edits={"groups": {"g1": {"priority": "hoog"}}}, created_by=USER,
                                         created_at=NOW, updated_at=NOW))

    def set_settings(self, frequency="weekly", keywords=("seo bureau",)):
        self.add(CompetitorMonitorSettings(customer_website_id=CID, frequency=frequency,
                                           keywords=[{"keyword": k, "source": "manual"} for k in keywords],
                                           created_at=NOW, updated_at=NOW))

    def add_run(self, run_id="run-1", status="done", started=NOW, customer=CID, keywords=None):
        self.add(CompetitorMonitorRun(id=run_id, customer_website_id=customer, status=status, trigger="manual",
                                      keywords=keywords or [], stats={}, started_at=started,
                                      finished_at=started if status == "done" else None, updated_at=started))

    def add_change(self, change_id, *, kind="content", impact="middel", days_ago=1, status="open", customer=CID,
                   run_id="run-1", url="https://bureau-a.nl/seo/", domain="bureau-a.nl"):
        self.add(CompetitorMonitorChange(
            id=change_id, customer_website_id=customer, run_id=run_id, kind=kind, impact=impact,
            domain=domain, url=url,
            keywords=[{"keyword": "seo bureau", "position": 1, "customer_position": 3}],
            summary="Pagina flink aangepast: +640 woorden. Staat op #1 voor “seo bureau”.",
            detail={"change_pct": 30.0}, advice="Voeg prijzen toe.", status=status,
            detected_at=NOW - timedelta(days=days_ago), updated_at=NOW,
        ))


class OverviewTests(_Base):
    def test_unknown_customer(self):
        for method, path in (("get", f"{API}/x"), ("get", f"{API}/x/keywords"), ("post", f"{API}/x/run")):
            self.assertEqual(getattr(self.client, method)(path).status_code, 404)
        self.assertEqual(self.client.put(f"{API}/x/settings", json={}).status_code, 404)

    def test_empty_overview(self):
        body = self.client.get(f"{API}/{CID}").json()
        self.assertEqual(body["frequency"], "off")
        self.assertEqual(body["customer_domain"], "klant.nl")
        self.assertTrue(body["configured"])
        self.assertEqual((body["keyword_count"], body["max_keywords"], body["completed_runs"]), (0, 50, 0))
        self.assertIsNone(body["last_run"])
        self.assertFalse(body["running"])
        self.assertEqual(body["period_days"], 7)
        self.assertEqual(body["changes"], [])

    def test_changes_of_the_period_sorted_and_counted(self):
        self.set_settings("weekly")
        self.add_run()
        self.add_change("c-laag", impact="laag", days_ago=1)
        self.add_change("c-hoog-oud", impact="hoog", days_ago=3, kind="title_meta")
        self.add_change("c-hoog-nieuw", impact="hoog", days_ago=2, kind="new_competitor")
        self.add_change("c-ignored", impact="hoog", days_ago=1, status="ignored")
        self.add_change("c-10-dagen", impact="middel", days_ago=10)
        body = self.client.get(f"{API}/{CID}").json()
        self.assertEqual([c["id"] for c in body["changes"]], ["c-hoog-nieuw", "c-hoog-oud", "c-laag"])
        self.assertEqual(body["counts"], {"all": 3, "content": 1, "title_meta": 1, "new_competitor": 1})
        self.assertEqual(body["completed_runs"], 1)
        self.assertEqual(body["keyword_count"], 1)
        self.assertEqual(body["changes"][0]["keywords"][0]["position"], 1)

        with self.Session() as db:
            db.get(CompetitorMonitorSettings, CID).frequency = "monthly"
            db.commit()
        body = self.client.get(f"{API}/{CID}").json()
        self.assertEqual(body["period_days"], 31)
        self.assertIn("c-10-dagen", [c["id"] for c in body["changes"]])


class SettingsTests(_Base):
    def test_three_frequencies(self):
        for frequency in ("weekly", "monthly", "off"):
            body = self.client.put(f"{API}/{CID}/settings", json={"frequency": frequency}).json()
            self.assertEqual(body["frequency"], frequency)

    def test_off_to_frequency_with_empty_list_fills_suggestion(self):
        self.add_research()
        before = self.client.get(f"{API}/{CID}/keywords").json()
        self.assertTrue(before["has_research"])
        self.assertEqual(len(before["research"]), 25)  # zonder merkgroep
        self.assertEqual(sum(o["suggested"] for o in before["research"]), 20)

        body = self.client.put(f"{API}/{CID}/settings", json={"frequency": "weekly"}).json()
        self.assertEqual(len(body["selected"]), 20)
        self.assertEqual(body["selected"][0], {"keyword": "seo 0", "source": "research", "volume": 1000,
                                               "priority": "hoog"})
        self.assertTrue(body["research"][0]["selected"])
        self.assertFalse(body["research"][24]["selected"])

        # Uit en weer aan: de (bewaarde) lijst blijft zoals hij is.
        self.client.put(f"{API}/{CID}/settings", json={"keywords": [{"keyword": "eigen", "source": "manual"}]})
        self.client.put(f"{API}/{CID}/settings", json={"frequency": "off"})
        body = self.client.put(f"{API}/{CID}/settings", json={"frequency": "monthly"}).json()
        self.assertEqual([k["keyword"] for k in body["selected"]], ["eigen"])

    def test_set_frequency_service_suggests_and_keeps_list(self):
        """`set_frequency` (ook gebruikt door Automatische scans) doet hetzelfde als de PUT."""
        from app.features.competitor_monitor.services.monitor_settings import set_frequency

        self.add_research()
        with self.Session() as db:
            row = set_frequency(db, db.get(CustomerWebsite, CID), "monthly", USER)
            self.assertEqual((row.frequency, row.updated_by, len(row.keywords)), ("monthly", USER, 20))
            self.assertEqual(row.keywords[0], {"keyword": "seo 0", "source": "research"})
        with self.Session() as db:
            row = set_frequency(db, db.get(CustomerWebsite, CID), "weekly", USER)  # niet van "off": blijft
            self.assertEqual((row.frequency, len(row.keywords)), ("weekly", 20))
            row = set_frequency(db, db.get(CustomerWebsite, CID), "off", USER)
            self.assertEqual((row.frequency, len(row.keywords)), ("off", 20))
            with self.assertRaises(ValueError):
                set_frequency(db, db.get(CustomerWebsite, CID), "daily", USER)

    def test_without_research_the_list_stays_empty(self):
        body = self.client.put(f"{API}/{CID}/settings", json={"frequency": "weekly"}).json()
        self.assertEqual(body["selected"], [])
        self.assertFalse(body["has_research"])

    def test_keywords_are_cleaned_and_maximum_is_422(self):
        body = self.client.put(f"{API}/{CID}/settings", json={"keywords": [
            {"keyword": " SEO  bureau ", "source": "manual"}, {"keyword": "seo bureau", "source": "research"},
        ]}).json()
        self.assertEqual(body["selected"], [{"keyword": "SEO bureau", "source": "manual", "volume": None,
                                             "priority": None}])
        response = self.client.put(f"{API}/{CID}/settings", json={
            "keywords": [{"keyword": f"zw {i}", "source": "manual"} for i in range(51)]})
        self.assertEqual(response.status_code, 422)
        self.assertIn("hooguit 50", response.json()["detail"])
        self.assertEqual(len(self.client.get(f"{API}/{CID}/keywords").json()["selected"]), 1)


class RunTests(_Base):
    def test_refused_when_off(self):
        self.set_settings("off")
        response = self.client.post(f"{API}/{CID}/run")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "Kies eerst Wekelijks of Maandelijks.")
        self.task.delay.assert_not_called()

    def test_refused_without_settings_row(self):
        self.assertEqual(self.client.post(f"{API}/{CID}/run").status_code, 422)

    def test_refused_with_empty_list(self):
        self.set_settings("weekly", keywords=())
        response = self.client.post(f"{API}/{CID}/run")
        self.assertEqual(response.status_code, 422)
        self.assertIn("zoekwoorden", response.json()["detail"])

    def test_refused_without_dataforseo(self):
        self.set_settings("weekly")
        self.configured.return_value = False
        response = self.client.post(f"{API}/{CID}/run")
        self.assertEqual(response.status_code, 422)
        self.assertIn("DataForSEO", response.json()["detail"])

    def test_start_and_conflict(self):
        self.set_settings("weekly")
        body = self.client.post(f"{API}/{CID}/run").json()
        self.assertTrue(body["running"])
        self.assertEqual(body["last_run"]["status"], "queued")
        self.assertEqual(body["last_run"]["trigger"], "manual")
        self.task.delay.assert_called_once_with(body["last_run"]["id"])
        response = self.client.post(f"{API}/{CID}/run")
        self.assertEqual(response.status_code, 409)

    def test_queue_unreachable_marks_failed(self):
        self.set_settings("weekly")
        self.task.delay.side_effect = RuntimeError("redis weg")
        with self.assertLogs(router_module.logger, "WARNING"):
            body = self.client.post(f"{API}/{CID}/run").json()
        self.assertFalse(body["running"])
        self.assertEqual(body["last_run"]["status"], "failed")


class ChangeActionTests(_Base):
    def setUp(self):
        super().setUp()
        self.add_run(keywords=[{"keyword": "seo bureau", "customer_position": 3,
                                "customer_url": "https://www.klant.nl/seo/", "results": []}])
        self.add_change("c1")

    def add_card(self, card_id, *, url, status="todo", position=500.0, customer=CID):
        self.add(WorkItem(id=card_id, customer_website_id=customer, source="scan", group_key=card_id,
                          active_key=card_id if status in ("todo", "doing", "review") else None, status=status,
                          kind="content", title="Kaart", severity="laag", item_count=1,
                          items=[{"key": "k", "title": "t", "url": url, "severity": "laag", "ref": {}}],
                          position=position, resolved_by_source=False, created_at=NOW, updated_at=NOW))

    def test_other_customer_is_404(self):
        self.add_change("c-ander", customer=OTHER)
        self.assertEqual(self.client.post(f"{API}/{CID}/changes/c-ander/prioritize").status_code, 404)
        self.assertEqual(self.client.post(f"{API}/{CID}/changes/c-ander/ignore").status_code, 404)
        self.assertEqual(self.client.post(f"{API}/{CID}/changes/onbekend/ignore").status_code, 404)

    def test_existing_card_with_customer_page_goes_up(self):
        self.add_card("top", url="https://andere.nl/", position=100.0)
        self.add_card("match", url="https://klant.nl/seo", position=900.0)
        self.add_card("done", url="https://klant.nl/seo/", status="done", position=50.0)
        body = self.client.post(f"{API}/{CID}/changes/c1/prioritize").json()
        self.assertEqual(body["status"], "prioritized")
        self.assertEqual(body["work_item_id"], "match")
        with self.Session() as db:
            card = db.get(WorkItem, "match")
            self.assertEqual(card.severity, "hoog")
            self.assertLess(card.position, 100.0)
            self.assertEqual(db.query(WorkItem).count(), 3)

    def test_new_card_when_no_open_card_matches(self):
        self.add_card("ander", url="https://klant.nl/contact/")
        body = self.client.post(f"{API}/{CID}/changes/c1/prioritize").json()
        self.assertEqual(body["status"], "prioritized")
        with self.Session() as db:
            card = db.get(WorkItem, body["work_item_id"])
            self.assertEqual((card.source, card.kind, card.severity, card.status), ("manual", "content", "hoog", "todo"))
            self.assertTrue(card.title.startswith("Reageren op bureau-a.nl: pagina flink aangepast"))
            self.assertIn("Voeg prijzen toe.", card.note)
            self.assertIn("https://bureau-a.nl/seo/", card.note)
            self.assertLess(card.position, db.get(WorkItem, "ander").position)

        # Nog een keer: de kaart staat al open, er komt geen tweede bij.
        again = self.client.post(f"{API}/{CID}/changes/c1/prioritize").json()
        self.assertEqual(again["work_item_id"], body["work_item_id"])
        with self.Session() as db:
            self.assertEqual(db.query(WorkItem).count(), 2)

    def test_ignore(self):
        body = self.client.post(f"{API}/{CID}/changes/c1/ignore").json()
        self.assertEqual(body["status"], "ignored")
        self.assertEqual(self.client.get(f"{API}/{CID}").json()["changes"], [])


class RunHistoryTests(_Base):
    def setUp(self):
        super().setUp()
        serp = {"keyword": "seo bureau", "customer_position": 3, "customer_url": "https://www.klant.nl/seo/",
                "results": [{"position": 1, "url": "https://bureau-a.nl/seo/", "domain": "bureau-a.nl"},
                            {"position": 3, "url": "https://www.klant.nl/seo/", "domain": "klant.nl"}]}
        self.add_run("run-1", started=NOW - timedelta(days=7), keywords=[serp])
        self.add_run("run-2", started=NOW - timedelta(days=1), keywords=[serp])
        self.add_run("run-ander", customer=OTHER)
        self.add_change("c1", run_id="run-2", status="ignored")

    def test_list_newest_first_with_baseline(self):
        body = self.client.get(f"{API}/{CID}/runs").json()
        self.assertEqual([(r["id"], r["is_baseline"]) for r in body["runs"]], [("run-2", False), ("run-1", True)])
        self.assertEqual(set(body["runs"][0]), {"id", "status", "trigger", "error", "stats", "started_at",
                                                "finished_at", "is_baseline"})

    def test_detail(self):
        body = self.client.get(f"{API}/{CID}/runs/run-2").json()
        self.assertEqual(body["previous_run"]["id"], "run-1")
        self.assertFalse(body["is_baseline"])
        self.assertFalse(body["has_page_status"])
        [keyword] = body["keywords"]
        self.assertEqual(set(keyword), {"keyword", "customer_position", "customer_url", "previous_customer_position",
                                        "serp_ok", "serp_error", "results", "dropped"})
        self.assertEqual(keyword["previous_customer_position"], 3)
        self.assertEqual(set(keyword["results"][0]), {"position", "url", "domain", "title", "is_customer",
                                                      "excluded", "previous_position", "is_new", "fetch",
                                                      "fetch_error"})
        self.assertEqual([c["id"] for c in body["changes"]], ["c1"])

    def test_other_customers_run_is_404(self):
        self.assertEqual(self.client.get(f"{API}/{CID}/runs/run-ander").status_code, 404)
        self.assertEqual(self.client.get(f"{API}/{CID}/runs/onbekend").status_code, 404)
        self.assertEqual(self.client.get(f"{API}/x/runs").status_code, 404)
        self.assertEqual(self.client.get(f"{API}/x/runs/run-1").status_code, 404)

    def test_runs_path_does_not_collide_with_start(self):
        self.assertEqual(self.client.post(f"{API}/{CID}/runs").status_code, 405)
        self.assertEqual(self.client.get(f"{API}/{CID}/run").status_code, 405)


class ExcludeDomainTests(_Base):
    def setUp(self):
        super().setUp()
        self.set_settings("weekly")
        with self.Session() as db:
            db.get(CompetitorMonitorSettings, CID).domain_judgments = {
                "youtube.com": {"is_competitor": False, "reason": "Videoplatform", "judged_at": NOW.isoformat()},
            }
            db.commit()
        self.add_run()
        self.add_change("c-a", kind="content", impact="hoog")
        self.add_change("c-linkedin", kind="new_competitor", url="https://www.linkedin.com/in/x",
                        domain="linkedin.com")
        self.add_change("c-youtube", kind="new_competitor", url="https://www.youtube.com/watch?v=1",
                        domain="youtube.com")

    def overview(self):
        return self.client.get(f"{API}/{CID}").json()

    def overrides(self):
        with self.Session() as db:
            row = db.get(CustomerCompetitorOverview, CID)
            return row.overrides if row is not None else None

    def test_claude_judgment_hides_changes_and_is_listed(self):
        body = self.overview()
        self.assertEqual({c["id"] for c in body["changes"]}, {"c-a", "c-linkedin"})
        self.assertEqual(body["counts"], {"all": 2, "content": 1, "title_meta": 0, "new_competitor": 1})
        self.assertEqual(self.client.get(f"{API}/{CID}/domains/excluded").json(), {"domains": [
            {"domain": "youtube.com", "source": "ai", "reason": "Videoplatform"}]})

    def test_exclude_then_restore(self):
        response = self.client.post(f"{API}/{CID}/domains/exclude",
                                    json={"domain": "https://www.LinkedIn.com/in/x", "excluded": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["domains"], [
            {"domain": "linkedin.com", "source": "manual", "reason": "Handmatig uitgesloten"},
            {"domain": "youtube.com", "source": "ai", "reason": "Videoplatform"},
        ])
        # Zelfde rij als Zoekwoorden › Concurrenten (aangemaakt omdat hij er nog niet was).
        self.assertEqual(self.overrides()["domains"]["linkedin.com"], {"type": None, "excluded": True})
        body = self.overview()
        self.assertEqual([c["id"] for c in body["changes"]], ["c-a"])
        self.assertEqual(body["counts"]["all"], 1)
        with self.Session() as db:  # de rij zelf blijft staan
            self.assertIsNotNone(db.get(CompetitorMonitorChange, "c-linkedin"))

        # Terugzetten, en "Toch concurrent" voor het domein dat Claude uitsloot.
        self.client.post(f"{API}/{CID}/domains/exclude", json={"domain": "linkedin.com", "excluded": False})
        response = self.client.post(f"{API}/{CID}/domains/exclude", json={"domain": "youtube.com", "excluded": False})
        self.assertEqual(response.json(), {"domains": []})
        self.assertEqual(self.overrides()["domains"]["youtube.com"], {"type": None, "excluded": False})
        body = self.overview()
        self.assertEqual({c["id"] for c in body["changes"]}, {"c-a", "c-linkedin", "c-youtube"})
        self.assertEqual(body["counts"]["new_competitor"], 2)

    def test_type_choice_is_kept_and_overrides_changed_at_set(self):
        self.add(CustomerCompetitorOverview(customer_website_id=CID, status="completed", created_by=USER,
                                            overrides={"manual": [], "domains": {"linkedin.com": {"type": "lokaal"}}},
                                            created_at=NOW, updated_at=NOW))
        self.client.post(f"{API}/{CID}/domains/exclude", json={"domain": "linkedin.com", "excluded": True})
        self.assertEqual(self.overrides()["domains"]["linkedin.com"], {"type": "lokaal", "excluded": True})
        with self.Session() as db:
            row = db.get(CustomerCompetitorOverview, CID)
            self.assertIsNotNone(row.overrides_changed_at)
            self.assertEqual(row.status, "completed")

    def test_invalid_own_and_unknown(self):
        for domain in ("geen domein", "klant.nl", "https://blog.klant.nl/"):
            response = self.client.post(f"{API}/{CID}/domains/exclude", json={"domain": domain, "excluded": True})
            self.assertEqual(response.status_code, 400, domain)
        self.assertIsNone(self.overrides())
        self.assertEqual(self.client.get(f"{API}/x/domains/excluded").status_code, 404)
        self.assertEqual(self.client.post(f"{API}/x/domains/exclude",
                                          json={"domain": "a.nl", "excluded": True}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
