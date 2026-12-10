import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.ablate import combine_predictions, hybrid_decision


def row(identifier, first, second):
    return {"candidate_id": identifier, "ranking": [{"sense_id": "a", "gloss": "A", "score": first},
                                                      {"sense_id": "b", "gloss": "B", "score": second}]}


class AblationTests(unittest.TestCase):
    def test_normalizes_each_component_before_combining(self):
        value = combine_predictions([[row("one", 10, 0)], [row("one", 1, 1)]])[0]["ranking"]
        self.assertEqual(value[0]["sense_id"], "a")
        self.assertEqual(value[0]["score"], 1)
        self.assertEqual(value[1]["score"], 0.5)

    def test_mismatched_occurrences_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "occurrence IDs"):
            combine_predictions([[row("one", 1, 0)], [row("two", 1, 0)]])

    def test_hybrid_must_add_net_correct_without_more_harm(self):
        results = {"tfidf_cosine": {"selected_metrics": {"net_correct_delta": 2, "right_to_wrong": 0}},
                   "all": {"selected_metrics": {"net_correct_delta": 2, "right_to_wrong": 0}}}
        self.assertEqual(hybrid_decision(results), "no_hybrid")
        results["all"]["selected_metrics"]["net_correct_delta"] = 3
        self.assertEqual(hybrid_decision(results), "hybrid")
        results["all"]["selected_metrics"]["right_to_wrong"] = 1
        self.assertEqual(hybrid_decision(results), "no_hybrid")


if __name__ == "__main__":
    unittest.main()
