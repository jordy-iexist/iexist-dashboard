"""Rekenregels van het scherm AI-zichtbaarheid (features/ai_visibility/services/compute.py).

De fixtures hebben de vorm die ProRankTracker echt geeft (gemeten 2026-12-03): het rapport
`reports/ai/ai-visibility` met per prompt de status per platform, en `ai/urls` met per engine
een mentions- en een links-record. Snapshot en records gaan door de echte `prt_enrich`-code.
Ook gebruikt door de worker- en routertests.
"""
import unittest
from datetime import date, timedelta

from app.features.ai_visibility.schemas import AiVisibilityData, PromptDetail
from app.features.ai_visibility.services import compute
from app.features.launch_checklist.services import prt_enrich

OWN = "klant.nl"
URL_ID = 7


def status(**statuses):
    out = {p: {"status": "", "count": 0} for p in ("aio", "aim", "chatgpt", "copilot", "gemini", "grok", "perplexity")}
    for platform, value in statuses.items():
        out[platform] = {"status": value, "count": 0}
    return out


OVERVIEW = {"urls": [
    {"url_id": 3, "url": "http://andere-klant.nl", "prompts": []},
    {"url_id": URL_ID, "url": "http://klant.nl", "prompts": [
        {"prompt_id": 101, "prompt": "Welk bedrijf verhuurt koffiekarren?"},
        {"prompt_id": 102, "prompt": "Wat kost een koffiekar huren?"},
    ]},
]}

REPORT = {
    "summary_cards": {},
    "urls": [{
        "url_id": URL_ID, "url": "http://klant.nl",
        "prompts": [
            {"prompt_id": 101, "prompt": "Welk bedrijf verhuurt koffiekarren?", "location": "Netherlands",
             "lang": "NL", "appearances": 3, "visibility": 75, "mentions": 2, "links": 1,
             "platforms": status(aio="shown", aim="not_shown", chatgpt="shown", copilot="not_added"),
             "trend": [50, 75]},
            {"prompt_id": 102, "prompt": "Wat kost een koffiekar huren?", "location": "Netherlands", "lang": "NL",
             "appearances": 0, "visibility": 0, "mentions": 0, "links": 0,
             "platforms": status(aio="shown", chatgpt="not_shown"), "trend": []},
        ],
    }],
}


def record(engine, ai_type, prompt_id, rank=101, week=101, month=101, **ai):
    return {"engine": engine, "ai_type": ai_type, "rank": str(rank), "weekagorank": str(week),
            "monthagorank": str(month), "yesterdayrank": "101", "name": "x", "url_id": URL_ID,
            "ai": {"visibility_id": str(prompt_id), **ai}}


def link(url, rank=1):
    return {"url": url, "title": f"Titel {rank}", "rank": str(rank), "checkdatetime": "2026-12-03 00:02:02"}


RECORDS = {
    101: [
        record("AIO", "mentions", 101, rank=2, month=3, total=1, count={"Klant": "1"},
               full=[{"b": "Klant", "s": "Klant verhuurt koffiekarren."}]),
        record("AIO", "links", 101, rank=1, week=1, answer_text="Antwoord AIO", full=[
            link("https://www.klant.nl/koffiekar?utm_source=google#is_link", 1),
            link("https://concurrent.nl/a#is_citation", 2),
            link("http://www.concurrent.nl/b#is_link", 3),
            link("https://bron.nl/x#is_citation", 4),
            link("NO_RESULT", 5),
            link("//www.google.com/intl/nl/help/terms_maps/#is_link", 6),
        ]),
        record("AIM", "mentions", 101),
        record("AIM", "links", 101, answer_text="Antwoord AIM", full=[link("https://concurrent.nl/c#is_link")]),
        record("ChatGPT", "mentions", 101, rank=1, week=1, month=1, total=2,
               full=[{"b": "Klant", "s": "Klant is een aanrader."}, {"b": "Klant", "s": ""}]),
        record("ChatGPT", "links", 101, answer_text="Antwoord ChatGPT", full=[link("https://andere.nl/#is_link")]),
        # Copilot staat in het rapport op not_added: telt niet mee.
        record("Copilot", "mentions", 101, rank=1, full=[{"b": "Klant", "s": "Niet tonen."}]),
        record("Copilot", "links", 101, full=[link("https://klant.nl/#is_link")]),
    ],
    102: [
        record("AIO", "mentions", 102),
        record("AIO", "links", 102, answer_text="Antwoord AIO 2", full=[link("https://concurrent.nl/d#is_link")]),
        record("ChatGPT", "mentions", 102, month=4),
        record("ChatGPT", "links", 102, full=[link("https://andere.nl/x#is_link"),
                                               link("https://derde.nl/#is_citation", 2)]),
    ],
}

QUOTA = {"package_quota": 3000, "active_terms": 2284, "remaining_terms": 716}


def snapshot():
    return prt_enrich.build_snapshot(OVERVIEW["urls"][1], REPORT)


def details(records=None):
    records = RECORDS if records is None else records
    texts = {p["prompt_id"]: p["prompt"] for p in REPORT["urls"][0]["prompts"]}
    return {pid: prt_enrich.parse_records(recs, pid, texts[pid], OWN) for pid, recs in records.items()}


def build(**kwargs):
    return compute.build_data(snapshot(), details(), brand="Klant", own_domain=OWN, quota=QUOTA,
                              fetched_at="2026-12-03T10:00:00+00:00", **kwargs)


