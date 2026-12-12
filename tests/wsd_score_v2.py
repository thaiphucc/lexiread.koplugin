#!/usr/bin/env python3
"""Synthetic v2 scoring/dispatch contract tests.

Portable tests always run. The Lua end-to-end test is explicitly named and
runs only with a configured KOReader runtime; it launches BOTH the batch
runner and the native adapter against one hash-pinned inventory and weights.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.wsd import identity_v2  # noqa: E402
from tools.wsd.inventory_v2 import _digest, write_inventory_bundle  # noqa: E402
from tools.wsd.score_v2 import (  # noqa: E402
    DEFAULT_CONFIG,
    FINAL_BUNDLE_REQUIRED,
    POLICIES,
    build_config,
    pin_artifacts,
    runtime_normalizer_sha256,
    score_manifest,
    scoring_rows,
    seal_predictions,
    validate_inventory_bundle_artifacts,
    write_sealed_predictions,
    source_hashes_v2,
    validate_predictions_v2,
    EXECUTED_SOURCE_PATHS,
    registered_points,
    resolve_final_artifact_pins,
    verify_launched_runtime,
    _dispatch_config_from_frozen,
    _point_dispatch_config,
    _verify_score_authorization_inputs,
)

RUNTIME = os.environ.get("LEXIREAD_KOREADER_RUNTIME")
LUAJIT = Path(RUNTIME) / "luajit" if RUNTIME else None
HAS_NATIVE_LUA = bool(LUAJIT and LUAJIT.exists())


def portable_lua():
    """Resolve LUA with the CI runner's Windows-native path handling."""
    from tests.wsd_ci import native_executable
    configured = os.environ.get("LUA")
    if configured:
        resolved = native_executable(configured)
        if resolved:
            return resolved
    return shutil.which("lua5.1") or shutil.which("lua")


PORTABLE_LUA = portable_lua()
HAS_PORTABLE_LUA = bool(PORTABLE_LUA)
GENERATION_SOURCE = "synthetic-lexical-source"


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def case(identifier="one", *, ordinal=1, lemma="zephyr", gloss="default zephyr", **overrides):
    value = {
        "candidate_id": identifier,
        "book": "synthetic-book",
        "author": "synthetic-author",
        "page": 7,
        "baseline_ordinal": ordinal,
        "cap_eligible": ordinal <= 12,
        "surface": lemma,
        "lemma": lemma,
        "native": {
            "sentence": "A zephyr carries a gentle breeze from the west wind",
            "target_byte": 3,
            "baseline_gloss": gloss,
            "locator": "p7",
        },
    }
    value.update(overrides)
    return value


def row(identifier="one", **overrides):
    value = {
        "candidate_id": identifier,
        "method": "weighted_lesk",
        "policy": "confidence",
        "status": "baseline",
        "fallback_reason": "baseline",
        "gloss": "default zephyr",
        "emitted_gloss": "default zephyr",
        "baseline_gloss": "default zephyr",
        "baseline_ordinal": 1,
        "cap_eligible": True,
        "changed": False,
        "painted": True,
        "fit_evidence": False,
        "unsupported_tokens": 0,
    }
    value.update(overrides)
    return value


def source_row(identifier="one", **overrides):
    value = {"candidate_id": identifier, "baseline_gloss": "default zephyr",
             "baseline_ordinal": 1, "cap_eligible": True}
    value.update(overrides)
    return value


def publish_synthetic_bundle(directory):
    """Publish a real completed bundle; return paths, identity, and private root."""
    directory = Path(directory)
    private = directory / "private"
    private.mkdir()
    inventory_path = directory / "inventory.lua"
    metadata = private / "inventory.json"
    inventory = {
        "schema": "lexiread-lesk-runtime-v2",
        "entries": {},
        "aliases": {},
        "omitted_senses": [],
    }
    inventory["inventory_id"] = _digest(inventory)
    with mock.patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
        runtime_sha256, _ = write_inventory_bundle(
            inventory_path, metadata, inventory)
    return inventory_path, metadata, inventory, runtime_sha256, private


class ScoringRowTests(unittest.TestCase):
    def test_rows_keep_full_page_ordinal_and_drop_labels(self):
        source = case("one")
        source["label"] = {"baseline_correct": True}
        source["verdicts"] = {"default zephyr": "accept"}
        rows = scoring_rows({"split": "development", "cases": [source]})
        self.assertEqual(rows[0]["baseline_ordinal"], 1)
        self.assertEqual(rows[0]["baseline_gloss"], "default zephyr")
        self.assertNotIn("label", rows[0])
        self.assertNotIn("verdicts", rows[0])

    def test_lone_sampled_thirteenth_retains_ordinal_and_cap(self):
        rows = scoring_rows({"split": "development", "cases": [case("lone", ordinal=13)]})
        self.assertEqual(rows[0]["baseline_ordinal"], 13)
        self.assertFalse(rows[0]["cap_eligible"])

    def test_mismatched_cap_eligibility_fails(self):
        bad = case("bad", ordinal=13)
        bad["cap_eligible"] = True
        with self.assertRaisesRegex(ValueError, "disagrees"):
            scoring_rows({"split": "development", "cases": [bad]})

    def test_missing_ordinal_fails(self):
        bad = case("bad")
        del bad["baseline_ordinal"]
        with self.assertRaisesRegex(ValueError, "ordinal"):
            scoring_rows({"split": "development", "cases": [bad]})

    def test_per_occurrence_fit_evidence_and_context_are_carried(self):
        source = case("one", fit_result=False, window_tokens=1)
        rows = scoring_rows({"split": "development", "cases": [source]})
        self.assertIs(rows[0]["fit_result"], False)
        self.assertEqual(rows[0]["window_tokens"], 1)

    def test_normalizer_and_generation_binding_are_propagated(self):
        rows = scoring_rows({"split": "development", "normalizer_sha256": "a" * 64,
                             "generation_source_sha256": "source", "cases": [case("one")]})
        self.assertEqual(rows[0]["normalizer_sha256"], "a" * 64)
        self.assertEqual(rows[0]["generation_source_sha256"], "source")


