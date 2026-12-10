"""Fase 1: de sleutels in `facts` die `fill_from_html` en `fetch_page` per pagina zetten.

Geen echte netwerkverzoeken (httpx.MockTransport).
"""
import asyncio
import unittest
from unittest.mock import patch

import httpx

from app.features.launch_checklist.services import inventory
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.inventory import PageRecord, fetch_page, fill_from_html, run_inventory

HOME = "https://www.klant.nl/"
HTML = {"content-type": "text/html; charset=utf-8"}

CONTRACT_KEYS = {
    "title_count", "title_in_body", "meta_description_count", "meta_description_in_body",
    "canonical_count", "canonicals", "header_canonical", "meta_refresh", "viewport", "twitter",
    "h1_alt_only", "h1_img_alt", "images_empty_alt", "images_long_alt_count", "images_long_alt",
    "images_no_dimensions", "nofollow_internal_count", "nofollow_internal", "blank_no_noopener_count",
    "blank_no_noopener", "insecure_forms", "dev_refs", "text_hash", "simhash", "flesch", "sentences",
    "dates", "headers", "lastmod",
}

BODY = " ".join(
    f"Wij reinigen dakgoten in regio {i} snel en veilig, met een vaste prijs per meter." for i in range(15)
)


def facts_of(html, url=HOME):
    rec = PageRecord(url=url, path="/", in_sitemap=True, status_code=200, final_url=url, final_status=200,
                     content_type="text/html")
    fill_from_html(rec, html, "klant.nl")
    return rec.facts


class ContractKeysTest(unittest.TestCase):
    def test_all_keys_present_with_empty_defaults(self):
        facts = facts_of("<html><body><p>Tekst</p></body></html>")
        self.assertLessEqual(CONTRACT_KEYS, set(facts))
        # Ronde 1 blijft.
        self.assertIn("heading_levels", facts)
        self.assertIn("placeholder_text", facts)
        self.assertEqual(facts["title_count"], 0)
        self.assertEqual(facts["canonicals"], [])
        self.assertEqual(facts["twitter"], {})
        self.assertEqual(facts["headers"], {})
        self.assertEqual(facts["dates"], {"published": None, "modified": None})
        self.assertEqual((facts["text_hash"], facts["simhash"], facts["flesch"], facts["sentences"]),
                         (None, None, None, 0))  # één los woord is geen zin
        self.assertEqual((facts["header_canonical"], facts["lastmod"]), (None, None))

    def test_main_text_metrics(self):
        facts = facts_of(f"<html><body><main><p>{BODY}</p></main></body></html>")
        self.assertEqual(len(facts["text_hash"]), 32)
        self.assertEqual(len(facts["simhash"]), 16)
        self.assertIsInstance(facts["flesch"], float)
        self.assertEqual(facts["sentences"], 15)


class LinkFactsTest(unittest.TestCase):
    def test_nofollow_internal(self):
        facts = facts_of("""<body>
<a href="/a/" rel="nofollow">a</a>
<a href="https://klant.nl/b/" rel="noopener nofollow">b</a>
<a href="/a/" rel="nofollow">a nog eens</a>
<a href="https://ext.nl/" rel="nofollow">extern</a>
<a href="/c/" rel="follow">c</a>
<a href="mailto:info@klant.nl" rel="nofollow">mail</a>
</body>""")
        self.assertEqual(facts["nofollow_internal_count"], 3)
        self.assertEqual(facts["nofollow_internal"], ["https://www.klant.nl/a/", "https://klant.nl/b/"])

    def test_target_blank_with_and_without_noopener(self):
        facts = facts_of("""<body>
<a href="https://ext.nl/1" target="_blank">extern zonder</a>
<a href="https://ext.nl/2" target="_BLANK" rel="nofollow">extern zonder, nofollow</a>
<a href="https://ext.nl/3" target="_blank" rel="noopener">extern met noopener</a>
<a href="https://ext.nl/4" target="_blank" rel="noreferrer">extern met noreferrer</a>
<a href="/intern/" target="_blank">intern zonder</a>
<a href="https://ext.nl/5" target="_self">ander target</a>
</body>""")
        self.assertEqual(facts["blank_no_noopener_count"], 2)
        self.assertEqual(facts["blank_no_noopener"], ["https://ext.nl/1", "https://ext.nl/2"])

    def test_examples_capped_count_is_not(self):
        links = "".join(f'<a href="https://ext{i}.nl/" target="_blank">x</a>' for i in range(14))
        facts = facts_of(f"<body>{links}</body>")
        self.assertEqual((facts["blank_no_noopener_count"], len(facts["blank_no_noopener"])), (14, 10))


