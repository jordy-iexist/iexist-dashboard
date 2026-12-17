"""Positiegeschiedenis per zoekwoord (features/customers/services/position_history).

`rows_to_positions` is puur; opslaan en uitrekenen draaien tegen een in-memory SQLite-database.
Ook de koppeling met de dagelijkse ronde (`refresh_all`, `refresh_customer`) met een vervangen
`organic_rows` (geen netwerk).
"""
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import (
    Base,
    CustomerKeywordPosition,
    CustomerRankSnapshot,
    CustomerWebsite,
    GoogleUpdate,
)
from app.features.agency_overview.services import rank_snapshots
from app.features.customers.services import position_history
from app.features.customers.services.position_history import (
    DEPTH_LIMIT,
    DEPTH_LIMIT_SINCE,
    PositionRow,
    depth_on,
    local_today,
    positions_payload,
    rows_to_positions,
    store_positions,
)

NOW = datetime(2026, 12, 17, 6, 0, tzinfo=timezone.utc)
DAY = date(2026, 12, 17)


def _term(name, rank, *, week="NTH", month="NTH", url="https://klant.nl/a/", ai=0, term_type="organic",
          engine="Google.nl", location="Nederland", volume="100", term_id=1):
    return {
        "name": name, "rank": rank, "weekagorank": week, "monthagorank": month, "matchedurl": url,
        "engine": engine, "location": location, "term_type": term_type, "is_ai_term": ai,
        "localmonthlysearches": volume, "url_term_id": term_id, "url_id": 9,
    }


def _session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False)


def _customer(db, url="https://klant.nl/"):
    cid = str(uuid.uuid4())
    db.add(CustomerWebsite(id=cid, name="Klant", base_url=url, domain=url, created_by="u",
                           created_at=NOW, updated_at=NOW))
    db.commit()
    return cid


class RowsToPositionsTest(unittest.TestCase):
    def test_nth_becomes_none(self):
        rows = rows_to_positions([_term("weg", "NTH", week="12", month="NTH", url="None")])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertIsNone(row.position)
        self.assertEqual((row.week_ago_position, row.month_ago_position), (12, None))
        self.assertIsNone(row.url)
        self.assertEqual((row.location, row.engine, row.volume, row.prt_url_term_id),
                         ("Nederland", "Google.nl", 100, 1))

    def test_ai_terms_are_dropped(self):
        rows = rows_to_positions([_term("een", "3"), _term("ai", "1", ai=1), _term("x", "1", term_type="ai")])
        self.assertEqual([row.keyword for row in rows], ["een"])

    def test_duplicate_terms_keep_best_position(self):
        rows = rows_to_positions([
            _term("Advocaat  Arbeidsrecht", "11"), _term("advocaat arbeidsrecht", "4", term_id=2),
            _term("advocaat arbeidsrecht", "NTH"), _term("advocaat arbeidsrecht", "30", engine="Mobile"),
        ])
        by_engine = {row.engine: row for row in rows}
        self.assertEqual(len(rows), 2)
        self.assertEqual((by_engine["Google.nl"].position, by_engine["Google.nl"].prt_url_term_id), (4, 2))
        self.assertEqual(by_engine["Mobile"].position, 30)

    def test_local_today_uses_amsterdam(self):
        # 23:30 UTC op 31 december is in Amsterdam al 1 januari.
        self.assertEqual(local_today(datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)), date(2027, 1, 1))


