"""Interne endpoints van de voorstellen (features/proposals/router).

In-memory SQLite, geen netwerk. `is_configured` van Claude en het inplannen van de taak
(`router._enqueue`) zijn vervangen. De sessies hebben `autoflush=False`, net als de app. SQLite
handhaaft de foreign keys niet; een ontbrekende kaart moet de code dus zelf aankunnen.
"""
import sys
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerWebsite, Proposal, ProposalItem, User, WorkItem
from app.db.session import get_db
from app.features.proposals import router as router_module
from app.features.proposals.router import MESSAGES, router
from app.features.proposals.services import state as state_module
from app.features.proposals.services.state import add_workdays
from app.features.work_queue.services import actions as actions_module
from app.features.work_queue.services.types import ACTIVE_STATUSES

USER = "user-1"
OTHER_USER = "user-2"
NOW = datetime.now(timezone.utc)
CREATED = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
API = "/api/proposals"
# De echte `_enqueue`, vóór het vervangen in `setUp`.
REAL_ENQUEUE = router_module._enqueue


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.add(
            User(id=USER, email="jan@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW),
            User(id=OTHER_USER, email="anna@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW),
        )
        self.customer = self.add_customer("Klant A")
        self.other = self.add_customer("Bakkerij B")

        self.configured = self._patch(router_module.anthropic_client, "is_configured", Mock(return_value=True))
        self.enqueue = self._patch(router_module, "_enqueue", Mock(return_value=True))

        self.app = FastAPI()
        self.app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        self.app.dependency_overrides[get_db] = override_db
        self.app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(self.app)

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    # --- opzet ---

    def add(self, *rows):
        with self.Session() as db:
            db.add_all(rows)
            db.commit()

    def add_customer(self, name):
        customer_id = str(uuid.uuid4())
        self.add(CustomerWebsite(id=customer_id, name=name, base_url="https://klant.nl/", domain="klant.nl",
                                 created_by=USER, created_at=NOW, updated_at=NOW))
        return customer_id

    def add_card(self, *, status="kans", source="manual", customer=None, position=1000.0, group_key=None,
                 **fields):
        card_id = str(uuid.uuid4())
        if source != "manual" and group_key is None:
            group_key = f"groep-{card_id[:8]}"
        self.add(WorkItem(
            id=card_id, customer_website_id=customer or self.customer, source=source, group_key=group_key,
            active_key=group_key if status in ACTIVE_STATUSES else None, status=status,
            kind=fields.pop("kind", "content"), title=fields.pop("title", "Kaart"),
            severity=fields.pop("severity", "middel"), item_count=0, items=[],
            position=position, created_at=NOW, updated_at=NOW, **fields,
        ))
        return card_id

    def add_proposal(self, *, status="concept", cards=(), customer=None, updated_at=None, created_at=CREATED,
                     **fields):
        """Voorstel met één onderdeel per kaart; `cards` is een lijst kaart-ids of dicts met
        `card` en velden voor het onderdeel."""
        proposal_id = str(uuid.uuid4())
        rows = [Proposal(
            id=proposal_id, customer_website_id=customer or self.customer, status=status, intro="",
            share_token=f"tok{uuid.uuid4().hex}"[:43], created_by=USER, created_at=created_at,
            updated_at=updated_at or NOW, **fields,
        )]
        item_ids = []
        for position, spec in enumerate(cards, start=1):
            spec = dict(spec) if isinstance(spec, dict) else {"card": spec}
            item_id = str(uuid.uuid4())
            item_ids.append(item_id)
            rows.append(ProposalItem(
                id=item_id, proposal_id=proposal_id, work_item_id=spec.pop("card"), position=position,
                category=spec.pop("category", "content"), title=spec.pop("title", f"Onderdeel {position}"),
                description=spec.pop("description", "Uitleg"), created_at=NOW, updated_at=NOW, **spec,
            ))
        self.add(*rows)
        return proposal_id, item_ids

    def card(self, card_id):
        with self.Session() as db:
            row = db.get(WorkItem, card_id)
            if row is not None:
                db.expunge(row)
            return row

    def proposal(self, proposal_id):
        with self.Session() as db:
            row = db.get(Proposal, proposal_id)
            if row is not None:
                db.expunge(row)
            return row

    def item(self, item_id):
        with self.Session() as db:
            row = db.get(ProposalItem, item_id)
            if row is not None:
                db.expunge(row)
            return row

    def set_card(self, card_id, **fields):
        with self.Session() as db:
            row = db.get(WorkItem, card_id)
            for key, value in fields.items():
                setattr(row, key, value)
            db.commit()

    # --- API ---

    def create(self, card_ids, customer_id=None):
        return self.client.post(API, json={"customer_id": customer_id or self.customer, "card_ids": card_ids})

    def assert_error(self, response, status, detail=None):
        self.assertEqual(response.status_code, status, response.text)
        body = response.json()
        self.assertIsInstance(body["detail"], str)
        if detail is not None:
            self.assertEqual(body["detail"], detail)


# --- aanmaken ----------------------------------------------------------------------------


class CreateTests(_Base):
    def test_create_moves_cards_and_makes_one_item_per_card(self):
        first = self.add_card(title="Titels te lang", kind="ctr", fingerprint="a" * 40, position=10)
        second = self.add_card(title="Trage pagina's", kind="techniek", fingerprint="b" * 40, position=5)
        existing = self.add_card(status="voorstel", position=50)

        response = self.create([first, second])
        self.assertEqual(response.status_code, 201, response.text)
        body = response.json()
        self.assertEqual(body["status"], "writing")
        self.assertEqual(body["customer_name"], "Klant A")
        self.assertEqual(body["created_by_name"], "jan")
        self.assertEqual(len(body["share_token"]), 43)
        self.assertEqual([item["work_item_id"] for item in body["items"]], [first, second])
        self.assertEqual([item["title"] for item in body["items"]], ["Titels te lang", "Trage pagina's"])
        self.assertEqual([item["category"] for item in body["items"]], ["ctr", "techniek"])
        self.assertEqual(body["items"][0]["category_label"], "Titels en beschrijvingen in Google")
        self.assertEqual(body["items"][0]["description"], "")
        self.assertEqual(body["counts"], {"total": 2, "akkoord": 0, "niet_akkoord": 0, "vraag": 0,
                                          "pending": 2, "open_questions": 0})
        self.enqueue.assert_called_once_with(body["id"])

        a, b = self.card(first), self.card(second)
        self.assertEqual((a.status, b.status), ("voorstel", "voorstel"))
        # Onderaan de kolom, in de volgorde van de keuze.
        self.assertLess(self.card(existing).position, a.position)
        self.assertLess(a.position, b.position)
        self.assertEqual(self.item(body["items"][0]["id"]).card_fingerprint, "a" * 40)
        self.assertEqual(body["items"][0]["card"]["status"], "voorstel")
        self.assertFalse(body["items"][0]["card"]["changed"])

    def test_refusals(self):
        card = self.add_card()
        self.assert_error(self.client.post(API, json={"customer_id": self.customer, "card_ids": []}), 422,
                          MESSAGES["no_cards"])
        self.assert_error(self.client.post(API, json={"customer_id": self.customer}), 422, MESSAGES["no_cards"])
        self.assert_error(self.client.post(API, json={"card_ids": [card]}), 422, MESSAGES["no_customer"])
        self.assert_error(self.create([card, card]), 422, MESSAGES["duplicate"])
        self.assert_error(self.create([str(uuid.uuid4()) for _ in range(21)]), 422, MESSAGES["too_many"])
        self.assert_error(self.create([card], customer_id="onbekend"), 404, MESSAGES["customer"])
        self.assert_error(self.create([str(uuid.uuid4())]), 409, MESSAGES["card_missing"])
        other = self.add_card(customer=self.other)
        self.assert_error(self.create([card, other]), 409, MESSAGES["card_customer"])
        todo = self.add_card(status="todo")
        self.assert_error(self.create([card, todo]), 409, MESSAGES["card_status"])

        self.assertEqual(self.card(card).status, "kans")
        with self.Session() as db:
            self.assertEqual(db.query(Proposal).count(), 0)
        self.enqueue.assert_not_called()

    def test_claude_not_configured_gives_503_before_any_change(self):
        self.configured.return_value = False
        card = self.add_card()
        self.assert_error(self.create([card]), 503, MESSAGES["not_configured"])
        self.assertEqual(self.card(card).status, "kans")
        with self.Session() as db:
            self.assertEqual(db.query(Proposal).count(), 0)

    def test_second_post_with_same_card_gives_409_and_leaves_first_alone(self):
        card, extra = self.add_card(), self.add_card()
        first = self.create([card]).json()
        self.assert_error(self.create([extra, card]), 409)
        self.assertEqual(self.card(extra).status, "kans")
        detail = self.client.get(f"{API}/{first['id']}").json()
        self.assertEqual([item["work_item_id"] for item in detail["items"]], [card])
        with self.Session() as db:
            self.assertEqual(db.query(Proposal).count(), 1)
            self.assertEqual(db.query(ProposalItem).count(), 1)

    def test_card_in_open_item_but_dragged_back_to_kans_is_refused(self):
        card = self.add_card()
        self.add_proposal(status="shared", cards=[card])
        self.assert_error(self.create([card]), 409, MESSAGES["card_in_proposal"])

    def test_card_in_closed_item_can_be_proposed_again(self):
        card = self.add_card()
        self.add_proposal(status="answered", cards=[{"card": card, "choice": "niet_akkoord"}])
        self.assertEqual(self.create([card]).status_code, 201)

    def test_claim_is_the_real_guard(self):
        """Wint een ander tussen de controle en de update, dan 409 en niets aangemaakt."""
        card, taken = self.add_card(), self.add_card(status="voorstel")
        with patch.object(router_module, "_check_cards", Mock()):
            self.assert_error(self.create([card, taken]), 409, state_module.MESSAGES["claim"])
        self.assertEqual(self.card(card).status, "kans")
        with self.Session() as db:
            self.assertEqual(db.query(Proposal).count(), 0)

    def test_enqueue_failure_gives_201_failed(self):
        self.enqueue.return_value = False
        card = self.add_card()
        response = self.create([card])
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["status"], "failed")
        self.assertEqual(response.json()["error_message"], MESSAGES["not_queued"])
        self.assertEqual(self.card(card).status, "voorstel")

    def test_missing_task_module_counts_as_enqueue_failure(self):
        card = self.add_card()
        with patch.object(router_module, "_enqueue", REAL_ENQUEUE), \
                patch.dict(sys.modules, {"app.features.proposals.worker.write": None}):
            response = self.create([card])
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["status"], "failed")


