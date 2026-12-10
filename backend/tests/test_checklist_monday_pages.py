"""Monday: één item per checklistpunt van fase 3 en 4, met de pagina's in de toelichting.

Fase 3 haalt de pagina's uit de regelcontrole per pagina (`LaunchContentPage.checks`) en de
open AI-voorstellen, fase 4 uit de details van het punt. Gecapt op MAX_EVIDENCE met totaal.
De Monday-client is een nep-client (zie test_golive_monday); echte aanroepen falen hard.
"""
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    CustomerCategory,
    CustomerWebsite,
    LaunchChecklistState,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchMondayTopic,
    LaunchScan,
    LaunchScanIssue,
)
from app.features.launch_checklist.services import monday_push
from tests.test_golive_monday import DASHBOARD, NOW, FakeMonday, _result, _scan


def _body_of(fake: FakeMonday, index: int = 0) -> str:
    return fake.updates[fake.items[index]["id"]]


class QuarterlyPagesHtmlTest(unittest.TestCase):
    def test_new_pages_lists_problem_pages_and_broken_pages(self):
        auto = _result("error", "3 nieuwe pagina's", ["niet indexeerbaar (noindex) · https://www.klant.nl/a/"], {
            "new_total": 3,
            "new": [
                {"path": "/a/", "url": "https://www.klant.nl/a/", "result": "error", "problems": ["geeft 404"]},
                {"path": "/b/", "url": "https://www.klant.nl/b/", "result": "warning",
                 "problems": ["niet indexeerbaar (noindex)", "staat niet in de sitemap"]},
                {"path": "/c/", "url": "https://www.klant.nl/c/", "result": "ok", "problems": []},
            ],
            "broken_total": 40,
            "broken": [{"path": f"/oud-{i}/", "url": f"https://www.klant.nl/oud-{i}/", "before": 200,
                        "status_code": 404} for i in range(20)],
        })
        html = monday_push.quarterly_pages_html("c4_new_pages", auto)
        self.assertIn("<b>Nieuwe pagina&#x27;s met problemen (2):</b>", html)
        self.assertIn("/a/: geeft 404", html)
        self.assertIn("/b/: niet indexeerbaar (noindex), staat niet in de sitemap", html)
        self.assertNotIn("/c/", html)
        self.assertIn("(40):</b>", html)
        self.assertIn("/oud-0/: geeft 404 (was 200)", html)
        self.assertIn("/oud-14/", html)
        self.assertNotIn("/oud-15/", html)
        self.assertIn("… en nog 25", html)

    def test_schema_validation_lists_pages_with_problem_text(self):
        auto = _result("error", "Schemafouten", [], {
            "error_pages": 1, "warning_pages": 1,
            "pages": [
                {"path": "/dienst/", "url": "https://www.klant.nl/dienst/", "result": "error", "invalid_blocks": 1,
                 "problems": [{"type": "Service", "missing": ["name"], "problems": []}], "lost_types": []},
                {"path": "/blog/", "url": "https://www.klant.nl/blog/", "result": "warning", "invalid_blocks": 0,
                 "problems": [], "lost_types": ["FAQPage"]},
            ],
        })
        html = monday_push.quarterly_pages_html("c4_schema_validation", auto)
        self.assertIn("Pagina&#x27;s met schemaproblemen (2)", html)
        self.assertIn("/dienst/: 1× ongeldige JSON-LD; Service: mist name", html)
        self.assertIn("/blog/: schema-types verdwenen: FAQPage", html)

    def test_search_console_lists_not_indexed_rich_results_and_sitemaps(self):
        auto = _result("error", "GSC", [], {
            "clicks_drop_pct": None,
            "not_indexed": [
                {"url": "https://www.klant.nl/x/", "state": "not_indexed", "reason": "Gecrawld, niet geïndexeerd"},
                {"url": "https://www.klant.nl/y/", "state": "blocked", "reason": "Geblokkeerd door robots.txt"},
            ],
            "rich_results": [
                {"url": "https://www.klant.nl/z/", "errors": 2, "types": ["FAQ"]},
                {"url": "https://www.klant.nl/ok/", "errors": 0},
            ],
            "sitemaps": [{"path": "https://www.klant.nl/sitemap.xml", "errors": 1, "warnings": 0}],
        })
        html = monday_push.quarterly_pages_html("c4_search_console", auto)
        self.assertIn("Niet geïndexeerd door Google (2)", html)
        # Geblokkeerd eerst, zoals bij de actiepunten.
        self.assertLess(html.index("/y/"), html.index("/x/"))
        self.assertIn("https://www.klant.nl/z/: 2 fouten (FAQ)", html)
        self.assertNotIn("/ok/", html)
        self.assertIn("https://www.klant.nl/sitemap.xml: 1 fout(en), 0 waarschuwing(en)", html)

    def test_bing_only_when_connected(self):
        details = {"state": "ok", "crawl_issues_total": 120, "sitemaps": [],
                   "crawl_issues": [{"url": "https://www.klant.nl/q/", "issues": [{"label": "404"}]}]}
        html = monday_push.quarterly_pages_html("c4_bing_webmaster", _result("warning", "Bing", [], details))
        self.assertIn("URL&#x27;s met een crawlfout in Bing (120)", html)
        self.assertIn("https://www.klant.nl/q/: 404", html)
        self.assertIn("… en nog 119", html)
        self.assertEqual(monday_push.quarterly_pages_html(
            "c4_bing_webmaster", _result("info", "Niet gekoppeld", [], {"state": "not_connected"})), "")

    def test_nothing_for_ok_or_items_without_pages(self):
        ok = _result("ok", "Geen problemen", [], {"new": [{"path": "/a/", "result": "error", "problems": ["x"]}]})
        self.assertEqual(monday_push.quarterly_pages_html("c4_new_pages", ok), "")
        self.assertEqual(monday_push.quarterly_pages_html("c4_ai_scan", _result("error", "Slechter", ["x"], {})), "")


