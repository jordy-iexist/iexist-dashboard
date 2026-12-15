"""Soort klant (klant / affiliate / lead) op customer_websites.

Draait tegen de dev-database in één transactie die na elke test wordt teruggedraaid:
aangemaakte klanten blijven dus niet achter.
"""

import typing
import unittest
import uuid

from app.db.models import CUSTOMER_KINDS
from app.features.seo_tracker.mappers import to_customer_website_item
from app.features.seo_tracker.schemas import CustomerKind


class CustomerKindConstantsTest(unittest.TestCase):
    def test_literal_matches_model_constant(self):
        self.assertEqual(typing.get_args(CustomerKind), CUSTOMER_KINDS)

    def test_mapper_falls_back_to_klant(self):
        record = {
            "id": "x", "name": "x", "base_url": "https://x.nl", "domain": "x.nl",
            "created_by": "u", "created_at": "2026-12-15T00:00:00Z",
            "updated_at": "2026-12-15T00:00:00Z",
        }
        self.assertEqual(to_customer_website_item(record).kind, "klant")
        self.assertEqual(to_customer_website_item({**record, "kind": "raar"}).kind, "klant")
        self.assertEqual(to_customer_website_item({**record, "kind": "lead"}).kind, "lead")


def _dev_db_available() -> bool:
    try:
        from sqlalchemy import text

        from app.db.session import engine
        with engine.connect() as conn:
            conn.execute(text("select kind from customer_websites limit 1"))
        return True
    except Exception:
        return False


@unittest.skipUnless(_dev_db_available(), "dev-database (met migratie 0073) niet bereikbaar")
class CustomerKindApiTest(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from sqlalchemy.orm import Session

        from app.core.dependencies import require_user_id
        from app.db.models import User
        from app.db.session import engine, get_db
        from app.main import app

        self.conn = engine.connect()
        self.outer = self.conn.begin()
        self.db = Session(bind=self.conn, join_transaction_mode="create_savepoint")
        user = self.db.query(User).first()
        self.user_id = user.id if user else "test-user"
        self.app = app
        app.dependency_overrides[require_user_id] = lambda: self.user_id
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        from app.core.dependencies import require_user_id
        from app.db.session import get_db

        self.app.dependency_overrides.pop(require_user_id, None)
        self.app.dependency_overrides.pop(get_db, None)
        self.db.close()
        self.outer.rollback()
        self.conn.close()

    def _create(self, **extra):
        slug = uuid.uuid4().hex[:10]
        return self.client.post(
            "/api/customers",
            json={"name": f"Soorttest {slug}", "base_url": f"https://soorttest-{slug}.nl", **extra},
        )

    def test_create_without_kind_is_klant(self):
        res = self._create()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["kind"], "klant")
        detail = self.client.get(f"/api/customers/{res.json()['id']}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["kind"], "klant")

    def test_create_with_lead(self):
        res = self._create(kind="lead")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["kind"], "lead")

    def test_seo_tracker_create_is_klant(self):
        slug = uuid.uuid4().hex[:10]
        res = self.client.post(
            "/api/seo/websites",
            json={"name": f"Soorttest {slug}", "base_url": f"https://soorttest-{slug}.nl"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["kind"], "klant")

    def test_patch_to_affiliate_and_omitted_keeps_it(self):
        customer_id = self._create().json()["id"]
        res = self.client.patch(f"/api/customers/{customer_id}", json={"kind": "affiliate"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["kind"], "affiliate")
        # Een PATCH zonder kind laat de soort ongemoeid.
        res = self.client.patch(f"/api/customers/{customer_id}", json={"seo_goals": "Meer leads"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["kind"], "affiliate")

    def test_invalid_kind_is_422(self):
        self.assertEqual(self._create(kind="partner").status_code, 422)
        customer_id = self._create().json()["id"]
        res = self.client.patch(f"/api/customers/{customer_id}", json={"kind": "partner"})
        self.assertEqual(res.status_code, 422)
        self.assertEqual(self.client.get("/api/customers?kind=partner").status_code, 422)

    def test_list_filter_by_kind(self):
        lead_id = self._create(kind="lead").json()["id"]
        klant_id = self._create().json()["id"]
        res = self.client.get("/api/customers?kind=lead")
        self.assertEqual(res.status_code, 200, res.text)
        websites = res.json()["websites"]
        ids = {w["id"] for w in websites}
        self.assertIn(lead_id, ids)
        self.assertNotIn(klant_id, ids)
        self.assertTrue(all(w["kind"] == "lead" for w in websites))
        # Zonder filter komen beide terug, elk met hun soort.
        all_items = {w["id"]: w["kind"] for w in self.client.get("/api/customers").json()["websites"]}
        self.assertEqual(all_items[lead_id], "lead")
        self.assertEqual(all_items[klant_id], "klant")


if __name__ == "__main__":
    unittest.main()