# --- lijst en detail ---------------------------------------------------------------------


class ReadTests(_Base):
    def test_list_newest_first_with_filter_and_counts(self):
        old, _ = self.add_proposal(cards=[self.add_card(status="voorstel")], created_at=NOW - timedelta(days=2))
        new, _ = self.add_proposal(status="answered", created_at=NOW - timedelta(days=1), cards=[
            {"card": self.add_card(status="todo"), "choice": "akkoord"},
            {"card": self.add_card(status="voorstel"), "choice": "vraag", "comment": "Wat kost dit?"},
            {"card": self.add_card(status="kans"), "choice": "niet_akkoord"},
        ])
        self.add_proposal(customer=self.other, cards=[self.add_card(customer=self.other)])

        body = self.client.get(API, params={"customer_id": self.customer}).json()
        self.assertEqual([row["id"] for row in body], [new, old])
        self.assertEqual(body[0]["counts"], {"total": 3, "akkoord": 1, "niet_akkoord": 1, "vraag": 1,
                                             "pending": 0, "open_questions": 1})
        self.assertEqual(len(self.client.get(API).json()), 3)

    def test_overdue_only_when_shared_and_reply_by_passed(self):
        shared, _ = self.add_proposal(status="shared", reply_by=date(2020, 1, 1), cards=[self.add_card()])
        answered, _ = self.add_proposal(status="answered", reply_by=date(2020, 1, 1), cards=[self.add_card()])
        body = {row["id"]: row for row in self.client.get(API).json()}
        self.assertTrue(body[shared]["overdue"])
        self.assertFalse(body[answered]["overdue"])
        self.assertEqual(body[shared]["reply_by"], "2020-01-01")

    def test_stale_writing_becomes_failed_on_detail_and_list(self):
        stale, _ = self.add_proposal(status="writing", updated_at=NOW - timedelta(minutes=20),
                                     cards=[self.add_card(status="voorstel")])
        fresh, _ = self.add_proposal(status="writing", updated_at=NOW - timedelta(minutes=2),
                                     cards=[self.add_card(status="voorstel")])
        body = self.client.get(f"{API}/{stale}").json()
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["error_message"], state_module.MESSAGES["stale"])
        self.assertEqual(self.client.get(f"{API}/{fresh}").json()["status"], "writing")

        other, _ = self.add_proposal(status="writing", updated_at=NOW - timedelta(minutes=30),
                                     cards=[self.add_card(status="voorstel")])
        listed = {row["id"]: row["status"] for row in self.client.get(API).json()}
        self.assertEqual(listed[other], "failed")
        self.assertEqual(listed[fresh], "writing")

    def test_unknown_proposal_gives_404(self):
        self.assert_error(self.client.get(f"{API}/onbekend"), 404, MESSAGES["not_found"])

    def test_card_missing_or_changed(self):
        gone = str(uuid.uuid4())
        changed = self.add_card(status="voorstel", fingerprint="b" * 40, assignee_id=OTHER_USER)
        proposal, _ = self.add_proposal(cards=[
            {"card": gone, "category": "update"},
            {"card": changed, "card_fingerprint": "a" * 40, "category": "onbekend"},
        ])
        items = self.client.get(f"{API}/{proposal}").json()["items"]
        self.assertIsNone(items[0]["card"])
        self.assertEqual(items[0]["category_label"], "Inhoud van de website")
        self.assertTrue(items[1]["card"]["changed"])
        self.assertEqual(items[1]["card"]["assignee_name"], "anna")
        self.assertEqual((items[1]["category"], items[1]["category_label"]), ("rapport", "Overig"))


