"""Fase 3 › eigen pagina per URL: secties, vergelijking, prestaties, top 10 en herschrijven.

Pure functies zonder database; de stroom serp → lezen → onderwerpen, het herschrijven en de
endpoints op in-memory SQLite. DataForSEO, het ophalen van pagina's en Claude zijn nep (eigen
wrappers vervangen); er gaat niets naar buiten.
"""
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import (
    Base,
    CompetitorMonitorRun,
    CustomerWebsite,
    LaunchContentPage,
    LaunchContentSuggestion,
    LaunchPageInsight,
    LaunchScan,
    SiteChange,
)
from app.db.session import get_db
from app.features.competitor_analysis.schemas import OnPage
from app.features.competitor_analysis.services.insights import KeywordOutTopics, TopicOut
from app.features.competitor_analysis.services.pipeline import FetchOutcome
from app.features.launch_checklist.services import page_insights, page_performance, page_rewrite
from app.features.launch_checklist.services.content_rebuild import open_suggestion_counts
from app.features.launch_checklist.services.page_sections import (
    SECTION_REWRITE_ITEM,
    first_paragraph,
    new_section_key,
    slugify,
    split_sections,
)
from app.features.site_changes.services.changes import topic_for
from app.features.site_changes.services.sources import collect_sources
from app.services import dataforseo
from app.services.anthropic.client import AnthropicResult
from app.services.dataforseo import PostedTask, TaskResult

NOW = datetime.now(timezone.utc)
CID = "klant-1"
USER = "user-1"
SCAN = "scan-1"
PAGE = "page-1"
URL = "https://www.klant.nl/diensten/seo/"
BODY = (
    "# SEO laten doen\n"
    "Wij helpen bedrijven hoger in Google met een heldere aanpak en eerlijke rapportages elke maand.\n"
    "## Wat kost SEO?\n"
    "Een traject begint bij 750 euro per maand.\n"
    "### Losse klus\n"
    "- Technische check\n"
    "## Waarom wij\n"
    "Twaalf jaar ervaring met lokale bedrijven in Utrecht en de regio eromheen."
)


def _onpage(words=800, h2=6, faq=True, images=5, links=20, title="SEO bureau Utrecht | Bureau", schema=None):
    return OnPage(title=title, word_count=words, h2_count=h2, has_faq=faq, images=images, internal_links=links,
                  schema_types=schema or []).model_dump()


# --- secties ---------------------------------------------------------------------------------


class SectionSplitTest(unittest.TestCase):
    def test_intro_and_h2_sections_with_stable_keys(self):
        sections = split_sections(BODY)
        self.assertEqual([s.key for s in sections], ["intro", "1-wat-kost-seo", "2-waarom-wij"])
        self.assertEqual([s.kind for s in sections], ["intro", "h2", "h2"])
        self.assertEqual(sections[0].heading, "SEO laten doen")
        self.assertNotIn("# SEO", sections[0].text)
        self.assertIn("### Losse klus", sections[1].text)
        self.assertIn("- Technische check", sections[1].text)
        self.assertEqual(sections[2].words, 12)
        self.assertEqual(sections[1].markdown.splitlines()[0], "## Wat kost SEO?")
        self.assertEqual([s.key for s in split_sections(BODY)], [s.key for s in sections])

    def test_without_h2_one_whole_section(self):
        sections = split_sections("# Titel\nAlleen een korte tekst.")
        self.assertEqual(len(sections), 1)
        self.assertEqual((sections[0].key, sections[0].kind, sections[0].heading), ("whole", "whole", "Hele tekst"))

    def test_empty_and_no_intro_text(self):
        self.assertEqual(split_sections(""), [])
        self.assertEqual(split_sections(None), [])
        sections = split_sections("# Titel\n## Eerste\nTekst.")
        self.assertEqual([s.key for s in sections], ["1-eerste"])

    def test_slug_and_new_key(self):
        self.assertEqual(slugify("Wat kost een café?"), "wat-kost-een-cafe")
        self.assertEqual(slugify("???"), "sectie")
        self.assertEqual(new_section_key("Prijzen per maand"), "new-prijzen-per-maand")

    def test_first_paragraph_from_markdown(self):
        self.assertTrue(first_paragraph(BODY).startswith("Wij helpen"))
        self.assertIsNone(first_paragraph("# Titel\n- lijstje\nkort"))


