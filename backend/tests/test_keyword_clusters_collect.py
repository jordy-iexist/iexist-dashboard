"""Ophalen voor het scherm Clusters (features/keywords/services/cluster_collect.py) en het
filter `dimension_filters` van de Search Console-client.

ProRankTracker en Search Console zijn vervangen; geen netwerk.
"""
import json
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from googleapiclient.http import HttpMockSequence

from app.features.keywords.services import cluster_collect as collect
from app.services.search_console import client as gsc
from app.services.search_console.client import SearchConsoleServiceError

PRT_ROWS = [
    {"name": "SEO  Bureau", "rank": "3", "matchedurl": "https://klant.nl/seo", "localmonthlysearches": "1000"},
    {"name": "seo bureau", "rank": "9", "matchedurl": "https://klant.nl/oud", "localmonthlysearches": "1000"},
    {"name": "webdesign", "rank": "NTH", "matchedurl": "https://klant.nl/web", "localmonthlysearches": "700"},
    {"name": "hosting", "rank": "40", "matchedurl": "None", "localmonthlysearches": None},
    {"name": "logo", "rank": "12", "matchedurl": "https://klant.nl/logo", "localmonthlysearches": "300"},
]


def tracked(*items):
    return [{"keyword": k, "keyword_key": k, "volume": v, "position": None, "ranking_url": None} for k, v in items]


class TrackedTest(unittest.TestCase):
    def test_rows(self):
        with patch.object(collect.rankings, "organic_rows", return_value=("ok", PRT_ROWS, None)) as call:
            rows, message = collect.collect_tracked("https://www.klant.nl")
        call.assert_called_once_with("https://www.klant.nl")
        self.assertIsNone(message)
        self.assertEqual(rows, [
            {"keyword": "SEO Bureau", "keyword_key": "seo bureau", "volume": 1000, "position": 3,
             "ranking_url": "https://klant.nl/seo"},
            # NTH: geen positie en dus geen rankende URL.
            {"keyword": "webdesign", "keyword_key": "webdesign", "volume": 700, "position": None,
             "ranking_url": None},
            {"keyword": "logo", "keyword_key": "logo", "volume": 300, "position": 12,
             "ranking_url": "https://klant.nl/logo"},
            {"keyword": "hosting", "keyword_key": "hosting", "volume": None, "position": 40, "ranking_url": None},
        ])

    def test_without_prt_data_empty_list(self):
        # ProRankTracker is optioneel: geen fout, wel de reden.
        cases = [(("not_configured", [], None), "PRORANKTRACKER_API_X_TOKEN"),
                 (("not_tracked", [], None), "geen zoekwoorden gevolgd"),
                 (("error", [], "Posities niet opgehaald uit ProRankTracker: kapot"), "kapot"),
                 (("ok", [{"name": "", "rank": 1}], None), "geen zoekwoorden gevolgd")]
        for answer, text in cases:
            with self.subTest(answer[0]), patch.object(collect.rankings, "organic_rows", return_value=answer):
                rows, message = collect.collect_tracked("https://klant.nl")
                self.assertEqual(rows, [])
                self.assertIn(text, message)


class WeeksTest(unittest.TestCase):
    def test_weeks(self):
        # Woensdag 2 december 2026: de laatste volle week is ma 23 t/m zo 29 november.
        weeks = collect.gsc_weeks(date(2026, 12, 2))
        self.assertEqual(len(weeks), 6)
        self.assertEqual(weeks[-1], {"key": "2026-W48", "label": "wk 48", "start": "2026-11-23", "end": "2026-11-29"})
        self.assertEqual(weeks[0]["start"], "2026-10-19")
        # Op zondag telt die week nog niet; op maandag wel.
        self.assertEqual(collect.gsc_weeks(date(2026, 11, 29))[-1]["key"], "2026-W47")
        self.assertEqual(collect.gsc_weeks(date(2026, 11, 30))[-1]["key"], "2026-W48")
        # Jaargrens: ISO-jaar en -weeknummer van de maandag (2026 heeft 53 ISO-weken).
        self.assertEqual([w["key"] for w in collect.gsc_weeks(date(2027, 1, 12))[-2:]], ["2026-W53", "2027-W01"])


