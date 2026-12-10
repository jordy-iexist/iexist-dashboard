"""Fase 1-regels ronde 3, blok Techniek: canonical-, link-, hreflang- en resourcedoelen, en de CWV-splitsing."""
import unittest

from app.features.launch_checklist.services import issues as issues_module
from app.features.launch_checklist.services import rules_techniek
from app.features.launch_checklist.services.issues import ISSUE_TYPE_SINCE, ISSUE_TYPES, rule_vitals
from app.features.launch_checklist.services.scan_catalog import entry_for
from tests.test_phase1_issues import SITE, CatalogTest, hl, of_type, page, run_all, types
from tests.test_rules_techniek import CLEAN_FACTS

# Alles wat ronde 3 in `facts` zet, met waarden die geen melding geven.
CLEAN_FACTS_3 = {
    **CLEAN_FACTS,
    "broken_anchors": [], "mixed_content": [], "link_redirects": [], "canonical_target": None,
    "resources": {"checked": 3, "broken": [], "large_css": []},
}
ROUND_3 = set(rules_techniek.TYPES_ROUND_3) | {"broken_links_5xx", "cwv_tbt"}


def fp(path, **facts):
    """Pagina met een canonical naar zichzelf en schone facts van ronde 2 en 3."""
    return page(path, canonical=SITE + path, facts={**CLEAN_FACTS_3, **facts})


def resources(*broken, large_css=()):
    return {"checked": 10, "broken": list(broken), "large_css": list(large_css)}


def canonical_to(path, target_path, **facts):
    """Pagina met een canonical naar een andere URL (zoals inventory dat vastlegt)."""
    return page(path, canonical=SITE + target_path, indexable=False, indexability_reason="Canonical naar andere URL",
                facts={**CLEAN_FACTS_3, **facts})


