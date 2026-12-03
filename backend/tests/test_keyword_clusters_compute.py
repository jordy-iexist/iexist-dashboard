"""Rekenregels van het scherm Clusters (features/keywords/services/cluster_compute.py). Puur.

Scenario (klant.nl, "Klant BV"):
- Gevolgd (PRT): "seo bureau" (1000, #2 /seo), "seo uitbesteden" (880, #8 /seo), "seo specialist"
  (500, #12 /blog/seo), "webdesign" (700, niet gevonden), "website laten maken" (600, niet gevonden).
- Search Console (90 dagen): "seo uitbesteden" op /seo (300) én /blog/seo-uitbesteden (120) →
  kannibalisatiekandidaat; "seo bureau" vooral /seo (de 20 op /blog/x is < 20%); "webdesign ermelo"
  alleen in Search Console; "klant bv" is merk; "hoe werkt seo" staat op positie 60; "logo ontwerp"
  past in geen cluster.
- Indeling: "SEO" (doelpagina /seo), "Webdesign" (webdesign ermelo → /webdesign-ermelo, de andere
  twee zonder geschikte pagina), "logo ontwerp" in Overig.
"""
import unittest
from datetime import date, timedelta

from app.features.keywords.services import cluster_compute as compute
from app.features.keywords.services.cluster_compute import ClusterDef, ClusterGrouping

WEEKS = [{"key": f"2026-W{n}", "label": f"wk {n}", "start": start} for n, start in [
    (43, "2026-10-19"), (44, "2026-10-26"), (45, "2026-11-02"), (46, "2026-11-09"), (47, "2026-11-16"),
    (48, "2026-11-23")]]


def prt(keyword, volume, position=None, url=None):
    return {"keyword": keyword, "keyword_key": keyword.casefold(), "volume": volume, "position": position,
            "ranking_url": url}


def q(query, page, impressions, position, clicks=0):
    return {"query": query, "page": page, "impressions": float(impressions), "clicks": float(clicks),
            "position": float(position)}


TRACKED = [
    prt("seo bureau", 1000, 2, "https://klant.nl/seo"),
    prt("seo uitbesteden", 880, 8, "https://klant.nl/seo"),
    prt("seo specialist", 500, 12, "https://klant.nl/blog/seo"),
    prt("webdesign", 700),
    prt("website laten maken", 600),
]
QUERIES = [
    q("seo uitbesteden", "https://www.klant.nl/seo/", 300, 8, clicks=12),
    q("seo uitbesteden", "https://klant.nl/blog/seo-uitbesteden", 120, 14, clicks=1),
    q("seo bureau", "https://klant.nl/seo", 500, 2, clicks=40),
    q("seo bureau", "https://klant.nl/blog/x", 20, 30),
    q("Webdesign  Ermelo", "https://klant.nl/webdesign-ermelo", 150, 6, clicks=3),
    q("webdesign ermelo", "https://klant.nl/", 20, 12),  # < 20% van 150: geen kandidaat
    q("klant bv", "https://klant.nl/", 900, 1, clicks=300),
    q("hoe werkt seo", "https://klant.nl/blog/seo", 400, 60),
    q("logo ontwerp", "https://klant.nl/logo", 30, 20),
]


def keywords():
    return compute.merge_keywords(TRACKED, QUERIES, name="Klant BV", domain="klant.nl")


def grouping():
    return ClusterGrouping(
        clusters=[ClusterDef(id="c1", name="SEO", service="SEO"), ClusterDef(id="c2", name="Webdesign"),
                  ClusterDef(id="c3", name="Leeg")],
        assignment={"seo bureau": "c1", "seo uitbesteden": "c1", "seo specialist": "c1", "webdesign": "c2",
                    "website laten maken": "c2", "webdesign ermelo": "c2", "logo ontwerp": "onbekend"},
        targets={"seo bureau": "https://klant.nl/seo", "seo uitbesteden": "https://klant.nl/seo",
                 "seo specialist": "https://klant.nl/seo", "webdesign": None,
                 "webdesign ermelo": "https://klant.nl/webdesign-ermelo", "logo ontwerp": "https://klant.nl/logo"},
    )