class ParseRecordsTest(unittest.TestCase):
    def test_week_and_month_ranks(self):
        by = {p["platform"]: p for p in details()[101]}
        self.assertEqual((by["aio"]["mentions"]["rank"], by["aio"]["mentions"]["rank_week_ago"],
                          by["aio"]["mentions"]["rank_month_ago"]), (2, None, 3))
        self.assertEqual((by["aio"]["links"]["rank"], by["aio"]["links"]["rank_week_ago"],
                          by["aio"]["links"]["rank_month_ago"]), (1, 1, None))
        self.assertEqual(by["aio"]["answer_text"], "Antwoord AIO")
        self.assertTrue(by["aio"]["links"]["items"][0]["is_own"])
        self.assertFalse(by["perplexity"]["tracked"])


    def test_no_data_versus_not_found(self):
        recs = [record("AIO", "mentions", 101, rank=2, week="NoData", month="101")]
        aio = {p["platform"]: p for p in prt_enrich.parse_records(recs, 101, "x", OWN)}["aio"]["mentions"]
        # "NoData": toen nog niet gevolgd; 101: wel gemeten, niet gevonden.
        self.assertEqual((aio["rank_week_ago"], aio["measured_week_ago"]), (None, False))
        self.assertEqual((aio["rank_month_ago"], aio["measured_month_ago"]), (None, True))


def no_data(prompt_ids):
    """RECORDS waarin de prompts in `prompt_ids` een week en een maand geleden nog niet gevolgd werden."""
    return {
        pid: [{**r, "weekagorank": "NoData", "monthagorank": "NoData"} if pid in prompt_ids else r for r in recs]
        for pid, recs in RECORDS.items()
    }


class NoDataTest(unittest.TestCase):
    def test_nothing_to_compare(self):
        data, _ = compute.build_data(snapshot(), details(no_data({101, 102})), brand="Klant", own_domain=OWN)
        self.assertIsNone(data["kpis"]["mentioned"]["delta_month"])
        self.assertIsNone(data["kpis"]["cited"]["delta_month"])
        self.assertTrue(data["platforms"])
        self.assertTrue(all(row["trend_week"] is None for row in data["platforms"]))
        AiVisibilityData.model_validate(data)

    def test_only_measured_cells_count(self):
        # Prompt 101 is nieuw; prompt 102 werd een maand geleden op ChatGPT wel genoemd (#4), nu niet.
        data, _ = compute.build_data(snapshot(), details(no_data({101})), brand="Klant", own_domain=OWN)
        self.assertEqual(data["kpis"]["mentioned"]["delta_month"], -1)
        self.assertEqual(data["kpis"]["cited"]["delta_month"], 0)


class HelpersTest(unittest.TestCase):
    def test_link_domain(self):
        self.assertEqual(compute.link_domain("https://www.klant.nl/a?utm_source=x"), "klant.nl")
        self.assertEqual(compute.link_domain("//www.google.com/terms"), "google.com")
        self.assertIsNone(compute.link_domain("NO_RESULT"))
        self.assertIsNone(compute.link_domain(""))
        self.assertIsNone(compute.link_domain("mailto:info@klant.nl"))

    def test_short_link_and_join(self):
        self.assertEqual(compute.short_link("https://www.klant.nl/pagina/?utm_source=x"), "klant.nl/pagina")
        self.assertEqual(compute.short_link("https://klant.nl/"), "klant.nl")
        self.assertEqual(compute.join_nl(["a"]), "a")
        self.assertEqual(compute.join_nl(["a", "b", "c"]), "a, b en c")

    def test_quota(self):
        self.assertEqual(compute.quota_of({**QUOTA, "extra": 1}), QUOTA)
        self.assertEqual(compute.quota_of({"package_quota": "3000"}),
                         {"package_quota": 3000, "active_terms": 0, "remaining_terms": 0})
        self.assertIsNone(compute.quota_of(None))
        self.assertIsNone(compute.quota_of({}))


