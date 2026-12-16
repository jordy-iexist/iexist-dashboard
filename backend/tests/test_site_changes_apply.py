"""Aanpassingen doorvoeren in WordPress (features/site_changes/services/apply.py).

Er gebeurt nooit een echte HTTP-aanvraag:
- de WordPress REST API (`wordpress_service._request`) en de Elementor MCP (`elementor_mcp._open_client`)
  gaan naar een `httpx.MockTransport` met een kleine nabootsing (`FakeSite`);
- de live pagina (`schema_markup.fetch_page`) is de HTML die die nabootsing op dat moment toont.
Database: SQLite in het geheugen.
"""
import html
import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.dependencies import require_user_id
from app.db.models import (
    Base,
    CustomerWebsite,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchScan,
    SiteChange,
    User,
    WordPressSite,
)
from app.db.session import get_db
from app.features.blogs.services.crypto_service import encrypt_secret
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.rankmath_schema import _WordPress
from app.features.launch_checklist.services.schema_markup import FetchedPage
from app.features.site_changes.router import router
from app.features.site_changes.services import apply as apply_service
from app.features.site_changes.services import elementor_mcp, rankmath_meta, wp_target
from app.features.site_changes.services.changes import APPROVED, DONE, apply_action
from app.features.site_changes.services.sources import collect_entries

NOW = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
BASE = "https://www.klant.nl"
URL = f"{BASE}/diensten/dakwerk/"
URL2 = f"{BASE}/diensten/goten/"
WP_REQUEST = "app.features.blogs.services.wordpress_service._request"
FETCH = "app.features.launch_checklist.services.schema_markup.fetch_page"
MCP_CLIENT = "app.features.site_changes.services.elementor_mcp._open_client"
ME = "user-1"
COLLEAGUE = "user-2"


