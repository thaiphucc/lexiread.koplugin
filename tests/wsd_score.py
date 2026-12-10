import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.score import check_review_gates, check_selection_gates, development_rows, require_development_path, scoring_rows, source_hashes


def reviewed_case(identifier="book:bank:1"):
    return {"candidate_id": identifier, "split": "development", "book": "book", "lemma": "bank",
            "surface": "bank", "native": {"sentence": "The bank holds money.", "target_byte": 5,
            "baseline_gloss": "financial institution", "locator": "node.4"},
            "label": {"gold_sense_id": "finance", "review_status": "clear", "baseline_correct": True}}


class DevelopmentScoreTests(unittest.TestCase):
    def test_scoring_payload_contains_every_occurrence_but_no_gold(self):
        source = {"split": "development", "cases": [reviewed_case(), reviewed_case("book:bank:2")]}
        rows = development_rows(source)
        self.assertEqual([row["candidate_id"] for row in rows], ["book:bank:1", "book:bank:2"])
        self.assertNotIn("label", rows[0])
        self.assertNotIn("gold_sense_id", str(rows))
        self.assertEqual(rows[0]["baseline_gloss"], "financial institution")

    def test_holdout_scoring_payload_omits_gold(self):
        row = reviewed_case()
        row["split"] = "holdout"
        rows = scoring_rows({"split": "holdout", "cases": [row]}, "holdout")
        self.assertNotIn("label", rows[0])
        self.assertNotIn("gold_sense_id", str(rows))

    def test_final_holdout_path_is_refused_before_reading_it(self):
        with self.assertRaisesRegex(ValueError, "development manifest"):
            require_development_path(Path("final-locked.json"), Path("development-locked.json"))

    def test_predictions_are_blocked_until_both_blind_reviews_are_locked(self):
        development = {"split": "development", "clear": 60, "corpus_sha256": "corpus", "locked_sha256": "dev"}
        with self.assertRaisesRegex(ValueError, "Final review gate"):
            check_review_gates(development, None, "corpus", "dev")

    def test_review_gates_must_bind_same_corpus_and_development_hash(self):
        development = {"split": "development", "clear": 60, "corpus_sha256": "corpus", "locked_sha256": "dev"}
        final = {"split": "holdout", "clear": 200, "corpus_sha256": "different", "locked_sha256": "final"}
        with self.assertRaisesRegex(ValueError, "same corpus"):
            check_review_gates(development, final, "corpus", "dev")

    def test_final_and_development_must_review_same_sense_inventory(self):
        with self.assertRaisesRegex(ValueError, "different sense selection"):
            check_selection_gates([{"selection_sha256": "one"}, {"selection_sha256": "other"}], "one")

    def test_pending_label_is_not_silently_scored(self):
        row = reviewed_case()
        row["label"]["review_status"] = "pending"
        with self.assertRaisesRegex(ValueError, "unlocked"):
            development_rows({"split": "development", "cases": [row]})

    def test_source_hash_keys_are_portable_between_windows_and_wsl(self):
        root = Path(__file__).resolve().parents[1]
        sources = source_hashes(root / "lexiread.koplugin/lexiread/lesk_data.lua")
        self.assertIn("tools/wsd/score.py", sources)
        self.assertFalse(any("\\" in path for path in sources))


if __name__ == "__main__":
    unittest.main()
