"""Fase 2, ronde 4: sitemaps (S1.2, S3.1–S3.3, S3.5), vertrouwen (E4/E5), paginatie (K7.1),
linkgraaf (K10–K13), eigen actiepunten voor K2.1–K2.3 en B3.1, secties.

Het netwerk wordt vervangen door een httpx.MockTransport; de URL-guard (DNS) staat uit.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.features.launch_checklist.services import discovery, geo_checks
from app.features.launch_checklist.services.discovery import discover_from_sitemaps
from app.features.launch_checklist.services.geo_checklist import ITEMS, SECTIONS, merge_checklist
from app.features.launch_checklist.services.geo_checks import (
    check_trust_links,
    evaluate_checklist,
    pagination_parts,
    sitemap_audit_of,
)
from app.features.launch_checklist.services.geo_extract import extract_geo
from app.features.launch_checklist.services.issues import (
    ISSUE_TYPE_SINCE,
    ISSUE_TYPES,
    RULESET_VERSION,
    generate_geo_issues,
)
from app.features.launch_checklist.services.scan_catalog import entry_for
from app.features.site_changes.services.changes import topic_for
from app.features.site_changes.services.verify import issue_checkable

SITE = "https://www.klant.nl"
NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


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


def home(**kw):
    return page(f"{SITE}/", page_type="home", click_depth=0, **kw)


def evaluate(pages, extras=None, discovery_source="sitemap", ai_checks=None):
    return evaluate_checklist(base_url=SITE, pages=pages, ai_checks=ai_checks or {}, extras=extras or {},
                              is_webshop=False, discovery_source=discovery_source)


def issue_types(checklist):
    return {i["issue_type"]: i for i in generate_geo_issues(checklist, {})}


def urlset(*locs):
    return f'<?xml version="1.0"?><urlset {NS}>' + "".join(f"<url><loc>{loc}</loc></url>" for loc in locs) + "</urlset>"


def index(*locs):
    return f'<?xml version="1.0"?><sitemapindex {NS}>' + "".join(f"<sitemap><loc>{loc}</loc></sitemap>" for loc in locs) + "</sitemapindex>"


def run_discovery(responses):
    """`responses`: URL → (status, body, content-type). Onbekende URL's geven 404."""

    def handler(request):
        status, body, ctype = responses.get(str(request.url), (404, "niet gevonden", "text/plain"))
        return httpx.Response(status, content=body.encode(), headers={"content-type": ctype})

    real_client = httpx.Client

    def client(**options):
        return real_client(transport=httpx.MockTransport(handler), **options)

    with patch.object(discovery, "is_safe_external_url", return_value=True), \
            patch.object(discovery.httpx, "Client", side_effect=client):
        return discover_from_sitemaps(SITE + "/", max_urls=0)


XML = "application/xml"


