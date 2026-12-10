"""Ronde 2 van de scan, blok On-page: title, meta description, H1, og:url en X-card."""
import unittest

from app.features.launch_checklist.services import issues as issues_module
from app.features.launch_checklist.services import rules_onpage
from app.features.launch_checklist.services.pixel_width import description_width, title_width
from tests.test_phase1_issues import OG_FULL, SITE, of_type, page, run_all

NEW_TYPES = (
    "title_multiple", "title_px_short", "title_px_long", "title_equals_h1", "title_outside_head",
    "meta_px_short", "meta_multiple", "meta_outside_head", "h1_too_long", "h1_image_only",
    "h1_no_place", "og_url_mismatch", "twitter_card_incomplete",
)
TWITTER_FULL = {"twitter:card": "summary_large_image", "twitter:title": "T", "twitter:image": f"{SITE}/x.jpg"}


def check(issue_type, *pages):
    return of_type(run_all(list(pages)), issue_type)


class RegistrationTest(unittest.TestCase):
    def test_types_are_registered(self):
        for t in NEW_TYPES:
            with self.subTest(t=t):
                self.assertEqual(issues_module.ISSUE_TYPES[t]["category"], "on-page")
                self.assertEqual(issues_module.ISSUE_TYPE_SINCE[t], 4)

    def test_rules_registered_once(self):
        self.assertEqual(issues_module.RULES.count(rules_onpage.rule_title_tags), 1)
        self.assertEqual(issues_module.RULES.count(rules_onpage.rule_h1_not_first), 1)
        page_rules = {r.__name__ for r in issues_module.PAGE_RULES}
        self.assertIn("rule_twitter_card", page_rules)
        self.assertNotIn("rule_h1_no_place", page_rules)


class WithoutFactsTest(unittest.TestCase):
    def test_old_scan_gives_no_fact_based_issues(self):
        for facts in ("absent", None, {}):
            kw = {} if facts == "absent" else {"facts": facts}
            pages = [page("/", **kw), page("/a/", **kw)]
            issues = run_all(pages) + issues_module.generate_page_issues(pages)
            for t in ("title_multiple", "title_outside_head", "meta_multiple", "meta_outside_head",
                      "h1_image_only", "twitter_card_incomplete"):
                self.assertEqual(of_type(issues, t), [], (facts, t))


class TitleTagsTest(unittest.TestCase):
    def test_multiple_titles_is_one_issue(self):
        p = page("/a/", facts={"title_count": 2, "title_in_body": True})
        issues = run_all([p])
        self.assertEqual(len(of_type(issues, "title_multiple")), 1)
        self.assertEqual(of_type(issues, "title_multiple")[0]["details"], {"count": 2, "in_body": True})
        self.assertEqual(of_type(issues, "title_multiple")[0]["severity"], "middel")
        self.assertEqual(of_type(issues, "title_outside_head"), [])

    def test_title_outside_head(self):
        issues = check("title_outside_head", page("/a/", facts={"title_count": 1, "title_in_body": True}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(check("title_outside_head", page("/a/", facts={"title_count": 1, "title_in_body": False})), [])
        self.assertEqual(check("title_multiple", page("/a/", facts={"title_count": 1})), [])

    def test_px_short(self):
        title = "Il fil ijl lijf, lil tilt jil ijf il"
        self.assertGreaterEqual(len(title), 30)
        self.assertLess(title_width(title), 200)
        issues = check("title_px_short", page("/a/", title=title, title_length=len(title)))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"title": title, "length": len(title), "width_px": title_width(title)})
        self.assertEqual(issues[0]["severity"], "laag")
        # Normale title: niets.
        self.assertEqual(check("title_px_short", page("/a/")), [])

    def test_px_short_not_when_too_short(self):
        title = "Il fil ijl"
        issues = run_all([page("/a/", title=title, title_length=len(title))])
        self.assertEqual(len(of_type(issues, "title_too_short")), 1)
        self.assertEqual(of_type(issues, "title_px_short"), [])

    def test_px_long(self):
        title = "MOMENTEEL WERKEN WIJ HARD AAN DE NIEUWE WEBSITE"
        self.assertLessEqual(len(title), 60)
        self.assertGreater(title_width(title), 561)
        issues = check("title_px_long", page("/a/", title=title, title_length=len(title)))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"]["width_px"], title_width(title))

    def test_px_long_not_when_too_long(self):
        title = "W" * 65
        issues = run_all([page("/a/", title=title, title_length=len(title))])
        self.assertEqual(len(of_type(issues, "title_too_long")), 1)
        self.assertEqual(of_type(issues, "title_px_long"), [])

    def test_title_equals_h1(self):
        issues = check("title_equals_h1", page("/a/", title="Dakdekker  in Zwolle", h1=["dakdekker in zwolle "]))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"title": "Dakdekker  in Zwolle", "h1": "dakdekker in zwolle"})
        # Met merknaam erachter is het niet gelijk.
        self.assertEqual(check("title_equals_h1", page("/a/", title="Dakdekker in Zwolle | Merk",
                                                       h1=["Dakdekker in Zwolle"])), [])
        # Zonder H1 is dat h1_missing.
        self.assertEqual(check("title_equals_h1", page("/a/", title="Kop", h1=[], h1_count=0)), [])

    def test_only_indexable(self):
        p = page("/a/", indexable=False, facts={"title_count": 3, "title_in_body": True})
        self.assertEqual(check("title_multiple", p), [])


