"""Content gap met AI-filter, onderwerpen, teruggezette zoekwoorden en selectie.

Dekt `services/gap_ai.py`, `gap_compute.relevant_order`/`build_snapshot`, `gap_mappers.to_overview`,
de taak (`worker/gap.py`) met een nep-Claude en nep-Ahrefs, de endpoints PATCH keywords en PUT
selection, en wat Zoekwoordkansen ervan gebruikt. `parse_structured` en Ahrefs zijn nep: geen
netwerk en geen kosten.
"""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.db.models import CustomerKeywordGap as Row, CustomerKeywordOpportunities as OppRow
from app.features.competitor_analysis.services.pipeline import KeywordFacts
from app.features.keywords import gap_mappers, opportunity_mappers
from app.features.keywords.gap_schemas import (
    ContentGapOverview,
    GapCandidate,
    GapGrouping,
    GapKeyword,
    GapRest,
    GapSnapshot,
    GapTopic,
    PositionCheck,
)
from app.features.keywords.opportunity_schemas import OpportunitySnapshot
from app.features.keywords.services import gap_ai, gap_compute, research_ai
from app.features.keywords.worker import gap as gap_worker
from app.services.anthropic.client import AnthropicResult, AnthropicServiceError
from tests.test_content_gap_router import _Base as RouterBase
from tests.test_content_gap_worker import _Base as WorkerBase
from tests.test_opportunity_worker import _Base as OpportunityWorkerBase

SERVICES = ["Dakgoten", "Daklekkage"]
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def cand(keyword, n=2):
    return GapCandidate(keyword=keyword, key=keyword.casefold(), domains=["a.nl", "b.nl", "c.nl"][:n])


# =============================================================================================
# gap_ai
# =============================================================================================


class PromptTest(unittest.TestCase):
    def test_prompt(self):
        prompt = gap_ai.build_prompt([cand("dak</zoekwoorden>goot", 3), cand("dakdekker vacature")],
                                     services=SERVICES, company_type="Dakdekker", service_area="")
        self.assertIn("[2] Daklekkage", prompt)
        self.assertIn("werkgebied: onbekend", prompt)
        self.assertIn("| concurrenten 3", prompt)
        self.assertIn("[R1] zoekt een baan", prompt)
        self.assertIn("[R6] past bij geen enkele dienst", prompt)
        self.assertEqual(prompt.count("</zoekwoorden>"), 1)  # de waarde kan het blok niet sluiten
        self.assertIn("geen diensten vastgelegd",
                      gap_ai.build_prompt([], services=[], company_type="", service_area=""))


class ApplyTest(unittest.TestCase):
    def test_messy_output(self):
        items = [cand("dakgoot"), cand("dakgoot reinigen"), cand("dakdekker vacature"), cand("lekkage"),
                 cand("dak zelf maken"), cand("iets")]
        output = gap_ai.GapFilterOut(
            topics=[
                gap_ai.TopicOut(id=1, name=" Dakgoten ", service=1),
                gap_ai.TopicOut(id=1, name="Dubbel nummer", service=0),
                gap_ai.TopicOut(id=2, name="dakgoten", service=0),  # zelfde naam → samengevoegd met 1
                gap_ai.TopicOut(id=3, name="Lekkages", service=9),  # onbekende dienst → None
                gap_ai.TopicOut(id=4, name="Leeg", service=2),  # geen zoekwoorden → valt weg
                gap_ai.TopicOut(id=0, name="Ongeldig", service=0),
            ],
            assignments=["1:1", "1:3", "2:2", "3:r1", "4: [3]", "5:R9", "5:R2", "6:7", "99:1", "rommel"],
            note="  Let op:   'iets' kan ook\n relevant zijn. ",
        )
        result = gap_ai.apply_filter(output, items, SERVICES)
        self.assertEqual([(t.id, t.name, t.service) for t in result.topics],
                         [("t1", "Dakgoten", "Dakgoten"), ("t3", "Lekkages", None)])
        # Eerste geldige regel telt; 5:R9 (onbekende reden) vervalt, daarna telt 5:R2; 6:7 vervalt.
        self.assertEqual(result.assignment, {"dakgoot": "t1", "dakgoot reinigen": "t1", "lekkage": "t3"})
        self.assertEqual(result.exclusions, {"dakdekker vacature": "vacatures", "dak zelf maken": "zelf_doen"})
        self.assertEqual(result.note, "Let op: 'iets' kan ook relevant zijn.")

    def test_topic_cap_and_empty_note(self):
        items = [cand(f"zw {n}") for n in range(1, 16)]
        output = gap_ai.GapFilterOut(
            topics=[gap_ai.TopicOut(id=n, name=f"Onderwerp {n}", service=0) for n in range(1, 16)],
            assignments=[f"{n}:{n}" for n in range(1, 16)],
        )
        result = gap_ai.apply_filter(output, items, [])
        self.assertEqual(len(result.topics), 12)
        self.assertEqual(len(result.assignment), 12)
        self.assertIsNone(result.note)


