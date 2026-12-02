"""Rekenregels van het scherm Clusters (features/keywords/services/cluster_compute.py). Puur.

Scenario (klant.nl):
- "seo bureau" (1000) en "seo uitbesteden" (880) en "seo specialist" (500) delen ≥ 4 top
  10-URL's → één cluster met kern "seo bureau". Doelpagina /seo (1500 volume), "seo specialist"
  rankt met /blog/seo → verkeerde pagina. "seo uitbesteden" wisselt in Search Console tussen
  /seo en /blog/seo-uitbesteden → kannibalisatie.
- "webdesign" (700) en "website laten maken" (600) delen 4 URL's, geen van beide rankt →
  cluster zonder doelpagina.
- "logo ontwerp" (300) deelt 3 URL's met "webdesign" (onder de drempel) → los.
- "hosting" (None) heeft geen SERP → los.
"""
import unittest

from app.features.keywords.services import cluster_compute as compute

WEEKS = [{"key": f"2026-W{n}", "label": f"wk {n}", "start": start} for n, start in [
    (43, "2026-10-19"), (44, "2026-10-26"), (45, "2026-11-02"), (46, "2026-11-09"), (47, "2026-11-16"),
    (48, "2026-11-23")]]


def kw(keyword, volume, position=None, url=None):
    return {"keyword": keyword, "keyword_key": keyword.casefold(), "volume": volume, "position": position,
            "ranking_url": url}


def serp(*urls):
    return {"keyword": "x", "urls": list(urls), "fetched_at": "2026-12-01T00:00:00+00:00"}


SEO = ["https://a.nl/seo", "https://b.nl/seo/", "https://www.c.nl/seo", "https://d.nl/", "https://e.nl/x"]
WEB = ["https://w1.nl/", "https://w2.nl/", "https://w3.nl/", "https://w4.nl/", "https://w5.nl/"]

KEYWORDS = [
    kw("hosting", None, 30, "https://klant.nl/hosting"),
    kw("logo ontwerp", 300),
    kw("seo specialist", 500, 12, "https://klant.nl/blog/seo"),
    kw("seo uitbesteden", 880, 8, "https://www.klant.nl/seo/"),
    kw("website laten maken", 600),
    kw("webdesign", 700),
    kw("seo bureau", 1000, 2, "https://klant.nl/seo"),
]
SERPS = {
    "seo bureau": serp(*SEO, "https://f.nl/"),
    # schrijfwijze verschilt, genormaliseerd gelijk
    "seo uitbesteden": serp("http://a.nl/seo/", "https://b.nl/seo", "https://c.nl/seo", "https://d.nl", "https://z.nl/"),
    "seo specialist": serp(*SEO[1:], "https://y.nl/"),
    "webdesign": serp(*WEB),
    "website laten maken": serp(*WEB[:4], "https://q.nl/"),
    "logo ontwerp": serp(*WEB[:3], "https://l1.nl/", "https://l2.nl/"),
}


def day(week, offset=0):
    from datetime import date, timedelta
    return (date.fromisoformat(WEEKS[week]["start"]) + timedelta(days=offset)).isoformat()


def row(week, page, impressions, position, offset=0):
    return {"date": day(week, offset), "page": page, "impressions": impressions, "clicks": 0, "position": position}


# "seo uitbesteden": /seo wint week 0, 1, 3, 5; /blog/seo-uitbesteden wint week 2 en 4.
GSC_ROWS = {
    "seo uitbesteden": [
        row(0, "https://klant.nl/seo", 100, 8.0), row(0, "https://klant.nl/blog/seo-uitbesteden", 20, 15.0),
        row(1, "https://klant.nl/seo", 60, 8.0), row(1, "https://klant.nl/seo", 40, 9.0, offset=2),
        row(2, "https://klant.nl/blog/seo-uitbesteden", 80, 14.0), row(2, "https://klant.nl/seo", 30, 9.0),
        row(3, "https://klant.nl/seo", 90, 7.0),
        row(4, "https://klant.nl/blog/seo-uitbesteden", 70, 13.0),
        row(5, "https://klant.nl/seo", 50, 8.0),
        row(5, "https://klant.nl/onbekend", 5, 40.0, offset=10),  # buiten de periode: telt niet
    ],
    # Maar één pagina bovenaan: geen kannibalisatie.
    "seo bureau": [row(w, "https://klant.nl/seo", 200, 2.0) for w in range(6)],
}


