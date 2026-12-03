"""Rekenregels van Zoekwoorden › Omzetpotentieel (services/potential_compute.py)."""
import unittest

from app.features.customers.search_console_insights import EXPECTED_CTR
from app.features.keywords.potential_schemas import Assumptions
from app.features.keywords.services import potential_compute as compute

STANDARD = list(EXPECTED_CTR)
# Curve met de CTR's uit het Figma-voorbeeld: positie 3 = 9,8%, positie 9 = 3,2%.
FIGMA = list(STANDARD)
FIGMA[2] = 0.098
FIGMA[8] = 0.032
VALUE = Assumptions(client_value_eur=6000)


def prt(name, rank, volume):
    return {"name": name, "rank": rank, "localmonthlysearches": volume}


class RulesTest(unittest.TestCase):
    def test_default_target(self):
        self.assertEqual(compute.default_target(1), 3)
        self.assertEqual(compute.default_target(10), 3)
        self.assertEqual(compute.default_target(11), 5)
        self.assertEqual(compute.default_target(None), 5)

    def test_default_hours(self):
        self.assertEqual(compute.default_hours(9, 3), 10)
        self.assertEqual(compute.default_hours(2, 3), 4)  # al boven het doel: minimaal 4
        self.assertEqual(compute.default_hours(14, 5), 13)
        self.assertEqual(compute.default_hours(None, 5), 24)  # start 30 → 29, begrensd op 24
        self.assertEqual(compute.default_hours(80, 5), 24)

    def test_ctr_at(self):
        self.assertEqual(compute.ctr_at(None, STANDARD), 0)
        self.assertEqual(compute.ctr_at(21, STANDARD), 0)
        self.assertEqual(compute.ctr_at(0, STANDARD), 0)
        self.assertEqual(compute.ctr_at(1, STANDARD), STANDARD[0])
        self.assertEqual(compute.ctr_at(20, STANDARD), STANDARD[19])


class FigmaExampleTest(unittest.TestCase):
    def test_example(self):
        rows = compute.rows([prt("dakkapel plaatsen", 9, 4400)], FIGMA, VALUE)
        row = rows[0]
        self.assertEqual((row.position, row.target, row.hours), (9, 3, 10))
        self.assertEqual((row.ctr_now, row.ctr_target), (0.032, 0.098))
        self.assertEqual(row.visits, 290)  # 4400 × 6,6% = 290,4
        self.assertEqual(row.leads, 4.35)  # 290 × 1,5%
        self.assertEqual(row.value_eur, 6525.0)  # 4,35 × 25% × € 6.000
        self.assertEqual(row.per_hour_eur, 652.5)
        self.assertEqual(row.rank, 1)

        example = compute.example(rows, VALUE)
        self.assertEqual(example.keyword, "dakkapel plaatsen")
        self.assertEqual((example.ctr_now, example.ctr_target, example.visits), (0.032, 0.098, 290))
        self.assertEqual((example.visit_to_lead, example.lead_to_client, example.client_value_eur),
                         (0.015, 0.25, 6000))
        self.assertEqual(example.value_eur, 6525.0)


class WebshopTest(unittest.TestCase):
    def test_webshop_counts_lead_to_client_as_100_percent(self):
        shop = Assumptions(client_value_eur=85, business_model="webshop")  # lead_to_client blijft 25%
        rows = compute.rows([prt("dakkapel plaatsen", 9, 4400)], FIGMA, shop)
        row = rows[0]
        self.assertEqual((row.visits, row.leads), (290, 4.35))  # 4,35 bestellingen
        self.assertEqual(row.value_eur, 369.75)  # 4,35 × € 85, zonder de 25%
        self.assertAlmostEqual(row.per_hour_eur, 36.975, delta=0.006)  # 369,75 ÷ 10 uur

        example = compute.example(rows, shop)
        self.assertEqual(example.business_model, "webshop")
        self.assertEqual((example.lead_to_client, example.client_value_eur, example.value_eur), (1.0, 85, 369.75))
        self.assertEqual(compute.totals(rows).value_eur, 369.75)
        self.assertEqual(shop.lead_to_client, 0.25)  # de opgeslagen waarde blijft

    def test_leads_example_reports_model(self):
        rows = compute.rows([prt("dakkapel plaatsen", 9, 4400)], FIGMA, VALUE)
        example = compute.example(rows, VALUE)
        self.assertEqual((example.business_model, example.lead_to_client), ("leads", 0.25))


