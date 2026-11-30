"""Rekenregels van Zoekwoorden › Zoekwoorddetail (features/keywords/services/detail_compute.py),
de helper `ads_and_local_pack` van de Ahrefs-client en het paginatype `gids`. Puur, geen netwerk.
"""
import unittest

from app.features.competitor_analysis.services import pipeline
from app.features.keywords.detail_schemas import HistoryPoint, TopResult
from app.features.keywords.services import detail_compute as compute
from app.services.ahrefs.client import AhrefsResult, ads_and_local_pack

SERP_ROWS = [
    {"position": 1, "type": ["paid_top"], "url": "https://ads1.nl/", "title": "Ad 1"},
    {"position": 1, "type": ["paid_top", "paid_sitelink"], "url": "https://ads1.nl/sub", "title": "Ad 1 sub"},
    {"position": 2, "type": ["paid_top"], "url": "https://ads2.nl/", "title": "Ad 2"},
    {"position": 3, "type": ["ai_overview"], "url": None},
    {"position": 3, "type": ["ai_overview_sitelink"], "url": "https://www.a.nl/gids/", "title": "A"},
    {"position": 3, "type": ["ai_overview_sitelink"], "url": "https://c.nl/x", "title": "C"},
    {"position": 3, "type": ["ai_overview_sitelink"], "url": "https://klant.nl/dienst", "title": "K"},
    {"position": 4, "type": ["organic"], "url": "https://a.nl/gids", "title": "Gids A", "page_type": "/Article/How_to",
     "domain_rating": 40, "url_rating": 12, "refdomains": 30, "traffic": 900, "update_date": "2026-11-20"},
    {"position": 5, "type": ["question"], "url": None, "title": "Wat kost het?"},
    {"position": 6, "type": ["organic"], "url": "https://b.nl/", "title": "B", "page_type": "/Core_Page,/Core_Page/Homepage",
     "domain_rating": 20, "url_rating": 8, "refdomains": 10, "traffic": 300},
    {"position": 7, "type": ["local_pack"], "url": None},
    {"position": 8, "type": ["organic"], "url": "https://c.nl/x", "title": "C", "page_type": "/Listing_Collection/Comparison",
     "domain_rating": 70, "url_rating": 30, "refdomains": 500, "traffic": 5000},
    {"position": 9, "type": ["organic"], "url": "https://klant.nl/dienst", "title": "Klant",
     "page_type": "/Landing_Page/Service_Page", "domain_rating": 15, "url_rating": 5, "refdomains": 4, "traffic": 50},
    {"position": 10, "type": ["organic"], "url": "https://d.nl/blog/x", "title": "D", "page_type": "/Article/Blog_Post",
     "domain_rating": 30, "url_rating": 10, "refdomains": 20, "traffic": 100},
]


def history(values, start_year=2024, start_month=11):
    points = []
    year, month = start_year, start_month
    for value in values:
        points.append(HistoryPoint(month=f"{year:04d}-{month:02d}", volume=value))
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return points


class HistoryTests(unittest.TestCase):
    def test_history_points_parses_sorts_and_dedupes(self):
        raw = [
            {"date": "2025-02-01T00:00:00Z", "volume": 20},
            {"date": "2025-01-01", "volume": 10},
            {"month": "2025-03", "searches": 30},
            {"year": 2025, "month": 4, "value": 40},
            {"date": "2025-01-01", "volume": 11},  # dezelfde maand: laatste wint
            {"date": "onzin", "volume": 5},
            "geen object",
        ]
        points = compute.history_points(raw)
        self.assertEqual([(p.month, p.volume) for p in points],
                         [("2025-01", 11), ("2025-02", 20), ("2025-03", 30), ("2025-04", 40)])
        self.assertEqual(compute.history_points(None), [])

    def test_history_points_keeps_last_24(self):
        raw = [{"date": f"{2023 + i // 12}-{i % 12 + 1:02d}-01", "volume": i} for i in range(30)]
        points = compute.history_points(raw)
        self.assertEqual(len(points), 24)
        self.assertEqual(points[0].month, "2023-07")
        self.assertEqual(points[-1].month, "2025-06")

    def test_yoy(self):
        self.assertEqual(compute.yoy_pct(history([100] * 12 + [120] * 12)), 20.0)
        self.assertEqual(compute.yoy_pct(history([200] * 12 + [150] * 12)), -25.0)
        # Te kort, een gat of nul vorig jaar: onbekend.
        self.assertIsNone(compute.yoy_pct(history([100] * 23)))
        self.assertIsNone(compute.yoy_pct(history([100] * 11 + [None] + [100] * 12)))
        self.assertIsNone(compute.yoy_pct(history([0] * 12 + [10] * 12)))

    def test_season_peak_and_publish_month(self):
        # Nov 2024 .. okt 2026: piek in mei (1000) en juni (800), rest 100.
        values = []
        for point in history([0] * 24):
            month = int(point.month[5:])
            values.append(1000 if month == 5 else 800 if month == 6 else 100)
        season = compute.season(history(values))
        self.assertEqual(season.peak_months, [5, 6])
        self.assertEqual(season.publish_by_month, 3)  # mei − 2

    def test_season_max_two_peaks_and_wrap(self):
        values = []
        for point in history([0] * 24):
            month = int(point.month[5:])
            values.append({12: 900, 1: 1000, 2: 700}.get(month, 100))
        season = compute.season(history(values))
        self.assertEqual(season.peak_months, [1, 12])  # de twee hoogste
        self.assertEqual(season.publish_by_month, 10)  # december is de vroegste: december − 2

    def test_season_flat_has_no_peak(self):
        season = compute.season(history([100] * 24))
        self.assertEqual((season.peak_months, season.publish_by_month), ([], None))
        self.assertEqual(compute.season([]).peak_months, [])