class BuildDataTest(unittest.TestCase):
    def setUp(self):
        self.data, self.answers = build()

    def test_contract(self):
        AiVisibilityData.model_validate(self.data)
        for answer in self.answers.values():
            PromptDetail.model_validate(answer)
        self.assertEqual(set(self.data), {"state", "message", "fetched_at", "url", "brand", "own_domain", "quota",
                                          "platforms_tracked", "kpis", "platforms", "prompts", "sources", "daily",
                                          "timeline", "reliability", "reliability_message", "competitors",
                                          "competitors_note", "topics", "analysis_state", "analysis_message",
                                          "advice", "advice_state", "advice_message"})
        # Het advies vult de taak in (services/advice.py), niet build_data.
        self.assertEqual((self.data["advice"], self.data["advice_state"]), (None, None))
        # Zonder analyse: geen concurrenten, onderwerpen of sentiment.
        self.assertEqual((self.data["competitors"], self.data["competitors_note"], self.data["topics"],
                          self.data["analysis_state"]), ([], None, [], None))
        self.assertEqual((self.data["state"], self.data["message"], self.data["url"], self.data["brand"],
                          self.data["own_domain"], self.data["quota"]),
                         ("ok", None, "http://klant.nl", "Klant", OWN, QUOTA))
        self.assertEqual(self.data["platforms_tracked"], [
            {"key": "aio", "label": "AI Overviews"}, {"key": "aim", "label": "AI Mode"},
            {"key": "chatgpt", "label": "ChatGPT"},
        ])

    def test_kpis(self):
        # Gevolgde cellen: 101 × aio/aim/chatgpt, 102 × aio/chatgpt = 5.
        # Geciteerde domeinen (per cel één keer, Google en NO_RESULT tellen niet): klant 1,
        # concurrent 3, bron 1, andere 2, derde 1 = 8.
        self.assertEqual(self.data["kpis"], {
            "share_of_voice": {"value": 12.5, "best_competitor": {"domain": "concurrent.nl", "value": 37.5}},
            "mentioned": {"count": 2, "total": 5, "delta_month": -1},  # een maand geleden: 101 aio, 101 + 102 chatgpt
            "cited": {"count": 1, "total": 5, "delta_month": 1},
            "avg_position": {"value": 1.5, "source": "prt"},
            "sentiment": None,
        })

    def test_platforms(self):
        self.assertEqual(self.data["platforms"], [
            {"key": "aio", "label": "AI Overviews", "mentioned": 1, "cited": 1, "total": 2,
             "top_competitor": {"domain": "concurrent.nl", "count": 2}, "trend_week": 1},
            {"key": "aim", "label": "AI Mode", "mentioned": 0, "cited": 0, "total": 1,
             "top_competitor": {"domain": "concurrent.nl", "count": 1}, "trend_week": 0},
            {"key": "chatgpt", "label": "ChatGPT", "mentioned": 1, "cited": 0, "total": 2,
             "top_competitor": {"domain": "andere.nl", "count": 2}, "trend_week": 0},
        ])

    def test_prompts(self):
        first, second = self.data["prompts"]
        self.assertEqual((first["prompt_id"], first["location"], first["lang"], first["badge"]),
                         (101, "Netherlands", "NL", {"kind": "mentioned", "rank": 1}))
        self.assertEqual(first["summary"], "Genoemd door AI Overviews en ChatGPT · eigen link: klant.nl/koffiekar")
        self.assertEqual(first["platforms"], [
            {"key": "aio", "tracked": True, "mentioned": True, "cited": True, "rank": 2},
            {"key": "aim", "tracked": True, "mentioned": False, "cited": False, "rank": None},
            {"key": "chatgpt", "tracked": True, "mentioned": True, "cited": False, "rank": 1},
        ])
        self.assertEqual(second["badge"], {"kind": "not_mentioned", "rank": None})
        self.assertEqual(second["summary"], "Niet genoemd; AI citeert vooral andere.nl, concurrent.nl en derde.nl.")
        self.assertEqual([p["tracked"] for p in second["platforms"]], [True, False, True])

    def test_answers(self):
        self.assertEqual(set(self.answers), {"101", "102"})
        detail = self.answers["101"]
        self.assertEqual((detail["prompt_id"], detail["prompt"], detail["fetched_at"]),
                         (101, "Welk bedrijf verhuurt koffiekarren?", "2026-12-03T10:00:00+00:00"))
        self.assertEqual([p["platform"] for p in detail["platforms"]], ["aio", "aim", "chatgpt"])
        aio = detail["platforms"][0]
        self.assertEqual({k: aio[k] for k in ("label", "tracked", "mentioned", "cited", "rank", "rank_week_ago",
                                              "answer_text", "mention_sentences")},
                         {"label": "AI Overviews", "tracked": True, "mentioned": True, "cited": True, "rank": 2,
                          "rank_week_ago": None, "answer_text": "Antwoord AIO",
                          "mention_sentences": ["Klant verhuurt koffiekarren."]})
        self.assertEqual(aio["links"][0], {"url": "https://www.klant.nl/koffiekar?utm_source=google",
                                           "title": "Titel 1", "rank": 1, "kind": "link", "is_own": True})
        self.assertEqual([(l["url"], l["kind"]) for l in aio["links"][1:]], [
            ("https://concurrent.nl/a", "citation"), ("http://www.concurrent.nl/b", "link"),
            ("https://bron.nl/x", "citation"), ("//www.google.com/intl/nl/help/terms_maps/", "link"),
        ])  # NO_RESULT valt weg
        chatgpt = detail["platforms"][2]
        self.assertEqual((chatgpt["rank_week_ago"], chatgpt["mention_sentences"]), (1, ["Klant is een aanrader."]))

    def test_cited_without_mention(self):
        records = {101: [record("AIO", "links", 101, rank=1, full=[link("https://klant.nl/prijzen#is_link")])],
                   102: []}
        data, _ = compute.build_data(snapshot(), details(records), brand="Klant", own_domain=OWN)
        first = data["prompts"][0]
        self.assertEqual(first["badge"], {"kind": "cited", "rank": None})
        self.assertEqual(first["summary"], "Niet genoemd, wel geciteerd door AI Overviews · eigen link: klant.nl/prijzen")
        self.assertEqual(data["kpis"]["avg_position"], {"value": None, "source": "prt"})
        self.assertEqual(data["kpis"]["share_of_voice"], {"value": 100.0, "best_competitor": None})

    def test_no_records_and_no_links(self):
        data, answers = compute.build_data(snapshot(), {}, brand="Klant", own_domain=OWN)
        self.assertEqual(data["kpis"]["share_of_voice"], {"value": None, "best_competitor": None})
        # Geen records = geen eerdere meting: niets te vergelijken.
        self.assertEqual(data["kpis"]["mentioned"], {"count": 0, "total": 5, "delta_month": None})
        self.assertTrue(all(row["trend_week"] is None for row in data["platforms"]))
        self.assertEqual(data["prompts"][0]["summary"], "Niet genoemd; er worden geen bronnen geciteerd.")
        self.assertEqual(answers["101"]["platforms"][0]["links"], [])

    def test_no_tracked_platforms(self):
        report = {"urls": [{**REPORT["urls"][0], "prompts": [{**REPORT["urls"][0]["prompts"][0],
                                                              "platforms": status(copilot="not_added")}]}]}
        snap = prt_enrich.build_snapshot(OVERVIEW["urls"][1], report)
        data, answers = compute.build_data(snap, {}, brand="Klant", own_domain=OWN)
        self.assertEqual((data["platforms_tracked"], data["platforms"]), ([], []))
        self.assertEqual(data["kpis"]["mentioned"], {"count": 0, "total": 0, "delta_month": None})
        self.assertEqual(data["prompts"][0]["summary"], "Op geen enkel platform gevolgd.")
        self.assertEqual(answers["101"]["platforms"], [])
        AiVisibilityData.model_validate(data)