class SitemapAuditTest(unittest.TestCase):
    def audit(self, responses):
        return sitemap_audit_of(run_discovery(responses))

    def test_syntax_html_and_root_errors(self):
        audit = self.audit({
            f"{SITE}/robots.txt": (200, f"Sitemap: {SITE}/sitemap_index.xml\n", "text/plain"),
            f"{SITE}/sitemap_index.xml": (200, index(f"{SITE}/a.xml", f"{SITE}/b.xml", f"{SITE}/c.xml", f"{SITE}/d.xml"), XML),
            f"{SITE}/a.xml": (200, urlset(f"{SITE}/x/"), XML),
            f"{SITE}/b.xml": (200, f'<?xml version="1.0"?><urlset {NS}><url><loc>{SITE}/y/</loc></urlset>', XML),
            f"{SITE}/c.xml": (200, "<!doctype html><html><body>Hallo</body></html>", "text/html"),
            f"{SITE}/d.xml": (200, '<?xml version="1.0"?><rss><channel/></rss>', XML),
        })
        by_url = {f["url"]: f for f in audit["files"]}
        self.assertEqual(by_url[f"{SITE}/sitemap_index.xml"]["kind"], "index")
        self.assertEqual(by_url[f"{SITE}/sitemap_index.xml"]["entries"], 4)
        self.assertIsNone(by_url[f"{SITE}/a.xml"]["error"])
        self.assertTrue(by_url[f"{SITE}/b.xml"]["error"].startswith("syntax:"))
        self.assertEqual(by_url[f"{SITE}/c.xml"]["error"], "html")
        self.assertEqual(by_url[f"{SITE}/d.xml"]["error"], "root: rss")
        result = evaluate([home()], {"sitemap_audit": audit})["sitemap_syntax"]
        self.assertEqual(result["status"], "error")
        self.assertEqual([s["url"] for s in result["details"]["sitemaps"]], [f"{SITE}/b.xml", f"{SITE}/c.xml", f"{SITE}/d.xml"])
        self.assertIn("HTML in plaats van XML", result["evidence"][1])
        self.assertIn("geo_sitemap_syntax", issue_types(evaluate([home()], {"sitemap_audit": audit})))

    def test_guessed_path_with_html_is_not_a_syntax_error(self):
        # Geen robots.txt: /sitemap.xml is een gok; dat die de homepage geeft is normaal.
        audit = self.audit({
            f"{SITE}/sitemap.xml": (200, "<!doctype html><html></html>", "text/html"),
            f"{SITE}/sitemap_index.xml": (200, urlset(f"{SITE}/x/"), XML),
        })
        checklist = evaluate([home()], {"sitemap_audit": audit})
        self.assertEqual(checklist["sitemap_syntax"]["status"], "ok")
        self.assertEqual(checklist["sitemap_size"]["status"], "ok")

    def test_scope_and_duplicates(self):
        audit = self.audit({
            f"{SITE}/robots.txt": (200, f"Sitemap: {SITE}/a.xml\nSitemap: {SITE}/b.xml\n", "text/plain"),
            f"{SITE}/a.xml": (200, urlset(f"{SITE}/x/", f"{SITE}/y/", "http://www.klant.nl/z/",
                                          "https://shop.klant.nl/p/", "https://ander.nl/q/"), XML),
            f"{SITE}/b.xml": (200, urlset(f"{SITE}/x", f"{SITE}/w/"), XML),
        })
        self.assertEqual(audit["multi_total"], 1)
        self.assertEqual(audit["multi_sample"][0]["sitemaps"], [f"{SITE}/a.xml", f"{SITE}/b.xml"])
        checklist = evaluate([home()], {"sitemap_audit": audit})
        scope = checklist["sitemap_scope"]
        self.assertEqual(scope["status"], "warning")
        self.assertEqual(scope["details"]["outside"], 3)
        self.assertEqual({o["reason"] for o in scope["details"]["origins"]},
                         {"ander protocol", "ander subdomein", "ander domein"})
        self.assertEqual(checklist["sitemap_duplicates"]["status"], "warning")
        self.assertEqual(checklist["sitemap_duplicates"]["details"]["pages"], 1)
        self.assertTrue({"geo_sitemap_scope", "geo_sitemap_duplicates"} <= set(issue_types(checklist)))

    def test_clean_sitemap_is_ok(self):
        audit = self.audit({
            f"{SITE}/robots.txt": (200, f"Sitemap: {SITE}/a.xml\n", "text/plain"),
            f"{SITE}/a.xml": (200, urlset(f"{SITE}/x/", f"{SITE}/y/"), XML),
        })
        checklist = evaluate([home()], {"sitemap_audit": audit})
        for key in ("sitemap_syntax", "sitemap_size", "sitemap_scope", "sitemap_duplicates"):
            self.assertEqual(checklist[key]["status"], "ok", key)
        self.assertEqual(audit["files"][0]["entries"], 2)
        self.assertGreater(audit["files"][0]["bytes"], 0)

    def test_too_large(self):
        audit = {"files": [{"url": f"{SITE}/a.xml", "status": 200, "kind": "urlset", "entries": 50_001, "bytes": 1000},
                           {"url": f"{SITE}/b.xml", "status": 200, "kind": "urlset", "entries": 10, "bytes": 60 * 1024 * 1024},
                           {"url": f"{SITE}/c.xml", "status": 200, "kind": "urlset", "entries": 50_000, "bytes": 1000}],
                 "origins": {SITE: 10}}
        result = evaluate([home()], {"sitemap_audit": audit})["sitemap_size"]
        self.assertEqual(result["status"], "error")
        self.assertEqual([s["url"] for s in result["details"]["sitemaps"]], [f"{SITE}/a.xml", f"{SITE}/b.xml"])

    def test_old_scan_without_audit_is_unknown(self):
        checklist = evaluate([home()], {})
        for key in ("sitemap_syntax", "sitemap_size", "sitemap_scope", "sitemap_duplicates"):
            self.assertEqual(checklist[key]["status"], "unknown", key)
        self.assertNotIn("geo_sitemap_syntax", issue_types(checklist))