class CanonicalTargetTest(unittest.TestCase):
    def test_target_check_404_is_high_and_replaces_canonical_mismatch(self):
        p = canonical_to("/a/", "/weg/", canonical_target={"url": SITE + "/weg/", "status": 404, "final_url": None})
        issues = run_all([p, fp("/")])
        self.assertEqual(of_type(issues, "canonical_mismatch"), [])
        broken = of_type(issues, "canonical_target_broken")
        self.assertEqual(len(broken), 1)
        self.assertEqual(broken[0]["severity"], "hoog")
        self.assertEqual(broken[0]["details"], {"canonical": SITE + "/weg/", "status": 404, "final_url": None,
                                                "source": "check"})
        # Zonder de nieuwe regel zou er wel een canonical_mismatch zijn.
        self.assertEqual(types(issues_module.rule_indexability([p], {})), ["canonical_mismatch"])

    def test_target_check_redirect_is_medium(self):
        # `status` is de eindstatus; `final_url` is alleen gevuld als het doel doorverwijst.
        p = canonical_to("/a/", "/oud/", canonical_target={"url": SITE + "/oud/", "status": 200,
                                                           "final_url": SITE + "/nieuw/"})
        broken = of_type(run_all([p]), "canonical_target_broken")
        self.assertEqual((len(broken), broken[0]["severity"]), (1, "middel"))
        self.assertEqual(broken[0]["details"]["final_url"], SITE + "/nieuw/")
        # Redirect naar een 404: kapot.
        p = canonical_to("/a/", "/oud/", canonical_target={"url": SITE + "/oud/", "status": 404,
                                                           "final_url": SITE + "/weg/"})
        self.assertEqual(of_type(run_all([p]), "canonical_target_broken")[0]["severity"], "hoog")

    def test_status_none_is_skipped(self):
        p = canonical_to("/a/", "/oud/", canonical_target={"url": SITE + "/oud/", "status": None,
                                                           "final_url": SITE + "/nieuw/"})
        self.assertEqual(of_type(run_all([p]), "canonical_target_broken"), [])

    def test_slash_variant_of_the_page_itself(self):
        # Canonical /a (zonder slash) op /a/: dezelfde url_key, dus geen canonical_mismatch; volgens
        # de crawl verwijst /a door naar /a/.
        p = page("/a/", canonical=SITE + "/a", facts={**CLEAN_FACTS_3, "canonical_target": {
            "url": SITE + "/a", "status": 200, "final_url": SITE + "/a/"}})
        issues = run_all([p])
        broken = of_type(issues, "canonical_target_broken")
        self.assertEqual((len(broken), broken[0]["severity"]), (1, "middel"))
        self.assertEqual(of_type(issues, "canonical_mismatch"), [])
        # Een http-variant is canonical_protocol (T5.5), geen tweede punt hier.
        p = page("/a/", canonical="http://www.klant.nl/a/", facts={**CLEAN_FACTS_3, "canonical_target": {
            "url": "http://www.klant.nl/a/", "status": 200, "final_url": SITE + "/a/"}})
        issues = run_all([p])
        self.assertEqual(of_type(issues, "canonical_target_broken"), [])
        self.assertEqual(len(of_type(issues, "canonical_protocol")), 1)
        # Variant zonder opvraging: niets.
        self.assertEqual(of_type(run_all([page("/a/", canonical=SITE + "/a", facts=dict(CLEAN_FACTS_3))]),
                                 "canonical_target_broken"), [])

    def test_crawled_target_is_used_without_check(self):
        target = page("/weg/", status_code=500, indexable=False)
        issues = run_all([canonical_to("/a/", "/weg/"), target])
        broken = of_type(issues, "canonical_target_broken")
        self.assertEqual((len(broken), broken[0]["details"]["source"], broken[0]["details"]["status"]),
                         (1, "crawl", 500))

    def test_working_target_gives_only_canonical_mismatch(self):
        ok = canonical_to("/a/", "/b/", canonical_target={"url": SITE + "/b/", "status": 200, "final_url": None})
        issues = run_all([ok, fp("/b/")])
        self.assertEqual(of_type(issues, "canonical_target_broken"), [])
        self.assertEqual(of_type(issues, "canonical_target_not_canonical"), [])
        self.assertEqual(len(of_type(issues, "canonical_mismatch")), 1)

    def test_blocked_scanner_is_inconclusive(self):
        p = canonical_to("/a/", "/b/", canonical_target={"url": SITE + "/b/", "status": 403, "final_url": None})
        self.assertEqual(of_type(run_all([p]), "canonical_target_broken"), [])

    def test_target_not_canonical(self):
        noindex = page("/b/", canonical=SITE + "/b/", indexable=False, indexability_reason="noindex (meta robots)",
                       meta_robots="noindex")
        issues = run_all([canonical_to("/a/", "/b/"), noindex])
        hit = of_type(issues, "canonical_target_not_canonical")
        self.assertEqual(len(hit), 1)
        self.assertEqual((hit[0]["severity"], hit[0]["details"]["reason"]), ("middel", "noindex"))
        self.assertEqual([i for i in of_type(issues, "canonical_mismatch") if i["url"] == SITE + "/a/"], [])
        # Doel met zelf een canonical naar weer een andere URL.
        issues = run_all([canonical_to("/a/", "/b/"), canonical_to("/b/", "/c/"), fp("/c/")])
        hit = [i for i in of_type(issues, "canonical_target_not_canonical") if i["url"] == SITE + "/a/"]
        self.assertEqual(hit[0]["details"], {"canonical": SITE + "/b/", "reason": "canonical",
                                             "target_canonical": SITE + "/c/"})

    def test_self_canonical_is_ignored(self):
        self.assertEqual([t for t in types(run_all([fp("/a/")])) if t.startswith("canonical_target")], [])


class BrokenLinksSplitTest(unittest.TestCase):
    def test_4xx_and_5xx_are_separate_types(self):
        p = fp("/a/", )
        p.broken_links = [{"url": SITE + "/weg/", "status": 404}, {"url": SITE + "/stuk/", "status": 500},
                          {"url": SITE + "/onbereikbaar/", "status": None}]
        issues = run_all([p])
        four = of_type(issues, "broken_links")
        five = of_type(issues, "broken_links_5xx")
        self.assertEqual(len(four), 1)
        self.assertEqual(four[0]["details"], {"links": [{"url": SITE + "/weg/", "status": 404},
                                                        {"url": SITE + "/onbereikbaar/", "status": None}]})
        self.assertEqual(len(five), 1)
        self.assertEqual((five[0]["severity"], five[0]["details"]), ("hoog", {"links": [{"url": SITE + "/stuk/", "status": 500}]}))
        self.assertEqual(ISSUE_TYPES["broken_links"]["label"], "Interne link naar 4xx")

    def test_only_5xx_gives_no_broken_links(self):
        p = fp("/a/")
        p.broken_links = [{"url": SITE + "/stuk/", "status": 503}]
        issues = run_all([p])
        self.assertEqual(of_type(issues, "broken_links"), [])
        self.assertEqual(len(of_type(issues, "broken_links_5xx")), 1)

    def test_no_broken_links(self):
        issues = run_all([fp("/a/")])
        self.assertEqual(of_type(issues, "broken_links") + of_type(issues, "broken_links_5xx"), [])


