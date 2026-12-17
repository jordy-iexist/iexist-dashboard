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



# --- paginakaart: punten kiezen ----------------------------------------------------------


PAGE_ITEMS = [
    {"key": "k-faq", "title": "FAQ toevoegen", "url": "https://klant.nl/seo/", "severity": "hoog",
     "ref": {"page_url": "https://klant.nl/seo/", "group": "scan"}},
    {"key": "k-title", "title": "Meta title herschrijven", "url": "https://klant.nl/seo/", "severity": None,
     "ref": {"page_url": "https://klant.nl/seo/", "group": "suggestion"}},
    {"key": "k-sectie", "title": "Sectie: Diensten", "url": "https://klant.nl/seo/", "severity": None,
     "ref": {"page_url": "https://klant.nl/seo/", "group": "section"}},
]
POINTS = [
    {"key": "k-faq", "label": "FAQ", "current_text": "", "proposed_text": "", "approach": "We voegen vragen toe."},
    {"key": "k-title", "label": "Titel", "current_text": "Oud", "proposed_text": "Nieuw", "approach": ""},
    {"key": "k-sectie", "label": "Sectie", "current_text": "Oud", "proposed_text": "Nieuw", "approach": ""},
]


class _PageBase(_Base):
    def add_page_card(self, status="voorstel", **fields):
        return self.add_card(status=status, source="site_changes", items=list(PAGE_ITEMS), title="Content verbeteren /seo/",
                             **fields)

    def add_card(self, *, items=None, **fields):
        card_id = super().add_card(**fields)
        if items is not None:
            self.set_card(card_id, items=items, item_count=len(items))
        return card_id

    def points_url(self, proposal, item):
        return f"{API}/{proposal}/items/{item}/points"


