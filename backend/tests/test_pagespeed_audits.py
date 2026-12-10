"""PageSpeed: `cwv["audits"]` en `cwv["audits_other"]` uit `parse_psi_response`.

Testgegeven: een ingekort echt antwoord van de PSI-API v5 (Lighthouse 13.7.0, mobiel,
category=performance) voor https://www.wikipedia.org/, opgehaald op 2026-12-10. Waar een audit
daar slaagde, wordt hij in de test aangepast (en dat staat er dan bij).
"""
import copy
import json
import unittest
from pathlib import Path

from app.features.launch_checklist.services.pagespeed import AUDIT_IDS, parse_psi_response

FIXTURE = Path(__file__).parent / "fixtures" / "pagespeed" / "wikipedia_mobile.json"
PAYLOAD = json.loads(FIXTURE.read_text())
LOGO = "https://www.wikipedia.org/portal/wikipedia.org/assets/img/Wikipedia-logo-v2@2x.png"


def payload():
    return copy.deepcopy(PAYLOAD)


def audits_of(data):
    return data["lighthouseResult"]["audits"]


class RealResponseTest(unittest.TestCase):
    def test_existing_keys_unchanged(self):
        cwv = parse_psi_response(payload())
        self.assertEqual(set(cwv), {"lab", "field", "status", "source", "strategy", "audits", "audits_other"})
        self.assertEqual(cwv["lab"]["lcp"], 1206.0)  # competitor_analysis leest lab.lcp
        self.assertEqual(cwv["lab"]["performance_score"], 99)
        self.assertEqual(cwv["strategy"], "mobile")

    def test_failed_audits_under_own_keys(self):
        audits = parse_psi_response(payload())["audits"]
        self.assertEqual(set(audits), {"cache_ttl", "image_delivery", "image_size"})
        self.assertEqual(audits["cache_ttl"], {
            "id": "cache-insight",
            "title": "Use efficient cache lifetimes",
            "display": "Est savings of 27\u00a0KiB",  # harde spatie, zoals de API hem geeft
            "savings_ms": 150,
            "savings_bytes": 28154,
            "items": [
                LOGO,
                "https://www.wikipedia.org/portal/wikipedia.org/assets/img/sprite-e49fbf32.svg",
                "https://www.wikipedia.org/portal/wikipedia.org/assets/js/index-7ecb9c7f8e.js",
                "https://www.wikipedia.org/portal/wikipedia.org/assets/js/gt-ie9-507b16b6be.js",
            ],
        })

    def test_image_delivery_split_by_reason(self):
        audits = parse_psi_response(payload())["audits"]
        # Eén afbeelding met twee redenen: formaat/compressie en groter dan getoond.
        self.assertEqual((audits["image_delivery"]["id"], audits["image_size"]["id"]),
                         ("image-delivery-insight", "image-delivery-insight"))
        self.assertEqual((audits["image_delivery"]["savings_bytes"], audits["image_size"]["savings_bytes"]),
                         (13079, 35149))
        self.assertEqual(audits["image_size"]["items"], [LOGO])

    def test_passed_and_not_applicable_audits_are_left_out(self):
        audits = parse_psi_response(payload())["audits"]
        # unsized-images, render-blocking-insight, unused-* slagen; lcp-discovery is notApplicable.
        for key in ("unsized_images", "render_blocking", "unused_js", "unused_css", "lcp_discovery",
                    "text_compression"):
            self.assertNotIn(key, audits)

    def test_audits_other(self):
        other = parse_psi_response(payload())["audits_other"]
        # max-potential-fid (score 0.81) is een verborgen meetwaarde en telt niet.
        self.assertEqual(other, [{"id": "network-dependency-tree-insight", "title": "Network dependency tree"}])

    def test_items_capped(self):
        data = payload()
        cache = audits_of(data)["cache-insight"]
        cache["details"]["items"] = [{"url": f"https://www.wikipedia.org/{i}/" + "x" * 300} for i in range(8)]
        items = parse_psi_response(data)["audits"]["cache_ttl"]["items"]
        self.assertEqual(len(items), 5)
        self.assertTrue(all(len(item) == 200 for item in items))