class LinksToRedirectTest(unittest.TestCase):
    LINK = {"url": SITE + "/oud/", "status": 301, "final_url": SITE + "/nieuw/"}

    def test_per_page(self):
        issues = run_all([fp("/a/", link_redirects=[self.LINK]), fp("/b/")])
        hit = of_type(issues, "links_to_redirect")
        self.assertEqual(len(hit), 1)
        self.assertEqual((hit[0]["url"], hit[0]["severity"]), (SITE + "/a/", "laag"))
        self.assertEqual(hit[0]["details"], {"count": 1, "links": [self.LINK]})

    def test_menu_link_on_all_pages_is_one_site_wide_issue(self):
        own = {"url": SITE + "/x/", "status": 302, "final_url": SITE + "/y/"}
        pages = [fp(f"/p{i}/", link_redirects=[self.LINK] + ([own] if i == 0 else [])) for i in range(3)]
        hit = of_type(run_all(pages), "links_to_redirect")
        site = [i for i in hit if i["url"] is None]
        self.assertEqual(len(site), 1)
        self.assertEqual(site[0]["details"]["links"], [self.LINK])
        self.assertEqual((site[0]["details"]["page_count"], site[0]["details"]["total"]), (3, 3))
        per_page = [i for i in hit if i["url"]]
        self.assertEqual([(i["url"], i["details"]["links"]) for i in per_page], [(SITE + "/p0/", [own])])

    def test_redirect_to_a_broken_page_is_only_a_broken_link(self):
        p = fp("/a/", link_redirects=[{"url": SITE + "/oud/", "status": 301, "final_url": SITE + "/weg/"}])
        p.broken_links = [{"url": SITE + "/oud/", "status": 404}]
        issues = run_all([p])
        self.assertEqual(of_type(issues, "links_to_redirect"), [])
        self.assertEqual(len(of_type(issues, "broken_links")), 1)


class HreflangRound3Test(unittest.TestCase):
    NL, EN = f"{SITE}/", f"{SITE}/en/"

    def pair(self, en_href):
        links = hl(("nl-NL", self.NL), ("en-GB", en_href), ("x-default", self.NL))
        back = hl(("nl-NL", self.NL), ("en-GB", self.EN), ("x-default", self.NL))
        return [page("/", hreflang=links), page("/en/", hreflang=back)]

    def broken_reason(self, en_href):
        issues = list(issues_module.rule_hreflang(self.pair(en_href), {}))
        broken = [i for i in issues if i["issue_type"] == "hreflang_target_broken" and i["url"] == self.NL]
        return broken[0]["details"]["targets"][0]["reason"] if broken else None

    def test_other_spelling_is_reported(self):
        self.assertIn("slash", self.broken_reason(f"{SITE}/en"))
        self.assertIn("http in plaats van https", self.broken_reason("http://www.klant.nl/en/"))
        self.assertEqual(ISSUE_TYPE_SINCE["hreflang_target_broken"], 5)
        self.assertEqual(ISSUE_TYPES["hreflang_target_broken"]["label"],
                         "Doel van hreflang is kapot, redirect of niet-canoniek")

    def test_same_spelling_and_home_without_slash_are_fine(self):
        self.assertIsNone(self.broken_reason(self.EN))
        links = hl(("nl-NL", SITE), ("en-GB", self.EN), ("x-default", SITE))
        back = hl(("nl-NL", self.NL), ("en-GB", self.EN), ("x-default", self.NL))
        issues = list(issues_module.rule_hreflang([page("/", hreflang=back), page("/en/", hreflang=links)], {}))
        self.assertEqual(of_type(issues, "hreflang_target_broken"), [])

    def test_not_crawled(self):
        links = hl(("nl-NL", self.NL), ("en-GB", self.EN), ("de-DE", f"{SITE}/de/"), ("fr-FR", "https://klant.fr/"),
                   ("x-default", self.NL))
        issues = run_all([page("/", hreflang=links), page("/en/", hreflang=links)])
        hit = of_type(issues, "hreflang_not_crawled")
        self.assertEqual(len(hit), 1)
        self.assertIsNone(hit[0]["url"])
        self.assertEqual(hit[0]["severity"], "laag")
        # Een ander domein (klant.fr) telt niet; /de/ staat op beide pagina's maar telt één keer.
        self.assertEqual(hit[0]["details"], {"count": 1, "urls": [f"{SITE}/de/"], "page_count": 2,
                                             "pages": [self.NL, self.EN]})

    def test_complete_group_and_page_rules(self):
        links = hl(("nl-NL", self.NL), ("en-GB", self.EN), ("x-default", self.NL))
        self.assertEqual(of_type(run_all([page("/", hreflang=links), page("/en/", hreflang=links)]),
                                 "hreflang_not_crawled"), [])
        # Sitemap-monitor (één pagina): elk doel is 'niet gecrawld', dus de regel draait daar niet.
        single = issues_module.generate_page_issues([page("/", hreflang=links)])
        self.assertEqual(of_type(single, "hreflang_not_crawled"), [])


