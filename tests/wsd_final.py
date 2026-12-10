import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.final import freeze_configuration, validate_source_hashes


def tuning():
    methods = ("weighted_lesk", "weighted_signature_idf", "bm25", "tfidf_cosine", "collocation", "pos_filter")
    return {"manifest_sha256": "devhash", "source_sha256": {"code.lua": "digest"}, "methods": {name: {
        "selected_thresholds": {"min_score": 2, "min_margin": 1},
        "operating_points": [{"thresholds": {"min_score": 2, "min_margin": 1}}],
    } for name in methods}}


def gates():
    return ({"split": "development", "clear": 60, "corpus_sha256": "corpus", "locked_sha256": "devhash"},
            {"split": "holdout", "clear": 200, "corpus_sha256": "corpus", "locked_sha256": "finalhash"})


class FinalFreezeTests(unittest.TestCase):
    def test_original_simplified_threshold_and_baseline_are_fixed(self):
        development, final = gates()
        frozen = freeze_configuration(tuning(), development, final, {"code.lua": "digest"}, "a" * 40,
                                      {"decision": "no_hybrid", "manifest_sha256": "devhash",
                                       "source_sha256": {"code.lua": "digest"}}, ["bank", "light"])
        self.assertEqual(frozen["methods"]["dictionary_baseline"], {"abstain": True})
        self.assertEqual(frozen["methods"]["simplified_lesk"], {"min_score": 2, "min_margin": 1})
        self.assertEqual(frozen["final_labels_sha256"], "finalhash")

    def test_mismatched_final_review_gate_is_refused(self):
        development, final = gates()
        final["corpus_sha256"] = "other"
        with self.assertRaisesRegex(ValueError, "same corpus"):
            freeze_configuration(tuning(), development, final, {}, "a" * 40, {"decision": "no_hybrid"}, [])

    def test_changed_source_is_rejected_before_final_scoring(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "code.lua").write_text("new", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Source hash changed"):
                validate_source_hashes(root, {"code.lua": "old"})

    def test_development_scorer_change_refuses_freeze(self):
        development, final = gates()
        with self.assertRaisesRegex(ValueError, "since development tuning"):
            freeze_configuration(tuning(), development, final, {"code.lua": "different"}, "a" * 40,
                                 {"decision": "no_hybrid"}, [])

    def test_ablation_must_bind_the_same_development_sources(self):
        development, final = gates()
        with self.assertRaisesRegex(ValueError, "Ablation provenance"):
            freeze_configuration(tuning(), development, final, {"code.lua": "digest"}, "a" * 40,
                                 {"decision": "no_hybrid", "manifest_sha256": "other"}, [])

    def test_unresolved_hybrid_decision_cannot_be_frozen(self):
        development, final = gates()
        with self.assertRaisesRegex(ValueError, "hybrid decision"):
            freeze_configuration(tuning(), development, final, {}, "a" * 40, {}, [])


if __name__ == "__main__":
    unittest.main()
