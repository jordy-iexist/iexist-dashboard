"""Endpoints van Zoekwoorden › Omzetpotentieel (features/keywords/potential_router.py).

In-memory SQLite; ProRankTracker (`organic_rows`), Search Console (`potential_collect.gsc_queries`),
Ahrefs (`organic_keywords`/`is_configured`) en de CTR-curve (`potential_ctr.own_curve`) zijn
vervangen: geen netwerk. Standaard staan Search Console en Ahrefs uit.
"""
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerKeywordOpportunities, CustomerKeywordPotential as Row, CustomerWebsite, WorkItem
from app.db.session import get_db
from app.features.customers.search_console_insights import EXPECTED_CTR
from app.features.keywords import potential_router
from app.features.keywords.potential_router import eur, number, router
from app.features.keywords.potential_schemas import KeywordPotentialOverview
from app.features.keywords.services import potential_collect, potential_ctr
from app.services.ahrefs.client import AhrefsResult, AhrefsServiceError

USER = "user-1"
SITE = "sc-domain:klant.nl"
CURVE = list(EXPECTED_CTR)
CURVE[2] = 0.098
CURVE[8] = 0.032

PRT_ROWS = [
    {"name": "dakkapel plaatsen", "rank": "9", "localmonthlysearches": "4400"},
    {"name": "dakkapel prijs", "rank": "14", "localmonthlysearches": "1900"},
    {"name": "dakkapel kosten", "rank": "NTH", "localmonthlysearches": "800"},
    {"name": "dakkapel zonder vergunning", "rank": "18", "localmonthlysearches": "300"},
    {"name": "dakkapel", "rank": "2", "localmonthlysearches": "12000"},  # al boven het doel
]


def _now():
    return datetime.now(timezone.utc)


def fake_curve(customer, mode, refresh=False):
    if mode == "standard":
        return potential_ctr._standard(mode, "chosen")
    return potential_ctr._result(mode, "own", list(CURVE), own_positions=2, site_url=SITE)


