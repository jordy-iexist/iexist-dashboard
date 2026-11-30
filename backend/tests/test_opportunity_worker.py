"""De taak van Zoekwoorden › Zoekwoordkansen (features/keywords/worker/opportunities.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. Ahrefs, ProRankTracker en Claude
(`ai.group_keywords`, `ai.assign_keywords`) zijn nep; de rekenregels zijn echt. Geen netwerk.
De taak draait direct via `.run(...)`.
"""
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import (
    Base,
    CustomerKeywordGap as Gap,
    CustomerKeywordOpportunities as Row,
    CustomerWebsite,
)
from app.features.keywords import opportunity_mappers
from app.features.keywords.gap_schemas import GapKeyword, GapSnapshot
from app.features.keywords.opportunity_schemas import OpportunitySnapshot
from app.features.keywords.schemas import TopicAssignment
from app.features.keywords.services import opportunity_collect
from app.features.keywords.worker import opportunities as worker
from app.services.ahrefs.client import AhrefsResult, AhrefsServiceError

USER = "user-1"
GAP_DONE = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
WEIGHTS = {"traffic": 20, "feasibility": 40, "value": 40}
USAGE = {"input_tokens": 1000, "output_tokens": 100}

GAP = GapSnapshot(customer_domain="klant.nl", competitors=["a.nl", "b.nl"], found=3, keywords=[
    GapKeyword(keyword="dakkapel plaatsen", volume=900, kd=30),
    GapKeyword(keyword="lekkend dak", volume=200, kd=10),
    GapKeyword(keyword="zinkwerk", volume=100, kd=15, own_position=33),
]).model_dump(mode="json")

RANKED = [
    {"keyword": "dak lekt", "best_position": 14, "best_position_diff": 1, "best_position_url": "https://klant.nl/a",
     "volume": 500, "keyword_difficulty": 20},
    {"keyword": "dakgoot", "best_position": 30, "best_position_diff": None, "best_position_url": "https://klant.nl/g",
     "volume": 300, "keyword_difficulty": 25},
    {"keyword": "dakdekker", "best_position": 8, "best_position_diff": 1, "best_position_url": "https://klant.nl/",
     "volume": 2000, "keyword_difficulty": 40},  # positie 8 zonder verlies: geen kans
]
PRT = [
    {"name": "dak lekt", "rank": "16", "monthagorank": "15", "matchedurl": "https://klant.nl/prt",
     "localmonthlysearches": "480", "term_type": "organic", "is_ai_term": "0"},
    {"name": "dakgoot reparatie", "rank": "19", "monthagorank": "8", "matchedurl": "https://klant.nl/g2",
     "localmonthlysearches": "250", "term_type": "organic", "is_ai_term": "0"},
]
FACTS = {
    "dak lekt": ("daklekkage", 1200, 180),
    "lekkend dak": ("daklekkage", 900, 120),
    "dakgoot": ("dakgoot", 800, 250),
    "dakgoot reparatie": ("dakgoot reparatie", 100, 300),
    "dakkapel plaatsen": ("dakkapel", 3000, 400),
    "zinkwerk": ("zinkwerk", 150, 90),
}


def fake_overview(keywords, *, country, fields):
    rows = []
    for keyword in keywords:
        parent, tp, cpc = FACTS[keyword]
        rows.append({"keyword": keyword, "volume": None, "difficulty": None, "cpc": cpc, "traffic_potential": tp,
                     "parent_topic": parent})
    return AhrefsResult(rows=rows, units=33 * len(keywords))


def fake_group(keywords, *, company_type, service_area):
    return [1 if "dakgoot" in k else 0 for k in keywords], USAGE, "claude-sonnet-5-5"


def fake_assign(keywords, topics, *, company_type, service_area):
    return TopicAssignment(services={"Daklekkage": ["dak lekt"], "Dakgoten": ["dakgoot"]}), USAGE, "claude-sonnet-5-5"


