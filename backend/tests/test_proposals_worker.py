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

from app.db.models import (
    Base,
    CustomerWebsite,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchScan,
    LaunchScanIssue,
    Proposal,
    ProposalItem,
    WorkItem,
)
from app.features.proposals.services import agent
from app.features.proposals.services.agent import PagePointOut, PointOut, ProposalItemsOut, ProposalOut
from app.features.proposals.worker import write as worker
from app.features.work_queue.services.sources_site_changes import site_changes_adapter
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
        self.assertEqual((kwargs["max_tokens"], kwargs["effort"]), (32000, "medium"))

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


class PageCardTest(_Base):
    """Paginakaart: alleen de gekozen punten in de opdracht, `points` opgeslagen, één onderdeel
    opnieuw schrijven."""

    def setUp(self):
        super().setUp()
        self.parse.side_effect = self.page_reply
        with self.Session() as db:
            scan = str(uuid.uuid4())
            db.add(LaunchScan(id=scan, customer_website_id=self.customer_id, phase=3, status="completed",
                              base_url="https://www.klant.nl/", created_by=USER, created_at=_now(),
                              updated_at=_now(), completed_at=_now()))
            page = str(uuid.uuid4())
            db.add(LaunchContentPage(id=page, scan_id=scan, url="https://www.klant.nl/seo/", path="/seo/",
                                     title="SEO", created_at=_now()))
            db.add(LaunchContentSuggestion(
                id=str(uuid.uuid4()), scan_id=scan, customer_website_id=self.customer_id, content_page_id=page,
                item_key="c3_meta_title", agent="content", title="Meta title herschrijven", current_value="SEO | Klant",
                proposed_value="SEO-bureau | Klant", status="open", created_at=_now(), updated_at=_now()))
            db.add(LaunchScanIssue(
                id=str(uuid.uuid4()), scan_id=scan, issue_type="c3_faq", category="content", severity="middel",
                title="Geen FAQ – /seo/", description="Geen FAQ gevonden.", recommendation="Voeg een FAQ toe.",
                url="https://www.klant.nl/seo/", status="open", created_at=_now(), updated_at=_now()))
            db.commit()
            [group] = site_changes_adapter.collect(db, {self.customer_id})
            self.page_card = str(uuid.uuid4())
            db.add(WorkItem(id=self.page_card, customer_website_id=self.customer_id, source="site_changes",
                            group_key=group.group_key, active_key=group.group_key, status="voorstel",
                            kind="content", title=group.title, severity=group.severity, item_count=len(group.items),
                            items=[item.as_dict() for item in group.items], position=1.0,
                            created_at=_now(), updated_at=_now()))
            db.commit()
            self.keys = [item.key for item in group.items]  # [scan (FAQ), suggestion (titel)]

    def page_reply(self, **kwargs):
        prompt = kwargs["prompt"]
        count = prompt.count("\ncategorie: ")
        items = []
        for i in range(1, count + 1):
            points = [PagePointOut(id=f"P{n}", label=f"Punt P{n}", current_text="", proposed_text="",
                                   approach="We passen dit aan.")
                      for n in range(1, 10) if f"- P{n} " in prompt] if "punten (" in prompt else []
            items.append(PointOut(id=f"K{i}", title="Nieuwe titel", description="We doen dit.", current_text="Nu",
                                  proposed_text="Straks", impact="Meer klikken.", points=points))
        parsed = (ProposalItemsOut(items=items) if kwargs["output_model"] is ProposalItemsOut
                  else ProposalOut(intro="Dit voorstel gaat over je website.", items=items))
        return AnthropicResult(parsed=parsed, usage=USAGE, model="claude-sonnet-5-5")

    def add_page_proposal(self, status="writing", point_keys=None):
        proposal_id, item_ids = self.add_proposal(status=status, cards=1)
        with self.Session() as db:
            item = ProposalItem(id=str(uuid.uuid4()), proposal_id=proposal_id, work_item_id=self.page_card,
                                position=2, category="content", title="Content verbeteren /seo/",
                                point_keys=point_keys, created_at=_now(), updated_at=_now())
            db.add(item)
            db.commit()
            return proposal_id, [*item_ids, item.id]

    def test_only_chosen_points_in_prompt_and_points_saved(self):
        proposal_id, (manual_item, page_item) = self.add_page_proposal(point_keys=[self.keys[1]])
        worker.write_proposal_task.run(proposal_id)

        prompt = self.parse.call_args.kwargs["prompt"]
        self.assertIn("- P1 Meta title herschrijven", prompt)
        self.assertIn("voorgestelde tekst: SEO-bureau | Klant", prompt)
        self.assertNotIn("FAQ", prompt)
        self.assertEqual(self.proposal(proposal_id).status, "concept")
        manual, page = self.items(proposal_id)
        self.assertIsNone(manual.points)
        self.assertEqual(manual.current_text, "Nu")
        self.assertEqual((page.current_text, page.proposed_text), ("", ""))
        self.assertEqual(page.points, [{"key": self.keys[1], "label": "Punt P1", "current_text": "",
                                        "proposed_text": "", "approach": "We passen dit aan."}])

    def test_without_choice_uses_scope_of_card(self):
        with self.Session() as db:
            db.get(WorkItem, self.page_card).scope_keys = [self.keys[0]]
            db.commit()
        proposal_id, _ = self.add_page_proposal()
        worker.write_proposal_task.run(proposal_id)
        prompt = self.parse.call_args.kwargs["prompt"]
        self.assertIn("advies: Voeg een FAQ toe.", prompt)
        self.assertNotIn("Meta title herschrijven", prompt)

    def test_rewrite_one_item_keeps_intro_and_other_items(self):
        proposal_id, (manual_item, page_item) = self.add_page_proposal(status="concept", point_keys=self.keys)
        with self.Session() as db:
            proposal = db.get(Proposal, proposal_id)
            proposal.status, proposal.intro = "writing", "Eigen inleiding."
            proposal.warning = 'Claude schreef niets bij "Content verbeteren /seo/". Vul dit zelf in.\nAndere regel.'
            proposal.ai_usage = {"calls": 1, "input_tokens": 5, "output_tokens": 5, "cost_usd": 0.5}
            manual = db.get(ProposalItem, manual_item)
            manual.description, manual.choice = "Handmatig bewerkt.", "akkoord"
            page_row = db.get(ProposalItem, page_item)
            page_row.choice = "vraag"
            page_row.point_choices = {self.keys[0]: {"choice": "vraag", "comment": "?"}}
            db.commit()

        worker.write_proposal_task.run(proposal_id, [page_item])

        kwargs = self.parse.call_args.kwargs
        self.assertIs(kwargs["output_model"], ProposalItemsOut)
        self.assertNotIn("Kaart 1", kwargs["prompt"])
        row = self.proposal(proposal_id)
        self.assertEqual((row.status, row.intro, row.warning), ("concept", "Eigen inleiding.", "Andere regel."))
        self.assertEqual(row.ai_usage["calls"], 2)
        manual, page = self.items(proposal_id)
        self.assertEqual((manual.description, manual.choice), ("Handmatig bewerkt.", "akkoord"))
        self.assertEqual((page.title, page.choice, page.point_choices), ("Nieuwe titel", None, None))
        self.assertEqual([p["key"] for p in page.points], self.keys)

    def test_failed_item_rewrite_goes_back_to_concept(self):
        proposal_id, (_manual, page_item) = self.add_page_proposal(status="writing", point_keys=self.keys)
        with self.Session() as db:
            db.get(Proposal, proposal_id).warning = "Oude regel."
            db.commit()
        self.parse.side_effect = AnthropicServiceError("Anthropic-limiet bereikt.", "rate_limited")
        worker.write_proposal_task.run(proposal_id, [page_item])
        row = self.proposal(proposal_id)
        self.assertEqual(row.status, "concept")
        self.assertIsNone(row.error_message)
        self.assertEqual(row.warning, f"{worker.PARTIAL_PREFIX}Claude gaf een fout: Anthropic-limiet bereikt.\n"
                                      "Oude regel.")

    def test_item_rewrite_of_removed_item_just_returns_to_concept(self):
        proposal_id, _ = self.add_page_proposal(status="writing")
        worker.write_proposal_task.run(proposal_id, [str(uuid.uuid4())])
        self.assertEqual(self.proposal(proposal_id).status, "concept")
        self.parse.assert_not_called()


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
