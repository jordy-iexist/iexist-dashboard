"""Fase 1, ronde 3: de resource-ronde (scripts, stylesheets, afbeeldingen) en de linkronde
(`link_redirects`, `canonical_target`).

Geen echte netwerkverzoeken (httpx.MockTransport).
"""
import asyncio
import unittest
from unittest.mock import patch

import httpx

from app.features.launch_checklist.services import inventory
from app.features.launch_checklist.services.inventory import CSS_MAX_BYTES, PageRecord, fill_from_html, run_inventory

HOME = "https://www.klant.nl/"
HTML = {"content-type": "text/html; charset=utf-8"}


def page(url, *, scripts=(), styles=(), images=(), links=(), canonical=None):
    rec = PageRecord(url=url, path="/", in_sitemap=True, status_code=200, final_url=url, final_status=200,
                     content_type="text/html")
    head = "".join(f'<link rel="stylesheet" href="{s}">' for s in styles)
    head += "".join(f'<script src="{s}"></script>' for s in scripts)
    if canonical:
        head += f'<link rel="canonical" href="{canonical}">'
    body = "".join(f'<img src="{s}" alt="">' for s in images) + "".join(f'<a href="{h}">x</a>' for h in links)
    fill_from_html(rec, f"<html><head>{head}</head><body><h1>Titel</h1>{body}</body></html>", "klant.nl")
    return rec


# --- resource-ronde ------------------------------------------------------------------------

