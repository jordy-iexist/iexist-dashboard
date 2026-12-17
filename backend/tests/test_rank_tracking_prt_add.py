"""Posities › zoekwoorden direct in ProRankTracker zetten (POST, kost termen; alleen na akkoord).

Twee delen:
- de PRT-client (`add_terms`, `add_url`, GET-helpers) tegen een `httpx.MockTransport`: vorm van het
  verzoek, `partial_success`, `error` bij HTTP 200, geen retries op een POST;
- de stroom via de router (in-memory SQLite) met een nep-`prt._request` (GET) en een nep-`prt._post`
  (legt vast, gaat nooit naar buiten).
"""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qsl

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerTrackedKeyword, CustomerWebsite
from app.db.session import get_db
from app.features.rank_tracking import router as router_module
from app.features.rank_tracking.router import router
from app.features.rank_tracking.services import prt_add, tracked
from app.services.proranktracker import client as prt
from app.services.proranktracker.client import ProRankTrackerServiceError

SETTINGS = SimpleNamespace(proranktracker_api_token="test-token", proranktracker_request_timeout_seconds=5.0)
USER = "user-1"
CID = "klant-1"
API = f"/api/customers/{CID}/positions"
NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)
URL_ID = 555


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok(data, result="success", **extra) -> httpx.Response:
    return httpx.Response(200, json={"result": result, "data": data, "error_message": None, **extra})


