import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.signature_idf import signature_weights


class SignatureIdfTests(unittest.TestCase):
    def test_each_signature_counts_as_one_document(self):
        weights, fallback = signature_weights([{"common", "rare"}, {"common"}, {"common"}])
        self.assertEqual(weights["common"], 0)
        self.assertAlmostEqual(weights["rare"], math.log(3))
        self.assertAlmostEqual(fallback, math.log(3))

    def test_empty_inventory_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "definition corpus"):
            signature_weights([])


if __name__ == "__main__":
    unittest.main()
