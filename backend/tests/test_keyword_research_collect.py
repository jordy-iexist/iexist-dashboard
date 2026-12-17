"""Ophalen en samenvoegen voor Zoekwoorden › Zoekwoordonderzoek
(features/keywords/services/research_collect.py).

Ahrefs en Search Console zijn nep (`patch.object` op de clientmodules); geen netwerk.
"""
import unittest
from datetime import date
from unittest.mock import Mock, patch

from app.features.keywords.gap_schemas import GapKeyword, GapSnapshot, PositionCheck
from app.features.keywords.opportunity_schemas import OpportunityItem, OpportunitySnapshot, Variant
from app.features.keywords.research_schemas import CollectedKeyword
from app.features.keywords.services import research_collect as rc
from app.features.keywords.services.collect import UnitBudget
from app.services.ahrefs.client import TOP10_KEYWORD_URL_FIELDS, AhrefsResult, AhrefsServiceError
from app.services.search_console.client import SearchConsoleServiceError


def row(query, page, impressions, position):
    return {"keys": [query, page], "clicks": 0.0, "impressions": float(impressions), "ctr": 0.0,
            "position": float(position)}


class _Patched(unittest.TestCase):
    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value


class GscQueriesTest(unittest.TestCase):
    def test_aggregates_pages_filters_and_splits_brand(self):
        rows = [
            row("dakdekker utrecht", "https://klant.nl/a", 300, 8),
            row("Dakdekker  Utrecht", "https://klant.nl/b", 100, 16),  # zelfde sleutel, andere pagina
            row("dakgoot", "https://klant.nl/g", 50, 35),  # positie > 30 valt af
            row("klant bv", "https://klant.nl/", 200, 1),  # merk
            row("dak lekt", "https://klant.nl/l", 80, 12),
        ]
        queries = rc.gsc_queries(rows, name="Klant BV", domain="klant.nl")
        by_key = {q.key: q for q in queries}
        self.assertEqual(set(by_key), {"dakdekker utrecht", "klant bv", "dak lekt"})
        first = by_key["dakdekker utrecht"]
        self.assertEqual((first.impressions, first.position, first.url, first.brand),
                         (400, 10.0, "https://klant.nl/a", False))  # (300*8 + 100*16) / 400
        self.assertTrue(by_key["klant bv"].brand)
        # Gewone zoektermen eerst (vertoningen aflopend), dan de merkzoektermen.
        self.assertEqual([q.key for q in queries], ["dakdekker utrecht", "dak lekt", "klant bv"])

    def test_limits_plain_and_brand(self):
        rows = [row(f"zoekterm {i}", None, 1000 - i, 5) for i in range(130)]
        rows += [row(f"klant bv {i}", None, 500 - i, 2) for i in range(30)]
        queries = rc.gsc_queries(rows, name="Klant BV", domain="klant.nl")
        self.assertEqual(sum(1 for q in queries if not q.brand), rc.GSC_LIMIT)
        self.assertEqual(sum(1 for q in queries if q.brand), rc.GSC_BRAND_LIMIT)
        self.assertEqual(queries[0].key, "zoekterm 0")


class CollectGscTest(_Patched):
    def setUp(self):
        self.configured = self._patch(rc.gsc, "is_configured", Mock(return_value=True))
        self.sites = self._patch(rc.gsc_sites, "cached_sites",
                                 Mock(return_value=[{"site_url": "sc-domain:klant.nl", "permission": "siteOwner"}]))
        self.fetch = self._patch(rc.gsc, "search_analytics_all",
                                 Mock(return_value=([row("dak lekt", "https://klant.nl/l", 80, 12)], False)))

    def collect(self, gsc_property=None):
        return rc.collect_gsc(name="Klant", domain="klant.nl", base_url="https://www.klant.nl/",
                              gsc_property=gsc_property, today=date(2026, 11, 30))

    def test_ok_with_auto_property_last_28_days(self):
        result = self.collect()
        self.assertEqual((result.state, result.available, result.site_url), ("ok", True, "sc-domain:klant.nl"))
        self.assertEqual([q.key for q in result.queries], ["dak lekt"])
        args, kwargs = self.fetch.call_args
        self.assertEqual(args[0], "sc-domain:klant.nl")
        self.assertEqual((args[2] - args[1]).days + 1, 28)
        self.assertEqual(kwargs["dimensions"], ("query", "page"))

    def test_manual_property_skips_site_list(self):
        result = self.collect("https://www.klant.nl/")
        self.assertEqual(result.site_url, "https://www.klant.nl/")
        self.sites.assert_not_called()

    def test_not_configured(self):
        self.configured.return_value = False
        result = self.collect()
        self.assertEqual((result.state, result.available), ("not_configured", False))
        self.assertTrue(result.message)
        self.fetch.assert_not_called()

    def test_not_in_search_console_is_a_notice(self):
        self.sites.return_value = [{"site_url": "sc-domain:ander.nl", "permission": "siteOwner"}]
        result = self.collect()
        self.assertEqual((result.state, result.available, result.queries), ("no_property", False, []))
        self.assertIn("niet in Search Console", result.message)

    def test_forbidden_counts_as_no_property_other_error_as_error(self):
        self.fetch.side_effect = SearchConsoleServiceError("nee", code="forbidden")
        self.assertEqual(self.collect().state, "no_property")
        self.fetch.side_effect = SearchConsoleServiceError("kapot", code="gsc_error")
        result = self.collect()
        self.assertEqual((result.state, result.available), ("error", True))
        self.assertIn("kapot", result.message)

    def test_site_list_error(self):
        self.sites.side_effect = SearchConsoleServiceError("token", code="token_expired")
        self.assertEqual(self.collect().state, "error")