class EmptyDataTest(unittest.TestCase):
    def test_states(self):
        data = compute.empty_data("not_tracked", brand="Klant", own_domain=OWN, quota=QUOTA)
        AiVisibilityData.model_validate(data)
        self.assertEqual((data["state"], data["kpis"], data["prompts"], data["quota"]),
                         ("not_tracked", None, [], QUOTA))
        self.assertIn("niet getrackt", data["message"])
        self.assertIn("PRORANKTRACKER_API_X_TOKEN", compute.empty_data("not_configured")["message"])
        self.assertIsNone(compute.history_entry(data))


class HistoryTest(unittest.TestCase):
    def test_entry(self):
        data, _ = build()
        self.assertEqual(compute.history_entry(data), {
            "date": "2026-12-03", "fetched_at": "2026-12-03T10:00:00+00:00", "prompts": 2, "mentioned": 2,
            "cited": 1, "total": 5, "share_of_voice": 12.5, "avg_position": 1.5,
            "platforms": {"aio": {"mentioned": 1, "cited": 1, "total": 2},
                          "aim": {"mentioned": 0, "cited": 0, "total": 1},
                          "chatgpt": {"mentioned": 1, "cited": 0, "total": 2}},
            "sov": {"concurrent.nl": 37.5, "andere.nl": 25.0, "bron.nl": 12.5, "derde.nl": 12.5, "klant.nl": 12.5},
        })

    def test_entry_sov_top5_plus_own(self):
        data, _ = compute.build_data(snapshot(), details(MANY_SOURCES), brand="Klant", own_domain=OWN)
        sov = compute.history_entry(data)["sov"]
        self.assertEqual(list(sov), ["d1.nl", "d2.nl", "d3.nl", "d4.nl", "d5.nl", OWN])
        self.assertEqual(sov[OWN], 5.6)

    def test_entry_without_sources(self):
        data, _ = build()
        data.pop("sources")  # data van voor de tijdlijn
        self.assertNotIn("sov", compute.history_entry(data))

    def test_merge_one_per_day_and_limit(self):
        history = [{"date": "2026-12-01", "mentioned": 1}, {"date": "2026-12-03", "mentioned": 2}, "rommel"]
        merged = compute.merge_history(history, {"date": "2026-12-03", "mentioned": 5})
        self.assertEqual(merged, {"runs": [{"date": "2026-12-01", "mentioned": 1}, {"date": "2026-12-03", "mentioned": 5}],
                                  "daily": []})
        self.assertEqual(compute.merge_history(None, None), {"runs": [], "daily": []})
        many = [{"date": f"2026-{m:02d}-{d:02d}"} for m in range(1, 13) for d in range(1, 29)]
        merged = compute.merge_history({"runs": many}, {"date": "2026-12-29"}, limit=120)
        self.assertEqual((len(merged["runs"]), merged["runs"][-1]["date"]), (120, "2026-12-29"))

    def test_merge_daily(self):
        history = {"runs": [{"date": "2026-11-01"}],
                   "daily": [{"date": "2026-11-01", "value": 10}, {"date": "2026-11-02", "value": 20},
                             {"date": "rommel", "value": 1}, {"date": "2026-11-03", "value": None}]}
        merged = compute.merge_history(history, None, daily=[{"date": "2026-11-02", "value": 25.5},
                                                             {"date": "2026-11-04", "value": 30}])
        self.assertEqual(merged["daily"], [{"date": "2026-11-01", "value": 10.0}, {"date": "2026-11-02", "value": 25.5},
                                           {"date": "2026-11-04", "value": 30.0}])
        self.assertEqual(merged["runs"], [{"date": "2026-11-01"}])
        # Zonder nieuwe dagreeks blijft de oude staan (bijv. een run zonder tracking).
        self.assertEqual(compute.merge_history(history, None)["daily"][:2],
                         [{"date": "2026-11-01", "value": 10.0}, {"date": "2026-11-02", "value": 20.0}])
        long = [{"date": (date(2026, 1, 1) + timedelta(days=i)).isoformat(), "value": i} for i in range(130)]
        self.assertEqual(len(compute.merge_daily(long, [])), compute.DAILY_LIMIT)
        self.assertEqual(compute.merge_daily(long, [])[-1]["value"], 129.0)


# Prompt 101 citeert op AI Overviews d1–d9 (plus Google), op ChatGPT d1–d8; prompt 102 op AI Overviews
# alleen klant.nl. Telling: d1–d8 elk 2, d9 1, klant 1 = 18.
MANY_SOURCES = {
    101: [
        record("AIO", "links", 101, full=[link(f"https://d{i}.nl/", i) for i in range(1, 10)]
               + [link("https://www.google.com/maps", 10)]),
        record("ChatGPT", "links", 101, full=[link(f"https://www.d{i}.nl/x", i) for i in range(1, 9)]),
    ],
    102: [record("AIO", "links", 102, full=[link("https://klant.nl/", 1)])],
}


def snapshot_with(trends, platforms=None):
    """De snapshot met andere `trend`-lijsten per prompt-id."""
    prompts = [{**p, "trend": trends.get(p["prompt_id"], p["trend"]), **({"platforms": platforms} if platforms else {})}
               for p in REPORT["urls"][0]["prompts"]]
    return prt_enrich.build_snapshot(OVERVIEW["urls"][1], {**REPORT, "urls": [{**REPORT["urls"][0], "prompts": prompts}]})


def series(start, values):
    """Dagreeks vanaf `start` (YYYY-MM-DD) met `values`."""
    first = date.fromisoformat(start)
    return [{"date": (first + timedelta(days=i)).isoformat(), "value": float(v)} for i, v in enumerate(values)]


