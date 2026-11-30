"""Rekenregels van Zoekwoorden › Themakaart (features/keywords/services/theme_compute.py). Puur.

Het hoofdscenario (met diensten in het profiel), klant.nl en drie concurrenten:
- t1 Webdesign (dienst): klant sterk; a en b sterk → sterk.
- t2 SEO (dienst): klant 3 pagina's; a en b sterk → te_dun.
- t3 Hosting (geen dienst): a sterk → geen_dienst.
- t4 Logo (dienst): klant niets; a, b en c sterk → gap.
- t5 Apps (dienst): klant 1 pagina; alleen c sterk → opkomend.
"""
import unittest

from app.features.keywords.services import theme_compute as compute
from app.features.keywords.theme_schemas import ThemeDef, ThemeGrouping, ThemeKeyword

CUSTOMER = "klant.nl"
COMPETITORS = ["a.nl", "b.nl", "c.nl"]
THEMES = [
    ThemeDef(id="t1", name="Webdesign", service="Webdesign"),
    ThemeDef(id="t2", name="SEO", service="SEO"),
    ThemeDef(id="t3", name="Hosting", service=None),
    ThemeDef(id="t4", name="Logo", service="Logo ontwerp"),
    ThemeDef(id="t5", name="Apps", service="Apps"),
]


def rows(theme, domain, n, pages, *, traffic=100, position=3, start=0):
    """`n` zoekwoorden van `domain` in `theme`, verdeeld over `pages` URL's."""
    return [ThemeKeyword(keyword=f"{theme} {domain} {i}", key=f"{theme} {domain} {i}", position=position,
                         url=f"https://{domain}/{theme}/{i % pages}", traffic=traffic)
            for i in range(start, start + n)]


def brand(domain, traffic):
    return ThemeKeyword(keyword=f"merk {domain}", key=f"merk {domain}", position=1, url=f"https://{domain}/",
                        traffic=traffic, branded=True)


def grouping_for(domains, themes=THEMES):
    ids = {t.id for t in themes}
    assignment = {}
    for items in domains.values():
        for row in items:
            prefix = row.key.split()[0]
            if prefix in ids:
                assignment[row.key] = prefix
    return ThemeGrouping(themes=list(themes), assignment=assignment)


def scenario():
    customer = (
        # t1: 12 zoekwoorden over 6 pagina's, in wisselende schrijfwijze (zelfde pagina's).
        [row.model_copy(update={"url": row.url.replace("https://", "http://www.") + "/"}) if i % 2 else row
         for i, row in enumerate(rows("t1", CUSTOMER, 12, 6))]
        + rows("t2", CUSTOMER, 3, 3)
        # Buiten de top 10: telt niet voor pagina's of zoekwoorden.
        + [ThemeKeyword(keyword="t2 ver weg", key="t2 ver weg", position=15, url="https://klant.nl/t2/ver",
                        traffic=0)]
        + rows("t5", CUSTOMER, 1, 1, traffic=50)
        + [ThemeKeyword(keyword="overig iets", key="overig iets", position=4, url="https://klant.nl/x", traffic=50)]
        + [brand(CUSTOMER, 9999)]
    )
    a = (rows("t1", "a.nl", 12, 6) + rows("t2", "a.nl", 12, 5) + rows("t3", "a.nl", 10, 5)
         + rows("t4", "a.nl", 10, 5) + [brand("a.nl", 5000)])
    b = rows("t1", "b.nl", 12, 6) + rows("t2", "b.nl", 12, 7) + rows("t4", "b.nl", 10, 5)
    c = rows("t4", "c.nl", 10, 5) + rows("t5", "c.nl", 10, 5) + rows("t1", "c.nl", 2, 1, traffic=50)
    return {CUSTOMER: customer, "a.nl": a, "b.nl": b, "c.nl": c}


def build(domains=None, *, has_services=True, themes=THEMES, competitors=COMPETITORS):
    domains = domains if domains is not None else scenario()
    return compute.build_snapshot(CUSTOMER, competitors, domains, grouping_for(domains, themes),
                                  has_services=has_services, ai_used=True)


