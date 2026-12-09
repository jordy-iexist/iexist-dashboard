"""DataForSEO-client (app/services/dataforseo/client.py).

De parser wordt getest op een echt antwoord van `task_get/regular` (opgeslagen op 7-12-2026,
"online marketing bureau harderwijk", met `resolve_poisoned_results`): iExist staat daar op
`rank_group` 5 (`rank_absolute` 10, want AI Overview en lokaal pakket staan erboven). Alle
HTTP-verkeer gaat via httpx.MockTransport; er gaat niets naar DataForSEO.
"""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.services.dataforseo import client as dfs
from app.services.dataforseo.client import DataForSeoServiceError

FIXTURES = Path(__file__).parent / "fixtures" / "dataforseo"
SETTINGS = SimpleNamespace(dataforseo_login="login-code", dataforseo_password="geheim",
                           dataforseo_request_timeout_seconds=5.0)


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _envelope(tasks, status_code=20000):
    return {"version": "0.1", "status_code": status_code, "status_message": "Ok.", "tasks": tasks}


class _Base(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(dfs, "settings", SETTINGS), patch.object(dfs.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)


class OrganicTop10Tests(_Base):
    def test_fixture_gives_ten_results_with_iexist_on_position_5(self):
        payload = _fixture("task_get.json")
        result = dfs.get_task("x", client=_client(lambda request: httpx.Response(200, json=payload)))
        self.assertEqual(result.state, "ready")
        top = dfs.organic_top10(result.result)
        self.assertEqual(len(top.entries), 10)
        self.assertEqual(top.skipped, 0)
        self.assertEqual([e["position"] for e in top.entries], list(range(1, 11)))
        iexist = [e for e in top.entries if e["domain"] == "iexist.nl"]
        self.assertEqual(len(iexist), 1)
        self.assertEqual(iexist[0]["position"], 5)  # rank_group, niet rank_absolute (10)
        self.assertEqual(iexist[0]["url"], "https://www.iexist.nl/")
        self.assertTrue(iexist[0]["title"].startswith("iExist"))
        # domein zonder www. en in kleine letters
        self.assertIn("wauw.nl", [e["domain"] for e in top.entries])
        self.assertNotIn("www.wauw.nl", [e["domain"] for e in top.entries])

    def test_only_organic_items_and_skipped_urls_are_counted(self):
        result = {"items": [
            {"type": "ai_overview", "rank_group": 1, "rank_absolute": 1},
            {"type": "local_pack", "rank_group": 1, "rank_absolute": 2, "url": "https://maps.example/"},
            {"type": "organic", "rank_group": 2, "url": "https://WWW.Bureau-B.nl/seo/", "title": " SEO "},
            {"type": "organic", "rank_group": 1, "url": "https://bureau-a.nl/", "title": "A"},
            {"type": "organic", "rank_group": 3, "url": None, "title": "geen url"},
            {"type": "organic", "rank_group": 4, "url": "javascript:void(0)", "title": "geen http"},
            {"type": "organic", "rank_group": 11, "url": "https://te-diep.nl/", "title": "positie 11"},
            {"type": "people_also_ask", "rank_group": 1},
        ]}
        top = dfs.organic_top10(result)
        self.assertEqual([(e["position"], e["domain"]) for e in top.entries], [(1, "bureau-a.nl"), (2, "bureau-b.nl")])
        self.assertEqual(top.entries[1]["title"], "SEO")
        self.assertEqual(top.skipped, 2)

    def test_tracking_parameters_are_stripped_from_urls(self):
        # `srsltid` wisselt per zoekopdracht: dezelfde pagina moet dezelfde URL houden.
        result = {"items": [
            {"type": "organic", "rank_group": 1, "url": "https://imu.nl/?srsltid=AY6E963WjLjC"},
            {"type": "organic", "rank_group": 2, "url": "https://shop.nl/p?id=7&srsltid=abc&utm_source=x#top"},
            {"type": "organic", "rank_group": 3, "url": "https://bureau.nl/zoek?q=seo+bureau&page=2"},
            {"type": "organic", "rank_group": 4, "url": "https://bureau.nl/pad/"},
        ]}
        top = dfs.organic_top10(result)
        self.assertEqual([e["url"] for e in top.entries], [
            "https://imu.nl/",
            "https://shop.nl/p?id=7",
            "https://bureau.nl/zoek?q=seo+bureau&page=2",
            "https://bureau.nl/pad/",
        ])

    def test_empty_result(self):
        self.assertEqual(dfs.organic_top10(None).entries, [])
        self.assertEqual(dfs.organic_top10({"items": None}).entries, [])


class PostTasksTests(_Base):
    def test_body_has_required_settings_and_returns_ids_and_costs(self):
        seen = []

        def handler(request):
            body = json.loads(request.content)
            seen.append((request.method, request.url.path, body, request.headers.get("authorization")))
            tasks = [{"id": f"id-{i}", "status_code": 20100, "status_message": "Task Created.", "cost": 0.0012,
                      "data": {"keyword": item["keyword"]}} for i, item in enumerate(body)]
            tasks[1] = {"id": "bad", "status_code": 40501, "status_message": "Invalid Field", "cost": 0,
                        "data": {"keyword": body[1]["keyword"]}}
            return httpx.Response(200, json=_envelope(tasks))

        posted = dfs.post_tasks(["seo bureau", "webdesign", "sea"], tag="run-1", client=_client(handler))
        method, path, body, auth = seen[0]
        self.assertEqual((method, path), ("POST", "/v3/serp/google/organic/task_post"))
        self.assertTrue(auth.startswith("Basic "))
        self.assertEqual(body[0], {
            "keyword": "seo bureau", "location_code": 2528, "language_code": "nl", "se_domain": "google.nl",
            "device": "desktop", "depth": 10, "resolve_poisoned_results": True, "tag": "run-1",
        })
        self.assertEqual([p.task_id for p in posted], ["id-0", None, "id-2"])
        self.assertEqual(posted[0].cost, 0.0012)
        self.assertIn("Invalid Field", posted[1].error)

    def test_more_than_100_keywords_are_split(self):
        sizes = []

        def handler(request):
            body = json.loads(request.content)
            sizes.append(len(body))
            return httpx.Response(200, json=_envelope([
                {"id": f"{item['keyword']}", "status_code": 20100, "cost": 0.0012, "data": {"keyword": item["keyword"]}}
                for item in body
            ]))

        posted = dfs.post_tasks([f"zw {i}" for i in range(150)], tag="t", client=_client(handler))
        self.assertEqual(sizes, [100, 50])
        self.assertEqual(len(posted), 150)
        self.assertTrue(all(p.task_id == p.keyword for p in posted))


class GetTaskTests(_Base):
    def _get(self, task):
        return dfs.get_task("abc", client=_client(lambda request: httpx.Response(200, json=_envelope([task]))))

    def test_pending_statuses(self):
        self.assertEqual(self._get({"id": "abc", "status_code": 40601, "status_message": "Task Handed."}).state, "pending")
        self.assertEqual(self._get({"id": "abc", "status_code": 40602, "status_message": "Task In Queue."}).state,
                         "pending")

    def test_other_status_is_error(self):
        result = self._get({"id": "abc", "status_code": 40400, "status_message": "Not Found."})
        self.assertEqual(result.state, "error")
        self.assertIn("Not Found", result.error)

    def test_path(self):
        paths = []

        def handler(request):
            paths.append(request.url.path)
            return httpx.Response(200, json=_fixture("task_get.json"))

        dfs.get_task("12071523-3420", client=_client(handler))
        self.assertEqual(paths, ["/v3/serp/google/organic/task_get/regular/12071523-3420"])


class TasksReadyAndErrorsTests(_Base):
    def test_tasks_ready_fixture_is_empty(self):
        ready = dfs.tasks_ready(client=_client(lambda request: httpx.Response(200, json=_fixture("tasks_ready.json"))))
        self.assertEqual(ready, [])

    def test_tasks_ready_lists_ids(self):
        payload = _envelope([{"status_code": 20000, "result": [{"id": "a", "tag": "run-1"}, {"id": "b", "tag": "x"}]}])
        ready = dfs.tasks_ready(client=_client(lambda request: httpx.Response(200, json=payload)))
        self.assertEqual([r["id"] for r in ready], ["a", "b"])

    def test_not_configured(self):
        with patch.object(dfs, "settings", SimpleNamespace(dataforseo_login="", dataforseo_password="",
                                                          dataforseo_request_timeout_seconds=5.0)):
            self.assertFalse(dfs.is_configured())
            with self.assertRaises(DataForSeoServiceError) as ctx:
                dfs.get_task("x", client=_client(lambda request: httpx.Response(200, json={})))
        self.assertEqual(ctx.exception.code, "not_configured")

    def test_unauthorized(self):
        with self.assertRaises(DataForSeoServiceError) as ctx:
            dfs.get_task("x", client=_client(lambda request: httpx.Response(401, json={})))
        self.assertEqual(ctx.exception.code, "unauthorized")

    def test_top_level_error_status(self):
        payload = {"status_code": 40200, "status_message": "Payment Required.", "tasks": []}
        with self.assertRaises(DataForSeoServiceError) as ctx:
            dfs.get_task("x", client=_client(lambda request: httpx.Response(200, json=payload)))
        self.assertEqual(ctx.exception.code, "payment_required")

    def test_server_error_is_retried(self):
        calls = []

        def handler(request):
            calls.append(1)
            if len(calls) < 3:
                return httpx.Response(503)
            return httpx.Response(200, json=_fixture("task_get.json"))

        self.assertEqual(dfs.get_task("x", client=_client(handler)).state, "ready")
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
