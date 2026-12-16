"""Openbare endpoints van het voorstel (features/proposals/public_router), zonder inloggen.

In-memory SQLite, geen netwerk; de rate limit (Redis) is vervangen. SQLite handhaaft de
foreign keys niet; een ontbrekende kaart moet de code dus zelf aankunnen.
"""
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CustomerWebsite, Proposal, ProposalItem, User, WorkItem
from app.db.session import get_db
from app.features.proposals import public_router as public_module
from app.features.proposals.public_router import MESSAGES, router
from app.features.work_queue.services import actions as actions_module
from app.features.work_queue.services.types import ACTIVE_STATUSES

USER = "user-1"
NOW = datetime.now(timezone.utc)
CREATED = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
API = "/api/proposal-share"

PUBLIC_KEYS = {
    "customer_name", "form_of_address", "prepared_by", "created_on", "reply_by", "intro", "state",
    "submitted_at", "submitted_name", "items", "round", "rounds",
}
PUBLIC_ITEM_KEYS = {
    "id", "position", "category", "category_label", "title", "description", "current_text", "proposed_text",
    "impact", "choice", "comment", "points", "outcome", "round", "locked", "done",
}


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.add(User(id=USER, email="jan.devries@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW))
        self.customer = str(uuid.uuid4())
        self.add(CustomerWebsite(id=self.customer, name="Klant A", base_url="https://klant.nl/", domain="klant.nl",
                                 created_by=USER, created_at=NOW, updated_at=NOW))

        patcher = patch.object(public_module, "enforce_rate_limit", Mock())
        self.rate_limit = patcher.start()
        self.addCleanup(patcher.stop)

        self.app = FastAPI()
        self.app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        self.app.dependency_overrides[get_db] = override_db
        self.client = TestClient(self.app)

    def add(self, *rows):
        with self.Session() as db:
            db.add_all(rows)
            db.commit()

    def add_card(self, *, status="voorstel", source="manual", **fields):
        card_id = str(uuid.uuid4())
        group_key = None if source == "manual" else f"groep-{card_id[:8]}"
        self.add(WorkItem(
            id=card_id, customer_website_id=self.customer, source=source, group_key=group_key,
            active_key=group_key if status in ACTIVE_STATUSES else None, status=status, kind="content",
            title=fields.pop("title", "Kaart"), severity="middel", item_count=0, items=fields.pop("items", []),
            position=1000.0, created_at=NOW, updated_at=NOW, **fields,
        ))
        return card_id

    def add_proposal(self, *, status="shared", cards=(), **fields):
        proposal_id = str(uuid.uuid4())
        token = uuid.uuid4().hex + uuid.uuid4().hex[:11]
        rows = [Proposal(
            id=proposal_id, customer_website_id=self.customer, status=status, intro=fields.pop("intro", "Hallo"),
            share_token=token, created_by=USER, created_at=CREATED, updated_at=fields.pop("updated_at", NOW),
            ai_usage={"input_tokens": 10}, **fields,
        )]
        item_ids = []
        for position, spec in enumerate(cards, start=1):
            spec = dict(spec) if isinstance(spec, dict) else {"card": spec}
            item_id = str(uuid.uuid4())
            item_ids.append(item_id)
            rows.append(ProposalItem(
                id=item_id, proposal_id=proposal_id, work_item_id=spec.pop("card"), position=position,
                category=spec.pop("category", "techniek"), title=f"Onderdeel {position}", description="Uitleg",
                created_at=NOW, updated_at=NOW, **spec,
            ))
        self.add(*rows)
        return token, proposal_id, item_ids

    def card(self, card_id):
        with self.Session() as db:
            row = db.get(WorkItem, card_id)
            db.expunge(row)
            return row

    def proposal(self, proposal_id):
        with self.Session() as db:
            row = db.get(Proposal, proposal_id)
            db.expunge(row)
            return row

    def set_card(self, card_id, **fields):
        with self.Session() as db:
            row = db.get(WorkItem, card_id)
            for key, value in fields.items():
                setattr(row, key, value)
            db.commit()

    def choose(self, token, item_id, choice, comment=None):
        return self.client.put(f"{API}/{token}/items/{item_id}", json={"choice": choice, "comment": comment})

    def submit(self, token, name="Piet Jansen"):
        return self.client.post(f"{API}/{token}/submit", json={"name": name})

    def assert_error(self, response, status, detail=None):
        self.assertEqual(response.status_code, status, response.text)
        if detail is not None:
            self.assertEqual(response.json(), {"detail": detail})


# --- lezen -------------------------------------------------------------------------------


class ReadTests(_Base):
    def test_only_shared_and_answered_are_visible(self):
        for status in ("writing", "concept", "failed"):
            token, _, _ = self.add_proposal(status=status, cards=[self.add_card()])
            self.assert_error(self.client.get(f"{API}/{token}"), 404, MESSAGES["not_found"])
        self.assert_error(self.client.get(f"{API}/onbekend-token-van-voldoende-lengte"), 404, MESSAGES["not_found"])
        self.assert_error(self.client.get(f"{API}/{'x' * 80}"), 404, MESSAGES["not_found"])
        for status in ("shared", "answered"):
            token, _, _ = self.add_proposal(status=status, cards=[self.add_card()])
            self.assertEqual(self.client.get(f"{API}/{token}").status_code, 200)

    def test_exact_keys_and_values(self):
        token, proposal_id, [item] = self.add_proposal(reply_by=date(2026, 12, 18),
                                                       cards=[{"card": self.add_card(), "choice": "vraag",
                                                               "comment": "Hoe lang duurt dit?"}])
        body = self.client.get(f"{API}/{token}").json()
        self.assertEqual(set(body), PUBLIC_KEYS)
        self.assertEqual(set(body["items"][0]), PUBLIC_ITEM_KEYS)
        self.assertEqual(body["customer_name"], "Klant A")
        self.assertEqual(body["form_of_address"], "je")
        self.assertEqual(body["prepared_by"], "Jan.devries")
        self.assertEqual(body["created_on"], "2026-12-09")
        self.assertEqual(body["reply_by"], "2026-12-18")
        self.assertEqual(body["state"], "open")
        self.assertEqual(body["items"][0]["id"], item)
        self.assertEqual(body["items"][0]["category_label"], "Techniek")
        self.assertEqual(body["items"][0]["choice"], "vraag")
        self.assertNotIn("iexist.nl", str(body))
        self.assertNotIn(proposal_id, str(body))

    def test_points_per_page_with_keys_and_choices(self):
        points = [{"key": "geheim-1", "label": "Titel in Google", "current_text": "Oud", "proposed_text": "Nieuw",
                   "approach": ""},
                  {"key": "geheim-2", "label": "FAQ", "current_text": "", "proposed_text": "",
                   "approach": "We voegen vragen toe."}]
        token, _, _ = self.add_proposal(cards=[{"card": self.add_card(), "points": points,
                                                "point_choices": {"geheim-2": {"choice": "vraag", "comment": "Hoe?"},
                                                                  "weg": {"choice": "akkoord"}}},
                                               {"card": self.add_card()}])
        body = self.client.get(f"{API}/{token}").json()
        self.assertEqual(body["items"][0]["points"], [
            {"key": "geheim-1", "label": "Titel in Google", "current_text": "Oud", "proposed_text": "Nieuw",
             "approach": "", "choice": None, "comment": None, "outcome": None, "round": 1, "locked": False,
             "done": False},
            {"key": "geheim-2", "label": "FAQ", "current_text": "", "proposed_text": "",
             "approach": "We voegen vragen toe.", "choice": "vraag", "comment": "Hoe?", "outcome": None, "round": 1,
             "locked": False, "done": False},
        ])
        self.assertIsNone(body["items"][1]["points"])

    def test_form_of_address_from_customer(self):
        with self.Session() as db:
            db.get(CustomerWebsite, self.customer).form_of_address = "u"
            db.commit()
        token, _, _ = self.add_proposal(cards=[self.add_card()])
        self.assertEqual(self.client.get(f"{API}/{token}").json()["form_of_address"], "u")

    def test_get_has_no_side_effects(self):
        token, proposal_id, _ = self.add_proposal(updated_at=NOW - timedelta(hours=1), cards=[self.add_card()])
        before = self.proposal(proposal_id)
        self.client.get(f"{API}/{token}")
        after = self.proposal(proposal_id)
        self.assertEqual((after.status, after.updated_at), (before.status, before.updated_at))
        self.rate_limit.assert_not_called()


# --- keuze -------------------------------------------------------------------------------


class ChoiceTests(_Base):
    def test_save_and_clear_choice(self):
        token, _, [item] = self.add_proposal(cards=[self.add_card()])
        response = self.choose(token, item, "vraag", "  Wat kost dit?  ")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(set(body), {"id", "choice", "comment", "chosen_at", "points"})
        self.assertIsNone(body["points"])
        self.assertEqual((body["id"], body["choice"], body["comment"]), (item, "vraag", "Wat kost dit?"))
        self.assertIsNotNone(body["chosen_at"])
        self.rate_limit.assert_called_once()
        _args, kwargs = self.rate_limit.call_args
        self.assertEqual(kwargs, {"key": f"proposal-share:{token[:16]}", "limit": 120, "window_seconds": 60})

        body = self.choose(token, item, None, "").json()
        self.assertEqual((body["choice"], body["comment"], body["chosen_at"]), (None, None, None))

    def test_refusals(self):
        token, _, [item] = self.add_proposal(cards=[self.add_card()])
        self.assert_error(self.choose(token, item, "misschien"), 422, MESSAGES["choice"])
        self.assert_error(self.choose(token, item, "akkoord", "x" * 2001), 422, MESSAGES["comment_long"])
        self.assert_error(self.choose(token, item, "akkoord", 5), 422, MESSAGES["comment_type"])
        _, _, [foreign] = self.add_proposal(cards=[self.add_card()])
        self.assert_error(self.choose(token, foreign, "akkoord"), 404, MESSAGES["not_found"])
        self.assert_error(self.choose(token, "onbekend", "akkoord"), 404, MESSAGES["not_found"])
        concept, _, [concept_item] = self.add_proposal(status="concept", cards=[self.add_card()])
        self.assert_error(self.choose(concept, concept_item, "akkoord"), 404, MESSAGES["not_found"])
        answered, _, [answered_item] = self.add_proposal(status="answered", cards=[self.add_card()])
        self.assert_error(self.choose(answered, answered_item, "akkoord"), 409, MESSAGES["submitted"])

    def test_choice_after_submit_gives_409(self):
        token, _, [item] = self.add_proposal(cards=[self.add_card()])
        self.choose(token, item, "akkoord")
        self.assertEqual(self.submit(token).status_code, 200)
        self.assert_error(self.choose(token, item, "niet_akkoord"), 409, MESSAGES["submitted"])


# --- versturen ---------------------------------------------------------------------------


class SubmitTests(_Base):
    def test_incomplete_gives_422_and_changes_nothing(self):
        first, second = self.add_card(), self.add_card()
        token, proposal_id, [a, _b] = self.add_proposal(cards=[first, second])
        self.choose(token, a, "akkoord")
        self.assert_error(self.submit(token), 422, MESSAGES["incomplete"])
        self.assertEqual(self.proposal(proposal_id).status, "shared")
        self.assertEqual(self.card(first).status, "voorstel")

    def test_question_without_comment_gives_422(self):
        token, proposal_id, [item] = self.add_proposal(cards=[self.add_card()])
        self.choose(token, item, "vraag")
        self.assert_error(self.submit(token), 422, MESSAGES["question_comment"])
        self.assertEqual(self.proposal(proposal_id).status, "shared")

    def test_name_checks(self):
        token, _, [item] = self.add_proposal(cards=[self.add_card()])
        self.choose(token, item, "akkoord")
        self.assert_error(self.submit(token, "   "), 422, MESSAGES["name_empty"])
        self.assert_error(self.submit(token, "x" * 121), 422, MESSAGES["name_long"])
        self.assert_error(self.client.post(f"{API}/{token}/submit", json={}), 422, MESSAGES["name_empty"])

    def test_unknown_or_concept_gives_404(self):
        self.assert_error(self.submit("onbekend-token-van-voldoende-lengte"), 404, MESSAGES["not_found"])
        token, _, _ = self.add_proposal(status="concept", cards=[self.add_card()])
        self.assert_error(self.submit(token), 404, MESSAGES["not_found"])

    def test_three_routes_of_a_card(self):
        yes = self.add_card(source="site_changes")
        no = self.add_card(note="Bestaande notitie.")
        question = self.add_card()
        token, proposal_id, [a, b, c] = self.add_proposal(cards=[yes, no, question])
        self.choose(token, a, "akkoord")
        self.choose(token, b, "niet_akkoord", "Te duur\nvoor nu")
        self.choose(token, c, "vraag", "Wanneer?")
        with patch.object(actions_module, "ADAPTERS", {}):  # geen bronaanroep
            response = self.submit(token, "  Piet   Jansen ")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["state"], "submitted")
        self.assertEqual(body["submitted_name"], "Piet Jansen")
        self.assertIsNotNone(body["submitted_at"])
        self.assertEqual(set(body), PUBLIC_KEYS)

        self.assertEqual(self.card(yes).status, "todo")
        rejected = self.card(no)
        self.assertEqual(rejected.status, "kans")
        self.assertEqual(rejected.note,
                         "Bestaande notitie.\n\nKlant niet akkoord (voorstel 9 dec, Piet Jansen): Te duur voor nu")
        self.assertEqual(self.card(question).status, "voorstel")
        self.assertEqual(self.proposal(proposal_id).status, "answered")

    def test_rejection_without_comment_ends_with_period(self):
        card = self.add_card()
        token, _, [item] = self.add_proposal(cards=[card])
        self.choose(token, item, "niet_akkoord")
        self.submit(token, "Piet")
        self.assertEqual(self.card(card).note, "Klant niet akkoord (voorstel 9 dec, Piet).")

    def test_card_no_longer_in_proposal_column_is_left_alone(self):
        moved = self.add_card(status="doing")
        done = self.add_card(status="done", done_at=NOW)
        gone = str(uuid.uuid4())
        token, _, items = self.add_proposal(cards=[moved, done, gone])
        self.choose(token, items[0], "akkoord")
        self.choose(token, items[1], "niet_akkoord", "Nee")
        self.choose(token, items[2], "akkoord")
        response = self.submit(token)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.card(moved).status, "doing")
        row = self.card(done)
        self.assertEqual(row.status, "done")
        self.assertIsNone(row.note)

    def test_page_card_keeps_scope_on_akkoord_and_loses_it_on_niet_akkoord(self):
        items = [{"key": "a", "title": "A", "ref": {"group": "scan"}},
                 {"key": "b", "title": "B", "ref": {"group": "suggestion"}}]
        yes = self.add_card(source="site_changes", items=items, scope_keys=["a"])
        no = self.add_card(source="site_changes", items=items, scope_keys=["b"])
        token, _, [a, b] = self.add_proposal(cards=[yes, no])
        self.choose(token, a, "akkoord")
        self.choose(token, b, "niet_akkoord")
        self.assertEqual(self.submit(token).status_code, 200)
        self.assertEqual((self.card(yes).status, self.card(yes).scope_keys), ("todo", ["a"]))
        self.assertEqual((self.card(no).status, self.card(no).scope_keys), ("kans", None))

    def test_submitting_twice_moves_once(self):
        card = self.add_card()
        rejected = self.add_card()
        token, _, [a, b] = self.add_proposal(cards=[card, rejected])
        self.choose(token, a, "akkoord")
        self.choose(token, b, "niet_akkoord", "Nee")
        first = self.submit(token)
        self.assertEqual(first.status_code, 200, first.text)
        # Een medewerker zet beide kaarten terug naar In voorstel; een tweede keer versturen
        # mag ze niet opnieuw verplaatsen.
        self.set_card(card, status="voorstel")
        self.set_card(rejected, status="voorstel")
        second = self.submit(token, "")
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json(), first.json())
        self.assertEqual(self.card(card).status, "voorstel")
        row = self.card(rejected)
        self.assertEqual(row.status, "voorstel")
        self.assertEqual(row.note.count("Klant niet akkoord"), 1)


