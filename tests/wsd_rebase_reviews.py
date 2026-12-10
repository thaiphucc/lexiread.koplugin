import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.rebase_reviews import retained_blocks


class RebaseReviewsTests(unittest.TestCase):
    def test_retains_only_unchanged_occurrences_and_returns_new_rows(self):
        old = [("block.csv", [{"candidate_id": "old", "sentence": "same"},
                              {"candidate_id": "removed", "sentence": "old"}])]
        rows = [{"candidate_id": "old", "sentence": "same"}, {"candidate_id": "new", "sentence": "new"}]
        retained, added = retained_blocks(old, rows)
        self.assertEqual(retained, [("block.csv", [rows[0]])])
        self.assertEqual(added, [rows[1]])

    def test_changed_context_cannot_reuse_a_review(self):
        with self.assertRaisesRegex(ValueError, "source changed"):
            retained_blocks([("a.csv", [{"candidate_id": "a", "sentence": "before"}])],
                            [{"candidate_id": "a", "sentence": "after"}])


if __name__ == "__main__":
    unittest.main()
