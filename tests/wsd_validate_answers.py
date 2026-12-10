import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.validate_answers import validate_payload


class ValidateAnswersTests(unittest.TestCase):
    def test_unattributed_review_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "provenance"):
            validate_payload([], {"reviewer": "", "answers": []})

    def test_missing_occurrence_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "candidate IDs"):
            validate_payload([{"candidate_id": "a"}], {"reviewer": "independent", "answers": []})


if __name__ == "__main__":
    unittest.main()