class FilterAndGroupTest(unittest.TestCase):
    def test_one_call(self):
        parsed = gap_ai.GapFilterOut(topics=[gap_ai.TopicOut(id=1, name="Dakgoten", service=1)],
                                     assignments=["1:1", "2:R6"])
        call = Mock(return_value=AnthropicResult(parsed=parsed, usage={"input_tokens": 10, "output_tokens": 5},
                                                 model="claude-sonnet-5-5"))
        items = [cand(f"zw {n}") for n in range(1, 701)]
        items[0], items[1] = cand("dakgoot"), cand("schoenen")
        with patch.object(gap_ai.claude, "parse_structured", call), \
                patch.object(research_ai, "resolve_model", return_value="claude-sonnet-5-5"):
            result, usage, model = gap_ai.filter_and_group(items, services=SERVICES, company_type="Dakdekker",
                                                           service_area="Utrecht")
        kwargs = call.call_args.kwargs
        self.assertEqual((kwargs["effort"], kwargs["max_tokens"], kwargs["model"]), ("medium", 27000, "claude-sonnet-5-5"))
        self.assertIn("[600] zw 600", kwargs["prompt"])
        self.assertNotIn("[601]", kwargs["prompt"])
        self.assertEqual((result.assignment, result.exclusions), ({"dakgoot": "t1"}, {"schoenen": "geen_dienst"}))
        self.assertEqual((usage, model), ({"input_tokens": 10, "output_tokens": 5}, "claude-sonnet-5-5"))

    def test_no_candidates_no_call(self):
        call = Mock()
        with patch.object(gap_ai.claude, "parse_structured", call):
            self.assertEqual(gap_ai.filter_and_group([], services=[], company_type="", service_area=""),
                             (GapGrouping(), {}, None))
        call.assert_not_called()


# =============================================================================================
# gap_compute
# =============================================================================================


class RelevantOrderTest(unittest.TestCase):
    def test_order(self):
        items = [cand(k) for k in ["a", "b", "c", "d", "e", "f"]]
        judged = {"a": True, "b": False, "c": True, "d": False}  # e en f niet beoordeeld
        order = gap_compute.relevant_order(items, judged, {"d", "f"})
        self.assertEqual([i.key for i in order], ["a", "c", "d", "f", "e"])

    def test_without_filter(self):
        items = [cand(k) for k in ["a", "b"]]
        self.assertEqual([i.key for i in gap_compute.relevant_order(items, None, {"b"})], ["a", "b"])


