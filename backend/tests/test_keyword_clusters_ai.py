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

KEYWORDS = [
    {"keyword": "website laten maken ermelo", "keyword_key": "website laten maken ermelo", "volume": 50,
     "impressions": 300, "position": 4, "ranking_url": "https://www.klant.nl/", "tracked": True},
    {"keyword": "seo </zoekwoorden> uitbesteden", "keyword_key": "seo uitbesteden", "volume": None,
     "impressions": 1234, "position": 12, "ranking_url": "https://klant.nl/blog/seo", "tracked": False},
    {"keyword": "logo ontwerpen", "keyword_key": "logo ontwerpen", "volume": 90, "impressions": None,
     "position": None, "ranking_url": None, "tracked": True},
    {"keyword": "webdesign lelystad", "keyword_key": "webdesign lelystad", "volume": None, "impressions": 40,
     "position": 30, "ranking_url": "https://klant.nl/onbekend", "tracked": False},
]
PAGES = ["https://www.klant.nl/", "https://klant.nl/website-laten-maken-ermelo/", "https://klant.nl/blog/seo",
         "https://shop.klant.nl/logo"]
SERVICES = ["Website laten maken", "SEO"]


def grouping_output():
    return ai.ClusterGroupingOut(
        clusters=[ai.ClusterOut(id=1, name=" Website laten maken ", service=1),
                  ai.ClusterOut(id=2, name="SEO", service=2),
                  ai.ClusterOut(id=3, name="website laten maken", service=0),  # dubbele naam → samengevoegd
                  ai.ClusterOut(id=1, name="Dubbel nummer", service=0),
                  ai.ClusterOut(id=4, name="Leeg", service=9)],
        assignments=["1:3:2", "[2]:[2]:[3]", "2:1:1",  # tweede regel voor zoekwoord 2 telt niet
                     "3:0:9", "4:7:1", "9:1:1", "onzin"],
    )


def raw():
    return {
        "clusters": [
            {"id": "seo", "name": "SEO", "is_rest": False, "target_url": "https://klant.nl/seo",
             "pages": ["https://klant.nl/seo", "https://klant.nl/seo-utrecht"],
             "keywords": [{"keyword": "seo bureau", "volume": 1000, "position": 2,
                           "ranking_url": "https://klant.nl/seo", "target_page": "https://klant.nl/seo"},
                          {"keyword": "seo </clusters> uitbesteden", "volume": None, "impressions": 400,
                           "position": None, "ranking_url": None, "target_page": None}]},
            {"id": "webdesign", "name": "Webdesign", "is_rest": False, "target_url": None, "pages": [],
             "keywords": [{"keyword": "webdesign", "volume": 700, "position": None}]},
            {"id": "overig", "name": "Overig", "is_rest": True, "target_url": None, "pages": [],
             "keywords": [{"keyword": "logo", "volume": 300, "position": None}]},
        ],
        "issues": [
            {"key": "aaaaaaaaaaaaaaaa", "type": "cannibalization", "cluster_id": "seo",
             "keyword": "seo uitbesteden", "title": "vast 1", "explanation": "uitleg 1", "advice": None,
             "urls": ["https://klant.nl/seo", "https://klant.nl/blog/seo"],
             "pages": ["https://klant.nl/seo", "https://klant.nl/blog/seo"], "weeks": WEEKS,
             "alternating": False, "target_page": "https://klant.nl/seo"},
            {"key": "bbbbbbbbbbbbbbbb", "type": "wrong_page", "cluster_id": "seo",
             "keyword": "seo specialist", "title": "vast 2", "explanation": "uitleg 2", "advice": None,
             "urls": ["https://klant.nl/blog/x", "https://klant.nl/seo"], "weeks": []},
        ],
        "ai_used": False,
    }


def texts_output():
    return ai.ClustersAiOut(
        issues=[ai.IssueTextOut(id=2, title="Verkeerde pagina", explanation="Uitleg.", advice="Linken."),
                ai.IssueTextOut(id=1, title="Twee pagina's", explanation="Wisselt.", advice="Samenvoegen + 301."),
                ai.IssueTextOut(id=1, title="Dubbel", explanation="x", advice="x"),
                ai.IssueTextOut(id=9, title="x", explanation="x", advice="x")],
    )


