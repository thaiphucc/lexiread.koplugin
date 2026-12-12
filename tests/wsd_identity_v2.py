import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.identity_v2 import (
    CAPTURE_INDEX_SCHEMA,
    FREEZE_RECEIPT_SCHEMA,
    PREDICTION_SCHEMA,
    SCHEMA,
    canonical_bytes,
    frozen_config_sha256,
    main,
    frozen_coverage_minimum,
    prediction_content_sha256,
    runtime_identity,
    seal_freeze_receipt,
    seal_prediction,
    seal_score_authorization,
    source_identity,
    validate_freeze_receipt,
    validate_prediction,
    validate_runtime,
    verify_freeze_receipt_envelope,
    verify_freeze_receipt_bindings,
    write_identity,
    verify_coverage_bindings,
    verify_score_authorization,
    write_new,
    write_prediction,
)
from tools.wsd.coverage_v2 import main as coverage_main
from tools.wsd.coverage_v2 import measure_coverage, measure_verified_coverage
from tools.wsd.inventory_v2 import _digest, inventory_sha256, write_inventory_bundle
from tools.wsd.capture_index_identity import capture_index_digest as study_capture_index_digest
from tools.wsd.study_v2 import (
    build_capture_index,
    capture_identity_sha256,
    content_sha256 as study_content_sha256,
    source_identity_sha256,
)
from tools.wsd.study_v2 import passage_fingerprints

GIT = shutil.which("git")