# --- bewerken ----------------------------------------------------------------------------


class EditTests(_Base):
    def test_edit_item_only_in_concept_and_clears_choice(self):
        proposal, [item] = self.add_proposal(cards=[{"card": self.add_card(status="voorstel"), "choice": "akkoord",
                                                     "comment": "Goed", "chosen_at": NOW}])
        response = self.client.patch(f"{API}/{proposal}/items/{item}",
                                     json={"title": "  Nieuwe   titel ", "impact": "Meer klikken"})
        self.assertEqual(response.status_code, 200, response.text)
        [body] = response.json()["items"]
        self.assertEqual((body["title"], body["impact"]), ("Nieuwe titel", "Meer klikken"))
        self.assertEqual(body["description"], "Uitleg")
        self.assertIsNone(body["choice"])
        self.assertIsNone(body["comment"])
        self.assertIsNone(body["chosen_at"])

        for status in ("writing", "shared", "answered", "failed"):
            other, [other_item] = self.add_proposal(status=status, cards=[self.add_card(status="voorstel")])
            self.assert_error(self.client.patch(f"{API}/{other}/items/{other_item}", json={"title": "x"}), 409,
                              MESSAGES["edit_state"])

    def test_edit_item_validation(self):
        proposal, [item] = self.add_proposal(cards=[self.add_card(status="voorstel")])
        url = f"{API}/{proposal}/items/{item}"
        self.assert_error(self.client.patch(url, json={"title": "x" * 201}), 422)
        self.assert_error(self.client.patch(url, json={"title": "   "}), 422, MESSAGES["title_empty"])
        self.assert_error(self.client.patch(url, json={"impact": "x" * 501}), 422)
        self.assert_error(self.client.patch(url, json={"description": "x" * 2001}), 422)
        self.assert_error(self.client.patch(url, json={"current_text": 12}), 422)
        other, [other_item] = self.add_proposal(cards=[self.add_card(status="voorstel")])
        self.assert_error(self.client.patch(f"{API}/{proposal}/items/{other_item}", json={"title": "x"}), 404,
                          MESSAGES["item_not_found"])
        # Null bij een tekstveld maakt het leeg; bij de titel verandert er niets.
        body = self.client.patch(url, json={"title": None, "description": None}).json()["items"][0]
        self.assertEqual((body["title"], body["description"]), ("Onderdeel 1", ""))

    def test_patch_intro_and_reply_by(self):
        proposal, _ = self.add_proposal(cards=[self.add_card(status="voorstel")])
        body = self.client.patch(f"{API}/{proposal}", json={"intro": "Beste klant"}).json()
        self.assertEqual(body["intro"], "Beste klant")
        self.assert_error(self.client.patch(f"{API}/{proposal}", json={"intro": "x" * 2001}), 422)
        self.assert_error(self.client.patch(f"{API}/{proposal}", json={"reply_by": "18-12-2026"}), 422,
                          MESSAGES["date_format"])
        self.assert_error(self.client.patch(f"{API}/{proposal}", json={"reply_by": "2020-01-01"}), 422,
                          MESSAGES["date_past"])

        shared, _ = self.add_proposal(status="shared", cards=[self.add_card(status="voorstel")])
        self.assert_error(self.client.patch(f"{API}/{shared}", json={"intro": "x"}), 409, MESSAGES["edit_state"])
        body = self.client.patch(f"{API}/{shared}", json={"reply_by": "2099-01-05"}).json()
        self.assertEqual(body["reply_by"], "2099-01-05")
        answered, _ = self.add_proposal(status="answered", cards=[self.add_card(status="voorstel")])
        self.assert_error(self.client.patch(f"{API}/{answered}", json={"reply_by": "2099-01-05"}), 409,
                          MESSAGES["reply_by_state"])

    def test_rewrite(self):
        card = self.add_card(status="voorstel")
        proposal, [item] = self.add_proposal(error_message=None, warning="Let op",
                                             cards=[{"card": card, "choice": "vraag", "comment": "?"}])
        response = self.client.post(f"{API}/{proposal}/rewrite")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["status"], "writing")
        self.assertIsNone(body["warning"])
        self.assertIsNone(body["items"][0]["choice"])
        self.enqueue.assert_called_once_with(proposal)

        self.assert_error(self.client.post(f"{API}/{proposal}/rewrite"), 409, MESSAGES["rewrite_state"])
        failed, _ = self.add_proposal(status="failed", cards=[self.add_card(status="voorstel")])
        self.configured.return_value = False
        self.assert_error(self.client.post(f"{API}/{failed}/rewrite"), 503)
        self.assertEqual(self.proposal(failed).status, "failed")
        self.configured.return_value = True
        self.enqueue.return_value = False
        body = self.client.post(f"{API}/{failed}/rewrite").json()
        self.assertEqual((body["status"], body["error_message"]), ("failed", MESSAGES["not_queued"]))


