"""Metatitel en -omschrijving via Claude (`parse_structured`) met een nep-client."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.features.seo_meta.services import generator
from app.services.anthropic import AnthropicServiceError
from app.services.anthropic import client as anthropic_client


class _FakeMessages:
    def __init__(self, text: str, stop_reason: str = "end_turn"):
        self.text = text
        self.stop_reason = stop_reason
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="text", text=self.text)],
            usage=SimpleNamespace(input_tokens=100, output_tokens=40, iterations=None),
            model=kwargs["model"],
        )


def _fake_client(text: str, stop_reason: str = "end_turn"):
    messages = _FakeMessages(text, stop_reason)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def _generate(client, **overrides):
    kwargs = dict(
        title_max_chars=60,
        description_max_chars=155,
        page_url="https://voorbeeld.nl/diensten/stucwerk/",
        path="/diensten/stucwerk/",
        current_title="Stucwerk",
        current_description=None,
        h1="Glad stucwerk",
        content_excerpt="Wij stucen muren en plafonds.",
        client=client,
    )
    kwargs.update(overrides)
    return generator.generate_meta_suggestion(**kwargs)


class SeoMetaGeneratorTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(anthropic_client.settings, "anthropic_api_key", "sk-ant-test")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_structured_output_is_used(self):
        client, messages = _fake_client(
            json.dumps({"title": "Glad stucwerk laten doen", "description": "Strakke muren door een vakman."})
        )
        with patch.object(generator, "resolve_model", return_value="claude-test-model") as resolve:
            suggestion = _generate(client)

        resolve.assert_called_once_with("seo_meta")
        self.assertEqual(suggestion.title, "Glad stucwerk laten doen")
        self.assertEqual(suggestion.description, "Strakke muren door een vakman.")
        call = messages.calls[0]
        self.assertEqual(call["model"], "claude-test-model")
        self.assertEqual(call["max_tokens"], generator.SEO_META_MAX_TOKENS)
        self.assertEqual(call["output_config"]["effort"], "low")
        schema = call["output_config"]["format"]["schema"]
        self.assertEqual(set(schema["properties"]), {"title", "description"})
        self.assertIn("maximaal 60 tekens", call["messages"][0]["content"])

    def test_explicit_model_skips_resolve(self):
        client, messages = _fake_client(json.dumps({"title": "T", "description": "D"}))
        with patch.object(generator, "resolve_model") as resolve:
            _generate(client, model="claude-opus-5-5")
        resolve.assert_not_called()
        self.assertEqual(messages.calls[0]["model"], "claude-opus-5-5")

    def test_long_values_are_trimmed_on_word_boundary(self):
        long_title = "Glad stucwerk laten uitvoeren door een ervaren stukadoor in de regio Utrecht en omstreken"
        client, _ = _fake_client(json.dumps({"title": long_title, "description": "Kort."}))
        suggestion = _generate(client, model="claude-test-model")
        self.assertLessEqual(len(suggestion.title), 60)
        self.assertTrue(long_title.startswith(suggestion.title))
        self.assertFalse(suggestion.title.endswith(" "))

    def test_empty_values_fall_back_to_page_data(self):
        client, _ = _fake_client(json.dumps({"title": " ", "description": ""}))
        suggestion = _generate(client, model="claude-test-model")
        self.assertEqual(suggestion.title, "Stucwerk")
        self.assertEqual(suggestion.description, "Wij stucen muren en plafonds.")

    def test_invalid_output_raises(self):
        client, _ = _fake_client("geen json")
        with self.assertRaises(AnthropicServiceError) as ctx:
            _generate(client, model="claude-test-model")
        self.assertEqual(ctx.exception.code, "invalid_output")

    def test_missing_key_raises_not_configured(self):
        client, messages = _fake_client(json.dumps({"title": "T", "description": "D"}))
        with patch.object(anthropic_client.settings, "anthropic_api_key", ""):
            with self.assertRaises(AnthropicServiceError) as ctx:
                _generate(client, model="claude-test-model")
        self.assertEqual(ctx.exception.code, "not_configured")
        self.assertEqual(messages.calls, [])


if __name__ == "__main__":
    unittest.main()
