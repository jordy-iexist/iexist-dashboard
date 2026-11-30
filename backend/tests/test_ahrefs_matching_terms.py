"""Ahrefs-client: `matching_terms` en de veldkeuze van `top10_keywords` (Zoekwoordonderzoek).

httpx.MockTransport, zoals in test_ahrefs_client.py; geen netwerk.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.services.ahrefs import client as ahrefs
from app.services.ahrefs.client import AhrefsServiceError

SETTINGS = SimpleNamespace(
    ahrefs_api_key="test-key", ahrefs_request_timeout_seconds=5.0, ahrefs_country="nl"
)


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


class MatchingTermsTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(ahrefs, "settings", SETTINGS)
        patcher.start()
        self.addCleanup(patcher.stop)
        sleeper = patch.object(ahrefs.time, "sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_sends_params_and_reads_keywords(self):
        seen = {}
        row = {"keyword": "dakgoot vervangen", "volume": 400, "difficulty": 12,
               "intents": {"commercial": True, "local": False}, "parent_topic": "dakgoot"}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["path"] = request.url.path
            seen["params"] = dict(request.url.params)
            seen["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"keywords": [row, "geen rij"]},
                                  headers={"x-api-units-cost-total-actual": "480"})

        result = ahrefs.matching_terms([" dakgoot ", "dakgoot", "", "a, b"], limit=15, client=_client(handler))

        params = seen["params"]
        self.assertEqual((seen["method"], seen["path"], seen["auth"]),
                         ("GET", "/v3/keywords-explorer/matching-terms", "Bearer test-key"))
        self.assertEqual(params, {
            "select": "keyword,volume,difficulty,intents,parent_topic",
            "country": "nl",
            "keywords": "dakgoot",
            "limit": "15",
            "match_mode": "terms",
            "terms": "all",
        })
        self.assertNotIn("order_by", params)
        self.assertEqual((result.rows, result.units), ([row], 480))

    def test_custom_country_fields_and_mode(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["params"] = dict(request.url.params)
            return httpx.Response(200, json={"keywords": []})

        ahrefs.matching_terms(["dakgoot", "dakkapel"], country="be", limit=5, fields=("keyword", "volume"),
                              match_mode="phrase", terms="questions", client=_client(handler))
        params = seen["params"]
        self.assertEqual((params["country"], params["select"], params["keywords"], params["match_mode"],
                          params["terms"]), ("be", "keyword,volume", "dakgoot,dakkapel", "phrase", "questions"))

    def test_without_keywords_skips_request(self):
        def handler(request):
            raise AssertionError("geen request verwacht")

        result = ahrefs.matching_terms(["", "  ", "a,b"], limit=15, client=_client(handler))
        self.assertEqual((result.rows, result.units), ([], 0))

    def test_forbidden_raises(self):
        def handler(request):
            return httpx.Response(403, json={"error": "Insufficient units"})

        with self.assertRaises(AhrefsServiceError) as ctx:
            ahrefs.matching_terms(["dakgoot"], limit=15, client=_client(handler))
        self.assertEqual(ctx.exception.code, "forbidden")

    def test_top10_keywords_with_url_field(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["params"] = dict(request.url.params)
            return httpx.Response(200, json={"keywords": []})

        ahrefs.top10_keywords("klant.nl", limit=2, keywords=["dakgoot"], max_position=50,
                              fields=ahrefs.TOP10_KEYWORD_URL_FIELDS, client=_client(handler))
        self.assertEqual(seen["params"]["select"], "keyword,best_position,best_position_url")
        ahrefs.top10_keywords("klant.nl", limit=2, client=_client(handler))
        self.assertEqual(seen["params"]["select"], "keyword,best_position")


if __name__ == "__main__":
    unittest.main()