# --- keuze per punt (paginaonderdeel) ----------------------------------------------------


POINTS = [
    {"key": "p-title", "label": "Titel in Google", "current_text": "Oud", "proposed_text": "Nieuw", "approach": ""},
    {"key": "p-faq", "label": "FAQ", "current_text": "", "proposed_text": "", "approach": "We voegen vragen toe."},
    {"key": "p-sectie", "label": "Sectie Diensten", "current_text": "Oud", "proposed_text": "Nieuw", "approach": ""},
]
CARD_ITEMS = [{"key": point["key"], "title": point["label"], "ref": {"group": "scan"}} for point in POINTS]


class PointChoiceTests(_Base):
    def page_proposal(self, **card_fields):
        card = self.add_card(source="site_changes", items=list(CARD_ITEMS),
                             scope_keys=[point["key"] for point in POINTS], **card_fields)
        token, proposal_id, [item] = self.add_proposal(cards=[{"card": card, "points": POINTS}])
        return card, token, proposal_id, item

    def choose_point(self, token, item_id, key, choice, comment=None):
        return self.client.put(f"{API}/{token}/items/{item_id}/points/{key}",
                               json={"choice": choice, "comment": comment})

    def item_row(self, item_id):
        with self.Session() as db:
            row = db.get(ProposalItem, item_id)
            db.expunge(row)
            return row

    def test_save_and_clear_point_choice(self):
        _card, token, _, item = self.page_proposal()
        response = self.choose_point(token, item, "p-faq", "vraag", "  Hoeveel vragen?  ")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((body["id"], body["choice"], body["chosen_at"]), (item, None, None))
        self.assertEqual(body["points"], [
            {"key": "p-title", "choice": None, "comment": None},
            {"key": "p-faq", "choice": "vraag", "comment": "Hoeveel vragen?"},
            {"key": "p-sectie", "choice": None, "comment": None},
        ])
        self.rate_limit.assert_called_once()

        self.choose_point(token, item, "p-title", "akkoord")
        body = self.choose_point(token, item, "p-sectie", "niet_akkoord", "Liever niet").json()
        # Alle punten gekozen: de samenvatting op het onderdeel is een vraag.
        self.assertEqual(body["choice"], "vraag")
        self.assertEqual(body["comment"], "FAQ: Hoeveel vragen?\nSectie Diensten: Liever niet")
        self.assertIsNotNone(body["chosen_at"])

        body = self.choose_point(token, item, "p-faq", None).json()
        self.assertEqual((body["choice"], body["points"][1]["choice"]), (None, None))
        row = self.item_row(item)
        self.assertEqual(sorted(row.point_choices), ["p-sectie", "p-title"])
        self.assertIsNone(row.choice)

        public = self.client.get(f"{API}/{token}").json()["items"][0]
        self.assertEqual([p["choice"] for p in public["points"]], ["akkoord", None, "niet_akkoord"])

    def test_point_choice_refusals(self):
        _card, token, _, item = self.page_proposal()
        self.assert_error(self.choose_point(token, item, "onbekend", "akkoord"), 404, MESSAGES["not_found"])
        self.assert_error(self.choose_point(token, item, "p-faq", "misschien"), 422, MESSAGES["choice"])
        self.assert_error(self.choose_point(token, item, "p-faq", "vraag", "x" * 2001), 422, MESSAGES["comment_long"])
        plain_token, _, [plain] = self.add_proposal(cards=[self.add_card()])
        self.assert_error(self.choose_point(plain_token, plain, "p-faq", "akkoord"), 404, MESSAGES["not_found"])
        _, other_token, _, _ = self.page_proposal()
        self.assert_error(self.choose_point(other_token, item, "p-faq", "akkoord"), 404, MESSAGES["not_found"])

    def test_item_choice_sets_every_point(self):
        """"Alles akkoord": de keuze op het onderdeel geldt voor elk punt; daarna één punt wijzigen."""
        _card, token, _, item = self.page_proposal()
        body = self.choose(token, item, "akkoord").json()
        self.assertEqual(body["choice"], "akkoord")
        self.assertEqual([p["choice"] for p in body["points"]], ["akkoord"] * 3)
        body = self.choose_point(token, item, "p-faq", "niet_akkoord").json()
        self.assertEqual(body["choice"], "akkoord")
        self.assertEqual([p["choice"] for p in body["points"]], ["akkoord", "niet_akkoord", "akkoord"])
        body = self.choose(token, item, None).json()
        self.assertEqual((body["choice"], [p["choice"] for p in body["points"]]), (None, [None] * 3))

    def test_submit_needs_every_point(self):
        card, token, proposal_id, item = self.page_proposal()
        self.choose_point(token, item, "p-title", "akkoord")
        self.choose_point(token, item, "p-faq", "akkoord")
        self.assert_error(self.submit(token), 422, MESSAGES["incomplete_points"])
        self.choose_point(token, item, "p-sectie", "vraag", "  ")
        self.assert_error(self.submit(token), 422, MESSAGES["question_comment_points"])
        self.assertEqual(self.proposal(proposal_id).status, "shared")
        self.assertEqual(self.card(card).status, "voorstel")

    def test_mixed_outcome_moves_card_with_accepted_points_as_scope(self):
        card, token, _, item = self.page_proposal()
        self.choose(token, item, "akkoord")
        self.choose_point(token, item, "p-faq", "niet_akkoord", "Geen FAQ")
        with patch.object(actions_module, "ADAPTERS", {}):
            self.assertEqual(self.submit(token).status_code, 200)
        row = self.card(card)
        self.assertEqual((row.status, row.scope_keys), ("todo", ["p-title", "p-sectie"]))
        self.assertIsNone(row.note)

    def test_all_points_rejected_moves_card_to_kans_with_note(self):
        card, token, _, item = self.page_proposal(note="Notitie.")
        self.choose(token, item, "niet_akkoord")
        self.choose_point(token, item, "p-faq", "niet_akkoord", "Te veel werk")
        self.assertEqual(self.submit(token, "Piet").status_code, 200)
        row = self.card(card)
        self.assertEqual((row.status, row.scope_keys), ("kans", None))
        self.assertEqual(row.note, "Notitie.\n\nKlant niet akkoord (voorstel 9 dec, Piet): FAQ: Te veel werk")

    def test_question_point_keeps_card_in_proposal(self):
        card, token, _, item = self.page_proposal()
        self.choose(token, item, "akkoord")
        self.choose_point(token, item, "p-faq", "vraag", "Hoeveel?")
        self.assertEqual(self.submit(token).status_code, 200)
        self.assertEqual(self.card(card).status, "voorstel")
        row = self.item_row(item)
        self.assertEqual((row.choice, row.resolved_at), ("vraag", None))


if __name__ == "__main__":
    unittest.main()
