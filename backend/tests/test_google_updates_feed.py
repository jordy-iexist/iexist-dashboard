"""Statusfeed verwerken (features/google_updates/services/feed).

`parse_incident` op de echte vormen uit incidents.json; `sync_feed` op in-memory SQLite met een
nep-feed (httpx.MockTransport), dus geen netwerk.
"""
import copy
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, GoogleUpdate
from app.features.google_updates.services import feed
from app.services.google_search_status import client as status_client
from app.services.google_search_status.client import GoogleSearchStatusError

NOW = datetime(2026, 12, 7, 6, 30, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 8, 6, 30, tzinfo=timezone.utc)
CORE_DOC = "https://developers.google.com/search/docs/appearance/core-updates"


def _utc(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc)


# Aangekondigd: alleen een "Preannounced"-notitie en GEEN sleutel `end`.
ANNOUNCED = {
    "id": "AXrqxXXdtSjj3672ux7X",
    "begin": "2026-11-24T15:02:00+00:00",
    "created": "2026-11-24T15:03:11+00:00",
    "modified": "2026-11-24T15:03:11+00:00",
    "external_desc": "December 2026 core update",
    "updates": [{
        "created": "2026-11-24T15:03:11+00:00",
        "modified": "2026-11-24T15:03:11+00:00",
        "when": "2026-11-24T15:03:11+00:00",
        "text": ("Preannounced the December 2026 core update, which focuses on multiple improvements. "
                 f"Our guidance about general core updates <{CORE_DOC}> applies. "
                 "This update is scheduled to be released in December 2026."),
        "status": "SERVICE_INFORMATION",
    }],
    "service_name": "Ranking",
    "affected_products": [{"title": "Ranking", "id": "rGHU1u87FJnkP6W2GwMi"}],
}

# Lopend: een "Released"-notitie, geen `end`.
ROLLING = {
    "id": "WLxcJyC6jMWMfryxsKMc",
    "begin": "2026-11-10T18:06:00+00:00",
    "created": "2026-11-10T18:07:10+00:00",
    "modified": "2026-11-10T18:07:10+00:00",
    "external_desc": "November 2026 core update",
    "updates": [{
        "created": "2026-11-10T18:07:10+00:00",
        "modified": "2026-11-10T18:07:10+00:00",
        "when": "2026-11-10T18:07:10+00:00",
        "text": (f"Released the November 2026 core update <{CORE_DOC}>, which applies globally and to all "
                 "languages. The rollout may take up to 2 weeks to complete."),
        "status": "SERVICE_INFORMATION",
    }],
    "service_name": "Ranking",
    "affected_products": [{"title": "Ranking", "id": "rGHU1u87FJnkP6W2GwMi"}],
}

# Afgerond: `end` gevuld en een AVAILABLE-notitie (nieuwste eerst).
DONE = {
    **ROLLING,
    "end": "2026-11-24T14:03:00+00:00",
    "modified": "2026-11-24T14:38:00+00:00",
    "updates": [
        {"created": "2026-11-24T14:03:26+00:00", "modified": "2026-11-24T14:38:00+00:00",
         "when": "2026-11-24T14:03:26+00:00", "text": "The rollout was complete as of November 24, 2026.",
         "status": "AVAILABLE"},
        *ROLLING["updates"],
    ],
}

SERVING = {
    "id": "TZF4pLmbzFdoBPP6o3iv",
    "begin": "2026-02-25T03:55:00+00:00",
    "end": "2026-02-25T04:10:00+00:00",
    "modified": "2026-02-25T06:34:29+00:00",
    "external_desc": "Serving was experiencing an issue",
    "updates": [{"when": "2026-02-25T06:33:39+00:00", "text": "Serving was experiencing an issue.",
                 "status": "SERVICE_DISRUPTION"}],
    "service_name": "Serving",
}

