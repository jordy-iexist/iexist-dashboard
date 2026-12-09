"""AI-zichtbaarheid in het maandrapport (features/monthly_report/services/ai_section.py) en de
tegel "Genoemd door AI" in `collect`.

In-memory SQLite. Alleen opgeslagen gegevens (`customer_ai_visibility`); ProRankTracker
(`prt_enrich.collect`, `rankings.organic_rows`) en Search Console zijn vervangen.
"""
import unittest
import uuid
from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, CustomerAiVisibility, CustomerWebsite
from app.features.customers import rankings
from app.features.launch_checklist.services import prt_enrich
from app.features.monthly_report.schemas import ReportData
from app.features.monthly_report.services import ai_section as a
from app.features.monthly_report.services import collect as c
from app.services.search_console import client as gsc

USER = "user-1"
MONTH = "2026-11"
UTC = timezone.utc


def _now():
    return datetime.now(UTC)


def run(fetched_at, mentioned, total, *, cited=0, platforms=None, sov=None):
    entry = {"date": fetched_at[:10], "fetched_at": fetched_at, "prompts": 10, "mentioned": mentioned,
             "cited": cited, "total": total, "share_of_voice": 5.0, "avg_position": 1.0,
             "platforms": platforms or {}}
    if sov is not None:
        entry["sov"] = sov
    return entry


HISTORY = {
    "runs": [
        run("2026-10-10T06:00:00+00:00", 3, 50),
        run("2026-10-28T06:00:00+00:00", 9, 58),
        run("2026-11-12T06:00:00+00:00", 10, 60),
        run("2026-11-27T06:00:00+00:00", 11, 60, cited=4,
            platforms={"chatgpt": {"mentioned": 5, "cited": 2, "total": 10},
                       "aio": {"mentioned": 1, "cited": 0, "total": 10},
                       "gemini": {"mentioned": 0, "cited": 0, "total": 0}},
            sov={"concurrent.nl": 20.0, "klant.nl": 12.5, "groot.nl": 31.0, "klein.nl": 2.0}),
        run("2026-12-02T06:00:00+00:00", 20, 60),
    ],
    "daily": [
        {"date": "2026-10-01", "value": 10.0},
        {"date": "2026-10-02", "value": 20.0},
        {"date": "2026-11-02", "value": 30.0},
        {"date": "2026-11-03", "value": 40.0},
        {"date": "2026-11-30", "value": 50.0},
        {"date": "2026-12-01", "value": 90.0},
    ],
}
DATA = {
    "state": "ok", "own_domain": "klant.nl",
    "prompts": [
        {"prompt": "beste seo bureau", "platforms": [
            {"key": "chatgpt", "tracked": True, "mentioned": True},
            {"key": "aio", "tracked": True, "mentioned": False},
            {"key": "gemini", "tracked": False, "mentioned": False}]},
        {"prompt": "niet gevolgd", "platforms": [{"key": "chatgpt", "tracked": False, "mentioned": False}]},
    ],
}


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        self.customer = CustomerWebsite(id=str(uuid.uuid4()), name="Klant", base_url="https://www.klant.nl/",
                                        domain="klant.nl", created_by=USER, created_at=_now(), updated_at=_now())
        self.db.add(self.customer)
        self.db.commit()

    def record(self, history=HISTORY, data=DATA, completed_at=datetime(2026, 11, 27, 6, 5, tzinfo=UTC)):
        self.db.add(CustomerAiVisibility(customer_website_id=self.customer.id, status="completed", data=data,
                                         history=history, completed_at=completed_at, created_by=USER,
                                         created_at=_now(), updated_at=_now()))
        self.db.commit()