class MissingFromSitemapTest(unittest.TestCase):
    def test_ahrefs_page_not_in_sitemap(self):
        pages = [home(), page(f"{SITE}/a/"),
                 page(f"{SITE}/extra/", in_sitemap=False, org_traffic=500),
                 page(f"{SITE}/blog/page/2/", in_sitemap=False),        # hoort er niet in
                 page(f"{SITE}/oud/", in_sitemap=False, indexable=False, indexability_reason="noindex (meta robots)"),
                 page("https://app.klant.nl/login/", in_sitemap=False)]  # ander subdomein
        result = evaluate(pages)["sitemap_missing_pages"]
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["details"]["urls"], [f"{SITE}/extra/"])
        self.assertEqual(result["details"]["valuable"], 1)
        self.assertIn("geo_sitemap_missing_pages", issue_types(evaluate(pages)))

    def test_only_sitemap_pages_or_crawl(self):
        self.assertEqual(evaluate([home(), page(f"{SITE}/a/")])["sitemap_missing_pages"]["status"], "info")
        crawled = [home(in_sitemap=False), page(f"{SITE}/a/", in_sitemap=False)]
        self.assertEqual(evaluate(crawled, discovery_source="crawl")["sitemap_missing_pages"]["status"], "nvt")
        ok = [home(), page(f"{SITE}/a/"), page(f"{SITE}/oud/", in_sitemap=False, indexable=False)]
        self.assertEqual(evaluate(ok)["sitemap_missing_pages"]["status"], "ok")


class SitemapPollutionTest(unittest.TestCase):
    def pages(self):
        job = [{"@type": "JobPosting", "title": "Monteur", "validThrough": "2020-01-01"}]
        return [home(), page(f"{SITE}/a/?ref=x"), page(f"{SITE}/tag/seo/"), page(f"{SITE}/blog/page/2/"),
                page(f"{SITE}/vacature/monteur/", jsonld=job, page_type="vacature"),
                page(f"{SITE}/weg/", indexable=False, indexability_reason="noindex (meta robots)")]

    def test_each_kind_gets_own_issue_and_k24_stays_phase_1(self):
        checklist = evaluate(self.pages())
        self.assertEqual(checklist["sitemap_parameter_urls"]["details"]["urls"], [f"{SITE}/a/?ref=x"])
        self.assertEqual(checklist["sitemap_archive_urls"]["details"]["urls"], [f"{SITE}/tag/seo/", f"{SITE}/blog/page/2/"])
        self.assertEqual(checklist["sitemap_archive_urls"]["details"]["archives"], 1)
        self.assertEqual(checklist["sitemap_expired_jobs"]["details"]["urls"], [f"{SITE}/vacature/monteur/"])
        self.assertEqual(checklist["sitemap_exclusions"]["status"], "warning")
        self.assertIn("1× noindex", checklist["sitemap_exclusions"]["message"])
        self.assertNotIn("parameter", checklist["sitemap_exclusions"]["message"])
        issues = issue_types(checklist)
        for key in ("geo_sitemap_parameter_urls", "geo_sitemap_archive_urls", "geo_sitemap_expired_jobs"):
            self.assertIn(key, issues)
            self.assertTrue(issues[key]["details"]["data"]["urls"])
        self.assertNotIn("geo_sitemap_exclusions", issues)

    def test_clean_and_no_sitemap(self):
        checklist = evaluate([home(), page(f"{SITE}/a/")])
        for key in ("sitemap_parameter_urls", "sitemap_archive_urls", "sitemap_expired_jobs"):
            self.assertEqual(checklist[key]["status"], "ok", key)
        crawled = evaluate([home(in_sitemap=False)], discovery_source="crawl")
        self.assertEqual(crawled["sitemap_parameter_urls"]["status"], "unknown")


