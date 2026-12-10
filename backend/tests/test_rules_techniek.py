"""Fase 1-regels ronde 2, blok Techniek (T-codes): services/rules_techniek.py en rule_status."""
import unittest

from app.features.launch_checklist.services import issues as issues_module
from app.features.launch_checklist.services import rules_performance, rules_techniek
from app.features.launch_checklist.services.issues import ISSUE_TYPE_SINCE, ISSUE_TYPES, RULESET_VERSION
from app.features.launch_checklist.services.rules_techniek import (
    rule_canonical_conflicts,
    rule_dev_host,
    rule_insecure_form,
    rule_internal_nofollow,
    rule_lang_hreflang_mismatch,
    rule_redirect_details,
    rule_robots_meta,
    rule_security_headers,
    rule_unsafe_blank_links,
    rule_url_structure,
)
from tests.test_phase1_issues import SITE, CatalogTest, hl, of_type, page, run_all, types

ALL_HEADERS = {
    "strict-transport-security": "max-age=31536000",
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",
    "content-security-policy": "default-src 'self'",
    "referrer-policy": "strict-origin-when-cross-origin",
}
# Alles wat ronde 2 in `facts` zet, met waarden die geen melding geven.
CLEAN_FACTS = {
    "canonical_count": 1, "canonicals": [], "header_canonical": None, "meta_refresh": None,
    "viewport": "width=device-width, initial-scale=1", "nofollow_internal_count": 0, "nofollow_internal": [],
    "blank_no_noopener_count": 0, "blank_no_noopener": [], "insecure_forms": [], "dev_refs": [],
    "dates": {}, "headers": dict(ALL_HEADERS), "lastmod": None,
}


def redirect(path, target_path, *, status=301, final_status=200, **kw):
    """Pagina die via één redirect naar `target_path` gaat."""
    url, target = SITE + path, SITE + target_path
    return page(
        path, status_code=status, final_url=target, indexable=False, indexability_reason=f"Redirect ({status})",
        redirect_chain=[{"url": url, "status": status, "location": target},
                        {"url": target, "status": final_status, "final": True}],
        **kw,
    )


def with_facts(path, **facts):
    return page(path, canonical=SITE + path, facts={**CLEAN_FACTS, **facts})


class TimeoutTest(unittest.TestCase):
    def test_timeout_is_its_own_type(self):
        issues = run_all([page("/traag/", status_code=None, final_url=None, error="Timeout", indexable=False)])
        self.assertEqual(types(of_type(issues, "fetch_timeout")), ["fetch_timeout"])
        self.assertEqual(of_type(issues, "fetch_error"), [])
        timeout = of_type(issues, "fetch_timeout")[0]
        self.assertEqual((timeout["severity"], timeout["details"]), ("hoog", {"error": "Timeout"}))

    def test_other_errors_stay_fetch_error(self):
        issues = run_all([page("/x/", status_code=None, final_url=None, error="Verbindingsfout: ConnectError")])
        self.assertEqual(len(of_type(issues, "fetch_error")), 1)
        self.assertEqual(of_type(issues, "fetch_timeout"), [])


