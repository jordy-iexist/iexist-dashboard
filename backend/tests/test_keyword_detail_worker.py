"""De taak van Zoekwoorden › Zoekwoorddetail (features/keywords/worker/keyword_detail.py).

SQLite in een tijdelijke map; `SessionLocal` is vervangen. Ahrefs (de client-functies), het
woorden tellen, de bekende posities en Claude (`parse_structured` van de eigen wrapper) zijn nep;
de rekenregels zijn echt. Geen netwerk en geen units. De taak draait direct via `.run(...)`.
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
    CustomerKeywordDetail as Row,
    CustomerKeywordOpportunities,
    CustomerWebsite,
    LaunchSitemapSnapshot,
)
from app.features.keywords.detail_schemas import KeywordDetailData, Metrics
from app.features.keywords.opportunity_schemas import OpportunityItem, OpportunitySnapshot
from app.features.keywords.services import detail_ai, detail_collect, opportunity_collect
from app.features.keywords.worker import keyword_detail as worker
from app.services.ahrefs.client import AhrefsResult, AhrefsServiceError
from app.services.anthropic.client import AnthropicResult, AnthropicServiceError
from tests.test_keyword_detail_compute import SERP_ROWS

USER = "user-1"
USAGE = {"input_tokens": 3000, "output_tokens": 500}


def overview_rows():
    history = [{"date": f"{2024 + (i + 10) // 12}-{(i + 10) % 12 + 1:02d}-01",
                "volume": 1000 if (i + 10) % 12 + 1 == 3 else 100 * (1 if i < 12 else 2)} for i in range(24)]
    return [{"keyword": "seo bureau", "volume": 1300, "difficulty": 45, "cpc": 300, "traffic_potential": 4000,
             "parent_topic": "seo bureau", "intents": {"commercial": True, "informational": True, "local": False},
             "serp_features": ["ai_overview", "paid_top"], "volume_monthly_history": history}]


SITEMAP = {
    "klant.nl/": {"url": "https://www.klant.nl/"},
    "klant.nl/seo": {"url": "https://www.klant.nl/seo/"},
    "klant.nl/seo-bureau-utrecht": {"url": "https://www.klant.nl/seo-bureau-utrecht/"},
    "klant.nl/contact": {"url": "https://www.klant.nl/contact/"},
    "klant.nl/logo.png": {"url": "https://www.klant.nl/logo.png"},
}


def advice(**fields):
    values = dict(
        intent_nuance="vergelijken van bureaus",
        geo_opportunity="De AI Overview citeert drie van de top 5; een heldere prijsuitleg geeft kans.",
        dr_verdict="haalbaar met 10 à 15 relevante links",
        advice=["→ Schrijf een dienstpagina van ±1.200 woorden.", "Beantwoord de PAA-vraag over kosten.",
                "Voeg reviews toe.", "Link vanaf de SEO-pagina.", "Voeg een FAQ toe.", "Zesde regel valt af."],
        internal_links=[detail_ai.LinkChoice(id="L2", title="SEO"), detail_ai.LinkChoice(id="L99", title="Nep"),
                        detail_ai.LinkChoice(id="L2", title="dubbel"),
                        detail_ai.LinkChoice(id="l1", title="SEO-bureau Utrecht")],
    )
    values.update(fields)
    return detail_ai.DetailAdvice(**values)


class _Base(unittest.TestCase):
    max_units = 1500

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = create_engine(f"sqlite:///{self.tmp.name}/test.db", connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self._patch(worker, "SessionLocal", self.Session)
        self._patch(worker, "settings", SimpleNamespace(
            ahrefs_keyword_detail_max_units=self.max_units, ahrefs_usd_eur_rate=1.0, ahrefs_country="nl"))

        ahrefs = detail_collect.ahrefs
        self.overview = self._patch(ahrefs, "keywords_overview",
                                    Mock(return_value=AhrefsResult(rows=overview_rows(), units=92)))
        self.serp = self._patch(ahrefs, "serp_overview", Mock(return_value=AhrefsResult(rows=SERP_ROWS, units=600)))
        self.domain = self._patch(opportunity_collect.ahrefs, "domain_overview",
                                  Mock(return_value=AhrefsResult(data={"domain_rating": 27}, units=50)))
        self.words = self._patch(worker.detail_collect, "count_words", Mock(return_value={
            "https://a.nl/gids": 1800, "https://b.nl/": 600, "https://d.nl/blog/x": 1200,
            "https://klant.nl/dienst": 400, "https://c.nl/x": None,
        }))
        self.known = self._patch(worker.proposal, "keyword_data",
                                 Mock(return_value=SimpleNamespace(by_key=lambda: {})))
        self.claude_ready = self._patch(worker.claude, "is_configured", Mock(return_value=True))
        self.parse = self._patch(detail_ai.claude, "parse_structured", Mock(
            return_value=AnthropicResult(parsed=advice(), usage=USAGE, model="claude-sonnet-5-5")))

        self.customer_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://www.klant.nl/",
                                   domain="klant.nl", tone_of_voice="Vriendelijk en direct.",
                                   profile={"company_type": "online marketingbureau",
                                            "services": [{"name": "SEO", "price": "vanaf € 750"}]},
                                   created_by=USER, created_at=now, updated_at=now))
            db.add(LaunchSitemapSnapshot(customer_website_id=self.customer_id, entries=SITEMAP, recent_changes=[],
                                         created_at=now, updated_at=now))
            db.commit()

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add_row(self, status="pending", **fields):
        row_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(Row(id=row_id, customer_website_id=self.customer_id, keyword="seo bureau",
                       keyword_key="seo bureau", country="nl", status=status, created_by=USER, created_at=now,
                       updated_at=now, **fields))
            db.commit()
        return row_id

    def run_task(self, row_id):
        worker.run_keyword_detail_task.run(row_id)
        with self.Session() as db:
            return db.get(Row, row_id)


class FullRunTest(_Base):
    def test_full_run(self):
        row = self.run_task(self.add_row())
        self.assertEqual((row.status, row.error), ("completed", None), row.error)
        self.assertIsNotNone(row.started_at)
        self.assertIsNotNone(row.completed_at)
        self.assertEqual(row.ahrefs_units, 92 + 600 + 50)
        self.assertEqual((row.ai_usage["calls"], row.ai_usage["output_tokens"]), (1, 500))

        data = KeywordDetailData.model_validate(row.data)
        m = data.metrics
        self.assertEqual((m.volume, m.kd, m.kd_label, m.cpc_eur), (1300, 45, "gemiddeld", 3.0))
        self.assertEqual((m.ads_top, m.cpc_label), (2, "enkele adverteerders"))
        self.assertEqual(m.volume_yoy_pct, 52.4)  # (1000 + 11 × 200) / (1000 + 11 × 100) − 1
        self.assertEqual(len(data.history), 24)
        self.assertEqual((data.history[0].month, data.history[-1].month), ("2024-11", "2026-10"))
        self.assertEqual((data.season.peak_months, data.season.publish_by_month), ([3], 1))
        self.assertEqual((data.intent.primary, data.intent.all, data.intent.nuance),
                         ("commercial", ["commercial", "informational"], "vergelijken van bureaus"))

        self.assertTrue(data.serp.ai_overview)
        self.assertEqual((data.serp.ai_overview_cites_top5, data.serp.own_cited), (3, True))
        self.assertEqual((data.serp.paa_questions, data.serp.local_pack), (["Wat kost het?"], True))

        self.assertEqual([r.domain for r in data.top10], ["a.nl", "b.nl", "c.nl", "klant.nl", "d.nl"])
        self.assertEqual([r.words for r in data.top10], [1800, 600, None, 400, 1200])
        self.assertEqual(data.top10[0].page_type, "gids")
        self.assertEqual((data.median.count, data.median.words, data.median.domain_rating), (3, 1200.0, 30.0))

        f = data.feasibility
        self.assertEqual((f.customer_dr, f.median_dr, f.dr_verdict), (27, 30.0, "haalbaar met 10 à 15 relevante links"))
        self.assertEqual((f.existing_page.url, f.existing_page.position), ("https://klant.nl/dienst", 4))
        # Alleen sitemap-URL's, zonder onbekende id's en dubbelen.
        self.assertEqual([(link.url, link.title) for link in f.internal_links], [
            ("https://www.klant.nl/seo/", "SEO"), ("https://www.klant.nl/seo-bureau-utrecht/", "SEO-bureau Utrecht")])
        self.assertEqual(len(data.ai.advice), 5)
        self.assertEqual(data.ai.advice[0], "Schrijf een dienstpagina van ±1.200 woorden.")
        self.assertIsNone(data.ai.error)
        self.assertEqual(data.warnings, [])

        # Aanroepen: de top 10 voor het tellen, en Claude met de sitemap-kandidaten en het profiel.
        self.assertEqual(self.words.call_args.args[0][0], "https://a.nl/gids")
        kwargs = self.parse.call_args.kwargs
        self.assertEqual(kwargs["output_model"], detail_ai.DetailAdvice)
        self.assertIn("L1: /seo-bureau-utrecht/", kwargs["prompt"])
        self.assertNotIn("logo.png", kwargs["prompt"])
        self.assertIn("Vriendelijk en direct.", kwargs["prompt"])
        self.assertIn("diensten: SEO", kwargs["prompt"])
        self.known.assert_not_called()  # de eigen pagina staat al in de SERP

    def test_dr_and_page_from_opportunities(self):
        snapshot = OpportunitySnapshot(customer_domain="klant.nl", customer_dr=33, opportunities=[
            OpportunityItem(key="seo bureau", keyword="seo bureau", type="quick_win", position=14,
                            url="https://www.klant.nl/seo/")])
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(CustomerKeywordOpportunities(customer_website_id=self.customer_id, status="completed",
                                                data=snapshot.model_dump(mode="json"), created_by=USER,
                                                created_at=now, updated_at=now))
            db.commit()
        self.serp.return_value = AhrefsResult(rows=[r for r in SERP_ROWS if "klant.nl" not in str(r.get("url"))],
                                              units=500)
        row = self.run_task(self.add_row())
        data = KeywordDetailData.model_validate(row.data)
        self.domain.assert_not_called()
        self.assertEqual(row.ahrefs_units, 92 + 500)
        self.assertEqual(data.feasibility.customer_dr, 33)
        self.assertEqual((data.feasibility.existing_page.url, data.feasibility.existing_page.position),
                         ("https://www.klant.nl/seo/", 14))
        self.known.assert_called_once()
        # De bestaande pagina is geen link-kandidaat.
        self.assertNotIn("/seo/\n", self.parse.call_args.kwargs["prompt"])

    def test_not_pending_does_nothing(self):
        row = self.run_task(self.add_row(status="completed"))
        self.assertEqual(row.status, "completed")
        self.overview.assert_not_called()


class ClaudeTest(_Base):
    def test_without_claude_key(self):
        self.claude_ready.return_value = False
        row = self.run_task(self.add_row())
        self.assertEqual(row.status, "completed")
        data = KeywordDetailData.model_validate(row.data)
        self.assertIn("niet geconfigureerd", data.ai.error)
        self.assertEqual((data.ai.advice, data.ai.geo_opportunity), ([], None))
        self.assertEqual((data.intent.nuance, data.feasibility.dr_verdict, data.feasibility.internal_links),
                         (None, None, []))
        self.assertEqual(data.metrics.volume, 1300)  # de Ahrefs-gegevens zijn er wel
        self.parse.assert_not_called()
        self.assertEqual(row.ai_usage["calls"], 0)

    def test_claude_error_keeps_ahrefs_data(self):
        self.parse.side_effect = AnthropicServiceError("Claude is overbelast.", code="overloaded")
        row = self.run_task(self.add_row())
        self.assertEqual(row.status, "completed")
        data = KeywordDetailData.model_validate(row.data)
        self.assertIn("Claude is overbelast.", data.ai.error)
        self.assertEqual(len(data.top10), 5)

    def test_unexpected_claude_error_keeps_ahrefs_data(self):
        self.parse.side_effect = ValueError("kapot")
        row = self.run_task(self.add_row())
        self.assertEqual(row.status, "completed")
        self.assertIn("ValueError", KeywordDetailData.model_validate(row.data).ai.error)


class FailureTest(_Base):
    def test_fatal_ahrefs_error_keeps_old_data(self):
        old = KeywordDetailData(metrics=Metrics(volume=999)).model_dump(mode="json")
        done = datetime.now(timezone.utc) - timedelta(days=5)
        self.overview.side_effect = AhrefsServiceError("Ahrefs weigert de API-key.", code="unauthorized")
        row = self.run_task(self.add_row(data=old, completed_at=done, ahrefs_units=700))
        self.assertEqual(row.status, "failed")
        self.assertIn("Ahrefs weigert", row.error)
        self.assertEqual(row.data["metrics"]["volume"], 999)
        self.assertEqual(row.ahrefs_units, 700)

    def test_no_data_at_all_fails(self):
        self.overview.side_effect = AhrefsServiceError("tijdelijk", code="rate_limited")
        self.serp.side_effect = AhrefsServiceError("tijdelijk", code="rate_limited")
        row = self.run_task(self.add_row())
        self.assertEqual(row.status, "failed")
        self.assertIn("geen gegevens", row.error)


class BudgetTest(_Base):
    max_units = 700  # overview (92) en DR (50) passen, de SERP (30 × 25 = 750) niet

    def test_budget_cap_skips_serp(self):
        row = self.run_task(self.add_row())
        self.assertEqual(row.status, "completed")
        self.serp.assert_not_called()
        self.assertEqual(row.ahrefs_units, 92 + 50)
        data = KeywordDetailData.model_validate(row.data)
        self.assertEqual(data.top10, [])
        self.assertEqual(data.metrics.volume, 1300)
        self.assertIsNone(data.metrics.ads_top)
        self.assertEqual(len(data.warnings), 1)
        self.assertIn("SERP", data.warnings[0])


if __name__ == "__main__":
    unittest.main()
