"""Rekenregels van Zoekwoorden › Zoekwoordkansen (features/keywords/services/opportunity_compute.py).

Puur: geen database, geen netwerk.
"""
import unittest

from app.features.keywords.gap_schemas import GapKeyword
from app.features.keywords.opportunity_schemas import (
    UNITS_PER_OPPORTUNITY_KEYWORD,
    Candidate,
    OpportunityFacts,
    OpportunityItem,
    RankedKeyword,
    Variant,
)
from app.features.keywords.schemas import TopicAssignment
from app.features.keywords.services import opportunity_compute as compute


def ranked(keyword, position=None, previous=None, url=None, volume=None, kd=None):
    return RankedKeyword(keyword=keyword, key=" ".join(keyword.split()).casefold(), position=position,
                         previous_position=previous, url=url, volume=volume, kd=kd)


def item(keyword, *, type="quick_win", url=None, tp=None, volume=None, parent=None, **extra):
    return OpportunityItem(key=keyword.casefold(), keyword=keyword, type=type, url=url, traffic_potential=tp,
                           volume=volume, parent_topic=parent, **extra)


class ClassifyTest(unittest.TestCase):
    def test_type_rules_in_order(self):
        cases = [
            # (positie, vorige, url, in_gap) → type
            ((15, 14, "u", False), "quick_win"),
            ((15, 9, "u", False), "lost"),  # 6 gedaald vanaf ≤ 20: verloren wint van snelle winst
            ((8, 3, "u", False), "lost"),  # ook binnen de top 10
            ((None, 12, None, False), "lost"),  # uit de top 100 gevallen
            ((30, 22, "u", False), "improve"),  # vorige > 20: geen verloren
            ((30, None, "u", False), "improve"),
            ((30, None, None, False), None),  # 21–50 zonder pagina
            ((30, None, None, True), "improve"),  # gap-zoekwoord waarop de klant binnen 50 rankt
            ((None, None, None, True), "new_page"),
            ((60, None, None, True), "new_page"),
            ((7, 5, "u", False), None),  # positie 1–10 zonder verlies (2 gedaald) valt af
            ((60, None, "u", False), None),
            ((9, 5, None, True), None),
        ]
        for (position, previous, url, in_gap), expected in cases:
            with self.subTest(position=position, previous=previous, in_gap=in_gap):
                self.assertEqual(compute.classify(position, previous, url, in_gap=in_gap), expected)

    def test_drop_of_exactly_five_counts(self):
        self.assertEqual(compute.classify(25, 20, None, in_gap=False), "lost")
        self.assertEqual(compute.classify(24, 20, "u", in_gap=False), "improve")  # 4 gedaald


class CandidatesTest(unittest.TestCase):
    def test_merge_sources_prt_leads_position(self):
        ahrefs = [ranked("Dak lekt", 14, 13, "https://klant.nl/a", 500, 20), ranked("dakgoot", 35, None, "https://klant.nl/g", 300, 40)]
        prt = [ranked("dak lekt", 18, 17, "https://klant.nl/prt", None), ranked("dakkapel", 25, 12, None, 900)]
        gap = [GapKeyword(keyword="dakgoot", volume=320, kd=41), GapKeyword(keyword="zinkwerk", volume=200, kd=15),
               GapKeyword(keyword="dak lekt", volume=999)]

        out = {c.key: c for c in compute.candidates(gap, ahrefs, prt)}

        self.assertEqual(set(out), {"dak lekt", "dakgoot", "dakkapel", "zinkwerk"})
        lekt = out["dak lekt"]
        self.assertEqual((lekt.keyword, lekt.position, lekt.previous_position, lekt.url),
                         ("Dak lekt", 18, 17, "https://klant.nl/prt"))
        self.assertEqual((lekt.volume, lekt.kd, lekt.type), (500, 20, "quick_win"))  # PRT zonder volume
        self.assertEqual(lekt.sources, ["gap", "ahrefs", "prt"])
        self.assertEqual((out["dakgoot"].type, out["dakgoot"].sources), ("improve", ["gap", "ahrefs"]))
        self.assertEqual((out["dakkapel"].type, out["dakkapel"].sources), ("lost", ["prt"]))
        zink = out["zinkwerk"]
        self.assertEqual((zink.type, zink.position, zink.volume, zink.kd, zink.sources),
                         ("new_page", None, 200, 15, ["gap"]))

    def test_prt_outside_top100_overrules_ahrefs(self):
        out = compute.candidates([], [ranked("x", 15, 14, "u", 100)], [ranked("x", None, None, None, 80)])
        self.assertEqual(out, [])  # PRT meet buiten de top 100 en geen vorige positie: geen kans

    def test_gap_own_position_makes_improve(self):
        out = compute.candidates([GapKeyword(keyword="dakgoot", own_position=27)], [], [])
        self.assertEqual((out[0].type, out[0].position), ("improve", 27))


