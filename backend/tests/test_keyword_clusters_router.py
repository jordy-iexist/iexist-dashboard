"""Endpoints van het scherm Clusters (features/keywords/cluster_router.py) en de mapper.

In-memory SQLite; de taak (`run_keyword_clusters_task.delay`) is vervangen: geen netwerk en geen
Celery. De ruwe run-data komt uit de echte rekenregels (`cluster_compute.build_raw`).
"""
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerKeywordClusters as Row, CustomerWebsite, WorkItem
from app.db.session import get_db
from app.features.keywords import cluster_router as router_module
from app.features.keywords.cluster_mappers import to_overview
from app.features.keywords.cluster_router import router, task_note, task_title
from app.features.keywords.cluster_schemas import ClustersOverview
from app.features.keywords.services.cluster_collect import gsc_weeks
from app.features.keywords.services.cluster_compute import ClusterDef, ClusterGrouping, build_raw, merge_keywords
from app.features.work_queue.services.actions import TITLE_MAX
from app.worker.tasks import run_keyword_clusters_task

USER = "user-1"
WEEKS = gsc_weeks(date(2026, 12, 2))


def keyword(text, volume, position, url):
    return {"keyword": text, "keyword_key": text, "volume": volume, "position": position, "ranking_url": url}


KEYWORDS = [
    keyword("seo bureau", 1000, 3, "https://klant.nl/seo"),
    keyword("seo uitbesteden", 800, 8, "https://klant.nl/blog/seo"),  # verkeerde pagina
    keyword("seo specialist", 500, 12, "https://klant.nl/seo"),  # kannibalisatie (Search Console)
    keyword("logo", 100, None, None),  # past in geen cluster → Overig
]
SEO = "https://klant.nl/seo"
GROUPING = ClusterGrouping(
    clusters=[ClusterDef(id="c1", name="SEO bureau", service="SEO")],
    assignment={"seo bureau": "c1", "seo uitbesteden": "c1", "seo specialist": "c1"},
    targets={"seo bureau": SEO, "seo uitbesteden": SEO, "seo specialist": SEO},
)
CANDIDATES = [{"keyword": "seo specialist", "keyword_key": "seo specialist", "impressions": 160,
               "pages": [{"url": SEO, "impressions": 100, "position": 12.0},
                         {"url": "https://klant.nl/blog/seo-specialist", "impressions": 60, "position": 14.0}]}]


def gsc_rows(first="https://klant.nl/seo", second="https://klant.nl/blog/seo-specialist"):
    rows = []
    for index, week in enumerate(WEEKS):
        page, position = (first, 12.0) if index < 3 else (second, 14.0)
        rows.append({"date": week["start"], "page": page, "impressions": 10.0, "clicks": 0.0, "position": position})
    return {"seo specialist": rows}


def raw_data(**gsc):
    keywords = merge_keywords(KEYWORDS, [], name="Klant", domain="klant.nl")
    return build_raw(keywords, GROUPING, weeks=WEEKS, gsc_state="ok", candidates=CANDIDATES,
                     gsc_rows=gsc_rows(**gsc))