# --- delen -------------------------------------------------------------------------------


class ShareTests(_Base):
    def test_add_workdays_skips_weekend(self):
        friday = date(2026, 12, 11)
        self.assertEqual(add_workdays(friday, 7), date(2026, 12, 22))
        self.assertEqual(add_workdays(date(2026, 12, 9), 7), date(2026, 12, 18))
        self.assertEqual(add_workdays(date(2026, 12, 12), 1), date(2026, 12, 14))

    def test_share_on_with_default_reply_by_and_off(self):
        proposal, _ = self.add_proposal(cards=[self.add_card(status="voorstel")])
        with patch.object(state_module, "today_local", Mock(return_value=date(2026, 12, 11))):
            response = self.client.post(f"{API}/{proposal}/share", json={"shared": True})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["status"], "shared")
        self.assertEqual(body["reply_by"], "2026-12-22")
        self.assertIsNotNone(body["shared_at"])
        self.assert_error(self.client.post(f"{API}/{proposal}/share", json={"shared": True}), 409,
                          MESSAGES["share_state"])

        body = self.client.post(f"{API}/{proposal}/share", json={"shared": False}).json()
        self.assertEqual(body["status"], "concept")
        self.assertIsNone(body["shared_at"])
        self.assert_error(self.client.post(f"{API}/{proposal}/share", json={"shared": False}), 409,
                          MESSAGES["unshare_state"])

        body = self.client.post(f"{API}/{proposal}/share", json={"shared": True, "reply_by": "2099-03-02"}).json()
        self.assertEqual(body["reply_by"], "2099-03-02")

    def test_share_refusals(self):
        incomplete, _ = self.add_proposal(cards=[{"card": self.add_card(status="voorstel"), "description": " "}])
        self.assert_error(self.client.post(f"{API}/{incomplete}/share", json={"shared": True}), 422,
                          MESSAGES["share_incomplete"])
        complete, _ = self.add_proposal(cards=[self.add_card(status="voorstel")])
        self.assert_error(self.client.post(f"{API}/{complete}/share", json={"shared": True, "reply_by": "2020-01-01"}),
                          422, MESSAGES["date_past"])
        self.assert_error(self.client.post(f"{API}/{complete}/share", json={"shared": "ja"}), 422,
                          MESSAGES["share_flag"])
        writing, _ = self.add_proposal(status="writing", cards=[self.add_card(status="voorstel")])
        self.assert_error(self.client.post(f"{API}/{writing}/share", json={"shared": True}), 409,
                          MESSAGES["share_state"])
        self.assertEqual(self.proposal(complete).status, "concept")


