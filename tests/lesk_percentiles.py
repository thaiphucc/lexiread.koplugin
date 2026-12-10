import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.lesk.percentiles import summarize


class PercentileTests(unittest.TestCase):
    def test_summarizes_even_sample_with_nearest_rank_tail(self):
        result = summarize([4, 1, 3, 2])
        self.assertEqual(result["count"], 4)
        self.assertEqual(result["median_ms"], 2.5)
        self.assertEqual(result["p95_ms"], 4)
        self.assertEqual(result["p99_ms"], 4)

    def test_percentiles_use_rank_not_extrapolated_latency(self):
        result = summarize(range(1, 101))
        self.assertEqual(result["median_ms"], 50.5)
        self.assertEqual(result["p95_ms"], 95)
        self.assertEqual(result["p99_ms"], 99)

    def test_signed_paired_delta_can_be_negative(self):
        result = summarize([-2, 1, 3], signed=True)
        self.assertEqual(result["median_ms"], 1)
        self.assertEqual(result["min_ms"], -2)

    def test_empty_sample_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "non-empty"):
            summarize([])

    def test_non_finite_latency_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            summarize([1, math.inf])


if __name__ == "__main__":
    unittest.main()
