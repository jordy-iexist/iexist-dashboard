"""Model `GoogleUpdate` en migratie 0059 (tabel google_updates).

In-memory SQLite; de migratie draait via alembic's `Operations` op een eigen lege database,
zodat de kolommen van model en migratie te vergelijken zijn.
"""
import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, GoogleUpdate

NOW = datetime(2026, 12, 7, 6, 30, tzinfo=timezone.utc)
MIGRATION = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "0059_google_updates.py"

COLUMNS = {
    "id", "title", "kind", "status", "announced_at", "started_at", "ended_at", "notes",
    "feed_modified_at", "last_seen_at", "summary", "summary_state", "summary_message", "summary_for",
    "impact", "impact_state", "impact_message", "impact_window", "impact_measured_at",
    "created_at", "updated_at",
}


def _engine():
    return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


def _load_migration():
    spec = importlib.util.spec_from_file_location("migration_0059", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GoogleUpdateModelTest(unittest.TestCase):
    def setUp(self):
        engine = _engine()
        Base.metadata.create_all(engine)
        self.engine = engine
        self.Session = sessionmaker(bind=engine, autoflush=False)

    def test_store_and_read_back_json_fields(self):
        notes = [
            {"when": "2026-11-24T10:00:00+00:00", "status": "AVAILABLE", "text": "The rollout is complete."},
            {"when": "2026-11-11T09:00:00+00:00", "status": "SERVICE_INFORMATION", "text": "Released the update."},
        ]
        summary = {"about": "Over", "guidance": ["Advies"], "sources": ["https://developers.google.com/x"],
                   "model": "claude-sonnet-5-5", "generated_at": "2026-12-07T06:30:00+00:00"}
        impact = [{"customer_id": "c1", "customer_name": "Klant A", "state": "down", "clicks": 80,
                   "clicks_before": 100, "delta_pct": -20.0, "note": None}]
        window = {"current": ["2026-11-11", "2026-12-04"], "previous": ["2026-10-14", "2026-11-06"],
                  "final": False, "measurable_from": None}
        with self.Session() as db:
            db.add(GoogleUpdate(
                id="abc123", title="November 2026 core update", kind="core", status="done",
                started_at=NOW, ended_at=NOW, notes=notes, feed_modified_at=NOW, last_seen_at=NOW,
                summary=summary, summary_state="ok", summary_for=NOW,
                impact=impact, impact_state="ok", impact_window=window, impact_measured_at=NOW,
                created_at=NOW, updated_at=NOW,
            ))
            db.commit()

        with self.Session() as db:
            row = db.get(GoogleUpdate, "abc123")
            self.assertEqual(row.notes, notes)
            self.assertEqual(row.summary, summary)
            self.assertEqual(row.impact, impact)
            self.assertEqual(row.impact_window, window)
            self.assertIsNone(row.announced_at)
            self.assertIsNone(row.summary_message)

    def test_notes_default_to_empty_list(self):
        with self.Session() as db:
            db.add(GoogleUpdate(id="leeg", title="December 2026 core update", kind="core",
                                status="announced", created_at=NOW, updated_at=NOW))
            db.commit()
        with self.Session() as db:
            self.assertEqual(db.get(GoogleUpdate, "leeg").notes, [])

    def test_model_columns(self):
        self.assertEqual({c.name for c in GoogleUpdate.__table__.columns}, COLUMNS)
        self.assertTrue(GoogleUpdate.__table__.c.status.index)

    def test_migration_matches_model(self):
        migration = _load_migration()
        self.assertEqual(migration.revision, "0059")
        self.assertEqual(migration.down_revision, "0058")

        engine = _engine()
        with engine.begin() as conn:
            migration.op = Operations(MigrationContext.configure(conn))
            migration.upgrade()
            inspector = inspect(conn)
            migrated = {c["name"]: c for c in inspector.get_columns("google_updates")}
            indexes = {tuple(i["column_names"]) for i in inspector.get_indexes("google_updates")}

        # Vergelijk met de tabel die het model aanmaakt (setUp), allebei teruggelezen uit SQLite.
        model_inspector = inspect(self.engine)
        modeled = {c["name"]: c for c in model_inspector.get_columns("google_updates")}
        model_indexes = {tuple(i["column_names"]) for i in model_inspector.get_indexes("google_updates")}

        self.assertEqual(set(migrated), COLUMNS)
        self.assertEqual(set(modeled), COLUMNS)
        for name, column in migrated.items():
            with self.subTest(column=name):
                self.assertEqual(column["nullable"], modeled[name]["nullable"])
                self.assertEqual(str(column["type"]), str(modeled[name]["type"]))
        self.assertEqual(indexes, model_indexes)
        self.assertIn(("status",), indexes)

        with engine.begin() as conn:
            migration.op = Operations(MigrationContext.configure(conn))
            migration.downgrade()
            self.assertNotIn("google_updates", inspect(conn).get_table_names())


if __name__ == "__main__":
    unittest.main()