class AnchorAndMixedContentTest(unittest.TestCase):
    def test_broken_anchor(self):
        hit = of_type(run_all([fp("/a/", broken_anchors=["#contact", "#prijzen"]), fp("/b/")]), "broken_anchor")
        self.assertEqual(len(hit), 1)
        self.assertEqual((hit[0]["severity"], hit[0]["details"]), ("laag", {"count": 2, "anchors": ["#contact", "#prijzen"]}))
        self.assertEqual(of_type(run_all([fp("/a/")]), "broken_anchor"), [])

    def test_broken_anchor_in_template(self):
        pages = [fp(f"/p{i}/", broken_anchors=["#top"]) for i in range(2)]
        hit = of_type(run_all(pages), "broken_anchor")
        self.assertEqual([(i["url"], i["details"]["anchors"]) for i in hit], [(None, ["#top"])])

    def test_mixed_content(self):
        hit = of_type(run_all([fp("/a/", mixed_content=["http://www.klant.nl/logo.png"]), fp("/b/")]), "mixed_content")
        self.assertEqual(len(hit), 1)
        self.assertEqual((hit[0]["severity"], hit[0]["details"]["resources"]), ("hoog", ["http://www.klant.nl/logo.png"]))
        self.assertEqual(of_type(run_all([fp("/a/"), fp("/b/")]), "mixed_content"), [])