def raw(**kwargs):
    args = {"weeks": WEEKS, "gsc_state": "ok", "gsc_rows": GSC_ROWS, "skipped_keywords": ["hosting"]}
    args.update(kwargs)
    return compute.build_raw(KEYWORDS, SERPS, **args)


class HelpersTest(unittest.TestCase):
    def test_slug_and_short_url(self):
        self.assertEqual(compute.slugify("Café  Zoetermeer/Noord"), "cafe-zoetermeer-noord")
        self.assertEqual(compute.short_url("https://www.klant.nl/seo/"), "/seo")
        self.assertEqual(compute.short_url("https://klant.nl"), "/")
        self.assertEqual(compute.short_url("klant.nl/a?b=1"), "/a?b=1")

    def test_issue_key(self):
        key = compute.issue_key("wrong_page", "seo", ["https://www.klant.nl/b/", "http://klant.nl/a"])
        self.assertEqual(len(key), 16)
        self.assertTrue(all(c in "0123456789abcdef" for c in key))
        # Volgorde en schrijfwijze maken niet uit, type wel.
        self.assertEqual(key, compute.issue_key("wrong_page", "seo", ["klant.nl/a", "https://klant.nl/b"]))
        self.assertNotEqual(key, compute.issue_key("cannibalization", "seo", ["klant.nl/a", "klant.nl/b"]))

    def test_points_and_score(self):
        self.assertEqual([compute.position_points(p) for p in (1, 3, 4, 10, 11, 20, 21, 100, None)],
                         [100, 100, 70, 70, 40, 40, 15, 15, 0])
        rows = [{"volume": 900, "position": 2}, {"volume": 100, "position": None}, {"volume": None, "position": 5}]
        # (900×100 + 100×0 + 1×70) / 1001 = 89,98 → 90; min 10 per open probleem.
        self.assertEqual(compute.cluster_score(rows, 0), 90)
        self.assertEqual(compute.cluster_score(rows, 2), 70)
        self.assertEqual(compute.cluster_score(rows, 20), 0)
        self.assertEqual(compute.cluster_score([], 0), 0)


class ClusterTest(unittest.TestCase):
    def test_grouping(self):
        clusters = compute.build_clusters(KEYWORDS, SERPS)
        self.assertEqual([(c["id"], c["name"], c["is_rest"]) for c in clusters], [
            ("seo-bureau", "seo bureau", False),
            ("webdesign", "webdesign", False),
            ("losse-zoekwoorden", "Losse zoekwoorden", True),
        ])
        self.assertEqual([k["keyword"] for k in clusters[0]["keywords"]],
                         ["seo bureau", "seo uitbesteden", "seo specialist"])
        self.assertEqual([k["keyword"] for k in clusters[1]["keywords"]], ["webdesign", "website laten maken"])
        # Zonder SERP (volume None) achteraan in het restcluster.
        self.assertEqual([k["keyword"] for k in clusters[2]["keywords"]], ["logo ontwerp", "hosting"])

    def test_target_url(self):
        clusters = compute.build_clusters(KEYWORDS, SERPS)
        self.assertEqual(clusters[0]["target_url"], "https://klant.nl/seo")  # 1000 + 880 op /seo
        self.assertIsNone(clusters[1]["target_url"])
        self.assertIsNone(clusters[2]["target_url"])

    def test_core_not_chained(self):
        # b deelt 4 met a, c deelt 4 met b maar niet met a: c wordt geen lid via b.
        keywords = [kw("a", 300), kw("b", 200), kw("c", 100)]
        serps = {"a": serp("1.nl", "2.nl", "3.nl", "4.nl"), "b": serp("1.nl", "2.nl", "3.nl", "4.nl", "5.nl"),
                 "c": serp("2.nl", "3.nl", "4.nl", "5.nl", "6.nl")}
        clusters = compute.build_clusters(keywords, serps)
        self.assertEqual([[k["keyword"] for k in c["keywords"]] for c in clusters], [["a", "b"], ["c"]])
        self.assertTrue(clusters[1]["is_rest"])

    def test_unique_ids(self):
        keywords = [kw("SEO bureau", 300), kw("seo-bureau", 200), kw("x", 100), kw("y", 50)]
        serps = {"seo bureau": serp("1.nl", "2.nl", "3.nl", "4.nl"), "x": serp("1.nl", "2.nl", "3.nl", "4.nl"),
                 "seo-bureau": serp("5.nl", "6.nl", "7.nl", "8.nl"), "y": serp("5.nl", "6.nl", "7.nl", "8.nl")}
        self.assertEqual([c["id"] for c in compute.build_clusters(keywords, serps)], ["seo-bureau", "seo-bureau-2"])

    def test_empty(self):
        self.assertEqual(compute.build_clusters([], {}), [])