class ClientWriteTests(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(prt, "settings", SETTINGS), patch.object(prt.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def test_add_terms_sends_each_term_separately(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["method"] = request.method
            seen["path"] = request.url.path
            seen["token"] = request.headers.get("X-TOKEN")
            seen["type"] = request.headers.get("content-type")
            seen["form"] = parse_qsl(request.content.decode())
            return _ok({"id": URL_ID})

        envelope = prt.add_terms(URL_ID, ["seo bureau", "webdesign, harderwijk"], [18], mobile_device=["iphone"],
                                 lang=["nl"], location=["2528"], client=_client(handler))
        self.assertEqual((seen["method"], seen["path"], seen["token"]), ("POST", f"/v3/urls/{URL_ID}", "test-token"))
        self.assertIn("application/x-www-form-urlencoded", seen["type"])
        self.assertEqual(seen["form"], [
            ("terms[]", "seo bureau"), ("terms[]", "webdesign, harderwijk"), ("engine_ids[]", "18"),
            ("mobile_device[]", "iphone"), ("lang[]", "nl"), ("location[]", "2528"),
        ])
        self.assertEqual(envelope["result"], "success")

    def test_add_url_sends_url_and_terms(self):
        seen = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["path"] = request.url.path
            seen["form"] = parse_qsl(request.content.decode())
            return _ok({"id": 9})

        prt.add_url("https://klant.nl", ["a"], ["18"], client=_client(handler))
        self.assertEqual(seen["path"], "/v3/urls")
        self.assertEqual(seen["form"], [("url", "https://klant.nl"), ("terms[]", "a"), ("engine_ids[]", "18")])

    def test_partial_success_returns_envelope_with_details(self):
        handler = lambda r: _ok(None, "partial_success", error_details=["Term 'b' already exists"])  # noqa: E731
        envelope = prt.add_terms(1, ["a", "b"], [18], client=_client(handler))
        self.assertEqual(envelope["result"], "partial_success")
        self.assertEqual(envelope["error_details"], ["Term 'b' already exists"])

    def test_error_with_http_200_raises_with_details(self):
        def handler(request):
            return httpx.Response(200, json={"result": "error", "error_message": "Quota exceeded",
                                             "error_details": {"a": "no quota"}})

        with self.assertRaises(ProRankTrackerServiceError) as ctx:
            prt.add_terms(1, ["a"], [18], client=_client(handler))
        self.assertEqual(ctx.exception.code, "prt_error")
        self.assertIn("Quota exceeded", str(ctx.exception))
        self.assertEqual(ctx.exception.details, {"a": "no quota"})

    def test_errors_inside_success_raise_when_nothing_created(self):
        # Echt antwoord van PRT (2026-12-17) bij se_id 18 (Google.nl).
        handler = lambda r: httpx.Response(200, json={"result": "success", "data": {  # noqa: E731
            "errors": ["Only google.com is supported. Please retry or contact support. (18)"],
            "created_url_term_ids": [], "existing_url_term_ids": [], "reactivated_url_term_ids": []}})
        with self.assertRaises(ProRankTrackerServiceError) as ctx:
            prt.add_terms(1, ["a"], [18], client=_client(handler))
        self.assertEqual(ctx.exception.code, "prt_error")
        self.assertIn("Only google.com is supported", str(ctx.exception))

    def test_errors_inside_success_with_created_terms_become_partial(self):
        handler = lambda r: httpx.Response(200, json={"result": "success", "data": {  # noqa: E731
            "errors": ["Term b is invalid"], "created_url_term_ids": [5]}})
        envelope = prt.add_terms(1, ["a", "b"], [1], client=_client(handler))
        self.assertEqual(envelope["result"], "partial_success")
        self.assertEqual(envelope["error_details"], ["Term b is invalid"])

    def test_no_retry_on_post(self):
        calls = []

        def handler(request):
            calls.append(request.method)
            return httpx.Response(503)

        with self.assertRaises(ProRankTrackerServiceError) as ctx:
            prt.add_terms(1, ["a"], [18], client=_client(handler))
        self.assertEqual(calls, ["POST"])
        self.assertEqual(ctx.exception.code, "unknown_outcome")

        def timeout(request):
            calls.append("timeout")
            raise httpx.ReadTimeout("traag", request=request)

        with self.assertRaises(ProRankTrackerServiceError) as ctx:
            prt.add_url("https://klant.nl", ["a"], [18], client=_client(timeout))
        self.assertEqual(calls, ["POST", "timeout"])
        self.assertEqual(ctx.exception.code, "unknown_outcome")

    def test_bad_request_is_prt_error(self):
        handler = lambda r: httpx.Response(422, json={"result": "error", "error_message": "engine_ids required"})  # noqa: E731
        with self.assertRaises(ProRankTrackerServiceError) as ctx:
            prt.add_terms(1, ["a"], [18], client=_client(handler))
        self.assertEqual(ctx.exception.code, "prt_error")

    def test_requires_terms_and_engine(self):
        with self.assertRaises(ValueError):
            prt.add_terms(1, [], [18])
        with self.assertRaises(ValueError):
            prt.add_url("https://klant.nl", ["a"], [])

    def test_get_helpers(self):
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "GET")
            path = request.url.path
            if path == "/v3/util/engines":
                return _ok({"Google.com": "1", "YouTube": "270"})
            if path == "/v3/util/urls":
                return _ok([{"id": "7", "url": "http://klant.nl"}])
            if path == "/v3/util/uules":
                return _ok({"2528": "Netherlands"})
            if path == "/v3/urls/history/7":
                self.assertEqual(dict(request.url.params), {"from": "2026-01-01", "to": "2026-03-31"})
                return _ok({"id": "7", "terms": [{"name": "a", "rankhistory": []}]})
            raise AssertionError(path)

        http = _client(handler)
        self.assertEqual(prt.engines(client=http), {"Google.com": "1", "YouTube": "270"})
        self.assertEqual(prt.util_urls(client=http), [{"id": "7", "url": "http://klant.nl"}])
        self.assertEqual(prt.uules(client=http), {"2528": "Netherlands"})
        self.assertEqual(prt.url_history(7, "2026-01-01", "2026-03-31", client=http)[0]["name"], "a")


def term(name, term_id, *, url_id=URL_ID, se_id=18, uule="2528", lang="nl", engine="Google.nl",
         location="Netherlands", rank=5):
    return {"name": name, "rank": rank, "monthagorank": rank, "term_type": "organic", "is_ai_term": 0,
            "location": location, "engine": engine, "url_term_id": term_id, "url_id": url_id, "se_id": se_id,
            "uule_id": uule, "lang_raw": lang, "localmonthlysearches": 100}


class FlowTests(unittest.TestCase):
    """Router + services met nep-PRT. `self.url_terms` is wat PRT bij de URL heeft."""

    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            db.add(CustomerWebsite(id=CID, name=CID, base_url="https://www.klant.nl/", domain="klant.nl",
                                   created_by=USER, created_at=NOW, updated_at=NOW))
            db.commit()

        self.url_terms = [term("seo bureau", 11), term("website laten maken", 12),
                          term("seo agency", 13, se_id=1, uule="2840", lang="en", engine="Google.com",
                               location="United States")]
        self.in_prt = True
        self.util_urls = [{"id": str(URL_ID), "url": "http://klant.nl"}, {"id": "9", "url": "http://ander.nl"}]
        self.account = [term("x", 90, url_id=9), term("y", 91, url_id=9)]
        self.engines = {"Google.com": "1", "YouTube": "270"}
        self.quota = {"package_quota": 1000, "active_terms": 690, "remaining_terms": 310}
        self.gets = []
        self.posts = []
        self.post_result = None  # None = success; dict = envelope; Exception = raise
        self.next_term_id = 100

        def fake_request(path, *, params=None, client=None):
            self.gets.append(path)
            if path == "reports/overview":
                if params.get("bulk_urls") is None:
                    return {"url_terms": list(self.account) + (list(self.url_terms) if self.in_prt else [])}
                return {"url_terms": list(self.url_terms) if self.in_prt and params["bulk_urls"] == "klant.nl"
                        else []}
            if path == "user/quota":
                if self.quota is None:
                    raise ProRankTrackerServiceError("weg", code="timeout")
                return dict(self.quota)
            if path == f"urls/{URL_ID}":
                return {"id": URL_ID, "terms": list(self.url_terms)}
            if path == "util/urls":
                return list(self.util_urls)
            if path == "util/engines":
                return dict(self.engines)
            if path == "util/uules":
                return {"2528": "Netherlands", "2840": "United States"}
            raise AssertionError(f"Onverwachte PRT-aanroep: {path}")

        def fake_post(path, form, *, client=None):
            self.posts.append((path, form))
            if isinstance(self.post_result, Exception):
                raise self.post_result
            terms = [value for key, value in form if key == "terms[]"]
            if path == "urls":
                self.in_prt = True
                self.util_urls.append({"id": str(URL_ID), "url": dict(form)["url"]})
            failed = set(self.post_result.get("_fail", [])) if isinstance(self.post_result, dict) else set()
            mobile = ("mobile_device[]", "iphone") in form
            for name in terms:
                if name in failed:
                    continue
                self.next_term_id += 1
                self.url_terms.append(term(name, self.next_term_id, engine="Google.nl"))
                self.url_terms[-1]["_mobile"] = mobile
            if isinstance(self.post_result, dict):
                return {key: value for key, value in self.post_result.items() if key != "_fail"}
            return {"result": "success", "data": None}

        self.dfs_schedule = Mock(return_value=True)
        for p in (
            patch.object(prt, "_request", side_effect=fake_request),
            patch.object(prt, "_post", side_effect=fake_post),
            patch.object(prt, "is_configured", return_value=True),
            patch.object(tracked, "prt_add_supported", return_value=True),
            patch.object(router_module.worker, "schedule_dataforseo_check", self.dfs_schedule),
            patch.object(router_module.worker, "schedule_ahrefs_check", Mock(return_value=True)),
        ):
            p.start()
            self.addCleanup(p.stop)

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def body(self, keywords, approve=None, device="desktop"):
        return {"keywords": keywords, "location": "Nederland", "device": device, "tracker": "prt",
                "suggestion_ids": [], "approve_prt_terms": approve}

    def row(self, keyword, device="desktop"):
        with self.Session() as db:
            return db.query(CustomerTrackedKeyword).filter_by(keyword_key=keyword, device=device).filter(
                CustomerTrackedKeyword.status != "removed").one()

    def form(self, index=0):
        return self.posts[index][1]

    # --- akkoord en pakket ------------------------------------------------------------------

    def test_without_or_with_wrong_approval_no_post(self):
        for approve in (None, 0, 1, 3):
            response = self.client.post(f"{API}/keywords", json=self.body(["a", "b"], approve))
            self.assertEqual(response.status_code, 400, approve)
            self.assertIn("akkoord", response.json()["detail"])
        self.assertEqual(self.posts, [])
        self.assertNotIn(f"urls/{URL_ID}", self.gets)

    def test_quota_too_low_is_400_without_post(self):
        self.quota["remaining_terms"] = 1
        response = self.client.post(f"{API}/keywords", json=self.body(["a", "b"], 2))
        self.assertEqual(response.status_code, 400)
        self.assertIn("vol", response.json()["detail"])
        self.assertEqual(self.posts, [])

    def test_quota_unreadable_is_400_without_post(self):
        self.quota = None
        response = self.client.post(f"{API}/keywords", json=self.body(["a"], 1))
        self.assertEqual(response.status_code, 400)
        self.assertIn("pakket", response.json()["detail"])
        self.assertEqual(self.posts, [])

    def test_payloads_follow_flag(self):
        self.assertTrue(self.client.get(f"{API}/keywords").json()["prt_add_supported"])
        preview = self.client.post(f"{API}/keywords/preview", json=self.body(["a"])).json()
        self.assertTrue(preview["prt_add_supported"])
        self.assertIn("Direct in ProRankTracker gezet", preview["first_check"])
        self.assertEqual(self.posts, [])

    # --- toevoegen ---------------------------------------------------------------------------

    def test_add_takes_engine_location_and_language_from_existing_terms(self):
        response = self.client.post(f"{API}/keywords", json=self.body(["linkbuilding", "SEO tips"], 2))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["added"], data["failed"]), (["linkbuilding", "SEO tips"], []))
        self.assertEqual(len(self.posts), 1)
        path, form = self.posts[0]
        self.assertEqual(path, f"urls/{URL_ID}")
        # De Amerikaanse term op dezelfde URL telt niet mee; desktop stuurt geen mobile_device.
        # De API accepteert alleen Google.com: se_id 1 met UULE en taal van de bestaande NL-termen.
        self.assertEqual(form, [("terms[]", "linkbuilding"), ("terms[]", "SEO tips"), ("engine_ids[]", "1"),
                                ("lang[]", "nl"), ("location[]", "2528")])
        row = self.row("linkbuilding")
        self.assertEqual((row.tracker, row.status, row.prt_url_term_id, row.approved_by),
                         ("prt", "active", 101, USER))
        self.assertEqual(self.row("seo tips").prt_url_term_id, 102)
        # Bij de volgende lezing blijven ze active (geen dubbele rijen).
        listing = self.client.get(f"{API}/keywords").json()
        self.assertEqual(listing["pending"], 0)
        self.assertEqual(sorted(k["keyword"] for k in listing["keywords"] if k["location"] == "Nederland"),
                         ["SEO tips", "linkbuilding", "seo bureau", "website laten maken"])
        self.assertEqual(len(self.posts), 1)

    def test_mobile_sends_iphone_and_stays_mobile(self):
        response = self.client.post(f"{API}/keywords", json=self.body(["seo bureau"], 1, device="mobile"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(("mobile_device[]", "iphone"), self.form())
        mobile = self.row("seo bureau", "mobile")
        self.assertEqual(mobile.status, "active")
        # PRT geeft geen apparaat terug: de koppeling via url_term_id houdt de rij mobiel.
        listing = self.client.get(f"{API}/keywords").json()
        devices = sorted(k["device"] for k in listing["keywords"] if k["keyword"] == "seo bureau")
        self.assertEqual(devices, ["desktop", "mobile"])

    def test_partial_success_marks_only_the_named_term_failed(self):
        self.post_result = {"result": "partial_success", "data": None, "_fail": ["b"],
                            "error_details": ["Term \"b\" could not be added: duplicate"]}
        data = self.client.post(f"{API}/keywords", json=self.body(["a", "b"], 2)).json()
        self.assertEqual(data["added"], ["a"])
        self.assertEqual(len(data["failed"]), 1)
        self.assertEqual(data["failed"][0]["keyword"], "b")
        self.assertIn("duplicate", data["failed"][0]["error"])
        self.assertEqual(self.row("a").status, "active")
        failed = self.row("b")
        self.assertEqual((failed.status, failed.tracker), ("failed", "prt"))
        self.assertIn("duplicate", failed.last_error)

    def test_error_then_retry_needs_approval(self):
        self.post_result = ProRankTrackerServiceError("ProRankTracker-fout: Invalid engine", code="prt_error")
        data = self.client.post(f"{API}/keywords", json=self.body(["a"], 1)).json()
        self.assertEqual(data["added"], [])
        self.assertEqual(data["failed"][0]["keyword"], "a")
        row = self.row("a")
        self.assertEqual(row.status, "failed")

        self.post_result = None
        response = self.client.post(f"{API}/keywords/{row.id}/retry")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(f"{API}/keywords/{row.id}/retry", json={"approve_prt_terms": 2})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self.posts), 1)

        self.quota["remaining_terms"] = 0
        response = self.client.post(f"{API}/keywords/{row.id}/retry", json={"approve_prt_terms": 1})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self.posts), 1)

        self.quota["remaining_terms"] = 5
        response = self.client.post(f"{API}/keywords/{row.id}/retry", json={"approve_prt_terms": 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.posts), 2)
        item = next(k for k in response.json()["keywords"] if k["id"] == row.id)
        self.assertEqual((item["status"], item["last_error"]), ("active", None))

    def test_unknown_outcome_is_pending_and_retry_does_not_post(self):
        self.post_result = ProRankTrackerServiceError("Geen antwoord", code="unknown_outcome")
        data = self.client.post(f"{API}/keywords", json=self.body(["a"], 1)).json()
        self.assertEqual((data["added"], data["failed"]), (["a"], []))
        row = self.row("a")
        self.assertEqual(row.status, "pending")
        self.assertIn("Controleer", row.last_error)
        data = self.client.post(f"{API}/keywords/{row.id}/retry").json()
        self.assertEqual(next(k for k in data["keywords"] if k["id"] == row.id)["status"], "pending")
        self.assertEqual(len(self.posts), 1)
        # Zoals de Next-proxy het doorstuurt: lege body met Content-Type JSON.
        response = self.client.post(f"{API}/keywords/{row.id}/retry", content=b"",
                                    headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.posts), 1)

    def test_success_but_not_readable_yet_is_pending(self):
        self.post_result = {"result": "success", "data": None, "_fail": ["a"]}  # PRT toont het (nog) niet
        data = self.client.post(f"{API}/keywords", json=self.body(["a"], 1)).json()
        self.assertEqual(data["added"], ["a"])
        row = self.row("a")
        self.assertEqual(row.status, "pending")
        self.assertIn("aangenomen", row.last_error)
        # Verstuurd: Opnieuw leest alleen PRT opnieuw en post niet nog eens.
        self.client.post(f"{API}/keywords/{row.id}/retry", json={"approve_prt_terms": 1})
        self.assertEqual(len(self.posts), 1)

    def test_never_sent_pending_is_pushed_by_retry_with_approval(self):
        # Toegevoegd toen het toevoegen nog uit stond: in afwachting, nooit verstuurd.
        with patch.object(tracked, "prt_add_supported", return_value=False):
            self.client.post(f"{API}/keywords", json=self.body(["a"], 1))
        row = self.row("a")
        self.assertEqual((row.status, row.last_error, self.posts), ("pending", None, []))
        response = self.client.post(f"{API}/keywords/{row.id}/retry")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.posts, [])
        response = self.client.post(f"{API}/keywords/{row.id}/retry", json={"approve_prt_terms": 1})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.posts), 1)
        item = next(k for k in response.json()["keywords"] if k["id"] == row.id)
        self.assertEqual(item["status"], "active")

    def test_already_in_prt_is_not_posted_again(self):
        listing = self.client.get(f"{API}/keywords").json()
        kid = next(k["id"] for k in listing["keywords"] if k["keyword"] == "seo bureau")
        self.client.delete(f"{API}/keywords/{kid}")
        data = self.client.post(f"{API}/keywords", json=self.body(["seo bureau"], 1)).json()
        self.assertEqual(data["added"], ["seo bureau"])
        self.assertEqual(self.posts, [])
        self.assertEqual((self.row("seo bureau").status, self.row("seo bureau").prt_url_term_id), ("active", 11))

    def test_site_not_in_prt_uses_add_url_with_engine_from_account(self):
        self.in_prt = False
        self.util_urls = [{"id": "9", "url": "http://ander.nl"}]
        response = self.client.post(f"{API}/keywords", json=self.body(["a"], 1))
        self.assertEqual(response.status_code, 200, response.text)
        path, form = self.posts[0]
        self.assertEqual(path, "urls")
        # se_id van Google.com uit util/engines; UULE en taal uit de termen van het account.
        self.assertEqual(form, [("url", "https://www.klant.nl/"), ("terms[]", "a"), ("engine_ids[]", "1"),
                                ("lang[]", "nl"), ("location[]", "2528")])
        self.assertIn("util/engines", self.gets)
        row = self.row("a")
        self.assertEqual((row.status, row.prt_url_term_id), ("active", 101))

    def test_engine_falls_back_to_google_com_id_and_uules(self):
        self.in_prt = False
        self.util_urls = []
        self.account = []
        self.engines = {"YouTube": "270"}
        self.client.post(f"{API}/keywords", json=self.body(["a"], 1))
        form = dict(self.posts[0][1])
        self.assertEqual((form["engine_ids[]"], form["lang[]"], form["location[]"]), ("1", "nl", "2528"))

    def test_prt_error_in_success_envelope_marks_failed(self):
        self.post_result = ProRankTrackerServiceError(
            "ProRankTracker-fout: Only google.com is supported.", code="prt_error",
            details=["Only google.com is supported."])
        data = self.client.post(f"{API}/keywords", json=self.body(["a"], 1)).json()
        self.assertEqual([item["keyword"] for item in data["failed"]], ["a"])
        self.assertEqual(self.row("a").status, "failed")
        self.assertIn("google.com", self.row("a").last_error)

    def test_url_in_prt_without_organic_terms_uses_add_terms(self):
        self.in_prt = False  # geen organische rijen bij de host, maar de URL staat wel in util/urls
        self.url_terms = []
        self.client.post(f"{API}/keywords", json=self.body(["a"], 1))
        self.assertEqual(self.posts[0][0], f"urls/{URL_ID}")
        self.assertEqual(dict(self.posts[0][1])["engine_ids[]"], "1")


class ErrorsByTermTests(unittest.TestCase):
    def test_shapes(self):
        keywords = ["seo", "seo bureau", "b"]
        self.assertEqual(prt_add.errors_by_term(["Term 'SEO bureau' exists"], keywords),
                         {"seo bureau": "Term 'SEO bureau' exists"})
        self.assertEqual(prt_add.errors_by_term({"seo": "limit"}, keywords), {"seo": "seo: limit"})
        self.assertEqual(prt_add.errors_by_term(None, keywords), {})
        self.assertEqual(prt_add.errors_by_term("iets anders", keywords), {})


if __name__ == "__main__":
    unittest.main()