class ResourcesTest(unittest.TestCase):
    SCRIPT = {"url": SITE + "/wp-content/plugins/oud/app.js", "kind": "script", "status": 404, "final_url": None}

    def test_same_broken_script_on_all_pages_is_one_site_wide_issue(self):
        pages = [fp(f"/p{i}/", resources=resources(self.SCRIPT)) for i in range(4)]
        hit = of_type(run_all(pages), "js_broken")
        self.assertEqual(len(hit), 1)
        self.assertIsNone(hit[0]["url"])
        self.assertEqual(hit[0]["severity"], "hoog")
        self.assertEqual(hit[0]["details"]["files"][0]["url"], self.SCRIPT["url"])
        self.assertEqual((hit[0]["details"]["count"], hit[0]["details"]["page_count"]), (1, 4))

    def test_script_on_one_page(self):
        hit = of_type(run_all([fp("/a/", resources=resources(self.SCRIPT)), fp("/b/", resources=resources())]), "js_broken")
        self.assertEqual([(i["url"], i["details"]["count"]) for i in hit], [(SITE + "/a/", 1)])
        self.assertEqual(hit[0]["details"]["files"][0], {"url": self.SCRIPT["url"], "status": 404, "final_url": None,
                                                         "problem": "kapot"})

    def test_script_redirect_or_inconclusive_is_not_js_broken(self):
        redirect = {**self.SCRIPT, "status": 200, "final_url": SITE + "/app.js"}
        inconclusive = [{**self.SCRIPT, "url": f"{SITE}/{status}.js", "status": status} for status in (401, 403, 429, 503)]
        network = {**self.SCRIPT, "url": SITE + "/c.js", "status": None}
        gone = {**self.SCRIPT, "url": SITE + "/d.js", "status": 410}
        server = {**self.SCRIPT, "url": SITE + "/e.js", "status": 500}
        hit = of_type(run_all([fp("/a/", resources=resources(redirect, *inconclusive, network, gone, server))]),
                      "js_broken")
        self.assertEqual([f["url"] for f in hit[0]["details"]["files"]], [SITE + "/c.js", SITE + "/d.js", SITE + "/e.js"])
        self.assertEqual(of_type(run_all([fp("/a/", resources=resources(redirect, *inconclusive))]), "js_broken"), [])

    def test_css(self):
        broken = {"url": SITE + "/a.css", "kind": "style", "status": 500, "final_url": None}
        moved = {"url": SITE + "/b.css", "kind": "style", "status": 200, "final_url": SITE + "/b2.css"}
        large = {"url": SITE + "/c.css", "bytes": 400_000}
        hit = of_type(run_all([fp("/a/", resources=resources(broken, moved, large_css=[large]))]), "css_broken")
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["severity"], "hoog")
        self.assertEqual({f["url"]: f["problem"] for f in hit[0]["details"]["files"]},
                         {SITE + "/a.css": "kapot", SITE + "/b.css": "redirect", SITE + "/c.css": "te groot"})
        low = of_type(run_all([fp("/a/", resources=resources(moved, large_css=[large]))]), "css_broken")
        self.assertEqual(low[0]["severity"], "laag")
        self.assertEqual(of_type(run_all([fp("/a/", resources=resources(self.SCRIPT))]), "css_broken"), [])

    def test_image(self):
        broken = {"url": SITE + "/a.jpg", "kind": "image", "status": 404, "final_url": None}
        moved = {"url": SITE + "/b.jpg", "kind": "image", "status": 200, "final_url": SITE + "/b.webp"}
        self.assertEqual(of_type(run_all([fp("/a/", resources=resources(broken, moved))]), "image_broken")[0]["severity"],
                         "middel")
        self.assertEqual(of_type(run_all([fp("/a/", resources=resources(moved))]), "image_broken")[0]["severity"], "laag")
        self.assertEqual(of_type(run_all([fp("/a/", resources=resources())]), "image_broken"), [])


class WithoutRound3FactsTest(unittest.TestCase):
    def test_old_pages_give_no_new_issues_and_no_errors(self):
        base = [page("/", canonical=f"{SITE}/"), page("/a/", canonical=SITE + "/b/", indexable=False,
                                                     indexability_reason="Canonical naar andere URL")]
        for facts in (None, {}, CLEAN_FACTS, {"resources": None, "broken_anchors": None, "link_redirects": "x"}):
            for p in base:
                p.facts = facts
            issues = run_all(base)
            self.assertEqual([i["issue_type"] for i in issues if i["issue_type"] in ROUND_3], [], facts)
            # De gewone canonical_mismatch blijft.
            self.assertEqual(len(of_type(issues, "canonical_mismatch")), 1)
        # Pagina-objecten zonder het veld `facts`.
        issues = run_all([page("/"), page("/a/")])
        self.assertEqual([i["issue_type"] for i in issues if i["issue_type"] in ROUND_3], [])
        self.assertEqual([i for i in issues_module.generate_page_issues([page("/")]) if i["issue_type"] in ROUND_3], [])

    def test_clean_facts_give_nothing(self):
        issues = run_all([fp("/"), fp("/a/")])
        self.assertEqual([i["issue_type"] for i in issues if i["issue_type"] in ROUND_3], [])


