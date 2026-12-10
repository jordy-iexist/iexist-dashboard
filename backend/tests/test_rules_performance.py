"""Fase 1-regels ronde 2, blokken Performance en AI-vindbaarheid: services/rules_performance.py."""
import unittest
from datetime import datetime, timedelta, timezone

# Eerst issues laden: wordt rules_performance als eerste geïmporteerd, dan laadt issues.py het
# halverwege (kringverwijzing) en mist het de TYPES en MODULE_RULES van deze module.
from app.features.launch_checklist.services import issues as issues_module  # noqa: I001
from app.features.launch_checklist.services.rules_performance import (
    HTML_MAX_BYTES,
    PSI_CACHE_MIN_BYTES,
    PSI_IMAGE_MAJOR_BYTES,
    PSI_IMAGE_MIN_BYTES,
    PSI_MIN_MS,
    PSI_RENDER_BLOCKING_MAJOR_MS,
    PSI_UNUSED_MIN_BYTES,
    newest_date,
    parse_date,
    rule_article_dates,
    rule_content_stale,
    rule_html_too_large,
    rule_psi_audits,
    rule_psi_other,
    rule_schema_invalid,
    rule_schema_parse_error,
    rule_viewport_missing,
)
from tests.test_phase1_issues import SITE, OG_FULL, of_type, page, run_all, types

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
CTX = {"now": NOW}


def ago(days):
    return (NOW - timedelta(days=days)).isoformat()


class HtmlTooLargeTest(unittest.TestCase):
    def test_threshold(self):
        issues = list(rule_html_too_large([page("/a/", size_bytes=HTML_MAX_BYTES + 1)], {}))
        self.assertEqual(types(issues), ["html_too_large"])
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(issues[0]["category"], "performance")
        self.assertEqual(issues[0]["details"], {"bytes": HTML_MAX_BYTES + 1, "max_bytes": HTML_MAX_BYTES})
        self.assertEqual(list(rule_html_too_large([page("/a/", size_bytes=HTML_MAX_BYTES)], {})), [])
        self.assertEqual(list(rule_html_too_large([page("/a/")], {})), [])  # veld ontbreekt
        self.assertEqual(list(rule_html_too_large([page("/a/", size_bytes=HTML_MAX_BYTES + 1,
                                                        content_type="application/pdf")], {})), [])


class ViewportTest(unittest.TestCase):
    def test_per_page(self):
        pages = [page("/", facts={"viewport": None}), page("/a/", facts={"viewport": "width=device-width"}),
                 page("/b/", facts={"viewport": "width=device-width"})]
        issues = list(rule_viewport_missing(pages, {}))
        self.assertEqual([(i["issue_type"], i["url"]) for i in issues], [("viewport_missing", SITE + "/")])
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(issues[0]["category"], "performance")

    def test_site_wide(self):
        issues = list(rule_viewport_missing([page("/", facts={"viewport": None}), page("/a/", facts={"viewport": ""})], {}))
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual((issues[0]["details"]["page_count"], issues[0]["details"]["total"]), (2, 2))

    def test_key_missing_is_not_checked(self):
        self.assertEqual(list(rule_viewport_missing([page("/", facts={}), page("/a/", facts=None), page("/b/")], {})), [])


