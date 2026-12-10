"""De livegang-agents: model uit het modelregister, genoeg max_tokens voor thinking en een
uitvoerschema dat Claude structured outputs accepteert. Geen modelaanroepen."""
import unittest
from unittest.mock import patch

import anthropic

from app.agents import AGENTS
from app.agents.base import MIN_MAX_TOKENS
from app.agents.content_common import suggestion_schema

# Agent → sleutel in `app.services.ai_models.FUNCTIONS`.
MODEL_KEYS = {
    "nulmeting": "launch_nulmeting",
    "geo": "launch_geo",
    "quarterly_report": "launch_quarterly",
    "content_gap": "launch_content_analysis",
    "content_links": "launch_content_analysis",
    "content_meta": "launch_content_analysis",
    "content_report": "launch_content_analysis",
    "content_text": "launch_content_analysis",
    "content_trust": "launch_content_analysis",
    "fix_prompt": "fix_prompt",
    "schema_markup": "schema_markup",
}


def _walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


class LaunchAgentsTest(unittest.TestCase):
    def build(self, name: str):
        module = AGENTS[name].__module__
        with patch(f"{module}.resolve_model", side_effect=lambda key: f"claude-{key}") as resolve:
            agent = AGENTS[name]()
        resolve.assert_called_once_with(MODEL_KEYS[name])
        return agent

    def test_every_agent_uses_its_model_key(self):
        self.assertEqual(set(MODEL_KEYS), set(AGENTS))
        for name, key in MODEL_KEYS.items():
            self.assertEqual(self.build(name).model, f"claude-{key}", name)

    def test_max_tokens_leave_room_for_thinking(self):
        for name in MODEL_KEYS:
            agent = self.build(name)
            self.assertGreaterEqual(agent.max_output_tokens, MIN_MAX_TOKENS, name)
            # Niet-streamend met een timeout van 300 s per aanroep: niet boven ~16k.
            self.assertLessEqual(agent.max_output_tokens, 16000, name)
            self.assertIn(agent.reasoning_effort, ("low", "medium", "high"), name)

    def test_output_schemas_are_valid_for_claude(self):
        schemas = {name: self.build(name).output_schema for name in MODEL_KEYS}
        schemas["suggestion_schema+extra"] = suggestion_schema(
            ["a", "b"], {"intent": {"type": "string", "enum": ["x", "y"]}}
        )
        for name, schema in schemas.items():
            if schema is None:
                continue
            transformed = anthropic.transform_schema(schema)
            for node in _walk(transformed):
                if node.get("type") == "object":
                    self.assertIs(node.get("additionalProperties"), False, name)
                    self.assertEqual(set(node.get("required") or []), set(node.get("properties") or {}), name)

    def test_prompts_are_model_neutral(self):
        for name in MODEL_KEYS:
            text = self.build(name).instructions.lower()
            for word in ("openai", "gpt-", "responses api", "function call"):
                self.assertNotIn(word, text, f"{name}: {word}")


if __name__ == "__main__":
    unittest.main()