class StorePositionsTest(unittest.TestCase):
    def setUp(self):
        self.Session = _session()
        with self.Session() as db:
            self.customer = _customer(db)

    def rows(self):
        with self.Session() as db:
            return db.query(CustomerKeywordPosition).order_by(CustomerKeywordPosition.keyword_key).all()

    def test_upsert_same_day_twice(self):
        with self.Session() as db:
            store_positions(db, self.customer, [PositionRow("Een", 5, url="https://klant.nl/a/")], DAY)
            db.commit()
            store_positions(db, self.customer, [PositionRow("een", 3, url="https://klant.nl/b/"),
                                                PositionRow("twee", None)], DAY)
            db.commit()
        rows = self.rows()
        self.assertEqual([(r.keyword_key, r.position, r.url) for r in rows],
                         [("een", 3, "https://klant.nl/b/"), ("twee", None, None)])
        self.assertEqual(rows[0].source, "daily")

    def test_backfill_does_not_overwrite(self):
        with self.Session() as db:
            store_positions(db, self.customer, [PositionRow("een", 5)], DAY)
            store_positions(db, self.customer, [PositionRow("een", 40), PositionRow("twee", 7)], DAY,
                            source="backfill")
            db.commit()
        rows = self.rows()
        self.assertEqual([(r.keyword_key, r.position, r.source) for r in rows],
                         [("een", 5, "daily"), ("twee", 7, "backfill")])

    def test_check_overwrites_and_sets_tracker(self):
        with self.Session() as db:
            store_positions(db, self.customer, [PositionRow("een", 5)], DAY, tracker="dataforseo", source="check")
            store_positions(db, self.customer, [PositionRow("een", 2)], DAY, tracker="dataforseo", source="check")
            db.commit()
        rows = self.rows()
        self.assertEqual([(r.position, r.tracker, r.source) for r in rows], [(2, "dataforseo", "check")])

    def test_rejects_unknown_tracker_and_source(self):
        with self.Session() as db:
            with self.assertRaises(ValueError):
                store_positions(db, self.customer, [PositionRow("een", 1)], DAY, tracker="semrush")
            with self.assertRaises(ValueError):
                store_positions(db, self.customer, [PositionRow("een", 1)], DAY, source="x")

    def test_empty_keyword_is_skipped(self):
        with self.Session() as db:
            self.assertEqual(store_positions(db, self.customer, [PositionRow("  ", 1)], DAY), 0)


class DepthTest(unittest.TestCase):
    def test_depth_on(self):
        self.assertEqual(DEPTH_LIMIT_SINCE, date(2026, 12, 16))
        self.assertEqual(DEPTH_LIMIT, 30)
        self.assertEqual(depth_on(date(2026, 12, 15)), 100)
        self.assertEqual(depth_on(date(2026, 12, 16)), 30)
        self.assertEqual(depth_on(date(2027, 1, 1)), 30)

    def test_delta_rules(self):
        before, after = date(2026, 12, 10), date(2026, 12, 17)
        delta = position_history._delta
        self.assertEqual(delta(12, before, 4, after), (8, False))
        self.assertEqual(delta(None, before, None, after), (0, False))
        self.assertEqual(delta(12, before, None, after), (-19, True))
        self.assertEqual(delta(45, before, None, after), (None, False))
        self.assertEqual(delta(30, before, None, after), (-1, True))
        self.assertEqual(delta(None, before, 25, after), (76, True))
        self.assertEqual(delta(None, after, 25, after), (6, True))
        self.assertEqual(delta(None, after, 44, after), (None, False))
        # Vóór 16 dec verandert niets: leeg telt als 101.
        self.assertEqual(delta(8, date(2026, 11, 1), None, before), (8 - 101, True))


