"""De score van Zoekwoorden › Zoekwoordkansen (features/keywords/services/opportunity_score.py),
plus de euro-omrekening van de CPC (opportunity_collect.overview_facts).

Puur: geen database, geen netwerk.
"""
import math
import unittest

from pydantic import ValidationError

from app.features.keywords.opportunity_schemas import Components, OpportunityItem, ScoreWeights
from app.features.keywords.services import opportunity_score as score
from app.features.keywords.services.opportunity_collect import overview_facts


def item(**fields):
    base = dict(key="x", keyword="x", type="quick_win")
    base.update(fields)
    return OpportunityItem(**base)


class WeightsTest(unittest.TestCase):
    def test_default_and_sum_must_be_100(self):
        self.assertEqual(ScoreWeights().model_dump(), {"traffic": 40, "feasibility": 35, "value": 25})
        ScoreWeights(traffic=100, feasibility=0, value=0)
        with self.assertRaises(ValidationError):
            ScoreWeights(traffic=50, feasibility=35, value=25)
        with self.assertRaises(ValidationError):
            ScoreWeights(traffic=101, feasibility=-1, value=0)


class ScoreTest(unittest.TestCase):
    def test_weighted_geometric_mean(self):
        parts = Components(traffic=80, feasibility=60, value=40)
        weights = ScoreWeights(traffic=40, feasibility=35, value=25)
        expected = 100 * (0.8 ** 0.40) * (0.6 ** 0.35) * (0.4 ** 0.25)
        self.assertEqual(score.score(parts, weights), round(expected))

    def test_equal_parts_give_that_value_and_zero_counts_as_one(self):
        self.assertEqual(score.score(Components(traffic=70, feasibility=70, value=70), ScoreWeights()), 70)
        # Een deel van 0 telt als 1: de score zakt hard maar wordt geen 0.
        low = score.score(Components(traffic=100, feasibility=100, value=0), ScoreWeights())
        self.assertEqual(low, round(100 * (0.01 ** 0.25)))

    def test_weights_change_the_order(self):
        traffic_heavy = Components(traffic=95, feasibility=30, value=30)
        easy = Components(traffic=40, feasibility=90, value=60)
        default = ScoreWeights()
        self.assertGreater(score.score(easy, default), score.score(traffic_heavy, default))
        only_traffic = ScoreWeights(traffic=100, feasibility=0, value=0)
        self.assertEqual(score.score(traffic_heavy, only_traffic), 95)
        self.assertGreater(score.score(traffic_heavy, only_traffic), score.score(easy, only_traffic))

    def test_action(self):
        self.assertEqual(score.action("new_page", 50), "brief")
        self.assertEqual(score.action("quick_win", 80), "optimize")
        self.assertEqual(score.action("improve", 75), "rewrite")
        self.assertEqual(score.action("lost", 60), "cause")
        self.assertEqual(score.action("new_page", 49), "later")


class ComponentsTest(unittest.TestCase):
    def test_traffic_log_scale_against_max(self):
        items = [item(traffic_potential=9999), item(traffic_potential=None, volume=99), item(volume=None)]
        top = score.max_traffic(items)
        self.assertEqual(top, 9999)
        self.assertEqual(score.traffic_component(items[0], top), 100)
        self.assertEqual(score.traffic_component(items[1], top), 50)  # log10(100)/log10(10000)
        self.assertEqual(score.traffic_component(items[2], top), 0)
        self.assertEqual(score.traffic_component(items[2], 0), 0)

    def test_feasibility_kd_against_dr_plus_bonuses(self):
        # DR 40, KD 20 → basis 70 → 42; positie 14 → +25; pagina → +15.
        self.assertEqual(score.feasibility_component(item(kd=20, position=14, url="u"), 40), 82)
        # positie 30 → +15, geen pagina.
        self.assertEqual(score.feasibility_component(item(kd=20, position=30), 40), 57)
        # geen positie → +5; KD 90 tegen DR 10 → basis 0.
        self.assertEqual(score.feasibility_component(item(type="new_page", kd=90), 10), 5)
        # zonder DR: 100 − KD; zonder KD: 50.
        self.assertEqual(score.feasibility_component(item(kd=40, position=14), None), 61)
        self.assertEqual(score.feasibility_component(item(position=14), 40), 55)

    def test_value_cpc_log_scale_plus_service(self):
        self.assertEqual(score.value_component(item()), 0)
        self.assertEqual(score.value_component(item(service="Lokaal")), 30)
        self.assertEqual(score.value_component(item(cpc_eur=score.CPC_FULL_EUR * 3, service="Dakgoten")), 100)
        expected = round(70 * math.log10(2) / math.log10(1 + score.CPC_FULL_EUR))
        self.assertEqual(score.value_component(item(cpc_eur=1.0)), expected)


class KpisTest(unittest.TestCase):
    def test_extra_traffic_tiles(self):
        self.assertEqual(score.extra_traffic(1000, 5), 0.0)
        self.assertEqual(score.extra_traffic(1000, 3), 0.0)
        self.assertEqual(score.extra_traffic(1000, None), 0.0)
        self.assertEqual(score.extra_traffic(1000, 21), 0.0)
        self.assertEqual(score.extra_traffic(None, 12), 0.0)
        self.assertAlmostEqual(score.extra_traffic(1000, 12), 1000 * (0.072 - 0.013))

    def test_kpis(self):
        items = [
            item(type="quick_win", volume=1000, position=12, cpc_eur=2.0),  # 59 × 2 = 118
            item(type="lost", volume=500, position=8, cpc_eur=None),  # 500 × (0.072 − 0.032) = 20
            item(type="new_page", volume=900, position=None, cpc_eur=5.0),  # geen positie: 0
            item(type="quick_win", volume=None, position=15),
        ]
        kpis = score.kpis(items)
        self.assertEqual((kpis.opportunities, kpis.quick_wins), (4, 2))
        self.assertEqual(kpis.extra_traffic, round(59 + 20))
        self.assertEqual(kpis.estimated_value_eur, 118)


class EuroTest(unittest.TestCase):
    def test_cpc_cents_usd_to_euro(self):
        facts = overview_facts([
            {"keyword": "Dak lekt", "volume": 500, "difficulty": 12, "cpc": 250, "traffic_potential": 1200,
             "parent_topic": "daklekkage"},
            {"keyword": "dak lekt", "cpc": 999},  # dubbel: de eerste wint
            {"keyword": "zinkwerk", "cpc": None, "volume": None},
        ], usd_eur_rate=0.92)
        self.assertEqual(facts["dak lekt"].cpc_eur, 2.3)
        self.assertEqual((facts["dak lekt"].volume, facts["dak lekt"].kd, facts["dak lekt"].traffic_potential,
                          facts["dak lekt"].parent_topic), (500, 12, 1200, "daklekkage"))
        self.assertIsNone(facts["zinkwerk"].cpc_eur)


if __name__ == "__main__":
    unittest.main()
