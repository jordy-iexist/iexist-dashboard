"""Posities & klikken van het maandrapport (features/monthly_report/services/positions.py) en hoe
`collect` ze gebruikt (tegel top 10, vasthouden bij opnieuw genereren).

In-memory SQLite. Search Console (`client.search_analytics`, `sites.cached_sites`) en
ProRankTracker (`rankings.organic_rows`, `prt_enrich.collect`) zijn vervangen: geen netwerk.
"""
import unittest
import uuid
from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.models import Base, CompetitorMonitorRun, CustomerWebsite
from app.features.customers import rankings
from app.features.launch_checklist.services import prt_enrich
from app.features.monthly_report.schemas import ReportData
from app.features.monthly_report.services import collect as c
from app.features.monthly_report.services import positions as p
from app.services.search_console import client as gsc
from app.services.search_console import sites as gsc_sites
from app.services.search_console.client import SearchConsoleServiceError

USER = "user-1"
MONTH = "2026-11"
IN_WINDOW = date(2026, 11, 25)
OUT_OF_WINDOW = date(2026, 12, 9)
UTC = timezone.utc
SITE = "sc-domain:klant.nl"


def _now():
    return datetime.now(UTC)


def prt_row(name, rank, monthago=None, *, url=None, volume=None):
    row = {"name": name, "rank": rank, "term_type": "organic", "is_ai_term": 0}
    if monthago is not None:
        row["monthagorank"] = monthago
    if url is not None:
        row["matchedurl"] = url
    if volume is not None:
        row["localmonthlysearches"] = volume
    return row


def serp(keyword, position=None, url=None):
    return {"keyword": keyword, "customer_position": position, "customer_url": url, "results": []}


def query_rows(*items):
    return [{"keys": [q], "clicks": float(cl), "impressions": float(im), "ctr": 0.0, "position": 5.0}
            for q, cl, im in items]


def total_row(clicks):
    return [{"keys": [], "clicks": float(clicks), "impressions": 100.0, "ctr": 0.01, "position": 8.0}]


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        self.customer = CustomerWebsite(id=str(uuid.uuid4()), name="Klant", base_url="https://www.klant.nl/",
                                        domain="klant.nl", created_by=USER, created_at=_now(), updated_at=_now())
        self.db.add(self.customer)
        self.db.commit()

        self._patch(settings, "gsc_data_lag_days", 3)
        self._patch(gsc, "is_configured", Mock(return_value=True))
        self.sites = self._patch(gsc_sites, "cached_sites", Mock(return_value=[
            {"site_url": SITE, "permission": "siteOwner"}]))
        self.analytics = self._patch(gsc, "search_analytics", Mock(side_effect=self._analytics))
        self.organic = self._patch(rankings, "organic_rows", Mock(return_value=("not_tracked", [], None)))
        self.prt = self._patch(prt_enrich, "collect", Mock(return_value=prt_enrich.empty_snapshot("not_tracked")))
        # Antwoorden van Search Console per soort aanroep.
        self.queries = {"current": [], "previous": []}
        self.daily: list = []

    def _analytics(self, site, start, end, *, dimensions=(), row_limit=1, **_kwargs):
        if dimensions == ("query",):
            return self.queries["current" if start.month == 11 else "previous"]
        if dimensions == ("date",):
            return self.daily
        return total_row(100)

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def run_(self, started, keywords, status="done", customer_id=None):
        run = CompetitorMonitorRun(id=str(uuid.uuid4()), customer_website_id=customer_id or self.customer.id,
                                   status=status, trigger="scheduled", keywords=keywords, started_at=started,
                                   finished_at=started, updated_at=started)
        self.db.add(run)
        self.db.commit()
        return run

    def positions(self, today, **kwargs):
        kwargs.setdefault("site_url", SITE)
        return p.collect_positions(self.db, self.customer, MONTH, today, **kwargs)


