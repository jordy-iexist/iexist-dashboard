"""Fase 1: afbeeldingsronde van de inventaris (grote afbeeldingen) en `facts` per pagina.

Geen echte netwerkverzoeken (httpx.MockTransport).
"""
import asyncio
import unittest
from unittest.mock import patch

import httpx

from app.features.launch_checklist.services import inventory
from app.features.launch_checklist.services.inventory import (
    IMAGE_MAX_BYTES,
    PageRecord,
    fill_from_html,
    images_unchecked_warning,
    run_inventory,
)

HOME = "https://www.klant.nl/"
HTML = {"content-type": "text/html; charset=utf-8"}
BIG = IMAGE_MAX_BYTES + 1
SMALL = IMAGE_MAX_BYTES - 1


def image_handler(sizes, *, head_length=True, calls=None):
    """sizes: url → bytes. Zonder `head_length` geeft HEAD geen Content-Length (dan Range-GET)."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if calls is not None:
            calls.append((request.method, url, request.headers.get("range")))
        if url not in sizes:
            return httpx.Response(404, headers=HTML)
        size = sizes[url]
        if request.method == "HEAD":
            headers = {"content-type": "image/jpeg"}
            if head_length:
                headers["content-length"] = str(size)
            return httpx.Response(200, headers=headers)
        if request.headers.get("range") == "bytes=0-0":
            return httpx.Response(206, headers={"content-type": "image/jpeg", "content-range": f"bytes 0-0/{size}"},
                                  content=b"x")
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"x" * size)

    return handler


def page(url, images):
    rec = PageRecord(url=url, path="/", in_sitemap=True, status_code=200, final_url=url, final_status=200,
                     content_type="text/html")
    body = "".join(f'<img src="{src}" alt="">' for src in images)
    fill_from_html(rec, f"<html><body><h1>Titel</h1>{body}</body></html>", "klant.nl")
    return rec


def check(records, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await inventory._check_images(client, records, "klant.nl")

    with patch.object(inventory, "is_safe_external_url", return_value=True):
        return asyncio.run(go())


class FillFromHtmlFactsTest(unittest.TestCase):
    def test_facts_and_absolute_image_urls(self):
        rec = page("https://www.klant.nl/blog/", ["a.jpg?w=800", "/b.png#x", "https://cdn.shopify.com/c.jpg"])
        self.assertEqual((rec.facts["heading_levels"], rec.facts["placeholder_text"]), ([1], None))
        # Ronde 2 (zie test_page_facts): o.a. afbeeldingen met alt="" en zonder afmetingen.
        self.assertEqual((rec.facts["images_empty_alt"], rec.facts["images_no_dimensions"]), (3, 3))
        # Query blijft staan, fragment gaat eraf.
        self.assertEqual(rec.image_urls, ["https://www.klant.nl/blog/a.jpg?w=800", "https://www.klant.nl/b.png",
                                          "https://cdn.shopify.com/c.jpg"])

    def test_image_urls_are_not_stored(self):
        from app.features.launch_checklist.worker.launch_scan import _record_to_row

        rec = page(HOME, ["/a.jpg"])
        row = _record_to_row("scan-1", rec)
        self.assertEqual(row.facts, rec.facts)
        self.assertEqual((row.facts["heading_levels"], row.facts["placeholder_text"]), ([1], None))
        # De hoofdtekst zelf gaat niet mee, alleen de kengetallen.
        self.assertNotIn("main_text", row.facts)
        self.assertFalse(hasattr(row, "image_urls"))


class CheckImagesTest(unittest.TestCase):
    def test_above_and_below_limit(self):
        sizes = {"https://www.klant.nl/groot.jpg": BIG, "https://www.klant.nl/klein.jpg": SMALL,
                 "https://www.klant.nl/grootst.jpg": BIG * 3}
        first = page(HOME, ["/groot.jpg", "/klein.jpg", "/grootst.jpg"])
        second = page("https://www.klant.nl/b/", ["/klein.jpg", "/groot.jpg"])
        calls = []
        unchecked, _reason = check([first, second], image_handler(sizes, calls=calls))
        self.assertEqual(unchecked, 0)
        self.assertEqual(first.facts["large_images"], [
            {"url": "https://www.klant.nl/grootst.jpg", "bytes": BIG * 3},
            {"url": "https://www.klant.nl/groot.jpg", "bytes": BIG},
        ])
        self.assertEqual(second.facts["large_images"], [{"url": "https://www.klant.nl/groot.jpg", "bytes": BIG}])
        # Elke unieke afbeelding één keer, met een HEAD.
        self.assertEqual(sorted(c[1] for c in calls), sorted(sizes))
        self.assertTrue(all(c[0] == "HEAD" for c in calls))

    def test_missing_content_length_falls_back_to_range(self):
        calls = []
        rec = page(HOME, ["/groot.jpg"])
        check([rec], image_handler({"https://www.klant.nl/groot.jpg": BIG}, head_length=False, calls=calls))
        self.assertEqual(rec.facts["large_images"], [{"url": "https://www.klant.nl/groot.jpg", "bytes": BIG}])
        self.assertEqual([(c[0], c[2]) for c in calls], [("HEAD", None), ("GET", "bytes=0-0")])

    def test_head_not_allowed_falls_back_to_range(self):
        def handler(request):
            if request.method == "HEAD":
                return httpx.Response(405)
            return httpx.Response(206, headers={"content-type": "image/png", "content-range": f"bytes 0-0/{BIG}"})

        rec = page(HOME, ["/groot.png"])
        check([rec], handler)
        self.assertEqual(rec.facts["large_images"], [{"url": "https://www.klant.nl/groot.png", "bytes": BIG}])

    def test_unknown_size_is_not_reported(self):
        def handler(request):
            if request.method == "HEAD":
                return httpx.Response(200, headers={"content-type": "image/png"})
            return httpx.Response(206, headers={"content-type": "image/png", "content-range": "bytes 0-0/*"})

        rec = page(HOME, ["/onbekend.png"])
        unchecked, _ = check([rec], handler)
        self.assertEqual((rec.facts["large_images"], unchecked), ([], 0))

    def test_html_answer_is_not_an_image(self):
        def handler(request):
            return httpx.Response(200, headers={**HTML, "content-length": str(BIG)})

        rec = page(HOME, ["/weg.jpg"])
        check([rec], handler)
        self.assertEqual(rec.facts["large_images"], [])

    def test_external_hosts_are_skipped_cdns_are_not(self):
        calls = []
        sizes = {"https://cdn.shopify.com/s/files/a.jpg": BIG, "https://i0.wp.com/www.klant.nl/b.jpg": BIG,
                 "https://media.klant.nl/c.jpg": BIG, "https://badge.keurmerk.nl/d.png": BIG}
        rec = page(HOME, list(sizes))
        check([rec], image_handler(sizes, calls=calls))
        self.assertNotIn("https://badge.keurmerk.nl/d.png", [c[1] for c in calls])
        self.assertEqual({i["url"] for i in rec.facts["large_images"]}, set(sizes) - {"https://badge.keurmerk.nl/d.png"})

    def test_page_without_own_images_is_checked_and_empty(self):
        rec = page(HOME, ["https://badge.keurmerk.nl/d.png"])
        check([rec], image_handler({}))
        self.assertEqual(rec.facts["large_images"], [])

    def test_non_html_pages_get_no_facts(self):
        rec = PageRecord(url="https://www.klant.nl/a.pdf", path="/a.pdf", in_sitemap=True, final_status=200,
                         content_type="application/pdf")
        check([rec], image_handler({}))
        self.assertEqual(rec.facts, {})

    def test_limit_on_unique_images(self):
        sizes = {f"https://www.klant.nl/{i}.jpg": BIG for i in range(5)}
        first = page(HOME, ["/0.jpg", "/1.jpg"])
        second = page("https://www.klant.nl/b/", ["/2.jpg", "/3.jpg", "/4.jpg"])
        third = page("https://www.klant.nl/c/", ["/4.jpg"])
        with patch.object(inventory, "MAX_IMAGE_CHECKS", 3):
            unchecked, reason = check([first, second, third], image_handler(sizes))
        self.assertEqual((unchecked, reason), (2, "maximum van 3 bereikt"))
        self.assertEqual(len(first.facts["large_images"]), 2)
        # Gedeeltelijk gecontroleerd: wat gemeten is; niets gecontroleerd: None.
        self.assertEqual(second.facts["large_images"], [{"url": "https://www.klant.nl/2.jpg", "bytes": BIG}])
        self.assertIsNone(third.facts["large_images"])
        self.assertEqual(images_unchecked_warning(unchecked, reason),
                         "2 afbeeldingen zijn niet op grootte gecontroleerd (maximum van 3 bereikt).")

    def test_large_images_per_page_capped(self):
        sizes = {f"https://www.klant.nl/{i}.jpg": BIG + i for i in range(25)}
        rec = page(HOME, [f"/{i}.jpg" for i in range(25)])
        check([rec], image_handler(sizes))
        self.assertEqual(len(rec.facts["large_images"]), 20)
        self.assertEqual(rec.facts["large_images"][0]["bytes"], BIG + 24)

    def test_stops_after_failures_in_a_row(self):
        calls = []

        def handler(request):
            calls.append(str(request.url))
            raise httpx.ConnectError("geweigerd")

        rec = page(HOME, [f"/{i}.jpg" for i in range(15)])
        with patch.object(inventory, "IMAGE_CHECK_CONCURRENCY", 1):
            unchecked, reason = check([rec], handler)
        self.assertEqual(len(calls), 10)
        self.assertEqual((unchecked, reason), (5, "10 mislukte verzoeken op rij"))
        self.assertEqual(rec.facts["large_images"], [])

    def test_rate_limit_is_retried_once(self):
        state = {"n": 0}

        def handler(request):
            state["n"] += 1
            if state["n"] == 1:
                return httpx.Response(429)
            return httpx.Response(200, headers={"content-type": "image/jpeg", "content-length": str(BIG)})

        rec = page(HOME, ["/a.jpg"])
        with patch.object(inventory, "RATE_LIMIT_BACKOFF_SECONDS", 0):
            check([rec], handler)
        self.assertEqual(rec.facts["large_images"], [{"url": "https://www.klant.nl/a.jpg", "bytes": BIG}])


# --- via run_inventory ----------------------------------------------------------------

def site_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == HOME:
        return httpx.Response(200, headers=HTML, text='<html><body><h1>Home</h1><p>Lorem ipsum dolor</p>'
                                                      '<img data-src="/groot.jpg" src="data:,"></body></html>')
    if url == "https://www.klant.nl/groot.jpg":
        return httpx.Response(200, headers={"content-type": "image/jpeg", "content-length": str(BIG)})
    return httpx.Response(404, headers=HTML, text="niet gevonden")


class RunInventoryImagesTest(unittest.TestCase):
    def run_inventory(self, check_images, on_batch=lambda _batch: True):
        unchecked = []

        def client(*_args, **_kwargs):
            return httpx.AsyncClient(transport=httpx.MockTransport(site_handler), follow_redirects=False)

        with patch.object(inventory, "_new_client", side_effect=client), \
                patch.object(inventory, "is_safe_external_url", return_value=True):
            records = asyncio.run(run_inventory(
                seed_urls=[HOME], in_sitemap=True, follow_links=False, max_pages=5, concurrency=2,
                on_batch=on_batch, check_images=check_images,
                on_images_unchecked=lambda count, reason: unchecked.append((count, reason)),
            ))
        return records, unchecked

    def test_with_images(self):
        records, unchecked = self.run_inventory(True)
        self.assertEqual(records[0].facts["large_images"], [{"url": "https://www.klant.nl/groot.jpg", "bytes": BIG}])
        self.assertEqual(records[0].facts["heading_levels"], [1])
        self.assertEqual(records[0].facts["placeholder_text"], "Lorem ipsum dolor")
        self.assertEqual(unchecked, [])

    def test_without_images_by_default(self):
        records, _ = self.run_inventory(False)
        self.assertNotIn("large_images", records[0].facts)

    def test_skipped_when_inventory_stopped(self):
        records, _ = self.run_inventory(True, on_batch=lambda _batch: False)
        self.assertNotIn("large_images", records[0].facts)

    def test_limit_reported_to_worker(self):
        with patch.object(inventory, "MAX_IMAGE_CHECKS", 0):
            records, unchecked = self.run_inventory(True)
        self.assertEqual(unchecked, [(1, "maximum van 0 bereikt")])
        self.assertIsNone(records[0].facts["large_images"])


if __name__ == "__main__":
    unittest.main()