class BundleValidationTests(unittest.TestCase):
    def test_lone_runtime_without_marker_is_allowed_for_synthetic_fixtures(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory = Path(temporary) / "inventory.json"
            inventory.write_text("{}\n", encoding="utf-8")
            self.assertIsNone(validate_inventory_bundle_artifacts(inventory))

    def test_final_case_cannot_be_hidden_in_a_development_manifest(self):
        manifest = {"split": "development", "cases": [case(split="final")]}
        with self.assertRaisesRegex(ValueError, "conflicts"):
            score_manifest(manifest, "missing-inventory", "missing-weights",
                           "missing-luajit", "missing-runtime")
        for rows in ([case("a", split="development"), case("b", split="final")],
                     [case("b", split="final"), case("a", split="development")],
                     [case("a", split="development", partition="final")],
                     [case("a", split="development", partition="phase_1_final")],
                     [case("a", split="development", partition="phase-2-final")]):
            with self.assertRaisesRegex(ValueError, "conflicts"):
                score_manifest({"cases": rows}, "missing-inventory", "missing-weights",
                               "missing-luajit", "missing-runtime")

    def test_final_requires_metadata_even_without_a_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory = Path(temporary) / "inventory.json"
            inventory.write_text("{}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "requires a verified inventory bundle"):
                validate_inventory_bundle_artifacts(inventory, required=True)

    def test_final_score_manifest_rejects_lone_runtime_before_scoring(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory = Path(temporary) / "inventory.lua"
            weights = Path(temporary) / "weights.lua"
            manifest = {"final": True, "cases": []}
            cases = Path(temporary) / "cases.json"
            inventory.write_text("return {}\n", encoding="utf-8")
            weights.write_text("return {}\n", encoding="utf-8")
            cases.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "requires a verified inventory bundle"):
                score_manifest(manifest, inventory, weights,
                               "luajit", "runtime", inventory_id="inv", weights_id="weights",
                               manifest_path=cases)

    def test_final_cli_rejects_lone_runtime_before_scoring(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            inventory = directory / "inventory.lua"
            weights = directory / "weights.lua"
            manifest = directory / "manifest.json"
            output = directory / "predictions.json"
            inventory.write_text("return {}\n", encoding="utf-8")
            weights.write_text("return {}\n", encoding="utf-8")
            manifest.write_text(json.dumps({"final": True, "cases": []}),
                                encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, str(ROOT / "tools/wsd/score_v2.py"), "score",
                 "--manifest", str(manifest), "--inventory", str(inventory),
                 "--weights", str(weights), "--inventory-id", "inv",
                 "--weights-id", "weights", "--out", str(output),
                 "--luajit", "luajit", "--runtime", "runtime"],
                cwd=ROOT, text=True, encoding="utf-8", capture_output=True)
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn(FINAL_BUNDLE_REQUIRED,
                          completed.stderr + completed.stdout)
            self.assertFalse(output.exists())

    def test_marker_without_metadata_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory = Path(temporary) / "inventory.json"
            inventory.write_text("{}\n", encoding="utf-8")
            Path(str(inventory) + ".complete.json").write_text("{}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "private metadata"):
                validate_inventory_bundle_artifacts(inventory)

    def test_explicit_metadata_validates_the_completed_bundle(self):
        with tempfile.TemporaryDirectory() as temporary:
            inventory, metadata, expected, _, private = publish_synthetic_bundle(temporary)
            with mock.patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
                self.assertEqual(
                    validate_inventory_bundle_artifacts(inventory, metadata), expected)


class FinalBundleEvidenceTests(unittest.TestCase):
    def _final_manifest(self, directory):
        manifest = {"split": "final", "phase": 1, "cases": [],
                    "weights_id": "weights"}
        path = Path(directory) / "cases.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return manifest, path

    def _run_with_bundle(self, directory, *, frozen_sha=None):
        directory = Path(directory)
        inventory, metadata, bundle, runtime_sha, private = \
            publish_synthetic_bundle(directory)
        weights = directory / "weights.lua"
        weights.write_text("return {}\n", encoding="utf-8")
        manifest, cases_path = self._final_manifest(directory)
        frozen = {
            "phase": 1, "split": "final",
            "inventory_id": bundle["inventory_id"],
            "inventory_sha256": runtime_sha if frozen_sha is None else frozen_sha,
            "weights_id": "weights",
            "weights_sha256": file_sha(weights),
            "methods": ["weighted_lesk"],
            "policies": ["default"],
        }
        with mock.patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private), \
                mock.patch(
                "tools.wsd.score_v2._verify_score_authorization_inputs",
                return_value={"config": frozen, "cases": manifest,
                              "common_config_sha256": "c" * 64}), \
                mock.patch("tools.wsd.score_v2.verify_launched_runtime",
                           return_value={}), \
                mock.patch("tools.wsd.score_v2.run_lua",
                           return_value={"weighted_lesk": {"default": []}}), \
                mock.patch("tools.wsd.score_v2.seal_predictions",
                           return_value={}):
            score_manifest(
                manifest, inventory, weights, "luajit", "runtime",
                inventory_id=bundle["inventory_id"], weights_id="weights",
                inventory_metadata=metadata, manifest_path=cases_path,
                authorization="auth", authorization_sha256="a" * 64,
                authorization_config="frozen.json", source={},
                source_observation="observation")

    def test_completion_evidence_supplies_frozen_inventory_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            self._run_with_bundle(directory)

    def test_frozen_inventory_hash_must_equal_completion_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "verified bundle"):
                self._run_with_bundle(directory, frozen_sha="a" * 64)


class FrozenArtifactPinTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.inventory = root / "inventory.lua"
        self.weights = root / "weights.lua"
        self.signature = root / "signature.lua"
        self.phrases = root / "phrases.lua"
        for path, content in ((self.inventory, "inventory"),
                              (self.weights, "weights"),
                              (self.signature, "signature"),
                              (self.phrases, "phrases")):
            path.write_text(content, encoding="utf-8")
        self.frozen = {
            "inventory_sha256": file_sha(self.inventory),
            "weights_sha256": file_sha(self.weights),
            "signature_weights_sha256": file_sha(self.signature),
            "phrases_sha256": file_sha(self.phrases),
        }

    def tearDown(self):
        self.directory.cleanup()

    def resolve(self, **overrides):
        arguments = dict(
            inventory=self.inventory, weights=self.weights,
            signature_weights=self.signature, phrases=self.phrases)
        arguments.update(overrides)
        return resolve_final_artifact_pins(self.frozen, **arguments)

    def test_frozen_artifacts_are_all_verified(self):
        resolved = self.resolve()
        self.assertEqual(resolved["inventory_sha256"], self.frozen["inventory_sha256"])
        self.assertEqual(resolved["weights_sha256"], self.frozen["weights_sha256"])
        self.assertEqual(resolved["signature_weights_sha256"],
                         self.frozen["signature_weights_sha256"])
        self.assertEqual(resolved["phrases_sha256"], self.frozen["phrases_sha256"])

    def test_each_tampered_artifact_is_rejected(self):
        for attribute in ("weights", "signature", "phrases"):
            with self.subTest(artifact=attribute):
                path = getattr(self, attribute)
                path.write_text("tampered", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    self.resolve()
                path.write_text(attribute, encoding="utf-8")
        self.inventory.write_text("tampered", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            self.resolve()

    def test_caller_pin_cannot_replace_frozen_config(self):
        with self.assertRaisesRegex(ValueError, "differs from the frozen config"):
            self.resolve(weights_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "differs from the frozen config"):
            self.resolve(signature_weights_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "differs from the frozen config"):
            self.resolve(phrases_sha256="0" * 64)


class PredictionValidationTests(unittest.TestCase):
    def test_selected_replacement_must_be_marked_changed(self):
        predictions = [row(status="selected", sense_id="zephyr-breeze",
                           gloss="a gentle breeze", emitted_gloss="a gentle breeze",
                           fallback_reason="", changed=True, fit_evidence=True)]
        validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])
        predictions[0]["changed"] = False
        with self.assertRaisesRegex(ValueError, "without marking changed"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])

    def test_replacement_without_fit_evidence_fails_closed(self):
        predictions = [row(status="selected", sense_id="zephyr-breeze",
                           gloss="a gentle breeze", emitted_gloss="a gentle breeze",
                           fallback_reason="", changed=True, fit_evidence=False)]
        with self.assertRaisesRegex(ValueError, "fit evidence"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])

    def test_overflow_must_be_beyond_cap_and_keep_baseline(self):
        predictions = [row(baseline_ordinal=13, cap_eligible=False,
                          status="overflow", fallback_reason="overflow")]
        source = source_row(baseline_ordinal=13, cap_eligible=False)
        validate_predictions_v2("weighted_lesk", "confidence", predictions, [source])
        predictions[0]["candidate_lemma"] = "zephyr"
        with self.assertRaisesRegex(ValueError, "candidate_lemma"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source])
        predictions[0]["candidate_lemma"] = None
        predictions[0]["baseline_ordinal"] = 12
        with self.assertRaisesRegex(ValueError, "ordinal"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source])

    def test_input_ordinal_cannot_be_rewritten_to_eligible(self):
        predictions = [row(baseline_ordinal=1, cap_eligible=True,
                          status="overflow", fallback_reason="overflow")]
        source = source_row(baseline_ordinal=13, cap_eligible=False)
        with self.assertRaisesRegex(ValueError, "ordinal"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source])

    def test_unfit_replacement_cannot_escape(self):
        predictions = [row(status="unfit", fallback_reason="fit", fit_fallback=True,
                           gloss="a very long replacement",
                           emitted_gloss="a very long replacement",
                           candidate_gloss="a very long replacement", changed=True)]
        with self.assertRaisesRegex(ValueError, "unfit replacement escaped"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])
        predictions[0]["gloss"] = "default zephyr"
        predictions[0]["emitted_gloss"] = "default zephyr"
        predictions[0]["changed"] = False
        validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])

    def test_nonfinite_scores_are_rejected(self):
        predictions = [row(scores={"zephyr-breeze": float("inf")})]
        with self.assertRaisesRegex(ValueError, "non-finite"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])

    def test_explicit_fallback_reason_is_preserved(self):
        predictions = [row(policy="top", status="no_senses", fallback_reason="no_lemma")]
        self.assertEqual(validate_predictions_v2(
            "weighted_lesk", "top", predictions,
            [source_row()])[0]["fallback_reason"], "no_lemma")
        predictions[0]["candidate_lemma"] = "zephyr"
        with self.assertRaisesRegex(ValueError, "candidate_lemma"):
            validate_predictions_v2("weighted_lesk", "top", predictions, [source_row()])
        predictions[0]["candidate_lemma"] = None

    def test_candidate_lemma_survives_missing_context_but_not_missing_lookup(self):
        predictions = [row(status="no_context", fallback_reason="no_context",
                           candidate_lemma="zephyr")]
        validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])
        predictions[0]["fallback_reason"] = "no_lemma"
        with self.assertRaisesRegex(ValueError, "candidate_lemma"):
            validate_predictions_v2("weighted_lesk", "confidence", predictions, [source_row()])


