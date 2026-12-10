"""Fase 1-regels: robots.txt, hreflang, Open Graph en paginagewicht."""
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.features.launch_checklist.services import ai_checks as ai_checks_module
from app.features.launch_checklist.services import issues as issues_module
from app.features.launch_checklist.services import rules_content, rules_onpage, rules_techniek
from app.features.launch_checklist.services.issues import (
    ISSUE_TYPE_SINCE,
    ISSUE_TYPES,
    PAGE_WEIGHT_POOR_BYTES,
    PAGE_WEIGHT_WARN_BYTES,
    RULESET_VERSION,
    THIN_CONTENT_WORDS,
    THIN_MAIN_WORDS,
    generate_issues,
    is_valid_hreflang,
    rule_hreflang,
    rule_onpage,
    rule_open_graph,
    rule_robots,
    rule_vitals,
    thin_content_check,
)

SITE = "https://www.klant.nl"
OG_FULL = {"og:title": "T", "og:description": "D", "og:image": f"{SITE}/img.jpg"}


def page(path, **kw):
    url = SITE + path
    base = dict(
        id=url, url=url, path=path, status_code=200, final_url=url, redirect_chain=None, error=None,
        content_type="text/html", indexable=True, indexability_reason=None, canonical=None, in_sitemap=True,
        title="Een prima title van ruim dertig tekens", title_length=40,
        meta_description="m" * 100, meta_description_length=100, h1=["Kop"], h1_count=1, word_count=500,
        images_missing_alt=0, images_total=0, broken_links=None, response_time_ms=100, cwv=None,
        lang="nl", hreflang=None, open_graph=dict(OG_FULL), refdomains=None, org_traffic=None, ahrefs=None,
        schema_types=[],
    )
    base.update(kw)
    return SimpleNamespace(**base)


def types(issues):
    return [i["issue_type"] for i in issues]


def robots_ctx(*rows, total=None):
    return {"ai_checks": {"robots_pages": {"total": total if total is not None else len(rows), "pages": list(rows)}}}


class RobotsRuleTest(unittest.TestCase):
    ROW = {"url": f"{SITE}/blog/a/", "blocked_for": ["Googlebot", "Bingbot"], "rule": "Disallow: /blog/"}

    def test_blocked_sitemap_page(self):
        issues = list(rule_robots([page("/blog/a/")], robots_ctx(self.ROW)))
        self.assertEqual(types(issues), ["robots_blocked_in_sitemap"])
        self.assertEqual(issues[0]["severity"], "hoog")
        self.assertEqual(issues[0]["details"], {"blocked_for": ["Googlebot", "Bingbot"], "rule": "Disallow: /blog/"})
        self.assertIn("Disallow: /blog/", issues[0]["description"])

    def test_url_key_matches_trailing_slash(self):
        row = {**self.ROW, "url": f"{SITE}/blog/a"}
        self.assertEqual(len(list(rule_robots([page("/blog/a/")], robots_ctx(row)))), 1)

    def test_not_in_sitemap_is_ignored(self):
        # Zonder sitemap (gecrawlde site) bewust niets: winkelwagen/filters zijn vaak met opzet geblokkeerd.
        self.assertEqual(list(rule_robots([page("/blog/a/", in_sitemap=False)], robots_ctx(self.ROW))), [])

    def test_only_final_status_200(self):
        self.assertEqual(list(rule_robots([page("/blog/a/", status_code=404)], robots_ctx(self.ROW))), [])

    def test_no_robots_data(self):
        for ctx in ({"ai_checks": {}}, {"ai_checks": None}, {}, robots_ctx()):
            self.assertEqual(list(rule_robots([page("/blog/a/")], ctx)), [])