class SourcesTest(unittest.TestCase):
    def test_from_fixture(self):
        data, _ = build()
        self.assertEqual(data["sources"], [
            {"domain": "concurrent.nl", "share": 37.5, "prompts": 2, "is_own": False},
            {"domain": "andere.nl", "share": 25.0, "prompts": 2, "is_own": False},
            {"domain": "bron.nl", "share": 12.5, "prompts": 1, "is_own": False},
            {"domain": "derde.nl", "share": 12.5, "prompts": 1, "is_own": False},
            {"domain": OWN, "share": 12.5, "prompts": 1, "is_own": True},
        ])

    def test_top8_plus_own_outside_top_and_google_ignored(self):
        data, _ = compute.build_data(snapshot(), details(MANY_SOURCES), brand="Klant", own_domain=OWN)
        sources = data["sources"]
        self.assertEqual([s["domain"] for s in sources], [f"d{i}.nl" for i in range(1, 9)] + [OWN])
        self.assertEqual((sources[0]["share"], sources[0]["prompts"]), (11.1, 1))
        self.assertEqual(sources[-1], {"domain": OWN, "share": 5.6, "prompts": 1, "is_own": True})
        self.assertFalse(any("google" in s["domain"] for s in sources))

    def test_own_never_cited_and_nothing_cited(self):
        records = {101: [record("AIO", "links", 101, full=[link("https://concurrent.nl/")])], 102: []}
        data, _ = compute.build_data(snapshot(), details(records), brand="Klant", own_domain=OWN)
        self.assertEqual(data["sources"][-1], {"domain": OWN, "share": 0.0, "prompts": 0, "is_own": True})
        data, _ = compute.build_data(snapshot(), {}, brand="Klant", own_domain=OWN)
        self.assertEqual(data["sources"], [])
        self.assertEqual(data["timeline"]["sov_lines"], [])


class DailyTest(unittest.TestCase):
    def test_measured_day(self):
        # 10:00 UTC min 10 uur = 01:00 in Amsterdam: dezelfde dag; min 12 uur = 23:00 de dag ervoor.
        self.assertEqual(compute.measured_day("2026-12-03T10:00:00+00:00", 10), date(2026, 12, 3))
        self.assertEqual(compute.measured_day("2026-12-03T10:00:00+00:00", 12), date(2026, 12, 2))
        self.assertEqual(compute.measured_day("2026-12-03T23:30:00+00:00"), date(2026, 12, 4))

    def test_hours_ago(self):
        records = [{"last_updated_hours_ago": "10"}, {"last_updated_hours_ago": 6}, {"last_updated_hours_ago": ""},
                   {"last_updated_hours_ago": None}, "rommel"]
        self.assertEqual(compute.hours_ago(records), [10.0, 6.0])
        self.assertEqual(compute.hours_ago(None), [])

    def test_alignment(self):
        # Volledige lijst per dag; kortere lijst (dagen met 0% weggevallen) als gemiddelde over het
        # venster; lege lijst telt als 0.
        prompts = [{"trend": [10, 20, 30]}, {"trend": [60]}, {"trend": []}]
        self.assertEqual(compute._daily(prompts, date(2026, 12, 3), False), [
            {"date": "2026-12-01", "value": 10.0},
            {"date": "2026-12-02", "value": 13.3},
            {"date": "2026-12-03", "value": 16.7},
        ])

    def test_never_seen(self):
        self.assertEqual(compute._daily([{"trend": []}], date(2026, 12, 3), False), [])
        self.assertEqual(compute._daily([], date(2026, 12, 3), True), [])
        month = compute._daily([{"trend": []}], date(2026, 12, 3), True)
        self.assertEqual((len(month), month[0], month[-1]),
                         (31, {"date": "2026-11-03", "value": 0.0}, {"date": "2026-12-03", "value": 0.0}))

    def test_in_build_data(self):
        # Prompt 101: [50, 75], prompt 102 nooit gezien (0). De laatste waarde is de meetdag.
        data, _ = compute.build_data(snapshot(), details(), brand="Klant", own_domain=OWN,
                                     fetched_at="2026-12-03T10:00:00+00:00", measured_hours_ago=12)
        self.assertEqual(data["daily"], [{"date": "2026-12-01", "value": 25.0}, {"date": "2026-12-02", "value": 37.5}])
        AiVisibilityData.model_validate(data)

    def test_untracked_prompt_left_out(self):
        snap = snapshot_with({102: [100, 100]})
        snap["prompts"][1]["platforms"] = {p: {"status": "not_added", "count": 0} for p in snap["prompts"][1]["platforms"]}
        data, _ = compute.build_data(snap, details(), brand="Klant", own_domain=OWN, fetched_at="2026-12-03T10:00:00+00:00")
        self.assertEqual([row["value"] for row in data["daily"]], [50.0, 75.0])

    def test_merged_with_history(self):
        history = {"runs": [], "daily": series("2026-11-28", [5, 6, 7, 8, 9])}  # t/m 2026-12-02
        data, _ = compute.build_data(snapshot(), details(), brand="Klant", own_domain=OWN,
                                     fetched_at="2026-12-03T10:00:00+00:00", history=history)
        self.assertEqual(data["daily"], series("2026-11-28", [5, 6, 7, 8, 25, 37.5]))

    def test_old_history_list(self):
        history = [{"date": "2026-11-20", "share_of_voice": 10.0, "mentioned": 1}]
        data, _ = compute.build_data(snapshot(), details(), brand="Klant", own_domain=OWN,
                                     fetched_at="2026-12-03T10:00:00+00:00", history=history)
        self.assertEqual(data["daily"], series("2026-12-02", [25, 37.5]))
        timeline = data["timeline"]
        self.assertEqual(timeline["sov_lines"], [
            {"domain": OWN, "is_own": True, "latest": 12.5},
            {"domain": "concurrent.nl", "is_own": False, "latest": 37.5},
            {"domain": "andere.nl", "is_own": False, "latest": 25.0},
        ])
        # De oude regel heeft geen `sov`: alleen het aandeel van de klant is bekend.
        self.assertEqual(timeline["sov_weeks"], [
            {"week": "2026-W47", "label": "wk 47", "date": "2026-11-20", "values": [10.0, None, None]},
            {"week": "2026-W49", "label": "wk 49", "date": "2026-12-03", "values": [12.5, 37.5, 25.0]},
        ])