class ConfigTests(unittest.TestCase):
    def test_all_arms_share_config_and_identity(self):
        config = build_config("inv-v2", "weights-v2")
        self.assertEqual(tuple(config["policies"]), POLICIES)
        self.assertEqual(config["max_scores_per_page"], 12)
        self.assertEqual(config["max_hint_bytes"], 160)
        self.assertEqual(config["bm25"], DEFAULT_CONFIG["bm25"])
        self.assertEqual(config["inventory_id"], "inv-v2")
        self.assertEqual(config["weights_id"], "weights-v2")

    def test_source_hash_uses_v2_paths_not_frozen_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / "inventory.lua"
            weights = Path(directory) / "weights.lua"
            inventory.write_text("return {}", encoding="utf-8")
            weights.write_text("return {}", encoding="utf-8")
            hashes = source_hashes_v2(inventory, weights)
        self.assertIn("tools/wsd/dispatch_v2.lua", hashes)
        self.assertIn("tools/wsd/score_v2.lua", hashes)
        self.assertIn("lexiread.koplugin/lexiread/wsd/policy.lua", hashes)
        self.assertNotIn("tools/wsd/score.lua", hashes)
        self.assertNotIn("tools/wsd/tune.py", hashes)
        self.assertIn("lexiread.koplugin/lexiread/wsd/tokens.lua", hashes)

    def test_runtime_normalizer_hash_matches_lua_algorithm(self):
        self.assertEqual(len(runtime_normalizer_sha256()), 64)

    def test_canonical_normalizer_is_crlf_lf_equivalent(self):
        from tools.wsd.score_v2 import _canonical_source_sha256
        with tempfile.TemporaryDirectory() as directory:
            lf = Path(directory) / "lf.lua"
            crlf = Path(directory) / "crlf.lua"
            lf.write_bytes(b"line one\nline two\n")
            crlf.write_bytes(b"line one\r\nline two\r\n")
            self.assertEqual(_canonical_source_sha256(lf), _canonical_source_sha256(crlf))
            self.assertNotEqual(file_sha(lf), file_sha(crlf))

    def test_artifact_bytes_are_pinned_before_scoring(self):
        with tempfile.TemporaryDirectory() as directory:
            inventory = Path(directory) / "inventory.lua"
            weights = Path(directory) / "weights.lua"
            inventory.write_text("return {}", encoding="utf-8")
            weights.write_text("return {}", encoding="utf-8")
            pins = {"inventory_sha256": file_sha(inventory),
                    "weights_sha256": file_sha(weights)}
            self.assertTrue(pin_artifacts(inventory, weights, **pins))
            with self.assertRaisesRegex(ValueError, "mismatch"):
                pin_artifacts(inventory, weights, inventory_sha256="0" * 64,
                              weights_sha256=pins["weights_sha256"])

    def test_launched_runtime_must_match_source_identity(self):
        source = {"runtime": {"identity_sha256": "a" * 64}}
        with mock.patch("tools.wsd.score_v2.identity_v2.runtime_identity",
                        return_value={"identity_sha256": "b" * 64}):
            with self.assertRaisesRegex(ValueError, "does not match"):
                verify_launched_runtime("luajit", "runtime", source)
        with mock.patch("tools.wsd.score_v2.identity_v2.runtime_identity",
                        return_value={"identity_sha256": "a" * 64}), \
                mock.patch("tools.wsd.score_v2.identity_v2.validate_runtime") as validate:
            observed = verify_launched_runtime("luajit", "runtime", source)
        self.assertEqual(observed["identity_sha256"], "a" * 64)
        validate.assert_called_once_with(source["runtime"], observed)


