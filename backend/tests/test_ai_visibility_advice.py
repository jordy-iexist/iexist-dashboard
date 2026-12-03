"""Advies (AI) van het scherm AI-zichtbaarheid (features/ai_visibility/services/advice.py).

`parse_structured` is nep (`FakeAdvice`): hij geeft vaste punten terug en bewaart de prompt. De
invoer komt uit de echte `compute.build_data` met de analyse-fixture van test_ai_visibility_compute.
Geen netwerk.
"""
import copy
import threading
import unittest
from unittest.mock import Mock, patch

from app.features.ai_visibility.schemas import AiVisibilityData
from app.features.ai_visibility.services import advice, compute
from app.features.competitor_analysis.schemas import AiUsage
from app.features.customers.profile import CustomerProfile
from app.services.anthropic.client import AnthropicResult, AnthropicServiceError
from tests.test_ai_visibility_compute import GOOGLE, build_analyzed

PROFILE = CustomerProfile(company_type="Koffiebar op wielen", service_area="Utrecht",
                          services=[{"name": "Koffiekar huren"}, {"name": "Barista op locatie"}])

ITEMS = [
    ("Maak het profiel op concurrent.nl compleet (meest geciteerde bron) – met reviews en prijsindicatie.", "links"),
    ("Schrijf een pagina over koffiekar huren in Utrecht (klant ontbreekt bij deze vraag).", "content"),
    ("Voeg structured data voor LocalBusiness toe aan klant.nl.", "techniek"),
    # Zelfde punt met andere hoofdletters en leestekens: valt weg.
    ("voeg structured data voor localbusiness toe aan klant.nl", "techniek"),
]


class FakeAdvice:
    """Neppe `parse_structured` voor het advies: vaste punten, verbruik 1000/200 tokens."""

    def __init__(self, items=None):
        self.items = items if items is not None else ITEMS
        self.prompts: list[str] = []
        self.kwargs: list[dict] = []
        self.lock = threading.Lock()

    def __call__(self, *, system, prompt, output_model, **kwargs):
        with self.lock:
            self.prompts.append(prompt)
            self.kwargs.append(kwargs)
        parsed = output_model(items=[advice.AdviceItemOut(text=text, kind=kind) for text, kind in self.items])
        return AnthropicResult(parsed=parsed, usage={"input_tokens": 1000, "output_tokens": 200},
                               model="claude-sonnet-5-5")


def analyzed():
    return build_analyzed(google_top10=GOOGLE)


class _Base(unittest.TestCase):
    def setUp(self):
        self.fake = FakeAdvice()
        self.call = self._patch(advice.claude, "parse_structured", Mock(side_effect=self.fake))
        self.configured = self._patch(advice.claude, "is_configured", Mock(return_value=True))
        self.data, self.answers = analyzed()

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def make(self, data=None, **kwargs):
        return advice.make_advice(data if data is not None else self.data, self.answers, PROFILE, **kwargs)