class ArticleDatesTest(unittest.TestCase):
    def test_no_date(self):
        p = page("/blog/a/", schema_types=["BlogPosting"], facts={"dates": {}})
        issues = list(rule_article_dates([p], {}))
        self.assertEqual(types(issues), ["article_no_date"])
        self.assertEqual(issues[0]["category"], "ai")
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(issues[0]["details"], {"article_by": "schema", "dates": {}})

    def test_og_type_article(self):
        p = page("/blog/a/", open_graph={**OG_FULL, "og:type": "article"}, facts={"dates": {"published": None}})
        issues = list(rule_article_dates([p], {}))
        self.assertEqual(types(issues), ["article_no_date"])
        self.assertEqual(issues[0]["details"]["article_by"], "og:type")

    def test_no_modified(self):
        p = page("/blog/a/", schema_types=["Article"], facts={"dates": {"published": "2025-01-01"}})
        self.assertEqual(types(rule_article_dates([p], {})), ["article_no_modified"])
        both = page("/blog/a/", schema_types=["NewsArticle"],
                    facts={"dates": {"published": "2025-01-01", "modified": "2025-06-01"}})
        self.assertEqual(list(rule_article_dates([both], {})), [])

    def test_not_an_article_or_no_dates(self):
        self.assertEqual(list(rule_article_dates([page("/dienst/", schema_types=["Service"], facts={"dates": {}})], {})), [])
        self.assertEqual(list(rule_article_dates([page("/blog/a/", schema_types=["BlogPosting"], facts={})], {})), [])
        self.assertEqual(list(rule_article_dates([page("/blog/a/", schema_types=["BlogPosting"])], {})), [])

    def test_template(self):
        pages = [page(f"/blog/{i}/", schema_types=["BlogPosting"], facts={"dates": {}}) for i in range(3)]
        issues = list(rule_article_dates(pages, {}))
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual(issues[0]["details"]["page_count"], 3)


class ContentStaleTest(unittest.TestCase):
    def stale(self, *pages):
        return list(rule_content_stale(list(pages), CTX))

    def test_old_modified(self):
        issues = self.stale(page("/a/", facts={"dates": {"modified": ago(400)}}), page("/b/", facts={"dates": {"modified": ago(10)}}))
        self.assertEqual([i["url"] for i in issues], [SITE + "/a/"])
        self.assertEqual(issues[0]["category"], "ai")
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(issues[0]["details"], {"date": (NOW - timedelta(days=400)).date().isoformat(),
                                                "source": "modified", "age_days": 400})

    def test_order_of_sources(self):
        # modified gaat voor lastmod, lastmod voor published.
        p = page("/a/", facts={"dates": {"modified": ago(10), "published": ago(900)}, "lastmod": ago(800)})
        self.assertEqual(self.stale(p, page("/b/")), [])
        p = page("/a/", facts={"dates": {"published": ago(10)}, "lastmod": ago(500)})
        self.assertEqual(self.stale(p, page("/b/"))[0]["details"]["source"], "lastmod")
        p = page("/a/", facts={"dates": {"published": ago(500)}})
        self.assertEqual(self.stale(p, page("/b/"))[0]["details"]["source"], "published")

    def test_without_date_skipped(self):
        self.assertEqual(self.stale(page("/a/", facts={"dates": {}}), page("/b/", facts={}), page("/c/")), [])
        self.assertEqual(self.stale(page("/a/", facts={"dates": {"modified": "geen datum"}})), [])

    def test_site_wide(self):
        pages = [page(f"/p{i}/", facts={"lastmod": ago(400 + i)}) for i in range(3)]
        issues = self.stale(*pages)
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual((issues[0]["details"]["page_count"], issues[0]["details"]["total"]), (3, 3))
        # Oudste eerst.
        self.assertEqual(issues[0]["details"]["pages"][0]["url"], SITE + "/p2/")

    def test_threshold(self):
        self.assertEqual(len(self.stale(page("/a/", facts={"lastmod": ago(365)}), page("/b/"))), 1)
        self.assertEqual(self.stale(page("/a/", facts={"lastmod": ago(364)}), page("/b/")), [])

    def test_in_full_run_without_ctx(self):
        # Zonder ctx["now"] rekent de regel vanaf nu.
        issues = of_type(run_all([page("/a/", facts={"lastmod": "2001-01-01"}), page("/b/")]), "content_stale")
        self.assertEqual(len(issues), 1)


class ParseDateTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_date("2025-03-01"), datetime(2025, 3, 1, tzinfo=timezone.utc))
        self.assertEqual(parse_date("2025-03-01T10:00:00Z"), datetime(2025, 3, 1, 10, tzinfo=timezone.utc))
        self.assertEqual(parse_date("2025-03-01T12:00:00+02:00"), datetime(2025, 3, 1, 10, tzinfo=timezone.utc))
        self.assertEqual(parse_date("2025-03-01T12:00:00.000+0200 extra"), datetime(2025, 3, 1, tzinfo=timezone.utc))
        for value in (None, "", "gisteren", 20250301):
            self.assertIsNone(parse_date(value), value)

    def test_newest_date_none(self):
        self.assertIsNone(newest_date(page("/a/")))


