import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.refresh_reviews import partition_rows


class RefreshReviewsTests(unittest.TestCase):
    def test_only_unchanged_blind_sources_are_carried(self):
        rows = [{"candidate_id": "a", "sentence": "same"}, {"candidate_id": "b", "sentence": "new"}]
        self.assertEqual(partition_rows(rows, [[rows[0]]]), [rows[1]])

    def test_changed_or_duplicate_source_cannot_be_carried(self):
        rows = [{"candidate_id": "a", "sentence": "same"}]
        for carried in ([[{"candidate_id": "a", "sentence": "changed"}]], [[rows[0]], [rows[0]]]):
            with self.assertRaisesRegex(ValueError, "differs"):
                partition_rows(rows, carried)


if __name__ == "__main__":
    unittest.main()
