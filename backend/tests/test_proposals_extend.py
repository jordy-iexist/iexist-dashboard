"""Een beantwoord voorstel aanvullen (rondes): `POST /api/proposals/{id}/extend` en verder.

- Aanvullen met een nieuw punt van een paginakaart in Te doen en met een Kans-kaart.
- 409 bij open vragen of een verkeerde status; 422 bij niets of een ongeldig punt.
- Eerdere keuzes blijven na bewerken, punten kiezen en opnieuw schrijven.
- Versturen: akkoord vult de scope aan (kaart blijft in Te doen, punt op Goedgekeurd); niet
  akkoord blijft buiten de scope.
- Keuze over een eerder punt of onderdeel → 409.
- Aanvulling intrekken zet alles terug; verwijderen tijdens een aanvulling → 409.
- `is_item_open` blokkeert geen afgeronde onderdelen uit ronde 1; de sync telt punten in een
  lopende aanvulling mee als scope.
- Een eerder afgewezen punt opnieuw voorleggen: alleen zijn keuze gaat weg, Claude schrijft het
  opnieuw, intrekken zet het exact terug, akkoord vult de scope aan en keurt goed.
- De notitieregel bij niet akkoord in ronde 2 en later; `pending_keys` op de kaartdetail.

In-memory SQLite, geen netwerk; dezelfde opzet als `test_suggestion_edit.py` (fase 3-punten in
Aanpassingen), met `router._enqueue` en Claude vervangen.
"""
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from app.db.models import Proposal, ProposalItem, WorkItem
from app.features.launch_checklist.services.scan_recovery import as_utc
from app.features.proposals import router as router_module
from app.features.proposals.public_router import MESSAGES as PUBLIC_MESSAGES
from app.features.proposals.router import MESSAGES
from app.features.proposals.services import state
from app.features.site_changes.services.changes import apply_action
from app.features.site_changes.services.sources import content_entries
from app.features.work_queue.mappers import to_card_detail
from tests.test_suggestion_edit import CID, CREATED, NOW, UKEY, USER, _Base

API = "/api/proposals"
SHARE = "/api/proposal-share"
CHOSEN = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc).isoformat()
SUBMITTED = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


