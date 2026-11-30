"""De taak van Zoekwoorden › Zoekwoordonderzoek (features/keywords/worker/research.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. Ahrefs (matching-terms, posities,
DR, cijfers), Search Console en Claude (`research_ai.group_research`) zijn nep; het samenvoegen,
de terugval en de rekenregels zijn echt. Geen netwerk. De taak draait direct via `.run(...)`.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import (
    Base,
    CustomerCompetitorOverview as Scan,
    CustomerKeywordGap as Gap,
    CustomerKeywordOpportunities as Opportunities,
    CustomerKeywordResearch as Row,
    CustomerWebsite,
)
from app.features.keywords import research_mappers
from app.features.keywords.gap_schemas import GapKeyword, GapSnapshot
from app.features.keywords.opportunity_schemas import OpportunityItem, OpportunitySnapshot, Variant
from app.features.keywords.research_schemas import ResearchGroup, ResearchSnapshot
from app.features.keywords.schemas import Heatmap, Snapshot, SnapshotCompetitor, SourceInfo, Sources, Summary
from app.features.keywords.services import research_collect
from app.features.keywords.services.research_ai import Grouping
from app.features.keywords.worker import research as worker
from app.services.ahrefs.client import AhrefsResult, AhrefsServiceError
from app.services.anthropic.client import AnthropicServiceError

USER = "user-1"
GAP_DONE = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
OPP_DONE = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
USAGE = {"input_tokens": 1000, "output_tokens": 100}

GAP = GapSnapshot(customer_domain="klant.nl", competitors=["a.nl", "b.nl"], keywords=[
    GapKeyword(keyword="dakkapel plaatsen", volume=900, kd=30, intents=["commercial"],
               positions={"a.nl": 3, "b.nl": None}, own_position=33),
]).model_dump(mode="json")
OPPORTUNITIES = OpportunitySnapshot(customer_domain="klant.nl", opportunities=[
    OpportunityItem(key="dak lekt", keyword="dak lekt", type="quick_win", position=14, url="https://klant.nl/lek",
                    volume=500, kd=12, parent_topic="daklekkage", variants=[Variant(keyword="lekkend dak", volume=90)]),
]).model_dump(mode="json")
GSC_ROWS = [
    {"keys": ["dakgoot reparatie", "https://klant.nl/goot"], "impressions": 300.0, "position": 9.0},
    {"keys": ["klant bv", "https://klant.nl/"], "impressions": 100.0, "position": 1.0},
    {"keys": ["dak lekt", "https://klant.nl/lek"], "impressions": 80.0, "position": 15.0},
]
SEEDS = {
    "Dakgoten": [{"keyword": "dakgoten", "volume": 1000, "difficulty": 10, "intents": {"commercial": True},
                  "parent_topic": "dakgoot"},
                 {"keyword": "dakgoot vervangen", "volume": 400, "difficulty": 15, "intents": {"commercial": True},
                  "parent_topic": "dakgoot"}],
    "Dakgoten Utrecht": [{"keyword": "dakgoten utrecht", "volume": 50, "difficulty": 5, "intents": {"local": True},
                          "parent_topic": "dakgoten utrecht"}],
}
POSITIONS = {
    "klant.nl": {"dakgoten": (18, "https://klant.nl/dakgoten"), "dakgoot reparatie": (11, "https://klant.nl/goot")},
    "a.nl": {"dakgoten": (2, None)},
    "b.nl": {"dakgoten": (1, None), "dak lekt": (4, None)},
}
FACTS = {"dakgoot reparatie": {"volume": 200, "difficulty": 15, "intents": {"commercial": True}}}


def fake_matching(keywords, *, country, limit):
    rows = SEEDS.get(keywords[0], [])
    return AhrefsResult(rows=rows, units=480 if limit == 15 else 160)


def fake_top10(domain, *, country, limit, keywords=None, max_position=10, fields=None):
    wanted = {k.casefold() for k in keywords or []}
    rows = []
    for keyword, (position, url) in POSITIONS.get(domain, {}).items():
        if keyword in wanted and (max_position is None or position <= max_position):
            row = {"keyword": keyword, "best_position": position}
            if fields and "best_position_url" in fields:
                row["best_position_url"] = url
            rows.append(row)
    return AhrefsResult(rows=rows, units=60 if domain == "klant.nl" else 50)


def fake_overview(keywords, *, country):
    rows = [{"keyword": k, **FACTS[k]} for k in keywords if k in FACTS]
    return AhrefsResult(rows=rows, units=50)


def fake_group(keywords, *, services, company_type, service_area):
    groups = [ResearchGroup(id="g1", name="Dakgoten", intent="commercieel", service="Dakgoten"),
              ResearchGroup(id="g2", name="Daklekkage", intent="commercieel"),
              ResearchGroup(id="g3", name="Dakkapel", intent="commercieel")]
    assignment = {}
    for item in keywords:
        if "goot" in item.key or "goten" in item.key:
            assignment[item.key] = "g1"
        elif item.key == "dak lekt":
            assignment[item.key] = "g2"
        elif "dakkapel" in item.key:
            assignment[item.key] = "g3"
        # "lekkend dak" laat Claude liggen: gaat via het parent topic naar g2.
    return Grouping(groups=groups, assignment=assignment), USAGE, "claude-sonnet-5-5"


def scan_data():
    ok = SourceInfo(state="ok")
    return Snapshot(
        sources=Sources(ahrefs=ok, prt=ok, claude=ok, profile=ok),
        competitors=[SnapshotCompetitor(domain=d, origin="ahrefs", in_top5=True) for d in ("a.nl", "b.nl")],
        heatmap=Heatmap(state="ok"), summary=Summary(state="skipped"),
    ).model_dump(mode="json")


class _Base(unittest.TestCase):
    max_units = 6000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(worker, "SessionLocal", self.Session)
        self.set_units(self.max_units)
        self._patch(research_mappers.ahrefs, "is_configured", Mock(return_value=True))
        self.claude = self._patch(worker.claude, "is_configured", Mock(return_value=True))
        self.statuses: list[str] = []
        ahrefs = research_collect.ahrefs
        self.matching = self._patch(ahrefs, "matching_terms", Mock(side_effect=self._seen(fake_matching)))
        self.top10 = self._patch(ahrefs, "top10_keywords", Mock(side_effect=self._seen(fake_top10)))
        self.overview = self._patch(ahrefs, "keywords_overview", Mock(side_effect=fake_overview))
        self.domain = self._patch(ahrefs, "domain_overview",
                                  Mock(return_value=AhrefsResult(data={"domain_rating": 27}, units=50)))
        self.gsc_configured = self._patch(research_collect.gsc, "is_configured", Mock(return_value=True))
        self.sites = self._patch(research_collect.gsc_sites, "cached_sites",
                                 Mock(return_value=[{"site_url": "sc-domain:klant.nl", "permission": "siteOwner"}]))
        self.gsc = self._patch(research_collect.gsc, "search_analytics_all", Mock(return_value=(GSC_ROWS, False)))
        self.group = self._patch(worker.research_ai, "group_research", Mock(side_effect=self._seen(fake_group)))

        self.customer_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://www.klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=now, updated_at=now,
                                   profile={"company_type": "Dakdekker", "service_area": "Utrecht",
                                            "services": [{"name": "Dakgoten"}]}))
            db.add(Scan(customer_website_id=self.customer_id, status="completed", target="klant.nl", country="nl",
                        data=scan_data(), created_by=USER, created_at=now, updated_at=now, completed_at=now))
            db.add(Gap(customer_website_id=self.customer_id, status="completed", data=GAP, created_by=USER,
                       created_at=now, updated_at=now, completed_at=GAP_DONE))
            db.add(Opportunities(customer_website_id=self.customer_id, status="completed", data=OPPORTUNITIES,
                                 created_by=USER, created_at=now, updated_at=now, completed_at=OPP_DONE))
            db.commit()

    def set_units(self, units):
        self._patch(worker, "settings", SimpleNamespace(ahrefs_research_max_units=units))

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def _seen(self, func):
        def wrapper(*args, **kwargs):
            self.statuses.append(self.get().status)
            return func(*args, **kwargs)
        return wrapper

    def add_row(self, status="pending", **fields):
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(Row(customer_website_id=self.customer_id, status=status, created_by=USER, created_at=now,
                       updated_at=now, **fields))
            db.commit()

    def get(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def run_task(self):
        self.assertEqual(worker.run_keyword_research_task.run(self.customer_id), self.customer_id)
        return self.get()

    def snapshot(self, row):
        return ResearchSnapshot.model_validate(row.data)


class RunTest(_Base):
    def test_successful_run(self):
        self.add_row(edits={"groups": {"oud": {"included": False}}})
        row = self.run_task()

        self.assertEqual((row.status, row.error_message, row.edits), ("completed", None, None))
        self.assertIsNotNone(row.started_at)
        self.assertIsNotNone(row.completed_at)
        self.assertEqual(row.source_gap_completed_at.replace(tzinfo=timezone.utc), GAP_DONE)
        self.assertEqual(row.source_opportunities_completed_at.replace(tzinfo=timezone.utc), OPP_DONE)
        # Diensten 480 + 160, DR 50, klant 60, twee concurrenten 50, cijfers 50.
        self.assertEqual(row.ahrefs_units, 480 + 160 + 50 + 60 + 50 + 50 + 50)
        self.assertEqual(row.ai_usage["calls"], 1)
        self.assertEqual(sorted(set(self.statuses)), ["collecting", "enriching", "grouping"])
        self.assertEqual(self.statuses[0], "collecting")
        self.assertEqual(self.statuses[-1], "grouping")

        snapshot = self.snapshot(row)
        self.assertEqual((snapshot.customer_domain, snapshot.customer_dr, snapshot.competitors),
                         ("klant.nl", 27, ["a.nl", "b.nl"]))
        self.assertEqual((snapshot.sources_used, snapshot.gsc_available, snapshot.has_profile_services),
                         (["gap", "opportunity", "gsc", "seed"], True, True))
        self.assertEqual(snapshot.warnings, [])
        self.assertEqual([g.id for g in snapshot.groups], ["g1", "g2", "g3", "merk"])
        self.assertEqual(snapshot.groups[-1].name, "Merk Klant BV")

        by_key = {k.key: k for k in snapshot.keywords}
        self.assertEqual({k: v.group_id for k, v in by_key.items()}, {
            "dakgoten": "g1", "dakgoot vervangen": "g1", "dakgoten utrecht": "g1", "dakgoot reparatie": "g1",
            "dak lekt": "g2", "lekkend dak": "g2", "dakkapel plaatsen": "g3", "klant bv": "merk",
        })
        reparatie = by_key["dakgoot reparatie"]  # uit Search Console, aangevuld door Ahrefs
        self.assertEqual((reparatie.position, reparatie.url, reparatie.volume, reparatie.kd, reparatie.intents,
                          reparatie.sources), (11, "https://klant.nl/goot", 200, 15, ["commercial"], ["gsc"]))
        goten = by_key["dakgoten"]
        self.assertEqual((goten.position, goten.url, goten.best_competitor.domain, goten.best_competitor.position),
                         (18, "https://klant.nl/dakgoten", "b.nl", 1))
        lekt = by_key["dak lekt"]  # kansenpositie gaat voor Search Console
        self.assertEqual((lekt.position, lekt.url, lekt.best_competitor.domain, lekt.sources),
                         (14, "https://klant.nl/lek", "b.nl", ["opportunity", "gsc"]))
        dakkapel = by_key["dakkapel plaatsen"]  # posities uit de content gap hergebruikt
        self.assertEqual((dakkapel.position, dakkapel.best_competitor.domain, dakkapel.best_competitor.position),
                         (33, "a.nl", 3))
        self.assertEqual(by_key["klant bv"].position, 1)

        # Claude kreeg geen merkzoektermen; de klant werd niet gevraagd naar wat al bekend was.
        self.assertNotIn("klant bv", [k.key for k in self.group.call_args.args[0]])
        customer_call = next(c for c in self.top10.call_args_list if c.args[0] == "klant.nl")
        self.assertEqual(sorted(customer_call.kwargs["keywords"]),
                         ["dakgoot reparatie", "dakgoot vervangen", "dakgoten", "dakgoten utrecht", "lekkend dak"])
        self.assertEqual(customer_call.kwargs["max_position"], 50)
        a_call = next(c for c in self.top10.call_args_list if c.args[0] == "a.nl")
        self.assertNotIn("dakkapel plaatsen", a_call.kwargs["keywords"])
        self.assertEqual(a_call.kwargs["max_position"], 10)
        self.assertEqual(self.overview.call_args.args[0], ["dakgoot reparatie"])
        self.assertEqual([c.args[0] for c in self.matching.call_args_list], [["Dakgoten"], ["Dakgoten Utrecht"]])

    def test_not_in_search_console_is_a_warning(self):
        self.sites.return_value = []
        self.add_row()
        row = self.run_task()
        snapshot = self.snapshot(row)
        self.assertEqual(row.status, "completed")
        self.assertFalse(snapshot.gsc_available)
        self.assertTrue(any("niet in Search Console" in w for w in snapshot.warnings))
        self.assertNotIn("merk", [g.id for g in snapshot.groups])
        self.assertNotIn("gsc", snapshot.sources_used)

    def test_without_claude_groups_on_parent_topic(self):
        self.claude.return_value = False
        self.add_row()
        row = self.run_task()
        snapshot = self.snapshot(row)
        self.group.assert_not_called()
        self.assertIn(worker.NO_CLAUDE_WARNING, snapshot.warnings)
        self.assertEqual(row.ai_usage["calls"], 0)
        names = {g.id: g.name for g in snapshot.groups}
        self.assertEqual(names["p1"], "Dakgoot")
        self.assertIn("merk", names)

    def test_claude_error_becomes_warning(self):
        self.group.side_effect = AnthropicServiceError("Timeout bij wachten op Claude.", code="timeout")
        self.add_row()
        row = self.run_task()
        snapshot = self.snapshot(row)
        self.assertEqual(row.status, "completed")
        self.assertIn(worker.GROUP_FAILED_WARNING.format(detail="Timeout bij wachten op Claude."), snapshot.warnings)
        self.assertTrue(all(g.id.startswith("p") or g.id in ("overig", "merk") for g in snapshot.groups))

    def test_without_services_warns_and_skips_seeds(self):
        with self.Session() as db:
            db.get(CustomerWebsite, self.customer_id).profile = {}
            db.commit()
        self.add_row()
        row = self.run_task()
        snapshot = self.snapshot(row)
        self.matching.assert_not_called()
        self.assertIn(worker.NO_SERVICES_WARNING, snapshot.warnings)
        self.assertFalse(snapshot.has_profile_services)
        self.assertNotIn("seed", snapshot.sources_used)

    def test_small_budget_skips_with_warnings(self):
        self.set_units(600)
        self.add_row()
        row = self.run_task()
        snapshot = self.snapshot(row)
        self.assertEqual(row.status, "completed")
        self.matching.assert_not_called()  # 480 past niet in de helft (300)
        self.assertTrue(any("zoekwoordideeën" in w for w in snapshot.warnings))
        self.assertLessEqual(row.ahrefs_units, 600)

    def test_no_keywords_fails(self):
        with self.Session() as db:
            db.query(Gap).delete()
            db.query(Opportunities).delete()
            db.commit()
        self.sites.return_value = []
        self.matching.side_effect = lambda *a, **k: AhrefsResult(rows=[], units=50)
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("failed", worker.NO_KEYWORDS_MESSAGE))
        self.assertIsNone(row.data)

    def test_fatal_ahrefs_error_fails_and_keeps_previous_result(self):
        self.matching.side_effect = AhrefsServiceError("Ahrefs weigert de API-key.", code="unauthorized")
        self.add_row(data={"customer_domain": "klant.nl"})
        row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertIn("Ahrefs weigert de API-key.", row.error_message)
        self.assertEqual(row.data, {"customer_domain": "klant.nl"})

    def test_blocked_fails(self):
        research_mappers.ahrefs.is_configured.return_value = False
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_message, research_mappers.BLOCKED_MESSAGES["ahrefs_not_configured"])

    def test_not_pending_does_nothing(self):
        self.add_row(status="completed")
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.matching.assert_not_called()


if __name__ == "__main__":
    unittest.main()