class FormFactsTest(unittest.TestCase):
    def test_http_action_on_https_page(self):
        facts = facts_of("""<body>
<form action="http://www.klant.nl/verstuur"></form>
<form action="https://www.klant.nl/veilig"></form>
<form action="/relatief"></form>
<form></form>
<form action="http://www.klant.nl/verstuur"></form>
</body>""")
        self.assertEqual(facts["insecure_forms"], ["http://www.klant.nl/verstuur"])


class DevRefsTest(unittest.TestCase):
    def test_test_environments_only(self):
        facts = facts_of("""<head>
<link rel="stylesheet" href="https://staging.klant.nl/style.css">
<script src="http://localhost:8080/app.js"></script>
</head><body>
<a href="https://klant.wpengine.com/oud/">oud</a>
<img src="https://dev.klant.nl/foto.jpg" alt="">
<a href="https://demo.klant.nl/">demo (alleen 'mogelijk': telt niet)</a>
<a href="https://klant.nl/">eigen site</a>
<a href="https://www.google.nl/">extern</a>
<a href="/intern/">intern</a>
<a href="https://klant.myshopify.com/cart">winkelwagen op Shopify</a>
</body>""")
        self.assertEqual(facts["dev_refs"], [
            "https://klant.wpengine.com/oud/",
            "https://staging.klant.nl/style.css",
            "http://localhost:8080/app.js",
            "https://dev.klant.nl/foto.jpg",
        ])

    def test_page_on_test_host_does_not_flag_itself(self):
        facts = facts_of('<body><a href="/over/">over</a></body>', url="https://staging.klant.nl/")
        self.assertEqual(facts["dev_refs"], [])


class TextHashTest(unittest.TestCase):
    def page(self, menu):
        return f"""<html><body>
<header><nav><ul>{"".join(f'<li><a href="/{m}/">{m}</a></li>' for m in menu)}</ul></nav></header>
<main><h1>Dakgoot reinigen</h1><p>{BODY}</p></main>
<footer>Copyright 2026</footer></body></html>"""

    def test_same_hash_with_other_menu(self):
        a = facts_of(self.page(["Home", "Diensten", "Contact"]))
        b = facts_of(self.page(["Home", "Over ons", "Blog", "Vacatures"]))
        self.assertIsNotNone(a["text_hash"])
        self.assertEqual(a["text_hash"], b["text_hash"])
        self.assertEqual(a["simhash"], b["simhash"])


class DatesTest(unittest.TestCase):
    JSONLD = """<script type="application/ld+json">{"@graph": [{"@type": "WebPage",
"datePublished": "2025-05-01", "dateModified": "2025-06-01"}]}</script>"""

    def test_meta_before_jsonld(self):
        facts = facts_of(f"""<head><meta property="article:published_time" content="2025-01-01T08:00:00+00:00">
{self.JSONLD}</head><body><time datetime="2024-01-01">1 jan</time></body>""")
        self.assertEqual(facts["dates"], {"published": "2025-01-01T08:00:00+00:00", "modified": "2025-06-01"})

    def test_jsonld_graph(self):
        facts = facts_of(f"<head>{self.JSONLD}</head><body></body>")
        self.assertEqual(facts["dates"], {"published": "2025-05-01", "modified": "2025-06-01"})

    def test_time_only_for_published(self):
        facts = facts_of('<body><time datetime="2024-02-03">3 feb</time><time datetime="2024-03-04">x</time></body>')
        self.assertEqual(facts["dates"], {"published": "2024-02-03", "modified": None})


ROUND3_KEYS = {"broken_anchors", "mixed_content", "schema", "resources", "serp_title"}


