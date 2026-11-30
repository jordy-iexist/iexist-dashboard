"""De taak van Zoekwoorden › Themakaart (features/keywords/worker/theme_map.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. Ahrefs (`top10_keywords`) en Claude
(`theme_ai.group_themes`, `theme_ai.write_expansion_note`) zijn nep; de rekenregels zijn echt.
Geen netwerk. De taak draait direct via `.run(...)`.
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
    CustomerCompetitorOverview as Scan,
    CustomerKeywordThemeMap as Row,
    CustomerWebsite,
)
from app.features.keywords import gap_mappers
from app.features.keywords.schemas import Heatmap, Snapshot, SnapshotCompetitor, SourceInfo, Sources, Summary
from app.features.keywords.services import theme_ai, theme_collect
from app.features.keywords.theme_schemas import ThemeDef, ThemeGrouping, ThemeMapSnapshot
from app.features.keywords.worker import theme_map as worker
from app.services.ahrefs.client import THEME_KEYWORD_FIELDS, AhrefsResult, AhrefsServiceError
from app.services.anthropic.client import AnthropicServiceError

USER = "user-1"
CUSTOMER = "klant.nl"
TOP5 = ["a.nl", "b.nl", "c.nl", "d.nl", "e.nl"]
SCAN_DONE = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
USAGE = {"input_tokens": 1000, "output_tokens": 100}
UNITS = 2058  # 147 rijen × 14
SERVICES = ["Webdesign", "SEO"]


def rows_for(domain, theme, n):
    return [{"keyword": f"{theme} {domain} {i}", "best_position": 3,
             "best_position_url": f"https://{domain}/{theme}/{i % 6}", "sum_traffic": 100, "is_branded": False}
            for i in range(n)]


def ahrefs_rows(domain):
    brand = {"keyword": f"merk {domain}", "best_position": 1, "best_position_url": f"https://{domain}/",
             "sum_traffic": 5000, "is_branded": True}
    if domain == CUSTOMER:
        return rows_for(domain, "webdesign", 12) + rows_for(domain, "seo", 2) + [brand]
    return rows_for(domain, "webdesign", 12) + rows_for(domain, "seo", 12) + rows_for(domain, "logo", 12) + [brand]


def fake_group(keywords, *, services, company_type, service_area):
    themes = {"webdesign": ThemeDef(id="t1", name="Webdesign", service="Webdesign"),
              "seo": ThemeDef(id="t2", name="SEO", service="SEO"),
              "logo": ThemeDef(id="t3", name="Logo", service=None)}
    assignment = {k.key: themes[k.keyword.split()[0]].id for k in keywords if k.keyword.split()[0] in themes}
    return ThemeGrouping(themes=list(themes.values()), assignment=assignment), USAGE, "claude-sonnet-5-5"


def scan_snapshot(top5):
    ok = SourceInfo(state="ok")
    return Snapshot(sources=Sources(ahrefs=ok, prt=ok, claude=ok, profile=ok),
                    competitors=[SnapshotCompetitor(domain=d, origin="ahrefs", in_top5=True) for d in top5],
                    heatmap=Heatmap(state="ok"), summary=Summary(state="skipped")).model_dump(mode="json")


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(worker, "SessionLocal", self.Session)
        self.set_units(13500)
        self._patch(gap_mappers.ahrefs, "is_configured", Mock(return_value=True))
        self.claude = self._patch(worker.claude, "is_configured", Mock(return_value=True))
        self.statuses: list[str] = []
        self.failing: dict[str, AhrefsServiceError] = {}
        self.top10 = self._patch(theme_collect.ahrefs, "top10_keywords", Mock(side_effect=self._seen(self._fetch)))
        self.group = self._patch(theme_ai, "group_themes", Mock(side_effect=self._seen(fake_group)))
        self.note = self._patch(theme_ai, "write_expansion_note",
                                Mock(return_value=("Uitleg van Claude.", USAGE, "claude-sonnet-5-5")))

        self.customer_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://www.klant.nl/",
                                   domain=CUSTOMER, created_by=USER, created_at=now, updated_at=now,
                                   profile={"company_type": "Webbureau", "service_area": "Utrecht",
                                            "services": [{"name": name} for name in SERVICES]}))
            db.add(Scan(customer_website_id=self.customer_id, status="completed", target=CUSTOMER, country="nl",
                        data=scan_snapshot(TOP5), created_by=USER, created_at=now, updated_at=now,
                        completed_at=SCAN_DONE))
            db.commit()

    def _fetch(self, domain, **kwargs):
        if domain in self.failing:
            raise self.failing[domain]
        return AhrefsResult(rows=ahrefs_rows(domain), units=UNITS)

    def set_units(self, units):
        self._patch(worker, "settings", SimpleNamespace(ahrefs_theme_map_max_units=units))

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
        self.assertEqual(worker.run_keyword_theme_map_task.run(self.customer_id), self.customer_id)
        return self.get()

    def previous(self):
        return ThemeMapSnapshot(customer_domain=CUSTOMER, competitors=TOP5).model_dump(mode="json")


class RunTest(_Base):
    def test_successful_run(self):
        self.add_row()
        row = self.run_task()

        self.assertEqual((row.status, row.error_message, row.target, row.country), ("completed", None, CUSTOMER, "nl"))
        self.assertIsNotNone(row.started_at)
        self.assertIsNotNone(row.completed_at)
        self.assertEqual(row.source_scan_completed_at.replace(tzinfo=timezone.utc), SCAN_DONE)
        self.assertEqual(row.ahrefs_units, 6 * UNITS)
        self.assertEqual(row.ai_usage["calls"], 2)
        self.assertEqual(self.statuses, ["collecting"] * 6 + ["grouping"])
        self.assertEqual([c.args[0] for c in self.top10.call_args_list], [CUSTOMER, *TOP5])
        self.assertEqual(self.top10.call_args.kwargs,
                         {"country": "nl", "limit": 150, "max_position": None, "fields": THEME_KEYWORD_FIELDS})

        # Claude kreeg geen merkzoekwoorden, wel de diensten en het profiel.
        keywords = self.group.call_args.args[0]
        self.assertFalse(any(k.keyword.startswith("merk") for k in keywords))
        self.assertEqual(len(keywords), 14 + 5 * 36)
        self.assertEqual(self.group.call_args.kwargs,
                         {"services": SERVICES, "company_type": "Webbureau", "service_area": "Utrecht"})

        snapshot = ThemeMapSnapshot.model_validate(row.data)
        self.assertEqual((snapshot.customer_domain, snapshot.competitors, snapshot.has_profile_services),
                         (CUSTOMER, TOP5, True))
        self.assertEqual(snapshot.sample.model_dump(),
                         {"keywords_per_domain": 150, "branded_excluded": 6, "ai_used": True})
        self.assertEqual({d.theme_id: d.status for d in snapshot.details},
                         {"t1": "sterk", "t2": "gap", "t3": "geen_dienst"})
        self.assertEqual([e.theme_id for e in snapshot.expansion], ["t2", "t3"])
        self.assertEqual(snapshot.expansion_note, "Uitleg van Claude.")
        self.assertEqual(snapshot.distribution[0].total_traffic, 1400)  # zonder het merk

    def test_without_claude_services_as_themes(self):
        self.claude.return_value = False
        self.add_row()
        row = self.run_task()
        self.group.assert_not_called()
        self.note.assert_not_called()
        snapshot = ThemeMapSnapshot.model_validate(row.data)
        self.assertEqual([(t.name, t.service) for t in snapshot.themes], [("Webdesign", "Webdesign"), ("SEO", "SEO")])
        self.assertFalse(snapshot.sample.ai_used)
        self.assertEqual(row.ai_usage["calls"], 0)
        # Alles staat in het voorstel en heeft een dienst: niets uit te leggen.
        self.assertEqual([e.theme_id for e in snapshot.expansion], ["s2"])
        self.assertIsNone(snapshot.expansion_note)

    def test_claude_errors_fall_back(self):
        self.group.side_effect = AnthropicServiceError("Claude is overbelast.", code="overloaded")
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        snapshot = ThemeMapSnapshot.model_validate(row.data)
        self.assertFalse(snapshot.sample.ai_used)
        self.assertEqual([t.id for t in snapshot.themes], ["s1", "s2"])

    def test_note_error_uses_fixed_text(self):
        self.note.side_effect = AnthropicServiceError("Claude is overbelast.", code="overloaded")
        self.add_row()
        snapshot = ThemeMapSnapshot.model_validate(self.run_task().data)
        self.assertEqual(snapshot.expansion_note, theme_ai.NO_SERVICE_NOTE.format(names="Logo", verb="hoort"))
        self.assertTrue(snapshot.sample.ai_used)

    def test_competitor_error_skips_domain(self):
        self.failing["b.nl"] = AhrefsServiceError("Ahrefs-fout: kapot")
        self.add_row()
        row = self.run_task()
        snapshot = ThemeMapSnapshot.model_validate(row.data)
        self.assertEqual(snapshot.competitors, ["a.nl", "c.nl", "d.nl", "e.nl"])
        self.assertEqual(row.ahrefs_units, 5 * UNITS)

    def test_budget_limits_competitors(self):
        self.set_units(3 * 150 * 14)
        self.add_row()
        row = self.run_task()
        snapshot = ThemeMapSnapshot.model_validate(row.data)
        self.assertEqual(snapshot.competitors, ["a.nl", "b.nl"])
        self.assertLessEqual(row.ahrefs_units, 3 * 150 * 14)
        self.assertEqual(self.top10.call_count, 3)

    def test_customer_error_fails_and_keeps_previous(self):
        self.failing[CUSTOMER] = AhrefsServiceError("Ahrefs-fout: kapot")
        done = datetime(2026, 11, 1, tzinfo=timezone.utc)
        self.add_row(data=self.previous(), ahrefs_units=999, completed_at=done)
        row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertEqual(row.error_message, worker.CUSTOMER_FAILED_MESSAGE.format(
            detail="zoekwoorden van klant.nl (Ahrefs-fout: kapot)"))
        self.assertEqual((row.data, row.ahrefs_units), (self.previous(), 999))
        self.assertEqual(row.completed_at.replace(tzinfo=timezone.utc), done)

    def test_too_few_competitors_fails(self):
        for domain in TOP5[1:]:
            self.failing[domain] = AhrefsServiceError("Ahrefs-fout: kapot")
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertTrue(row.error_message.startswith("Van minder dan 2 concurrenten"))
        self.group.assert_not_called()

    def test_fatal_ahrefs_error_fails(self):
        self.failing["a.nl"] = AhrefsServiceError("Ahrefs staat deze aanvraag niet toe: units op", code="forbidden")
        self.add_row(data=self.previous())
        row = self.run_task()
        self.assertEqual((row.status, row.data), ("failed", self.previous()))
        self.assertIn("units op", row.error_message)

    def test_unexpected_error_fails(self):
        self.group.side_effect = RuntimeError("stuk")
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "failed")
        self.assertIn("RuntimeError", row.error_message)

    def test_blocked_at_start_fails(self):
        with self.Session() as db:
            db.query(Scan).delete()
            db.commit()
        self.add_row()
        row = self.run_task()
        self.assertEqual((row.status, row.error_message), ("failed", gap_mappers.BLOCKED_MESSAGES["no_scan"]))
        self.top10.assert_not_called()

    def test_second_delivery_does_nothing(self):
        self.add_row(status="completed", completed_at=SCAN_DONE - timedelta(days=1))
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        self.top10.assert_not_called()


if __name__ == "__main__":
    unittest.main()
