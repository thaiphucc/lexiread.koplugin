import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.disagreements import disagreements
from wsd_assemble import source, answer


class DisagreementTests(unittest.TestCase):
    def test_disagreement_returns_original_unlabeled_case(self):
        original = source()
        first = dict(original, **{k: v for k, v in answer().items() if k != "candidate_id"})
        second = dict(first, baseline_correct="no")
        result = disagreements([original], [first], [second])
        self.assertEqual(result, [original])
        self.assertEqual(result[0]["gold_choice"], "")
        self.assertEqual(result[0]["review_status"], "pending")

    def test_agreement_produces_no_adjudication_case(self):
        original = source()
        row = dict(original, **{k: v for k, v in answer().items() if k != "candidate_id"})
        self.assertEqual(disagreements([original], [row], [dict(row)]), [])


if __name__ == "__main__":
    unittest.main()
