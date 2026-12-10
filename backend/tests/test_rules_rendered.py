"""Regels van de browsercontrole (ronde 6, regelset 7): services/rules_rendered.py."""
import unittest

# Eerst issues laden: wordt rules_rendered als eerste geïmporteerd, dan laadt issues.py het
# halverwege (kringverwijzing) en mist het de TYPES en MODULE_RULES van deze module.
from app.features.launch_checklist.services import issues as issues_module  # noqa: I001
from app.features.launch_checklist.services import rules_rendered
from app.features.launch_checklist.services.rules_rendered import (
    CONTENT_WIDTH_TOLERANCE_PX,
    JS_CONTENT_MIN_EXTRA_LINKS,
    JS_CONTENT_MIN_EXTRA_WORDS,
    JS_ERRORS_MANY,
    SMALL_TEXT_MAX_SHARE,
    TAP_TARGETS_MIN,
    TYPES,
    error_key,
    generate_rendered_issues,
)
from app.features.launch_checklist.services.scan_catalog import code_for
from app.features.site_changes.services import verify
from app.features.site_changes.services.changes import topic_for
from tests.test_phase1_issues import SITE, of_type, page, run_all

VIEWPORT = 412


def rendered(path, **kw):
    """Gerenderde pagina zonder iets te melden (zelfde H1, canonical en inhoud als de ruwe HTML)."""
    base = dict(
        status=200, final_url=SITE + path, error=None, title="Een prima title van ruim dertig tekens",
        h1=["Kop"], h1_count=1, canonical=SITE + path, meta_robots=None, word_count=520, internal_links=22,
        console_error_count=0, console_errors=[], failed_request_count=0, failed_requests=[],
        background_images=[], small_text_share=0.1, small_tap_targets=[], small_tap_target_count=0,
        tap_target_count=40, scroll_width=VIEWPORT, viewport_width=VIEWPORT,
    )
    base.update(kw)
    return base


def rpage(path, raw=None, drop=(), **kw):
    """Pagina met ruwe HTML (`raw`: kolommen) en `facts["rendered"]` (`kw`); `drop`: sleutels weg."""
    data = rendered(path, **kw)
    for key in drop:
        data.pop(key, None)
    columns = dict(canonical=SITE + path, meta_robots=None, internal_links=20, facts={"rendered": data})
    columns.update(raw or {})
    return page(path, **columns)


def run(*pages):
    return generate_rendered_issues(list(pages))


def console(*messages):
    return {"console_errors": list(messages), "console_error_count": len(messages)}


def failed(url, kind, status=None, reason=None):
    return {"url": url, "kind": kind, "status": status, "reason": reason}