class _Base(unittest.TestCase):
    max_units = 5000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(worker, "SessionLocal", self.Session)
        self.set_units(self.max_units)
        self._patch(opportunity_collect, "settings", SimpleNamespace(ahrefs_usd_eur_rate=1.0))
        self._patch(opportunity_mappers.ahrefs, "is_configured", Mock(return_value=True))
        self.claude = self._patch(worker.claude, "is_configured", Mock(return_value=True))
        self.statuses: list[str] = []
        ahrefs = opportunity_collect.ahrefs
        self.organic = self._patch(ahrefs, "organic_keywords",
                                   Mock(side_effect=self._seen(lambda *a, **k: AhrefsResult(rows=RANKED, units=2400))))
        self.domain = self._patch(ahrefs, "domain_overview",
                                  Mock(return_value=AhrefsResult(data={"domain_rating": 27}, units=50)))
        self.overview = self._patch(ahrefs, "keywords_overview", Mock(side_effect=self._seen(fake_overview)))
        self.prt = self._patch(opportunity_collect.rankings, "organic_rows", Mock(return_value=("ok", PRT, None)))
        self.group = self._patch(worker.ai, "group_keywords", Mock(side_effect=self._seen(fake_group)))
        self.assign = self._patch(worker.ai, "assign_keywords", Mock(side_effect=fake_assign))

        self.customer_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://www.klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=now, updated_at=now,
                                   profile={"company_type": "Dakdekker", "service_area": "Utrecht",
                                            "services": [{"name": "Daklekkage"}, {"name": "Dakgoten"}]}))
            db.add(Gap(customer_website_id=self.customer_id, status="completed", data=GAP, created_by=USER,
                       created_at=now, updated_at=now, completed_at=GAP_DONE))
            db.commit()

    def set_units(self, units):
        self._patch(worker, "settings", SimpleNamespace(ahrefs_opportunities_max_units=units,
                                                        ahrefs_opportunities_keyword_limit=100))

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
        self.assertEqual(worker.run_keyword_opportunities_task.run(self.customer_id), self.customer_id)
        return self.get()