class SectionTest(_Base):
    def test_from_history(self):
        self.record()
        section = a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9))
        self.assertEqual(section.state, "ok")
        self.assertEqual(section.measured_at, datetime(2026, 11, 27, 6, tzinfo=UTC))
        self.assertEqual(section.previous_measured_at, datetime(2026, 10, 28, 6, tzinfo=UTC))
        self.assertEqual((section.mentioned, section.cited, section.total, section.mentioned_previous,
                          section.total_previous), (11, 4, 60, 9, 58))
        self.assertEqual([(p.key, p.label, p.mentioned, p.cited, p.total) for p in section.platforms],
                         [("aio", "AI Overviews", 1, 0, 10), ("chatgpt", "ChatGPT", 5, 2, 10)])
        self.assertEqual([(s.domain, s.value, s.own) for s in section.share_of_voice],
                         [("klant.nl", 12.5, True), ("groot.nl", 31.0, False), ("concurrent.nl", 20.0, False)])
        self.assertEqual([(p.prompt, p.mentioned_on, p.platforms_total) for p in section.prompts],
                         [("beste seo bureau", ["ChatGPT"], 2)])

    def test_weekly_previous_and_this_month(self):
        self.record()
        weeks = a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9)).weekly
        # 28 september (maandag) t/m de week van 30 november; alleen dagen in okt–nov tellen.
        self.assertEqual(weeks[0].week_start, "2026-09-28")
        self.assertEqual((weeks[0].value, weeks[0].in_month), (15.0, False))
        self.assertEqual(weeks[-1].week_start, "2026-11-30")
        self.assertEqual((weeks[-1].value, weeks[-1].in_month), (50.0, True))
        nov2 = next(w for w in weeks if w.week_start == "2026-11-02")
        self.assertEqual((nov2.value, nov2.in_month), (35.0, True))
        oct26 = next(w for w in weeks if w.week_start == "2026-10-26")
        self.assertEqual((oct26.value, oct26.in_month), (None, False))
        self.assertEqual(len(weeks), 10)

    def test_running_month_stops_at_today(self):
        self.record()
        weeks = a.ai_section(self.db, self.customer, MONTH, date(2026, 11, 10)).weekly
        self.assertEqual(weeks[-1].week_start, "2026-11-09")

    def test_prompts_only_when_last_measurement_in_or_just_after_month(self):
        self.record(completed_at=datetime(2026, 12, 7, 12, tzinfo=UTC))
        self.assertEqual(len(a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9)).prompts), 1)
        self.db.query(CustomerAiVisibility).update({"completed_at": datetime(2026, 12, 9, tzinfo=UTC)})
        self.db.commit()
        self.assertEqual(a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9)).prompts, [])

    def test_states_without_measurement(self):
        section = a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9))
        self.assertEqual((section.state, section.message), ("no_data", a.MESSAGES["never"]))
        self.record(history={"runs": [run("2026-10-10T06:00:00+00:00", 1, 5)], "daily": []})
        section = a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9))
        self.assertEqual((section.state, section.message), ("no_data", a.MESSAGES["not_in_month"]))
        self.db.query(CustomerAiVisibility).update({"history": None, "data": {"state": "not_tracked"}})
        self.db.commit()
        self.assertEqual(a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9)).state, "not_tracked")

    def test_old_history_list_without_sov(self):
        self.record(history=[run("2026-11-12T06:00:00+00:00", 2, 6)])
        section = a.ai_section(self.db, self.customer, MONTH, date(2026, 12, 9))
        self.assertEqual((section.state, section.mentioned, section.mentioned_previous), ("ok", 2, None))
        self.assertEqual([(s.domain, s.value) for s in section.share_of_voice], [("klant.nl", 5.0)])
        self.assertEqual(section.weekly[0].value, None)


class TileTest(_Base):
    def setUp(self):
        super().setUp()
        for target, name, value in (
            (gsc, "is_configured", Mock(return_value=False)),
            (rankings, "organic_rows", Mock(return_value=("not_tracked", [], None))),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.prt = Mock(return_value={"state": "ok", "fetched_at": "2026-11-25T08:00:00+00:00",
                                      "totals": {"prompts": 2},
                                      "prompts": [{"prompt_id": 1, "mentions": 1}, {"prompt_id": 2, "mentions": 0}]})
        patcher = patch.object(prt_enrich, "collect", self.prt)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_tile_from_history_without_prt_call(self):
        self.record()
        data = c.collect(self.db, self.customer, MONTH, today=date(2026, 11, 28))
        tile = data.metrics.ai_mentions
        self.assertEqual((tile.state, tile.value, tile.previous, tile.delta, tile.total, tile.total_label),
                         ("ok", 11, 9, 2, 60, "antwoorden"))
        self.assertEqual(tile.captured_at, datetime(2026, 11, 27, 6, tzinfo=UTC))
        self.prt.assert_not_called()
        # Ook buiten het venster van 7 dagen.
        data = c.collect(self.db, self.customer, MONTH, today=date(2026, 12, 20))
        self.assertEqual((data.metrics.ai_mentions.state, data.metrics.ai_mentions.value), ("ok", 11))
        ReportData.model_validate(data.model_dump(mode="json"))

    def test_fallback_to_prt_inside_window_only(self):
        data = c.collect(self.db, self.customer, MONTH, today=date(2026, 11, 28))
        tile = data.metrics.ai_mentions
        self.assertEqual((tile.state, tile.value, tile.total, tile.total_label), ("ok", 1, 2, "vragen"))
        self.assertEqual(data.ai.state, "no_data")
        data = c.collect(self.db, self.customer, MONTH, today=date(2026, 12, 20))
        self.assertEqual(data.metrics.ai_mentions.state, "out_of_window")
        self.assertEqual(self.prt.call_count, 1)

    def test_fallback_ignores_previous_month_in_other_unit(self):
        previous = ReportData.model_validate({
            "month": "2026-10", "collected_at": "2026-10-31T10:00:00+00:00",
            "metrics": {"clicks": {"state": "ok", "value": 1}, "top10": {"state": "ok", "value": 1},
                        "leads": {"state": "not_connected"},
                        "ai_mentions": {"state": "ok", "value": 30, "total": 60, "total_label": "antwoorden"}},
        })
        tile = c.ai_metric("https://klant.nl/", previous_month_data=previous)
        self.assertEqual((tile.value, tile.previous), (1, None))

    def test_regenerate_keeps_earlier_ok_section(self):
        self.record()
        first = c.collect(self.db, self.customer, MONTH, today=date(2026, 11, 28))
        self.db.query(CustomerAiVisibility).delete()
        self.db.commit()
        again = c.collect(self.db, self.customer, MONTH, today=date(2026, 12, 20), previous_data=first)
        self.assertEqual((again.ai.state, again.ai.mentioned, again.metrics.ai_mentions.value), ("ok", 11, 11))


if __name__ == "__main__":
    unittest.main()