# --- vergelijkingstabel ----------------------------------------------------------------------


class ComparisonTableTest(unittest.TestCase):
    def _entries(self):
        entries = []
        for pos, words in enumerate((1200, 1000, 900, 1100), start=1):
            entries.append({"position": pos, "url": f"https://c{pos}.nl/seo", "domain": f"c{pos}.nl",
                            "fetch_status": "ok", "onpage": _onpage(words=words, faq=pos != 4,
                                                                     schema=["Service"] if pos < 3 else []),
                            "answer_first": True, "is_own": False})
        entries.append({"position": 5, "url": "https://gids.nl/x", "domain": "gids.nl", "fetch_status": "ok",
                        "onpage": _onpage(words=5000), "answer_first": True, "is_own": False})
        entries.append({"position": 6, "url": URL, "domain": "klant.nl", "fetch_status": None, "onpage": None,
                        "is_own": True})
        return entries

    def test_rows_median_top3_diff_and_flags(self):
        own = _onpage(words=400, h2=2, faq=False, images=1, links=10, title="SEO")
        own["answer_first"] = False
        pages = page_insights.comparison_pages(self._entries(), own, URL, lambda d: d == "gids.nl")
        rows = {r["key"]: r for r in page_insights.comparison_rows(pages)}
        self.assertEqual(list(rows), list(page_insights.ORDER))
        words = rows["words"]
        # Mediaan over vier concurrenten (gids uitgesloten, eigen domein telt niet): 1000/1100 → 1050.
        self.assertEqual(words["median"], 1050.0)
        self.assertEqual(words["top3"], 1000.0)
        self.assertEqual(words["own"], 400.0)
        self.assertEqual(words["diff"], -650.0)
        self.assertTrue(words["flag"])
        self.assertEqual(words["total"], 4)
        self.assertEqual((rows["faq"]["kind"], rows["faq"]["median"], rows["faq"]["total"]), ("bool", 3.0, 4))
        self.assertTrue(rows["faq"]["flag"])
        self.assertTrue(rows["answer_first"]["flag"])
        self.assertIs(rows["answer_first"]["own"], False)
        self.assertTrue(rows["images"]["flag"])
        self.assertTrue(rows["title_length"]["flag"])  # "SEO" is korter dan 30 tekens
        self.assertEqual(rows["schema"]["median"], 2.0)
        self.assertTrue(rows["schema"]["flag"])  # 2 van 4 = de helft → rood
        self.assertTrue(rows["internal_links"]["flag"])  # 10 vs mediaan 20

    def test_without_own_page_nothing_red(self):
        pages = page_insights.comparison_pages(self._entries(), None, URL, lambda d: False)
        rows = page_insights.comparison_rows(pages)
        self.assertFalse(any(r["flag"] for r in rows))
        self.assertTrue(all(r["own"] is None for r in rows))


# --- prestaties --------------------------------------------------------------------------------


def _prt(name, rank, month="NTH", url=URL):
    return {"name": name, "rank": rank, "monthagorank": month, "matchedurl": url, "localmonthlysearches": "100"}