class MetaTagsTest(unittest.TestCase):
    def test_multiple_and_outside_head(self):
        issues = run_all([page("/a/", facts={"meta_description_count": 2, "meta_description_in_body": True})])
        self.assertEqual(of_type(issues, "meta_multiple")[0]["details"], {"count": 2, "in_body": True})
        self.assertEqual(of_type(issues, "meta_outside_head"), [])
        issues = check("meta_outside_head", page("/a/", facts={"meta_description_count": 1,
                                                               "meta_description_in_body": True}))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["severity"], "middel")
        self.assertEqual(check("meta_multiple", page("/a/", facts={"meta_description_count": 1})), [])
        self.assertEqual(check("meta_outside_head", page("/a/", facts={"meta_description_in_body": False})), [])

    def test_px_short(self):
        meta = "il " * 30
        self.assertGreaterEqual(len(meta), 70)
        self.assertLess(description_width(meta), 400)
        issues = check("meta_px_short", page("/a/", meta_description=meta, meta_description_length=len(meta)))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"]["width_px"], description_width(meta))
        self.assertEqual(check("meta_px_short", page("/a/")), [])

    def test_px_short_not_when_too_short(self):
        meta = "il " * 15
        issues = run_all([page("/a/", meta_description=meta, meta_description_length=len(meta))])
        self.assertEqual(len(of_type(issues, "meta_too_short")), 1)
        self.assertEqual(of_type(issues, "meta_px_short"), [])


class H1TextTest(unittest.TestCase):
    def test_too_long(self):
        h1 = "x" * 71
        issues = check("h1_too_long", page("/a/", h1=[h1]))
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"h1": h1, "length": 71})
        self.assertEqual(check("h1_too_long", page("/a/", h1=["x" * 70])), [])

    def test_image_only(self):
        pages = [page(f"/{n}/", h1=[""], h1_count=1, facts={"h1_alt_only": True, "h1_img_alt": "Logo Bakkerij"})
                 for n in ("a", "b")]
        issues = run_all(pages)
        image_only = of_type(issues, "h1_image_only")
        self.assertEqual(len(image_only), 2)
        self.assertEqual(image_only[0]["details"], {"alt": "Logo Bakkerij"})
        self.assertIn("Logo Bakkerij", image_only[0]["description"])
        # Geen verwarrende punten over een lege of dubbele H1.
        for t in ("h1_missing", "h1_duplicate", "h1_too_long", "title_equals_h1", "h1_no_place"):
            self.assertEqual(of_type(issues, t), [], t)

    def test_text_h1_is_not_image_only(self):
        self.assertEqual(check("h1_image_only", page("/a/", facts={"h1_alt_only": False})), [])


def landing(slug, h1, title=None):
    return page(f"/seo-bureau-{slug}/", h1=[h1], title=title or f"SEO-bureau {slug.title()} | Merk")


