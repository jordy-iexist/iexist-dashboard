"""Ronde 2 van de scan, blok Content: alt-teksten, afmetingen, duplicaten, soft 404 en leesbaarheid."""
import random
import time
import unittest

from app.features.launch_checklist.services import issues as issues_module
from app.features.launch_checklist.services import rules_content
from tests.test_phase1_issues import SITE, of_type, page, run_all

NEW_TYPES = (
    "images_empty_alt", "images_long_alt", "images_no_dimensions", "raw_html_few_words",
    "duplicate_content", "near_duplicate_content", "soft_404", "hard_to_read", "very_hard_to_read",
)
FACT_TYPES = (
    "images_empty_alt", "images_long_alt", "images_no_dimensions", "duplicate_content",
    "near_duplicate_content", "hard_to_read", "very_hard_to_read",
)


def check(issue_type, *pages):
    return of_type(run_all(list(pages)), issue_type)


def flip(hex_hash, *bits):
    value = int(hex_hash, 16)
    for bit in bits:
        value ^= 1 << bit
    return f"{value:016x}"


class RegistrationTest(unittest.TestCase):
    def test_types_are_registered(self):
        for t in NEW_TYPES:
            with self.subTest(t=t):
                self.assertEqual(issues_module.ISSUE_TYPES[t]["category"], "content")
                self.assertEqual(issues_module.ISSUE_TYPE_SINCE[t], 4)

    def test_round_one_rules_not_doubled(self):
        self.assertEqual(issues_module.RULES.count(rules_content.rule_image_too_large), 1)
        self.assertEqual(issues_module.RULES.count(rules_content.rule_placeholder_text), 1)
        page_rules = {r.__name__ for r in issues_module.PAGE_RULES}
        self.assertIn("rule_images_no_dimensions_page", page_rules)
        self.assertNotIn("rule_images_no_dimensions", page_rules)
        self.assertNotIn("rule_duplicate_content", page_rules)


class WithoutFactsTest(unittest.TestCase):
    def test_old_scan_gives_no_fact_based_issues(self):
        for facts in ("absent", None, {}):
            kw = {} if facts == "absent" else {"facts": facts}
            pages = [page("/", images_total=10, **kw), page("/a/", images_total=10, **kw)]
            issues = run_all(pages) + issues_module.generate_page_issues(pages)
            for t in FACT_TYPES:
                self.assertEqual(of_type(issues, t), [], (facts, t))


class ImageAltTest(unittest.TestCase):
    def test_empty_alt_majority(self):
        issues = check("images_empty_alt", page("/a/", images_total=6, facts={"images_empty_alt": 4}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"empty": 4, "total": 6})
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertIn("decoratieve", issues[0]["description"])

    def test_empty_alt_not_reported(self):
        # Precies de helft, of minder dan drie: decoratief is waarschijnlijk.
        self.assertEqual(check("images_empty_alt", page("/a/", images_total=6, facts={"images_empty_alt": 3})), [])
        self.assertEqual(check("images_empty_alt", page("/a/", images_total=2, facts={"images_empty_alt": 2})), [])
        self.assertEqual(check("images_empty_alt", page("/a/", images_total=5, facts={"images_empty_alt": 0})), [])

    def test_long_alt(self):
        alt = "Een heel lange alt-tekst " * 5
        issues = check("images_long_alt", page("/a/", facts={"images_long_alt_count": 1, "images_long_alt": [alt]}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"count": 1, "alts": [alt]})
        self.assertEqual(check("images_long_alt", page("/a/", facts={"images_long_alt_count": 0,
                                                                     "images_long_alt": []})), [])


