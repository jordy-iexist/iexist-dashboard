"""Posities › gevolgde zoekwoorden (features/rank_tracking): router + services op in-memory SQLite.

ProRankTracker is nep (`prt._request` geeft vaste antwoorden en legt elke aanroep vast); het
inplannen van controles is nep. Er gaat niets naar buiten en nooit iets naar PRT dat schrijft.
Deze tests draaien met PRORANKTRACKER_ADD_TERMS_ENABLED uit (`prt_add_supported` False: status
"pending"); het echte toevoegen staat in tests/test_rank_tracking_prt_add.py.
"""
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import require_user_id
from app.db.models import Base, CustomerKeywordSuggestion, CustomerTrackedKeyword, CustomerWebsite
from app.db.session import get_db
from app.features.rank_tracking import router as router_module
from app.features.rank_tracking.router import router
from app.features.rank_tracking.services import tracked
from app.services.proranktracker import client as prt

USER = "user-1"
CID = "klant-1"
OTHER = "klant-2"
API = f"/api/customers/{CID}/positions"
NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)


def prt_row(name, rank=5, term_id=1, location="Netherlands", engine="Google.nl"):
    return {"name": name, "rank": rank, "monthagorank": rank, "term_type": "organic", "is_ai_term": 0,
            "location": location, "engine": engine, "url_term_id": term_id, "localmonthlysearches": 100}