class FakeSite:
    """WordPress met Rank Math en de Elementor MCP (V4), plus de live HTML."""

    def __init__(self):
        self.pages = {URL: 42, URL2: 43}
        self.titles = {URL: "Oude titel | Klant", URL2: "Goten | Klant"}
        self.descriptions = {URL: "Oude beschrijving.", URL2: "Goten beschrijving."}
        self.meta: dict[int, dict[str, str]] = {}
        self.live_reflects_meta = True
        self.rest_calls: list[tuple[str, str, dict | None]] = []
        self.rest_fail: dict[str, httpx.Response] = {}
        # Elementor: per post de elementen (id, widget, tekst) in documentvolgorde.
        self.version = 4
        self.mcp_enabled = True
        self.sse = False
        self.published: dict[int, list[list[str]]] = {
            42: [["h1", "e-heading", "Oude kop"], ["p1", "e-paragraph", "Oude alinea over dakwerk."],
                 ["p2", "e-paragraph", "Andere tekst."]],
            43: [["h9", "e-heading", "Goten"]],
        }
        self.autosave = {post: [list(e) for e in els] for post, els in self.published.items()}
        self.mcp_calls: list[tuple[str, dict]] = []
        self.fetches: list[str] = []

    # --- REST ---
    def handle_rest(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"].startswith("Basic "), "zonder Basic-auth"
        route = request.url.path.split("/wp-json/", 1)[1]
        body = json.loads(request.content) if request.content else None
        self.rest_calls.append((request.method, route, body))
        for prefix, response in self.rest_fail.items():
            if route.startswith(prefix):
                return response
        if request.method == "GET" and route == "":
            return httpx.Response(200, json={"namespaces": ["wp/v2", "rankmath/v1", "elementor/mcp"]})
        if request.method == "GET" and route == "wp/v2/users/me":
            return httpx.Response(200, json={"id": 1, "name": "dashboard"})
        if request.method == "GET" and route == "wp/v2/types":
            return httpx.Response(200, json={})
        if request.method == "GET" and route in {"wp/v2/pages", "wp/v2/posts"}:
            slug = (parse_qs(request.url.query.decode()).get("slug") or [""])[0]
            items = [{"id": pid, "link": link} for link, pid in self.pages.items()
                     if route == "wp/v2/pages" and link.rstrip("/").endswith("/" + slug)]
            return httpx.Response(200, json=items)
        if request.method == "POST" and route == "rankmath/v1/updateMeta":
            self.meta.setdefault(int(body["objectID"]), {}).update(body["meta"])
            return httpx.Response(200, json={"slug": True})
        return httpx.Response(404, json={"code": "rest_no_route", "message": "Geen route gevonden."})

    def request(self, method, url, *, headers=None, json_payload=None, raw_payload=None, follow_redirects=True):
        with httpx.Client(transport=httpx.MockTransport(self.handle_rest)) as client:
            return client.request(method, url, headers=headers, json=json_payload)

    def rest_writes(self):
        return [c for c in self.rest_calls if c[0] != "GET"]

    # --- MCP ---
    def _node(self, element, content):
        eid, widget, text = element
        if self.version == 3:
            node = {"id": eid, "elType": "widget", "widgetType": "heading" if widget == "e-heading" else "text-editor"}
            return {**node, "settings": {}} if content else node
        node = {"id": eid, "elType": "widget", "widgetType": widget}
        if content:
            node["settings"] = {elementor_mcp.TEXT_FIELDS[widget]: text}
        return node

    def _tree(self, post, content):
        kind = "section" if self.version == 3 else "e-flexbox"
        return [{"id": f"top{post}", "elType": kind,
                 "elements": [self._node(e, content) for e in self.autosave[post]]}]

    def _tool(self, name, args):
        short = name.removeprefix("elementor-")
        self.mcp_calls.append((short, args))
        post = int(args["post_id"])
        if short == "get-page-structure":
            return {"elements": self._tree(post, bool(args.get("include_content")))}
        if short == "manage-elements":
            for op in args["operations"]:
                for element in self.autosave[post]:
                    if element[0] == op["element_id"]:
                        element[2] = next(iter(op["settings"].values()))
            return {"success": True}
        if short == "publish-document":
            self.published[post] = [list(e) for e in self.autosave[post]]
            return {"success": True}
        if short == "create-preview-link":
            return {"url": f"{BASE}/?p={post}&preview=true", "edit_url": f"{BASE}/wp-admin/post.php?post={post}"}
        raise AssertionError(short)

    def handle_mcp(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"].startswith("Basic "), "zonder Basic-auth"
        assert request.url.path == "/wp-json/elementor/mcp/"
        if not self.mcp_enabled:
            return httpx.Response(404, json={"code": "rest_no_route", "message": "Geen route gevonden."})
        body = json.loads(request.content)
        method = body.get("method")
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "x"}},
                                  headers={"Mcp-Session-Id": "sessie-1"})
        assert request.headers.get("mcp-session-id") == "sessie-1", "zonder sessie"
        if method == "tools/list":
            names = ["get-page-structure", "manage-elements", "publish-document", "create-preview-link"]
            result = {"tools": [{"name": f"elementor-{n}"} for n in names]}
        elif method == "tools/call":
            data = self._tool(body["params"]["name"], body["params"]["arguments"])
            result = {"content": [{"type": "text", "text": json.dumps(data)}]}
        else:
            raise AssertionError(method)
        message = {"jsonrpc": "2.0", "id": body["id"], "result": result}
        if self.sse:
            return httpx.Response(200, text=f"event: message\ndata: {json.dumps(message)}\n\n",
                                  headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json=message)

    def mcp_client(self, url):
        return httpx.Client(transport=httpx.MockTransport(self.handle_mcp))

    def mcp_writes(self):
        return [c for c in self.mcp_calls if c[0] in {"manage-elements", "publish-document"}]

    # --- live ---
    def fetch(self, url: str) -> FetchedPage:
        clean = url.split("?", 1)[0]
        self.fetches.append(clean)
        post = self.pages[clean]
        meta = self.meta.get(post, {}) if self.live_reflects_meta else {}
        title = meta.get("rank_math_title") or self.titles[clean]
        description = meta.get("rank_math_description") or self.descriptions[clean]
        body = "".join(
            f"<h2>{text}</h2>" if widget == "e-heading" else f"<p>{text}</p>"
            for _, widget, text in self.published[post]
        )
        page = (f"<html lang=\"nl\"><head><title>{html.escape(title)}</title>"
                f"<meta name=\"description\" content=\"{html.escape(description)}\"></head>"
                f"<body><main>{body}</main></body></html>")
        return FetchedPage(html=page, final_url=clean, redirects=[], headers={"content-type": "text/html"})


