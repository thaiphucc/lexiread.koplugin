import json
import math
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.hint_selection.model import (
    FEATURE_NAMES,
    ProfileError,
    decision,
    extract_features,
    load_profile,
    profile_without_sensitive_keys,
    score_row,
    validate_profile,
)
from tools.hint_selection.train import (
    baseline_advanced,
    baseline_most_difficult,
    baseline_zipf,
    evaluate_policy,
    fit_logistic,
    probability_for,
)

ROOT = Path(__file__).resolve().parents[1]


def row(**overrides):
    base = {
        "band": 5, "specialist": 0, "cefr": 4, "zipf_x100": 300,
        "l2_accuracy": 0.8, "l2_nobs": 200,
        "form_zipf_x100": None, "form_l2_accuracy": None, "form_l2_nobs": None,
    }
    base.update(overrides)
    return base


PROFILE = {
    "schema": 1,
    "kind": "logistic_l2",
    "version": "test-v1",
    "feature_order": list(FEATURE_NAMES),
    "mean": [0.0] * len(FEATURE_NAMES),
    "scale": [1.0] * len(FEATURE_NAMES),
    "weights": [0.0] * len(FEATURE_NAMES),
    "intercept": 0.0,
    "threshold": 0.5,
    "training": {"sentence_count": 1, "source": "synthetic"},
}