class _Base(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        self.Session = sessionmaker(bind=engine, autoflush=False)
        with self.Session() as db:
            for cid, domain in ((CID, "klant.nl"), (OTHER, "ander.nl")):
                db.add(CustomerWebsite(id=cid, name=cid, base_url=f"https://www.{domain}/", domain=domain,
                                       created_by=USER, created_at=NOW, updated_at=NOW))
            db.commit()

        self.prt_rows = [prt_row("seo bureau", 3, 11), prt_row("website laten maken", 14, 12)]
        self.quota = {"package_quota": 1000, "active_terms": 690, "remaining_terms": 310}
        self.prt_calls = []

        def fake_request(path, *, params=None, client=None):
            self.prt_calls.append(path)
            if path == "reports/overview":
                return {"url_terms": list(self.prt_rows) if params.get("bulk_urls") == "klant.nl" else []}
            if path == "user/quota":
                return dict(self.quota)
            raise AssertionError(f"Onverwachte PRT-aanroep: {path}")

        self.dfs_schedule = Mock(return_value=True)
        self.ahrefs_schedule = Mock(return_value=True)
        for p in (
            patch.object(prt, "_request", side_effect=fake_request),
            patch.object(prt, "is_configured", return_value=True),
            patch.object(tracked, "prt_add_supported", return_value=False),
            patch.object(router_module.worker, "schedule_dataforseo_check", self.dfs_schedule),
            patch.object(router_module.worker, "schedule_ahrefs_check", self.ahrefs_schedule),
        ):
            p.start()
            self.addCleanup(p.stop)

        app = FastAPI()
        app.include_router(router)

        def override_db():
            with self.Session() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[require_user_id] = lambda: USER
        self.client = TestClient(app)

    def rows(self, customer=CID):
        with self.Session() as db:
            return db.query(CustomerTrackedKeyword).filter_by(customer_website_id=customer).order_by(
                CustomerTrackedKeyword.keyword_key).all()

    def add_row(self, keyword, tracker="dataforseo", status="active", device="desktop", customer=CID, **extra):
        with self.Session() as db:
            row = CustomerTrackedKeyword(id=f"kw-{keyword}-{tracker}-{status}", customer_website_id=customer,
                                         keyword=keyword, keyword_key=keyword.casefold(), location="Nederland",
                                         device=device, tracker=tracker, status=status, origin="manual",
                                         created_at=NOW, updated_at=NOW, **extra)
            db.add(row)
            db.commit()
            return row.id

    def add_suggestion(self, sid, keyword, sources=("Ahrefs",), status="open"):
        with self.Session() as db:
            db.add(CustomerKeywordSuggestion(id=sid, customer_website_id=CID, keyword=keyword, keyword_key=keyword,
                                             group="found", sources=list(sources), status=status,
                                             created_at=NOW, updated_at=NOW))
            db.commit()

    def body(self, keywords, tracker="dataforseo", **extra):
        return {"keywords": keywords, "location": "Nederland", "device": "desktop", "tracker": tracker,
                "suggestion_ids": [], **extra}


class ListTests(_Base):
    def test_unknown_customer(self):
        self.assertEqual(self.client.get("/api/customers/x/positions/keywords").status_code, 404)

    def test_prt_keywords_appear_with_quota(self):
        data = self.client.get(f"{API}/keywords").json()
        self.assertEqual([k["keyword"] for k in data["keywords"]], ["seo bureau", "website laten maken"])
        self.assertTrue(all(k["tracker"] == "prt" and k["status"] == "active" and k["origin"] == "prt"
                            for k in data["keywords"]))
        self.assertEqual(data["keywords"][0]["location"], "Nederland")
        self.assertEqual(data["by_tracker"], {"prt": 2, "dataforseo": 0, "ahrefs": 0})
        self.assertEqual(data["prt_quota"], {"available": True, "total": 1000, "free": 310})
        self.assertFalse(data["prt_add_supported"])
        self.assertEqual(len(self.client.get(f"{API}/keywords").json()["keywords"]), 2)  # niets dubbel

    def test_prt_keyword_gone_from_prt_disappears(self):
        self.client.get(f"{API}/keywords")
        self.prt_rows = self.prt_rows[:1]
        data = self.client.get(f"{API}/keywords").json()
        self.assertEqual([k["keyword"] for k in data["keywords"]], ["seo bureau"])

    def test_prt_error_changes_nothing(self):
        self.client.get(f"{API}/keywords")
        with patch.object(tracked, "read_prt", return_value=tracked.PrtRead("error", [], "fout")):
            data = self.client.get(f"{API}/keywords").json()
        self.assertEqual(len(data["keywords"]), 2)

    def test_quota_unavailable(self):
        with patch.object(prt, "is_configured", return_value=False):
            data = self.client.get(f"{API}/keywords").json()
        self.assertEqual(data["prt_quota"], {"available": False, "total": None, "free": None})


class PreviewTests(_Base):
    def test_new_skipped_and_counts(self):
        self.add_row("lokale seo")
        data = self.client.post(f"{API}/keywords/preview", json=self.body(
            ["Linkbuilding", " ", "linkbuilding", "SEO  bureau", "lokale seo", "seo uitbesteden"])).json()
        self.assertEqual(data["new"], ["Linkbuilding", "seo uitbesteden"])
        self.assertEqual([(s["keyword"], s["reason"]) for s in data["skipped"]], [
            (" ", "empty"), ("linkbuilding", "duplicate"), ("SEO bureau", "already_tracked"),
            ("lokale seo", "already_tracked")])
        self.assertEqual((data["tracked_before"], data["tracked_after"]), (3, 5))
        self.assertEqual(data["prt_terms_needed"], 0)
        self.assertEqual((data["prt_free_before"], data["prt_free_after"]), (310, 310))
        self.assertGreater(data["estimate"]["dataforseo_eur_month"], 0)
        self.assertEqual(data["estimate"]["ahrefs_units_per_check"], 50)
        self.assertIn("maandag om 06:00", data["first_check"])
        self.assertEqual(len(self.rows()), 3)  # preview voegt niets toe

    def test_prt_needs_terms(self):
        data = self.client.post(f"{API}/keywords/preview", json=self.body(["a", "b"], "prt")).json()
        self.assertEqual((data["prt_terms_needed"], data["prt_free_after"]), (2, 308))
        self.assertFalse(data["prt_add_supported"])
        self.assertIn("ProRankTracker", data["first_check"])

    def test_other_device_and_failed_are_not_tracked(self):
        self.add_row("lokale seo", device="mobile")
        self.add_row("seo tips", tracker="prt", status="failed")
        data = self.client.post(f"{API}/keywords/preview", json=self.body(["lokale seo", "seo tips"])).json()
        self.assertEqual(data["new"], ["lokale seo", "seo tips"])

    def test_unknown_location_is_400(self):
        response = self.client.post(f"{API}/keywords/preview", json={**self.body(["a"]), "location": "Mars"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Mars", response.json()["detail"])

    def test_suggestions_are_added_to_the_input(self):
        self.add_suggestion("s1", "seo amsterdam")
        data = self.client.post(f"{API}/keywords/preview",
                                json=self.body(["SEO Amsterdam"], suggestion_ids=["s1"])).json()
        self.assertEqual(data["new"], ["SEO Amsterdam"])
        self.assertEqual(data["skipped"], [])


class AddTests(_Base):
    def test_prt_without_approval_is_400_and_no_prt_write(self):
        for approve in (None, 0, 1, 3):
            response = self.client.post(f"{API}/keywords", json=self.body(["a", "b"], "prt", approve_prt_terms=approve))
            self.assertEqual(response.status_code, 400, approve)
            self.assertIn("akkoord", response.json()["detail"])
        self.assertEqual([r.keyword for r in self.rows()], ["seo bureau", "website laten maken"])
        # Alleen lezende aanroepen (de client kent alleen GET).
        self.assertTrue(set(self.prt_calls) <= {"reports/overview", "user/quota"})

    def test_prt_with_approval_becomes_pending_then_active(self):
        response = self.client.post(f"{API}/keywords", json=self.body(["linkbuilding", "seo bureau"], "prt",
                                                                       approve_prt_terms=1))
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["added"], ["linkbuilding"])
        self.assertEqual(data["skipped"], [{"keyword": "seo bureau", "reason": "already_tracked"}])
        self.assertEqual(data["failed"], [])
        self.assertEqual(data["list"]["pending"], 1)
        row = next(r for r in self.rows() if r.keyword == "linkbuilding")
        self.assertEqual((row.tracker, row.status, row.approved_by), ("prt", "pending", USER))
        self.assertIsNotNone(row.approved_at)
        self.dfs_schedule.assert_not_called()
        self.ahrefs_schedule.assert_not_called()
        self.assertTrue(set(self.prt_calls) <= {"reports/overview", "user/quota"})

        # De specialist zet het zelf in PRT: bij de volgende GET wordt het active.
        self.prt_rows.append(prt_row("Linkbuilding", 20, 13))
        data = self.client.get(f"{API}/keywords").json()
        item = next(k for k in data["keywords"] if k["keyword"] == "linkbuilding")
        self.assertEqual(item["status"], "active")
        self.assertEqual(data["pending"], 0)
        self.assertEqual(len(data["keywords"]), 3)

    def test_prt_package_full_is_400(self):
        self.quota["remaining_terms"] = 1
        response = self.client.post(f"{API}/keywords", json=self.body(["a", "b"], "prt", approve_prt_terms=2))
        self.assertEqual(response.status_code, 400)
        self.assertIn("vol", response.json()["detail"])

    def test_dataforseo_add_schedules_first_check(self):
        response = self.client.post(f"{API}/keywords", json=self.body(["linkbuilding", "seo tips"]))
        self.assertEqual(response.status_code, 200, response.text)
        added = [r for r in self.rows() if r.tracker == "dataforseo"]
        self.assertEqual({r.status for r in added}, {"active"})
        self.dfs_schedule.assert_called_once()
        customer, ids = self.dfs_schedule.call_args.args
        self.assertEqual((customer, sorted(ids)), (CID, sorted(r.id for r in added)))
        self.assertEqual(response.json()["list"]["by_tracker"]["dataforseo"], 2)

    def test_failed_prt_keyword_moves_to_dataforseo_without_duplicate(self):
        kid = self.add_row("seo tips", tracker="prt", status="failed", last_error="niet toegevoegd")
        response = self.client.post(f"{API}/keywords", json=self.body(["seo tips"]))
        self.assertEqual(response.status_code, 200, response.text)
        rows = [r for r in self.rows() if r.keyword_key == "seo tips"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].id, rows[0].tracker, rows[0].status, rows[0].last_error),
                         (kid, "dataforseo", "active", None))
        self.dfs_schedule.assert_called_once_with(CID, [kid])

    def test_pending_prt_keyword_can_move_to_dataforseo(self):
        kid = self.add_row("seo tips", tracker="prt", status="pending")
        preview = self.client.post(f"{API}/keywords/preview", json=self.body(["seo tips"])).json()
        self.assertEqual(preview["new"], ["seo tips"])
        # Nogmaals via PRT telt wel als gevolgd.
        preview = self.client.post(f"{API}/keywords/preview", json=self.body(["seo tips"], "prt")).json()
        self.assertEqual(preview["skipped"], [{"keyword": "seo tips", "reason": "already_tracked"}])
        self.client.post(f"{API}/keywords", json=self.body(["seo tips"]))
        rows = [r for r in self.rows() if r.keyword_key == "seo tips"]
        self.assertEqual([(r.id, r.tracker, r.status) for r in rows], [(kid, "dataforseo", "active")])

    def test_ahrefs_add_schedules_ahrefs_check(self):
        self.client.post(f"{API}/keywords", json=self.body(["linkbuilding"], "ahrefs"))
        self.ahrefs_schedule.assert_called_once()
        self.dfs_schedule.assert_not_called()

    def test_suggestion_becomes_added_with_origin(self):
        self.add_suggestion("s1", "seo amsterdam", sources=("Search Console", "Ahrefs"))
        self.client.post(f"{API}/keywords", json=self.body([], suggestion_ids=["s1"]))
        row = next(r for r in self.rows() if r.keyword_key == "seo amsterdam")
        self.assertEqual(row.origin, "search_console")
        with self.Session() as db:
            self.assertEqual(db.get(CustomerKeywordSuggestion, "s1").status, "added")
        self.assertEqual(self.client.get(f"{API}/suggestions").json()["counts"]["total"], 0)

    def test_dataforseo_keyword_moves_to_prt_when_it_appears_there(self):
        self.add_row("linkbuilding")
        self.prt_rows.append(prt_row("linkbuilding", 8, 14))
        data = self.client.get(f"{API}/keywords").json()
        item = next(k for k in data["keywords"] if k["keyword"] == "linkbuilding")
        self.assertEqual(item["tracker"], "prt")
        self.assertEqual(len(data["keywords"]), 3)


