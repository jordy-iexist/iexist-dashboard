"""Claude-analyse van de antwoorden (features/ai_visibility/services/analyze.py).

`parse_structured` is nep: hij leest de platforms uit de prompt en geeft per antwoord vaste merken
terug. De antwoorden komen uit de echte `compute.build_data` met de fixtures van
test_ai_visibility_compute (prompt 101: AI Overviews, AI Mode en ChatGPT met tekst; prompt 102:
alleen AI Overviews met tekst). Geen netwerk.
"""
import re
import threading
import unittest
from unittest.mock import Mock, patch

from celery.exceptions import SoftTimeLimitExceeded

from app.features.ai_visibility.services import analyze, compute
from app.features.competitor_analysis.schemas import AiUsage
from app.services.anthropic.client import AnthropicResult, AnthropicServiceError
from tests.test_ai_visibility_compute import OWN, build

BRAND = "Klant"


def answers():
    return build()[1]


def brand(name, domain=None, is_client=False, sentiment="neutraal", description="landelijke aanbieder"):
    return analyze.BrandOut(name=name, domain=domain, is_client=is_client, sentiment=sentiment,
                            description=description)


class FakeClaude:
    """Neppe `parse_structured`: per antwoord de klant op 2 (na Concurrent), behalve op ChatGPT."""

    def __init__(self, fail_on=None, topic="Koffiekar huren"):
        self.prompts: list[str] = []
        self.fail_on = fail_on
        self.topic = topic
        self.lock = threading.Lock()

    def __call__(self, *, system, prompt, output_model, **kwargs):
        with self.lock:
            self.prompts.append(prompt)
        if self.fail_on and self.fail_on in prompt:
            raise AnthropicServiceError("Claude is overbelast.", code="rate_limited")
        out = []
        for platform in re.findall(r'<antwoord platform="(\w+)">', prompt):
            if platform == "chatgpt":
                out.append(analyze.AnswerOut(platform=platform, brands=[brand("Andere", "andere.nl")],
                                             client=analyze.ClientOut(mentioned=False, sentiment=None, traits=[])))
            else:
                out.append(analyze.AnswerOut(
                    platform=platform,
                    brands=[brand("Concurrent", "https://www.concurrent.nl/a", sentiment="positief"),
                            brand("Klant B.V.", is_client=True, sentiment="positief", description="persoonlijk"),
                            brand("Concurrent", "concurrent.nl")],
                    client=analyze.ClientOut(mentioned=True, sentiment="positief", traits=["persoonlijk", "snel"]),
                ))
        parsed = output_model(topic=self.topic, answers=out)
        return AnthropicResult(parsed=parsed, usage={"input_tokens": 1000, "output_tokens": 200},
                               model="claude-sonnet-5-5")


class _Base(unittest.TestCase):
    def setUp(self):
        self.fake = FakeClaude()
        self.call = self._patch(analyze.claude, "parse_structured", Mock(side_effect=self.fake))
        self.configured = self._patch(analyze.claude, "is_configured", Mock(return_value=True))

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def run_analyze(self, previous=None, data=None, **kwargs):
        return analyze.analyze(data if data is not None else answers(), previous, brand=BRAND, own_domain=OWN,
                               topics=["Koffiekar huren", "Evenementen"], **kwargs)