class _PushBase(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, NOW.isoformat))
        for model in (CustomerCategory, CustomerWebsite, LaunchScan, LaunchScanIssue, LaunchChecklistState,
                      LaunchMondayTopic, LaunchContentPage, LaunchContentSuggestion):
            model.__table__.create(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        self.customer_id = str(uuid.uuid4())
        self.db.add(CustomerWebsite(
            id=self.customer_id, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
            created_by="user-1", created_at=NOW, updated_at=NOW,
        ))
        self.db.commit()

        network = patch("app.services.monday.client._graphql", side_effect=AssertionError("Monday-netwerk aangeroepen"))
        network.start()
        self.addCleanup(network.stop)
        self.fake = FakeMonday()
        for target, value in (
            ("monday", self.fake),
            ("settings", SimpleNamespace(dashboard_public_url=DASHBOARD, monday_folder_id="",
                                         monday_folder_name="Klanten")),
        ):
            patcher = patch.object(monday_push, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def customer(self) -> CustomerWebsite:
        self.db.expire_all()
        return self.db.get(CustomerWebsite, self.customer_id)


class ContentPushTest(_PushBase):
    def setUp(self):
        super().setUp()
        evidence = [f"https://www.klant.nl/p{i}/" for i in range(18)]
        self.scan = _scan(self.customer_id, 3, checklist={"items": {
            "c3_headings": _result("error", "19 van 25 pagina's met verbeterpunten.", evidence,
                                   {"pages": 25, "with_problems": 19}),
            "c3_meta_fixed": _result("warning", "2 meta-problemen uit fase 1 nog open.",
                                     ["title_missing · https://www.klant.nl/x/"]),
        }})
        self.db.add(self.scan)
        for i in range(18):
            status = "error" if i == 7 else "warning"
            self.db.add(LaunchContentPage(
                id=str(uuid.uuid4()), scan_id=self.scan.id, url=f"https://www.klant.nl/p{i:02d}/",
                path=f"/p{i:02d}/", created_at=NOW,
                checks={"c3_headings": {"status": status, "message": f"Geen H2 ({i})"},
                        "c3_faq": {"status": "ok", "message": "FAQ aanwezig"}},
            ))
        self.db.add(LaunchContentPage(
            id=str(uuid.uuid4()), scan_id=self.scan.id, url="https://www.klant.nl/goed/", path="/goed/",
            created_at=NOW, checks={"c3_headings": {"status": "ok", "message": "In orde"}},
        ))
        ai_page = LaunchContentPage(
            id=str(uuid.uuid4()), scan_id=self.scan.id, url="https://www.klant.nl/ai/", path="/ai/",
            created_at=NOW, checks={"c3_headings": {"status": "ok", "message": "In orde"}},
        )
        self.db.add(ai_page)
        self.db.add(LaunchContentSuggestion(
            id=str(uuid.uuid4()), scan_id=self.scan.id, customer_website_id=self.customer_id,
            content_page_id=ai_page.id, item_key="c3_headings", agent="content_text", title="H2",
            proposed_value="Nieuwe kop", status="open", created_at=NOW, updated_at=NOW,
        ))
        self.db.commit()

    def test_item_body_lists_pages_with_total(self):
        result = monday_push.push_checklist_items(
            self.db, self.customer(), ["c3_headings"], "user-1", phase=3)
        self.assertEqual([o.status for o in result.outcomes], ["pushed"], result.outcomes)
        self.assertEqual(len(self.fake.items), 1)  # één item voor het punt, geen subitems per pagina
        body = _body_of(self.fake)
        self.assertIn("<b>Pagina&#x27;s met verbeterpunten (19):</b>", body)
        # Fout eerst, daarna waarschuwingen op pad; de AI-pagina staat achteraan (buiten de cap).
        self.assertLess(body.index("/p07/: Geen H2 (7)"), body.index("/p00/: Geen H2 (0)"))
        self.assertNotIn("/ai/", body)
        self.assertNotIn("/goed/", body)
        self.assertIn("… en nog 4", body)
        # De losse URL-lijst (Bevindingen) zou dubbel zijn.
        self.assertNotIn("Bevindingen", body)
        self.assertIn("<b>Scanresultaat:</b> 19 van 25", body)

    def add_issue(self, scan, issue_type, url, status="open", item_id=None):
        issue = LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=scan.id, issue_type=issue_type, category="content",
            severity="middel", title="t", description="d", url=url, status=status,
            external_provider="monday" if item_id else None, external_item_id=item_id,
            created_at=NOW, updated_at=NOW,
        )
        self.db.add(issue)
        self.db.commit()
        return issue.id

    def issues(self, ids):
        self.db.expire_all()
        return [self.db.get(LaunchScanIssue, i) for i in ids]

    def test_push_links_the_page_issues_of_the_item(self):
        open_, solved, ignored, own, other = (
            self.add_issue(self.scan, "c3_headings", "https://www.klant.nl/p00/"),
            self.add_issue(self.scan, "c3_headings", "https://www.klant.nl/p01/", status="opgelost"),
            self.add_issue(self.scan, "c3_headings", "https://www.klant.nl/p02/", status="genegeerd"),
            self.add_issue(self.scan, "c3_headings", "https://www.klant.nl/p03/", status="doorgezet",
                           item_id="sub-1"),
            self.add_issue(self.scan, "c3_faq", "https://www.klant.nl/p00/"),
        )
        result = monday_push.push_checklist_items(self.db, self.customer(), ["c3_headings"], "user-1", phase=3)
        item_id, item_url = self.fake.items[0]["id"], result.outcomes[0].external_url
        open_row, solved_row, ignored_row, own_row, other_row = self.issues([open_, solved, ignored, own, other])
        self.assertEqual((open_row.status, open_row.external_item_id, open_row.external_url,
                          open_row.external_provider), ("doorgezet", item_id, item_url, "monday"))
        self.assertIsNotNone(open_row.pushed_at)
        for row, status in ((solved_row, "opgelost"), (ignored_row, "genegeerd")):
            self.assertEqual((row.status, row.external_item_id), (status, None))
        # Eerder als subitem doorgezet: eigen koppeling blijft.
        self.assertEqual(own_row.external_item_id, "sub-1")
        self.assertEqual((other_row.status, other_row.external_item_id), ("open", None))

    def test_analyzing_scan_and_last_completed_scan_both_get_linked(self):
        newer = _scan(self.customer_id, 3, status="analyzing", checklist={"items": {}})
        newer.created_at = NOW.replace(hour=13)
        self.db.add(newer)
        self.db.commit()
        old_issue = self.add_issue(self.scan, "c3_headings", "https://www.klant.nl/p00/")
        new_issue = self.add_issue(newer, "c3_headings", "https://www.klant.nl/p00/")
        monday_push.push_checklist_items(self.db, self.customer(), ["c3_headings"], "user-1", phase=3)
        item_id = self.fake.items[0]["id"]
        self.assertEqual([r.external_item_id for r in self.issues([old_issue, new_issue])], [item_id, item_id])

    def test_second_push_links_pages_that_came_later(self):
        monday_push.push_checklist_items(self.db, self.customer(), ["c3_headings"], "user-1", phase=3)
        item_id = self.fake.items[0]["id"]
        later = self.add_issue(self.scan, "c3_headings", "https://www.klant.nl/p05/")
        result = monday_push.push_checklist_items(self.db, self.customer(), ["c3_headings"], "user-1", phase=3)
        self.assertEqual(result.outcomes[0].status, "skipped")
        self.assertEqual(len(self.fake.items), 1)
        row = self.issues([later])[0]
        self.assertEqual((row.status, row.external_item_id), ("doorgezet", item_id))

    def test_page_with_only_ai_suggestions_is_listed(self):
        self.db.query(LaunchContentPage).filter(LaunchContentPage.path != "/ai/").delete()
        self.db.commit()
        monday_push.push_checklist_items(self.db, self.customer(), ["c3_headings"], "user-1", phase=3)
        body = _body_of(self.fake)
        self.assertIn("(1):</b>", body)
        self.assertIn("/ai/: open AI-voorstellen", body)

    def test_site_wide_item_keeps_its_findings(self):
        monday_push.push_checklist_items(self.db, self.customer(), ["c3_meta_fixed"], "user-1", phase=3)
        body = _body_of(self.fake)
        self.assertIn("Bevindingen", body)
        self.assertIn("title_missing · https://www.klant.nl/x/", body)
        self.assertNotIn("Pagina&#x27;s met verbeterpunten", body)


class QuarterlyPushTest(_PushBase):
    def test_item_body_lists_pages_and_keeps_site_wide_findings(self):
        scan = _scan(self.customer_id, 4, period="2026-Q4", checklist={"items": {
            "c4_search_console": _result(
                "warning", "Klikken gedaald",
                ["Klikken 30% gedaald t.o.v. de vorige periode",
                 "Niet geïndexeerd (Gecrawld) · https://www.klant.nl/x/"],
                {"clicks_drop_pct": -30,
                 "not_indexed": [{"url": "https://www.klant.nl/x/", "state": "not_indexed", "reason": "Gecrawld"}],
                 "rich_results": [], "sitemaps": []},
            ),
        }})
        self.db.add(scan)
        self.db.commit()
        result = monday_push.push_checklist_items(
            self.db, self.customer(), ["c4_search_console"], "user-1", phase=4, period="2026-Q4")
        self.assertEqual([o.status for o in result.outcomes], ["pushed"], result.outcomes)
        self.assertIn("(Q4 2026)", self.fake.items[0]["name"])
        body = _body_of(self.fake)
        self.assertIn("Niet geïndexeerd door Google (1)", body)
        self.assertIn("https://www.klant.nl/x/: Gecrawld", body)
        # Regel zonder pagina blijft bij de bevindingen, de paginaregel staat alleen in de lijst.
        self.assertIn("<li>Klikken 30% gedaald t.o.v. de vorige periode</li>", body)
        self.assertNotIn("Niet geïndexeerd (Gecrawld) ·", body)
        self.assertIn("<b>Ronde:</b> Q4 2026", body)


class QuarterlyLinkTest(_PushBase):
    def add_issue(self, scan, issue_type, url, status="open"):
        issue = LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=scan.id, issue_type=issue_type, category="techniek",
            severity="middel", title="t", description="d", url=url, status=status, created_at=NOW, updated_at=NOW,
        )
        self.db.add(issue)
        self.db.commit()
        return issue.id

    def test_push_links_only_the_issues_of_that_round_and_item(self):
        q3 = _scan(self.customer_id, 4, period="2026-Q3", checklist={"items": {}})
        q3.created_at = NOW.replace(month=8)
        q4 = _scan(self.customer_id, 4, period="2026-Q4", checklist={"items": {}})
        self.db.add_all([q3, q4])
        self.db.commit()
        q3_issue = self.add_issue(q3, "c4_new_pages", "https://www.klant.nl/oud/")
        q4_issue = self.add_issue(q4, "c4_new_pages", "https://www.klant.nl/nieuw/")
        q4_solved = self.add_issue(q4, "c4_new_pages", "https://www.klant.nl/klaar/", status="opgelost")
        q4_rule = self.add_issue(q4, "status_4xx", "https://www.klant.nl/kapot/")
        monday_push.push_checklist_items(
            self.db, self.customer(), ["c4_new_pages"], "user-1", phase=4, period="2026-Q4")
        item_id = self.fake.items[0]["id"]
        self.db.expire_all()
        rows = [self.db.get(LaunchScanIssue, i) for i in (q3_issue, q4_issue, q4_solved, q4_rule)]
        self.assertEqual([(r.status, r.external_item_id) for r in rows], [
            ("open", None), ("doorgezet", item_id), ("opgelost", None), ("open", None),
        ])


