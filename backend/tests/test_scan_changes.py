"""Overzicht "Wijzigingen": pure vergelijking per pagina en sitebreed, en het endpoint
`GET /scans/{id}/changes`.

Database: SQLite in het geheugen met alleen de benodigde tabellen.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import CustomerCategory, CustomerWebsite, LaunchScan, LaunchScanPage
from app.db.session import get_db
from app.features.launch_checklist.router import router
from app.features.launch_checklist.services.discovery import DiscoveryResult
from app.features.launch_checklist.services.scan_changes import (
    FIELDS,
    changes_overview,
    compare_page,
    compare_robots,
    compare_scan_pages,
    compare_sitemap_count,
    discovery_fields,
    field_label,
    site_changes,
    summarize,
    word_count_changed,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
BASE = "https://www.klant.nl"

PAGE_DEFAULTS = dict(
    status_code=200, content_type="text/html; charset=utf-8", redirect_chain=None, final_url=None,
    indexable=True, indexability_reason=None, title="Titel", meta_description="Omschrijving",
    h1=["Kop"], canonical=None, word_count=500, main_word_count=400, ahrefs=None,
)


def page(path: str, **values) -> SimpleNamespace:
    data = {**PAGE_DEFAULTS, **values}
    url = data.pop("url", f"{BASE}{path}")
    return SimpleNamespace(url=url, path=path, **data)


def redirect(path: str, target: str, status: int = 301, **values) -> SimpleNamespace:
    return page(
        path, status_code=status, final_url=target, indexable=False,
        indexability_reason=f"Redirect ({status})",
        redirect_chain=[{"url": f"{BASE}{path}", "status": status, "location": target},
                        {"url": target, "status": 200, "final": True}],
        **values,
    )


def fields_of(changes):
    return [c["field"] for c in changes]


class ComparePageTest(unittest.TestCase):
    def test_unchanged_page_has_no_changes(self):
        self.assertEqual(compare_page(page("/a/"), page("/a/")), [])

    def test_text_fields_changed(self):
        old = page("/a/", title="Oud", meta_description="Oude tekst", h1=["Oude kop", "Tweede"])
        new = page("/a/", title="Nieuw", meta_description="Nieuwe tekst", h1=["Nieuwe kop"])
        changes = compare_page(old, new)
        self.assertEqual(fields_of(changes), ["title", "meta_description", "h1"])
        title = changes[0]
        self.assertEqual(
            title, {"field": "title", "code": "O1.10", "label": "Title gewijzigd", "old": "Oud", "new": "Nieuw"}
        )
        self.assertEqual((changes[2]["old"], changes[2]["new"]), ("Oude kop", "Nieuwe kop"))

    def test_whitespace_only_does_not_count(self):
        old = page("/a/", title="Mijn  titel ", meta_description="Een\ntekst", h1=["  Kop"])
        new = page("/a/", title="Mijn titel", meta_description="Een tekst", h1=["Kop", "Andere"])
        self.assertEqual(compare_page(old, new), [])

    def test_missing_h1_counts(self):
        changes = compare_page(page("/a/", h1=["Kop"]), page("/a/", h1=[]))
        self.assertEqual(fields_of(changes), ["h1"])
        self.assertEqual((changes[0]["old"], changes[0]["new"]), ("Kop", None))

    def test_canonical_slash_difference_does_not_count(self):
        old = page("/a/", canonical=f"{BASE}/a/")
        self.assertEqual(compare_page(old, page("/a/", canonical=f"{BASE}/a")), [])
        # Relatief naar hetzelfde adres telt ook niet.
        self.assertEqual(compare_page(old, page("/a/", canonical="/a/")), [])

    def test_canonical_changed(self):
        changes = compare_page(page("/a/", canonical=f"{BASE}/a/"), page("/a/", canonical=f"{BASE}/b/"))
        self.assertEqual(fields_of(changes), ["canonical"])
        self.assertEqual(changes[0]["code"], "T5.6")
        changes = compare_page(page("/a/"), page("/a/", canonical=f"{BASE}/b/"))
        self.assertEqual((changes[0]["old"], changes[0]["new"]), (None, f"{BASE}/b/"))

    def test_redirect_added(self):
        changes = compare_page(page("/a/"), redirect("/a/", f"{BASE}/b/"))
        self.assertEqual(fields_of(changes), ["redirect_target", "indexable"])
        self.assertEqual((changes[0]["old"], changes[0]["new"]), (None, f"{BASE}/b/"))
        self.assertEqual(changes[1]["reason"], "Redirect (301)")

    def test_redirect_removed_and_target_changed(self):
        changes = compare_page(redirect("/a/", f"{BASE}/b/"), page("/a/"))
        self.assertEqual(fields_of(changes), ["redirect_target", "indexable"])
        self.assertEqual((changes[0]["old"], changes[0]["new"]), (f"{BASE}/b/", None))

        changes = compare_page(redirect("/a/", f"{BASE}/b/"), redirect("/a/", f"{BASE}/c/"))
        self.assertEqual(fields_of(changes), ["redirect_target"])
        # Alleen een slash-verschil in het doel telt niet.
        self.assertEqual(compare_page(redirect("/a/", f"{BASE}/b/"), redirect("/a/", f"{BASE}/b")), [])

    def test_indexable_changed_with_reason(self):
        old = page("/a/")
        new = page("/a/", indexable=False, indexability_reason="noindex (meta robots)")
        changes = compare_page(old, new)
        self.assertEqual(changes, [{
            "field": "indexable", "code": "T15.4", "label": "Indexeerbaarheid gewijzigd",
            "old": True, "new": False, "reason": "noindex (meta robots)",
        }])
        back = compare_page(new, old)
        self.assertEqual((back[0]["old"], back[0]["new"], back[0]["reason"]), (False, True, None))

    def test_blocked_page_gives_no_verdict(self):
        blocked = page("/a/", status_code=403, indexable=False, indexability_reason="Statuscode 403",
                       title=None, h1=None)
        self.assertEqual(compare_page(page("/a/"), blocked), [])
        self.assertEqual(compare_page(page("/a/"), page("/a/", status_code=None, indexable=None)), [])

    def test_text_fields_only_for_ok_html(self):
        old = page("/a/", status_code=404, indexable=False, title="Niet gevonden")
        new = page("/a/", status_code=404, indexable=False, title="Pagina weg")
        self.assertEqual(compare_page(old, new), [])

    def test_word_count_threshold(self):
        self.assertFalse(word_count_changed(400, 440))    # 10%, 40 woorden
        self.assertFalse(word_count_changed(1000, 1150))  # 150 woorden, maar 15%
        self.assertFalse(word_count_changed(100, 140))    # 40%, maar 40 woorden
        self.assertTrue(word_count_changed(400, 480))     # 20%, 80 woorden
        self.assertTrue(word_count_changed(400, 300))
        self.assertFalse(word_count_changed(None, 300))

    def test_word_count_uses_main_content(self):
        changes = compare_page(page("/a/", main_word_count=400, word_count=900),
                               page("/a/", main_word_count=600, word_count=910))
        self.assertEqual(fields_of(changes), ["word_count"])
        self.assertEqual((changes[0]["old"], changes[0]["new"], changes[0]["code"]), (400, 600, "C2.2"))
        # Heeft één scan geen hoofdinhoud: dan beide het hele woordaantal.
        self.assertEqual(compare_page(page("/a/", main_word_count=None, word_count=900),
                                      page("/a/", main_word_count=300, word_count=910)), [])


class CompareScanPagesTest(unittest.TestCase):
    def test_new_removed_and_order(self):
        old = [page("/a/", title="Oud"), page("/b/"), page("/weg/"), page("/z/", title="Z", h1=["Z"])]
        new = [page("/a", title="Nieuw"), page("/b/"), page("/nieuw/"), page("/z/", title="Z2", h1=["Z2"]),
               page("/ahrefs/", ahrefs={"source": "ahrefs"})]
        rows = compare_scan_pages(old, new)
        self.assertEqual([(r["path"], r["kind"]) for r in rows],
                         [("/z/", "changed"), ("/a", "changed"), ("/nieuw/", "new"), ("/weg/", "removed")])
        self.assertEqual(rows[2]["changes"], [])
        self.assertEqual(rows[3]["url"], f"{BASE}/weg/")

        summary = summarize(rows)
        self.assertEqual((summary["pages_changed"], summary["pages_new"], summary["pages_removed"]), (2, 1, 1))
        self.assertEqual([f["field"] for f in summary["by_field"]], [f for f, _ in FIELDS])
        counts = {f["field"]: f["count"] for f in summary["by_field"]}
        self.assertEqual(counts["title"], 2)
        self.assertEqual(counts["h1"], 1)
        self.assertEqual(counts["word_count"], 0)

    def test_labels_are_short(self):
        self.assertEqual(field_label("O2.8"), "Meta description gewijzigd")
        self.assertEqual(field_label("T13.4"), "robots.txt gewijzigd")
        self.assertEqual(field_label("S3.4"), "Aantal sitemap-URL's gewijzigd")
        for _, code in FIELDS:
            self.assertNotIn("tussen runs", field_label(code))


class SiteChangesTest(unittest.TestCase):
    def test_robots_diff(self):
        old = "User-agent: *\nDisallow: /admin/\n\nSitemap: https://x/sitemap.xml\n"
        new = "User-agent: *\nDisallow: /x\n  Sitemap: https://x/sitemap.xml"
        item = compare_robots(old, new)
        self.assertEqual(item, {"field": "robots_txt", "code": "T13.4", "label": "robots.txt gewijzigd",
                                "changed": True, "added": ["Disallow: /x"], "removed": ["Disallow: /admin/"]})
        same = compare_robots(old, old.replace("\n\n", "\n") + "\n\n")
        self.assertEqual((same["changed"], same["added"], same["removed"]), (False, [], []))

    def test_robots_limits_lines(self):
        new = "\n".join(f"Disallow: /p{i}" for i in range(60))
        item = compare_robots("", new)
        self.assertEqual(len(item["added"]), 40)
        self.assertTrue(item["changed"])

    def test_sitemap_count(self):
        self.assertEqual(compare_sitemap_count(100, 104), {
            "field": "sitemap_urls", "code": "S3.4", "label": "Aantal sitemap-URL's gewijzigd",
            "changed": True, "old": 100, "new": 104, "diff": 4,
        })
        self.assertFalse(compare_sitemap_count(5, 5)["changed"])

    def test_missing_values_of_old_scans(self):
        self.assertIsNone(compare_robots(None, "x"))
        self.assertIsNone(compare_sitemap_count(10, None))
        old = SimpleNamespace(robots_txt=None, sitemap_url_count=None)
        new = SimpleNamespace(robots_txt="User-agent: *", sitemap_url_count=10)
        self.assertEqual(site_changes(old, new), [])
        old.sitemap_url_count = 10
        self.assertEqual([i["field"] for i in site_changes(old, new)], ["sitemap_urls"])

    def test_overview_for_phase_4(self):
        old = SimpleNamespace(robots_txt="", sitemap_url_count=None)
        new = SimpleNamespace(robots_txt="Disallow: /x", sitemap_url_count=3)
        overview = changes_overview(old, new, [page("/a/", title="Oud")], [page("/a/"), page("/b/")])
        self.assertEqual(set(overview), {"summary", "site"})
        self.assertEqual((overview["summary"]["pages_changed"], overview["summary"]["pages_new"]), (1, 1))
        self.assertEqual([i["field"] for i in overview["site"]], ["robots_txt"])

    def test_discovery_fields(self):
        found = DiscoveryResult(urls=["a", "b"], sitemaps=["s"], robots_txt="x" * 150_000, robots_status=200,
                                skipped_due_to_limit=3)
        self.assertEqual(discovery_fields(found), {"robots_txt": "x" * 100_000, "sitemap_url_count": 5})
        none = DiscoveryResult(urls=[], robots_status=404)
        self.assertEqual(discovery_fields(none), {"robots_txt": "", "sitemap_url_count": 0})
        blocked = DiscoveryResult(urls=[], robots_status=403, failed_sitemaps=["s"])
        self.assertEqual(discovery_fields(blocked), {"robots_txt": None, "sitemap_url_count": None})


class ScanChangesRouterTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, NOW.isoformat))
        for model in (CustomerCategory, CustomerWebsite, LaunchScan, LaunchScanPage):
            model.__table__.create(engine)
        self.Session = sessionmaker(bind=engine)
        self.db = self.Session()
        self.addCleanup(self.db.close)

        self.customer_id = self.add_customer("Klant")
        self.other_customer_id = self.add_customer("Andere klant")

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

    def add_customer(self, name: str) -> str:
        customer_id = str(uuid.uuid4())
        self.db.add(CustomerWebsite(
            id=customer_id, name=name, base_url=f"{BASE}/", domain="klant.nl",
            created_by="user-1", created_at=NOW, updated_at=NOW,
        ))
        self.db.commit()
        return customer_id

    def add_scan(self, pages, *, days_ago: int, customer_id=None, status="completed", phase=1,
                 robots_txt=None, sitemap_url_count=None) -> LaunchScan:
        created = NOW - timedelta(days=days_ago)
        scan = LaunchScan(
            id=str(uuid.uuid4()), customer_website_id=customer_id or self.customer_id, phase=phase,
            status=status, base_url=f"{BASE}/", total_urls=len(pages), inventoried_urls=len(pages),
            failed_urls=0, max_pages=500, vitals_max_pages=0, vitals_total=0, vitals_measured=0,
            created_by="user-1", created_at=created, updated_at=created,
            completed_at=created + timedelta(hours=1) if status == "completed" else None,
            robots_txt=robots_txt, sitemap_url_count=sitemap_url_count,
        )
        self.db.add(scan)
        for p in pages:
            values = {k: v for k, v in vars(p).items()}
            self.db.add(LaunchScanPage(id=str(uuid.uuid4()), scan_id=scan.id, in_sitemap=True,
                                       created_at=created, **values))
        self.db.commit()
        return scan

    def get(self, scan, **params):
        response = self.client.get(f"/api/launch-checklist/scans/{scan.id}/changes", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_unknown_scan_is_404(self):
        response = self.client.get("/api/launch-checklist/scans/bestaat-niet/changes")
        self.assertEqual(response.status_code, 404)

    def test_no_previous_scan(self):
        scan = self.add_scan([page("/a/")], days_ago=0, robots_txt="User-agent: *", sitemap_url_count=1)
        data = self.get(scan)
        self.assertIsNone(data["previous_scan"])
        self.assertEqual((data["site"], data["pages"], data["total"]), ([], [], 0))
        self.assertEqual(data["summary"]["pages_changed"], 0)
        self.assertEqual(len(data["summary"]["by_field"]), len(FIELDS))

    def test_other_customer_and_unfinished_scans_do_not_count(self):
        self.add_scan([page("/a/", title="Ander")], days_ago=10, customer_id=self.other_customer_id)
        self.add_scan([page("/a/", title="Mislukt")], days_ago=5, status="failed")
        self.add_scan([page("/a/", title="Fase 4")], days_ago=4, phase=4)
        scan = self.add_scan([page("/a/")], days_ago=0)
        self.assertIsNone(self.get(scan)["previous_scan"])

    def setup_two_scans(self):
        self.add_scan([page("/a/", title="Heel oud")], days_ago=60)
        previous = self.add_scan(
            [page("/a/", title="Oud"), page("/b/", h1=["Oude kop"]), page("/c/"), page("/weg/"),
             page("/d/", canonical=f"{BASE}/d/")],
            days_ago=30, robots_txt="User-agent: *\nDisallow: /admin/", sitemap_url_count=100,
        )
        scan = self.add_scan(
            [page("/a/", title="Nieuw", h1=["Andere kop"]), page("/b/", h1=["Nieuwe kop"]),
             page("/c/", indexable=False, indexability_reason="noindex"), page("/nieuw/"),
             page("/d/", canonical=f"{BASE}/d")],
            days_ago=0, robots_txt="User-agent: *\nDisallow: /x", sitemap_url_count=104,
        )
        return previous, scan

    def test_two_scans_with_changes(self):
        previous, scan = self.setup_two_scans()
        data = self.get(scan)
        self.assertEqual(data["previous_scan"]["id"], previous.id)
        self.assertEqual(data["previous_scan"]["pages"], 5)
        self.assertTrue(data["previous_scan"]["completed_at"].startswith("2026-11-10T13:00:00"))
        summary = data["summary"]
        self.assertEqual((summary["pages_changed"], summary["pages_new"], summary["pages_removed"]), (3, 1, 1))
        counts = {f["field"]: f["count"] for f in summary["by_field"]}
        self.assertEqual((counts["title"], counts["h1"], counts["indexable"], counts["canonical"]), (1, 2, 1, 0))
        self.assertEqual(summary["by_field"][0], {"field": "title", "code": "O1.10", "label": "Title gewijzigd",
                                                  "count": 1})

        self.assertEqual(data["total"], 5)
        self.assertEqual([(p["path"], p["kind"]) for p in data["pages"]],
                         [("/a/", "changed"), ("/b/", "changed"), ("/c/", "changed"),
                          ("/nieuw/", "new"), ("/weg/", "removed")])
        first = data["pages"][0]
        self.assertEqual(first["url"], f"{BASE}/a/")
        self.assertEqual(first["changes"][0], {"field": "title", "code": "O1.10", "label": "Title gewijzigd",
                                               "old": "Oud", "new": "Nieuw"})
        # `reason` alleen bij indexeerbaarheid.
        self.assertNotIn("reason", first["changes"][0])
        indexable = data["pages"][2]["changes"][0]
        self.assertEqual(indexable, {"field": "indexable", "code": "T15.4", "label": "Indexeerbaarheid gewijzigd",
                                     "old": True, "new": False, "reason": "noindex"})

        self.assertEqual(data["site"], [
            {"field": "robots_txt", "code": "T13.4", "label": "robots.txt gewijzigd", "changed": True,
             "added": ["Disallow: /x"], "removed": ["Disallow: /admin/"]},
            {"field": "sitemap_urls", "code": "S3.4", "label": "Aantal sitemap-URL's gewijzigd", "changed": True,
             "old": 100, "new": 104, "diff": 4},
        ])

    def test_filter_field(self):
        _, scan = self.setup_two_scans()
        data = self.get(scan, field="h1")
        self.assertEqual(data["total"], 2)
        self.assertEqual([p["path"] for p in data["pages"]], ["/a/", "/b/"])
        # Samenvatting en sitebrede punten staan los van het filter.
        self.assertEqual(data["summary"]["pages_new"], 1)
        self.assertEqual(len(data["site"]), 2)

        self.assertEqual([p["path"] for p in self.get(scan, field="new")["pages"]], ["/nieuw/"])
        self.assertEqual([p["path"] for p in self.get(scan, field="removed")["pages"]], ["/weg/"])
        self.assertEqual(self.get(scan, field="word_count")["total"], 0)
        response = self.client.get(f"/api/launch-checklist/scans/{scan.id}/changes", params={"field": "onzin"})
        self.assertEqual(response.status_code, 422)

    def test_pagination(self):
        _, scan = self.setup_two_scans()
        data = self.get(scan, limit=2, offset=1)
        self.assertEqual(data["total"], 5)
        self.assertEqual([p["path"] for p in data["pages"]], ["/b/", "/c/"])
        self.assertEqual(self.get(scan, limit=2, offset=10)["pages"], [])
        response = self.client.get(f"/api/launch-checklist/scans/{scan.id}/changes", params={"limit": 501})
        self.assertEqual(response.status_code, 422)

    def test_old_scan_without_site_values(self):
        self.add_scan([page("/a/")], days_ago=30)
        scan = self.add_scan([page("/a/")], days_ago=0, robots_txt="User-agent: *", sitemap_url_count=1)
        data = self.get(scan)
        self.assertIsNotNone(data["previous_scan"])
        self.assertEqual(data["site"], [])
        self.assertEqual(data["total"], 0)


if __name__ == "__main__":
    unittest.main()