class NoDataTest(unittest.TestCase):
    def test_clean_page_gives_nothing(self):
        self.assertEqual(run(rpage("/a/")), [])

    def test_without_rendered_nothing(self):
        bad = dict(h1=["Iets anders"], h1_count=3, word_count=5000, small_text_share=0.9, scroll_width=2000,
                   **console("TypeError: x is undefined"))
        for facts in (None, {}, {"rendered": None}, {"rendered": "kapot"}, {"other": 1}):
            self.assertEqual(run(page("/a/", facts=facts)), [], facts)
        self.assertEqual(run(page("/a/")), [])  # pagina-object zonder het veld facts (oude scan)
        # Hele nulmeting op oude pagina's: geen enkel type uit deze module, en geen fout.
        issues = run_all([page("/", canonical=f"{SITE}/"), page("/a/", canonical=f"{SITE}/a/", facts=None)])
        self.assertEqual([i for i in issues if i["issue_type"] in TYPES], [])
        # Met `error` niets, wat er verder ook in staat.
        self.assertEqual(run(rpage("/a/", error="Timeout 30000ms exceeded", **bad)), [])

    def test_browser_error_status_or_other_url_gives_nothing(self):
        bad = dict(h1=["Iets anders"], small_text_share=0.9)
        self.assertEqual(run(rpage("/a/", status=403, **bad)), [])
        self.assertEqual(run(rpage("/a/", final_url=f"{SITE}/login/", **bad)), [])
        # Alleen een slash verschil: dezelfde pagina.
        self.assertEqual(len(run(rpage("/a/", final_url=f"{SITE}/a", **bad))), 2)

    def test_only_indexable_html(self):
        bad = dict(h1=["Iets anders"], small_text_share=0.9)
        for raw in ({"indexable": False, "indexability_reason": "noindex (meta robots)"}, {"status_code": 404},
                    {"content_type": "application/pdf"}):
            self.assertEqual(run(rpage("/a/", raw=raw, **bad)), [], raw)

    def test_missing_key_skips_only_that_check(self):
        p = rpage("/a/", small_text_share=0.9, scroll_width=VIEWPORT + 100, drop=("scroll_width",))
        self.assertEqual([i["issue_type"] for i in run(p)], ["mobile_small_text"])
        p = rpage("/a/", failed_requests=[failed(f"{SITE}/api/x", "xhr", 500)],
                  drop=("console_errors", "console_error_count"))
        self.assertEqual([i["issue_type"] for i in run(p)], ["js_errors"])
        p = rpage("/a/", meta_robots="noindex", canonical=f"{SITE}/b/", drop=("canonical",))
        issues = run(p)
        self.assertEqual([i["details"]["problems"] for i in issues], [["noindex_rendered"]])
        # Zonder H1-gegevens geen H1-punten, wel de andere.
        p = rpage("/a/", h1=["Anders"], small_text_share=0.9, drop=("h1_count",))
        self.assertEqual([i["issue_type"] for i in run(p)], ["mobile_small_text"])

    def test_only_own_types_since_7(self):
        pages = [
            rpage("/a/", raw={"h1": [], "h1_count": 0, "word_count": 100}, word_count=900, meta_robots="noindex",
                  background_images=[{"url": f"{SITE}/bg.jpg", "selector": ".hero"}], small_text_share=0.8,
                  small_tap_targets=[f"a.t{i}" for i in range(10)], small_tap_target_count=10,
                  scroll_width=900, failed_requests=[failed(f"{SITE}/app.js", "script", 404)],
                  **console("ReferenceError: jQuery is not defined")),
            rpage("/b/", h1=["X", "Y"], h1_count=2, raw={"h1": ["Kop"], "h1_count": 1}),
        ]
        issues = run(*pages)
        # /b/: de eigen H1 is vervangen én er zijn er twee, dus ook h1_rendered_only ('aangepast').
        self.assertEqual(sorted({i["issue_type"] for i in issues}), sorted(TYPES))
        self.assertTrue(all(i["issue_type"] in TYPES for i in issues))
        for issue_type in TYPES:
            self.assertEqual(issues_module.ISSUE_TYPE_SINCE[issue_type], 7, issue_type)
            self.assertEqual(issues_module.ISSUE_TYPES[issue_type], TYPES[issue_type])
        self.assertGreaterEqual(issues_module.RULESET_VERSION, 7)
        self.assertEqual(rules_rendered.MODULE_PAGE_RULES, [])

    def test_catalog_codes(self):
        codes = {
            "h1_rendered_only": "O3.8", "h1_multiple_rendered": "O3.2", "js_only_content": "A7.3",
            "js_changes_indexing": "A7.4", "js_errors": "A7.5", "page_js_broken": "T11.2",
            "background_image_no_alt": "C1.4", "mobile_small_text": "P8.2", "mobile_tap_targets": "P8.3",
            "mobile_content_width": "P8.4",
        }
        self.assertEqual(set(codes), set(TYPES))
        for issue_type, code in codes.items():
            self.assertEqual(code_for(issue_type), code, issue_type)

    def test_full_run_includes_rendered_rules(self):
        issues = run_all([rpage("/a/", scroll_width=900)])
        self.assertEqual(len(of_type(issues, "mobile_content_width")), 1)