class Phase2LinkUnchangedTest(_PushBase):
    def test_phase_2_still_links_its_geo_issue(self):
        geo = _scan(self.customer_id, 2, checklist={"items": {}})
        self.db.add(geo)
        issue = LaunchScanIssue(
            id=str(uuid.uuid4()), scan_id=geo.id, issue_type="geo_sitemap_xml", category="techniek",
            severity="hoog", title="t", description="d", status="open", created_at=NOW, updated_at=NOW,
        )
        self.db.add(issue)
        self.db.commit()
        monday_push.push_checklist_items(self.db, self.customer(), ["sitemap_xml"], "user-1", phase=2)
        self.db.expire_all()
        row = self.db.get(LaunchScanIssue, issue.id)
        self.assertEqual((row.status, row.external_item_id), ("doorgezet", self.fake.items[0]["id"]))


class Phase2BodyUnchangedTest(unittest.TestCase):
    def test_phase_2_body_has_no_page_list(self):
        customer = SimpleNamespace(id="c-1")
        item = {"key": "sitemap_xml", "label": "Sitemap", "priority": "hoog",
                "auto": _result("error", "Geen sitemap", ["https://www.klant.nl/sitemap.xml · 404"])}
        with patch.object(monday_push, "settings", SimpleNamespace(dashboard_public_url="")):
            body = monday_push.checklist_body(item, "Sitemaps", customer, 2)
        self.assertIn("<li>https://www.klant.nl/sitemap.xml · 404</li>", body)
        self.assertNotIn("Pagina&#x27;s", body)


if __name__ == "__main__":
    unittest.main()