class HreflangCodeTest(unittest.TestCase):
    def test_valid(self):
        for code in ("nl", "nl-NL", "en-GB", "EN-us", "x-default", "zh-Hant", "zh-Hant-TW", "fy-NL"):
            self.assertTrue(is_valid_hreflang(code), code)

    def test_invalid(self):
        for code in ("en-UK", "nl_NL", "eng", "xx", "nl-XX", "nl-", "", "default", "nl-NL-x"):
            self.assertFalse(is_valid_hreflang(code), code)

    def test_code_lists_are_complete(self):
        self.assertEqual(len(issues_module._ISO_639_1), 183)
        self.assertEqual(len(issues_module._ISO_3166_1), 249)


def hl(*pairs):
    return [{"lang": lang, "href": href} for lang, href in pairs]


NL, EN = f"{SITE}/", f"{SITE}/en/"


class HreflangRuleTest(unittest.TestCase):
    def pair(self, nl_kw=None, en_kw=None):
        links = hl(("nl-NL", NL), ("en-GB", EN), ("x-default", NL))
        return [page("/", **{"hreflang": links, **(nl_kw or {})}), page("/en/", **{"hreflang": links, **(en_kw or {})})]

    def test_site_without_hreflang_produces_nothing(self):
        self.assertEqual(list(rule_hreflang([page("/"), page("/en/")], {})), [])

    def test_correct_reciprocal_pair_produces_nothing(self):
        self.assertEqual(list(rule_hreflang(self.pair(), {})), [])

    def test_invalid_codes_and_relative_urls(self):
        p = page("/", hreflang=hl(("en-UK", EN), ("nl_NL", "/nl/"), ("de", f"{SITE}/de/"), ("x-default", NL)))
        issues = of_type(rule_hreflang([p], {}), "hreflang_invalid")
        self.assertEqual(len(issues), 1)
        by_problem = {}
        for row in issues[0]["details"]["problems"]:
            by_problem.setdefault(row["problem"], []).append(row["lang"])
        self.assertEqual(by_problem, {
            "ongeldige taal-/regiocode": ["en-UK", "nl_NL"],
            "relatieve URL (moet volledig zijn, met https://)": ["nl_NL"],
        })
        self.assertEqual(issues[0]["severity"], "middel")

    def test_split_into_conflict_no_self_and_x_default(self):
        # Sinds v4 eigen types: dubbele code, geen verwijzing naar zichzelf, geen x-default.
        p = page("/", hreflang=hl(("de", f"{SITE}/de/"), ("de", f"{SITE}/de2/"), ("fr", f"{SITE}/de/")))
        issues = list(rule_hreflang([p], {}))
        self.assertEqual(sorted(types(issues)), ["hreflang_conflict", "hreflang_no_self", "hreflang_no_x_default"])
        conflict = of_type(issues, "hreflang_conflict")[0]
        problems = [(row["lang"], row["problem"]) for row in conflict["details"]["conflicts"]]
        self.assertEqual(problems, [
            ("de", "dezelfde code verwijst naar meerdere URL's"),
            ("de", "dezelfde code verwijst naar meerdere URL's"),
            ("de, fr", "één URL voor meerdere talen"),
        ])
        self.assertEqual(conflict["severity"], "middel")
        no_self = of_type(issues, "hreflang_no_self")[0]
        self.assertEqual(no_self["details"], {"codes": ["de", "de", "fr"]})
        self.assertEqual(no_self["severity"], "middel")
        self.assertEqual(of_type(issues, "hreflang_no_x_default")[0]["severity"], "laag")
        self.assertEqual(of_type(issues, "hreflang_invalid"), [])

    def test_no_conflict_for_x_default_or_regions_of_one_language(self):
        p = page("/", hreflang=hl(("nl-NL", NL), ("nl-BE", NL), ("x-default", NL), ("en-GB", EN)))
        self.assertEqual(list(rule_hreflang([p], {})), [])

    def test_x_default_missing_site_wide(self):
        # Op alle pagina's met hreflang: één punt voor de site.
        links = hl(("nl-NL", NL), ("en-GB", EN))
        issues = of_type(rule_hreflang([page("/", hreflang=links), page("/en/", hreflang=links)], {}),
                         "hreflang_no_x_default")
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual(issues[0]["details"]["page_count"], 2)
        self.assertEqual(issues[0]["details"]["total"], 2)

    def test_hreflang_types_since_v4(self):
        for t in ("hreflang_invalid", "hreflang_no_self", "hreflang_conflict", "hreflang_no_x_default"):
            self.assertEqual(ISSUE_TYPE_SINCE[t], 4, t)

    def test_no_return_link(self):
        nl, en = self.pair(en_kw={"hreflang": hl(("en-GB", EN))})
        # De Engelse versie mist ook x-default; dat is een eigen punt.
        issues = [i for i in rule_hreflang([nl, en], {}) if i["issue_type"] != "hreflang_no_x_default"]
        self.assertEqual(types(issues), ["hreflang_no_return"])
        self.assertEqual(issues[0]["url"], NL)
        self.assertEqual(issues[0]["details"], {"missing": [{"lang": "en-GB", "url": EN}]})

    def test_target_not_in_crawl_is_skipped(self):
        p = page("/", hreflang=hl(("nl-NL", NL), ("de-DE", f"{SITE}/de/"), ("x-default", NL)))
        self.assertEqual(list(rule_hreflang([p], {})), [])

    def test_broken_targets(self):
        cases = [
            ({"status_code": 404, "hreflang": None}, "statuscode 404"),
            ({"redirect_chain": [{"url": EN, "status": 301}, {"url": f"{SITE}/en-gb/", "status": 200, "final": True}],
              "final_url": f"{SITE}/en-gb/"}, "redirect naar"),
            ({"indexable": False, "indexability_reason": "noindex (meta robots)"}, "noindex"),
            ({"indexable": False, "indexability_reason": "Canonical naar andere URL", "canonical": NL}, "canonical naar"),
        ]
        for en_kw, reason in cases:
            with self.subTest(reason=reason):
                issues = list(rule_hreflang(self.pair(en_kw=en_kw), {}))
                broken = [i for i in issues if i["issue_type"] == "hreflang_target_broken" and i["url"] == NL]
                self.assertEqual(len(broken), 1, issues)
                target = broken[0]["details"]["targets"][0]
                self.assertEqual((target["lang"], target["url"]), ("en-GB", EN))
                self.assertTrue(target["reason"].startswith(reason), target)
                self.assertEqual(broken[0]["severity"], "hoog")
                # Een kapot doel krijgt niet ook nog 'geen terugverwijzing'.
                self.assertNotIn("hreflang_no_return", types(i for i in issues if i["url"] == NL))

    def test_inconclusive_target_status_is_skipped(self):
        for status in (401, 403, 429, 503):
            issues = list(rule_hreflang(self.pair(en_kw={"status_code": status, "hreflang": None}), {}))
            self.assertEqual([i for i in issues if i["url"] == NL], [], status)


