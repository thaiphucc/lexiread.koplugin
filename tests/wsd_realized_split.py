import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.realized_split import realized_split, validate_realized_split


class RealizedSplitTests(unittest.TestCase):
    def test_preregistered_gap_and_incidental_unseen_group_are_separate(self):
        metadata = {"candidate_sha256": "sha", "heldout_only_lemmas": ["till", "liable"]}
        corpus = {"provenance": {"candidate_sha256": "sha"}, "cases": [
            {"split": "development", "lemma": "old"}, {"split": "holdout", "lemma": "liable"},
            {"split": "holdout", "lemma": "tract"}]}
        result = realized_split(metadata, corpus, "corpus")
        self.assertEqual(result["heldout_only_lemmas"], ["liable", "tract"])
        self.assertEqual(result["preregistered_without_holdout_coverage"], ["till"])
        self.assertEqual(result["additional_heldout_only_lemmas"], ["tract"])
        validate_realized_split(result, corpus, "corpus")
        result["heldout_only_lemmas"] = ["liable"]
        with self.assertRaisesRegex(ValueError, "does not match"):
            validate_realized_split(result, corpus, "corpus")

    def test_different_candidate_pool_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "different candidate pools"):
            realized_split({"candidate_sha256": "a"}, {"provenance": {"candidate_sha256": "b"}}, "c")


if __name__ == "__main__":
    unittest.main()