class _Base(unittest.TestCase):
    site_owner = ME

    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        wp_target.clear_cache()
        self.addCleanup(wp_target.clear_cache)

        self.db.add(User(id=ME, email="ik@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW))
        self.db.add(User(id=COLLEAGUE, email="collega@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW))
        self.customer_id = str(uuid.uuid4())
        self.db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://klant.nl/",
                                    domain="klant.nl", created_by=ME, created_at=NOW, updated_at=NOW))
        self.site = WordPressSite(id=str(uuid.uuid4()), name="Klant WP", base_url=BASE, wp_login="admin",
                                  app_password_encrypted=encrypt_secret("abcd efgh"), is_active=True,
                                  created_by=self.site_owner, created_at=NOW, updated_at=NOW)
        self.db.add(self.site)
        self.scan = LaunchScan(
            id=str(uuid.uuid4()), customer_website_id=self.customer_id, phase=3, status="completed",
            base_url=f"{BASE}/", total_urls=0, inventoried_urls=0, failed_urls=0, max_pages=500,
            vitals_max_pages=0, vitals_total=0, vitals_measured=0, created_by=ME, created_at=NOW,
            updated_at=NOW, completed_at=NOW,
        )
        self.db.add(self.scan)
        self.pages = {}
        for url in (URL, URL2):
            page = LaunchContentPage(id=str(uuid.uuid4()), scan_id=self.scan.id, url=url,
                                     path=url.replace(BASE, ""), title="Pagina", created_at=NOW)
            self.db.add(page)
            self.pages[url] = page
        self.db.commit()

        self.fake = FakeSite()
        for target, effect in ((WP_REQUEST, self.fake.request), (FETCH, self.fake.fetch),
                               (MCP_CLIENT, self.fake.mcp_client)):
            p = patch(target, side_effect=effect)
            p.start()
            self.addCleanup(p.stop)

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.user = ME
        app.dependency_overrides[require_user_id] = lambda: self.user
        self.client = TestClient(app)
        self.base = f"/api/site-changes/customers/{self.customer_id}"

    # --- hulpjes ---
    def suggestion(self, item_key, current, proposed, url=URL):
        row = LaunchContentSuggestion(
            id=str(uuid.uuid4()), scan_id=self.scan.id, customer_website_id=self.customer_id,
            content_page_id=self.pages[url].id, item_key=item_key, agent="test", title=f"Test {item_key}",
            current_value=current, proposed_value=proposed, rationale="Beter.", status="open",
            created_at=NOW, updated_at=NOW,
        )
        self.db.add(row)
        self.db.commit()
        return row

    def approve(self, suggestion, value=None):
        _, entries = collect_entries(self.db, self.customer_id)
        entry = next(e for e in entries if e.source is not None
                     and e.source.source_ref.get("suggestion_id") == suggestion.id)
        apply_action(self.db, self.customer_id, entry, action="approve", user_id=ME, value=value)
        self.db.commit()
        return entry.key

    def ref(self, key):
        return {"source_kind": "content_suggestion", "source_key": key}

    def prepare(self, *keys, path="apply/prepare"):
        r = self.client.post(f"{self.base}/{path}", json={"items": [self.ref(k) for k in keys]})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def confirm(self, token, path="apply"):
        r = self.client.post(f"{self.base}/{path}", json={"confirm_token": token})
        self.assertEqual(r.status_code, 200, r.text)
        return {x["source_key"]: x for x in r.json()["results"]}

    def row(self, key) -> SiteChange:
        self.db.expire_all()
        return self.db.query(SiteChange).filter(SiteChange.source_key == key).one()

    def meta_pair(self, url=URL):
        title = self.suggestion("c3_meta_title", "Oude titel | Klant", "Nieuwe titel | Klant", url)
        desc = self.suggestion("c3_meta_description", "Oude beschrijving.", "Nieuwe beschrijving voor de pagina.", url)
        return self.approve(title), self.approve(desc)

    def heading(self):
        s = self.suggestion("c3_headings", "## Oude kop\nOude alinea over dakwerk.",
                            "## Nieuwe kop\nNieuwe alinea over **dakwerk**.")
        return self.approve(s)


class PrepareTest(_Base):
    def test_prepare_writes_nothing(self):
        title_key, desc_key = self.meta_pair()
        heading_key = self.heading()
        plan = self.prepare(title_key, desc_key, heading_key)
        items = {i["source_key"]: i for i in plan["items"]}
        self.assertTrue(plan["confirm_token"])
        self.assertTrue(all(i["can_apply"] for i in items.values()), items)
        self.assertEqual(items[title_key]["route"], "Rank Math · meta title")
        self.assertEqual(items[title_key]["target"], "rank_math_title")
        self.assertEqual(items[title_key]["live_value"], "Oude titel | Klant")
        self.assertEqual(items[title_key]["new_value"], "Nieuwe titel | Klant")
        self.assertEqual(items[title_key]["post_id"], 42)
        self.assertEqual(items[title_key]["site_name"], "Klant WP")
        self.assertIsNone(items[title_key]["shared_by"])
        self.assertEqual(items[heading_key]["route"], "Elementor · 2 elementen")
        self.assertEqual(items[heading_key]["target"], "e-heading h1, e-paragraph p1")
        self.assertEqual(items[heading_key]["live_value"], "Oude kop\nOude alinea over dakwerk.")
        # Alleen lezen: geen POST naar WordPress, geen mutaties via de MCP.
        self.assertEqual(self.fake.rest_writes(), [])
        self.assertEqual(self.fake.mcp_writes(), [])
        # Eén live fetch voor de pagina (twee meta-punten).
        self.assertEqual(self.fake.fetches, [URL])
        self.assertEqual(self.row(title_key).status, APPROVED)
        self.assertIsNone(self.row(title_key).applied_via)

    def test_bulk_over_pages_one_fetch_per_page(self):
        keys = list(self.meta_pair(URL)) + list(self.meta_pair(URL2))
        plan = self.prepare(*keys)
        self.assertEqual(len(plan["items"]), 4)
        self.assertEqual(sorted(self.fake.fetches), sorted([URL, URL2]))
        self.fake.fetches.clear()
        results = self.confirm(plan["confirm_token"])
        self.assertEqual({r["outcome"] for r in results.values()}, {"live_verified"})
        # Per pagina één updateMeta met beide sleutels.
        writes = self.fake.rest_writes()
        self.assertEqual(len(writes), 2)
        self.assertEqual({tuple(sorted(w[2]["meta"])) for w in writes},
                         {("rank_math_description", "rank_math_title")})
        # Per pagina: één controle vooraf (veranderd?) en één live controle achteraf.
        self.assertEqual(sorted(self.fake.fetches), sorted([URL, URL, URL2, URL2]))

    def test_too_many_items(self):
        r = self.client.post(f"{self.base}/apply/prepare",
                             json={"items": [self.ref(f"k{i}") for i in range(61)]})
        self.assertEqual(r.status_code, 422)

    def test_not_approved_and_not_automatic(self):
        open_one = self.suggestion("c3_meta_title", "Oud", "Nieuw")
        faq = self.suggestion("c3_faq", "", "## Veelgestelde vragen\nVraag?")
        faq_key = self.approve(faq)
        _, entries = collect_entries(self.db, self.customer_id)
        open_key = next(e.key for e in entries if e.source and e.source.source_ref.get("suggestion_id") == open_one.id)
        items = {i["source_key"]: i for i in self.prepare(open_key, faq_key)["items"]}
        self.assertFalse(items[open_key]["can_apply"])
        self.assertEqual(items[open_key]["reason"], apply_service.NOT_APPROVED)
        self.assertFalse(items[faq_key]["can_apply"])
        self.assertEqual(items[faq_key]["reason"], apply_service.NOT_AUTOMATIC)

    def test_post_not_found(self):
        title_key, _ = self.meta_pair()
        self.fake.pages = {URL2: 43}
        item = self.prepare(title_key)["items"][0]
        self.assertFalse(item["can_apply"])
        self.assertEqual(item["reason"], apply_service.PAGE_NOT_FOUND)

    def test_unauthorized(self):
        title_key, _ = self.meta_pair()
        self.fake.rest_fail["wp/v2/pages"] = httpx.Response(401, json={"message": "Onjuist wachtwoord."})
        item = self.prepare(title_key)["items"][0]
        self.assertFalse(item["can_apply"])
        self.assertIn("weigert de toegang", item["reason"])
        self.assertIn("Onjuist wachtwoord", item["reason"])

    def test_placeholders_blocked(self):
        s = self.suggestion("c3_meta_description", "Oud.", "Wij helpen [plaats] verder.")
        key = self.approve(s)
        item = self.prepare(key)["items"][0]
        self.assertFalse(item["can_apply"])
        self.assertEqual(item["reason"], elementor_mcp.PLACEHOLDERS)


class TokenTest(_Base):
    def setUp(self):
        super().setUp()
        self.title_key, _ = self.meta_pair()

    def _token(self, **override):
        claims = {"typ": apply_service.TOKEN_TYPE, "pur": "apply", "uid": ME, "cid": self.customer_id,
                  "iat": int(NOW.timestamp()), "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
                  "items": [{"k": self.title_key, "s": "content_suggestion", "h": "x", "ok": True}]}
        claims.update(override)
        return jwt.encode(claims, settings.jwt_secret_key, algorithm="HS256")

    def post(self, token):
        return self.client.post(f"{self.base}/apply", json={"confirm_token": token})

    def test_rejected_tokens(self):
        self.assertEqual(self.client.post(f"{self.base}/apply", json={}).status_code, 422)
        self.assertEqual(self.post("geen-token").status_code, 400)
        self.assertEqual(self.post(jwt.encode({"items": []}, "ander-geheim", algorithm="HS256")).status_code, 400)
        expired = self._token(exp=int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp()))
        self.assertEqual(self.post(expired).status_code, 410)
        self.assertEqual(self.post(self._token(uid=COLLEAGUE)).status_code, 403)
        self.assertEqual(self.post(self._token(cid="andere-klant")).status_code, 403)
        self.assertEqual(self.post(self._token(pur="publish")).status_code, 400)
        self.assertEqual(self.fake.rest_writes(), [])

    def test_token_of_other_user_from_prepare(self):
        plan = self.prepare(self.title_key)
        self.user = COLLEAGUE
        r = self.post(plan["confirm_token"])
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.fake.rest_writes(), [])

    def test_forged_hash_is_changed(self):
        result = self.confirm(self._token())[self.title_key]
        self.assertEqual(result["outcome"], "changed")
        self.assertEqual(result["message"], apply_service.CHANGED)
        self.assertEqual(self.fake.rest_writes(), [])