SYNTHETIC_INVENTORY = r'''return {
    ["schema"] = __SCHEMA__,
    ["inventory_id"] = "synthetic-inventory-v2",
    ["normalizer_sha256"] = __NORMALIZER__,
    ["generation_source_sha256"] = __GENERATION__,
    ["aliases"] = { ["zephyrs"] = "zephyr", ["children"] = "child" },
    ["stopwords"] = { __STOPWORDS__ },
    ["entries"] = {
        ["zephyr"] = {
            { ["id"] = "zephyr-breeze", ["gloss"] = "a gentle breeze",
              ["signature"] = { "gentle", "breeze", "west", "wind" } },
            { ["id"] = "zephyr-west", ["gloss"] = "the west wind",
              ["signature"] = { "west", "wind" } },
        },
        ["tielemma"] = {
            { ["id"] = "tie-b", ["gloss"] = "beta gloss", ["signature"] = { "absent" } },
            { ["id"] = "tie-a", ["gloss"] = "alpha gloss", ["signature"] = { "absent" } },
        },
        ["child"] = {
            { ["id"] = "child-sense", ["gloss"] = "young person",
              ["signature"] = { "young" } },
        },
        ["longlemma"] = {
            { ["id"] = "long-a", ["gloss"] = __LONG_GLOSS__,
              ["signature"] = { "river" } },
            { ["id"] = "long-b", ["gloss"] = "short alternative",
              ["signature"] = { "money" } },
        },
        ["windowlemma"] = {
            { ["id"] = "window-near", ["gloss"] = "near gloss",
              ["signature"] = { "needle" } },
            { ["id"] = "window-far", ["gloss"] = "far gloss",
              ["signature"] = { "distant" } },
        },
    },
}
'''

