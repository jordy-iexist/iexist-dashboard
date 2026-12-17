"""Posities › controles via DataForSEO en Ahrefs (features/rank_tracking) op in-memory SQLite.

DataForSEO, Ahrefs en Celery zijn nep; er gaat niets naar buiten.
"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from celery.exceptions import Retry
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CustomerKeywordPosition, CustomerTrackedKeyword, CustomerWebsite
from app.features.rank_tracking.services import checks
from app.features.rank_tracking.worker import tasks as worker
from app.services import dataforseo
from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import AhrefsResult, AhrefsServiceError

CID = "klant-1"
OTHER = "klant-2"
NOW = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)


def serp(*urls):
    return {"items": [{"type": "organic", "rank_group": n, "url": url} for n, url in enumerate(urls, start=1)]}


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            for cid, domain in ((CID, "klant.nl"), (OTHER, "ander.nl")):
                db.add(CustomerWebsite(id=cid, name=cid, base_url=f"https://www.{domain}/", domain=domain,
                                       created_by="u", created_at=NOW, updated_at=NOW))
            db.commit()
        p = patch.object(worker, "SessionLocal", self.Session)
        p.start()
        self.addCleanup(p.stop)

    def add(self, keyword, tracker="dataforseo", status="active", customer=CID, created=NOW, device="desktop"):
        with self.Session() as db:
            row = CustomerTrackedKeyword(id=f"{customer}-{keyword}-{device}", customer_website_id=customer,
                                         keyword=keyword, keyword_key=keyword, location="Nederland", device=device,
                                         tracker=tracker, status=status, origin="manual", created_at=created,
                                         updated_at=created)
            db.add(row)
            db.commit()
            return row.id

    def positions(self):
        with self.Session() as db:
            return sorted(((p.keyword_key, p.position, p.url, p.tracker, p.source, p.location, p.engine)
                           for p in db.query(CustomerKeywordPosition)), key=str)

    def row(self, kid):
        with self.Session() as db:
            return db.get(CustomerTrackedKeyword, kid)


class OwnPositionTests(unittest.TestCase):
    def test_own_domain_and_subdomain(self):
        result = serp("https://ander.nl/a", "https://blog.klant.nl/b", "https://www.klant.nl/c")
        self.assertEqual(checks.own_position(result, "klant.nl", 100), (2, "https://blog.klant.nl/b"))

    def test_not_found_or_beyond_depth(self):
        self.assertEqual(checks.own_position(serp("https://ander.nl/"), "klant.nl", 100), (None, None))
        self.assertEqual(checks.own_position(serp("https://a.nl/", "https://klant.nl/"), "klant.nl", 1), (None, None))
        self.assertEqual(checks.own_position(None, "klant.nl", 100), (None, None))

    def test_depth_30_ignores_rank_31(self):
        urls = [f"https://ander{n}.nl/" for n in range(30)] + ["https://klant.nl/"]
        self.assertEqual(checks.own_position(serp(*urls), "klant.nl", 30), (None, None))
        self.assertEqual(checks.own_position(serp(*urls), "klant.nl", 100), (31, "https://klant.nl/"))


class DataForSeoTests(_Base):
    def test_post_then_poll_stores_positions(self):
        a, b = self.add("seo bureau"), self.add("linkbuilding")
        ids = {"seo bureau": "t1", "linkbuilding": "t2"}

        def posted(keywords, **kwargs):
            return [dataforseo.PostedTask(k, ids[k], 0.012) for k in keywords]

        with patch.object(dataforseo, "post_tasks", side_effect=posted) as post, \
                patch.object(worker.run_rank_tracking_dataforseo_task, "retry", side_effect=Retry()) as retry:
            with self.assertRaises(Retry):
                worker.run_rank_tracking_dataforseo_task.run(CID, [a, b])
        self.assertEqual(post.call_args.kwargs["depth"], worker.settings.rank_tracking_dataforseo_depth)
        self.assertEqual(post.call_args.kwargs["device"], "desktop")
        kwargs = retry.call_args.kwargs["kwargs"]
        self.assertEqual(sorted(t["task_id"] for t in kwargs["tasks"]), ["t1", "t2"])

        results = {"t1": dataforseo.TaskResult("ready", serp("https://a.nl/", "https://www.klant.nl/seo")),
                   "t2": dataforseo.TaskResult("pending")}
        with patch.object(dataforseo, "get_task", side_effect=lambda tid, client=None: results[tid]), \
                patch.object(worker.run_rank_tracking_dataforseo_task, "retry", side_effect=Retry()) as retry:
            with self.assertRaises(Retry):
                worker.run_rank_tracking_dataforseo_task.run(CID, None, **kwargs)
        self.assertEqual([t["task_id"] for t in retry.call_args.kwargs["kwargs"]["tasks"]], ["t2"])
        self.assertEqual(self.positions(), [
            ("seo bureau", 2, "https://www.klant.nl/seo", "dataforseo", "check", "Netherlands", "Google.nl")])
        self.assertEqual(self.row(a).status, "active")
        self.assertIsNotNone(self.row(a).last_checked_at)

        # Na een uur geeft de taak het op.
        late = {**retry.call_args.kwargs["kwargs"], "posted_at": (datetime.now(timezone.utc)
                                                                  - timedelta(hours=2)).isoformat()}
        with patch.object(dataforseo, "get_task", return_value=dataforseo.TaskResult("pending")):
            outcome = worker.run_rank_tracking_dataforseo_task.run(CID, None, **late)
        self.assertEqual(outcome["failed"], 1)
        self.assertEqual(self.row(b).status, "failed")
        self.assertIn("uur", self.row(b).last_error)

    def test_not_ranked_is_stored_as_none(self):
        kid = self.add("seo bureau")
        with patch.object(dataforseo, "get_task", return_value=dataforseo.TaskResult("ready", serp("https://a.nl/"))):
            worker.run_rank_tracking_dataforseo_task.run(CID, None, tasks=[{"id": kid, "task_id": "t"}],
                                                         posted_at=datetime.now(timezone.utc).isoformat())
        self.assertEqual(self.positions()[0][1], None)

    def test_post_error_marks_failed(self):
        kid = self.add("seo bureau")
        with patch.object(dataforseo, "post_tasks",
                          return_value=[dataforseo.PostedTask("seo bureau", error="Taak niet aangemaakt")]):
            outcome = worker.run_rank_tracking_dataforseo_task.run(CID, [kid])
        self.assertEqual(outcome["failed"], 1)
        self.assertEqual(self.row(kid).status, "failed")

    def test_dispatch_respects_cap(self):
        for n in range(5):
            self.add(f"kw {n}", created=NOW + timedelta(minutes=n))
        for n in range(3):
            self.add(f"ander {n}", customer=OTHER, created=NOW + timedelta(minutes=n))
        self.add("prt-term", tracker="prt")
        self.add("weg", status="removed")
        apply = Mock()
        with patch.object(worker.settings, "rank_tracking_dataforseo_max_keywords", 6), \
                patch.object(worker.settings, "rank_tracking_dataforseo_enabled", True), \
                patch.object(dataforseo, "is_configured", return_value=True), \
                patch.object(worker.run_rank_tracking_dataforseo_task, "apply_async", apply):
            result = worker.run_rank_tracking_dataforseo_dispatch_task.run()
        self.assertTrue(result["capped"])
        self.assertEqual(result["keywords"], 6)
        queued = {call.args[0][0]: call.args[0][1] for call in apply.call_args_list}
        self.assertEqual(sum(len(ids) for ids in queued.values()), 6)
        self.assertNotIn(f"{CID}-prt-term-desktop", sum(queued.values(), []))

    def test_dispatch_disabled_and_not_configured(self):
        with patch.object(worker.settings, "rank_tracking_dataforseo_enabled", False):
            self.assertEqual(worker.run_rank_tracking_dataforseo_dispatch_task.run()["state"], "disabled")
        with patch.object(dataforseo, "is_configured", return_value=False):
            self.assertEqual(worker.run_rank_tracking_dataforseo_dispatch_task.run()["state"], "not_configured")

    def test_cap_per_single_check(self):
        ids = [self.add(f"kw {n}", created=NOW + timedelta(minutes=n)) for n in range(4)]
        post = Mock(return_value=[])
        with patch.object(worker.settings, "rank_tracking_dataforseo_max_keywords", 2), \
                patch.object(dataforseo, "post_tasks", post):
            worker.run_rank_tracking_dataforseo_task.run(CID, ids)
        self.assertEqual(post.call_args.args[0], ["kw 0", "kw 1"])


class AhrefsTests(_Base):
    def test_check_stores_found_and_missing(self):
        a, b = self.add("seo bureau", tracker="ahrefs"), self.add("linkbuilding", tracker="ahrefs")
        answer = AhrefsResult(rows=[{"keyword": "SEO bureau", "best_position": 7,
                                     "best_position_url": "https://klant.nl/seo"}], units=50)
        with patch.object(ahrefs, "top10_keywords", return_value=answer) as call:
            result = worker.run_rank_tracking_ahrefs_task.run(CID, [a, b])
        self.assertEqual(call.call_args.kwargs["max_position"], None)
        self.assertEqual(sorted(call.call_args.kwargs["keywords"]), ["linkbuilding", "seo bureau"])
        self.assertEqual((result["units"], result["stored"]), (50, 2))
        self.assertEqual(self.positions(), [
            ("linkbuilding", None, None, "ahrefs", "check", "Netherlands", "Google.nl"),
            ("seo bureau", 7, "https://klant.nl/seo", "ahrefs", "check", "Netherlands", "Google.nl")])

    def test_unit_cap_skips_the_rest(self):
        for n in range(200):
            self.add(f"kw {n:03d}", tracker="ahrefs", created=NOW + timedelta(seconds=n))
        with self.Session() as db:
            rows = checks.due_rows(db, "ahrefs", customer_id=CID)
            customer = db.get(CustomerWebsite, CID)
            with patch.object(ahrefs, "top10_keywords", return_value=AhrefsResult(rows=[], units=450)) as call:
                outcome = checks.check_ahrefs(db, customer, rows, budget=500)
        self.assertEqual(call.call_count, 1)  # 150 × 3 = 450; de tweede aanvraag (50) past niet meer
        self.assertEqual((outcome.units, outcome.stored, outcome.skipped), (450, 150, 50))

    def test_dispatch_shares_budget(self):
        self.add("a", tracker="ahrefs")
        self.add("b", tracker="ahrefs", customer=OTHER)
        with patch.object(worker.settings, "rank_tracking_ahrefs_max_units", 60), \
                patch.object(ahrefs, "is_configured", return_value=True), \
                patch.object(ahrefs, "top10_keywords", return_value=AhrefsResult(rows=[], units=50)) as call:
            result = worker.run_rank_tracking_ahrefs_dispatch_task.run()
        self.assertEqual(call.call_count, 1)
        self.assertEqual((result["units"], result["skipped"]), (50, 1))

    def test_non_fatal_error_marks_failed(self):
        kid = self.add("seo bureau", tracker="ahrefs")
        with patch.object(ahrefs, "top10_keywords", side_effect=AhrefsServiceError("kapot", code="ahrefs_error")):
            worker.run_rank_tracking_ahrefs_task.run(CID, [kid])
        self.assertEqual(self.row(kid).status, "failed")
        self.assertIn("kapot", self.row(kid).last_error)


if __name__ == "__main__":
    unittest.main()