# --- ronde 3 ------------------------------------------------------------------

PSI_TYPES = (
    "psi_lcp_discovery", "psi_unsized_images", "psi_image_delivery", "psi_text_compression", "psi_plugins",
    "psi_unminified", "psi_unused_code", "psi_render_blocking", "psi_cache_ttl", "psi_other",
    "psi_font_size", "psi_tap_targets", "psi_content_width",
)
SCHEMA_TYPES = ("schema_parse_error", "schema_invalid")


def audit(key, ms=None, size=None, items=()):
    return {"id": key, "title": key.replace("_", " "), "display": None,
            "savings_ms": ms, "savings_bytes": size, "items": list(items)}


def measured(path, *audits, other=None):
    """Pagina met een PageSpeed-meting; `audits` = niet-geslaagde audits."""
    cwv = {"lab": {}, "audits": {a["id"]: a for a in audits}}
    if other is not None:
        cwv["audits_other"] = other
    return page(path, cwv=cwv)


def psi(*pages):
    return list(rule_psi_audits(list(pages), {}))


class RegistrationRound3Test(unittest.TestCase):
    def test_types_are_registered(self):
        for t in PSI_TYPES + SCHEMA_TYPES:
            with self.subTest(t=t):
                self.assertEqual(issues_module.ISSUE_TYPES[t]["category"], "performance" if t in PSI_TYPES else "ai")
                self.assertEqual(issues_module.ISSUE_TYPE_SINCE[t], 5)
        # Bestaande types blijven op regelset 4.
        self.assertEqual(issues_module.ISSUE_TYPE_SINCE["html_too_large"], 4)

    def test_rules_registered(self):
        for rule in (rule_psi_audits, rule_psi_other, rule_schema_parse_error, rule_schema_invalid):
            self.assertEqual(issues_module.RULES.count(rule), 1)
        # De sitemap-monitor meet geen PageSpeed; structured data kan wel per pagina.
        self.assertNotIn(rule_psi_audits, issues_module.PAGE_RULES)
        self.assertNotIn(rule_psi_other, issues_module.PAGE_RULES)
        self.assertIn(rule_schema_parse_error, issues_module.PAGE_RULES)
        self.assertIn(rule_schema_invalid, issues_module.PAGE_RULES)


class PsiWithoutDataTest(unittest.TestCase):
    def test_old_scans_and_missing_fields(self):
        pages = [
            page("/a/"),                                   # cwv None
            page("/b/", cwv={"lab": {"lcp": 1000}}),       # meting van vóór ronde 3: geen audits
            page("/c/", cwv={"audits": None}),
            page("/d/", cwv={"audits": {"render_blocking": None, "font_size": "kapot"}}),
            page("/e/", cwv="geen dict"),
        ]
        self.assertEqual(psi(*pages), [])
        self.assertEqual(list(rule_psi_other(pages, {})), [])
        issues = run_all(pages[:-1])  # cwv als tekst laten andere regels niet toe
        self.assertFalse([i for i in issues if i["issue_type"] in PSI_TYPES + ("image_wrong_size",)])

    def test_audit_with_missing_fields(self):
        # Alleen het type, geen besparing of bestanden: het afkeuren zelf telt.
        issues = psi(page("/a/", cwv={"audits": {"font_size": {}}}))
        self.assertEqual(types(issues), ["psi_font_size"])
        self.assertEqual(issues[0]["details"]["items"], [])
        self.assertIsNone(issues[0]["details"]["savings_ms"])