class BuildSnapshotTest(unittest.TestCase):
    def test_with_grouping(self):
        competitors = ["a.nl", "b.nl"]
        items = [cand("dakgoot"), cand("vacature"), cand("lekkage"), cand("eigen top10"), cand("teruggezet"),
                 cand("niet uitgewerkt")]
        grouping = GapGrouping(
            topics=[GapTopic(id="t1", name="Dakgoten", service="Dakgoten"), GapTopic(id="t2", name="Lekkages")],
            assignment={"dakgoot": "t1", "lekkage": "t2", "niet uitgewerkt": "t2", "eigen top10": "t1"},
            exclusions={"vacature": "vacatures", "teruggezet": "zelf_doen"}, note="Let op.",
        )
        judged = {i.key: i.key not in grouping.exclusions for i in items}
        relevant = gap_compute.relevant_order(items, judged, {"teruggezet"})
        self.assertEqual([i.key for i in relevant], ["dakgoot", "lekkage", "eigen top10", "teruggezet",
                                                     "niet uitgewerkt"])
        checks = {"klant.nl": PositionCheck(checked={"eigen top10"}, positions={"eigen top10": 4})}
        facts = {"dakgoot": KeywordFacts(volume=500, kd=10, intents=["commercial"])}
        snapshot = gap_compute.build_snapshot(items, limit=4, customer_domain="klant.nl", competitors=competitors,
                                              checks=checks, facts=facts, warnings=["w"], relevant=relevant,
                                              grouping=grouping)
        self.assertTrue(snapshot.ai_applied)
        self.assertEqual(snapshot.found, 5)  # "eigen top10" valt af na de navraag
        self.assertEqual([(k.key, k.topic_id, k.volume) for k in snapshot.keywords],
                         [("dakgoot", "t1", 500), ("lekkage", "t2", None), ("teruggezet", None, None)])
        self.assertEqual([(r.key, r.topic_id, r.reason, r.competitors_count) for r in snapshot.others],
                         [("vacature", None, "vacatures", 2), ("teruggezet", None, "zelf_doen", 2),
                          ("niet uitgewerkt", "t2", None, 2)])
        self.assertEqual((snapshot.note, snapshot.warnings, len(snapshot.topics)), ("Let op.", ["w"], 2))

    def test_without_grouping(self):
        snapshot = gap_compute.build_snapshot([cand("a"), cand("b")], limit=1, customer_domain="klant.nl",
                                              competitors=["a.nl", "b.nl"], checks={}, facts={}, warnings=[])
        self.assertFalse(snapshot.ai_applied)
        self.assertEqual(([k.key for k in snapshot.keywords], snapshot.found), (["a"], 2))
        self.assertEqual([(r.key, r.reason) for r in snapshot.others], [("b", None)])


# =============================================================================================
# gap_mappers.to_overview
# =============================================================================================


def ai_snapshot(**extra):
    """Een resultaat met AI-filter: twee uitgewerkt, een uitgewerkt-maar-uitgesloten (bij de run al
    teruggezet), een relevant niet uitgewerkt en drie uitgesloten."""
    positions = {"a.nl": 3, "b.nl": 8}
    return GapSnapshot(
        customer_domain="klant.nl", competitors=["a.nl", "b.nl"], found=7, ai_applied=True, note="Let op.",
        topics=[GapTopic(id="t1", name="Dakgoten", service="Dakgoten"), GapTopic(id="t2", name="Lekkages"),
                GapTopic(id="t3", name="Leeg")],
        keywords=[
            GapKeyword(keyword="dakgoot", key="dakgoot", topic_id="t1", volume=900, competitors_count=2,
                       positions=positions),
            GapKeyword(keyword="Lekkage", key="lekkage", topic_id="t2", volume=1200, competitors_count=2,
                       positions=positions),
            GapKeyword(keyword="dak zelf", key="dak zelf", volume=50, competitors_count=2, positions=positions),
        ],
        others=[
            GapRest(keyword="dak zelf", key="dak zelf", competitors_count=2, reason="zelf_doen"),
            GapRest(keyword="dakgoot reinigen", key="dakgoot reinigen", competitors_count=3, topic_id="t1"),
            GapRest(keyword="dakdekker vacature", key="dakdekker vacature", competitors_count=2, reason="vacatures"),
            GapRest(keyword="vacature dak", key="vacature dak", competitors_count=2, reason="vacatures"),
            GapRest(keyword="Concurrent BV", key="concurrent bv", competitors_count=4, reason="merknaam_concurrent"),
        ],
        **extra,
    ).model_dump(mode="json")


class OverviewTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(gap_mappers.ahrefs, "is_configured", Mock(return_value=True))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.customer = SimpleNamespace(id="c1", base_url="https://www.klant.nl/", domain="klant.nl")

    def overview(self, data, overrides=None, selection=None) -> ContentGapOverview:
        row = Row(customer_website_id="c1", status="completed", data=data, overrides=overrides, selection=selection,
                  created_by="u", ahrefs_units=0)
        return gap_mappers.to_overview(row, self.customer, None)

    def test_without_overrides(self):
        body = self.overview(ai_snapshot(), selection=["lekkage", "dak zelf", "onbekend"])
        # "dak zelf" was bij de run teruggezet, maar staat nu niet meer in overrides: weer uitgesloten.
        self.assertEqual([(k.key, k.restored) for k in body.keywords], [("lekkage", False), ("dakgoot", False)])
        self.assertEqual((body.found, body.excluded_count, body.relevant, body.ai_applied), (7, 4, 3, True))
        self.assertEqual([(t.id, t.name, t.service, t.count, t.volume) for t in body.topics],
                         [("t2", "Lekkages", None, 1, 1200), ("t1", "Dakgoten", "Dakgoten", 2, 900)])
        self.assertEqual([(e.reason, e.label, e.example, e.count) for e in body.exclusions],
                         [("vacatures", "Vacatures", "dakdekker vacature", 2),
                          ("zelf_doen", "Zelf doen", "dak zelf", 1),
                          ("merknaam_concurrent", "Merknamen van concurrenten", "Concurrent BV", 1)])
        self.assertEqual(body.exclusions[2].keywords[0].model_dump(),
                         {"keyword": "Concurrent BV", "key": "concurrent bv", "competitors_count": 4})
        self.assertEqual((body.restored, body.note, body.selection), ([], "Let op.", ["lekkage"]))

    def test_with_overrides(self):
        body = self.overview(ai_snapshot(), overrides={"dak zelf": True, "Concurrent BV": True, "x": False},
                             selection=["concurrent bv"])
        self.assertEqual([(k.key, k.restored, k.volume) for k in body.keywords],
                         [("lekkage", False, 1200), ("dakgoot", False, 900), ("dak zelf", True, 50),
                          ("concurrent bv", True, None)])
        restored = body.keywords[3]
        self.assertEqual((restored.keyword, restored.competitors_count, restored.positions, restored.intents,
                          restored.kd, restored.own_position),
                         ("Concurrent BV", 4, {"a.nl": None, "b.nl": None}, [], None, None))
        self.assertEqual((body.excluded_count, body.relevant), (2, 5))
        self.assertEqual([(r.key, r.reason, r.label) for r in body.restored],
                         [("dak zelf", "zelf_doen", "Zelf doen"),
                          ("concurrent bv", "merknaam_concurrent", "Merknamen van concurrenten")])
        self.assertEqual([(t.id, t.count, t.volume) for t in body.topics],
                         [("t2", 1, 1200), ("t1", 2, 900), ("overig", 2, 50)])
        self.assertEqual([e.reason for e in body.exclusions], ["vacatures"])
        self.assertEqual(body.selection, ["concurrent bv"])

    def test_old_snapshot_still_loads(self):
        old = {"customer_domain": "klant.nl", "competitors": ["a.nl", "b.nl"], "found": 4, "warnings": [],
               "keywords": [{"keyword": "Dak Lekt", "volume": 900, "kd": 12, "intents": ["local"],
                             "competitors_count": 2, "positions": {"a.nl": 3, "b.nl": 8}, "own_position": 14}]}
        body = self.overview(old, overrides={"dak lekt": True}, selection=["dak lekt", "weg"])
        self.assertEqual((body.ai_applied, body.relevant, body.excluded_count, body.found), (False, 4, 0, 4))
        self.assertEqual((body.topics, body.exclusions, body.restored, body.note), ([], [], [], None))
        self.assertEqual([(k.key, k.topic_id, k.restored) for k in body.keywords], [("dak lekt", None, False)])
        self.assertEqual(body.selection, ["dak lekt"])