class RedirectTest(unittest.TestCase):
    def test_redirect_to_broken_replaces_status_4xx(self):
        issues = run_all([redirect("/oud/", "/weg/", final_status=404)])
        self.assertEqual(len(of_type(issues, "redirect_to_broken")), 1)
        self.assertEqual(of_type(issues, "status_4xx"), [])
        issue = of_type(issues, "redirect_to_broken")[0]
        self.assertEqual(issue["severity"], "hoog")
        self.assertEqual(issue["details"]["status"], 404)
        self.assertEqual(issue["details"]["final_url"], SITE + "/weg/")
        # Ook een 5xx-eindpunt wordt redirect_to_broken, geen status_5xx.
        issues = run_all([redirect("/oud/", "/stuk/", final_status=500)])
        self.assertEqual((len(of_type(issues, "redirect_to_broken")), of_type(issues, "status_5xx")), (1, []))

    def test_direct_404_stays_status_4xx(self):
        issues = run_all([page("/weg/", status_code=404)])
        self.assertEqual(len(of_type(issues, "status_4xx")), 1)
        self.assertEqual(of_type(issues, "redirect_to_broken"), [])

    def test_loop_by_duplicate_url(self):
        a, b = SITE + "/a/", SITE + "/b/"
        p = page("/a/", status_code=301, final_url=a, indexable=False, redirect_chain=[
            {"url": a, "status": 301, "location": b}, {"url": b, "status": 301, "location": a},
            {"url": a, "status": 301, "location": b}, {"url": b, "status": 301, "final": True}])
        issues = run_all([p])
        self.assertEqual(len(of_type(issues, "redirect_loop")), 1)
        self.assertEqual(of_type(issues, "redirect_loop")[0]["severity"], "hoog")
        # De lus wint van de keten en van 'tijdelijk'.
        self.assertEqual(of_type(issues, "redirect_chain"), [])

    def test_loop_by_too_many_redirects_and_self_redirect(self):
        chain = [{"url": f"{SITE}/{i}/", "status": 301, "location": f"{SITE}/{i + 1}/"} for i in range(11)]
        chain.append({"url": f"{SITE}/11/", "status": 301, "final": True})
        p = page("/0/", status_code=301, final_url=f"{SITE}/11/", indexable=False, redirect_chain=chain,
                 error="Te veel redirects.")
        self.assertEqual(types(rule_redirect_details([p], {})), ["redirect_loop"])
        me = SITE + "/zelf/"
        p = page("/zelf/", status_code=301, final_url=me, indexable=False, redirect_chain=[
            {"url": me, "status": 301, "location": me}, {"url": me, "status": 301, "final": True}])
        self.assertEqual(types(rule_redirect_details([p], {})), ["redirect_loop"])

    def test_normal_redirect_is_no_loop(self):
        self.assertEqual(rule_redirect_details_types(redirect("/oud/", "/nieuw/")), [])
        self.assertEqual(rule_redirect_details_types(page("/")), [])

    def test_temporary(self):
        issues = list(rule_redirect_details([redirect("/oud/", "/nieuw/", status=302)], {}))
        self.assertEqual(types(issues), ["redirect_temporary"])
        self.assertEqual(issues[0]["details"], {"redirects": [{"url": SITE + "/oud/", "status": 302}],
                                                "final_url": SITE + "/nieuw/"})
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(rule_redirect_details_types(redirect("/oud/", "/nieuw/", status=307)), ["redirect_temporary"])
        self.assertEqual(rule_redirect_details_types(redirect("/oud/", "/nieuw/", status=308)), [])

    def test_with_traffic(self):
        issues = list(rule_redirect_details([redirect("/oud/", "/nieuw/", org_traffic=40)], {}))
        self.assertEqual(types(issues), ["redirect_with_traffic"])
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(issues[0]["details"], {"org_traffic": 40, "final_url": SITE + "/nieuw/", "hops": 1})
        self.assertEqual(rule_redirect_details_types(redirect("/oud/", "/nieuw/", org_traffic=0)), [])
        # Naar een kapotte pagina: dat is redirect_to_broken, niet ook nog 'met verkeer'.
        broken = redirect("/oud/", "/weg/", final_status=404, org_traffic=40)
        self.assertEqual(rule_redirect_details_types(broken), [])
        self.assertEqual(len(of_type(run_all([broken]), "redirect_to_broken")), 1)

    def test_meta_refresh(self):
        issues = of_type(run_all([with_facts("/a/", meta_refresh="0; url=https://www.klant.nl/b/")]), "meta_refresh")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(issues[0]["details"], {"meta_refresh": "0; url=https://www.klant.nl/b/"})
        self.assertEqual(of_type(run_all([with_facts("/a/")]), "meta_refresh"), [])


def rule_redirect_details_types(p):
    return types(rule_redirect_details([p], {}))