class PerformanceTest(unittest.TestCase):
    def test_matchedurl_filter(self):
        rows = [
            _prt("seo bureau", "4", "7"),
            _prt("SEO Bureau", "9", url="http://klant.nl/diensten/seo"),  # zelfde pagina, slechtere positie
            _prt("webdesign", "3", url="https://www.klant.nl/webdesign/"),
            _prt("seo utrecht", "12", url="None"),
            _prt("seo prijzen", "NTH"),
        ]
        out = page_performance.prt_rows_for_page(rows, URL)
        names = sorted(r["name"] for r in out)
        self.assertEqual(names, ["seo bureau", "seo prijzen"])
        self.assertEqual(next(r for r in out if r["name"] == "seo bureau")["rank"], "4")

    def test_merge_keywords_prt_first_then_gsc_top(self):
        prt = [_prt("seo bureau", "4", "7")]
        queries = [{"keys": ["SEO bureau"], "clicks": 12, "impressions": 300, "ctr": 0.04, "position": 4.4},
                   {"keys": ["seo kosten"], "clicks": 1, "impressions": 900, "ctr": 0.001, "position": 11.2}]
        previous = [{"keys": ["seo kosten"], "clicks": 0, "impressions": 500, "ctr": 0, "position": 15.0}]
        rows = page_performance.merge_keywords(prt, queries, previous)
        self.assertEqual([r["keyword"] for r in rows], ["seo kosten", "seo bureau"])
        prt_row = rows[1]
        self.assertEqual((prt_row["source"], prt_row["position"], prt_row["change"], prt_row["impressions"]),
                         ("prt", 4.0, 3.0, 300))
        self.assertEqual((rows[0]["source"], rows[0]["change"]), ("gsc", 3.8))

    def test_weekly_and_markers_and_focus(self):
        end = date(2026, 12, 13)  # zondag
        rows = [{"keys": ["2026-12-07"], "clicks": 3}, {"keys": ["2026-12-13"], "clicks": 2},
                {"keys": ["2026-01-01"], "clicks": 99}]
        weekly = page_performance.weekly_clicks(rows, end, weeks=3)
        self.assertEqual(weekly, [{"week": "2026-11-23", "clicks": 0}, {"week": "2026-11-30", "clicks": 0},
                                  {"week": "2026-12-07", "clicks": 5}])
        changes = [SimpleNamespace(done_at=NOW, title="Title aangepast"),
                   SimpleNamespace(done_at=NOW, title="FAQ toegevoegd"),
                   SimpleNamespace(done_at=NOW - timedelta(days=3), title="Alt-teksten")]
        markers = page_performance.markers_of(changes)
        self.assertEqual(markers[-1]["label"], "2 aanpassingen doorgevoerd")
        self.assertEqual(markers[0]["label"], "Alt-teksten")
        focus = page_performance.focus_position("SEO bureau", [_prt("seo bureau", "4", "7", url="x")], None,
                                                checked_at="nu")
        self.assertEqual((focus["position"], focus["previous"], focus["source"]), (4, 7, "prt"))
        fallback = page_performance.focus_position("seo bureau", [], (6, NOW, True), checked_at="nu")
        self.assertEqual((fallback["position"], fallback["source"]), (6, "monitoring"))


# --- database-opzet ------------------------------------------------------------------------------


