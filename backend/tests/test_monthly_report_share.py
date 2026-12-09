"""Delen van het maandrapport en de klantweergave (router.py: share/client-view,
public_router.py, mappers.to_client_view), plus oude rapporten en de nieuwe promptblokken.

In-memory SQLite; de rate limit (Redis) is vervangen. "Vandaag" staat vast op 25 november 2026.
"""
import json
import unittest
import uuid
from datetime import date, datetime, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerWebsite, MonthlyReport as Row, User
from app.db.session import get_db
from app.features.monthly_report import public_router as public_module
from app.features.monthly_report import router as router_module
from app.features.monthly_report.public_router import router as public_router
from app.features.monthly_report.router import router
from app.features.monthly_report.schemas import ReportData
from app.features.monthly_report.services import report_agent as agent

USER = "user-1"
MONTH = "2026-11"
TODAY = date(2026, 11, 25)


def _now():
    return datetime.now(timezone.utc)


OLD_DATA = {
    "version": 1, "month": MONTH, "collected_at": "2026-11-25T10:00:00+00:00",
    "period": {"start": "2026-11-01", "end": "2026-11-22", "days": 22, "complete": False},
    "metrics": {
        "clicks": {"state": "ok", "value": 1240, "previous": 1105, "delta": 135, "delta_pct": 12.2,
                   "property": "sc-domain:klant.nl", "property_source": "auto", "impressions": 48210},
        "top10": {"state": "ok", "value": 18, "previous": 15, "delta": 3, "total": 42},
        "leads": {"state": "manual", "value": 14, "previous": 10, "previous_source": "manual"},
        "ai_mentions": {"state": "error", "message": "ProRankTracker-data niet opgehaald: geheime fout"},
    },
    "work": {"changes": [{"id": "W1", "topic": "meta_description", "label": "Meta description", "count": 5,
                          "pages": 5, "verified": 4, "examples": []}]},
}
NEW_DATA = {
    **OLD_DATA,
    "version": 2,
    "positions": {
        "state": "ok", "source": "prt", "max_position": 100, "captured_at": "2026-11-25T09:00:00+00:00",
        "total": 3, "clicks_state": "ok",
        "counts": {"top3": 1, "top10": 2, "improved": 1, "declined": 1, "new": 0, "lost": 0},
        "keywords": [
            {"keyword": "seo bureau", "position": 3, "previous": 9, "status": "up", "volume": 880,
             "clicks": 30, "clicks_previous": 12, "impressions": 400, "url": "https://klant.nl/seo/"},
            {"keyword": "webshop", "position": 14, "previous": 6, "status": "down", "volume": 90,
             "clicks": 2, "clicks_previous": 9},
            {"keyword": "contact", "position": 8, "previous": 8, "status": "same"},
        ],
    },
    "clicks_trend": [{"month": "2026-10", "clicks": None, "impressions": None},
                     {"month": "2026-11", "clicks": 1240, "impressions": 48210}],
    "ai": {"state": "error", "message": "Interne fout: token XYZ"},
}
REPORT = {
    "version": 2, "summary": ["Goede maand.", "Volgende maand meer."],
    "work_done": [{"text": "Titels verbeterd.", "refs": ["W1"]}],
    "next_month": [{"text": "Pagina live zetten.", "refs": ["N1"]}],
    "review_notes": [{"text": "GEHEIME NOTITIE voor de specialist", "source": "agent"}],
}


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.customer_id = str(uuid.uuid4())
        with self.Session() as db:
            db.add(User(id=USER, email="jordy@iexist.nl", password_hash="x", created_at=_now(), updated_at=_now()))
            db.add(CustomerWebsite(id=self.customer_id, name="Klant BV", base_url="https://www.klant.nl/",
                                   domain="klant.nl", created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

        self._patch(router_module, "today_local", Mock(return_value=TODAY))
        self.rate_limit = self._patch(public_module, "enforce_rate_limit", Mock())

        app = FastAPI()
        app.include_router(router)
        app.include_router(public_router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def _patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def add(self, *, data=NEW_DATA, report=REPORT, status="completed", manual=None):
        with self.Session() as db:
            row = Row(id=str(uuid.uuid4()), customer_website_id=self.customer_id, month=MONTH, status=status,
                      data=data, report=report, manual=manual or {"leads": 14, "updated_by": "SECRET-USER"},
                      ai_usage={"cost_usd": 1.23}, created_by=USER, created_at=_now(), updated_at=_now(),
                      completed_at=datetime(2026, 11, 25, 10, 5, tzinfo=timezone.utc), error_message=None)
            db.add(row)
            db.commit()
            return row.id

    def get(self, report_id):
        with self.Session() as db:
            return db.get(Row, report_id)

    def url(self, suffix=""):
        return f"/api/monthly-reports/customers/{self.customer_id}/reports/{MONTH}{suffix}"


class ShareTest(_Base):
    def test_share_and_unshare_keep_token(self):
        report_id = self.add()
        response = self.client.post(self.url("/share"), json={"shared": True})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        token = body["share_token"]
        self.assertEqual(len(token), 43)
        self.assertIsNotNone(body["shared_at"])
        self.assertIsNone(body["first_viewed_at"])
        shared_at = body["shared_at"]

        # Opnieuw delen: zelfde token en zelfde moment.
        again = self.client.post(self.url("/share"), json={"shared": True}).json()
        self.assertEqual((again["share_token"], again["shared_at"]), (token, shared_at))

        off = self.client.post(self.url("/share"), json={"shared": False}).json()
        self.assertEqual((off["share_token"], off["shared_at"]), (token, None))
        self.assertEqual(self.client.get(f"/api/monthly-report-share/{token}").status_code, 404)

        on = self.client.post(self.url("/share"), json={"shared": True}).json()
        self.assertEqual(on["share_token"], token)
        self.assertEqual(self.get(report_id).share_token, token)
        # GET van het rapport geeft de deelvelden ook.
        self.assertEqual(self.client.get(self.url()).json()["share_token"], token)

    def test_share_needs_completed_text(self):
        self.assertEqual(self.client.post(self.url("/share"), json={"shared": True}).status_code, 409)
        self.add(report=None, status="failed")
        response = self.client.post(self.url("/share"), json={"shared": True})
        self.assertEqual(response.status_code, 409)
        self.assertIn("voltooid", response.json()["detail"])

    def test_share_during_new_run(self):
        # Opnieuw genereren loopt: de vorige tekst staat er nog, delen kan.
        self.add(status="writing")
        self.assertEqual(self.client.post(self.url("/share"), json={"shared": True}).status_code, 200)


class PublicTest(_Base):
    def share(self):
        self.add()
        return self.client.post(self.url("/share"), json={"shared": True}).json()["share_token"]

    def test_unknown_or_unshared_is_404(self):
        for token in ("onbekend", "x" * 100):
            response = self.client.get(f"/api/monthly-report-share/{token}")
            self.assertEqual((response.status_code, response.json()["detail"]), (404, "Niet gevonden."))
        self.rate_limit.assert_called()

    def test_first_viewed_at_set_once(self):
        token = self.share()
        self.assertIsNone(self.client.get(self.url()).json()["first_viewed_at"])
        response = self.client.get(f"/api/monthly-report-share/{token}")
        self.assertEqual(response.status_code, 200)
        first = self.client.get(self.url()).json()["first_viewed_at"]
        self.assertIsNotNone(first)
        self.client.get(f"/api/monthly-report-share/{token}")
        self.assertEqual(self.client.get(self.url()).json()["first_viewed_at"], first)
        # Het interne voorbeeld zet niets.
        self.assertEqual(self.client.get(self.url("/client-view")).status_code, 200)

    def test_client_view_leaks_nothing_internal(self):
        token = self.share()
        public = self.client.get(f"/api/monthly-report-share/{token}").json()
        internal = self.client.get(self.url("/client-view")).json()
        self.assertEqual(public, internal)
        text = json.dumps(public)
        for secret in ("GEHEIME NOTITIE", "review_notes", "sc-domain", "property", "SECRET-USER", "updated_by",
                       "ai_usage", "cost_usd", "refs", "W1", "N1", "geheime fout", "token XYZ", "error_message"):
            self.assertNotIn(secret, text)

        self.assertEqual((public["customer_name"], public["domain"], public["month"], public["prepared_by"]),
                         ("Klant BV", "klant.nl", MONTH, "Jordy"))
        self.assertEqual(public["summary"], ["Goede maand.", "Volgende maand meer."])
        self.assertEqual(public["work_done"], [{"text": "Titels verbeterd."}])
        self.assertEqual(public["next_month"], [{"text": "Pagina live zetten."}])
        # Alleen bruikbare tegels (ai_mentions staat op error), in de vaste volgorde.
        self.assertEqual([(t["key"], t["label"], t["value"], t["delta"]) for t in public["tiles"]], [
            ("clicks", "Bezoekers uit Google", 1240, 135),
            ("top10", "Zoekwoorden in top 10", 18, 3),
            ("leads", "Aanvragen via Google", 14, 4),
        ])
        self.assertEqual((public["tiles"][0]["delta_pct"], public["tiles"][1]["total"],
                          public["tiles"][1]["total_label"]), (12.2, 42, "zoekwoorden"))
        self.assertEqual(public["positions"]["keywords"][0]["keyword"], "seo bureau")
        self.assertEqual(public["ai"]["state"], "error")
        self.assertEqual(public["ai"]["message"], "Voor deze maand is er geen meting van de AI-zichtbaarheid.")
        self.assertEqual(public["sources"], ["Google Search Console", "ProRankTracker"])
        self.assertEqual(public["clicks_trend"][0], {"month": "2026-10", "clicks": None, "impressions": None})

    def test_old_report_without_new_fields(self):
        self.add(data=OLD_DATA)
        token = self.client.post(self.url("/share"), json={"shared": True}).json()["share_token"]
        public = self.client.get(f"/api/monthly-report-share/{token}").json()
        self.assertEqual((public["positions"], public["ai"], public["clicks_trend"]), (None, None, []))
        self.assertEqual(len(public["tiles"]), 3)
        internal = self.client.get(self.url()).json()
        self.assertEqual((internal["data"]["version"], internal["data"]["positions"]), (1, None))

    def test_client_view_404_without_text(self):
        self.assertEqual(self.client.get(self.url("/client-view")).status_code, 404)
        self.add(report=None, status="failed")
        self.assertEqual(self.client.get(self.url("/client-view")).status_code, 404)


class OldDataTest(unittest.TestCase):
    def test_old_report_data_validates(self):
        data = ReportData.model_validate(OLD_DATA)
        self.assertEqual((data.version, data.positions, data.clicks_trend, data.ai), (1, None, [], None))
        self.assertIsNone(data.metrics.top10.total_label)
        self.assertEqual(ReportData.model_validate(NEW_DATA).positions.counts.top10, 2)


class AgentBlocksTest(unittest.TestCase):
    def customer(self):
        return agent.ReportCustomer(name="Klant", domain="klant.nl")

    def test_positions_and_ai_blocks(self):
        data = ReportData.model_validate({
            **NEW_DATA,
            "ai": {"state": "ok", "measured_at": "2026-11-27T06:00:00+00:00", "mentioned": 11, "cited": 4,
                   "total": 60, "mentioned_previous": 9, "total_previous": 58,
                   "platforms": [{"key": "chatgpt", "label": "ChatGPT", "mentioned": 5, "cited": 2, "total": 10},
                                 {"key": "aio", "label": "AI Overviews", "mentioned": 6, "cited": 0, "total": 20}]},
        })
        data.metrics.ai_mentions = data.metrics.ai_mentions.model_copy(update={
            "state": "ok", "value": 11, "previous": 9, "delta": 2, "total": 60, "total_label": "antwoorden"})
        prepared = agent.build_report_prompt(data, self.customer())
        prompt = prepared.prompt
        block = prompt[prompt.index("<posities>"):prompt.index("</posities>")]
        self.assertIn("Bron: ProRankTracker", block)
        self.assertIn("Gevolgde zoekwoorden: 3; in de top 3: 1; in de top 10: 2; gestegen: 1; gedaald: 1", block)
        self.assertIn('- "seo bureau": van positie 9 naar positie 3 (6 plaatsen omhoog); klikken: 30 '
                      "(vorige periode: 12)", block)
        self.assertIn('- "webshop": van positie 6 naar positie 14 (8 plaatsen omlaag)', block)
        self.assertNotIn("contact", block)
        ai = prompt[prompt.index("<ai>"):prompt.index("</ai>")]
        self.assertIn("27 november 2026", ai)
        self.assertIn("genoemd in 11 van de 60 antwoorden", ai)
        self.assertIn("vorige maand: 9 van de 58; verschil: +2", ai)
        self.assertIn("Sterkste platform: ChatGPT (genoemd in 5 van de 10 antwoorden)", ai)
        self.assertIn("11 van de 60 antwoorden; vorige maand: 9", prompt)
        for allowed in ("30", "12", "6", "8", "14", "58", "4"):
            self.assertIn(allowed, prepared.allowed_numbers)
        self.assertIn("<posities>", prepared.system)

        notes = agent._number_notes(["De positie van seo bureau steeg 6 plaatsen naar 3, met 30 klikken."],
                                    prepared.allowed_numbers)
        self.assertEqual(notes, [])

    def test_monitor_block_and_no_blocks_when_not_ok(self):
        data = ReportData.model_validate({**NEW_DATA, "positions": {
            "state": "ok", "source": "monitor", "max_position": 10, "compared_to": "2026-11-03", "total": 1,
            "counts": {"top3": 0, "top10": 0, "improved": 0, "declined": 0, "new": 0, "lost": 1},
            "keywords": [{"keyword": "seo", "position": None, "previous": 4, "status": "lost"}]}})
        prompt = agent.build_report_prompt(data, self.customer()).prompt
        self.assertIn("vergeleken met de controle van 3 november 2026", prompt)
        self.assertNotIn("<ai>", prompt)

        data = ReportData.model_validate({**NEW_DATA, "positions": {"state": "out_of_window", "message": "x"}})
        prompt = agent.build_report_prompt(data, self.customer()).prompt
        self.assertNotIn("<posities>", prompt)


if __name__ == "__main__":
    unittest.main()
