"""De taak van het scherm Clusters (features/keywords/worker/clusters.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. ProRankTracker (`organic_rows`), Search
Console (`collect_queries`, `collect_gsc`) en Claude (`cluster_ai.group_clusters`,
`cluster_ai.write_texts`) zijn nep; de rekenregels en de terugval zijn echt. Geen netwerk. De taak
draait direct via `.run(...)`.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, CustomerKeywordClusters as Row, CustomerWebsite
from app.features.keywords.cluster_mappers import to_overview
from app.features.keywords.services import cluster_ai, cluster_collect
from app.features.keywords.services.cluster_ai import ClusterTexts
from app.features.keywords.services.cluster_collect import GscResult, QueryResult
from app.features.keywords.services.cluster_compute import ClusterDef, ClusterGrouping
from app.features.keywords.worker import clusters as worker
from app.services.anthropic.client import AnthropicServiceError

USER = "user-1"
USAGE = {"input_tokens": 1000, "output_tokens": 100}
SERVICES = ["SEO", "Webdesign"]

PRT_ROWS = [
    {"name": "seo bureau", "rank": "3", "matchedurl": "https://klant.nl/seo", "localmonthlysearches": "1000"},
    {"name": "seo uitbesteden", "rank": "8", "matchedurl": "https://klant.nl/blog/seo",
     "localmonthlysearches": "800"},
    {"name": "seo specialist", "rank": "12", "matchedurl": "https://klant.nl/seo", "localmonthlysearches": "500"},
    {"name": "logo", "rank": "NTH", "matchedurl": "None", "localmonthlysearches": "100"},
]


def q(query, page, impressions, position):
    return {"query": query, "page": page, "impressions": float(impressions), "clicks": 1.0,
            "position": float(position)}


GSC_ROWS = [
    # Twee eigen pagina's op "seo specialist": kannibalisatiekandidaat.
    q("seo specialist", "https://klant.nl/seo", 100, 12), q("seo specialist", "https://klant.nl/blog/x", 60, 14),
    q("webdesign ermelo", "https://klant.nl/webdesign-ermelo", 80, 5),
    q("klant bv", "https://klant.nl/", 100, 1),  # merk
]
KEYS = ["seo bureau", "seo uitbesteden", "seo specialist", "logo", "webdesign ermelo"]


def queries(rows=None, state="ok", message=None):
    return QueryResult(state=state, message=message, property="sc-domain:klant.nl" if state == "ok" else None,
                       rows=GSC_ROWS if rows is None else rows)


def fake_gsc(customer, keywords, weeks):
    """Weekdata: op "seo specialist" drie weken /seo, drie weken een blogpagina."""
    rows = []
    for index, week in enumerate(weeks):
        page, position = ("https://klant.nl/seo", 12.0) if index < 3 else ("https://klant.nl/blog/x", 14.0)
        rows.append({"date": week["start"], "page": page, "impressions": 10.0, "clicks": 0.0, "position": position})
    return GscResult(state="ok", property="sc-domain:klant.nl", rows={"seo specialist": rows})


def claude_grouping(keywords, pages, **kwargs):
    seo = "https://klant.nl/seo"
    return ClusterGrouping(
        clusters=[ClusterDef(id="c1", name="SEO", service="SEO"), ClusterDef(id="c2", name="Webdesign")],
        assignment={"seo bureau": "c1", "seo uitbesteden": "c1", "seo specialist": "c1", "webdesign ermelo": "c2"},
        targets={"seo bureau": seo, "seo uitbesteden": seo, "seo specialist": seo,
                 "webdesign ermelo": "https://klant.nl/webdesign-ermelo", "logo": None},
    ), USAGE, "claude-sonnet-5-5"


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(worker, "SessionLocal", self.Session)
        self.claude = self._patch(worker.claude, "is_configured", Mock(return_value=True))
        self.prt = self._patch(cluster_collect.rankings, "organic_rows", Mock(return_value=("ok", PRT_ROWS, None)))
        self.queries = self._patch(cluster_collect, "collect_queries", Mock(return_value=queries()))
        self.gsc = self._patch(cluster_collect, "collect_gsc", Mock(side_effect=fake_gsc))
        self.group = self._patch(cluster_ai, "group_clusters", Mock(side_effect=claude_grouping))
        self.texts = self._patch(cluster_ai, "write_texts", Mock(side_effect=self._texts))

        self.customer_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://klant.nl/",
                                   domain="klant.nl", gsc_property="sc-domain:klant.nl", created_by=USER,
                                   created_at=now, updated_at=now,
                                   profile={"company_type": "Webbureau", "service_area": "Utrecht",
                                            "services": [{"name": name} for name in SERVICES]}))
            db.commit()

    def _texts(self, raw, **kwargs):
        issues = {i["key"]: {"title": f"Titel {i['keyword']}", "explanation": "Uitleg van Claude.",
                             "advice": "Advies van Claude."} for i in raw["issues"]}
        return ClusterTexts(issues=issues), USAGE, "claude-sonnet-5-5"

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add_row(self, status="pending", **fields):
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=now, **fields))
            db.commit()

    def get(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def run_task(self):
        self.assertEqual(worker.run_keyword_clusters_task.run(self.customer_id), self.customer_id)
        return self.get()

    def previous(self):
        """Een geslaagde vorige run met een herkenbare clusternaam."""
        return {"version": 2, "clusters": [{"id": "oud", "name": "Oud cluster", "is_rest": False,
                                            "target_url": None, "pages": [], "keywords": []}], "issues": []}


class RunTest(_Base):
    def test_successful_run(self):
        self.add_row()
        row = self.run_task()

        self.assertEqual((row.status, row.error_message), ("completed", None))
        self.assertIsNotNone(row.started_at)
        self.assertIsNotNone(row.completed_at)
        self.assertEqual(row.ahrefs_units, 0)
        # Beide Claude-aanroepen tellen mee.
        self.assertEqual((row.ai_usage["calls"], row.ai_usage["input_tokens"]), (2, 2000))
        self.prt.assert_called_once_with("https://klant.nl/")
        customer = self.queries.call_args.args[0]
        self.assertEqual((customer.base_url, customer.gsc_property), ("https://klant.nl/", "sc-domain:klant.nl"))

        keywords, pages = self.group.call_args.args
        self.assertEqual([k["keyword_key"] for k in keywords], KEYS)
        self.assertEqual([k["tracked"] for k in keywords], [True, True, True, True, False])
        self.assertIn("https://klant.nl/webdesign-ermelo", pages)
        self.assertEqual(self.group.call_args.kwargs,
                         {"services": SERVICES, "company_type": "Webbureau", "service_area": "Utrecht"})
        # Weekdata alleen voor de kannibalisatiekandidaten.
        _customer, candidates, weeks = self.gsc.call_args.args
        self.assertEqual([c["keyword_key"] for c in candidates], ["seo specialist"])
        self.assertEqual(len(weeks), 6)
        self.assertEqual(self.texts.call_args.kwargs,
                         {"services": SERVICES, "company_type": "Webbureau", "service_area": "Utrecht"})

        data = row.data
        self.assertEqual((data["version"], data["ai_grouping"], data["ai_used"]), (2, True, True))
        self.assertEqual([c["name"] for c in data["clusters"]], ["SEO", "Webdesign", "Overig"])
        self.assertEqual(sorted((i["type"], i["keyword"]) for i in data["issues"]),
                         [("cannibalization", "seo specialist"), ("wrong_page", "seo uitbesteden")])
        self.assertTrue(all(i["advice"] == "Advies van Claude." for i in data["issues"]))

        body = to_overview(row)
        self.assertEqual((body.status, body.gsc_state, body.ahrefs_units, len(body.weeks)), ("completed", "ok", 0, 6))
        summary = body.summary
        self.assertEqual((summary.keyword_count, summary.tracked_count, summary.cluster_count, summary.page_count,
                          summary.cannibalization_count, summary.wrong_page_count, summary.skipped_keywords),
                         (5, 4, 2, 2, 1, 1, []))
        self.assertEqual(body.clusters[0].pages, ["https://klant.nl/seo"])

    def test_grouping_error_uses_fallback(self):
        self.group.side_effect = AnthropicServiceError("Claude is overbelast.", code="overloaded")
        self.add_row()
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual(row.status, "completed")
        data = row.data
        self.assertFalse(data["ai_grouping"])
        # De diensten als clusters; "webdesign ermelo" bij Webdesign, "logo" in Overig.
        self.assertEqual([(c["name"], len(c["keywords"])) for c in data["clusters"]],
                         [("SEO", 3), ("Webdesign", 1), ("Overig", 1)])
        # Doelpagina = rankende pagina: geen verkeerde pagina, wel de kannibalisatie.
        self.assertEqual([i["type"] for i in data["issues"]], ["cannibalization"])
        self.assertEqual(row.ai_usage["calls"], 1)

    def test_empty_grouping_uses_fallback(self):
        self.group.side_effect = None
        self.group.return_value = (ClusterGrouping(), USAGE, "claude-sonnet-5-5")
        self.add_row()
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual((row.status, row.data["ai_grouping"]), ("completed", False))
        self.assertEqual(row.ai_usage["calls"], 2)

    def test_text_error_keeps_fixed_texts(self):
        self.texts.side_effect = AnthropicServiceError("Claude is overbelast.", code="overloaded")
        self.add_row()
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.assertFalse(row.data["ai_used"])
        self.assertEqual(row.data["clusters"][0]["name"], "SEO")
        self.assertTrue(all(i["advice"] is None for i in row.data["issues"]))
        self.assertEqual(row.ai_usage["calls"], 1)

    def test_without_claude(self):
        self.claude.return_value = False
        self.add_row()
        row = self.run_task()
        self.group.assert_not_called()
        self.texts.assert_not_called()
        self.assertEqual((row.status, row.data["ai_grouping"], row.data["ai_used"]), ("completed", False, False))
        self.assertEqual(row.ai_usage["calls"], 0)

    def test_no_texts_call_without_issues(self):
        self.queries.return_value = queries(rows=[q("webdesign ermelo", "https://klant.nl/webdesign-ermelo", 80, 5)])
        self.prt.return_value = ("ok", PRT_ROWS[:1], None)
        self.add_row()
        row = self.run_task()
        self.gsc.assert_not_called()
        self.texts.assert_not_called()
        self.assertEqual(row.data["issues"], [])

    def test_gsc_without_property_still_completes(self):
        self.queries.return_value = queries(rows=[], state="no_property", message="Niet in Search Console.")
        self.add_row()
        row = self.run_task()
        self.gsc.assert_not_called()
        self.assertEqual([k["keyword_key"] for k in self.group.call_args.args[0]], KEYS[:4])
        body = to_overview(row)
        self.assertEqual((body.status, body.gsc_state, body.gsc_message, body.weeks),
                         ("completed", "no_property", "Niet in Search Console.", []))
        self.assertEqual((body.summary.cannibalization_count, body.summary.wrong_page_count), (0, 1))

    def test_without_prt_uses_search_console(self):
        self.prt.return_value = ("not_configured", [], None)
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.assertEqual([k["keyword_key"] for k in self.group.call_args.args[0]],
                         ["seo specialist", "webdesign ermelo"])
        body = to_overview(row)
        self.assertEqual((body.summary.keyword_count, body.summary.tracked_count), (2, 0))
        self.assertIn("ProRankTracker is niet gekoppeld", row.data["prt_message"])

    def test_resolved_and_tasks_survive(self):
        self.add_row(resolved=["abc"], tasks={"abc": "kaart-1"}, data=self.previous())
        row = self.run_task()
        self.assertEqual((row.status, row.resolved, row.tasks), ("completed", ["abc"], {"abc": "kaart-1"}))

    def test_resolved_issue_stays_resolved_after_run(self):
        self.add_row()
        first = self.run_task()
        key = next(i["key"] for i in first.data["issues"] if i["type"] == "wrong_page")
        with self.Session() as db:
            row = db.get(Row, self.customer_id)
            row.resolved, row.status = [key], "pending"
            db.commit()
        body = to_overview(self.run_task())
        self.assertEqual(body.status, "completed")
        self.assertEqual(body.summary.wrong_page_count, 0)
        self.assertTrue(next(i for i in body.issues if i.key == key).resolved)


class FailTest(_Base):
    def test_no_keywords_fails_and_keeps_previous(self):
        self.prt.return_value = ("not_tracked", [], None)
        self.queries.return_value = queries(rows=[], state="no_property", message="Niet in Search Console.")
        self.add_row(data=self.previous(), ahrefs_units=123)
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertIn(cluster_collect.PRT_MESSAGES["not_tracked"], row.error_message)
        self.assertIn("Niet in Search Console.", row.error_message)
        self.assertEqual((row.data, row.ahrefs_units), (self.previous(), 123))
        self.group.assert_not_called()

    def test_only_brand_queries_fails(self):
        self.prt.return_value = ("not_configured", [], None)
        self.queries.return_value = queries(rows=[q("klant", "https://klant.nl/", 100, 1),
                                                  q("iets anders", "https://klant.nl/x", 5, 70)])
        self.add_row()
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertIn(cluster_collect.NO_GSC_QUERIES, row.error_message)

    def test_unexpected_error(self):
        self.gsc.side_effect = RuntimeError("geheim detail")
        self.add_row(data=self.previous())
        with self.assertLogs(worker.logger, "ERROR"):
            row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_message, worker.INTERNAL_MESSAGE.format(detail="RuntimeError"))
        self.assertNotIn("geheim", row.error_message)
        self.assertEqual(row.data, self.previous())

    def test_timeout(self):
        self.queries.side_effect = SoftTimeLimitExceeded()
        self.add_row()
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("failed", worker.TIMEOUT_MESSAGE))

    def test_customer_gone(self):
        self.add_row()
        with patch.object(worker, "_load", side_effect=worker._Failed(worker.GONE_MESSAGE)):
            with self.assertLogs(worker.logger, "WARNING"):
                row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("failed", worker.GONE_MESSAGE))

    def test_not_pending_does_nothing(self):
        for status in ("running", "completed", "failed"):
            with self.subTest(status):
                with self.Session() as db:
                    db.query(Row).delete()
                    db.commit()
                self.add_row(status=status)
                row = self.run_task()
                self.assertEqual(row.status, status)
        self.prt.assert_not_called()

    def test_no_row_does_nothing(self):
        self.assertIsNone(self.run_task())
        self.prt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