def git(repo, *args):
    return subprocess.run([GIT, "-C", str(repo), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def make_repo(directory, files, name="repo"):
    repo = Path(directory) / name
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    for filename, content in files.items():
        path = repo / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return repo


def commit_all(repo, message="fixture"):
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=Ergo", "-c", "user.email=ergo@localhost",
        "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD").decode("ascii").strip()


def fake_executable(directory, name, version_line):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = directory / f"{name}.bat"
        path.write_bytes(("@echo off\r\necho " + version_line + "\r\n").encode("ascii"))
    else:
        path = directory / name
        path.write_text("#!/bin/sh\necho '" + version_line + "'\n", encoding="utf-8")
        path.chmod(0o755)
    return path


def runtime_fixture(directory):
    runtime = Path(directory) / "koreader"
    luajit = fake_executable(runtime, "luajit", "LuaJIT 2.1-test")
    (runtime / "git-rev").write_text("v2025.10-test\n", encoding="ascii")
    return runtime_identity({"luajit": luajit, "koreader": runtime})


def source_fixture(directory, *, runtime=None, source_name="lesk.lua", name="repo"):
    repo = make_repo(directory, {source_name: b"local x = 1\nprint(x)\n"}, name=name)
    commit = commit_all(repo)
    runtime = runtime or runtime_fixture(Path(directory) / "runtime")
    return repo, commit, source_identity(repo, commit, [source_name], runtime=runtime)


def prediction(method="bm25", common="11" * 32, gloss="financial institution",
               runtime=None, policy=None, config=None):
    return seal_prediction(
        method,
        [{"candidate_id": "book:bank:1", "gloss": gloss, "policy": policy}],
        config=config if config is not None else {"method": method.split("/")[0],
                                                "window_tokens": 10},
        common_config_sha256=common,
        runtime_identity=runtime)


def capture_index(*, config, occurrence="phase1:occ:1", passage="Phase one final passage.",
                  capture_sha=None, final_row=None, complete=True, phase=1):
    capture_sha = capture_sha or hashlib.sha256(b"phase1-final-capture").hexdigest()
    fingerprints = passage_fingerprints(passage)
    exact = fingerprints["exact"]
    normalized = fingerprints["normalized"]
    row = final_row or {
        "row_key": "0:occ",
        "occurrence_id": occurrence,
        "capture_role": "final",
        "capture_phase": phase,
        "capture_sha256": capture_sha,
        "exact_all": [exact],
        "normalized_all": [normalized],
    }
    captures = [{"index": 0, "path": "phase1-final.json", "sha256": capture_sha,
                 "role": "final", "phase": phase, "status": "pass", "row_count": 1}]
    config_sha = study_content_sha256(config)
    index = {
        "schema": CAPTURE_INDEX_SCHEMA,
        "config_sha256": config_sha,
        "captures": captures,
        "rows": [row],
        "rows_by_key": {row["row_key"]: row},
        "by_occurrence": {occurrence: [row["row_key"]]},
        "by_exact": {exact: [row["row_key"]]},
        "by_normalized": {normalized: [row["row_key"]]},
        "required": ["final"],
        "missing_required": [] if complete else ["final"],
        "complete": complete,
    }
    index["index_sha256"] = study_capture_index_digest(index)
    return index


def case(identifier="dev:1", *, text="Development passage.", **overrides):
    value = {
        "case_id": identifier,
        "occurrence_id": identifier,
        "candidate_id": identifier,
        "book": "synthetic-book",
        "lemma": "bank",
        "surface": "bank",
        "sentence": text,
        "native": {"sentence": text},
        "baseline_gloss": "financial institution",
        "baseline_ordinal": 1,
    }
    value.update(overrides)
    return value


class SourceIdentityTests(unittest.TestCase):
    def test_canonical_source_preserves_all_bytes_except_crlf(self):
        raw = b"\xef\xbb\xbflocal x = 1 \r\nprint(x)\r\n"
        self.assertEqual(canonical_bytes(raw), b"\xef\xbb\xbflocal x = 1 \nprint(x)\n")
        self.assertEqual(canonical_bytes(b"a\r\nb"), b"a\nb")
        self.assertEqual(canonical_bytes(b"a\rb"), b"a\rb")
        self.assertNotEqual(canonical_bytes(raw), canonical_bytes(raw.replace(b"print", b"prnt")))

    def test_lf_and_crlf_checkouts_have_identical_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, lf = source_fixture(directory)
            (repo / "lesk.lua").write_bytes(b"local x = 1\r\nprint(x)\r\n")
            crlf = source_identity(repo, commit, ["lesk.lua"],
                                   runtime=runtime_fixture(Path(directory) / "runtime"))
            self.assertEqual(lf["commit"], crlf["commit"])
            self.assertEqual(lf["tree"], crlf["tree"])
            self.assertEqual(lf["source_sha256"], crlf["source_sha256"])
            self.assertEqual(lf["sources"], crlf["sources"])
            self.assertTrue(crlf["sources"]["lesk.lua"]["commit_verified"])

    def test_changed_source_with_unchanged_commit_label_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, _ = source_fixture(directory)
            (repo / "lesk.lua").write_bytes(b"return 2\n")
            with self.assertRaisesRegex(ValueError, "differs from commit"):
                source_identity(repo, commit, ["lesk.lua"])

    def test_source_missing_from_named_commit_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, _ = source_fixture(directory)
            (repo / "new.lua").write_bytes(b"return 3\n")
            with self.assertRaisesRegex(ValueError, "not tracked"):
                source_identity(repo, commit, ["new.lua"])

    def test_declared_source_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, _ = source_fixture(directory)
            with self.assertRaisesRegex(ValueError, "declared"):
                source_identity(repo, commit, {"lesk.lua": "0" * 64})

    def test_data_model_prompt_and_runtime_provenance_are_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = make_repo(directory, {"lesk.lua": b"return 1\n", "lexicon.lua": b"return {}\n"})
            commit = commit_all(repo)
            for name in ("input.json", "split.json", "labels.json"):
                (repo / name).write_bytes(b'{"synthetic": true}\n')
            (repo / "LICENSE").write_text("License text\n", encoding="utf-8")
            (repo / "prompt.txt").write_text("Choose a gloss.\n", encoding="utf-8")
            runtime_dir = Path(directory) / "koreader"
            luajit = fake_executable(runtime_dir, "luajit", "LuaJIT 2.1-test")
            (runtime_dir / "git-rev").write_text("v2025.10-test\n", encoding="ascii")
            emulator = fake_executable(Path(directory) / "emu", "qemu",
                                       "QEMU emulator version 9.0-test")
            manifest = source_identity(
                repo, commit, ["lesk.lua"], lexical=["lexicon.lua"], licenses=["LICENSE"],
                inputs=["input.json"], splits=["split.json"], labels=["labels.json"],
                models=[{"id": "k3.1-pro", "provider": "bioturing"}],
                prompts=[{"id": "teacher-v1", "path": "prompt.txt"}],
                runtime={"luajit": luajit, "koreader": runtime_dir, "emulator": emulator})
            self.assertEqual(manifest["lexical_source_sha256"]["lexicon.lua"],
                             hashlib.sha256(b"return {}\n").hexdigest())
            self.assertEqual(manifest["input_sha256"]["input.json"],
                             hashlib.sha256(b'{"synthetic": true}\n').hexdigest())
            self.assertEqual(manifest["split_sha256"]["split.json"],
                             hashlib.sha256(b'{"synthetic": true}\n').hexdigest())
            self.assertEqual(manifest["label_sha256"]["labels.json"],
                             hashlib.sha256(b'{"synthetic": true}\n').hexdigest())
            self.assertEqual(manifest["model"]["identities"],
                             [{"id": "k3.1-pro", "provider": "bioturing"}])
            self.assertEqual(manifest["model"]["verification"], "declared_metadata_only")
            self.assertEqual(manifest["prompt"]["identities"][0]["id"], "teacher-v1")
            self.assertIn("LuaJIT 2.1-test", manifest["runtime"]["luajit"]["version"])
            self.assertEqual(manifest["runtime"]["koreader"]["git_rev"], "v2025.10-test")
            self.assertIn("QEMU", manifest["runtime"]["emulator"]["version"])

    def test_runtime_mismatch_and_forged_fingerprint_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory) / "koreader"
            luajit = fake_executable(runtime, "luajit", "LuaJIT 2.1-test")
            observed = runtime_identity({"luajit": luajit})
            with self.assertRaisesRegex(ValueError, "runtime identity mismatch"):
                validate_runtime({"luajit": {"version": "LuaJIT 2.0-other"}}, observed)
            forged = copy.deepcopy(observed)
            forged["luajit"]["version"] = "LuaJIT 9.9-forged"
            with self.assertRaisesRegex(ValueError, "digest"):
                validate_runtime({"identity_sha256": observed["identity_sha256"]}, forged)
            missing = copy.deepcopy(observed)
            del missing["identity_sha256"]
            with self.assertRaisesRegex(ValueError, "identity_sha256"):
                validate_runtime({}, missing)

    def test_private_input_is_git_independent_and_raw_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, _ = source_fixture(directory)
            (repo / "input.json").write_bytes(b'{"cases": []}\n')
            digest = hashlib.sha256(b'{"cases": []}\n').hexdigest()
            manifest = source_identity(repo, commit, {
                "source": ["lesk.lua"], "input": {"input.json": digest}})
            self.assertEqual(manifest["input_sha256"]["input.json"], digest)
            self.assertFalse(manifest["input"]["files"]["input.json"]["commit_verified"])
            (repo / "input.json").write_bytes(b'{"cases": []}\r\n')
            with self.assertRaisesRegex(ValueError, "declared"):
                source_identity(repo, commit, {
                    "source": ["lesk.lua"], "input": {"input.json": digest}})

    def test_untracked_lexical_input_is_valid_with_raw_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, _ = source_fixture(directory)
            path = repo / ".lexiread-local/oewn.json"
            path.parent.mkdir()
            path.write_bytes(b'{"senses": ["private"]}\n')
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            manifest = source_identity(repo, commit, {
                "source": ["lesk.lua"],
                "lexical": {".lexiread-local/oewn.json": digest}})
            self.assertFalse(
                manifest["lexical"]["files"][".lexiread-local/oewn.json"]["commit_verified"])
            with self.assertRaisesRegex(ValueError, "declared"):
                source_identity(repo, commit, {
                    "source": ["lesk.lua"],
                    "lexical": {".lexiread-local/oewn.json": "0" * 64}})

    def test_lexical_raw_bytes_are_not_canonicalized(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, _ = source_fixture(directory)
            (repo / "lexicon.lua").write_bytes(b"return {}\n")
            digest = hashlib.sha256(b"return {}\n").hexdigest()
            (repo / "lexicon.lua").write_bytes(b"return {}\r\n")
            with self.assertRaisesRegex(ValueError, "declared"):
                source_identity(repo, commit, {
                    "source": ["lesk.lua"], "lexical": {"lexicon.lua": digest}})

    def test_empty_and_conflicting_raw_pin_aliases_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            repo, commit, _ = source_fixture(directory)
            (repo / "input.json").write_bytes(b'{"cases": []}\n')
            digest = hashlib.sha256(b'{"cases": []}\n').hexdigest()
            with self.assertRaisesRegex(ValueError, "lowercase SHA-256"):
                source_identity(repo, commit, {
                    "source": ["lesk.lua"], "input": {"input.json": {"sha256": ""}}})
            with self.assertRaisesRegex(ValueError, "Conflicting SHA-256 aliases"):
                source_identity(repo, commit, {
                    "source": ["lesk.lua"],
                    "input": {"input.json": {"sha256": digest, "hash": "0" * 64}}})

    def test_git_replacement_objects_cannot_substitute_source_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = make_repo(directory, {"lesk.lua": b"return 1\n"})
            original = commit_all(repo)
            (repo / "lesk.lua").write_bytes(b"return 2\n")
            replacement = commit_all(repo, "replacement")
            git(repo, "replace", "-f", original, replacement)
            with self.assertRaisesRegex(ValueError, "differs from commit"):
                source_identity(repo, original, ["lesk.lua"])

    def test_source_identity_digest_is_self_consistent(self):
        with tempfile.TemporaryDirectory() as directory:
            _, _, manifest = source_fixture(directory)
            self.assertEqual(manifest["schema"], SCHEMA)
            self.assertEqual(len(manifest["identity_sha256"]), 64)
            tampered = copy.deepcopy(manifest)
            tampered["source_sha256"]["lesk.lua"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "(?i)source identity"):
                seal_freeze_receipt(
                    custodian={"id": "custodian"}, config={"synthetic": True},
                    source=tampered, predictions={},
                    phase="phase1", split="development", cases=[])


class PredictionValidationTests(unittest.TestCase):
    def test_valid_prediction_round_trip(self):
        artifact = prediction()
        self.assertIsNone(validate_prediction("bm25", "11" * 32, artifact))

    def test_wrong_method_fails(self):
        artifact = prediction(method="tfidf_cosine")
        with self.assertRaisesRegex(ValueError, "method"):
            validate_prediction("bm25", "11" * 32, artifact)

    def test_method_policy_key_is_exact(self):
        artifact = seal_prediction(
            "bm25/top_score", [], config={"method": "bm25"}, common_config_sha256="c" * 64)
        self.assertEqual(artifact["method"], "bm25")
        self.assertEqual(artifact["policy"], "top_score")
        validate_prediction("bm25/top_score", "c" * 64, artifact)
        with self.assertRaisesRegex(ValueError, "policy"):
            validate_prediction("bm25/confidence", "c" * 64, artifact)

    def test_point_id_is_bound_to_the_method_policy_key(self):
        artifact = seal_prediction(
            "bm25/confidence#strict", [], config={"method": "bm25"}, common_config_sha256="c" * 64)
        self.assertEqual(artifact["point_id"], "strict")
        validate_prediction("bm25/confidence#strict", "c" * 64, artifact)
        with self.assertRaisesRegex(ValueError, "point"):
            validate_prediction("bm25/confidence#other", "c" * 64, artifact)
        with self.assertRaisesRegex(ValueError, "point"):
            validate_prediction("bm25/confidence", "c" * 64, artifact)

    def test_invalid_point_keys_fail_before_sealing(self):
        for key in ("bm25#strict", "bm25/confidence#", "bm25/confidence#not valid",
                    "bm25/confidence#one#two"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "point"):
                seal_prediction(key, [], config={}, common_config_sha256="c" * 64)

    def test_swapped_method_files_with_shared_config_hash_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "bm25.json"
            second = Path(directory) / "tfidf_cosine.json"
            write_prediction(first, prediction("bm25"))
            write_prediction(second, prediction("tfidf_cosine"))
            first_bytes = first.read_bytes()
            first.write_bytes(second.read_bytes())
            second.write_bytes(first_bytes)
            first_sidecar = first.with_suffix(first.suffix + ".sha256").read_bytes()
            second_sidecar = second.with_suffix(second.suffix + ".sha256").read_bytes()
            first.with_suffix(first.suffix + ".sha256").write_bytes(second_sidecar)
            second.with_suffix(second.suffix + ".sha256").write_bytes(first_sidecar)
            with self.assertRaisesRegex(ValueError, "method"):
                validate_prediction("bm25", "11" * 32, first)

    def test_altered_bytes_fail_content_hash(self):
        artifact = prediction()
        artifact["results"][0]["gloss"] = "river bank"
        with self.assertRaisesRegex(ValueError, "content"):
            validate_prediction("bm25", "11" * 32, artifact)

    def test_altered_file_bytes_fail_sidecar_or_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bm25.json"
            write_prediction(path, prediction())
            path.write_bytes(path.read_bytes().replace(b"financial institution", b"river bank"))
            with self.assertRaisesRegex(ValueError, "bytes|content"):
                validate_prediction("bm25", "11" * 32, path)

    def test_resealed_content_is_rejected_by_expected_content_hash(self):
        original = prediction()
        altered = prediction(gloss="river bank")
        with self.assertRaisesRegex(ValueError, "content"):
            validate_prediction("bm25", {"common_config_sha256": "11" * 32,
                                         "content_sha256": original["content_sha256"]}, altered)

    def test_common_config_hash_mismatch_fails(self):
        artifact = prediction()
        with self.assertRaisesRegex(ValueError, "common config"):
            validate_prediction("bm25", "22" * 32, artifact)
        artifact["common_config_sha256"] = "22" * 32
        artifact["content_sha256"] = prediction_content_sha256(artifact)
        with self.assertRaisesRegex(ValueError, "common config"):
            validate_prediction("bm25", "11" * 32, artifact)

    def test_empty_and_conflicting_raw_digest_aliases_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bm25.json"
            write_prediction(path, prediction())
            with self.assertRaisesRegex(ValueError, "raw artifact SHA-256"):
                validate_prediction("bm25", {"config_sha256": "11" * 32,
                                             "raw_sha256": ""}, path)
            with self.assertRaisesRegex(ValueError, "Conflicting raw artifact"):
                validate_prediction("bm25", {"raw_sha256": "ab" * 32,
                                             "artifact_sha256": "cd" * 32}, path)

    def test_prediction_sha256_alias_is_enforced(self):
        original = prediction()
        other = prediction(gloss="river bank")
        expected = {"prediction_sha256": original["content_sha256"]}
        validate_prediction("bm25", expected, original)
        with self.assertRaisesRegex(ValueError, "content"):
            validate_prediction("bm25", expected, other)

    def test_raw_pin_requires_file_and_binds_same_bytes(self):
        artifact = prediction()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bm25.json"
            write_prediction(path, artifact)
            raw = hashlib.sha256(path.read_bytes()).hexdigest()
            validate_prediction("bm25", {"raw_sha256": raw}, path)
            with self.assertRaisesRegex(ValueError, "requires file"):
                validate_prediction("bm25", {"raw_sha256": raw}, artifact)
            altered = copy.deepcopy(artifact)
            altered["results"] = []
            altered["content_sha256"] = prediction_content_sha256(altered)
            path.write_text(json.dumps(altered), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "bytes"):
                validate_prediction("bm25", {"raw_sha256": raw}, path)

    def test_runtime_pin_is_enforced_when_supplied(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = runtime_fixture(directory)
            artifact = prediction(runtime=runtime)
            validate_prediction("bm25", {"common_config_sha256": "11" * 32,
                                         "runtime": runtime}, artifact)
            other = runtime_identity()
            with self.assertRaisesRegex(ValueError, "runtime"):
                validate_prediction("bm25", {"common_config_sha256": "11" * 32,
                                             "runtime": other}, artifact)


class RealCaptureIndexIntegrationTests(unittest.TestCase):
    def test_real_build_capture_index_seals_and_verifies_phase2_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = runtime_fixture(root / "runtime")
            repo, commit, source = source_fixture(
                root, runtime=runtime, name="integration-repo")
            (repo / "input.json").write_bytes(b'{"synthetic": true}\n')
            source = source_identity(
                repo, commit, ["lesk.lua"],
                inputs={"input.json": hashlib.sha256(b'{"synthetic": true}\n').hexdigest()},
                runtime=runtime)
            config = {
                "schema": "lexiread-wsd-study-config-v2",
                "approved": True,
                "approved_by": "owner",
                "approved_at": "2026-12-10",
                "phase": 1,
                "seed": "integration-seed",
                "sources": {
                    "alpha": {"sha256": "a" * 64, "rights": "public domain",
                              "author": "Author A"},
                    "beta": {"sha256": "b" * 64, "rights": "public domain",
                             "author": "Author B"},
                },
                "sampling": {"mode": "census"},
                "splits": {"targets": {"development": 1, "validation": 0, "final": 1},
                           "assignments": {"Author A": "development",
                                           "Author B": "final"},
                           "require_independent_final": True},
                "captures": [],
            }
            phase1 = copy.deepcopy(config)
            phase1_source = source_identity_sha256(phase1)
            phase1_config = capture_identity_sha256(phase1)
            passage = "Phase one final passage."
            fingerprints = passage_fingerprints(passage)
            row = {
                "candidate_id": "alpha:1:1:bank", "book": "alpha",
                "author": "Author A", "lemma": "bank", "surface": "bank",
                "page": 1, "page_ordinal": 1, "baseline_ordinal": 1,
                "baseline_gloss": "financial institution", "target_byte": 1,
                "locator": "/body/p[1]/text().1", "offline_excerpt": passage,
                "context": passage,
            }
            payload = {
                "schema": "lexiread-wsd-capture-v2", "status": "pass",
                "book": "alpha", "author": "Author A", "complete": True,
                "capture_mode": "capture", "phase": 1, "role": "final",
                "cases": [row], "pages": [{"page": 1, "painted": 1}],
                "census": {"complete": True, "page_count": 1,
                           "painted_total": 1, "pages": {"1": 1}},
                "final_page_count": 1,
                "config_sha256": phase1_config,
                "source_sha256": phase1_source,
            }
            capture_path = root / "phase1-final.json"
            capture_path.write_text(json.dumps(payload), encoding="utf-8")
            capture_sha = hashlib.sha256(capture_path.read_bytes()).hexdigest()
            capture_path.with_suffix(".json.sha256").write_text(
                capture_sha + "\n", encoding="ascii")
            spec = {
                "path": str(capture_path), "sha256": capture_sha,
                "payload_sha256": study_content_sha256(payload),
                "role": "final", "phase": 1, "book": "alpha", "required": True,
                "schema": "lexiread-wsd-capture-v2",
                "config_sha256": phase1_config,
                "source_sha256": phase1_source,
            }
            config["captures"] = [spec]
            config["capture_identities"] = {
                "1": {"config": phase1, "source_sha256": phase1_source}}
            index = build_capture_index(
                [spec], required_roles=("final",), study_config=config,
                base_dir=root)
            self.assertEqual(index["index_sha256"],
                             study_capture_index_digest(index))
            self.assertNotIn("passages", index["rows"][0])
            self.assertNotIn(passage, json.dumps(index))
            phase1_pin = index["index_sha256"]
            config["phase"] = 2
            config["seed"] = "phase-two-seed"
            config["coverage_minimum"] = 2000
            common = frozen_config_sha256(config)
            artifact = seal_prediction(
                "bm25/top_score",
                [{"candidate_id": "dev:1", "gloss": "financial institution"}],
                config={"method": "bm25", "policy": "top_score"},
                common_config_sha256=common,
                runtime_identity=runtime)
            cases = {"cases": [case()]}
            receipt = seal_freeze_receipt(
                custodian={"id": "tuning-custodian"},
                config=config, source=source,
                predictions={"bm25/top_score": artifact},
                phase="phase2", split="final", cases=cases,
                scorer={"id": "bm25", "version": "v2"},
                inventory={"id": "inventory-v2"},
                subset={"id": "subset-v2"},
                policy={"name": "top_score"},
                final_custodian={"id": "final-custodian", "independent": True},
                phase1_final_index=index,
                phase1_final_index_sha256=phase1_pin)
            self.assertEqual(receipt["phase1_final_index_sha256"], phase1_pin)
            self.assertNotIn(passage, json.dumps(receipt))
            verification = verify_freeze_receipt_bindings(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
                config=config, source=source,
                predictions={"bm25/top_score": artifact}, cases=cases,
                phase1_final_index=index,
                phase1_final_index_sha256=phase1_pin)
            self.assertTrue(verification)


class FreezeReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = runtime_fixture(self.root / "runtime")
        self.repo, self.commit, self.source = source_fixture(
            self.root, runtime=self.runtime, name="source-repo")
        self.config = {"synthetic": True, "policy": "top_score", "window_tokens": 10,
                       "coverage_minimum": 2000}
        (self.root / "source-repo" / "input.json").write_bytes(b'{"synthetic": true}\n')
        self.input_pin = hashlib.sha256(b'{"synthetic": true}\n').hexdigest()
        self.source = source_identity(
            self.repo, self.commit, ["lesk.lua"],
            inputs={"input.json": self.input_pin}, runtime=self.runtime)
        self.cases = {"cases": [case()]}
        self.common = frozen_config_sha256(self.config)
        self.artifact = seal_prediction(
            "bm25/top_score", [{"candidate_id": "dev:1", "gloss": "financial institution"}],
            config={"method": "bm25", "policy": "top_score"},
            common_config_sha256=self.common, runtime_identity=self.runtime)
        self.predictions = {"bm25/top_score": self.artifact}
        self.index = capture_index(config=self.config)
        self.index_pin = self.index["index_sha256"]

    def seal(self, **overrides):
        arguments = {
            "custodian": {"id": "tuning-custodian"},
            "config": self.config,
            "source": self.source,
            "predictions": self.predictions,
            "phase": "phase2",
            "split": "final",
            "cases": self.cases,
            "scorer": {"id": "bm25", "version": "v2"},
            "inventory": {"id": "inventory-v2"},
            "subset": {"id": "subset-v2"},
            "policy": {"name": "top_score"},
            "final_custodian": {"id": "final-custodian", "independent": True},
            "phase1_final_index": self.index,
            "phase1_final_index_sha256": self.index_pin,
        }
        arguments.update(overrides)
        return seal_freeze_receipt(**arguments)

    def test_score_authorization_precedes_predictions_and_rechecks_sources(self):
        source, _, observation, input_path, _ = self.observed_source_and_receipt()
        private = self.root / "authorization-private"
        private.mkdir()
        runtime_path, metadata_path = self.root / "authorization.lua", private / "inventory.json"
        inventory = {"schema": "lexiread-lesk-runtime-v2", "entries": {}, "aliases": {},
                     "omitted_senses": []}
        inventory["inventory_id"] = _digest(inventory)
        config_path, cases_path = self.root / "frozen-config.json", self.root / "final-cases.json"
        score_config = dict(self.config, phase=2, inventory_id=inventory["inventory_id"],
                            inventory_sha256=inventory_sha256(inventory))
        score_cases = dict(self.cases, phase=2, split="final")
        config_path.write_text(json.dumps(score_config), encoding="utf-8")
        cases_path.write_text(json.dumps(score_cases), encoding="utf-8")
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            write_inventory_bundle(runtime_path, metadata_path, inventory)
            arguments = {
                "config": config_path, "source": source, "source_observation": observation,
                "cases": cases_path, "inventory_bundle": (runtime_path, metadata_path),
                "phase1_final_index": self.index, "phase1_final_index_sha256": self.index_pin,
            }
            authorization = seal_score_authorization(
                custodian={"id": "tuning"}, final_custodian={"id": "final", "independent": True},
                phase="phase2", split="final", **arguments)
            self.assertNotIn("predictions", authorization)
            pin = authorization["authorization_sha256"]
            verified = verify_score_authorization(pin, authorization, **arguments)
            self.assertEqual(verified["common_config_sha256"], frozen_config_sha256(score_config))
            self.assertEqual(verified["cases"], score_cases)
            self.assertEqual(verified["config"], score_config)
            other = {"schema": "lexiread-lesk-runtime-v2", "entries": {"bank": [{"id": "x"}]},
                     "aliases": {}, "omitted_senses": []}
            other["inventory_id"] = _digest(other)
            other_runtime, other_metadata = self.root / "other.lua", private / "other.json"
            write_inventory_bundle(other_runtime, other_metadata, other)
            with self.assertRaisesRegex(ValueError, "inventory_id"):
                seal_score_authorization(
                    custodian={"id": "tuning"}, final_custodian={"id": "final", "independent": True},
                    phase="phase2", split="final",
                    **dict(arguments, inventory_bundle=(other_runtime, other_metadata)))
            unavailable = source_identity(
                self.repo, self.commit, ["lesk.lua"], inputs={"input.json": self.input_pin})
            no_runtime = {"repo": self.repo, "commit": self.commit, "paths": ["lesk.lua"],
                          "inputs": {"input.json": self.input_pin}}
            with self.assertRaisesRegex(ValueError, "available luajit"):
                seal_score_authorization(
                    custodian={"id": "tuning"}, final_custodian={"id": "final", "independent": True},
                    phase="phase2", split="final",
                    **dict(arguments, source=unavailable, source_observation=no_runtime))
            cases_path.write_text(json.dumps(score_cases, indent=2), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cases_raw_sha256"):
                verify_score_authorization(pin, authorization, **arguments)
            cases_path.write_text(json.dumps(score_cases), encoding="utf-8")
            config_path.write_text(json.dumps(score_config, indent=2), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "config_raw_sha256"):
                verify_score_authorization(pin, authorization, **arguments)
            config_path.write_text(json.dumps(score_config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "phase"):
                seal_score_authorization(
                    custodian={"id": "tuning"}, final_custodian={"id": "final", "independent": True},
                    phase="phase1", split="final", **arguments)
            config_path.write_text(json.dumps(dict(score_config, phase=True)), encoding="utf-8")
            cases_path.write_text(json.dumps(dict(score_cases, phase=1)), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "phase"):
                seal_score_authorization(
                    custodian={"id": "tuning"}, final_custodian={"id": "final", "independent": True},
                    phase="phase1", split="final", **arguments)
            config_path.write_text(json.dumps(score_config), encoding="utf-8")
            cases_path.write_text(json.dumps(score_cases), encoding="utf-8")
            changed = copy.deepcopy(authorization)
            changed["cases_sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "authorization"):
                verify_score_authorization(pin, changed, **arguments)
            input_path.write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash|digest|identity"):
                verify_score_authorization(pin, authorization, **arguments)

    def test_live_verification_round_trip(self):
        receipt = self.seal()
        self.assertEqual(receipt["schema"], FREEZE_RECEIPT_SCHEMA)
        expected = {"receipt_sha256": receipt["receipt_sha256"]}
        result = verify_freeze_receipt_bindings(
            expected, receipt, config=self.config, source=self.source,
            predictions=self.predictions, cases=self.cases,
            phase1_final_index=self.index, phase1_final_index_sha256=self.index_pin)
        self.assertFalse(result["live_artifacts_verified"])
        self.assertFalse(result["source_reobserved"])
        self.assertEqual(result["status"], "bindings_verified")
        self.assertEqual(result["model_identity"], "declared_metadata_only")
        envelope = verify_freeze_receipt_envelope(expected, receipt)
        self.assertFalse(envelope["live_artifacts_verified"])

        receipt = self.seal()
        with self.assertRaisesRegex(ValueError, "trusted external"):
            validate_freeze_receipt({}, receipt)
        with self.assertRaisesRegex(ValueError, "bare string"):
            validate_freeze_receipt(receipt["receipt_sha256"], receipt)
        with self.assertRaisesRegex(ValueError, "trusted digest"):
            validate_freeze_receipt({"receipt_sha256": "0" * 64}, receipt)

    def observed_source_and_receipt(self):
        """Seal with an input-pinned source and return matching observation."""
        input_path = self.root / "source-repo" / "input.json"
        input_path.write_bytes(b'{"synthetic": true}\n')
        input_pin = hashlib.sha256(input_path.read_bytes()).hexdigest()
        source = source_identity(
            self.repo, self.commit, ["lesk.lua"],
            inputs={"input.json": input_pin}, runtime=self.runtime)
        receipt = self.seal(source=source)
        observation = {
            "repo": self.repo,
            "commit": self.commit,
            "paths": ["lesk.lua"],
            "inputs": {"input.json": input_pin},
            "runtime": {
                "luajit": Path(self.runtime["luajit"]["path"]),
                "koreader": Path(self.runtime["koreader"]["path"]),
            },
        }
        return source, receipt, observation, input_path, input_pin

    def verify_observed(self, source, receipt, observation):
        return verify_freeze_receipt_bindings(
            {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
            config=self.config, source=source, predictions=self.predictions,
            cases=self.cases, phase1_final_index=self.index,
            phase1_final_index_sha256=self.index_pin,
            source_observation=observation)

    def test_source_observation_rejects_private_input_changed_after_manifest(self):
        source, receipt, observation, input_path, _ = self.observed_source_and_receipt()
        input_path.write_bytes(b'{"synthetic": false}\n')
        with self.assertRaisesRegex(ValueError, "declared"):
            self.verify_observed(source, receipt, observation)

    def test_source_observation_rejects_source_checkout_changed_after_manifest(self):
        source, receipt, observation, _, _ = self.observed_source_and_receipt()
        (self.repo / "lesk.lua").write_bytes(b"local x = 2\nprint(x)\n")
        with self.assertRaisesRegex(ValueError, "differs from commit"):
            self.verify_observed(source, receipt, observation)

    def test_source_observation_rejects_runtime_changed_after_manifest(self):
        source, receipt, observation, _, _ = self.observed_source_and_receipt()
        other_runtime = runtime_fixture(self.root / "different-runtime")
        observation["runtime"] = {
            "luajit": Path(other_runtime["luajit"]["path"]),
            "koreader": Path(other_runtime["koreader"]["path"]),
        }
        with self.assertRaisesRegex(ValueError, "Observed source identity"):
            self.verify_observed(source, receipt, observation)

    def test_capture_index_row_count_must_match_rows_after_rehash(self):
        source, receipt, observation, _, _ = self.observed_source_and_receipt()
        index = copy.deepcopy(self.index)
        index["captures"][0]["row_count"] = 2
        index["index_sha256"] = study_capture_index_digest(index)
        with self.assertRaisesRegex(ValueError, "row_count"):
            verify_freeze_receipt_bindings(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
                config=self.config, source=source, predictions=self.predictions,
                cases=self.cases, phase1_final_index=index,
                phase1_final_index_sha256=index["index_sha256"],
                source_observation=observation)

    def test_phase1_index_rejects_embedded_raw_passages(self):
        index = copy.deepcopy(self.index)
        index["rows"][0]["passages"] = ["Private final passage."]
        index["index_sha256"] = study_capture_index_digest(index)
        with self.assertRaisesRegex(ValueError, "raw passages"):
            self.seal(phase1_final_index=index, phase1_final_index_sha256=index["index_sha256"])

    def test_config_must_match_receipt_and_frozen_config(self):
        receipt = self.seal()
        changed = dict(self.config, policy="confidence")
        with self.assertRaisesRegex(ValueError, "config"):
            verify_freeze_receipt_bindings(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
                config=changed, source=self.source, predictions=self.predictions,
                cases=self.cases, phase1_final_index=self.index,
                phase1_final_index_sha256=self.index_pin)
        receipt["config"] = changed
        receipt["receipt_sha256"] = prediction_content_sha256(
            {key: value for key, value in receipt.items() if key != "receipt_sha256"})
        with self.assertRaisesRegex(ValueError, "config"):
            verify_freeze_receipt_envelope(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt)

    def test_prediction_common_config_and_runtime_are_checked_against_receipt(self):
        receipt = self.seal()
        wrong_common = seal_prediction(
            "bm25/top_score", [], config={"method": "bm25", "policy": "top_score"},
            common_config_sha256="0" * 64, runtime_identity=self.runtime)
        with self.assertRaisesRegex(ValueError, "common config"):
            self.seal(predictions={"bm25/top_score": wrong_common})
        wrong_runtime = runtime_identity({"luajit": fake_executable(
            self.root / "other", "luajit", "LuaJIT 2.1-other")})
        other = seal_prediction(
            "bm25/top_score", [], config={"method": "bm25", "policy": "top_score"},
            common_config_sha256=self.common, runtime_identity=wrong_runtime)
        with self.assertRaisesRegex(ValueError, "runtime"):
            self.seal(predictions={"bm25/top_score": other})

    def test_prediction_must_be_in_receipt_and_exact_method_policy_key(self):
        receipt = self.seal()
        expected = {"receipt_sha256": receipt["receipt_sha256"]}
        with self.assertRaisesRegex(ValueError, "binding keys"):
            verify_freeze_receipt_bindings(
                expected, receipt, config=self.config, source=self.source,
                predictions={"bm25/confidence": self.artifact}, cases=self.cases,
                phase1_final_index=self.index, phase1_final_index_sha256=self.index_pin)
        confidence = seal_prediction(
            "bm25/confidence", [], config={"method": "bm25", "policy": "confidence"},
            common_config_sha256=self.common, runtime_identity=self.runtime)
        with self.assertRaisesRegex(ValueError, "policy"):
            self.seal(predictions={"bm25/top_score": confidence})

    def test_raw_pinned_file_cannot_be_replaced_by_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prediction.json"
            write_prediction(path, self.artifact)
            raw = hashlib.sha256(path.read_bytes()).hexdigest()
            receipt = self.seal(predictions={"bm25/top_score": {
                "artifact": path, "artifact_sha256": raw}})
            expected = {"receipt_sha256": receipt["receipt_sha256"]}
            verify_freeze_receipt_bindings(
                expected, receipt, config=self.config, source=self.source,
                predictions={"bm25/top_score": path}, cases=self.cases,
                phase1_final_index=self.index, phase1_final_index_sha256=self.index_pin)
            with self.assertRaisesRegex(ValueError, "raw bytes"):
                verify_freeze_receipt_bindings(
                    expected, receipt, config=self.config, source=self.source,
                    predictions={"bm25/top_score": self.artifact}, cases=self.cases,
                    phase1_final_index=self.index, phase1_final_index_sha256=self.index_pin)

    def test_raw_pin_and_parse_use_same_file_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prediction.json"
            write_prediction(path, self.artifact)
            raw = hashlib.sha256(path.read_bytes()).hexdigest()
            with patch("tools.wsd.identity_v2._read_json_bytes",
                       wraps=__import__("tools.wsd.identity_v2", fromlist=["_read_json_bytes"])
                       ._read_json_bytes) as reader:
                self.seal(predictions={"bm25/top_score": {
                    "artifact": path, "artifact_sha256": raw}})
            self.assertEqual(reader.call_count, 1)

    def test_cases_list_is_accepted_like_evaluator(self):
        cases = [case("dev:list")]
        receipt = self.seal(cases=cases)
        verify_freeze_receipt_bindings(
            {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
            config=self.config, source=self.source, predictions=self.predictions,
            cases=cases, phase1_final_index=self.index,
            phase1_final_index_sha256=self.index_pin)
        with self.assertRaisesRegex(ValueError, "cases"):
            verify_freeze_receipt_bindings(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
                config=self.config, source=self.source, predictions=self.predictions,
                cases=[case("dev:other")], phase1_final_index=self.index,
                phase1_final_index_sha256=self.index_pin)

    def test_phase2_requires_live_phase1_index_and_independent_pin(self):
        with self.assertRaisesRegex(ValueError, "phase-1 final capture index"):
            self.seal(phase1_final_index=None)
        with self.assertRaisesRegex(ValueError, "trusted phase-1 final index digest"):
            self.seal(phase1_final_index_sha256=None)
        with self.assertRaisesRegex(ValueError, "trusted digest"):
            self.seal(phase1_final_index_sha256="0" * 64)
        receipt = self.seal()
        expected = {"receipt_sha256": receipt["receipt_sha256"]}
        with self.assertRaisesRegex(ValueError, "requires"):
            validate_freeze_receipt(
                expected, receipt, config=self.config, source=self.source,
                predictions=self.predictions, cases=self.cases, require_complete=True)
        with self.assertRaisesRegex(ValueError, "requires"):
            verify_freeze_receipt_bindings(
                expected, receipt, config=self.config, source=self.source,
                predictions=self.predictions, cases=self.cases,
                phase1_final_index=self.index)

    def test_phase1_final_hash_list_alone_does_not_exclude_repackaged_case(self):
        # A phase-1 final passage repackaged under a fresh identifier is still
        # denied by its passage fingerprint, not by a caller-supplied hash list.
        repackaged = case("different-id", text="Phase one final passage.")
        with self.assertRaisesRegex(ValueError, "off limits"):
            self.seal(cases={"cases": [repackaged]})
        by_id = case("phase1:occ:1", text="Entirely repackaged context.")
        with self.assertRaisesRegex(ValueError, "off limits"):
            self.seal(cases={"cases": [by_id]})

    def test_phase1_final_capture_and_passage_fingerprints_are_denied(self):
        capture_sha = self.index["captures"][0]["sha256"]
        exact = self.index["rows"][0]["exact_all"][0]
        for leaked in (
                case("capture-leak", capture_sha256=capture_sha),
                case("passage-leak", text="unused", exact_all=[exact]),
                case("passage-text-leak", text="Phase one final passage.")):
            with self.assertRaisesRegex(ValueError, "off limits"):
                self.seal(cases={"cases": [leaked]})

    def test_phase1_final_index_pin_is_required_and_bound(self):
        with self.assertRaisesRegex(ValueError, "phase-1 final capture index"):
            self.seal(phase1_final_index=None)
        with self.assertRaisesRegex(ValueError, "trusted phase-1 final index digest"):
            self.seal(phase1_final_index_sha256=None)
        with self.assertRaisesRegex(ValueError, "trusted digest"):
            self.seal(phase1_final_index_sha256="0" * 64)

    def test_phase1_receipt_does_not_require_phase1_index(self):
        receipt = self.seal(phase="phase1", split="development",
                            phase1_final_index=None, phase1_final_index_sha256=None,
                            final_custodian=None)
        self.assertNotIn("phase1_final_index", receipt)
        verify_freeze_receipt_bindings(
            {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
            config=self.config, source=self.source, predictions=self.predictions,
            cases=self.cases)

    def test_complete_requires_scorer_inventory_subset_policy(self):
        with self.assertRaisesRegex(ValueError, "Complete freeze receipt"):
            self.seal(scorer=None)
        receipt = self.seal()
        expected = {"receipt_sha256": receipt["receipt_sha256"]}
        del receipt["scorer"]
        del receipt["scorer_sha256"]
        receipt["receipt_sha256"] = prediction_content_sha256(
            {key: value for key, value in receipt.items() if key != "receipt_sha256"})
        with self.assertRaisesRegex(ValueError, "digest|missing"):
            verify_freeze_receipt_bindings(
                expected, receipt, config=self.config, source=self.source,
                predictions=self.predictions, cases=self.cases,
                phase1_final_index=self.index, phase1_final_index_sha256=self.index_pin)

    def test_final_custodian_duplicate_id_does_not_reuse_directory(self):
        common = dict(
            custodian={"id": "same"}, config=self.config, source=self.source,
            predictions=self.predictions, phase="phase1", split="final",
            cases=self.cases,
            final_custodian={"id": "same", "independent": True})
        with self.assertRaisesRegex(ValueError, "independent"):
            seal_freeze_receipt(**common)
        common["final_custodian"] = {"id": "other", "independent": False}
        with self.assertRaisesRegex(ValueError, "independent"):
            seal_freeze_receipt(**common)

    def test_envelope_does_not_claim_live_artifacts(self):
        receipt = self.seal()
        result = verify_freeze_receipt_envelope(
            {"receipt_sha256": receipt["receipt_sha256"]}, receipt)
        self.assertEqual(result["scope"], "envelope")
        self.assertFalse(result["live_artifacts_verified"])
        with self.assertRaisesRegex(ValueError, "Complete freeze verification requires"):
            validate_freeze_receipt(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
                require_complete=True)

    def test_inventory_bundle_must_be_verified_and_bound(self):
        private = self.root / "private"
        private.mkdir()
        runtime_path = self.root / "inventory.lua"
        metadata_path = private / "inventory.json"
        inventory = {"schema": "lexiread-lesk-runtime-v2", "entries": {}, "aliases": {},
                     "omitted_senses": []}
        inventory["inventory_id"] = _digest(inventory)
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            write_inventory_bundle(runtime_path, metadata_path, inventory)
            receipt = self.seal(inventory_bundle=(runtime_path, metadata_path),
                                inventory=None, require_inventory_bundle=True)
            with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
                verify_freeze_receipt_bindings(
                    {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
                    config=self.config, source=self.source, predictions=self.predictions,
                    cases=self.cases, phase1_final_index=self.index,
                    phase1_final_index_sha256=self.index_pin,
                    inventory_bundle=(runtime_path, metadata_path),
                    require_inventory_bundle=True)
                runtime_path.write_text("return {}\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "runtime|bundle|serialization"):
                    verify_freeze_receipt_bindings(
                        {"receipt_sha256": receipt["receipt_sha256"]}, receipt,
                        config=self.config, source=self.source, predictions=self.predictions,
                        cases=self.cases, phase1_final_index=self.index,
                        phase1_final_index_sha256=self.index_pin,
                        inventory_bundle=(runtime_path, metadata_path),
                        require_inventory_bundle=True)

    def test_incomplete_bundle_is_not_accepted_as_inventory(self):
        private = self.root / "private"
        private.mkdir()
        runtime_path = self.root / "inventory.lua"
        metadata_path = private / "inventory.json"
        inventory = {"schema": "lexiread-lesk-runtime-v2", "entries": {}, "aliases": {},
                     "omitted_senses": []}
        inventory["inventory_id"] = _digest(inventory)
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            write_inventory_bundle(runtime_path, metadata_path, inventory)
            Path(str(runtime_path) + ".complete.json").unlink()
            with self.assertRaisesRegex(ValueError, "completion"):
                self.seal(inventory_bundle=(runtime_path, metadata_path), inventory=None,
                          require_inventory_bundle=True)

    def test_frozen_config_ignores_only_auth_transport_fields(self):
        config = {"policy": "top_score", "freeze_receipt": {"x": 1},
                  "phase1_final_index": {"secret": True}, "window_tokens": 10}
        self.assertEqual(frozen_config_sha256(config),
                         frozen_config_sha256({"policy": "top_score", "window_tokens": 10}))
        self.assertNotEqual(frozen_config_sha256(config),
                            frozen_config_sha256({"policy": "confidence", "window_tokens": 10}))
    def test_frozen_coverage_minimum_is_not_caller_selected(self):
        self.assertEqual(frozen_coverage_minimum(self.config), 2000)
        self.assertEqual(frozen_coverage_minimum(
            {"coverage": {"minimum_distinct_lemmas": 2000}}), 2000)
        with self.assertRaisesRegex(ValueError, "missing"):
            frozen_coverage_minimum({"coverage": {}})
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            frozen_coverage_minimum({"coverage_minimum": 1999,
                                     "coverage": {"minimum": 2000}})
        with self.assertRaisesRegex(ValueError, "positive integer"):
            frozen_coverage_minimum({"coverage_minimum": 0})


    def test_coverage_report_requires_frozen_minimum_and_live_bindings(self):
        private = self.root / "coverage-private"
        private.mkdir()
        runtime_path = self.root / "coverage-inventory.lua"
        metadata_path = private / "inventory.json"
        inventory = {"schema": "lexiread-lesk-runtime-v2", "entries": {}, "aliases": {},
                     "omitted_senses": []}
        inventory["inventory_id"] = _digest(inventory)
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            write_inventory_bundle(runtime_path, metadata_path, inventory)
            receipt = self.seal(inventory_bundle=(runtime_path, metadata_path),
                                inventory=None, require_inventory_bundle=True)
            report = self.root / "paired-report.json"
            report_value = {
                "schema": "lexiread-wsd-paired-evaluation-v2",
                "phase": 2,
                "split": "final",
                "inventory_id": inventory["inventory_id"],
                "evaluation_universe": {
                    "schema": "lexiread-wsd-evaluation-universe-v2",
                    "denominator": 1,
                    "cases": [{"occurrence_id": "dev:1", "candidate_lemma": "bank"}],
                    "case_ids": ["dev:1"],
                },
            }
            report.write_text(json.dumps(report_value, sort_keys=True), encoding="utf-8")
            report_sha = hashlib.sha256(report.read_bytes()).hexdigest()
            result = verify_coverage_bindings(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt, report,
                report_sha256=report_sha, config=self.config, source=self.source,
                predictions=self.predictions, cases=self.cases,
                phase1_final_index=self.index,
                phase1_final_index_sha256=self.index_pin,
                inventory_bundle=(runtime_path, metadata_path))
            self.assertEqual(result["status"], "bindings_verified")
            self.assertEqual(result["minimum_distinct_lemmas"], 2000)
            self.assertEqual(result["report_sha256"], report_sha)
            self.assertFalse(result["live_artifacts_verified"])
            self.assertFalse(result["source_reobserved"])
            self.assertFalse(result["coverage_counted"])
            report.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "report"):
                verify_coverage_bindings(
                    {"receipt_sha256": receipt["receipt_sha256"]}, receipt, report,
                    report_sha256=report_sha, config=self.config, source=self.source,
                    predictions=self.predictions, cases=self.cases,
                    phase1_final_index=self.index,
                    phase1_final_index_sha256=self.index_pin,
                    inventory_bundle=(runtime_path, metadata_path))


    def coverage_fixture(self, candidate_lemmas):
        """Build real bundle/report files with a frozen 2,000-lemma minimum."""
        self.coverage_observation = {
            "repo": self.repo,
            "commit": self.commit,
            "paths": ["lesk.lua"],
            "inputs": {"input.json": self.input_pin},
            "runtime": {
                "luajit": Path(self.runtime["luajit"]["path"]),
                "koreader": Path(self.runtime["koreader"]["path"]),
            },
        }
        private = self.root / "coverage-e2e-private"
        private.mkdir()
        runtime_path = self.root / "coverage-e2e-inventory.lua"
        metadata_path = private / "inventory.json"
        inventory = {
            "schema": "lexiread-lesk-runtime-v2",
            "entries": {f"lemma-{n}": [{"id": f"sense-{n}"}] for n in range(2000)},
            "aliases": {},
            "omitted_senses": [],
        }
        inventory["inventory_id"] = _digest(inventory)
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            write_inventory_bundle(runtime_path, metadata_path, inventory)
            receipt = self.seal(inventory_bundle=(runtime_path, metadata_path),
                                inventory=None, require_inventory_bundle=True)
            rows = [
                {"occurrence_id": f"coverage:{n}", "candidate_lemma": lemma}
                for n, lemma in enumerate(candidate_lemmas)
            ]
            report = self.root / "coverage-e2e-report.json"
            report_value = {
                "schema": "lexiread-wsd-paired-evaluation-v2",
                "phase": 2,
                "split": "final",
                "inventory_id": inventory["inventory_id"],
                "evaluation_universe": {
                    "schema": "lexiread-wsd-evaluation-universe-v2",
                    "denominator": len(rows),
                    "cases": rows,
                    "case_ids": [row["occurrence_id"] for row in rows],
                },
            }
            report.write_text(json.dumps(report_value, sort_keys=True), encoding="utf-8")
            report_sha = hashlib.sha256(report.read_bytes()).hexdigest()
            return receipt, report, report_sha, runtime_path, metadata_path

    def verify_coverage(self, receipt, report, report_sha, runtime_path, metadata_path):
        return measure_verified_coverage(
            {"receipt_sha256": receipt["receipt_sha256"]}, receipt, report,
            report_sha256=report_sha, config=self.config, source=self.source,
            predictions=self.predictions, cases=self.cases,
            phase1_final_index=self.index,
            phase1_final_index_sha256=self.index_pin,
            runtime_path=runtime_path, metadata_path=metadata_path,
            source_observation=self.coverage_observation)

    def test_coverage_acceptance_cannot_use_lower_diagnostic_threshold(self):
        # 1,999 eligible lemmas plus one overflow candidate (None).
        lemmas = [f"lemma-{n}" for n in range(1999)] + [None]
        receipt, report, report_sha, runtime_path, metadata_path = self.coverage_fixture(lemmas)
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", self.root / "coverage-e2e-private"):
            diagnostic = measure_coverage(
                report, report_sha, runtime_path, metadata_path, minimum=1)
            self.assertEqual(diagnostic["status"], "diagnostic_unverified_receipt")
            self.assertEqual(diagnostic["distinct_lemmas"], 1999)
            self.assertEqual(diagnostic["covered_occurrences"], 1999)
            self.assertEqual(diagnostic["paired_occurrences"], 2000)
            with self.assertRaisesRegex(ValueError, "coverage"):
                self.verify_coverage(receipt, report, report_sha,
                                     runtime_path, metadata_path)

    def test_coverage_cli_requires_source_observation_and_rejects_minimum(self):
        lemmas = [f"lemma-{n}" for n in range(2000)]
        receipt, report, report_sha, runtime_path, metadata_path = \
            self.coverage_fixture(lemmas)
        private = self.root / "coverage-e2e-private"
        out = private / "coverage-result.json"
        acceptance = self.root / "coverage-inputs.json"
        acceptance.write_text(json.dumps({
            "config": self.config,
            "source": self.source,
            "source_observation": {
                "repo": str(self.repo),
                "commit": self.commit,
                "paths": ["lesk.lua"],
                "inputs": {"input.json": self.input_pin},
                "runtime": {
                    "luajit": self.runtime["luajit"]["path"],
                    "koreader": self.runtime["koreader"]["path"],
                },
            },
            "predictions": self.predictions,
            "cases": self.cases,
            "phase1_final_index": self.index,
            "phase1_final_index_sha256": self.index_pin,
        }), encoding="utf-8")
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            old = sys.argv
            try:
                sys.argv = [
                    "coverage_v2.py", "--report", str(report),
                    "--report-sha256", report_sha,
                    "--inventory-runtime", str(runtime_path),
                    "--inventory-metadata", str(metadata_path),
                    "--receipt", str(self.root / "receipt.json"),
                    "--receipt-sha256", receipt["receipt_sha256"],
                    "--acceptance-inputs", str(acceptance),
                    "--minimum", "1", "--out", str(out),
                ]
                with self.assertRaises(SystemExit):
                    coverage_main()
                self.assertFalse(out.exists())
                (self.root / "receipt.json").write_text(
                    json.dumps(receipt, sort_keys=True), encoding="utf-8")
                sys.argv = [
                    "coverage_v2.py", "--report", str(report),
                    "--report-sha256", report_sha,
                    "--inventory-runtime", str(runtime_path),
                    "--inventory-metadata", str(metadata_path),
                    "--receipt", str(self.root / "receipt.json"),
                    "--receipt-sha256", receipt["receipt_sha256"],
                    "--acceptance-inputs", str(acceptance),
                    "--out", str(out),
                ]
                coverage_main()
            finally:
                sys.argv = old
        result = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["distinct_lemmas"], 2000)
        self.assertTrue(result["source_reobserved"])
        self.assertTrue(result["live_artifacts_verified"])

    def test_coverage_bindings_do_not_claim_source_reobservation_without_it(self):
        lemmas = [f"lemma-{n}" for n in range(2000)]
        receipt, report, report_sha, runtime_path, metadata_path = \
            self.coverage_fixture(lemmas)
        private = self.root / "coverage-e2e-private"
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            result = verify_coverage_bindings(
                {"receipt_sha256": receipt["receipt_sha256"]}, receipt, report,
                report_sha256=report_sha, config=self.config, source=self.source,
                predictions=self.predictions, cases=self.cases,
                phase1_final_index=self.index,
                phase1_final_index_sha256=self.index_pin,
                inventory_bundle=(runtime_path, metadata_path))
        self.assertEqual(result["status"], "bindings_verified")
        self.assertFalse(result["live_artifacts_verified"])
        self.assertFalse(result["source_reobserved"])
        self.assertFalse(result["coverage_counted"])

    def test_coverage_acceptance_counts_eligible_lemmas_but_not_overflow_none(self):
        # 2,000 eligible lemmas plus one overflow candidate (None).
        lemmas = [f"lemma-{n}" for n in range(2000)] + [None]
        receipt, report, report_sha, runtime_path, metadata_path = self.coverage_fixture(lemmas)
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", self.root / "coverage-e2e-private"):
            result = self.verify_coverage(receipt, report, report_sha,
                                          runtime_path, metadata_path)
            self.assertEqual(result["status"], "verified")
            self.assertEqual(result["minimum_distinct_lemmas"], 2000)
            self.assertEqual(result["distinct_lemmas"], 2000)
            self.assertEqual(result["covered_occurrences"], 2000)
            self.assertEqual(result["paired_occurrences"], 2001)
            self.assertTrue(result["live_artifacts_verified"])
            self.assertTrue(result["source_reobserved"])
            self.assertEqual(result["coverage_counted"], True)
            self.assertEqual(result["status"], "verified")



class NoOverwriteTests(unittest.TestCase):
    def test_identity_output_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "identity.json"
            write_identity(path, {"schema": "test", "value": 1})
            self.assertTrue(path.with_suffix(".json.sha256").is_file())
            with self.assertRaises(FileExistsError):
                write_identity(path, {"schema": "test", "value": 2})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["value"], 1)

    def test_prediction_output_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bm25.json"
            write_prediction(path, prediction())
            with self.assertRaises(FileExistsError):
                write_prediction(path, prediction(gloss="changed"))

    def test_existing_sidecar_also_blocks_output(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "identity.json"
            path.with_suffix(path.suffix + ".sha256").write_text("abc\n", encoding="ascii")
            with self.assertRaises(FileExistsError):
                write_identity(path, {"schema": "test"})

    def test_write_new_refuses_to_replace_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "value.json"
            write_new(path, {"value": 1})
            with self.assertRaises(FileExistsError):
                write_new(path, {"value": 2})


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        argv = sys.argv
        sys.argv = ["identity_v2.py", *map(str, args)]
        try:
            main()
        finally:
            sys.argv = argv

    def test_check_prediction_works_with_only_required_common_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bm25.json"
            write_prediction(path, prediction(common="ab" * 32))
            self.run_cli("check-prediction", "--method", "bm25",
                         "--common-config-sha256", "ab" * 32, path)

    def test_check_prediction_adds_optional_pins_only_when_present(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bm25.json"
            artifact = prediction(common="ab" * 32)
            write_prediction(path, artifact)
            raw = hashlib.sha256(path.read_bytes()).hexdigest()
            self.run_cli("check-prediction", "--method", "bm25",
                         "--common-config-sha256", "ab" * 32,
                         "--content-sha256", artifact["content_sha256"],
                         "--raw-sha256", raw, path)
            with self.assertRaisesRegex(ValueError, "content"):
                self.run_cli("check-prediction", "--method", "bm25",
                             "--common-config-sha256", "ab" * 32,
                             "--content-sha256", "0" * 64, path)

    def test_check_prediction_rejects_empty_optional_pin(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bm25.json"
            write_prediction(path, prediction(common="ab" * 32))
            with self.assertRaisesRegex(ValueError, "content"):
                self.run_cli("check-prediction", "--method", "bm25",
                             "--common-config-sha256", "ab" * 32,
                             "--content-sha256", "", path)


if __name__ == "__main__":
    unittest.main()