class H1Test(unittest.TestCase):
    def test_h1_only_after_rendering(self):
        p = rpage("/a/", raw={"h1": [], "h1_count": 0}, h1=["Welkom"], h1_count=1)
        issues = run(p)
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("h1_rendered_only", "middel")])
        self.assertEqual(issues[0]["category"], "on-page")
        self.assertEqual(issues[0]["details"], {"change": "rendered_only", "raw_h1": [], "rendered_h1": ["Welkom"],
                                                "raw_h1_count": 0, "rendered_h1_count": 1})
        self.assertIn("H1 ontbreekt", issues[0]["description"])
        # Het punt 'H1 ontbreekt' uit de ruwe HTML blijft staan.
        full = run_all([p])
        self.assertEqual(len(of_type(full, "h1_missing")), 1)
        self.assertEqual(len(of_type(full, "h1_rendered_only")), 1)

    def test_h1_changed_by_javascript(self):
        issues = run(rpage("/a/", h1=["Andere kop"]))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("h1_rendered_only", "laag")])
        self.assertEqual(issues[0]["details"]["change"], "changed")
        # Hoofdletters en witruimte tellen niet.
        self.assertEqual(run(rpage("/a/", raw={"h1": ["Over  ons"]}, h1=[" over ons "])), [])

    def test_h1_removed_by_javascript(self):
        issues = run(rpage("/a/", h1=[], h1_count=0))
        self.assertEqual([(i["issue_type"], i["severity"], i["details"]["change"]) for i in issues],
                         [("h1_rendered_only", "middel", "removed")])

    def test_no_h1_anywhere_gives_nothing(self):
        self.assertEqual(run(rpage("/a/", raw={"h1": [], "h1_count": 0}, h1=[], h1_count=0)), [])

    def test_multiple_h1_after_rendering(self):
        p = rpage("/a/", h1=["Kop", "Nieuwsbrief", "Cookies"], h1_count=3)
        issues = run(p)
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("h1_multiple_rendered", "middel")])
        self.assertEqual(issues[0]["details"]["rendered_h1"], ["Kop", "Nieuwsbrief", "Cookies"])
        self.assertIn("crawlers die JavaScript uitvoeren", issues[0]["description"])
        # Een extra H1 vóór de eigen H1: de eigen H1 staat er nog, dus alleen 'meerdere'.
        issues = run(rpage("/a/", h1=["Pop-up", "Kop"], h1_count=2))
        self.assertEqual([i["issue_type"] for i in issues], ["h1_multiple_rendered"])
        # De ruwe HTML had er al twee: dat meldt h1_multiple.
        self.assertEqual(run(rpage("/a/", raw={"h1": ["Kop", "B"], "h1_count": 2}, h1=["Kop", "B", "C"],
                                   h1_count=3)), [])
        # Geen H1 in de ruwe HTML en twee in de browser: één punt (O3.8) met de teksten.
        issues = run(rpage("/a/", raw={"h1": [], "h1_count": 0}, h1=["A", "B"], h1_count=2))
        self.assertEqual([i["issue_type"] for i in issues], ["h1_rendered_only"])
        self.assertEqual(issues[0]["details"]["rendered_h1"], ["A", "B"])

    def test_js_only_content_takes_the_h1(self):
        p = rpage("/a/", raw={"h1": [], "h1_count": 0, "word_count": 40}, h1=["Welkom"], h1_count=1, word_count=800)
        issues = run(p)
        self.assertEqual([i["issue_type"] for i in issues], ["js_only_content"])
        self.assertTrue(issues[0]["details"]["h1_rendered_only"])


class JsOnlyContentTest(unittest.TestCase):
    def check(self, raw, **kw):
        return of_type(run(rpage("/a/", raw=raw, **kw)), "js_only_content")

    def test_words_threshold(self):
        issues = self.check({"word_count": 300}, word_count=600)
        self.assertEqual([i["severity"] for i in issues], ["middel"])
        self.assertEqual(issues[0]["category"], "ai")
        self.assertEqual(issues[0]["details"], {"by": ["words"], "raw_words": 300, "rendered_words": 600,
                                                "raw_links": 20, "rendered_links": 22})
        self.assertIn("geen JavaScript", issues[0]["description"])
        self.assertEqual(self.check({"word_count": 300}, word_count=599), [])  # net geen 2×
        # Minstens 150 woorden meer.
        self.assertEqual(self.check({"word_count": 100}, word_count=100 + JS_CONTENT_MIN_EXTRA_WORDS - 1), [])
        issues = self.check({"word_count": 100}, word_count=100 + JS_CONTENT_MIN_EXTRA_WORDS)
        self.assertEqual([i["severity"] for i in issues], ["hoog"])  # ruwe HTML onder 150 woorden

    def test_links_threshold(self):
        issues = self.check({"internal_links": 10}, internal_links=10 + JS_CONTENT_MIN_EXTRA_LINKS)
        self.assertEqual(issues[0]["details"]["by"], ["links"])
        self.assertEqual((issues[0]["details"]["raw_links"], issues[0]["details"]["rendered_links"]), (10, 20))
        self.assertEqual(self.check({"internal_links": 10}, internal_links=19), [])
        self.assertEqual(self.check({"internal_links": 20}, internal_links=39), [])
        self.assertEqual(self.check({"internal_links": 5}, internal_links=14), [])  # wel 2×, geen 10 meer

    def test_missing_counts(self):
        self.assertEqual(self.check({"word_count": None}, word_count=900), [])
        self.assertEqual(self.check({"word_count": 100}, word_count=900, drop=("word_count",)), [])

    def test_supersedes_raw_html_few_words(self):
        few = rpage("/a/", raw={"word_count": 80}, word_count=700)
        issues = run_all([few])
        self.assertEqual(len(of_type(issues, "js_only_content")), 1)
        self.assertEqual(of_type(issues, "raw_html_few_words"), [])
        # Zonder browsercontrole blijft C2.3 staan.
        self.assertEqual(len(of_type(run_all([page("/a/", word_count=80)]), "raw_html_few_words")), 1)
        pairs = issues_module.superseded_pairs(run(few))
        self.assertIn((f"{SITE}/a/", "raw_html_few_words"), pairs)


