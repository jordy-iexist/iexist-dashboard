"""Fase 3: een AI-voorstel aanpassen vóór het voorstel, en het akkoord van de klant terugzien.

- `PATCH /api/launch-checklist/suggestions/{id}/value` (services/suggestion_edit.py).
- Akkoord van de klant → Goedgekeurd in Aanpassingen (proposals/services/approvals.py).
- Label in `GET /api/launch-checklist/content-pages/{id}` (`client_approval`, `item_approvals`) en
  bij de secties in `GET /api/launch-checklist/content-pages/{id}/sections`.
- Secties uit Verbeteren: pas na Overnemen in Aanpassingen; Overnemen terugdraaien bewaakt.

In-memory SQLite, geen netwerk; de rate limit van de openbare link en de bronnen van het bord
(`ADAPTERS`) zijn vervangen.
"""
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import (
    Base,
    CustomerWebsite,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchScan,
    LaunchScanIssue,
    Proposal,
    ProposalItem,
    SiteChange,
    User,
    WorkItem,
)
from app.db.session import get_db
from app.features.launch_checklist.services.discovery import url_key
from app.features.launch_checklist.services.suggestion_edit import MESSAGES, VALUE_MAX
from app.features.proposals import public_router as public_module
from app.features.launch_checklist.services.page_sections import SECTION_REWRITE_ITEM
from app.features.site_changes.services.changes import apply_action, issue_source_key
from app.features.site_changes.services.sources import content_entries
from app.features.work_queue.services import actions as actions_module
from app.features.work_queue.services.sources_site_changes import candidate_customers, open_entries

