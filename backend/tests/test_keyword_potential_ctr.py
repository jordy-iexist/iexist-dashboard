"""CTR-curve van Zoekwoorden › Omzetpotentieel (services/potential_ctr.py); Search Console nagebootst."""
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.features.customers.search_console_insights import EXPECTED_CTR
from app.features.keywords.services import potential_collect as collect
from app.features.keywords.services import potential_ctr as ctr
from app.services.search_console.client import SearchConsoleServiceError

SITE = "sc-domain:klant.nl"
TODAY = date(2026, 12, 3)


def gsc_row(query, position, clicks, impressions):
    return {"keys": [query], "position": float(position), "clicks": float(clicks),
            "impressions": float(impressions), "ctr": clicks / impressions if impressions else 0.0}


def blend(clicks, impressions, index):
    """De eigen CTR gemengd met de standaardcurve, zoals `curve_from_rows`."""
    return (clicks + ctr.PRIOR_IMPRESSIONS * EXPECTED_CTR[index]) / (impressions + ctr.PRIOR_IMPRESSIONS)


class CurveFromRowsTest(unittest.TestCase):
    def test_own_positions_and_fallback(self):
        rows = [
            gsc_row("dakkapel", 1.2, 300, 1000),  # positie 1: 30% eigen, gemengd met 25%
            gsc_row("dakkapel prijs", 2.6, 50, 1000),  # positie 3: 5% eigen, gemengd met 9%
            gsc_row("dakkapel kosten", 5, 10, 499),  # positie 5: te weinig vertoningen
            gsc_row("ver weg", 25, 0, 9000),  # boven 20: telt niet
        ]
        curve, own = ctr.curve_from_rows(rows)
        pos3 = round(blend(50, 1000, 2), 6)
        self.assertEqual(len(curve), 20)
        self.assertEqual(own, 2)
        self.assertEqual(curve[0], round(blend(300, 1000, 0), 6))
        self.assertEqual(curve[1], EXPECTED_CTR[1])
        self.assertEqual(curve[2], pos3)
        # Positie 4 (standaard 6,5%) mag niet boven positie 3 uitkomen; positie 5 (5%) ligt eronder.
        self.assertEqual(curve[3], pos3)
        self.assertEqual(curve[4], EXPECTED_CTR[4])

    def test_buckets_add_up(self):
        rows = [gsc_row("a", 4.4, 20, 300), gsc_row("b", 3.6, 20, 300)]
        curve, own = ctr.curve_from_rows(rows)
        self.assertEqual(own, 1)
        self.assertAlmostEqual(curve[3], min(blend(40, 600, 3), EXPECTED_CTR[2]), places=5)

    def test_monotone(self):
        rows = [gsc_row(f"q{pos}", pos, 10 * pos, 1000) for pos in range(1, 21)]  # stijgend: wordt vlak
        curve, own = ctr.curve_from_rows(rows)
        self.assertEqual(own, 20)
        self.assertTrue(all(curve[i] <= curve[i - 1] for i in range(1, 20)))
        self.assertEqual(curve[0], round(blend(10, 1000, 0), 6))

    def test_no_clicks_does_not_zero_the_curve(self):
        # Veel vertoningen zonder klikken op positie 3 (zoals bij iexist.nl): de curve zakt daar,
        # maar wordt nergens 0, dus een doel van 3–5 levert nog bezoek op.
        rows = [gsc_row("dakkapel", 1, 300, 1000), gsc_row("dakkapel prijs", 3, 0, 800)]
        curve, own = ctr.curve_from_rows(rows)
        self.assertEqual(own, 2)
        self.assertEqual(curve[2], round(blend(0, 800, 2), 6))
        self.assertTrue(all(value > 0 for value in curve))
        self.assertGreater(curve[4], 0.03)

    def test_brand_excluded(self):
        rows = [gsc_row("klant amsterdam", 1, 900, 1000), gsc_row("dakkapel", 1, 100, 1000)]
        curve, own = ctr.curve_from_rows(rows, is_brand=lambda q: q.startswith("klant"))
        self.assertEqual((curve[0], own), (round(blend(100, 1000, 0), 6), 1))

    def test_property_label(self):
        self.assertEqual(ctr.property_label(SITE), "klant.nl")
        self.assertEqual(ctr.property_label("https://www.klant.nl/"), "klant.nl")
        self.assertIsNone(ctr.property_label(None))