class DevHostTest(unittest.TestCase):
    def test_per_page(self):
        p = with_facts("/a/", dev_refs=["https://staging.klant.nl/wp-content/logo.png", "https://staging.klant.nl/x/"])
        issues = list(rule_dev_host([p, with_facts("/b/")], {}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["url"], SITE + "/a/")
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(issues[0]["details"]["hosts"], ["staging.klant.nl"])
        self.assertEqual(len(issues[0]["details"]["refs"]), 2)

    def test_template_host_is_one_site_wide_issue(self):
        pages = [with_facts(f"/p{i}/", dev_refs=["https://klant.test/style.css"]) for i in range(12)]
        pages[0].facts = {**CLEAN_FACTS, "dev_refs": ["https://klant.test/style.css", "http://localhost:8080/x"]}
        issues = list(rule_dev_host(pages, {}))
        site = [i for i in issues if i["page_id"] is None]
        self.assertEqual(len(site), 1)
        self.assertEqual(site[0]["details"]["host"], "klant.test")
        self.assertEqual(site[0]["details"]["page_count"], 12)
        per_page = [i for i in issues if i["page_id"] is not None]
        self.assertEqual([(i["url"], i["details"]["hosts"]) for i in per_page], [(SITE + "/p0/", ["localhost"])])

    def test_no_refs(self):
        self.assertEqual(list(rule_dev_host([with_facts("/a/")], {})), [])


class CanonicalTest(unittest.TestCase):
    def test_multiple_different(self):
        p = with_facts("/a/", canonical_count=2, canonicals=[SITE + "/a/", SITE + "/b/"])
        issues = of_type(rule_canonical_conflicts([p], {}), "canonical_multiple")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(issues[0]["details"]["canonicals"], [SITE + "/a/", SITE + "/b/"])
        self.assertEqual(issues[0]["details"]["canonical_count"], 2)

    def test_multiple_same_target_is_fine(self):
        p = with_facts("/a/", canonical_count=2, canonicals=[SITE + "/a/", "/a"])
        self.assertEqual(list(rule_canonical_conflicts([p], {})), [])

    def test_header_conflicts_with_tag(self):
        p = with_facts("/a/", header_canonical=SITE + "/b/")
        issues = of_type(rule_canonical_conflicts([p], {}), "canonical_multiple")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"]["header_canonical"], SITE + "/b/")
        self.assertEqual(list(rule_canonical_conflicts([with_facts("/a/", header_canonical=SITE + "/a")], {})), [])

    def test_protocol(self):
        p = page("/a/", canonical="http://www.klant.nl/a/")
        issues = of_type(run_all([p]), "canonical_protocol")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"canonical": "http://www.klant.nl/a/", "page_url": SITE + "/a/"})
        self.assertEqual(of_type(run_all([page("/a/", canonical=SITE + "/a/")]), "canonical_protocol"), [])
        # Ander pad is canonical_mismatch, geen protocolpunt.
        self.assertEqual(of_type(run_all([page("/a/", canonical="http://www.klant.nl/b/")]), "canonical_protocol"), [])

    def test_protocol_site_wide(self):
        pages = [page(f"/p{i}/", canonical=f"http://www.klant.nl/p{i}/") for i in range(12)]
        issues = of_type(run_all(pages), "canonical_protocol")
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual(issues[0]["details"]["page_count"], 12)


