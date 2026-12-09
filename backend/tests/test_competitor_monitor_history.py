"""Monitoring › Controles (services/history.py): runs en de top 10 per zoekwoord, op in-memory SQLite.

De vergelijking met de vorige run (verschuivingen, nieuw, uit de top 10), de nulmeting, mislukte
SERP's, uitgesloten domeinen en de ophaalstatus per pagina.
"""
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    Base,
    CompetitorMonitorChange,
    CompetitorMonitorRun,
    CustomerCompetitorOverview,
    CustomerWebsite,
)
from app.features.competitor_monitor.schemas import KeywordSerp, RunPage, SerpEntry
from app.features.competitor_monitor.services import history

CID = "klant-1"
OTHER = "klant-2"
USER = "user-1"
NOW = datetime.now(timezone.utc)


def _serp(keyword, rows, customer_position=None, customer_url=None):
    return {"keyword": keyword, "customer_position": customer_position, "customer_url": customer_url,
            "results": [{"position": p, "url": u, "domain": d, "title": f"Titel {d}"} for p, u, d in rows]}


def _tasks(*items):
    return {"posted_at": NOW.isoformat(), "tasks": [
        {"keyword": k, "task_id": f"t-{k}", "cost": 0.0012, "state": state, "error": error, "results": [],
         "skipped": 0} for k, state, error in items]}


PREV_SEO = [(1, "https://www.bureau-a.nl/seo/", "bureau-a.nl"), (2, "https://bureau-b.nl/", "bureau-b.nl"),
            (3, "https://www.klant.nl/seo/", "klant.nl"), (4, "https://oud.nl/", "oud.nl"),
            (5, "https://trustoo.nl/seo", "trustoo.nl")]
CURR_SEO = [(1, "https://bureau-b.nl", "bureau-b.nl"), (2, "https://www.klant.nl/seo/", "klant.nl"),
            (3, "https://bureau-a.nl/seo", "bureau-a.nl"), (4, "https://nieuw.nl/", "nieuw.nl"),
            (5, "https://trustoo.nl/seo", "trustoo.nl")]


class PureTests(unittest.TestCase):
    def test_moved_new_and_dropped(self):
        current = KeywordSerp.model_validate(_serp("seo bureau", CURR_SEO, 2, "https://www.klant.nl/seo/"))
        previous = KeywordSerp.model_validate(_serp("seo bureau", PREV_SEO, 3, "https://www.klant.nl/seo/"))
        out = history.keyword_history(current, previous, own="klant.nl", is_excluded=lambda d: d == "trustoo.nl",
                                      pages=None)
        rows = {r.domain: r for r in out.results}
        # www. en slash aan het eind tellen niet: dezelfde pagina
        self.assertEqual((rows["bureau-a.nl"].position, rows["bureau-a.nl"].previous_position), (3, 1))
        self.assertEqual((rows["bureau-b.nl"].position, rows["bureau-b.nl"].previous_position), (1, 2))
        self.assertTrue(rows["nieuw.nl"].is_new)
        self.assertIsNone(rows["nieuw.nl"].previous_position)
        self.assertFalse(rows["bureau-a.nl"].is_new)
        self.assertTrue(rows["klant.nl"].is_customer)
        self.assertFalse(rows["klant.nl"].excluded)
        self.assertTrue(rows["trustoo.nl"].excluded)
        self.assertEqual((out.customer_position, out.previous_customer_position), (2, 3))
        self.assertEqual([(d.url, d.previous_position, d.title) for d in out.dropped],
                         [("https://oud.nl/", 4, "Titel oud.nl")])
        self.assertEqual([r.position for r in out.results], [1, 2, 3, 4, 5])

    def test_without_previous_no_comparison(self):
        current = KeywordSerp.model_validate(_serp("seo bureau", CURR_SEO))
        out = history.keyword_history(current, None, own="klant.nl", is_excluded=lambda d: False, pages=None)
        self.assertFalse(any(r.is_new for r in out.results))
        self.assertTrue(all(r.previous_position is None for r in out.results))
        self.assertEqual(out.dropped, [])
        self.assertIsNone(out.previous_customer_position)

    def test_fetch_status_from_pages(self):
        current = KeywordSerp.model_validate(_serp("seo bureau", CURR_SEO))
        pages = history.stored_pages([
            RunPage(url="https://bureau-b.nl/", domain="bureau-b.nl", ok=True).model_dump(),
            RunPage(url="https://nieuw.nl/", domain="nieuw.nl", ok=False, error="403").model_dump(),
        ])
        out = history.keyword_history(current, None, own="klant.nl", is_excluded=lambda d: False, pages=pages)
        rows = {r.domain: r for r in out.results}
        self.assertEqual((rows["bureau-b.nl"].fetch, rows["bureau-b.nl"].fetch_error), ("ok", None))
        self.assertEqual((rows["nieuw.nl"].fetch, rows["nieuw.nl"].fetch_error), ("blocked", "403"))
        self.assertIsNone(rows["klant.nl"].fetch)
        self.assertIsNone(rows["bureau-a.nl"].fetch)  # niet opgehaald (bijv. uitgesloten)
        self.assertIsNone(history.stored_pages(None))

    def test_serp_status_order_failed_and_fallback(self):
        serps = [KeywordSerp.model_validate(_serp("webdesign", [(1, "https://a.nl/", "a.nl")]))]
        status = history.serp_status(_tasks(("seo bureau", "error", "Taak mislukt"), ("webdesign", "ready", None),
                                            ("seo", "pending", None)), serps, "klant.nl")
        self.assertEqual([(s.keyword, ok, err) for s, ok, err in status],
                         [("seo bureau", False, "Taak mislukt"), ("webdesign", True, None), ("seo", False, None)])
        self.assertEqual(len(status[1][0].results), 1)
        # zonder serp_tasks: alleen run.keywords, als gelukt
        self.assertEqual([(s.keyword, ok) for s, ok, _ in history.serp_status(None, serps, "klant.nl")],
                         [("webdesign", True)])

    def test_ready_task_not_yet_in_keywords_uses_task_results(self):
        tasks = _tasks(("seo", "ready", None))
        tasks["tasks"][0]["results"] = [{"position": 1, "url": "https://www.klant.nl/", "domain": "klant.nl"}]
        [(serp, ok, _)] = history.serp_status(tasks, [], "klant.nl")
        self.assertTrue(ok)
        self.assertEqual(serp.customer_position, 1)

    def test_entries_are_serp_entries(self):
        serp = KeywordSerp(keyword="x", results=[SerpEntry(position=2, url="https://a.nl/", domain="a.nl")])
        self.assertEqual(history.stored_serps([serp.model_dump(), "kapot", {"results": "x"}])[0].keyword, "x")