def day(week, offset=0):
    return (date.fromisoformat(WEEKS[week]["start"]) + timedelta(days=offset)).isoformat()


def row(week, page, impressions, position, offset=0):
    return {"date": day(week, offset), "page": page, "impressions": impressions, "clicks": 0, "position": position}


# "seo uitbesteden": /seo wint week 0, 1, 3, 5; /blog/seo-uitbesteden wint week 2 en 4.
WEEKLY = [
    row(0, "https://klant.nl/seo", 100, 8.0), row(0, "https://klant.nl/blog/seo-uitbesteden", 20, 15.0),
    row(1, "https://klant.nl/seo", 60, 8.0), row(1, "https://klant.nl/seo", 40, 9.0, offset=2),
    row(2, "https://klant.nl/blog/seo-uitbesteden", 80, 14.0), row(2, "https://klant.nl/seo", 30, 9.0),
    row(3, "https://klant.nl/seo", 90, 7.0),
    row(4, "https://klant.nl/blog/seo-uitbesteden", 70, 13.0),
    row(5, "https://klant.nl/seo", 50, 8.0),
    row(5, "https://klant.nl/onbekend", 5, 40.0, offset=10),  # buiten de periode: telt niet
]
# Maar één pagina bovenaan per week.
ONE_WINNER = [row(w, "https://klant.nl/seo", 50, 8.0) for w in range(6)]


def raw(weekly=None, **kwargs):
    items = keywords()
    args = {"weeks": WEEKS, "gsc_state": "ok",
            "candidates": compute.cannibalization_candidates(QUERIES, items),
            "gsc_rows": {"seo uitbesteden": WEEKLY if weekly is None else weekly}}
    args.update(kwargs)
    return compute.build_raw(items, grouping(), **args)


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
        # Zonder volume weegt het aantal vertoningen: (300×100 + 100×0) / 400 = 75.
        self.assertEqual(compute.cluster_score([{"volume": None, "impressions": 300, "position": 1},
                                                {"volume": None, "impressions": 100, "position": None}], 0), 75)


class MergeTest(unittest.TestCase):
    def test_merge(self):
        items = keywords()
        self.assertEqual([k["keyword_key"] for k in items], [
            "seo bureau", "seo uitbesteden", "webdesign", "website laten maken", "seo specialist",
            # alleen Search Console: geen volume, meeste vertoningen eerst
            "webdesign ermelo", "logo ontwerp",
        ])
        by_key = {k["keyword_key"]: k for k in items}
        # Gevolgd: positie en URL uit PRT, vertoningen en klikken uit Search Console erbij.
        self.assertEqual(by_key["seo uitbesteden"], {
            "keyword": "seo uitbesteden", "keyword_key": "seo uitbesteden", "volume": 880, "impressions": 420,
            "clicks": 13, "position": 8, "ranking_url": "https://klant.nl/seo", "tracked": True})
        self.assertEqual((by_key["webdesign"]["impressions"], by_key["webdesign"]["clicks"]), (None, None))
        # Alleen Search Console: gewogen positie (150×6 + 20×12) / 170 = 6,7 → 7, pagina met de meeste vertoningen.
        self.assertEqual(by_key["webdesign ermelo"], {
            "keyword": "Webdesign Ermelo", "keyword_key": "webdesign ermelo", "volume": None, "impressions": 170,
            "clicks": 3, "position": 7, "ranking_url": "https://klant.nl/webdesign-ermelo", "tracked": False})
        # Merk en positie > 50 vallen weg.
        self.assertNotIn("klant bv", by_key)
        self.assertNotIn("hoe werkt seo", by_key)

    def test_limit(self):
        rows = [q(f"zoekterm {n}", "https://klant.nl/x", 1000 - n, 5) for n in range(compute.GSC_LIMIT + 5)]
        items = compute.merge_keywords([], rows, name="Klant", domain="klant.nl")
        self.assertEqual(len(items), compute.GSC_LIMIT)
        self.assertEqual(items[0]["keyword"], "zoekterm 0")

    def test_without_gsc(self):
        items = compute.merge_keywords(TRACKED, [], name="Klant BV", domain="klant.nl")
        self.assertEqual(len(items), 5)
        self.assertTrue(all(k["tracked"] for k in items))
        self.assertEqual(compute.merge_keywords([], [], name="x", domain="x.nl"), [])

    def test_own_pages(self):
        pages = compute.own_pages(keywords(), QUERIES)
        # Eerst de pagina's waarmee een zoekwoord nu rankt (meeste vertoningen eerst), dan de rest.
        self.assertEqual(pages, [
            "https://www.klant.nl/seo/", "https://klant.nl/blog/seo", "https://klant.nl/webdesign-ermelo",
            "https://klant.nl/logo", "https://klant.nl/", "https://klant.nl/blog/seo-uitbesteden",
            "https://klant.nl/blog/x",
        ])
        self.assertEqual(len(compute.own_pages(keywords(), QUERIES, limit=2)), 2)

    def test_candidates(self):
        found = compute.cannibalization_candidates(QUERIES, keywords())
        self.assertEqual(found, [{"keyword": "seo uitbesteden", "keyword_key": "seo uitbesteden", "impressions": 420,
                                  "pages": [{"url": "https://www.klant.nl/seo/", "impressions": 300, "position": 8.0},
                                            {"url": "https://klant.nl/blog/seo-uitbesteden", "impressions": 120,
                                             "position": 14.0}]}])
        # De tweede pagina moet ≥ 10 vertoningen hebben.
        rows = [q("a", "https://klant.nl/1", 40, 5), q("a", "https://klant.nl/2", 9, 6)]
        self.assertEqual(compute.cannibalization_candidates(rows, [{"keyword": "a", "keyword_key": "a"}]), [])
        # Alleen zoekwoorden uit de lijst.
        self.assertEqual(compute.cannibalization_candidates(QUERIES, []), [])