class H1NoPlaceTest(unittest.TestCase):
    def test_series_of_four_with_one_missing(self):
        pages = [
            landing("almere", "SEO-bureau in Almere"),
            landing("utrecht", "SEO-bureau Utrecht"),
            landing("zwolle", "Jouw SEO-bureau voor meer klanten"),
            landing("wijk-bij-duurstede", "SEO-bureau Wijk bij Duurstede", "SEO-bureau Wijk bij Duurstede"),
            page("/contact/", h1=["Contact"]),
        ]
        issues = check("h1_no_place", *pages)
        self.assertEqual([i["url"] for i in issues], [f"{SITE}/seo-bureau-zwolle/"])
        self.assertEqual(issues[0]["details"], {"place": "zwolle", "h1": "Jouw SEO-bureau voor meer klanten"})
        self.assertEqual(issues[0]["severity"], "laag")

    def test_case_dashes_and_accents_are_ignored(self):
        pages = [
            landing("almere", "SEO-BUREAU ALMERE"),
            landing("den-haag", "SEO-bureau Den Haag"),
            landing("ede", "SEO-bureau Edé"),
            landing("utrecht", "SEO-bureau Utrecht"),
        ]
        self.assertEqual(check("h1_no_place", *pages), [])

    def test_no_series(self):
        pages = [landing("almere", "SEO-bureau"), landing("utrecht", "SEO-bureau")]
        self.assertEqual(check("h1_no_place", *pages), [])
        self.assertEqual(check("h1_no_place", page("/diensten/seo/", h1=["SEO"])), [])


class OgUrlTest(unittest.TestCase):
    def og(self, og_url, canonical):
        return check("og_url_mismatch", page("/a/", canonical=canonical, open_graph={**OG_FULL, "og:url": og_url}))

    def test_mismatch(self):
        issues = self.og("https://klant.nl/a/", f"{SITE}/a/")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["details"], {"og_url": "https://klant.nl/a/", "canonical": f"{SITE}/a/"})

    def test_same_or_missing(self):
        self.assertEqual(self.og(f"{SITE}/a", f"{SITE}/a/"), [])  # alleen een slash verschil
        self.assertEqual(self.og(f"{SITE}/a/", "/a/"), [])          # relatieve canonical
        self.assertEqual(self.og("", f"{SITE}/a/"), [])
        self.assertEqual(self.og(f"{SITE}/b/", None), [])


class TwitterCardTest(unittest.TestCase):
    def test_complete_site(self):
        pages = [page("/", facts={"twitter": TWITTER_FULL}), page("/a/", facts={"twitter": TWITTER_FULL})]
        self.assertEqual(check("twitter_card_incomplete", *pages), [])

    def test_falls_back_to_open_graph(self):
        pages = [page("/", facts={"twitter": {"twitter:card": "summary"}})]
        self.assertEqual(check("twitter_card_incomplete", *pages), [])

    def test_one_site_wide_issue(self):
        pages = [
            page("/", facts={"twitter": TWITTER_FULL}),
            page("/a/", facts={"twitter": TWITTER_FULL}),
            page("/b/", facts={"twitter": TWITTER_FULL}),
            page("/c/", facts={"twitter": {"twitter:card": "summary"}}, open_graph={"og:title": "T"}),
            page("/oud/"),  # zonder gegevens: niet gecontroleerd
        ]
        issues = check("twitter_card_incomplete", *pages)
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertIsNone(issue["page_id"])
        self.assertEqual(issue["severity"], "laag")
        self.assertEqual(issue["details"], {
            "total": 4, "missing": {"twitter:card": 0, "twitter:title": 0, "twitter:image": 1},
            "urls": [f"{SITE}/c/"],
        })

    def test_homepage_or_half_is_middel(self):
        pages = [page("/", facts={"twitter": {}}), page("/a/", facts={"twitter": TWITTER_FULL}),
                 page("/b/", facts={"twitter": TWITTER_FULL})]
        self.assertEqual(check("twitter_card_incomplete", *pages)[0]["severity"], "middel")
        pages = [page("/a/", facts={"twitter": {}}), page("/b/", facts={"twitter": TWITTER_FULL})]
        self.assertEqual(check("twitter_card_incomplete", *pages)[0]["severity"], "middel")

    def test_monitor_gives_page_issue(self):
        issues = of_type(issues_module.generate_page_issues([page("/a/", facts={"twitter": {}})]),
                         "twitter_card_incomplete")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["url"], f"{SITE}/a/")