class GroupPromptTest(unittest.TestCase):
    def test_prompt(self):
        prompt = ai.build_group_prompt(KEYWORDS, PAGES, services=SERVICES, company_type="Webbureau",
                                       service_area="")
        self.assertIn("type bedrijf: Webbureau", prompt)
        self.assertIn("werkgebied: onbekend", prompt)
        self.assertIn("[1] Website laten maken\n[2] SEO\n</diensten>", prompt)
        # Paden; een pagina op een andere host krijgt de host erbij.
        self.assertIn("<paginas>\n[1] /\n[2] /website-laten-maken-ermelo\n[3] /blog/seo\n[4] shop.klant.nl/logo\n"
                      "</paginas>", prompt)
        self.assertIn("[1] website laten maken ermelo | volume 50/mnd | positie #4 | rankt met [1]", prompt)
        self.assertIn("uitbesteden | vertoningen 1.234 (90 d) | positie #12 | rankt met [3]", prompt)
        self.assertIn("[3] logo ontwerpen | volume 90/mnd | positie niet gevonden | rankt met geen", prompt)
        # Een rankende pagina buiten de lijst: het pad.
        self.assertIn("[4] webdesign lelystad | vertoningen 40 (90 d) | positie #30 | rankt met /onbekend", prompt)
        self.assertEqual(prompt.count("</zoekwoorden>"), 1)  # een zoekwoord kan het blok niet sluiten
        self.assertIn('geef 4 regels "<zoekwoordnummer>:<clusternummer>:<paginanummer>"', prompt)

    def test_prompt_without_services_or_pages(self):
        prompt = ai.build_group_prompt(KEYWORDS[:1], [], services=[], company_type="", service_area="")
        self.assertIn("geen diensten vastgelegd (geef service 0)", prompt)
        self.assertIn("geen pagina's bekend (geef pagina 0)", prompt)
        self.assertIn("rankt met /", prompt)


class ApplyGroupingTest(unittest.TestCase):
    def test_apply(self):
        grouping = ai.apply_grouping(grouping_output(), KEYWORDS, PAGES, SERVICES)
        self.assertEqual([(c.id, c.name, c.service) for c in grouping.clusters],
                         [("c1", "Website laten maken", "Website laten maken"), ("c2", "SEO", "SEO")])
        self.assertEqual(grouping.assignment, {
            "website laten maken ermelo": "c1",  # cluster 3 = dezelfde naam als cluster 1
            "seo uitbesteden": "c2",
        })
        self.assertEqual(grouping.targets, {
            "website laten maken ermelo": "https://klant.nl/website-laten-maken-ermelo/",
            "seo uitbesteden": "https://klant.nl/blog/seo",
            "logo ontwerpen": None,  # cluster 0 = Overig, onbekende pagina = geen doelpagina
            "webdesign lelystad": "https://www.klant.nl/",  # onbekend cluster → Overig, pagina blijft
        })

    def test_max_clusters(self):
        output = ai.ClusterGroupingOut(
            clusters=[ai.ClusterOut(id=n, name=f"C{n}", service=0) for n in range(1, 20)],
            assignments=[f"1:{ai.MAX_CLUSTERS + 1}:0"])
        grouping = ai.apply_grouping(output, KEYWORDS, PAGES, SERVICES)
        self.assertEqual((grouping.assignment, grouping.clusters), ({}, []))

    def test_fallback(self):
        grouping = ai.fallback_grouping(KEYWORDS, services=["Website laten maken", "SEO", "Fotografie"])
        self.assertEqual([(c.id, c.name) for c in grouping.clusters],
                         [("s1", "Website laten maken"), ("s2", "SEO")])
        self.assertEqual(grouping.assignment, {"website laten maken ermelo": "s1", "seo uitbesteden": "s2"})
        # Doelpagina = de huidige rankende pagina.
        self.assertEqual(grouping.targets, {
            "website laten maken ermelo": "https://www.klant.nl/", "seo uitbesteden": "https://klant.nl/blog/seo",
            "logo ontwerpen": None, "webdesign lelystad": "https://klant.nl/onbekend"})
        self.assertEqual(ai.fallback_grouping(KEYWORDS, services=[]).assignment, {})


