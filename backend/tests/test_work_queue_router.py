"""Endpoints van de werkvoorraad (features/work_queue/router).

Draait tegen een in-memory SQLite-database met echte brondata (scans, analyses, voorstellen);
geen netwerk. De sessies hebben `autoflush=False`, net als de app.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import (
    Base,
    CompetitorAnalysis,
    CompetitorAnalysisAction,
    CompetitorAnalysisKeyword,
    CustomerWebsite,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchScan,
    LaunchScanIssue,
    Proposal,
    ProposalItem,
    User,
    WorkItem,
)
from app.db.session import get_db
from app.features.work_queue.router import router
from app.features.work_queue.services import board as board_module
from app.features.work_queue.services.actions import GROUP_ALREADY_OPEN, IN_PROPOSAL, NOTHING_OPEN, RESOLVED_BY_SOURCE
from app.features.work_queue.services.sources_site_changes import REOPEN_MESSAGE
from app.features.work_queue.services.types import ACTIVE_STATUSES

USER = "user-1"
OTHER_USER = "user-2"
NOW = datetime.now(timezone.utc)
BASE = "https://klant.nl/"
PAGE_A = "https://klant.nl/diensten/seo/"
API = "/api/work-queue"


def _at(days):
    return NOW - timedelta(days=days)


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

        self.app = FastAPI()
        self.app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        self.app.dependency_overrides[get_db] = override_db
        self.app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(self.app)

    # --- opzet ---

    def add(self, *rows):
        with self.Session() as db:
            db.add_all(rows)
            db.commit()

    def add_customer(self, name):
        customer_id = str(uuid.uuid4())
        self.add(CustomerWebsite(id=customer_id, name=name, base_url=BASE, domain="klant.nl",
                                 created_by=USER, created_at=NOW, updated_at=NOW))
        return customer_id

    def add_scan(self, phase, *, days=10, customer=None):
        scan_id = str(uuid.uuid4())
        self.add(LaunchScan(
            id=scan_id, customer_website_id=customer or self.customer, phase=phase, status="completed",
            base_url=BASE, created_by=USER, created_at=_at(days), updated_at=_at(days), completed_at=_at(days),
        ))
        return scan_id

    def add_issue(self, scan_id, issue_type, url, *, status="open", severity="middel", category="on-page", days=10):
        issue_id = str(uuid.uuid4())
        self.add(LaunchScanIssue(
            id=issue_id, scan_id=scan_id, issue_type=issue_type, category=category, severity=severity,
            title=f"{issue_type} {url}", description="-", url=url, status=status,
            created_at=_at(days), updated_at=_at(days),
        ))
        return issue_id

    def issue_status(self, issue_id):
        with self.Session() as db:
            return db.get(LaunchScanIssue, issue_id).status

    def set_issue_status(self, status, *ids):
        with self.Session() as db:
            for issue_id in ids:
                db.get(LaunchScanIssue, issue_id).status = status
            db.commit()

    def add_analysis(self, keyword, titles, *, customer=None):
        analysis_id, keyword_id = str(uuid.uuid4()), str(uuid.uuid4())
        self.add(CompetitorAnalysis(id=analysis_id, customer_website_id=customer or self.customer, created_by=USER,
                                    status="completed", country="nl", warnings=[], modules=[],
                                    created_at=_at(10), updated_at=_at(10)))
        self.add(CompetitorAnalysisKeyword(
            id=keyword_id, analysis_id=analysis_id, keyword=keyword, keyword_key=keyword.casefold(),
            status="completed", ai_state="ok", created_at=_at(10), updated_at=_at(10)))
        action_ids = []
        for order, title in enumerate(titles):
            action_id = str(uuid.uuid4())
            action_ids.append(action_id)
            self.add(CompetitorAnalysisAction(
                id=action_id, keyword_id=keyword_id, analysis_id=analysis_id, sort_order=order, title=title,
                impact="middel", done=False, created_at=NOW, updated_at=NOW))
        return analysis_id, keyword_id, action_ids

    def action(self, action_id):
        with self.Session() as db:
            row = db.get(CompetitorAnalysisAction, action_id)
            db.expunge(row)
            return row

    def add_suggestion_page(self):
        scan = self.add_scan(3)
        page = str(uuid.uuid4())
        self.add(LaunchContentPage(id=page, scan_id=scan, url=PAGE_A, path="/diensten/seo/",
                                   title="SEO", created_at=_at(10)))
        suggestion = str(uuid.uuid4())
        self.add(LaunchContentSuggestion(
            id=suggestion, scan_id=scan, customer_website_id=self.customer, content_page_id=page,
            item_key="c3_meta_title", agent="content", title="Meta title herschrijven", current_value="Oud",
            proposed_value="Nieuw", status="open", created_at=_at(10), updated_at=_at(10)))
        return suggestion

    def add_card(self, *, status="todo", source="manual", customer=None, done_at=None, position=1000.0,
                 group_key=None, items=None, resolved=False, **fields):
        card_id = str(uuid.uuid4())
        self.add(WorkItem(
            id=card_id, customer_website_id=customer or self.customer, source=source, group_key=group_key,
            active_key=group_key if status in ACTIVE_STATUSES else None, status=status,
            kind=fields.pop("kind", "content"), title=fields.pop("title", "Kaart"),
            severity=fields.pop("severity", "middel"), item_count=len(items or []), items=items or [],
            position=position, resolved_by_source=resolved, done_at=done_at,
            created_at=fields.pop("created_at", NOW), updated_at=NOW, **fields,
        ))
        return card_id

    def card_row(self, card_id):
        with self.Session() as db:
            row = db.get(WorkItem, card_id)
            if row is not None:
                _ = row.items
                db.expunge(row)
            return row

    # --- API ---

    def board(self, **params):
        response = self.client.get(f"{API}/board", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def column(self, board, status):
        return next(column for column in board["columns"] if column["status"] == status)

    def ids(self, board, status):
        return [card["id"] for card in self.column(board, status)["cards"]]

    def all_cards(self, board):
        return [card for column in board["columns"] for card in column["cards"]]

    def card_by_source(self, board, source):
        [card] = [card for card in self.all_cards(board) if card["source"] == source]
        return card

    def patch(self, card_id, **body):
        return self.client.patch(f"{API}/cards/{card_id}", json=body)

    def create(self, **body):
        body.setdefault("customer_id", self.customer)
        body.setdefault("kind", "content")
        return self.client.post(f"{API}/cards", json=body)


# --- bord --------------------------------------------------------------------------------


class BoardTests(_Base):
    def test_first_get_fills_board_from_sources(self):
        scan = self.add_scan(1)
        self.add_issue(scan, "title_too_long", "https://klant.nl/a", severity="hoog")
        self.add_issue(scan, "title_too_long", "https://klant.nl/b")
        self.add_analysis("seo bureau", ["FAQ toevoegen"])
        self.add_suggestion_page()

        board = self.board()

        self.assertEqual([(c["status"], c["label"]) for c in board["columns"]],
                         [("kans", "Kans"), ("voorstel", "In voorstel"), ("todo", "Te doen"), ("doing", "Bezig"),
                          ("review", "Review"), ("done", "Klaar deze week")])
        # Automatische kaarten komen binnen als kans.
        kans = self.column(board, "kans")
        self.assertEqual(kans["count"], 3)
        self.assertEqual(board["totals"], {"kans": 3, "voorstel": 0, "todo": 0, "doing": 0, "review": 0, "done": 0,
                                           "unassigned": 3})
        scan_card = self.card_by_source(board, "scan")
        self.assertEqual((scan_card["title"], scan_card["item_count"], scan_card["unit"], scan_card["severity"]),
                         ("Title te lang", 2, "bevindingen", "hoog"))
        self.assertEqual((scan_card["customer_name"], scan_card["kind"]), ("Klant A", "content"))
        self.assertEqual(self.card_by_source(board, "analysis")["unit"], "punt")
        page_card = self.card_by_source(board, "site_changes")
        self.assertEqual((page_card["title"], page_card["unit"]), ("Content verbeteren /diensten/seo/", "punt"))
        # Aantallen per groep op de paginakaart; zonder scope geen `in_scope`.
        self.assertEqual(page_card["points"], {"scan": 0, "suggestion": 1, "section": 0, "in_scope": None, "pending": None})
        self.assertIsNone(scan_card["points"])
        # Standaardmoeite per bron en de score: scan on-page klein (hoog × klein = 9), Aanpassingen
        # klein (middel × klein = 6), analyse zonder moeite bij de punten middel (middel × middel = 4).
        scored = [(card["source"], card["effort"], card["score"]) for card in kans["cards"]]
        self.assertEqual(scored, [("scan", "klein", 9), ("site_changes", "klein", 6), ("analysis", "middel", 4)])
        self.assertIn("week_start", board)

        # Nogmaals ophalen maakt geen nieuwe kaarten.
        self.assertEqual(self.column(self.board(), "kans")["count"], 3)

    def test_unit_singular_and_plural(self):
        scan = self.add_scan(1)
        self.add_issue(scan, "title_too_long", "https://klant.nl/a")
        self.add_analysis("seo bureau", ["FAQ", "Titel"])
        board = self.board()
        self.assertEqual(self.card_by_source(board, "scan")["unit"], "bevinding")
        self.assertEqual(self.card_by_source(board, "analysis")["unit"], "punten")
        self.add_card(source="search_console", group_key="ctr", items=[{"key": "a"}, {"key": "b"}])
        self.add_card(title="Eigen")
        board = self.board()
        self.assertEqual(self.card_by_source(board, "search_console")["unit"], "CTR-kansen")
        self.assertIsNone(self.card_by_source(board, "manual")["unit"])

    def test_filters_and_unfiltered_lists(self):
        a1 = self.create(title="A1", assignee_id=USER).json()["id"]
        a2 = self.create(title="A2").json()["id"]
        b1 = self.create(title="B1", customer_id=self.other, assignee_id=OTHER_USER, status="doing").json()["id"]
        self.create(title="B klaar", customer_id=self.other, assignee_id=USER, status="done")

        board = self.board()
        self.assertEqual(board["totals"], {"kans": 0, "voorstel": 0, "todo": 2, "doing": 1, "review": 0, "done": 1,
                                           "unassigned": 1})
        # Klanten op naam, met open kaarten.
        self.assertEqual(board["customers"], [
            {"id": self.other, "name": "Bakkerij B", "open_count": 1},
            {"id": self.customer, "name": "Klant A", "open_count": 2},
        ])
        self.assertEqual(board["users"], [
            {"id": OTHER_USER, "name": "anna", "email": "anna@iexist.nl", "open_count": 1},
            {"id": USER, "name": "jan", "email": "jan@iexist.nl", "open_count": 1},
        ])

        filtered = self.board(customer_id=self.customer)
        self.assertEqual(sorted(self.ids(filtered, "todo")), sorted([a1, a2]))
        self.assertEqual(self.ids(filtered, "doing"), [])
        self.assertEqual(filtered["totals"], {"kans": 0, "voorstel": 0, "todo": 2, "doing": 0, "review": 0, "done": 0,
                                              "unassigned": 1})
        self.assertEqual(len(filtered["customers"]), 2)
        self.assertEqual(len(filtered["users"]), 2)

        mine = self.board(assignee_id=USER)
        self.assertEqual(self.ids(mine, "todo"), [a1])
        self.assertEqual(self.column(mine, "done")["count"], 1)
        self.assertEqual(mine["totals"]["unassigned"], 0)

        nobody = self.board(assignee_id="none")
        self.assertEqual(self.ids(nobody, "todo"), [a2])
        self.assertEqual(nobody["totals"], {"kans": 0, "voorstel": 0, "todo": 1, "doing": 0, "review": 0, "done": 0,
                                            "unassigned": 1})

        both = self.board(customer_id=self.other, assignee_id=OTHER_USER)
        self.assertEqual(self.ids(both, "doing"), [b1])
        self.assertEqual(self.ids(both, "todo"), [])

    def test_done_this_week_only_and_removed_never(self):
        this_week = self.add_card(status="done", done_at=NOW)
        self.add_card(status="done", done_at=NOW - timedelta(days=8))
        self.add_card(status="removed", source="scan", group_key="h1_missing")
        board = self.board()
        self.assertEqual(self.ids(board, "done"), [this_week])
        self.assertEqual(len(self.all_cards(board)), 1)

    def test_sync_error_still_shows_stored_cards(self):
        stored = self.add_card(title="Opgeslagen")
        scan = self.add_scan(1)
        self.add_issue(scan, "title_too_long", "https://klant.nl/a")
        with patch.object(board_module.scan_adapter, "collect", side_effect=RuntimeError("kapot")), \
                self.assertLogs(board_module.logger, level="ERROR"):
            board = self.board()
        self.assertEqual(self.ids(board, "todo"), [stored])


# --- detail ------------------------------------------------------------------------------


class DetailTests(_Base):
    def test_scan_card_detail(self):
        scan = self.add_scan(1)
        self.add_issue(scan, "title_too_long", "https://klant.nl/a?x=1")
        self.add_issue(scan, "lang_missing", None)
        board = self.board()
        card = next(c for c in self.all_cards(board) if c["title"] == "Title te lang")

        detail = self.client.get(f"{API}/cards/{card['id']}").json()

        self.assertEqual(detail["items"], [{"key": "klant.nl/a?x=1", "title": "/a?x=1", "url": "https://klant.nl/a?x=1",
                                            "path": "/a?x=1", "severity": "middel", "group": None,
                                            "type_key": None}])
        self.assertIsNone(detail["scope_keys"])
        self.assertEqual(detail["source_link"],
                         {"source": "scan", "customer_id": self.customer, "phase": 1, "issue_type": "title_too_long"})
        self.assertIsNone(detail["note"])
        self.assertIsNone(detail["created_by_name"])
        self.assertEqual(detail["customer_name"], "Klant A")

        site_wide = next(c for c in self.all_cards(board) if c["id"] != card["id"])
        item = self.client.get(f"{API}/cards/{site_wide['id']}").json()["items"][0]
        self.assertEqual((item["url"], item["path"]), (None, None))

    def test_source_links_per_source(self):
        analysis_id, keyword_id, _ = self.add_analysis("seo bureau", ["FAQ"])
        self.add_suggestion_page()
        board = self.board()

        analysis = self.client.get(f"{API}/cards/{self.card_by_source(board, 'analysis')['id']}").json()
        self.assertEqual(analysis["source_link"], {"source": "analysis", "customer_id": self.customer,
                                                   "analysis_id": analysis_id, "keyword_id": keyword_id})
        changes = self.client.get(f"{API}/cards/{self.card_by_source(board, 'site_changes')['id']}").json()
        with self.Session() as db:
            page_id = db.query(LaunchContentPage.id).scalar()
        self.assertEqual(changes["source_link"], {"source": "site_changes", "customer_id": self.customer, "url": PAGE_A,
                                                  "content_page_id": page_id})
        self.assertEqual((changes["items"][0]["path"], changes["items"][0]["group"], changes["items"][0]["type_key"]),
                         ("/diensten/seo/", "suggestion", "c3_meta_title"))

        gsc = self.add_card(source="search_console", group_key="ctr",
                            items=[{"key": "k", "title": "seo", "url": PAGE_A, "ref": {}}])
        self.assertEqual(self.client.get(f"{API}/cards/{gsc}").json()["source_link"],
                         {"source": "search_console", "customer_id": self.customer})
        manual = self.create(title="Eigen").json()
        self.assertIsNone(manual["source_link"])

    def test_monitor_phase_link(self):
        monitor = self.add_scan(6)
        self.add_issue(monitor, "title_too_long", "https://klant.nl/a")
        card = self.card_by_source(self.board(), "scan")
        self.assertEqual(self.client.get(f"{API}/cards/{card['id']}").json()["source_link"]["phase"], 6)

    def test_page_card_shows_points_in_running_extension(self):
        """Paginakaart in Te doen met een lopende aanvulling (ronde 2, gedeeld): het nieuwe punt staat
        in `pending_keys` en telt als `points.pending`, niet als afgewezen; na het akkoord niet meer."""
        items = [{"key": key, "title": key.upper(), "ref": {"group": "suggestion"}} for key in ("a", "b", "c")]
        card_id = self.add_card(source="site_changes", group_key="klant.nl/diensten/seo", items=items,
                                scope_keys=["a"])
        proposal_id, item_id = str(uuid.uuid4()), str(uuid.uuid4())
        self.add(
            Proposal(id=proposal_id, customer_website_id=self.customer, status="shared", intro="", round=2,
                     share_token=uuid.uuid4().hex, created_by=USER, created_at=NOW, updated_at=NOW),
            ProposalItem(id=item_id, proposal_id=proposal_id, work_item_id=card_id, position=1, category="content",
                         title="Pagina", description="x", round=2, point_keys=["a", "b"],
                         points=[{"key": "a", "label": "A"}, {"key": "b", "label": "B", "round": 2}],
                         point_choices={"a": {"choice": "akkoord", "chosen_at": NOW.isoformat()}},
                         created_at=NOW, updated_at=NOW),
        )
        detail = self.client.get(f"{API}/cards/{card_id}").json()
        self.assertEqual((detail["scope_keys"], detail["pending_keys"]), (["a"], ["b"]))
        self.assertEqual((detail["points"]["in_scope"], detail["points"]["pending"]), (1, 1))
        self.assertEqual(detail["proposal"]["status"], "shared")

        # Beantwoord zonder open vraag: niets meer in aanvulling.
        with self.Session() as db:
            db.get(Proposal, proposal_id).status = "answered"
            db.commit()
        detail = self.client.get(f"{API}/cards/{card_id}").json()
        self.assertEqual((detail["pending_keys"], detail["points"]["pending"]), ([], None))

        # Een kaart zonder aanvulling heeft een lege lijst.
        manual = self.create(title="Eigen").json()
        self.assertEqual(manual["pending_keys"], [])

    def test_unknown_or_removed_card_is_404(self):
        response = self.client.get(f"{API}/cards/bestaat-niet")
        self.assertEqual(response.status_code, 404)
        self.assertIsInstance(response.json()["detail"], str)
        removed = self.add_card(status="removed", source="scan", group_key="x")
        self.assertEqual(self.client.get(f"{API}/cards/{removed}").status_code, 404)
        self.assertEqual(self.patch(removed, status="todo").status_code, 404)
        self.assertEqual(self.client.delete(f"{API}/cards/{removed}").status_code, 404)


# --- eigen taak ---------------------------------------------------------------------------


class ManualTaskTests(_Base):
    def test_create_edit_delete(self):
        response = self.create(title="  Maandrapport   maken ", kind="rapport", note="Voor vrijdag", assignee_id=OTHER_USER)
        self.assertEqual(response.status_code, 201, response.text)
        card = response.json()
        self.assertEqual((card["source"], card["title"], card["kind"], card["status"], card["severity"]),
                         ("manual", "Maandrapport maken", "rapport", "todo", "middel"))
        self.assertEqual((card["created_by_name"], card["assignee_name"], card["note"], card["has_note"]),
                         ("jan", "anna", "Voor vrijdag", True))
        self.assertEqual((card["item_count"], card["unit"], card["items"]), (0, None, []))

        updated = self.patch(card["id"], title="Kwartaalrapport", kind="update").json()
        self.assertEqual((updated["title"], updated["kind"]), ("Kwartaalrapport", "update"))
        self.assertEqual(updated["assignee_id"], OTHER_USER)  # weggelaten: ongemoeid

        self.assertEqual(self.client.delete(f"{API}/cards/{card['id']}").json(), {"ok": True})
        self.assertIsNone(self.card_row(card["id"]))
        self.assertEqual(self.client.get(f"{API}/cards/{card['id']}").status_code, 404)

    def test_create_done(self):
        card = self.create(title="Al gedaan", status="done").json()
        self.assertEqual(card["status"], "done")
        self.assertIsNotNone(card["done_at"])
        self.assertEqual(card["done_by_name"], "jan")
        self.assertEqual(self.ids(self.board(), "done"), [card["id"]])

    def test_validation(self):
        response = self.create(title="Taak", customer_id="onbekend")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Klant niet gevonden.")
        for body in ({"title": "   "}, {"title": "Taak", "kind": "seo"}, {"title": "Taak", "status": "removed"},
                     {"title": "Taak", "assignee_id": "niemand"}, {"title": "x" * 301}):
            with self.subTest(body=body):
                response = self.create(**body)
                self.assertEqual(response.status_code, 422)
                self.assertIsInstance(response.json()["detail"], str)
        card = self.create(title="Taak").json()["id"]
        self.assertEqual(self.patch(card, title="").status_code, 422)
        self.assertEqual(self.patch(card, kind="seo").status_code, 422)
        self.assertEqual(self.patch(card, status="removed").status_code, 422)
        with self.Session() as db:
            self.assertEqual(db.query(WorkItem).count(), 1)


    def test_create_defaults_and_chosen_status_severity_effort(self):
        card = self.create(title="Standaard").json()
        self.assertEqual((card["status"], card["severity"], card["effort"], card["score"]), ("todo", "middel", "middel", 4))

        response = self.create(title="Kans", status="kans", severity="hoog", effort="klein")
        self.assertEqual(response.status_code, 201, response.text)
        card = response.json()
        self.assertEqual((card["status"], card["severity"], card["effort"], card["score"]), ("kans", "hoog", "klein", 9))
        self.assertEqual(self.ids(self.board(), "kans"), [card["id"]])

        voorstel = self.create(title="Voorstel", status="voorstel", effort="groot").json()
        self.assertEqual((voorstel["status"], voorstel["severity"], voorstel["score"]), ("voorstel", "middel", 2))

        for body in ({"title": "x", "severity": "kritiek"}, {"title": "x", "effort": "enorm"}):
            with self.subTest(body=body):
                response = self.create(**body)
                self.assertEqual(response.status_code, 422)
                self.assertIsInstance(response.json()["detail"], str)

    def test_own_task_severity_and_effort_can_change(self):
        card = self.create(title="Eigen", status="kans").json()["id"]
        updated = self.patch(card, severity="hoog", effort="klein").json()
        self.assertEqual((updated["severity"], updated["effort"], updated["score"]), ("hoog", "klein", 9))
        # null = ongemoeid.
        updated = self.patch(card, severity=None, effort=None).json()
        self.assertEqual((updated["severity"], updated["effort"]), ("hoog", "klein"))
        for body in ({"severity": "kritiek"}, {"effort": "enorm"}):
            with self.subTest(body=body):
                self.assertEqual(self.patch(card, **body).status_code, 422)

    def test_done_back_to_kans(self):
        card = self.create(title="Eigen", status="done").json()["id"]
        back = self.patch(card, status="kans").json()
        self.assertEqual((back["status"], back["done_at"], back["done_by_name"]), ("kans", None, None))
        self.assertEqual(self.ids(self.board(), "kans"), [card])


# --- verplaatsen ---------------------------------------------------------------------------


class MoveTests(_Base):
    def setUp(self):
        super().setUp()
        self.c1, self.c2, self.c3 = (self.create(title=t).json()["id"] for t in ("Een", "Twee", "Drie"))

    def test_reorder_within_column(self):
        self.assertEqual(self.ids(self.board(), "todo"), [self.c1, self.c2, self.c3])
        response = self.patch(self.c3, after_id=self.c1, before_id=self.c2)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.ids(self.board(), "todo"), [self.c1, self.c3, self.c2])
        # Naar boven: alleen een buur eronder.
        self.patch(self.c2, before_id=self.c1)
        self.assertEqual(self.ids(self.board(), "todo"), [self.c2, self.c1, self.c3])

    def test_move_between_columns(self):
        self.patch(self.c1, status="doing")
        self.patch(self.c2, status="doing")  # zonder buren: onderaan
        self.assertEqual(self.ids(self.board(), "doing"), [self.c1, self.c2])
        self.patch(self.c3, status="doing", after_id=self.c1, before_id=self.c2)
        board = self.board()
        self.assertEqual(self.ids(board, "doing"), [self.c1, self.c3, self.c2])
        self.assertEqual(self.ids(board, "todo"), [])

        self.patch(self.c1, status="done")
        self.patch(self.c2, status="done")  # Klaar zonder buren: bovenaan
        board = self.board()
        self.assertEqual(self.ids(board, "done"), [self.c2, self.c1])
        # En weer terug (eigen taak: vrij).
        back = self.patch(self.c1, status="review").json()
        self.assertEqual((back["status"], back["done_at"], back["done_by_name"]), ("review", None, None))

    def test_neighbour_from_other_column_is_422(self):
        self.patch(self.c3, status="doing")
        response = self.patch(self.c1, status="review", after_id=self.c3)
        self.assertEqual(response.status_code, 422)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(self.card_row(self.c1).status, "todo")


# --- kansen ------------------------------------------------------------------------------


class OpportunityTests(_Base):
    def test_kans_column_by_score_then_oldest(self):
        low = self.add_card(status="kans", severity="laag", effort="groot", position=1.0)        # 1
        top = self.add_card(status="kans", severity="hoog", effort="klein", position=5000.0)     # 9
        old = self.add_card(status="kans", severity="middel", effort="middel", position=4000.0,  # 4
                            created_at=NOW - timedelta(days=2))
        newer = self.add_card(status="kans", severity="middel", effort="middel", position=100.0,  # 4
                              created_at=NOW - timedelta(days=1))
        empty = self.add_card(status="kans", severity="middel", position=50.0)  # geen moeite = middel: 4
        # In voorstel telt de positie, niet de score.
        v1 = self.add_card(status="voorstel", severity="laag", effort="groot", position=1000.0)
        v2 = self.add_card(status="voorstel", severity="hoog", effort="klein", position=2000.0)

        board = self.board()

        kans = self.column(board, "kans")["cards"]
        self.assertEqual([card["id"] for card in kans], [top, old, newer, empty, low])
        self.assertEqual([card["score"] for card in kans], [9, 4, 4, 4, 1])
        self.assertEqual(kans[3]["effort"], "middel")
        self.assertEqual(self.ids(board, "voorstel"), [v1, v2])
        self.assertEqual((board["totals"]["kans"], board["totals"]["voorstel"], board["totals"]["unassigned"]),
                         (5, 2, 7))

    def test_effort_change_reorders_kans(self):
        first = self.create(title="Eerst", status="kans", effort="klein").json()["id"]   # middel × klein = 6
        second = self.create(title="Daarna", status="kans").json()["id"]                 # middel × middel = 4
        self.assertEqual(self.ids(self.board(), "kans"), [first, second])

        response = self.patch(first, effort="groot")
        self.assertEqual((response.status_code, response.json()["score"]), (200, 2))
        self.assertEqual(self.ids(self.board(), "kans"), [second, first])

    def test_neighbours_ignored_in_kans(self):
        high = self.create(title="Hoog", status="kans", severity="hoog").json()["id"]
        low = self.create(title="Laag", status="kans", severity="laag").json()["id"]
        doing = self.create(title="Bezig", status="doing").json()["id"]
        todo = self.create(title="Te doen").json()["id"]

        # Binnen Kans: bovenaan slepen verandert niets aan de volgorde.
        response = self.patch(low, before_id=high)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.ids(self.board(), "kans"), [high, low])

        # Naar Kans met een buur uit een andere kolom (of een onbekende): geen 422, buren tellen niet.
        response = self.patch(todo, status="kans", after_id=doing, before_id="bestaat-niet")
        self.assertEqual((response.status_code, response.json()["status"]), (200, "kans"))
        self.assertEqual(self.ids(self.board(), "kans"), [high, todo, low])

        # Naar een andere kolom tellen de buren wel.
        response = self.patch(high, status="review", after_id=doing)
        self.assertEqual(response.status_code, 422)


# --- bronnen terugschrijven ---------------------------------------------------------------


class ScanFlowTests(_Base):
    def setUp(self):
        super().setUp()
        scan = self.add_scan(1)
        self.a = self.add_issue(scan, "title_too_long", "https://klant.nl/a")
        self.b = self.add_issue(scan, "title_too_long", "https://klant.nl/b")
        self.card = self.card_by_source(self.board(), "scan")["id"]

    def scan_cards(self):
        with self.Session() as db:
            return db.query(WorkItem).filter(WorkItem.source == "scan").count()

    def test_done_resolves_issues_and_reopen_restores(self):
        done = self.patch(self.card, status="done").json()
        self.assertEqual((done["status"], done["done_by_name"], done["resolved_by_source"]), ("done", "jan", False))
        self.assertEqual([self.issue_status(self.a), self.issue_status(self.b)], ["opgelost", "opgelost"])

        reopened = self.patch(self.card, status="doing")
        self.assertEqual(reopened.status_code, 200, reopened.text)
        self.assertEqual(reopened.json()["status"], "doing")
        self.assertEqual(reopened.json()["item_count"], 2)
        self.assertEqual([self.issue_status(self.a), self.issue_status(self.b)], ["open", "open"])

        board = self.board()
        self.assertEqual(self.ids(board, "doing"), [self.card])
        self.assertEqual(self.scan_cards(), 1)

    def test_resolved_by_source_cannot_reopen(self):
        self.set_issue_status("opgelost", self.a, self.b)
        board = self.board()
        card = self.column(board, "done")["cards"][0]
        self.assertEqual((card["id"], card["resolved_by_source"]), (self.card, True))
        response = self.patch(self.card, status="todo")
        self.assertEqual((response.status_code, response.json()["detail"]), (409, RESOLVED_BY_SOURCE))

    def test_reopen_with_open_card_for_group_is_409(self):
        self.patch(self.card, status="done")
        monitor = self.add_scan(6, days=1)
        self.add_issue(monitor, "title_too_long", "https://klant.nl/c", days=1)
        new_card = self.ids(self.board(), "kans")
        self.assertEqual(len(new_card), 1)
        self.assertNotEqual(new_card[0], self.card)

        response = self.patch(self.card, status="todo")
        self.assertEqual((response.status_code, response.json()["detail"]), (409, GROUP_ALREADY_OPEN))
        self.assertEqual(self.issue_status(self.a), "opgelost")

    def test_reopen_when_source_has_nothing_open_rolls_back(self):
        self.patch(self.card, status="done")
        self.set_issue_status("genegeerd", self.a, self.b)
        response = self.patch(self.card, status="todo", assignee_id=USER)
        self.assertEqual((response.status_code, response.json()["detail"]), (409, NOTHING_OPEN))
        row = self.card_row(self.card)
        self.assertEqual((row.status, row.assignee_id), ("done", None))
        self.assertEqual(self.issue_status(self.a), "genegeerd")

    def test_delete_ignores_issues_and_card_stays_away(self):
        self.assertEqual(self.client.delete(f"{API}/cards/{self.card}").json(), {"ok": True})
        self.assertEqual([self.issue_status(self.a), self.issue_status(self.b)], ["genegeerd", "genegeerd"])
        self.assertEqual(self.card_row(self.card).status, "removed")
        board = self.board()
        self.assertEqual(self.all_cards(board), [])
        self.assertEqual(self.scan_cards(), 1)

    def test_auto_card_title_and_kind_are_fixed(self):
        for body in ({"title": "Anders"}, {"kind": "links"}):
            with self.subTest(body=body):
                response = self.patch(self.card, **body)
                self.assertEqual(response.status_code, 422)
                self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(self.card_row(self.card).title, "Title te lang")


    def test_kans_to_voorstel_to_todo(self):
        self.assertEqual(self.card_row(self.card).status, "kans")
        response = self.patch(self.card, status="voorstel")
        self.assertEqual((response.status_code, response.json()["status"]), (200, "voorstel"))
        self.assertEqual(self.ids(self.board(), "voorstel"), [self.card])

        response = self.patch(self.card, status="todo")
        self.assertEqual((response.status_code, response.json()["status"]), (200, "todo"))
        row = self.card_row(self.card)
        self.assertEqual((row.status, row.active_key, row.done_at), ("todo", "title_too_long", None))
        self.assertEqual(self.ids(self.board(), "todo"), [self.card])
        # Open → open schrijft niets naar de bron.
        self.assertEqual([self.issue_status(self.a), self.issue_status(self.b)], ["open", "open"])
        self.assertEqual(self.scan_cards(), 1)

    def test_done_back_to_kans_restores_issues(self):
        self.patch(self.card, status="done")
        response = self.patch(self.card, status="kans")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()["status"], response.json()["item_count"]), ("kans", 2))
        self.assertEqual([self.issue_status(self.a), self.issue_status(self.b)], ["open", "open"])
        self.assertEqual(self.ids(self.board(), "kans"), [self.card])

    def test_auto_card_effort_can_change_but_severity_cannot(self):
        response = self.patch(self.card, effort="groot")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()["effort"], response.json()["score"]), ("groot", 2))

        response = self.patch(self.card, severity="laag")
        self.assertEqual(response.status_code, 422)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(self.card_row(self.card).severity, "middel")

        # Een gekozen moeite blijft staan na een nieuwe synchronisatie.
        self.assertEqual(self.card_by_source(self.board(), "scan")["effort"], "groot")


class AnalysisFlowTests(_Base):
    def setUp(self):
        super().setUp()
        _analysis, _keyword, self.actions = self.add_analysis("seo bureau", ["FAQ", "Titel"])
        self.card = self.card_by_source(self.board(), "analysis")["id"]

    def test_done_checks_actions_and_reopen_unchecks(self):
        self.assertEqual(self.patch(self.card, status="done").status_code, 200)
        for action_id in self.actions:
            action = self.action(action_id)
            self.assertEqual((action.done, action.done_by), (True, USER))
            self.assertIsNotNone(action.done_at)

        response = self.patch(self.card, status="todo")
        self.assertEqual(response.status_code, 200, response.text)
        for action_id in self.actions:
            action = self.action(action_id)
            self.assertEqual((action.done, action.done_by, action.done_at), (False, None, None))
        self.assertEqual(self.ids(self.board(), "todo"), [self.card])

    def test_delete_card_stays_away(self):
        self.assertEqual(self.client.delete(f"{API}/cards/{self.card}").status_code, 200)
        self.assertEqual(self.all_cards(self.board()), [])
        self.assertFalse(self.action(self.actions[0]).done)


class SiteChangesFlowTests(_Base):
    def setUp(self):
        super().setUp()
        self.add_suggestion_page()
        self.card = self.card_by_source(self.board(), "site_changes")["id"]

    def test_done_with_open_suggestions_is_409(self):
        response = self.patch(self.card, status="done")
        self.assertEqual(response.status_code, 409)
        self.assertIn("nog 1 punt open in Aanpassingen", response.json()["detail"])
        row = self.card_row(self.card)
        self.assertEqual((row.status, row.done_at), ("kans", None))
        self.assertEqual(self.ids(self.board(), "kans"), [self.card])

    def test_scope_on_board_and_detail_and_cleared_back_to_kans(self):
        with self.Session() as db:
            row = db.get(WorkItem, self.card)
            key = row.items[0]["key"]
            row.scope_keys = [key]
            row.status = "todo"
            db.commit()
        card = self.card_by_source(self.board(), "site_changes")
        self.assertEqual(card["points"], {"scan": 0, "suggestion": 1, "section": 0, "in_scope": 1, "pending": None})
        detail = self.client.get(f"{API}/cards/{self.card}").json()
        self.assertEqual(detail["scope_keys"], [key])
        # Naar een andere open kolom: de scope blijft; naar Kans: weg.
        self.assertEqual(self.patch(self.card, status="doing").json()["scope_keys"], [key])
        self.assertIsNone(self.patch(self.card, status="kans").json()["scope_keys"])
        self.assertIsNone(self.card_row(self.card).scope_keys)

    def test_reopen_is_409(self):
        with self.Session() as db:
            row = db.get(WorkItem, self.card)
            row.status, row.active_key, row.done_at = "done", None, NOW
            db.commit()
        response = self.patch(self.card, status="todo")
        self.assertEqual((response.status_code, response.json()["detail"]), (409, REOPEN_MESSAGE))
        self.assertEqual(self.card_row(self.card).status, "done")


# --- toewijzen en notitie -----------------------------------------------------------------


class AssignAndNoteTests(_Base):
    def setUp(self):
        super().setUp()
        scan = self.add_scan(1)
        self.add_issue(scan, "title_too_long", "https://klant.nl/a")
        self.card = self.card_by_source(self.board(), "scan")["id"]

    def test_assign_and_clear(self):
        card = self.patch(self.card, assignee_id=OTHER_USER).json()
        self.assertEqual((card["assignee_id"], card["assignee_name"]), (OTHER_USER, "anna"))
        self.assertEqual(self.board(assignee_id=OTHER_USER)["totals"]["kans"], 1)
        # Notitie wijzigen laat de toewijzing staan.
        card = self.patch(self.card, note="Eerst de homepage").json()
        self.assertEqual((card["assignee_id"], card["note"], card["has_note"]), (OTHER_USER, "Eerst de homepage", True))
        self.assertTrue(self.card_by_source(self.board(), "scan")["has_note"])

        card = self.patch(self.card, assignee_id=None).json()
        self.assertEqual((card["assignee_id"], card["assignee_name"], card["note"]), (None, None, "Eerst de homepage"))
        card = self.patch(self.card, note=None).json()
        self.assertEqual((card["note"], card["has_note"]), (None, False))

    def test_unknown_assignee_is_422(self):
        response = self.patch(self.card, assignee_id="niemand")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "Deze medewerker bestaat niet.")
        self.assertIsNone(self.card_row(self.card).assignee_id)


# --- voorstellen ---------------------------------------------------------------------------


class ProposalOnCardTests(_Base):
    def add_proposal(self, status, card_id, **item_fields):
        proposal_id = str(uuid.uuid4())
        self.add(Proposal(id=proposal_id, customer_website_id=self.customer, status=status, intro="",
                          share_token=f"tok{uuid.uuid4().hex}"[:43], created_by=USER, created_at=NOW, updated_at=NOW))
        self.add(ProposalItem(id=str(uuid.uuid4()), proposal_id=proposal_id, work_item_id=card_id, position=1,
                              category="content", title="Onderdeel", created_at=NOW, updated_at=NOW, **item_fields))
        return proposal_id

    def card_json(self, board, card_id):
        return next(card for card in self.all_cards(board) if card["id"] == card_id)

    def test_open_item_on_board_and_detail(self):
        in_proposal = self.add_card(status="voorstel", title="In voorstel")
        plain = self.add_card(status="voorstel", title="Zonder voorstel")
        proposal_id = self.add_proposal("concept", in_proposal)

        board = self.board()
        expected = {"id": proposal_id, "status": "concept", "choice": None, "open_question": False}
        self.assertEqual(self.card_json(board, in_proposal)["proposal"], expected)
        self.assertIsNone(self.card_json(board, plain)["proposal"])
        self.assertEqual(self.client.get(f"{API}/cards/{in_proposal}").json()["proposal"], expected)
        self.assertIsNone(self.client.get(f"{API}/cards/{plain}").json()["proposal"])

        # Het antwoord van PATCH (de frontend vervangt de kaart erdoor) heeft het veld ook.
        response = self.patch(in_proposal, assignee_id=OTHER_USER)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["proposal"], expected)
        created = self.create(title="Nieuw").json()
        self.assertIsNone(created["proposal"])

    def test_open_question_and_closed_items(self):
        question = self.add_card(status="voorstel")
        resolved = self.add_card(status="todo")
        agreed = self.add_card(status="todo")
        question_proposal = self.add_proposal("answered", question, choice="vraag", comment="Waarom?")
        self.add_proposal("answered", resolved, choice="vraag", comment="Waarom?", resolution="akkoord",
                          resolved_at=NOW)
        self.add_proposal("answered", agreed, choice="akkoord")

        board = self.board()
        self.assertEqual(self.card_json(board, question)["proposal"],
                         {"id": question_proposal, "status": "answered", "choice": "vraag", "open_question": True})
        self.assertIsNone(self.card_json(board, resolved)["proposal"])
        self.assertIsNone(self.card_json(board, agreed)["proposal"])

    def test_choice_only_when_answered(self):
        card = self.add_card(status="voorstel")
        self.add_proposal("shared", card, choice="akkoord")
        proposal = self.card_json(self.board(), card)["proposal"]
        self.assertEqual((proposal["status"], proposal["choice"], proposal["open_question"]), ("shared", None, False))

    def test_delete_card_in_open_proposal_is_409(self):
        manual = self.add_card(status="voorstel")
        self.add_proposal("concept", manual)
        response = self.client.delete(f"{API}/cards/{manual}")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], IN_PROPOSAL)
        self.assertEqual(IN_PROPOSAL, "Deze kaart zit in een voorstel. Haal hem daar eerst uit.")
        self.assertIsNotNone(self.card_row(manual))

        scan = self.add_scan(1)
        issue = self.add_issue(scan, "title_too_long", "https://klant.nl/a")
        auto = self.card_by_source(self.board(), "scan")["id"]
        self.add_proposal("answered", auto, choice="vraag")
        self.assertEqual(self.client.delete(f"{API}/cards/{auto}").status_code, 409)
        # Niets teruggeschreven naar de bron.
        self.assertEqual((self.card_row(auto).status, self.issue_status(issue)), ("kans", "open"))

    def test_delete_card_after_closed_proposal(self):
        card = self.add_card(status="todo")
        self.add_proposal("answered", card, choice="akkoord")
        self.assertEqual(self.client.delete(f"{API}/cards/{card}").json(), {"ok": True})
        self.assertIsNone(self.card_row(card))


class UsersAndAuthTests(_Base):
    def test_users(self):
        response = self.client.get(f"{API}/users")
        self.assertEqual(response.json(), [
            {"id": OTHER_USER, "name": "anna", "email": "anna@iexist.nl"},
            {"id": USER, "name": "jan", "email": "jan@iexist.nl"},
        ])

    def test_without_login_is_401(self):
        del self.app.dependency_overrides[require_user_id]
        for method, path in (("get", "/board"), ("get", "/users"), ("get", "/cards/x"), ("post", "/cards"),
                             ("patch", "/cards/x"), ("delete", "/cards/x")):
            with self.subTest(path=path, method=method):
                kwargs = {"json": {}} if method in ("post", "patch") else {}
                response = getattr(self.client, method)(f"{API}{path}", **kwargs)
                self.assertEqual(response.status_code, 401)
                self.assertIsInstance(response.json()["detail"], str)


if __name__ == "__main__":
    unittest.main()
