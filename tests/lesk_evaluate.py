import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.lesk.evaluate import evaluate


def inputs():
    cases, gold, predictions = [], [], []
    for split, count in (("development", 30), ("holdout", 60)):
        for index in range(count):
            identifier = f"{split}:{index}"
            lemma = "stratum" if split == "holdout" and index < 30 else "venture"
            cases.append({"candidate_id": identifier, "split": split, "book": "origin", "lemma": lemma,
                          "native": {"baseline_gloss": "common", "chapter": "chapter", "page": index + 1,
                                     "sentence": "real-book marker"}})
            baseline_correct = index % 2 == 0
            gold.append({"candidate_id": identifier, "review_status": "clear", "gold_sense_id": "good",
                         "candidate_sense_ids": ["good", "bad"], "baseline_correct": baseline_correct,
                         "reason": "fixture reason"})
            selected = split == "holdout" and index < 40
            sense = "good" if index < 30 else "bad"
            predictions.append({"candidate_id": identifier,
                                "status": "selected" if selected else "weak_signal",
                                "fallback_reason": None if selected else "weak_signal",
                                "sense_id": sense if selected else None,
                                "gloss": "changed" if selected else "common", "scores": {sense: 2},
                                "context_tokens": 4})
    return {"schema": "fixture", "cases": cases}, {"schema": "fixture", "cases": gold}, {"schema": "fixture", "results": predictions}


class EvaluationTests(unittest.TestCase):
    def test_transition_accounting_is_reconciled(self):
        report = evaluate(*inputs())["splits"]["holdout"]
        self.assertEqual(report["evaluated"], 60)
        self.assertEqual(report["changed"], 40)
        self.assertEqual(report["correct_changes"], 30)
        self.assertEqual(report["wrong_to_right"], 15)
        self.assertEqual(report["right_to_wrong"], 5)
        self.assertEqual(report["changed_but_still_wrong"], 5)
        self.assertEqual(report["fallback_reasons"], {"weak_signal": 20})
        self.assertEqual(report["total"], report["evaluated"] + report["excluded_total"])
        gates = evaluate(*inputs())["decision"]
        self.assertEqual(gates["status"], "thresholds_not_met")
        self.assertFalse(gates["changed_accuracy_met"])
        self.assertTrue(gates["changed_count_met"])

    def test_fallback_keeps_baseline_correctness_and_same_gloss_is_not_a_change(self):
        corpus, gold, predictions = inputs()
        predictions["results"][30] = {"candidate_id": "holdout:0", "status": "selected",
                                      "sense_id": "bad", "gloss": "common", "scores": {"bad": 2}}
        report = evaluate(corpus, gold, predictions)["splits"]["holdout"]
        self.assertEqual(report["changed"], 39)
        self.assertEqual(report["fallback_reasons"], {"same_gloss": 1, "weak_signal": 20})
        self.assertEqual(report["total"], 60)

    def test_missing_prediction_fails_loudly(self):
        corpus, gold, predictions = inputs()
        predictions["results"].pop()
        with self.assertRaisesRegex(ValueError, "prediction"):
            evaluate(corpus, gold, predictions)

    def test_prediction_outside_locked_corpus_fails_loudly(self):
        corpus, gold, predictions = inputs()
        predictions["results"].append({"candidate_id": "outside", "status": "weak_signal", "scores": {}})
        with self.assertRaisesRegex(ValueError, "outside corpus"):
            evaluate(corpus, gold, predictions)

    def test_unclear_and_small_samples_are_insufficient_not_quality_passes(self):
        corpus, gold, predictions = inputs()
        gold["cases"] = [dict(row, review_status="unclear", baseline_correct=None) if row["candidate_id"] == "holdout:5"
                         else row for row in gold["cases"]]
        report = evaluate(corpus, gold, predictions)
        self.assertEqual(report["splits"]["holdout"]["evaluated"], 59)
        self.assertEqual(report["decision"]["status"], "insufficient_evidence")
        reduced = {"cases": [row for row in corpus["cases"] if row["split"] == "holdout"]}
        reduced_gold = {"cases": [row for row in gold["cases"] if row["candidate_id"].startswith("holdout:")]}
        reduced_predictions = {"results": [row for row in predictions["results"] if row["candidate_id"].startswith("holdout:")]}
        self.assertEqual(evaluate(reduced, reduced_gold, reduced_predictions)["decision"]["status"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