class GscTest(unittest.TestCase):
    CUSTOMER = SimpleNamespace(gsc_property=None, base_url="https://www.klant.nl")
    WEEKS = collect.gsc_weeks(date(2026, 12, 2))

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def setUp(self):
        self.configured = self._patch(collect.gsc, "is_configured", Mock(return_value=True))
        self.sites = self._patch(collect.gsc_sites, "cached_sites",
                                 Mock(return_value=[{"site_url": "sc-domain:klant.nl", "permission": "siteOwner"}]))
        self.service = self._patch(collect.gsc, "get_service", Mock(side_effect=lambda: object()))
        self.analytics = self._patch(collect.gsc, "search_analytics_all", Mock())

    def test_rows_per_keyword(self):
        def answer(site, start, end, **kwargs):
            keyword = kwargs["dimension_filters"][0]["expression"]
            if keyword == "seo bureau":
                return [{"keys": ["2026-11-24", "https://klant.nl/seo"], "impressions": 40, "clicks": 2,
                         "position": 3.5}, {"keys": ["2026-11-24"], "impressions": 1}], False
            return [], False

        self.analytics.side_effect = answer
        result = collect.collect_gsc(self.CUSTOMER, tracked(("seo bureau", 1), ("logo", 1)), self.WEEKS)
        self.assertEqual((result.state, result.message, result.property, result.failed),
                         ("ok", None, "sc-domain:klant.nl", []))
        self.assertEqual(result.rows, {
            "seo bureau": [{"date": "2026-11-24", "page": "https://klant.nl/seo", "impressions": 40.0,
                            "clicks": 2.0, "position": 3.5}],
            "logo": [],
        })
        args, kwargs = self.analytics.call_args_list[0]
        self.assertEqual(args, ("sc-domain:klant.nl", date(2026, 10, 19), date(2026, 11, 29)))
        self.assertEqual(kwargs["dimensions"], ("date", "page"))
        self.assertEqual(kwargs["dimension_filters"],
                         [{"dimension": "query", "operator": "equals", "expression": "seo bureau"}])

    def test_not_configured(self):
        self.configured.return_value = False
        result = collect.collect_gsc(self.CUSTOMER, tracked(("a", 1)), self.WEEKS)
        self.assertEqual(result.state, "not_configured")
        self.assertIn("GSC_CLIENT_ID", result.message)
        self.analytics.assert_not_called()

    def test_no_property(self):
        self.sites.return_value = [{"site_url": "sc-domain:ander.nl", "permission": "siteOwner"}]
        result = collect.collect_gsc(self.CUSTOMER, tracked(("a", 1)), self.WEEKS)
        self.assertEqual(result.state, "no_property")
        self.assertIn("staat niet in Search Console", result.message)

    def test_manual_property(self):
        self.analytics.return_value = ([], False)
        customer = SimpleNamespace(gsc_property="https://www.klant.nl/", base_url="https://www.klant.nl")
        self.assertEqual(collect.collect_gsc(customer, tracked(("a", 1)), self.WEEKS).property,
                         "https://www.klant.nl/")

    def test_sites_error(self):
        self.sites.side_effect = SearchConsoleServiceError("Google weigert het token.", code="token_expired")
        result = collect.collect_gsc(self.CUSTOMER, tracked(("a", 1)), self.WEEKS)
        self.assertEqual(result.state, "error")
        self.assertIn("Google weigert het token.", result.message)

    def test_partial_failure(self):
        def answer(site, start, end, **kwargs):
            if kwargs["dimension_filters"][0]["expression"] == "b":
                raise SearchConsoleServiceError("quotum", code="rate_limited")
            return [], False

        self.analytics.side_effect = answer
        result = collect.collect_gsc(self.CUSTOMER, tracked(("a", 1), ("b", 1)), self.WEEKS)
        self.assertEqual((result.state, list(result.rows), result.failed), ("ok", ["a"], ["b"]))

    def test_fatal_or_all_failed(self):
        self.analytics.side_effect = SearchConsoleServiceError("Geen toegang", code="forbidden")
        result = collect.collect_gsc(self.CUSTOMER, tracked(("a", 1), ("b", 1)), self.WEEKS)
        self.assertEqual(result.state, "error")
        self.assertIn("Geen toegang", result.message)

    def test_unexpected_error_does_not_raise(self):
        self.analytics.side_effect = RuntimeError("stuk")
        result = collect.collect_gsc(self.CUSTOMER, tracked(("a", 1)), self.WEEKS)
        self.assertEqual(result.state, "error")
        self.assertIn("RuntimeError", result.message)