class PsiAuditsTest(unittest.TestCase):
    def test_per_page_when_one_page_fails(self):
        files = [f"{SITE}/wp-content/{i}.js" for i in range(12)]
        pages = [measured("/a/", audit("render_blocking", ms=800, items=files)), measured("/b/"), measured("/c/")]
        issues = psi(*pages)
        self.assertEqual([(i["issue_type"], i["url"]) for i in issues], [("psi_render_blocking", SITE + "/a/")])
        issue = issues[0]
        self.assertEqual(issue["category"], "performance")
        self.assertEqual(issue["severity"], "middel")  # ≥ PSI_RENDER_BLOCKING_MAJOR_MS
        self.assertEqual(issue["details"]["savings_ms"], 800)
        self.assertEqual(issue["details"]["items"], files[:10])
        self.assertEqual(issue["details"]["audits"][0]["audit"], "render_blocking")
        self.assertIn("800 ms", issue["description"])
        self.assertIn(files[0], issue["description"])
        self.assertIn("en nog 7", issue["description"])

    def test_site_wide_when_all_measured_pages_fail(self):
        pages = [
            measured("/a/", audit("text_compression", size=40 * 1024, items=["/a.css"])),
            measured("/b/", audit("text_compression", size=90 * 1024, items=["/b.js", "/a.css"])),
            page("/niet-gemeten/"),  # telt niet mee in het totaal
        ]
        issues = psi(*pages)
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertIsNone(issue["url"])
        self.assertEqual(issue["severity"], "middel")
        details = issue["details"]
        self.assertEqual((details["page_count"], details["total"]), (2, 2))
        self.assertEqual(details["max_savings_bytes"], 90 * 1024)
        self.assertEqual(details["pages"], [SITE + "/b/", SITE + "/a/"])  # grootste besparing eerst
        self.assertEqual(details["items"], ["/b.js", "/a.css"])
        self.assertIn("90 kB", issue["description"])

    def test_negligible_savings_are_ignored(self):
        cases = [
            ("render_blocking", {"ms": PSI_MIN_MS - 1}, {"ms": PSI_MIN_MS}),
            ("image_delivery", {"size": PSI_IMAGE_MIN_BYTES - 1, "ms": 10}, {"size": PSI_IMAGE_MIN_BYTES}),
            ("unused_js", {"size": PSI_UNUSED_MIN_BYTES - 1}, {"size": PSI_UNUSED_MIN_BYTES}),
            ("cache_ttl", {"size": PSI_CACHE_MIN_BYTES - 1}, {"size": PSI_CACHE_MIN_BYTES}),
            ("unminified_css", {"size": 1024, "ms": 0}, {"size": 1024, "ms": PSI_MIN_MS}),  # tijd telt ook
        ]
        for key, low, enough in cases:
            with self.subTest(key=key):
                self.assertEqual(psi(measured("/a/", audit(key, **low)), measured("/b/")), [])
                self.assertEqual(len(psi(measured("/a/", audit(key, **enough)), measured("/b/"))), 1)

    def test_severity_by_savings(self):
        small = psi(measured("/a/", audit("image_delivery", size=PSI_IMAGE_MIN_BYTES)), measured("/b/"))
        big = psi(measured("/a/", audit("image_delivery", size=PSI_IMAGE_MAJOR_BYTES)), measured("/b/"))
        slow = psi(measured("/a/", audit("image_delivery", ms=1000)), measured("/b/"))
        self.assertEqual([small[0]["severity"], big[0]["severity"], slow[0]["severity"]], ["laag", "middel", "middel"])
        rb = psi(measured("/a/", audit("render_blocking", ms=PSI_RENDER_BLOCKING_MAJOR_MS - 1)), measured("/b/"))
        self.assertEqual(rb[0]["severity"], "laag")

    def test_combined_audits_give_one_issue(self):
        issues = psi(measured("/a/", audit("unminified_css", size=12 * 1024, ms=50, items=["/s.css"]),
                              audit("unminified_js", size=30 * 1024, ms=150, items=["/s.js"])), measured("/b/"))
        self.assertEqual(types(issues), ["psi_unminified"])
        details = issues[0]["details"]
        self.assertEqual([a["audit"] for a in details["audits"]], ["unminified_css", "unminified_js"])
        self.assertEqual(details["savings_bytes"], 42 * 1024)  # bytes opgeteld
        self.assertEqual(details["savings_ms"], 150)            # tijd: de grootste
        self.assertEqual(details["items"], ["/s.css", "/s.js"])
        only_js = psi(measured("/a/", audit("unused_js", size=50 * 1024)), measured("/b/"))
        self.assertEqual(types(only_js), ["psi_unused_code"])

    def test_every_audit_key_has_a_type(self):
        expected = {
            "lcp_discovery": ("psi_lcp_discovery", "middel"), "unsized_images": ("psi_unsized_images", "laag"),
            "image_delivery": ("psi_image_delivery", "laag"), "text_compression": ("psi_text_compression", "middel"),
            "plugins": ("psi_plugins", "laag"), "unminified_js": ("psi_unminified", "laag"),
            "unused_css": ("psi_unused_code", "laag"), "render_blocking": ("psi_render_blocking", "laag"),
            "cache_ttl": ("psi_cache_ttl", "laag"), "font_size": ("psi_font_size", "middel"),
            "tap_targets": ("psi_tap_targets", "laag"), "content_width": ("psi_content_width", "middel"),
        }
        for key, (issue_type, severity) in expected.items():
            with self.subTest(key=key):
                issues = psi(measured("/a/", audit(key)), measured("/b/"))
                self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [(issue_type, severity)])
                self.assertEqual(issues[0]["category"], "performance")

    def test_unsized_images_refers_to_html_check(self):
        issues = psi(measured("/a/", audit("unsized_images")), measured("/b/"))
        self.assertIn("Afbeeldingen zonder breedte en hoogte", issues[0]["description"])

    def test_single_measured_page_is_per_page(self):
        issues = psi(measured("/a/", audit("plugins")))
        self.assertEqual(issues[0]["url"], SITE + "/a/")

    def test_in_full_run(self):
        issues = run_all([measured("/a/", audit("font_size")), measured("/b/", audit("font_size"))])
        self.assertEqual(len(of_type(issues, "psi_font_size")), 1)
        monitor = issues_module.generate_page_issues([measured("/a/", audit("font_size"), other=[{"id": "x"}])])
        self.assertFalse([i for i in monitor if i["issue_type"] in PSI_TYPES])