class TimelineTest(unittest.TestCase):
    def test_mentioned_weeks_with_band(self):
        # Ma 9 nov (wk 46) t/m zo 29 nov (wk 48): twee weken 30, een week 40.
        daily = series("2026-11-09", [30] * 14 + [40] * 7)
        weeks = compute._mentioned_weeks(daily, compute._spread(daily))
        self.assertEqual(weeks, [
            {"week": "2026-W46", "label": "wk 46", "days": 7, "value": 30.0, "low": 26.4, "high": 33.6},
            {"week": "2026-W47", "label": "wk 47", "days": 7, "value": 30.0, "low": 26.4, "high": 33.6},
            {"week": "2026-W48", "label": "wk 48", "days": 7, "value": 40.0, "low": 36.4, "high": 43.6},
        ])

    def test_without_margin_and_at_most_12_weeks(self):
        weeks = compute._mentioned_weeks(series("2026-12-02", [25, 37.5]), None)
        self.assertEqual(weeks, [{"week": "2026-W49", "label": "wk 49", "days": 2, "value": 31.2, "low": None,
                                  "high": None}])
        daily = series("2026-06-01", [50] * 120)
        weeks = compute._mentioned_weeks(daily, compute._spread(daily))
        self.assertEqual(len(weeks), 12)
        self.assertEqual((weeks[-1]["low"], weeks[-1]["high"]), (50.0, 50.0))  # geen spreiding

    def test_sov_last_run_per_week(self):
        history = {"runs": [
            {"date": "2026-11-23", "sov": {OWN: 5.0, "concurrent.nl": 30.0}},
            {"date": "2026-11-26", "sov": {OWN: 8.0, "concurrent.nl": 31.0, "andere.nl": 20.0}},
        ]}
        data, _ = compute.build_data(snapshot(), details(), brand="Klant", own_domain=OWN,
                                     fetched_at="2026-12-03T10:00:00+00:00", history=history)
        self.assertEqual([(w["label"], w["values"]) for w in data["timeline"]["sov_weeks"]], [
            ("wk 48", [8.0, 31.0, 20.0]),
            ("wk 49", [12.5, 37.5, 25.0]),
        ])


class ReliabilityTest(unittest.TestCase):
    def test_too_few_days(self):
        data, _ = build()
        self.assertIsNone(data["reliability"])
        self.assertEqual(data["reliability_message"], "Nog te weinig gegevens voor een meetmarge: daarvoor zijn 14 "
                                                      "dagen metingen nodig en er zijn 2 dagen gemeten.")
        self.assertEqual(data["timeline"]["mentioned_weeks"][0]["low"], None)
        AiVisibilityData.model_validate(data)

    def test_no_days(self):
        # Nooit gezien en nog geen maand gevolgd (zoals iexist.nl): geen dagreeks.
        data, _ = compute.build_data(snapshot_with({101: []}), details(no_data({101, 102})), brand="Klant",
                                     own_domain=OWN)
        self.assertEqual((data["daily"], data["timeline"]["mentioned_weeks"], data["reliability"]), ([], [], None))
        self.assertIn("ProRankTracker heeft nog geen dagcijfers", data["reliability_message"])
        # Wel al een maand gevolgd: 31 dagen 0%.
        data, _ = compute.build_data(snapshot_with({101: []}), details(), brand="Klant", own_domain=OWN)
        self.assertEqual((len(data["daily"]), {d["value"] for d in data["daily"]}), (31, {0.0}))

    def test_within_margin(self):
        daily = series("2026-11-16", [40, 50] * 7)
        reliability, message = compute._reliability(daily, compute._spread(daily), REPORT["urls"][0]["prompts"], 3, 5)
        self.assertIsNone(message)
        self.assertEqual(reliability, {
            "days": 14,
            "sample": {"prompts": 2, "platforms": 3, "cells": 5, "per_week": 35},
            "margin": 3.8,  # 1,96 × 5,19 / √7
            "settings": "Nederland · Nederlands",
            "reading": "+1,4 punt t.o.v. vorige week valt binnen de marge: geen echte verandering.",
        })

    def test_outside_margin_and_whole_period(self):
        daily = series("2026-11-09", [30] * 14 + [40] * 7)
        reliability, _ = compute._reliability(daily, compute._spread(daily), [], 0, 0)
        self.assertEqual(reliability["margin"], 3.6)
        self.assertEqual(reliability["reading"],
                         "+10,0 punt t.o.v. vorige week valt buiten de marge: een echte stijging. "
                         "Sinds wk 46: +10,0 punt, dat valt buiten de marge: een echte stijging.")
        daily = series("2026-11-09", [40] * 7 + [41] * 7 + [30] * 7)
        reading = compute._reliability(daily, compute._spread(daily), [], 0, 0)[0]["reading"]
        self.assertTrue(reading.startswith("−11,0 punt t.o.v. vorige week valt buiten de marge: een echte daling."))

    def test_margin_from_last_28_days(self):
        # Grote spreiding lang geleden telt niet mee; de laatste 28 dagen zijn constant.
        daily = series("2026-09-01", [0, 100] * 10 + [50] * 28)
        reliability, _ = compute._reliability(daily, compute._spread(daily), [], 0, 0)
        self.assertEqual((reliability["days"], reliability["margin"]), (48, 0.0))
        self.assertTrue(reliability["reading"].startswith("0,0 punt t.o.v. vorige week valt binnen de marge"))

    def test_settings(self):
        prompts = [{"location": "Netherlands", "lang": "NL"}, {"location": "Netherlands", "lang": "nl"},
                   {"location": "Atlantis", "lang": "xx"}, {"location": None, "lang": None}]
        self.assertEqual(compute._settings(prompts), "Nederland · Nederlands, Atlantis · xx")
        self.assertIsNone(compute._settings([]))


