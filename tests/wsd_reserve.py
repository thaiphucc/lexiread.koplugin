import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.reserve import make_reserve


def row(identifier, split):
    return {"candidate_id": identifier, "planned_split": split, "priority": identifier}


def manifest(rows):
    return {"seed": "fixed", "pilot_sha256": "pilot", "inventory_sha256": "inventory",
            "heldout_only_lemmas": ["bank", "light"], "cases": rows}


class ReserveTests(unittest.TestCase):
    def test_only_new_preranked_holdout_candidates_are_returned(self):
        previous = manifest([row("dev", "dev"), row("hold-1", "holdout")])
        current = manifest([row("dev", "dev"), row("hold-1", "holdout"), row("hold-2", "holdout")])
        self.assertEqual(make_reserve(previous, current), [row("hold-2", "holdout")])

    def test_reordering_existing_candidates_is_rejected(self):
        previous = manifest([row("dev", "dev"), row("hold-1", "holdout"), row("hold-2", "holdout")])
        current = manifest([row("dev", "dev"), row("hold-2", "holdout"), row("hold-1", "holdout")])
        with self.assertRaisesRegex(ValueError, "prefix"):
            make_reserve(previous, current)

    def test_adding_new_development_cases_is_rejected(self):
        previous = manifest([row("dev", "dev"), row("hold-1", "holdout")])
        current = manifest([row("dev", "dev"), row("dev-2", "dev"), row("hold-1", "holdout")])
        with self.assertRaisesRegex(ValueError, "development"):
            make_reserve(previous, current)


if __name__ == "__main__":
    unittest.main()