class CannibalizationTest(unittest.TestCase):
    def test_weekly_pages(self):
        weeks, totals = compute.weekly_pages(GSC_ROWS["seo uitbesteden"], WEEKS)
        self.assertEqual(weeks[1], {"week_key": "2026-W44", "label": "wk 44", "url": "https://klant.nl/seo",
                                    "position": 8.4, "impressions": 100})
        self.assertEqual(weeks[2]["url"], "https://klant.nl/blog/seo-uitbesteden")
        self.assertEqual(len(weeks), 6)
        self.assertNotIn("klant.nl/onbekend", totals)

    def test_detected(self):
        found = compute.cannibalization(GSC_ROWS["seo uitbesteden"], WEEKS)
        self.assertEqual(found["urls"], ["https://klant.nl/seo", "https://klant.nl/blog/seo-uitbesteden"])
        # /seo: (100×8 + 60×8 + 40×9 + 30×9 + 90×7 + 50×8) / 370 = 7,95 → 8; blog: 13,7 → 14.
        self.assertEqual(found["positions"], [8, 14])

    def test_not_detected(self):
        self.assertIsNone(compute.cannibalization(GSC_ROWS["seo bureau"], WEEKS))
        self.assertIsNone(compute.cannibalization([], WEEKS))
        # Een week met minder dan MIN_WEEK_IMPRESSIONS telt niet als wisseling.
        rows = [row(0, "https://klant.nl/a", 50, 5.0), row(1, "https://klant.nl/b", 2, 30.0)]
        self.assertIsNone(compute.cannibalization(rows, WEEKS))


class RawTest(unittest.TestCase):
    def test_issues(self):
        data = raw()
        self.assertEqual(data["keyword_count"], 7)
        self.assertEqual(data["gsc_state"], "ok")
        self.assertIsNone(data["gsc_message"])
        self.assertEqual([w["key"] for w in data["weeks"]], [w["key"] for w in WEEKS])
        issues = data["issues"]
        self.assertEqual([(i["type"], i["keyword"], i["cluster_id"]) for i in issues], [
            ("cannibalization", "seo uitbesteden", "seo-bureau"),
            ("wrong_page", "seo specialist", "seo-bureau"),
        ])
        cannibal, wrong = issues
        self.assertEqual(cannibal["title"], "2 pagina’s concurreren om “seo uitbesteden”")
        self.assertEqual(cannibal["explanation"], "Google wisselt tussen /seo en /blog/seo-uitbesteden. Daardoor "
                                                  "bouwt geen van beide pagina’s een stabiele positie op.")
        self.assertIsNone(cannibal["advice"])
        self.assertEqual(len(cannibal["weeks"]), 6)
        self.assertEqual(cannibal["key"], compute.issue_key("cannibalization", "seo uitbesteden", cannibal["urls"]))
        self.assertEqual(wrong["urls"], ["https://klant.nl/blog/seo", "https://klant.nl/seo"])
        self.assertEqual(wrong["weeks"], [])
        self.assertIn("/blog/seo op positie 12", wrong["explanation"])
        # De SERP's gaan mee voor hergebruik; alleen van de huidige zoekwoorden.
        self.assertEqual(set(data["serps"]), set(SERPS))
        self.assertEqual(data["skipped_keywords"], ["hosting"])
        self.assertFalse(data["ai_used"])

    def test_without_search_console(self):
        data = raw(gsc_state="no_property", gsc_message="Niet in Search Console.", gsc_rows=None)
        self.assertEqual(data["weeks"], [])
        self.assertEqual(data["gsc_message"], "Niet in Search Console.")
        # Geen kannibalisatie meer, dus "seo uitbesteden" rankt gewoon op de doelpagina.
        self.assertEqual([i["type"] for i in data["issues"]], ["wrong_page"])

    def test_stale_serps_dropped(self):
        serps = dict(SERPS, oud=serp("1.nl"))
        self.assertNotIn("oud", compute.build_raw(KEYWORDS, serps, weeks=WEEKS, gsc_state="ok")["serps"])