class _DbBase(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            for cid, domain in ((CID, "klant.nl"), (OTHER, "ander.nl")):
                db.add(CustomerWebsite(id=cid, name=cid, base_url=f"https://www.{domain}/", domain=domain,
                                       created_by=USER, created_at=NOW, updated_at=NOW))
            db.add(CustomerCompetitorOverview(customer_website_id=CID, status="completed", created_by=USER,
                                              overrides={"manual": [], "domains": {"trustoo.nl": {"excluded": True}}},
                                              created_at=NOW, updated_at=NOW))
            db.commit()

    def add_run(self, run_id, *, days_ago, status="done", customer=CID, keywords=None, serp_tasks=None,
                pages=None):
        started = NOW - timedelta(days=days_ago)
        with self.Session() as db:
            db.add(CompetitorMonitorRun(
                id=run_id, customer_website_id=customer, status=status, trigger="scheduled",
                keywords=keywords or [], serp_tasks=serp_tasks, pages=pages, stats={"keywords": 2, "changes": 1},
                error="Mislukt." if status == "failed" else None, started_at=started,
                finished_at=started + timedelta(minutes=5), updated_at=started + timedelta(minutes=5)))
            db.commit()

    def add_change(self, change_id, run_id, *, impact="middel", status="open", minutes=0):
        with self.Session() as db:
            db.add(CompetitorMonitorChange(
                id=change_id, customer_website_id=CID, run_id=run_id, kind="content", impact=impact,
                domain="bureau-a.nl", url="https://bureau-a.nl/seo",
                keywords=[{"keyword": "seo bureau", "position": 3, "customer_position": 2}],
                summary="Pagina aangepast.", detail={}, status=status,
                detected_at=NOW - timedelta(minutes=minutes), updated_at=NOW))
            db.commit()

    def detail(self, run_id, customer=CID):
        with self.Session() as db:
            return history.run_detail(db, db.get(CustomerWebsite, customer), run_id)

    def listing(self):
        with self.Session() as db:
            return history.list_runs(db, db.get(CustomerWebsite, CID))


class ListTests(_DbBase):
    def test_newest_first_and_baseline(self):
        self.add_run("failed-first", days_ago=21, status="failed")
        self.add_run("nulmeting", days_ago=14)
        self.add_run("week-2", days_ago=7)
        self.add_run("andere-klant", days_ago=1, customer=OTHER)
        out = self.listing()
        self.assertEqual([(r.id, r.is_baseline) for r in out.runs],
                         [("week-2", False), ("nulmeting", True), ("failed-first", False)])
        self.assertEqual(out.runs[0].stats.changes, 1)
        self.assertEqual(out.runs[2].error, "Mislukt.")

    def test_empty(self):
        self.assertEqual(self.listing().runs, [])


class LatestDoneRunTests(_DbBase):
    def test_latest_done_run_skips_failed_active_and_other_customers(self):
        from app.features.competitor_monitor.services import runs

        with self.Session() as db:
            self.assertIsNone(runs.latest_done_run(db, CID))
        self.add_run("oud", days_ago=14)
        self.add_run("nieuwste-geslaagd", days_ago=7)
        self.add_run("mislukt", days_ago=3, status="failed")
        self.add_run("bezig", days_ago=0, status="serps")
        self.add_run("andere-klant", days_ago=1, customer=OTHER)
        with self.Session() as db:
            self.assertEqual(runs.latest_done_run(db, CID).id, "nieuwste-geslaagd")
            self.assertEqual(runs.last_run(db, CID).id, "bezig")
            self.assertEqual(runs.latest_done_run(db, OTHER).id, "andere-klant")


class DetailTests(_DbBase):
    def setUp(self):
        super().setUp()
        self.add_run("nulmeting", days_ago=14, keywords=[
            _serp("seo bureau", PREV_SEO, 3, "https://www.klant.nl/seo/"),
            _serp("webdesign", [(1, "https://bureau-c.nl/", "bureau-c.nl")]),
        ], serp_tasks=_tasks(("seo bureau", "ready", None), ("webdesign", "ready", None)))
        # een mislukte run tussendoor telt niet als vorige run
        self.add_run("mislukt", days_ago=10, status="failed")
        self.add_run("week-2", days_ago=7, keywords=[
            _serp("seo bureau", CURR_SEO, 2, "https://www.klant.nl/seo/"),
        ], serp_tasks=_tasks(("seo bureau", "ready", None), ("webdesign", "error", "Taak mislukt bij DataForSEO")),
            pages=[{"url": "https://nieuw.nl/", "domain": "nieuw.nl", "ok": False, "error": "Geblokkeerd (403)."},
                   {"url": "https://bureau-b.nl", "domain": "bureau-b.nl", "ok": True, "error": None}])

    def test_compared_with_previous_done_run(self):
        out = self.detail("week-2")
        self.assertFalse(out.is_baseline)
        self.assertEqual(out.previous_run.id, "nulmeting")
        self.assertTrue(out.has_page_status)
        self.assertEqual([k.keyword for k in out.keywords], ["seo bureau", "webdesign"])
        seo = out.keywords[0]
        self.assertEqual((seo.customer_position, seo.previous_customer_position), (2, 3))
        rows = {r.domain: r for r in seo.results}
        self.assertEqual(rows["bureau-a.nl"].previous_position, 1)
        self.assertTrue(rows["nieuw.nl"].is_new)
        self.assertEqual((rows["nieuw.nl"].fetch, rows["nieuw.nl"].fetch_error), ("blocked", "Geblokkeerd (403)."))
        self.assertEqual(rows["bureau-b.nl"].fetch, "ok")
        self.assertTrue(rows["trustoo.nl"].excluded)
        self.assertIsNone(rows["trustoo.nl"].fetch)
        self.assertEqual([d.url for d in seo.dropped], ["https://oud.nl/"])

    def test_failed_serp_keyword(self):
        webdesign = self.detail("week-2").keywords[1]
        self.assertFalse(webdesign.serp_ok)
        self.assertEqual(webdesign.serp_error, "Taak mislukt bij DataForSEO")
        self.assertEqual((webdesign.results, webdesign.dropped), ([], []))
        self.assertIsNone(webdesign.customer_position)

    def test_baseline_without_comparison_and_old_run_without_pages(self):
        out = self.detail("nulmeting")
        self.assertTrue(out.is_baseline)
        self.assertIsNone(out.previous_run)
        self.assertFalse(out.has_page_status)
        for keyword in out.keywords:
            self.assertTrue(keyword.serp_ok)
            self.assertEqual(keyword.dropped, [])
            self.assertIsNone(keyword.previous_customer_position)
            for row in keyword.results:
                self.assertFalse(row.is_new)
                self.assertIsNone(row.previous_position)
                self.assertIsNone(row.fetch)

    def test_changes_of_this_run_including_ignored_sorted(self):
        self.add_change("laag", "week-2", impact="laag")
        self.add_change("genegeerd", "week-2", impact="hoog", status="ignored")
        self.add_change("middel-oud", "week-2", impact="middel", minutes=30)
        self.add_change("middel-nieuw", "week-2", impact="middel")
        self.add_change("andere-run", "nulmeting")
        out = self.detail("week-2")
        self.assertEqual([c.id for c in out.changes], ["genegeerd", "middel-nieuw", "middel-oud", "laag"])
        self.assertEqual(out.changes[0].status, "ignored")

    def test_unknown_or_other_customers_run(self):
        self.add_run("van-ander", days_ago=1, customer=OTHER)
        self.assertIsNone(self.detail("bestaat-niet"))
        self.assertIsNone(self.detail("van-ander"))
        self.assertIsNone(self.detail("week-2", customer=OTHER))


if __name__ == "__main__":
    unittest.main()