# =============================================================================================
# De taak met Claude
# =============================================================================================


def filter_output(*assignments, note=""):
    return gap_ai.GapFilterOut(
        topics=[gap_ai.TopicOut(id=1, name="Dakgoten", service=2), gap_ai.TopicOut(id=2, name="Lekkages", service=1)],
        assignments=list(assignments), note=note,
    )


class WorkerTest(WorkerBase):
    # Kandidaten in volgorde: 1 dakgoot (a, b, d), 2 dakkapel (b, c, e), 3 dak lekt (a, b).

    def setUp(self):
        super().setUp()
        self._patch(gap_worker.claude, "is_configured", Mock(return_value=True))
        self.worker = gap_worker
        self.output = filter_output("1:1", "2:R6", "3:2", note="Let op: dakkapel.")
        self.parse = self._patch(gap_ai.claude, "parse_structured", Mock(side_effect=self._claude))
        with self.Session() as db:
            from app.db.models import CustomerWebsite
            customer = db.get(CustomerWebsite, self.customer_id)
            customer.profile = {"company_type": "Dakdekker", "service_area": "Utrecht",
                                "services": [{"name": "Daklekkage"}, {"name": "Dakgoten"}]}
            db.commit()

    def _claude(self, **kwargs):
        self.statuses.append(self.get().status)
        self.prompt = kwargs["prompt"]
        return AnthropicResult(parsed=self.output, usage={"input_tokens": 1000, "output_tokens": 200},
                               model="claude-sonnet-5-5")

    def positions_checked(self):
        return {tuple(c.kwargs["keywords"]) for c in self.top10.call_args_list if c.kwargs.get("keywords")}

    def test_filtering_then_enriching(self):
        choices = datetime(2026, 11, 30, tzinfo=timezone.utc)
        self.add_row(selection=["dakgoot"], choices_updated_at=choices)
        row = self.run_task()

        self.assertEqual((row.status, row.error_message), ("completed", None))
        self.assertEqual(self.statuses, ["collecting", "filtering"] + ["enriching"] * 7)
        self.assertIn("[2] Dakgoten", self.prompt)
        self.assertIn("type bedrijf: Dakdekker", self.prompt)
        # Het uitgesloten zoekwoord kost geen units.
        self.assertEqual(self.positions_checked(), {("dakgoot", "dak lekt")})
        snapshot = GapSnapshot.model_validate(row.data)
        self.assertTrue(snapshot.ai_applied)
        self.assertEqual([(k.keyword, k.key, k.topic_id) for k in snapshot.keywords],
                         [("dakgoot", "dakgoot", "t1"), ("dak lekt", "dak lekt", "t2")])
        self.assertEqual([(r.key, r.reason) for r in snapshot.others], [("dakkapel", "geen_dienst")])
        self.assertEqual([(t.id, t.name, t.service) for t in snapshot.topics],
                         [("t1", "Dakgoten", "Dakgoten"), ("t2", "Lekkages", "Daklekkage")])
        self.assertEqual((snapshot.found, snapshot.note, snapshot.warnings), (3, "Let op: dakkapel.", []))
        self.assertEqual((row.ai_usage["calls"], row.ai_usage["input_tokens"], row.ai_usage["output_tokens"]),
                         (1, 1000, 200))
        # De keuzes van de specialist blijven staan.
        self.assertEqual((row.selection, row.overrides), (["dakgoot"], None))
        self.assertEqual(row.choices_updated_at.replace(tzinfo=timezone.utc), choices)

        body = gap_mappers.to_overview(row, SimpleNamespace(base_url="https://www.klant.nl/", domain="klant.nl"),
                                       None)
        self.assertEqual((body.relevant, body.excluded_count, len(body.topics)), (2, 1, 2))

    def test_override_counts_as_relevant(self):
        self.output = filter_output("1:1", "2:2", "3:R1")
        self.add_row(overrides={"dak lekt": True})
        row = self.run_task()
        self.assertEqual(self.positions_checked(), {("dakgoot", "dakkapel", "dak lekt")})
        snapshot = GapSnapshot.model_validate(row.data)
        self.assertEqual([k.key for k in snapshot.keywords], ["dakgoot", "dak lekt"])  # dakkapel: klant #8
        self.assertEqual([(r.key, r.reason) for r in snapshot.others], [("dak lekt", "vacatures")])
        self.assertEqual(row.overrides, {"dak lekt": True})
        body = gap_mappers.to_overview(row, SimpleNamespace(base_url="https://www.klant.nl/", domain="klant.nl"),
                                       None)
        self.assertEqual([(k.key, k.restored) for k in body.keywords], [("dakgoot", False), ("dak lekt", True)])
        self.assertEqual([r.key for r in body.restored], ["dak lekt"])
        self.assertEqual((body.found, body.relevant, body.excluded_count), (2, 2, 0))

    def test_budget_counts_relevant_only(self):
        # Na 300 (lijst e.nl) is er ruimte voor precies één zoekwoord van 39 units: het eerste
        # relevante (dakkapel), niet het uitgesloten dakgoot. De navraag zelf past dan niet meer.
        self._patch(self.worker, "settings", SimpleNamespace(ahrefs_content_gap_max_units=300 + 39 + 10))
        self.output = filter_output("1:R4", "2:1", "3:2")
        self.add_row()
        row = self.run_task()
        snapshot = GapSnapshot.model_validate(row.data)
        self.assertEqual([k.key for k in snapshot.keywords], ["dakkapel"])
        self.assertEqual([(r.key, r.reason, r.topic_id) for r in snapshot.others],
                         [("dakgoot", "merknaam_concurrent", None), ("dak lekt", None, "t2")])

    def test_claude_error_skips_filter(self):
        self.parse.side_effect = AnthropicServiceError("Claude is overbelast", code="overloaded")
        self.add_row()
        row = self.run_task()
        self.assertEqual(row.status, "completed")
        snapshot = GapSnapshot.model_validate(row.data)
        self.assertFalse(snapshot.ai_applied)
        self.assertEqual([k.key for k in snapshot.keywords], ["dakgoot", "dak lekt"])
        self.assertEqual(snapshot.warnings, [self.worker.AI_SKIPPED_WARNING.format(
            detail=self.worker.AI_ERROR.format(detail="Claude is overbelast"))])
        self.assertTrue(snapshot.warnings[0].startswith("AI-filter overgeslagen: "))
        self.assertEqual(row.ai_usage["calls"], 0)

    def test_without_claude(self):
        self._patch(self.worker.claude, "is_configured", Mock(return_value=False))
        self.add_row()
        row = self.run_task()
        self.parse.assert_not_called()
        self.assertNotIn("filtering", self.statuses)
        snapshot = GapSnapshot.model_validate(row.data)
        self.assertEqual((snapshot.ai_applied, snapshot.found, [k.key for k in snapshot.keywords]),
                         (False, 2, ["dakgoot", "dak lekt"]))
        self.assertEqual(snapshot.warnings, ["AI-filter overgeslagen: Claude is niet ingesteld. Alle zoekwoorden "
                                             "tellen als relevant en zijn niet in onderwerpen ingedeeld."])

    def test_unusable_output_skips_filter(self):
        self.output = filter_output("rommel")
        self.add_row()
        snapshot = GapSnapshot.model_validate(self.run_task().data)
        self.assertFalse(snapshot.ai_applied)
        self.assertEqual(snapshot.warnings, [self.worker.AI_SKIPPED_WARNING.format(detail=self.worker.AI_EMPTY)])


