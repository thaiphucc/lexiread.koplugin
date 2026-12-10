import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.tune import evaluate, tune, require_development


def case(identifier, correct, gold):
    return {"candidate_id": identifier, "split": "development", "native": {"baseline_gloss": "default"},
            "label": {"review_status": "clear", "baseline_correct": correct, "gold_sense_id": gold}}


def prediction(identifier, sense, gloss, score, second=0):
    return {"candidate_id": identifier, "status": "scored", "ranking": [
        {"sense_id": sense, "gloss": gloss, "score": score},
        {"sense_id": "other", "gloss": "other", "score": second},
    ]}


class TuneTests(unittest.TestCase):
    def test_holdout_manifest_is_refused(self):
        with self.assertRaisesRegex(ValueError, "development"):
            require_development({"split": "holdout", "cases": []})

    def test_harmful_replacement_is_distinct_from_helpful_change(self):
        cases = [case("harm", True, "gold"), case("help", False, "gold")]
        predictions = [prediction("harm", "wrong", "wrong gloss", 3), prediction("help", "gold", "correct gloss", 5)]
        metrics = evaluate(cases, predictions, {"min_score": 1, "min_margin": 1})
        self.assertEqual(metrics["right_to_wrong"], 1)
        self.assertEqual(metrics["wrong_to_right"], 1)
        self.assertEqual(metrics["net_correct_delta"], 0)

    def test_threshold_can_avoid_harm_and_keep_clear_win(self):
        cases = [case("harm", True, "gold"), case("help", False, "gold")]
        predictions = [prediction("harm", "wrong", "wrong gloss", 3), prediction("help", "gold", "correct gloss", 5)]
        result = tune(cases, predictions)
        self.assertEqual(result["selected_metrics"]["right_to_wrong"], 0)
        self.assertEqual(result["selected_metrics"]["wrong_to_right"], 1)

    def test_tie_and_zero_scores_always_fall_back(self):
        cases = [case("tie", False, "gold"), case("zero", False, "gold")]
        predictions = [prediction("tie", "gold", "gold", 2, 2), prediction("zero", "gold", "gold", 0, 0)]
        metrics = evaluate(cases, predictions, {"min_score": 0, "min_margin": 0})
        self.assertEqual(metrics["replacements"], 0)
        self.assertEqual(metrics["fallbacks"], 2)

    def test_rounding_noise_does_not_replace(self):
        metrics = evaluate([case("near", False, "gold")], [prediction("near", "gold", "gold", 1 + 1e-14, 1)],
                           {"min_score": 0, "min_margin": 0})
        self.assertEqual(metrics["replacements"], 0)

    def test_missing_sense_counts_as_uncovered_but_unclear_does_not(self):
        clear = case("clear", True, "gold")
        clear["label"]["candidate_sense_ids"] = ["gold"]
        missing, unclear = case("missing", False, ""), case("unclear", False, "")
        missing["label"]["review_status"], unclear["label"]["review_status"] = "missing_sense", "unclear"
        rows = [clear, missing, unclear]
        metrics = evaluate(rows, [prediction(row["candidate_id"], "gold", "gloss", 2) for row in rows],
                           {"min_score": 1, "min_margin": 1})
        self.assertEqual(metrics["candidate_coverage_denominator"], 2)
        self.assertEqual(metrics["candidate_covered"], 1)
        self.assertEqual(metrics["cases"], 1)

    def test_identical_gloss_is_not_a_replacement(self):
        cases = [case("same", True, "gold")]
        predictions = [prediction("same", "wrong", "default", 5)]
        metrics = evaluate(cases, predictions, {"min_score": 1, "min_margin": 1})
        self.assertEqual(metrics["replacements"], 0)
        self.assertEqual(metrics["after_correct"], 1)


if __name__ == "__main__":
    unittest.main()
