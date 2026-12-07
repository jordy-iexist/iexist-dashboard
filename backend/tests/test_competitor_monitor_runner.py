"""Monitoring: de stappen van een run (services/runner.py) op in-memory SQLite.

DataForSEO (`post_tasks`/`get_task`), het ophalen van pagina's en Claude zijn nep; de parser
(`organic_top10`), de vergelijking, de impact en de samenvatting zijn echt.
"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    Base,
    CompetitorMonitorChange,
    CompetitorMonitorPage,
    CompetitorMonitorRun,
    CompetitorMonitorSettings,
    CustomerCompetitorOverview,
    CustomerWebsite,
)
from app.features.competitor_monitor.schemas import PageSnapshot, SerpEntry
from app.features.competitor_monitor.services import runner, runs
from app.features.competitor_monitor.services.runner import RunError
from app.services import dataforseo
from app.services.dataforseo import PostedTask, TaskResult

CID = "klant-1"
USER = "user-1"
NOW = datetime.now(timezone.utc)
BODY = [f"Alinea {i} over online marketing met ongeveer twaalf woorden voor de woordentelling hier." for i in range(30)]


def _items(rows):
    return {"items": [{"type": "organic", "rank_group": pos, "rank_absolute": pos + 3, "url": url, "title": url}
                      for pos, url in rows]}


def _snap(title="Title", blocks=None, meta="Meta"):
    blocks = list(BODY) if blocks is None else blocks
    return PageSnapshot(title=title, meta_description=meta, words=sum(len(b.split()) for b in blocks),
                        blocks=blocks)


SERP_1 = [(1, "https://www.bureau-a.nl/seo/"), (2, "https://www.klant.nl/seo/"), (3, "https://trustoo.nl/seo"),
          (4, "https://bureau-b.nl/")]
SERP_2 = [(1, "https://bureau-b.nl/"), (2, "https://bureau-c.nl/webdesign")]


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            db.add(CustomerWebsite(id=CID, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                                   created_by=USER, created_at=NOW, updated_at=NOW))
            db.add(CompetitorMonitorSettings(customer_website_id=CID, frequency="weekly", keywords=[
                {"keyword": "seo bureau", "source": "research"}, {"keyword": "webdesign", "source": "manual"},
            ], created_at=NOW, updated_at=NOW))
            # trustoo.nl is uitgesloten in Zoekwoorden › Concurrenten.
            db.add(CustomerCompetitorOverview(customer_website_id=CID, status="completed", created_by=USER,
                                              overrides={"manual": [], "domains": {"trustoo.nl": {"excluded": True}}},
                                              created_at=NOW, updated_at=NOW))
            db.commit()
        self.serps = {"seo bureau": SERP_1, "webdesign": SERP_2}
        self.post = Mock(side_effect=lambda keywords, tag, client=None: [
            PostedTask(keyword=k, task_id=f"task-{k}", cost=0.0012) for k in keywords])
        self.get = Mock(side_effect=lambda task_id, client=None: TaskResult(
            state="ready", result=_items(self.serps[task_id.removeprefix("task-")]), cost=0.0012))
        for p in (patch.object(dataforseo, "post_tasks", self.post), patch.object(dataforseo, "get_task", self.get)):
            p.start()
            self.addCleanup(p.stop)
        self.pages = {
            "https://www.bureau-a.nl/seo/": _snap("A"),
            "https://bureau-b.nl/": _snap("B"),
            "https://bureau-c.nl/webdesign": _snap("C"),
        }
        self.fetch = Mock(side_effect=lambda url: (self.pages[url], None) if url in self.pages else (None, "403"))
        self.advise = Mock(return_value="Voeg een prijzensectie toe.")

    def new_run(self, trigger="manual"):
        with self.Session() as db:
            run = runs.start_run(db, CID, trigger=trigger, user_id=USER)
            return run.id

    def advance_until_done(self, run_id):
        """Run door alle stappen; geeft de stappen terug."""
        steps = []
        for _ in range(5):
            with self.Session() as db:
                run = db.get(CompetitorMonitorRun, run_id)
                if run.status not in runs.ACTIVE_RUN_STATUSES:
                    break
                steps.append(runner.advance(db, run, fetch=self.fetch, advise=self.advise, workers=2))
        return steps

    def run_row(self, run_id):
        with self.Session() as db:
            run = db.get(CompetitorMonitorRun, run_id)
            db.expunge(run)
            return run

    def changes(self, run_id):
        with self.Session() as db:
            return db.query(CompetitorMonitorChange).filter(CompetitorMonitorChange.run_id == run_id).all()


class PureHelperTests(unittest.TestCase):
    def test_customer_position_from_serp(self):
        entries = [SerpEntry(position=p, url=u, domain=d) for p, u, d in
                   [(1, "https://a.nl/", "a.nl"), (3, "https://blog.klant.nl/x", "blog.klant.nl"),
                    (5, "https://klant.nl/", "klant.nl")]]
        self.assertEqual(runner.customer_position(entries, "klant.nl"), (3, "https://blog.klant.nl/x"))

    def test_customer_outside_top10(self):
        entries = [SerpEntry(position=1, url="https://a.nl/", domain="a.nl")]
        self.assertEqual(runner.customer_position(entries, "klant.nl"), (None, None))
        serp = runner.keyword_serp("seo", [{"position": 1, "url": "https://a.nl/", "domain": "a.nl"}], "klant.nl")
        self.assertIsNone(serp.customer_position)

    def test_competitor_pages_filter_own_and_excluded(self):
        serps = [runner.keyword_serp("seo bureau", [
            {"position": 1, "url": "https://a.nl/", "domain": "a.nl"},
            {"position": 2, "url": "https://klant.nl/", "domain": "klant.nl"},
            {"position": 3, "url": "https://vergelijker.nl/", "domain": "vergelijker.nl"},
        ], "klant.nl"), runner.keyword_serp("seo", [
            {"position": 5, "url": "https://a.nl/", "domain": "a.nl"},
        ], "klant.nl")]
        pages = runner.competitor_pages(serps, "klant.nl", lambda d: d == "vergelijker.nl")
        self.assertEqual(list(pages), ["https://a.nl/"])
        keywords = pages["https://a.nl/"]["keywords"]
        self.assertEqual([(k.keyword, k.position, k.customer_position) for k in keywords],
                         [("seo bureau", 1, 2), ("seo", 5, None)])


class PostAndPollTests(_Base):
    def test_post_uses_settings_keywords_and_waits(self):
        run_id = self.new_run()
        with self.Session() as db:
            step = runner.advance(db, db.get(CompetitorMonitorRun, run_id))
        self.assertEqual(step, runner.Step("wait", runner.POLL_FIRST_SECONDS))
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args[0], ["seo bureau", "webdesign"])
        self.assertEqual(self.post.call_args.kwargs["tag"], run_id)
        run = self.run_row(run_id)
        self.assertEqual(run.status, "serps")
        self.assertEqual(run.stats["keywords"], 2)
        self.assertAlmostEqual(run.stats["serp_cost_usd"], 0.0024)

    def test_no_keywords_fails(self):
        with self.Session() as db:
            db.get(CompetitorMonitorSettings, CID).keywords = []
            db.commit()
        run_id = self.new_run()
        with self.Session() as db, self.assertRaises(RunError):
            runner.advance(db, db.get(CompetitorMonitorRun, run_id))

    def test_poll_waits_while_pending_then_gives_up_after_an_hour(self):
        run_id = self.new_run()
        self.get.side_effect = lambda task_id, client=None: (
            TaskResult(state="pending") if task_id == "task-webdesign"
            else TaskResult(state="ready", result=_items(SERP_1)))
        with self.Session() as db:
            runner.advance(db, db.get(CompetitorMonitorRun, run_id))
            step = runner.advance(db, db.get(CompetitorMonitorRun, run_id))
        self.assertEqual(step, runner.Step("wait", runner.POLL_SECONDS))
        self.assertEqual(self.run_row(run_id).status, "serps")

        with self.Session() as db:
            run = db.get(CompetitorMonitorRun, run_id)
            run.serp_tasks = {**run.serp_tasks, "posted_at": (NOW - timedelta(hours=2)).isoformat()}
            db.commit()
            runner.advance(db, db.get(CompetitorMonitorRun, run_id), fetch=self.fetch, advise=self.advise, workers=1)
        run = self.run_row(run_id)
        self.assertEqual(run.status, "done")
        self.assertEqual(run.stats["serps"], 1)
        self.assertEqual([k["keyword"] for k in run.keywords], ["seo bureau"])
        self.assertEqual(run.keywords[0]["customer_position"], 2)
        self.assertEqual(run.keywords[0]["customer_url"], "https://www.klant.nl/seo/")

    def test_no_serp_at_all_fails(self):
        run_id = self.new_run()
        self.get.side_effect = lambda task_id, client=None: TaskResult(state="error", error="DataForSEO-fout: x")
        with self.Session() as db:
            runner.advance(db, db.get(CompetitorMonitorRun, run_id))
            with self.assertRaises(RunError) as ctx:
                runner.advance(db, db.get(CompetitorMonitorRun, run_id))
        self.assertIn("geen enkele top 10", ctx.exception.message)


class FullRunTests(_Base):
    def test_first_run_is_baseline_without_changes(self):
        run_id = self.new_run()
        steps = self.advance_until_done(run_id)
        self.assertEqual([s.state for s in steps], ["wait", "done"])
        run = self.run_row(run_id)
        self.assertEqual(run.status, "done")
        self.assertIsNotNone(run.finished_at)
        self.assertEqual(self.changes(run_id), [])
        self.advise.assert_not_called()
        with self.Session() as db:
            urls = sorted(row.url for row in db.query(CompetitorMonitorPage).all())
        # eigen domein en uitgesloten trustoo.nl niet; elke URL één keer
        self.assertEqual(urls, ["https://bureau-b.nl/", "https://bureau-c.nl/webdesign", "https://www.bureau-a.nl/seo/"])
        self.assertEqual(self.fetch.call_count, 3)
        self.assertEqual((run.stats["pages_ok"], run.stats["pages_blocked"], run.stats["changes"]), (3, 0, 0))

    def test_second_run_finds_content_title_and_new_competitors(self):
        self.advance_until_done(self.new_run())

        # Week 2: A is herschreven, B heeft een nieuwe title, C is geblokkeerd, en er zijn twee nieuwe pagina's:
        # één van het bekende domein bureau-b.nl en één van een nieuw domein.
        self.pages["https://www.bureau-a.nl/seo/"] = _snap("A", blocks=BODY[:10] + [
            "H2  Prijzen en pakketten",
            *[f"Pakket {i} kost een vast bedrag per maand en bevat rapportages en advies." for i in range(10)],
        ] + BODY[10:])
        self.pages["https://bureau-b.nl/"] = _snap("B nieuw | Nu met korting")
        del self.pages["https://bureau-c.nl/webdesign"]
        self.pages["https://bureau-b.nl/prijzen"] = _snap("B prijzen")
        self.pages["https://nieuw.nl/"] = _snap("Nieuw")
        self.serps["webdesign"] = SERP_2 + [(6, "https://bureau-b.nl/prijzen"), (9, "https://nieuw.nl/")]

        run_id = self.new_run()
        self.advance_until_done(run_id)
        run = self.run_row(run_id)
        self.assertEqual(run.status, "done")
        changes = {(c.kind, c.url): c for c in self.changes(run_id)}
        self.assertEqual(set(changes), {
            ("content", "https://www.bureau-a.nl/seo/"),
            ("title_meta", "https://bureau-b.nl/"),
            ("new_competitor", "https://bureau-b.nl/prijzen"),
            ("new_competitor", "https://nieuw.nl/"),
        })
        content = changes[("content", "https://www.bureau-a.nl/seo/")]
        self.assertEqual(content.impact, "hoog")  # top 3
        self.assertTrue(content.summary.startswith("Pagina "))
        self.assertIn("nieuwe sectie “Prijzen en pakketten”", content.summary)
        self.assertIsNotNone(content.detail["compared_at"])
        self.assertEqual(content.keywords, [{"keyword": "seo bureau", "position": 1, "customer_position": 2}])

        known = changes[("new_competitor", "https://bureau-b.nl/prijzen")]
        self.assertTrue(known.detail["known_domain"])
        self.assertTrue(known.summary.startswith("Nieuwe pagina /prijzen"))
        self.assertEqual(known.impact, "middel")  # klant staat niet in de top 10 voor "webdesign"
        new = changes[("new_competitor", "https://nieuw.nl/")]
        self.assertFalse(new.detail["known_domain"])
        self.assertTrue(new.summary.startswith("Nieuwe concurrent nieuw.nl"))

        self.assertEqual((run.stats["pages_ok"], run.stats["pages_blocked"], run.stats["changes"]), (4, 1, 4))
        # C was geblokkeerd: de oude snapshot blijft staan.
        with self.Session() as db:
            row = db.query(CompetitorMonitorPage).filter(CompetitorMonitorPage.url == "https://bureau-c.nl/webdesign").one()
            self.assertEqual(row.snapshot["title"], "C")

        # Advies voor alle vier, hoog eerst; de klantpagina komt uit dezelfde uitslag.
        self.assertEqual(self.advise.call_count, 4)
        first = self.advise.call_args_list[0].args[0]
        self.assertEqual(first.customer_url, "https://www.klant.nl/seo/")
        self.assertEqual(run.stats["advice_calls"], 4)
        self.assertTrue(all(c.advice == "Voeg een prijzensectie toe." for c in changes.values()))

    def test_advice_limit_and_failure_do_not_stop_the_run(self):
        self.advance_until_done(self.new_run())
        self.pages = {url: _snap(snap.title + " v2") for url, snap in self.pages.items()}
        self.advise.side_effect = [RuntimeError("kapot"), None]
        run_id = self.new_run()
        with self.Session() as db:
            run = db.get(CompetitorMonitorRun, run_id)
            runner.advance(db, run)
            runner.poll_serps(db, run, db.get(CustomerWebsite, CID))
            changes = runner.process_pages(db, run, db.get(CustomerWebsite, CID), fetch=self.fetch, workers=1)
            with self.assertLogs(runner.logger, "ERROR"):
                calls = runner.advise_changes(db, run, db.get(CustomerWebsite, CID), changes, advise=self.advise,
                                              limit=2)
        self.assertEqual(len(changes), 3)
        self.assertEqual(calls, 2)
        self.assertTrue(all(c.advice is None for c in self.changes(run_id)))


class AdviceTimeoutTests(_Base):
    def test_time_limit_during_advice_still_finishes_the_run(self):
        self.advance_until_done(self.new_run())
        self.pages = {url: _snap(snap.title + " v2") for url, snap in self.pages.items()}
        self.advise.side_effect = SoftTimeLimitExceeded()
        run_id = self.new_run()
        with self.assertLogs(runner.logger, "WARNING"):
            self.advance_until_done(run_id)
        self.assertEqual(self.run_row(run_id).status, "done")
        self.assertEqual(len(self.changes(run_id)), 3)


class StaleRunTests(_Base):
    def test_stale_run_is_failed_and_new_run_can_start(self):
        run_id = self.new_run()
        with self.Session() as db:
            db.get(CompetitorMonitorRun, run_id).updated_at = NOW - timedelta(hours=1)
            db.commit()
            self.assertIsNotNone(runs.start_run(db, CID, trigger="manual", user_id=USER))
        run = self.run_row(run_id)
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.error, runs.STALE_MESSAGE)

    def test_active_run_blocks_new_run(self):
        self.new_run()
        with self.Session() as db:
            self.assertIsNone(runs.start_run(db, CID, trigger="manual", user_id=USER))


if __name__ == "__main__":
    unittest.main()
