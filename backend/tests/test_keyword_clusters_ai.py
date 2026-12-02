"""Claude voor het scherm Clusters (features/keywords/services/cluster_ai.py).

`parse_structured` is nep; geen netwerk.
"""
import unittest
from unittest.mock import patch

from app.features.keywords.services import cluster_ai as ai
from app.features.keywords.services import research_ai
from app.services.anthropic.client import AnthropicResult, AnthropicServiceError

WEEKS = [{"week_key": "2026-W47", "label": "wk 47", "url": "https://klant.nl/seo", "position": 8.4,
          "impressions": 1200},
         {"week_key": "2026-W48", "label": "wk 48", "url": None, "position": None, "impressions": 0}]


def raw():
    return {
        "clusters": [
            {"id": "seo-bureau", "name": "seo bureau", "is_rest": False, "target_url": "https://klant.nl/seo",
             "keywords": [{"keyword": "seo bureau", "volume": 1000, "position": 2},
                          {"keyword": "seo </clusters> uitbesteden", "volume": None, "position": None}]},
            {"id": "webdesign", "name": "webdesign", "is_rest": False, "target_url": None,
             "keywords": [{"keyword": "webdesign", "volume": 700, "position": None}]},
            {"id": "losse-zoekwoorden", "name": "Losse zoekwoorden", "is_rest": True, "target_url": None,
             "keywords": [{"keyword": "logo", "volume": 300, "position": None}]},
        ],
        "issues": [
            {"key": "aaaaaaaaaaaaaaaa", "type": "cannibalization", "cluster_id": "seo-bureau",
             "keyword": "seo uitbesteden", "title": "vast 1", "explanation": "uitleg 1", "advice": None,
             "urls": ["https://klant.nl/seo", "https://klant.nl/blog/seo"], "weeks": WEEKS},
            {"key": "bbbbbbbbbbbbbbbb", "type": "wrong_page", "cluster_id": "seo-bureau",
             "keyword": "seo specialist", "title": "vast 2", "explanation": "uitleg 2", "advice": None,
             "urls": ["https://klant.nl/blog/x", "https://klant.nl/seo"], "weeks": []},
        ],
        "ai_used": False,
    }


def output():
    return ai.ClustersAiOut(
        clusters=[ai.ClusterNameOut(id=1, name="  SEO-diensten "), ai.ClusterNameOut(id=1, name="Dubbel"),
                  ai.ClusterNameOut(id=3, name="Restcluster"),  # bestaat niet (restcluster telt niet mee)
                  ai.ClusterNameOut(id=2, name="")],
        issues=[ai.IssueTextOut(id=2, title="Verkeerde pagina", explanation="Uitleg.", advice="Linken."),
                ai.IssueTextOut(id=1, title="Twee pagina's", explanation="Wisselt.", advice="Samenvoegen + 301."),
                ai.IssueTextOut(id=9, title="x", explanation="x", advice="x")],
    )


class PromptTest(unittest.TestCase):
    def test_prompt(self):
        prompt = ai.build_prompt(raw(), services=["SEO", "Webdesign"], company_type="Bureau", service_area="")
        self.assertIn("diensten: SEO; Webdesign", prompt)
        self.assertIn("werkgebied: onbekend", prompt)
        self.assertIn("[C1] doelpagina: https://klant.nl/seo", prompt)
        self.assertIn("  - seo bureau | volume 1.000 | positie 2", prompt)
        self.assertIn("[C2] doelpagina: geen", prompt)
        self.assertNotIn("Losse zoekwoorden", prompt)
        self.assertNotIn("[C3]", prompt)
        self.assertIn("[P1] kannibalisatie | zoekwoord: seo uitbesteden | cluster: C1", prompt)
        self.assertIn("  - wk 47: https://klant.nl/seo positie 8,4 (1.200 vertoningen)", prompt)
        self.assertIn("  - wk 48: geen vertoningen (0 vertoningen)", prompt)
        self.assertIn("[P2] verkeerde pagina | zoekwoord: seo specialist | cluster: C1 | rankt met: "
                      "https://klant.nl/blog/x | doelpagina: https://klant.nl/seo", prompt)
        self.assertEqual(prompt.count("</clusters>"), 1)  # een zoekwoord kan het blok niet sluiten

    def test_needs_call(self):
        self.assertTrue(ai.needs_call(raw()))
        only_rest = {"clusters": [raw()["clusters"][2]], "issues": []}
        self.assertFalse(ai.needs_call(only_rest))