class Round3FactsTest(unittest.TestCase):
    def test_keys_present_with_defaults(self):
        facts = facts_of("<html><body><p>Tekst</p></body></html>")
        self.assertLessEqual(ROUND3_KEYS, set(facts))
        self.assertEqual((facts["broken_anchors"], facts["mixed_content"]), ([], []))
        self.assertEqual(facts["schema"], {"blocks": 0, "parse_errors": 0, "problems": []})
        # Gevuld door de resource-ronde en de worker; daarvoor None.
        self.assertEqual((facts["resources"], facts["serp_title"]), (None, None))

    def test_broken_anchors(self):
        facts = facts_of("""<body>
<h2 id="diensten">Diensten</h2><a name="oud">oud</a><div id="caf%C3%A9-x"></div><div id="café"></div>
<a href="#diensten">ok</a><a href="#oud">ok via name</a><a href="#caf%C3%A9">ok gedecodeerd</a>
<a href="#">leeg</a><a href="#top">naar boven</a><a href="#TOP">naar boven</a><a href="#!/route">router</a>
<a href="#bestaat-niet">kapot</a><a href="#bestaat-niet">dubbel</a>
<a href="https://www.klant.nl/#contact">eigen URL met anker</a>
<a href="/#contact">eigen pad met anker</a>
<a href="/andere-pagina/#contact">andere pagina telt niet</a>
<a href="https://ext.nl/#contact">extern telt niet</a>
<a href="mailto:x@klant.nl#x">mail telt niet</a>
</body>""")
        self.assertEqual(facts["broken_anchors"], ["#bestaat-niet", "https://www.klant.nl/#contact", "/#contact"])

    def test_broken_anchors_capped(self):
        links = "".join(f'<a href="#weg-{i}">x</a>' for i in range(14))
        self.assertEqual(len(facts_of(f"<body>{links}</body>")["broken_anchors"]), 10)

    def test_mixed_content_on_https_page(self):
        html = """<head><link rel="stylesheet" href="http://www.klant.nl/a.css">
<script src="http://cdn.ext.nl/b.js"></script><script src="//cdn.ext.nl/c.js"></script></head><body>
<img src="http://www.klant.nl/d.jpg"><img src="/e.jpg"><iframe src="http://maps.ext.nl/f"></iframe>
<audio src="http://www.klant.nl/g.mp3"></audio>
<a href="http://www.klant.nl/gewone-link">link telt niet</a><form action="http://www.klant.nl/x"></form>
</body>"""
        self.assertEqual(facts_of(html)["mixed_content"], [
            "http://www.klant.nl/a.css", "http://cdn.ext.nl/b.js", "http://www.klant.nl/d.jpg",
            "http://maps.ext.nl/f", "http://www.klant.nl/g.mp3",
        ])
        # Op een http-pagina bestaat geen mixed content.
        self.assertEqual(facts_of(html, url="http://www.klant.nl/")["mixed_content"], [])

    def test_schema_validation(self):
        facts = facts_of("""<head>
<script type="application/ld+json">{"@context": "https://schema.org", "@graph": [
  {"@type": "Organization", "name": "Klant"},
  {"@type": "Product", "name": "Dakgoot"},
  {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": "Wat?"}]}]}</script>
<script type="application/ld+json">{"@type": "Organization", </script>
<script type="application/ld+json">   </script>
</head><body></body>""")
        self.assertEqual(facts["schema"]["blocks"], 2)
        self.assertEqual(facts["schema"]["parse_errors"], 1)
        # Alleen fouten (verplichte eigenschappen); Organization zonder url/logo is een waarschuwing.
        self.assertEqual(facts["schema"]["problems"], [
            "Product: mist offers of review of aggregateRating",
            "FAQPage: vraag 1 mist name of acceptedAnswer.text",
        ])


# --- headers en lastmod via fetch_page / run_inventory -------------------------------

def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == HOME:
        return httpx.Response(200, headers={
            **HTML,
            "Strict-Transport-Security": "max-age=31536000",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Security-Policy": "default-src 'self'; " + "x" * 400,
            "X-Robots-Tag": "noarchive",
            "Server": "nginx",
            "Link": '<https://www.klant.nl/wp-json/>; rel="https://api.w.org/", '
                    '<https://www.klant.nl/>; rel="canonical"',
        }, text="<html><body><h1>Home</h1></body></html>")
    if url == "https://www.klant.nl/oud/":
        return httpx.Response(301, headers={"location": "/nieuw/"})
    if url == "https://www.klant.nl/nieuw/":
        return httpx.Response(200, headers={**HTML, "X-Content-Type-Options": "nosniff"}, text="<h1>Nieuw</h1>")
    if url == "https://www.klant.nl/a.pdf":
        return httpx.Response(200, headers={"content-type": "application/pdf", "X-Frame-Options": "DENY"})
    return httpx.Response(404, headers=HTML, text="niet gevonden")


