"""De taak die het voorstel schrijft (features/proposals/worker/write.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen, en de Claude-aanroep ook
(`parse_structured`, of de hele agent): geen netwerk en niets naar Anthropic. De taak draait
direct via `.run(...)`.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Base, CustomerWebsite, Proposal, ProposalItem, WorkItem
from app.features.proposals.services import agent
from app.features.proposals.services.agent import PointOut, ProposalOut
from app.features.proposals.worker import write as worker
from app.services.anthropic.client import AnthropicResult, AnthropicServiceError

USER = "user-1"
USAGE = {"input_tokens": 10_000, "output_tokens": 2_000}


def _now():
    return datetime.now(timezone.utc)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self._patch(worker, "SessionLocal", self.Session)
        self._patch(agent.claude, "is_configured", Mock(return_value=True))
        self.parse = self._patch(agent.claude, "parse_structured", Mock(side_effect=self.reply))

        self.customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://www.klant.nl/",
                                   domain="klant.nl", form_of_address="je", tone_of_voice="Nuchter.",
                                   profile={"company": {"description": "Bureau."}},
                                   created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def reply(self, **kwargs):
        """Antwoord van Claude: een onderdeel per K-id in de prompt."""
        count = kwargs["prompt"].count("\ncategorie: ")
        items = [PointOut(id=f"K{i}", title=f"Titel {i}", description="We doen dit.", current_text="Nu zo.",
                          proposed_text="Straks zo.", impact="Meer bezoekers die doorklikken.")
                 for i in range(1, count + 1)]
        return AnthropicResult(parsed=ProposalOut(intro="Dit voorstel gaat over je website.", items=items),
                               usage=USAGE, model="claude-sonnet-5-5")

    def add_proposal(self, status="writing", cards=2, updated_at=None):
        proposal_id = str(uuid.uuid4())
        item_ids = []
        with self.Session() as db:
            db.add(Proposal(id=proposal_id, customer_website_id=self.customer_id, status=status, intro="",
                            share_token=f"tok{uuid.uuid4().hex}"[:43], created_by=USER, created_at=_now(),
                            updated_at=updated_at or _now()))
            for position in range(1, cards + 1):
                card_id, item_id = str(uuid.uuid4()), str(uuid.uuid4())
                db.add(WorkItem(id=card_id, customer_website_id=self.customer_id, source="manual",
                                status="voorstel", kind="links", title=f"Kaart {position}", severity="middel",
                                item_count=0, items=[], note="Notitie", position=float(position),
                                created_at=_now(), updated_at=_now()))
                db.add(ProposalItem(id=item_id, proposal_id=proposal_id, work_item_id=card_id, position=position,
                                    category="links", title=f"Kaart {position}", created_at=_now(),
                                    updated_at=_now()))
                item_ids.append(item_id)
            db.commit()
        return proposal_id, item_ids

    def proposal(self, proposal_id):
        with self.Session() as db:
            row = db.get(Proposal, proposal_id)
            if row is not None:
                db.expunge(row)
            return row

    def items(self, proposal_id):
        with self.Session() as db:
            rows = db.query(ProposalItem).filter(ProposalItem.proposal_id == proposal_id) \
                .order_by(ProposalItem.position).all()
            for row in rows:
                db.expunge(row)
            return rows


class WriteTaskTest(_Base):
    def test_writing_to_concept(self):
        proposal_id, item_ids = self.add_proposal()
        self.assertEqual(worker.write_proposal_task.run(proposal_id), proposal_id)

        row = self.proposal(proposal_id)
        self.assertEqual(row.status, "concept")
        self.assertEqual(row.intro, "Dit voorstel gaat over je website.")
        self.assertIsNone(row.error_message)
        self.assertEqual(row.model, "claude-sonnet-5-5")
        self.assertEqual((row.ai_usage["calls"], row.ai_usage["input_tokens"], row.ai_usage["output_tokens"]),
                         (1, 10_000, 2_000))
        self.assertGreater(row.ai_usage["cost_usd"], 0)
        items = self.items(proposal_id)
        self.assertEqual([(i.title, i.description, i.current_text, i.proposed_text, i.impact) for i in items],
                         [(f"Titel {n}", "We doen dit.", "Nu zo.", "Straks zo.", "Meer bezoekers die doorklikken.")
                          for n in (1, 2)])
        # De categorie blijft die van de kaart.
        self.assertEqual({i.category for i in items}, {"links"})

        kwargs = self.parse.call_args.kwargs
        self.assertIn("Spreek de klant aan met je en jouw", kwargs["system"])
        self.assertIn("- notitie: Notitie", kwargs["prompt"])
        self.assertEqual((kwargs["max_tokens"], kwargs["effort"]), (16000, "medium"))

    def test_usage_adds_up_on_rewrite(self):
        proposal_id, _ = self.add_proposal()
        with self.Session() as db:
            db.get(Proposal, proposal_id).ai_usage = {"calls": 1, "input_tokens": 5, "output_tokens": 5, "cost_usd": 0.5}
            db.commit()
        worker.write_proposal_task.run(proposal_id)
        self.assertEqual(self.proposal(proposal_id).ai_usage["calls"], 2)

    def test_missing_item_becomes_warning(self):
        proposal_id, _ = self.add_proposal()
        self.parse.side_effect = lambda **kw: AnthropicResult(
            parsed=ProposalOut(intro="Intro.", items=[PointOut(id="K1", title="Een", description="Uitleg.",
                                                               current_text="", proposed_text="", impact="")]),
            usage=USAGE, model="claude-sonnet-5-5")
        worker.write_proposal_task.run(proposal_id)
        row = self.proposal(proposal_id)
        self.assertEqual(row.status, "concept")
        self.assertIn('"Kaart 2"', row.warning)
        self.assertEqual([i.title for i in self.items(proposal_id)], ["Een", "Kaart 2"])

    def test_card_gone_falls_back_to_item_title(self):
        proposal_id, item_ids = self.add_proposal(cards=1)
        with self.Session() as db:
            db.get(ProposalItem, item_ids[0]).work_item_id = None
            db.commit()
        worker.write_proposal_task.run(proposal_id)
        self.assertEqual(self.proposal(proposal_id).status, "concept")
        self.assertIn('kaart: "Kaart 1"', self.parse.call_args.kwargs["prompt"])

    def test_claude_error_fails(self):
        proposal_id, _ = self.add_proposal()
        self.parse.side_effect = AnthropicServiceError("Anthropic-limiet bereikt.", "rate_limited")
        worker.write_proposal_task.run(proposal_id)
        row = self.proposal(proposal_id)
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_message, "Claude gaf een fout: Anthropic-limiet bereikt.")

    def test_soft_time_limit_fails(self):
        proposal_id, _ = self.add_proposal()
        with patch.object(agent, "write_proposal", Mock(side_effect=SoftTimeLimitExceeded())):
            worker.write_proposal_task.run(proposal_id)
        row = self.proposal(proposal_id)
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_message, worker.TIMEOUT_MESSAGE)

    def test_not_configured_fails(self):
        proposal_id, _ = self.add_proposal()
        with patch.object(agent.claude, "is_configured", Mock(return_value=False)):
            worker.write_proposal_task.run(proposal_id)
        self.assertEqual(self.proposal(proposal_id).status, "failed")
        self.parse.assert_not_called()

    def test_unexpected_error_fails(self):
        proposal_id, _ = self.add_proposal()
        with patch.object(worker, "collect_facts", Mock(side_effect=KeyError("x"))):
            worker.write_proposal_task.run(proposal_id)
        row = self.proposal(proposal_id)
        self.assertEqual(row.status, "failed")
        self.assertIn("interne fout (KeyError)", row.error_message)

    def test_deleted_proposal_does_nothing(self):
        worker.write_proposal_task.run(str(uuid.uuid4()))
        self.parse.assert_not_called()

    def test_not_writing_does_nothing(self):
        for status in ("concept", "failed", "shared"):
            with self.subTest(status=status):
                proposal_id, _ = self.add_proposal(status=status)
                worker.write_proposal_task.run(proposal_id)
                row = self.proposal(proposal_id)
                self.assertEqual((row.status, row.intro), (status, ""))
        self.parse.assert_not_called()

    def test_proposal_changed_during_call_is_not_overwritten(self):
        proposal_id, _ = self.add_proposal()

        def deleted_meanwhile(**kwargs):
            reply = self.reply(**kwargs)
            with self.Session() as db:
                db.get(Proposal, proposal_id).status = "failed"
                db.get(Proposal, proposal_id).error_message = "Onderbroken."
                db.commit()
            return reply

        self.parse.side_effect = deleted_meanwhile
        worker.write_proposal_task.run(proposal_id)
        row = self.proposal(proposal_id)
        self.assertEqual((row.status, row.error_message, row.intro), ("failed", "Onderbroken.", ""))
        self.assertEqual([i.description for i in self.items(proposal_id)], ["", ""])

    def test_touch_updates_heartbeat(self):
        old = _now() - timedelta(minutes=5)
        proposal_id, _ = self.add_proposal(updated_at=old)
        seen = []

        def capture(*args, **kwargs):
            seen.append(self.proposal(proposal_id).updated_at)
            raise RuntimeError("stop")

        with patch.object(agent, "write_proposal", Mock(side_effect=capture)):
            worker.write_proposal_task.run(proposal_id)
        updated = seen[0] if seen[0].tzinfo else seen[0].replace(tzinfo=timezone.utc)
        self.assertGreater(updated, old)


class RegistrationTest(unittest.TestCase):
    def test_task_registration(self):
        self.assertEqual(worker.write_proposal_task.name, "app.worker.tasks.write_proposal_task")
        from app.worker import tasks
        from app.worker.celery_app import celery_app

        self.assertIs(tasks.write_proposal_task, worker.write_proposal_task)
        self.assertIn("write_proposal_task", tasks.__all__)
        self.assertIn("app.worker.tasks.write_proposal_task", celery_app.tasks)
        self.assertEqual(celery_app.conf.task_routes["app.worker.tasks.write_proposal_task"], {"queue": "default"})

    def test_router_imports_this_task(self):
        from app.features.proposals.worker.write import write_proposal_task

        self.assertIs(write_proposal_task, worker.write_proposal_task)


if __name__ == "__main__":
    unittest.main()