class _Base(unittest.TestCase):
    def setUp(self):
        potential_collect.clear_cache()
        self.addCleanup(potential_collect.clear_cache)
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.customer_id, name="Klant", base_url="https://klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

        self.prt = self._patch(potential_collect, "organic_rows", Mock(return_value=("ok", PRT_ROWS, None)))
        self.curve = self._patch(potential_ctr, "own_curve", Mock(side_effect=fake_curve))
        self.gsc = self._patch(potential_collect, "gsc_queries",
                               Mock(return_value=potential_collect._gsc_result("not_configured")))
        self.ahrefs_on = self._patch(potential_collect.ahrefs, "is_configured", Mock(return_value=False))
        self.ahrefs = self._patch(potential_collect.ahrefs, "organic_keywords",
                                  Mock(side_effect=AssertionError("Ahrefs mag niet aangeroepen worden")))

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)
        self.base = f"/api/keywords/customers/{self.customer_id}/potential"

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def get(self, **params):
        response = self.client.get(self.base, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        KeywordPotentialOverview.model_validate(response.json())
        return response.json()

    def set_value(self, value=6000):
        response = self.client.patch(f"{self.base}/assumptions", json={"client_value_eur": value})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def row(self):
        with self.Session() as db:
            return db.get(Row, self.customer_id)

    def cards(self):
        with self.Session() as db:
            return db.query(WorkItem).order_by(WorkItem.created_at).all()


class GetTest(_Base):
    def test_unknown_customer(self):
        self.assertEqual(self.client.get("/api/keywords/customers/onbekend/potential").status_code, 404)

    def test_without_value(self):
        data = self.get()
        self.assertEqual(data["state"], "ok")
        self.assertFalse(data["has_value"])
        self.assertIn("waarde van een nieuwe klant", data["value_message"])
        self.assertEqual(data["assumptions"]["visit_to_lead"], 0.015)
        self.assertEqual(data["assumptions"]["lead_to_client"], 0.25)
        self.assertIsNone(data["assumptions"]["client_value_eur"])
        self.assertEqual(data["assumptions"]["sources"]["client_value_eur"], "default")
        self.assertEqual(data["curve"]["source"], "own")
        self.assertEqual(len(data["curve"]["values"]), 20)
        self.assertEqual(len(data["rows"]), 5)
        self.assertTrue(all(row["value_eur"] is None for row in data["rows"]))
        self.assertIsNone(data["kpis"]["total_value_eur"])
        self.assertGreater(data["kpis"]["extra_visits"], 0)
        self.assertEqual(data["rows"][-1]["keyword"], "dakkapel")
        # Eén PRT-aanroep bij herhaald lezen (korte cache), een nieuwe met refresh.
        self.get()
        self.assertEqual(self.prt.call_count, 1)
        self.get(refresh="true")
        self.assertEqual(self.prt.call_count, 2)

    def test_with_value_figma_example(self):
        self.set_value(6000)
        data = self.get()
        self.assertTrue(data["has_value"])
        self.assertIsNone(data["value_message"])
        top = data["rows"][0]
        self.assertEqual(top["keyword"], "dakkapel plaatsen")
        self.assertEqual((top["position"], top["target"], top["visits"], top["leads"], top["value_eur"]),
                         (9, 3, 290, 4.35, 6525.0))
        self.assertEqual(top["rank"], 1)
        self.assertEqual([row["rank"] for row in data["rows"][:3]], [1, 2, 3])
        self.assertEqual(data["example"]["keyword"], "dakkapel plaatsen")
        self.assertEqual((data["example"]["ctr_now"], data["example"]["ctr_target"]), (0.032, 0.098))
        self.assertEqual(data["kpis"]["best_keyword"], "dakkapel plaatsen")
        self.assertEqual(data["totals"]["keywords"], 4)

    def test_no_prt(self):
        self.prt.return_value = ("not_tracked", [], None)
        data = self.get()
        self.assertEqual((data["state"], data["prt_state"]), ("no_prt", "not_tracked"))
        self.assertIn("ProRankTracker", data["prt_message"])
        self.assertEqual(data["rows"], [])
        self.assertIsNone(data["example"])

    def test_prt_error(self):
        self.prt.return_value = ("error", [], "Posities niet opgehaald uit ProRankTracker: kapot")
        data = self.get()
        self.assertEqual((data["state"], data["prt_state"]), ("no_prt", "error"))
        self.assertIn("kapot", data["prt_message"])


class AssumptionsTest(_Base):
    def test_save_and_reset(self):
        data = self.client.patch(f"{self.base}/assumptions",
                                 json={"visit_to_lead": 0.02, "client_value_eur": 5000}).json()
        self.assertEqual(data["assumptions"]["visit_to_lead"], 0.02)
        self.assertEqual(data["assumptions"]["sources"]["visit_to_lead"], "custom")
        self.assertEqual(data["assumptions"]["sources"]["lead_to_client"], "default")
        self.assertEqual(self.row().assumptions, {"visit_to_lead": 0.02, "client_value_eur": 5000})
        self.assertEqual(self.row().updated_by, USER)

        # Alleen meegestuurde velden veranderen; null zet terug.
        data = self.client.patch(f"{self.base}/assumptions", json={"visit_to_lead": None}).json()
        self.assertEqual(data["assumptions"]["visit_to_lead"], 0.015)
        self.assertEqual(data["assumptions"]["sources"]["visit_to_lead"], "default")
        self.assertEqual(data["assumptions"]["client_value_eur"], 5000)

    def test_bounds(self):
        for body in ({"visit_to_lead": 1.5}, {"lead_to_client": -0.1}, {"client_value_eur": -1},
                     {"ctr_mode": "iets"}):
            self.assertEqual(self.client.patch(f"{self.base}/assumptions", json=body).status_code, 422, body)
        self.assertIsNone(self.row())

    def test_standard_curve_mode(self):
        data = self.client.patch(f"{self.base}/assumptions", json={"ctr_mode": "standard"}).json()
        self.assertEqual((data["curve"]["source"], data["curve"]["reason"]), ("standard", "chosen"))
        self.assertEqual(data["assumptions"]["sources"]["ctr_mode"], "custom")
        self.assertEqual(self.curve.call_args.args[1], "standard")


class BusinessModelTest(_Base):
    def set_webshop(self, webshop):
        with self.Session() as db:
            db.get(CustomerWebsite, self.customer_id).launch_is_webshop = webshop
            db.commit()

    def test_default_from_profile(self):
        for webshop, expected in ((None, "leads"), (False, "leads"), (True, "webshop")):
            self.set_webshop(webshop)
            data = self.get()
            self.assertEqual(data["assumptions"]["business_model"], expected, webshop)
            self.assertEqual(data["assumptions"]["sources"]["business_model"], "profile")

    def test_webshop_profile_without_value_message(self):
        self.set_webshop(True)
        self.assertIn("gemiddelde orderwaarde", self.get()["value_message"])
        response = self.client.post(f"{self.base}/work-queue")
        self.assertEqual(response.status_code, 422)
        self.assertIn("gemiddelde orderwaarde", response.json()["detail"])

    def test_switch_and_reset_keeps_lead_to_client(self):
        self.client.patch(f"{self.base}/assumptions", json={"lead_to_client": 0.4, "client_value_eur": 6000})
        data = self.client.patch(f"{self.base}/assumptions",
                                 json={"business_model": "webshop", "client_value_eur": 85}).json()
        self.assertEqual(data["assumptions"]["business_model"], "webshop")
        self.assertEqual(data["assumptions"]["sources"]["business_model"], "custom")
        self.assertEqual(data["assumptions"]["lead_to_client"], 0.4)  # bewaard, niet gebruikt
        top = data["rows"][0]
        self.assertEqual((top["keyword"], top["leads"], top["value_eur"]), ("dakkapel plaatsen", 4.35, 369.75))
        self.assertEqual((data["example"]["business_model"], data["example"]["lead_to_client"]), ("webshop", 1.0))
        self.assertEqual(self.row().assumptions["business_model"], "webshop")
        self.assertEqual(self.row().assumptions["lead_to_client"], 0.4)

        # Terug naar Aanvragen: de bewaarde 40% telt weer.
        data = self.client.patch(f"{self.base}/assumptions",
                                 json={"business_model": "leads", "client_value_eur": 6000}).json()
        self.assertEqual(data["assumptions"]["business_model"], "leads")
        self.assertEqual(data["rows"][0]["value_eur"], 10440.0)  # 4,35 × 40% × € 6.000
        self.assertEqual(data["example"]["lead_to_client"], 0.4)

        # null: weer het klantprofiel (webshop-vinkje aan).
        self.set_webshop(True)
        data = self.client.patch(f"{self.base}/assumptions", json={"business_model": None}).json()
        self.assertEqual(data["assumptions"]["business_model"], "webshop")
        self.assertEqual(data["assumptions"]["sources"]["business_model"], "profile")
        self.assertNotIn("business_model", self.row().assumptions)

    def test_invalid(self):
        response = self.client.patch(f"{self.base}/assumptions", json={"business_model": "winkel"})
        self.assertEqual(response.status_code, 422)

    def test_work_queue_note_says_orders(self):
        self.client.patch(f"{self.base}/assumptions", json={"business_model": "webshop", "client_value_eur": 85})
        self.assertEqual(self.client.post(f"{self.base}/work-queue").status_code, 200)
        notes = [card.note for card in self.cards()]
        self.assertTrue(all("extra bestellingen" in note and "aanvragen" not in note for note in notes), notes)


class KeywordTest(_Base):
    def test_override_and_reset(self):
        url = f"{self.base}/keywords/Dakkapel%20Prijs"
        data = self.client.patch(url, json={"target": 1, "hours": 2.5}).json()
        row = next(r for r in data["rows"] if r["key"] == "dakkapel prijs")
        self.assertEqual((row["target"], row["target_custom"], row["hours"], row["hours_custom"]), (1, True, 2.5, True))
        self.assertEqual(self.row().overrides, {"dakkapel prijs": {"target": 1, "hours": 2.5}})

        data = self.client.patch(url, json={"hours": None}).json()
        row = next(r for r in data["rows"] if r["key"] == "dakkapel prijs")
        self.assertEqual((row["target"], row["hours_custom"], row["hours"]), (1, False, row["hours_default"]))

        self.client.patch(url, json={"target": None})
        self.assertEqual(self.row().overrides, {})

    def test_bounds(self):
        url = f"{self.base}/keywords/dakkapel"
        for body in ({"target": 0}, {"target": 21}, {"hours": 0.4}, {"hours": 201}):
            self.assertEqual(self.client.patch(url, json=body).status_code, 422, body)

    def test_keyword_with_slash(self):
        response = self.client.patch(f"{self.base}/keywords/24/7 service", json={"target": 2})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("24/7 service", self.row().overrides)


class WorkQueueTest(_Base):
    def post(self):
        return self.client.post(f"{self.base}/work-queue")

    def test_refused_without_value(self):
        response = self.post()
        self.assertEqual(response.status_code, 422)
        self.assertIn("waarde van een nieuwe klant", response.json()["detail"])
        self.assertEqual(self.cards(), [])

    def test_refused_without_rows(self):
        self.set_value()
        self.prt.return_value = ("ok", [{"name": "dakkapel", "rank": "1", "localmonthlysearches": "100"}], None)
        potential_collect.clear_cache()  # de PRT-rijen van de PATCH staan nog in de korte cache
        self.assertEqual(self.post().status_code, 422)

    def test_creates_top3_then_skips(self):
        self.set_value(6000)
        response = self.post()
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["created"], data["skipped"]), (3, 0))
        self.assertEqual(data["titles"][0], "Optimaliseren: dakkapel plaatsen (positie 9 → 3)")
        cards = self.cards()
        self.assertEqual(len(cards), 3)
        self.assertTrue(all(card.kind == "content" and card.source == "manual" for card in cards))
        # Komen binnen als kans op de werkvoorraad.
        self.assertEqual({card.status for card in cards}, {"kans"})
        first = next(card for card in cards if card.title == data["titles"][0])
        self.assertIn("€ 4.568 – € 8.483", first.note)  # 70%–130% van € 6.525
        self.assertIn("Uren: 10", first.note)
        self.assertIn("€ per uur: € 653", first.note)
        self.assertIn("extra aanvragen: 4,3 per maand", first.note)

        # De bestaande kansen tellen als open kaart: niets dubbel.
        again = self.post().json()
        self.assertEqual((again["created"], again["skipped"]), (0, 3))
        self.assertEqual(sorted(again["skipped_titles"]), sorted(data["titles"]))
        self.assertEqual(len(self.cards()), 3)

    def test_card_in_any_open_column_blocks(self):
        self.set_value(6000)
        titles = self.post().json()["titles"]
        with self.Session() as db:
            for card, status in zip(db.query(WorkItem).order_by(WorkItem.title).all(), ("voorstel", "todo", "review")):
                card.status = status
            db.commit()
        again = self.post().json()
        self.assertEqual((again["created"], again["skipped"]), (0, 3))
        self.assertEqual(sorted(again["skipped_titles"]), sorted(titles))

    def test_done_card_does_not_block(self):
        self.set_value(6000)
        self.post()
        with self.Session() as db:
            for card in db.query(WorkItem).all():
                card.status = "done"
            db.commit()
        self.assertEqual(self.post().json()["created"], 3)


