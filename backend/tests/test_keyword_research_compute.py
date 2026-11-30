"""Rekenregels bij het lezen van Zoekwoorden › Zoekwoordonderzoek
(features/keywords/services/research_compute.py): prioriteit, landingspagina, verplaatsingen,
standaardvinkjes, volgorde en tegels. Puur, zonder database.
"""
import unittest

from app.features.keywords.research_schemas import (
    BestCompetitor,
    GroupEdit,
    ResearchEdits,
    ResearchGroup,
    ResearchKeyword,
    ResearchSnapshot,
)
from app.features.keywords.services import research_compute as rcomp


def kw(key, group_id, volume=None, kd=None, position=None, url=None, parent_topic=None):
    return ResearchKeyword(key=key, keyword=key, volume=volume, kd=kd, position=position, url=url,
                           parent_topic=parent_topic, group_id=group_id)


def snapshot(**fields):
    data = dict(
        customer_domain="klant.nl",
        customer_dr=30,
        groups=[
            ResearchGroup(id="g1", name="Dakkapel plaatsen", intent="commercieel", service="Dakkapellen"),
            ResearchGroup(id="g2", name="Dakkennis", intent="informatief"),
            ResearchGroup(id="g3", name="SEO-kennis", intent="informatief", relevant=False),
            ResearchGroup(id="merk", name="Merk Klant", intent="merk"),
            ResearchGroup(id="g4", name="Dakgoten", intent="commercieel"),
        ],
        keywords=[
            kw("dakkapel plaatsen", "g1", volume=2000, kd=20, position=8, url="https://klant.nl/dakkapel"),
            kw("dakkapel kosten", "g1", volume=1500, kd=25, position=14, url="https://klant.nl/dakkapel"),
            kw("dakkapel prijs", "g1", volume=900, kd=30, position=40, url="https://klant.nl/prijzen"),
            kw("wat is een dakkapel", "g2", volume=300, kd=5, parent_topic="dakkapel"),
            kw("dakkapel vergunning", "g2", volume=200, kd=5, parent_topic="Dakkapel "),
            kw("dakpan soorten", "g2", volume=100, kd=5, parent_topic="dakpannen"),
            kw("seo tips", "g3", volume=5000, kd=10, position=3),
            kw("klant bv", "merk", position=1),
            kw("dakgoot vervangen", "g4", volume=40, kd=70, position=None),
            kw("dakgoot repareren", "g4", volume=None, kd=None, position=45, url="https://klant.nl/goot"),
        ],
    )
    data.update(fields)
    return ResearchSnapshot(**data)


class PriorityTest(unittest.TestCase):
    def test_rules(self):
        groups = {g.id: g for g in rcomp.groups_out(snapshot(), ResearchEdits())}
        self.assertEqual(groups["g1"].priority, "hoog")  # dienst, commercieel, veel volume, makkelijk, al hoog
        self.assertEqual(groups["merk"].priority, None)
        self.assertEqual(groups["g3"].priority, "laag")  # niet relevant, ondanks veel volume en positie 3
        self.assertEqual(groups["g4"].priority, "laag")  # geen dienst, weinig volume, KD 70 > DR 30
        self.assertEqual(groups["g2"].priority, "middel")
        self.assertFalse(any(g.priority_overridden for g in groups.values()))

    def test_feasibility_without_dr_uses_kd_only(self):
        keywords = [kw("a", "g", kd=20, position=5), kw("b", "g", kd=40, position=None)]
        self.assertAlmostEqual(rcomp.feasibility(keywords, None), 0.6 * 0.7 + 0.4 * 0.5)
        self.assertAlmostEqual(rcomp.feasibility(keywords, 55), 0.6 * 1.0 + 0.4 * 0.5)
        self.assertAlmostEqual(rcomp.feasibility([kw("c", "g")], 30), 0.6 * 0.5)

    def test_override_wins_and_null_is_auto(self):
        edits = ResearchEdits(groups={"g1": GroupEdit(priority="laag"), "merk": GroupEdit(priority="middel")})
        groups = {g.id: g for g in rcomp.groups_out(snapshot(), edits)}
        self.assertEqual((groups["g1"].priority, groups["g1"].priority_auto, groups["g1"].priority_overridden),
                         ("laag", "hoog", True))
        self.assertEqual((groups["merk"].priority, groups["merk"].priority_auto), ("middel", None))


