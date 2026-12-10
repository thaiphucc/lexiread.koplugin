import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.rebase_adjudications import retain_answers


class AdjudicationRebaseTests(unittest.TestCase):
    def test_only_retained_ids_keep_their_blind_adjudicator(self):
        result = retain_answers({"reviewer": "reviewer", "answers": [{"candidate_id": "a"}, {"candidate_id": "b"}]}, {"a"})
        self.assertEqual(result, {"reviewer": "reviewer", "answers": [{"candidate_id": "a"}]})

    def test_new_or_duplicate_ids_cannot_be_silently_reused(self):
        for answers in ([{"candidate_id": "a"}, {"candidate_id": "a"}], [{"candidate_id": "b"}]):
            with self.assertRaisesRegex(ValueError, "does not cover"):
                retain_answers({"reviewer": "reviewer", "answers": answers}, {"a"})


if __name__ == "__main__":
    unittest.main()