class OpenGraphRuleTest(unittest.TestCase):
    def test_complete_site_produces_nothing(self):
        self.assertEqual(list(rule_open_graph([page("/"), page("/a/")], {})), [])

    def test_minor_gaps_are_low(self):
        pages = [page("/"), page("/a/"), page("/b/"), page("/c/", open_graph={"og:title": "T", "og:image": f"{SITE}/i.jpg"})]
        issues = list(rule_open_graph(pages, {}))
        self.assertEqual(types(issues), ["og_incomplete"])
        issue = issues[0]
        self.assertEqual(issue["severity"], "laag")
        self.assertIsNone(issue["page_id"])
        self.assertEqual(issue["details"]["total"], 4)
        self.assertEqual(issue["details"]["missing"], {"og:title": 0, "og:description": 1, "og:image": 0})
        self.assertEqual(issue["details"]["urls"], [f"{SITE}/c/"])
        self.assertEqual(issue["details"]["relative_image"], [])

    def test_homepage_without_image_is_middel(self):
        pages = [page("/", open_graph={"og:title": "T", "og:description": "D"}), page("/a/"), page("/b/"), page("/c/")]
        self.assertEqual(list(rule_open_graph(pages, {}))[0]["severity"], "middel")

    def test_half_of_pages_without_title_is_middel(self):
        pages = [page("/"), page("/a/"), page("/b/", open_graph={}), page("/c/", open_graph=None)]
        issue = list(rule_open_graph(pages, {}))[0]
        self.assertEqual(issue["severity"], "middel")
        self.assertEqual(issue["details"]["missing"]["og:title"], 2)

    def test_relative_image_only(self):
        pages = [page("/"), page("/a/", open_graph={**OG_FULL, "og:image": "/img.jpg"})]
        issue = list(rule_open_graph(pages, {}))[0]
        self.assertEqual(issue["details"]["relative_image"], [f"{SITE}/a/"])
        self.assertEqual(issue["details"]["urls"], [])
        self.assertEqual(issue["severity"], "laag")

    def test_non_indexable_pages_are_ignored(self):
        pages = [page("/"), page("/x/", open_graph=None, indexable=False, indexability_reason="noindex (meta robots)")]
        self.assertEqual(list(rule_open_graph(pages, {})), [])