class _ExtendBase(_Base):
    def setUp(self):
        super().setUp()
        self.enqueue = Mock(return_value=True)
        for target, name, value in ((router_module, "_enqueue", self.enqueue),
                                    (router_module.anthropic_client, "is_configured", Mock(return_value=True))):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.k_title = self.key_of(self.title)
        self.k_intro = self.key_of(self.suggestion("c3_intro", "Nieuwe intro"))
        self.k_faq = self.key_of(self.suggestion("c3_faq", "Vraag: Wat kost SEO?"))
        self.page_card, self.proposal_id, self.item_id, self.token = self.answered()

    # --- opzet ---

    def answered(self):
        """Beantwoord voorstel (ronde 1): één paginaonderdeel met titel (akkoord) en intro (niet
        akkoord); de kaart staat in Te doen met de titel als scope, en de FAQ staat er nieuw op."""
        card_id, proposal_id, item_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        token = uuid.uuid4().hex + uuid.uuid4().hex[:11]
        points = [
            {"key": self.k_title, "label": "Titel in Google", "current_text": "Oud", "proposed_text": "Titel 1",
             "approach": ""},
            {"key": self.k_intro, "label": "Intro", "current_text": "", "proposed_text": "Intro 1", "approach": ""},
        ]
        choices = {
            self.k_title: {"choice": "akkoord", "comment": "Prima", "chosen_at": CHOSEN},
            self.k_intro: {"choice": "niet_akkoord", "comment": "Liever niet", "chosen_at": CHOSEN},
        }
        items = [{"key": key, "title": title, "ref": {"group": "suggestion"}}
                 for key, title in ((self.k_title, "Titel"), (self.k_intro, "Intro"), (self.k_faq, "FAQ"))]
        self.add(
            WorkItem(id=card_id, customer_website_id=CID, source="site_changes", group_key=UKEY, active_key=UKEY,
                     status="todo", kind="content", title="Content verbeteren /diensten/seo/", severity="middel",
                     item_count=3, items=items, scope_keys=[self.k_title], position=1000.0,
                     created_at=NOW, updated_at=NOW),
            Proposal(id=proposal_id, customer_website_id=CID, status="answered", intro="Hallo", share_token=token,
                     created_by=USER, created_at=CREATED, updated_at=NOW, shared_at=CREATED,
                     submitted_at=SUBMITTED, submitted_name="Piet"),
            ProposalItem(id=item_id, proposal_id=proposal_id, work_item_id=card_id, position=1, category="content",
                         title="Dienstenpagina SEO", description="Uitleg", impact="Meer klikken", points=points,
                         point_keys=[self.k_title, self.k_intro], point_choices=choices, choice="akkoord",
                         comment="Titel in Google: Prima", chosen_at=SUBMITTED, created_at=NOW, updated_at=NOW),
        )
        return card_id, proposal_id, item_id, token

    def kans_card(self, title="Losse kans"):
        card_id = str(uuid.uuid4())
        self.add(WorkItem(id=card_id, customer_website_id=CID, source="manual", status="kans", kind="links",
                          title=title, severity="middel", item_count=0, items=[], position=1.0,
                          created_at=NOW, updated_at=NOW))
        return card_id

    def extend(self, points=None, card_ids=None):
        body = {}
        if points is not None:
            body["points"] = points
        if card_ids is not None:
            body["card_ids"] = card_ids
        return self.client.post(f"{API}/{self.proposal_id}/extend", json=body)

    def extend_faq(self, card_ids=None):
        response = self.extend({self.item_id: [self.k_faq]}, card_ids)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def write(self, faq_text="FAQ-tekst"):
        """Wat de taak doet: alleen de nieuwe punten (Claude) wegschrijven → concept."""
        with self.Session() as db:
            items = db.query(ProposalItem).filter(ProposalItem.proposal_id == self.proposal_id).all()
            result = {}
            for item in items:
                if item.id == self.item_id:
                    result[item.id] = {"title": "Andere titel", "description": "Andere uitleg", "points": [
                        {"key": self.k_faq, "label": "FAQ", "current_text": "", "proposed_text": faq_text,
                         "approach": ""}]}
                else:
                    result[item.id] = {"title": "Nieuwe kans", "description": "Uitleg kans", "impact": "Meer"}
            ids = [item.id for item in items if item.round == 2]
            self.assertTrue(state.finish_writing(db, self.proposal_id, now=NOW, intro="Nieuwe intro!",
                                                 items=result, only_ids=ids))
            db.commit()

    def share(self):
        response = self.client.post(f"{API}/{self.proposal_id}/share", json={"shared": True})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def detail(self):
        response = self.client.get(f"{API}/{self.proposal_id}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def row(self, model, row_id):
        with self.Session() as db:
            row = db.get(model, row_id)
            if row is not None:
                db.expunge(row)
            return row

    def page_item(self, detail):
        return next(item for item in detail["items"] if item["id"] == self.item_id)


# --- aanvullen ------------------------------------------------------------------------


class ExtendTests(_ExtendBase):
    def test_options_show_new_point_and_kans_card(self):
        kans = self.kans_card()
        body = self.client.get(f"{API}/{self.proposal_id}/extend-options").json()
        # De intro (niet akkoord, buiten de scope) kan opnieuw worden voorgelegd.
        self.assertEqual(body["pages"], [{"item_id": self.item_id, "title": "Dienstenpagina SEO", "points": [
            {"key": self.k_intro, "label": "Intro", "group": "suggestion", "previously_rejected": True},
            {"key": self.k_faq, "label": "FAQ", "group": "suggestion", "previously_rejected": False}]}])
        self.assertEqual([card["id"] for card in body["cards"]], [kans])
        self.assertEqual(body["cards"][0]["category_label"], "Vermeldingen en links")
        self.assertFalse(body["cards"][0]["is_page_card"])

    def test_extend_with_page_point_and_kans_card(self):
        kans = self.kans_card()
        body = self.extend_faq([kans])
        self.assertEqual((body["status"], body["round"]), ("writing", 2))
        self.assertEqual(body["rounds"], [{"round": 1, "shared_at": "2026-12-09T12:00:00Z",
                                           "submitted_at": "2026-12-11T09:00:00Z", "submitted_name": "Piet"}])
        self.assertIsNone(body["shared_at"])
        self.assertIsNone(body["submitted_name"])
        page = self.page_item(body)
        self.assertEqual((page["round"], page["locked"]), (2, False))
        self.assertEqual(page["point_keys"], [self.k_title, self.k_intro, self.k_faq])
        self.assertTrue(all(point["locked"] and point["round"] == 1 for point in page["points"]))
        self.assertEqual([point["choice"] for point in page["points"]], ["akkoord", "niet_akkoord"])
        new = next(item for item in body["items"] if item["id"] != self.item_id)
        self.assertEqual((new["round"], new["locked"], new["position"]), (2, False, 2))
        self.assertEqual(self.row(WorkItem, kans).status, "voorstel")
        self.assertEqual(self.row(WorkItem, self.page_card).status, "todo")
        self.assertEqual(self.row(WorkItem, self.page_card).scope_keys, [self.k_title])
        proposal_id, item_ids = self.enqueue.call_args.args
        self.assertEqual((proposal_id, set(item_ids)), (self.proposal_id, {self.item_id, new["id"]}))
        # Tellers gaan over de nieuwe ronde; de lijst toont de ronde.
        self.assertEqual(body["counts"]["total"], 2)
        listed = self.client.get(API, params={"customer_id": CID}).json()
        self.assertEqual([(entry["id"], entry["round"]) for entry in listed], [(self.proposal_id, 2)])

    def test_wrong_state_open_questions_and_invalid_input(self):
        self.assert_error(self.extend({}), 422, MESSAGES["extend_empty"])
        self.assert_error(self.extend({self.item_id: [self.k_title]}), 422, MESSAGES["extend_points_unknown"])
        self.assert_error(self.extend({self.item_id: ["onbekend"]}), 422, MESSAGES["extend_points_unknown"])
        self.assert_error(self.extend({"weg": [self.k_faq]}), 422)
        with self.Session() as db:
            db.get(ProposalItem, self.item_id).point_choices = {
                self.k_title: {"choice": "vraag", "comment": "Hoe?", "chosen_at": CHOSEN},
                self.k_intro: {"choice": "akkoord", "chosen_at": CHOSEN}}
            db.get(ProposalItem, self.item_id).choice = "vraag"
            db.commit()
        self.assert_error(self.extend({self.item_id: [self.k_faq]}), 409, MESSAGES["extend_questions"])
        with self.Session() as db:
            db.get(Proposal, self.proposal_id).status = "concept"
            db.commit()
        self.assert_error(self.extend({self.item_id: [self.k_faq]}), 409, MESSAGES["extend_state"])
        self.enqueue.assert_not_called()

    def test_card_already_in_this_proposal_is_refused(self):
        with self.Session() as db:
            db.get(WorkItem, self.page_card).status = "kans"
            db.commit()
        self.assertEqual(self.client.get(f"{API}/{self.proposal_id}/extend-options").json()["cards"], [])
        self.assert_error(self.extend(card_ids=[self.page_card]), 409, MESSAGES["extend_card_in_proposal"])


class EditInExtensionTests(_ExtendBase):
    def setUp(self):
        super().setUp()
        self.kans = self.kans_card()
        self.extend_faq([self.kans])
        self.write()

    def earlier_choices(self):
        choices = self.row(ProposalItem, self.item_id).point_choices
        return {key: choices.get(key, {}).get("choice") for key in (self.k_title, self.k_intro)}

    def test_writing_appends_only_new_points_and_keeps_texts(self):
        detail = self.detail()
        self.assertEqual(detail["status"], "concept")
        self.assertEqual(detail["intro"], "Hallo")
        page = self.page_item(detail)
        self.assertEqual((page["title"], page["description"]), ("Dienstenpagina SEO", "Uitleg"))
        self.assertEqual([(point["key"], point["round"], point["locked"]) for point in page["points"]],
                         [(self.k_title, 1, True), (self.k_intro, 1, True), (self.k_faq, 2, False)])
        self.assertEqual(self.earlier_choices(), {self.k_title: "akkoord", self.k_intro: "niet_akkoord"})
        self.assertFalse(page["points_changed"])
        # Opnieuw schrijven laat Claude alleen het nieuwe punt schrijven.
        with self.Session() as db:
            item = db.get(ProposalItem, self.item_id)
            self.assertEqual(state.keys_to_write(item, db.get(WorkItem, self.page_card)), [self.k_faq])

    def test_earlier_choices_survive_edit_points_and_rewrite(self):
        response = self.client.patch(f"{API}/{self.proposal_id}/items/{self.item_id}",
                                     json={"points": [{"key": self.k_faq, "proposed_text": "Beter"}]})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.earlier_choices(), {self.k_title: "akkoord", self.k_intro: "niet_akkoord"})

        # Een eerder punt bewerken kan niet; dezelfde tekst terugsturen wel.
        self.assert_error(self.client.patch(f"{API}/{self.proposal_id}/items/{self.item_id}",
                                            json={"points": [{"key": self.k_title, "proposed_text": "Anders"}]}),
                          409, MESSAGES["locked_point"])
        self.assertEqual(self.client.patch(f"{API}/{self.proposal_id}/items/{self.item_id}",
                                           json={"points": [{"key": self.k_title, "proposed_text": "Titel 1"}]}
                                           ).status_code, 200)

        # Punten kiezen: eerdere + nieuwe, of alleen nieuwe; een deel van de eerdere → 422.
        url = f"{API}/{self.proposal_id}/items/{self.item_id}/points"
        for keys in ([self.k_title, self.k_intro, self.k_faq], [self.k_faq]):
            response = self.client.patch(url, json={"point_keys": keys})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.page_item(response.json())["point_keys"], [self.k_title, self.k_intro, self.k_faq])
        self.assert_error(self.client.patch(url, json={"point_keys": [self.k_title, self.k_faq]}),
                          422, MESSAGES["points_earlier_missing"])
        self.assert_error(self.client.patch(url, json={"point_keys": [self.k_title, self.k_intro]}),
                          422, MESSAGES["points_empty"])
        self.assertEqual(self.row(WorkItem, self.page_card).scope_keys, [self.k_title])
        self.assertEqual(self.earlier_choices(), {self.k_title: "akkoord", self.k_intro: "niet_akkoord"})

        self.enqueue.reset_mock()
        response = self.client.post(f"{API}/{self.proposal_id}/rewrite")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "writing")
        _proposal_id, item_ids = self.enqueue.call_args.args
        self.assertEqual(len(item_ids), 2)
        self.assertEqual(self.earlier_choices(), {self.k_title: "akkoord", self.k_intro: "niet_akkoord"})

    def test_delete_extended_item_removes_only_new_points(self):
        response = self.client.delete(f"{API}/{self.proposal_id}/items/{self.item_id}")
        self.assertEqual(response.status_code, 200, response.text)
        item = self.row(ProposalItem, self.item_id)
        self.assertEqual((item.round, item.choice), (1, "akkoord"))
        self.assertEqual([point["key"] for point in item.points], [self.k_title, self.k_intro])
        new = next(entry for entry in response.json()["items"] if entry["id"] != self.item_id)
        self.assert_error(self.client.delete(f"{API}/{self.proposal_id}/items/{new['id']}"), 409,
                          MESSAGES["last_new_item"])