class RetryDeleteTests(_Base):
    def test_delete_and_prt_term_does_not_come_back(self):
        data = self.client.get(f"{API}/keywords").json()
        kid = next(k["id"] for k in data["keywords"] if k["keyword"] == "seo bureau")
        data = self.client.delete(f"{API}/keywords/{kid}").json()
        self.assertEqual([k["keyword"] for k in data["keywords"]], ["website laten maken"])
        data = self.client.get(f"{API}/keywords").json()
        self.assertEqual([k["keyword"] for k in data["keywords"]], ["website laten maken"])
        self.assertEqual(self.client.delete(f"{API}/keywords/{kid}").status_code, 404)
        # Opnieuw toevoegen (met akkoord) kan wel; het staat al in PRT, dus meteen active.
        self.client.post(f"{API}/keywords", json=self.body(["seo bureau"], "prt", approve_prt_terms=1))
        data = self.client.get(f"{API}/keywords").json()
        item = next(k for k in data["keywords"] if k["keyword"] == "seo bureau")
        self.assertEqual(item["status"], "active")

    def test_other_customer_is_404(self):
        kid = self.add_row("x", customer=OTHER)
        self.assertEqual(self.client.delete(f"{API}/keywords/{kid}").status_code, 404)
        self.assertEqual(self.client.post(f"{API}/keywords/{kid}/retry").status_code, 404)

    def test_retry_failed_dataforseo(self):
        kid = self.add_row("linkbuilding", status="failed", last_error="Geen uitslag")
        data = self.client.post(f"{API}/keywords/{kid}/retry").json()
        item = next(k for k in data["keywords"] if k["id"] == kid)
        self.assertEqual((item["status"], item["last_error"]), ("active", None))
        self.dfs_schedule.assert_called_once_with(CID, [kid])

    def test_retry_pending_prt_stays_pending(self):
        kid = self.add_row("linkbuilding", tracker="prt", status="pending")
        data = self.client.post(f"{API}/keywords/{kid}/retry").json()
        self.assertEqual(next(k for k in data["keywords"] if k["id"] == kid)["status"], "pending")
        self.dfs_schedule.assert_not_called()