class ClusterTest(unittest.TestCase):
    def test_clusters(self):
        clusters = compute.build_clusters(keywords(), grouping())
        self.assertEqual([(c["id"], c["name"], c["is_rest"]) for c in clusters], [
            ("seo", "SEO", False), ("webdesign", "Webdesign", False), ("overig", "Overig", True)])
        seo, web, rest = clusters
        self.assertEqual([k["keyword"] for k in seo["keywords"]], ["seo bureau", "seo uitbesteden", "seo specialist"])
        self.assertEqual((seo["pages"], seo["target_url"], seo["service"]),
                         (["https://klant.nl/seo"], "https://klant.nl/seo", "SEO"))
        self.assertEqual([k["keyword"] for k in web["keywords"]], ["webdesign", "website laten maken", "Webdesign Ermelo"])
        self.assertEqual(web["pages"], ["https://klant.nl/webdesign-ermelo"])
        self.assertEqual([k["target_page"] for k in web["keywords"]], [None, None, "https://klant.nl/webdesign-ermelo"])
        # Onbekend cluster → Overig; de doelpagina blijft staan.
        self.assertEqual([(k["keyword"], k["target_page"]) for k in rest["keywords"]],
                         [("logo ontwerp", "https://klant.nl/logo")])
        self.assertEqual(set(seo["keywords"][0]), {"keyword", "keyword_key", "volume", "impressions", "clicks",
                                                   "position", "ranking_url", "target_page", "tracked"})

    def test_pages_order_and_unique_ids(self):
        items = [prt("a", 10), prt("b", 9), prt("c", 8), prt("d", 7)]
        grouping_ = ClusterGrouping(
            clusters=[ClusterDef(id="c1", name="SEO bureau"), ClusterDef(id="c2", name="SEO-bureau")],
            assignment={"a": "c1", "b": "c1", "c": "c1", "d": "c2"},
            targets={"a": "https://k.nl/1", "b": "https://k.nl/2/", "c": "https://www.k.nl/2", "d": None})
        clusters = compute.build_clusters(items, grouping_)
        self.assertEqual([c["id"] for c in clusters], ["seo-bureau", "seo-bureau-2"])
        self.assertEqual(clusters[0]["pages"], ["https://k.nl/2/", "https://k.nl/1"])
        self.assertEqual((clusters[1]["pages"], clusters[1]["target_url"]), ([], None))

    def test_empty(self):
        self.assertEqual(compute.build_clusters([], ClusterGrouping()), [])