class PsiOtherTest(unittest.TestCase):
    def test_counts_per_audit(self):
        dom = {"id": "dom-size", "title": "Vermijd een te grote DOM"}
        js = {"id": "bootup-time", "title": "Verkort de JavaScript-uitvoertijd"}
        pages = [
            measured("/a/", other=[dom, js, dom]),  # dubbel op één pagina telt één keer
            measured("/b/", other=[dom]),
            measured("/c/", other=[]),
            measured("/d/"),
            page("/oud/", cwv={"lab": {}, "audits_other": [js]}),  # zonder audits: geen ronde 3-meting
        ]
        issues = list(rule_psi_other(pages, {}))
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertEqual((issue["issue_type"], issue["severity"], issue["category"]), ("psi_other", "laag", "performance"))
        self.assertIsNone(issue["url"])
        self.assertEqual(issue["details"], {
            "audits": [{"id": "dom-size", "title": dom["title"], "page_count": 2},
                       {"id": "bootup-time", "title": js["title"], "page_count": 1}],
            "audit_count": 2, "total": 4,
        })
        self.assertIn("(2×)", issue["description"])

    def test_one_page_is_still_site_wide_and_max_15(self):
        other = [{"id": f"audit-{i:02d}", "title": f"Audit {i:02d}"} for i in range(20)]
        issues = list(rule_psi_other([measured("/a/", other=other)], {}))
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual(len(issues[0]["details"]["audits"]), 15)
        self.assertEqual(issues[0]["details"]["audit_count"], 20)

    def test_nothing_or_bad_rows(self):
        self.assertEqual(list(rule_psi_other([measured("/a/", other=[]), measured("/b/", other=["x", None, {}])], {})), [])


def with_schema(path, blocks=1, parse_errors=0, problems=()):
    return page(path, facts={"schema": {"blocks": blocks, "parse_errors": parse_errors, "problems": list(problems)}})