class EstimateTests(unittest.TestCase):
    def test_dataforseo_estimate(self):
        with patch.multiple(tracked.settings, rank_tracking_dataforseo_depth=100,
                            rank_tracking_dataforseo_price_usd=0.0012, ahrefs_usd_eur_rate=1.0):
            # 10 zoekwoorden × 4,33 controles × (0,0012 × 10 pagina's van 10 resultaten)
            self.assertEqual(tracked.dataforseo_eur_month(10), round(10 * 4.33 * 0.012, 2))
            self.assertEqual(tracked.dataforseo_eur_month(0), 0)

    def test_default_depth_is_30(self):
        # Sinds 2026-12-16 geeft Google zonder inloggen maximaal 30 resultaten: 3 pagina's.
        from app.core.config import Settings

        field = Settings.model_fields["rank_tracking_dataforseo_depth"]
        self.assertEqual(field.default, 30)
        with patch.multiple(tracked.settings, rank_tracking_dataforseo_depth=30,
                            rank_tracking_dataforseo_price_usd=0.0012, ahrefs_usd_eur_rate=1.0):
            self.assertEqual(tracked.dataforseo_eur_month(10), round(10 * 4.33 * 0.0036, 2))

    def test_ahrefs_units(self):
        self.assertEqual(tracked.ahrefs_units_per_check(0), 0)
        self.assertEqual(tracked.ahrefs_units_per_check(10), 50)
        self.assertEqual(tracked.ahrefs_units_per_check(100), 300)
        self.assertEqual(tracked.ahrefs_units_per_check(160), 450 + 50)


if __name__ == "__main__":
    unittest.main()