class PageWeightRuleTest(unittest.TestCase):
    def weight_issues(self, weight):
        cwv = {"lab": {"lcp": 1000, "cls": 0.01, "tbt": 50, "total_byte_weight": weight}, "field": None}
        return [i for i in rule_vitals([page("/", cwv=cwv)], {}) if i["issue_type"] == "cwv_page_weight"]

    def test_thresholds(self):
        self.assertEqual(self.weight_issues(PAGE_WEIGHT_WARN_BYTES), [])
        middel = self.weight_issues(PAGE_WEIGHT_WARN_BYTES + 1)
        self.assertEqual([i["severity"] for i in middel], ["middel"])
        self.assertEqual(middel[0]["details"], {"bytes": PAGE_WEIGHT_WARN_BYTES + 1, "source": "pagespeed"})
        self.assertEqual([i["severity"] for i in self.weight_issues(PAGE_WEIGHT_POOR_BYTES + 1)], ["hoog"])

    def test_measurement_without_weight_produces_nothing(self):
        self.assertEqual(self.weight_issues(None), [])
        cwv = {"lab": {"lcp": 1000, "cls": 0.01, "tbt": 50}, "field": None}
        self.assertEqual([i for i in rule_vitals([page("/", cwv=cwv)], {}) if i["issue_type"] == "cwv_page_weight"], [])


class ThinContentTest(unittest.TestCase):
    def thin(self, **kw):
        return [i for i in rule_onpage([page("/dienst/", **kw)], {}) if i["issue_type"] == "thin_content"]

    def test_main_content_under_threshold(self):
        # Groot menu: het totaal haalt de drempel, de hoofdinhoud niet.
        issues = self.thin(word_count=900, main_word_count=THIN_MAIN_WORDS - 1)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"word_count": THIN_MAIN_WORDS - 1, "measure": "main"})
        self.assertIn("hoofdinhoud", issues[0]["title"])
        self.assertIn("900", issues[0]["description"])
        self.assertEqual(thin_content_check(page("/x/", word_count=900, main_word_count=199)), (True, 199, "main"))

    def test_no_structure_falls_back_to_total(self):
        issues = self.thin(word_count=THIN_CONTENT_WORDS - 1, main_word_count=None)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"word_count": THIN_CONTENT_WORDS - 1, "measure": "total"})
        self.assertIn("in de HTML", issues[0]["title"])
        self.assertEqual(self.thin(word_count=THIN_CONTENT_WORDS, main_word_count=None), [])
        # Pagina-objecten zonder het veld vallen ook terug op het totaal.
        self.assertEqual(thin_content_check(page("/x/", word_count=10)), (True, 10, "total"))

    def test_enough_main_content(self):
        # Hoofdinhoud op de drempel is genoeg, ook al is het totaal veel groter.
        self.assertEqual(self.thin(word_count=1500, main_word_count=THIN_MAIN_WORDS), [])
        # Totaal onder 300 maar hoofdinhoud boven 200: niet dun (de hoofdinhoud is leidend).
        self.assertEqual(self.thin(word_count=250, main_word_count=220), [])