class SourceTest(_Base):
    def test_prt_inside_window(self):
        self.organic.return_value = ("ok", [
            prt_row("SEO Bureau", 12, 9, url="https://klant.nl/a/", volume=50),
            prt_row("seo  bureau", 4, 15, url="https://klant.nl/seo/", volume=880),
            prt_row("webshop", "NTH", 8, volume=10),
            prt_row("contact", 10, "NTH"),
            prt_row("nieuw", 30, "NoData", volume=5),
        ], None)
        # Monitoring heeft ook een run, maar binnen het venster wint ProRankTracker.
        self.run_(datetime(2026, 11, 20, tzinfo=UTC), [serp("seo bureau", 1)])
        positions, previous_top10 = self.positions(IN_WINDOW, now=datetime(2026, 11, 25, 9, tzinfo=UTC))
        self.assertEqual((positions.state, positions.source, positions.max_position, positions.compared_to),
                         ("ok", "prt", 100, None))
        self.assertEqual(positions.captured_at, datetime(2026, 11, 25, 9, tzinfo=UTC))
        rows = {r.keyword: r for r in positions.keywords}
        self.assertEqual(set(rows), {"SEO Bureau", "webshop", "contact", "nieuw"})
        seo = rows["SEO Bureau"]
        self.assertEqual((seo.position, seo.previous, seo.status, seo.url, seo.volume),
                         (4, 9, "up", "https://klant.nl/seo/", 880))
        self.assertEqual((rows["webshop"].position, rows["webshop"].previous, rows["webshop"].status),
                         (None, 8, "lost"))
        self.assertEqual((rows["contact"].position, rows["contact"].status), (10, "new"))
        self.assertEqual(rows["nieuw"].status, "unknown")
        self.assertEqual(positions.counts.model_dump(),
                         {"top3": 0, "top10": 2, "improved": 1, "declined": 0, "new": 1, "lost": 1})
        self.assertEqual((positions.total, previous_top10), (4, 2))
        self.organic.assert_called_once()

    def test_monitor_outside_window_with_several_runs(self):
        self.run_(datetime(2026, 10, 27, tzinfo=UTC), [serp("seo bureau", 9)])
        self.run_(datetime(2026, 11, 3, 8, tzinfo=UTC), [serp("seo bureau", 7), serp("webshop", 3),
                                                       serp("contact", None)])
        self.run_(datetime(2026, 11, 17, tzinfo=UTC), [serp("seo bureau", 2)], status="failed")
        self.run_(datetime(2026, 11, 24, 8, tzinfo=UTC), [
            serp("SEO bureau", 4, "https://klant.nl/seo/"), serp("webshop", 6), serp("contact", 9),
            serp("later toegevoegd", 2),
        ])
        # Een run van december telt niet mee.
        self.run_(datetime(2026, 12, 1, tzinfo=UTC), [serp("seo bureau", 1)])
        positions, previous_top10 = self.positions(OUT_OF_WINDOW)
        self.organic.assert_not_called()
        self.assertEqual((positions.state, positions.source, positions.max_position, positions.compared_to),
                         ("ok", "monitor", 10, "2026-11-03"))
        self.assertEqual(positions.captured_at, datetime(2026, 11, 24, 8, tzinfo=UTC))
        rows = {r.keyword: (r.position, r.previous, r.status, r.url, r.volume) for r in positions.keywords}
        self.assertEqual(rows, {
            "SEO bureau": (4, 7, "up", "https://klant.nl/seo/", None),
            "webshop": (6, 3, "down", None, None),
            "contact": (9, None, "new", None, None),
            "later toegevoegd": (2, None, "unknown", None, None),
        })
        self.assertEqual((positions.counts.top3, positions.counts.top10, positions.total), (1, 4, 4))
        self.assertEqual(previous_top10, 2)

    def test_monitor_one_run_compares_with_last_run_before_month(self):
        self.run_(datetime(2026, 10, 10, tzinfo=UTC), [serp("seo bureau", 1)])
        self.run_(datetime(2026, 10, 27, tzinfo=UTC), [serp("seo bureau", 5)])
        self.run_(datetime(2026, 10, 30, tzinfo=UTC), [serp("seo bureau", 2)], status="failed")
        self.run_(datetime(2026, 11, 20, tzinfo=UTC), [serp("seo bureau", None)])
        positions, _ = self.positions(OUT_OF_WINDOW)
        self.assertEqual(positions.compared_to, "2026-10-27")
        row = positions.keywords[0]
        self.assertEqual((row.position, row.previous, row.status), (None, 5, "lost"))
        self.assertEqual(positions.counts.lost, 1)

    def test_monitor_single_run_without_earlier_run(self):
        self.run_(datetime(2026, 11, 20, tzinfo=UTC), [serp("seo bureau", 3)])
        positions, previous_top10 = self.positions(OUT_OF_WINDOW)
        self.assertEqual((positions.source, positions.compared_to, positions.keywords[0].status, previous_top10),
                         ("monitor", None, "unknown", None))

    def test_prt_not_tracked_in_window_falls_back_to_monitor(self):
        self.run_(datetime(2026, 11, 20, tzinfo=UTC), [serp("seo bureau", 3)])
        positions, _ = self.positions(IN_WINDOW)
        self.assertEqual((positions.state, positions.source), ("ok", "monitor"))

    def test_no_source(self):
        # Buiten het venster zonder Monitoring-run in de maand (een run van een andere klant telt niet).
        self.run_(datetime(2026, 11, 20, tzinfo=UTC), [serp("seo bureau", 3)], customer_id=str(uuid.uuid4()))
        positions, previous_top10 = self.positions(OUT_OF_WINDOW)
        self.assertEqual((positions.state, positions.source, positions.keywords, previous_top10),
                         ("out_of_window", None, [], None))
        self.assertIn("Monitoring", positions.message)
        # Binnen het venster: de toestand van ProRankTracker.
        positions, _ = self.positions(IN_WINDOW)
        self.assertEqual(positions.state, "not_tracked")
        self.assertIsNotNone(positions.message)
        self.organic.return_value = ("error", [], "kapot")
        self.assertEqual(self.positions(IN_WINDOW)[0].state, "error")