class PageCardTests(_PageBase):
    def test_create_sets_scope_to_current_points(self):
        page = self.add_page_card(status="kans")
        manual = self.add_card()
        body = self.create([page, manual]).json()
        self.assertEqual(self.card(page).scope_keys, ["k-faq", "k-title", "k-sectie"])
        self.assertIsNone(self.card(manual).scope_keys)
        page_item, manual_item = body["items"]
        self.assertIsNone(self.item(page_item["id"]).point_keys)
        self.assertEqual(page_item["point_keys"], ["k-faq", "k-title", "k-sectie"])
        self.assertEqual(page_item["available_points"], [
            {"key": "k-faq", "label": "FAQ toevoegen", "group": "scan"},
            {"key": "k-title", "label": "Meta title herschrijven", "group": "suggestion"},
            {"key": "k-sectie", "label": "Sectie: Diensten", "group": "section"},
        ])
        self.assertEqual((page_item["points"], page_item["points_changed"]), (None, False))
        self.assertEqual((manual_item["available_points"], manual_item["point_keys"], manual_item["points"]),
                         (None, None, None))

    def test_choose_points_sets_scope_and_flags_change(self):
        card = self.add_page_card(scope_keys=["k-faq", "k-title", "k-sectie"])
        proposal, [item] = self.add_proposal(cards=[{"card": card, "points": POINTS, "choice": "akkoord"}])
        detail = self.client.get(f"{API}/{proposal}").json()
        self.assertFalse(detail["items"][0]["points_changed"])
        self.assertEqual([p["group"] for p in detail["items"][0]["points"]], ["scan", "suggestion", "section"])

        response = self.client.patch(self.points_url(proposal, item), json={"point_keys": ["k-title", "k-faq"]})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()["items"][0]
        self.assertEqual(body["point_keys"], ["k-title", "k-faq"])
        self.assertTrue(body["points_changed"])
        self.assertIsNone(body["choice"])
        # De teksten blijven staan tot opnieuw schrijven.
        self.assertEqual(len(body["points"]), 3)
        self.assertEqual(self.card(card).scope_keys, ["k-title", "k-faq"])
        self.assertEqual(self.item(item).point_keys, ["k-title", "k-faq"])

    def test_page_card_link_fields_and_point_type_keys(self):
        from app.db.models import LaunchContentPage, LaunchScan
        from app.features.launch_checklist.services.discovery import url_key

        page_url = "https://klant.nl/seo/"
        scan = str(uuid.uuid4())
        self.add(LaunchScan(id=scan, customer_website_id=self.customer, phase=3, status="completed",
                            base_url="https://klant.nl/", created_by=USER, created_at=CREATED, updated_at=CREATED,
                            completed_at=CREATED))
        page = str(uuid.uuid4())
        self.add(LaunchContentPage(id=page, scan_id=scan, url=page_url, path="/seo/", title="SEO", created_at=CREATED))
        # `ref.type` op twee punten; het derde (oude kaart) heeft hem niet.
        items = [dict(row, ref=dict(row["ref"])) for row in PAGE_ITEMS]
        items[0]["ref"]["type"] = "c3_faq"
        items[1]["ref"]["type"] = "c3_meta_title"
        card = self.add_card(status="voorstel", source="site_changes", items=items, title="Content verbeteren /seo/",
                             group_key=url_key(page_url))
        other = self.add_page_card(group_key=url_key("https://klant.nl/weg/"))
        manual = self.add_card()
        proposal, _items = self.add_proposal(cards=[{"card": card, "points": POINTS}, other, manual])

        detail = self.client.get(f"{API}/{proposal}").json()
        page_item, other_item, manual_item = detail["items"]
        self.assertEqual((page_item["card"]["content_page_id"], page_item["card"]["page_url"]), (page, page_url))
        self.assertEqual([p["type_key"] for p in page_item["points"]], ["c3_faq", "c3_meta_title", None])
        # Geen contentpagina voor deze URL in de laatste fase 3-scan.
        self.assertEqual((other_item["card"]["content_page_id"], other_item["card"]["page_url"]), (None, page_url))
        self.assertEqual((manual_item["card"]["content_page_id"], manual_item["card"]["page_url"]), (None, None))

    def test_choose_points_refusals(self):
        card = self.add_page_card()
        proposal, [item] = self.add_proposal(cards=[card])
        url = self.points_url(proposal, item)
        self.assert_error(self.client.patch(url, json={"point_keys": []}), 422, MESSAGES["points_empty"])
        self.assert_error(self.client.patch(url, json={"point_keys": "k-faq"}), 422, MESSAGES["points_format"])
        self.assert_error(self.client.patch(url, json={}), 422, MESSAGES["points_format"])
        self.assert_error(self.client.patch(url, json={"point_keys": ["k-faq", "onbekend"]}), 422,
                          MESSAGES["points_unknown"])
        self.assertIsNone(self.card(card).scope_keys)

        manual = self.add_card(status="voorstel")
        other, [manual_item] = self.add_proposal(cards=[manual])
        self.assert_error(self.client.patch(self.points_url(other, manual_item), json={"point_keys": ["x"]}), 422,
                          MESSAGES["points_card"])
        shared, [shared_item] = self.add_proposal(status="shared", cards=[self.add_page_card()])
        self.assert_error(self.client.patch(self.points_url(shared, shared_item), json={"point_keys": ["k-faq"]}),
                          409, MESSAGES["edit_state"])
        moved = self.add_page_card(status="todo")
        third, [moved_item] = self.add_proposal(cards=[moved])
        self.assert_error(self.client.patch(self.points_url(third, moved_item), json={"point_keys": ["k-faq"]}),
                          409, MESSAGES["points_card_state"])
        self.assert_error(self.client.patch(self.points_url(proposal, "onbekend"), json={"point_keys": ["k-faq"]}),
                          404, MESSAGES["item_not_found"])

    def test_rewrite_one_item(self):
        card = self.add_page_card()
        other = self.add_card(status="voorstel")
        proposal, [item, other_item] = self.add_proposal(
            warning="Let op", cards=[{"card": card, "choice": "vraag", "comment": "?"},
                                     {"card": other, "choice": "akkoord"}])
        response = self.client.post(f"{API}/{proposal}/items/{item}/rewrite")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((body["status"], body["warning"]), ("writing", "Let op"))
        self.assertEqual([i["choice"] for i in body["items"]], [None, "akkoord"])
        self.enqueue.assert_called_once_with(proposal, [item])

        # Tijdens het schrijven, of als het voorstel niet klaar is: 409.
        self.assert_error(self.client.post(f"{API}/{proposal}/items/{item}/rewrite"), 409,
                          MESSAGES["item_rewrite_state"])
        failed, [failed_item] = self.add_proposal(status="failed", cards=[self.add_page_card()])
        self.assert_error(self.client.post(f"{API}/{failed}/items/{failed_item}/rewrite"), 409,
                          MESSAGES["item_rewrite_state"])

    def test_rewrite_one_item_not_queued_goes_back_to_concept(self):
        proposal, [item] = self.add_proposal(warning="Let op", cards=[self.add_page_card()])
        self.enqueue.return_value = False
        body = self.client.post(f"{API}/{proposal}/items/{item}/rewrite").json()
        self.assertEqual((body["status"], body["error_message"]), ("concept", None))
        self.assertEqual(body["warning"], f"{MESSAGES['not_queued']}\nLet op")

    def test_rewrite_one_item_claude_not_configured(self):
        proposal, [item] = self.add_proposal(cards=[self.add_page_card()])
        self.configured.return_value = False
        self.assert_error(self.client.post(f"{API}/{proposal}/items/{item}/rewrite"), 503)
        self.assertEqual(self.proposal(proposal).status, "concept")

    def test_rewrite_item_recovers_stale_writing_on_get(self):
        proposal, [item] = self.add_proposal(cards=[self.add_page_card()])
        self.client.post(f"{API}/{proposal}/items/{item}/rewrite")
        with self.Session() as db:
            db.get(Proposal, proposal).updated_at = NOW - timedelta(minutes=30)
            db.commit()
        self.assertEqual(self.client.get(f"{API}/{proposal}").json()["status"], "failed")

    def test_edit_point_texts(self):
        proposal, [item] = self.add_proposal(cards=[{"card": self.add_page_card(), "points": POINTS,
                                                     "choice": "akkoord"}])
        url = f"{API}/{proposal}/items/{item}"
        response = self.client.patch(url, json={"points": [
            {"key": "k-title", "proposed_text": "Nog beter", "label": "  Titel   in Google "},
            {"key": "k-faq", "approach": None, "label": None},
        ]})
        self.assertEqual(response.status_code, 200, response.text)
        stored = self.item(item).points
        self.assertEqual(stored[1], {"key": "k-title", "label": "Titel in Google", "current_text": "Oud",
                                     "proposed_text": "Nog beter", "approach": ""})
        self.assertEqual(stored[0], {**POINTS[0], "approach": ""})
        self.assertEqual(stored[2], POINTS[2])
        self.assertIsNone(self.item(item).choice)

        self.assert_error(self.client.patch(url, json={"points": [{"key": "weg", "label": "x"}]}), 422,
                          MESSAGES["point_missing"])
        self.assert_error(self.client.patch(url, json={"points": [{"key": "k-faq", "label": "  "}]}), 422,
                          MESSAGES["point_label_empty"])
        self.assert_error(self.client.patch(url, json={"points": [{"key": "k-faq", "approach": "x" * 1001}]}), 422)
        self.assert_error(self.client.patch(url, json={"points": "x"}), 422, MESSAGES["points_format"])
        self.assertEqual(self.item(item).points[1]["proposed_text"], "Nog beter")

    def test_back_to_kans_clears_scope(self):
        removed = self.add_page_card(scope_keys=["k-faq"])
        kept = self.add_card(status="voorstel")
        proposal, [item, _] = self.add_proposal(cards=[removed, kept])
        self.assertEqual(self.client.delete(f"{API}/{proposal}/items/{item}").status_code, 200)
        self.assertEqual((self.card(removed).status, self.card(removed).scope_keys), ("kans", None))

        whole = self.add_page_card(scope_keys=["k-faq"])
        proposal, _ = self.add_proposal(cards=[whole])
        self.assertEqual(self.client.delete(f"{API}/{proposal}").status_code, 200)
        self.assertEqual((self.card(whole).status, self.card(whole).scope_keys), ("kans", None))

    def test_resolve_akkoord_keeps_scope(self):
        card = self.add_page_card(scope_keys=["k-faq"])
        proposal, [item] = self.add_proposal(status="answered", cards=[{"card": card, "choice": "vraag",
                                                                        "comment": "?"}])
        self.client.post(f"{API}/{proposal}/items/{item}/resolve", json={"resolution": "akkoord"})
        self.assertEqual((self.card(card).status, self.card(card).scope_keys), ("todo", ["k-faq"]))

