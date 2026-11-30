"""Ophalen voor Zoekwoorden › Themakaart (features/keywords/services/theme_collect.py).

De Ahrefs-client is vervangen; geen netwerk.
"""
import unittest
from unittest.mock import patch

from app.features.keywords.services import theme_collect as collect
from app.features.keywords.services.collect import UnitBudget
from app.services.ahrefs.client import THEME_KEYWORD_FIELDS, AhrefsResult, AhrefsServiceError

ROWS = [
    {"keyword": "Webdesign  Utrecht", "best_position": 3, "best_position_url": "https://klant.nl/webdesign",
     "sum_traffic": 120.4, "is_branded": False},
    {"keyword": "webdesign utrecht", "best_position": 9, "best_position_url": "https://klant.nl/oud",
     "sum_traffic": 300, "is_branded": False},  # zelfde sleutel: beste positie wint, hoogste verkeer blijft
    {"keyword": "klant", "best_position": 1, "best_position_url": "https://klant.nl/", "sum_traffic": 900,
     "is_branded": True},
    {"keyword": "seo advies", "best_position": 24, "best_position_url": None, "sum_traffic": None,
     "is_branded": None},
    {"keyword": "", "best_position": 2, "sum_traffic": 50},
]


class FieldsTest(unittest.TestCase):
    def test_theme_fields(self):
        self.assertEqual(THEME_KEYWORD_FIELDS,
                         ("keyword", "best_position", "best_position_url", "sum_traffic", "is_branded"))

    def test_estimate(self):
        self.assertEqual(collect.domain_estimate(), 150 * 14)


class RowsTest(unittest.TestCase):
    def test_keyword_rows(self):
        rows = collect.keyword_rows(ROWS)
        self.assertEqual([(r.key, r.keyword, r.position, r.url, r.traffic, r.branded) for r in rows], [
            ("webdesign utrecht", "Webdesign Utrecht", 3, "https://klant.nl/webdesign", 300, False),
            ("klant", "klant", 1, "https://klant.nl/", 900, True),
            ("seo advies", "seo advies", 24, None, 0, False),
        ])

    def test_branded_values(self):
        rows = collect.keyword_rows([{"keyword": "a", "is_branded": "true"}, {"keyword": "b", "is_branded": 1},
                                     {"keyword": "c", "is_branded": "false"}, {"keyword": "d"}])
        self.assertEqual([r.branded for r in rows], [True, True, False, False])


class CollectTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(collect.ahrefs, "top10_keywords")
        self.call = patcher.start()
        self.addCleanup(patcher.stop)

    def test_call_and_units(self):
        self.call.return_value = AhrefsResult(rows=ROWS, units=2058)
        budget = UnitBudget(13500)
        rows = collect.collect_domain("klant.nl", country="nl", budget=budget)
        self.call.assert_called_once_with("klant.nl", country="nl", limit=150, max_position=None,
                                          fields=THEME_KEYWORD_FIELDS)
        self.assertEqual((budget.spent, budget.skipped, len(rows)), (2058, [], 3))

    def test_empty_result_is_empty_list(self):
        self.call.return_value = AhrefsResult(rows=[], units=0)
        self.assertEqual(collect.collect_domain("leeg.nl", country="nl", budget=UnitBudget(13500)), [])

    def test_budget_too_small_skips_without_call(self):
        budget = UnitBudget(150 * 14 - 1)
        self.assertIsNone(collect.collect_domain("a.nl", country="nl", budget=budget))
        self.call.assert_not_called()
        self.assertEqual(budget.skipped, ["zoekwoorden van a.nl"])

    def test_error_skips_and_fatal_raises(self):
        self.call.side_effect = AhrefsServiceError("Ahrefs-fout: kapot")
        budget = UnitBudget(13500)
        self.assertIsNone(collect.collect_domain("a.nl", country="nl", budget=budget))
        self.assertEqual((budget.spent, budget.skipped), (0, ["zoekwoorden van a.nl (Ahrefs-fout: kapot)"]))
        self.call.side_effect = AhrefsServiceError("geweigerd", code="forbidden")
        with self.assertRaises(AhrefsServiceError):
            collect.collect_domain("a.nl", country="nl", budget=UnitBudget(13500))


if __name__ == "__main__":
    unittest.main()
