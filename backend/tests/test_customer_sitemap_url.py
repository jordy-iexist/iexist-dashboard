"""PATCH /api/customers/{id}: de handmatige sitemap-URL (terugval voor de scans).

In-memory SQLite; de URL-guard (DNS) is vervangen. Geen netwerk.
"""
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.core.url_guard import UnsafeURLError
from app.db.models import Base, CustomerWebsite
from app.db.session import get_db
from app.features.customers import router as customers_router

USER = "user-1"
SITEMAP = "https://www.klant.nl/content/kaart.xml"


def _now():
    return datetime.now(timezone.utc)


class CustomerSitemapUrlTest(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine)
        self.cid = str(uuid.uuid4())
        with self.Session() as db:
            db.add(CustomerWebsite(id=self.cid, name="Klant", base_url="https://www.klant.nl/", domain="klant.nl",
                                   created_by=USER, created_at=_now(), updated_at=_now()))
            db.commit()

        self.guard = Mock(return_value=None)
        patcher = patch.object(customers_router, "validate_external_url", self.guard)
        patcher.start()
        self.addCleanup(patcher.stop)
        # SQLite accepteert geen ISO-tekst in een DateTime-kolom (Postgres wel).
        patcher = patch.object(customers_router, "utc_now_iso", _now)
        patcher.start()
        self.addCleanup(patcher.stop)

        app = FastAPI()
        app.include_router(customers_router.router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def patch_customer(self, body):
        return self.client.patch(f"/api/customers/{self.cid}", json=body)

    def stored(self):
        with self.Session() as db:
            return db.get(CustomerWebsite, self.cid).sitemap_url

    def test_save_and_read_back(self):
        response = self.patch_customer({"sitemap_url": f"  {SITEMAP} "})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["sitemap_url"], SITEMAP)
        self.assertEqual(self.stored(), SITEMAP)
        self.guard.assert_called_once_with(SITEMAP)

        detail = self.client.get(f"/api/customers/{self.cid}")
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["sitemap_url"], SITEMAP)

    def test_clear(self):
        self.patch_customer({"sitemap_url": SITEMAP})
        for empty in ("   ", None):
            self.patch_customer({"sitemap_url": SITEMAP})
            response = self.patch_customer({"sitemap_url": empty})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIsNone(response.json()["sitemap_url"])
            self.assertIsNone(self.stored())

    def test_other_fields_leave_sitemap_alone(self):
        self.patch_customer({"sitemap_url": SITEMAP})
        response = self.patch_customer({"seo_goals": "Meer aanvragen"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.stored(), SITEMAP)

    def test_invalid_urls(self):
        self.patch_customer({"sitemap_url": SITEMAP})
        for value in ("geen url", "ftp://www.klant.nl/sitemap.xml", "https://", "/sitemap.xml",
                      "https://www.klant.nl/" + "a" * 500):
            response = self.patch_customer({"sitemap_url": value})
            self.assertEqual(response.status_code, 422, value)
            self.assertIsInstance(response.json()["detail"], str)
        self.assertEqual(self.stored(), SITEMAP)  # niets gewijzigd

    def test_internal_address_refused(self):
        self.guard.side_effect = UnsafeURLError("URL wijst naar een intern of gereserveerd IP-adres.")
        response = self.patch_customer({"sitemap_url": "http://127.0.0.1/sitemap.xml"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("intern", response.json()["detail"])
        self.assertIsNone(self.stored())


if __name__ == "__main__":
    unittest.main()
