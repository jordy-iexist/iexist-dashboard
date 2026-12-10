"""Checklistpunten krijgen hun plek in de scanlijst mee (code, hoofdregel, fase 1-hoofdregels)."""
import unittest

# Eerst issues: die laadt de rules_*-modules in de goede volgorde (anders circulaire import).
from app.features.launch_checklist.services.issues import geo_issue_status  # noqa: F401
from app.features.launch_checklist.services.geo_checklist import SECTIONS, catalog_fields, merge_checklist
from app.features.launch_checklist.services.golive_checklist import merge_golive_checklist


def _items(merged: dict) -> dict[str, dict]:
    return {item["key"]: item for section in merged["sections"] for item in section["items"]}


class ChecklistCodesTest(unittest.TestCase):
    def test_geo_item_has_catalog_fields(self):
        items = _items(merge_checklist({}, {}, is_webshop=False))
        item = items["sitemap_missing_pages"]
        self.assertEqual(item["code"], "S3.5")
        self.assertEqual(item["group"], "S3")
        self.assertEqual(item["group_label"], "Inhoud van de sitemap")
        self.assertEqual(item["f1_groups"], [])

    def test_f1_groups_unique_in_catalog_order(self):
        items = _items(merge_checklist({}, {}, is_webshop=False))
        self.assertEqual(items["redirects_404"]["f1_groups"], ["T1", "T3", "T12"])
        self.assertEqual(items["canonicals"]["f1_groups"], ["T5"])

    def test_item_on_main_rule_itself(self):
        fields = catalog_fields("robots_txt")
        self.assertEqual(fields["code"], "B1")
        self.assertEqual(fields["group"], "B1")
        self.assertEqual(fields["group_label"], "Toegang via robots.txt")

    def test_golive_item_without_catalog_place(self):
        items = _items(merge_golive_checklist({}, {}))
        item = items["gl_https"]
        self.assertIsNone(item["code"])
        self.assertIsNone(item["group"])
        self.assertIsNone(item["group_label"])
        self.assertEqual(item["f1_groups"], [])

    def test_section_labels_follow_scan_list(self):
        self.assertEqual([label for _key, label in SECTIONS], [
            "Sitemaps", "Schema.org", "Entiteit & vertrouwen", "Crawlbaarheid & indexatie", "AI-bots",
            "Lokaal & extern",
        ])
        self.assertEqual([key for key, _label in SECTIONS], ["sitemaps", "schema", "entiteit", "crawl", "ai", "lokaal"])


class GeoIssueStatusTest(unittest.TestCase):
    def test_done_and_nvt_close_the_issue(self):
        self.assertEqual(geo_issue_status("open", "afgerond", linked=False), "opgelost")
        self.assertEqual(geo_issue_status("open", "nvt", linked=False), "genegeerd")
        self.assertIsNone(geo_issue_status("opgelost", "afgerond", linked=False))

    def test_open_reopens_only_closed_issues(self):
        self.assertEqual(geo_issue_status("opgelost", "open", linked=False), "open")
        self.assertEqual(geo_issue_status("genegeerd", None, linked=True), "doorgezet")
        self.assertIsNone(geo_issue_status("open", None, linked=False))
        self.assertIsNone(geo_issue_status("doorgezet", "open", linked=True))


if __name__ == "__main__":
    unittest.main()