class HelpersTest(unittest.TestCase):
    def test_normalize_url(self):
        self.assertEqual(compute.normalize_url("https://www.Klant.NL/Diensten/#top"), "klant.nl/Diensten")
        self.assertEqual(compute.normalize_url("http://klant.nl/Diensten"), "klant.nl/Diensten")
        self.assertEqual(compute.normalize_url("https://klant.nl/"), "klant.nl")
        self.assertIsNone(compute.normalize_url(None))
        self.assertIsNone(compute.normalize_url("  "))

    def test_largest_remainder(self):
        self.assertEqual(compute.largest_remainder([1, 1, 1]), [34, 33, 33])
        self.assertEqual(compute.largest_remainder([1200, 0, 300, 50, 0, 50]), [75, 0, 19, 3, 0, 3])
        self.assertEqual(compute.largest_remainder([0, 0]), [0, 0])
        for values in ([7, 13, 29, 1, 50], [3, 3, 3, 3, 3, 3, 1], [999, 1]):
            self.assertEqual(sum(compute.largest_remainder(values)), 100)

    def test_value_levels(self):
        self.assertEqual(compute.value_levels([5, 10, 20]), [1, 2, 3])
        self.assertEqual(compute.value_levels([3000, 2400, 1000, 1000]), [3, 3, 1, 1])
        self.assertEqual(compute.value_levels([7]), [3])
        self.assertEqual(compute.value_levels([0, 0]), [1, 1])
        self.assertEqual(compute.value_levels([]), [])

    def test_status_order(self):
        status = compute.theme_status
        self.assertEqual(status(customer_strong=True, has_services=True, service=None, strong_competitors=0,
                                customer_pages=9), "sterk")
        self.assertEqual(status(customer_strong=False, has_services=True, service=None, strong_competitors=4,
                                customer_pages=9), "geen_dienst")
        self.assertEqual(status(customer_strong=False, has_services=False, service=None, strong_competitors=1,
                                customer_pages=9), "opkomend")
        self.assertEqual(status(customer_strong=False, has_services=True, service="X", strong_competitors=2,
                                customer_pages=3), "te_dun")
        self.assertEqual(status(customer_strong=False, has_services=True, service="X", strong_competitors=2,
                                customer_pages=2), "gap")

    def test_strong_needs_all_three_thresholds(self):
        def stats(n, pages, share_rest):
            items = rows("t1", "x.nl", n, pages) + rows("t9", "x.nl", 1, 1, traffic=share_rest)
            return compute.domain_stats("x.nl", items, {r.key: r.key.split()[0] for r in items}, {"t1", "t9"})
        self.assertTrue(stats(10, 5, 0).strong("t1"))
        self.assertFalse(stats(9, 5, 0).strong("t1"))  # te weinig zoekwoorden
        self.assertFalse(stats(10, 4, 0).strong("t1"))  # te weinig pagina's
        self.assertFalse(stats(10, 5, 9001).strong("t1"))  # aandeel 1000 / 10001 < 10%
        self.assertTrue(stats(10, 5, 9000).strong("t1"))  # precies 10%


