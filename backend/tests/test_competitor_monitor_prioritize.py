""""Prioriteit verhogen" (features/competitor_monitor/services/prioritize.py) tegenover de kolommen
Kans en In voorstel van de werkvoorraad.

Draait tegen een in-memory SQLite-database; geen netwerk. De sessies hebben `autoflush=False`,
net als de app.
"""
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CompetitorMonitorChange, CompetitorMonitorRun, CustomerWebsite, User, WorkItem
from app.features.competitor_monitor.services.prioritize import prioritize
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.work_queue.services.types import ACTIVE_STATUSES

USER = "user-1"
CID = "klant-1"
NOW = datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)
EARLIER = NOW - timedelta(days=20)
PAGE = "https://www.klant.nl/seo/"


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.add(
            User(id=USER, email="jan@iexist.nl", password_hash="x", created_at=EARLIER, updated_at=EARLIER),
            CustomerWebsite(id=CID, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                            created_by=USER, created_at=EARLIER, updated_at=EARLIER),
            CompetitorMonitorRun(id="run-1", customer_website_id=CID, status="done", trigger="manual",
                                 keywords=[{"keyword": "seo bureau", "customer_position": 3, "customer_url": PAGE,
                                            "results": []}],
                                 stats={}, started_at=EARLIER, finished_at=EARLIER, updated_at=EARLIER),
            CompetitorMonitorChange(
                id="c1", customer_website_id=CID, run_id="run-1", kind="content", impact="middel",
                domain="bureau-a.nl", url="https://bureau-a.nl/seo/",
                keywords=[{"keyword": "seo bureau", "position": 1, "customer_position": 3}],
                summary="Pagina flink aangepast: +640 woorden.", detail={}, advice="Voeg prijzen toe.",
                status="open", detected_at=EARLIER, updated_at=EARLIER,
            ),
        )

    def add(self, *rows):
        with self.Session() as db:
            db.add_all(rows)
            db.commit()

    def add_card(self, card_id, *, status, url=PAGE, position=500.0, severity="laag"):
        self.add(WorkItem(
            id=card_id, customer_website_id=CID, source="scan", group_key=card_id,
            active_key=card_id if status in ACTIVE_STATUSES else None, status=status, kind="content",
            title="Kaart", severity=severity, effort="middel", item_count=1,
            items=[{"key": "k", "title": "t", "url": url, "severity": severity, "ref": {}}],
            position=position, resolved_by_source=False, created_at=EARLIER, updated_at=EARLIER,
        ))

    def prioritize(self):
        with self.Session() as db:
            card = prioritize(db, db.get(CompetitorMonitorChange, "c1"), user_id=USER, now=NOW)
            db.commit()
            return card.id

    def card(self, card_id):
        with self.Session() as db:
            row = db.get(WorkItem, card_id)
            db.expunge(row)
            return row


class PrioritizeTests(_Base):
    def test_existing_kans_goes_to_todo_on_top(self):
        self.add_card("kans", status="kans")
        self.add_card("todo-ander", status="todo", url="https://www.klant.nl/contact/", position=100.0)

        card_id = self.prioritize()

        self.assertEqual(card_id, "kans")
        card = self.card("kans")
        self.assertEqual((card.status, card.active_key, card.severity), ("todo", "kans", "hoog"))
        self.assertLess(card.position, self.card("todo-ander").position)  # bovenaan Te doen
        self.assertEqual(as_utc(card.updated_at), NOW)
        with self.Session() as db:
            change = db.get(CompetitorMonitorChange, "c1")
            self.assertEqual((change.status, change.work_item_id), ("prioritized", "kans"))
            self.assertEqual(db.query(WorkItem).count(), 2)

    def test_existing_voorstel_goes_to_todo(self):
        self.add_card("voorstel", status="voorstel")
        self.assertEqual(self.prioritize(), "voorstel")
        card = self.card("voorstel")
        self.assertEqual((card.status, card.severity), ("todo", "hoog"))

    def test_planned_card_wins_over_kans(self):
        # De kans staat hoger (lagere positie), maar ingepland werk gaat voor.
        self.add_card("kans", status="kans", position=10.0)
        self.add_card("bezig", status="doing", position=900.0)

        self.assertEqual(self.prioritize(), "bezig")

        bezig = self.card("bezig")
        self.assertEqual((bezig.status, bezig.severity), ("doing", "hoog"))
        kans = self.card("kans")
        self.assertEqual((kans.status, kans.severity), ("kans", "laag"))

    def test_new_task_stays_in_todo(self):
        self.add_card("kans-ander", status="kans", url="https://www.klant.nl/contact/")
        self.add_card("todo-ander", status="todo", url="https://www.klant.nl/contact/", position=100.0)

        card_id = self.prioritize()

        card = self.card(card_id)
        self.assertEqual((card.source, card.status, card.severity), ("manual", "todo", "hoog"))
        self.assertLess(card.position, self.card("todo-ander").position)
        self.assertEqual(self.card("kans-ander").status, "kans")


if __name__ == "__main__":
    unittest.main()
