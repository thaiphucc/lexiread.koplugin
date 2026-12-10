import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.native_summary import compare_batch, summarize_reports


class NativeSummaryTests(unittest.TestCase):
    def test_native_decision_must_match_frozen_batch_policy(self):
        batch = [{"candidate_id": "a", "ranking": [{"sense_id": "correct", "score": 3}, {"sense_id": "other", "score": 1}]}]
        config = {"min_score": 2, "min_margin": 1}
        self.assertEqual(compare_batch([{"candidate_id": "a", "status": "selected", "sense_id": "correct"}], batch, config), 1)
        with self.assertRaisesRegex(ValueError, "decisions differ"):
            compare_batch([{"candidate_id": "a", "status": "selected", "sense_id": "wrong"}], batch, config)

    def test_short_warm_run_is_rejected(self):
        reports = [{"status": "pass", "config": {}, "pages": [{"scorer_ms": [1] * 199, "trials": [{}] * 8}]}]
        with self.assertRaisesRegex(ValueError, "200 warm"):
            summarize_reports(reports)


if __name__ == "__main__":
    unittest.main()