class NoDimensionsTest(unittest.TestCase):
    def test_per_page(self):
        issues = check("images_no_dimensions", page("/a/", images_total=5, facts={"images_no_dimensions": 3}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"count": 3, "total": 5})
        self.assertEqual(issues[0]["severity"], "laag")
        many = check("images_no_dimensions", page("/a/", images_total=12, facts={"images_no_dimensions": 10}))
        self.assertEqual(many[0]["severity"], "middel")
        self.assertEqual(check("images_no_dimensions", page("/a/", facts={"images_no_dimensions": 0})), [])

    def test_almost_all_pages_is_one_site_wide_issue(self):
        pages = [page(f"/p{i}/", facts={"images_no_dimensions": 2}) for i in range(12)]
        pages.append(page("/goed/", facts={"images_no_dimensions": 0}))
        issues = check("images_no_dimensions", *pages)
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["page_id"])
        self.assertEqual(issues[0]["severity"], "laag")
        self.assertEqual(issues[0]["details"]["page_count"], 12)
        self.assertEqual(issues[0]["details"]["max_per_page"], 2)
        self.assertEqual(len(issues[0]["details"]["pages"]), 12)

    def test_monitor_stays_per_page(self):
        pages = [page(f"/p{i}/", facts={"images_no_dimensions": 2}) for i in range(12)]
        issues = of_type(issues_module.generate_page_issues(pages), "images_no_dimensions")
        self.assertEqual(len(issues), 12)
        self.assertTrue(all(i["page_id"] is not None for i in issues))


class RawHtmlWordsTest(unittest.TestCase):
    def test_few_words(self):
        issues = check("raw_html_few_words", page("/a/", word_count=80))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"word_count": 80})
        self.assertEqual(issues[0]["severity"], "middel")

    def test_enough_words_or_homepage(self):
        self.assertEqual(check("raw_html_few_words", page("/a/", word_count=150)), [])
        self.assertEqual(check("raw_html_few_words", page("/", word_count=20)), [])


HASH = "0f0f0f0f0f0f0f0f"


class DuplicateContentTest(unittest.TestCase):
    def test_exact_duplicates(self):
        pages = [page(f"/p{i}/", facts={"text_hash": "abc", "simhash": HASH}) for i in range(3)]
        pages.append(page("/uniek/", facts={"text_hash": "def", "simhash": "f0f0f0f0f0f0f0f0"}))
        issues = check("duplicate_content", *pages)
        self.assertEqual(len(issues), 3)
        self.assertEqual(issues[0]["details"], {"duplicate_count": 2, "duplicates": [f"{SITE}/p1/", f"{SITE}/p2/"]})
        self.assertEqual(issues[0]["severity"], "middel")
        # Exact en bijna sluiten elkaar uit.
        self.assertEqual(check("near_duplicate_content", *pages), [])

    def test_unique_text(self):
        pages = [page("/a/", facts={"text_hash": "a"}), page("/b/", facts={"text_hash": "b"})]
        self.assertEqual(check("duplicate_content", *pages), [])

    def test_near_duplicates(self):
        pages = [
            page("/seo-almere/", facts={"text_hash": "1", "simhash": HASH}),
            page("/seo-utrecht/", facts={"text_hash": "2", "simhash": flip(HASH, 1, 20, 40)}),
            page("/seo-zwolle/", facts={"text_hash": "3", "simhash": flip(HASH, 2)}),
            page("/ver-weg/", facts={"text_hash": "4", "simhash": flip(HASH, 1, 2, 3, 4)}),
            page("/anders/", facts={"text_hash": "5", "simhash": "f0f0f0f0f0f0f0f0"}),
        ]
        issues = {i["url"]: i for i in check("near_duplicate_content", *pages)}
        almere = issues[f"{SITE}/seo-almere/"]
        self.assertEqual(almere["details"], {"similar_count": 2, "similar": [
            {"url": f"{SITE}/seo-zwolle/", "distance": 1}, {"url": f"{SITE}/seo-utrecht/", "distance": 3},
        ]})
        self.assertEqual(almere["severity"], "laag")
        # /ver-weg/ ligt op 4 bits van almere (te ver), maar op 3 van zwolle.
        self.assertEqual(issues[f"{SITE}/ver-weg/"]["details"]["similar"],
                         [{"url": f"{SITE}/seo-zwolle/", "distance": 3}])
        self.assertNotIn(f"{SITE}/anders/", issues)
        self.assertEqual(check("duplicate_content", *pages), [])

    def test_exact_pair_with_near_third(self):
        pages = [
            page("/a/", facts={"text_hash": "x", "simhash": HASH}),
            page("/b/", facts={"text_hash": "x", "simhash": HASH}),
            page("/c/", facts={"text_hash": "y", "simhash": flip(HASH, 5)}),
        ]
        near = check("near_duplicate_content", *pages)
        self.assertEqual([i["url"] for i in near], [f"{SITE}/c/"])
        self.assertEqual([s["url"] for s in near[0]["details"]["similar"]], [f"{SITE}/a/", f"{SITE}/b/"])
        self.assertEqual(len(check("duplicate_content", *pages)), 2)

    def test_invalid_simhash_is_skipped(self):
        pages = [page("/a/", facts={"simhash": "geen-hex"}), page("/b/", facts={"simhash": HASH})]
        self.assertEqual(check("near_duplicate_content", *pages), [])

    def test_fast_on_2000_pages(self):
        rng = random.Random(1)
        pages = [page(f"/p{i}/", facts={"text_hash": str(i), "simhash": f"{rng.getrandbits(64):016x}"})
                 for i in range(2000)]
        pages[1].facts["simhash"] = flip(pages[0].facts["simhash"], 7)
        start = time.perf_counter()
        issues = list(rules_content.rule_duplicate_content(pages, {}))
        self.assertLess(time.perf_counter() - start, 2.0)
        self.assertEqual({i["url"] for i in issues}, {f"{SITE}/p0/", f"{SITE}/p1/"})


