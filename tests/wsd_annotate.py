import copy
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.annotate import lock_candidates, make_review_rows, require_heldout_support, require_review_gate, validate_answer_hash, validate_reviews, write_blind_blocks


def candidate(identifier="book:bank:2", split="dev"):
    return {"candidate_id": identifier, "book": "book", "lemma": "bank", "surface": "bank",
            "occurrence": 2, "priority": "0", "planned_split": split, "offline_excerpt": "bank then bank"}


def native(identifier="book:bank:2", target_byte=11):
    return {"candidate_id": identifier, "book": "book", "native": {"rendered": True,
            "sentence": "bank then bank", "target_byte": target_byte, "chapter": "Chapter 1",
            "baseline_gloss": "a financial institution", "locator": "node.10"}}


def label(row, choice="S1", baseline="yes", status="clear"):
    return dict(row, gold_choice=choice, baseline_correct=baseline,
                review_status=status, reason="Context identifies the financial institution.")

def review_batch(count):
    corpus = lock_candidates([candidate()], [native()], {"development": 1, "holdout": 0}, set(), 0)
    selection = {"entries": {"bank": [{"id": "finance", "gloss": "financial institution"}]}}
    row = make_review_rows(corpus, selection)[0]
    return [dict(row, candidate_id=f"book:bank:{index}") for index in range(count)]



class AnnotationTests(unittest.TestCase):
    def test_native_target_byte_keeps_second_occurrence(self):
        corpus = lock_candidates([candidate()], [native()], {"development": 1, "holdout": 0}, set(), 0)
        self.assertEqual(corpus["cases"][0]["native"]["target_byte"], 11)

    def test_mismatched_native_target_byte_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "target byte"):
            lock_candidates([candidate()], [native(target_byte=6)], {"development": 1, "holdout": 0}, set(), 0)

    def test_observed_pilot_cannot_enter_holdout_pool(self):
        row = candidate(split="holdout")
        with self.assertRaisesRegex(ValueError, "pilot occurrence"):
            lock_candidates([row], [native()], {"development": 0, "holdout": 1}, {row["candidate_id"]}, 0)

    def test_missing_anchor_is_excluded_not_counted(self):
        with self.assertRaisesRegex(ValueError, "found 0"):
            lock_candidates([candidate()], [native(target_byte=None)], {"development": 1, "holdout": 0}, set(), 0)

    def test_native_sentence_must_match_sampled_excerpt(self):
        row = dict(candidate(), offline_excerpt="a different surrounding context with bank")
        with self.assertRaisesRegex(ValueError, "found 0"):
            lock_candidates([row], [native()], {"development": 1, "holdout": 0}, set(), 0)

    def test_pilot_sentence_is_excluded_across_books(self):
        row = dict(candidate(split="holdout"), book="other-book")
        record = dict(native(), book="other-book")
        with self.assertRaisesRegex(ValueError, "found 0"):
            lock_candidates([row], [record], {"development": 0, "holdout": 1}, set(), 0,
                            pilot_sentences={"bank then bank"})

    def test_gutenberg_license_is_not_a_book_passage(self):
        record = native()
        record["native"]["chapter"] = "The Full Project Gutenberg License"
        with self.assertRaisesRegex(ValueError, "found 0"):
            lock_candidates([candidate()], [record], {"development": 1, "holdout": 0}, set(), 0)

    def test_blind_rows_have_no_model_predictions(self):
        corpus = lock_candidates([candidate()], [native()], {"development": 1, "holdout": 0}, set(), 0)
        selection = {"entries": {"bank": [{"id": "finance", "gloss": "financial institution"}]}}
        row = make_review_rows(corpus, selection)[0]
        self.assertEqual(row["surface"], "bank")
        self.assertEqual(row["target_byte"], "11")
        self.assertEqual(row["target_sentence"], "bank then ⟦bank⟧")
        self.assertNotIn("prediction", row)
        self.assertEqual(row["review_status"], "pending")
        self.assertEqual(row["S1_id"], "finance")

    def test_review_blocks_contain_at_most_50_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            blocks = write_blind_blocks(review_batch(51), "development", Path(directory))
        self.assertEqual([block["rows"] for block in blocks], [50, 1])

    def test_development_review_gate_rejects_insufficient_clear_labels(self):
        with self.assertRaisesRegex(ValueError, "requires 60 clear"):
            require_review_gate([{"review_status": "clear"}] * 59, "development")

    def test_final_review_gate_accepts_200_clear_labels(self):
        self.assertEqual(require_review_gate([{"review_status": "clear"}] * 200, "holdout"), 200)

    def test_heldout_groups_need_two_clear_unseen_lemmas(self):
        corpus = [{"candidate_id": "d", "split": "development", "lemma": "old"},
                  {"candidate_id": "a", "split": "holdout", "lemma": "new-a"},
                  {"candidate_id": "b", "split": "holdout", "lemma": "new-b"}]
        labels = [{"candidate_id": "a", "review_status": "clear"},
                  {"candidate_id": "b", "review_status": "unclear"}]
        with self.assertRaisesRegex(ValueError, "two held-out-only"):
            require_heldout_support(corpus, labels, {"new-a", "new-b"})
        labels[1]["review_status"] = "clear"
        require_heldout_support(corpus, labels, {"new-a", "new-b"})
        with self.assertRaisesRegex(ValueError, "two held-out-only"):
            require_heldout_support(corpus, labels, {"new-a", "different-frozen-group"})

    def test_changed_blind_answer_cannot_be_locked(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "answer.json"
            path.write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "answer hash changed"):
                validate_answer_hash({"answers_sha256": "old"}, path)


    def test_review_cannot_replace_candidate_sense_ids(self):
        corpus = lock_candidates([candidate()], [native()], {"development": 1, "holdout": 0}, set(), 0)
        selection = {"entries": {"bank": [{"id": "finance", "gloss": "financial institution"}]}}
        original = make_review_rows(corpus, selection)[0]
        altered = label(original)
        altered["S1_id"] = "invented"
        with self.assertRaisesRegex(ValueError, "immutable"):
            validate_reviews([original], [altered], [label(original)], None)

    def test_disagreement_requires_independent_adjudication(self):
        corpus = lock_candidates([candidate()], [native()], {"development": 1, "holdout": 0}, set(), 0)
        selection = {"entries": {"bank": [{"id": "finance", "gloss": "financial institution"},
                                           {"id": "river", "gloss": "edge of a river"}]}}
        original = make_review_rows(corpus, selection)[0]
        with self.assertRaisesRegex(ValueError, "adjudication"):
            validate_reviews([original], [label(original)], [label(original, "S2", "no")], None)

    def test_agreed_missing_sense_is_reported_not_scored(self):
        corpus = lock_candidates([candidate()], [native()], {"development": 1, "holdout": 0}, set(), 0)
        selection = {"entries": {"bank": [{"id": "finance", "gloss": "financial institution"}]}}
        original = make_review_rows(corpus, selection)[0]
        missing = label(original, "", "", "missing_sense")
        result = validate_reviews([original], [missing], [copy.deepcopy(missing)], None)
        self.assertEqual(result[0]["review_status"], "missing_sense")
        self.assertIsNone(result[0]["gold_sense_id"])


if __name__ == "__main__":
    unittest.main()