SYNTHETIC_WEIGHTS = r'''return {
    ["schema"] = "lexiread-wsd-weights-v2",
    ["inventory_id"] = "synthetic-inventory-v2",
    ["weights_id"] = "synthetic-weights-v2",
    ["normalizer_sha256"] = __NORMALIZER__,
    ["generation_source_sha256"] = __GENERATION__,
    ["document_count"] = 1,
    ["fallback_weight"] = 1,
    ["values"] = { gentle = 1, breeze = 1, west = 1, wind = 1, river = 1,
                   money = 1, absent = 1, needle = 1, distant = 1 },
}
'''


def runtime_stopwords():
    source = (ROOT / "lexiread.koplugin/lexiread/lesk_data.lua").read_text(encoding="utf-8")
    marker = '["stopwords"] = {'
    start = source.index(marker) + len(marker)
    depth = 1
    index = start
    while depth:
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        index += 1
    values = []
    for token in source[start:index - 1].split(","):
        token = token.strip()
        if token:
            values.append(json.loads(token))
    return values


def synthetic_inventory_text(normalizer):
    stopwords = ", ".join(json.dumps(word, ensure_ascii=False) for word in runtime_stopwords())
    return (SYNTHETIC_INVENTORY
            .replace("__SCHEMA__", json.dumps("lexiread-lesk-runtime-v2"))
            .replace("__NORMALIZER__", json.dumps(normalizer))
            .replace("__GENERATION__", json.dumps(GENERATION_SOURCE))
            .replace("__STOPWORDS__", stopwords)
            .replace("__LONG_GLOSS__", json.dumps("a very long replacement gloss " * 8)))


def synthetic_weights_text(normalizer):
    return (SYNTHETIC_WEIGHTS
            .replace("__NORMALIZER__", json.dumps(normalizer))
            .replace("__GENERATION__", json.dumps(GENERATION_SOURCE)))


def make_runtime_files(directory):
    directory = Path(directory)
    normalizer = runtime_normalizer_sha256()
    inventory = directory / "lesk_data_v2.lua"
    weights = directory / "wsd_idf_v2.lua"
    inventory.write_text(synthetic_inventory_text(normalizer), encoding="utf-8")
    weights.write_text(synthetic_weights_text(normalizer), encoding="utf-8")
    return inventory, weights


def runtime_cases():
    sentence = "A zephyr carries a gentle breeze from the west wind"
    return [
        {"candidate_id": "clear", "page": 1, "baseline_ordinal": 1, "cap_eligible": True,
         "lemma": "zephyr", "surface": "zephyr", "sentence": sentence,
         "target_byte": sentence.index("zephyr") + 1, "baseline_gloss": "default zephyr",
         "locator": "p1", "fit_result": {"a gentle breeze": True}},
        {"candidate_id": "tie", "page": 1, "baseline_ordinal": 2, "cap_eligible": True,
         "lemma": "tielemma", "surface": "tielemma",
         "sentence": "A tielemma has no matching cues",
         "target_byte": 3, "baseline_gloss": "default tie", "locator": "p2",
         "fit_result": {"alpha gloss": True, "beta gloss": True}},
        {"candidate_id": "long", "page": 1, "baseline_ordinal": 3, "cap_eligible": True,
         "lemma": "longlemma", "surface": "longlemma",
         "sentence": "The longlemma sits by the river",
         "target_byte": 5, "baseline_gloss": "short default", "locator": "p3",
         "fit_result": {"short alternative": True}},
        {"candidate_id": "window", "page": 1, "baseline_ordinal": 4, "cap_eligible": True,
         "lemma": "windowlemma", "surface": "windowlemma",
         "sentence": "windowlemma needle filler distant", "target_byte": 1,
         "baseline_gloss": "default window", "locator": "p4", "window_tokens": 1,
         "fit_result": {"near gloss": True}},
        {"candidate_id": "plural-alias", "page": 1, "baseline_ordinal": 5, "cap_eligible": True,
         "lemma": "zephyrs", "surface": "Zephyrs", "sentence": "Zephyrs are gentle",
         "target_byte": 1, "baseline_gloss": "default zephyr",
         "locator": "p5", "fit_result": {"a gentle breeze": True}},
        {"candidate_id": "child-alias", "page": 1, "baseline_ordinal": 6, "cap_eligible": True,
         "lemma": "children", "surface": "children", "sentence": "The children are young",
         "target_byte": 5, "baseline_gloss": "default child",
         "locator": "p6", "fit_result": {"young person": True}},
        {"candidate_id": "lone-13", "page": 1, "baseline_ordinal": 13, "cap_eligible": False,
         "lemma": "zephyr", "surface": "zephyr", "sentence": sentence,
         "target_byte": sentence.index("zephyr") + 1, "baseline_gloss": "default zephyr",
         "locator": "p13", "fit_result": {"a gentle breeze": True}},
    ]


