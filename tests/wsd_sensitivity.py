import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.sensitivity import exclude_cases


class SensitivityTests(unittest.TestCase):
    def test_excludes_identical_occurrence_from_cases_and_predictions(self):
        cases = [{"candidate_id": "a"}, {"candidate_id": "b"}]
        predictions = [{"candidate_id": "a"}, {"candidate_id": "b"}]
        self.assertEqual(exclude_cases(cases, predictions, {"a"}), ([cases[1]], [predictions[1]]))

    def test_unknown_or_empty_exclusions_are_rejected(self):
        for exclusion in (set(), {"unknown"}):
            with self.assertRaisesRegex(ValueError, "nonempty known"):
                exclude_cases([{"candidate_id": "a"}], [{"candidate_id": "a"}], exclusion)


if __name__ == "__main__":
    unittest.main()