class ClientTests(_ExtendBase):
    def setUp(self):
        super().setUp()
        self.kans = self.kans_card()
        self.extend_faq([self.kans])
        self.write()
        self.share()
        self.new_item = next(item["id"] for item in self.detail()["items"] if item["id"] != self.item_id)

    def public(self):
        return self.client.get(f"{SHARE}/{self.token}").json()

    def test_public_page_shows_rounds_and_locked_points(self):
        body = self.public()
        self.assertEqual((body["state"], body["round"]), ("open", 2))
        self.assertEqual(body["rounds"][0]["submitted_name"], "Piet")
        page = next(item for item in body["items"] if item["id"] == self.item_id)
        self.assertFalse(page["locked"])
        self.assertEqual([(point["locked"], point["outcome"], point["comment"]) for point in page["points"]],
                         [(True, "akkoord", "Prima"), (True, "niet_akkoord", "Liever niet"), (False, None, None)])

    def test_choice_about_earlier_point_or_item_gives_409(self):
        response = self.choose_point(self.token, self.item_id, self.k_title, "niet_akkoord")
        self.assert_error(response, 409, PUBLIC_MESSAGES["locked_point"])
        # Een onderdeel dat helemaal uit ronde 1 komt.
        with self.Session() as db:
            db.add(ProposalItem(id="oud", proposal_id=self.proposal_id, work_item_id=None, position=9,
                                category="links", title="Oud", description="x", choice="akkoord", created_at=NOW,
                                updated_at=NOW))
            db.commit()
        self.assert_error(self.client.put(f"{SHARE}/{self.token}/items/oud", json={"choice": "niet_akkoord"}),
                          409, PUBLIC_MESSAGES["locked"])

    def test_submit_akkoord_extends_scope_and_approves(self):
        response = self.client.put(f"{SHARE}/{self.token}/items/{self.item_id}", json={"choice": "akkoord"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([point["choice"] for point in response.json()["points"]],
                         ["akkoord", "niet_akkoord", "akkoord"])
        self.client.put(f"{SHARE}/{self.token}/items/{self.new_item}", json={"choice": "akkoord"})
        self.assertEqual(self.submit(self.token).status_code, 200)

        card = self.row(WorkItem, self.page_card)
        self.assertEqual(card.status, "todo")
        self.assertEqual(card.scope_keys, [self.k_title, self.k_faq])
        self.assertEqual(self.entry(self.k_faq)["status"], "goedgekeurd")
        self.assertEqual(self.entry(self.k_faq)["approved_value"], "FAQ-tekst")
        self.assertEqual(self.entry(self.k_title)["status"], "open")  # eerder punt: niet opnieuw goedgekeurd
        self.assertEqual(self.row(WorkItem, self.kans).status, "todo")
        proposal = self.row(Proposal, self.proposal_id)
        self.assertEqual((proposal.status, proposal.submitted_name), ("answered", "Piet"))
        item = self.row(ProposalItem, self.item_id)
        self.assertEqual(item.point_choices[self.k_intro]["choice"], "niet_akkoord")
        self.assertEqual(item.choice, "akkoord")
        # Akkoord klant in fase 3 voor beide rondes.
        labels = {s["id"]: s["client_approval"] for s in _Base.detail(self)["suggestions"]}
        self.assertIsNotNone(labels[self.title])

    def test_niet_akkoord_stays_outside_scope(self):
        self.choose_point(self.token, self.item_id, self.k_faq, "niet_akkoord", "Nee dank je")
        self.client.put(f"{SHARE}/{self.token}/items/{self.new_item}", json={"choice": "akkoord"})
        self.assertEqual(self.submit(self.token).status_code, 200)
        card = self.row(WorkItem, self.page_card)
        self.assertEqual((card.status, card.scope_keys), ("todo", [self.k_title]))
        self.assertIn("Klant niet akkoord", card.note or "")
        self.assertEqual(self.entry(self.k_faq)["status"], "open")

    def test_submit_checks_only_current_round(self):
        self.assert_error(self.submit(self.token), 422)
        self.choose_point(self.token, self.item_id, self.k_faq, "akkoord")
        self.client.put(f"{SHARE}/{self.token}/items/{self.new_item}", json={"choice": "niet_akkoord"})
        self.assertEqual(self.submit(self.token).status_code, 200)

    def test_earlier_point_done_in_changes_shows_done(self):
        for action in ("approve", "done"):
            with self.Session() as db:
                _pages, entries = content_entries(db, CID)
                entry = next(entry for entry in entries if entry.key == self.k_title)
                apply_action(db, CID, entry, action=action, user_id=USER)
                db.commit()
        points = self.page_item(self.detail())["points"]
        self.assertEqual([point["done"] for point in points], [True, False, False])
        public_points = next(item for item in self.public()["items"] if item["id"] == self.item_id)["points"]
        self.assertEqual([point["done"] for point in public_points], [True, False, False])


class WithdrawAndOpenTests(_ExtendBase):
    def test_withdraw_puts_everything_back(self):
        kans = self.kans_card()
        self.extend_faq([kans])
        self.write()
        self.share()
        self.choose_point(self.token, self.item_id, self.k_faq, "akkoord")
        self.assert_error(self.client.delete(f"{API}/{self.proposal_id}"), 409, MESSAGES["delete_extension"])

        response = self.client.post(f"{API}/{self.proposal_id}/withdraw-extension")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((body["status"], body["round"], body["rounds"]), ("answered", 1, []))
        self.assertEqual(body["submitted_name"], "Piet")
        self.assertEqual(body["shared_at"], "2026-12-09T12:00:00Z")
        self.assertEqual([item["id"] for item in body["items"]], [self.item_id])
        item = self.row(ProposalItem, self.item_id)
        self.assertEqual((item.round, item.choice, item.point_keys), (1, "akkoord", [self.k_title, self.k_intro]))
        self.assertEqual([point["key"] for point in item.points], [self.k_title, self.k_intro])
        self.assertEqual(set(item.point_choices), {self.k_title, self.k_intro})
        self.assertEqual(self.row(WorkItem, kans).status, "kans")
        self.assertEqual(self.row(WorkItem, self.page_card).scope_keys, [self.k_title])
        self.assert_error(self.client.post(f"{API}/{self.proposal_id}/withdraw-extension"), 409,
                          MESSAGES["withdraw_state"])

    def test_finished_round_one_items_are_not_open(self):
        done_card = self.kans_card("Klaar")
        with self.Session() as db:
            db.get(WorkItem, done_card).status = "done"
            db.add(ProposalItem(id="oud", proposal_id=self.proposal_id, work_item_id=done_card, position=2,
                                category="links", title="Oud", description="x", choice="akkoord",
                                chosen_at=SUBMITTED, created_at=NOW, updated_at=NOW))
            db.commit()
        self.extend_faq()
        with self.Session() as db:
            proposal = db.get(Proposal, self.proposal_id)
            self.assertFalse(state.is_item_open(proposal, db.get(ProposalItem, "oud")))
            self.assertTrue(state.is_item_open(proposal, db.get(ProposalItem, self.item_id)))
            self.assertEqual(state.cards_in_open_items(db, [done_card, self.page_card]), {self.page_card})
            self.assertEqual(set(state.open_items_by_card(db, [done_card, self.page_card])), {self.page_card})
            # De sync telt het nieuwe punt mee als scope, zodat de kaart niet vanzelf afrondt.
            self.assertEqual(state.pending_scope_keys(db, [self.page_card]), {self.page_card: {self.k_faq}})
        old = next(item for item in self.detail()["items"] if item["id"] == "oud")
        self.assertEqual((old["locked"], old["done"]), (True, True))

    def test_delete_answered_extension_leaves_finished_cards(self):
        self.extend_faq()
        self.write()
        self.share()
        self.choose_point(self.token, self.item_id, self.k_faq, "akkoord")
        self.assertEqual(self.submit(self.token).status_code, 200)
        self.assertEqual(self.client.delete(f"{API}/{self.proposal_id}").status_code, 200)
        self.assertEqual(self.row(WorkItem, self.page_card).status, "todo")
        self.assertIsNone(self.row(Proposal, self.proposal_id))



# --- eerder afgewezen punt opnieuw voorleggen ---------------------------------------------


class ReopenRejectedTests(_ExtendBase):
    def write_points(self, texts):
        """Wat de taak doet voor het paginaonderdeel: Claude schrijft deze punten (sleutel → tekst)."""
        points = [{"key": key, "label": label, "current_text": "", "proposed_text": text, "approach": ""}
                  for key, (label, text) in texts.items()]
        with self.Session() as db:
            self.assertTrue(state.finish_writing(db, self.proposal_id, now=NOW, intro="",
                                                 items={self.item_id: {"points": points}}, only_ids=[self.item_id]))
            db.commit()

    def card_detail(self):
        with self.Session() as db:
            return to_card_detail(db, db.get(WorkItem, self.page_card))

    def test_rejected_point_moves_to_new_round_with_only_its_choice_cleared(self):
        response = self.extend({self.item_id: [self.k_intro]})
        self.assertEqual(response.status_code, 200, response.text)
        page = self.page_item(response.json())
        self.assertEqual((page["round"], page["locked"]), (2, False))
        self.assertEqual([(point["key"], point["round"], point["locked"], point["choice"]) for point in page["points"]],
                         [(self.k_title, 1, True, "akkoord"), (self.k_intro, 2, False, None)])
        item = self.row(ProposalItem, self.item_id)
        self.assertEqual(set(item.point_choices), {self.k_title})
        self.assertEqual(item.point_choices[self.k_title]["comment"], "Prima")
        self.assertEqual(item.point_keys, [self.k_title, self.k_intro])
        self.assertEqual(self.enqueue.call_args.args, (self.proposal_id, [self.item_id]))
        # Claude schrijft alleen het opnieuw voorgelegde punt.
        with self.Session() as db:
            self.assertEqual(state.keys_to_write(db.get(ProposalItem, self.item_id), db.get(WorkItem, self.page_card)),
                             [self.k_intro])
        self.write_points({self.k_intro: ("Intro", "Intro 2")})
        points = self.row(ProposalItem, self.item_id).points
        self.assertEqual([(point["key"], point["proposed_text"], point.get("round")) for point in points],
                         [(self.k_title, "Titel 1", None), (self.k_intro, "Intro 2", 2)])
        self.assertEqual(self.row(Proposal, self.proposal_id).status, "concept")

    def test_point_in_scope_or_akkoord_is_not_offered_again(self):
        self.assert_error(self.extend({self.item_id: [self.k_title]}), 422, MESSAGES["extend_points_unknown"])
        with self.Session() as db:
            db.get(WorkItem, self.page_card).scope_keys = [self.k_title, self.k_intro]
            db.commit()
        body = self.client.get(f"{API}/{self.proposal_id}/extend-options").json()
        self.assertEqual([(point["key"], point["previously_rejected"]) for point in body["pages"][0]["points"]],
                         [(self.k_faq, False)])
        self.assert_error(self.extend({self.item_id: [self.k_intro]}), 422, MESSAGES["extend_points_unknown"])

    def test_withdraw_puts_rejected_point_back_exactly(self):
        before = self.row(ProposalItem, self.item_id)
        self.extend_faq_and_intro()
        self.write_points({self.k_intro: ("Intro", "Intro 2"), self.k_faq: ("FAQ", "FAQ-tekst")})
        self.share()
        self.choose_point(self.token, self.item_id, self.k_intro, "akkoord")
        response = self.client.post(f"{API}/{self.proposal_id}/withdraw-extension")
        self.assertEqual(response.status_code, 200, response.text)

        after = self.row(ProposalItem, self.item_id)
        self.assertEqual(after.points, before.points)
        # De keuze van het afgewezen punt komt letterlijk terug; die van de titel is ongewijzigd (de
        # klantpagina schrijft de keuzes wel in de volledige vorm weg).
        self.assertEqual(after.point_choices[self.k_intro], before.point_choices[self.k_intro])
        self.assertEqual(state.point_choices_of(after), state.point_choices_of(before))
        self.assertEqual((after.round, after.point_keys, after.choice, after.comment),
                         (before.round, before.point_keys, before.choice, before.comment))
        self.assertEqual(as_utc(after.chosen_at), as_utc(before.chosen_at))
        self.assertEqual(self.row(WorkItem, self.page_card).scope_keys, [self.k_title])
        # Daarna kan het opnieuw.
        body = self.client.get(f"{API}/{self.proposal_id}/extend-options").json()
        self.assertTrue(next(point for point in body["pages"][0]["points"]
                             if point["key"] == self.k_intro)["previously_rejected"])

    def extend_faq_and_intro(self):
        response = self.extend({self.item_id: [self.k_faq, self.k_intro]})
        self.assertEqual(response.status_code, 200, response.text)

    def test_delete_extended_item_also_restores_rejected_point(self):
        before = self.row(ProposalItem, self.item_id)
        kans = self.kans_card()
        self.extend({self.item_id: [self.k_intro]}, [kans])
        self.write_points({self.k_intro: ("Intro", "Intro 2")})
        response = self.client.delete(f"{API}/{self.proposal_id}/items/{self.item_id}")
        self.assertEqual(response.status_code, 200, response.text)
        after = self.row(ProposalItem, self.item_id)
        self.assertEqual((after.points, after.point_choices, after.round), (before.points, before.point_choices, 1))

    def test_akkoord_extends_scope_approves_and_card_shows_pending_until_then(self):
        self.extend({self.item_id: [self.k_intro]})
        # Tijdens het schrijven: de kaart toont het punt als "in aanvulling", niet als afgewezen.
        detail = self.card_detail()
        self.assertEqual((detail.pending_keys, detail.points.pending), ([self.k_intro], 1))
        self.assertEqual(detail.scope_keys, [self.k_title])
        self.write_points({self.k_intro: ("Intro", "Intro 2")})
        self.share()
        self.assertEqual(self.card_detail().pending_keys, [self.k_intro])
        self.assertEqual(self.card_detail().proposal.status, "shared")

        self.choose_point(self.token, self.item_id, self.k_intro, "akkoord")
        self.assertEqual(self.submit(self.token).status_code, 200)
        card = self.row(WorkItem, self.page_card)
        self.assertEqual((card.status, card.scope_keys), ("todo", [self.k_title, self.k_intro]))
        self.assertEqual(self.entry(self.k_intro)["status"], "goedgekeurd")
        self.assertEqual(self.entry(self.k_intro)["approved_value"], "Intro 2")
        detail = self.card_detail()
        self.assertEqual((detail.pending_keys, detail.points.pending), ([], None))
        self.assertEqual(detail.scope_keys, [self.k_title, self.k_intro])
        # Het eerdere akkoordpunt blijft hoe het was.
        self.assertEqual(self.row(ProposalItem, self.item_id).point_choices[self.k_title]["choice"], "akkoord")

    def test_pending_includes_open_question_and_clears_after_resolve(self):
        self.extend({self.item_id: [self.k_intro]})
        self.write_points({self.k_intro: ("Intro", "Intro 2")})
        self.share()
        self.choose_point(self.token, self.item_id, self.k_intro, "vraag", "Hoe precies?")
        self.assertEqual(self.submit(self.token).status_code, 200)
        detail = self.card_detail()
        self.assertEqual(detail.pending_keys, [self.k_intro])
        self.assertTrue(detail.proposal.open_question)

        response = self.client.post(f"{API}/{self.proposal_id}/items/{self.item_id}/points/{self.k_intro}/resolve",
                                    json={"resolution": "niet_akkoord"})
        self.assertEqual(response.status_code, 200, response.text)
        card = self.row(WorkItem, self.page_card)
        shared_at = self.row(Proposal, self.proposal_id).shared_at
        self.assertTrue(card.note.endswith(
            f"Niet akkoord na contact over aanvulling 2 ({state.short_date(as_utc(shared_at))}, "
            "vastgelegd door jan.devries)."), card.note)
        self.assertEqual(card.scope_keys, [self.k_title])
        self.assertEqual(self.card_detail().pending_keys, [])


class NoteLineTests(_ExtendBase):
    def test_niet_akkoord_in_extension_names_the_round_and_its_send_date(self):
        self.extend_faq()
        self.write()
        self.share()
        self.choose_point(self.token, self.item_id, self.k_faq, "niet_akkoord", "Nee dank je")
        self.assertEqual(self.submit(self.token).status_code, 200)
        shared_at = as_utc(self.row(Proposal, self.proposal_id).shared_at)
        note = self.row(WorkItem, self.page_card).note
        self.assertTrue(note.endswith(
            f"Klant niet akkoord op aanvulling 2 ({state.short_date(shared_at)}, Piet): FAQ: Nee dank je"), note)
        self.assertNotIn("voorstel 9 dec", note)

    def test_note_lines_per_round(self):
        first = Proposal(round=1, created_at=CREATED, shared_at=SUBMITTED)
        self.assertEqual(state.note_line_rejected(first, "Piet", None), "Klant niet akkoord (voorstel 9 dec, Piet).")
        self.assertEqual(state.note_line_resolved_rejected(first, "jan"),
                         "Niet akkoord na contact (voorstel 9 dec, vastgelegd door jan).")
        third = Proposal(round=3, created_at=CREATED, shared_at=datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc))
        self.assertEqual(state.note_line_rejected(third, "Piet", "Te duur"),
                         "Klant niet akkoord op aanvulling 3 (14 dec, Piet): Te duur")
        self.assertEqual(state.note_line_resolved_rejected(third, "jan"),
                         "Niet akkoord na contact over aanvulling 3 (14 dec, vastgelegd door jan).")
        # Zonder deeldatum: het moment van versturen.
        unshared = Proposal(round=2, created_at=CREATED)
        self.assertEqual(state.note_line_rejected(unshared, "Piet", None, now=SUBMITTED),
                         "Klant niet akkoord op aanvulling 2 (11 dec, Piet).")

if __name__ == "__main__":
    unittest.main()
