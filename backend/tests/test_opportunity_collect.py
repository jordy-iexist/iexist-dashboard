"""Ophalen voor Zoekwoorden › Zoekwoordkansen (features/keywords/services/opportunity_collect.py),
plus de nieuwe parameter `fields` van `keywords_overview` in de Ahrefs-client.

De Ahrefs-client en ProRankTracker zijn vervangen; geen netwerk.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.features.keywords.opportunity_schemas import UNITS_PER_OPPORTUNITY_KEYWORD
from app.features.keywords.services import opportunity_collect as collect
from app.features.keywords.services.collect import CHECK_CHUNK, UnitBudget
from app.services.ahrefs import client as ahrefs_client
from app.services.ahrefs.client import (
    KEYWORDS_OVERVIEW_FIELDS,
    OPPORTUNITY_OVERVIEW_FIELDS,
    AhrefsResult,
    AhrefsServiceError,
)

RANKED = [
    {"keyword": "Dak lekt", "best_position": 14, "best_position_diff": 1, "best_position_url": "https://klant.nl/a",
     "volume": 500, "keyword_difficulty": 20},
    {"keyword": "dak lekt", "best_position": 30, "best_position_diff": None, "best_position_url": "https://klant.nl/b",
     "volume": 500, "keyword_difficulty": 20},
    {"keyword": "dakkapel", "best_position": 22, "best_position_diff": None, "best_position_url": None,
     "volume": None, "keyword_difficulty": None},
    {"keyword": "", "best_position": 9},
]


class _Base(unittest.TestCase):
    def setUp(self):
        self.mocks = {}
        for name in ("organic_keywords", "keywords_overview", "domain_overview"):
            patcher = patch.object(collect.ahrefs, name)
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(collect, "settings", SimpleNamespace(ahrefs_usd_eur_rate=0.92))
        patcher.start()
        self.addCleanup(patcher.stop)


class RankedTest(_Base):
    def test_ranked_rows_and_call(self):
        self.mocks["organic_keywords"].return_value = AhrefsResult(rows=RANKED, units=2400)
        budget = UnitBudget(5000)

        rows = collect.collect_ranked("klant.nl", country="nl", limit=100, budget=budget)

        self.mocks["organic_keywords"].assert_called_once_with(
            "klant.nl", country="nl", position_min=6, position_max=50, limit=100, compare_days=30)
        self.assertEqual((budget.spent, budget.skipped), (2400, []))
        self.assertEqual([(r.key, r.position, r.previous_position, r.url) for r in rows], [
            ("dak lekt", 14, 13, "https://klant.nl/a"),  # beste positie wint; vorige = 14 − 1
            ("dakkapel", 22, None, None),
        ])

    def test_budget_too_small_skips_without_call(self):
        budget = UnitBudget(100 * 24 - 1)
        self.assertEqual(collect.collect_ranked("klant.nl", country="nl", limit=100, budget=budget), [])
        self.mocks["organic_keywords"].assert_not_called()
        self.assertEqual(budget.skipped, ["posities van de klant uit Ahrefs"])

    def test_error_skips_and_fatal_raises(self):
        self.mocks["organic_keywords"].side_effect = AhrefsServiceError("Ahrefs-fout: kapot")
        budget = UnitBudget(5000)
        self.assertEqual(collect.collect_ranked("klant.nl", country="nl", limit=10, budget=budget), [])
        self.assertEqual(budget.skipped, ["posities van de klant uit Ahrefs (Ahrefs-fout: kapot)"])
        self.mocks["organic_keywords"].side_effect = AhrefsServiceError("geweigerd", code="unauthorized")
        with self.assertRaises(AhrefsServiceError):
            collect.collect_ranked("klant.nl", country="nl", limit=10, budget=UnitBudget(5000))


class PrtTest(_Base):
    def test_prt_rows_with_month_ago(self):
        raw = [
            {"name": "Dak lekt", "rank": "18", "monthagorank": "11", "matchedurl": "https://klant.nl/a",
             "localmonthlysearches": "480"},
            {"name": "dak lekt", "rank": "25", "monthagorank": "9"},  # slechtere positie: valt af
            {"name": "dakkapel", "rank": "NTH", "monthagorank": "12", "matchedurl": "None"},
        ]
        with patch.object(collect.rankings, "organic_rows", Mock(return_value=("ok", raw, None))):
            state, rows, message = collect.collect_prt("https://klant.nl")
        self.assertEqual((state, message), ("ok", None))
        self.assertEqual([(r.key, r.position, r.previous_position, r.url, r.volume) for r in rows], [
            ("dak lekt", 18, 11, "https://klant.nl/a", 480),
            ("dakkapel", None, 12, None, None),
        ])

    def test_prt_not_tracked_passes_state(self):
        with patch.object(collect.rankings, "organic_rows", Mock(return_value=("not_tracked", [], "x"))):
            self.assertEqual(collect.collect_prt("https://klant.nl"), ("not_tracked", [], "x"))


class DomainRatingTest(_Base):
    def test_domain_rating(self):
        self.mocks["domain_overview"].return_value = AhrefsResult(data={"domain_rating": 34.6}, units=50)
        budget = UnitBudget(5000)
        self.assertEqual(collect.collect_domain_rating("klant.nl", country="nl", budget=budget), 35)
        self.assertEqual(budget.spent, 50)

    def test_domain_rating_skipped(self):
        budget = UnitBudget(40)
        self.assertIsNone(collect.collect_domain_rating("klant.nl", country="nl", budget=budget))
        self.assertEqual(budget.skipped, ["Domain Rating van de klant"])
        self.mocks["domain_overview"].side_effect = AhrefsServiceError("kapot")
        budget = UnitBudget(5000)
        self.assertIsNone(collect.collect_domain_rating("klant.nl", country="nl", budget=budget))
        self.assertEqual(budget.skipped, ["Domain Rating van de klant (kapot)"])


class FactsTest(_Base):
    def test_facts_with_extra_fields_in_chunks(self):
        keywords = [f"zoekwoord {i}" for i in range(CHECK_CHUNK + 5)]

        def fake(chunk, *, country, fields):
            rows = [{"keyword": k, "volume": 10, "difficulty": 5, "cpc": 100, "traffic_potential": 40,
                     "parent_topic": "onderwerp"} for k in chunk]
            return AhrefsResult(rows=rows, units=len(chunk) * UNITS_PER_OPPORTUNITY_KEYWORD)

        self.mocks["keywords_overview"].side_effect = fake
        budget = UnitBudget(100_000)
        facts = collect.collect_facts(keywords + ["Zoekwoord 0"], country="nl", budget=budget)

        self.assertEqual(len(facts), len(keywords))
        self.assertEqual(self.mocks["keywords_overview"].call_count, 2)
        for call in self.mocks["keywords_overview"].call_args_list:
            self.assertEqual(call.kwargs["fields"], OPPORTUNITY_OVERVIEW_FIELDS)
        self.assertEqual(facts["zoekwoord 3"].cpc_eur, 0.92)
        self.assertEqual(budget.spent, len(keywords) * UNITS_PER_OPPORTUNITY_KEYWORD)

    def test_chunk_that_does_not_fit_is_skipped(self):
        budget = UnitBudget(40)
        self.assertEqual(collect.collect_facts(["a", "b"], country="nl", budget=budget), {})
        self.mocks["keywords_overview"].assert_not_called()
        self.assertEqual(budget.skipped, ["cijfers (CPC, traffic potential) van 2 zoekwoorden"])

    def test_error_skips_chunk(self):
        self.mocks["keywords_overview"].side_effect = AhrefsServiceError("kapot")
        budget = UnitBudget(5000)
        self.assertEqual(collect.collect_facts(["a"], country="nl", budget=budget), {})
        self.assertEqual(budget.skipped, ["cijfers (CPC, traffic potential) van 1 zoekwoorden (kapot)"])


class KeywordsOverviewFieldsTest(unittest.TestCase):
    """`keywords_overview` zonder `fields` vraagt nog precies dezelfde velden op."""

    def _params(self, **kwargs):
        response = SimpleNamespace(headers={})
        with patch.object(ahrefs_client, "_request", Mock(return_value=({"keywords": []}, response))) as request:
            ahrefs_client.keywords_overview(["dak lekt", "dakgoot"], country="nl", **kwargs)
        return request.call_args.kwargs["params"]

    def test_default_fields_unchanged(self):
        params = self._params()
        self.assertEqual(params["select"], "keyword,volume,difficulty,intents")
        self.assertEqual(params["select"], ",".join(KEYWORDS_OVERVIEW_FIELDS))
        self.assertEqual((params["country"], params["keywords"]), ("nl", "dak lekt,dakgoot"))

    def test_custom_fields(self):
        params = self._params(fields=OPPORTUNITY_OVERVIEW_FIELDS)
        self.assertEqual(params["select"], "keyword,volume,difficulty,cpc,traffic_potential,parent_topic")


if __name__ == "__main__":
    unittest.main()