class ScenarioTest(unittest.TestCase):
    def setUp(self):
        self.snapshot, self.candidates = build()
        self.details = {d.theme_id: d for d in self.snapshot.details}

    def test_themes_order_and_colors(self):
        # Totaal verkeer: t1 3700, t4 3000, t2 2700, t5 1050, t3 1000.
        self.assertEqual([(t.id, t.color_index) for t in self.snapshot.themes],
                         [("t1", 0), ("t4", 1), ("t2", 2), ("t5", 3), ("t3", 4)])
        self.assertEqual([d.theme_id for d in self.snapshot.details], [t.id for t in self.snapshot.themes])
        self.assertEqual(self.snapshot.competitors, COMPETITORS)
        self.assertTrue(self.snapshot.has_profile_services)

    def test_branded_excluded(self):
        self.assertEqual(self.snapshot.sample.model_dump(),
                         {"keywords_per_domain": 150, "branded_excluded": 2, "ai_used": True})
        customer = self.snapshot.distribution[0]
        self.assertEqual((customer.domain, customer.is_customer, customer.total_traffic), (CUSTOMER, True, 1600))
        self.assertEqual(self.snapshot.distribution[1].total_traffic, 4400)  # zonder het merk (5000)

    def test_distribution_shares_add_up_to_100(self):
        customer = self.snapshot.distribution[0]
        self.assertEqual([(s.theme_id, s.share_pct) for s in customer.segments],
                         [("t1", 75), ("t2", 19), ("t5", 3), (None, 3)])
        self.assertEqual([d.domain for d in self.snapshot.distribution], [CUSTOMER, *COMPETITORS])
        for item in self.snapshot.distribution:
            self.assertEqual(sum(s.share_pct for s in item.segments), 100, item.domain)
            self.assertFalse(any(s.share_pct == 0 for s in item.segments))

    def test_details_and_statuses(self):
        self.assertEqual({k: d.status for k, d in self.details.items()},
                         {"t1": "sterk", "t2": "te_dun", "t3": "geen_dienst", "t4": "gap", "t5": "opkomend"})
        t1 = self.details["t1"]
        self.assertEqual((t1.customer_pages, t1.customer_keywords, t1.strong_competitors, t1.competitor_count),
                         (6, 12, 2, 3))
        self.assertEqual(t1.deepest.model_dump(), {"domain": "a.nl", "pages": 6})  # gelijk met b: de eerste
        t2 = self.details["t2"]
        self.assertEqual((t2.customer_pages, t2.customer_keywords), (3, 3))  # positie 15 telt niet
        self.assertEqual(t2.deepest.model_dump(), {"domain": "b.nl", "pages": 7})
        self.assertEqual((self.details["t4"].customer_pages, self.details["t4"].strong_competitors), (0, 3))
        self.assertEqual(self.details["t3"].service, None)
        self.assertEqual(self.details["t4"].service, "Logo ontwerp")

    def test_kpis(self):
        self.assertEqual(self.snapshot.kpis.model_dump(), {
            "customer_themes": 3, "customer_strong": 1, "competitor_themes": 5, "gaps": 2, "fitting_expansions": 3,
        })

    def test_adjacent_pairs(self):
        self.assertEqual(
            [(p.a_theme_id, p.b_theme_id, p.both, p.strong_in_a, p.total) for p in self.snapshot.adjacent],
            [("t4", "t1", 2, 3, 3), ("t4", "t2", 2, 3, 3), ("t1", "t2", 2, 2, 3), ("t4", "t5", 1, 3, 3)],
        )
        self.assertEqual((self.snapshot.adjacent[0].a_name, self.snapshot.adjacent[0].b_name), ("Logo", "Webdesign"))

    def test_expansion_scores(self):
        self.assertEqual(
            [(e.theme_id, e.score, e.has_service, e.adjacent, e.value_level, e.pages_suggested, e.status)
             for e in self.snapshot.expansion],
            [
                ("t4", 100, True, True, 3, 5, "gap"),  # 40 + 30 + 30 × 3000/3000
                ("t2", 94, True, True, 3, 3, "te_dun"),  # 40 + 30 + 30 × 2400/3000; mediaan(5, 7) − 3
                ("t5", 50, True, False, 1, 4, "opkomend"),  # 40 + 30 × 1000/3000; 5 − 1
                ("t3", 10, False, False, 1, 5, "geen_dienst"),  # 30 × 1000/3000
            ],
        )
        self.assertEqual(self.candidates, self.snapshot.expansion)
        self.assertIsNone(self.snapshot.expansion_note)