class PredictionSealingTests(unittest.TestCase):
    def setUp(self):
        self.runtime = identity_v2.runtime_identity()
        self.common = "1" * 64
        self.config = build_config(
            "synthetic-inventory-v2", "synthetic-weights-v2",
            methods=("weighted_lesk",), policies=("confidence",),
            fit_basis="explicit")
        self.rows = [row(policy="confidence", method="weighted_lesk")]
        self.sealed = seal_predictions(
            {"weighted_lesk": {"confidence": self.rows}}, self.config,
            methods=("weighted_lesk",), policies=("confidence",),
            runtime_identity=self.runtime,
            common_config_sha256=self.common,
            point_predictions={"p1": {"weighted_lesk": {"confidence": self.rows}}})

    def test_main_artifact_binds_identity_schema_runtime_and_content(self):
        artifact = self.sealed["weighted_lesk/confidence"]
        self.assertEqual(artifact["schema"], identity_v2.PREDICTION_SCHEMA)
        self.assertEqual(artifact["method"], "weighted_lesk")
        self.assertEqual(artifact["policy"], "confidence")
        self.assertEqual(artifact["runtime"]["identity_sha256"],
                         self.runtime["identity_sha256"])
        self.assertEqual(artifact["common_config_sha256"], self.common)
        self.assertEqual(artifact["content_sha256"],
                         identity_v2.prediction_content_sha256(artifact))
        identity_v2.validate_prediction(
            "weighted_lesk/confidence",
            {"common_config_sha256": self.common,
             "runtime_identity_sha256": self.runtime["identity_sha256"]},
            artifact)

    def test_point_artifact_has_hash_bound_point_id(self):
        artifact = self.sealed["weighted_lesk/confidence#p1"]
        self.assertEqual(artifact["point_id"], "p1")
        self.assertNotIn("risk_coverage_point", artifact)
        self.assertEqual(artifact["method"], "weighted_lesk")
        self.assertEqual(artifact["policy"], "confidence")
        self.assertEqual(artifact["content_sha256"],
                         identity_v2.prediction_content_sha256(artifact))
        self.assertNotEqual(artifact["content_sha256"],
                            self.sealed["weighted_lesk/confidence"]["content_sha256"])

    def test_sealed_file_round_trip_requires_raw_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            path = directory / "weighted.json"
            write_sealed_predictions(
                {"weighted_lesk/confidence": path},
                {"weighted_lesk/confidence": self.sealed["weighted_lesk/confidence"]})
            self.assertTrue(path.is_file())
            self.assertTrue(path.with_suffix(".json.sha256").is_file())
            identity_v2.validate_prediction(
                "weighted_lesk/confidence",
                {"common_config_sha256": self.common,
                 "content_sha256": self.sealed["weighted_lesk/confidence"]["content_sha256"]},
                path)
            path.with_suffix(".json.sha256").unlink()
            with self.assertRaisesRegex(ValueError, "sidecar|bound"):
                identity_v2.validate_prediction(
                    "weighted_lesk/confidence",
                    {"common_config_sha256": self.common}, path)


NATIVE_RUNNER = r"""
-- Synthetic native entry point for the v2 batch/native parity test.
local root = __ROOT__
package.path = root .. "/?.lua;" .. root .. "/lexiread.koplugin/?.lua;" .. package.path
local json = require("json")
local Adapter = dofile(root .. "/tools/wsd/native_adapter_v2.lua")
local input = assert(json.decode(io.read("*a")))
local function fit_oracle(row, text)
    if type(row.fit_result) == "table" then return row.fit_result[text] == true end
    return false
end
local function make_adapter(policy)
    return Adapter.create({
        inventory_path = input.inventory,
        weights_path = input.weights,
        inventory_id = input.inventory_id,
        weights_id = input.weights_id,
        inventory_sha256 = input.inventory_sha256,
        weights_sha256 = input.weights_sha256,
        method = "weighted_lesk",
        policy = policy,
        thresholds = { min_score = 0, min_margin = 0 },
        window_tokens = 10,
        fit_oracle = fit_oracle,
    })
end
local scope = { document = "synthetic-book", page = 1, layout = "synthetic-layout" }
for _, policy in ipairs({ "default", "confidence", "top" }) do
    local adapter = make_adapter(policy)
    local rows = adapter:score_page(input.cases, scope, {})
    for _, row in ipairs(rows) do row.policy = policy end
    io.write(json.encode({ policy = policy, rows = rows }), "\n")
end
"""


