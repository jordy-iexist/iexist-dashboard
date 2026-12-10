"""Fase 2-checks: homepage kiezen, weespagina's en pagina's met één interne link."""
import unittest
from types import SimpleNamespace

from app.core.config import settings
from app.features.launch_checklist.services.geo_checklist import ITEMS
from app.features.launch_checklist.services.geo_checks import evaluate_checklist, find_home
from app.features.launch_checklist.services.issues import ISSUE_TYPES, generate_geo_issues

SITE = "https://www.klant.nl"


def page(url, **kw):
    base = dict(
        id=url, url=url, final_url=url, path=url.split(".nl", 1)[-1] or "/", status_code=200,
        redirect_chain=None, error=None, content_type="text/html", indexable=True, indexability_reason=None,
        canonical=url, in_sitemap=True, signals={}, jsonld=[], page_type="dienst", click_depth=1, inlinks=3,
        outlinks=[], cwv_status=None, cwv=None, broken_links=None, word_count=800, main_word_count=500,
        title=f"Titel {url}", org_traffic=None, refdomains=None, ahrefs=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def evaluate(pages, base_url=SITE, discovery_source="sitemap"):
    return evaluate_checklist(base_url=base_url, pages=pages, ai_checks={}, extras={}, is_webshop=False,
                              discovery_source=discovery_source)


class FindHomeTest(unittest.TestCase):
    def test_scan_host_wins_over_extra_subdomain(self):
        # Ahrefs levert een extra URL met pad '/' op een subdomein; die mag niet de homepage worden.
        app = page("https://app.klant.nl/", page_type="home")
        home = page(f"{SITE}/", page_type="home")
        self.assertIs(find_home([app, home], SITE), home)
        self.assertIs(find_home([app, home], "https://klant.nl"), home)  # www telt niet
        # Zonder base_url: oude volgorde (eerste geschikte).
        self.assertIs(find_home([app, home]), app)

    def test_scan_host_only_as_fallback_if_missing(self):
        app = page("https://app.klant.nl/")
        self.assertIs(find_home([app, page(f"{SITE}/a/")], SITE), app)
        self.assertIsNone(find_home([page(f"{SITE}/a/")], SITE))

    def test_ok_html_still_counts_within_host(self):
        broken = page(f"{SITE}/", status_code=500)
        ok = page("https://klant.nl/", final_url="https://klant.nl/")
        self.assertIs(find_home([broken, ok], SITE), ok)


class SingleInlinkTest(unittest.TestCase):
    def test_pages_with_one_inlink(self):
        pages = [page(f"{SITE}/", page_type="home", inlinks=1, click_depth=0),
                 page(f"{SITE}/a/", inlinks=1), page(f"{SITE}/b/", inlinks=4),
                 page(f"{SITE}/c/", inlinks=1, indexable=False, indexability_reason="noindex (meta robots)")]
        result = evaluate(pages)["single_inlink"]
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["evidence"], [f"{SITE}/a/"])

    def test_none_is_ok_and_graph_conditions(self):
        pages = [page(f"{SITE}/", page_type="home", click_depth=0), page(f"{SITE}/a/")]
        self.assertEqual(evaluate(pages)["single_inlink"]["status"], "ok")
        no_graph = [page(f"{SITE}/a/", click_depth=None, inlinks=1)]
        self.assertEqual(evaluate(no_graph)["single_inlink"]["status"], "unknown")
        self.assertEqual(evaluate([page(f"{SITE}/a/", inlinks=1)], discovery_source="crawl")["single_inlink"]["status"], "nvt")

    def test_becomes_geo_issue(self):
        self.assertIn("single_inlink", ITEMS)
        self.assertEqual(ITEMS["single_inlink"].section, "crawl")
        self.assertIn("geo_single_inlink", ISSUE_TYPES)
        checklist = evaluate([page(f"{SITE}/a/", inlinks=1)])
        issues = [i for i in generate_geo_issues(checklist, {}) if i["issue_type"] == "geo_single_inlink"]
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"]["evidence"], [f"{SITE}/a/"])


class OrphanPagesTest(unittest.TestCase):
    def test_lists_pages(self):
        pages = [page(f"{SITE}/", page_type="home", click_depth=0)] + [
            page(f"{SITE}/w{i}/", inlinks=0, click_depth=None) for i in range(3)]
        result = evaluate(pages)["orphan_pages"]
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["evidence"], [f"{SITE}/w{i}/" for i in range(3)])
        self.assertEqual(result["details"], {"pages": 3, "valuable": 0, "valuable_urls": []})

    def test_valuable_orphan_is_error_and_first(self):
        traffic = settings.ahrefs_value_min_traffic
        pages = [page(f"{SITE}/", page_type="home", click_depth=0),
                 page(f"{SITE}/w0/", inlinks=0, click_depth=None),
                 page(f"{SITE}/w1/", inlinks=0, click_depth=None, org_traffic=traffic),
                 page(f"{SITE}/w2/", inlinks=0, click_depth=None, org_traffic=1)]  # onder de grens
        result = evaluate(pages)["orphan_pages"]
        self.assertEqual(result["status"], "error")
        self.assertTrue(result["message"].startswith("1 weespagina('s) met verkeer of backlinks"))
        self.assertEqual(result["evidence"][0], f"{SITE}/w1/ ({traffic} bezoeken/maand)")
        self.assertEqual(result["evidence"][1:], [f"{SITE}/w0/", f"{SITE}/w2/"])
        self.assertEqual(result["details"]["valuable_urls"], [f"{SITE}/w1/"])

    def test_no_orphans(self):
        self.assertEqual(evaluate([page(f"{SITE}/", page_type="home", click_depth=0)])["orphan_pages"]["status"], "ok")


class CanonicalsTest(unittest.TestCase):
    def test_canonical_missing_is_phase_1_type(self):
        self.assertIn("canonical_missing", ITEMS["canonicals"].f1_issue_types)


class HomeInChecklistTest(unittest.TestCase):
    def test_home_uses_scan_host(self):
        # Het schema op de echte homepage telt, niet dat op app.klant.nl.
        org = [{"@type": "Organization", "name": "Klant"}]
        pages = [page("https://app.klant.nl/", page_type="home", click_depth=None, inlinks=0),
                 page(f"{SITE}/", page_type="home", click_depth=0, jsonld=org)]
        result = evaluate(pages)["schema_organization"]
        self.assertEqual(result["status"], "ok")


if __name__ == "__main__":
    unittest.main()
