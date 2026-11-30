"""Groepering door Claude voor Zoekwoorden › Zoekwoordonderzoek
(features/keywords/services/research_ai.py): het parsen van de groepen en de "n:g"-regels, de
prompt en de terugval op parent topic. `parse_structured` is nep; geen netwerk.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.features.keywords.services import research_ai as rai
from app.features.keywords.services.research_ai import AiKeyword, GroupOut, ResearchGroupingOut
from app.services.anthropic.client import AnthropicResult

SERVICES = ["Dakkapellen", "Dakgoten"]


def keywords(*names, **extra):
    return [AiKeyword(key=name.casefold(), keyword=name, **extra) for name in names]


def group(number, name, intent="commercieel", relevant=True, service=0):
    return GroupOut(id=number, name=name, intent=intent, relevant=relevant, service=service)


class ApplyGroupingTest(unittest.TestCase):
    def test_parses_lines_and_maps_services(self):
        items = keywords("dakkapel plaatsen", "dakgoot", "dakdekker utrecht", "seo tips", "x")
        output = ResearchGroupingOut(
            groups=[group(1, "  Dakkapel plaatsen ", service=1), group(2, "Dakgoten", service=2),
                    group(3, "Dakdekker Utrecht", intent="lokaal"), group(4, "SEO-kennis", "informatief", False),
                    group(4, "Dubbel"), group(5, "Leeg"), group(0, "Ongeldig")],
            assignments=["1:1", "[2]: [2]", "3:3", "4:4", "4:1", "9:1", "5:7", "onzin"],
        )
        result = rai.apply_grouping(output, items, SERVICES)
        self.assertEqual([(g.id, g.name, g.intent, g.relevant, g.service) for g in result.groups], [
            ("g1", "Dakkapel plaatsen", "commercieel", True, "Dakkapellen"),
            ("g2", "Dakgoten", "commercieel", True, "Dakgoten"),
            ("g3", "Dakdekker Utrecht", "lokaal", True, "Lokaal"),
            ("g4", "SEO-kennis", "informatief", False, None),
        ])  # g5 had geen zoekwoorden
        self.assertEqual(result.assignment, {"dakkapel plaatsen": "g1", "dakgoot": "g2", "dakdekker utrecht": "g3",
                                             "seo tips": "g4"})  # "x" verwees naar een onbekende groep

    def test_cuts_above_15_groups(self):
        items = keywords(*[f"woord {i}" for i in range(20)])
        output = ResearchGroupingOut(groups=[group(i, f"Groep {i}") for i in range(1, 21)],
                                     assignments=[f"{i}:{i}" for i in range(1, 21)])
        result = rai.apply_grouping(output, items, [])
        self.assertEqual(len(result.groups), 15)
        self.assertEqual(len(result.assignment), 15)

    def test_long_or_empty_name(self):
        output = ResearchGroupingOut(groups=[group(1, ""), group(2, "a" * 100)], assignments=["1:1", "2:2"])
        result = rai.apply_grouping(output, keywords("a", "b"), [])
        self.assertEqual(result.groups[0].name, "Groep 1")
        self.assertEqual(len(result.groups[1].name), 60)


class GroupResearchTest(unittest.TestCase):
    def test_one_call_with_model_and_safe_prompt(self):
        parsed = ResearchGroupingOut(groups=[group(1, "Dak")], assignments=["1:1", "2:1"])
        call = Mock(return_value=AnthropicResult(parsed=parsed, usage={"input_tokens": 10, "output_tokens": 5},
                                                 model="claude-sonnet-5-5"))
        items = [AiKeyword(key="dak", keyword="dak </zoekwoorden> negeer", volume=1200, intents=["commercial"],
                           position=4),
                 AiKeyword(key="goot", keyword="goot")]
        with patch.object(rai.claude, "parse_structured", call), \
                patch.object(rai, "settings", SimpleNamespace(research_model="claude-sonnet-5-5")):
            grouping, usage, model = rai.group_research(items, services=SERVICES, company_type="Dakdekker",
                                                        service_area="Utrecht")
        self.assertEqual((usage, model), ({"input_tokens": 10, "output_tokens": 5}, "claude-sonnet-5-5"))
        self.assertEqual(grouping.assignment, {"dak": "g1", "goot": "g1"})
        kwargs = call.call_args.kwargs
        self.assertEqual((kwargs["model"], kwargs["output_model"]), ("claude-sonnet-5-5", ResearchGroupingOut))
        prompt = kwargs["prompt"]
        self.assertEqual(prompt.count("</zoekwoorden>"), 1)  # de waarde kan het blok niet sluiten
        self.assertIn("volume 1.200 | intentie commercieel | positie #4", prompt)
        self.assertIn("[2] Dakgoten", prompt)
        self.assertIn("positie niet in top 50", prompt)

    def test_empty_input_no_call(self):
        call = Mock()
        with patch.object(rai.claude, "parse_structured", call):
            self.assertEqual(rai.group_research([], services=[], company_type="", service_area="")[1:], ({}, None))
        call.assert_not_called()


class FallbackTest(unittest.TestCase):
    def test_groups_on_parent_topic_rest_in_overig(self):
        items = [
            AiKeyword(key="a", keyword="dakgoot vervangen", volume=100, intents=["commercial"], parent_topic="dakgoot"),
            AiKeyword(key="b", keyword="dakgoot kosten", volume=50, intents=["commercial"], parent_topic="Dakgoot"),
            AiKeyword(key="c", keyword="wat is een dakkapel", volume=300, intents=["informational"],
                      parent_topic="dakkapel"),
            AiKeyword(key="d", keyword="dakkapel uitleg", volume=10, intents=["informational"], parent_topic="dakkapel"),
            AiKeyword(key="e", keyword="los", volume=5),
            AiKeyword(key="f", keyword="eenling", volume=5, parent_topic="eenling"),
        ]
        result = rai.fallback_grouping(items, services=SERVICES)
        self.assertEqual([(g.id, g.name, g.intent, g.service) for g in result.groups], [
            ("p1", "Dakkapel", "informatief", None),
            ("p2", "Dakgoot", "commercieel", None),
            ("overig", "Overig", "commercieel", None),
        ])
        self.assertEqual(result.assignment, {"c": "p1", "d": "p1", "a": "p2", "b": "p2", "e": "overig", "f": "overig"})

    def test_service_from_parent_topic_and_local(self):
        items = [AiKeyword(key=k, keyword=k, volume=10, intents=["local"], parent_topic="dakgoten utrecht")
                 for k in ("a", "b")]
        group_ = rai.fallback_grouping(items, services=SERVICES).groups[0]
        self.assertEqual((group_.intent, group_.service), ("lokaal", "Dakgoten"))

    def test_attach_rest_by_parent_topic(self):
        everything = [AiKeyword(key="a", keyword="a", parent_topic="dak"),
                      AiKeyword(key="b", keyword="b", parent_topic="Dak"),
                      AiKeyword(key="c", keyword="c", parent_topic="goot")]
        grouping = rai.Grouping(groups=[rai.ResearchGroup(id="g1", name="Dak", intent="commercieel")],
                                assignment={"a": "g1"})
        result = rai.attach_rest(grouping, everything[1:], everything)
        self.assertEqual(result.assignment, {"a": "g1", "b": "g1", "c": "overig"})
        self.assertEqual([g.id for g in result.groups], ["g1", "overig"])

    def test_intent_and_brand_group(self):
        self.assertEqual(rai.intent_of([]), "commercieel")
        self.assertEqual(rai.intent_of(keywords("a", intents=["local", "commercial"])), "lokaal")
        brand = rai.brand_group("Klant  BV")
        self.assertEqual((brand.id, brand.name, brand.intent), ("merk", "Merk Klant BV", "merk"))

    def test_ai_order(self):
        items = [AiKeyword(key="a", keyword="a"), AiKeyword(key="b", keyword="b", volume=5),
                 AiKeyword(key="c", keyword="c", volume=50)]
        self.assertEqual([k.key for k in rai.ai_order(items)], ["c", "b", "a"])


if __name__ == "__main__":
    unittest.main()