class MetaApplyTest(_Base):
    def test_apply_live_verified_and_revert(self):
        title_key, desc_key = self.meta_pair()
        results = self.confirm(self.prepare(title_key, desc_key)["confirm_token"])
        self.assertEqual(results[title_key]["outcome"], "live_verified")
        self.assertEqual(results[desc_key]["outcome"], "live_verified")
        self.assertEqual(self.fake.meta[42], {"rank_math_title": "Nieuwe titel | Klant",
                                              "rank_math_description": "Nieuwe beschrijving voor de pagina."})
        row = self.row(title_key)
        self.assertEqual(row.status, DONE)
        self.assertTrue(row.verified)
        self.assertEqual(row.applied_via, "rankmath")
        self.assertEqual(row.applied_by, ME)
        self.assertEqual(row.previous_value, "Oude titel | Klant")
        self.assertEqual(row.apply_detail["confirmed_by"], ME)
        self.assertEqual(row.apply_detail["post_id"], 42)
        self.assertEqual(row.apply_detail["site_id"], self.site.id)
        suggestion = self.db.get(LaunchContentSuggestion, row.source_ref["suggestion_id"])
        self.assertEqual(suggestion.status, "overgenomen")

        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        done = {i["key"]: i for i in page["done"]}
        self.assertEqual(done[title_key]["applied"]["via"], "rankmath")
        self.assertTrue(done[title_key]["applied"]["can_revert"])
        self.assertEqual(done[title_key]["applied"]["by"], "ik")

        # Terugdraaien: voorbereiden schrijft niets, bevestigen zet de oude tekst terug.
        writes = len(self.fake.rest_writes())
        plan = self.prepare(title_key, path="changes/revert/prepare")
        item = plan["items"][0]
        self.assertTrue(item["can_apply"], item)
        self.assertEqual(item["live_value"], "Nieuwe titel | Klant")
        self.assertEqual(item["new_value"], "Oude titel | Klant")
        self.assertEqual(len(self.fake.rest_writes()), writes)
        results = self.confirm(plan["confirm_token"], path="changes/revert")
        self.assertEqual(results[title_key]["outcome"], "reverted")
        self.assertEqual(self.fake.rest_writes()[-1][2]["meta"], {"rank_math_title": "Oude titel | Klant"})
        row = self.row(title_key)
        self.assertEqual(row.status, APPROVED)
        self.assertIsNone(row.verified)
        self.assertIsNone(row.applied_via)
        self.assertIsNone(row.previous_value)
        self.assertEqual(row.apply_detail["revert"]["restored"], "Oude titel | Klant")
        self.assertEqual(row.apply_detail["revert"]["by"], ME)

    def test_live_not_seen_stays_approved(self):
        title_key, _ = self.meta_pair()
        self.fake.live_reflects_meta = False
        results = self.confirm(self.prepare(title_key)["confirm_token"])
        self.assertEqual(results[title_key]["outcome"], "live_not_seen")
        self.assertIn("Rank Math heeft de tekst opgeslagen", results[title_key]["message"])
        row = self.row(title_key)
        self.assertEqual(row.status, APPROVED)
        self.assertFalse(row.verified)
        self.assertEqual(row.applied_via, "rankmath")

    def test_changed_live_text(self):
        title_key, _ = self.meta_pair()
        plan = self.prepare(title_key)
        self.fake.titles[URL] = "Iemand anders | Klant"
        result = self.confirm(plan["confirm_token"])[title_key]
        self.assertEqual(result["outcome"], "changed")
        self.assertEqual(self.fake.rest_writes(), [])

    def test_changed_approved_text(self):
        title = self.suggestion("c3_meta_title", "Oude titel | Klant", "Nieuwe titel | Klant")
        key = self.approve(title)
        plan = self.prepare(key)
        self.approve(title, value="Weer een andere titel | Klant")
        self.assertEqual(self.confirm(plan["confirm_token"])[key]["outcome"], "changed")
        self.assertEqual(self.fake.rest_writes(), [])

    def test_failure_is_recorded(self):
        title_key, _ = self.meta_pair()
        plan = self.prepare(title_key)
        self.fake.rest_fail["rankmath/v1/updateMeta"] = httpx.Response(500, json={"message": "Kapot."})
        result = self.confirm(plan["confirm_token"])[title_key]
        self.assertEqual(result["outcome"], "failed")
        row = self.row(title_key)
        self.assertIsNone(row.applied_via)
        self.assertIn("Kapot", row.apply_detail["error"])
        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        item = next(i for g in page["groups"] for i in g["items"] if i["key"] == title_key)
        self.assertIn("Kapot", item["applied"]["error"])

    def test_whitelist(self):
        wp = _WordPress(site_id="s", name="n", base_url=BASE, headers={"Authorization": "Basic eA=="})
        with self.assertRaises(rankmath_meta.MetaKeyNotAllowed):
            rankmath_meta.update_meta(wp, 42, {"rank_math_title": "x", "rank_math_robots": "noindex"})
        with self.assertRaises(rankmath_meta.MetaKeyNotAllowed):
            rankmath_meta.update_meta(wp, 42, {"_elementor_data": "[]"})
        self.assertEqual(self.fake.rest_calls, [])