class RowsTest(unittest.TestCase):
    def test_no_position_and_beyond_20_count_as_zero_ctr(self):
        rows = compute.rows([prt("a", "NTH", 1000), prt("b", 35, 1000)], STANDARD, VALUE)
        for row in rows:
            self.assertEqual(row.ctr_now, 0)
            self.assertEqual(row.target, 5)
            self.assertEqual(row.visits, round(1000 * STANDARD[4]))
        by_key = {row.key: row for row in rows}
        self.assertIsNone(by_key["a"].position)
        self.assertEqual(by_key["a"].hours, 24)

    def test_at_or_above_target_is_zero_and_last(self):
        rows = compute.rows([prt("top", 2, 10000), prt("laag", 15, 100)], STANDARD, VALUE)
        self.assertEqual([row.key for row in rows], ["laag", "top"])
        top = rows[-1]
        self.assertEqual((top.visits, top.leads, top.value_eur), (0, 0, 0))
        self.assertIsNone(top.per_hour_eur)
        self.assertIsNone(top.rank)

    def test_sorted_by_value_per_hour_and_top3(self):
        rows = compute.rows([
            prt("a", 12, 1000), prt("b", 8, 5000), prt("c", 4, 3000), prt("d", 40, 200), prt("e", 1, 900),
        ], STANDARD, VALUE)
        gaining = [row for row in rows if row.visits > 0]
        per_hour = [row.per_hour_eur for row in gaining]
        self.assertEqual(per_hour, sorted(per_hour, reverse=True))
        self.assertEqual([row.rank for row in rows[:3]], [1, 2, 3])
        self.assertTrue(all(row.rank is None for row in rows[3:]))
        self.assertEqual(rows[-1].key, "e")
        self.assertEqual([row.key for row in compute.top3(rows)], [row.key for row in rows[:3]])

    def test_without_value_same_order_and_no_euros(self):
        prt_rows = [prt("a", 12, 1000), prt("b", 8, 5000), prt("c", 4, 3000)]
        with_value = compute.rows(prt_rows, STANDARD, VALUE)
        without = compute.rows(prt_rows, STANDARD, Assumptions())
        self.assertEqual([r.key for r in with_value], [r.key for r in without])
        self.assertTrue(all(r.value_eur is None and r.per_hour_eur is None for r in without))
        self.assertIsNone(compute.totals(without).value_eur)
        self.assertIsNone(compute.kpis(without).best_per_hour_eur)
        self.assertEqual(compute.kpis(without).best_keyword, without[0].keyword)

    def test_overrides(self):
        overrides = {"b": {"target": 1, "hours": 2.5}, "a": {"target": 99, "hours": "x"}}
        rows = {r.key: r for r in compute.rows([prt("a", 12, 1000), prt("B", 8, 5000)], STANDARD, VALUE, overrides)}
        b = rows["b"]
        self.assertEqual((b.target, b.target_default, b.target_custom), (1, 3, True))
        self.assertEqual((b.hours, b.hours_custom), (2.5, True))
        self.assertEqual(b.hours_default, 11)  # met het eigen doel: 4 + (8 − 1)
        self.assertEqual(b.visits, round(5000 * (STANDARD[0] - STANDARD[7])))
        a = rows["a"]  # ongeldige override: de regel geldt
        self.assertEqual((a.target, a.target_custom, a.hours_custom), (5, False, False))

    def test_target_below_now_gives_no_gain(self):
        rows = compute.rows([prt("a", 4, 1000)], STANDARD, VALUE, {"a": {"target": 8}})
        self.assertEqual(rows[0].visits, 0)

    def test_duplicates_merge_best_position_and_highest_volume(self):
        rows = compute.rows([prt("Seo  Bureau", 14, 500), prt("seo bureau", 9, 300), prt("seo bureau", "NTH", 900)],
                            STANDARD, VALUE)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].keyword, rows[0].position, rows[0].volume), ("Seo Bureau", 9, 900))

    def test_missing_volume(self):
        rows = compute.rows([prt("a", 12, None)], STANDARD, VALUE)
        self.assertEqual((rows[0].volume, rows[0].visits), (None, 0))


class TotalsTest(unittest.TestCase):
    def test_totals_and_kpis(self):
        rows = compute.rows([prt("a", 9, 4400), prt("b", 15, 2000), prt("top", 1, 9999)], FIGMA, VALUE)
        totals = compute.totals(rows)
        gaining = [r for r in rows if r.visits > 0]
        self.assertEqual(totals.keywords, 2)
        self.assertEqual(totals.visits, sum(r.visits for r in gaining))
        self.assertEqual(totals.hours, sum(r.hours for r in gaining))
        self.assertAlmostEqual(totals.value_eur, sum(r.value_eur for r in gaining), places=2)
        self.assertAlmostEqual(totals.avg_per_hour_eur, totals.value_eur / totals.hours, places=2)

        kpis = compute.kpis(rows)
        self.assertEqual(kpis.total_value_eur, totals.value_eur)
        self.assertEqual(kpis.extra_visits, totals.visits)
        self.assertEqual(kpis.extra_leads, totals.leads)
        self.assertEqual(kpis.best_keyword, rows[0].keyword)
        self.assertEqual(kpis.best_per_hour_eur, rows[0].per_hour_eur)

    def test_empty(self):
        self.assertEqual(compute.totals([]).keywords, 0)
        self.assertIsNone(compute.totals([]).avg_per_hour_eur)
        self.assertIsNone(compute.example([], VALUE))
        self.assertIsNone(compute.kpis([]).best_keyword)


