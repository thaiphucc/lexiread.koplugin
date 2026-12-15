import unittest
from pathlib import Path

from tools.hint_selection.audit import audit
from tools.hint_selection.common import HINTS_DB, LABELS_DB, ROOT

class DataAuditTests(unittest.TestCase):
    def test_installed_databases_recompute_without_double_counting(self):
        report = audit()
        labels = report["labels_database"]
        hints = report["hints_database"]
        self.assertEqual(labels["entries_rows"], 55947)
        self.assertEqual(labels["forms_only_keys"], 33045)
        self.assertEqual(labels["distinct_union_keys"], 88992)
        self.assertEqual(labels["entries_rows"] + labels["forms_only_keys"], 88992)
        self.assertEqual(labels["band_5_or_6_keys"], 66366)
        self.assertEqual(hints["entry_rows"], 53636)
        self.assertEqual(hints["distinct_usable_keys"], 53636)
        self.assertFalse(report["missing_data_treated_as_known"])
        self.assertTrue(report["read_only"])
        # Counts come from each DB separately; never sum the two row totals.
        self.assertNotEqual(labels["distinct_union_keys"] + hints["entry_rows"], 0)

    def test_provenance_documents_new_artifact_boundary(self):
        path = ROOT / "lexiread.koplugin" / "lexiread" / "reference-licenses" / "WORD-LABELS-PROVENANCE.md"
        text = path.read_text(encoding="utf-8")
        self.assertIn("Hint-selection experiment artifacts", text)
        self.assertIn(".lexiread-local/word-hint/", text)
        self.assertIn("NC-SA", text)
        self.assertIn("does not automatically", text)
        self.assertIn("no word, sentence, book passage", text)

if __name__ == "__main__":
    unittest.main()