class CatalogTest(unittest.TestCase):
    """Elk type dat een fase 1-regel kan opleveren, heeft een label en categorie."""

    def emitted_literal_types(self):
        source = Path(issues_module.__file__).read_text(encoding="utf-8")
        rules = source.split("RULES: list[Rule]")[0]
        # Regels in losse modules per blok van de scanlijst.
        for module in issues_module.RULE_MODULES:
            rules += Path(module.__file__).read_text(encoding="utf-8")
        literal = set(re.findall(r'_issue\(\s*"([a-z0-9_]+)"', rules))
        # rule_duplicates geeft het type door via een tabel: ("title_duplicate", "middel", ...).
        table = set(re.findall(r'\("([a-z0-9_]+)", "(?:laag|middel|hoog)"', rules))
        return literal | table

    def ai_check_types(self):
        source = Path(ai_checks_module.__file__).read_text(encoding="utf-8")
        return {f"ai_{key}" for key in re.findall(r'_check\(\s*"([a-z0-9_]+)"', source)}

    def test_every_rule_type_is_in_issue_types(self):
        emitted = self.emitted_literal_types() | self.ai_check_types()
        self.assertTrue({"robots_blocked_in_sitemap", "hreflang_invalid", "og_incomplete", "cwv_page_weight",
                         "ai_robots_txt", "ai_page_access", "canonical_missing", "h1_not_first",
                         "placeholder_text", "image_too_large"} <= emitted)
        self.assertEqual(sorted(emitted - set(ISSUE_TYPES)), [])

    def test_issues_from_a_full_run_are_known(self):
        links = hl(("en-UK", f"{SITE}/en/"), ("nl-NL", "/"))
        pages = [
            page("/", hreflang=links, open_graph=None, title=None, cwv={"lab": {"lcp": 9000, "cls": 0.5, "tbt": 900,
                                                                               "total_byte_weight": 9e6}}),
            page("/en/", hreflang=hl(("en-GB", f"{SITE}/en/"))),
            page("/stuk/", status_code=404),
        ]
        ai = {"checks": [{"key": "llms_txt", "label": "llms.txt", "status": "warning", "message": "x"}],
              "robots_pages": {"total": 1, "pages": [{"url": f"{SITE}/en/", "blocked_for": ["Bingbot"], "rule": "Disallow: /en/"}]}}
        emitted = set(types(generate_issues(pages, ai)))
        self.assertTrue({"robots_blocked_in_sitemap", "hreflang_invalid", "og_incomplete", "cwv_page_weight"} <= emitted)
        self.assertEqual(sorted(emitted - set(ISSUE_TYPES)), [])

    def test_since_types_exist_and_are_current(self):
        self.assertEqual(sorted(set(ISSUE_TYPE_SINCE) - set(ISSUE_TYPES)), [])
        self.assertTrue(all(1 < v <= RULESET_VERSION for v in ISSUE_TYPE_SINCE.values()))


KB = 1024


class FactHelperTest(unittest.TestCase):
    def test_missing_attribute_or_none(self):
        self.assertIsNone(issues_module.fact(SimpleNamespace(), "heading_levels"))
        self.assertEqual(issues_module.fact(page("/", facts=None), "heading_levels", []), [])
        self.assertEqual(issues_module.fact(page("/", facts={"placeholder_text": None}), "placeholder_text", "x"), "x")
        self.assertEqual(issues_module.fact(page("/", facts={"heading_levels": [1]}), "heading_levels"), [1])

    def test_template_share(self):
        self.assertFalse(issues_module.is_template_share(10, 20))   # drempel 10: niet meer dan 10
        self.assertTrue(issues_module.is_template_share(11, 20))
        self.assertFalse(issues_module.is_template_share(30, 100))  # 30% van 100 = 30
        self.assertTrue(issues_module.is_template_share(31, 100))
        self.assertFalse(issues_module.is_template_share(0, 0))