def gsc(query, position, impressions, url):
    return {"query": query, "position": position, "impressions": impressions, "url": url}


def ah(keyword, position, volume, url):
    return {"keyword": keyword, "position": position, "volume": volume, "url": url}


class MergeSourcesTest(unittest.TestCase):
    def test_priority_per_field_and_sources(self):
        items = compute.merge_sources(
            [{"name": "Dakkapel prijs", "rank": "14", "localmonthlysearches": "1900",
              "matchedurl": "https://klant.nl/prijs/"},
             {"name": "dakkapel", "rank": "NTH", "localmonthlysearches": None, "matchedurl": "None"}],
            [gsc("dakkapel prijs", 11.6, 9000, "https://klant.nl/gsc/"), gsc("dakkapel", 7.4, 3000, "https://klant.nl/a/"),
             gsc("alleen gsc", 20.5, 301, "https://klant.nl/b/")],
            [ah("dakkapel prijs", 9, 2400, "https://klant.nl/ahrefs/"), ah("Dakkapel", 8, 5000, "https://klant.nl/c/"),
             ah("alleen gsc", 30, 700, "https://klant.nl/d/"), ah("alleen ahrefs", 40, None, None)],
        )
        by_key = {item["key"]: item for item in items}
        prijs = by_key["dakkapel prijs"]
        self.assertEqual((prijs["keyword"], prijs["position"], prijs["volume"], prijs["url"]),
                         ("Dakkapel prijs", 14, 1900, "https://klant.nl/prijs/"))
        self.assertEqual(prijs["sources"], ["prt", "gsc", "ahrefs"])
        self.assertFalse(prijs["volume_estimated"])
        # PRT zonder positie, volume en URL: Search Console voor positie en pagina, Ahrefs voor volume.
        dak = by_key["dakkapel"]
        self.assertEqual((dak["position"], dak["volume"], dak["url"]), (7, 5000, "https://klant.nl/a/"))
        self.assertFalse(dak["volume_estimated"])
        # Search Console gaat voor Ahrefs bij positie en pagina, Ahrefs voor Search Console bij volume.
        only = by_key["alleen gsc"]
        self.assertEqual((only["position"], only["volume"], only["url"], only["volume_estimated"]),
                         (21, 700, "https://klant.nl/b/", False))
        self.assertEqual(only["sources"], ["gsc", "ahrefs"])
        self.assertEqual(by_key["alleen ahrefs"]["sources"], ["ahrefs"])
        self.assertTrue(all(item["kind"] == "ranking" for item in items))

    def test_estimated_volume_from_search_console(self):
        items = compute.merge_sources([], [gsc("seo apeldoorn", 4.5, 1201, "https://klant.nl/seo/")])
        self.assertEqual((items[0]["position"], items[0]["volume"], items[0]["volume_estimated"]), (5, 400, True))
        row = compute.calculate(items, STANDARD, VALUE)[0]
        self.assertTrue(row.volume_estimated)
        self.assertEqual((row.url, row.sources, row.kind), ("https://klant.nl/seo/", ["gsc"], "ranking"))

    def test_positions_outside_1_50_and_brand_dropped(self):
        items = compute.merge_sources(
            [{"name": "klant", "rank": "1", "localmonthlysearches": "50"},  # PRT: merk blijft
             {"name": "ver weg", "rank": "80", "localmonthlysearches": "10"}],  # PRT: ook boven 50
            [gsc("klant reviews", 2, 900, "u"), gsc("te ver", 50.6, 900, "u"), gsc("ok", 50.4, 900, "u")],
            [ah("klant prijzen", 3, 900, "u"), ah("ahrefs ver", 51, 900, "u")],
            is_brand=lambda q: q.startswith("klant"),
        )
        self.assertEqual(sorted(item["key"] for item in items), ["klant", "ok", "ver weg"])

    def test_cut_keeps_prt_and_fills_by_volume(self):
        prt_rows = [{"name": f"prt {i}", "rank": "60", "localmonthlysearches": "1"} for i in range(3)]
        ahrefs_rows = [ah(f"a {i}", 10, i * 10, "u") for i in range(10)]
        items = compute.merge_sources(prt_rows, [], ahrefs_rows, limit=5)
        self.assertEqual([item["key"] for item in items], ["prt 0", "prt 1", "prt 2", "a 9", "a 8"])
        self.assertEqual(len(compute.merge_sources(prt_rows, [], ahrefs_rows, limit=2)), 3)

    def test_new_pages(self):
        items = compute.merge_sources(
            [{"name": "seo bureau", "rank": "12", "localmonthlysearches": "500"}], [], [],
            [{"key": "seo apeldoorn", "keyword": "seo apeldoorn", "volume": 400},
             {"key": "seo bureau", "keyword": "seo bureau", "volume": 500}],  # staat er al
            limit=1,
        )
        self.assertEqual([item["key"] for item in items], ["seo bureau", "seo apeldoorn"])
        rows = {row.key: row for row in compute.calculate(items, STANDARD, VALUE, {"seo apeldoorn": {"target": 3}})}
        new = rows["seo apeldoorn"]
        self.assertEqual((new.kind, new.sources, new.position, new.url), ("new_page", ["opportunity"], None, None))
        self.assertEqual((new.target_default, new.target, new.hours_default, new.hours), (5, 3, 16, 16))
        self.assertEqual(new.visits, round(400 * STANDARD[2]))

    def test_prt_url_from_best_position(self):
        items = compute.merge_prt([
            {"name": "a", "rank": "20", "matchedurl": "https://klant.nl/slecht/"},
            {"name": "a", "rank": "4", "matchedurl": "https://klant.nl/goed/"},
            {"name": "b", "rank": "NTH", "matchedurl": "None"},
        ])
        self.assertEqual([item["url"] for item in items], ["https://klant.nl/goed/", None])