class SeedsTest(_Patched):
    def setUp(self):
        self.calls = []

        def fake(keywords, *, country, limit):
            self.calls.append((keywords[0], limit))
            rows = [{"keyword": f"{keywords[0]} {i}", "volume": 100 - i, "difficulty": 10,
                     "intents": {"commercial": True, "local": False}, "parent_topic": keywords[0]}
                    for i in range(limit + 3)]
            return AhrefsResult(rows=rows, units=32 * limit)

        self.matching = self._patch(rc.ahrefs, "matching_terms", Mock(side_effect=fake))

    def test_local_place_and_terms(self):
        self.assertEqual(rc.local_place("Utrecht en omgeving"), "Utrecht")
        self.assertEqual(rc.local_place("Regio Amersfoort"), "Amersfoort")
        self.assertEqual(rc.local_place("30 km rond Zeist"), "Zeist")
        self.assertIsNone(rc.local_place("Heel Nederland"))
        self.assertIsNone(rc.local_place(""))
        self.assertEqual(rc.seed_terms(["Dakdekker", "Dakdekker Utrecht", "dakdekker"], "Utrecht"), [
            ("Dakdekker", "Dakdekker", 15), ("Dakdekker", "Dakdekker Utrecht", 5),
            ("Dakdekker Utrecht", "Dakdekker Utrecht", 15), ("dakdekker", "dakdekker", 15),
            ("dakdekker", "dakdekker Utrecht", 5),
        ])

    def test_per_service_limits_and_parsing(self):
        budget = UnitBudget(6000)
        seeds = rc.collect_seeds(["Dakgoten"], service_area="Utrecht", country="nl", budget=budget, cap=3000)
        self.assertEqual(self.calls, [("Dakgoten", 15), ("Dakgoten Utrecht", 5)])
        self.assertEqual(len(seeds), 20)
        self.assertEqual((seeds[0].keyword, seeds[0].volume, seeds[0].kd, seeds[0].intents, seeds[0].parent_topic),
                         ("Dakgoten 0", 100, 10, ["commercial"], "Dakgoten"))
        self.assertEqual(budget.spent, 32 * 20)

    def test_stops_at_cap_with_warning(self):
        budget = UnitBudget(6000)
        rc.collect_seeds(["A", "B", "C"], service_area="Heel Nederland", country="nl", budget=budget, cap=1000)
        self.assertEqual(self.calls, [("A", 15), ("B", 15)])  # 480 + 480; C past niet meer onder 1000
        self.assertEqual(budget.skipped, ["zoekwoordideeën voor 1 van 3 diensten"])

    def test_error_skips_service_fatal_raises(self):
        self.matching.side_effect = AhrefsServiceError("stuk", code="ahrefs_error")
        budget = UnitBudget(6000)
        self.assertEqual(rc.collect_seeds(["A"], service_area="", country="nl", budget=budget, cap=3000), [])
        self.assertEqual(budget.skipped, ["zoekwoordideeën voor de dienst A (stuk)"])
        self.matching.side_effect = AhrefsServiceError("geen sleutel", code="unauthorized")
        with self.assertRaises(AhrefsServiceError):
            rc.collect_seeds(["A"], service_area="", country="nl", budget=UnitBudget(6000), cap=3000)


