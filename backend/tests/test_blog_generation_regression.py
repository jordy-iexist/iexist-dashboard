import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.features.blogs.schemas import BlogGenerationSettingsUpdateRequest
from app.features.blogs.services.generation.claude import (
    DEFAULT_BLOG_MAX_OUTPUT_TOKENS,
    MIN_BLOG_MAX_OUTPUT_TOKENS,
    SYSTEM_PROMPT,
    generate_blog,
)
from app.services.anthropic import TextResult

GENERATION = "app.features.blogs.services.generation.claude"


def _result(text: str, *, incomplete_reason: str | None = None) -> TextResult:
    return TextResult(
        text=text,
        stop_reason="max_tokens" if incomplete_reason == "max_output_tokens" else "end_turn",
        incomplete_reason=incomplete_reason,
        usage={"input_tokens": 10, "output_tokens": 20},
        model="claude-sonnet-5-5",
    )


class BlogGenerationRegressionTests(unittest.TestCase):
    def _generate(self, result: TextResult, **kwargs):
        with patch(f"{GENERATION}.resolve_model", return_value="claude-test-model") as resolve, patch(
            f"{GENERATION}.create_text", return_value=result
        ) as create_text:
            text = generate_blog("Schrijf een blog", **kwargs)
        resolve.assert_called_once_with("blog_text")
        return text, create_text.call_args.kwargs

    def test_generate_blog_uses_claude_defaults(self):
        text, kwargs = self._generate(_result("  # Blog\n\nInhoud  "))

        self.assertEqual(text, "# Blog\n\nInhoud")
        self.assertEqual(kwargs["model"], "claude-test-model")
        self.assertEqual(kwargs["system"], SYSTEM_PROMPT)
        self.assertEqual(kwargs["prompt"], "Schrijf een blog")
        self.assertEqual(kwargs["effort"], "medium")
        self.assertEqual(kwargs["max_tokens"], DEFAULT_BLOG_MAX_OUTPUT_TOKENS)
        self.assertEqual(DEFAULT_BLOG_MAX_OUTPUT_TOKENS, 16000)
        self.assertTrue(kwargs["stream"])

    def test_generate_blog_uses_user_settings_with_minimum_tokens(self):
        _, kwargs = self._generate(
            _result("# Blog"),
            system_prompt="Eigen prompt",
            reasoning_effort="high",
            max_output_tokens=4000,
        )

        self.assertEqual(kwargs["system"], "Eigen prompt")
        self.assertEqual(kwargs["effort"], "high")
        # De denkruimte telt mee: nooit onder de ondergrens.
        self.assertEqual(kwargs["max_tokens"], MIN_BLOG_MAX_OUTPUT_TOKENS)

    def test_generate_blog_keeps_higher_user_max_tokens(self):
        _, kwargs = self._generate(_result("# Blog"), max_output_tokens=24000)
        self.assertEqual(kwargs["max_tokens"], 24000)

    def test_generate_blog_ignores_unknown_reasoning_effort(self):
        _, kwargs = self._generate(_result("# Blog"), reasoning_effort="minimal")
        self.assertEqual(kwargs["effort"], "medium")

    def test_truncated_blog_is_kept_and_logged(self):
        with self.assertLogs(GENERATION, level="WARNING") as logs:
            text, _ = self._generate(_result("# Blog\n\nHalf", incomplete_reason="max_output_tokens"))
        self.assertEqual(text, "# Blog\n\nHalf")
        self.assertIn("max_output_tokens", logs.output[0])

    def test_empty_blog_raises(self):
        with self.assertRaisesRegex(ValueError, "geen blogtekst"):
            self._generate(_result("", incomplete_reason="content_filter"))


class BlogGenerationSettingsSchemaTests(unittest.TestCase):
    def test_reasoning_effort_is_validated(self):
        self.assertEqual(BlogGenerationSettingsUpdateRequest(reasoning_effort="LOW").reasoning_effort, "low")
        self.assertIsNone(BlogGenerationSettingsUpdateRequest(reasoning_effort="").reasoning_effort)
        with self.assertRaises(ValidationError):
            BlogGenerationSettingsUpdateRequest(reasoning_effort="minimal")

    def test_model_field_is_gone(self):
        # Het model staat bureaubreed op Instellingen › Bureau › AI-modellen.
        request = BlogGenerationSettingsUpdateRequest(model="gpt-6-luna")
        self.assertNotIn("model", request.model_dump())


if __name__ == "__main__":
    unittest.main()