class ElementorTest(_Base):
    def test_concept_preview_publish_and_revert(self):
        key = self.heading()
        plan = self.prepare(key)
        self.assertEqual(self.fake.mcp_writes(), [])
        result = self.confirm(plan["confirm_token"])[key]
        self.assertEqual(result["outcome"], "concept")
        # Concept: de autosave is aangepast, de live pagina niet.
        self.assertEqual(self.fake.autosave[42][0][2], "Nieuwe kop")
        self.assertEqual(self.fake.autosave[42][1][2], "Nieuwe alinea over <strong>dakwerk</strong>.")
        self.assertEqual(self.fake.published[42][0][2], "Oude kop")
        row = self.row(key)
        self.assertEqual(row.status, APPROVED)
        self.assertEqual(row.applied_via, "elementor")
        self.assertTrue(row.apply_detail["concept"])
        self.assertEqual(row.apply_detail["element_ids"], ["h1", "p1"])
        self.assertEqual(row.apply_detail["preview_url"], f"{BASE}/?p=42&preview=true")

        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        item = next(i for g in page["groups"] for i in g["items"] if i["key"] == key)
        self.assertEqual(item["apply"], {"mode": "elementor", "blocked_reason": None})
        self.assertTrue(item["applied"]["concept"])
        self.assertTrue(item["applied"]["can_revert"])
        self.assertEqual(page["wordpress"], {"connected": True, "site_name": "Klant WP", "shared_by": None,
                                             "rank_math": True, "elementor_v4": True, "problem": None})

        # Nogmaals voorbereiden: staat al als concept.
        self.assertEqual(self.prepare(key)["items"][0]["reason"], apply_service.ALREADY_CONCEPT)

        r = self.client.post(f"{self.base}/page/preview", json={"url": URL})
        self.assertEqual(r.json(), {"preview_url": f"{BASE}/?p=42&preview=true",
                                    "edit_url": f"{BASE}/wp-admin/post.php?post=42"})

        # Publiceren: voorbereiden (nu -> wordt) en bevestigen.
        r = self.client.post(f"{self.base}/page/publish/prepare", json={"url": URL})
        self.assertEqual(r.status_code, 200, r.text)
        plan = r.json()
        self.assertEqual(plan["items"][0]["live_value"], "Oude kop\nOude alinea over dakwerk.")
        self.assertTrue(plan["items"][0]["can_apply"])
        self.assertFalse(any(c[0] == "publish-document" for c in self.fake.mcp_calls))
        result = self.confirm(plan["confirm_token"], path="page/publish")[key]
        self.assertEqual(result["outcome"], "live_verified")
        self.assertEqual(self.fake.published[42][0][2], "Nieuwe kop")
        row = self.row(key)
        self.assertEqual(row.status, DONE)
        self.assertTrue(row.verified)
        self.assertFalse(row.apply_detail["concept"])

        # Terugdraaien: oude teksten terug en opnieuw publiceren.
        plan = self.prepare(key, path="changes/revert/prepare")
        self.assertTrue(plan["items"][0]["can_apply"], plan)
        self.assertEqual(plan["items"][0]["new_value"], "Oude kop\nOude alinea over dakwerk.")
        result = self.confirm(plan["confirm_token"], path="changes/revert")[key]
        self.assertEqual(result["outcome"], "reverted")
        self.assertEqual(self.fake.published[42][0][2], "Oude kop")
        self.assertEqual(self.fake.published[42][1][2], "Oude alinea over dakwerk.")
        row = self.row(key)
        self.assertEqual(row.status, APPROVED)
        self.assertIsNone(row.applied_via)

    def test_publish_refused_when_concept_edited(self):
        key = self.heading()
        self.confirm(self.prepare(key)["confirm_token"])
        plan = self.client.post(f"{self.base}/page/publish/prepare", json={"url": URL}).json()
        self.fake.autosave[42][0][2] = "Iemand typte iets anders"
        result = self.confirm(plan["confirm_token"], path="page/publish")[key]
        self.assertEqual(result["outcome"], "changed")
        self.assertFalse(any(c[0] == "publish-document" for c in self.fake.mcp_calls))

    def test_discard(self):
        key = self.heading()
        self.confirm(self.prepare(key)["confirm_token"])
        r = self.client.post(f"{self.base}/page/discard", json={"url": URL})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["results"][0]["outcome"], "discarded")
        self.assertEqual(self.fake.autosave[42][0][2], "Oude kop")
        self.assertFalse(any(c[0] == "publish-document" for c in self.fake.mcp_calls))
        row = self.row(key)
        self.assertIsNone(row.applied_via)
        self.assertEqual(row.status, APPROVED)
        self.assertIn("discarded", row.apply_detail)
        self.assertEqual(self.client.post(f"{self.base}/page/discard", json={"url": URL}).status_code, 404)

    def test_no_match_ambiguous_and_new_content(self):
        missing = self.approve(self.suggestion("c3_keywords", "Deze zin staat nergens.", "Nieuw."))
        self.fake.autosave[42].append(["p3", "e-paragraph", "Andere tekst."])
        double = self.approve(self.suggestion("c3_scannable", "Andere tekst.", "Betere tekst."))
        new = self.approve(self.suggestion("c3_eeat", "", "Een nieuwe alinea."))
        items = {i["source_key"]: i for i in self.prepare(missing, double, new)["items"]}
        self.assertEqual(items[missing]["reason"], elementor_mcp.NOT_FOUND)
        self.assertEqual(items[double]["reason"], elementor_mcp.AMBIGUOUS)
        self.assertEqual(items[new]["reason"], elementor_mcp.NEW_CONTENT)
        self.assertFalse(any(i["can_apply"] for i in items.values()))

    def test_single_paragraph_match_with_sse(self):
        self.fake.sse = True
        key = self.approve(self.suggestion("c3_scannable", "Andere tekst.", "Betere tekst.\n\nTweede alinea."))
        item = self.prepare(key)["items"][0]
        self.assertTrue(item["can_apply"], item)
        self.assertEqual(item["route"], "Elementor · tekst e-paragraph p2")
        self.confirm(self.prepare(key)["confirm_token"])
        self.assertEqual(self.fake.autosave[42][2][2], "Betere tekst.<br><br>Tweede alinea.")

    def test_v3_page(self):
        self.fake.version = 3
        key = self.heading()
        item = self.prepare(key)["items"][0]
        self.assertFalse(item["can_apply"])
        self.assertEqual(item["reason"], elementor_mcp.V3_PAGE)

    def test_site_without_mcp(self):
        self.fake.mcp_enabled = False
        key = self.heading()
        item = self.prepare(key)["items"][0]
        self.assertEqual(item["reason"], wp_target.NO_V4)
        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        self.assertFalse(page["wordpress"]["elementor_v4"])