GAP = GapSnapshot(customer_domain="klant.nl", competitors=["a.nl", "b.nl"], keywords=[
    GapKeyword(keyword="Dakkapel plaatsen", volume=900, kd=30, intents=["commercial"],
               positions={"a.nl": 3, "b.nl": None}, own_position=33),
])
OPPORTUNITIES = OpportunitySnapshot(customer_domain="klant.nl", opportunities=[
    OpportunityItem(key="dak lekt", keyword="dak lekt", type="quick_win", position=14, url="https://klant.nl/l",
                    volume=500, kd=12, parent_topic="daklekkage", variants=[Variant(keyword="lekkend dak", volume=90)]),
    OpportunityItem(key="dakkapel plaatsen", keyword="dakkapel plaatsen", type="new_page", volume=1000, kd=40,
                    parent_topic="dakkapel"),
])


class MergeTest(unittest.TestCase):
    def merged(self, **kwargs):
        args = dict(gap=GAP, opportunities=OPPORTUNITIES, gsc=[
            rc.GscQuery(keyword="dak lekt", key="dak lekt", impressions=300, position=11.4, url="https://klant.nl/g"),
            rc.GscQuery(keyword="Klant BV", key="klant bv", impressions=900, position=1.0, url=None, brand=True),
        ], seeds=[rc.SeedTerm(keyword="dakkapel plaatsen", key="dakkapel plaatsen", volume=5, intents=["local"],
                              parent_topic="dakkapel"),
                  rc.SeedTerm(keyword="dakgoot", key="dakgoot", volume=700, kd=8, intents=["commercial"])])
        args.update(kwargs)
        return rc.merge(**args)

    def test_merges_sources_first_values_win(self):
        items = self.merged()
        self.assertEqual(list(items), ["dakkapel plaatsen", "dak lekt", "lekkend dak", "klant bv", "dakgoot"])
        dakkapel = items["dakkapel plaatsen"]
        self.assertEqual((dakkapel.keyword, dakkapel.volume, dakkapel.kd, dakkapel.intents, dakkapel.parent_topic),
                         ("Dakkapel plaatsen", 900, 30, ["commercial"], "dakkapel"))
        self.assertEqual(dakkapel.sources, ["gap", "opportunity", "seed"])
        self.assertEqual((dakkapel.ahrefs_position, dakkapel.customer_checked), (33, True))
        self.assertEqual((dakkapel.competitor_positions, dakkapel.competitors_checked), ({"a.nl": 3}, ["a.nl", "b.nl"]))

        lekt = items["dak lekt"]
        self.assertEqual((lekt.tracked_position, lekt.tracked_url, lekt.gsc_position, lekt.impressions),
                         (14, "https://klant.nl/l", 11.4, 300))
        self.assertEqual(lekt.sources, ["opportunity", "gsc"])
        self.assertEqual((items["lekkend dak"].volume, items["lekkend dak"].parent_topic), (90, "daklekkage"))
        self.assertTrue(items["klant bv"].brand)
        self.assertEqual(items["dakgoot"].sources, ["seed"])

    def test_without_sources(self):
        self.assertEqual(rc.merge(gap=None, opportunities=None, gsc=[], seeds=[]), {})


class TodoTest(unittest.TestCase):
    def test_customer_competitor_and_facts_todo(self):
        items = MergeTest().merged()
        # Klant: niet de gap (al nagevraagd), niet met kansenpositie, geen merk.
        self.assertEqual(rc.customer_todo(items), ["dakgoot", "lekkend dak"])
        # Concurrent a.nl: alles behalve wat de gap al navroeg; hoogste volume eerst.
        self.assertEqual(rc.competitor_todo(items, "a.nl"), ["dakgoot", "dak lekt", "lekkend dak"])
        self.assertEqual(rc.competitor_todo(items, "c.nl")[0], "Dakkapel plaatsen")
        # Cijfers: alleen zonder volume; vertoningen eerst.
        items["dak lekt"].volume = None
        items["lekkend dak"].volume = None
        self.assertEqual(rc.facts_todo(items), ["dak lekt", "lekkend dak"])

    def test_apply_checks_and_facts(self):
        items = MergeTest().merged()
        check = PositionCheck(checked={"dakgoot", "dak lekt"}, positions={"dakgoot": 4, "dak lekt": 15})
        rc.apply_competitor_check(items, "c.nl", check)
        self.assertEqual(items["dakgoot"].competitor_positions, {"c.nl": 4})
        self.assertEqual(items["dak lekt"].competitor_positions, {})  # 15 > 10
        self.assertIn("c.nl", items["dak lekt"].competitors_checked)

        rc.apply_customer_check(items, rc.CustomerCheck(checked={"dakgoot"}, positions={"dakgoot": (7, "https://k/g")}))
        self.assertEqual((items["dakgoot"].ahrefs_position, items["dakgoot"].ahrefs_url,
                          items["dakgoot"].customer_checked), (7, "https://k/g", True))

        fact = type("F", (), {"volume": 40, "kd": 3, "intents": ["informational"]})()
        rc.apply_facts(items, {"lekkend dak": fact})
        self.assertEqual((items["lekkend dak"].volume, items["lekkend dak"].kd, items["lekkend dak"].intents),
                         (90, 3, ["informational"]))  # volume stond er al