def run_all(pages):
    return generate_issues(pages, {})


def of_type(issues, issue_type):
    return [i for i in issues if i["issue_type"] == issue_type]


class NewRulesWithoutFactsTest(unittest.TestCase):
    def test_pages_without_facts_give_no_new_issues(self):
        # SimpleNamespace-pagina's zonder het veld `facts` (scans van vóór de kolom).
        issues = run_all([page("/", canonical=f"{SITE}/"), page("/a/", canonical=f"{SITE}/a/")])
        for t in ("h1_not_first", "placeholder_text", "image_too_large", "canonical_missing"):
            self.assertEqual(of_type(issues, t), [], t)
        issues = run_all([page("/", canonical=f"{SITE}/", facts=None)])
        self.assertEqual(of_type(issues, "image_too_large"), [])


class CanonicalMissingTest(unittest.TestCase):
    def test_missing_canonical(self):
        issues = of_type(run_all([page("/", canonical=None), page("/a/", canonical=f"{SITE}/a/")]), "canonical_missing")
        self.assertEqual([i["url"] for i in issues], [f"{SITE}/"])
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(issues[0]["category"], "techniek")

    def test_only_indexable_html(self):
        pages = [page("/x/", indexable=False, indexability_reason="noindex (meta robots)"),
                 page("/pdf/", content_type="application/pdf"), page("/stuk/", status_code=404)]
        self.assertEqual(of_type(run_all(pages), "canonical_missing"), [])

    def test_missing_on_most_pages_is_one_sitewide_issue(self):
        # 12 van de 14 pagina's zonder canonical: thema of plugin, dus één punt voor de site.
        pages = [page(f"/p{i}/", canonical=None) for i in range(12)]
        pages += [page("/a/", canonical=f"{SITE}/a/"), page("/b/", canonical=f"{SITE}/b/")]
        issues = of_type(run_all(pages), "canonical_missing")
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual(issues[0]["details"]["page_count"], 12)
        self.assertEqual(len(issues[0]["details"]["pages"]), 12)


class H1NotFirstTest(unittest.TestCase):
    def check(self, **kw):
        return of_type(run_all([page("/a/", canonical=f"{SITE}/a/", **kw)]), "h1_not_first")

    def test_h2_before_h1(self):
        levels = [2, 1, 2, 3, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2]
        issues = self.check(facts={"heading_levels": levels})
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"first_heading": 2, "outline": levels[:12]})
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(issues[0]["category"], "on-page")

    def test_h1_first_or_no_data(self):
        self.assertEqual(self.check(facts={"heading_levels": [1, 2, 3]}), [])
        self.assertEqual(self.check(facts={"heading_levels": []}), [])
        self.assertEqual(self.check(facts={}), [])
        # Zonder H1 is dat h1_missing, niet deze regel.
        self.assertEqual(self.check(h1_count=0, h1=[], facts={"heading_levels": [2, 3]}), [])


class PlaceholderTextTest(unittest.TestCase):
    def test_placeholder(self):
        issues = of_type(run_all([page("/a/", facts={"placeholder_text": " Lorem ipsum dolor sit amet "})]),
                         "placeholder_text")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(issues[0]["category"], "content")
        self.assertEqual(issues[0]["details"], {"snippet": "Lorem ipsum dolor sit amet"})

    def test_empty_or_not_indexable(self):
        self.assertEqual(of_type(run_all([page("/a/", facts={"placeholder_text": None})]), "placeholder_text"), [])
        self.assertEqual(of_type(run_all([page("/a/", indexable=False, facts={"placeholder_text": "lorem ipsum"})]),
                                 "placeholder_text"), [])


