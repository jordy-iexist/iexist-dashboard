"""Catalogus van de scan: elk actiepunttype hangt aan een code uit de scanlijst."""
import unittest

from app.features.launch_checklist.services import scan_catalog
from app.features.launch_checklist.services.geo_checklist import ITEMS as GEO_ITEMS
from app.features.launch_checklist.services.issues import ISSUE_TYPES
from app.features.launch_checklist.services.scan_catalog import ENTRIES, FALLBACK, TYPE_CODES, entry_for


class ScanCatalogTest(unittest.TestCase):
    def test_every_issue_type_has_a_place(self):
        # Ook de dynamisch geregistreerde geo_…, c3_… en c4_…-types.
        self.assertTrue(any(t.startswith("geo_") for t in ISSUE_TYPES))
        self.assertTrue(any(t.startswith("c3_") for t in ISSUE_TYPES))
        self.assertTrue(any(t.startswith("c4_") for t in ISSUE_TYPES))
        missing = sorted(t for t in ISSUE_TYPES if entry_for(t) is FALLBACK)
        self.assertEqual(missing, [])

    def test_every_code_exists_in_document(self):
        unknown = sorted(f"{t}={c}" for t, c in TYPE_CODES.items() if c not in ENTRIES)
        self.assertEqual(unknown, [])

    def test_every_geo_item_has_a_code(self):
        self.assertEqual(sorted(k for k in GEO_ITEMS if k not in TYPE_CODES), [])

    def test_new_types_of_round_1(self):
        expected = {
            "canonical_missing": "T5.1", "h1_not_first": "O3.5", "placeholder_text": "C4.1",
            "image_too_large": "C1.7", "geo_single_inlink": "K10.1", "geo_orphan_pages": "K8.1",
        }
        for issue_type, code in expected.items():
            with self.subTest(issue_type=issue_type):
                self.assertIn(issue_type, ISSUE_TYPES)
                self.assertEqual(entry_for(issue_type).code, code)

    def test_types_in_group(self):
        self.assertIn("h1_not_first", scan_catalog.types_in_group("O3"))


if __name__ == "__main__":
    unittest.main()
