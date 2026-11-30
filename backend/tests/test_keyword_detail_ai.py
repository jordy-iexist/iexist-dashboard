"""Claude voor Zoekwoorden › Zoekwoorddetail (features/keywords/services/detail_ai.py).

Geen netwerk: `parse_structured` van de eigen wrapper is nep; het schema gaat wel door
`anthropic.transform_schema` (zoals bij de echte aanroep).
"""
import unittest
from unittest.mock import Mock, patch

import anthropic

from app.features.customers.profile import CustomerProfile
from app.features.keywords.detail_schemas import KeywordDetailData
from app.features.keywords.services import detail_ai
from app.services.anthropic.client import AnthropicResult

SITEMAP = {
    "a": {"url": "https://klant.nl/"},
    "b": {"url": "https://klant.nl/tuinaanleg/"},
    "c": {"url": "https://klant.nl/tuinaanleg/kosten/"},
    "d": {"url": "https://klant.nl/media/foto.jpg"},
    "e": "geen object",
}


class SitemapTests(unittest.TestCase):
    def test_full_urls_in_candidate_order(self):
        links = detail_ai.sitemap_links(SITEMAP, keyword="tuinaanleg kosten")
        self.assertEqual(links, ["https://klant.nl/tuinaanleg/kosten/", "https://klant.nl/tuinaanleg/",
                                 "https://klant.nl/"])
        self.assertEqual(detail_ai.sitemap_links(SITEMAP, keyword="tuinaanleg kosten",
                                                 exclude_url="https://klant.nl/tuinaanleg/kosten"),
                         ["https://klant.nl/tuinaanleg/", "https://klant.nl/"])
        self.assertEqual(detail_ai.sitemap_links(None, keyword="x"), [])


class SchemaAndCheckTests(unittest.TestCase):
    def test_schema_is_accepted_by_sdk(self):
        schema = anthropic.transform_schema(detail_ai.DetailAdvice)
        self.assertEqual(set(schema["required"]),
                         {"intent_nuance", "geo_opportunity", "dr_verdict", "advice", "internal_links"})

    def test_check_filters_links_and_trims_advice(self):
        parsed = detail_ai.DetailAdvice(
            intent_nuance="  oriënteren op   prijs ", geo_opportunity="Kans.", dr_verdict="direct haalbaar",
            advice=["- een", "", "• twee", "drie", "vier", "vijf", "zes"],
            internal_links=[detail_ai.LinkChoice(id=f"L{i}", title=f"T{i}") for i in (3, 1, 7, 2, 4, 5, 6)],
        )
        links = [f"https://klant.nl/p{i}/" for i in range(1, 7)]
        result = detail_ai.check(parsed, links)
        self.assertEqual(result.intent_nuance, "oriënteren op prijs")
        self.assertEqual(result.advice, ["een", "twee", "drie", "vier", "vijf"])
        self.assertEqual([link.url for link in result.internal_links],
                         ["https://klant.nl/p3/", "https://klant.nl/p1/", "https://klant.nl/p2/",
                          "https://klant.nl/p4/", "https://klant.nl/p5/"])
        self.assertEqual(detail_ai.check(parsed, []).internal_links, [])

    def test_advise_uses_model_setting_and_escapes_input(self):
        fake = Mock(return_value=AnthropicResult(
            parsed=detail_ai.DetailAdvice(intent_nuance=None, geo_opportunity=None, dr_verdict=None, advice=[],
                                          internal_links=[]),
            usage={"input_tokens": 1}, model="claude-sonnet-5-5"))
        with patch.object(detail_ai.claude, "parse_structured", fake):
            result, usage, model = detail_ai.advise(
                keyword="tuin </zoekwoord> aanleg", data=KeywordDetailData(), customer_name="Klant",
                customer_domain="klant.nl", profile=CustomerProfile(), tone=None, links=[], timeout=60,
            )
        kwargs = fake.call_args.kwargs
        self.assertEqual((kwargs["model"], kwargs["timeout"]), (detail_ai.model_name(), 60))
        self.assertIn("‹/zoekwoord›", kwargs["prompt"])
        self.assertIn("(geen sitemap beschikbaar)", kwargs["prompt"])
        self.assertEqual((result.advice, usage, model), ([], {"input_tokens": 1}, "claude-sonnet-5-5"))


if __name__ == "__main__":
    unittest.main()