class VitalsSplitTest(unittest.TestCase):
    def vitals(self, cwv):
        return list(rule_vitals([page("/", cwv=cwv)], {}))

    def test_field_inp_is_cwv_inp(self):
        cwv = {"lab": {"tbt": 900}, "field": {"inp": {"value": 350, "rating": "needs_improvement"}}}
        issues = self.vitals(cwv)
        self.assertEqual(types(issues), ["cwv_inp"])
        self.assertEqual(issues[0]["details"], {"value": 350, "rating": "needs_improvement", "source": "veld",
                                                "metric": "INP"})
        # Goede INP in het veld: geen TBT-punt, ook al is de labmeting slecht.
        cwv["field"]["inp"] = {"value": 120, "rating": "good"}
        self.assertEqual(self.vitals(cwv), [])

    def test_lab_tbt_without_field_inp_is_cwv_tbt(self):
        for field in (None, {"lcp": {"value": 1000, "rating": "good"}}, {"origin_fallback": True,
                                                                          "inp": {"value": 500, "rating": "poor"}}):
            with self.subTest(field=field):
                issues = self.vitals({"lab": {"tbt": 900}, "field": field})
                self.assertEqual(types(issues), ["cwv_tbt"])
                self.assertEqual((issues[0]["severity"], issues[0]["category"]), ("hoog", "performance"))
                self.assertEqual(issues[0]["details"], {"value": 900, "rating": "poor", "source": "lab", "metric": "TBT"})
        self.assertEqual(self.vitals({"lab": {"tbt": 100}, "field": None}), [])

    def test_cwv_that_is_not_a_dict(self):
        for cwv in ("kapot", ["lab"], {"lab": "x", "field": 3}):
            self.assertEqual(self.vitals(cwv), [], cwv)
            self.assertEqual(of_type(run_all([page("/", cwv=cwv)]), "slow_response"), [], cwv)

    def test_labels_and_since(self):
        self.assertEqual(ISSUE_TYPES["cwv_inp"]["label"], "INP te hoog")
        self.assertEqual(ISSUE_TYPES["cwv_tbt"], {"label": "TBT te hoog (labmeting)", "category": "performance"})
        self.assertEqual((ISSUE_TYPE_SINCE["cwv_inp"], ISSUE_TYPE_SINCE["cwv_tbt"]), (5, 5))


class Round3RegistrationTest(unittest.TestCase):
    CODES = {
        "canonical_target_broken": "T5.2", "canonical_target_not_canonical": "T5.3", "broken_links": "T6.1",
        "broken_links_5xx": "T6.2", "links_to_redirect": "T6.3", "hreflang_target_broken": "T10.4",
        "hreflang_not_crawled": "T10.7", "js_broken": "T11.1", "css_broken": "T11.3", "image_broken": "T11.4",
        "mixed_content": "T11.5", "broken_anchor": "T16.6", "cwv_inp": "P4.1", "cwv_tbt": "P5.1",
        "ai_robots_unreachable": "T13.1", "ai_robots_syntax": "T13.2", "ai_robots_redirects": "T13.3",
        "ai_http_redirect": "T14.6", "ai_bot_response_time": "P1.2",
    }

    def test_types_have_label_category_since_and_code(self):
        for issue_type, code in self.CODES.items():
            with self.subTest(issue_type=issue_type):
                self.assertIn(issue_type, ISSUE_TYPES)
                self.assertEqual(entry_for(issue_type).code, code)
        for issue_type in ROUND_3 | {"ai_robots_unreachable", "ai_robots_syntax", "ai_robots_redirects",
                                     "ai_http_redirect", "ai_bot_response_time"}:
            self.assertEqual(ISSUE_TYPE_SINCE[issue_type], 5, issue_type)
        self.assertEqual(ISSUE_TYPES["ai_bot_response_time"]["category"], "performance")
        self.assertEqual(ISSUE_TYPES["ai_http_redirect"]["category"], "techniek")

    def test_catalog_test_sees_the_types(self):
        catalog = CatalogTest()
        self.assertEqual(sorted(ROUND_3 - catalog.emitted_literal_types()), [])
        self.assertTrue({"ai_robots_unreachable", "ai_robots_syntax", "ai_robots_redirects", "ai_http_redirect",
                         "ai_bot_response_time"} <= catalog.ai_check_types())

    def test_supersedes(self):
        self.assertIn("canonical_mismatch", issues_module.SUPERSEDES["canonical_target_broken"])
        self.assertIn("canonical_mismatch", issues_module.SUPERSEDES["canonical_target_not_canonical"])

    def test_geo_items_link_the_new_types(self):
        from app.features.launch_checklist.services.geo_checklist import ITEMS

        self.assertIn("broken_links_5xx", ITEMS["internal_404_links"].f1_issue_types)
        self.assertIn("links_to_redirect", ITEMS["internal_404_links"].f1_issue_types)
        self.assertIn("canonical_target_broken", ITEMS["canonicals"].f1_issue_types)
        self.assertIn("cwv_tbt", ITEMS["core_web_vitals"].f1_issue_types)
        self.assertIn("ai_robots_unreachable", ITEMS["robots_txt"].f1_issue_types)


if __name__ == "__main__":
    unittest.main()