class PagesTest(unittest.TestCase):
    def test_groups_sums_hours_and_order(self):
        items = compute.merge_sources(
            [{"name": "a", "rank": "9", "localmonthlysearches": "4400", "matchedurl": "https://www.klant.nl/x/"},
             {"name": "b", "rank": "14", "localmonthlysearches": "1900", "matchedurl": "http://klant.nl/x"},
             {"name": "c", "rank": "15", "localmonthlysearches": "300", "matchedurl": "https://klant.nl/y/?q=1"},
             {"name": "d", "rank": "NTH", "localmonthlysearches": "800"},
             {"name": "top", "rank": "1", "localmonthlysearches": "9000", "matchedurl": "https://klant.nl/x/"}],
            [], [], [{"keyword": "nieuw", "volume": 100}],
        )
        rows = compute.calculate(items, FIGMA, VALUE)
        pages = compute.pages(rows)
        by_key = {page.key: page for page in pages}
        self.assertEqual(set(by_key), {"klant.nl/x", "klant.nl/y", "none:d", "new:nieuw"})
        x = by_key["klant.nl/x"]
        rows_x = [row for row in rows if row.key in ("a", "b", "top")]
        self.assertEqual((x.kind, x.path, x.label, x.url), ("page", "/x/", "/x/", "https://www.klant.nl/x/"))
        self.assertEqual(sorted(x.keys), ["a", "b", "top"])
        self.assertEqual(x.keyword_count, 3)
        self.assertEqual(x.visits, sum(row.visits for row in rows_x))
        self.assertAlmostEqual(x.value_eur, sum(row.value_eur for row in rows_x), places=2)
        # Uren = het hoogste van de zoekwoorden met winst ("top" staat al bovenaan en telt niet).
        self.assertEqual(x.hours, max(row.hours for row in rows_x if row.visits > 0))
        self.assertAlmostEqual(x.per_hour_eur, x.value_eur / x.hours, places=2)
        self.assertEqual((by_key["new:nieuw"].kind, by_key["new:nieuw"].label), ("new_page", "Nieuwe pagina · nieuw"))
        self.assertEqual((by_key["none:d"].kind, by_key["none:d"].label), ("no_page", "Geen pagina · d"))
        per_hour = [page.per_hour_eur for page in pages if page.visits > 0]
        self.assertEqual(per_hour, sorted(per_hour, reverse=True))
        self.assertEqual([page.rank for page in pages[:3]], [1, 2, 3])
        self.assertEqual(compute.top3_pages(pages), pages[:3])

    def test_without_value(self):
        rows = compute.calculate(compute.merge_prt([{"name": "a", "rank": "9", "localmonthlysearches": "4400",
                                                     "matchedurl": "https://klant.nl/"}]), FIGMA, Assumptions())
        page = compute.pages(rows)[0]
        self.assertEqual((page.path, page.value_eur, page.per_hour_eur, page.rank), ("/", None, None, 1))

    def test_page_key(self):
        self.assertEqual(compute.page_key("https://www.Klant.nl/seo/?a=1#b"), ("klant.nl/seo", "/seo/"))
        self.assertEqual(compute.page_key("klant.nl")[0], "klant.nl/")
        self.assertEqual(compute.page_key("https://klant.nl/caf%C3%A9/")[0], "klant.nl/café")


if __name__ == "__main__":
    unittest.main()