class JsChangesIndexingTest(unittest.TestCase):
    def test_noindex_only_after_rendering(self):
        issues = run(rpage("/a/", meta_robots="noindex, follow"))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("js_changes_indexing", "hoog")])
        self.assertEqual(issues[0]["details"], {"problems": ["noindex_rendered"], "raw_meta_robots": None,
                                                "rendered_meta_robots": "noindex, follow"})
        self.assertEqual(run(rpage("/a/", meta_robots="index, follow")), [])
        self.assertEqual(run(rpage("/a/", raw={"meta_robots": "index"}, meta_robots="max-image-preview:large")), [])

    def test_canonical_only_after_rendering(self):
        issues = run(rpage("/a/", raw={"canonical": None}))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("js_changes_indexing", "middel")])
        self.assertEqual(issues[0]["details"]["problems"], ["canonical_rendered_only"])
        self.assertEqual(run(rpage("/a/", raw={"canonical": None}, canonical=None)), [])

    def test_canonical_changed(self):
        issues = run(rpage("/a/", canonical=f"{SITE}/b/"))
        self.assertEqual(issues[0]["details"], {"problems": ["canonical_changed"], "raw_canonical": f"{SITE}/a/",
                                                "rendered_canonical": f"{SITE}/b/"})
        # Zelfde URL met andere schrijfwijze (slash, relatief) is geen wijziging.
        self.assertEqual(run(rpage("/a/", canonical=f"{SITE}/a")), [])
        self.assertEqual(run(rpage("/a/", canonical="/a/")), [])

    def test_noindex_and_canonical_in_one_issue(self):
        issues = run(rpage("/a/", meta_robots="noindex", canonical=f"{SITE}/b/"))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "hoog")
        self.assertEqual(issues[0]["details"]["problems"], ["noindex_rendered", "canonical_changed"])


