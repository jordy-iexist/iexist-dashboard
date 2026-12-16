"""Voorstel maken vanaf de pagina: `GET /api/work-queue/page-card` en `POST /api/proposals/{id}/cards`.

In-memory SQLite, geen netwerk. `is_configured` van Claude en het inplannen van de taak
(`router._enqueue`) zijn vervangen; de synchronisatie van de bron Aanpassingen
(`site_changes_adapter.collect`) ook, zodat de test niet van scans afhangt.
"""
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerWebsite, Proposal, ProposalItem, User, WorkItem
from app.db.session import get_db
from app.features.launch_checklist.services.discovery import url_key
from app.features.proposals import router as proposals_router_module
from app.features.proposals.router import MESSAGES
from app.features.proposals.router import router as proposals_router
from app.features.work_queue import router as work_queue_router_module
from app.features.work_queue.router import router as work_queue_router
from app.features.work_queue.services import page_card as page_card_module
from app.features.work_queue.services.types import ACTIVE_STATUSES, Group, Item

USER = "user-1"
NOW = datetime.now(timezone.utc)
PAGE_URL = "https://klant.nl/seo/"
PAGE_ITEMS = [
    {"key": "k-faq", "title": "FAQ toevoegen", "url": PAGE_URL, "severity": "hoog",
     "ref": {"page_url": PAGE_URL, "group": "scan"}},
    {"key": "k-title", "title": "Meta title herschrijven", "url": PAGE_URL, "severity": None,
     "ref": {"page_url": PAGE_URL, "group": "suggestion"}},
]


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        self.add(User(id=USER, email="jan@iexist.nl", password_hash="x", created_at=NOW, updated_at=NOW))
        self.customer = self.add_customer("Klant A")
        self.other = self.add_customer("Bakkerij B")

        self.configured = self._patch(proposals_router_module.anthropic_client, "is_configured",
                                      Mock(return_value=True))
        self.enqueue = self._patch(proposals_router_module, "_enqueue", Mock(return_value=True))
        self.collect = self._patch(page_card_module.site_changes_adapter, "collect", Mock(return_value=[]))

        app = FastAPI()
        app.include_router(proposals_router)
        app.include_router(work_queue_router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add(self, *rows):
        with self.Session() as db:
            db.add_all(rows)
            db.commit()

    def add_customer(self, name):
        customer_id = str(uuid.uuid4())
        self.add(CustomerWebsite(id=customer_id, name=name, base_url="https://klant.nl/", domain="klant.nl",
                                 created_by=USER, created_at=NOW, updated_at=NOW))
        return customer_id

    def add_card(self, *, status="kans", source="manual", customer=None, group_key=None, items=None, **fields):
        card_id = str(uuid.uuid4())
        if source != "manual" and group_key is None:
            group_key = f"groep-{card_id[:8]}"
        self.add(WorkItem(
            id=card_id, customer_website_id=customer or self.customer, source=source, group_key=group_key,
            active_key=group_key if status in ACTIVE_STATUSES else None, status=status,
            kind=fields.pop("kind", "content"), title=fields.pop("title", "Kaart"),
            severity=fields.pop("severity", "middel"), item_count=len(items or []), items=items or [],
            position=1000.0, created_at=NOW, updated_at=NOW, **fields,
        ))
        return card_id

    def add_page_card(self, status="kans", url=PAGE_URL, **fields):
        return self.add_card(status=status, source="site_changes", group_key=url_key(url),
                             items=list(PAGE_ITEMS), title="Content verbeteren /seo/", **fields)

    def add_proposal(self, *, status="concept", cards=(), customer=None, **fields):
        proposal_id = str(uuid.uuid4())
        rows = [Proposal(
            id=proposal_id, customer_website_id=customer or self.customer, status=status, intro="Inleiding",
            share_token=f"tok{uuid.uuid4().hex}"[:43], created_by=USER, created_at=NOW, updated_at=NOW,
            **fields,
        )]
        item_ids = []
        for position, spec in enumerate(cards, start=1):
            spec = dict(spec) if isinstance(spec, dict) else {"card": spec}
            item_id = str(uuid.uuid4())
            item_ids.append(item_id)
            rows.append(ProposalItem(
                id=item_id, proposal_id=proposal_id, work_item_id=spec.pop("card"), position=position,
                category="content", title=f"Onderdeel {position}", description="Uitleg",
                created_at=NOW, updated_at=NOW, **spec,
            ))
        self.add(*rows)
        return proposal_id, item_ids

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

    def items(self, proposal_id):
        with self.Session() as db:
            rows = (db.query(ProposalItem).filter(ProposalItem.proposal_id == proposal_id)
                    .order_by(ProposalItem.position).all())
            for row in rows:
                db.expunge(row)
            return rows

    def assert_error(self, response, status, detail=None):
        self.assertEqual(response.status_code, status, response.text)
        body = response.json()
        self.assertIsInstance(body["detail"], str)
        if detail is not None:
            self.assertEqual(body["detail"], detail)


# --- GET /api/work-queue/page-card -------------------------------------------------------


class PageCardEndpointTests(_Base):
    def get(self, url=PAGE_URL, customer_id=None):
        return self.client.get("/api/work-queue/page-card",
                               params={"customer_id": customer_id or self.customer, "url": url})

    def test_card_without_proposal(self):
        card = self.add_page_card()
        response = self.get()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"card": {
            "id": card, "status": "kans", "title": "Content verbeteren /seo/", "proposal": None,
        }})
        # Zelfde pagina zonder slash: dezelfde kaart.
        self.assertEqual(self.get(url="https://klant.nl/seo").json()["card"]["id"], card)
        self.collect.assert_not_called()

    def test_card_with_open_proposal(self):
        card = self.add_page_card(status="voorstel")
        proposal, _ = self.add_proposal(status="shared", cards=[card])
        body = self.get().json()
        self.assertEqual(body["card"]["status"], "voorstel")
        self.assertEqual(body["card"]["proposal"],
                         {"id": proposal, "status": "shared", "choice": None, "open_question": False})

    def test_no_card(self):
        # Kaart van een andere pagina, van een andere klant en een afgeronde kaart tellen niet.
        self.add_page_card(url="https://klant.nl/anders/")
        self.add_page_card(customer=self.other)
        self.add_page_card(status="done")
        response = self.get()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"card": None})
        self.collect.assert_called_once()

    def test_no_card_syncs_site_changes(self):
        self.collect.return_value = [Group(
            customer_id=self.customer, source="site_changes", group_key=url_key(PAGE_URL),
            title="Content verbeteren /seo/", kind="content", severity="hoog",
            items=[Item(key="k-faq", title="FAQ toevoegen", url=PAGE_URL, severity="hoog",
                        ref={"page_url": PAGE_URL, "group": "scan"})],
        )]
        body = self.get().json()
        self.assertIsNotNone(body["card"])
        self.assertEqual((body["card"]["status"], body["card"]["title"]), ("kans", "Content verbeteren /seo/"))
        self.assertEqual(self.card(body["card"]["id"]).group_key, url_key(PAGE_URL))

    def test_sync_error_gives_no_card(self):
        self.collect.side_effect = RuntimeError("stuk")
        with self.assertLogs(page_card_module.logger, level="ERROR"):
            response = self.get()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"card": None})

    def test_errors(self):
        self.assert_error(self.get(customer_id="onbekend"), 404, "Klant niet gevonden.")
        self.assert_error(self.get(url=""), 422, work_queue_router_module.NO_URL)
        self.assert_error(self.get(url="   "), 422, work_queue_router_module.NO_URL)
        self.assert_error(self.client.get("/api/work-queue/page-card", params={"url": PAGE_URL}), 422,
                          work_queue_router_module.NO_CUSTOMER)


