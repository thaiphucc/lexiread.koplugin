import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.idf import calculate_weights, require_source_hash


class IdfTests(unittest.TestCase):
    def test_rare_definition_term_has_higher_weight(self):
        weights, fallback = calculate_weights(3, {"common": 3, "rare": 1}, {"common", "rare"})
        self.assertEqual(weights["common"], 0.0)
        self.assertAlmostEqual(weights["rare"], math.log(3))
        self.assertAlmostEqual(fallback, math.log(3))

    def test_unknown_term_uses_declared_smoothing(self):
        weights, fallback = calculate_weights(4, {}, {"unknown"})
        self.assertAlmostEqual(weights["unknown"], math.log(4))
        self.assertAlmostEqual(fallback, math.log(4))

    def test_empty_definition_corpus_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "definition corpus"):
            calculate_weights(0, {}, {"term"})

    def test_wordnet_source_hash_mismatch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            require_source_hash("unexpected", "expected")


if __name__ == "__main__":
    unittest.main()