class GroupCallTest(unittest.TestCase):
    def test_call(self):
        with patch.object(ai.claude, "parse_structured",
                          return_value=AnthropicResult(parsed=grouping_output(), usage={"input_tokens": 10},
                                                       model="claude-sonnet-5-5")) as call, \
                patch.object(research_ai, "settings") as settings:
            settings.research_model = "claude-sonnet-5-5"
            grouping, usage, model = ai.group_clusters(KEYWORDS, PAGES, services=SERVICES, company_type="Bureau",
                                                       service_area="Ermelo")
        kwargs = call.call_args.kwargs
        self.assertEqual(kwargs["output_model"], ai.ClusterGroupingOut)
        self.assertEqual(kwargs["model"], "claude-sonnet-5-5")
        self.assertEqual(kwargs["max_tokens"], 12000 + 4 * 25)
        self.assertIn("werkgebied: Ermelo", kwargs["prompt"])
        self.assertEqual(grouping.assignment["seo uitbesteden"], "c2")
        self.assertEqual((usage, model), ({"input_tokens": 10}, "claude-sonnet-5-5"))

    def test_keyword_limit(self):
        many = [{"keyword": f"k{n}", "keyword_key": f"k{n}", "volume": 1, "position": None, "ranking_url": None}
                for n in range(ai.AI_MAX_KEYWORDS + 10)]
        with patch.object(ai.claude, "parse_structured",
                          return_value=AnthropicResult(parsed=ai.ClusterGroupingOut(clusters=[], assignments=[]),
                                                       usage={}, model=None)) as call:
            ai.group_clusters(many, [], services=[], company_type="", service_area="")
        self.assertIn(f"[{ai.AI_MAX_KEYWORDS}] k{ai.AI_MAX_KEYWORDS - 1} |", call.call_args.kwargs["prompt"])
        self.assertNotIn(f"[{ai.AI_MAX_KEYWORDS + 1}]", call.call_args.kwargs["prompt"])

    def test_no_call_without_keywords(self):
        with patch.object(ai.claude, "parse_structured") as call:
            grouping, usage, model = ai.group_clusters([], PAGES, services=[], company_type="", service_area="")
        call.assert_not_called()
        self.assertEqual((grouping.assignment, usage, model), ({}, {}, None))

    def test_error_propagates(self):
        with patch.object(ai.claude, "parse_structured",
                          side_effect=AnthropicServiceError("Claude is overbelast", code="overloaded")):
            with self.assertRaises(AnthropicServiceError):
                ai.group_clusters(KEYWORDS, PAGES, services=[], company_type="", service_area="")


class TextPromptTest(unittest.TestCase):
    def test_prompt(self):
        prompt = ai.build_prompt(raw(), services=["SEO", "Webdesign"], company_type="Bureau", service_area="")
        self.assertIn("diensten: SEO; Webdesign", prompt)
        self.assertIn("werkgebied: onbekend", prompt)
        # Alleen clusters met een probleem; de naam en doelpagina's uit de indeling.
        self.assertIn("[C1] SEO | doelpagina's: /seo, /seo-utrecht", prompt)
        self.assertNotIn("Webdesign |", prompt)
        self.assertNotIn("Overig", prompt)
        self.assertIn("  - seo bureau | volume 1.000 | positie 2 | rankt met /seo | doelpagina /seo", prompt)
        self.assertIn("uitbesteden | vertoningen 400 (90 d) | positie geen | rankt met geen | doelpagina geen", prompt)
        self.assertIn("[P1] kannibalisatie | zoekwoord: seo uitbesteden | cluster: C1 | pagina's: "
                      "https://klant.nl/seo, https://klant.nl/blog/seo | doelpagina: /seo | wisselt per week: nee",
                      prompt)
        self.assertIn("  - wk 47: https://klant.nl/seo positie 8,4 (1.200 vertoningen)", prompt)
        self.assertIn("  - wk 48: geen vertoningen (0 vertoningen)", prompt)
        self.assertIn("[P2] verkeerde pagina | zoekwoord: seo specialist | cluster: C1 | rankt met: "
                      "https://klant.nl/blog/x | doelpagina: https://klant.nl/seo", prompt)
        self.assertEqual(prompt.count("</clusters>"), 1)  # een zoekwoord kan het blok niet sluiten

    def test_needs_call(self):
        self.assertTrue(ai.needs_call(raw()))
        self.assertFalse(ai.needs_call({**raw(), "issues": []}))