NOW = datetime.now(timezone.utc)
CREATED = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
CID = "klant-1"
USER = "user-1"
SCAN = "scan-1"
PAGE = "page-1"
URL = "https://www.klant.nl/diensten/seo/"
UKEY = url_key(URL)


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, lambda: NOW.isoformat()))
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.add(
            User(id=USER, email="jan.devries@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW),
            CustomerWebsite(id=CID, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                            created_by=USER, created_at=NOW, updated_at=NOW),
            LaunchScan(id=SCAN, customer_website_id=CID, phase=3, status="completed",
                       base_url="https://www.klant.nl/", created_by=USER, created_at=NOW, updated_at=NOW,
                       completed_at=NOW),
            LaunchContentPage(id=PAGE, scan_id=SCAN, url=URL, path="/diensten/seo/", title="SEO | Klant",
                              images=[], links=[], signals={}, created_at=NOW),
        )
        self.title = self.suggestion("c3_meta_title", "AI-titel voor SEO", current="SEO | Klant")

        for target, value in ((public_module, "enforce_rate_limit"), (actions_module, "ADAPTERS")):
            patcher = patch.object(target, value, Mock() if value == "enforce_rate_limit" else {})
            patcher.start()
            self.addCleanup(patcher.stop)

        from app.features.launch_checklist.content_page_router import router as page_router
        from app.features.launch_checklist.router import router as checklist_router
        from app.features.proposals.public_router import router as public_router
        from app.features.proposals.router import router as proposals_router

        app = FastAPI()
        for router in (checklist_router, page_router, public_router, proposals_router):
            app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    # --- hulpjes ---

    def add(self, *rows):
        with self.Session() as db:
            db.add_all(rows)
            db.commit()

    def suggestion(self, item_key, proposed, *, current=None, status="open"):
        row_id = str(uuid.uuid4())
        self.add(LaunchContentSuggestion(
            id=row_id, scan_id=SCAN, customer_website_id=CID, content_page_id=PAGE, item_key=item_key,
            agent="test", title=f"Test {item_key}", current_value=current, proposed_value=proposed,
            rationale="Omdat het beter is.", status=status, created_at=NOW, updated_at=NOW,
        ))
        return row_id

    def entries(self):
        with self.Session() as db:
            _pages, entries = content_entries(db, CID)
            return {entry.key: (entry, entry.status, entry.field("proposed_value"), entry.field("approved_value"),
                                entry.field("note"))
                    for entry in entries}

    def key_of(self, suggestion_id):
        for key, (entry, *_rest) in self.entries().items():
            if entry.source is not None and entry.source.source_ref.get("suggestion_id") == suggestion_id:
                return key
        self.fail(f"{suggestion_id} niet in Aanpassingen")

    def entry(self, key):
        _entry, status, proposed, approved, note = self.entries()[key]
        return {"status": status, "proposed_value": proposed, "approved_value": approved, "note": note}

    def edit(self, suggestion_id, value):
        return self.client.patch(f"/api/launch-checklist/suggestions/{suggestion_id}/value", json={"value": value})

    def proposal(self, keys, *, status="concept", texts=None, point_choices=None, card_status="voorstel"):
        """Voorstel met één paginaonderdeel over deze punten; geeft (token, proposal_id, item_id, card_id)."""
        card_id, proposal_id, item_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        token = uuid.uuid4().hex + uuid.uuid4().hex[:11]
        texts = texts or {}
        points = [{"key": key, "label": f"Punt {n}", "current_text": "Oud", "proposed_text": texts.get(key, "AI"),
                   "approach": ""} for n, key in enumerate(keys, start=1)]
        self.add(
            WorkItem(id=card_id, customer_website_id=CID, source="site_changes", group_key=UKEY,
                     active_key=UKEY, status=card_status, kind="content", title="Content verbeteren /diensten/seo/",
                     severity="middel", item_count=len(keys), items=[{"key": key} for key in keys],
                     scope_keys=list(keys), position=1000.0, created_at=NOW, updated_at=NOW),
            Proposal(id=proposal_id, customer_website_id=CID, status=status, intro="Hallo", share_token=token,
                     created_by=USER, created_at=CREATED, updated_at=NOW),
            ProposalItem(id=item_id, proposal_id=proposal_id, work_item_id=card_id, position=1, category="content",
                         title="Onderdeel", description="Uitleg", points=points, point_choices=point_choices,
                         choice="akkoord" if point_choices else None, created_at=NOW, updated_at=NOW),
        )
        return token, proposal_id, item_id, card_id

    def item_row(self, item_id):
        with self.Session() as db:
            row = db.get(ProposalItem, item_id)
            db.expunge(row)
            return row

    def card(self, card_id):
        with self.Session() as db:
            row = db.get(WorkItem, card_id)
            db.expunge(row)
            return row

    def choose_point(self, token, item_id, key, choice, comment=None):
        return self.client.put(f"/api/proposal-share/{token}/items/{item_id}/points/{key}",
                               json={"choice": choice, "comment": comment})

    def submit(self, token):
        return self.client.post(f"/api/proposal-share/{token}/submit", json={"name": "Piet"})

    def detail(self):
        response = self.client.get(f"/api/launch-checklist/content-pages/{PAGE}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assert_error(self, response, status, detail=None):
        self.assertEqual(response.status_code, status, response.text)
        if detail is not None:
            self.assertEqual(response.json(), {"detail": detail})


# --- bewerken ----------------------------------------------------------------------------


class EditTests(_Base):
    def test_edit_and_clear_keeps_the_key(self):
        key = self.key_of(self.title)
        response = self.edit(self.title, "  Mijn eigen titel | Klant  ")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((body["proposed_value"], body["edited_value"]), ("AI-titel voor SEO", "Mijn eigen titel | Klant"))
        self.assertIsNotNone(body["edited_at"])
        self.assertIsNone(body["client_approval"])
        # Dezelfde sleutel; Aanpassingen toont de aangepaste tekst.
        self.assertEqual(self.key_of(self.title), key)
        self.assertEqual(self.entry(key)["proposed_value"], "Mijn eigen titel | Klant")
        with self.Session() as db:
            self.assertEqual(db.get(LaunchContentSuggestion, self.title).edited_by, USER)

        for empty in (None, "   ", "AI-titel voor SEO"):
            self.edit(self.title, "Iets anders")
            body = self.edit(self.title, empty).json()
            self.assertEqual((body["edited_value"], body["edited_at"]), (None, None))
            self.assertEqual(self.entry(key)["proposed_value"], "AI-titel voor SEO")

    def test_key_with_proposal_text_stays_the_same(self):
        """Zonder huidige waarde en ref rekent de sleutel op het voorstel: dat blijft het origineel."""
        faq = self.suggestion("c3_faq", "Vraag: Wat kost SEO?")
        key = self.key_of(faq)
        self.assertEqual(self.edit(faq, "Vraag: Hoe lang duurt SEO?").status_code, 200)
        self.assertEqual(self.key_of(faq), key)
        self.assertEqual(self.entry(key)["proposed_value"], "Vraag: Hoe lang duurt SEO?")

    def test_detail_page_shows_edited_value(self):
        self.edit(self.title, "Mijn titel")
        suggestion = next(s for s in self.detail()["suggestions"] if s["id"] == self.title)
        self.assertEqual((suggestion["proposed_value"], suggestion["edited_value"]), ("AI-titel voor SEO", "Mijn titel"))
        self.assertEqual(self.detail()["item_approvals"], {})

    def test_refusals(self):
        self.assert_error(self.edit("onbekend", "x"), 404)
        self.assert_error(self.edit(self.title, "x" * (VALUE_MAX + 1)), 422, MESSAGES["too_long"])
        rejected = self.suggestion("c3_meta_description", "Beschrijving", current="Oud", status="afgewezen")
        self.assert_error(self.edit(rejected, "Nieuw"), 409, MESSAGES["decided"])

    def test_decision_in_changes_gives_409(self):
        key = self.key_of(self.title)
        self.add(SiteChange(id=str(uuid.uuid4()), customer_website_id=CID, page_url=URL, url_key=UKEY,
                            topic="meta_title", source_kind="content_suggestion", source_key=key,
                            source_ref={"suggestion_id": self.title}, title="t", status="goedgekeurd",
                            approved_value="AI-titel voor SEO", created_at=NOW, updated_at=NOW))
        self.assert_error(self.edit(self.title, "Nieuw"), 409, MESSAGES["decided"])

    def test_shared_or_open_question_gives_409(self):
        key = self.key_of(self.title)
        self.proposal([key], status="shared")
        self.assert_error(self.edit(self.title, "Nieuw"), 409, MESSAGES["client"])

    def test_answered_with_open_question_gives_409_and_rejected_point_is_free(self):
        key = self.key_of(self.title)
        _, proposal_id, item_id, _ = self.proposal(
            [key], status="answered", point_choices={key: {"choice": "vraag", "comment": "Waarom?"}})
        self.assert_error(self.edit(self.title, "Nieuw"), 409, MESSAGES["client"])
        with self.Session() as db:
            db.get(ProposalItem, item_id).point_choices = {key: {"choice": "niet_akkoord"}}
            db.commit()
        self.assertEqual(self.edit(self.title, "Nieuw").status_code, 200)

    def test_writing_gives_409(self):
        self.proposal([self.key_of(self.title)], status="writing")
        self.assert_error(self.edit(self.title, "Nieuw"), 409, MESSAGES["writing"])

    def test_concept_proposal_gets_the_new_text_and_loses_choices(self):
        key = self.key_of(self.title)
        faq_key = self.key_of(self.suggestion("c3_faq", "Vraag: Wat kost SEO?"))
        _, proposal_id, item_id, _ = self.proposal(
            [key, faq_key], texts={key: "AI-titel voor SEO", faq_key: "Vraag"},
            point_choices={key: {"choice": "akkoord"}, faq_key: {"choice": "akkoord"}})
        self.assertEqual(self.edit(self.title, "Mijn titel").status_code, 200)
        row = self.item_row(item_id)
        self.assertEqual([p["proposed_text"] for p in row.points], ["Mijn titel", "Vraag"])
        self.assertEqual((row.choice, row.point_choices, row.chosen_at), (None, None, None))
        # Terug naar het AI-voorstel: ook het voorstel weer.
        self.edit(self.title, None)
        self.assertEqual(self.item_row(item_id).points[0]["proposed_text"], "AI-titel voor SEO")


# --- akkoord van de klant ----------------------------------------------------------------


class ApprovalTests(_Base):
    def shared(self, keys, texts=None):
        return self.proposal(keys, status="shared", texts=texts)

    def test_submit_with_akkoord_approves_with_the_text_the_client_saw(self):
        self.edit(self.title, "Mijn titel")
        key = self.key_of(self.title)
        token, proposal_id, item_id, card_id = self.shared([key], texts={key: "Titel uit het voorstel"})
        self.choose_point(token, item_id, key, "akkoord")
        self.assertEqual(self.submit(token).status_code, 200)

        entry = self.entry(key)
        self.assertEqual(entry["status"], "goedgekeurd")
        self.assertEqual(entry["approved_value"], "Titel uit het voorstel")
        self.assertEqual(entry["note"], "Akkoord klant via voorstel van 09-12-2026")
        self.assertEqual(self.card(card_id).status, "todo")

        suggestion = next(s for s in self.detail()["suggestions"] if s["id"] == self.title)
        self.assertEqual(suggestion["client_approval"]["proposal_id"], proposal_id)
        self.assertIsNotNone(suggestion["client_approval"]["approved_at"])
        # Goedgekeurd: bewerken kan alleen nog in Aanpassingen.
        self.assert_error(self.edit(self.title, "Nog anders"), 409, MESSAGES["decided"])

    def test_empty_point_text_approves_the_current_proposal(self):
        self.edit(self.title, "Mijn titel")
        key = self.key_of(self.title)
        token, _, item_id, _ = self.shared([key], texts={key: "  "})
        self.choose_point(token, item_id, key, "akkoord")
        self.submit(token)
        self.assertEqual(self.entry(key)["approved_value"], "Mijn titel")

    def test_niet_akkoord_and_vraag_approve_nothing(self):
        key = self.key_of(self.title)
        faq_key = self.key_of(self.suggestion("c3_faq", "Vraag: Wat kost SEO?"))
        token, _, item_id, card_id = self.shared([key, faq_key])
        self.choose_point(token, item_id, key, "niet_akkoord", "Nee")
        self.choose_point(token, item_id, faq_key, "vraag", "Hoeveel?")
        self.assertEqual(self.submit(token).status_code, 200)
        self.assertEqual(self.entry(key)["status"], "open")
        self.assertEqual(self.entry(faq_key)["status"], "open")
        self.assertEqual(self.card(card_id).status, "voorstel")
        self.assertTrue(all(s["client_approval"] is None for s in self.detail()["suggestions"]))

    def test_resolving_a_question_with_akkoord_approves(self):
        key = self.key_of(self.title)
        token, proposal_id, item_id, card_id = self.shared([key], texts={key: "Titel uit het voorstel"})
        self.choose_point(token, item_id, key, "vraag", "Waarom?")
        self.submit(token)
        self.assertEqual(self.entry(key)["status"], "open")
        response = self.client.post(f"/api/proposals/{proposal_id}/items/{item_id}/points/{key}/resolve",
                                    json={"resolution": "akkoord"})
        self.assertEqual(response.status_code, 200, response.text)
        entry = self.entry(key)
        self.assertEqual((entry["status"], entry["approved_value"]), ("goedgekeurd", "Titel uit het voorstel"))
        self.assertEqual(self.card(card_id).status, "todo")
        approval = next(s for s in self.detail()["suggestions"] if s["id"] == self.title)["client_approval"]
        self.assertEqual(approval["proposal_id"], proposal_id)

    def test_action_point_gets_only_the_label(self):
        self.add(LaunchScanIssue(id=str(uuid.uuid4()), scan_id=SCAN, issue_type="c3_eeat", category="content",
                                 severity="middel", title="Weinig bewijs", description="Voeg bewijs toe.",
                                 url=URL, status="open", created_at=NOW, updated_at=NOW))
        key = issue_source_key("c3_eeat", UKEY)
        self.assertIn(key, self.entries())
        token, proposal_id, item_id, card_id = self.shared([key])
        self.choose_point(token, item_id, key, "akkoord")
        self.assertEqual(self.submit(token).status_code, 200)
        self.assertEqual(self.entry(key)["status"], "open")  # een actiepunt heeft geen tekst om goed te keuren
        self.assertEqual(self.card(card_id).status, "todo")
        approvals = self.detail()["item_approvals"]
        self.assertEqual(list(approvals), ["c3_eeat"])
        self.assertEqual(approvals["c3_eeat"]["proposal_id"], proposal_id)


# --- secties uit Verbeteren --------------------------------------------------------------


class SectionTests(_Base):
    """Een herschreven of nieuwe sectie komt pas na Overnemen in Aanpassingen, en dan open."""

    def setUp(self):
        super().setUp()
        self.section = self.section_row("new-prijzen", "Prijzen")

    def section_row(self, section_key, topic, status="open"):
        row_id = str(uuid.uuid4())
        self.add(LaunchContentSuggestion(
            id=row_id, scan_id=SCAN, customer_website_id=CID, content_page_id=PAGE, item_key=SECTION_REWRITE_ITEM,
            agent="section_rewrite", title=f"Nieuwe sectie: {topic}", current_value=None,
            proposed_value=f"## {topic}\nOnze prijzen beginnen bij 500 euro.", rationale="Ontbreekt.",
            details={"section_key": section_key, "kind": "new", "topic": topic, "heading": topic},
            status=status, created_at=NOW, updated_at=NOW,
        ))
        return row_id

    def set_status(self, suggestion_id, status):
        return self.client.patch(f"/api/launch-checklist/suggestions/{suggestion_id}", json={"status": status})

    def source_status(self, suggestion_id):
        with self.Session() as db:
            return db.get(LaunchContentSuggestion, suggestion_id).status

    def section_ids_in_changes(self):
        return {entry.source.source_ref.get("suggestion_id") for entry, *_ in self.entries().values()
                if entry.source is not None}

    def on_card(self):
        with self.Session() as db:
            _pages, by_page = open_entries(db, CID)
            return {e.source.source_ref.get("suggestion_id") for e in by_page.get(UKEY, []) if e.source is not None}

    def act(self, key, action):
        with self.Session() as db:
            _pages, entries = content_entries(db, CID)
            entry = next(e for e in entries if e.key == key)
            apply_action(db, CID, entry, action=action, user_id=USER)
            db.commit()

    def take(self):
        self.assertEqual(self.set_status(self.section, "overgenomen").status_code, 200)
        return self.key_of(self.section)

    def test_open_section_is_not_in_changes_and_taken_section_is_open(self):
        self.assertNotIn(self.section, self.section_ids_in_changes())
        self.assertNotIn(self.section, self.on_card())
        key = self.take()
        self.assertEqual(self.entry(key)["status"], "open")
        self.assertIn(self.section, self.on_card())
        # Afwijzen in Verbeteren (zonder beslissing): weer weg.
        self.assertEqual(self.set_status(self.section, "afgewezen").status_code, 200)
        self.assertNotIn(self.section, self.section_ids_in_changes())

    def test_card_candidate_with_only_a_taken_section(self):
        with self.Session() as db:
            db.get(LaunchContentSuggestion, self.title).status = "afgewezen"
            db.commit()
        self.set_status(self.section, "afgewezen")
        with self.Session() as db:
            self.assertEqual(candidate_customers(db, {CID}), set())
        self.set_status(self.section, "overgenomen")
        with self.Session() as db:
            self.assertEqual(candidate_customers(db, {CID}), {CID})

    def test_decisions_in_changes_keep_the_section_taken(self):
        key = self.take()
        self.act(key, "approve")
        self.assertEqual((self.entry(key)["status"], self.source_status(self.section)), ("goedgekeurd", "overgenomen"))
        self.act(key, "done")
        self.assertEqual((self.entry(key)["status"], self.source_status(self.section)), ("doorgevoerd", "overgenomen"))
        self.act(key, "reopen")  # doorgevoerd met tekst -> terug naar goedgekeurd
        self.act(key, "reopen")
        self.assertEqual((self.entry(key)["status"], self.source_status(self.section)), ("open", "overgenomen"))
        self.act(key, "reject")
        self.assertEqual((self.entry(key)["status"], self.source_status(self.section)), ("afgewezen", "afgewezen"))
        self.act(key, "reopen")
        self.assertEqual((self.entry(key)["status"], self.source_status(self.section)), ("open", "overgenomen"))

    def test_undo_take_with_decision_gives_409(self):
        key = self.take()
        self.act(key, "approve")
        for status in ("open", "afgewezen"):
            self.assert_error(self.set_status(self.section, status), 409, MESSAGES["section_decided"])
        self.assertEqual(self.source_status(self.section), "overgenomen")

    def test_undo_take_in_open_proposal_gives_409(self):
        key = self.take()
        _, proposal_id, item_id, _ = self.proposal([key], status="concept")
        for status in ("open", "afgewezen"):
            self.assert_error(self.set_status(self.section, status), 409, MESSAGES["section_in_proposal"])
        with self.Session() as db:
            db.get(Proposal, proposal_id).status = "answered"
            db.get(ProposalItem, item_id).point_choices = {key: {"choice": "vraag", "comment": "Waarom?"}}
            db.commit()
        self.assert_error(self.set_status(self.section, "open"), 409, MESSAGES["section_in_proposal"])
        with self.Session() as db:
            db.get(ProposalItem, item_id).point_choices = {key: {"choice": "niet_akkoord"}}
            db.commit()
        self.assertEqual(self.set_status(self.section, "open").status_code, 200)

    def test_edit_open_and_taken_section(self):
        self.assertEqual(self.edit(self.section, "## Prijzen\nVanaf 450 euro.").status_code, 200)
        key = self.take()
        self.assertEqual(self.entry(key)["proposed_value"], "## Prijzen\nVanaf 450 euro.")
        response = self.edit(self.section, "## Prijzen\nVanaf 400 euro.")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.key_of(self.section), key)
        self.assertEqual(self.entry(key)["proposed_value"], "## Prijzen\nVanaf 400 euro.")
        self.act(key, "approve")
        self.assert_error(self.edit(self.section, "Nog anders"), 409, MESSAGES["decided"])
        # Een gewoon voorstel op 'overgenomen' blijft dicht.
        taken = self.suggestion("c3_meta_description", "Beschrijving", current="Oud", status="overgenomen")
        self.assert_error(self.edit(taken, "Nieuw"), 409, MESSAGES["decided"])

    def test_client_akkoord_approves_section_and_shows_label(self):
        key = self.take()
        token, proposal_id, item_id, card_id = self.proposal([key], status="shared",
                                                             texts={key: "## Prijzen\nVanaf 500 euro."})
        self.choose_point(token, item_id, key, "akkoord")
        self.assertEqual(self.submit(token).status_code, 200)
        entry = self.entry(key)
        self.assertEqual((entry["status"], entry["approved_value"]), ("goedgekeurd", "## Prijzen\nVanaf 500 euro."))
        self.assertEqual(self.source_status(self.section), "overgenomen")

        response = self.client.get(f"/api/launch-checklist/content-pages/{PAGE}/sections")
        self.assertEqual(response.status_code, 200, response.text)
        new = {s["key"]: s["suggestion"] for s in response.json()["new_sections"]}
        self.assertEqual(new["new-prijzen"]["client_approval"]["proposal_id"], proposal_id)
        self.assertIsNotNone(new["new-prijzen"]["client_approval"]["approved_at"])
        self.assert_error(self.set_status(self.section, "open"), 409, MESSAGES["section_decided"])


if __name__ == "__main__":
    unittest.main()