class Soft404Test(unittest.TestCase):
    def test_error_title_with_little_content(self):
        for kw in ({"title": "Pagina niet gevonden - Merk"}, {"h1": ["Oeps! Deze pagina bestaat niet"]},
                   {"title": "Error 404"}, {"title": "Page not found"}):
            with self.subTest(kw=kw):
                issues = check("soft_404", page("/x/", word_count=300, main_word_count=40, **kw))
                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0]["severity"], "middel")
                self.assertEqual(issues[0]["details"]["word_count"], 40)
        issue = check("soft_404", page("/x/", title="Pagina niet gevonden", word_count=50))[0]
        self.assertEqual(issue["details"], {"title": "Pagina niet gevonden", "h1": "Kop",
                                            "match": "niet gevonden", "word_count": 50})

    def test_not_soft_404(self):
        # Genoeg inhoud, gewone title, of '404' als deel van een getal.
        self.assertEqual(check("soft_404", page("/x/", title="Pagina niet gevonden", main_word_count=400)), [])
        self.assertEqual(check("soft_404", page("/x/", title="Tips voor je tuin", main_word_count=40)), [])
        self.assertEqual(check("soft_404", page("/x/", title="Bel 04040 voor advies", main_word_count=40)), [])
        self.assertEqual(check("soft_404", page("/x/", title="Pagina niet gevonden", main_word_count=40,
                                                 status_code=404)), [])


class ReadabilityTest(unittest.TestCase):
    def read(self, score, **kw):
        facts = {"flesch": score, "sentences": kw.pop("sentences", 20)}
        issues = run_all([page("/a/", facts=facts, **kw)])
        return of_type(issues, "hard_to_read"), of_type(issues, "very_hard_to_read")

    def test_hard(self):
        hard, very = self.read(40.0)
        self.assertEqual((len(hard), len(very)), (1, 0))
        self.assertEqual(hard[0]["details"], {"flesch": 40.0, "sentences": 20})
        self.assertIn("60–70 is gewone schrijftaal", hard[0]["description"])
        self.assertEqual(len(self.read(30)[0]), 1)

    def test_very_hard_only(self):
        hard, very = self.read(22.4)
        self.assertEqual((len(hard), len(very)), (0, 1))
        self.assertEqual(very[0]["severity"], "laag")
        self.assertIn("hoger", very[0]["description"])

    def test_easy_or_not_dutch_or_too_short(self):
        self.assertEqual(self.read(50), ([], []))
        self.assertEqual(self.read(65), ([], []))
        self.assertEqual(self.read(20, lang="en-GB"), ([], []))
        self.assertEqual(self.read(20, sentences=2), ([], []))
        self.assertEqual(len(self.read(40, lang=None)[0]), 1)
        self.assertEqual(len(self.read(40, lang="nl-NL")[0]), 1)