class _Db(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        event.listen(engine, "connect", lambda conn, _: conn.create_function("now", 0, lambda: NOW.isoformat()))
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            db.add(CustomerWebsite(id=CID, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                                   tone_of_voice="Vriendelijk en direct.", form_of_address="je",
                                   created_by=USER, created_at=NOW, updated_at=NOW))
            db.add(LaunchScan(id=SCAN, customer_website_id=CID, phase=3, status="completed",
                              base_url="https://www.klant.nl/", created_by=USER, created_at=NOW, updated_at=NOW,
                              completed_at=NOW))
            db.add(LaunchContentPage(id=PAGE, scan_id=SCAN, url=URL, path="/diensten/seo/", page_type="dienst",
                                     title="SEO laten doen | Klant", body_text=BODY, word_count=400,
                                     first_paragraph="Wij helpen bedrijven hoger in Google met een heldere aanpak.",
                                     headings=[{"level": 1, "text": "SEO laten doen"},
                                               {"level": 2, "text": "Wat kost SEO?"}],
                                     images=[], links=[], signals={}, focus_keyword="SEO bureau",
                                     keyword_source="manual", created_at=NOW))
            db.commit()

    def add(self, *rows):
        with self.Session() as db:
            for row in rows:
                db.add(row)
            db.commit()


def _fetch(url):
    text = "# Kop\n" + "\n".join(f"Alinea {i} over zoekmachineoptimalisatie met genoeg woorden erin." for i in range(20))
    return FetchOutcome(status="ok", final_url=url, onpage=OnPage(**{**_onpage(words=900)}), text=text)


def _topics_result(**_kwargs):
    parsed = KeywordOutTopics(
        serp_summary="Vooral bureaus.", search_intent="Een bureau vinden.", actions=[],
        topics=[
            TopicOut(topic="Prijzen per maand", kind="topic", covered_by=["P1", "P2", "P2", "P9"], own_covers=False),
            TopicOut(topic="Werkwijze", kind="topic", covered_by=["P1"], own_covers=True),
        ],
    )
    return AnthropicResult(parsed=parsed, usage={"input_tokens": 100, "output_tokens": 50}, model="claude-sonnet-5-5")


class InsightsFlowTest(_Db):
    def _row(self, fresh=True):
        with self.Session() as db:
            row = page_insights.get_or_create_row(db, CID, URL, "seo bureau", USER)
            page_insights.start(db, row, fresh=fresh, user_id=USER)
            return row.id

    def test_dataforseo_serp_then_fetch_then_topics(self):
        row_id = self._row()
        result = {"items": [
            {"type": "organic", "rank_group": 1, "url": "https://bureau-a.nl/seo", "title": "A"},
            {"type": "organic", "rank_group": 2, "url": "https://www.klant.nl/diensten/seo/", "title": "Klant"},
            {"type": "organic", "rank_group": 3, "url": "https://bureau-b.nl/seo?srsltid=x", "title": "B"},
            {"type": "people_also_ask", "items": [{"title": "Wat kost SEO per maand?"}]},
        ]}
        fetch = Mock(side_effect=_fetch)
        with patch.object(dataforseo, "is_configured", return_value=True), \
             patch.object(dataforseo, "post_tasks", return_value=[PostedTask("seo bureau", "t-1", 0.0012)]) as post, \
             patch.object(dataforseo, "get_task", side_effect=[TaskResult("pending"),
                                                               TaskResult("ready", result=result, cost=0.0)]):
            with self.Session() as db:
                row = db.get(LaunchPageInsight, row_id)
                step = page_insights.advance(db, row, fetch=fetch, topics_call=_topics_result)
                self.assertEqual((step.state, step.countdown, row.status), ("wait", 180, "serp"))
                step = page_insights.advance(db, row, fetch=fetch, topics_call=_topics_result)
                self.assertEqual((step.state, row.status), ("wait", "serp"))
                step = page_insights.advance(db, row, fetch=fetch, topics_call=_topics_result)
                self.assertEqual((step.state, row.status), ("done", "done"))
        post.assert_called_once()
        self.assertEqual(sorted(c.args[0] for c in fetch.call_args_list),
                         ["https://bureau-a.nl/seo", "https://bureau-b.nl/seo"])

        with self.Session() as db:
            row = db.get(LaunchPageInsight, row_id)
            self.assertEqual(row.source, "dataforseo")
            self.assertEqual(row.paa, ["Wat kost SEO per maand?"])
            self.assertEqual(row.topics["state"], "ok")
            # P9 bestaat niet en P2 staat er dubbel in: telt als 2 van 2.
            self.assertEqual(row.missing_topics, [{"topic": "Prijzen per maand", "kind": "topic", "covered": 2,
                                                   "total": 2}])
            out = page_insights.view(db, db.get(CustomerWebsite, CID), db.get(LaunchContentPage, PAGE), row)
        self.assertEqual(out["status"], "done")
        self.assertEqual([t["is_own"] for t in out["top10"]], [False, True, False])
        self.assertEqual(out["top10"][0]["words"], 900)
        self.assertIsNone(out["top10"][1]["fetch_status"])
        self.assertEqual(out["topics"]["covered"], ["Werkwijze"])
        self.assertEqual(out["topics"]["missing"][0]["topic"], "Prijzen per maand")
        self.assertEqual(out["paa"][0]["question"], "Wat kost SEO per maand?")
        self.assertEqual(len(out["comparison"]), 8)
        self.assertIsNone(out["step"])

    def test_monitoring_top10_is_reused_and_shown(self):
        self.add(CompetitorMonitorRun(
            id="run-1", customer_website_id=CID, status="done", trigger="manual", stats={}, started_at=NOW,
            finished_at=NOW, updated_at=NOW,
            keywords=[{"keyword": "SEO Bureau", "customer_position": 4, "customer_url": URL,
                       "results": [{"position": 1, "url": "https://bureau-a.nl/seo", "domain": "bureau-a.nl"},
                                   {"position": 4, "url": URL, "domain": "klant.nl"}]}],
        ))
        with self.Session() as db:
            out = page_insights.view(db, db.get(CustomerWebsite, CID), db.get(LaunchContentPage, PAGE), None)
        self.assertEqual(out["status"], "none")
        self.assertEqual([t["url"] for t in out["monitor_top10"]], ["https://bureau-a.nl/seo", URL])

        row_id = self._row(fresh=False)
        post = Mock()
        with patch.object(dataforseo, "post_tasks", post):
            with self.Session() as db:
                row = db.get(LaunchPageInsight, row_id)
                step = page_insights.advance(db, row, fetch=Mock(side_effect=_fetch), topics_call=_topics_result)
                self.assertEqual((step.state, row.status, row.source), ("done", "done", "monitoring"))
        post.assert_not_called()

    def test_failed_serp_and_stale(self):
        row_id = self._row()
        with patch.object(dataforseo, "is_configured", return_value=False):
            with self.Session() as db:
                row = db.get(LaunchPageInsight, row_id)
                with self.assertRaises(page_insights.InsightError):
                    page_insights.advance(db, row)
        with self.Session() as db:
            row = db.get(LaunchPageInsight, row_id)
            row.status = "serp"
            row.updated_at = NOW - timedelta(hours=1)
            db.commit()
            self.assertTrue(page_insights.recover_stale(db, row))
            self.assertEqual(row.status, "failed")


class PeopleAlsoAskTest(unittest.TestCase):
    def test_regular_result_has_no_paa(self):
        self.assertEqual(page_insights.people_also_ask({"items": [{"type": "organic"}]}), [])
        self.assertEqual(page_insights.people_also_ask(None), [])


# --- herschrijven -------------------------------------------------------------------------------


def _write(**kwargs):
    return AnthropicResult(
        parsed=page_rewrite.SectionOut(heading="Wat kost SEO bij Klant?", text="Een traject kost vanaf 750 euro.",
                                       changes=["Focuszoekwoord in de kop", "Antwoord eerst"]),
        usage={"input_tokens": 10, "output_tokens": 5}, model="claude-sonnet-5-5",
    )


class RewriteFlowTest(_Db):
    def _run(self, keys, write=_write, instruction=None):
        with self.Session() as db:
            sections = split_sections(BODY)
            latest = page_rewrite.latest_by_key(page_rewrite.section_suggestions(db, SCAN, PAGE))
            items = page_rewrite.plan_rewrite(sections, latest, keys)
            row, run_id = page_rewrite.prepare(db, CID, URL, items, instruction, USER)
            return page_rewrite.run(db, row.id, run_id, write=write), row.id

    def test_rewrite_creates_suggestion_visible_in_sources(self):
        prompts = []

        def write(**kwargs):
            prompts.append(kwargs)
            return _write()

        result, row_id = self._run(["1-wat-kost-seo"], write=write, instruction="Noem de prijs")
        self.assertEqual(result, {"state": "done"})
        self.assertIn("Spreek de lezer aan met je", prompts[0]["system"])
        self.assertIn("Vriendelijk en direct.", prompts[0]["system"])
        self.assertIn('Focuszoekwoord: "SEO bureau"', prompts[0]["prompt"])
        self.assertIn("Noem de prijs", prompts[0]["prompt"])
        with self.Session() as db:
            rows = db.query(LaunchContentSuggestion).all()
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual((row.item_key, row.agent, row.content_page_id), (SECTION_REWRITE_ITEM, "section_rewrite",
                                                                             PAGE))
            self.assertTrue(row.current_value.startswith("## Wat kost SEO?"))
            self.assertTrue(row.proposed_value.startswith("## Wat kost SEO bij Klant?"))
            self.assertEqual(row.details["section_key"], "1-wat-kost-seo")
            self.assertEqual(row.details["kind"], "rewrite")
            self.assertEqual(row.details["instruction"], "Noem de prijs")
            self.assertEqual(row.details["words_after"], 6)
            job = page_rewrite.public_job(db.get(LaunchPageInsight, row_id))
            self.assertEqual((job["status"], job["done"], job["total"]), ("done", 1, 1))

            sources = collect_sources(db, CID)
            items = [i for i in sources.items.values() if i.type_key == SECTION_REWRITE_ITEM]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].topic, "text")
            self.assertEqual(items[0].item_label, "Sectie herschrijven")
            # Telt niet mee in de checklist.
            self.assertEqual(open_suggestion_counts(db, SCAN), {})
        self.assertEqual(topic_for(SECTION_REWRITE_ITEM), "text")

    def test_new_version_replaces_open_and_all_skips_taken_over(self):
        self._run(["1-wat-kost-seo"])
        self._run(["1-wat-kost-seo"])
        with self.Session() as db:
            rows = db.query(LaunchContentSuggestion).all()
            self.assertEqual(len(rows), 1)
            rows[0].status = "overgenomen"
            db.commit()
        result, _ = self._run("all")
        self.assertEqual(result["state"], "done")
        with self.Session() as db:
            keys = sorted(r.details["section_key"] for r in db.query(LaunchContentSuggestion).all())
        # Overgenomen blijft staan; intro en "Waarom wij" komen erbij, "Wat kost SEO?" niet opnieuw.
        self.assertEqual(keys, ["1-wat-kost-seo", "2-waarom-wij", "intro"])

    def test_busy_and_failed_items(self):
        with self.Session() as db:
            page_rewrite.prepare(db, CID, URL, [page_rewrite.Item("intro", "rewrite")], None, USER)
            with self.assertRaises(page_rewrite.RewriteError) as ctx:
                page_rewrite.prepare(db, CID, URL, [page_rewrite.Item("intro", "rewrite")], None, USER)
            self.assertEqual(ctx.exception.status_code, 409)
            row = page_insights.find_row(db, CID, URL, "")
            row.rewrite_state = {**row.rewrite_state, "updated_at": (NOW - timedelta(hours=1)).isoformat()}
            db.commit()
            self.assertTrue(page_rewrite.recover_stale(db, row))

        def broken(**_kwargs):
            raise RuntimeError("kapot")

        result, row_id = self._run(["intro"], write=broken)
        self.assertEqual(result["state"], "failed")
        with self.Session() as db:
            self.assertIn("intro", page_rewrite.public_job(db.get(LaunchPageInsight, row_id))["error"])

    def test_unknown_section(self):
        with self.assertRaises(page_rewrite.RewriteError):
            page_rewrite.plan_rewrite(split_sections(BODY), {}, ["bestaat-niet"])

    def test_all_skips_short_sections(self):
        body = "# Titel\n\n" + " ".join(["woord"] * 30) + "\n\n## Kaartje\n\nProject\n\n## Lang\n\n" + " ".join(["tekst"] * 25)
        sections = split_sections(body)
        keys = [item.key for item in page_rewrite.plan_rewrite(sections, {}, "all")]
        self.assertNotIn("1-kaartje", keys)
        self.assertIn("2-lang", keys)
        # los kan het kaartje wel
        self.assertEqual([i.key for i in page_rewrite.plan_rewrite(sections, {}, ["1-kaartje"])], ["1-kaartje"])