class OwnCurveTest(unittest.TestCase):
    def setUp(self):
        ctr.clear_cache()
        self.addCleanup(ctr.clear_cache)
        self.rows = [gsc_row("dakkapel", 1, 200, 1000), gsc_row("klant", 1, 900, 1000)]
        self.configured = self._patch(ctr.gsc, "is_configured", Mock(return_value=True))
        self.sites = self._patch(ctr.gsc_sites, "cached_sites",
                                 Mock(return_value=[{"site_url": SITE, "permission_level": "siteOwner"}]))
        self._patch(ctr.gsc, "get_service", Mock(return_value=object()))
        self.analytics = self._patch(ctr.gsc, "search_analytics", Mock(side_effect=lambda *a, **k: self.rows))
        self.customer = SimpleNamespace(gsc_property=None, base_url="https://www.klant.nl/", name="Klant B.V.",
                                        domain="klant.nl")

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def run_curve(self, mode="own", **kwargs):
        return ctr.own_curve(self.customer, mode, today=TODAY, **kwargs)

    def test_own(self):
        result = self.run_curve()
        self.assertEqual(result["source"], "own")
        self.assertEqual(result["own_positions"], 1)
        self.assertEqual(result["values"][0], round(blend(200, 1000, 0), 6))  # merkzoekterm "klant" valt af
        self.assertEqual((result["property"], result["property_label"]), (SITE, "klant.nl"))
        self.assertIsNone(result["reason"])
        args, kwargs = self.analytics.call_args
        self.assertEqual(args[0], SITE)
        self.assertEqual((args[2] - args[1]).days + 1, 90)
        self.assertEqual(kwargs["dimensions"], ("query",))

    def test_cached_for_an_hour(self):
        self.run_curve()
        self.run_curve()
        self.assertEqual(self.analytics.call_count, 1)
        self.run_curve(refresh=True)
        self.assertEqual(self.analytics.call_count, 2)

    def test_standard_mode_skips_search_console(self):
        result = self.run_curve("standard")
        self.assertEqual((result["source"], result["reason"], result["mode"]), ("standard", "chosen", "standard"))
        self.assertEqual(result["values"], list(EXPECTED_CTR))
        self.sites.assert_not_called()
        self.analytics.assert_not_called()

    def test_not_configured(self):
        self.configured.return_value = False
        result = self.run_curve()
        self.assertEqual((result["source"], result["reason"]), ("standard", "not_configured"))
        self.assertIn("standaardcurve", result["message"])

    def test_no_property(self):
        self.sites.return_value = []
        result = self.run_curve()
        self.assertEqual((result["source"], result["reason"]), ("standard", "no_property"))
        self.assertIn("niet in Search Console", result["message"])

    def test_error_falls_back(self):
        self.analytics.side_effect = SearchConsoleServiceError("Search Console-fout: kapot", code="gsc_error")
        result = self.run_curve()
        self.assertEqual((result["source"], result["reason"]), ("standard", "error"))
        self.assertIn("kapot", result["message"])
        self.assertEqual(result["property"], SITE)
        # Een fout wordt niet bewaard.
        self.analytics.side_effect = lambda *a, **k: self.rows
        self.assertEqual(self.run_curve()["source"], "own")

    def test_sites_error_and_token(self):
        self.sites.side_effect = SearchConsoleServiceError("verlopen", code="token_expired")
        self.assertEqual(self.run_curve()["reason"], "token_expired")

    def test_no_data(self):
        self.rows = [gsc_row("dakkapel", 1, 5, 100)]
        result = self.run_curve()
        self.assertEqual((result["source"], result["reason"], result["own_positions"]), ("standard", "no_data", 0))
        self.assertEqual(result["values"], list(EXPECTED_CTR))