class OverviewTest(_Base):
    def test_approved_count_and_approved_list(self):
        title_key, _ = self.meta_pair()
        heading_key = self.heading()
        self.suggestion("c3_meta_title", "Oud", "Nog open", URL2)
        pages = self.client.get(f"{self.base}/pages").json()
        self.assertEqual(pages["approved_count"], 3)
        self.assertEqual(pages["totals"]["approved"], 3)
        self.assertEqual(self.fake.rest_calls, [])  # /pages benadert de site niet

        approved = self.client.get(f"{self.base}/approved").json()
        self.assertEqual(approved["approved_count"], 3)
        self.assertEqual([p["url"] for p in approved["pages"]], [URL])
        modes = {i["key"]: i["apply"]["mode"] for i in approved["pages"][0]["items"]}
        self.assertEqual(modes[title_key], "rankmath")
        self.assertEqual(modes[heading_key], "elementor")
        self.assertTrue(approved["wordpress"]["connected"])

        self.confirm(self.prepare(heading_key)["confirm_token"])
        self.assertEqual(self.client.get(f"{self.base}/pages").json()["approved_count"], 2)


class SharedConnectionTest(_Base):
    site_owner = COLLEAGUE

    def test_colleague_connection_is_used(self):
        title_key, _ = self.meta_pair()
        item = self.prepare(title_key)["items"][0]
        self.assertTrue(item["can_apply"], item)
        self.assertEqual(item["shared_by"], "collega@iexist.nl")
        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        self.assertEqual(page["wordpress"]["shared_by"], "collega@iexist.nl")

    def test_own_connection_wins(self):
        self.meta_pair()
        own = WordPressSite(id=str(uuid.uuid4()), name="Eigen WP", base_url=BASE, wp_login="ik",
                            app_password_encrypted=encrypt_secret("x"), is_active=True, created_by=ME,
                            created_at=NOW, updated_at=NOW)
        self.db.add(own)
        self.db.commit()
        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        self.assertEqual(page["wordpress"]["site_name"], "Eigen WP")
        self.assertIsNone(page["wordpress"]["shared_by"])

    def test_no_connection(self):
        self.site.is_active = False
        self.db.commit()
        title_key, _ = self.meta_pair()
        item = self.prepare(title_key)["items"][0]
        self.assertFalse(item["can_apply"])
        self.assertEqual(item["reason"], wp_target.NO_SITE)
        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        self.assertFalse(page["wordpress"]["connected"])
        item = next(i for g in page["groups"] for i in g["items"] if i["key"] == title_key)
        self.assertEqual(item["apply"]["blocked_reason"], wp_target.NO_SITE)