class SchemaParseErrorTest(unittest.TestCase):
    def test_per_page(self):
        issues = list(rule_schema_parse_error([with_schema("/a/", blocks=3, parse_errors=1), with_schema("/b/")], {}))
        self.assertEqual([(i["issue_type"], i["url"]) for i in issues], [("schema_parse_error", SITE + "/a/")])
        self.assertEqual((issues[0]["severity"], issues[0]["category"]), ("middel", "ai"))
        self.assertEqual(issues[0]["details"], {"parse_errors": 1, "blocks": 3})

    def test_no_errors_or_no_data(self):
        pages = [with_schema("/a/"), page("/b/"), page("/c/", facts={}), page("/d/", facts={"schema": "x"}),
                 page("/e/", facts={"schema": {}})]
        self.assertEqual(list(rule_schema_parse_error(pages, {})), [])

    def test_template(self):
        pages = [with_schema(f"/p{i}/", parse_errors=1) for i in range(12)] + [with_schema("/ok/")]
        issues = list(rule_schema_parse_error(pages, {}))
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual((issues[0]["details"]["page_count"], issues[0]["details"]["total"]), (12, 13))

    def test_monitor(self):
        issues = of_type(issues_module.generate_page_issues([with_schema("/a/", parse_errors=2)]), "schema_parse_error")
        self.assertEqual([i["url"] for i in issues], [SITE + "/a/"])


class SchemaInvalidTest(unittest.TestCase):
    ORG = "Organization: 'logo' ontbreekt"

    def test_per_page(self):
        problems = ["Product: 'offers' ontbreekt", "Product: 'name' ontbreekt"]
        issues = list(rule_schema_invalid([with_schema("/a/", problems=problems), with_schema("/b/")], {}))
        self.assertEqual([(i["issue_type"], i["url"]) for i in issues], [("schema_invalid", SITE + "/a/")])
        self.assertEqual((issues[0]["severity"], issues[0]["category"]), ("laag", "ai"))
        self.assertEqual(issues[0]["details"], {"problems": problems, "blocks": 1})

    def test_three_problems_is_middel(self):
        issues = list(rule_schema_invalid([with_schema("/a/", problems=["x", "y", "z", "x"])], {}))
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(issues[0]["details"]["problems"], ["x", "y", "z"])

    def test_no_problems_or_no_data(self):
        pages = [with_schema("/a/"), page("/b/"), page("/c/", facts={"schema": {"problems": None}})]
        self.assertEqual(list(rule_schema_invalid(pages, {})), [])

    def test_site_wide_message_and_own_messages(self):
        pages = [with_schema(f"/p{i}/", problems=[self.ORG]) for i in range(11)]
        pages.append(with_schema("/product/", problems=[self.ORG, "Product: 'offers' ontbreekt"]))
        pages.append(with_schema("/ok/"))
        issues = list(rule_schema_invalid(pages, {}))
        site = [i for i in issues if i["url"] is None]
        own = [i for i in issues if i["url"] is not None]
        self.assertEqual(len(site), 1)
        self.assertEqual(site[0]["details"]["problem"], self.ORG)
        self.assertEqual((site[0]["details"]["page_count"], site[0]["details"]["total"]), (12, 13))
        # Per pagina alleen wat niet sitebreed is.
        self.assertEqual([(i["url"], i["details"]["problems"]) for i in own],
                         [(SITE + "/product/", ["Product: 'offers' ontbreekt"])])

    def test_below_template_share_is_per_page(self):
        pages = [with_schema(f"/p{i}/", problems=[self.ORG]) for i in range(3)] + [with_schema("/ok/")]
        issues = list(rule_schema_invalid(pages, {}))
        self.assertEqual(len(issues), 3)
        self.assertTrue(all(i["url"] for i in issues))

    def test_not_indexable_skipped(self):
        p = page("/a/", indexable=False, facts={"schema": {"blocks": 1, "parse_errors": 1, "problems": ["x"]}})
        self.assertEqual(list(rule_schema_invalid([p], {})) + list(rule_schema_parse_error([p], {})), [])


if __name__ == "__main__":
    unittest.main()