class MakeAdviceTest(_Base):
    def test_items_and_keys(self):
        result = self.make()
        self.assertEqual((result.state, result.message, result.called), ("ok", None, True))
        self.assertEqual(self.call.call_count, 1)
        items = result.advice["items"]
        self.assertEqual([i["kind"] for i in items], ["links", "content", "techniek"])  # dubbel punt weg
        self.assertEqual([i["key"] for i in items], [advice.item_key(t) for t, _ in ITEMS[:3]])
        self.assertTrue(all(len(i["key"]) == advice.KEY_CHARS for i in items))
        self.assertEqual(result.advice["model"], "claude-sonnet-5-5")
        self.assertTrue(result.advice["generated_at"])
        self.assertEqual(result.usage, AiUsage(calls=1, input_tokens=1000, output_tokens=200, cost_usd=0.004))
        self.assertEqual(result.input_hash, advice.input_hash(advice.summarize(self.data, self.answers, PROFILE)))
        # Effort low, eigen grens en geen herkansing.
        self.assertEqual(self.fake.kwargs[0]["effort"], "low")
        self.assertEqual(self.fake.kwargs[0]["max_retries"], 0)

        # Past in het contract.
        data = dict(self.data)
        result.apply(data)
        parsed = AiVisibilityData.model_validate(data)
        self.assertEqual([i.task_id for i in parsed.advice.items], [None, None, None])
        self.assertEqual(parsed.advice_state, "ok")

    def test_prompt_contains_summary(self):
        self.make()
        prompt = self.fake.prompts[0]
        for expected in ("<klant>", "domein: klant.nl", "Koffiekar huren", "Utrecht", "<bronnen>",
                         "concurrent.nl", "<concurrenten_volgens_ai>", "Koffie Express", "in Google top 10: ja",
                         "<vragen_zonder_klant>", "<eigen_paginas_geciteerd>", "klant.nl/"):
            self.assertIn(expected, prompt)

    def test_zero_is_shown(self):
        data = copy.deepcopy(self.data)
        data["kpis"]["share_of_voice"]["value"] = 0.0
        self.make(data)
        self.assertIn("share of voice klant (aandeel van alle citaties, %): 0\n", self.fake.prompts[0])

    def test_same_input_no_new_call(self):
        first = self.make()
        second = self.make(previous=first.advice, previous_hash=first.input_hash)
        self.assertEqual(self.call.call_count, 1)
        self.assertEqual((second.advice, second.state, second.usage, second.called),
                         (first.advice, "ok", None, False))
        self.assertEqual(second.input_hash, first.input_hash)

    def test_changed_input_new_call(self):
        first = self.make()
        data = copy.deepcopy(self.data)
        data["kpis"]["mentioned"]["count"] += 1
        second = self.make(data, previous=first.advice, previous_hash=first.input_hash)
        self.assertEqual(self.call.call_count, 2)
        self.assertNotEqual(second.input_hash, first.input_hash)
        self.assertTrue(second.called)

    def test_small_change_in_share_same_hash(self):
        # Percentages gaan afgerond in de samenvatting: 40,1% → 40,3% kost geen nieuw advies.
        a, b = copy.deepcopy(self.data), copy.deepcopy(self.data)
        a["sources"][0]["share"], b["sources"][0]["share"] = 40.1, 40.3
        self.assertEqual(advice.input_hash(advice.summarize(a, self.answers, PROFILE)),
                         advice.input_hash(advice.summarize(b, self.answers, PROFILE)))

    def test_hash_matches_but_no_previous_advice(self):
        first = self.make()
        second = self.make(previous=None, previous_hash=first.input_hash)
        self.assertEqual(self.call.call_count, 2)
        self.assertEqual(second.state, "ok")

    def test_error_keeps_previous(self):
        first = self.make()
        self.call.side_effect = AnthropicServiceError("Claude is overbelast.", code="rate_limited")
        data = copy.deepcopy(self.data)
        data["kpis"]["mentioned"]["count"] += 1
        second = self.make(data, previous=first.advice, previous_hash=first.input_hash)
        self.assertEqual((second.advice, second.state, second.usage), (first.advice, "unavailable", None))
        self.assertEqual(second.message, "Claude kon geen advies maken (Claude is overbelast). "
                                         "Het vorige advies blijft staan.")
        self.assertEqual(second.input_hash, first.input_hash)  # volgende meting probeert het opnieuw

    def test_unexpected_error_does_not_raise(self):
        self.call.side_effect = RuntimeError("kapot")
        result = self.make()
        self.assertEqual((result.advice, result.state), (None, "unavailable"))
        self.assertIn("onverwachte fout (RuntimeError)", result.message)
        self.assertIn("volgende meting", result.message)

    def test_empty_output_keeps_previous(self):
        first = self.make()
        self.fake.items = []
        data = copy.deepcopy(self.data)
        data["kpis"]["cited"]["count"] += 1
        second = self.make(data, previous=first.advice, previous_hash=first.input_hash)
        self.assertEqual((second.advice, second.state), (first.advice, "unavailable"))
        self.assertEqual(second.usage.calls, 1)  # de aanroep kostte wel iets

    def test_not_configured(self):
        self.configured.return_value = False
        result = self.make()
        self.call.assert_not_called()
        self.assertEqual((result.advice, result.state, result.input_hash), (None, "unavailable", None))
        self.assertIn("ANTHROPIC_API_KEY", result.message)

    def test_not_enough_time(self):
        previous = {"items": [{"key": "a", "text": "Oud punt.", "kind": "content"}], "generated_at": "x",
                    "model": "m"}
        result = self.make(previous=previous, previous_hash="oud", seconds_left=10)
        self.call.assert_not_called()
        self.assertEqual((result.advice, result.state, result.input_hash), (previous, "unavailable", "oud"))
        self.assertIn("duurde te lang", result.message)

    def test_timeout_follows_time_left(self):
        self.make(seconds_left=100)
        self.assertEqual(self.fake.kwargs[0]["timeout"], 80.0)

    def test_no_advice_without_ok_state_or_prompts(self):
        for data in (compute.empty_data("not_tracked"), {**self.data, "prompts": []}):
            result = self.make(data, previous={"items": [{"key": "a", "text": "x", "kind": "content"}]})
            self.assertEqual((result.advice, result.state, result.input_hash), (None, None, None))
        self.call.assert_not_called()


class ItemKeyTest(unittest.TestCase):
    def test_normalized(self):
        self.assertEqual(advice.item_key("Maak  het profiel compleet."), advice.item_key("maak het profiel compleet"))
        self.assertNotEqual(advice.item_key("Maak het profiel compleet"), advice.item_key("Maak de pagina compleet"))


if __name__ == "__main__":
    unittest.main()