class LoginRejectedTest(_Base):
    def _refuse_login(self):
        self.fake.rest_fail["wp/v2/users/me"] = httpx.Response(
            401, json={"code": "rest_not_logged_in", "message": "Je bent momenteel niet ingelogd."})

    def test_app_passwords_off_blocks_everything(self):
        # De index (openbaar) toont geen `authentication`: Application Passwords staan uit.
        self._refuse_login()
        title_key, _ = self.meta_pair()
        item = self.prepare(title_key)["items"][0]
        self.assertFalse(item["can_apply"])
        self.assertEqual(item["reason"], wp_target.APP_PASSWORDS_OFF)
        page = self.client.get(f"{self.base}/page", params={"url": URL}).json()
        self.assertEqual(page["wordpress"]["problem"], wp_target.APP_PASSWORDS_OFF)
        self.assertEqual(self.fake.rest_writes(), [])

    def test_wrong_password_with_app_passwords_on(self):
        self._refuse_login()
        original = self.fake.handle_rest

        def handle(request):
            if request.method == "GET" and request.url.path.endswith("/wp-json/"):
                return httpx.Response(200, json={"namespaces": ["wp/v2", "rankmath/v1"],
                                                 "authentication": {"application-passwords": {}}})
            return original(request)
        self.fake.handle_rest = handle
        title_key, _ = self.meta_pair()
        item = self.prepare(title_key)["items"][0]
        self.assertEqual(item["reason"], wp_target.LOGIN_REJECTED)