# --- verwijderen -------------------------------------------------------------------------


class DeleteTests(_Base):
    def test_delete_item_sends_card_back_to_kans(self):
        first, second = self.add_card(status="voorstel", note="Eigen notitie"), self.add_card(status="voorstel")
        proposal, [item, _] = self.add_proposal(cards=[first, second])
        response = self.client.delete(f"{API}/{proposal}/items/{item}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["work_item_id"] for row in response.json()["items"]], [second])
        card = self.card(first)
        self.assertEqual(card.status, "kans")
        self.assertEqual(card.note, "Eigen notitie")
        self.assertIsNone(self.item(item))

    def test_delete_last_item_and_wrong_status(self):
        proposal, [item] = self.add_proposal(cards=[self.add_card(status="voorstel")])
        self.assert_error(self.client.delete(f"{API}/{proposal}/items/{item}"), 409, MESSAGES["last_item"])
        shared, items = self.add_proposal(status="shared", cards=[self.add_card(status="voorstel"),
                                                                   self.add_card(status="voorstel")])
        self.assert_error(self.client.delete(f"{API}/{shared}/items/{items[0]}"), 409, MESSAGES["remove_state"])
        failed, items = self.add_proposal(status="failed", cards=[self.add_card(status="voorstel"),
                                                                   self.add_card(status="voorstel")])
        self.assertEqual(self.client.delete(f"{API}/{failed}/items/{items[0]}").status_code, 200)

    def test_delete_item_when_card_is_done_leaves_card(self):
        done = self.add_card(status="done", done_at=NOW)
        proposal, [item, _] = self.add_proposal(cards=[done, self.add_card(status="voorstel")])
        response = self.client.delete(f"{API}/{proposal}/items/{item}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.card(done).status, "done")

    def test_delete_item_of_site_changes_card_does_not_touch_source(self):
        card = self.add_card(status="voorstel", source="site_changes")
        proposal, [item, _] = self.add_proposal(cards=[card, self.add_card(status="voorstel")])
        with patch.object(actions_module, "ADAPTERS", {}):  # elke bronaanroep zou falen
            response = self.client.delete(f"{API}/{proposal}/items/{item}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.card(card).status, "kans")

    def test_delete_item_with_missing_card(self):
        proposal, [item, _] = self.add_proposal(cards=[str(uuid.uuid4()), self.add_card(status="voorstel")])
        self.assertEqual(self.client.delete(f"{API}/{proposal}/items/{item}").status_code, 200)

    def test_delete_proposal_sends_open_cards_back(self):
        waiting = self.add_card(status="voorstel", source="site_changes")
        done = self.add_card(status="done", done_at=NOW)
        proposal, items = self.add_proposal(status="shared", cards=[waiting, done, str(uuid.uuid4())])
        with patch.object(actions_module, "ADAPTERS", {}):
            response = self.client.delete(f"{API}/{proposal}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(self.card(waiting).status, "kans")
        self.assertEqual(self.card(done).status, "done")
        self.assertIsNone(self.proposal(proposal))
        self.assertTrue(all(self.item(item_id) is None for item_id in items))
        self.assert_error(self.client.delete(f"{API}/{proposal}"), 404)

    def test_delete_answered_proposal_leaves_closed_items_alone(self):
        """Een kaart uit een afgesloten onderdeel die intussen in een nieuw voorstel zit, blijft daar."""
        card = self.add_card(status="voorstel")
        question = self.add_card(status="voorstel")
        old, _ = self.add_proposal(status="answered", cards=[
            {"card": card, "choice": "niet_akkoord"},
            {"card": question, "choice": "vraag", "comment": "Hoe?"},
        ])
        self.add_proposal(status="concept", cards=[card])
        self.assertEqual(self.client.delete(f"{API}/{old}").status_code, 200)
        self.assertEqual(self.card(card).status, "voorstel")
        self.assertEqual(self.card(question).status, "kans")


# --- vraag afhandelen --------------------------------------------------------------------


class ResolveTests(_Base):
    def test_resolve_akkoord_moves_to_todo_once(self):
        card = self.add_card(status="voorstel")
        proposal, [item] = self.add_proposal(status="answered", cards=[{"card": card, "choice": "vraag",
                                                                        "comment": "Wat kost het?"}])
        url = f"{API}/{proposal}/items/{item}/resolve"
        response = self.client.post(url, json={"resolution": "akkoord"})
        self.assertEqual(response.status_code, 200, response.text)
        [body] = response.json()["items"]
        self.assertEqual((body["choice"], body["resolution"], body["resolved_by_name"]), ("vraag", "akkoord", "jan"))
        self.assertIsNotNone(body["resolved_at"])
        self.assertEqual(response.json()["counts"]["open_questions"], 0)
        self.assertEqual(self.card(card).status, "todo")

        self.assert_error(self.client.post(url, json={"resolution": "niet_akkoord"}), 409, MESSAGES["resolve_state"])
        self.assertEqual(self.card(card).status, "todo")
        self.assertEqual(self.item(item).resolution, "akkoord")

    def test_resolve_niet_akkoord_adds_note_line(self):
        card = self.add_card(status="voorstel", note="Eerst met Piet bellen.")
        proposal, [item] = self.add_proposal(status="answered", cards=[{"card": card, "choice": "vraag",
                                                                        "comment": "?"}])
        response = self.client.post(f"{API}/{proposal}/items/{item}/resolve", json={"resolution": "niet_akkoord"})
        self.assertEqual(response.status_code, 200, response.text)
        row = self.card(card)
        self.assertEqual(row.status, "kans")
        self.assertEqual(
            row.note,
            "Eerst met Piet bellen.\n\nNiet akkoord na contact (voorstel 9 dec, vastgelegd door jan).",
        )

    def test_resolve_refusals(self):
        proposal, [akkoord, question] = self.add_proposal(status="answered", cards=[
            {"card": self.add_card(status="todo"), "choice": "akkoord"},
            {"card": self.add_card(status="voorstel"), "choice": "vraag", "comment": "?"},
        ])
        self.assert_error(self.client.post(f"{API}/{proposal}/items/{akkoord}/resolve", json={"resolution": "akkoord"}),
                          409, MESSAGES["resolve_state"])
        self.assert_error(self.client.post(f"{API}/{proposal}/items/{question}/resolve", json={"resolution": "vraag"}),
                          422, MESSAGES["resolution"])
        shared, [item] = self.add_proposal(status="shared", cards=[{"card": self.add_card(status="voorstel"),
                                                                    "choice": "vraag", "comment": "?"}])
        self.assert_error(self.client.post(f"{API}/{shared}/items/{item}/resolve", json={"resolution": "akkoord"}),
                          409, MESSAGES["resolve_state"])

    def test_resolve_when_card_moved_meanwhile_leaves_card(self):
        card = self.add_card(status="doing")
        proposal, [item] = self.add_proposal(status="answered", cards=[{"card": card, "choice": "vraag",
                                                                        "comment": "?"}])
        response = self.client.post(f"{API}/{proposal}/items/{item}/resolve", json={"resolution": "niet_akkoord"})
        self.assertEqual(response.status_code, 200, response.text)
        row = self.card(card)
        self.assertEqual(row.status, "doing")
        self.assertIsNone(row.note)


if __name__ == "__main__":
    unittest.main()
