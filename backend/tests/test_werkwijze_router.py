"""Werkwijze (features/werkwijze/router.py en services/phases.py).

In-memory SQLite; `is_configured` van Ahrefs is vervangen, Search Console en het inplannen van
Celery-taken zijn vervangen door nepfuncties die niet aangeroepen mogen worden. Geen netwerk.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from celery.app.task import Task
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import (
    Base,
    Blog,
    CompetitorAnalysis,
    ContentBrief,
    CustomerAiVisibility,
    CustomerRankSnapshot,
    CustomerWebsite,
    LaunchContentSuggestion,
    LaunchScan,
    MonthlyReport,
    Proposal,
    SiteChange,
    WordPressSite,
    WorkItem,
)
from app.db.session import get_db
from app.features.keywords import research_mappers
from app.features.keywords.services import steps as keyword_steps
from app.features.keywords.services.steps import STALE_DETAIL, RunInfo, StepInputs, build_steps, format_date
from app.features.keywords.steps_schemas import Step
from app.features.launch_checklist.services.quarterly_checklist import period_of
from app.features.monthly_report.services.periods import month_of, previous_month, today_local
from app.features.werkwijze.router import router
from app.features.werkwijze.schemas import PHASE_ORDER, PHASE_STEPS, WorkflowOverview
from app.features.werkwijze.services import phases
from app.features.werkwijze.services.phases import PhaseInputs, ProposalInfo, Tally, build_phases

USER = "user-1"
PROFILE = {"company_type": "Dakdekkersbedrijf", "services": [{"name": "Dakreparatie"}, {"name": "Dakisolatie"}]}


def _now():
    return datetime.now(timezone.utc)


def _utc(value):
    return value if value is None or value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


class _Base(unittest.TestCase):
    profile = PROFILE
    base_url = "https://www.klant.nl/"

    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.cid = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.cid, name="Klant", base_url=self.base_url, domain="klant.nl",
                                   profile=self.profile, created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

        # Ahrefs is één module: `steps.ahrefs` en `phases.ahrefs` zijn dezelfde.
        self.ahrefs = self._patch(phases.ahrefs, "is_configured", Mock(return_value=True))
        # Search Console mag niet geraadpleegd worden (netwerkaanroep) en er mag niets ingepland worden.
        self.gsc = self._patch(research_mappers, "gsc_state", Mock(side_effect=AssertionError("Search Console")))
        # De lijst properties van het account komt uit een vaste lijst, nooit van Google.
        self.gsc_configured = self._patch(phases.gsc, "is_configured", Mock(return_value=True))
        self.gsc_sites = self._patch(phases, "cached_sites", Mock(return_value=[]))
        self.apply_async = self._patch(Task, "apply_async", Mock(side_effect=AssertionError("taak ingepland")))
        self.flushes = 0

        def count_flush(*_args):
            self.flushes += 1

        event.listen(self.Session, "before_flush", count_flush)

        app = FastAPI()
        app.include_router(router)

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

    def add(self, model, **fields):
        """Rij van deze klant; `created_at`/`updated_at` expliciet (SQLite kent geen now())."""
        now = _now()
        values = {"customer_website_id": self.cid}
        for column in ("created_at", "updated_at"):
            if hasattr(model, column):
                values[column] = now
        if hasattr(model, "created_by"):
            values["created_by"] = USER
        if hasattr(model, "id") and model is not CustomerWebsite:
            values["id"] = str(uuid.uuid4())
        values.update(fields)
        with self.Session() as db:
            row = model(**values)
            db.add(row)
            db.commit()
            return getattr(row, "id", None)

    def add_scan(self, *, phase=1, status="completed", completed_at=None, created_at=None, updated_at=None):
        created_at = created_at or _now()
        return self.add(LaunchScan, phase=phase, status=status, base_url=self.base_url, created_at=created_at,
                        updated_at=updated_at or created_at, completed_at=completed_at)

    def add_proposal(self, status, **fields):
        return self.add(Proposal, status=status, share_token=uuid.uuid4().hex, **fields)

    def add_card(self, status):
        self.add(WorkItem, source="scan", group_key=str(uuid.uuid4()), status=status, kind="techniek",
                 title="Kaart", position=1.0)

    def get(self) -> WorkflowOverview:
        self.flushes = 0
        response = self.client.get(f"/api/werkwijze/customers/{self.cid}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.flushes, 0, "de GET mag niets wegschrijven")
        body = WorkflowOverview.model_validate(response.json())
        self.assertEqual([p.key for p in body.phases], list(PHASE_ORDER))
        for phase in body.phases:
            self.assertEqual(tuple(s.key for s in phase.steps), PHASE_STEPS[phase.key])
        self.apply_async.assert_not_called()
        self.gsc.assert_not_called()
        return body

    @staticmethod
    def steps(body: WorkflowOverview):
        return {s.key: s for p in body.phases for s in p.steps}

    @staticmethod
    def phase(body: WorkflowOverview, key: str):
        return next(p for p in body.phases if p.key == key)


class EmptyCustomerTest(_Base):
    profile = {"company_type": "Dakdekker"}

    def test_unknown_customer(self):
        response = self.client.get("/api/werkwijze/customers/onbekend")
        self.assertEqual((response.status_code, response.json()["detail"]), (404, "Klant niet gevonden."))

    def test_new_customer(self):
        body = self.get()
        found = self.steps(body)
        self.assertEqual((body.next.phase, body.next.step), ("inrichten", "profile"))
        self.assertEqual({p.key: p.state for p in body.phases}, {
            "inrichten": "current", "nulmeting": "todo", "onderzoek": "todo", "plannen": "todo",
            "uitvoeren": "todo", "meten": "todo",
        })
        self.assertEqual({p.key: (p.done_count, p.total) for p in body.phases}, {
            "inrichten": (0, 2), "nulmeting": (0, 2), "onderzoek": (0, 5), "plannen": (0, 3),
            "uitvoeren": (0, 4), "meten": (0, 2),
        })
        self.assertEqual({k for k, s in found.items() if s.optional},
                         {"livegang", "search_console", "theme_map", "detail", "analytics"})
        self.assertEqual((found["profile"].state, found["profile"].count), ("todo", 0))
        self.assertEqual((found["connections"].state, found["connections"].count, found["connections"].detail),
                         ("todo", 1, "1 van 4 gekoppeld"))  # alleen Ahrefs
        self.assertEqual(found["search_console"].detail, phases.GSC_NOT_LINKED_DETAIL)
        self.assertEqual((found["research"].state, found["research"].blocked_by), ("blocked", "profile"))
        self.assertEqual((found["proposal"].state, found["proposal"].blocked_by), ("blocked", "choose"))
        self.assertEqual((found["approval"].state, found["approval"].blocked_by), ("blocked", "proposal"))
        self.assertEqual((found["choose"].count, found["choose"].detail), (0, "Geen kansen op het bord"))
        self.assertEqual(found["positions"].detail, phases.POSITIONS_NONE_DETAIL)
        self.assertTrue(found["report"].detail.endswith(": nog niet gemaakt"))
        self.assertIsNone(found["analytics"].detail)
        self.assertTrue(all(s.completed_at is None for s in found.values()))

    def test_flush_counter_sees_writes(self):
        # Controle van de testopzet: een schrijfactie telt wel mee.
        self.flushes = 0
        self.add_card("kans")
        self.assertGreater(self.flushes, 0)


class InrichtenTest(_Base):
    def test_connections(self):
        self.ahrefs.return_value = False
        found = self.steps(self.get())
        self.assertEqual((found["connections"].count, found["connections"].detail), (0, "0 van 4 gekoppeld"))

        with self.Session() as db:
            db.get(CustomerWebsite, self.cid).gsc_property = "sc-domain:klant.nl"
            db.add(CustomerRankSnapshot(customer_website_id=self.cid, state="ok", fetched_at=_now(),
                                        created_at=_now(), updated_at=_now()))
            for active, url in ((False, "https://klant.nl"), (True, "https://andere.nl")):
                db.add(WordPressSite(id=str(uuid.uuid4()), name="Site", base_url=url, wp_login="x",
                                     app_password_encrypted="x", is_active=active, created_by=USER,
                                     created_at=_now(), updated_at=_now()))
            db.commit()
        body = self.get()
        found = self.steps(body)
        self.assertEqual((found["connections"].state, found["connections"].count), ("done", 2))
        self.assertEqual(found["search_console"].detail, phases.GSC_LINKED_DETAIL)
        self.assertEqual(found["profile"].state, "done")
        self.assertEqual(self.phase(body, "inrichten").state, "done")  # livegang is optioneel
        self.assertEqual(body.next.phase, "nulmeting")

        with self.Session() as db:
            db.add(WordPressSite(id=str(uuid.uuid4()), name="Site", base_url="http://klant.nl/blog", wp_login="x",
                                 app_password_encrypted="x", is_active=True, created_by=USER,
                                 created_at=_now(), updated_at=_now()))
            db.commit()
        self.ahrefs.return_value = True
        self.assertEqual(self.steps(self.get())["connections"].detail, "4 van 4 gekoppeld")

    def test_search_console_on_domain(self):
        """Zonder gekozen property telt een property op het domein in de accountlijst als gekoppeld."""
        self.ahrefs.return_value = False
        self.gsc_sites.return_value = [{"site_url": "sc-domain:andere.nl"}]
        self.assertEqual(self.steps(self.get())["connections"].count, 0)

        self.gsc_sites.return_value = [{"site_url": "sc-domain:klant.nl"}]
        found = self.steps(self.get())
        self.assertEqual(found["connections"].count, 1)
        self.assertEqual(found["search_console"].detail, phases.GSC_LINKED_DETAIL)

        self.gsc_sites.side_effect = phases.SearchConsoleServiceError("verlopen", "token_expired")
        self.assertEqual(self.steps(self.get())["connections"].count, 0)

        self.gsc_sites.side_effect = None
        self.gsc_configured.return_value = False
        self.assertEqual(self.steps(self.get())["connections"].count, 0)

    def test_livegang(self):
        self.add_scan(phase=5, completed_at=_now())
        found = self.steps(self.get())
        self.assertEqual((found["livegang"].state, found["livegang"].optional), ("done", True))
        self.assertEqual(found["seo_geo_scan"].state, "todo")  # andere fase


class NulmetingTest(_Base):
    def test_quarter_boundary(self):
        old = _now() - timedelta(days=200)
        self.add_scan(completed_at=old, created_at=old)
        self.add(CustomerAiVisibility, status="completed", completed_at=_now())
        found = self.steps(self.get())
        self.assertEqual(found["seo_geo_scan"].state, "todo")
        self.assertEqual(found["seo_geo_scan"].detail, f"Laatst op {format_date(old)} (vorig kwartaal)")
        self.assertEqual(_utc(found["seo_geo_scan"].completed_at), old)
        self.assertEqual(found["ai_visibility"].state, "done")

        self.add_scan(completed_at=_now())
        found = self.steps(self.get())
        self.assertEqual((found["seo_geo_scan"].state, found["seo_geo_scan"].detail), ("done", None))

    def test_running_and_interrupted(self):
        done = _now() - timedelta(days=1)
        self.add_scan(completed_at=done, created_at=done)
        self.add_scan(status="canceled", created_at=_now())  # telt niet
        found = self.steps(self.get())
        self.assertEqual(found["seo_geo_scan"].state, "done")

        stuck = self.add_scan(status="inventory", created_at=_now(), updated_at=_now() - timedelta(hours=2))
        self.add(CustomerAiVisibility, status="running", updated_at=_now() - timedelta(minutes=1))
        found = self.steps(self.get())
        self.assertEqual((found["seo_geo_scan"].state, found["seo_geo_scan"].detail), ("failed", STALE_DETAIL))
        self.assertEqual(_utc(found["seo_geo_scan"].completed_at), done)  # de vorige voltooide scan
        self.assertEqual(found["ai_visibility"].state, "running")

        with self.Session() as db:
            db.get(CustomerAiVisibility, self.cid).updated_at = _now() - timedelta(hours=1)
            db.get(LaunchScan, stuck).status = "pending"  # pending telt vanaf created_at (net)
            db.commit()
        found = self.steps(self.get())
        self.assertEqual((found["ai_visibility"].state, found["ai_visibility"].detail), ("failed", STALE_DETAIL))
        self.assertEqual(found["seo_geo_scan"].state, "running")  # pending: created_at is net
        with self.Session() as db:  # niets hersteld
            self.assertEqual(db.get(CustomerAiVisibility, self.cid).status, "running")
            self.assertEqual(db.get(LaunchScan, stuck).status, "pending")


class PlannenTest(_Base):
    def test_proposal_flow(self):
        self.add_card("kans")
        self.add_card("kans")
        found = self.steps(self.get())
        self.assertEqual((found["choose"].state, found["choose"].count, found["choose"].detail),
                         ("todo", 2, "2 kansen op het bord"))
        self.assertEqual(found["proposal"].state, "blocked")

        pid = self.add_proposal("concept")
        found = self.steps(self.get())
        self.assertEqual(found["choose"].state, "done")
        self.assertEqual((found["proposal"].state, found["proposal"].detail), ("todo", phases.CONCEPT_DETAIL))
        self.assertEqual((found["approval"].state, found["approval"].blocked_by), ("blocked", "proposal"))

        shared = _now() - timedelta(days=2)
        with self.Session() as db:
            row = db.get(Proposal, pid)
            row.status, row.shared_at = "shared", shared
            db.commit()
        body = self.get()
        found = self.steps(body)
        self.assertEqual((found["proposal"].state, _utc(found["proposal"].completed_at)), ("done", shared))
        self.assertEqual((found["approval"].state, found["approval"].detail), ("todo", phases.WAITING_DETAIL))

        submitted = _now() - timedelta(days=1)
        with self.Session() as db:
            row = db.get(Proposal, pid)
            row.status, row.submitted_at = "answered", submitted
            db.commit()
        found = self.steps(self.get())
        self.assertEqual((found["approval"].state, _utc(found["approval"].completed_at)), ("done", submitted))

    def test_previous_quarter_starts_fresh(self):
        old = _now() - timedelta(days=200)
        shared = old + timedelta(days=1)
        self.add_proposal("answered", created_at=old, updated_at=old, shared_at=shared,
                          submitted_at=old + timedelta(days=2))
        body = self.get()
        found = self.steps(body)
        self.assertEqual(found["choose"].state, "todo")
        self.assertEqual((found["proposal"].state, found["proposal"].blocked_by), ("blocked", "choose"))
        self.assertEqual(found["proposal"].detail, f"Laatst gedeeld op {format_date(shared)} (vorig kwartaal)")
        self.assertEqual(_utc(found["proposal"].completed_at), shared)
        self.assertEqual((found["approval"].state, found["approval"].completed_at), ("blocked", None))
        self.assertEqual(self.phase(body, "plannen").done_count, 0)

        # Een nieuw voorstel dit kwartaal gaat voor; de oude melding verdwijnt.
        self.add_proposal("concept")
        found = self.steps(self.get())
        self.assertEqual((found["choose"].state, found["proposal"].state), ("done", "todo"))
        self.assertEqual((found["proposal"].detail, found["proposal"].completed_at), (phases.CONCEPT_DETAIL, None))

    def test_card_in_proposal_counts_as_chosen(self):
        self.add_card("voorstel")
        found = self.steps(self.get())
        self.assertEqual((found["choose"].state, found["proposal"].state), ("done", "todo"))

    def test_failed_and_stale_proposals(self):
        pid = self.add_proposal("failed")
        found = self.steps(self.get())
        self.assertEqual((found["choose"].state, found["proposal"].state), ("todo", "failed"))

        with self.Session() as db:
            row = db.get(Proposal, pid)
            row.status, row.updated_at = "writing", _now() - timedelta(hours=1)
            db.commit()
        found = self.steps(self.get())
        self.assertEqual((found["proposal"].state, found["proposal"].detail), ("failed", STALE_DETAIL))
        with self.Session() as db:
            self.assertEqual(db.get(Proposal, pid).status, "writing")


class UitvoerenMetenTest(_Base):
    def test_counts_and_ongoing(self):
        last = _now() - timedelta(days=3)
        analysis = self.add(CompetitorAnalysis, status="completed", country="nl", completed_at=last - timedelta(days=5))
        self.add(CompetitorAnalysis, status="completed", country="nl", completed_at=last)
        self.add(CompetitorAnalysis, status="failed", country="nl")
        self.add(ContentBrief, keyword_id=str(uuid.uuid4()), analysis_id=analysis, status="completed", completed_at=last)
        self.add(ContentBrief, keyword_id=str(uuid.uuid4()), analysis_id=analysis, status="brief")
        self.add(Blog, job_id=str(uuid.uuid4()), content="x", share_token=uuid.uuid4().hex,
                 created_at=last - timedelta(days=1), published_at=last)
        self.add(SiteChange, page_url="https://klant.nl/", url_key="/", topic="meta", source_kind="scan",
                 source_key="a", title="Titel", status="doorgevoerd", done_at=last)
        self.add(SiteChange, page_url="https://klant.nl/", url_key="/", topic="meta", source_kind="scan",
                 source_key="b", title="Titel", status="goedgekeurd")
        scan = self.add_scan(phase=3, status="completed", completed_at=_now() - timedelta(days=400),
                             created_at=_now() - timedelta(days=400))
        for key in ("a", "b", "c"):
            self.add(LaunchContentSuggestion, scan_id=scan, item_key=key, agent="meta", proposed_value="x",
                     status="open")
        self.add(LaunchContentSuggestion, scan_id=scan, item_key="d", agent="meta", proposed_value="x",
                 status="overgenomen")
        self.add(CustomerRankSnapshot, state="ok", fetched_at=last)

        body = self.get()
        found = self.steps(body)
        self.assertEqual({k: (found[k].state, found[k].count) for k in ("top10", "briefs", "blogs", "changes")}, {
            "top10": ("done", 2), "briefs": ("done", 1), "blogs": ("done", 1), "changes": ("done", 1),
        })
        self.assertEqual(_utc(found["top10"].completed_at), last)
        self.assertEqual(_utc(found["blogs"].completed_at), last)  # gepubliceerd na het aanmaken
        self.assertEqual(found["changes"].detail, "3 open voorstellen")
        self.assertEqual((found["positions"].state, found["positions"].detail),
                         ("done", f"Bijgewerkt op {format_date(last)}"))
        # Alles gedaan in uitvoeren, maar de volgende stap ligt in fase 1 → fase 5 is "done".
        self.assertEqual(self.phase(body, "uitvoeren").state, "done")
        self.assertEqual(self.phase(body, "meten").state, "ongoing")
        self.assertEqual(body.next.phase, "inrichten")

    def test_report_of_previous_month(self):
        month = previous_month(month_of(today_local()))
        shared = _now() - timedelta(days=1)
        self.add(MonthlyReport, month=month_of(today_local()), status="completed", completed_at=_now())
        found = self.steps(self.get())
        self.assertEqual(found["report"].state, "todo")  # rapport van deze maand telt niet

        rid = self.add(MonthlyReport, month=month, status="completed", completed_at=shared - timedelta(days=1))
        found = self.steps(self.get())
        self.assertEqual(found["report"].state, "done")
        self.assertIn("nog niet verstuurd", found["report"].detail)
        with self.Session() as db:
            db.get(MonthlyReport, rid).shared_at = shared
            db.commit()
        found = self.steps(self.get())
        name = phases.MONTH_NAMES[int(month[5:]) - 1]
        self.assertEqual(found["report"].detail, f"{name} verstuurd op {format_date(shared)}")

        with self.Session() as db:
            row = db.get(MonthlyReport, rid)
            row.status, row.updated_at = "writing", _now() - timedelta(hours=1)
            db.commit()
        found = self.steps(self.get())
        self.assertEqual((found["report"].state, found["report"].detail), ("failed", STALE_DETAIL))
        with self.Session() as db:
            self.assertEqual(db.get(MonthlyReport, rid).status, "writing")  # geen recover_stale_report


class PureTest(unittest.TestCase):
    now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)

    def keyword_steps(self, **states):
        """Stappen van Zoekwoorden: standaard alles gedaan, met `states` als uitzondering."""
        out = []
        for step in build_steps(StepInputs(services=2)).steps:
            state = states.get(step.key, "done")
            out.append(Step(key=step.key, state=state, optional=step.optional,
                            blocked_by="profile" if state == "blocked" else None))
        return out

    def all_done(self, **overrides) -> PhaseInputs:
        """Fase 1 t/m 5 gedaan; meten niet."""
        done = RunInfo(status="completed", completed_at=self.now - timedelta(days=1))
        values = dict(
            now=self.now, keyword_steps=self.keyword_steps(theme_map="todo", detail="todo"),
            gsc_linked=True, prt_linked=True, seo_geo_scan=done, ai_visibility=done, chosen_this_quarter=True,
            proposal=ProposalInfo(status="answered", shared_at=self.now, submitted_at=self.now),
            top10=Tally(1, self.now), briefs=Tally(1, self.now), blogs=Tally(1, self.now),
            changes=Tally(1, self.now), report_month="2026-11",
        )
        values.update(overrides)
        return PhaseInputs(**values)

    def test_quarter_boundary_in_dutch_time(self):
        # 30-09 22:30 UTC = 1 oktober 00:30 in Amsterdam: Q4, zoals `now`.
        inside = RunInfo(status="completed", completed_at=datetime(2026, 9, 30, 22, 30, tzinfo=timezone.utc))
        outside = RunInfo(status="completed", completed_at=datetime(2026, 9, 30, 21, 0, tzinfo=timezone.utc))
        self.assertEqual(period_of(inside.completed_at), period_of(self.now))
        found = {s.key: s for p in build_phases(self.all_done(seo_geo_scan=inside, ai_visibility=outside)).phases
                 for s in p.steps}
        self.assertEqual(found["seo_geo_scan"].state, "done")
        self.assertEqual((found["ai_visibility"].state, found["ai_visibility"].detail),
                         ("todo", "Laatst op 30-09-2026 (vorig kwartaal)"))
        self.assertEqual(found["ai_visibility"].completed_at, outside.completed_at)

    def test_stale_run_is_failed(self):
        body = build_phases(self.all_done(seo_geo_scan=RunInfo(status="inventory", active=True, stale=True)))
        found = {s.key: s for p in body.phases for s in p.steps}
        self.assertEqual((found["seo_geo_scan"].state, found["seo_geo_scan"].detail), ("failed", STALE_DETAIL))
        self.assertEqual((body.next.phase, body.next.step), ("nulmeting", "seo_geo_scan"))  # failed telt als next

    def test_meten_is_never_next(self):
        body = build_phases(self.all_done())
        self.assertIsNone(body.next)
        states = {p.key: p.state for p in body.phases}
        self.assertEqual(states, {"inrichten": "done", "nulmeting": "done", "onderzoek": "done",
                                  "plannen": "done", "uitvoeren": "done", "meten": "todo"})
        body = build_phases(self.all_done(rank_state="ok", rank_fetched_at=self.now))
        self.assertEqual(self.phase_states(body)["meten"], "ongoing")
        body = build_phases(self.all_done(rank_state="ok", rank_fetched_at=self.now,
                                          report=RunInfo(status="completed", completed_at=self.now)))
        self.assertEqual(self.phase_states(body)["meten"], "done")

    def test_next_skips_blocked_and_optional(self):
        # Onderzoek: research geblokkeerd, theme_map (optioneel) open, monitoring open.
        body = build_phases(self.all_done(keyword_steps=self.keyword_steps(
            research="blocked", monitoring="todo", theme_map="todo", detail="todo")))
        self.assertEqual((body.next.phase, body.next.step), ("onderzoek", "monitoring"))
        self.assertEqual(self.phase_states(body)["onderzoek"], "current")
        # Livegang (optioneel) telt niet; fase 1 is gedaan.
        self.assertEqual(self.phase_states(body)["inrichten"], "done")

    def test_plannen_blocking(self):
        body = build_phases(self.all_done(chosen_this_quarter=False, proposal=None, open_kansen=1))
        found = {s.key: s for p in body.phases for s in p.steps}
        self.assertEqual(found["choose"].detail, "1 kans op het bord")
        self.assertEqual((found["proposal"].state, found["approval"].state), ("blocked", "blocked"))
        self.assertEqual((body.next.phase, body.next.step), ("plannen", "choose"))

    def test_previous_proposal_only_as_detail(self):
        shared = datetime(2026, 9, 15, 10, 0, tzinfo=timezone.utc)
        body = build_phases(self.all_done(chosen_this_quarter=True, proposal=None, previous_proposal_shared_at=shared))
        found = {s.key: s for p in body.phases for s in p.steps}
        self.assertEqual((found["proposal"].state, found["proposal"].detail),
                         ("todo", "Laatst gedeeld op 15-09-2026 (vorig kwartaal)"))
        self.assertEqual(found["approval"].state, "blocked")
        self.assertEqual((body.next.phase, body.next.step), ("plannen", "proposal"))

    def test_uitvoeren_ongoing(self):
        body = build_phases(self.all_done(seo_geo_scan=None, briefs=Tally(), blogs=Tally(), changes=Tally()))
        states = self.phase_states(body)
        self.assertEqual((states["nulmeting"], states["uitvoeren"]), ("current", "ongoing"))
        uitvoeren = next(p for p in body.phases if p.key == "uitvoeren")
        self.assertEqual((uitvoeren.done_count, uitvoeren.total), (1, 4))

    def test_report_detail(self):
        body = build_phases(self.all_done())
        report = next(s for p in body.phases for s in p.steps if s.key == "report")
        self.assertEqual(report.detail, "november: nog niet gemaakt")

    def test_format_date_reused(self):
        self.assertIs(phases.format_date, keyword_steps.format_date)

    @staticmethod
    def phase_states(body):
        return {p.key: p.state for p in body.phases}


if __name__ == "__main__":
    unittest.main()