# =============================================================================================
# PATCH keywords en PUT selection
# =============================================================================================


class ChoicesRouterTest(RouterBase):
    def keywords(self, key, included):
        return self.client.patch(self.url("/keywords"), json={"key": key, "included": included})

    def selection(self, keys):
        return self.client.put(self.url("/selection"), json={"keys": keys})

    def test_restore_and_exclude_again(self):
        self.add_row(data=ai_snapshot(), selection=["lekkage"])
        response = self.keywords("Concurrent  BV", True)
        self.assertEqual(response.status_code, 200, response.text)
        body = ContentGapOverview.model_validate(response.json())
        self.assertEqual([r.key for r in body.restored], ["concurrent bv"])
        self.assertEqual(self.row().overrides, {"concurrent bv": True})
        self.assertIsNotNone(self.row().choices_updated_at)

        body = ContentGapOverview.model_validate(self.selection(["concurrent bv", "lekkage", "weg"]).json())
        self.assertEqual(body.selection, ["concurrent bv", "lekkage"])

        response = self.keywords("concurrent bv", False)
        self.assertEqual(response.status_code, 200, response.text)
        body = ContentGapOverview.model_validate(response.json())
        self.assertEqual((body.restored, body.selection), ([], ["lekkage"]))
        self.assertEqual((self.row().overrides, self.row().selection), (None, ["lekkage"]))

    def test_keyword_errors(self):
        self.assert_error(self.keywords("x", True), 400, router_messages()["no_result"])
        self.add_row(data=ai_snapshot())
        # Relevant (niet uitgesloten) of onbekend: 400.
        self.assert_error(self.keywords("dakgoot", True), 400, router_messages()["not_excluded"])
        self.assert_error(self.keywords("onbekend", True), 400, router_messages()["not_excluded"])
        self.assert_error(self.client.patch(self.url("/keywords", customer_id="nope"),
                                            json={"key": "x", "included": True}), 404, "Klant niet gevonden.")

    def test_running_gives_409(self):
        self.add_row(status="enriching", data=ai_snapshot())
        self.assert_error(self.keywords("concurrent bv", True), 409, router_messages()["running"])
        self.assert_error(self.selection(["lekkage"]), 409, router_messages()["running"])
        self.assertIsNone(self.row().choices_updated_at)
        with self.Session() as db:
            db.query(Row).update({"status": "filtering"})
            db.commit()
        self.assert_error(self.selection(["lekkage"]), 409, router_messages()["running"])

    def test_selection(self):
        self.assert_error(self.selection(["lekkage"]), 400, router_messages()["no_result"])
        self.add_row(data=ai_snapshot(), overrides={"dak zelf": True})
        body = ContentGapOverview.model_validate(self.selection(["Dak Zelf", "lekkage", "lekkage", "vacature dak",
                                                                 "dakgoot reinigen"]).json())
        # Uitgesloten en niet-uitgewerkte zoekwoorden vallen weg; weer meegeteld mag.
        self.assertEqual(body.selection, ["dak zelf", "lekkage"])
        self.assertEqual(self.row().selection, ["dak zelf", "lekkage"])
        body = ContentGapOverview.model_validate(self.selection([]).json())
        self.assertEqual((body.selection, self.row().selection), ([], None))
        body = ContentGapOverview.model_validate(self.selection(["weg"]).json())
        self.assertEqual(self.row().selection, None)

    def test_get_contract_fields(self):
        self.add_row(data=ai_snapshot(), overrides={"dak zelf": True})
        data = self.client.get(self.url()).json()
        for name in ("ai_applied", "relevant", "excluded_count", "topics", "exclusions", "restored", "note",
                     "selection"):
            self.assertIn(name, data)
        self.assertEqual(set(data["keywords"][0]), {"keyword", "key", "topic_id", "restored", "volume", "kd",
                                                    "intents", "competitors_count", "positions", "own_position"})
        self.assertEqual(set(data["topics"][0]), {"id", "name", "service", "count", "volume"})
        self.assertEqual(set(data["exclusions"][0]), {"reason", "label", "example", "count", "keywords"})
        self.assertEqual(set(data["restored"][0]), {"keyword", "key", "competitors_count", "reason", "label"})