def qp_row(query, page, position, impressions):
    return {"keys": [query, page], "position": float(position), "clicks": 0.0, "impressions": float(impressions),
            "ctr": 0.0}


class SearchConsoleQueriesTest(unittest.TestCase):
    """De zoektermen per pagina voor Omzetpotentieel (potential_collect.gsc_queries)."""

    def setUp(self):
        collect.clear_cache()
        self.addCleanup(collect.clear_cache)
        self.rows = [
            qp_row("seo apeldoorn", "https://klant.nl/a/", 4, 900),
            qp_row("seo apeldoorn", "https://klant.nl/b/", 10, 300),  # gewogen: (3600 + 3000) / 1200 = 5,5
            qp_row("klant", "https://klant.nl/", 1, 5000),  # merk
            qp_row("ver weg", "https://klant.nl/c/", 50.6, 400),  # boven 50
            qp_row("net", "https://klant.nl/d/", 50.4, 10),
        ]
        self.configured = self._patch(collect.gsc, "is_configured", Mock(return_value=True))
        self.sites = self._patch(collect.gsc_sites, "cached_sites",
                                 Mock(return_value=[{"site_url": SITE, "permission_level": "siteOwner"}]))
        self.analytics = self._patch(collect.gsc, "search_analytics_all",
                                     Mock(side_effect=lambda *a, **k: (self.rows, False)))
        self.customer = SimpleNamespace(gsc_property=None, base_url="https://www.klant.nl/", name="Klant B.V.",
                                        domain="klant.nl")

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def run_queries(self, **kwargs):
        return collect.gsc_queries(self.customer, today=TODAY, **kwargs)

    def test_summarized_per_query(self):
        result = self.run_queries()
        self.assertEqual((result["state"], result["property"]), ("ok", SITE))
        self.assertEqual([q["query"] for q in result["queries"]], ["seo apeldoorn", "net"])
        seo = result["queries"][0]
        self.assertEqual((seo["position"], seo["impressions"], seo["url"]), (5.5, 1200, "https://klant.nl/a/"))
        self.assertTrue(result["is_brand"]("klant"))
        args, kwargs = self.analytics.call_args
        self.assertEqual(args[0], SITE)
        self.assertEqual((args[2] - args[1]).days + 1, 90)
        self.assertEqual(kwargs["dimensions"], ("query", "page"))

    def test_cached_for_an_hour(self):
        self.run_queries()
        self.run_queries()
        self.assertEqual(self.analytics.call_count, 1)
        self.run_queries(refresh=True)
        self.assertEqual(self.analytics.call_count, 2)

    def test_states(self):
        self.sites.return_value = []
        result = self.run_queries()
        self.assertEqual((result["state"], result["queries"]), ("no_property", []))
        self.assertIn("niet in Search Console", result["message"])

        self.sites.return_value = [{"site_url": SITE}]
        self.analytics.side_effect = SearchConsoleServiceError("kapot", code="gsc_error")
        result = self.run_queries()
        self.assertEqual(result["state"], "error")
        self.assertIn("kapot", result["message"])
        self.analytics.side_effect = SearchConsoleServiceError("geen toegang", code="forbidden")
        self.assertEqual(self.run_queries()["state"], "no_property")
        self.sites.side_effect = SearchConsoleServiceError("verlopen", code="token_expired")
        self.assertEqual(self.run_queries()["state"], "token_expired")

        self.configured.return_value = False
        result = self.run_queries()
        self.assertEqual(result["state"], "not_configured")
        self.assertIn("niet gekoppeld", result["message"])


if __name__ == "__main__":
    unittest.main()
