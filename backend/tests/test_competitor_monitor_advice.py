"""Monitoring: het AI-advies (services/advice.py). De eigen Claude-wrapper is nep."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.features.competitor_monitor.schemas import ChangeDetail, ChangeKeyword, DiffLine, Metric
from app.features.competitor_monitor.services import advice
from app.services.anthropic.client import AnthropicServiceError


def _input(**fields):
    base = dict(
        kind="content", domain="bureau-a.nl", url="https://bureau-a.nl/seo/",
        summary="Pagina flink aangepast: +640 woorden.",
        detail=ChangeDetail(change_pct=30, words=Metric(before=1510, after=2150), lines=[
            DiffLine(op="context", text="Over ons", heading=True),
            DiffLine(op="add", text="Prijzen en pakketten", heading=True),
            DiffLine(op="remove", text="Oude tekst"),
        ]),
        keywords=[ChangeKeyword(keyword="seo bureau", position=1, customer_position=None)],
        customer_domain="klant.nl", customer_url="https://klant.nl/seo/", customer_url_source="research",
        open_points=["Toon pakketten"],
    )
    base.update(fields)
    return advice.AdviceInput(**base)


class AdviceTests(unittest.TestCase):
    def test_prompt_contains_change_customer_page_and_open_points(self):
        prompt = advice.build_prompt(_input())
        for text in ("bureau-a.nl", "seo bureau: #1 / buiten top 10", "https://klant.nl/seo/ (rankende pagina",
                     "Woorden: 1510 → 2150", "+ Prijzen en pakketten", "− Oude tekst", "kop: Over ons",
                     "- Toon pakketten"):
            self.assertIn(text, prompt)

    def test_title_meta_prompt(self):
        prompt = advice.build_prompt(_input(kind="title_meta", detail=ChangeDetail(title_before="Oud", title_after="Nieuw")))
        self.assertIn("Title: “Oud” → “Nieuw”", prompt)

    def test_write_advice_uses_sonnet_and_returns_text(self):
        call = Mock(return_value=SimpleNamespace(parsed=advice.AdviceOut(advice="  Zet  pakketten op de pagina. ")))
        with patch.object(advice.claude, "is_configured", return_value=True), \
                patch.object(advice.claude, "parse_structured", call):
            self.assertEqual(advice.write_advice(_input()), "Zet pakketten op de pagina.")
        self.assertEqual(call.call_args.kwargs["model"], advice.resolve_model("competitor_monitor"))
        self.assertEqual(call.call_args.kwargs["output_model"], advice.AdviceOut)

    def test_errors_give_none(self):
        failing = Mock(side_effect=AnthropicServiceError("weg", code="timeout"))
        with patch.object(advice.claude, "is_configured", return_value=True), \
                patch.object(advice.claude, "parse_structured", failing), self.assertLogs(advice.logger, "WARNING"):
            self.assertIsNone(advice.write_advice(_input()))
        with patch.object(advice.claude, "is_configured", return_value=False):
            self.assertIsNone(advice.write_advice(_input()))


if __name__ == "__main__":
    unittest.main()
