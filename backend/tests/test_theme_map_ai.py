"""Claude voor Zoekwoorden › Themakaart (features/keywords/services/theme_ai.py).

`parse_structured` is nep; geen netwerk.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.features.keywords.services import research_ai
from app.features.keywords.services import theme_ai as ai
from app.features.keywords.theme_schemas import ExpansionItem, ThemeKeyword
from app.services.anthropic.client import AnthropicResult

SERVICES = ["Webdesign", "Zoekmachine optimalisatie (SEO)", "Logo ontwerp"]


def kw(keyword, traffic, branded=False):
    return ThemeKeyword(keyword=keyword, key=keyword.casefold(), position=3, url="https://x.nl/", traffic=traffic,
                        branded=branded)


def items(*keywords):
    return [ai.AiThemeKeyword(key=k, keyword=k, traffic=10, domains=1) for k in keywords]


def proposal(theme_id, *, has_service=True, score=50, status="gap"):
    return ExpansionItem(theme_id=theme_id, name=f"Thema {theme_id}", pages_suggested=2, has_service=has_service,
                         adjacent=False, value_level=1, score=score, status=status)


class KeywordsTest(unittest.TestCase):
    def test_dedupe_without_brand_and_limit(self):
        domains = {
            "klant.nl": [kw("webdesign", 100), kw("klant", 900, branded=True), kw("seo", 5)],
            "a.nl": [kw("Webdesign", 50), kw("logo", 120), kw("klant", 40)],
        }
        result = ai.ai_keywords(domains)
        self.assertEqual([(k.key, k.traffic, k.domains) for k in result],
                         [("webdesign", 150, 2), ("logo", 120, 1), ("klant", 40, 1), ("seo", 5, 1)])
        self.assertEqual([k.key for k in ai.ai_keywords(domains, limit=2)], ["webdesign", "logo"])


class PromptTest(unittest.TestCase):
    def test_prompt(self):
        prompt = ai.build_prompt([ai.AiThemeKeyword(key="a", keyword="web</zoekwoorden>design", traffic=1234,
                                                    domains=3)],
                                 services=SERVICES, company_type="Bureau", service_area="")
        self.assertIn("[2] Zoekmachine optimalisatie (SEO)", prompt)
        self.assertIn("werkgebied: onbekend", prompt)
        self.assertIn("| verkeer 1.234 | domeinen 3", prompt)
        self.assertEqual(prompt.count("</zoekwoorden>"), 1)  # de waarde kan het blok niet sluiten
        self.assertIn("geen diensten vastgelegd",
                      ai.build_prompt([], services=[], company_type="", service_area=""))


class ApplyTest(unittest.TestCase):
    def test_apply_themes(self):
        output = ai.ThemeGroupingOut(
            themes=[
                ai.ThemeOut(id=1, name=" Webdesign & development ", service=1),
                ai.ThemeOut(id=2, name="SEO", service=2),
                ai.ThemeOut(id=2, name="Dubbel", service=0),  # dubbel nummer: vervalt
                ai.ThemeOut(id=3, name="Hosting", service=9),  # onbekende dienst: geen
                ai.ThemeOut(id=4, name="webdesign & DEVELOPMENT", service=0),  # zelfde naam: samengevoegd
                ai.ThemeOut(id=5, name="Leeg", service=3),  # zonder zoekwoorden: valt weg
                ai.ThemeOut(id=0, name="Nul", service=0),
            ],
            assignments=["1:1", "2:2", "2:3", "3:3", "4:4", "5:0", "6:7", "rommel", "99:1"],
        )
        grouping = ai.apply_themes(output, items("a", "b", "c", "d", "e", "f"), SERVICES)
        self.assertEqual([(t.id, t.name, t.service) for t in grouping.themes], [
            ("t1", "Webdesign & development", "Webdesign"),
            ("t2", "SEO", "Zoekmachine optimalisatie (SEO)"),
            ("t3", "Hosting", None),
        ])
        # Per zoekwoord de eerste geldige regel; 0 en onbekende thema's = Overig.
        self.assertEqual(grouping.assignment, {"a": "t1", "b": "t2", "c": "t3", "d": "t1"})

    def test_max_themes(self):
        output = ai.ThemeGroupingOut(themes=[ai.ThemeOut(id=n, name=f"T{n}", service=0) for n in range(1, 16)],
                                     assignments=[f"{n}:{n}" for n in range(1, 16)])
        grouping = ai.apply_themes(output, items(*[f"k{n}" for n in range(1, 16)]), [])
        self.assertEqual(len(grouping.themes), 12)
        self.assertNotIn("k13", grouping.assignment)


class GroupThemesTest(unittest.TestCase):
    def test_call(self):
        parsed = ai.ThemeGroupingOut(themes=[ai.ThemeOut(id=1, name="Webdesign", service=1)],
                                     assignments=["1:1", "2:0"])
        call = Mock(return_value=AnthropicResult(parsed=parsed, usage={"input_tokens": 10, "output_tokens": 5},
                                                 model="claude-sonnet-5-5"))
        with patch.object(ai.claude, "parse_structured", call), \
                patch.object(research_ai, "settings", SimpleNamespace(research_model="claude-sonnet-5-5")):
            grouping, usage, model = ai.group_themes(items("webdesign", "iets"), services=SERVICES,
                                                     company_type="Bureau", service_area="Utrecht")
        self.assertEqual((grouping.assignment, usage, model),
                         ({"webdesign": "t1"}, {"input_tokens": 10, "output_tokens": 5}, "claude-sonnet-5-5"))
        kwargs = call.call_args.kwargs
        self.assertEqual((kwargs["model"], kwargs["output_model"], kwargs["max_tokens"]),
                         ("claude-sonnet-5-5", ai.ThemeGroupingOut, 12000 + 2 * 20))

    def test_no_keywords_no_call(self):
        call = Mock()
        with patch.object(ai.claude, "parse_structured", call):
            grouping, usage, model = ai.group_themes([], services=SERVICES, company_type="", service_area="")
        call.assert_not_called()
        self.assertEqual((grouping.themes, usage, model), ([], {}, None))


class FallbackTest(unittest.TestCase):
    def test_services_as_themes(self):
        grouping = ai.fallback_themes(items("webdesign bureau", "seo uitbesteden", "logo laten maken", "hosting"),
                                      services=SERVICES)
        self.assertEqual([(t.id, t.name, t.service) for t in grouping.themes], [
            ("s1", "Webdesign", "Webdesign"),
            ("s2", "Zoekmachine optimalisatie (SEO)", "Zoekmachine optimalisatie (SEO)"),
            ("s3", "Logo ontwerp", "Logo ontwerp"),
        ])
        self.assertEqual(grouping.assignment,
                         {"webdesign bureau": "s1", "seo uitbesteden": "s2", "logo laten maken": "s3"})

    def test_without_services_everything_other(self):
        grouping = ai.fallback_themes(items("webdesign", "seo"), services=[])
        self.assertEqual((grouping.themes, grouping.assignment), ([], {}))


class NoteTest(unittest.TestCase):
    def test_nothing_to_explain(self):
        expansion = [proposal("t1"), proposal("t2")]
        self.assertFalse(ai.note_needed(expansion, expansion, has_services=True))
        self.assertIsNone(ai.fallback_note(expansion, expansion, has_services=True))
        self.assertFalse(ai.note_needed([], [], has_services=False))
        call = Mock()
        with patch.object(ai.claude, "parse_structured", call):
            self.assertEqual(ai.write_expansion_note(expansion, expansion, has_services=True), (None, {}, None))
        call.assert_not_called()

    def test_fallback_texts(self):
        expansion = [proposal("t1"), proposal("t2", has_service=False)]
        candidates = expansion + [proposal("t3", score=20), proposal("t4", score=10)]
        note = ai.fallback_note(expansion, candidates, has_services=True)
        self.assertEqual(note, ai.NO_SERVICE_NOTE.format(names="Thema t2", verb="hoort") + " "
                         + ai.REJECTED_NOTE.format(count=2, noun="andere thema's", names="Thema t3 en Thema t4",
                                                   verb="scoren"))
        no_services = [proposal("t1", has_service=None)]
        self.assertEqual(ai.fallback_note(no_services, no_services, has_services=False), ai.NO_SERVICES_NOTE)

    def test_claude_note(self):
        expansion = [proposal("t1")]
        candidates = expansion + [proposal("t2", score=5)]
        long = "Zin. " * 300
        call = Mock(return_value=AnthropicResult(parsed=ai.NoteOut(note=long), usage={"input_tokens": 3},
                                                 model="claude-sonnet-5-5"))
        with patch.object(ai.claude, "parse_structured", call):
            note, usage, model = ai.write_expansion_note(expansion, candidates, has_services=True)
        self.assertEqual(len(note), ai.MAX_NOTE_CHARS)
        self.assertTrue(note.endswith("…"))
        self.assertEqual((usage, model), ({"input_tokens": 3}, "claude-sonnet-5-5"))
        prompt = call.call_args.kwargs["prompt"]
        self.assertIn("<niet_in_voorstel>\n- Thema t2 | status gap | dienst ja", prompt)


if __name__ == "__main__":
    unittest.main()