def _now():
    return datetime.now(timezone.utc)


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

        self.delay = self._patch(run_keyword_clusters_task, "delay", Mock())

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)
        self.raw = raw_data()
        self.wrong = next(i for i in self.raw["issues"] if i["type"] == "wrong_page")
        self.cannibal = next(i for i in self.raw["issues"] if i["type"] == "cannibalization")

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add_row(self, status="completed", *, updated_at=None, data="default", **fields):
        now = _now()
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=updated_at or now, data=self.raw if data == "default" else data, **fields))
            db.commit()

    def row(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def cards(self):
        with self.Session() as db:
            return db.query(WorkItem).all()

    def url(self, suffix="", customer_id=None):
        return f"/api/keywords/customers/{customer_id or self.customer_id}/clusters{suffix}"

    def ok(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        return ClustersOverview.model_validate(response.json())

    def get(self):
        return self.ok(self.client.get(self.url()))

    def start(self):
        return self.client.post(self.url("/start"))

    def resolve(self, key):
        return self.client.post(self.url(f"/issues/{key}/resolve"))

    def task(self, key):
        return self.client.post(self.url(f"/issues/{key}/task"))

    def assert_error(self, response, status, detail):
        self.assertEqual((response.status_code, response.json()["detail"]), (status, detail))


class GetTest(_Base):
    def test_none_without_row(self):
        data = self.client.get(self.url()).json()
        self.assertEqual(data, {
            "status": "none", "error_message": None, "started_at": None, "completed_at": None, "ahrefs_units": None,
            "max_units": settings.ahrefs_clusters_max_units, "gsc_state": None, "gsc_message": None, "weeks": [],
            "summary": {"keyword_count": 0, "tracked_count": 0, "cluster_count": 0, "page_count": 0,
                        "cannibalization_count": 0, "wrong_page_count": 0, "skipped_keywords": []},
            "clusters": [], "issues": [],
        })

    def test_contract_field_names(self):
        self.add_row(ahrefs_units=270, started_at=_now(), completed_at=_now(), tasks={self.wrong["key"]: "kaart-1"})
        data = self.client.get(self.url()).json()
        self.assertEqual(set(data), {
            "status", "error_message", "started_at", "completed_at", "ahrefs_units", "max_units", "gsc_state",
            "gsc_message", "weeks", "summary", "clusters", "issues",
        })
        self.assertEqual((data["status"], data["ahrefs_units"], data["gsc_state"], data["gsc_message"]),
                         ("completed", 270, "ok", None))
        self.assertTrue(data["completed_at"].endswith("+00:00") or data["completed_at"].endswith("Z"))
        self.assertEqual(data["weeks"][0], {"key": WEEKS[0]["key"], "label": WEEKS[0]["label"],
                                            "start": WEEKS[0]["start"]})
        self.assertEqual(data["summary"], {"keyword_count": 4, "tracked_count": 4, "cluster_count": 1,
                                           "page_count": 1, "cannibalization_count": 1, "wrong_page_count": 1,
                                           "skipped_keywords": []})
        cluster = data["clusters"][0]
        self.assertEqual(set(cluster), {"id", "name", "is_rest", "target_url", "pages", "keyword_count",
                                        "volume_total", "impressions_total", "avg_position", "score",
                                        "open_issue_count", "keywords"})
        self.assertEqual((cluster["id"], cluster["name"], cluster["target_url"], cluster["pages"],
                          cluster["keyword_count"], cluster["volume_total"], cluster["impressions_total"],
                          cluster["open_issue_count"]),
                         ("seo-bureau", "SEO bureau", SEO, [SEO], 3, 2300, 0, 2))
        self.assertEqual(set(cluster["keywords"][0]), {"keyword", "keyword_key", "volume", "impressions", "clicks",
                                                       "position", "ranking_url", "target_page", "tracked", "status",
                                                       "competing", "issue_key"})
        self.assertEqual((cluster["keywords"][0]["target_page"], cluster["keywords"][0]["tracked"]), (SEO, True))
        statuses = {k["keyword"]: (k["status"], k["issue_key"]) for k in cluster["keywords"]}
        self.assertEqual(statuses, {"seo bureau": ("ok", None),
                                    "seo uitbesteden": ("wrong_page", self.wrong["key"]),
                                    "seo specialist": ("cannibalization", self.cannibal["key"])})
        competing = next(k["competing"] for k in cluster["keywords"] if k["status"] == "cannibalization")
        self.assertEqual(competing, {"positions": [12, 14],
                                     "urls": ["https://klant.nl/seo", "https://klant.nl/blog/seo-specialist"]})
        rest = data["clusters"][-1]
        self.assertEqual((rest["id"], rest["name"], rest["is_rest"], rest["target_url"]), ("overig", "Overig", True, None))
        self.assertEqual(rest["keywords"][0]["status"], "no_ranking")

        issue = next(i for i in data["issues"] if i["type"] == "cannibalization")
        self.assertEqual(set(issue), {"key", "type", "cluster_id", "keyword", "title", "explanation", "advice", "urls",
                                      "weeks", "resolved", "task_id"})
        self.assertEqual(set(issue["weeks"][0]), {"week_key", "label", "url", "position", "impressions"})
        self.assertEqual(len(issue["weeks"]), 6)
        wrong = next(i for i in data["issues"] if i["type"] == "wrong_page")
        self.assertEqual((wrong["weeks"], wrong["task_id"], wrong["resolved"], wrong["advice"]),
                         ([], "kaart-1", False, None))

    def test_stuck_run_becomes_failed_and_keeps_data(self):
        self.add_row(status="running", updated_at=_now() - timedelta(minutes=16))
        body = self.get()
        self.assertEqual((body.status, body.error_message), ("failed", router_module.MESSAGES["stale"]))
        self.assertEqual(len(body.issues), 2)

    def test_running_shows_previous_data(self):
        self.add_row(status="pending", updated_at=_now() - timedelta(minutes=5))
        body = self.get()
        self.assertEqual(body.status, "pending")
        self.assertEqual(body.summary.cluster_count, 1)

    def test_first_run_pending_is_empty(self):
        self.add_row(status="running", data=None)
        body = self.get()
        self.assertEqual((body.status, body.clusters, body.ahrefs_units, body.gsc_state), ("running", [], None, None))

    def test_invalid_data_shows_nothing(self):
        broken = {"version": 2, "clusters": [{"id": "x", "keywords": [{"keyword": None}]}], "issues": []}
        self.add_row(data=broken)
        with self.assertLogs("app.features.keywords.cluster_mappers", "WARNING"):
            body = self.get()
        self.assertEqual((body.status, body.clusters, body.ahrefs_units), ("completed", [], None))

    def test_old_version_shows_nothing(self):
        # Data van vóór de indeling op onderwerp (SERP-overlap): het scherm vraagt om herberekenen.
        self.add_row(data={**self.raw, "version": 1}, ahrefs_units=270)
        body = self.get()
        self.assertEqual((body.status, body.clusters, body.issues, body.ahrefs_units), ("completed", [], [], None))

    def test_unknown_customer(self):
        self.assert_error(self.client.get(self.url(customer_id="bestaat-niet")), 404,
                          router_module.MESSAGES["customer"])


class StartTest(_Base):
    def test_start_creates_pending_row(self):
        body = self.ok(self.start())
        self.assertEqual(body.status, "pending")
        self.delay.assert_called_once_with(self.customer_id)
        row = self.row()
        self.assertEqual((row.status, row.created_by), ("pending", USER))

    def test_restart_keeps_data_resolved_and_tasks(self):
        self.add_row(status="failed", error_message="Kapot.", resolved=[self.wrong["key"]],
                     tasks={self.cannibal["key"]: "kaart-1"})
        body = self.ok(self.start())
        self.assertEqual((body.status, body.error_message), ("pending", None))
        self.assertEqual(len(body.issues), 2)
        row = self.row()
        self.assertEqual((row.data, row.resolved, row.tasks),
                         (self.raw, [self.wrong["key"]], {self.cannibal["key"]: "kaart-1"}))
        self.delay.assert_called_once()

    def test_409_while_running(self):
        for status in ("pending", "running"):
            with self.subTest(status):
                with self.Session() as db:
                    db.query(Row).delete()
                    db.commit()
                self.add_row(status=status)
                self.assert_error(self.start(), 409, router_module.MESSAGES["running"])
                self.assertEqual(self.row().status, status)
        self.delay.assert_not_called()

    def test_stuck_run_can_be_restarted(self):
        self.add_row(status="running", updated_at=_now() - timedelta(minutes=20))
        self.assertEqual(self.ok(self.start()).status, "pending")
        self.delay.assert_called_once()

    def test_503_without_queue(self):
        self.add_row(status="completed")
        self.delay.side_effect = ConnectionError("redis weg")
        with self.assertLogs(router_module.logger, "ERROR"):
            response = self.start()
        self.assert_error(response, 503, router_module.MESSAGES["not_queued"])
        row = self.row()
        self.assertEqual((row.status, row.error_message), ("failed", router_module.MESSAGES["not_queued"]))
        self.assertEqual(row.data, self.raw)  # het vorige resultaat blijft staan

    def test_503_without_queue_on_first_run(self):
        self.delay.side_effect = ConnectionError("redis weg")
        with self.assertLogs(router_module.logger, "ERROR"):
            self.assert_error(self.start(), 503, router_module.MESSAGES["not_queued"])
        self.assertEqual(self.row().status, "failed")

    def test_unknown_customer(self):
        self.assert_error(self.client.post(self.url("/start", customer_id="bestaat-niet")), 404,
                          router_module.MESSAGES["customer"])


class ResolveTest(_Base):
    def test_unknown_key_or_no_row(self):
        self.assert_error(self.resolve(self.wrong["key"]), 404, router_module.MESSAGES["issue"])
        self.add_row()
        self.assert_error(self.resolve("0123456789abcdef"), 404, router_module.MESSAGES["issue"])
        self.assertIsNone(self.row().resolved)

    def test_resolve_removes_from_counts(self):
        self.add_row()
        before = self.get().clusters[0]
        body = self.ok(self.resolve(self.wrong["key"]))
        self.assertEqual((body.summary.wrong_page_count, body.summary.cannibalization_count), (0, 1))
        issue = next(i for i in body.issues if i.key == self.wrong["key"])
        self.assertTrue(issue.resolved)
        cluster = body.clusters[0]
        self.assertEqual(cluster.open_issue_count, 1)
        self.assertEqual(cluster.score, before.score + 10)
        row = next(k for k in cluster.keywords if k.keyword == "seo uitbesteden")
        self.assertEqual((row.status, row.issue_key), ("ok", None))
        self.assertEqual(self.row().resolved, [self.wrong["key"]])

    def test_resolve_is_idempotent(self):
        self.add_row()
        self.ok(self.resolve(self.cannibal["key"]))
        self.ok(self.resolve(self.wrong["key"]))
        body = self.ok(self.resolve(self.cannibal["key"]))
        self.assertEqual(self.row().resolved, [self.cannibal["key"], self.wrong["key"]])
        self.assertEqual((body.summary.wrong_page_count, body.summary.cannibalization_count), (0, 0))
        row = next(k for k in body.clusters[0].keywords if k.keyword == "seo specialist")
        self.assertEqual((row.status, row.competing), ("ok", None))

    def test_resolved_survives_new_run(self):
        self.add_row()
        self.ok(self.resolve(self.cannibal["key"]))
        self.ok(self.start())
        # De worker schrijft een nieuwe uitkomst met hetzelfde probleem, en één waarbij de
        # kannibalisatie met andere URL's terugkomt.
        with self.Session() as db:
            db.get(Row, self.customer_id).data = raw_data()
            db.commit()
        self.assertEqual(self.get().summary.cannibalization_count, 0)
        with self.Session() as db:
            row = db.get(Row, self.customer_id)
            row.status = "completed"
            row.data = raw_data(second="https://klant.nl/andere-pagina")
            db.commit()
        body = self.get()
        self.assertEqual(body.summary.cannibalization_count, 1)
        self.assertEqual(self.row().resolved, [self.cannibal["key"]])

    def test_unknown_customer(self):
        self.assert_error(self.client.post(self.url(f"/issues/{self.wrong['key']}/resolve", customer_id="x")), 404,
                          router_module.MESSAGES["customer"])


class TaskTest(_Base):
    def test_unknown_key(self):
        self.add_row()
        self.assert_error(self.task("0123456789abcdef"), 404, router_module.MESSAGES["issue"])
        self.assertEqual(self.cards(), [])

    def test_creates_card_once(self):
        self.add_row()
        body = self.ok(self.task(self.cannibal["key"]))
        cards = self.cards()
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertEqual((card.customer_website_id, card.kind, card.source, card.created_by, card.title),
                         (self.customer_id, "content", "manual", USER, self.cannibal["title"]))
        # Komt binnen als kans op de werkvoorraad.
        self.assertEqual(card.status, "kans")
        self.assertEqual(card.note, task_note(self.cannibal))
        issue = next(i for i in body.issues if i.key == self.cannibal["key"])
        self.assertEqual(issue.task_id, card.id)
        self.assertEqual(self.row().tasks, {self.cannibal["key"]: card.id})

        # Tweede keer: geen nieuwe kaart.
        again = self.ok(self.task(self.cannibal["key"]))
        self.assertEqual(len(self.cards()), 1)
        self.assertEqual(next(i for i in again.issues if i.key == self.cannibal["key"]).task_id, card.id)

        # Een tweede probleem krijgt een eigen kaart; de eerste blijft bewaard.
        self.ok(self.task(self.wrong["key"]))
        self.assertEqual(len(self.cards()), 2)
        self.assertEqual(set(self.row().tasks), {self.cannibal["key"], self.wrong["key"]})

    def test_removed_card_gets_new_task(self):
        self.add_row(tasks={self.wrong["key"]: "bestaat-niet"})
        body = self.ok(self.task(self.wrong["key"]))
        card = self.cards()[0]
        self.assertEqual(next(i for i in body.issues if i.key == self.wrong["key"]).task_id, card.id)
        with self.Session() as db:
            db.get(WorkItem, card.id).status = "removed"
            db.commit()
        self.ok(self.task(self.wrong["key"]))
        self.assertEqual(len(self.cards()), 2)
        self.assertNotEqual(self.row().tasks[self.wrong["key"]], card.id)

    def test_note_and_title(self):
        issue = {"type": "wrong_page", "keyword": "seo", "title": "x" * 400, "explanation": "Uitleg.",
                 "advice": "Doe iets.", "urls": ["https://klant.nl/a", "https://klant.nl/b"]}
        self.assertEqual(len(task_title(issue)), TITLE_MAX)
        self.assertEqual(task_note(issue), "Uitleg.\n\nAdvies: Doe iets.\n\nhttps://klant.nl/a\nhttps://klant.nl/b")
        issue.update(title="  ", advice=None)
        self.assertEqual(task_title(issue), "Verkeerde pagina: “seo”")
        self.assertEqual(task_note(issue), "Uitleg.\n\nhttps://klant.nl/a\nhttps://klant.nl/b")


class MapperTest(unittest.TestCase):
    def test_no_row(self):
        body = to_overview(None)
        self.assertEqual((body.status, body.max_units, body.summary.keyword_count), ("none", settings.ahrefs_clusters_max_units, 0))

    def test_unknown_status_is_failed(self):
        row = Row(customer_website_id="x", status="vreemd", data=None, ahrefs_units=0)
        self.assertEqual(to_overview(row).status, "failed")


if __name__ == "__main__":
    unittest.main()