# --- paginaonderdeel: vragen per punt afhandelen -----------------------------------------


def _point_choices(**choices):
    return {key: {"choice": choice, "comment": "?" if choice == "vraag" else None,
                  "chosen_at": NOW.isoformat()} for key, choice in choices.items()}


class PointResolveTests(_PageBase):
    def answered(self, choices, **card_fields):
        card = self.add_page_card(scope_keys=["k-faq", "k-title", "k-sectie"], **card_fields)
        point_choices = _point_choices(**choices)
        summary = "vraag" if "vraag" in choices.values() else "akkoord"
        proposal, [item] = self.add_proposal(status="answered", cards=[
            {"card": card, "points": POINTS, "point_choices": point_choices, "choice": summary}])
        return card, proposal, item

    def resolve_point(self, proposal, item, key, resolution):
        return self.client.post(f"{API}/{proposal}/items/{item}/points/{key}/resolve",
                                json={"resolution": resolution})

    def test_detail_shows_choice_per_point(self):
        _card, proposal, _item = self.answered({"k-faq": "vraag", "k-title": "akkoord", "k-sectie": "niet_akkoord"})
        [body] = self.client.get(f"{API}/{proposal}").json()["items"]
        self.assertEqual([(p["key"], p["choice"], p["comment"]) for p in body["points"]],
                         [("k-faq", "vraag", "?"), ("k-title", "akkoord", None), ("k-sectie", "niet_akkoord", None)])
        self.assertIsNotNone(body["points"][0]["chosen_at"])
        self.assertIsNone(body["points"][0]["resolution"])

    def test_resolve_per_point_moves_after_last_question(self):
        card, proposal, item = self.answered({"k-faq": "vraag", "k-title": "akkoord", "k-sectie": "vraag"})
        response = self.resolve_point(proposal, item, "k-faq", "akkoord")
        self.assertEqual(response.status_code, 200, response.text)
        [body] = response.json()["items"]
        self.assertEqual((body["points"][0]["resolution"], body["resolution"], body["resolved_at"]),
                         ("akkoord", None, None))
        self.assertIsNotNone(body["points"][0]["resolved_at"])
        self.assertEqual(response.json()["counts"]["open_questions"], 1)
        self.assertEqual(self.card(card).status, "voorstel")

        self.assert_error(self.resolve_point(proposal, item, "k-faq", "akkoord"), 409, MESSAGES["resolve_point_state"])
        self.assert_error(self.resolve_point(proposal, item, "k-title", "akkoord"), 409,
                          MESSAGES["resolve_point_state"])

        response = self.resolve_point(proposal, item, "k-sectie", "niet_akkoord")
        self.assertEqual(response.status_code, 200, response.text)
        [body] = response.json()["items"]
        self.assertEqual((body["choice"], body["resolution"], body["resolved_by_name"]), ("vraag", "akkoord", "jan"))
        self.assertEqual(response.json()["counts"]["open_questions"], 0)
        row = self.card(card)
        self.assertEqual((row.status, row.scope_keys), ("todo", ["k-faq", "k-title"]))

    def test_resolve_all_points_rejected_goes_to_kans_with_note(self):
        card, proposal, item = self.answered({"k-faq": "vraag", "k-title": "niet_akkoord", "k-sectie": "niet_akkoord"})
        self.assertEqual(self.resolve_point(proposal, item, "k-faq", "niet_akkoord").status_code, 200)
        row = self.card(card)
        self.assertEqual((row.status, row.scope_keys), ("kans", None))
        self.assertEqual(row.note, "Niet akkoord na contact (voorstel 9 dec, vastgelegd door jan).")
        self.assertEqual(self.item(item).resolution, "niet_akkoord")

    def test_item_resolve_handles_every_open_point(self):
        card, proposal, item = self.answered({"k-faq": "vraag", "k-title": "vraag", "k-sectie": "niet_akkoord"})
        response = self.client.post(f"{API}/{proposal}/items/{item}/resolve", json={"resolution": "akkoord"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([p["resolution"] for p in response.json()["items"][0]["points"]], ["akkoord", "akkoord", None])
        self.assertEqual((self.card(card).status, self.card(card).scope_keys), ("todo", ["k-faq", "k-title"]))
        self.assert_error(self.client.post(f"{API}/{proposal}/items/{item}/resolve", json={"resolution": "akkoord"}),
                          409, MESSAGES["resolve_state"])

    def test_resolve_point_refusals(self):
        _card, proposal, item = self.answered({"k-faq": "vraag", "k-title": "akkoord", "k-sectie": "akkoord"})
        self.assert_error(self.resolve_point(proposal, item, "k-faq", "vraag"), 422, MESSAGES["resolution"])
        self.assert_error(self.resolve_point(proposal, item, "onbekend", "akkoord"), 404, MESSAGES["point_not_found"])
        shared_card = self.add_page_card()
        shared, [shared_item] = self.add_proposal(status="shared", cards=[
            {"card": shared_card, "points": POINTS, "point_choices": _point_choices(**{"k-faq": "vraag"})}])
        self.assert_error(self.resolve_point(shared, shared_item, "k-faq", "akkoord"), 409, MESSAGES["resolve_state"])

    def test_changing_points_or_texts_clears_point_choices(self):
        card = self.add_page_card(scope_keys=["k-faq", "k-title", "k-sectie"])
        choices = _point_choices(**{"k-faq": "akkoord", "k-title": "akkoord", "k-sectie": "akkoord"})
        proposal, [item] = self.add_proposal(cards=[{"card": card, "points": POINTS, "point_choices": choices,
                                                     "choice": "akkoord"}])
        response = self.client.patch(self.points_url(proposal, item), json={"point_keys": ["k-faq"]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([p["choice"] for p in response.json()["items"][0]["points"]], [None] * 3)
        self.assertIsNone(self.item(item).point_choices)

        with self.Session() as db:
            db.get(ProposalItem, item).point_choices = choices
            db.commit()
        self.client.patch(f"{API}/{proposal}/items/{item}", json={"title": "Nieuwe titel"})
        self.assertIsNone(self.item(item).point_choices)

        with self.Session() as db:
            db.get(ProposalItem, item).point_choices = choices
            db.commit()
        self.assertEqual(self.client.post(f"{API}/{proposal}/items/{item}/rewrite").status_code, 200)
        self.assertIsNone(self.item(item).point_choices)


if __name__ == "__main__":
    unittest.main()
