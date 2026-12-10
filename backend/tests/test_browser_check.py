"""Browsercontrole na de nulmeting: service (zonder browser), taak in stukken en het endpoint.

Geen echte browser en geen netwerk: de taak krijgt een nagebootste sessie, en de database is
SQLite in het geheugen met alleen de benodigde tabellen.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.dependencies import require_user_id
from app.db.models import CustomerWebsite, LaunchScan, LaunchScanIssue, LaunchScanPage
from app.db.session import get_db
from app.features.launch_checklist.router import router
from app.features.launch_checklist.services import issues as _issues_module
from app.features.launch_checklist.services import rules_rendered
from app.features.launch_checklist.services.browser_render import (
    MAX_ITEMS,
    VIEWPORT,
    _Collector,
    blocked_request,
    count_internal_links,
    failure_result,
    mobile_user_agent,
    navigation_error,
    request_kind,
    summarize,
)
from app.features.launch_checklist.services.quarterly_compare import is_compared_type
from app.features.launch_checklist.worker import browser_check
from app.features.launch_checklist.worker.browser_check import (
    MAX_FAILURES_IN_ROW,
    is_active,
    prepare_browser_check,
    public_state,
    queue_after_nulmeting,
    run_browser_check,
    selected_pages,
    start_browser_check,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
BASE = "https://www.klant.nl/"
CUSTOMER = "klant-1"
RENDERED_TYPES = {
    "rendered_test_a": {"label": "Test A", "category": "techniek"},
    "rendered_test_b": {"label": "Test B", "category": "on-page"},
}


# --- service: zuivere delen ----------------------------------------------------------


class SummarizeTest(unittest.TestCase):
    def raw(self, **overrides):
        data = {
            "title": "  Welkom   bij de klant ",
            "h1": ["Kop " + "x" * 300, "", "Twee", "Drie", "Vier", "Vijf", "Zes"],
            "h1_count": 7,
            "canonical": "https://www.klant.nl/",
            "meta_robots": "index, follow",
            "word_count": 512,
            "links": [
                "/over-ons/", "/over-ons/#team", "https://www.klant.nl/over-ons/", "https://shop.klant.nl/",
                "https://elders.nl/", "mailto:info@klant.nl", "#top", "tel:0101234567", "/contact",
            ],
            "background_images": [{"url": f"https://www.klant.nl/bg{i}.jpg", "selector": "div.hero"} for i in range(15)]
            + [{"selector": "zonder url"}],
            "text_chars": 1000,
            "small_text_chars": 250,
            "small_tap_targets": [f"link {i}" for i in range(14)],
            "small_tap_target_count": 14,
            "tap_target_count": 60,
            "scroll_width": 980,
        }
        data.update(overrides)
        return data

    def test_contract_keys_and_values(self):
        result = summarize(
            self.raw(), status=200, final_url="https://www.klant.nl/", console_errors=["fout"],
            console_error_count=1, failed_requests=[], failed_request_count=0,
        )
        self.assertEqual(set(result), {
            "status", "final_url", "error", "title", "h1", "h1_count", "canonical", "meta_robots", "word_count",
            "internal_links", "console_error_count", "console_errors", "failed_request_count", "failed_requests",
            "background_images", "small_text_share", "small_tap_targets", "small_tap_target_count",
            "tap_target_count", "scroll_width", "viewport_width",
        })
        self.assertIsNone(result["error"])
        self.assertEqual(result["title"], "Welkom bij de klant")
        self.assertEqual(len(result["h1"]), 5)
        self.assertEqual(len(result["h1"][0]), 200)
        self.assertNotIn("", result["h1"])
        self.assertEqual(result["h1_count"], 7)
        # /over-ons/ (3 schrijfwijzen), shop.klant.nl (zelfde domein, zoals de crawl) en /contact.
        self.assertEqual(result["internal_links"], 3)
        self.assertEqual(result["small_text_share"], 0.25)
        self.assertEqual(result["scroll_width"], 980)
        self.assertEqual(result["viewport_width"], VIEWPORT["width"])

    def test_lists_are_capped_and_counts_kept(self):
        errors = [f"Uncaught TypeError {i} " + "y" * 500 for i in range(25)]
        failed = [{"url": f"https://cdn.nl/{i}.js", "kind": "script", "status": 404, "reason": "Not Found"}
                  for i in range(12)]
        result = summarize(
            self.raw(), status=200, final_url=BASE, console_errors=errors, console_error_count=25,
            failed_requests=failed, failed_request_count=12,
        )
        self.assertEqual(len(result["console_errors"]), MAX_ITEMS)
        self.assertTrue(all(len(e) <= 300 for e in result["console_errors"]))
        self.assertEqual(result["console_error_count"], 25)
        self.assertEqual(len(result["failed_requests"]), MAX_ITEMS)
        self.assertEqual(result["failed_request_count"], 12)
        self.assertEqual(result["failed_requests"][0], {
            "url": "https://cdn.nl/0.js", "kind": "script", "status": 404, "reason": "Not Found"})
        self.assertEqual(len(result["background_images"]), MAX_ITEMS)
        self.assertEqual(len(result["small_tap_targets"]), MAX_ITEMS)
        self.assertEqual(result["small_tap_target_count"], 14)

    def test_odd_input_becomes_contract_defaults(self):
        result = summarize(
            None, status=200, final_url=None, console_errors=[], console_error_count=0,
            failed_requests=[{"url": "https://x.nl/a", "kind": "weird", "status": "500"}], failed_request_count=1,
        )
        self.assertEqual(result["h1"], [])
        self.assertEqual(result["h1_count"], 0)
        self.assertEqual(result["word_count"], 0)
        self.assertEqual(result["internal_links"], 0)
        self.assertEqual(result["small_text_share"], 0.0)
        self.assertIsNone(result["title"])
        self.assertEqual(result["failed_requests"][0]["kind"], "other")
        self.assertIsNone(result["failed_requests"][0]["status"])

    def test_failure_result_has_only_status_and_error(self):
        self.assertEqual(failure_result(403, "De server gaf status 403."), {"status": 403, "error": "De server gaf status 403."})

    def test_internal_links_ignore_other_domains(self):
        self.assertEqual(count_internal_links(["https://elders.nl/", "/a", "/a/", "/b?x=1"], BASE), 2)
        self.assertEqual(count_internal_links("geen lijst", BASE), 0)


class BlockingTest(unittest.TestCase):
    def test_analytics_and_ads_are_blocked(self):
        for url in (
            "https://www.googletagmanager.com/gtm.js?id=GTM-1",
            "https://www.google-analytics.com/g/collect?v=2",
            "https://region1.analytics.google.com/g/collect",
            "https://connect.facebook.net/en_US/fbevents.js",
            "https://www.facebook.com/tr/?id=1&ev=PageView",
            "https://static.hotjar.com/c/hotjar-1.js",
            "https://www.clarity.ms/tag/abc",
            "https://stats.g.doubleclick.net/j/collect",
        ):
            self.assertTrue(blocked_request(url, "script"), url)

    def test_media_is_blocked_on_any_host(self):
        self.assertTrue(blocked_request("https://www.klant.nl/video.mp4", "media"))
        self.assertTrue(blocked_request("https://www.klant.nl/subs.vtt", "texttrack"))

    def test_normal_requests_pass(self):
        for url, kind in (
            ("https://www.klant.nl/app.js", "script"),
            ("https://www.facebook.com/klant/posts/1", "document"),
            ("https://fonts.googleapis.com/css2?family=Inter", "stylesheet"),
            ("https://www.google.com/maps/embed?pb=1", "document"),
            ("https://notgoogle-analytics.com/x.js", "script"),
            ("data:image/png;base64,AAAA", "image"),
        ):
            self.assertFalse(blocked_request(url, kind), url)

    def test_request_kind(self):
        self.assertEqual(request_kind("fetch"), "xhr")
        self.assertEqual(request_kind("xhr"), "xhr")
        self.assertEqual(request_kind("stylesheet"), "stylesheet")
        self.assertEqual(request_kind("manifest"), "other")
        self.assertEqual(request_kind(None), "other")

    def test_navigation_error(self):
        self.assertEqual(navigation_error("page.goto: net::ERR_NAME_NOT_RESOLVED at https://x"), "Domeinnaam niet gevonden.")
        self.assertIn("ERR_CERT_DATE_INVALID", navigation_error("net::ERR_CERT_DATE_INVALID"))
        self.assertEqual(navigation_error("iets anders"), "Laden mislukt.")

    def test_mobile_user_agent(self):
        ua = mobile_user_agent("131.0.6778.33")
        self.assertIn("Mobile Safari", ua)
        self.assertIn("Chrome/131.0.6778.33", ua)
        self.assertIn("iExistLaunchScan", ua)


class CollectorTest(unittest.TestCase):
    def request(self, url, resource_type="script", failure=None, navigation=False, frame="main"):
        return SimpleNamespace(url=url, resource_type=resource_type, failure=failure,
                               is_navigation_request=lambda: navigation, frame=frame)

    def test_blocked_and_aborted_requests_do_not_count(self):
        c = _Collector(main_frame="main")
        c.blocked.add("https://www.googletagmanager.com/gtm.js")
        c.on_request_failed(self.request("https://www.googletagmanager.com/gtm.js", failure="net::ERR_FAILED"))
        c.on_request_failed(self.request("https://cdn.nl/a.js", failure="net::ERR_ABORTED"))
        c.on_request_failed(self.request("https://cdn.nl/b.js", failure="net::ERR_BLOCKED_BY_CLIENT"))
        c.on_request_failed(self.request("https://cdn.nl/c.js", failure="net::ERR_CONNECTION_REFUSED"))
        self.assertEqual([r["url"] for r in c.failed_requests], ["https://cdn.nl/c.js"])

    def test_error_responses_count_once_and_document_is_kept_apart(self):
        c = _Collector(main_frame="main")
        doc = SimpleNamespace(url=BASE, status=200, status_text="OK",
                              request=self.request(BASE, "document", navigation=True))
        img = SimpleNamespace(url="https://www.klant.nl/x.png", status=404, status_text="Not Found",
                              request=self.request("https://www.klant.nl/x.png", "image"))
        c.on_response(doc)
        c.on_response(img)
        c.on_response(img)
        self.assertIs(c.document_response, doc)
        self.assertEqual(c.failed_requests, [{"url": "https://www.klant.nl/x.png", "kind": "image",
                                              "status": 404, "reason": "Not Found"}])

    def test_console_errors_skip_blocked_and_stop_after_measuring(self):
        c = _Collector(main_frame="main")
        c.blocked.add("https://www.google-analytics.com/analytics.js")
        c.on_console(SimpleNamespace(type="error", text="boem", location={"url": BASE}))
        c.on_console(SimpleNamespace(type="warning", text="let op", location={}))
        c.on_console(SimpleNamespace(type="error", text="Failed to load resource",
                                     location={"url": "https://www.google-analytics.com/analytics.js"}))
        c.on_page_error(SimpleNamespace(name="TypeError", message="x is undefined"))
        c.active = False
        c.on_console(SimpleNamespace(type="error", text="na het meten", location={}))
        self.assertEqual(c.console_errors, ["boem", "TypeError: x is undefined"])
        self.assertEqual(c.console_error_count, 2)


# --- de taak ---------------------------------------------------------------------------


class FakeSession:
    """Nagebootste RenderSession: `results` per URL (dict of functie), anders een geslaagde meting."""

    instances: list["FakeSession"] = []

    def __init__(self, results=None, start_error=None):
        self.results = results or {}
        self.start_error = start_error
        self.rendered: list[str] = []
        self.closed = False
        FakeSession.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def render(self, url):
        self.rendered.append(url)
        value = self.results.get(url) if isinstance(self.results, dict) else self.results(url)
        if isinstance(value, Exception):
            raise value
        return value or {"status": 200, "final_url": url, "error": None, "word_count": 100}


class TaskTestBase(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, NOW.isoformat))
        for model in (CustomerWebsite, LaunchScan, LaunchScanPage, LaunchScanIssue):
            model.__table__.create(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.addCleanup(self.db.close)
        for target, value in (
            (patch.object(browser_check, "SessionLocal", self.Session), None),
            (patch.object(settings, "launch_scan_browser_chunk", 2), None),
            (patch.object(settings, "launch_scan_browser_max_pages", 2000), None),
            (patch.object(settings, "launch_scan_browser_check_enabled", True), None),
            (patch.object(rules_rendered, "TYPES", RENDERED_TYPES), None),
        ):
            target.start()
            self.addCleanup(target.stop)
        self.generated: list[dict] = []
        gen = patch.object(rules_rendered, "generate_rendered_issues", side_effect=lambda pages: list(self.generated))
        self.generate = gen.start()
        self.addCleanup(gen.stop)
        self.queued: list[tuple] = []
        FakeSession.instances = []
        self.scan = self.add_scan()

    def add_scan(self, *, status="completed", phase=1, created=NOW, browser_check_state=None):
        scan = LaunchScan(
            id=str(uuid.uuid4()), customer_website_id=CUSTOMER, phase=phase, status=status, base_url=BASE,
            total_urls=0, inventoried_urls=0, failed_urls=0, max_pages=500, vitals_max_pages=0, vitals_total=0,
            vitals_measured=0, created_by="user-1", created_at=created, updated_at=created,
            summary_stats={"ruleset": 7, "pages_by_type": {"home": 1}}, browser_check=browser_check_state,
        )
        self.db.add(scan)
        self.db.commit()
        return scan

    def add_page(self, path, *, scan=None, indexable=True, status=200, redirect=None, content_type="text/html", facts=None):
        page = LaunchScanPage(
            id=str(uuid.uuid4()), scan_id=(scan or self.scan).id, url=f"https://www.klant.nl{path}", path=path,
            in_sitemap=True, status_code=status, indexable=indexable, redirect_chain=redirect,
            content_type=content_type, facts=facts if facts is not None else {"heading_levels": [1]},
        )
        self.db.add(page)
        self.db.commit()
        return page

    def add_issue(self, issue_type, url, *, scan=None, status="open", item_id=None, title=None):
        issue = LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=(scan or self.scan).id, issue_type=issue_type, category="techniek",
            severity="middel", title=title or issue_type, description="oud", url=url, status=status,
            external_provider="monday" if item_id else None, external_item_id=item_id,
            fix_prompt="prompt" if item_id or status != "open" else None, created_at=NOW, updated_at=NOW,
        )
        self.db.add(issue)
        self.db.commit()
        return issue

    def enqueue(self, scan_id, offset, run_id):
        self.queued.append((scan_id, offset, run_id))

    def start(self):
        return start_browser_check(self.db, self.scan, enqueue=self.enqueue)

    def run_all(self, factory=None, limit=50):
        """Voer de ingeplande stukken uit tot er niets meer klaarstaat; geeft de uitkomsten."""
        outcomes = []
        while self.queued and limit:
            limit -= 1
            scan_id, offset, run_id = self.queued.pop(0)
            outcomes.append(run_browser_check(
                scan_id, offset, run_id, session_factory=factory or FakeSession, enqueue=self.enqueue))
        return outcomes

    def state(self):
        self.db.expire_all()
        return self.db.get(LaunchScan, self.scan.id).browser_check

    def page(self, page):
        self.db.expire_all()
        return self.db.get(LaunchScanPage, page.id)

    def issue_rows(self):
        self.db.expire_all()
        return self.db.query(LaunchScanIssue).filter(LaunchScanIssue.scan_id == self.scan.id).all()


class SelectionTest(TaskTestBase):
    def test_only_indexable_html_200_in_fixed_order(self):
        deep = self.add_page("/diensten/a/b/")
        home = self.add_page("/")
        about = self.add_page("/over-ons/")
        self.add_page("/noindex/", indexable=False)
        self.add_page("/oud/", redirect=[{"url": "x", "status": 301}])
        self.add_page("/weg/", status=404)
        self.add_page("/bestand.pdf", content_type="application/pdf")
        pages = self.db.query(LaunchScanPage).all()
        self.assertEqual([p.id for p in selected_pages(pages, BASE, 10)], [home.id, about.id, deep.id])
        self.assertEqual([p.id for p in selected_pages(pages, BASE, 2)], [home.id, about.id])


class ChunkTest(TaskTestBase):
    def setUp(self):
        super().setUp()
        self.pages = [self.add_page(p) for p in ("/", "/a/", "/b/", "/c/", "/d/")]

    def test_progress_per_chunk_and_rescheduling_with_offset(self):
        state = self.start()
        self.assertEqual(public_state(state)["status"], "pending")
        self.assertEqual(state["total"], 5)
        self.assertEqual(self.queued, [(self.scan.id, 0, state["run_id"])])

        scan_id, offset, run_id = self.queued.pop(0)
        self.assertEqual(run_browser_check(scan_id, offset, run_id, session_factory=FakeSession,
                                           enqueue=self.enqueue), "next")
        self.assertEqual(self.queued, [(self.scan.id, 2, run_id)])
        mid = self.state()
        self.assertEqual((mid["status"], mid["done"], mid["total"]), ("running", 2, 5))
        self.assertIsNotNone(mid["started_at"])
        self.assertIsNone(mid["finished_at"])
        self.assertEqual(FakeSession.instances[0].rendered, [self.pages[0].url, self.pages[1].url])
        self.assertTrue(FakeSession.instances[0].closed)

        self.assertEqual(self.run_all(), ["next", "completed"])
        done = self.state()
        self.assertEqual((done["status"], done["done"], done["failed_pages"]), ("completed", 5, 0))
        self.assertIsNotNone(done["finished_at"])
        self.assertEqual(len(FakeSession.instances), 3)  # één browser per stuk
        for page in self.pages:
            facts = self.page(page).facts
            self.assertEqual(facts["rendered"]["final_url"], page.url)
            self.assertEqual(facts["heading_levels"], [1])  # bestaande facts blijven staan
        self.generate.assert_called_once()

    def test_single_failed_page_is_stored_and_counted(self):
        self.start()
        failing = {self.pages[2].url: failure_result(None, "De pagina laadde niet binnen 15 seconden.")}
        self.run_all(lambda: FakeSession(failing))
        state = self.state()
        self.assertEqual((state["status"], state["failed_pages"]), ("completed", 1))
        self.assertEqual(self.page(self.pages[2]).facts["rendered"],
                         {"status": None, "error": "De pagina laadde niet binnen 15 seconden."})

    def test_render_exception_becomes_failed_page(self):
        self.start()
        self.run_all(lambda: FakeSession({self.pages[1].url: RuntimeError("kapot")}))
        self.assertEqual(self.state()["failed_pages"], 1)
        self.assertEqual(self.page(self.pages[1]).facts["rendered"]["error"], "Laden mislukt (RuntimeError).")

    def test_browser_that_does_not_start_fails_the_check(self):
        self.start()
        self.assertEqual(self.run_all(lambda: FakeSession(start_error="De browser kon niet starten (Error).")),
                         ["failed"])
        state = self.state()
        self.assertEqual(state["status"], "failed")
        self.assertIn("browser kon niet starten", state["error"])
        self.assertIsNotNone(state["finished_at"])
        self.assertNotIn("rendered", self.page(self.pages[0]).facts)
        self.generate.assert_not_called()

    def test_superseded_run_stops_without_writing(self):
        old = self.start()
        new = start_browser_check(self.db, self.scan, enqueue=self.enqueue)
        self.assertNotEqual(old["run_id"], new["run_id"])
        outcome = run_browser_check(self.scan.id, 0, old["run_id"], session_factory=FakeSession, enqueue=self.enqueue)
        self.assertEqual(outcome, "stopped")
        self.assertEqual(FakeSession.instances, [])
        self.assertEqual(self.state()["status"], "pending")

    def test_deleted_or_canceled_scan_stops(self):
        state = self.start()
        self.db.query(LaunchScan).filter(LaunchScan.id == self.scan.id).update({"status": "canceled"})
        self.db.commit()
        self.assertEqual(run_browser_check(self.scan.id, 0, state["run_id"], session_factory=FakeSession,
                                           enqueue=self.enqueue), "stopped")

    def test_failing_enqueue_marks_failed(self):
        state = self.start()

        def broken(*_args):
            raise ConnectionError("redis weg")

        self.assertEqual(run_browser_check(self.scan.id, 0, state["run_id"], session_factory=FakeSession,
                                           enqueue=broken), "failed")
        self.assertEqual(self.state()["error"], browser_check.MSG_QUEUE)
        self.assertEqual(self.state()["done"], 2)  # wat al gemeten is, blijft


class FailureStreakTest(TaskTestBase):
    def test_ten_failures_in_a_row_across_chunks(self):
        good = self.add_page("/")
        bad = [self.add_page(f"/kapot-{i:02d}/") for i in range(12)]
        with patch.object(settings, "launch_scan_browser_chunk", 4):
            self.start()
            failing = {p.url: failure_result(503, "De server gaf status 503.") for p in bad}
            outcomes = self.run_all(lambda: FakeSession(failing))
        self.assertEqual(outcomes, ["next", "next", "failed"])
        state = self.state()
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["failed_pages"], MAX_FAILURES_IN_ROW)
        self.assertEqual(state["done"], 11)
        self.assertIn(f"{MAX_FAILURES_IN_ROW} pagina's op rij", state["error"])
        self.assertIn("503", state["error"])
        self.assertIn("rendered", self.page(good).facts)  # al gemeten: blijft staan
        self.assertNotIn("rendered", self.page(bad[-1]).facts)
        self.generate.assert_not_called()

    def test_a_success_resets_the_streak(self):
        pages = [self.add_page(f"/p-{i:02d}/") for i in range(14)]
        self.start()
        failing = {p.url: failure_result(None, "time-out") for i, p in enumerate(pages) if i != 7}
        self.run_all(lambda: FakeSession(failing))
        state = self.state()
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["failed_pages"], 13)


class ReplaceIssuesTest(TaskTestBase):
    def setUp(self):
        super().setUp()
        self.pages = [self.add_page(p) for p in ("/", "/a/", "/b/")]
        self.url = {p.path: p.url for p in self.pages}

    def new_issue(self, issue_type, path, severity="hoog", title="nieuw"):
        page = next(p for p in self.pages if p.path == path)
        return {"issue_type": issue_type, "category": RENDERED_TYPES[issue_type]["category"], "severity": severity,
                "page_id": page.id, "url": page.url, "title": title, "description": "nieuw",
                "recommendation": "doe iets", "details": {"x": 1}}

    def test_replace_keeps_state_drops_gone_and_leaves_others(self):
        ignored = self.add_issue("rendered_test_a", self.url["/"], status="genegeerd")
        solved = self.add_issue("rendered_test_a", self.url["/a/"], status="opgelost")
        gone_id = self.add_issue("rendered_test_a", self.url["/b/"]).id
        gone_linked = self.add_issue("rendered_test_b", self.url["/b/"], status="doorgezet", item_id="77")
        other = self.add_issue("title_missing", self.url["/a/"], status="genegeerd")
        self.generated = [
            self.new_issue("rendered_test_a", "/"),
            self.new_issue("rendered_test_a", "/a/"),
            self.new_issue("rendered_test_b", "/"),
            {**self.new_issue("rendered_test_b", "/a/"), "issue_type": "niet_van_de_browser"},
        ]
        self.start()
        self.run_all()
        rows = {(r.issue_type, r.url): r for r in self.issue_rows()}

        kept = rows[("rendered_test_a", self.url["/"])]
        self.assertEqual(kept.id, ignored.id)
        self.assertEqual(kept.status, "genegeerd")
        self.assertEqual(kept.fix_prompt, "prompt")
        self.assertEqual((kept.severity, kept.title, kept.details), ("hoog", "nieuw", {"x": 1}))
        # 'opgelost' zonder koppeling en opnieuw gevonden: weer open (regel van issue_state).
        self.assertEqual(rows[("rendered_test_a", self.url["/a/"])].id, solved.id)
        self.assertEqual(rows[("rendered_test_a", self.url["/a/"])].status, "open")
        self.assertNotIn(("rendered_test_a", self.url["/b/"]), rows)
        self.assertIsNone(self.db.get(LaunchScanIssue, gone_id))
        # Met Monday-koppeling blijft een verdwenen punt staan als 'opgelost'.
        self.assertEqual(rows[("rendered_test_b", self.url["/b/"])].id, gone_linked.id)
        self.assertEqual(rows[("rendered_test_b", self.url["/b/"])].status, "opgelost")
        self.assertEqual(rows[("rendered_test_b", self.url["/"])].status, "open")
        # Andere types: onaangeroerd; een type buiten TYPES uit de regels wordt niet opgeslagen.
        self.assertEqual(rows[("title_missing", self.url["/a/"])].id, other.id)
        self.assertEqual(rows[("title_missing", self.url["/a/"])].status, "genegeerd")
        self.assertEqual(rows[("title_missing", self.url["/a/"])].description, "oud")
        self.assertNotIn(("niet_van_de_browser", self.url["/a/"]), rows)

        self.db.expire_all()
        stats = self.db.get(LaunchScan, self.scan.id).summary_stats
        self.assertEqual(stats["issues"]["total"], 4)  # title_missing + 3 nieuwe
        self.assertEqual(stats["issues"]["by_type"], {"rendered_test_a": 2, "rendered_test_b": 1, "title_missing": 1})
        self.assertEqual(stats["pages_by_type"], {"home": 1})  # andere sleutels blijven

    def sitewide(self, title):
        return {"issue_type": "rendered_test_b", "category": "on-page", "severity": "laag", "page_id": None,
                "url": None, "title": title, "description": "sitebreed", "recommendation": "", "details": None}

    def test_sitewide_issues_of_one_type_are_kept_apart_by_title(self):
        first = self.add_issue("rendered_test_b", None, status="genegeerd", title="Fout 1")
        self.add_issue("rendered_test_b", None, title="Fout weg")
        self.generated = [self.sitewide("Fout 1"), self.sitewide("Fout 2"), self.sitewide("Fout 2")]
        self.start()
        self.run_all()
        rows = [r for r in self.issue_rows() if r.issue_type == "rendered_test_b"]
        self.assertEqual(len(rows), 3)  # evenveel als de regels teruggeven
        by_title = sorted((r.title, r.status) for r in rows)
        self.assertEqual(by_title, [("Fout 1", "genegeerd"), ("Fout 2", "open"), ("Fout 2", "open")])
        self.assertIn(first.id, {r.id for r in rows})

    def test_superseded_nulmeting_issues_are_removed_when_untriaged(self):
        open_general_id = self.add_issue("raw_general", self.url["/"]).id
        ignored_general = self.add_issue("raw_general", self.url["/a/"], status="genegeerd")
        other_page = self.add_issue("raw_general", self.url["/b/"])
        self.generated = [self.new_issue("rendered_test_a", "/"), self.new_issue("rendered_test_a", "/a/")]
        with patch.dict(_issues_module.SUPERSEDES, {"rendered_test_a": ("raw_general",)}):
            self.start()
            self.run_all()
        ids = {r.id for r in self.issue_rows()}
        self.assertNotIn(open_general_id, ids)
        self.assertIn(ignored_general.id, ids)  # met triage: blijft staan
        self.assertIn(other_page.id, ids)  # geen specifieker punt op die pagina
        self.db.expire_all()
        self.assertEqual(self.db.get(LaunchScan, self.scan.id).summary_stats["issues"]["by_type"],
                         {"rendered_test_a": 2, "raw_general": 2})

    def test_new_issue_takes_triage_from_previous_scan(self):
        previous = self.add_scan(created=NOW - timedelta(days=30))
        self.add_issue("rendered_test_b", self.url["/"], scan=previous, status="genegeerd")
        self.generated = [self.new_issue("rendered_test_b", "/")]
        self.start()
        self.run_all()
        (row,) = [r for r in self.issue_rows() if r.issue_type == "rendered_test_b"]
        self.assertEqual(row.status, "genegeerd")

    def test_restart_is_idempotent_and_overwrites(self):
        self.generated = [self.new_issue("rendered_test_a", "/")]
        self.start()
        self.run_all(lambda: FakeSession(lambda url: {"status": 200, "error": None, "word_count": 1}))
        first = self.issue_rows()
        self.assertEqual(len(first), 1)

        self.assertEqual(public_state(self.start())["done"], 0)
        restarted = self.state()
        self.assertEqual((restarted["status"], restarted["done"], restarted["started_at"]), ("pending", 0, None))
        self.run_all(lambda: FakeSession(lambda url: {"status": 200, "error": None, "word_count": 2}))
        state = self.state()
        self.assertEqual((state["status"], state["done"], state["failed_pages"]), ("completed", 3, 0))
        rows = self.issue_rows()
        self.assertEqual([r.id for r in rows], [first[0].id])
        for page in self.pages:
            self.assertEqual(self.page(page).facts["rendered"]["word_count"], 2)

    def test_restart_removes_rendered_from_pages_outside_selection(self):
        noindex = self.add_page("/noindex/", indexable=False, facts={"rendered": {"status": 200, "error": None}})
        self.start()
        self.run_all()
        self.assertNotIn("rendered", self.page(noindex).facts)


class PrepareTest(TaskTestBase):
    def test_disabled_is_skipped(self):
        self.add_page("/")
        with patch.object(settings, "launch_scan_browser_check_enabled", False):
            state = self.start()
        self.assertEqual(public_state(state)["status"], "skipped")
        self.assertEqual(self.queued, [])
        self.assertEqual(self.state()["status"], "skipped")

    def test_no_pages_is_skipped(self):
        self.assertEqual(self.start()["status"], "skipped")
        self.assertEqual(self.queued, [])

    def test_max_pages(self):
        for i in range(5):
            self.add_page(f"/p{i}/")
        with patch.object(settings, "launch_scan_browser_max_pages", 3):
            self.assertEqual(self.start()["total"], 3)
            self.run_all()
        self.assertEqual(self.state()["done"], 3)

    def test_after_nulmeting_queue_failure_does_not_raise(self):
        self.add_page("/")
        with patch.object(browser_check, "default_enqueue", side_effect=ConnectionError("redis weg")):
            queue_after_nulmeting(self.scan.id)
        state = self.state()
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["error"], browser_check.MSG_QUEUE)

    def test_after_nulmeting_queues_first_chunk(self):
        self.add_page("/")
        with patch.object(browser_check, "default_enqueue") as enqueue:
            queue_after_nulmeting(self.scan.id)
        enqueue.assert_called_once_with(self.scan.id, 0, self.state()["run_id"])
        self.assertEqual(self.state()["status"], "pending")

    def test_after_nulmeting_never_raises_on_database_error(self):
        with patch.object(browser_check, "SessionLocal", side_effect=RuntimeError("db weg")):
            queue_after_nulmeting(self.scan.id)

    def test_is_active(self):
        recent = (NOW - timedelta(minutes=10)).isoformat()
        old = (NOW - timedelta(hours=2)).isoformat()
        self.assertTrue(is_active({"status": "running", "progress_at": recent}, now=NOW))
        self.assertTrue(is_active({"status": "pending", "progress_at": recent}, now=NOW))
        self.assertFalse(is_active({"status": "running", "progress_at": old}, now=NOW))
        self.assertFalse(is_active({"status": "completed", "progress_at": recent}, now=NOW))
        self.assertFalse(is_active(None, now=NOW))


class QuarterlyCompareTest(unittest.TestCase):
    def test_rendered_types_are_not_compared(self):
        with patch.object(rules_rendered, "TYPES", RENDERED_TYPES):
            self.assertFalse(is_compared_type("rendered_test_a"))
            self.assertTrue(is_compared_type("title_missing"))


# --- het endpoint ------------------------------------------------------------------------


class EndpointTest(TaskTestBase):
    def setUp(self):
        super().setUp()
        self.add_page("/")
        self.add_page("/a/")
        app = FastAPI()
        app.include_router(router)

        def override_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: "user-1"
        self.client = TestClient(app)
        enqueue = patch.object(browser_check, "default_enqueue")
        self.enqueue_mock = enqueue.start()
        self.addCleanup(enqueue.stop)

    def post(self, scan_id=None):
        return self.client.post(f"/api/launch-checklist/scans/{scan_id or self.scan.id}/browser-check")

    def set_state(self, **state):
        self.db.query(LaunchScan).filter(LaunchScan.id == self.scan.id).update({"browser_check": state})
        self.db.commit()

    def test_start_returns_202_with_state(self):
        response = self.post()
        self.assertEqual(response.status_code, 202, response.text)
        body = response.json()
        self.assertEqual(body["browser_check"], {
            "status": "pending", "done": 0, "total": 2, "failed_pages": 0,
            "started_at": None, "finished_at": None, "error": None,
        })
        self.enqueue_mock.assert_called_once()
        self.assertEqual(self.enqueue_mock.call_args.args[:2], (self.scan.id, 0))

    def test_running_check_gives_409(self):
        self.set_state(status="running", done=3, total=10, failed_pages=0, started_at=NOW.isoformat(),
                       finished_at=None, error=None, run_id="r", progress_at=datetime.now(timezone.utc).isoformat())
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.enqueue_mock.assert_not_called()

    def test_stuck_check_may_restart(self):
        stale = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        self.set_state(status="running", done=3, total=10, failed_pages=0, started_at=stale,
                       finished_at=None, error=None, run_id="r", progress_at=stale)
        response = self.post()
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["browser_check"]["done"], 0)

    def test_completed_check_may_restart(self):
        self.set_state(status="completed", done=2, total=2, failed_pages=0, started_at=NOW.isoformat(),
                       finished_at=NOW.isoformat(), error=None)
        self.assertEqual(self.post().status_code, 202)

    def test_unknown_scan_gives_404(self):
        self.assertEqual(self.post(str(uuid.uuid4())).status_code, 404)

    def test_only_completed_phase_1(self):
        geo = self.add_scan(phase=2)
        running = self.add_scan(status="inventory")
        self.assertEqual(self.post(geo.id).status_code, 400)
        self.assertEqual(self.post(running.id).status_code, 400)
        self.enqueue_mock.assert_not_called()

    def test_scan_detail_carries_public_state(self):
        self.set_state(status="running", done=1, total=2, failed_pages=0, started_at=NOW.isoformat(),
                       finished_at=None, error=None, run_id="geheim", progress_at=NOW.isoformat(), fail_streak=0)
        body = self.client.get(f"/api/launch-checklist/scans/{self.scan.id}").json()
        self.assertEqual(body["browser_check"], {
            "status": "running", "done": 1, "total": 2, "failed_pages": 0,
            "started_at": NOW.isoformat(), "finished_at": None, "error": None,
        })
        old = self.add_scan()
        self.assertIsNone(self.client.get(f"/api/launch-checklist/scans/{old.id}").json()["browser_check"])


if __name__ == "__main__":
    unittest.main()