class AdjustedResponseTest(unittest.TestCase):
    """Echte audits uit het antwoord, aangepast naar 'niet geslaagd'."""

    def test_render_blocking_and_unused_js(self):
        data = payload()
        blocking = audits_of(data)["render-blocking-insight"]
        blocking.update(score=0, metricSavings={"LCP": 450, "FCP": 300}, displayValue="Est savings of 450 ms")
        blocking["details"]["items"] = [{"url": "https://www.wikipedia.org/a.css", "totalBytes": 9000, "wastedMs": 450}]
        unused = audits_of(data)["unused-javascript"]
        unused.update(score=0.5)
        unused["details"].update(overallSavingsMs=120, overallSavingsBytes=40960,
                                 items=[{"url": "https://www.wikipedia.org/a.js", "wastedBytes": 40960}])
        audits = parse_psi_response(data)["audits"]
        self.assertEqual(audits["render_blocking"], {
            "id": "render-blocking-insight", "title": "Render-blocking requests",
            "display": "Est savings of 450 ms", "savings_ms": 450, "savings_bytes": None,
            "items": ["https://www.wikipedia.org/a.css"],
        })
        self.assertEqual((audits["unused_js"]["savings_ms"], audits["unused_js"]["savings_bytes"]), (120, 40960))

    def test_unsized_images_with_nodes(self):
        data = payload()
        unsized = audits_of(data)["unsized-images"]
        unsized.update(score=0)
        unsized["details"]["items"] = [{"node": {"type": "node", "selector": "main > img.logo"},
                                        "url": "https://www.wikipedia.org/logo.png"},
                                       {"node": {"type": "node", "selector": "div > img"}}]
        self.assertEqual(parse_psi_response(data)["audits"]["unsized_images"]["items"],
                         ["https://www.wikipedia.org/logo.png", "div > img"])

    def test_text_compression_from_document_latency(self):
        data = payload()
        latency = audits_of(data)["document-latency-insight"]
        latency["score"] = 0
        latency["details"]["items"]["usesCompression"]["value"] = False
        latency["details"]["debugData"]["wastedBytes"] = 21000
        cwv = parse_psi_response(data)
        self.assertEqual(cwv["audits"]["text_compression"], {
            "id": "document-latency-insight", "title": "Applies text compression", "display": None,
            "savings_ms": None, "savings_bytes": 21000, "items": ["https://www.wikipedia.org/"],
        })
        self.assertNotIn("document-latency-insight", [a["id"] for a in cwv["audits_other"]])

    def test_slow_document_without_compression_problem_is_other(self):
        data = payload()
        latency = audits_of(data)["document-latency-insight"]
        latency["score"] = 0
        latency["details"]["items"]["serverResponseIsFast"]["value"] = False
        cwv = parse_psi_response(data)
        self.assertNotIn("text_compression", cwv["audits"])
        self.assertIn({"id": "document-latency-insight", "title": "Document request latency"}, cwv["audits_other"])

    def test_old_lighthouse_ids(self):
        data = payload()
        lighthouse = data["lighthouseResult"]
        lighthouse["categories"]["performance"]["auditRefs"] = []
        lighthouse["audits"] = {
            "uses-long-cache-ttl": {"id": "uses-long-cache-ttl", "title": "Serve static assets with an efficient "
                                    "cache policy", "score": 0.3, "scoreDisplayMode": "metricSavings",
                                    "details": {"type": "table", "items": [{"url": "https://x.nl/a.js"}]}},
            "uses-responsive-images": {"id": "uses-responsive-images", "title": "Properly size images", "score": 0,
                                       "scoreDisplayMode": "metricSavings",
                                       "details": {"type": "opportunity", "overallSavingsBytes": 5000, "items": []}},
            "uses-text-compression": {"id": "uses-text-compression", "title": "Enable text compression",
                                      "score": 1, "scoreDisplayMode": "metricSavings"},
            "largest-contentful-paint": {"id": "largest-contentful-paint", "score": 0.2,
                                         "scoreDisplayMode": "numeric", "numericValue": 5000},
            "font-size": {"id": "font-size", "title": "Document uses legible font sizes", "score": 0,
                          "scoreDisplayMode": "binary"},
        }
        cwv = parse_psi_response(data)
        self.assertEqual(set(cwv["audits"]), {"cache_ttl", "image_size"})
        self.assertEqual(cwv["audits"]["image_size"]["savings_bytes"], 5000)
        # Zonder auditRefs: alle niet-geslaagde audits behalve meetwaarden en wat al een sleutel heeft.
        self.assertEqual(cwv["audits_other"], [{"id": "font-size", "title": "Document uses legible font sizes"}])

    def test_other_capped_at_15(self):
        data = payload()
        lighthouse = data["lighthouseResult"]
        refs = lighthouse["categories"]["performance"]["auditRefs"]
        for i in range(20):
            lighthouse["audits"][f"extra-{i}"] = {"id": f"extra-{i}", "title": f"Extra {i}", "score": 0,
                                                 "scoreDisplayMode": "binary"}
            refs.append({"id": f"extra-{i}", "weight": 0, "group": "diagnostics"})
        self.assertEqual(len(parse_psi_response(data)["audits_other"]), 15)

    def test_empty_payload(self):
        cwv = parse_psi_response({})
        self.assertEqual((cwv["audits"], cwv["audits_other"]), ({}, []))

    def test_mapping_covers_contract_keys_that_still_exist(self):
        self.assertEqual(set(AUDIT_IDS) | {"text_compression"}, {
            "lcp_discovery", "unsized_images", "image_delivery", "image_size", "text_compression",
            "unminified_css", "unminified_js", "unused_css", "unused_js", "render_blocking", "cache_ttl",
        })


if __name__ == "__main__":
    unittest.main()
