"""Paginatype-indeling via Claude (`classify_with_llm`): structured output, blokken van 150,
stil falen en een begrensde aanroep. Er gebeurt nooit een echte modelaanroep: de client is nep.
"""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import anthropic
import httpx

from app.core.config import settings
from app.features.launch_checklist.services import geo_rebuild, page_types
from app.services.anthropic import client as claude_client

BASE = "https://www.klant.nl"


def _items(count: int, start: int = 0) -> list[dict]:
    return [{"id": i, "url": f"{BASE}/pagina-{i}/", "title": f"Pagina {i}", "h1": f"Kop {i}"}
            for i in range(start, start + count)]


def _response(pages: list[dict] | str) -> SimpleNamespace:
    text = pages if isinstance(pages, str) else json.dumps({"pages": pages})
    return SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        model="claude-test",
    )


def _labels_for(create_kwargs: dict, kind: str = "blog") -> list[dict]:
    """Elk id uit de opdracht krijgt `kind`."""
    lines = create_kwargs["messages"][0]["content"].splitlines()
    return [{"id": json.loads(line)["id"], "type": kind} for line in lines]


class ClassifyWithLlmTest(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.client_kwargs: list[dict] = []

        def make_client(**kwargs):
            self.client_kwargs.append(kwargs)
            return self.client

        for patcher in (
            patch.object(settings, "anthropic_api_key", "test-sleutel"),
            patch.object(claude_client, "_make_client", side_effect=make_client),
            patch("app.services.ai_models.resolve_model", return_value="claude-paginatypes"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def calls(self) -> list[dict]:
        return [call.kwargs for call in self.client.beta.messages.create.call_args_list]

    def test_labels_come_back_per_id(self):
        self.client.beta.messages.create.return_value = _response([
            {"id": "0", "type": "dienst"}, {"id": "1", "type": "landing"}, {"id": "2", "type": "overig"},
        ])
        out = page_types.classify_with_llm(_items(3), user_id="user-1")
        self.assertEqual(out, {"0": "dienst", "1": "landing", "2": "overig"})

        (kwargs,) = self.calls()
        self.assertEqual(kwargs["model"], "claude-paginatypes")
        self.assertEqual(kwargs["output_config"]["effort"], "low")
        self.assertEqual(kwargs["max_tokens"], page_types.LLM_MAX_TOKENS)
        self.assertEqual(kwargs["system"], page_types._LLM_INSTRUCTIONS)
        # Het schema dwingt de toegestane types af (enum).
        schema = kwargs["output_config"]["format"]["schema"]
        self.assertEqual(kwargs["output_config"]["format"]["type"], "json_schema")
        self.assertIn("pages", schema["properties"])
        self.assertIn('"enum"', json.dumps(schema))
        lines = kwargs["messages"][0]["content"].splitlines()
        self.assertEqual(json.loads(lines[0]), {"id": "0", "url": f"{BASE}/pagina-0/", "title": "Pagina 0",
                                                "h1": "Kop 0"})

    def test_user_id_is_optional(self):
        self.client.beta.messages.create.return_value = _response([{"id": "0", "type": "blog"}])
        self.assertEqual(page_types.classify_with_llm(_items(1)), {"0": "blog"})

    def test_chunks_of_150(self):
        self.client.beta.messages.create.side_effect = lambda **kw: _response(_labels_for(kw))
        out = page_types.classify_with_llm(_items(320), user_id="user-1")
        sizes = [len(kw["messages"][0]["content"].splitlines()) for kw in self.calls()]
        self.assertEqual(sizes, [150, 150, 20])
        self.assertEqual(len(out), 320)
        self.assertEqual(set(out.values()), {"blog"})

    def test_unknown_ids_are_ignored(self):
        self.client.beta.messages.create.return_value = _response([
            {"id": "0", "type": "blog"}, {"id": "99", "type": "dienst"},
        ])
        self.assertEqual(page_types.classify_with_llm(_items(2), user_id="u"), {"0": "blog"})

    def test_failed_chunk_is_skipped_silently(self):
        timeout = anthropic.APITimeoutError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        responses = iter([timeout, None])

        def create(**kwargs):
            outcome = next(responses)
            if isinstance(outcome, Exception):
                raise outcome
            return _response(_labels_for(kwargs, "vacature"))

        self.client.beta.messages.create.side_effect = create
        with self.assertLogs(page_types.logger, "WARNING") as logs:
            out = page_types.classify_with_llm(_items(200), user_id="u")
        self.assertEqual(len(out), 50)  # alleen het tweede blok (id 150-199)
        self.assertTrue(all(int(key) >= 150 for key in out))
        self.assertIn("timeout", "\n".join(logs.output))

    def test_invalid_output_gives_empty_result(self):
        for text in ('{"pages": [{"id": "0", "type": "webshop"}]}', "geen json", '{"pages": ['):
            self.client.beta.messages.create.reset_mock()
            self.client.beta.messages.create.return_value = _response(text)
            with self.assertLogs(page_types.logger, "WARNING"):
                self.assertEqual(page_types.classify_with_llm(_items(1), user_id="u"), {}, text)

    def test_truncated_or_refused_answer_gives_empty_result(self):
        for stop_reason in ("max_tokens", "refusal"):
            response = _response([{"id": "0", "type": "blog"}])
            response.stop_reason = stop_reason
            self.client.beta.messages.create.return_value = response
            with self.assertLogs(page_types.logger, "WARNING"):
                self.assertEqual(page_types.classify_with_llm(_items(1), user_id="u"), {}, stop_reason)

    def test_without_key_nothing_is_called(self):
        with patch.object(settings, "anthropic_api_key", ""), self.assertLogs(page_types.logger, "WARNING") as logs:
            self.assertEqual(page_types.classify_with_llm(_items(3), user_id="u"), {})
        self.client.beta.messages.create.assert_not_called()
        self.assertIn("not_configured", "\n".join(logs.output))

    def test_empty_input_makes_no_call(self):
        self.assertEqual(page_types.classify_with_llm([], user_id="u"), {})
        self.assertEqual(self.client_kwargs, [])

    def test_call_is_bounded(self):
        """Elke aanroep krijgt de grens van de livegang-scans, niet de SDK-standaard (~30 min)."""
        self.client.beta.messages.create.side_effect = lambda **kw: _response(_labels_for(kw))
        page_types.classify_with_llm(_items(151), user_id="u")
        expected = {"timeout": settings.launch_scan_ai_timeout_seconds,
                    "max_retries": settings.launch_scan_ai_max_retries}
        self.assertEqual(self.client_kwargs, [expected, expected])
        self.assertEqual(self.client.close.call_count, 2)

class RealClientBoundsTest(unittest.TestCase):
    def test_real_client_gets_the_bounds(self):
        """De echte client (zonder netwerk): `_make_client` zet timeout en max_retries door."""
        with patch.object(settings, "anthropic_api_key", "test-sleutel"):
            client = claude_client._make_client(timeout=settings.launch_scan_ai_timeout_seconds,
                                                max_retries=settings.launch_scan_ai_max_retries)
        try:
            self.assertEqual((client.timeout, client.max_retries),
                             (settings.launch_scan_ai_timeout_seconds, settings.launch_scan_ai_max_retries))
        finally:
            client.close()


class ApplyPageTypesTest(unittest.TestCase):
    """Met de bureausleutel is geen `user_id` meer nodig om onopgeloste pagina's aan Claude te geven."""

    def _page(self, path: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=path, url=BASE + path, path=path, title="Iets", h1=["Iets"], signals={}, jsonld=[],
            page_type=None, page_type_source=None, status_code=200, redirect_chain=None,
            content_type="text/html", indexable=True, final_url=None,
        )

    def test_llm_runs_without_user_id(self):
        pages = [self._page("/"), self._page("/iets-unieks/")]
        with patch.object(geo_rebuild, "load_overrides", return_value={}), \
                patch.object(geo_rebuild, "classify_with_llm", return_value={"0": "dienst"}) as classify:
            geo_rebuild.apply_page_types(None, pages, customer_id="c", base_url=BASE, user_id=None)
        classify.assert_called_once()
        self.assertEqual(classify.call_args.args[0][0]["url"], BASE + "/iets-unieks/")
        self.assertEqual((pages[1].page_type, pages[1].page_type_source), ("dienst", "ai"))

    def test_use_llm_false_still_skips(self):
        pages = [self._page("/"), self._page("/iets-unieks/")]
        with patch.object(geo_rebuild, "load_overrides", return_value={}), \
                patch.object(geo_rebuild, "classify_with_llm") as classify:
            geo_rebuild.apply_page_types(None, pages, customer_id="c", base_url=BASE, user_id=None, use_llm=False)
        classify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
