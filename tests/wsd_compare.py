import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.compare import compare_method


def case(identifier, baseline, gold, book="book", lemma="bank"):
    return {"candidate_id": identifier, "book": book, "lemma": lemma, "surface": lemma,
            "native": {"baseline_gloss": "default", "sentence": "A bank stands beside water."},
            "label": {"review_status": "clear", "baseline_correct": baseline, "gold_sense_id": gold,
                      "candidate_sense_ids": ["oewn-bank__1.00.00..", "oewn-bank__2.00.00.."]}}


def prediction(identifier, sense, score, gloss="changed"):
    return {"candidate_id": identifier, "ranking": [{"sense_id": sense, "gloss": gloss, "score": score}]}


class ComparisonTests(unittest.TestCase):
    def test_default_baseline_is_preserved(self):
        rows = [case("one", True, "oewn-bank__1.00.00..")]
        result = compare_method(rows, [prediction("one", "oewn-bank__2.00.00..", 3)], {"abstain": True}, set())
        self.assertEqual(result["overall"]["baseline_correct"], 1)
        self.assertEqual(result["overall"]["after_correct"], 1)
        self.assertEqual(result["overall"]["replacements"], 0)

    def test_raw_and_fallback_accuracy_are_distinct(self):
        rows = [case("one", True, "oewn-bank__1.00.00..")]
        result = compare_method(rows, [prediction("one", "oewn-bank__2.00.00..", 1)],
                                {"min_score": 2, "min_margin": 1}, set())
        self.assertEqual(result["overall"]["raw_top1_correct"], 0)
        self.assertEqual(result["overall"]["after_correct"], 1)

    def test_transition_counts_reconcile(self):
        rows = [case("help", False, "oewn-bank__1.00.00.."), case("harm", True, "oewn-bank__1.00.00..")] 
        predictions = [prediction("help", "oewn-bank__1.00.00..", 3), prediction("harm", "oewn-bank__2.00.00..", 4)]
        metrics = compare_method(rows, predictions, {"min_score": 1, "min_margin": 1}, {"bank"})["overall"]
        self.assertEqual(metrics["after_correct"], metrics["baseline_correct"] + metrics["wrong_to_right"] - metrics["right_to_wrong"])
        self.assertEqual(metrics["wrong_to_right"], 1)
        self.assertEqual(metrics["right_to_wrong"], 1)

    def test_prediction_outside_corpus_fails(self):
        with self.assertRaisesRegex(ValueError, "match"):
            compare_method([case("one", True, "oewn-bank__1.00.00..")], [prediction("other", "x", 1)], {"abstain": True}, set())

    def test_heldout_lemma_group_is_reported(self):
        rows = [case("one", True, "oewn-bank__1.00.00..")]
        result = compare_method(rows, [prediction("one", "oewn-bank__1.00.00..", 3)], {"abstain": True}, {"bank"})
        self.assertEqual(result["heldout_lemmas"]["cases"], 1)
        self.assertEqual(result["by_pos"]["noun"]["cases"], 1)


if __name__ == "__main__":
    unittest.main()