class JsErrorsTest(unittest.TestCase):
    def test_console_error_on_one_page(self):
        issues = run(rpage("/a/", **console("Uncaught TypeError: x is undefined at app.js:12:5")))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("js_errors", "laag")])
        self.assertEqual(issues[0]["category"], "ai")
        self.assertEqual(issues[0]["details"]["errors"], ["Uncaught TypeError: x is undefined at app.js:12:5"])
        self.assertEqual(issues[0]["details"]["count"], 1)

    def test_many_errors_is_middel(self):
        messages = [f"Error {name}" for name in "abcdefg"[:JS_ERRORS_MANY]]
        self.assertEqual(run(rpage("/a/", **console(*messages)))[0]["severity"], "middel")
        self.assertEqual(run(rpage("/a/", **console(*messages[:-1])))[0]["severity"], "laag")
        # Dezelfde melding met andere regelnummers telt als één fout.
        same = [f"TypeError at app.js:{n}:{n}" for n in range(JS_ERRORS_MANY)]
        issues = run(rpage("/a/", **console(*same)))
        self.assertEqual((issues[0]["severity"], issues[0]["details"]["count"]), ("laag", 1))

    def test_resource_load_messages_are_not_counted(self):
        p = rpage("/a/", **console("Failed to load resource: the server responded with a status of 404 ()",
                                   "Failed to load resource: net::ERR_NAME_NOT_RESOLVED"))
        self.assertEqual(run(p), [])

    def test_failed_requests(self):
        api = f"{SITE}/wp-json/x"
        issues = run(rpage("/a/", failed_requests=[failed(api, "xhr", 500), failed(f"{SITE}/f.woff2", "font", None,
                                                                                     "net::ERR_FAILED")]))
        self.assertEqual(len(issues), 1)
        self.assertEqual([r["url"] for r in issues[0]["details"]["requests"]], [api, f"{SITE}/f.woff2"])
        for item in (failed(api, "xhr", 403), failed(api, "xhr", 429), failed(api, "xhr", None, "net::ERR_ABORTED"),
                     failed(api, "xhr", 200), failed(f"{SITE}/x.jpg", "image", 404),
                     failed(f"{SITE}/x.css", "stylesheet", 404)):
            self.assertEqual(of_type(run(rpage("/a/", failed_requests=[item])), "js_errors"), [], item)

    def test_unlisted_errors(self):
        issues = run(rpage("/a/", console_errors=[], console_error_count=3))
        self.assertEqual(issues[0]["details"]["unlisted"], 3)
        self.assertIn("3 consolefout", issues[0]["title"])

    def test_same_error_on_all_pages_is_one_site_issue(self):
        pages = [rpage(f"/p{i}/", **console(f"TypeError: e is null at main.min.js?ver=6.{i}:1:{1000 + i}"))
                 for i in range(12)]
        pages[0] = rpage("/p0/", **console("TypeError: e is null at main.min.js?ver=6.0:1:1000", "Eigen fout"))
        issues = of_type(run(*pages), "js_errors")
        site = [i for i in issues if i["url"] is None]
        self.assertEqual(len(site), 1)
        self.assertEqual(site[0]["severity"], "laag")
        self.assertEqual((site[0]["details"]["page_count"], site[0]["details"]["total"]), (12, 12))
        self.assertEqual(site[0]["details"]["message"], "TypeError: e is null at main.min.js?ver=6.0:1:1000")
        # Alleen de eigen fout van /p0/ blijft als punt per pagina.
        own = [i for i in issues if i["url"] is not None]
        self.assertEqual([(i["url"], i["details"]["errors"]) for i in own], [(f"{SITE}/p0/", ["Eigen fout"])])

    def test_two_page_site_with_same_error(self):
        pages = [rpage(f"/p{i}/", **console("Error X")) for i in range(2)]
        issues = run(*pages)
        self.assertEqual([i["url"] for i in issues], [None])

    def test_error_key(self):
        self.assertEqual(error_key("Error at a.js:10:20"), error_key("error  at a.js:11:3"))
        self.assertNotEqual(error_key("Error A"), error_key("Error B"))


class PageJsBrokenTest(unittest.TestCase):
    def test_broken_script(self):
        issues = run(rpage("/a/", failed_requests=[failed(f"{SITE}/oud.js?ver=1", "script", 404)]))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("page_js_broken", "hoog")])
        self.assertEqual(issues[0]["category"], "techniek")
        self.assertEqual(issues[0]["details"], {"count": 1, "files": [
            {"url": f"{SITE}/oud.js?ver=1", "status": 404, "reason": None}]})
        issues = run(rpage("/a/", failed_requests=[failed("https://cdn.weg.nl/x.js", "script", None,
                                                          "net::ERR_NAME_NOT_RESOLVED")]))
        self.assertEqual([i["issue_type"] for i in issues], ["page_js_broken"])

    def test_inconclusive_or_ok_is_skipped(self):
        for status in (200, 301, 401, 403, 429, 503):
            p = rpage("/a/", failed_requests=[failed(f"{SITE}/a.js", "script", status)])
            self.assertEqual(run(p), [], status)
        self.assertEqual(run(rpage("/a/", failed_requests=[failed(f"{SITE}/a.js", "script", None,
                                                                  "net::ERR_ABORTED")])), [])

    def test_same_script_on_many_pages_is_one_site_issue(self):
        pages = [rpage(f"/p{i}/", failed_requests=[failed(f"{SITE}/thema.js?ver={i}", "script", 404)])
                 for i in range(12)]
        pages.append(rpage("/schoon/"))
        issues = run(*pages)
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual((issues[0]["details"]["page_count"], issues[0]["details"]["total"]), (12, 13))


class BackgroundImageTest(unittest.TestCase):
    def test_background_image(self):
        images = [{"url": f"{SITE}/hero.jpg", "selector": "div.hero"}]
        issues = run(rpage("/a/", background_images=images))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("background_image_no_alt", "laag")])
        self.assertEqual(issues[0]["category"], "content")
        self.assertEqual(issues[0]["details"], {"count": 1, "images": images})
        self.assertEqual(run(rpage("/a/", background_images=[])), [])

    def test_same_image_on_many_pages(self):
        logo = {"url": f"{SITE}/footer-bg.jpg", "selector": "footer"}
        pages = [rpage(f"/p{i}/", background_images=[logo]) for i in range(11)]
        pages.append(rpage("/eigen/", background_images=[logo, {"url": f"{SITE}/eigen.jpg", "selector": ".x"}]))
        issues = run(*pages)
        self.assertEqual([i["url"] for i in issues], [None, f"{SITE}/eigen/"])
        self.assertEqual(issues[0]["details"]["images"], [logo])
        self.assertEqual(issues[1]["details"]["images"], [{"url": f"{SITE}/eigen.jpg", "selector": ".x"}])