# --- ronde 3 ------------------------------------------------------------------

def serp_page(title, shown, **kw):
    serp = {"title": shown, "source": kw.pop("source", "dataforseo"), "keyword": kw.pop("keyword", "dakdekker utrecht")}
    return page("/a/", title=title, title_length=len(title or ""), facts={"serp_title": serp}, **kw)


class SerpTitleTest(unittest.TestCase):
    TITLE = "Dakdekker Utrecht voor al uw dakwerk | Dakbedrijf Jansen"

    def serp(self, title, shown, **kw):
        return list(rules_onpage.rule_serp_title([serp_page(title, shown, **kw)], {}))

    def test_registered(self):
        self.assertEqual(issues_module.ISSUE_TYPES["serp_title_mismatch"]["category"], "on-page")
        self.assertEqual(issues_module.ISSUE_TYPE_SINCE["serp_title_mismatch"], 5)
        self.assertIn(rules_onpage.rule_serp_title, issues_module.RULES)
        self.assertIn(rules_onpage.rule_serp_title, issues_module.PAGE_RULES)

    def test_rewritten_title(self):
        issues = self.serp(self.TITLE, "Daklekkage? Bel Jansen - 24/7 service")
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertEqual((issue["issue_type"], issue["severity"], issue["category"]),
                         ("serp_title_mismatch", "laag", "on-page"))
        self.assertEqual(issue["details"], {"title": self.TITLE, "serp_title": "Daklekkage? Bel Jansen - 24/7 service",
                                            "source": "dataforseo", "keyword": "dakdekker utrecht"})
        self.assertIn("te lang", issue["description"])
        self.assertIn("dakdekker utrecht", issue["description"])

    def test_case_punctuation_and_whitespace(self):
        self.assertEqual(self.serp(self.TITLE, "dakdekker utrecht, voor al uw dakwerk  —  DAKBEDRIJF JANSEN"), [])

    def test_brand_suffix(self):
        # Google haalt de merknaam weg, zet een andere neer of voegt hem toe.
        self.assertEqual(self.serp(self.TITLE, "Dakdekker Utrecht voor al uw dakwerk"), [])
        self.assertEqual(self.serp(self.TITLE, "Dakdekker Utrecht voor al uw dakwerk - Jansen Daken"), [])
        self.assertEqual(self.serp("Dakdekker Utrecht", "Dakdekker Utrecht · Dakbedrijf Jansen"), [])
        self.assertEqual(self.serp(self.TITLE, "Dakdekker Utrecht – Dakbedrijf Jansen"), [])  # deel van de title
        # Hele woorden: "dak" zit niet in "dakkapel".
        self.assertEqual(len(self.serp("Dak | Jansen", "Dakkapel plaatsen | Jansen")), 1)

    def test_truncated(self):
        self.assertEqual(self.serp(self.TITLE, "Dakdekker Utrecht voor al uw dakw..."), [])
        self.assertEqual(self.serp(self.TITLE, "Dakdekker Utrecht voor al…"), [])
        self.assertEqual(len(self.serp(self.TITLE, "Dakdekker Amersfoort en omstreken…")), 1)

    def test_without_data(self):
        for facts in (None, {}, {"serp_title": None}, {"serp_title": {"title": ""}}, {"serp_title": "x"}):
            with self.subTest(facts=facts):
                self.assertEqual(list(rules_onpage.rule_serp_title([page("/a/", facts=facts)], {})), [])
        self.assertEqual(list(rules_onpage.rule_serp_title([page("/a/")], {})), [])  # geen facts-veld
        self.assertEqual(self.serp(None, "Iets heel anders"), [])  # geen title: dat is 'title ontbreekt'
        self.assertEqual(self.serp(self.TITLE, "Iets heel anders", indexable=False), [])

    def test_full_run_and_monitor(self):
        p = serp_page(self.TITLE, "Iets heel anders")
        self.assertEqual(len(of_type(run_all([p]), "serp_title_mismatch")), 1)
        self.assertEqual(len(of_type(issues_module.generate_page_issues([p]), "serp_title_mismatch")), 1)


if __name__ == "__main__":
    unittest.main()
