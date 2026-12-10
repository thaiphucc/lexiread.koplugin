import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.lesk.benchmark import aggregate


def report(book, page, value):
    return {
        "schema": "lexiread-lesk-native-observation-v1", "status": "pass", "book": book,
        "split": "development",
        "config": {"host": "stock KOReader desktop WSL", "viewport": [430, 620], "color": False,
                   "font_size": 28, "line_spacing": 175, "max_scores_per_page": 12,
                   "page_trials": 8, "scorer_warm": 250, "result_cache": False,
                   "min_overlap": 2, "min_margin": 1},
        "resources": {"open_ms": value, "lesk_module_load_ms": value / 10, "lesk_heap_added_kib": 90,
                      "experiment_heap_added_kib": 100},
        "pages": [{"page": page, "candidates": 2, "context_cold_ms": value,
                   "scoring_cold_ms": value / 10, "overflow": 0,
                   "scorer_ms": [value / 100] * 250,
                   "trials": [{"trial": 1, "order": "BA", "baseline_paint_ms": 4,
                               "lesk_paint_ms": 5, "context_ms": value / 50,
                               "scoring_ms": value / 100, "total_added_ms": value / 40,
                               "pair_paint_delta_ms": 1}] * 2,
                   "observer_stats": {"page_changes": 1, "computed": 254, "prepared_contexts": 1,
                                      "reused_contexts": 252, "cache_hits": 0, "overflow": 0}}],
        "results": [],
    }


class BenchmarkTests(unittest.TestCase):
    def test_aggregates_real_pages_without_confusing_nested_samples(self):
        result = aggregate([report("origin", 11, 2), report("philosophy", 5, 3)])
        self.assertEqual(result["real_pages"], 2)
        self.assertEqual(result["scorer_warm"]["count"], 500)
        self.assertEqual(result["observed_assessment"]["count"], 4)
        self.assertEqual(result["cold"]["page_changes_count"], 2)
        self.assertEqual(result["observer"]["reused_contexts"], 504)
        self.assertTrue(result["desktop_only"])

    def test_rejects_insufficient_warm_or_changed_configuration(self):
        with self.assertRaisesRegex(ValueError, "200 warm"):
            aggregate([report("origin", 11, 2) | {"pages": [report("origin", 11, 2)["pages"][0] | {"scorer_ms": [0.1] * 199}]}])
        first, second = report("origin", 11, 2), report("philosophy", 5, 3)
        second["config"]["line_spacing"] = 150
        with self.assertRaisesRegex(ValueError, "configuration drift"):
            aggregate([first, second])
        second["config"]["line_spacing"] = 175
        second["status"] = "running"
        with self.assertRaisesRegex(ValueError, "not passing"):
            aggregate([first, second])


if __name__ == "__main__":
    unittest.main()