class MobileTest(unittest.TestCase):
    def test_small_text_threshold(self):
        self.assertEqual(run(rpage("/a/", small_text_share=SMALL_TEXT_MAX_SHARE)), [])
        issues = run(rpage("/a/", small_text_share=0.41))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("mobile_small_text", "middel")])
        self.assertEqual(issues[0]["category"], "performance")
        self.assertEqual(issues[0]["details"], {"small_text_share": 0.41, "max_share": SMALL_TEXT_MAX_SHARE})

    def test_small_text_site_wide(self):
        issues = run(rpage("/a/", small_text_share=0.7), rpage("/b/", small_text_share=0.5))
        self.assertEqual([i["url"] for i in issues], [None])
        self.assertEqual((issues[0]["details"]["page_count"], issues[0]["details"]["total"]), (2, 2))

    def test_tap_targets_threshold(self):
        def check(small, total):
            targets = [f"a.link-{i}" for i in range(small)]
            return run(rpage("/a/", small_tap_targets=targets, small_tap_target_count=small, tap_target_count=total))

        issues = check(TAP_TARGETS_MIN + 1, 59)  # 6 > 5 en 6 > 5,9
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("mobile_tap_targets", "laag")])
        self.assertEqual(issues[0]["details"]["count"], 6)
        self.assertEqual(issues[0]["details"]["tap_target_count"], 59)
        self.assertEqual(check(TAP_TARGETS_MIN, 20), [])  # niet meer dan 5
        self.assertEqual(check(6, 60), [])  # precies 10%

    def test_tap_targets_count_without_list(self):
        issues = run(rpage("/a/", small_tap_targets=[], small_tap_target_count=20, tap_target_count=50))
        self.assertEqual(issues[0]["details"]["count"], 20)
        self.assertEqual(run(rpage("/a/", drop=("tap_target_count",), small_tap_target_count=20)), [])

    def test_same_tap_targets_on_many_pages(self):
        menu = [f"nav a.sub-{i}" for i in range(8)]
        pages = [rpage(f"/p{i}/", small_tap_targets=menu, small_tap_target_count=8, tap_target_count=40)
                 for i in range(12)]
        issues = run(*pages)
        self.assertEqual([i["url"] for i in issues], [None])
        self.assertEqual(issues[0]["details"]["count"], 8)
        self.assertEqual(issues[0]["details"]["page_count"], 12)

    def test_content_width_threshold(self):
        self.assertEqual(run(rpage("/a/", scroll_width=VIEWPORT + CONTENT_WIDTH_TOLERANCE_PX)), [])
        issues = run(rpage("/a/", scroll_width=VIEWPORT + CONTENT_WIDTH_TOLERANCE_PX + 1))
        self.assertEqual([(i["issue_type"], i["severity"]) for i in issues], [("mobile_content_width", "middel")])
        self.assertEqual(issues[0]["details"], {"scroll_width": 418, "viewport_width": VIEWPORT})

    def test_mobile_supersedes_pagespeed_audit(self):
        pairs = issues_module.superseded_pairs(run(rpage("/a/", scroll_width=900, small_text_share=0.9)))
        self.assertEqual(pairs, {(f"{SITE}/a/", "psi_content_width"), (f"{SITE}/a/", "psi_font_size")})


class SiteChangesTest(unittest.TestCase):
    def test_every_type_has_a_topic(self):
        expected = {
            "h1_rendered_only": "headings", "h1_multiple_rendered": "headings", "js_only_content": "text",
            "js_changes_indexing": "technical", "js_errors": "technical", "page_js_broken": "technical",
            "background_image_no_alt": "image_alt", "mobile_small_text": "performance",
            "mobile_tap_targets": "performance", "mobile_content_width": "performance",
        }
        self.assertEqual(set(expected), set(TYPES))
        for issue_type, topic in expected.items():
            self.assertEqual(topic_for(issue_type), topic, issue_type)

    def test_not_checkable_live(self):
        for issue_type in TYPES:
            self.assertFalse(verify.issue_checkable(issue_type), issue_type)


if __name__ == "__main__":
    unittest.main()