class LinksTest(unittest.TestCase):
    def test_no_outlinks(self):
        issues = of_type(run_all([page("/a/", internal_links=0, external_links=0)]), "no_outlinks")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"internal_links": 0, "external_links": 0})
        self.assertEqual(of_type(run_all([page("/a/", internal_links=3, external_links=0)]), "no_outlinks"), [])
        # Onbekend (pagina-object zonder de velden): niets.
        self.assertEqual(of_type(run_all([page("/a/")]), "no_outlinks"), [])
        self.assertEqual(of_type(run_all([page("/a/", internal_links=0, external_links=0, indexable=False)]),
                                 "no_outlinks"), [])

    def test_internal_nofollow(self):
        p = with_facts("/a/", nofollow_internal_count=2, nofollow_internal=[SITE + "/login/", SITE + "/x/"])
        issues = list(rule_internal_nofollow([p], {}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"count": 2, "links": [SITE + "/login/", SITE + "/x/"]})
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(list(rule_internal_nofollow([with_facts("/a/")], {})), [])

    def test_internal_nofollow_template(self):
        pages = [with_facts(f"/p{i}/", nofollow_internal_count=1, nofollow_internal=[SITE + "/login/"])
                 for i in range(12)]
        issues = list(rule_internal_nofollow(pages, {}))
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["page_id"])
        self.assertEqual(issues[0]["details"]["links"], [SITE + "/login/"])
        self.assertEqual(issues[0]["details"]["page_count"], 12)

    def test_unsafe_blank_links(self):
        p = with_facts("/a/", blank_no_noopener_count=1, blank_no_noopener=["https://facebook.com/klant"])
        issues = list(rule_unsafe_blank_links([p], {}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertIn("Moderne browsers", issues[0]["description"])
        self.assertEqual(issues[0]["details"], {"count": 1, "links": ["https://facebook.com/klant"]})
        self.assertEqual(list(rule_unsafe_blank_links([with_facts("/a/")], {})), [])

    def test_insecure_form(self):
        p = with_facts("/contact/", insecure_forms=["http://www.klant.nl/verstuur.php"])
        issues = list(rule_insecure_form([p], {}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "hoog")
        self.assertEqual(issues[0]["details"], {"count": 1, "links": ["http://www.klant.nl/verstuur.php"]})
        self.assertEqual(list(rule_insecure_form([with_facts("/contact/")], {})), [])


class LangTest(unittest.TestCase):
    def test_invalid(self):
        issues = of_type(run_all([page("/", lang="nl_NL"), page("/a/", lang="nl-NL")]), "lang_invalid")
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual(issues[0]["details"], {"values": ["nl_NL"], "urls": [SITE + "/"]})
        for value in ("nl", "nl-NL", "en-GB", None, ""):
            self.assertEqual(of_type(run_all([page("/", lang=value)]), "lang_invalid"), [], value)

    def test_hreflang_mismatch(self):
        links = hl(("nl-NL", SITE + "/"), ("en-GB", SITE + "/en/"), ("x-default", SITE + "/"))
        issues = list(rule_lang_hreflang_mismatch([page("/", lang="en", hreflang=links)], {}))
        self.assertEqual(types(issues), ["lang_hreflang_mismatch"])
        self.assertEqual(issues[0]["details"], {"lang": "en", "hreflang": ["nl-NL"]})
        for lang in ("nl", "nl-NL", "nl-BE"):
            self.assertEqual(list(rule_lang_hreflang_mismatch([page("/", lang=lang, hreflang=links)], {})), [], lang)
        # Zonder hreflang naar zichzelf is er niets te vergelijken.
        other = hl(("en-GB", SITE + "/en/"))
        self.assertEqual(list(rule_lang_hreflang_mismatch([page("/", lang="en", hreflang=other)], {})), [])


class SecurityHeadersTest(unittest.TestCase):
    def test_missing_everywhere_is_one_site_wide_issue_per_header(self):
        pages = [with_facts("/", headers={}), with_facts("/a/", headers={})]
        issues = list(rule_security_headers(pages, {}))
        self.assertEqual(sorted(types(issues)), ["header_csp_missing", "header_hsts_missing",
                                                  "header_referrer_policy", "header_xcto_missing",
                                                  "header_xfo_missing"])
        self.assertTrue(all(i["page_id"] is None for i in issues))
        hsts = of_type(issues, "header_hsts_missing")[0]
        self.assertEqual(hsts["severity"], "middel")
        self.assertEqual((hsts["details"]["page_count"], hsts["details"]["total"]), (2, 2))
        self.assertEqual({i["severity"] for i in issues if i["issue_type"] != "header_hsts_missing"}, {"laag"})

    def test_missing_on_one_page_is_per_page(self):
        pages = [with_facts("/"), with_facts("/a/"), with_facts("/b/", headers={**ALL_HEADERS, "x-content-type-options": ""})]
        issues = list(rule_security_headers(pages, {}))
        self.assertEqual([(i["issue_type"], i["url"]) for i in issues], [("header_xcto_missing", SITE + "/b/")])

    def test_complete_headers_give_nothing(self):
        self.assertEqual(list(rule_security_headers([with_facts("/"), with_facts("/a/")], {})), [])

    def test_frame_ancestors_replaces_x_frame_options(self):
        headers = {**ALL_HEADERS, "x-frame-options": None, "content-security-policy": "frame-ancestors 'self'"}
        self.assertEqual(list(rule_security_headers([with_facts("/", headers=headers)], {})), [])
        headers = {**ALL_HEADERS, "x-frame-options": None}
        self.assertEqual(types(rule_security_headers([with_facts("/", headers=headers)], {})), ["header_xfo_missing"])

    def test_hsts_only_on_https(self):
        url = "http://www.klant.nl/"
        p = page("/", url=url, final_url=url, canonical=url,
                 facts={**CLEAN_FACTS, "headers": {**ALL_HEADERS, "strict-transport-security": None}})
        self.assertEqual(list(rule_security_headers([p], {})), [])

    def test_weak_referrer_policy(self):
        for value, expected in (("unsafe-url", ["header_referrer_policy"]),
                                ("no-referrer, no-referrer-when-downgrade", ["header_referrer_policy"]),
                                ("no-referrer-when-downgrade, strict-origin-when-cross-origin", []),
                                ("same-origin", [])):
            p = with_facts("/", headers={**ALL_HEADERS, "referrer-policy": value})
            issues = list(rule_security_headers([p], {}))
            self.assertEqual(types(issues), expected, value)
        issue = list(rule_security_headers([with_facts("/", headers={**ALL_HEADERS, "referrer-policy": "unsafe-url"})], {}))[0]
        self.assertEqual(issue["details"], {"header": "Referrer-Policy", "value": "unsafe-url"})

    def test_without_headers_nothing(self):
        self.assertEqual(list(rule_security_headers([page("/"), page("/a/", facts={})], {})), [])


class RobotsMetaTest(unittest.TestCase):
    def noindex(self, path="/x/", **kw):
        kw.setdefault("meta_robots", "noindex")
        return page(path, indexable=False, indexability_reason="noindex (meta robots)", **kw)

    def test_noindex_outside_sitemap(self):
        issues = run_all([self.noindex(in_sitemap=False)])
        self.assertEqual(len(of_type(issues, "noindex_page")), 1)
        self.assertEqual(of_type(issues, "noindex_page")[0]["severity"], "laag")
        self.assertEqual(of_type(issues, "noindex_in_sitemap"), [])

    def test_noindex_in_sitemap_is_not_noindex_page(self):
        issues = run_all([self.noindex(in_sitemap=True)])
        self.assertEqual(len(of_type(issues, "noindex_in_sitemap")), 1)
        self.assertEqual(of_type(issues, "noindex_page"), [])

    def test_noindex_with_traffic_wins(self):
        issues = run_all([self.noindex(in_sitemap=True, org_traffic=120)])
        self.assertEqual(len(of_type(issues, "noindex_with_traffic")), 1)
        for t in ("noindex_in_sitemap", "noindex_page", "noindex_nofollow"):
            self.assertEqual(of_type(issues, t), [], t)
        issue = list(rule_robots_meta([self.noindex(org_traffic=120)], {}))[0]
        self.assertEqual(issue["severity"], "hoog")
        self.assertEqual(issue["details"], {"org_traffic": 120, "nofollow": False, "reason": "noindex (meta robots)"})

    def test_noindex_via_x_robots_tag_with_nofollow(self):
        p = page("/x/", indexable=False, indexability_reason="noindex (X-Robots-Tag)", in_sitemap=False,
                 facts={"headers": {"x-robots-tag": "noindex, nofollow"}})
        self.assertEqual(types(rule_robots_meta([p], {})), ["noindex_nofollow"])

    def test_noindex_nofollow_not_also_nofollow_page(self):
        issues = run_all([self.noindex(meta_robots="noindex,nofollow", in_sitemap=False)])
        self.assertEqual(len(of_type(issues, "noindex_nofollow")), 1)
        self.assertEqual(of_type(issues, "nofollow_page"), [])
        self.assertEqual(of_type(issues, "noindex_page"), [])

    def test_nofollow_page(self):
        issues = list(rule_robots_meta([page("/a/", meta_robots="index, nofollow")], {}))
        self.assertEqual(types(issues), ["nofollow_page"])
        p = page("/a/", facts={"headers": {"x-robots-tag": "googlebot: nofollow"}})
        self.assertEqual(types(rule_robots_meta([p], {})), ["nofollow_page"])
        self.assertEqual(list(rule_robots_meta([page("/a/", meta_robots="index, follow")], {})), [])
        self.assertEqual(list(rule_robots_meta([page("/a/")], {})), [])


class UrlStructureTest(unittest.TestCase):
    def url_types(self, path, **kw):
        return types(rule_url_structure([page(path, **kw)], {}))

    def test_clean_url(self):
        self.assertEqual(self.url_types("/diensten/seo-audit/"), [])
        self.assertEqual(self.url_types("/p/?a=1&b=2&c=3"), [])

    def test_double_slash(self):
        self.assertEqual(self.url_types("/diensten//seo/"), ["url_double_slash"])

    def test_many_params(self):
        issues = list(rule_url_structure([page("/p/?a=1&b=2&c=3&d=4")], {}))
        self.assertEqual(types(issues), ["url_many_params"])
        self.assertEqual(issues[0]["details"], {"params": 4, "keys": ["a", "b", "c", "d"]})

    def test_characters(self):
        issues = list(rule_url_structure([page("/Over_Ons/")], {}))
        self.assertEqual(types(issues), ["url_characters"])
        self.assertEqual(issues[0]["details"], {"path": "/Over_Ons/", "problems": ["hoofdletters", "underscores"]})
        self.assertEqual(list(rule_url_structure([page("/caf%C3%A9 bar/")], {}))[0]["details"]["problems"],
                         ["spaties", "bijzondere tekens"])

    def test_too_long(self):
        path = "/" + "a" * 100 + "/"
        self.assertGreater(len(SITE + path), 115)
        issues = list(rule_url_structure([page(path)], {}))
        self.assertEqual(types(issues), ["url_too_long"])
        self.assertEqual(issues[0]["details"], {"length": len(SITE + path), "max": 115})

    def test_search_and_tracking(self):
        for path in ("/?s=seo", "/a/?utm_source=nieuwsbrief", "/a/?gclid=123", "/a/?fbclid=x", "/search/seo/"):
            self.assertEqual(self.url_types(path), ["url_search_tracking"], path)
        # Tracking wint van 'te veel parameters'.
        self.assertEqual(self.url_types("/a/?utm_source=a&utm_medium=b&utm_campaign=c&x=1"), ["url_search_tracking"])

    def test_only_indexable_html(self):
        self.assertEqual(self.url_types("/Over_Ons/", indexable=False, indexability_reason="noindex (meta robots)"), [])


class WithoutFactsTest(unittest.TestCase):
    FACT_TYPES = (
        "dev_host", "meta_refresh", "canonical_multiple", "internal_nofollow", "header_hsts_missing",
        "header_xcto_missing", "header_xfo_missing", "header_csp_missing", "header_referrer_policy",
        "unsafe_blank_links", "insecure_form", "viewport_missing", "article_no_date", "article_no_modified",
        "content_stale",
    )

    def test_old_pages_give_no_new_issues(self):
        pages = [page("/", canonical=f"{SITE}/", schema_types=["BlogPosting"]), page("/a/", canonical=f"{SITE}/a/")]
        for facts in (None, {}):
            for p in pages:
                p.facts = facts
            issues = run_all(pages)
            for t in self.FACT_TYPES:
                self.assertEqual(of_type(issues, t), [], (facts, t))
        # Pagina-objecten zonder het veld `facts`.
        issues = run_all([page("/", canonical=f"{SITE}/"), page("/a/", canonical=f"{SITE}/a/")])
        for t in self.FACT_TYPES:
            self.assertEqual(of_type(issues, t), [], t)

    def test_clean_facts_give_no_new_issues(self):
        issues = run_all([with_facts("/"), with_facts("/a/")])
        new = set(rules_techniek.TYPES) | set(rules_performance.TYPES)
        self.assertEqual([i["issue_type"] for i in issues if i["issue_type"] in new], [])


class RegistrationTest(unittest.TestCase):
    def test_types_registered_with_since_v4(self):
        # Ronde 2 = regelset 4, ronde 3 = regelset 5.
        self.assertGreaterEqual(RULESET_VERSION, 5)
        for module in (rules_techniek, rules_performance):
            for t, meta in module.TYPES.items():
                self.assertEqual(ISSUE_TYPES[t], meta, t)
                self.assertEqual(ISSUE_TYPE_SINCE[t], module.SINCE[t], t)
                self.assertIn(ISSUE_TYPE_SINCE[t], (4, 5), t)
        for t in rules_techniek.TYPES_ROUND_3:
            self.assertEqual(ISSUE_TYPE_SINCE[t], 5, t)
        for t in ("ai_bots_inconsistent", "ai_llms_txt_content"):
            self.assertEqual(ISSUE_TYPES[t]["category"], "ai")
            self.assertEqual(ISSUE_TYPE_SINCE[t], 4)

    def test_catalog_test_sees_the_new_types(self):
        catalog = CatalogTest()
        emitted = catalog.emitted_literal_types()
        for module in (rules_techniek, rules_performance):
            self.assertEqual(sorted(set(module.TYPES) - emitted), [], module.__name__)
        self.assertTrue({"ai_bots_inconsistent", "ai_llms_txt_content"} <= catalog.ai_check_types())
        self.assertIn(rules_performance, issues_module.RULE_MODULES)
        self.assertIn(rules_techniek, issues_module.RULE_MODULES)

    def test_rules_in_rules_and_page_rules(self):
        # Een module kiest zelf welke regels ook op één losse pagina draaien (MODULE_PAGE_RULES).
        for module in (rules_techniek, rules_performance):
            for rule in module.MODULE_RULES:
                self.assertIn(rule, issues_module.RULES, rule.__name__)
                if rule in module.MODULE_PAGE_RULES:
                    self.assertIn(rule, issues_module.PAGE_RULES, rule.__name__)
                else:
                    self.assertNotIn(rule, issues_module.PAGE_RULES, rule.__name__)
        self.assertEqual([r for r in rules_techniek.MODULE_RULES if r not in rules_techniek.MODULE_PAGE_RULES],
                         list(rules_techniek.SITE_ONLY_RULES))
        self.assertIn(rules_techniek.rule_hreflang_not_crawled, rules_techniek.SITE_ONLY_RULES)

    def test_page_rules_on_one_page(self):
        # Sitemap-monitor: één pagina, ontbrekende headers geven een punt op die pagina.
        issues = issues_module.generate_page_issues([with_facts("/a/", headers={})])
        headers = [i for i in issues if i["issue_type"].startswith("header_")]
        self.assertEqual(len(headers), 5)
        self.assertTrue(all(i["url"] == SITE + "/a/" for i in headers))


if __name__ == "__main__":
    unittest.main()