class TrustLinksTest(unittest.TestCase):
    def site(self, **targets):
        links = {"terms": f"{SITE}/voorwaarden/", "privacy": f"{SITE}/privacy/", "contact": f"{SITE}/contact/"}
        nap = {"phones": ["+31201234567"]}
        return [home(signals={"links": links, **nap})] + list(targets.values())

    def test_broken_and_redirecting_targets_from_scan(self):
        pages = self.site(
            terms=page(f"{SITE}/voorwaarden/", status_code=404, page_type="juridisch"),
            privacy=page(f"{SITE}/privacy/", status_code=301, page_type="juridisch",
                         redirect_chain=[{"status": 301}, {"status": 200, "final": True}],
                         final_url=f"{SITE}/privacyverklaring/"),
            contact=page(f"{SITE}/contact/", page_type="contact"),
        )
        checklist = evaluate(pages)
        self.assertEqual(checklist["trust_terms"]["status"], "error")
        self.assertIn("status 404", checklist["trust_terms"]["message"])
        self.assertEqual(checklist["trust_privacy"]["status"], "warning")
        self.assertEqual(checklist["trust_privacy"]["details"]["final_url"], f"{SITE}/privacyverklaring/")
        self.assertEqual(checklist["trust_contact"]["status"], "ok")
        issues = issue_types(checklist)
        self.assertEqual(issues["geo_trust_terms"]["severity"], "hoog")
        self.assertNotIn("geo_trust_contact", issues)

    def test_status_from_extras_and_old_scans(self):
        pages = self.site()
        extras = {"trust_links": {
            "terms": {"url": f"{SITE}/voorwaarden/", "status": 200, "final_url": f"{SITE}/voorwaarden/", "redirected": False},
            "privacy": {"url": f"{SITE}/privacy/", "status": None, "error": "time-out"},
            "contact": {"url": f"{SITE}/contact/", "status": 500},
        }}
        checklist = evaluate(pages, extras)
        self.assertEqual(checklist["trust_terms"]["status"], "ok")
        self.assertIn("status 200", checklist["trust_terms"]["message"])
        self.assertEqual(checklist["trust_privacy"]["status"], "error")
        self.assertIn("niet bereikbaar", checklist["trust_privacy"]["message"])
        self.assertEqual(checklist["trust_contact"]["status"], "error")
        # Oude scan: geen status bekend → zoals voorheen alleen 'link gevonden'.
        old = evaluate(pages, {})
        self.assertEqual((old["trust_terms"]["status"], old["trust_privacy"]["status"], old["trust_contact"]["status"]),
                         ("ok", "ok", "ok"))

    def test_check_trust_links_fetches_only_pages_outside_the_scan(self):
        requested = []

        def handler(request):
            requested.append(str(request.url))
            if request.url.path == "/privacy/":
                return httpx.Response(301, headers={"location": f"{SITE}/privacyverklaring/"})
            return httpx.Response(200, text="ok")

        pages = self.site(contact=page(f"{SITE}/contact/", page_type="contact"))
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, \
                patch.object(geo_checks, "is_safe_external_url", return_value=True):
            result = check_trust_links(pages, get=client.get)
        self.assertEqual(set(result), {"terms", "privacy"})
        self.assertEqual(result["terms"]["status"], 200)
        self.assertFalse(result["terms"]["redirected"])
        self.assertTrue(result["privacy"]["redirected"])
        self.assertEqual(result["privacy"]["final_url"], f"{SITE}/privacyverklaring/")
        self.assertNotIn(f"{SITE}/contact/", requested)