class RunTest(_Base):
    def test_successful_run(self):
        self.add_row(weights=WEIGHTS)
        row = self.run_task()

        self.assertEqual((row.status, row.error_message, row.target, row.country), ("completed", None, "klant.nl", "nl"))
        self.assertIsNotNone(row.started_at)
        self.assertIsNotNone(row.completed_at)
        self.assertEqual(row.weights, WEIGHTS)  # blijft staan
        self.assertEqual(row.source_gap_completed_at.replace(tzinfo=timezone.utc), GAP_DONE)
        self.assertEqual(row.ahrefs_units, 2400 + 50 + 33 * 6)
        self.assertEqual(row.ai_usage["calls"], 2)
        self.assertEqual(self.statuses, ["collecting", "enriching", "grouping"])
        self.organic.assert_called_once()
        self.assertEqual(self.organic.call_args.kwargs["limit"], 100)

        snapshot = OpportunitySnapshot.model_validate(row.data)
        self.assertEqual((snapshot.customer_domain, snapshot.customer_dr, snapshot.found), ("klant.nl", 27, 6))
        self.assertEqual((snapshot.has_profile_services, snapshot.gap_available, snapshot.warnings), (True, True, []))
        by_key = {o.key: o for o in snapshot.opportunities}
        self.assertEqual(set(by_key), {"dak lekt", "dakgoot", "dakkapel plaatsen", "zinkwerk"})

        lekt = by_key["dak lekt"]  # PRT leidend; samengevoegd met "lekkend dak" op parent topic
        self.assertEqual((lekt.type, lekt.position, lekt.previous_position, lekt.url),
                         ("quick_win", 16, 15, "https://klant.nl/prt"))
        self.assertEqual((lekt.merged_by, [v.keyword for v in lekt.variants]), ("parent_topic", ["lekkend dak"]))
        self.assertEqual((lekt.service, lekt.cpc_eur, lekt.traffic_potential, lekt.sources),
                         ("Daklekkage", 1.8, 1200, ["gap", "ahrefs", "prt"]))

        goot = by_key["dakgoot"]  # Claude voegde "dakgoot reparatie" (verloren) erbij
        self.assertEqual((goot.type, goot.merged_by, [v.keyword for v in goot.variants], goot.service),
                         ("improve", "ai", ["dakgoot reparatie"], "Dakgoten"))
        self.assertEqual(goot.sources, ["ahrefs", "prt"])

        self.assertEqual((by_key["dakkapel plaatsen"].type, by_key["dakkapel plaatsen"].service), ("new_page", None))
        self.assertEqual((by_key["zinkwerk"].type, by_key["zinkwerk"].position), ("improve", 33))

        # Claude kreeg alleen de losse zoekwoorden, de diensten de hoofdkansen.
        self.assertEqual(sorted(self.group.call_args.args[0]),
                         ["dakgoot", "dakgoot reparatie", "dakkapel plaatsen", "zinkwerk"])
        self.assertEqual(self.assign.call_args.args[1], ["Daklekkage", "Dakgoten"])
        self.assertEqual(sorted(self.assign.call_args.args[0]), sorted(by_key[k].keyword for k in by_key))

    def test_without_gap_warns_and_continues(self):
        with self.Session() as db:
            db.query(Gap).delete()
            db.commit()
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.source_gap_completed_at), ("completed", None))
        snapshot = OpportunitySnapshot.model_validate(row.data)
        self.assertFalse(snapshot.gap_available)
        self.assertIn(worker.NO_GAP_WARNING, snapshot.warnings)
        self.assertNotIn("new_page", {o.type for o in snapshot.opportunities})

    def test_without_claude_only_parent_topic(self):
        self.claude.return_value = False
        self.add_row()
        row = self.run_task()
        snapshot = OpportunitySnapshot.model_validate(row.data)
        self.assertIn(worker.NO_CLAUDE_WARNING, snapshot.warnings)
        self.group.assert_not_called()
        self.assign.assert_not_called()
        self.assertEqual({o.merged_by for o in snapshot.opportunities}, {"parent_topic", None})
        self.assertTrue(all(o.service is None for o in snapshot.opportunities))
        self.assertEqual(row.ai_usage["calls"], 0)

    def test_claude_error_becomes_warning(self):
        from app.services.anthropic.client import AnthropicServiceError
        self.group.side_effect = AnthropicServiceError("Claude is overbelast.", code="overloaded")
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        snapshot = OpportunitySnapshot.model_validate(row.data)
        self.assertIn(worker.GROUP_FAILED_WARNING.format(detail="Claude is overbelast."), snapshot.warnings)
        self.assertEqual(len(snapshot.opportunities), 5)  # dakgoot en dakgoot reparatie los

    def test_budget_cuts_candidates(self):
        # 2400 (posities) + 50 (DR) = 2450; daarna past nog 66 = twee zoekwoorden.
        self.set_units(2450 + 66)
        self.add_row()
        row = self.run_task()
        snapshot = OpportunitySnapshot.model_validate(row.data)
        self.assertEqual(sorted(o.key for o in snapshot.opportunities), ["dak lekt", "dakkapel plaatsen"])
        self.assertIn(worker.CUT_WARNING.format(left=4, total=6), snapshot.warnings)
        self.assertEqual(snapshot.found, 6)
        self.assertLessEqual(row.ahrefs_units, 2450 + 66)

    def test_prt_not_tracked_warns(self):
        self.prt.return_value = ("not_tracked", [], "niet gevolgd")
        self.add_row()
        snapshot = OpportunitySnapshot.model_validate(self.run_task().data)
        self.assertIn(worker.PRT_NOT_TRACKED_WARNING, snapshot.warnings)
        self.assertNotIn("dakgoot reparatie", {o.key for o in snapshot.opportunities})

    def test_ahrefs_error_fails_and_keeps_previous_result(self):
        previous = OpportunitySnapshot(customer_domain="klant.nl", found=3).model_dump(mode="json")
        done = datetime(2026, 11, 1, tzinfo=timezone.utc)
        self.add_row(data=previous, ahrefs_units=1234, completed_at=done, source_gap_completed_at=done,
                     weights=WEIGHTS)
        self.organic.side_effect = AhrefsServiceError("Ahrefs staat deze aanvraag niet toe: units op", code="forbidden")

        row = self.run_task()

        self.assertEqual(row.status, "failed")
        self.assertIn("units op", row.error_message)
        self.assertEqual((row.data, row.ahrefs_units, row.weights), (previous, 1234, WEIGHTS))
        self.assertEqual(row.completed_at.replace(tzinfo=timezone.utc), done)
        self.assertEqual(row.source_gap_completed_at.replace(tzinfo=timezone.utc), done)

    def test_unexpected_error_fails_and_keeps_previous_result(self):
        previous = OpportunitySnapshot(customer_domain="klant.nl", found=3).model_dump(mode="json")
        self.add_row(data=previous)
        self.overview.side_effect = RuntimeError("stuk")
        row = self.run_task()
        self.assertEqual((row.status, row.data), ("failed", previous))
        self.assertIn("RuntimeError", row.error_message)

    def test_blocked_at_start_fails(self):
        self._patch(opportunity_mappers.ahrefs, "is_configured", Mock(return_value=False))
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.error_message),
                         ("failed", opportunity_mappers.BLOCKED_MESSAGES["ahrefs_not_configured"]))
        self.organic.assert_not_called()

    def test_second_delivery_does_nothing(self):
        self.add_row(status="completed", completed_at=GAP_DONE - timedelta(days=1))
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.organic.assert_not_called()


if __name__ == "__main__":
    unittest.main()