class MarginTwoWeeksTest(unittest.TestCase):
    def test_difference_of_two_week_means_uses_sqrt2(self):
        # Verschil 5,0 punt: groter dan de marge (4,3) maar kleiner dan √2 × de marge (6,1).
        daily = series("2026-11-16", [40, 50] * 3 + [40] + [45, 55] * 3 + [45])
        reliability, _ = compute._reliability(daily, compute._spread(daily), [], 0, 0)
        self.assertEqual(reliability["margin"], 4.3)
        self.assertEqual(reliability["reading"],
                         "+5,0 punt t.o.v. vorige week valt binnen de marge: geen echte verandering.")


def brand_row(name, domain=None, position=1, sentiment="neutraal", description="", is_client=False):
    return {"name": name, "domain": domain, "position": position, "sentiment": sentiment,
            "description": description, "is_client": is_client}


def result(brands, mentioned=False, sentiment=None, traits=(), position=None):
    return {"brands": brands, "client": {"mentioned": mentioned, "sentiment": sentiment, "traits": list(traits),
                                         "position": position}}


# Analyse van de vier antwoorden met tekst (102 × ChatGPT heeft geen tekst en wordt niet gelezen).
ANALYSIS = {
    "answers": {
        compute.answer_key("aio", "Antwoord AIO"): result([
            brand_row("Concurrent", "concurrent.nl", 1, "positief", "landelijke keten"),
            brand_row("Klant", OWN, 2, "positief", "persoonlijk", is_client=True),
            brand_row("Koffie Express", None, 3, "neutraal", "klein en lokaal"),
        ], mentioned=True, sentiment="positief", traits=["persoonlijk", "snel"], position=2),
        compute.answer_key("aim", "Antwoord AIM"): result([
            brand_row("Koffie Express", "koffie-express.nl", 1, "positief", "Klein en lokaal"),
            brand_row("Concurrent B.V.", None, 2, "negatief", "duur"),
        ]),
        compute.answer_key("chatgpt", "Antwoord ChatGPT"): result([
            brand_row("Concurrent", "https://www.concurrent.nl/", 1, "positief", "landelijke keten"),
            brand_row("Andere", "andere.nl", 2),
            brand_row("klant.nl", None, 3, "neutraal"),  # de klant, herkend op het domein
        ], mentioned=True, sentiment="neutraal", traits=["WordPress"], position=3),
        compute.answer_key("aio", "Antwoord AIO 2"): result([
            brand_row("Koffie Express", None, 1, "positief", "klein en lokaal"),
            brand_row("Derde", "derde.nl", 2),
        ]),
        "ongebruikt": result([brand_row("Niemand", "niemand.nl")]),
    },
    "topics": {"101": "Koffiekar huren"},
    "state": "partial",
    "message": "Claude kon 1 van de 2 prompts niet lezen.",
}
GOOGLE = {"concurrent.nl", "andere.nl"}


def build_analyzed(**kwargs):
    return build(analysis=ANALYSIS, **kwargs)