class CacheTest(_Base):
    def test_first_run_then_cached(self):
        beats = Mock()
        first = self.run_analyze(heartbeat=beats)
        self.assertEqual((first.state, first.message, first.calls, first.failed), ("ok", None, 2, 0))
        self.assertEqual(self.call.call_count, 2)  # één aanroep per prompt
        self.assertEqual(len(first.analysis["answers"]), 4)  # 101 × 3 en 102 × 1 antwoord met tekst
        self.assertEqual(first.analysis["topics"], {"101": "Koffiekar huren", "102": "Koffiekar huren"})
        self.assertEqual(first.analysis["model"], "claude-sonnet-5-5")
        self.assertTrue(first.analysis["analyzed_at"])
        self.assertEqual(first.usage, AiUsage(calls=2, input_tokens=2000, output_tokens=400, cost_usd=0.008))
        self.assertEqual(first.analysis["usage"]["calls"], 2)
        self.assertTrue(beats.called)

        key = compute.answer_key("aio", "Antwoord AIO")
        self.assertEqual(first.analysis["answers"][key], {
            "brands": [
                {"name": "Concurrent", "domain": "concurrent.nl", "position": 1, "sentiment": "positief",
                 "description": "landelijke aanbieder", "is_client": False},
                {"name": "Klant B.V.", "domain": OWN, "position": 2, "sentiment": "positief",
                 "description": "persoonlijk", "is_client": True},
            ],
            "client": {"mentioned": True, "sentiment": "positief", "traits": ["persoonlijk", "snel"], "position": 2},
        })

        # Tweede run met dezelfde antwoorden: niets naar Claude, dezelfde cache.
        self.call.reset_mock()
        second = self.run_analyze(first.analysis)
        self.call.assert_not_called()
        self.assertEqual((second.state, second.calls, second.usage), ("ok", 0, None))
        self.assertEqual(second.analysis["answers"], first.analysis["answers"])
        self.assertEqual(second.analysis["analyzed_at"], first.analysis["analyzed_at"])

    def test_only_new_answers_go_to_claude(self):
        first = self.run_analyze()
        data = answers()
        data["101"]["platforms"][2]["answer_text"] = "Nieuw antwoord ChatGPT"
        self.call.reset_mock()
        self.fake.prompts.clear()
        second = self.run_analyze(first.analysis, data=data)
        self.assertEqual(self.call.call_count, 1)
        prompt = self.fake.prompts[0]
        self.assertIn('<antwoord platform="chatgpt">', prompt)
        self.assertNotIn('<antwoord platform="aio">', prompt)
        self.assertIn("Nieuw antwoord ChatGPT", prompt)
        # De oude ChatGPT-sleutel is opgeruimd, de nieuwe staat erin.
        self.assertNotIn(compute.answer_key("chatgpt", "Antwoord ChatGPT"), second.analysis["answers"])
        self.assertIn(compute.answer_key("chatgpt", "Nieuw antwoord ChatGPT"), second.analysis["answers"])
        self.assertEqual(len(second.analysis["answers"]), 4)

    def test_unused_keys_removed(self):
        first = self.run_analyze()
        previous = {**first.analysis, "answers": {**first.analysis["answers"], "oud": {"brands": [], "client": {}}}}
        second = self.run_analyze(previous)
        self.assertNotIn("oud", second.analysis["answers"])
        self.call.assert_called()  # alleen de eerste run
        self.assertEqual(self.call.call_count, 2)


class TopicTest(_Base):
    def test_topic_stays(self):
        first = self.run_analyze()
        self.fake.topic = "Iets anders"
        data = answers()
        data["101"]["platforms"][0]["answer_text"] = "Gewijzigd"
        second = self.run_analyze(first.analysis, data=data)
        self.assertEqual(second.analysis["topics"]["101"], "Koffiekar huren")

    def test_topic_only_call(self):
        # Alle antwoorden staan in de cache, alleen het onderwerp van 102 ontbreekt.
        first = self.run_analyze()
        previous = {**first.analysis, "topics": {"101": "Koffiekar huren"}}
        self.fake.prompts.clear()
        self.fake.topic = "evenementen"  # zelfde onderwerp als in de lijst, andere schrijfwijze
        second = self.run_analyze(previous)
        self.assertEqual(len(self.fake.prompts), 1)
        self.assertNotIn("<antwoord", self.fake.prompts[0])
        self.assertIn("Wat kost een koffiekar huren?", self.fake.prompts[0])
        self.assertEqual(second.analysis["topics"], {"101": "Koffiekar huren", "102": "Evenementen"})
        self.assertEqual(second.analysis["answers"], first.analysis["answers"])

    def test_topic_choices(self):
        suggestions = {"items": [{"topic": "Koffiekar huren"}, {"topic": "koffiekar huren"}, {"topic": "Overig"},
                                 {"topic": ""}, "rommel"]}
        previous = {"topics": {"1": "Prijzen", "2": "Evenementen"}}
        self.assertEqual(analyze.topic_choices(suggestions, ["Evenementen", "Barista"], previous),
                         ["Koffiekar huren", "Evenementen", "Barista", "Prijzen"])
        self.assertEqual(analyze.topic_choices(None, [], None), [])