DISCOVER = {
    "id": "mYbNTqV1ytDc2fA8hUz4",
    "begin": "2026-02-05T17:00:00+00:00",
    "end": "2026-02-27T10:00:00+00:00",
    "modified": "2026-02-27T10:03:01+00:00",
    "external_desc": "February 2026 Discover update",
    "updates": [
        {"when": "2026-02-27T10:02:36+00:00", "text": "The rollout was complete as of February 27, 2026.",
         "status": "AVAILABLE"},
        {"when": "2026-02-05T17:03:04+00:00", "status": "SERVICE_INFORMATION",
         "text": ("Released the February 2026 Discover core update "
                  "<https://developers.google.com/search/blog/2026/02/discover-core-update>. See "
                  f"<{CORE_DOC}> and <https://developers.google.com/search/docs/appearance/google-discover>.")},
    ],
    "service_name": "Ranking",
}


class ParseIncidentTests(unittest.TestCase):
    def test_announced_without_end(self):
        self.assertNotIn("end", ANNOUNCED)
        update = feed.parse_incident(ANNOUNCED)
        self.assertEqual(update.id, "AXrqxXXdtSjj3672ux7X")
        self.assertEqual(update.title, "December 2026 core update")
        self.assertEqual(update.kind, "core")
        self.assertEqual(update.status, "announced")
        self.assertIsNone(update.started_at)
        self.assertIsNone(update.ended_at)
        self.assertEqual(update.announced_at, _utc("2026-11-24T15:03:11+00:00"))
        self.assertEqual(update.feed_modified_at, _utc("2026-11-24T15:03:11+00:00"))
        self.assertEqual(update.announced_at.tzinfo, timezone.utc)
        self.assertEqual(len(update.notes), 1)
        self.assertEqual(set(update.notes[0]), {"when", "status", "text"})
        self.assertEqual(update.notes[0]["when"], "2026-11-24T15:03:11+00:00")

    def test_rolling_with_released(self):
        update = feed.parse_incident(ROLLING)
        self.assertEqual(update.status, "rolling")
        self.assertEqual(update.started_at, _utc("2026-11-10T18:07:10+00:00"))
        self.assertIsNone(update.ended_at)
        self.assertIsNone(update.announced_at)

    def test_done(self):
        update = feed.parse_incident(DONE)
        self.assertEqual(update.status, "done")
        self.assertEqual(update.started_at, _utc("2026-11-10T18:07:10+00:00"))
        self.assertEqual(update.ended_at, _utc("2026-11-24T14:03:00+00:00"))
        self.assertEqual(update.feed_modified_at, _utc("2026-11-24T14:38:00+00:00"))
        # Nieuwste eerst.
        self.assertEqual([n["status"] for n in update.notes], ["AVAILABLE", "SERVICE_INFORMATION"])

    def test_done_by_available_note_without_end(self):
        raw = {key: value for key, value in DONE.items() if key != "end"}
        update = feed.parse_incident(raw)
        self.assertEqual(update.status, "done")
        self.assertEqual(update.ended_at, _utc("2026-11-24T14:03:26+00:00"))

    def test_preannounced_then_released(self):
        raw = copy.deepcopy(ANNOUNCED)
        raw["updates"].insert(0, {"when": "2026-12-10T16:00:00+00:00", "status": "SERVICE_INFORMATION",
                                  "text": "Released the December 2026 core update."})
        update = feed.parse_incident(raw)
        self.assertEqual(update.status, "rolling")
        self.assertEqual(update.started_at, _utc("2026-12-10T16:00:00+00:00"))
        self.assertEqual(update.announced_at, _utc("2026-11-24T15:03:11+00:00"))

    def test_serving_is_not_a_ranking_update(self):
        self.assertIsNone(feed.parse_incident(SERVING))

    def test_discover_core_update_is_discover(self):
        update = feed.parse_incident(DISCOVER)
        self.assertEqual(update.kind, "discover")
        self.assertEqual(update.status, "done")

    def test_kind_of(self):
        self.assertEqual(feed.kind_of("August 2026 spam update"), "spam")
        self.assertEqual(feed.kind_of("March 2026 core update"), "core")
        self.assertEqual(feed.kind_of("Discover core update"), "discover")
        self.assertEqual(feed.kind_of("Site reputation abuse update"), "other")

    def test_missing_id_or_title(self):
        self.assertIsNone(feed.parse_incident({**ROLLING, "id": ""}))
        self.assertIsNone(feed.parse_incident({k: v for k, v in ROLLING.items() if k != "id"}))
        self.assertIsNone(feed.parse_incident({**ROLLING, "external_desc": None}))
        self.assertIsNone(feed.parse_incident("geen object"))

    def test_weird_values_do_not_raise(self):
        self.assertIsNotNone(feed.parse_incident({**ROLLING, "updates": "rommel", "begin": 12}))
        self.assertIsNotNone(feed.parse_incident({**ROLLING, "updates": [None, {"text": 5}, {"when": "x", "text": "y"}]}))

    def test_fallback_rule_4(self):
        raw = {**ROLLING, "updates": [{"when": "2026-11-10T18:07:10+00:00", "status": "SERVICE_INFORMATION",
                                       "text": "We are rolling out an update to our ranking systems."}]}
        with self.assertLogs(feed.logger, level="WARNING"):
            update = feed.parse_incident(raw)
        self.assertEqual(update.status, "rolling")
        self.assertEqual(update.started_at, _utc("2026-11-10T18:06:00+00:00"))

    def test_z_suffix_times(self):
        update = feed.parse_incident({**ROLLING, "begin": "2026-11-10T18:06:00Z", "updates": []})
        self.assertEqual(update.started_at, datetime(2026, 11, 10, 18, 6, tzinfo=timezone.utc))


