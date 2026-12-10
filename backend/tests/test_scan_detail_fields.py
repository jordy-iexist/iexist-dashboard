"""Velden voor het herontwerp van de SEO/GEO-scan die bij het uitlezen of in de worker ontstaan.

- `code` per AI-controle in het scandetail (via het actiepunt `ai_<key>` in de catalogus);
- `summary_stats["blocked"]`: cijfers bij de melding "scanner tegengehouden".
"""
import copy
import unittest
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.db.models import LaunchScan
from app.features.launch_checklist.mappers import ai_checks_with_codes, to_scan_detail
from app.features.launch_checklist.services.golive_checks import blocked_summary, blocked_warning
from app.features.launch_checklist.services.inventory import PageRecord

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
REFUSED = "Verbindingsfout: RemoteProtocolError"
ORIGIN = "https://www.klant.nl"

AI_CHECKS = {
    "score": 70,
    "checks": [
        {"key": "robots_txt", "label": "robots.txt", "status": "ok", "message": "m", "details": None},
        {"key": "ai_bots_blocked", "label": "AI-zoekbots", "status": "error", "message": "m", "details": None},
        {"key": "bot_response_time", "label": "Snelheid", "status": "warning", "message": "m", "details": None},
        {"key": "robots_unreachable", "label": "robots.txt", "status": "ok", "message": "m", "details": None},
        {"key": "nieuwe_controle", "label": "Nieuw", "status": "ok", "message": "m", "details": None},
    ],
    "bots": [{"bot": "GPTBot", "label": "ChatGPT", "allowed": True}],
}


def scan_row(**fields):
    return LaunchScan(
        id=str(uuid.uuid4()), customer_website_id=str(uuid.uuid4()), phase=1, status="completed",
        base_url=f"{ORIGIN}/", total_urls=0, inventoried_urls=0, failed_urls=0, max_pages=500,
        vitals_max_pages=0, vitals_total=0, vitals_measured=0, created_by="user-1",
        created_at=NOW, updated_at=NOW, **fields,
    )


def page(path, *, status=200, error=None):
    url = f"{ORIGIN}{path}"
    return PageRecord(url=url, path=urlparse(url).path or "/", in_sitemap=True,
                      status_code=None if error else status, final_url=None if error else url,
                      final_status=None if error else status, content_type="text/html", error=error)


class AiCheckCodesTest(unittest.TestCase):
    def test_code_per_check_via_issue_type(self):
        codes = {c["key"]: c["code"] for c in ai_checks_with_codes(AI_CHECKS)["checks"]}
        self.assertEqual(codes, {
            "robots_txt": "A1.1",
            "ai_bots_blocked": "A2.1",       # actiepunt ai_ai_bots_blocked
            "bot_response_time": "P1.2",     # buiten het blok AI-vindbaarheid
            "robots_unreachable": "T13.1",
            "nieuwe_controle": None,
        })

    def test_stored_json_is_not_changed(self):
        stored = copy.deepcopy(AI_CHECKS)
        row = scan_row(ai_checks=stored)
        detail = to_scan_detail(row)
        self.assertEqual(detail.ai_checks["checks"][1]["code"], "A2.1")
        self.assertEqual(detail.ai_checks["bots"], AI_CHECKS["bots"])
        self.assertEqual(detail.ai_checks["score"], 70)
        self.assertEqual(row.ai_checks, AI_CHECKS)
        self.assertNotIn("code", row.ai_checks["checks"][0])

    def test_missing_or_odd_ai_checks_pass_through(self):
        self.assertIsNone(to_scan_detail(scan_row()).ai_checks)
        self.assertEqual(ai_checks_with_codes({"score": 0}), {"score": 0})
        self.assertEqual(ai_checks_with_codes("x"), "x")


class BlockedSummaryTest(unittest.TestCase):
    def test_status_blocks(self):
        records = [page(f"/p{i}/", status=403) for i in range(3)] + [page("/")]
        self.assertIsNotNone(blocked_warning(records))
        self.assertEqual(blocked_summary(records), {"pages": 3, "total": 4, "refused": 0})

    def test_refused_majority_counts_refused_as_blocked(self):
        records = [page(f"/p{i}/", error=REFUSED) for i in range(3)] + [page("/a/", status=403), page("/")]
        self.assertEqual(blocked_summary(records), {"pages": 4, "total": 5, "refused": 3})

    def test_none_without_block_warning(self):
        records = [page("/a/", status=403), page("/"), page("/b/")]
        self.assertIsNone(blocked_warning(records))
        self.assertIsNone(blocked_summary(records))
        self.assertIsNone(blocked_summary([]))

    def test_recalculated_stats_do_not_overwrite_blocked(self):
        # Browsercontrole en AI-beoordeling doen {**oud, **build_summary_stats(...)}: zolang de
        # herberekening geen sleutel "blocked" heeft, blijft die van de nulmeting staan.
        from app.features.launch_checklist.services.stats import build_summary_stats

        self.assertNotIn("blocked", build_summary_stats([], []))

    def test_summary_stats_passes_blocked_through(self):
        stats = {"total_urls": 4, "blocked": {"pages": 3, "total": 4, "refused": 0}}
        detail = to_scan_detail(scan_row(summary_stats=stats))
        self.assertEqual(detail.model_dump()["summary_stats"]["blocked"], {"pages": 3, "total": 4, "refused": 0})


if __name__ == "__main__":
    unittest.main()