class PaginationTest(unittest.TestCase):
    def test_parts(self):
        self.assertEqual(pagination_parts(f"{SITE}/blog/page/3/"), ("www.klant.nl/blog", 3))
        self.assertEqual(pagination_parts(f"{SITE}/winkel/?orderby=prijs&paged=2"), ("www.klant.nl/winkel?orderby=prijs", 2))
        self.assertIsNone(pagination_parts(f"{SITE}/?p=123"))
        self.assertIsNone(pagination_parts(f"{SITE}/blog/"))

    def test_missing_next_link_and_broken_page(self):
        blog = page(f"{SITE}/blog/", page_type="overzicht", signals={},
                    outlinks=[f"{SITE}/blog/page/2/", f"{SITE}/blog/page/3/", f"{SITE}/blog/page/5/"])
        p2 = page(f"{SITE}/blog/page/2/", page_type="archief", signals={}, outlinks=[f"{SITE}/blog/"])
        p5 = page(f"{SITE}/blog/page/5/", status_code=404, page_type=None)
        result = evaluate([home(), blog, p2, p5])["pagination"]
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["details"]["broken"], [{"url": f"{SITE}/blog/page/5/", "status": 404}])
        self.assertEqual(result["details"]["missing_links"], [{"url": f"{SITE}/blog/page/2/", "next_page": 3}])
        self.assertIn("geo_pagination", issue_types(evaluate([home(), blog, p2, p5])))

    def test_page_two_not_linked_is_warning(self):
        blog = page(f"{SITE}/blog/", page_type="overzicht", outlinks=[f"{SITE}/blog/page/3/"])
        result = evaluate([home(), blog])["pagination"]
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["details"]["missing_links"], [{"url": f"{SITE}/blog/", "next_page": 2}])

    def test_complete_series_and_none(self):
        blog = page(f"{SITE}/blog/", page_type="overzicht", outlinks=[f"{SITE}/blog/page/2/"])
        p2 = page(f"{SITE}/blog/page/2/", page_type="archief", outlinks=[f"{SITE}/blog/"])
        self.assertEqual(evaluate([home(), blog, p2])["pagination"]["status"], "ok")
        self.assertEqual(evaluate([home(), page(f"{SITE}/a/")])["pagination"]["status"], "nvt")


class LinkGraphChecksTest(unittest.TestCase):
    """K10 (alleen dofollow), K11 (alleen nofollow), K12 (alleen van niet-indexeerbare pagina's)."""

    def pages(self):
        return [
            home(outlinks=[f"{SITE}/a/", f"{SITE}/b/", f"{SITE}/c/", f"{SITE}/weg/"],
                 signals={"nofollow_outlinks": [f"{SITE}/b/", f"{SITE}/c/"]}),
            page(f"{SITE}/a/", outlinks=[f"{SITE}/b/"], signals={"nofollow_outlinks": []}),
            page(f"{SITE}/b/", signals={"nofollow_outlinks": []}),
            page(f"{SITE}/c/", signals={"nofollow_outlinks": []}),
            page(f"{SITE}/weg/", indexable=False, indexability_reason="noindex (meta robots)",
                 outlinks=[f"{SITE}/d/"], signals={"nofollow_outlinks": []}),
            page(f"{SITE}/d/", signals={"nofollow_outlinks": []}),
        ]

    def test_counts(self):
        checklist = evaluate(self.pages())
        # /a/: 1 dofollow (home); /b/: home nofollow + /a/ dofollow = 1 dofollow; /d/: alleen via /weg/.
        self.assertEqual(checklist["single_inlink"]["evidence"], [f"{SITE}/a/", f"{SITE}/b/", f"{SITE}/d/"])
        self.assertTrue(checklist["single_inlink"]["details"]["nofollow_known"])
        self.assertEqual(checklist["nofollow_inlinks"]["details"]["urls"], [f"{SITE}/c/"])
        self.assertEqual(checklist["nonindexable_inlinks"]["details"]["urls"], [f"{SITE}/d/"])
        issues = issue_types(checklist)
        self.assertTrue({"geo_single_inlink", "geo_nofollow_inlinks", "geo_nonindexable_inlinks"} <= set(issues))

    def test_single_inlink_counts_only_dofollow(self):
        # Twee linkende pagina's, waarvan één nofollow: telt als één dofollow-link.
        pages = [home(outlinks=[f"{SITE}/a/"], signals={"nofollow_outlinks": [f"{SITE}/a/"]}),
                 page(f"{SITE}/b/", outlinks=[f"{SITE}/a/"], signals={"nofollow_outlinks": []}),
                 page(f"{SITE}/a/", inlinks=2, signals={"nofollow_outlinks": []})]
        result = evaluate(pages)["single_inlink"]
        self.assertIn(f"{SITE}/a/", result["evidence"])
        self.assertIn("dofollow", result["message"])

    def test_clean(self):
        pages = [home(outlinks=[f"{SITE}/a/"], signals={"nofollow_outlinks": []}),
                 page(f"{SITE}/b/", outlinks=[f"{SITE}/a/"], signals={"nofollow_outlinks": []}),
                 page(f"{SITE}/a/", outlinks=[f"{SITE}/b/"], signals={"nofollow_outlinks": []})]
        pages[0].outlinks.append(f"{SITE}/b/")
        checklist = evaluate(pages)
        for key in ("single_inlink", "nofollow_inlinks", "nonindexable_inlinks"):
            self.assertEqual(checklist[key]["status"], "ok", key)

    def test_old_data_without_nofollow(self):
        pages = [home(outlinks=[f"{SITE}/a/"]), page(f"{SITE}/a/", inlinks=1)]
        checklist = evaluate(pages)
        self.assertEqual(checklist["nofollow_inlinks"]["status"], "unknown")
        self.assertEqual(checklist["single_inlink"]["evidence"], [f"{SITE}/a/"])  # alle links, zoals voorheen
        self.assertFalse(checklist["single_inlink"]["details"]["nofollow_known"])
        self.assertEqual(checklist["uncrawlable_links"]["status"], "unknown")
        self.assertNotIn("geo_nofollow_inlinks", issue_types(checklist))
        crawl = evaluate(pages, discovery_source="crawl")
        self.assertEqual(crawl["nonindexable_inlinks"]["status"], "nvt")