class CannibalizationTest(unittest.TestCase):
    def test_weekly_pages(self):
        weeks, totals = compute.weekly_pages(WEEKLY, WEEKS)
        self.assertEqual(weeks[1], {"week_key": "2026-W44", "label": "wk 44", "url": "https://klant.nl/seo",
                                    "position": 8.4, "impressions": 100})
        self.assertEqual(weeks[2]["url"], "https://klant.nl/blog/seo-uitbesteden")
        self.assertEqual(len(weeks), 6)
        self.assertNotIn("klant.nl/onbekend", totals)

    def test_detected(self):
        found = compute.cannibalization(WEEKLY, WEEKS)
        self.assertEqual(found["urls"], ["https://klant.nl/seo", "https://klant.nl/blog/seo-uitbesteden"])
        # /seo: (100×8 + 60×8 + 40×9 + 30×9 + 90×7 + 50×8) / 370 = 7,95 → 8; blog: 13,7 → 14.
        self.assertEqual(found["positions"], [8, 14])

    def test_not_detected(self):
        self.assertIsNone(compute.cannibalization(ONE_WINNER, WEEKS))
        self.assertIsNone(compute.cannibalization([], WEEKS))
        # Een week met minder dan MIN_WEEK_IMPRESSIONS telt niet als wisseling.
        rows = [row(0, "https://klant.nl/a", 50, 5.0), row(1, "https://klant.nl/b", 2, 30.0)]
        self.assertIsNone(compute.cannibalization(rows, WEEKS))


class RawTest(unittest.TestCase):
    def test_issues(self):
        data = raw()
        self.assertEqual((data["version"], data["keyword_count"], data["tracked_count"]), (2, 7, 5))
        self.assertEqual((data["gsc_state"], data["gsc_message"]), ("ok", None))
        self.assertEqual([w["key"] for w in data["weeks"]], [w["key"] for w in WEEKS])
        issues = data["issues"]
        self.assertEqual([(i["type"], i["keyword"], i["cluster_id"]) for i in issues], [
            ("cannibalization", "seo uitbesteden", "seo"),
            ("wrong_page", "seo specialist", "seo"),
        ])
        cannibal, wrong = issues
        # Met de weekdata: de pagina's wisselen.
        self.assertTrue(cannibal["alternating"])
        self.assertEqual(cannibal["urls"], ["https://klant.nl/seo", "https://klant.nl/blog/seo-uitbesteden"])
        self.assertEqual(cannibal["title"], "2 pagina’s concurreren om “seo uitbesteden”")
        self.assertEqual(cannibal["explanation"], "Google wisselt tussen /seo en /blog/seo-uitbesteden. Daardoor "
                                                  "bouwt geen van beide pagina’s een stabiele positie op.")
        self.assertIsNone(cannibal["advice"])
        self.assertEqual(len(cannibal["weeks"]), 6)
        self.assertEqual(cannibal["key"], compute.issue_key("cannibalization", "seo uitbesteden", cannibal["urls"]))
        self.assertEqual(wrong["urls"], ["https://klant.nl/blog/seo", "https://klant.nl/seo"])
        self.assertEqual(wrong["weeks"], [])
        self.assertIn("/blog/seo op positie 12", wrong["explanation"])
        self.assertIn("/seo de doelpagina voor dit zoekwoord", wrong["explanation"])
        self.assertFalse(data["ai_used"])
        # Geen verkeerde pagina zonder doelpagina, zonder ranking of in Overig.
        self.assertNotIn("logo ontwerp", [i["keyword"] for i in issues])

    def test_cannibalization_without_weekly_switch(self):
        # Eén winnaar per week: toch een probleem op basis van de 90 dagen, met de weken als context.
        cannibal = raw(weekly=ONE_WINNER)["issues"][0]
        self.assertEqual(cannibal["type"], "cannibalization")
        self.assertFalse(cannibal["alternating"])
        self.assertEqual(cannibal["urls"], ["https://www.klant.nl/seo/", "https://klant.nl/blog/seo-uitbesteden"])
        self.assertEqual(cannibal["positions"], [8, 14])
        self.assertEqual([w["url"] for w in cannibal["weeks"]], ["https://klant.nl/seo"] * 6)
        self.assertIn("meerdere eigen pagina’s: /seo en /blog/seo-uitbesteden", cannibal["explanation"])
        # Zonder weekdata: weken zonder gegevens.
        cannibal = raw(gsc_rows={})["issues"][0]
        self.assertEqual([w["url"] for w in cannibal["weeks"]], [None] * 6)

    def test_without_search_console(self):
        items = compute.merge_keywords(TRACKED, [], name="Klant BV", domain="klant.nl")
        data = compute.build_raw(items, grouping(), weeks=WEEKS, gsc_state="no_property",
                                 gsc_message="Niet in Search Console.", candidates=[{"keyword_key": "seo uitbesteden"}])
        self.assertEqual((data["weeks"], data["gsc_message"]), ([], "Niet in Search Console."))
        # Geen kannibalisatie, dus alleen de verkeerde pagina.
        self.assertEqual([i["type"] for i in data["issues"]], ["wrong_page"])