class ModelTests(unittest.TestCase):
    def test_missing_evidence_uses_flags_not_fake_known(self):
        features = extract_features(row(band=6, zipf_x100=None, cefr=None, l2_accuracy=None, l2_nobs=None))
        self.assertEqual(features["missing_zipf"], 1.0)
        self.assertEqual(features["missing_cefr"], 1.0)
        self.assertEqual(features["missing_l2_accuracy"], 1.0)
        self.assertEqual(features["missing_l2_nobs"], 1.0)
        self.assertIsNone(features["zipf"])
        self.assertEqual(score_row({"band": None}, PROFILE), None)
        self.assertEqual(score_row({}, PROFILE), None)
        # Form-specific evidence wins when present.
        form = extract_features(row(form_zipf_x100=250, form_l2_accuracy=0.6, form_l2_nobs=50))
        self.assertEqual(form["zipf"], 2.5)
        self.assertEqual(form["l2_accuracy"], 0.6)
        self.assertAlmostEqual(form["l2_nobs_log"], math.log(51))

    def test_profile_validation_and_size(self):
        validate_profile(PROFILE)
        bad = dict(PROFILE, weights=[float("nan")] * len(FEATURE_NAMES))
        with self.assertRaises(ProfileError):
            validate_profile(bad)
        with self.assertRaises(ProfileError):
            validate_profile(dict(PROFILE, scale=[0.0] * len(FEATURE_NAMES)))
        with self.assertRaises(ProfileError):
            validate_profile(dict(PROFILE, threshold=1.5))
        with self.assertRaises(ProfileError):
            validate_profile(dict(PROFILE, schema=9))
        self.assertTrue(profile_without_sensitive_keys(PROFILE))
        self.assertFalse(profile_without_sensitive_keys(dict(PROFILE, words=["secret"])))

    def test_score_threshold_boundary_and_decision(self):
        profile = dict(PROFILE, intercept=0.0, threshold=0.5)
        score, selected = decision({"band": 5}, profile)
        self.assertAlmostEqual(score, 0.5)
        self.assertTrue(selected, "Score exactly at threshold must select")
        profile_below = dict(profile, threshold=0.5000001)
        score, selected = decision({"band": 5}, profile_below)
        self.assertAlmostEqual(score, 0.5)
        self.assertFalse(selected)

    def test_logistic_fits_separable_synthetic_labels(self):
        examples = []
        for index in range(40):
            examples.append({
                "sentence_id": f"s{index}", "label": 1 if index % 2 else 0,
                "band": 6 if index % 2 else 4, "specialist": 1 if index % 2 else 0,
                "features": extract_features(row(band=6 if index % 2 else 4, zipf_x100=250 if index % 2 else 400)),
            })
        fitted = fit_logistic(examples, l2=0.01, iterations=1000, learning_rate=0.5)
        high = examples[1]
        low = examples[0]
        self.assertGreater(probability_for(high, fitted), 0.7)
        self.assertLess(probability_for(low, fitted), 0.3)
        # Standardization result is deterministic.
        aga = fit_logistic(examples, l2=0.01, iterations=1000, learning_rate=0.5)
        self.assertEqual(fitted, aga)

    def test_policy_uses_exact_positions_for_retention(self):
        examples = [
            {"label": 1, "band": 6, "specialist": 0, "features": {"zipf": 2.0}},
            {"label": 1, "band": 5, "specialist": 0, "features": {"zipf": 3.0}},
            {"label": 0, "band": 6, "specialist": 0, "features": {"zipf": 2.2}},
            {"label": 0, "band": 4, "specialist": 0, "features": {"zipf": 4.0}},
        ]
        # Replace every baseline hit with another position while keeping the
        # total number of hints equal.
        def swapped(example):
            return example is examples[2]
        metrics = evaluate_policy(examples, swapped)
        self.assertEqual(metrics["hits"], 0)
        self.assertEqual(metrics["retained_baseline_hits"], 0)
        self.assertEqual(metrics["retention"], 0.0)
        self.assertNotEqual(metrics["hinted"], 0)

    def test_simple_baselines(self):
        examples = [
            {"label": 1, "band": 6, "specialist": 1, "features": {"zipf": 2.0}},
            {"label": 0, "band": 5, "specialist": 0, "features": {"zipf": 3.0}},
            {"label": 1, "band": 4, "specialist": 0, "features": {"zipf": 2.1}},
        ]
        self.assertTrue(baseline_advanced(examples[0]))
        self.assertTrue(baseline_advanced(examples[1]))
        self.assertFalse(baseline_advanced(examples[2]))
        self.assertTrue(baseline_most_difficult(examples[0]))
        self.assertFalse(baseline_most_difficult(examples[1]))
        self.assertTrue(baseline_zipf(examples[2], 2.5))
        self.assertFalse(baseline_zipf(examples[1], 2.5))

    def test_python_lua_parity_fixture(self):
        fixture = {
            "profile": dict(PROFILE, mean=[5, 3, 4, 0.8, 5, 0.2, 0.1, 0.2, 0.1, 0.1],
                            scale=[1.5, 0.8, 1.2, 0.2, 1.5, 0.4, 0.3, 0.4, 0.3, 0.3],
                            weights=[1.2, -0.8, 0.5, -1.3, 0.4, 0.2, -0.1, 0.15, -0.2, 0.05],
                            intercept=-0.4, threshold=0.62),
            "rows": [
                row(),
                row(band=6, specialist=1, zipf_x100=220, l2_accuracy=0.65, l2_nobs=180),
                row(band=4, cefr=None, zipf_x100=None, l2_accuracy=None, l2_nobs=None),
                row(band=5, zipf_x100=None),
            ],
        }
        fixture_path = ROOT / "tests" / "fixtures" / "hint_selection_model.json"
        fixture_path.write_text(json.dumps(fixture, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        expected = []
        for item in fixture["rows"]:
            score, selected = decision(item, fixture["profile"])
            expected.append({"score": score, "selected": selected})
        # Ensure exact threshold boundary row is present via a constructed row.
        boundary = dict(PROFILE, intercept=0.0, threshold=0.5)
        score, selected = decision({"band": 5, "specialist": 0, "cefr": 4, "zipf_x100": 300,
                                    "l2_accuracy": 0.8, "l2_nobs": 200}, boundary)
        self.assertAlmostEqual(score, 0.5)
        self.assertTrue(selected)
        import os
        lua = (os.environ.get("LEXIREAD_LUA") or shutil.which("lua5.1")
               or shutil.which("lua") or shutil.which("luajit"))
        if not lua:
            self.skipTest("Lua interpreter unavailable for Python/Lua parity; run in WSL/CI")
        profile = fixture["profile"]
        args = [lua, str(ROOT / "tests" / "hint_selection_parity.lua"), str(ROOT),
                str(profile["intercept"]), str(profile["threshold"])]
        for key in ("mean", "scale", "weights"):
            args.extend(str(value) for value in profile[key])
        args.append(str(len(fixture["rows"])))
        for item in fixture["rows"]:
            for key in ("band", "zipf_x100", "cefr", "l2_accuracy", "l2_nobs", "specialist",
                        "form_zipf_x100", "form_l2_accuracy", "form_l2_nobs"):
                value = item.get(key)
                args.append("" if value is None else str(value))
        result = subprocess.run(args, check=True, capture_output=True, text=True)
        parsed_rows = []
        boundary_score = None
        boundary_selected = None
        for line in result.stdout.strip().splitlines():
            parts = line.split()
            if parts[0] == "row":
                parsed_rows.append({"score": float(parts[2]), "selected": parts[3] == "true"})
            elif parts[0] == "boundary":
                boundary_score = float(parts[1])
                boundary_selected = parts[2] == "true"
        self.assertEqual(len(parsed_rows), len(expected))
        for index, (python_row, lua_row) in enumerate(zip(expected, parsed_rows)):
            self.assertAlmostEqual(python_row["score"], lua_row["score"], places=9, msg=f"row {index}")
            self.assertEqual(python_row["selected"], lua_row["selected"], msg=f"row {index}")
        self.assertEqual(boundary_selected, True)
        self.assertAlmostEqual(boundary_score, 0.5, places=9)


if __name__ == "__main__":
    unittest.main()
