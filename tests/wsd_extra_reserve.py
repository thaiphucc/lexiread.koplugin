import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.extra_reserve import append_reserve


class ExtraReserveTests(unittest.TestCase):
    def test_appended_cases_keep_frozen_prefix_and_follow_existing_priority(self):
        previous = {"cases": [{"candidate_id": "old", "planned_split": "holdout", "priority": "00000000:x"}],
                    "candidates": {"holdout": 1}}
        result = append_reserve(previous, [{"candidate_id": "new", "planned_split": "holdout", "priority": "00000000:y"}], "sha")
        self.assertEqual(result["cases"][0], previous["cases"][0])
        self.assertEqual(result["cases"][1]["priority"], "00000001:y")
        self.assertEqual(result["candidates"]["holdout"], 2)
        self.assertEqual(len(previous["cases"]), 1)

    def test_existing_id_and_development_rows_are_refused(self):
        previous = {"cases": [{"candidate_id": "old", "planned_split": "holdout"}], "candidates": {"holdout": 1}}
        for row in ({"candidate_id": "old", "planned_split": "holdout"},
                    {"candidate_id": "new", "planned_split": "development"}):
            with self.assertRaisesRegex(ValueError, "overlaps"):
                append_reserve(previous, [row], "sha")


if __name__ == "__main__":
    unittest.main()
