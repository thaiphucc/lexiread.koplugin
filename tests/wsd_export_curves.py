import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.export_curves import curve_rows


class CurveExportTests(unittest.TestCase):
    def test_risk_is_complement_of_replacement_precision(self):
        metrics = {"cases": 10, "selected": 2, "replacements": 2, "replacement_correct": 1,
                   "prediction_coverage": 0.2, "replacement_rate": 0.2, "replacement_accuracy": 0.5,
                   "accuracy": 0.7, "wrong_to_right": 1, "right_to_wrong": 0}
        rows = list(curve_rows({"methods": {"model": {"risk_accuracy_coverage": [{"thresholds": {"min_score": 1}, "metrics": metrics}]}}}))
        self.assertEqual(rows[0]["replacement_risk"], 0.5)
        self.assertEqual(rows[0]["overall_accuracy"], 0.7)

    def test_zero_replacements_has_no_risk(self):
        metrics = {"cases": 1, "selected": 0, "replacements": 0, "replacement_correct": 0,
                   "prediction_coverage": 0, "replacement_rate": 0, "replacement_accuracy": None,
                   "accuracy": 1, "wrong_to_right": 0, "right_to_wrong": 0}
        result = list(curve_rows({"methods": {"model": {"risk_accuracy_coverage": [{"thresholds": {}, "metrics": metrics}]}}}))
        self.assertIsNone(result[0]["replacement_risk"])


if __name__ == "__main__":
    unittest.main()