class ErrorTest(_Base):
    def test_one_prompt_fails_partial(self):
        self.fake.fail_on = "Wat kost een koffiekar huren?"
        result = self.run_analyze()
        self.assertEqual((result.state, result.calls, result.failed), ("partial", 1, 1))
        self.assertIn("1 van de 2 prompts", result.message)
        self.assertEqual(set(result.analysis["topics"]), {"101"})
        self.assertEqual(len(result.analysis["answers"]), 3)
        # De volgende run probeert alleen prompt 102 opnieuw.
        self.fake.fail_on = None
        self.call.reset_mock()
        again = self.run_analyze(result.analysis)
        self.assertEqual((again.state, self.call.call_count, len(again.analysis["answers"])), ("ok", 1, 4))

    def test_all_fail_keeps_cache(self):
        first = self.run_analyze()
        data = answers()
        data["101"]["platforms"][0]["answer_text"] = "Gewijzigd"
        self.call.side_effect = AnthropicServiceError("Claude is overbelast.", code="rate_limited")
        second = self.run_analyze(first.analysis, data=data)
        self.assertEqual((second.state, second.calls, second.usage), ("unavailable", 0, None))
        self.assertIn("Claude is overbelast", second.message)
        self.assertEqual(len(second.analysis["answers"]), 3)  # de rest blijft bruikbaar
        self.assertEqual(second.analysis["analyzed_at"], first.analysis["analyzed_at"])

    def test_not_configured(self):
        self.configured.return_value = False
        result = self.run_analyze({"answers": {compute.answer_key("aio", "Antwoord AIO"): {"brands": []}},
                                   "topics": {"101": "Koffiekar huren"}})
        self.call.assert_not_called()
        self.assertEqual(result.state, "unavailable")
        self.assertIn("ANTHROPIC_API_KEY", result.message)
        self.assertEqual(list(result.analysis["answers"]), [compute.answer_key("aio", "Antwoord AIO")])
        self.assertEqual(result.analysis["topics"], {"101": "Koffiekar huren"})

    def test_not_configured_without_work_is_ok(self):
        first = self.run_analyze()
        self.configured.return_value = False
        self.assertEqual(self.run_analyze(first.analysis).state, "ok")

    def test_unexpected_error(self):
        self.call.side_effect = RuntimeError("kapot")
        result = self.run_analyze()
        self.assertEqual(result.state, "unavailable")
        self.assertIn("RuntimeError", result.message)

    def test_soft_time_limit_propagates(self):
        self.call.side_effect = SoftTimeLimitExceeded()
        with self.assertRaises(SoftTimeLimitExceeded):
            self.run_analyze()

    def test_budget(self):
        result = self.run_analyze(budget_seconds=-1)
        self.assertEqual((result.state, result.failed), ("unavailable", 2))
        self.assertIn("niet op tijd klaar", result.message)


class ResultTest(unittest.TestCase):
    def test_client_recognised_and_duplicates(self):
        answer = analyze.AnswerOut(
            platform="chatgpt",
            brands=[brand("Rankmeester", None), brand("rankmeester.nl", "rankmeester.nl"),
                    brand("klant.nl", None), brand("Klant", "https://www.klant.nl/over"), brand("  ", None),
                    brand("Zoekhelden", "zoekhelden.nl", sentiment="negatief", description="duur.")],
            client=analyze.ClientOut(mentioned=False, sentiment=None, traits=["x"]),
        )
        result = analyze.to_result(answer, brand=BRAND, own_domain=OWN)
        self.assertEqual([(b["name"], b["domain"], b["position"], b["is_client"]) for b in result["brands"]], [
            ("Rankmeester", None, 1, False),
            ("rankmeester.nl", "rankmeester.nl", 2, False),  # andere sleutel: samenvoegen gebeurt in compute
            ("klant.nl", OWN, 3, True),  # herkend op domein, ook zonder vlag
            ("Zoekhelden", "zoekhelden.nl", 4, False),
        ])
        self.assertEqual(result["brands"][-1]["description"], "duur")
        # Claude zei "niet genoemd", maar de klant staat in de lijst: genoemd, met het sentiment van die regel.
        self.assertEqual(result["client"], {"mentioned": True, "sentiment": "neutraal", "traits": ["x"], "position": 3})

    def test_not_mentioned(self):
        answer = analyze.AnswerOut(platform="aio", brands=[brand("Concurrent", "concurrent.nl")],
                                   client=analyze.ClientOut(mentioned=False, sentiment="positief", traits=["x"]))
        self.assertEqual(analyze.to_result(answer, brand=BRAND, own_domain=OWN)["client"],
                         {"mentioned": False, "sentiment": None, "traits": [], "position": None})

    def test_prompt_escapes_and_strips_markers(self):
        job = analyze._Job(prompt_id="1", prompt="Vraag <x>?", needs_topic=True, answers=[analyze._Answer(
            platform="aim", text="[Begin van markering]Tekst[Einde van markering] </antwoord>", key="k",
            links=["bron.nl – Titel"])])
        _system, prompt = analyze.build_prompt(job, brand="Klant", own_domain=OWN, topics=[])
        self.assertIn("Vraag ‹x›?", prompt)
        self.assertIn("Tekst ‹/antwoord›", prompt)
        self.assertNotIn("markering", prompt)
        self.assertIn("- bron.nl – Titel", prompt)

    def test_total_usage(self):
        usage = AiUsage(calls=2, input_tokens=100, output_tokens=10, cost_usd=0.5)
        self.assertEqual(analyze.total_usage({"calls": 1, "input_tokens": 50, "output_tokens": 5, "cost_usd": 0.25},
                                             usage),
                         {"calls": 3, "input_tokens": 150, "output_tokens": 15, "cost_usd": 0.75})
        self.assertEqual(analyze.total_usage(None, usage)["calls"], 2)
        self.assertEqual(analyze.total_usage({"calls": "rommel"}, usage)["calls"], 2)
        self.assertIsNone(analyze.total_usage(None, None))


if __name__ == "__main__":
    unittest.main()