class PayloadTest(unittest.TestCase):
    def setUp(self):
        self.Session = _session()
        with self.Session() as db:
            self.customer = _customer(db)
        patcher = patch.object(position_history.prt, "is_configured", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def store(self, day, *rows, tracker="prt"):
        with self.Session() as db:
            store_positions(db, self.customer, list(rows), day, tracker=tracker)
            db.commit()

    def payload(self, days=30):
        with self.Session() as db:
            return positions_payload(db, self.customer, days=days)

    def keyword(self, payload, name):
        return next(item for item in payload["keywords"] if item["keyword"] == name)

    def test_empty_table_not_configured(self):
        with patch.object(position_history.prt, "is_configured", return_value=False):
            payload = self.payload()
        self.assertEqual(payload["state"], "not_configured")
        self.assertIn("PRORANKTRACKER", payload["message"])
        self.assertEqual(payload["keywords"], [])
        self.assertEqual(payload["summary"]["keywords"], 0)

    def test_empty_table_uses_snapshot_state(self):
        with self.Session() as db:
            db.add(CustomerRankSnapshot(customer_website_id=self.customer, state="error", message="Timeout.",
                                        drops=[], fetched_at=NOW, created_at=NOW, updated_at=NOW))
            db.commit()
        payload = self.payload()
        self.assertEqual((payload["state"], payload["message"]), ("error", "Timeout."))
        self.assertIsNotNone(payload["fetched_at"])

    def test_empty_table_without_snapshot_is_not_tracked(self):
        payload = self.payload()
        self.assertEqual(payload["state"], "not_tracked")
        self.assertEqual(payload["message"], position_history.NO_HISTORY_MESSAGE)

    def test_delta_from_own_series(self):
        self.store(DAY - timedelta(days=30), PositionRow("een", 12))
        self.store(DAY - timedelta(days=6), PositionRow("een", 9))  # 7 dagen − 1: telt nog mee
        self.store(DAY, PositionRow("een", 4, week_ago_position=50, month_ago_position=60))
        item = self.keyword(self.payload(), "een")
        self.assertEqual((item["delta_7"], item["delta_30"], item["delta_source"]), (5, 8, "own"))
        self.assertEqual((item["delta_7_min"], item["delta_30_min"]), (False, False))
        # De vergelijking is de gevonden rij (6 dagen terug), niet de PRT-waarde.
        self.assertEqual(item["ago_7"], {"date": (DAY - timedelta(days=6)).isoformat(), "position": 9})
        self.assertEqual(item["ago_30"], {"date": (DAY - timedelta(days=30)).isoformat(), "position": 12})

    def test_delta_falls_back_to_prt(self):
        self.store(DAY, PositionRow("een", 4, week_ago_position=6, month_ago_position=10),
                   PositionRow("twee", None, month_ago_position=8), PositionRow("drie", 3))
        payload = self.payload()
        een = self.keyword(payload, "een")
        self.assertEqual((een["delta_7"], een["delta_30"], een["delta_source"]), (2, 6, "prt"))
        # Na 16 dec niet meer gezien: telt als 31, dus minstens 23 gedaald.
        twee = self.keyword(payload, "twee")
        self.assertEqual((twee["delta_30"], twee["delta_30_min"]), (8 - 31, True))
        self.assertEqual(twee["ago_30"], {"date": (DAY - timedelta(days=30)).isoformat(), "position": 8})
        self.assertIsNone(twee["ago_7"])
        drie = self.keyword(payload, "drie")
        self.assertEqual((drie["delta_7"], drie["delta_30"], drie["delta_source"]), (None, None, None))
        summary = payload["summary"]
        self.assertEqual((summary["up"], summary["down"]), (1, 1))
        # Paren met een positie nu én toen: alleen "een" (10 → 4).
        self.assertEqual(summary["avg_position_delta"], 6.0)
        self.assertEqual((summary["top3"], summary["top3_delta"]), (1, 1))

    def test_depth_limit_always_in_payload(self):
        limit = {"since": "2026-12-16", "depth": 30}
        self.assertEqual(self.payload()["depth_limit"], limit)  # lege tabel
        self.store(DAY, PositionRow("een", 3))
        self.assertEqual(self.payload()["depth_limit"], limit)

    def test_dropped_out_within_depth_is_lower_bound(self):
        # 12 → niet gezien na 16 dec: 12 − 31 = −19, minstens.
        self.store(DAY - timedelta(days=7), PositionRow("een", 12))
        self.store(DAY, PositionRow("een", None))
        item = self.keyword(self.payload(), "een")
        self.assertEqual((item["delta_7"], item["delta_7_min"]), (-19, True))
        self.assertEqual(item["ago_7"], {"date": (DAY - timedelta(days=7)).isoformat(), "position": 12})
        self.assertIsNone(item["ago_30"])
        self.assertEqual(self.payload()["summary"]["down"], 0)  # down volgt delta_30 (geen vergelijking)

    def test_dropped_out_beyond_depth_is_unknown(self):
        # 45 → niet gezien na 16 dec: was al buiten de 30, dus niet te zeggen.
        self.store(DAY - timedelta(days=7), PositionRow("een", 45))
        self.store(DAY, PositionRow("een", None))
        item = self.keyword(self.payload(), "een")
        self.assertEqual((item["delta_7"], item["delta_7_min"]), (None, False))
        self.assertEqual(item["ago_7"], {"date": (DAY - timedelta(days=7)).isoformat(), "position": 45})

    def test_new_entry_before_limit_counts_from_101(self):
        # Niet in de top 100 vóór 16 dec → 25: 101 − 25 = +76, minstens.
        self.store(DAY - timedelta(days=30), PositionRow("een", None))
        self.store(DAY, PositionRow("een", 25))
        item = self.keyword(self.payload(), "een")
        self.assertEqual((item["delta_30"], item["delta_30_min"]), (76, True))
        self.assertEqual(item["ago_30"], {"date": (DAY - timedelta(days=30)).isoformat(), "position": None})
        self.assertEqual(self.payload()["summary"]["up"], 1)

    def test_new_entry_after_limit_beyond_depth_is_unknown(self):
        # Niet gezien na 16 dec → 44 (PRT geeft het nog door): niet te zeggen.
        self.store(DAY - timedelta(days=1), PositionRow("een", None))
        self.store(DAY + timedelta(days=6), PositionRow("een", 44))
        item = self.keyword(self.payload(), "een")
        self.assertEqual((item["position"], item["delta_7"], item["delta_7_min"]), (44, None, False))

    def test_both_empty_is_zero_and_both_known_plain(self):
        self.store(DAY - timedelta(days=30), PositionRow("leeg", None), PositionRow("ver", 80))
        self.store(DAY, PositionRow("leeg", None), PositionRow("ver", 69))
        payload = self.payload()
        leeg = self.keyword(payload, "leeg")
        self.assertEqual((leeg["delta_30"], leeg["delta_30_min"]), (0, False))
        # Beide bekend: gewoon het verschil, ook boven de 30.
        ver = self.keyword(payload, "ver")
        self.assertEqual((ver["delta_30"], ver["delta_30_min"]), (11, False))
        summary = payload["summary"]
        self.assertEqual((summary["up"], summary["down"], summary["avg_position_delta"]), (1, 0, 11.0))

    def test_summary_skips_unknown_deltas(self):
        self.store(DAY - timedelta(days=30), PositionRow("weg", 3), PositionRow("ver", 45))
        self.store(DAY, PositionRow("weg", None), PositionRow("ver", None))
        payload = self.payload()
        self.assertEqual(self.keyword(payload, "weg")["delta_30"], 3 - 31)
        self.assertIsNone(self.keyword(payload, "ver")["delta_30"])
        summary = payload["summary"]
        self.assertEqual((summary["up"], summary["down"]), (0, 1))
        self.assertEqual(summary["top3_delta"], -1)

    def test_prt_fallback_uses_date_minus_days(self):
        # PRT-waarden bij de laatste rij: de vergelijkingsdag is laatste rij − 7 / − 30.
        self.store(DAY, PositionRow("een", None, week_ago_position=20, month_ago_position=40))
        item = self.keyword(self.payload(), "een")
        self.assertEqual(item["delta_source"], "prt")
        self.assertEqual((item["delta_7"], item["delta_7_min"]), (20 - 31, True))
        self.assertEqual(item["ago_7"], {"date": (DAY - timedelta(days=7)).isoformat(), "position": 20})
        # 40 ligt buiten de 30 van vandaag: niet te zeggen.
        self.assertEqual((item["delta_30"], item["delta_30_min"]), (None, False))
        self.assertEqual(item["ago_30"], {"date": (DAY - timedelta(days=30)).isoformat(), "position": 40})

    def test_delta_ignores_rows_more_than_a_day_off(self):
        self.store(DAY - timedelta(days=9), PositionRow("een", 20))
        self.store(DAY, PositionRow("een", 4, week_ago_position=6))
        self.assertEqual(self.keyword(self.payload(), "een")["delta_source"], "prt")

    def test_url_changes(self):
        self.store(DAY - timedelta(days=3), PositionRow("een", 5, url="https://klant.nl/a/"))
        self.store(DAY - timedelta(days=2), PositionRow("een", None))
        self.store(DAY - timedelta(days=1), PositionRow("een", 6, url="https://klant.nl/b/"))
        self.store(DAY, PositionRow("een", 6, url="https://klant.nl/b/"))
        item = self.keyword(self.payload(), "een")
        self.assertEqual(item["url_changes"], [{
            "date": (DAY - timedelta(days=1)).isoformat(),
            "from_url": "https://klant.nl/a/", "to_url": "https://klant.nl/b/",
        }])
        self.assertEqual(item["best_position"], 5)
        self.assertEqual(item["best_date"], (DAY - timedelta(days=3)).isoformat())
        self.assertEqual([p["position"] for p in item["series"]], [5, None, 6, 6])

    def test_average_series_and_period(self):
        self.store(DAY - timedelta(days=40), PositionRow("een", 50))
        self.store(DAY - timedelta(days=2), PositionRow("een", 4), PositionRow("twee", 10), PositionRow("drie", None))
        self.store(DAY, PositionRow("een", 2), PositionRow("twee", None))
        payload = self.payload()
        self.assertEqual(payload["average_series"], [
            {"date": (DAY - timedelta(days=2)).isoformat(), "avg_position": 7.0},
            {"date": (DAY - timedelta(days=1)).isoformat(), "avg_position": None},
            {"date": DAY.isoformat(), "avg_position": 2.0},
        ])
        self.assertEqual(payload["first_date"], (DAY - timedelta(days=40)).isoformat())
        self.assertEqual(len(self.payload(days=90)["average_series"]), 41)

    def test_keywords_latest_row_any_tracker_sorted_by_volume(self):
        self.store(DAY - timedelta(days=3), PositionRow("dfs", 8, volume=500), tracker="dataforseo")
        self.store(DAY, PositionRow("prt", 3, volume=50, location="Nederland", engine="Google.nl"),
                   PositionRow("zonder", 1))
        payload = self.payload()
        self.assertEqual(payload["state"], "ok")
        self.assertEqual([item["keyword"] for item in payload["keywords"]], ["dfs", "prt", "zonder"])
        dfs = payload["keywords"][0]
        self.assertEqual((dfs["tracker"], dfs["checked_at"]), ("dataforseo", (DAY - timedelta(days=3)).isoformat()))
        self.assertEqual(payload["keywords"][1]["key"], "prt|Nederland|Google.nl")
        summary = payload["summary"]
        self.assertEqual((summary["keywords"], summary["avg_position"], summary["top3"], summary["top10"]),
                         (3, 4.0, 2, 3))
        self.assertIsNone(summary["top3_delta"])

    def test_old_keywords_fall_out_of_period(self):
        self.store(DAY - timedelta(days=45), PositionRow("weg", 3))
        self.store(DAY, PositionRow("een", 3))
        self.assertEqual([item["keyword"] for item in self.payload()["keywords"]], ["een"])
        self.assertEqual(len(self.payload(days=90)["keywords"]), 2)

    def test_updates_in_period(self):
        with self.Session() as db:
            for uid, title, started in (("a", "Core update", datetime(2026, 12, 10, 18, tzinfo=timezone.utc)),
                                        ("b", "Oud", datetime(2026, 10, 1, tzinfo=timezone.utc)),
                                        ("c", "Zonder datum", None)):
                db.add(GoogleUpdate(id=uid, title=title, kind="core", status="done", started_at=started,
                                    notes=[], created_at=NOW, updated_at=NOW))
            db.commit()
        self.store(DAY, PositionRow("een", 3))
        self.assertEqual(self.payload()["updates"], [{"date": "2026-12-10", "name": "Core update"}])


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.Session = _session()
        # Het automatisch terugvullen nooit echt inplannen (Redis/Celery); zie test_position_backfill.
        backfills = patch.object(rank_snapshots, "_start_backfills")
        self.start_backfills = backfills.start()
        self.addCleanup(backfills.stop)
        with self.Session() as db:
            self.ok = _customer(db, "https://ok.nl/")
            self.other = _customer(db, "https://ander.nl/")

    def fake_rows(self, base_url):
        if "ok.nl" in base_url:
            return "ok", [_term("een", "3", month="9"), _term("twee", "NTH")], None
        return "ok", [_term("drie", "1")], None

    def positions(self):
        with self.Session() as db:
            return {(r.customer_website_id, r.keyword_key): r for r in db.query(CustomerKeywordPosition).all()}

    def test_refresh_all_stores_positions(self):
        with patch.object(rank_snapshots, "organic_rows", side_effect=self.fake_rows), self.Session() as db:
            counts = rank_snapshots.refresh_all(db, now=NOW)
        self.assertEqual(counts["ok"], 2)
        positions = self.positions()
        self.assertEqual(len(positions), 3)
        een = positions[(self.ok, "een")]
        self.assertEqual((een.date, een.position, een.month_ago_position, een.tracker, een.source),
                         (DAY, 3, 9, "prt", "daily"))

    def test_refresh_all_survives_failing_store(self):
        def flaky(db, customer_id, rows, day, **kwargs):
            if customer_id == self.ok:
                raise RuntimeError("kapot")
            return store_positions(db, customer_id, rows, day, **kwargs)

        with patch.object(rank_snapshots, "organic_rows", side_effect=self.fake_rows), \
                patch.object(rank_snapshots, "store_positions", side_effect=flaky), \
                self.Session() as db, self.assertLogs(rank_snapshots.logger, "ERROR"):
            counts = rank_snapshots.refresh_all(db, now=NOW)
        self.assertEqual(counts["ok"], 2)
        with self.Session() as db:
            self.assertEqual(db.query(CustomerRankSnapshot).count(), 2)
        # De andere klant is wel opgeslagen.
        self.assertEqual(list(self.positions()), [(self.other, "drie")])

    def test_refresh_customer_only_that_customer(self):
        with patch.object(rank_snapshots, "organic_rows", side_effect=self.fake_rows) as rows, \
                self.Session() as db:
            result = rank_snapshots.refresh_customer(db, self.ok, now=NOW)
        self.assertEqual(result, {"state": "ok", "message": None})
        self.assertEqual(rows.call_count, 1)
        self.assertEqual({cid for cid, _ in self.positions()}, {self.ok})
        with self.Session() as db:
            self.assertEqual(db.get(CustomerRankSnapshot, self.ok).keywords, 2)


if __name__ == "__main__":
    unittest.main()