class SupersededTest(unittest.TestCase):
    """Het specifiekere punt wint: geen 'Weinig content' naast 'te weinig woorden in de HTML'."""

    def test_raw_html_few_words_replaces_thin_content(self):
        from app.features.launch_checklist.services.issues import generate_issues, generate_page_issues

        pages = [page("/"), page("/kort/", word_count=40, main_word_count=20), page("/dun/", word_count=900, main_word_count=50)]
        for issues in (generate_issues(pages, None), generate_page_issues(pages)):
            by_url = {(i["issue_type"], i["url"]) for i in issues if i["issue_type"] in ("thin_content", "raw_html_few_words")}
            self.assertIn(("raw_html_few_words", pages[1].url), by_url)
            self.assertNotIn(("thin_content", pages[1].url), by_url)
            self.assertIn(("thin_content", pages[2].url), by_url)

    def test_soft_404_replaces_both(self):
        from app.features.launch_checklist.services.issues import generate_issues

        pages = [page("/"), page("/weg/", title="Pagina niet gevonden", word_count=40, main_word_count=20)]
        found = {i["issue_type"] for i in generate_issues(pages, None) if i.get("url") == pages[1].url}
        self.assertIn("soft_404", found)
        self.assertFalse({"thin_content", "raw_html_few_words"} & found)


# --- ronde 3 ------------------------------------------------------------------

def image_size_page(path, size=None, ms=None, items=()):
    audits = {}
    if size is not None or ms is not None:
        audits["image_size"] = {"id": "image_size", "title": "Properly size images", "display": None,
                                "savings_ms": ms, "savings_bytes": size, "items": list(items)}
    return page(path, cwv={"lab": {}, "audits": audits})


class ImageWrongSizeTest(unittest.TestCase):
    def wrong(self, *pages):
        return list(rules_content.rule_image_wrong_size(list(pages), {}))

    def test_registered(self):
        self.assertEqual(issues_module.ISSUE_TYPES["image_wrong_size"]["category"], "content")
        self.assertEqual(issues_module.ISSUE_TYPE_SINCE["image_wrong_size"], 5)
        self.assertIn(rules_content.rule_image_wrong_size, issues_module.RULES)
        self.assertNotIn(rules_content.rule_image_wrong_size, issues_module.PAGE_RULES)

    def test_per_page(self):
        issues = self.wrong(image_size_page("/a/", size=80 * 1024, items=[f"{SITE}/hero.jpg"]),
                            image_size_page("/b/"), image_size_page("/c/"))
        self.assertEqual([(i["issue_type"], i["url"]) for i in issues], [("image_wrong_size", SITE + "/a/")])
        self.assertEqual((issues[0]["severity"], issues[0]["category"]), ("laag", "content"))
        self.assertEqual(issues[0]["details"]["savings_bytes"], 80 * 1024)
        self.assertEqual(issues[0]["details"]["items"], [f"{SITE}/hero.jpg"])
        self.assertIn("hero.jpg", issues[0]["description"])

    def test_site_wide(self):
        issues = self.wrong(image_size_page("/a/", size=80 * 1024), image_size_page("/b/", size=30 * 1024))
        self.assertEqual(len(issues), 1)
        self.assertIsNone(issues[0]["url"])
        self.assertEqual(issues[0]["details"]["page_count"], 2)

    def test_small_saving_or_no_data(self):
        self.assertEqual(self.wrong(image_size_page("/a/", size=5 * 1024), image_size_page("/b/")), [])
        self.assertEqual(self.wrong(page("/a/"), page("/b/", cwv={"lab": {}})), [])

    def test_in_full_run_next_to_html_check(self):
        p = image_size_page("/a/", size=80 * 1024)
        issues = run_all([p, image_size_page("/b/")])
        self.assertEqual(len(of_type(issues, "image_wrong_size")), 1)


if __name__ == "__main__":
    unittest.main()