class CustomerPositionsTest(_Patched):
    def test_asks_with_url_and_limit_50(self):
        top10 = self._patch(rc.ahrefs, "top10_keywords", Mock(return_value=AhrefsResult(rows=[
            {"keyword": "Dak Lekt", "best_position": 18, "best_position_url": "https://klant.nl/l"},
            {"keyword": "dak lekt", "best_position": 12, "best_position_url": "https://klant.nl/l2"},
        ], units=60)))
        budget = UnitBudget(1000)
        check = rc.collect_customer_positions("klant.nl", ["dak lekt", "dakgoot"], country="nl", budget=budget)
        kwargs = top10.call_args.kwargs
        self.assertEqual((kwargs["max_position"], kwargs["fields"], kwargs["keywords"]),
                         (50, TOP10_KEYWORD_URL_FIELDS, ["dak lekt", "dakgoot"]))
        self.assertEqual(check.checked, {"dak lekt", "dakgoot"})
        self.assertEqual(check.positions, {"dak lekt": (12, "https://klant.nl/l2")})
        self.assertEqual(budget.spent, 60)

    def test_budget_skips(self):
        top10 = self._patch(rc.ahrefs, "top10_keywords", Mock())
        budget = UnitBudget(10)
        check = rc.collect_customer_positions("klant.nl", ["dak lekt"], country="nl", budget=budget)
        top10.assert_not_called()
        self.assertEqual((check.checked, budget.skipped), (set(), ["posities van 1 van 1 zoekwoorden bij klant.nl"]))


class FinalizeTest(unittest.TestCase):
    def test_position_order_ahrefs_then_tracked_then_gsc(self):
        item = CollectedKeyword(keyword="x", key="x", ahrefs_position=9, tracked_position=14, tracked_url="https://k/t",
                                gsc_position=3.6, gsc_url="https://k/g")
        self.assertEqual(rc.choose_position(item), (9, "https://k/t"))  # pagina van de volgende bron
        item.ahrefs_position = 60  # boven de 50 telt niet
        self.assertEqual(rc.choose_position(item), (14, "https://k/t"))
        item.tracked_position = None
        self.assertEqual(rc.choose_position(item), (4, "https://k/g"))  # afgerond, eigen pagina
        self.assertEqual(rc.choose_position(CollectedKeyword(keyword="y", key="y")), (None, None))

    def test_gsc_position_needs_enough_impressions(self):
        # 11.000 zoekopdrachten per maand, 5 vertoningen in 28 dagen: lokaal gemiddelde, geen positie.
        item = CollectedKeyword(keyword="seo", key="seo", volume=11000, impressions=5, gsc_position=3.0,
                                gsc_url="https://k/")
        self.assertEqual(rc.choose_position(item), (None, None))
        item.impressions = 2000
        self.assertEqual(rc.choose_position(item), (3, "https://k/"))
        self.assertEqual(rc.choose_position(CollectedKeyword(keyword="z", key="z", impressions=5, gsc_position=3.0,
                                                             gsc_url="https://k/")), (3, "https://k/"))  # geen volume

    def test_best_competitor_and_order(self):
        items = {
            "a": CollectedKeyword(keyword="A", key="a", volume=10, competitor_positions={"b.nl": 2, "a.nl": 2, "c.nl": 1},
                                  sources=["seed", "gap"]),
            "b": CollectedKeyword(keyword="B", key="b", volume=None, competitor_positions={"x.nl": 1}),
            "c": CollectedKeyword(keyword="C", key="c", volume=500),
            "d": CollectedKeyword(keyword="D", key="d", volume=900),
        }
        out = rc.finalize(items, competitors=["a.nl", "b.nl"], assignment={"a": "g1", "b": "g1", "c": "g2"})
        self.assertEqual([k.key for k in out], ["c", "a", "b"])  # d zonder groep valt af
        a = out[1]
        self.assertEqual((a.best_competitor.domain, a.best_competitor.position), ("a.nl", 2))  # c.nl niet in top 5
        self.assertEqual((a.sources, a.group_id), (["gap", "seed"], "g1"))
        self.assertIsNone(out[2].best_competitor)


if __name__ == "__main__":
    unittest.main()
