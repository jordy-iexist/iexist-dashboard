"""Monitoring: het voorstel uit het zoekwoordonderzoek, het schoonmaken van de lijst en `is_due`."""
import unittest
from datetime import date
from types import SimpleNamespace

from app.features.competitor_monitor.schemas import MonitorKeyword
from app.features.competitor_monitor.services.schedule import is_due, python_weekday
from app.features.competitor_monitor.services.selection import (
    TooManyKeywordsError,
    clean_keywords,
    research_candidates,
    suggest_from_research,
)


def _research(groups, keywords, edits=None):
    """Nep-rij van `customer_keyword_research` (alleen `data` en `edits` worden gelezen)."""
    return SimpleNamespace(
        data={
            "customer_domain": "klant.nl",
            "groups": [{"id": gid, "name": name, "intent": intent, "relevant": relevant}
                       for gid, name, intent, relevant in groups],
            "keywords": [{"key": kw.casefold(), "keyword": kw, "volume": volume, "group_id": gid,
                          "url": url}
                         for kw, volume, gid, url in keywords],
        },
        edits=edits or {"groups": {}, "moves": {}},
    )


class SuggestFromResearchTests(unittest.TestCase):
    def setUp(self):
        groups = [
            ("hoog", "SEO", "commercieel", True),
            ("middel", "Webdesign", "commercieel", True),
            ("laag", "Blog", "informatief", True),
            ("uit", "Uitgevinkt", "commercieel", True),
            ("merk", "Merk", "merk", True),
        ]
        keywords = [
            ("seo bureau", 500, "hoog", "https://klant.nl/seo/"),
            ("seo uitbesteden", 90, "hoog", None),
            ("webdesign harderwijk", 2000, "middel", None),
            ("wat is seo", 9000, "laag", None),
            ("uitgevinkt zoekwoord", 99999, "uit", None),
            ("klant", 99999, "merk", None),
        ]
        edits = {"groups": {
            "hoog": {"priority": "hoog"}, "middel": {"priority": "middel"}, "laag": {"priority": "laag"},
            "uit": {"included": False, "priority": "hoog"}, "merk": {"included": True, "priority": "hoog"},
        }, "moves": {}}
        self.row = _research(groups, keywords, edits)

    def test_only_included_groups_without_brand_priority_before_volume(self):
        suggestion = suggest_from_research(self.row)
        self.assertEqual([k.keyword for k in suggestion],
                         ["seo bureau", "seo uitbesteden", "webdesign harderwijk", "wat is seo"])
        self.assertTrue(all(k.source == "research" for k in suggestion))

    def test_candidates_carry_group_priority_volume_and_url(self):
        first = research_candidates(self.row)[0]
        self.assertEqual((first.group, first.priority, first.volume, first.url),
                         ("SEO", "hoog", 500, "https://klant.nl/seo/"))

    def test_at_most_20(self):
        keywords = [(f"zoekwoord {i}", 1000 - i, "g", None) for i in range(30)]
        row = _research([("g", "Groep", "commercieel", True)], keywords, {"groups": {"g": {"priority": "hoog"}}})
        suggestion = suggest_from_research(row)
        self.assertEqual(len(suggestion), 20)
        self.assertEqual(suggestion[0].keyword, "zoekwoord 0")

    def test_no_research(self):
        self.assertEqual(suggest_from_research(None), [])
        self.assertEqual(suggest_from_research(SimpleNamespace(data=None, edits=None)), [])


class CleanKeywordsTests(unittest.TestCase):
    def test_whitespace_case_duplicates_and_length(self):
        cleaned = clean_keywords([
            MonitorKeyword(keyword="  SEO   bureau ", source="manual"),
            {"keyword": "seo bureau", "source": "research"},
            {"keyword": "Webdesign", "source": "research"},
            {"keyword": "   ", "source": "manual"},
            {"keyword": "x" * 201, "source": "manual"},
            {"keyword": "y" * 200, "source": "manual"},
        ], maximum=50)
        self.assertEqual([(k.keyword, k.source) for k in cleaned],
                         [("SEO bureau", "manual"), ("Webdesign", "research"), ("y" * 200, "manual")])

    def test_maximum(self):
        clean_keywords([{"keyword": f"zw {i}"} for i in range(50)], maximum=50)
        with self.assertRaises(TooManyKeywordsError) as ctx:
            clean_keywords([{"keyword": f"zw {i}"} for i in range(51)], maximum=50)
        self.assertEqual((ctx.exception.count, ctx.exception.maximum), (51, 50))

    def test_duplicates_do_not_count_towards_maximum(self):
        cleaned = clean_keywords([{"keyword": "Zw"}] * 60 + [{"keyword": "ander"}], maximum=2)
        self.assertEqual(len(cleaned), 2)

    def test_default_maximum_is_50(self):
        with self.assertRaises(TooManyKeywordsError):
            clean_keywords([{"keyword": f"zw {i}"} for i in range(51)])


class IsDueTests(unittest.TestCase):
    def test_weekly_every_monday(self):
        self.assertTrue(is_due("weekly", date(2026, 12, 7)))  # maandag
        self.assertTrue(is_due("weekly", date(2026, 12, 14)))
        self.assertFalse(is_due("weekly", date(2026, 12, 8)))  # dinsdag

    def test_monthly_only_first_monday(self):
        self.assertTrue(is_due("monthly", date(2026, 12, 7)))  # eerste maandag van december
        self.assertFalse(is_due("monthly", date(2026, 12, 14)))
        self.assertTrue(is_due("monthly", date(2027, 2, 1)))
        self.assertFalse(is_due("monthly", date(2027, 2, 8)))
        self.assertFalse(is_due("monthly", date(2026, 12, 1)))  # dinsdag

    def test_off_never(self):
        for day in range(1, 32):
            self.assertFalse(is_due("off", date(2026, 12, day)))
        self.assertFalse(is_due(None, date(2026, 12, 7)))

    def test_cron_weekday(self):
        self.assertEqual(python_weekday(1), 0)  # maandag
        self.assertEqual(python_weekday(0), 6)  # zondag
        self.assertTrue(is_due("weekly", date(2026, 12, 8), weekday=python_weekday(2)))


if __name__ == "__main__":
    unittest.main()
