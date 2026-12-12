import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.coverage_v2 import measure_coverage
from tools.wsd.inventory_v2 import _digest, write_inventory_bundle


class CoverageV2Tests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.runtime = self.root / "inventory.lua"
        self.metadata = self.root / "inventory.json"
        self.report = self.root / "report.json"
        inventory = {"schema": "lexiread-lesk-runtime-v2", "entries": {"bank": [{"id": "shore"}]},
                     "aliases": {"banks": "bank"}, "omitted_senses": []}
        inventory["inventory_id"] = _digest(inventory)
        self.inventory_id = inventory["inventory_id"]
        self.private = patch("tools.wsd.inventory_v2.PRIVATE_ROOT", self.root)
        self.private.start()
        self.addCleanup(self.private.stop)
        write_inventory_bundle(self.runtime, self.metadata, inventory)
        report = {"phase": 2, "split": "final", "inventory_id": self.inventory_id,
                  "evaluation_universe": {"schema": "lexiread-wsd-evaluation-universe-v2", "denominator": 2,
                    "case_ids": ["a", "b"], "cases": [
                        {"occurrence_id": "a", "candidate_lemma": "bank"},
                        {"occurrence_id": "b", "candidate_lemma": None},
                    ]}}
        self.report.write_text(json.dumps(report), encoding="utf-8")
        self.report_hash = hashlib.sha256(self.report.read_bytes()).hexdigest()

    def test_counts_paired_occurrences_using_verified_inventory(self):
        result = measure_coverage(self.report, self.report_hash, self.runtime, self.metadata, minimum=1)
        self.assertEqual(result["status"], "diagnostic_unverified_receipt")
        self.assertEqual(result["distinct_lemmas"], 1)
        self.assertEqual(result["covered_occurrences"], 1)
        self.assertEqual(result["paired_occurrences"], 2)

    def test_report_tampering_is_rejected(self):
        self.report.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "report.*hash"):
            measure_coverage(self.report, self.report_hash, self.runtime, self.metadata, minimum=1)

    def test_incomplete_inventory_bundle_is_rejected(self):
        Path(str(self.runtime) + ".complete.json").unlink()
        with self.assertRaisesRegex(ValueError, "completion"):
            measure_coverage(self.report, self.report_hash, self.runtime, self.metadata, minimum=1)


if __name__ == "__main__":
    unittest.main()