def img(name, size):
    return {"url": f"{SITE}/wp-content/{name}", "bytes": size}


class ImageTooLargeTest(unittest.TestCase):
    def test_per_page_severity(self):
        small = [img("a.jpg", 150 * KB), img("b.jpg", 200 * KB)]
        issues = of_type(run_all([page("/a/", facts={"large_images": small})]), "image_too_large")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(issues[0]["category"], "content")
        self.assertEqual(issues[0]["details"], {"images": [small[1], small[0]], "count": 2})
        five = [img(f"{i}.jpg", 120 * KB) for i in range(5)]
        self.assertEqual(of_type(run_all([page("/a/", facts={"large_images": five})]), "image_too_large")[0]
                         ["severity"], "middel")
        huge = [img("groot.jpg", 600 * KB)]
        self.assertEqual(of_type(run_all([page("/a/", facts={"large_images": huge})]), "image_too_large")[0]
                         ["severity"], "middel")

    def test_none_or_empty(self):
        for value in (None, []):
            self.assertEqual(of_type(run_all([page("/a/", facts={"large_images": value})]), "image_too_large"), [])

    def test_template_image_becomes_one_site_wide_issue(self):
        logo = img("logo.png", 300 * KB)
        pages = [page(f"/p{i}/", facts={"large_images": [logo]}) for i in range(12)]
        pages[0].facts = {"large_images": [logo, img("hero.jpg", 250 * KB)]}
        pages.append(page("/zonder/", facts={"large_images": []}))
        issues = of_type(run_all(pages), "image_too_large")
        site = [i for i in issues if i["page_id"] is None]
        self.assertEqual(len(site), 1)
        self.assertEqual(site[0]["details"]["image"], logo["url"])
        self.assertEqual(site[0]["details"]["bytes"], 300 * KB)
        self.assertEqual(site[0]["details"]["page_count"], 12)
        self.assertEqual(len(site[0]["details"]["pages"]), 12)
        self.assertEqual(site[0]["severity"], "laag")
        # Per pagina alleen wat niet uit het sjabloon komt.
        per_page = [i for i in issues if i["page_id"] is not None]
        self.assertEqual([i["url"] for i in per_page], [f"{SITE}/p0/"])
        self.assertEqual(per_page[0]["details"]["images"], [img("hero.jpg", 250 * KB)])

    def test_shared_image_below_threshold_stays_per_page(self):
        logo = img("logo.png", 300 * KB)
        pages = [page(f"/p{i}/", facts={"large_images": [logo]}) for i in range(10)]
        issues = of_type(run_all(pages), "image_too_large")
        self.assertEqual(len(issues), 10)
        self.assertTrue(all(i["page_id"] is not None for i in issues))

    def test_page_rules_skip_template_rule(self):
        logo = img("logo.png", 300 * KB)
        pages = [page(f"/p{i}/", facts={"large_images": [logo]}) for i in range(12)]
        issues = of_type(issues_module.generate_page_issues(pages), "image_too_large")
        self.assertEqual(len(issues), 12)
        self.assertTrue(all(i["page_id"] is not None for i in issues))

    def test_new_rules_in_page_rules(self):
        names = {r.__name__ for r in issues_module.PAGE_RULES}
        self.assertTrue({"rule_canonical_missing", "rule_h1_not_first", "rule_placeholder_text",
                         "rule_image_too_large_page"} <= names)
        self.assertNotIn("rule_image_too_large", names)


class RulesetTest(unittest.TestCase):
    def test_new_types_since_v3(self):
        self.assertGreaterEqual(RULESET_VERSION, 3)
        for t in ("canonical_missing", "h1_not_first", "placeholder_text", "image_too_large"):
            self.assertEqual(ISSUE_TYPE_SINCE[t], 3, t)


if __name__ == "__main__":
    unittest.main()