# --- POST /api/proposals/{id}/cards ------------------------------------------------------


class AddCardsTests(_Base):
    def post(self, proposal_id, card_ids):
        return self.client.post(f"/api/proposals/{proposal_id}/cards", json={"card_ids": card_ids})

    def test_adds_card_to_concept(self):
        first = self.add_card(status="voorstel", title="Eerste")
        second = self.add_card(status="voorstel", title="Tweede")
        proposal, [first_item, second_item] = self.add_proposal(
            cards=[first, {"card": second, "choice": "akkoord"}], warning="Let op")
        page = self.add_page_card()

        response = self.post(proposal, [page])
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual((body["status"], body["intro"], body["warning"]), ("writing", "Inleiding", "Let op"))
        self.assertEqual([item["id"] for item in body["items"]][:2], [first_item, second_item])

        rows = self.items(proposal)
        self.assertEqual(len(rows), 3)
        new = rows[-1]
        self.assertEqual((new.work_item_id, new.position, new.round), (page, 3, 1))
        self.assertEqual((new.category, new.title), ("content", "Content verbeteren /seo/"))
        # De andere onderdelen blijven staan, ook de keuze.
        self.assertEqual(rows[1].choice, "akkoord")
        added = self.card(page)
        self.assertEqual(added.status, "voorstel")
        self.assertEqual(added.scope_keys, ["k-faq", "k-title"])
        self.enqueue.assert_called_once_with(proposal, [new.id])

    def test_adds_in_current_round(self):
        earlier = self.add_card(status="todo")
        current = self.add_card(status="voorstel")
        proposal, _ = self.add_proposal(round=2, rounds=[{"round": 1}],
                                        cards=[{"card": earlier, "round": 1}, {"card": current, "round": 2}])
        manual = self.add_card()
        response = self.post(proposal, [manual])
        self.assertEqual(response.status_code, 200, response.text)
        new = self.items(proposal)[-1]
        self.assertEqual((new.work_item_id, new.position, new.round), (manual, 3, 2))
        self.enqueue.assert_called_once_with(proposal, [new.id])

    def test_enqueue_failure_back_to_concept(self):
        proposal, _ = self.add_proposal(cards=[self.add_card(status="voorstel")])
        page = self.add_page_card()
        self.enqueue.return_value = False
        body = self.post(proposal, [page]).json()
        self.assertEqual(body["status"], "concept")
        self.assertIn(MESSAGES["not_queued"], body["warning"])
        self.assertEqual(self.card(page).status, "voorstel")
        self.assertEqual(len(self.items(proposal)), 2)

    def test_refused_when_not_concept(self):
        page = self.add_page_card()
        for status in ("shared", "answered", "writing", "failed"):
            proposal, _ = self.add_proposal(status=status, cards=[self.add_card(status="voorstel")])
            self.assert_error(self.post(proposal, [page]), 409, MESSAGES["add_state"])
            self.assertEqual(self.proposal(proposal).status, status)
            self.assertEqual(len(self.items(proposal)), 1)
        self.assertEqual(self.card(page).status, "kans")
        self.enqueue.assert_not_called()

    def test_refused_cards(self):
        proposal, [item] = self.add_proposal(cards=[self.add_card(status="voorstel")])
        # Niet in Kans.
        todo = self.add_page_card(status="todo")
        self.assert_error(self.post(proposal, [todo]), 409, MESSAGES["card_status"])
        # Al in dit voorstel (een kaart uit een eerdere ronde die terug in Kans staat).
        rejected = self.add_card()
        extended, _ = self.add_proposal(round=2, cards=[{"card": rejected, "round": 1, "choice": "niet_akkoord"},
                                                        {"card": self.add_card(status="voorstel"), "round": 2}])
        self.assert_error(self.post(extended, [rejected]), 409, MESSAGES["extend_card_in_proposal"])
        # Al in een ander open voorstel.
        busy = self.add_card()
        self.add_proposal(cards=[busy])
        self.assert_error(self.post(proposal, [busy]), 409, MESSAGES["card_in_proposal"])
        # Van een andere klant.
        other = self.add_card(customer=self.other)
        self.assert_error(self.post(proposal, [other]), 409, MESSAGES["card_customer"])
        # Ongeldige keuze.
        self.assert_error(self.post(proposal, []), 422, MESSAGES["no_cards"])
        self.assert_error(self.client.post(f"/api/proposals/{proposal}/cards", json={}), 422, MESSAGES["no_cards"])
        self.assert_error(self.post("onbekend", [busy]), 404, MESSAGES["not_found"])

        self.assertEqual(self.proposal(proposal).status, "concept")
        self.assertEqual([row.id for row in self.items(proposal)], [item])
        self.enqueue.assert_not_called()

    def test_too_many(self):
        cards = [self.add_card(status="voorstel") for _ in range(proposals_router_module.MAX_CARDS)]
        proposal, _ = self.add_proposal(cards=cards)
        self.assert_error(self.post(proposal, [self.add_card()]), 422, MESSAGES["too_many"])

    def test_requires_claude(self):
        proposal, _ = self.add_proposal(cards=[self.add_card(status="voorstel")])
        self.configured.return_value = False
        self.assert_error(self.post(proposal, [self.add_card()]), 503, MESSAGES["not_configured"])


if __name__ == "__main__":
    unittest.main()