class ViewTest(unittest.TestCase):
    def test_open_issues(self):
        data = raw()
        view = compute.build_view(data, [], {})
        self.assertEqual(set(view), {"weeks", "gsc_state", "gsc_message", "summary", "clusters", "issues"})
        self.assertEqual(view["summary"], {"keyword_count": 7, "tracked_count": 5, "cluster_count": 2,
                                           "page_count": 2, "cannibalization_count": 1, "wrong_page_count": 1,
                                           "skipped_keywords": []})
        seo = view["clusters"][0]
        self.assertEqual(set(seo), {"id", "name", "is_rest", "target_url", "pages", "keyword_count", "volume_total",
                                    "impressions_total", "avg_position", "score", "open_issue_count", "keywords"})
        self.assertEqual((seo["keyword_count"], seo["volume_total"], seo["impressions_total"], seo["avg_position"],
                          seo["open_issue_count"], seo["pages"]),
                         (3, 2380, 940, 7.3, 2, ["https://klant.nl/seo"]))
        # (1000×100 + 880×70 + 500×40) / 2380 = 76,3 - 20 = 56.
        self.assertEqual(seo["score"], 56)
        statuses = {k["keyword"]: (k["status"], k["competing"], k["issue_key"] is not None) for k in seo["keywords"]}
        self.assertEqual(statuses["seo bureau"], ("ok", None, False))
        self.assertEqual(statuses["seo uitbesteden"], ("cannibalization", {
            "positions": [8, 14], "urls": ["https://klant.nl/seo", "https://klant.nl/blog/seo-uitbesteden"]}, True))
        self.assertEqual(statuses["seo specialist"], ("wrong_page", None, True))
        self.assertEqual(set(seo["keywords"][0]), {
            "keyword", "keyword_key", "volume", "impressions", "clicks", "position", "ranking_url", "target_page",
            "tracked", "status", "competing", "issue_key"})
        web = view["clusters"][1]
        self.assertEqual((web["target_url"], web["avg_position"]), ("https://klant.nl/webdesign-ermelo", 7.0))
        # Gewicht volume, anders vertoningen: (700×0 + 600×0 + 170×70) / 1470 = 8,1 → 8.
        self.assertEqual(web["score"], 8)
        self.assertEqual([k["status"] for k in web["keywords"]], ["no_ranking", "no_ranking", "ok"])
        self.assertEqual([k["tracked"] for k in web["keywords"]], [True, True, False])
        rest = view["clusters"][2]
        self.assertEqual((rest["id"], rest["is_rest"], rest["keywords"][0]["status"]), ("overig", True, "ok"))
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

    def test_empty_and_old_version(self):
        view = compute.build_view(None, None, None)
        self.assertEqual(view, compute.empty_view())
        self.assertIsNone(view["gsc_state"])
        old = {**raw(), "version": 1}
        self.assertEqual(compute.build_view(old, [], {}), compute.empty_view())


if __name__ == "__main__":
    unittest.main()