class McpParsingTest(unittest.TestCase):
    def test_sse_and_json(self):
        message = {"jsonrpc": "2.0", "id": 3, "result": {"ok": True}}
        sse = httpx.Response(200, text=f": ping\n\nevent: message\ndata: {json.dumps(message)}\n\n",
                             headers={"content-type": "text/event-stream"})
        self.assertEqual(elementor_mcp._messages(sse), [message])
        self.assertEqual(elementor_mcp._messages(httpx.Response(200, json=message)), [message])
        self.assertEqual(elementor_mcp._messages(httpx.Response(202)), [])

    def test_plain_and_units(self):
        self.assertEqual(elementor_mcp.norm("Hallo <strong>wereld</strong>&nbsp;!"), "hallo wereld !")
        units = elementor_mcp.units("## Kop\nTekst\n- een\n- twee\n\nSlot")
        self.assertEqual([(u.heading, u.is_list, u.lines) for u in units],
                         [(True, False, ["Kop"]), (False, False, ["Tekst"]), (False, True, ["een", "twee"]),
                          (False, False, ["Slot"])])
        self.assertTrue(elementor_mcp.has_placeholders("Bij [bedrijf] werken"))
        self.assertFalse(elementor_mcp.has_placeholders("Een [link](https://a.nl)"))


if __name__ == "__main__":
    unittest.main()