def resource_handler(routes, calls):
    """routes: url → ("ok", headers) | ("redirect", doel) | (status,) | ("error",)."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append((request.method, url, request.headers.get("range"), request.headers.get("accept-encoding")))
        route = routes.get(url)
        if route is None:
            return httpx.Response(404, headers=HTML)
        if route[0] == "ok":
            return httpx.Response(200, headers=route[1])
        if route[0] == "redirect":
            return httpx.Response(301, headers={"location": route[1]})
        if route[0] == "error":
            raise httpx.ConnectError("geweigerd")
        return httpx.Response(route[0])

    return handler


def check(records, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await inventory._check_images(client, records, "klant.nl")

    with patch.object(inventory, "is_safe_external_url", return_value=True):
        return asyncio.run(go())


CSS = {"content-type": "text/css", "content-length": "2000"}
JS = {"content-type": "application/javascript"}
JPG = {"content-type": "image/jpeg", "content-length": "500"}


class ResourceRoundTest(unittest.TestCase):
    def test_broken_redirect_and_large_css(self):
        routes = {
            "https://www.klant.nl/ok.js": ("ok", JS),
            "https://www.klant.nl/kapot.js": (404,),
            "https://www.klant.nl/oud.css": ("redirect", "https://www.klant.nl/nieuw.css"),
            "https://www.klant.nl/nieuw.css": ("ok", CSS),
            "https://www.klant.nl/groot.css": ("ok", {"content-type": "text/css",
                                                      "content-length": str(CSS_MAX_BYTES + 1)}),
            "https://www.klant.nl/foto.jpg": ("ok", JPG),
        }
        calls = []
        rec = page(HOME, scripts=["/ok.js", "/kapot.js"], styles=["/oud.css", "/groot.css"],
                   images=["/foto.jpg", "/weg.jpg"])
        check([rec], resource_handler(routes, calls))
        self.assertEqual(rec.facts["resources"], {
            "checked": 6,
            "broken": [
                {"url": "https://www.klant.nl/kapot.js", "kind": "script", "status": 404, "final_url": None},
                {"url": "https://www.klant.nl/oud.css", "kind": "style", "status": 200,
                 "final_url": "https://www.klant.nl/nieuw.css"},
                {"url": "https://www.klant.nl/weg.jpg", "kind": "image", "status": 404, "final_url": None},
            ],
            "large_css": [{"url": "https://www.klant.nl/groot.css", "bytes": CSS_MAX_BYTES + 1}],
        })
        # Stylesheets ongecomprimeerd gemeten; scripts alleen een HEAD (ook zonder Content-Length).
        self.assertTrue(all(c[3] == "identity" for c in calls if c[1].endswith(".css")))
        self.assertEqual([c[0] for c in calls if c[1].endswith(".js")], ["HEAD", "HEAD"])
        # De afbeeldingsronde zelf blijft gelijk.
        self.assertEqual(rec.facts["large_images"], [])

    def test_image_status_comes_from_size_request(self):
        calls = []
        rec = page(HOME, images=["/weg.jpg"])
        check([rec], resource_handler({}, calls))
        self.assertEqual(calls, [("HEAD", "https://www.klant.nl/weg.jpg", None, calls[0][3])])
        self.assertEqual(rec.facts["resources"]["broken"],
                         [{"url": "https://www.klant.nl/weg.jpg", "kind": "image", "status": 404, "final_url": None}])

    def test_each_url_once_for_the_whole_scan(self):
        routes = {"https://www.klant.nl/a.js": ("ok", JS), "https://www.klant.nl/a.css": ("ok", CSS),
                  "https://www.klant.nl/a.jpg": ("ok", JPG)}
        calls = []
        pages = [page(f"https://www.klant.nl/p{i}/", scripts=["/a.js"], styles=["/a.css"], images=["/a.jpg"])
                 for i in range(5)]
        check(pages, resource_handler(routes, calls))
        self.assertEqual(sorted(c[1] for c in calls), sorted(routes))
        for rec in pages:
            self.assertEqual(rec.facts["resources"], {"checked": 3, "broken": [], "large_css": []})

    def test_stylesheet_without_length_gets_range_request(self):
        def handler(request):
            if request.method == "HEAD":
                return httpx.Response(200, headers={"content-type": "text/css"})
            return httpx.Response(206, headers={"content-type": "text/css",
                                                "content-range": f"bytes 0-0/{CSS_MAX_BYTES * 2}"})

        rec = page(HOME, styles=["/thema.css"])
        check([rec], handler)
        self.assertEqual(rec.facts["resources"]["large_css"],
                         [{"url": "https://www.klant.nl/thema.css", "bytes": CSS_MAX_BYTES * 2}])

    def test_network_error_has_no_status(self):
        rec = page(HOME, scripts=["/app.js"])
        check([rec], resource_handler({"https://www.klant.nl/app.js": ("error",)}, []))
        self.assertEqual(rec.facts["resources"]["broken"],
                         [{"url": "https://www.klant.nl/app.js", "kind": "script", "status": None, "final_url": None}])

    def test_external_hosts_skipped_cdn_not(self):
        calls = []
        routes = {"https://cdn.shopify.com/s/app.js": ("ok", JS)}
        rec = page(HOME, scripts=["https://www.googletagmanager.com/gtm.js", "https://cdn.shopify.com/s/app.js"])
        check([rec], resource_handler(routes, calls))
        self.assertEqual([c[1] for c in calls], ["https://cdn.shopify.com/s/app.js"])
        self.assertEqual(rec.facts["resources"], {"checked": 1, "broken": [], "large_css": []})

    def test_page_without_own_resources_is_empty_check(self):
        rec = page(HOME)
        check([rec], resource_handler({}, []))
        self.assertEqual(rec.facts["resources"], {"checked": 0, "broken": [], "large_css": []})

    def test_limit_on_scripts_and_stylesheets(self):
        calls = []
        routes = {f"https://www.klant.nl/{n}.js": ("ok", JS) for n in "abc"}
        first = page(HOME, scripts=["/a.js", "/b.js"])
        second = page("https://www.klant.nl/x/", scripts=["/c.js"])
        with patch.object(inventory, "MAX_RESOURCE_CHECKS", 2):
            unchecked, _ = check([first, second], resource_handler(routes, calls))
        self.assertEqual(len(calls), 2)
        self.assertEqual(first.facts["resources"]["checked"], 2)
        self.assertIsNone(second.facts["resources"])  # niets gecontroleerd
        self.assertEqual(unchecked, 0)  # de melding gaat alleen over afbeeldingen

    def test_failures_in_a_row_stop_the_whole_round(self):
        calls = []

        def handler(request):
            calls.append(str(request.url))
            raise httpx.ConnectError("geweigerd")

        rec = page(HOME, scripts=[f"/{i}.js" for i in range(6)], images=[f"/{i}.jpg" for i in range(6)])
        with patch.object(inventory, "IMAGE_CHECK_CONCURRENCY", 1):
            unchecked, reason = check([rec], handler)
        self.assertEqual(len(calls), 10)
        self.assertEqual((unchecked, reason), (2, "10 mislukte verzoeken op rij"))
        self.assertEqual(rec.facts["resources"]["checked"], 10)

    def test_non_html_record_gets_nothing(self):
        rec = PageRecord(url="https://www.klant.nl/a.pdf", path="/a.pdf", in_sitemap=True, final_status=200,
                         content_type="application/pdf")
        check([rec], resource_handler({}, []))
        self.assertEqual(rec.facts, {})


# --- linkronde ------------------------------------------------------------------------------

def redirect_record(url, target, status=301):
    return PageRecord(url=url, path="/", in_sitemap=True, status_code=status, final_url=target, final_status=200,
                      content_type="text/html",
                      redirect_chain=[{"url": url, "status": status, "location": target},
                                      {"url": target, "status": 200, "final": True}])


def link_check(records, handler, *, safe=True):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await inventory._check_broken_links(client, records)

    with patch.object(inventory, "is_safe_external_url", return_value=safe):
        asyncio.run(go())


def link_handler(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if url == "https://www.klant.nl/onbekend":
            return httpx.Response(302, headers={"location": "https://www.klant.nl/elders/"})
        if url == "http://www.klant.nl/diensten/":
            return httpx.Response(301, headers={"location": "https://www.klant.nl/diensten/"})
        if url == "https://www.klant.nl/kapot/":
            return httpx.Response(404)
        return httpx.Response(200, headers=HTML)

    return handler


class LinkRedirectsTest(unittest.TestCase):
    def test_known_redirects_variants_and_unknown_targets(self):
        home = page(HOME, links=["/oud/", "/diensten/", "http://www.klant.nl/diensten/", "/onbekend", "/kapot/"])
        records = [home, redirect_record("https://www.klant.nl/oud/", "https://www.klant.nl/nieuw/"),
                   page("https://www.klant.nl/diensten/")]
        calls = []
        link_check(records, link_handler(calls))
        self.assertEqual(home.facts["link_redirects"], [
            {"url": "https://www.klant.nl/oud/", "status": 301, "final_url": "https://www.klant.nl/nieuw/"},
            {"url": "https://www.klant.nl/onbekend", "status": 302, "final_url": "https://www.klant.nl/elders/"},
        ])
        # /oud/ en /diensten/ zijn al bekend: geen verzoek. De http-variant van /diensten/ deelt de
        # url_key met de gecrawlde pagina en staat daardoor niet in internal_targets.
        self.assertNotIn("https://www.klant.nl/oud/", calls)
        self.assertNotIn("https://www.klant.nl/diensten/", calls)
        self.assertEqual(home.broken_links, [{"url": "https://www.klant.nl/kapot/", "status": 404}])

    def test_variant_of_crawled_page_is_checked_once(self):
        home = page(HOME, links=["http://www.klant.nl/diensten/"])
        other = page("https://www.klant.nl/over/", links=["http://www.klant.nl/diensten/"])
        records = [home, other, page("https://www.klant.nl/diensten/")]
        calls = []
        link_check(records, link_handler(calls))
        self.assertEqual(calls.count("http://www.klant.nl/diensten/"), 1)
        expected = [{"url": "http://www.klant.nl/diensten/", "status": 301,
                     "final_url": "https://www.klant.nl/diensten/"}]
        self.assertEqual((home.facts["link_redirects"], other.facts["link_redirects"]), (expected, expected))
        # broken_links werkt op url_key, zoals voorheen.
        self.assertEqual(home.broken_links, [])

    def test_capped(self):
        links = [f"/oud-{i}/" for i in range(25)]
        home = page(HOME, links=links)
        records = [home] + [redirect_record(f"https://www.klant.nl/oud-{i}/", HOME) for i in range(25)]
        link_check(records, link_handler([]))
        self.assertEqual(len(home.facts["link_redirects"]), 20)

    def test_not_parsed_records_get_no_keys(self):
        rec = redirect_record("https://www.klant.nl/oud/", HOME)
        link_check([rec, page(HOME)], link_handler([]))
        self.assertNotIn("link_redirects", rec.facts)
        self.assertNotIn("canonical_target", rec.facts)


class CanonicalTargetTest(unittest.TestCase):
    def test_self_and_missing_canonical(self):
        own = page(HOME, canonical="https://www.klant.nl/")
        none = page("https://www.klant.nl/a/")
        calls = []
        link_check([own, none], link_handler(calls))
        self.assertIsNone(own.facts["canonical_target"])
        self.assertIsNone(none.facts["canonical_target"])
        self.assertEqual(calls, [])

    def test_crawled_target_needs_no_request(self):
        rec = page("https://www.klant.nl/a/?ref=x", canonical="/oud/")
        records = [rec, redirect_record("https://www.klant.nl/oud/", "https://www.klant.nl/nieuw/"),
                   page("https://www.klant.nl/b/", canonical="/nieuw/")]
        calls = []
        link_check(records, link_handler(calls))
        self.assertEqual(rec.facts["canonical_target"], {
            "url": "https://www.klant.nl/oud/", "status": 200, "final_url": "https://www.klant.nl/nieuw/"})
        # De eind-URL van een redirect telt ook als bekend.
        self.assertEqual(records[2].facts["canonical_target"],
                         {"url": "https://www.klant.nl/nieuw/", "status": 200, "final_url": None})
        self.assertEqual(calls, [])

    def test_unknown_target_gets_one_request(self):
        first = page("https://www.klant.nl/a/", canonical="/onbekend")
        second = page("https://www.klant.nl/b/", canonical="https://www.klant.nl/kapot/")
        third = page("https://www.klant.nl/c/", canonical="/onbekend")
        calls = []
        link_check([first, second, third], link_handler(calls))
        self.assertEqual(first.facts["canonical_target"], {
            "url": "https://www.klant.nl/onbekend", "status": 200, "final_url": "https://www.klant.nl/elders/"})
        self.assertEqual(second.facts["canonical_target"],
                         {"url": "https://www.klant.nl/kapot/", "status": 404, "final_url": None})
        self.assertEqual(calls.count("https://www.klant.nl/onbekend"), 1)

    def test_slash_variant_of_page_counts_as_other_url(self):
        rec = page("https://www.klant.nl/a/", canonical="https://www.klant.nl/a")
        link_check([rec], link_handler([]))
        self.assertEqual(rec.facts["canonical_target"]["url"], "https://www.klant.nl/a")

    def test_unsafe_target_has_no_status(self):
        rec = page("https://www.klant.nl/a/", canonical="/onbekend")
        calls = []
        link_check([rec], link_handler(calls), safe=False)
        self.assertEqual(rec.facts["canonical_target"],
                         {"url": "https://www.klant.nl/onbekend", "status": None, "final_url": None})
        self.assertEqual(calls, [])


# --- via run_inventory ----------------------------------------------------------------------

def site_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == HOME:
        return httpx.Response(200, headers=HTML, text=(
            '<html><head><link rel="stylesheet" href="/thema.css"><script src="/weg.js"></script>'
            '<link rel="canonical" href="https://www.klant.nl/"></head>'
            '<body><h1>Home</h1><a href="/oud/">oud</a></body></html>'))
    if url == "https://www.klant.nl/thema.css":
        return httpx.Response(200, headers=CSS)
    if url == "https://www.klant.nl/oud/":
        return httpx.Response(301, headers={"location": "https://www.klant.nl/"})
    return httpx.Response(404, headers=HTML, text="niet gevonden")


class RunInventoryRound3Test(unittest.TestCase):
    def run_inventory(self, check_images):
        def client(*_args, **_kwargs):
            return httpx.AsyncClient(transport=httpx.MockTransport(site_handler), follow_redirects=False)

        with patch.object(inventory, "_new_client", side_effect=client), \
                patch.object(inventory, "is_safe_external_url", return_value=True):
            return asyncio.run(run_inventory(
                seed_urls=[HOME], in_sitemap=True, follow_links=False, max_pages=5, concurrency=2,
                on_batch=lambda _batch: True, check_images=check_images,
            ))

    def test_round3_keys(self):
        home = self.run_inventory(True)[0]
        self.assertEqual(home.facts["resources"]["broken"],
                         [{"url": "https://www.klant.nl/weg.js", "kind": "script", "status": 404, "final_url": None}])
        self.assertEqual(home.facts["link_redirects"],
                         [{"url": "https://www.klant.nl/oud/", "status": 301, "final_url": "https://www.klant.nl/"}])
        self.assertIsNone(home.facts["canonical_target"])

    def test_resources_not_checked_without_image_round(self):
        home = self.run_inventory(False)[0]
        self.assertIsNone(home.facts["resources"])
        self.assertIn("link_redirects", home.facts)


if __name__ == "__main__":
    unittest.main()