class AnalysisTest(unittest.TestCase):
    def test_sentiment_and_position(self):
        data, _ = build_analyzed()
        AiVisibilityData.model_validate(data)
        self.assertEqual(data["kpis"]["sentiment"], {"value": 50.0, "label": "positief", "count": 2})
        self.assertEqual(data["kpis"]["avg_position"], {"value": 2.5, "source": "analysis"})
        self.assertEqual(compute.history_entry(data)["avg_position"], 2.5)
        self.assertEqual((data["analysis_state"], data["analysis_message"]),
                         ("partial", "Claude kon 1 van de 2 prompts niet lezen."))

    def test_competitors_merged(self):
        data, _ = build_analyzed(google_top10=GOOGLE)
        rows = [(r["name"], r["domain"], r["is_own"], r["mentioned"], r["mentioned_pct"], r["avg_position"],
                 r["sentiment"], r["in_google_top10"]) for r in data["competitors"]]
        self.assertEqual(rows, [
            # Concurrent B.V. zonder domein hoort bij concurrent.nl (zelfde naam zonder rechtsvorm).
            ("Concurrent", "concurrent.nl", False, 3, 75.0, 1.3, "positief", True),
            # Koffie Express zonder domein krijgt het domein uit het AI Mode-antwoord.
            ("Koffie Express", "koffie-express.nl", False, 3, 75.0, 1.7, "positief", False),
            ("Klant", OWN, True, 2, 50.0, 2.5, "positief", False),
            ("Andere", "andere.nl", False, 1, 25.0, 2.0, "neutraal", True),
            ("Derde", "derde.nl", False, 1, 25.0, 2.0, "neutraal", False),
        ])
        by_name = {r["name"]: r for r in data["competitors"]}
        self.assertEqual(by_name["Concurrent"]["descriptions"], ["landelijke keten", "duur"])
        self.assertEqual(by_name["Koffie Express"]["descriptions"], ["klein en lokaal"])
        self.assertEqual(by_name["Klant"]["descriptions"], ["persoonlijk"])
        self.assertEqual(data["competitors_note"],
                         "Koffie Express wordt in 75% van de AI-antwoorden genoemd, maar staat niet in de Google top 10 "
                         "voor de zoekwoorden van Klant; in die antwoorden citeert AI vooral concurrent.nl, bron.nl "
                         "en klant.nl.")

    def test_google_unknown(self):
        data, _ = build_analyzed()
        self.assertEqual({r["in_google_top10"] for r in data["competitors"]}, {None})
        self.assertIsNone(data["competitors_note"])

    def test_top8_plus_client(self):
        many = {compute.answer_key("aio", "Antwoord AIO"): result(
            [brand_row(f"Merk {i}", f"merk{i}.nl", i) for i in range(1, 12)])}
        data, _ = build(analysis={"answers": many})
        self.assertEqual([r["name"] for r in data["competitors"]][:8], [f"Merk {i}" for i in range(1, 9)])
        own = data["competitors"][-1]
        self.assertEqual((own["is_own"], own["mentioned"], own["mentioned_pct"], own["avg_position"]),
                         (True, 0, 0.0, None))
        self.assertEqual(len(data["competitors"]), 9)
        self.assertIsNone(data["kpis"]["sentiment"])
        self.assertEqual(data["kpis"]["avg_position"], {"value": None, "source": "analysis"})

    def test_topics(self):
        data, _ = build_analyzed()
        self.assertEqual(data["topics"], [
            {"topic": "Koffiekar huren", "prompts": 1, "visibility": 66.7, "avg_position": 2.5, "sentiment": "positief",
             "strongest_brand": "Concurrent", "strongest_is_own": False},
            {"topic": "Overig", "prompts": 1, "visibility": 0.0, "avg_position": None, "sentiment": None,
             "strongest_brand": "Derde", "strongest_is_own": False},
        ])

    def test_summary_names_brands(self):
        data, _ = build_analyzed()
        first, second = data["prompts"]
        self.assertEqual(first["summary"], "Genoemd door AI Overviews en ChatGPT · eigen link: klant.nl/koffiekar")
        self.assertEqual(second["summary"], "Genoemd: Koffie Express en Derde")

    def test_answers(self):
        _, answers = build_analyzed()
        aio, aim, chatgpt = answers["101"]["platforms"]
        self.assertEqual({k: aio[k] for k in ("analyzed", "sentiment", "traits", "position", "brands_count")},
                         {"analyzed": True, "sentiment": "positief", "traits": ["persoonlijk", "snel"], "position": 2,
                          "brands_count": 3})
        self.assertEqual((aim["sentiment"], aim["traits"], aim["position"], aim["brands_count"]), (None, [], None, 2))
        self.assertEqual((chatgpt["position"], chatgpt["brands_count"]), (3, 3))
        not_read = answers["102"]["platforms"][1]
        self.assertEqual((not_read["analyzed"], not_read["brands_count"], not_read["sentiment"]), (False, None, None))
        for detail in answers.values():
            PromptDetail.model_validate(detail)

    def test_earlier_ranks_in_answers(self):
        records = {101: [{**r, "yesterdayrank": "3"} if r["ai_type"] == "mentions" and r["engine"] == "AIO" else r
                         for r in RECORDS[101]], 102: RECORDS[102]}
        _, answers = compute.build_data(snapshot(), details(records), brand="Klant", own_domain=OWN)
        aio = answers["101"]["platforms"][0]
        self.assertEqual((aio["rank_yesterday"], aio["measured_yesterday"], aio["rank_month_ago"],
                          aio["measured_month_ago"]), (3, True, 3, True))

    def test_google_top10_domains(self):
        raw = {"top10": {"www.concurrent.nl": {"keywords": ["koffiekar"]}, "leeg.nl": {"keywords": []}},
               "serps": {"koffiekar": [{"domain": "andere.nl", "position": 3}]},
               "prt": {"state": "ok", "rows": [{"keyword": "koffiekar", "rank": 4}]}}
        self.assertEqual(compute.google_top10_domains(raw, OWN), {"concurrent.nl", "andere.nl", OWN})
        raw["prt"]["rows"][0]["rank"] = 14
        self.assertEqual(compute.google_top10_domains(raw, OWN), {"concurrent.nl", "andere.nl"})
        self.assertIsNone(compute.google_top10_domains(None, OWN))
        self.assertIsNone(compute.google_top10_domains({}, OWN))
        self.assertIsNone(compute.google_top10_domains({"top10": "rommel"}, OWN))

    def test_brand_helpers(self):
        self.assertEqual(compute.name_key("Rank Meester B.V."), "rankmeester")
        self.assertEqual(compute.name_key("rankmeester.nl"), "rankmeester")
        self.assertEqual(compute.brand_domain("https://www.Rankmeester.nl/over"), "rankmeester.nl")
        self.assertIsNone(compute.brand_domain("Rank Meester"))
        self.assertIsNone(compute.brand_domain("Bol"))
        self.assertTrue(compute.is_client_brand("Klant B.V.", None, brand="Klant", own_domain=OWN))
        self.assertTrue(compute.is_client_brand("Iets", "https://klant.nl/", brand="Klant", own_domain=OWN))
        self.assertFalse(compute.is_client_brand("Klantenservice", None, brand="Klant", own_domain=OWN))


class OldDataTest(unittest.TestCase):
    def test_data_without_new_fields_validates(self):
        data, _ = build()
        for key in ("sources", "daily", "timeline", "reliability", "reliability_message"):
            data.pop(key)
        model = AiVisibilityData.model_validate(data)
        self.assertEqual((model.sources, model.daily, model.timeline, model.reliability), ([], [], None, None))

    def test_data_without_analysis_fields_validates(self):
        data, answers = build()
        for key in ("competitors", "competitors_note", "topics", "analysis_state", "analysis_message"):
            data.pop(key)
        data["kpis"]["sentiment"] = None
        data["kpis"]["avg_position"] = {"value": 1.5}
        model = AiVisibilityData.model_validate(data)
        self.assertEqual((model.competitors, model.topics, model.analysis_state, model.kpis.avg_position.source),
                         ([], [], None, None))
        platform = dict(answers["101"]["platforms"][0])
        for key in ("rank_yesterday", "sentiment", "traits", "position", "brands_count", "analyzed"):
            platform.pop(key)
        detail = PromptDetail.model_validate({**answers["101"], "platforms": [platform]})
        self.assertEqual((detail.platforms[0].traits, detail.platforms[0].analyzed), ([], False))


if __name__ == "__main__":
    unittest.main()
