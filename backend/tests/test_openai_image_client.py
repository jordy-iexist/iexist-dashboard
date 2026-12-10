"""OpenAI wordt alleen nog gebruikt voor de blogafbeelding, met de bureausleutel OPENAI_API_KEY."""
import base64
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from openai import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT

from app.features.blogs.services.generation import images
from app.services.openai import client as openai_client
from app.services.openai import OPENAI_NOT_CONFIGURED_MESSAGE, OpenAINotConfiguredError


class OpenAIImageClientTest(unittest.TestCase):
    def test_client_uses_bureau_key_with_sdk_defaults(self):
        with patch.object(openai_client.settings, "openai_api_key", "sk-test"):
            client = openai_client._build_openai_client()
        self.assertEqual(client.api_key, "sk-test")
        self.assertEqual((client.timeout, client.max_retries), (DEFAULT_TIMEOUT, DEFAULT_MAX_RETRIES))

    def test_missing_key_raises_clear_error(self):
        with patch.object(openai_client.settings, "openai_api_key", "  "):
            self.assertFalse(openai_client.is_openai_configured())
            with self.assertRaises(OpenAINotConfiguredError) as ctx:
                openai_client._build_openai_client()
        self.assertEqual(str(ctx.exception), OPENAI_NOT_CONFIGURED_MESSAGE)
        self.assertIn("OPENAI_API_KEY", OPENAI_NOT_CONFIGURED_MESSAGE)


class BlogImageGenerationTest(unittest.TestCase):
    def test_missing_key_skips_responses_fallback(self):
        with patch.object(images, "create_image", side_effect=OpenAINotConfiguredError()), patch.object(
            images, "create_image_response"
        ) as fallback:
            with self.assertRaises(OpenAINotConfiguredError):
                images.generate_blog_image("Een hero-afbeelding")
        fallback.assert_not_called()

    def test_images_api_is_primary(self):
        data = SimpleNamespace(b64_json=base64.b64encode(b"png").decode(), revised_prompt="rp", output_format="png")
        with patch.object(images, "create_image", return_value=SimpleNamespace(data=[data])) as create_image:
            image_bytes, mime_type, revised = images.generate_blog_image("prompt", size="1536x1024", model="gpt-image-x")
        self.assertEqual((image_bytes, mime_type, revised), (b"png", "image/png", "rp"))
        self.assertEqual(create_image.call_args.kwargs["model"], "gpt-image-x")
        self.assertEqual(create_image.call_args.kwargs["size"], "1536x1024")

    def test_falls_back_to_responses_image_generation(self):
        output = SimpleNamespace(
            type="image_generation_call",
            result=base64.b64encode(b"webp").decode(),
            output_format="webp",
            revised_prompt=None,
        )
        with patch.object(images, "create_image", side_effect=RuntimeError("images down")), patch.object(
            images, "create_image_response", return_value=SimpleNamespace(output=[output])
        ) as fallback:
            image_bytes, mime_type, _ = images.generate_blog_image("prompt", output_format="webp")
        self.assertEqual((image_bytes, mime_type), (b"webp", "image/webp"))
        self.assertEqual(fallback.call_args.kwargs["tool_choice"], {"type": "image_generation"})


if __name__ == "__main__":
    unittest.main()
