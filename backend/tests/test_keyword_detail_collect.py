"""Ophalen voor Zoekwoorden › Zoekwoorddetail (features/keywords/services/detail_collect.py).

De Ahrefs-client, `fetch_and_extract` en de browser zijn nep; geen netwerk en geen units.
"""
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.features.competitor_analysis.schemas import OnPage
from app.features.competitor_analysis.services import pipeline
from app.features.keywords.services import detail_collect as collect
from app.features.keywords.services.collect import UnitBudget
from app.services.ahrefs.client import (
    KEYWORD_DETAIL_OVERVIEW_FIELDS,
    KEYWORD_DETAIL_SERP_FIELDS,
    AhrefsResult,
    AhrefsServiceError,
)


def outcome(words, status="ok"):
    return pipeline.FetchOutcome(status=status, onpage=OnPage(word_count=words) if status == "ok" else None,
                                 error=None if status == "ok" else "x")


class _Browser:
    def __init__(self, html=None, available=True):
        self.html = html
        self.available = available
        self.start_error = None if available else "geen browser"
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def page_html(self, url, timeout):
        self.calls.append(url)
        return self.html


class _Patched(unittest.TestCase):
    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value


class HistoryRangeTests(unittest.TestCase):
    def test_last_24_full_months(self):
        self.assertEqual(collect.history_range(date(2026, 11, 30)), (date(2024, 11, 1), date(2026, 10, 31)))
        self.assertEqual(collect.history_range(date(2026, 1, 5)), (date(2024, 1, 1), date(2025, 12, 31)))


class AhrefsTests(_Patched):
    def setUp(self):
        self.overview = self._patch(collect.ahrefs, "keywords_overview", Mock(
            return_value=AhrefsResult(rows=[{"keyword": "seo bureau", "volume": 10}], units=92)))
        self.serp = self._patch(collect.ahrefs, "serp_overview", Mock(
            return_value=AhrefsResult(rows=[{"position": 1, "type": ["organic"], "url": "https://a.nl/"}], units=600)))

    def test_overview_asks_history_and_counts_units(self):
        budget = UnitBudget(1500)
        row = collect.collect_overview("seo bureau", country="nl", budget=budget, today=date(2026, 11, 30))
        self.assertEqual(row["volume"], 10)
        self.assertEqual(budget.spent, 92)
        _, kwargs = self.overview.call_args
        self.assertEqual(self.overview.call_args.args[0], ["seo bureau"])
        self.assertEqual(kwargs["fields"], KEYWORD_DETAIL_OVERVIEW_FIELDS)
        self.assertEqual((kwargs["volume_monthly_date_from"], kwargs["volume_monthly_date_to"]),
                         (date(2024, 11, 1), date(2026, 10, 31)))
        self.assertIn("volume_monthly_history", KEYWORD_DETAIL_OVERVIEW_FIELDS)

    def test_serp_with_traffic_and_extra_positions(self):
        budget = UnitBudget(1500)
        result = collect.collect_serp("seo bureau", country="nl", budget=budget)
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(budget.spent, 600)
        kwargs = self.serp.call_args.kwargs
        self.assertEqual(kwargs["fields"], KEYWORD_DETAIL_SERP_FIELDS)
        self.assertIn("traffic", KEYWORD_DETAIL_SERP_FIELDS)
        self.assertEqual(kwargs["top_positions"], 15)

    def test_budget_cap_skips_steps(self):
        budget = UnitBudget(700)  # overview (92) past, de SERP (30 × 25 = 750) niet meer
        self.assertIsNotNone(collect.collect_overview("x", country="nl", budget=budget))
        self.assertIsNone(collect.collect_serp("x", country="nl", budget=budget))
        self.serp.assert_not_called()
        self.assertEqual(budget.skipped, [collect.SERP_STEP])

        tiny = UnitBudget(40)  # minder dan het minimum van 50 per aanvraag
        self.assertIsNone(collect.collect_overview("x", country="nl", budget=tiny))
        self.assertEqual(tiny.skipped, [collect.OVERVIEW_STEP])

    def test_errors(self):
        self.serp.side_effect = AhrefsServiceError("tijdelijk", code="rate_limited")
        budget = UnitBudget(1500)
        self.assertIsNone(collect.collect_serp("x", country="nl", budget=budget))
        self.assertEqual(budget.skipped, [f"{collect.SERP_STEP} (tijdelijk)"])
        self.overview.side_effect = AhrefsServiceError("nee", code="unauthorized")
        with self.assertRaises(AhrefsServiceError):
            collect.collect_overview("x", country="nl", budget=budget)


class CountWordsTests(_Patched):
    def setUp(self):
        self._patch(collect, "settings", SimpleNamespace(launch_scan_http_concurrency=4))
        self.outcomes = {
            "https://a.nl/": outcome(900),
            "https://b.nl/": outcome(0, status="blocked"),
            "https://c.nl/": outcome(10),  # te dun: herkansing
            "https://d.nl/": outcome(0, status="error"),
        }
        self._patch(collect.pipeline, "fetch_and_extract", Mock(side_effect=lambda url: self.outcomes[url]))
        self.browser = _Browser(html="<html>...</html>")
        self._patch(collect, "BrowserSession", Mock(return_value=self.browser))
        self._patch(collect.pipeline, "outcome_from_html", Mock(return_value=outcome(700)))

    def test_counts_with_browser_retry(self):
        words = collect.count_words(list(self.outcomes) + ["https://a.nl/"])
        self.assertEqual(words, {"https://a.nl/": 900, "https://b.nl/": 700, "https://c.nl/": 700,
                                 "https://d.nl/": None})
        self.assertEqual(self.browser.calls, ["https://b.nl/", "https://c.nl/"])

    def test_without_browser_failures_are_none(self):
        self._patch(collect, "BrowserSession", Mock(return_value=_Browser(available=False)))
        words = collect.count_words(list(self.outcomes))
        self.assertEqual(words, {"https://a.nl/": 900, "https://b.nl/": None, "https://c.nl/": None,
                                 "https://d.nl/": None})
        self.assertEqual(collect.count_words([]), {})


if __name__ == "__main__":
    unittest.main()