HTML = """<html><body>
<a href="/diensten/">Diensten</a>
<a href="/diensten/" rel="nofollow">Diensten</a>
<a href="/login/" rel="nofollow noopener">Inloggen</a>
<a onclick="location.href='/offerte/'">Offerte</a>
<a href="javascript:openMenu()">Menu</a>
<a href="javascript:void(0)">Toggle</a>
<a href="#" onclick="window.open('/brochure/')">Brochure</a>
<a href="#top">Naar boven</a>
<div class="kaart" data-href="/projecten/">Projecten</div>
<button onclick="window.location='https://extern.nl/x'">Extern</button>
<a id="anker"></a>
<a href="/plaatje/"><img src="/p.jpg" alt="Plaatje"></a>
</body></html>"""


class ExtractTest(unittest.TestCase):
    def setUp(self):
        self.signals = extract_geo(HTML, f"{SITE}/", "klant.nl").signals

    def test_nofollow_only_when_never_dofollow(self):
        self.assertEqual(self.signals["nofollow_outlinks"], [f"{SITE}/login/"])

    def test_uncrawlable_links(self):
        kinds = [(u["kind"], u["target"]) for u in self.signals["uncrawlable_links"]]
        self.assertEqual(kinds, [
            ("no_href", f"{SITE}/offerte/"),
            ("javascript", None),
            ("hash_onclick", f"{SITE}/brochure/"),
            ("onclick_element", f"{SITE}/projecten/"),
        ])
        self.assertEqual(self.signals["uncrawlable_links_count"], 4)


class UncrawlableTest(unittest.TestCase):
    def test_warning_with_examples_and_ok(self):
        found = {"uncrawlable_links_count": 2, "uncrawlable_links": [
            {"kind": "javascript", "tag": "a", "target": None, "snippet": "javascript:go()"},
            {"kind": "onclick_element", "tag": "div", "target": f"{SITE}/x/", "snippet": "/x/"}]}
        pages = [home(signals={"uncrawlable_links_count": 0, "uncrawlable_links": []}), page(f"{SITE}/a/", signals=found)]
        result = evaluate(pages)["uncrawlable_links"]
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["details"]["links"], 2)
        self.assertEqual(result["details"]["examples"][0]["kind"], 'href="javascript:…"')
        self.assertIn("geo_uncrawlable_links", issue_types(evaluate(pages)))
        clean = [home(signals={"uncrawlable_links_count": 0, "uncrawlable_links": []})]
        self.assertEqual(evaluate(clean)["uncrawlable_links"]["status"], "ok")