class ApplyTest(unittest.TestCase):
    def test_to_texts(self):
        texts = ai.to_texts(output(), raw())
        self.assertEqual(texts.names, {"seo-bureau": "SEO-diensten"})
        self.assertEqual(texts.issues["aaaaaaaaaaaaaaaa"]["advice"], "Samenvoegen + 301.")
        self.assertEqual(set(texts.issues), {"aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"})

    def test_apply(self):
        data = raw()
        texts = ai.ClusterTexts(
            names={"seo-bureau": "SEO-diensten", "losse-zoekwoorden": "Anders", "onbekend": "x"},
            issues={"aaaaaaaaaaaaaaaa": {"title": "Nieuw", "explanation": "", "advice": "Samenvoegen."},
                    "zzzzzzzzzzzzzzzz": {"title": "x", "explanation": "x", "advice": "x"}},
        )
        out = ai.apply_ai(data, texts)
        self.assertEqual([c["name"] for c in out["clusters"]], ["SEO-diensten", "webdesign", "Losse zoekwoorden"])
        first, second = out["issues"]
        self.assertEqual((first["title"], first["explanation"], first["advice"]), ("Nieuw", "uitleg 1", "Samenvoegen."))
        self.assertEqual((second["title"], second["advice"]), ("vast 2", None))
        self.assertTrue(out["ai_used"])
        # Het origineel blijft ongewijzigd.
        self.assertEqual(data["clusters"][0]["name"], "seo bureau")
        self.assertFalse(data["ai_used"])

    def test_apply_nothing(self):
        out = ai.apply_ai(raw(), ai.ClusterTexts())
        self.assertFalse(out["ai_used"])
        self.assertEqual(ai.apply_ai(raw(), None), raw())

    def test_clip(self):
        long = ai.ClustersAiOut(clusters=[ai.ClusterNameOut(id=1, name="x" * 200)],
                                issues=[ai.IssueTextOut(id=1, title="t" * 300, explanation="e", advice="a")])
        texts = ai.to_texts(long, raw())
        self.assertEqual(len(texts.names["seo-bureau"]), ai.MAX_NAME_CHARS)
        self.assertTrue(texts.issues["aaaaaaaaaaaaaaaa"]["title"].endswith("…"))


class CallTest(unittest.TestCase):
    def test_call(self):
        with patch.object(ai.claude, "parse_structured",
                          return_value=AnthropicResult(parsed=output(), usage={"input_tokens": 10},
                                                       model="claude-sonnet-5-5")) as call, \
                patch.object(research_ai, "settings") as settings:
            settings.research_model = "claude-sonnet-5-5"
            texts, usage, model = ai.write_texts(raw(), services=["SEO"], company_type="Bureau",
                                                 service_area="Utrecht")
        kwargs = call.call_args.kwargs
        self.assertEqual(kwargs["output_model"], ai.ClustersAiOut)
        self.assertEqual(kwargs["model"], "claude-sonnet-5-5")
        self.assertEqual(kwargs["max_tokens"], 8000 + 2 * 600 + 2 * 60)
        self.assertIn("type bedrijf: Bureau", kwargs["prompt"])
        self.assertEqual(texts.names, {"seo-bureau": "SEO-diensten"})
        self.assertEqual((usage, model), ({"input_tokens": 10}, "claude-sonnet-5-5"))

    def test_no_call_without_work(self):
        with patch.object(ai.claude, "parse_structured") as call:
            self.assertEqual(ai.write_texts({"clusters": [], "issues": []}), (ai.ClusterTexts(), {}, None))
        call.assert_not_called()

    def test_error_propagates(self):
        with patch.object(ai.claude, "parse_structured",
                          side_effect=AnthropicServiceError("Claude is niet gekoppeld", code="not_configured")):
            with self.assertRaises(AnthropicServiceError):
                ai.write_texts(raw())


if __name__ == "__main__":
    unittest.main()