class LandingTest(unittest.TestCase):
    def setUp(self):
        self.groups = {g.id: g for g in rcomp.groups_out(snapshot(), ResearchEdits())}

    def test_rules(self):
        self.assertEqual(self.groups["merk"].landing.model_dump(),
                         {"kind": "none", "url": None, "label": "Geen actie", "count": None})
        self.assertEqual(self.groups["g3"].landing.model_dump(),
                         {"kind": "not_for_customer", "url": None, "label": "Niet voor klant", "count": None})
        # Twee verschillende parent topics ("dakkapel" en "Dakkapel " zijn hetzelfde).
        self.assertEqual(self.groups["g2"].landing.model_dump(),
                         {"kind": "blog", "url": None, "label": "2 blogartikelen", "count": 2})
        # Meeste volume op /dakkapel, beste positie 8 → verbeteren.
        self.assertEqual(self.groups["g1"].landing.model_dump(),
                         {"kind": "improve", "url": "https://klant.nl/dakkapel", "label": "/dakkapel verbeteren",
                          "count": None})
        # Alleen een pagina op positie 45 → herschrijven.
        self.assertEqual(self.groups["g4"].landing.model_dump(),
                         {"kind": "rewrite", "url": "https://klant.nl/goot", "label": "/goot herschrijven",
                          "count": None})

    def test_new_page_single_blog_and_homepage(self):
        group = ResearchGroup(id="x", name="X", intent="lokaal")
        self.assertEqual(rcomp.landing(group, [kw("a", "x", position=60, url="https://k.nl/a")]).label, "Nieuwe pagina")
        self.assertEqual(rcomp.landing(group, [kw("a", "x", position=5, url="https://k.nl/")]).label,
                         "Homepage verbeteren")
        blog = rcomp.landing(ResearchGroup(id="y", name="Y", intent="informatief"), [kw("a", "y")])
        self.assertEqual((blog.kind, blog.label, blog.count), ("blog", "1 blogartikel", 1))


class MovesAndKpisTest(unittest.TestCase):
    def test_moves_change_counts_and_landing(self):
        edits = ResearchEdits(moves={"dakkapel prijs": "g4", "onbekend": "g1", "seo tips": "bestaat-niet",
                                     "klant bv": "merk"})
        groups = {g.id: g for g in rcomp.groups_out(snapshot(), edits)}
        self.assertEqual((groups["g1"].count, groups["g1"].volume), (2, 3500))
        self.assertEqual((groups["g4"].count, groups["g4"].volume), (3, 940))
        moved = {k.key: k.moved for k in groups["g4"].keywords}
        self.assertEqual(moved, {"dakkapel prijs": True, "dakgoot vervangen": False, "dakgoot repareren": False})
        self.assertEqual(groups["g4"].landing.label, "/prijzen herschrijven")  # meeste volume, positie 40
        self.assertEqual(groups["g3"].count, 1)  # ongeldige verplaatsing genegeerd
        self.assertFalse(groups["merk"].keywords[0].moved)  # naar de eigen groep telt niet

    def test_keywords_sorted_by_volume_none_last(self):
        groups = {g.id: g for g in rcomp.groups_out(snapshot(), ResearchEdits())}
        self.assertEqual([k.key for k in groups["g4"].keywords], ["dakgoot vervangen", "dakgoot repareren"])
        self.assertEqual([k.key for k in groups["g1"].keywords],
                         ["dakkapel plaatsen", "dakkapel kosten", "dakkapel prijs"])

    def test_default_included_sort_and_kpis(self):
        edits = ResearchEdits(groups={"g4": GroupEdit(included=False)})
        groups = rcomp.groups_out(snapshot(), edits)
        included = {g.id: g.included for g in groups}
        self.assertEqual(included, {"g1": True, "g2": True, "g3": False, "merk": False, "g4": False})
        # Aangevinkt eerst (hoog, middel), dan de rest op prioriteit (laag: g3 5000 > g4 40), merk achteraan.
        self.assertEqual([g.id for g in groups], ["g1", "g2", "g3", "g4", "merk"])
        kpis = rcomp.kpis(groups)
        self.assertEqual(kpis.model_dump(), {
            "keywords": 10, "groups": 5, "volume": 10040, "top10": 3, "top10_pct": 30,
            "included_groups": 2, "included_keywords": 6,
        })
        self.assertEqual(rcomp.kpis([]).model_dump()["top10_pct"], 0)

    def test_best_competitor_passes_through(self):
        data = snapshot()
        data.keywords[0].best_competitor = BestCompetitor(domain="a.nl", position=1)
        group = next(g for g in rcomp.groups_out(data, ResearchEdits()) if g.id == "g1")
        self.assertEqual(group.keywords[0].best_competitor.model_dump(), {"domain": "a.nl", "position": 1})


if __name__ == "__main__":
    unittest.main()