class SsrSubpagesTest(unittest.TestCase):
    def test_subpages_get_own_issue_home_stays_phase_1(self):
        ai = {"checks": [{"key": "ssr_content", "status": "warning", "message": "Homepage heeft weinig tekst."}]}
        pages = [home(), page(f"{SITE}/dienst/", word_count=90), page(f"{SITE}/b/", page_type="blog")]
        checklist = evaluate(pages, ai_checks=ai)
        self.assertEqual(checklist["ssr_content"]["status"], "warning")
        self.assertEqual(checklist["ssr_subpages"]["status"], "warning")
        self.assertEqual(checklist["ssr_subpages"]["details"]["few_words"], 1)
        issues = issue_types(checklist)
        self.assertIn("geo_ssr_subpages", issues)
        self.assertNotIn("geo_ssr_content", issues)  # homepage: fase 1 (ai_ssr_content)

    def test_enough_text_is_ok(self):
        self.assertEqual(evaluate([home(), page(f"{SITE}/dienst/")])["ssr_subpages"]["status"], "ok")


class CatalogAndSectionsTest(unittest.TestCase):
    CODES = {
        "geo_sitemap_syntax": "S1.2", "geo_sitemap_size": "S3.1", "geo_sitemap_scope": "S3.2",
        "geo_sitemap_duplicates": "S3.3", "geo_sitemap_missing_pages": "S3.5",
        "geo_sitemap_parameter_urls": "K2.1", "geo_sitemap_archive_urls": "K2.2", "geo_sitemap_expired_jobs": "K2.3",
        "geo_sitemap_exclusions": "K2.4", "geo_nofollow_inlinks": "K11.1", "geo_nonindexable_inlinks": "K12.1",
        "geo_uncrawlable_links": "K13.1", "geo_ssr_subpages": "B3.1", "geo_trust_terms": "E4.1",
        "geo_trust_privacy": "E4.2", "geo_trust_contact": "E5.1", "geo_pagination": "K7.1",
    }

    def test_codes_ruleset_and_topics(self):
        self.assertGreaterEqual(RULESET_VERSION, 6)
        for issue_type, code in self.CODES.items():
            with self.subTest(issue_type=issue_type):
                self.assertIn(issue_type, ISSUE_TYPES)
                self.assertEqual(entry_for(issue_type).code, code)
                if issue_type != "geo_sitemap_exclusions":
                    # Nieuw, of sinds regelset 6 anders gemeten (K10, K7.1, E4/E5).
                    self.assertEqual(ISSUE_TYPE_SINCE[issue_type], 6)
                    self.assertFalse(issue_checkable(issue_type))
                if issue_type not in {"geo_sitemap_exclusions", "geo_trust_terms", "geo_trust_privacy",
                                      "geo_trust_contact", "geo_pagination"}:
                    self.assertNotEqual(topic_for(issue_type), "other")

    def test_sections_follow_document(self):
        self.assertEqual([k for k, _ in SECTIONS], ["sitemaps", "schema", "entiteit", "crawl", "ai", "lokaal"])
        self.assertEqual(dict(SECTIONS)["sitemaps"], "Sitemaps")
        for key in ("nap_gmb", "gmb_claimed", "bing_places_claimed", "directories_consistent", "bing_webmaster", "indexnow"):
            self.assertEqual(ITEMS[key].section, "lokaal", key)
        self.assertEqual(ITEMS["sitemap_xml"].section, "sitemaps")
        merged = merge_checklist({}, {}, is_webshop=False)
        self.assertEqual(merged["sections"][0]["label"], "Sitemaps")
        self.assertEqual(merged["sections"][-1]["label"], "Lokaal & extern")
        self.assertEqual(sum(len(s["items"]) for s in merged["sections"]), len(ITEMS))


if __name__ == "__main__":
    unittest.main()