class LabelTests(unittest.TestCase):
    def test_kd_label(self):
        cases = {0: "heel makkelijk", 10: "heel makkelijk", 11: "makkelijk", 30: "makkelijk", 31: "gemiddeld",
                 50: "gemiddeld", 51: "moeilijk", 70: "moeilijk", 71: "zeer moeilijk", 100: "zeer moeilijk"}
        for kd, label in cases.items():
            self.assertEqual(compute.kd_label(kd), label, kd)
        self.assertIsNone(compute.kd_label(None))

    def test_cpc_label(self):
        self.assertEqual(compute.cpc_label(4), "veel adverteerders")
        self.assertEqual(compute.cpc_label(3), "veel adverteerders")
        self.assertEqual(compute.cpc_label(2), "enkele adverteerders")
        self.assertEqual(compute.cpc_label(1), "enkele adverteerders")
        self.assertEqual(compute.cpc_label(0), "geen advertenties")
        self.assertIsNone(compute.cpc_label(None))

    def test_intents(self):
        primary, all_ = compute.intents({"informational": True, "commercial": True, "branded": False, "local": True})
        self.assertEqual(primary, "commercial")
        self.assertEqual(all_, ["informational", "commercial", "local"])
        self.assertEqual(compute.intents({"branded": True}), (None, ["branded"]))
        self.assertEqual(compute.intents(None), (None, []))

    def test_metrics_converts_cpc_and_labels(self):
        row = {"keyword": "x", "volume": 1200, "difficulty": 42, "cpc": 250, "traffic_potential": 3000,
               "parent_topic": " seo  bureau ",
               "volume_monthly_history": [{"date": f"{2024 + (i + 10) // 12}-{(i + 10) % 12 + 1:02d}-01",
                                           "volume": 100 if i < 12 else 110} for i in range(24)]}
        m = compute.metrics(row, ads_top=3, usd_eur_rate=0.9)
        self.assertEqual((m.volume, m.kd, m.kd_label, m.cpc_eur), (1200, 42, "gemiddeld", 2.25))
        self.assertEqual((m.traffic_potential, m.parent_topic), (3000, "seo bureau"))
        self.assertEqual((m.ads_top, m.cpc_label, m.volume_yoy_pct), (3, "veel adverteerders", 10.0))
        empty = compute.metrics(None, ads_top=None, usd_eur_rate=0.9)
        self.assertIsNone(empty.volume)
        self.assertIsNone(empty.cpc_label)

    def test_overview_row_matches_keyword(self):
        rows = [{"keyword": "andere"}, {"keyword": "SEO  Bureau", "volume": 5}]
        self.assertEqual(compute.overview_row(rows, "seo bureau")["volume"], 5)
        self.assertEqual(compute.overview_row([{"keyword": "x"}], "y")["keyword"], "x")
        self.assertIsNone(compute.overview_row([], "y"))