# --- endpoints ------------------------------------------------------------------------------------


class RouterTest(_Db):
    def setUp(self):
        super().setUp()
        from app.features.launch_checklist.content_page_router import router

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)
        self.base = f"/api/launch-checklist/content-pages/{PAGE}"

    def test_detail(self):
        response = self.client.get(self.base)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["scan_id"], data["customer_id"], data["is_latest"], data["latest_page_id"]),
                         (SCAN, CID, True, PAGE))
        self.assertEqual(self.client.get("/api/launch-checklist/content-pages/x").status_code, 404)

    def test_detail_of_older_scan_points_to_latest(self):
        self.add(LaunchScan(id="scan-0", customer_website_id=CID, phase=3, status="completed",
                            base_url="https://www.klant.nl/", created_by=USER, created_at=NOW - timedelta(days=9),
                            updated_at=NOW, completed_at=NOW - timedelta(days=9)))
        self.add(LaunchContentPage(id="page-0", scan_id="scan-0", url=URL, path="/diensten/seo/", created_at=NOW))
        data = self.client.get("/api/launch-checklist/content-pages/page-0").json()
        self.assertEqual((data["is_latest"], data["latest_page_id"]), (False, PAGE))

    def test_detail_during_ai_analysis_stays_latest(self):
        """Tijdens de AI-analyse staat de scan op 'analyzing'; hij blijft de nieuwste."""
        self.add(LaunchScan(id="scan-0", customer_website_id=CID, phase=3, status="completed",
                            base_url="https://www.klant.nl/", created_by=USER, created_at=NOW - timedelta(days=9),
                            updated_at=NOW, completed_at=NOW - timedelta(days=9)))
        with self.Session() as db:
            db.get(LaunchScan, SCAN).status = "analyzing"
            db.commit()
        data = self.client.get(self.base).json()
        self.assertEqual((data["is_latest"], data["latest_page_id"]), (True, PAGE))

    def test_competitors_start_and_get(self):
        task = Mock()
        with patch("app.worker.tasks.run_page_insights_task", task):
            response = self.client.post(f"{self.base}/competitors")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["keyword"], data["status"], data["step"]["n"]), ("SEO bureau", "queued", 1))
        task.delay.assert_called_once()
        # Tweede klik terwijl hij loopt: geen nieuwe taak.
        with patch("app.worker.tasks.run_page_insights_task", task):
            self.client.post(f"{self.base}/competitors", json={"fresh": True})
        task.delay.assert_called_once()
        self.assertEqual(self.client.get(f"{self.base}/competitors").json()["status"], "queued")

    def test_competitors_without_keyword(self):
        with self.Session() as db:
            db.get(LaunchContentPage, PAGE).focus_keyword = None
            db.commit()
        self.assertEqual(self.client.post(f"{self.base}/competitors").status_code, 400)
        self.assertEqual(self.client.get(f"{self.base}/competitors").json()["status"], "none")

    def test_sections_and_rewrite(self):
        data = self.client.get(f"{self.base}/sections").json()
        self.assertEqual([s["key"] for s in data["sections"]], ["intro", "1-wat-kost-seo", "2-waarom-wij"])
        self.assertEqual(data["job"]["status"], "none")
        task = Mock()
        with patch("app.worker.tasks.run_page_rewrite_task", task):
            response = self.client.post(f"{self.base}/rewrite", json={"section_keys": "all", "instruction": "Korter"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["job"]["total"], 3)
            busy = self.client.post(f"{self.base}/rewrite", json={"section_keys": ["intro"]})
            self.assertEqual(busy.status_code, 409)
        task.delay.assert_called_once()
        bad = self.client.post(f"{self.base}/new-section", json={"topic": "  "})
        self.assertEqual(bad.status_code, 400)

    def test_new_section_and_suggestion_in_sections(self):
        task = Mock()
        with patch("app.worker.tasks.run_page_rewrite_task", task):
            response = self.client.post(f"{self.base}/new-section", json={"topic": "Prijzen per maand"})
        self.assertEqual(response.status_code, 200, response.text)
        row_id, run_id = task.delay.call_args.args
        with self.Session() as db:
            page_rewrite.run(db, row_id, run_id, write=_write)
        data = self.client.get(f"{self.base}/sections").json()
        self.assertEqual(data["job"]["status"], "done")
        self.assertEqual([n["key"] for n in data["new_sections"]], ["new-prijzen-per-maand"])
        self.assertEqual(data["new_sections"][0]["suggestion"]["details"]["kind"], "new")
        self.assertEqual(data["new_sections"][0]["suggestion"]["item_label"], "Sectie herschrijven")

    def test_performance_without_search_console(self):
        self.add(SiteChange(id="sc-1", customer_website_id=CID, page_url=URL,
                            url_key=page_performance.url_key(URL), topic="text", source_kind="content_suggestion",
                            source_key="k1", title="Intro herschreven", status="doorgevoerd", done_at=NOW,
                            created_at=NOW, updated_at=NOW))
        page_performance.clear_cache()
        with patch.object(page_performance.gsc, "is_configured", return_value=False), \
             patch.object(page_performance, "_prt_rows", return_value=("ok", [_prt("seo bureau", "5", "8")], None)):
            response = self.client.get(f"{self.base}/performance")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["state"], "not_configured")
        self.assertIsNone(data["totals"])
        self.assertEqual(data["keywords"][0]["keyword"], "seo bureau")
        self.assertEqual((data["focus"]["position"], data["focus"]["source"]), (5, "prt"))
        self.assertEqual(data["markers"][0]["label"], "Intro herschreven")


if __name__ == "__main__":
    unittest.main()