class HelperTests(unittest.TestCase):
    def test_source_url(self):
        self.assertEqual(feed.source_url("abc"), "https://status.search.google.com/incidents/abc")

    def test_doc_urls_unique_oldest_note_first(self):
        notes = feed.parse_incident(DISCOVER).notes
        notes = [{"when": None, "status": "", "text": f"See <{CORE_DOC}> and <https://example.com/x>."}, *notes]
        self.assertEqual(feed.doc_urls(notes), [
            "https://developers.google.com/search/blog/2026/02/discover-core-update",
            CORE_DOC,
            "https://developers.google.com/search/docs/appearance/google-discover",
        ])

    def test_doc_urls_ignores_other_hosts(self):
        notes = [{"text": "<https://developers.google.com.evil.example/x> <http://blog.google/y> <ftp://developers.google.com/z>"}]
        self.assertEqual(feed.doc_urls(notes), [])
        self.assertEqual(feed.doc_urls([]), [])


class SyncFeedTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        patcher = patch.object(status_client, "settings", SimpleNamespace(google_updates_timeout_seconds=5.0))
        patcher.start()
        self.addCleanup(patcher.stop)
        sleeper = patch.object(status_client.time, "sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def _client(self, payload=None, status=200):
        def handler(request):
            if payload is None:
                return httpx.Response(status, text="oeps")
            return httpx.Response(status, json=payload)

        return httpx.Client(transport=httpx.MockTransport(handler))

    def test_creates_rows_and_skips_non_ranking(self):
        with self.Session() as db:
            result = feed.sync_feed(db, now=NOW, client=self._client([ANNOUNCED, ROLLING, SERVING, DISCOVER]))
        self.assertEqual(result, {"state": "ok", "seen": 3, "created": 3, "changed": 0, "skipped": 1})
        with self.Session() as db:
            rows = {row.id: row for row in db.query(GoogleUpdate).all()}
            self.assertEqual(set(rows), {ANNOUNCED["id"], ROLLING["id"], DISCOVER["id"]})
            december = rows[ANNOUNCED["id"]]
            self.assertEqual(december.status, "announced")
            self.assertIsNone(december.started_at)
            self.assertEqual(feed.as_utc(december.last_seen_at), NOW)
            self.assertEqual(rows[DISCOVER["id"]].kind, "discover")
            self.assertIsNone(december.summary_state)

    def test_update_from_announced_to_rolling_keeps_summary_and_impact(self):
        with self.Session() as db:
            feed.sync_feed(db, now=NOW, client=self._client([ANNOUNCED]))
            row = db.get(GoogleUpdate, ANNOUNCED["id"])
            row.summary = {"about": "Oud", "guidance": [], "sources": [], "model": "m", "generated_at": "x"}
            row.summary_state = "ok"
            row.summary_for = row.feed_modified_at
            row.impact = [{"customer_id": "c1"}]
            row.impact_state = "not_started"
            db.commit()

        released = copy.deepcopy(ANNOUNCED)
        released["modified"] = "2026-12-10T16:01:00+00:00"
        released["updates"].insert(0, {"when": "2026-12-10T16:00:00+00:00", "status": "SERVICE_INFORMATION",
                                       "text": "Released the December 2026 core update."})
        with self.Session() as db:
            result = feed.sync_feed(db, now=LATER, client=self._client([released]))
        self.assertEqual(result, {"state": "ok", "seen": 1, "created": 0, "changed": 1, "skipped": 0})

        with self.Session() as db:
            row = db.get(GoogleUpdate, ANNOUNCED["id"])
            self.assertEqual(row.status, "rolling")
            self.assertEqual(feed.as_utc(row.started_at), _utc("2026-12-10T16:00:00+00:00"))
            self.assertEqual(feed.as_utc(row.feed_modified_at), _utc("2026-12-10T16:01:00+00:00"))
            self.assertEqual(len(row.notes), 2)
            self.assertEqual(feed.as_utc(row.last_seen_at), LATER)
            self.assertEqual(feed.as_utc(row.updated_at), LATER)
            self.assertEqual(row.summary["about"], "Oud")
            self.assertEqual(row.summary_state, "ok")
            self.assertEqual(feed.as_utc(row.summary_for), _utc("2026-11-24T15:03:11+00:00"))
            self.assertEqual(row.impact, [{"customer_id": "c1"}])
            self.assertEqual(row.impact_state, "not_started")

    def test_unchanged_row_only_gets_last_seen(self):
        with self.Session() as db:
            feed.sync_feed(db, now=NOW, client=self._client([DONE]))
        with self.Session() as db:
            result = feed.sync_feed(db, now=LATER, client=self._client([DONE]))
        self.assertEqual(result["changed"], 0)
        with self.Session() as db:
            row = db.get(GoogleUpdate, DONE["id"])
            self.assertEqual(feed.as_utc(row.last_seen_at), LATER)
            self.assertEqual(feed.as_utc(row.updated_at), NOW)

    def test_never_deletes_rows(self):
        with self.Session() as db:
            feed.sync_feed(db, now=NOW, client=self._client([ANNOUNCED, DONE]))
        with self.Session() as db:
            result = feed.sync_feed(db, now=LATER, client=self._client([ANNOUNCED]))
        self.assertEqual(result["seen"], 1)
        with self.Session() as db:
            self.assertEqual(db.query(GoogleUpdate).count(), 2)
            gone = db.get(GoogleUpdate, DONE["id"])
            self.assertEqual(feed.as_utc(gone.last_seen_at), NOW)
            self.assertEqual(gone.status, "done")

    def test_feed_error_changes_nothing(self):
        with self.Session() as db:
            feed.sync_feed(db, now=NOW, client=self._client([ANNOUNCED]))
        with self.Session() as db:
            with self.assertRaises(GoogleSearchStatusError):
                feed.sync_feed(db, now=LATER, client=self._client(None, status=503))
            with self.assertRaises(GoogleSearchStatusError):
                feed.sync_feed(db, now=LATER, client=self._client({"geen": "lijst"}))
        with self.Session() as db:
            self.assertEqual(db.query(GoogleUpdate).count(), 1)
            row = db.get(GoogleUpdate, ANNOUNCED["id"])
            self.assertEqual(feed.as_utc(row.last_seen_at), NOW)
            self.assertEqual(row.status, "announced")


if __name__ == "__main__":
    unittest.main()