class ViewTest(unittest.TestCase):
    def test_open_issues(self):
        data = raw()
        view = compute.build_view(data, [], {})
        self.assertEqual(set(view), {"weeks", "gsc_state", "gsc_message", "summary", "clusters", "issues"})
        self.assertEqual(view["summary"], {"keyword_count": 7, "cluster_count": 2, "cannibalization_count": 1,
                                           "wrong_page_count": 1, "skipped_keywords": ["hosting"]})
        seo = view["clusters"][0]
        self.assertEqual((seo["keyword_count"], seo["volume_total"], seo["avg_position"], seo["open_issue_count"],
                          seo["shared_urls"]), (3, 2380, 7.3, 2, 4))
        # (1000×100 + 880×70 + 500×40) / 2380 = 76,3 - 20 = 56.
        self.assertEqual(seo["score"], 56)
        statuses = {k["keyword"]: (k["status"], k["competing"], k["issue_key"] is not None) for k in seo["keywords"]}
        self.assertEqual(statuses["seo bureau"], ("ok", None, False))
        self.assertEqual(statuses["seo uitbesteden"], ("cannibalization", {
            "positions": [8, 14], "urls": ["https://klant.nl/seo", "https://klant.nl/blog/seo-uitbesteden"]}, True))
        self.assertEqual(statuses["seo specialist"], ("wrong_page", None, True))
        web = view["clusters"][1]
        self.assertEqual((web["target_url"], web["avg_position"], web["score"]), (None, None, 0))
        self.assertEqual({k["status"] for k in web["keywords"]}, {"no_ranking"})
        rest = view["clusters"][2]
        self.assertTrue(rest["is_rest"])
        self.assertEqual([k["status"] for k in rest["keywords"]], ["no_ranking", "ok"])
        self.assertEqual([(i["resolved"], i["task_id"]) for i in view["issues"]], [(False, None), (False, None)])

    def test_resolved_and_tasks(self):
        data = raw()
        cannibal, wrong = data["issues"]
        view = compute.build_view(data, [cannibal["key"]], {wrong["key"]: "kaart-1"})
        self.assertEqual(view["summary"]["cannibalization_count"], 0)
        self.assertEqual(view["summary"]["wrong_page_count"], 1)
        keyword = next(k for k in view["clusters"][0]["keywords"] if k["keyword"] == "seo uitbesteden")
        self.assertEqual((keyword["status"], keyword["competing"], keyword["issue_key"]), ("ok", None, None))
        self.assertEqual(view["clusters"][0]["open_issue_count"], 1)
        self.assertEqual(view["clusters"][0]["score"], 66)
        self.assertEqual([(i["resolved"], i["task_id"]) for i in view["issues"]], [(True, None), (False, "kaart-1")])
        # De ruwe data blijft ongewijzigd.
        self.assertIsNone(data["issues"][0].get("resolved"))

    def test_empty(self):
        view = compute.build_view(None, None, None)
        self.assertEqual(view, compute.empty_view())
        self.assertIsNone(view["gsc_state"])


if __name__ == "__main__":
    unittest.main()