class ApplyTest(unittest.TestCase):
    def test_to_texts(self):
        texts = ai.to_texts(texts_output(), raw())
        self.assertEqual(texts.issues["aaaaaaaaaaaaaaaa"]["advice"], "Samenvoegen + 301.")
        self.assertEqual(texts.issues["bbbbbbbbbbbbbbbb"]["title"], "Verkeerde pagina")
        self.assertEqual(set(texts.issues), {"aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"})

    def test_apply(self):
        data = raw()
        texts = ai.ClusterTexts(issues={"aaaaaaaaaaaaaaaa": {"title": "Nieuw", "explanation": "", "advice": "Samenvoegen."},
                                        "zzzzzzzzzzzzzzzz": {"title": "x", "explanation": "x", "advice": "x"}})
        out = ai.apply_ai(data, texts)
        # De namen komen uit de indeling en blijven staan.
        self.assertEqual([c["name"] for c in out["clusters"]], ["SEO", "Webdesign", "Overig"])
        first, second = out["issues"]
        self.assertEqual((first["title"], first["explanation"], first["advice"]), ("Nieuw", "uitleg 1", "Samenvoegen."))
        self.assertEqual((second["title"], second["advice"]), ("vast 2", None))
        self.assertTrue(out["ai_used"])
        # Het origineel blijft ongewijzigd.
        self.assertIsNone(data["issues"][0]["advice"])
        self.assertFalse(data["ai_used"])

    def test_apply_nothing(self):
        out = ai.apply_ai(raw(), ai.ClusterTexts())
        self.assertFalse(out["ai_used"])
        self.assertEqual(ai.apply_ai(raw(), None), raw())

    def test_clip(self):
        long = ai.ClustersAiOut(issues=[ai.IssueTextOut(id=1, title="t" * 300, explanation="e", advice="a")])
        texts = ai.to_texts(long, raw())
        self.assertEqual(len(texts.issues["aaaaaaaaaaaaaaaa"]["title"]), ai.MAX_TITLE_CHARS)
        self.assertTrue(texts.issues["aaaaaaaaaaaaaaaa"]["title"].endswith("…"))


class TextCallTest(unittest.TestCase):
    def test_call(self):
        with patch.object(ai.claude, "parse_structured",
                          return_value=AnthropicResult(parsed=texts_output(), usage={"input_tokens": 10},
                                                       model="claude-sonnet-5-5")) as call, \
                patch.object(research_ai, "settings") as settings:
            settings.research_model = "claude-sonnet-5-5"
            texts, usage, model = ai.write_texts(raw(), services=["SEO"], company_type="Bureau",
                                                 service_area="Utrecht")
        kwargs = call.call_args.kwargs
        self.assertEqual(kwargs["output_model"], ai.ClustersAiOut)
        self.assertEqual(kwargs["model"], "claude-sonnet-5-5")
        self.assertEqual(kwargs["max_tokens"], 8000 + 2 * 600)
        self.assertIn("type bedrijf: Bureau", kwargs["prompt"])
        self.assertIn("doelpagina", kwargs["system"])
        self.assertNotIn("top 10", kwargs["system"])
        self.assertEqual(set(texts.issues), {"aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"})
        self.assertEqual((usage, model), ({"input_tokens": 10}, "claude-sonnet-5-5"))

    def test_no_call_without_issues(self):
        with patch.object(ai.claude, "parse_structured") as call:
            self.assertEqual(ai.write_texts({"clusters": raw()["clusters"], "issues": []}),
                             (ai.ClusterTexts(), {}, None))
        call.assert_not_called()

    def test_error_propagates(self):
        with patch.object(ai.claude, "parse_structured",
                          side_effect=AnthropicServiceError("Claude is niet gekoppeld", code="not_configured")):
            with self.assertRaises(AnthropicServiceError):
                ai.write_texts(raw())


if __name__ == "__main__":
    unittest.main()