class VariantsTest(unittest.TestCase):
    def test_profile_without_services(self):
        snapshot, _ = build(has_services=False)
        details = {d.theme_id: d.status for d in snapshot.details}
        self.assertEqual(details["t3"], "opkomend")  # geen geen_dienst zonder diensten
        self.assertFalse(snapshot.has_profile_services)
        self.assertEqual(
            [(e.theme_id, e.score, e.has_service) for e in snapshot.expansion],
            # (30 × grenst + 30 × waarde) × 100/60.
            [("t4", 100, None), ("t2", 90, None), ("t5", 17, None), ("t3", 17, None)],
        )
        self.assertEqual(snapshot.kpis.fitting_expansions, 0)

    def test_more_than_six_themes_go_to_other(self):
        themes = [ThemeDef(id=f"t{n}", name=f"Thema {n}", service=None) for n in range(1, 9)]
        customer = [row for n in range(1, 9) for row in rows(f"t{n}", CUSTOMER, 1, 1, traffic=n * 10)]
        domains = {CUSTOMER: customer, "a.nl": rows("t1", "a.nl", 3, 1), "b.nl": rows("t8", "b.nl", 3, 1)}
        snapshot, _ = build(domains, themes=themes, competitors=["a.nl", "b.nl"])
        colors = {t.id: t.color_index for t in snapshot.themes}
        # t1 (10 + 300) en t8 (80 + 300) het grootst, daarna t7..t4; t3 en t2 grijs.
        self.assertEqual([t.id for t in snapshot.themes][:6], ["t8", "t1", "t7", "t6", "t5", "t4"])
        self.assertEqual((colors["t8"], colors["t4"], colors["t3"], colors["t2"]), (0, 5, None, None))
        segments = {s.theme_id: s.share_pct for s in snapshot.distribution[0].segments}
        self.assertEqual(sum(segments.values()), 100)
        self.assertNotIn("t3", segments)
        self.assertEqual(segments[None], round((20 + 30) * 100 / 360))  # t2 + t3 van 360

    def test_domain_without_traffic_and_failed_domain(self):
        domains = scenario()
        domains["d.nl"] = []  # Ahrefs kent geen verkeer
        snapshot, _ = build(domains, competitors=[*COMPETITORS, "d.nl", "mislukt.nl"])
        self.assertEqual(snapshot.competitors, [*COMPETITORS, "d.nl"])  # mislukt.nl ontbreekt
        empty = snapshot.distribution[-1]
        self.assertEqual((empty.domain, empty.total_traffic, empty.segments), ("d.nl", 0, []))
        self.assertTrue(all(d.competitor_count == 4 for d in snapshot.details))
        self.assertTrue(all(p.total == 4 for p in snapshot.adjacent))

    def test_unknown_theme_in_assignment_is_other(self):
        domains = {CUSTOMER: rows("t1", CUSTOMER, 2, 1), "a.nl": rows("t1", "a.nl", 2, 1),
                   "b.nl": rows("t1", "b.nl", 2, 1)}
        grouping = grouping_for(domains)
        grouping.assignment = {key: "t99" for key in grouping.assignment}
        snapshot, candidates = compute.build_snapshot(CUSTOMER, ["a.nl", "b.nl"], domains, grouping,
                                                      has_services=True, ai_used=False)
        self.assertEqual(snapshot.distribution[0].segments[-1].model_dump(), {"theme_id": None, "share_pct": 100})
        self.assertFalse(snapshot.sample.ai_used)

    def test_no_themes(self):
        domains = {CUSTOMER: rows("x", CUSTOMER, 2, 1), "a.nl": rows("x", "a.nl", 2, 1),
                   "b.nl": rows("x", "b.nl", 2, 1)}
        snapshot, candidates = compute.build_snapshot(CUSTOMER, ["a.nl", "b.nl"], domains, ThemeGrouping(),
                                                      has_services=False, ai_used=False)
        self.assertEqual((snapshot.themes, snapshot.details, snapshot.adjacent, snapshot.expansion, candidates),
                         ([], [], [], [], []))
        self.assertEqual(snapshot.kpis.model_dump(), {"customer_themes": 0, "customer_strong": 0,
                                                      "competitor_themes": 0, "gaps": 0, "fitting_expansions": 0})

    def test_expansion_capped_at_four_and_pages_without_strong_competitors(self):
        themes = [ThemeDef(id=f"t{n}", name=f"Thema {n}", service="X") for n in range(1, 7)]
        domains = {CUSTOMER: rows("t1", CUSTOMER, 1, 1)}
        domains["a.nl"] = [row for n in range(1, 7) for row in rows(f"t{n}", "a.nl", 2, 2, traffic=n * 100)]
        domains["b.nl"] = [row for n in range(1, 7) for row in rows(f"t{n}", "b.nl", 3, 3)]
        snapshot, candidates = build(domains, themes=themes, competitors=["a.nl", "b.nl"])
        self.assertEqual(len(candidates), 6)
        self.assertEqual(len(snapshot.expansion), 4)
        scores = [e.score for e in snapshot.expansion]
        self.assertEqual(scores, sorted(scores, reverse=True))
        # Niemand sterk: mediaan van de concurrenten met pagina's (2, 3) = 2,5 → 3, min de klant.
        by_id = {e.theme_id: e for e in candidates}
        self.assertEqual(by_id["t1"].pages_suggested, 2)
        self.assertEqual(by_id["t6"].pages_suggested, 3)


if __name__ == "__main__":
    unittest.main()
