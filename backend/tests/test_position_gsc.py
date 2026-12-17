"""Scherm Posities: schatting uit Search Console (features/customers/services/position_gsc).

In-memory SQLite; Search Console (`is_configured`, `cached_sites`, `search_analytics_all`) is
altijd vervangen, dus geen netwerk.
"""
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CustomerWebsite
from app.features.customers import search_console_insights
from app.features.customers.services import position_gsc
from app.features.customers.services.position_gsc import aggregate_queries, positions_search_console
from app.features.customers.services.position_history import PositionRow, store_positions
from app.services.search_console.client import SearchConsoleServiceError

NOW = datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)
DAY = date(2026, 12, 17)
SITES = [{"site_url": "sc-domain:klant.nl", "permission": "siteOwner"}]
NL = "Nederland|Google.nl"


def _q(query, impressions, position, clicks=0):
    return {"keys": [query], "clicks": float(clicks), "impressions": float(impressions), "ctr": 0.0,
            "position": float(position)}


class AggregateTest(unittest.TestCase):
    def test_sums_duplicates_weighted_by_impressions(self):
        result = aggregate_queries([
            _q("SEO  Bureau", 10, 45, clicks=1), _q("seo bureau", 30, 41, clicks=2), _q("leeg", 0, 5),
        ])
        self.assertEqual(set(result), {"seo bureau"})
        self.assertEqual(result["seo bureau"]["impressions"], 40)
        self.assertEqual(result["seo bureau"]["clicks"], 3)
        self.assertAlmostEqual(result["seo bureau"]["position"], (10 * 45 + 30 * 41) / 40)


class PositionsSearchConsoleTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.customer = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer, name="Klant", base_url="https://www.klant.nl/",
                                   domain="klant.nl", created_by="u", created_at=NOW, updated_at=NOW))
            db.commit()
        search_console_insights.clear_cache()
        self.addCleanup(search_console_insights.clear_cache)
        configured = patch.object(position_gsc.gsc, "is_configured", return_value=True)
        configured.start()
        self.addCleanup(configured.stop)
        sites = patch.object(position_gsc.gsc_sites, "cached_sites", return_value=SITES)
        self.sites = sites.start()
        self.addCleanup(sites.stop)
        analytics = patch.object(position_gsc.gsc, "search_analytics_all", return_value=([], False))
        self.analytics = analytics.start()
        self.addCleanup(analytics.stop)

    def store(self, day, *rows):
        with self.Session() as db:
            store_positions(db, self.customer, list(rows), day)
            db.commit()

    def run_it(self):
        with self.Session() as db:
            customer = db.get(CustomerWebsite, self.customer)
            return positions_search_console(db, customer, today=DAY)

    def test_matches_on_keyword_and_applies_rules(self):
        # "seo": eerder volume 10, nu 1000 → het volume van de laatste rij telt.
        self.store(DAY - timedelta(days=5), PositionRow("seo", None, volume=10, location="Nederland", engine="Google.nl"))
        self.store(DAY, PositionRow("seo", None, volume=1000, location="Nederland", engine="Google.nl"),
                   PositionRow("SEO bureau", None, volume=1000, location="Nederland", engine="Google.nl"),
                   PositionRow("webdesign putten", None, volume=50, location="Nederland", engine="Google.nl"),
                   PositionRow("webdesign putten", None, volume=50, location="Putten", engine="Google.nl"),
                   PositionRow("niet in gsc", None, volume=100, location="Nederland", engine="Google.nl"))
        self.analytics.return_value = ([
            _q("seo bureau", 10, 45, clicks=1), _q("Seo  Bureau", 30, 41, clicks=2),  # slechter dan 30
            _q("webdesign putten", 20, 8, clicks=4),  # 30 of beter, 20 ≥ 10% van 50 × 28/30
            _q("seo", 17, 3),  # 30 of beter, maar 17 < 10% van 1000 × 28/30: lokaal gemiddelde
            _q("iets anders", 500, 2),
        ], False)
        result = self.run_it()
        self.assertEqual((result["state"], result["message"], result["days"]), ("ok", None, 28))
        self.assertEqual(result["keywords"], {
            f"seo bureau|{NL}": {"position": 42.0, "impressions": 40, "clicks": 3},
            f"webdesign putten|{NL}": {"position": 8.0, "impressions": 20, "clicks": 4},
            "webdesign putten|Putten|Google.nl": {"position": 8.0, "impressions": 20, "clicks": 4},
        })
        site_url, start, end = self.analytics.call_args.args
        self.assertEqual(site_url, "sc-domain:klant.nl")
        self.assertEqual((end - start).days + 1, 28)
        self.assertEqual(self.analytics.call_args.kwargs["dimensions"], ("query",))
        self.assertEqual(self.analytics.call_args.kwargs["max_rows"], position_gsc.QUERY_MAX_ROWS)

    def test_better_than_30_without_volume_counts(self):
        self.store(DAY, PositionRow("zonder volume", None))
        self.analytics.return_value = ([_q("zonder volume", 2, 12.34)], False)
        self.assertEqual(self.run_it()["keywords"], {"zonder volume||": {"position": 12.3, "impressions": 2, "clicks": 0}})

    def test_cached_for_an_hour(self):
        self.store(DAY, PositionRow("een", None))
        self.analytics.return_value = ([_q("een", 5, 50)], False)
        self.assertEqual(len(self.run_it()["keywords"]), 1)
        # Nieuw zoekwoord erbij: de koppeling gebeurt opnieuw, Search Console niet.
        self.store(DAY, PositionRow("twee", None))
        self.analytics.return_value = ([_q("een", 5, 50), _q("twee", 5, 50)], False)
        self.assertEqual(len(self.run_it()["keywords"]), 1)
        self.analytics.assert_called_once()

    def test_not_configured(self):
        with patch.object(position_gsc.gsc, "is_configured", return_value=False):
            result = self.run_it()
        self.assertEqual((result["state"], result["keywords"]), ("not_configured", {}))
        self.assertIn("GSC_CLIENT_ID", result["message"])
        self.analytics.assert_not_called()

    def test_no_property(self):
        self.sites.return_value = [{"site_url": "sc-domain:ander.nl", "permission": "siteOwner"}]
        result = self.run_it()
        self.assertEqual((result["state"], result["keywords"]), ("no_property", {}))
        self.assertEqual(result["message"], search_console_insights.STATE_MESSAGES["no_property"])
        self.analytics.assert_not_called()

    def test_token_expired_from_sites(self):
        self.sites.side_effect = SearchConsoleServiceError("verlopen", "token_expired")
        result = self.run_it()
        self.assertEqual((result["state"], result["keywords"]), ("token_expired", {}))
        self.assertEqual(result["message"], search_console_insights.STATE_MESSAGES["token_expired"])

    def test_error_is_not_cached(self):
        self.store(DAY, PositionRow("een", None))
        self.analytics.side_effect = SearchConsoleServiceError("Boem", "gsc_error")
        result = self.run_it()
        self.assertEqual((result["state"], result["message"], result["keywords"]), ("error", "Boem", {}))
        self.analytics.side_effect = None
        self.analytics.return_value = ([_q("een", 5, 50)], False)
        self.assertEqual(self.run_it()["state"], "ok")
        self.assertEqual(self.analytics.call_count, 2)

    def test_manual_property_inaccessible(self):
        with self.Session() as db:
            db.get(CustomerWebsite, self.customer).gsc_property = "https://oud.klant.nl/"
            db.commit()
        self.analytics.side_effect = SearchConsoleServiceError("Geen toegang", "forbidden")
        result = self.run_it()
        self.assertEqual((result["state"], result["keywords"]), ("property_inaccessible", {}))
        self.sites.assert_called_with(refresh=True)


if __name__ == "__main__":
    unittest.main()