@unittest.skipUnless(HAS_PORTABLE_LUA or HAS_NATIVE_LUA, "Lua interpreter unavailable")
class ScoreAuthorizationTests(unittest.TestCase):
    def test_registered_points_require_unique_names(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            registered_points({"risk_coverage_points": [
                {"name": "p", "policy": "top"}, {"name": "p", "policy": "top"}]})

    def test_point_config_uses_registered_thresholds_only(self):
        base = {"thresholds": {"min_score": 0}, "methods": ["weighted_lesk"]}
        config = _point_dispatch_config(base, "strict", {
            "name": "strict", "policy": "confidence",
            "thresholds": {"min_score": 5, "min_margin": 2},
            "description": "not dispatched"})
        self.assertEqual(config["thresholds"],
                         {"min_score": 5, "min_margin": 2})
        self.assertNotIn("description", config)
        self.assertNotIn("predictions", config)
        self.assertEqual(config["point_id"], "strict")

    def test_point_config_rejects_every_non_threshold_key(self):
        for point in (
                {"name": "bad", "policy": "confidence", "abstain": True},
                {"name": "bad", "policy": "confidence",
                 "thresholds": {"max_scored_per_page": 3}},
                {"name": "bad", "policy": "confidence",
                 "thresholds": {"max_hint_bytes": 80}},
                {"name": "bad", "policy": "confidence",
                 "thresholds": {"unknown": 1}},
                {"name": "bad", "policy": "confidence", "unknown": 1}):
            with self.assertRaisesRegex(ValueError, "unsupported"):
                _point_dispatch_config({}, "bad", point)
        config = _point_dispatch_config({}, "strict", {
            "name": "strict", "policy": "confidence",
            "thresholds": {"min_score": 5, "min_margin": 2}})
        self.assertEqual(config["thresholds"],
                         {"min_score": 5, "min_margin": 2})

    def test_final_authorization_is_required_before_scoring(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = directory / "frozen.json"
            cases = directory / "cases.json"
            config.write_text("{}\n", encoding="utf-8")
            cases.write_text("{}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "score authorization support"):
                _verify_score_authorization_inputs(
                    object(), authorization=None, authorization_sha256=None,
                    authorization_config=config, source={}, source_observation={},
                    cases_path=cases, inventory="runtime.lua",
                    inventory_metadata="metadata.json",
                    phase1_final_index=None,
                    phase1_final_index_sha256=None)

    def test_frozen_config_supplies_dispatch_policy_and_thresholds(self):
        frozen = {"phase": 1, "split": "final", "inventory_id": "inv",
                  "weights_id": "weights", "inventory_sha256": "a" * 64,
                  "weights_sha256": "b" * 64, "methods": ["bm25"],
                  "policies": ["confidence", "top"],
                  "thresholds": {"min_score": 3}, "max_scores_per_page": 12}
        config = _dispatch_config_from_frozen(
            frozen, "inv", "weights", ("weighted_lesk",), ("top",))
        self.assertEqual(config["methods"], ["bm25"])
        self.assertEqual(config["policies"], ["confidence", "top"])
        self.assertEqual(config["thresholds"], {"min_score": 3})
        self.assertEqual(config["max_scores_per_page"], 12)
        for missing in ("methods", "policies", "weights_id"):
            changed = dict(frozen)
            del changed[missing]
            with self.assertRaisesRegex(ValueError, "Frozen config"):
                _dispatch_config_from_frozen(
                    changed, "inv", "weights", ("weighted_lesk",), ("top",))

    def test_source_observation_covers_python_execution_dependencies(self):
        required = {
            "tools/wsd/identity_v2.py", "tools/wsd/capture_index_identity.py",
            "tools/wsd/inventory_v2.py", "tools/wsd/annotate.py", "tools/lesk/sample.py",
            "tools/lesk/build_senses.py", "tools/lesk/review.py",
            "tools/wsd/inventory_guard.py", "tools/wsd/realized_split.py",
        }
        self.assertTrue(required.issubset(set(EXECUTED_SOURCE_PATHS)))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = directory / "frozen.json"
            cases = directory / "cases.json"
            config.write_text("{}\n", encoding="utf-8")
            cases.write_text("{}\n", encoding="utf-8")
            paths = [path for path in EXECUTED_SOURCE_PATHS
                     if path != "tools/wsd/capture_index_identity.py"]
            with self.assertRaisesRegex(ValueError, "does not cover"):
                _verify_score_authorization_inputs(
                    identity_v2, authorization={"a": 1},
                    authorization_sha256="a" * 64,
                    authorization_config=config, source={}, source_observation={
                        "repo": str(ROOT), "paths": paths},
                    cases_path=cases, inventory="runtime.lua",
                    inventory_metadata="metadata.json",
                    phase1_final_index=None,
                    phase1_final_index_sha256=None)

    def test_source_observation_must_match_executed_root_and_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            config = directory / "frozen.json"
            cases = directory / "cases.json"
            config.write_text("{}\n", encoding="utf-8")
            cases.write_text("{}\n", encoding="utf-8")
            with mock.patch(
                    "tools.wsd.score_v2.identity_v2.verify_score_authorization",
                    return_value={"common_config_sha256": "c" * 64,
                                  "config": {}, "cases": {}}) as verify:
                with self.assertRaisesRegex(ValueError, "does not match"):
                    _verify_score_authorization_inputs(
                        identity_v2, authorization={"a": 1},
                        authorization_sha256="a" * 64,
                        authorization_config=config, source={}, source_observation={
                            "repo": str(directory), "paths": list(EXECUTED_SOURCE_PATHS)},
                        cases_path=cases, inventory="runtime.lua",
                        inventory_metadata="metadata.json",
                        phase1_final_index=None,
                        phase1_final_index_sha256=None)
                with self.assertRaisesRegex(ValueError, "does not cover"):
                    _verify_score_authorization_inputs(
                        identity_v2, authorization={"a": 1},
                        authorization_sha256="a" * 64,
                        authorization_config=config, source={}, source_observation={
                            "repo": str(ROOT), "paths": []},
                        cases_path=cases, inventory="runtime.lua",
                        inventory_metadata="metadata.json",
                        phase1_final_index=None,
                        phase1_final_index_sha256=None)
                verify.assert_not_called()

    def test_points_require_a_single_registered_method_before_scoring(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            inventory, weights = directory / "inventory.lua", directory / "weights.lua"
            inventory.write_text("return {}\n", encoding="utf-8")
            weights.write_text("return {}\n", encoding="utf-8")
            for point, error in (
                    ({"name": "p", "policy": "confidence"}, "exactly one frozen method"),
                    ({"name": "p", "policy": "confidence", "method": "other"}, "not frozen"),
                    ({"name": "bad name", "policy": "confidence", "method": "bm25"}, "point ID")):
                with self.subTest(point=point), self.assertRaisesRegex(ValueError, error):
                    score_manifest(
                        {"split": "development", "cases": []}, inventory, weights, "luajit", "runtime",
                        methods=("bm25",), policies=("confidence",), inventory_id="inv", weights_id="weights",
                        inventory_sha256=file_sha(inventory), weights_sha256=file_sha(weights),
                        risk_coverage_points=[point])

    def test_final_score_manifest_requires_raw_cases_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            inventory = directory / "inventory.lua"
            weights = directory / "weights.lua"
            inventory.write_text("return {}\n", encoding="utf-8")
            weights.write_text("return {}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "raw cases file"):
                score_manifest(
                    {"split": "final", "cases": []}, inventory, weights,
                    "luajit", "runtime", inventory_id="inv", weights_id="weights",
                    inventory_metadata="metadata.json")


class LuaSharedDispatchTests(unittest.TestCase):
    """Explicitly named Lua test; not a silent substitute for native runtime."""

    def test_portable_lua_dispatch_suite(self):
        if not PORTABLE_LUA:
            self.skipTest("no portable Lua 5.1; run the KOReader runtime command separately")
        subprocess.run(
            [PORTABLE_LUA, str(ROOT / "tests/wsd_dispatch_v2.lua"), str(ROOT)],
            cwd=ROOT, check=True)

    @unittest.skipUnless(HAS_NATIVE_LUA, "KOReader runtime is required for batch/native end-to-end")
    def test_new_lemma_reaches_batch_and_native_identically(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            inventory, weights = make_runtime_files(directory)
            cases = runtime_cases()
            pins = {
                "inventory_sha256": file_sha(inventory),
                "weights_sha256": file_sha(weights),
                "normalizer_sha256": runtime_normalizer_sha256(),
                "generation_source_sha256": GENERATION_SOURCE,
                "signature_weights_sha256": file_sha(weights),
            }
            config = build_config(
                "synthetic-inventory-v2", "synthetic-weights-v2",
                methods=("weighted_lesk",),
                policies=("default", "confidence", "top"),
                inventory_sha256=pins["inventory_sha256"],
                weights_sha256=pins["weights_sha256"],
                normalizer_sha256=pins["normalizer_sha256"],
                generation_source_sha256=pins["generation_source_sha256"],
                signature_weights_sha256=pins["signature_weights_sha256"],
                window_tokens=10,
            )
            output = directory / "batch.json"
            subprocess.run(
                [str(LUAJIT), "-l", "setupkoenv", str(ROOT / "tools/wsd/score_v2.lua"),
                 str(ROOT), str(output), str(inventory), str(weights)],
                input=json.dumps({"cases": cases, "config": config}, allow_nan=False),
                text=True, encoding="utf-8", cwd=RUNTIME, check=True)
            batch = json.loads(output.read_text(encoding="utf-8"))["weighted_lesk"]

            native_script = directory / "native_run.lua"
            native_script.write_text(NATIVE_RUNNER.replace("__ROOT__", json.dumps(str(ROOT))),
                                     encoding="utf-8")
            native_input = {
                "inventory": str(inventory), "weights": str(weights),
                "inventory_id": "synthetic-inventory-v2",
                "weights_id": "synthetic-weights-v2",
                "inventory_sha256": pins["inventory_sha256"],
                "weights_sha256": pins["weights_sha256"],
                "cases": cases,
            }
            completed = subprocess.run(
                [str(LUAJIT), "-l", "setupkoenv", str(native_script)],
                input=json.dumps(native_input, allow_nan=False),
                text=True, encoding="utf-8", cwd=RUNTIME, check=True,
                capture_output=True)
            native = {}
            for line in completed.stdout.splitlines():
                line = line.strip()
                if line.startswith("{"):
                    payload = json.loads(line)
                    native[payload["policy"]] = payload["rows"]

            for policy in ("default", "confidence", "top"):
                batch_rows = batch[policy]
                native_rows = native[policy]
                expected_order = ["clear", "tie", "long", "window", "plural-alias",
                                  "child-alias", "lone-13"]
                self.assertEqual([row["candidate_id"] for row in batch_rows], expected_order)
                self.assertEqual([row["candidate_id"] for row in native_rows], expected_order)
                expected_by_id = {row["candidate_id"]: row for row in batch_rows}
                for actual in native_rows:
                    expected = expected_by_id[actual["candidate_id"]]
                    self.assertEqual(actual["emitted_gloss"], expected["emitted_gloss"],
                                     f"{policy}/{actual['candidate_id']} emitted gloss")
                    self.assertEqual(actual["fallback_reason"] or "",
                                     expected["fallback_reason"] or "",
                                     f"{policy}/{actual['candidate_id']} fallback")
                    self.assertEqual(actual.get("sense_id"), expected.get("sense_id"),
                                     f"{policy}/{actual['candidate_id']} sense")
                    self.assertEqual(actual["baseline_ordinal"], expected["baseline_ordinal"])
                    self.assertEqual(actual["unsupported_tokens"],
                                     expected["unsupported_tokens"])
                    self.assertEqual(actual.get("candidate_lemma"),
                                     expected.get("candidate_lemma"))
                if policy == "default":
                    self.assertEqual(batch_rows[0]["gloss"], "default zephyr")
                else:
                    self.assertEqual(batch_rows[0]["gloss"], "a gentle breeze")
                    self.assertTrue(batch_rows[0]["fit_evidence"])
                by_id = {row["candidate_id"]: row for row in batch_rows}
                self.assertEqual(by_id["lone-13"]["fallback_reason"], "overflow")
                self.assertEqual(by_id["lone-13"]["emitted_gloss"], "default zephyr")
                self.assertIsNone(by_id["lone-13"].get("candidate_lemma"))
                self.assertEqual(by_id["plural-alias"].get("candidate_lemma"), "zephyr")
                self.assertEqual(by_id["child-alias"].get("candidate_lemma"), "child")
                self.assertEqual(by_id["long"]["fallback_reason"],
                                 "baseline" if policy == "default" else "fit")
                self.assertEqual(by_id["long"]["emitted_gloss"], "short default")
            self.assertEqual(batch["top"][1]["sense_id"], "tie-a")
            self.assertEqual(batch["top"][1]["emitted_gloss"], "alpha gloss")
            self.assertEqual(batch["confidence"][1]["fallback_reason"], "weak_signal")
            batch_by_id = {row["candidate_id"]: row for row in batch["confidence"]}
            native_by_id = {row["candidate_id"]: row for row in native["confidence"]}
            self.assertEqual(batch_by_id["window"]["sense_id"], "window-near")
            self.assertEqual(native_by_id["window"]["sense_id"], "window-near")


if __name__ == "__main__":
    unittest.main()