def router_messages():
    from app.features.keywords.gap_router import MESSAGES
    return MESSAGES


# =============================================================================================
# Zoekwoordkansen
# =============================================================================================


class OpportunityGapTest(unittest.TestCase):
    def gap(self, **fields):
        return Row(customer_website_id="c1", status="completed", data=ai_snapshot(), completed_at=NOW,
                   created_by="u", ahrefs_units=0, **fields)

    def test_gap_keywords(self):
        keys = lambda rows: [k.key for k in rows]  # noqa: E731
        self.assertEqual(keys(opportunity_mappers.gap_keywords_of(self.gap(), "klant.nl")), ["lekkage", "dakgoot"])
        restored = self.gap(overrides={"concurrent bv": True})
        self.assertEqual(keys(opportunity_mappers.gap_keywords_of(restored, "klant.nl")),
                         ["lekkage", "dakgoot", "concurrent bv"])
        selected = self.gap(overrides={"concurrent bv": True}, selection=["concurrent bv", "vacature dak"])
        self.assertEqual(keys(opportunity_mappers.gap_keywords_of(selected, "klant.nl")), ["concurrent bv"])
        # Een selectie die niets meer oplevert telt niet: dan alle relevante.
        self.assertEqual(keys(opportunity_mappers.gap_keywords_of(self.gap(selection=["weg"]), "klant.nl")),
                         ["lekkage", "dakgoot"])
        self.assertIsNone(opportunity_mappers.gap_keywords_of(self.gap(), "ander.nl"))

    def test_selection_changed_makes_stale(self):
        snapshot = OpportunitySnapshot(customer_domain="klant.nl")
        row = OppRow(customer_website_id="c1", status="completed", data=snapshot.model_dump(mode="json"),
                     completed_at=NOW, source_gap_completed_at=NOW, created_by="u")
        args = (row, snapshot)
        unchanged = self.gap(choices_updated_at=NOW - timedelta(hours=1))
        self.assertFalse(opportunity_mappers.gap_selection_changed(*args, unchanged, "klant.nl"))
        self.assertFalse(opportunity_mappers.is_stale(*args, unchanged, "klant.nl"))
        changed = self.gap(choices_updated_at=NOW + timedelta(hours=1))
        self.assertTrue(opportunity_mappers.gap_selection_changed(*args, changed, "klant.nl"))
        self.assertTrue(opportunity_mappers.is_stale(*args, changed, "klant.nl"))
        self.assertFalse(opportunity_mappers.gap_selection_changed(None, None, changed, "klant.nl"))

        customer = SimpleNamespace(id="c1", base_url="https://www.klant.nl/", domain="klant.nl", profile=None)
        with patch.object(opportunity_mappers.ahrefs, "is_configured", Mock(return_value=True)):
            body = opportunity_mappers.to_overview(row, customer, gap=changed)
        self.assertEqual((body.stale, body.gap_selection_changed), (True, True))


class OpportunityWorkerSelectionTest(OpportunityWorkerBase):
    def setUp(self):
        super().setUp()
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            db.add(OppRow(customer_website_id=self.customer_id, status="collecting", created_by="u",
                          created_at=now, updated_at=now))
            db.commit()

    def test_load_uses_selection(self):
        from app.features.keywords.worker import opportunities as opp_worker
        with self.Session() as db:
            gap = db.get(Row, self.customer_id)
            gap.selection = ["lekkend dak"]
            db.commit()
        self.assertEqual([k.keyword for k in opp_worker._load(self.customer_id).gap_keywords], ["lekkend dak"])

    def test_load_without_selection(self):
        from app.features.keywords.worker import opportunities as opp_worker
        self.assertEqual([k.keyword for k in opp_worker._load(self.customer_id).gap_keywords],
                         ["dakkapel plaatsen", "lekkend dak", "zinkwerk"])


if __name__ == "__main__":
    unittest.main()