class SerpTests(unittest.TestCase):
    def setUp(self):
        self.result = AhrefsResult(rows=SERP_ROWS)
        self.facts = pipeline.serp_facts(self.result, top_n=10, target_url=None, customer_root="klant.nl",
                                         with_serp=True, with_authority=True)
        self.top = compute.top10(self.result, customer_root="klant.nl",
                                 words={"https://a.nl/gids": 1800, "https://b.nl/": 600, "https://d.nl/blog/x": 1200})

    def test_ads_and_local_pack(self):
        self.assertEqual(ads_and_local_pack(self.result), (2, True))  # sitelink van een advertentie telt niet
        self.assertEqual(ads_and_local_pack(AhrefsResult(rows=[{"position": 1, "type": ["organic"], "url": "x"}])),
                         (0, False))

    def test_top10_rows(self):
        self.assertEqual([r.position for r in self.top], [1, 2, 3, 4, 5])
        first = self.top[0]
        self.assertEqual((first.domain, first.page_type, first.traffic, first.words, first.url_rating),
                         ("a.nl", "gids", 900, 1800, 12.0))
        self.assertEqual(self.top[1].page_type, "homepage")
        self.assertEqual((self.top[2].page_type, self.top[2].is_aggregator, self.top[2].words),
                         ("vergelijker", True, None))
        self.assertEqual((self.top[3].is_own, self.top[3].page_type), (True, "dienst"))
        self.assertEqual(self.top[4].page_type, "blog")

    def test_ai_overview_cites_top5(self):
        # a.nl/gids (met www. en slash) en c.nl/x staan in de top 5 en worden geciteerd; klant.nl ook.
        self.assertEqual(compute.cites_top(self.top, ["https://www.a.nl/gids/", "https://c.nl/x"]), 2)
        info = compute.serp_info(self.result, self.facts, self.top, customer_root="klant.nl")
        self.assertTrue(info.ai_overview)
        self.assertEqual(info.ai_overview_cites_top5, 3)
        self.assertTrue(info.own_cited)
        self.assertEqual([s.domain for s in info.ai_overview_sources], ["a.nl", "c.nl", "klant.nl"])
        self.assertEqual(info.paa_questions, ["Wat kost het?"])
        self.assertEqual((info.ads_top, info.local_pack, info.date), (2, True, "2026-11-20"))
        # Alleen de top 5 telt.
        self.assertEqual(compute.cites_top(self.top, ["https://d.nl/blog/x"], top_n=4), 0)

    def test_serp_info_uses_overview_features_as_fallback(self):
        result = AhrefsResult(rows=[r for r in SERP_ROWS if r["type"] == ["organic"]])
        facts = pipeline.serp_facts(result, top_n=10, target_url=None, customer_root=None,
                                    with_serp=True, with_authority=True)
        info = compute.serp_info(result, facts, compute.top10(result, customer_root=None), customer_root=None,
                                 overview_features=["paid_top", "local_pack", "ai_overview"])
        self.assertEqual((info.ads_top, info.local_pack, info.ai_overview), (1, True, True))
        self.assertEqual(info.ai_overview_cites_top5, 0)
        info = compute.serp_info(result, facts, [], customer_root=None)
        self.assertEqual((info.ads_top, info.local_pack, info.ai_overview, info.own_cited), (0, False, False, False))

    def test_median_without_own_and_aggregators(self):
        median = compute.median(self.top)
        # Meegeteld: a.nl (40/12/30/1800), b.nl (20/8/10/600), d.nl (30/10/20/1200).
        self.assertEqual(median.count, 3)
        self.assertEqual((median.domain_rating, median.url_rating, median.refdomains, median.words),
                         (30.0, 10.0, 20.0, 1200.0))

    def test_median_needs_three_values(self):
        rows = [TopResult(position=i, url=f"https://x{i}.nl/", domain=f"x{i}.nl", domain_rating=10 * i,
                          words=None if i > 2 else 500) for i in (1, 2, 3)]
        median = compute.median(rows)
        self.assertEqual((median.domain_rating, median.words, median.count), (20.0, None, 3))


class PageTypeTests(unittest.TestCase):
    def test_guides_only_when_asked(self):
        self.assertEqual(pipeline.page_type_from_ahrefs("/Article/How_to", guides=True), "gids")
        self.assertEqual(pipeline.page_type_from_ahrefs("/Article/Guide", guides=True), "gids")
        self.assertEqual(pipeline.page_type_from_ahrefs("/Article/Blog_Post", guides=True), "blog")
        # Dienst, vergelijker en homepage gaan voor.
        self.assertEqual(pipeline.page_type_from_ahrefs("/Landing_Page/Service_Page,/Article/How_to", guides=True),
                         "dienst")
        self.assertEqual(pipeline.page_type_from_ahrefs("/Core_Page/Homepage", guides=True), "homepage")
        self.assertEqual(pipeline.page_type_from_ahrefs(None, guides=True), "overig")
        # De concurrentieanalyse kent `gids` niet: zonder vlag blijft het `blog`.
        self.assertEqual(pipeline.page_type_from_ahrefs("/Article/How_to"), "blog")
        self.assertEqual(pipeline.page_type_from_ahrefs("/Article/Guide"), "blog")


if __name__ == "__main__":
    unittest.main()