class QueryTest(unittest.TestCase):
    CUSTOMER = SimpleNamespace(gsc_property=None, base_url="https://www.klant.nl")

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        mock = patcher.start()
        self.addCleanup(patcher.stop)
        return mock

    def setUp(self):
        self.configured = self._patch(collect.gsc, "is_configured", Mock(return_value=True))
        self.sites = self._patch(collect.gsc_sites, "cached_sites",
                                 Mock(return_value=[{"site_url": "sc-domain:klant.nl", "permission": "siteOwner"}]))
        self.analytics = self._patch(collect.gsc, "search_analytics_all", Mock())

    def test_rows(self):
        self.analytics.return_value = ([
            {"keys": ["seo bureau", "https://klant.nl/seo"], "impressions": 40, "clicks": 2, "position": 3.5},
            {"keys": ["zonder pagina"], "impressions": 1},
            {"keys": ["", "https://klant.nl/"], "impressions": 5},
        ], True)
        result = collect.collect_queries(self.CUSTOMER, today=date(2026, 12, 2))
        self.assertEqual((result.state, result.message, result.property, result.truncated),
                         ("ok", None, "sc-domain:klant.nl", True))
        self.assertEqual(result.rows, [{"query": "seo bureau", "page": "https://klant.nl/seo", "impressions": 40.0,
                                        "clicks": 2.0, "position": 3.5}])
        args, kwargs = self.analytics.call_args
        start, end = collect.query_period(date(2026, 12, 2))
        self.assertEqual(args, ("sc-domain:klant.nl", start, end))
        self.assertEqual((end - start).days, collect.QUERY_DAYS - 1)
        self.assertEqual((kwargs["dimensions"], kwargs["max_rows"]), (("query", "page"), 25_000))
        self.assertNotIn("dimension_filters", kwargs)

    def test_not_configured(self):
        self.configured.return_value = False
        result = collect.collect_queries(self.CUSTOMER)
        self.assertEqual((result.state, result.rows), ("not_configured", []))
        self.assertIn("GSC_CLIENT_ID", result.message)
        self.analytics.assert_not_called()

    def test_no_property(self):
        self.sites.return_value = [{"site_url": "sc-domain:ander.nl", "permission": "siteOwner"}]
        result = collect.collect_queries(self.CUSTOMER)
        self.assertEqual(result.state, "no_property")
        self.assertIn("staat niet in Search Console", result.message)
        self.analytics.assert_not_called()

    def test_forbidden_is_no_property(self):
        self.analytics.side_effect = SearchConsoleServiceError("Geen toegang", code="forbidden")
        customer = SimpleNamespace(gsc_property="https://www.klant.nl/", base_url="https://www.klant.nl")
        result = collect.collect_queries(customer)
        self.assertEqual((result.state, result.property), ("no_property", "https://www.klant.nl/"))

    def test_errors_do_not_raise(self):
        for error, text in [(SearchConsoleServiceError("quotum op", code="rate_limited"), "quotum op"),
                            (RuntimeError("stuk"), "RuntimeError")]:
            with self.subTest(text):
                self.analytics.side_effect = error
                result = collect.collect_queries(self.CUSTOMER)
                self.assertEqual(result.state, "error")
                self.assertIn(text, result.message)
        self.sites.side_effect = SearchConsoleServiceError("Google weigert het token.", code="token_expired")
        result = collect.collect_queries(self.CUSTOMER)
        self.assertEqual(result.state, "error")
        self.assertIn("Google weigert het token.", result.message)

    def test_no_keywords_message(self):
        message = collect.no_keywords_message(collect.PRT_MESSAGES["not_configured"],
                                              collect.QueryResult(state="no_property", message="Niet in GSC."))
        self.assertIn("ProRankTracker is niet gekoppeld", message)
        self.assertIn("Niet in GSC.", message)
        message = collect.no_keywords_message(None, collect.QueryResult(state="ok"))
        self.assertIn(collect.NO_GSC_QUERIES, message)


class DimensionFilterTest(unittest.TestCase):
    """`dimension_filters` van `search_analytics`/`search_analytics_all` in de request body."""

    def setUp(self):
        patcher = patch.object(gsc, "settings", SimpleNamespace(
            gsc_client_id="id", gsc_client_secret="secret", gsc_refresh_token="token",
            gsc_request_timeout_seconds=5.0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _service(self, *payloads):
        http = HttpMockSequence([({"status": "200"}, json.dumps(p)) for p in payloads])
        return gsc.get_service(http), http

    def test_filter_in_body(self):
        service, http = self._service({"rows": []}, {"rows": []})
        filters = [{"dimension": "query", "operator": "equals", "expression": "seo bureau"}]
        gsc.search_analytics("sc-domain:klant.nl", date(2026, 1, 1), date(2026, 1, 2), dimensions=("date", "page"),
                             row_limit=10, dimension_filters=filters, service=service)
        rows, truncated = gsc.search_analytics_all("sc-domain:klant.nl", date(2026, 1, 1), date(2026, 1, 2),
                                                   dimensions=("date", "page"), dimension_filters=filters,
                                                   service=service)
        self.assertEqual((rows, truncated), ([], False))
        for request in http.request_sequence:
            self.assertEqual(json.loads(request[2])["dimensionFilterGroups"], [
                {"groupType": "and", "filters": [
                    {"dimension": "query", "operator": "equals", "expression": "seo bureau"}]}])

    def test_without_filter_body_unchanged(self):
        service, http = self._service({"rows": []})
        gsc.search_analytics("sc-domain:klant.nl", date(2026, 1, 1), date(2026, 1, 2), dimensions=("page",),
                             row_limit=10, service=service)
        self.assertNotIn("dimensionFilterGroups", json.loads(http.request_sequence[0][2]))


if __name__ == "__main__":
    unittest.main()