class ClicksTest(_Base):
    def setUp(self):
        super().setUp()
        self.organic.return_value = ("ok", [
            prt_row("SEO  Bureau", 4, 9, volume=100), prt_row("webshop", 8, 8, volume=100),
            prt_row("zeldzaam", 40, 40, volume=10),
        ], None)

    def test_clicks_matched_on_keyword_key(self):
        self.queries["current"] = query_rows(("seo bureau", 30, 400), ("Webshop", 12, 300), ("webshop ", 3, 50),
                                             ("iets anders", 99, 999))
        self.queries["previous"] = query_rows(("seo bureau", 18, 380))
        positions, _ = self.positions(IN_WINDOW)
        self.assertEqual(positions.clicks_state, "ok")
        rows = {r.keyword: (r.clicks, r.clicks_previous, r.impressions) for r in positions.keywords}
        self.assertEqual(rows, {"SEO Bureau": (30, 18, 400), "webshop": (15, 0, 350), "zeldzaam": (0, 0, 0)})
        # Volume gelijk: hoogste klikken eerst.
        self.assertEqual([r.keyword for r in positions.keywords], ["SEO Bureau", "webshop", "zeldzaam"])
        query_calls = [call for call in self.analytics.call_args_list if call.kwargs.get("dimensions") == ("query",)]
        self.assertEqual([call.args for call in query_calls], [
            (SITE, date(2026, 11, 1), date(2026, 11, 22)), (SITE, date(2026, 10, 1), date(2026, 10, 22))])
        self.assertEqual(query_calls[0].kwargs["row_limit"], 5000)

    def test_previous_without_rows_is_unknown(self):
        self.queries["current"] = query_rows(("seo bureau", 30, 400))
        positions, _ = self.positions(IN_WINDOW)
        self.assertEqual([r.clicks_previous for r in positions.keywords], [None, None, None])
        self.assertEqual(positions.keywords[0].clicks, 30)

    def test_gsc_failure_keeps_positions(self):
        self.analytics.side_effect = SearchConsoleServiceError("verlopen", code="token_expired")
        positions, _ = self.positions(IN_WINDOW)
        self.assertEqual((positions.state, positions.clicks_state), ("ok", "token_expired"))
        self.assertEqual([r.clicks for r in positions.keywords], [None, None, None])
        self.analytics.side_effect = RuntimeError("boem")
        with self.assertLogs(p.logger, "ERROR"):
            positions, _ = self.positions(IN_WINDOW)
        self.assertEqual((positions.state, positions.clicks_state), ("ok", "error"))

    def test_without_property(self):
        positions, _ = self.positions(IN_WINDOW, site_url=None, site_state="no_property")
        self.assertEqual(positions.clicks_state, "no_property")
        self.analytics.assert_not_called()

    def test_at_most_100_rows_but_counts_over_all(self):
        self.organic.return_value = ("ok", [prt_row(f"kw {i}", 5, 6, volume=i) for i in range(130)], None)
        positions, _ = self.positions(IN_WINDOW)
        self.assertEqual((len(positions.keywords), positions.total, positions.counts.top10,
                          positions.counts.improved), (100, 130, 130, 130))
        self.assertEqual(positions.keywords[0].keyword, "kw 129")


