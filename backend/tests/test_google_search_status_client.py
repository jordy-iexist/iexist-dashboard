"""Client voor de statusfeed van Google Search (services/google_search_status). Geen netwerk:
httpx.MockTransport."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.services.google_search_status import client as status
from app.services.google_search_status.client import GoogleSearchStatusError

SETTINGS = SimpleNamespace(google_updates_timeout_seconds=5.0)
INCIDENT = {"id": "abc", "service_name": "Ranking", "external_desc": "November 2026 core update", "updates": []}


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


class GoogleSearchStatusClientTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(status, "settings", SETTINGS)
        patcher.start()
        self.addCleanup(patcher.stop)
        sleeper = patch.object(status.time, "sleep")
        self.sleep = sleeper.start()
        self.addCleanup(sleeper.stop)

    def test_success_returns_incidents(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["url"] = str(request.url)
            seen["agent"] = request.headers.get("User-Agent")
            return httpx.Response(200, json=[INCIDENT, "rommel"])

        incidents = status.fetch_incidents(client=_client(handler))

        self.assertEqual(seen["method"], "GET")
        self.assertEqual(seen["url"], "https://status.search.google.com/incidents.json")
        self.assertEqual(seen["agent"], status.USER_AGENT)
        self.assertEqual(incidents, [INCIDENT])
        self.sleep.assert_not_called()

    def test_timeout(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("te traag", request=request)

        with self.assertRaises(GoogleSearchStatusError) as ctx:
            status.fetch_incidents(client=_client(handler))
        self.assertEqual(ctx.exception.code, "timeout")
        self.assertIn("niet op tijd", str(ctx.exception))

    def test_connection_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("weg", request=request)

        with self.assertRaises(GoogleSearchStatusError) as ctx:
            status.fetch_incidents(client=_client(handler))
        self.assertEqual(ctx.exception.code, "connection_error")

    def test_500_is_retried(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            if len(calls) == 1:
                return httpx.Response(500, text="oeps")
            return httpx.Response(200, json=[INCIDENT])

        self.assertEqual(status.fetch_incidents(client=_client(handler)), [INCIDENT])
        self.assertEqual(len(calls), 2)
        self.sleep.assert_called_once()

    def test_500_keeps_failing(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(503, text="oeps")

        with self.assertRaises(GoogleSearchStatusError) as ctx:
            status.fetch_incidents(client=_client(handler))
        self.assertEqual(ctx.exception.code, "http_error")
        self.assertIn("503", str(ctx.exception))
        self.assertEqual(len(calls), status.MAX_ATTEMPTS)

    def test_404_is_not_retried(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(404, text="weg")

        with self.assertRaises(GoogleSearchStatusError) as ctx:
            status.fetch_incidents(client=_client(handler))
        self.assertEqual(ctx.exception.code, "http_error")
        self.assertEqual(len(calls), 1)

    def test_not_json(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html>geen json</html>")

        with self.assertRaises(GoogleSearchStatusError) as ctx:
            status.fetch_incidents(client=_client(handler))
        self.assertEqual(ctx.exception.code, "invalid_response")

    def test_json_that_is_not_a_list(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"incidents": []})

        with self.assertRaises(GoogleSearchStatusError) as ctx:
            status.fetch_incidents(client=_client(handler))
        self.assertEqual(ctx.exception.code, "invalid_response")


if __name__ == "__main__":
    unittest.main()