class OrderAndCutTest(unittest.TestCase):
    def test_preliminary_order_volume_times_type_weight(self):
        items = [
            Candidate(keyword="a", key="a", type="improve", volume=1000),  # 600
            Candidate(keyword="b", key="b", type="quick_win", volume=700),  # 700
            Candidate(keyword="c", key="c", type="lost", volume=500),  # 600 → verloren eerst bij gelijkspel
            Candidate(keyword="d", key="d", type="new_page", volume=None),
        ]
        self.assertEqual([c.key for c in compute.preliminary_order(items)], ["b", "c", "a", "d"])

    def test_max_keywords(self):
        self.assertEqual(compute.max_keywords(0), 0)
        self.assertEqual(compute.max_keywords(49), 0)  # minimaal 50 per aanvraag
        self.assertEqual(compute.max_keywords(50), 1)
        self.assertEqual(compute.max_keywords(UNITS_PER_OPPORTUNITY_KEYWORD * 10), 10)
        self.assertEqual(compute.max_keywords(5000), 5000 // UNITS_PER_OPPORTUNITY_KEYWORD)


class EnrichTest(unittest.TestCase):
    def test_facts_win_for_volume_and_kd(self):
        candidate = Candidate(keyword="dak lekt", key="dak lekt", type="quick_win", position=14, volume=480, kd=22,
                              sources=["ahrefs"])
        facts = {"dak lekt": OpportunityFacts(volume=500, kd=None, cpc_eur=1.84, traffic_potential=1200,
                                              parent_topic="  daklekkage ")}
        [out] = compute.enrich([candidate], facts)
        self.assertEqual((out.volume, out.kd, out.cpc_eur, out.traffic_potential, out.parent_topic),
                         (500, 22, 1.84, 1200, "daklekkage"))
        [bare] = compute.enrich([candidate], {})
        self.assertEqual((bare.volume, bare.cpc_eur, bare.parent_topic), (480, None, None))


class MergeTest(unittest.TestCase):
    def test_parent_topic_existing_page_is_main(self):
        items = [
            item("daklekkage", type="new_page", tp=5000, volume=900, parent="Daklekkage", sources=["gap"]),
            item("dak lekt", type="quick_win", url="https://klant.nl/a", tp=1200, volume=500, parent="daklekkage",
                 sources=["ahrefs"]),
            item("lekkend dak", type="new_page", tp=800, volume=200, parent="daklekkage", sources=["gap"]),
            item("dakgoot", type="improve", url="u", tp=300, parent="dakgoot"),
            item("zinkwerk", type="new_page", tp=100),
        ]
        out = compute.merge_parent_topics(items)
        self.assertEqual([o.key for o in out], ["dak lekt", "dakgoot", "zinkwerk"])
        main = out[0]
        self.assertEqual(main.merged_by, "parent_topic")
        self.assertEqual(main.type, "quick_win")
        self.assertEqual([v.keyword for v in main.variants], ["daklekkage", "lekkend dak"])
        self.assertEqual(main.variants[0], Variant(keyword="daklekkage", volume=900))
        self.assertEqual(main.sources, ["gap", "ahrefs"])
        self.assertIsNone(out[1].merged_by)  # alleen in zijn groep
        self.assertEqual([o.key for o in compute.singles(out)], ["dakgoot", "zinkwerk"])

    def test_without_page_highest_traffic_potential_is_main(self):
        items = [item("a", type="new_page", tp=100, parent="p"), item("b", type="new_page", tp=900, parent="p")]
        [main] = compute.merge_parent_topics(items)
        self.assertEqual((main.key, [v.keyword for v in main.variants]), ("b", ["a"]))

    def test_ai_groups(self):
        items = [item("a", tp=10), item("b", tp=50), item("c", tp=5), item("d", tp=1, variants=[Variant(keyword="e")],
                                                                          merged_by="parent_topic")]
        out = compute.merge_groups(items, {"a": 1, "b": 1, "c": 0})
        self.assertEqual([o.key for o in out], ["b", "c", "d"])
        self.assertEqual((out[0].merged_by, [v.keyword for v in out[0].variants]), ("ai", ["a"]))
        self.assertIsNone(out[1].merged_by)
        self.assertEqual(out[2].merged_by, "parent_topic")


class ServicesTest(unittest.TestCase):
    def test_service_then_local_then_none(self):
        items = [item("Dak lekt"), item("dakdekker utrecht"), item("zinkwerk")]
        assignment = TopicAssignment(services={"Daklekkage": ["dak lekt"], "Dakgoten": []},
                                     local=["dakdekker utrecht", "dak lekt"])
        out = compute.apply_services(items, assignment)
        self.assertEqual([o.service for o in out], ["Daklekkage", "Lokaal", None])
        self.assertEqual([o.service for o in compute.apply_services(items, None)], [None, None, None])


if __name__ == "__main__":
    unittest.main()