def fetch(url, **kwargs):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_page(client, url, in_sitemap=True, root_domain="klant.nl", **kwargs)

    with patch.object(inventory, "is_safe_external_url", return_value=True):
        return asyncio.run(go())


class ResponseFactsTest(unittest.TestCase):
    def test_headers_on_record(self):
        rec = fetch(HOME, lastmod="2026-11-30")
        headers = rec.facts["headers"]
        self.assertEqual(set(headers), {
            "strict-transport-security", "x-frame-options", "content-security-policy", "x-robots-tag",
        })
        self.assertEqual(headers["strict-transport-security"], "max-age=31536000")
        self.assertEqual(len(headers["content-security-policy"]), 300)
        self.assertEqual(rec.facts["header_canonical"], "https://www.klant.nl/")
        self.assertEqual(rec.facts["lastmod"], "2026-11-30")
        self.assertIn("heading_levels", rec.facts)

    def test_redirect_to_html_gets_headers_and_lastmod_but_is_not_parsed(self):
        rec = fetch("https://www.klant.nl/oud/", lastmod="2026-01-01")
        self.assertEqual(rec.facts, {
            "headers": {"x-content-type-options": "nosniff"}, "header_canonical": None, "lastmod": "2026-01-01",
        })

    def test_non_html_gets_nothing(self):
        rec = fetch("https://www.klant.nl/a.pdf", lastmod="2026-01-01")
        self.assertEqual(rec.facts, {})

    def test_link_header_variants(self):
        def response(link):
            return httpx.Response(200, headers={"link": link})

        self.assertEqual(inventory._header_canonical(response("<https://x.nl/a>; rel=canonical")), "https://x.nl/a")
        self.assertEqual(inventory._header_canonical(response("<https://x.nl/a>; type=x; rel='alternate canonical'")),
                         "https://x.nl/a")
        self.assertIsNone(inventory._header_canonical(response('<https://x.nl/a>; rel="alternate"')))
        self.assertIsNone(inventory._header_canonical(httpx.Response(200)))


class RunInventoryLastmodTest(unittest.TestCase):
    def run_inventory(self, seeds, lastmods):
        def client(*_args, **_kwargs):
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)

        with patch.object(inventory, "_new_client", side_effect=client), \
                patch.object(inventory, "is_safe_external_url", return_value=True):
            return asyncio.run(run_inventory(
                seed_urls=seeds, in_sitemap=True, follow_links=False, max_pages=5, concurrency=2,
                on_batch=lambda _batch: True, lastmods=lastmods,
            ))

    def test_lastmod_from_sitemap(self):
        oud = "https://www.klant.nl/oud/"
        records = self.run_inventory([HOME, oud], {url_key(HOME): "2026-12-01", url_key(oud): "2025-01-01"})
        by_url = {r.url: r for r in records}
        self.assertEqual(by_url[HOME].facts["lastmod"], "2026-12-01")
        self.assertEqual(by_url[oud].facts["lastmod"], "2025-01-01")

    def test_without_lastmods(self):
        records = self.run_inventory([HOME], None)
        self.assertIsNone(records[0].facts["lastmod"])
        self.assertEqual(records[0].facts["headers"]["x-frame-options"], "SAMEORIGIN")

    def test_redirect_page_not_in_image_round(self):
        def client(*_args, **_kwargs):
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)

        with patch.object(inventory, "_new_client", side_effect=client), \
                patch.object(inventory, "is_safe_external_url", return_value=True):
            records = asyncio.run(run_inventory(
                seed_urls=["https://www.klant.nl/oud/"], in_sitemap=True, follow_links=False, max_pages=5,
                concurrency=2, on_batch=lambda _batch: True, check_images=True,
            ))
        self.assertNotIn("large_images", records[0].facts)


if __name__ == "__main__":
    unittest.main()