class TrendTest(_Base):
    def test_six_months_with_unknown_months(self):
        self.daily = [
            {"keys": ["2026-07-03"], "clicks": 10.0, "impressions": 100.0},
            {"keys": ["2026-07-20"], "clicks": 5.0, "impressions": 50.0},
            {"keys": ["2026-09-01"], "clicks": 0.0, "impressions": 7.0},
            {"keys": ["2026-11-02"], "clicks": 40.0, "impressions": 400.0},
        ]
        points = p.clicks_trend(SITE, MONTH, IN_WINDOW)
        self.assertEqual([(m.month, m.clicks, m.impressions) for m in points], [
            ("2026-06", None, None), ("2026-07", 15, 150), ("2026-08", None, None),
            ("2026-09", 0, 7), ("2026-10", None, None), ("2026-11", 40, 400),
        ])
        self.analytics.assert_called_once()
        call = self.analytics.call_args
        self.assertEqual(call.args, (SITE, date(2026, 6, 1), date(2026, 11, 22)))
        self.assertEqual(call.kwargs["dimensions"], ("date",))

    def test_without_property_or_on_error(self):
        self.assertEqual(p.clicks_trend(None, MONTH, IN_WINDOW), [])
        self.analytics.side_effect = SearchConsoleServiceError("x", code="rate_limited")
        points = p.clicks_trend(SITE, MONTH, IN_WINDOW)
        self.assertEqual([m.clicks for m in points], [None] * 6)


class CollectTest(_Base):
    def test_top10_tile_from_monitor_outside_window(self):
        self.run_(datetime(2026, 11, 3, tzinfo=UTC), [serp("a", 12 - 1), serp("b", 3)])
        self.run_(datetime(2026, 11, 24, tzinfo=UTC), [serp("a", 9), serp("b", 3), serp("c", None)])
        data = c.collect(self.db, self.customer, MONTH, today=OUT_OF_WINDOW)
        top10 = data.metrics.top10
        self.assertEqual((top10.state, top10.value, top10.previous, top10.delta, top10.total, top10.total_label),
                         ("ok", 2, 1, 1, 3, "zoekwoorden"))
        self.assertEqual(data.positions.source, "monitor")
        self.assertEqual(len(data.clicks_trend), 6)
        self.assertEqual(data.version, 2)
        ReportData.model_validate(data.model_dump(mode="json"))

    def test_regenerate_keeps_ok_positions(self):
        self.organic.return_value = ("ok", [prt_row("seo", 3, 5, volume=10)], None)
        first = c.collect(self.db, self.customer, MONTH, today=IN_WINDOW)
        self.assertEqual((first.positions.source, first.metrics.top10.value), ("prt", 1))

        # Buiten het venster zonder Monitoring: de eerdere stand blijft staan.
        again = c.collect(self.db, self.customer, MONTH, today=OUT_OF_WINDOW, previous_data=first)
        self.assertEqual((again.positions.state, again.positions.source, again.metrics.top10.value),
                         ("ok", "prt", 1))

        # Binnen het venster met een fout van PRT: ook.
        self.organic.return_value = ("error", [], "kapot")
        again = c.collect(self.db, self.customer, MONTH, today=IN_WINDOW, previous_data=first)
        self.assertEqual((again.positions.source, again.metrics.top10.state), ("prt", "ok"))

    def test_regenerate_keeps_prt_over_monitor(self):
        self.organic.return_value = ("ok", [prt_row("seo", 3, 5, volume=10)], None)
        first = c.collect(self.db, self.customer, MONTH, today=IN_WINDOW)

        self.run_(datetime(2026, 11, 24, tzinfo=UTC), [serp("seo", None), serp("b", None)])
        again = c.collect(self.db, self.customer, MONTH, today=OUT_OF_WINDOW,
                          previous_data=first.model_dump(mode="json"))
        self.assertEqual((again.positions.source, again.metrics.top10.value, again.metrics.top10.total),
                         ("prt", 1, 1))

        # Een eerdere Monitoring-stand wordt wel vervangen door een nieuwe.
        monitor = again.model_copy(update={"positions": again.positions.model_copy(update={"source": "monitor"}),
                                           "metrics": again.metrics.model_copy(update={"top10": c.Metric(
                                               state="ok", value=7)})})
        later = c.collect(self.db, self.customer, MONTH, today=OUT_OF_WINDOW, previous_data=monitor)
        self.assertEqual((later.positions.source, later.positions.total, later.metrics.top10.value), ("monitor", 2, 0))

    def test_positions_failure_never_raises(self):
        with patch.object(c, "collect_positions", Mock(side_effect=RuntimeError("boem"))), \
                self.assertLogs(c.logger, "ERROR"):
            data = c.collect(self.db, self.customer, MONTH, today=OUT_OF_WINDOW)
        self.assertEqual((data.positions.state, data.metrics.top10.state), ("error", "error"))


if __name__ == "__main__":
    unittest.main()
