"""De taak van het scherm Clusters (features/keywords/worker/clusters.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. ProRankTracker (`organic_rows`), Ahrefs
(`serp_overview`), Search Console (`collect_gsc`) en Claude (`cluster_ai.write_texts`) zijn nep;
de rekenregels zijn echt. Geen netwerk. De taak draait direct via `.run(...)`.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, CustomerKeywordClusters as Row, CustomerWebsite
from app.features.keywords.cluster_mappers import to_overview
from app.features.keywords.services import cluster_ai, cluster_collect
from app.features.keywords.services.cluster_ai import ClusterTexts
from app.features.keywords.services.cluster_collect import GscResult
from app.features.keywords.worker import clusters as worker
from app.services.ahrefs.client import AhrefsResult, AhrefsServiceError
from app.services.anthropic.client import AnthropicServiceError

USER = "user-1"
USAGE = {"input_tokens": 1000, "output_tokens": 100}
UNITS = 75
SHARED = [f"https://s{n}.nl/" for n in range(6)]
SERVICES = ["SEO", "Webdesign"]

PRT_ROWS = [
    {"name": "seo bureau", "rank": "3", "matchedurl": "https://klant.nl/seo", "localmonthlysearches": "1000"},
    {"name": "seo uitbesteden", "rank": "8", "matchedurl": "https://klant.nl/blog/seo",
     "localmonthlysearches": "800"},
    {"name": "seo specialist", "rank": "12", "matchedurl": "https://klant.nl/seo", "localmonthlysearches": "500"},
    {"name": "logo", "rank": "NTH", "matchedurl": "None", "localmonthlysearches": "100"},
]
KEYS = ["seo bureau", "seo uitbesteden", "seo specialist", "logo"]


def serp(urls, units=UNITS):
    return AhrefsResult(rows=[{"position": n, "url": u, "type": ["organic"]} for n, u in enumerate(urls, 1)],
                        units=units)


def fake_gsc(customer, keywords, weeks):
    """Kannibalisatie op "seo specialist": drie weken /seo, drie weken een blogpagina."""
    rows = []
    for index, week in enumerate(weeks):
        page, position = ("https://klant.nl/seo", 12.0) if index < 3 else ("https://klant.nl/blog/x", 14.0)
        rows.append({"date": week["start"], "page": page, "impressions": 10.0, "clicks": 0.0, "position": position})
    return GscResult(state="ok", property="sc-domain:klant.nl", rows={"seo specialist": rows})


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(worker, "SessionLocal", self.Session)
        self._patch(worker, "settings", SimpleNamespace(ahrefs_clusters_max_units=6000))
        self.claude = self._patch(worker.claude, "is_configured", Mock(return_value=True))
        self.prt = self._patch(cluster_collect.rankings, "organic_rows", Mock(return_value=("ok", PRT_ROWS, None)))
        self.serp = self._patch(cluster_collect.ahrefs, "serp_overview", Mock(side_effect=self._serp))
        self.gsc = self._patch(cluster_collect, "collect_gsc", Mock(side_effect=fake_gsc))
        self.texts = self._patch(cluster_ai, "write_texts", Mock(side_effect=self._texts))
        self.serp_urls = {"seo bureau": SHARED, "seo uitbesteden": SHARED, "seo specialist": SHARED,
                          "logo": ["https://logo.nl/"]}

        self.customer_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://klant.nl/",
                                   domain="klant.nl", gsc_property="sc-domain:klant.nl", created_by=USER,
                                   created_at=now, updated_at=now,
                                   profile={"company_type": "Webbureau", "service_area": "Utrecht",
                                            "services": [{"name": name} for name in SERVICES]}))
            db.commit()

    def _serp(self, keyword, **kwargs):
        return serp(self.serp_urls[keyword])

    def _texts(self, raw, **kwargs):
        issues = {i["key"]: {"title": f"Titel {i['keyword']}", "explanation": "Uitleg van Claude.",
                             "advice": "Advies van Claude."} for i in raw["issues"]}
        return ClusterTexts(names={"seo-bureau": "SEO-diensten"}, issues=issues), USAGE, "claude-sonnet-5-5"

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
        return {"clusters": [{"id": "oud", "name": "Oud cluster", "is_rest": False, "target_url": None,
                              "keywords": []}], "issues": [], "serps": {}}


class RunTest(_Base):
    def test_successful_run(self):
        self.add_row()
        row = self.run_task()

        self.assertEqual((row.status, row.error_message), ("completed", None))
        self.assertIsNotNone(row.started_at)
        self.assertIsNotNone(row.completed_at)
        self.assertEqual(row.ahrefs_units, 4 * UNITS)
        self.assertEqual((row.ai_usage["calls"], row.ai_usage["input_tokens"]), (1, 1000))
        self.prt.assert_called_once_with("https://klant.nl/")
        self.assertEqual([c.args[0] for c in self.serp.call_args_list], KEYS)
        self.assertEqual(self.serp.call_args.kwargs["country"], "nl")
        customer, keywords, weeks = self.gsc.call_args.args
        self.assertEqual((customer.base_url, customer.gsc_property), ("https://klant.nl/", "sc-domain:klant.nl"))
        self.assertEqual([k["keyword_key"] for k in keywords], KEYS)
        self.assertEqual(len(weeks), 6)
        self.assertEqual(self.texts.call_args.kwargs,
                         {"services": SERVICES, "company_type": "Webbureau", "service_area": "Utrecht"})

        data = row.data
        self.assertTrue(data["ai_used"])
        self.assertEqual(set(data["serps"]), set(KEYS))
        self.assertEqual([c["name"] for c in data["clusters"]], ["SEO-diensten", "Losse zoekwoorden"])
        self.assertEqual(sorted(i["type"] for i in data["issues"]), ["cannibalization", "wrong_page"])
        self.assertTrue(all(i["advice"] == "Advies van Claude." for i in data["issues"]))

        body = to_overview(row)
        self.assertEqual((body.status, body.gsc_state, body.ahrefs_units, len(body.weeks)), ("completed", "ok", 300, 6))
        self.assertEqual((body.summary.cluster_count, body.summary.cannibalization_count,
                          body.summary.wrong_page_count, body.summary.skipped_keywords), (1, 1, 1, []))

    def test_claude_error_keeps_fixed_texts(self):
        self.texts.side_effect = AnthropicServiceError("Claude is overbelast.", code="overloaded")
        self.add_row()
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.assertFalse(row.data["ai_used"])
        self.assertEqual(row.data["clusters"][0]["name"], "seo bureau")
        self.assertTrue(all(i["advice"] is None for i in row.data["issues"]))
        self.assertEqual(row.ai_usage["calls"], 0)

    def test_without_claude(self):
        self.claude.return_value = False
        self.add_row()
        row = self.run_task()
        self.texts.assert_not_called()
        self.assertEqual((row.status, row.data["ai_used"]), ("completed", False))

    def test_no_claude_call_without_clusters_or_issues(self):
        self.serp_urls = {k: [f"https://{k.replace(' ', '')}.nl/{n}" for n in range(10)] for k in KEYS}
        self.gsc.side_effect = None
        self.gsc.return_value = GscResult(state="ok")
        self.add_row()
        row = self.run_task()
        self.texts.assert_not_called()
        self.assertEqual([c["id"] for c in row.data["clusters"]], ["losse-zoekwoorden"])

    def test_gsc_without_property_still_completes(self):
        self.gsc.side_effect = None
        self.gsc.return_value = GscResult(state="no_property", message="Niet in Search Console.")
        self.add_row()
        row = self.run_task()
        body = to_overview(row)
        self.assertEqual((body.status, body.gsc_state, body.gsc_message, body.weeks),
                         ("completed", "no_property", "Niet in Search Console.", []))
        self.assertEqual((body.summary.cannibalization_count, body.summary.wrong_page_count), (0, 1))

    def test_reuses_previous_serps(self):
        fresh = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
        old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        previous = {**self.previous(), "serps": {
            "seo bureau": {"keyword": "seo bureau", "urls": SHARED, "fetched_at": fresh},
            "seo uitbesteden": {"keyword": "seo uitbesteden", "urls": SHARED, "fetched_at": fresh},
            "seo specialist": {"keyword": "seo specialist", "urls": SHARED, "fetched_at": old},
        }}
        self.add_row(status="pending", data=previous)
        row = self.run_task()
        self.assertEqual([c.args[0] for c in self.serp.call_args_list], ["seo specialist", "logo"])
        self.assertEqual(row.ahrefs_units, 2 * UNITS)
        self.assertEqual(row.data["serps"]["seo bureau"]["fetched_at"], fresh)
        self.assertNotEqual(row.data["serps"]["seo specialist"]["fetched_at"], old)

    def test_budget_skips_keywords(self):
        self._patch(worker, "settings", SimpleNamespace(ahrefs_clusters_max_units=200))
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.assertEqual(self.serp.call_count, 2)
        self.assertEqual(row.data["skipped_keywords"], ["seo specialist", "logo"])
        self.assertLessEqual(row.ahrefs_units, 200)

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
    def test_prt_error_fails_and_keeps_previous(self):
        self.prt.return_value = ("not_tracked", [], None)
        self.add_row(data=self.previous(), ahrefs_units=123)
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_message, cluster_collect.PRT_MESSAGES["not_tracked"])
        self.assertEqual((row.data, row.ahrefs_units), (self.previous(), 123))
        self.serp.assert_not_called()

    def test_fatal_ahrefs_error_fails(self):
        self.serp.side_effect = AhrefsServiceError("Ahrefs-sleutel ontbreekt.", code="not_configured")
        self.add_row(data=self.previous())
        with self.assertLogs(worker.logger, "WARNING"):
            row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertIn("SERP's niet opgehaald bij Ahrefs", row.error_message)
        self.assertEqual(row.data, self.previous())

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
        self.serp.side_effect = SoftTimeLimitExceeded()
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