GSC_QUERIES = [
    {"query": "dakkapel prijs", "position": 12.4, "impressions": 9000, "url": "https://klant.nl/prijs/"},
    {"query": "seo apeldoorn", "position": 7.6, "impressions": 1200, "url": "https://klant.nl/seo/"},
]
AHREFS_RAW = [
    {"keyword": "dakkapel bouwen", "best_position": 12, "volume": 700, "best_position_url": "https://klant.nl/bouwen/"},
    {"keyword": "seo apeldoorn", "best_position": 9, "volume": 400, "best_position_url": "https://klant.nl/x/"},
    {"keyword": "klant dakkapel", "best_position": 2, "volume": 900, "best_position_url": "https://klant.nl/"},
]


def gsc_ok(queries=GSC_QUERIES):
    return potential_collect._gsc_result("ok", queries=[dict(q) for q in queries], site_url=SITE,
                                         is_brand=lambda q: q.startswith("klant"))


class SourcesTest(_Base):
    def setUp(self):
        super().setUp()
        self.gsc.return_value = gsc_ok()
        self.ahrefs_on.return_value = True
        self.ahrefs.side_effect = None
        self.ahrefs.return_value = AhrefsResult(rows=AHREFS_RAW, units=72)
        with self.Session() as db:
            db.add(CustomerKeywordOpportunities(
                customer_website_id=self.customer_id, status="completed", created_by=USER,
                data={"customer_domain": "klant.nl", "opportunities": [
                    {"key": "dakkapel laten plaatsen", "keyword": "dakkapel laten plaatsen", "type": "new_page",
                     "volume": 600},
                    {"key": "dakkapel prijs", "keyword": "dakkapel prijs", "type": "new_page", "volume": 1900},
                    {"key": "dakkapel kosten", "keyword": "dakkapel kosten", "type": "quick_win", "volume": 800},
                ]},
                created_at=_now(), updated_at=_now()))
            db.commit()

    def test_merged_rows_pages_and_states(self):
        data = self.get()
        rows = {row["key"]: row for row in data["rows"]}
        self.assertEqual(set(rows), {r["name"] for r in PRT_ROWS} | {"seo apeldoorn", "dakkapel bouwen",
                                                                      "dakkapel laten plaatsen"})
        self.assertNotIn("klant dakkapel", rows)  # merk
        prijs = rows["dakkapel prijs"]
        self.assertEqual((prijs["position"], prijs["volume"], prijs["sources"]), (14, 1900, ["prt", "gsc"]))
        self.assertEqual(prijs["url"], "https://klant.nl/prijs/")  # PRT zonder URL: Search Console
        seo = rows["seo apeldoorn"]
        self.assertEqual((seo["position"], seo["volume"], seo["volume_estimated"], seo["url"], seo["sources"]),
                         (8, 400, False, "https://klant.nl/seo/", ["gsc", "ahrefs"]))
        new = rows["dakkapel laten plaatsen"]
        self.assertEqual((new["kind"], new["sources"], new["hours"], new["target"]),
                         ("new_page", ["opportunity"], 16, 5))
        self.assertEqual(rows["dakkapel"]["kind"], "ranking")

        states = data["source_states"]
        self.assertEqual({name: states[name]["state"] for name in ("prt", "gsc", "ahrefs", "opportunities")},
                         {"prt": "ok", "gsc": "ok", "ahrefs": "ok", "opportunities": "ok"})
        self.assertEqual({name: states[name]["keywords"] for name in ("prt", "gsc", "ahrefs", "opportunities")},
                         {"prt": 5, "gsc": 2, "ahrefs": 2, "opportunities": 1})
        self.assertEqual(states["ahrefs_units"], 72)
        self.assertIsNotNone(states["ahrefs_fetched_at"])

        page_keys = {page["key"]: page for page in data["pages"]}
        self.assertIn("new:dakkapel laten plaatsen", page_keys)
        self.assertIn("klant.nl/seo", page_keys)
        self.assertEqual(sum(page["keyword_count"] for page in data["pages"]), len(data["rows"]))
        self.assertEqual(sum(page["visits"] for page in data["pages"]), sum(row["visits"] for row in data["rows"]))

        # Ahrefs één keer opgehaald met de juiste vraag, en bewaard.
        args, kwargs = self.ahrefs.call_args
        self.assertEqual(args[0], "klant.nl")
        self.assertEqual((kwargs["position_min"], kwargs["position_max"], kwargs["limit"]), (1, 50, 200))
        stored = self.row()
        self.assertEqual((stored.ahrefs_target, stored.ahrefs_units), ("klant.nl", 72))
        self.assertEqual(len(stored.ahrefs_rows), 3)
        self.assertIsNone(stored.updated_by)

        # Een tweede GET (ook met refresh) haalt Ahrefs niet opnieuw op, Search Console wel met refresh.
        self.get()
        self.get(refresh="true")
        self.assertEqual(self.ahrefs.call_count, 1)
        self.assertTrue(self.gsc.call_args.kwargs["refresh"])

    def _set_fetched(self, days_ago):
        self.get()
        with self.Session() as db:
            db.get(Row, self.customer_id).ahrefs_fetched_at = _now() - timedelta(days=days_ago)
            db.commit()

    def test_refetched_after_30_days(self):
        self._set_fetched(29)
        self.get()
        self.assertEqual(self.ahrefs.call_count, 1)
        self._set_fetched(31)
        self.assertEqual(self.ahrefs.call_count, 1)
        self.get()
        self.assertEqual(self.ahrefs.call_count, 2)
        self.get()
        self.assertEqual(self.ahrefs.call_count, 2)

    def test_error_keeps_previous_state(self):
        self._set_fetched(31)
        before = self.row().ahrefs_fetched_at
        self.ahrefs.side_effect = AhrefsServiceError("Ahrefs: te veel verzoeken")
        data = self.get()
        self.assertEqual(data["source_states"]["ahrefs"]["state"], "ok")
        self.assertIn("eerder opgehaalde stand", data["source_states"]["ahrefs"]["message"])
        self.assertIn("te veel verzoeken", data["source_states"]["ahrefs"]["message"])
        self.assertIn("dakkapel bouwen", {row["key"] for row in data["rows"]})
        stored = self.row()
        self.assertEqual(stored.ahrefs_fetched_at, before)
        self.assertEqual(len(stored.ahrefs_rows), 3)
        self.assertIn("te veel verzoeken", stored.ahrefs_error)

    def test_error_without_previous_state_retries(self):
        self.ahrefs.side_effect = AhrefsServiceError("kapot")
        data = self.get()
        self.assertEqual(data["source_states"]["ahrefs"]["state"], "error")
        self.assertIn("kapot", data["source_states"]["ahrefs"]["message"])
        self.assertEqual(data["source_states"]["ahrefs"]["keywords"], 0)
        self.assertIsNone(self.row().ahrefs_fetched_at)
        self.get()
        self.assertEqual(self.ahrefs.call_count, 2)
        # PATCH haalt Ahrefs nooit op.
        self.client.patch(f"{self.base}/assumptions", json={"client_value_eur": 6000})
        self.assertEqual(self.ahrefs.call_count, 2)

    def test_refresh_button(self):
        self.get()
        self.ahrefs.return_value = AhrefsResult(rows=AHREFS_RAW[:1], units=24)
        response = self.client.post(f"{self.base}/ahrefs/refresh")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(self.ahrefs.call_count, 2)
        self.assertEqual(data["source_states"]["ahrefs_units"], 24)
        self.assertNotIn("seo apeldoorn", {row["key"] for row in data["rows"] if "ahrefs" in row["sources"]})

    def test_ahrefs_not_configured(self):
        self.ahrefs_on.return_value = False
        data = self.get()
        self.assertEqual(data["source_states"]["ahrefs"]["state"], "not_configured")
        self.assertEqual(self.client.post(f"{self.base}/ahrefs/refresh").status_code, 200)
        self.ahrefs.assert_not_called()

    def test_gsc_not_in_search_console_is_a_message(self):
        self.gsc.return_value = potential_collect._gsc_result("no_property")
        data = self.get()
        self.assertEqual(data["source_states"]["gsc"]["state"], "no_property")
        self.assertIn("niet in Search Console", data["source_states"]["gsc"]["message"])
        self.assertEqual(data["source_states"]["gsc"]["keywords"], 0)
        self.assertEqual(data["state"], "ok")

    def test_rows_without_prt(self):
        self.prt.return_value = ("not_tracked", [], None)
        data = self.get()
        self.assertEqual((data["state"], data["prt_state"]), ("ok", "not_tracked"))
        self.assertEqual(data["source_states"]["prt"]["keywords"], 0)
        self.assertGreater(len(data["rows"]), 0)

    def test_no_opportunities_run(self):
        with self.Session() as db:
            db.query(CustomerKeywordOpportunities).delete()
            db.commit()
        data = self.get()
        self.assertEqual(data["source_states"]["opportunities"]["state"], "none")
        self.assertNotIn("dakkapel laten plaatsen", {row["key"] for row in data["rows"]})

    def test_work_queue_pages(self):
        self.set_value(6000)
        overview = self.get()
        response = self.client.post(f"{self.base}/work-queue", json={"mode": "pages"})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["created"], 3)
        top = [page for page in overview["pages"] if page["rank"]]
        self.assertEqual(len(top), 3)
        for page, title in zip(top, data["titles"]):
            if page["kind"] == "new_page":
                self.assertEqual(title, "Nieuwe pagina: " + page["label"].split(" · ", 1)[1])
            elif page["kind"] == "page":
                word = "zoekwoord" if page["keyword_count"] == 1 else "zoekwoorden"
                self.assertEqual(title, f"Optimaliseren: {page['path']} ({page['keyword_count']} {word})")
        cards = self.cards()
        first = next(card for card in cards if card.title == data["titles"][0])
        self.assertIn("Zoekwoorden: ", first.note)
        self.assertIn("per pagina", first.note)
        again = self.client.post(f"{self.base}/work-queue", json={"mode": "pages"}).json()
        self.assertEqual((again["created"], again["skipped"]), (0, 3))

    def test_work_queue_pages_title_and_note(self):
        self.set_value(6000)
        rows = {row["key"]: potential_router.PotentialRow.model_validate(row) for row in self.get()["rows"]}
        page = potential_router.PotentialPage(key="klant.nl/x", kind="page", url="https://klant.nl/x/", path="/x/",
                                              label="/x/", keys=["dakkapel plaatsen", "dakkapel prijs"],
                                              keyword_count=2, value_eur=1000, hours=10, per_hour_eur=100)
        self.assertEqual(potential_router.page_title(page, rows), "Optimaliseren: /x/ (2 zoekwoorden)")
        note = potential_router.page_note(page, rows)
        self.assertIn("Pagina: https://klant.nl/x/", note)
        self.assertIn("dakkapel plaatsen (positie 9 → 3), dakkapel prijs (positie 14 → 5)", note)
        new = potential_router.PotentialPage(key="new:a", kind="new_page", label="Nieuwe pagina · a",
                                             keys=["dakkapel laten plaatsen"], keyword_count=1)
        self.assertEqual(potential_router.page_title(new, rows), "Nieuwe pagina: dakkapel laten plaatsen")
        self.assertEqual(potential_router.task_title(rows["dakkapel laten plaatsen"]),
                         "Nieuwe pagina: dakkapel laten plaatsen")

    def test_work_queue_keywords_mode_explicit(self):
        self.set_value(6000)
        response = self.client.post(f"{self.base}/work-queue", json={"mode": "keywords"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["created"], 3)
        self.assertEqual(self.client.post(f"{self.base}/work-queue", json={"mode": "x"}).status_code, 422)


class FormatTest(unittest.TestCase):
    def test_dutch(self):
        self.assertEqual(eur(6525.4), "€ 6.525")
        self.assertEqual(eur(1234567), "€ 1.234.567")
        self.assertEqual(number(10.0), "10")
        self.assertEqual(number(7.5), "7,5")

    def test_title_without_position(self):
        from app.features.keywords.potential_schemas import PotentialRow

        row = PotentialRow(key="a", keyword="a", position=None, target=5, target_default=5, hours=24,
                           hours_default=24)
        self.assertEqual(potential_router.task_title(row), "Optimaliseren: a (positie – → 5)")


if __name__ == "__main__":
    unittest.main()
