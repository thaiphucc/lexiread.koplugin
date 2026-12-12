#!/usr/bin/env python3
"""Bind WSD v2 artifacts to exact source, data, model and runtime identities.

Canonical source bytes are the checked-out bytes with CRLF replaced by LF;
every other byte remains significant.  They must match the named commit's blob
under the same normalization, with Git replacement objects disabled.  Private
lexical/data files are different: their raw bytes are pinned, so LF and CRLF
are distinct and they need not be committed.

A freeze receipt is authenticated by a trusted *external* receipt digest.  Its
own digest only proves internal consistency.  ``verify_freeze_receipt_envelope``
checks that envelope; ``verify_freeze_receipt_bindings`` (or
``validate_freeze_receipt(..., require_complete=True)``) additionally requires
the actual config, source manifest, prediction artifacts, cases and phase-1
capture index.  Model/provider labels and custodian independence flags are
recorded declarations, not proofs of provider identity or independence.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import unicodedata
from pathlib import Path

SCHEMA = "lexiread-wsd-identity-v2"
PREDICTION_SCHEMA = "lexiread-wsd-prediction-v2"
FREEZE_RECEIPT_SCHEMA = "lexiread-wsd-freeze-receipt-v2"
CAPTURE_INDEX_SCHEMA = "lexiread-wsd-capture-index-v2"
HASH_POLICY = "sha256(file bytes with CRLF replaced by LF); no other normalization"
RAW_HASH_POLICY = "sha256(raw file bytes); LF and CRLF are distinct"
FREEZE_RECEIPT_HASH_POLICY = (
    "sha256(canonical JSON with trailing LF); source files use CRLF->LF only; "
    "study_v2 capture index uses canonical JSON without trailing LF; data files raw")
AUTH_TRANSPORT_FIELDS = frozenset({
    "freeze_receipt", "freeze_receipt_sha256", "freeze_receipt_path", "freeze_receipt_pin",
    "trusted_freeze_receipt", "trusted_freeze_receipt_sha256",
    "custodian_receipt", "custodian_receipt_sha256", "receipt", "receipt_sha256",
    "prediction_artifacts", "risk_coverage_predictions", "phase1_final_index", "phase1_final_index_sha256",
    "freeze_receipt_pins", "source_identity", "source", "source_observation", "inventory_bundle",
    "score_authorization", "score_authorization_sha256",
})
FROZEN_CONFIG_AUTH_FIELDS = AUTH_TRANSPORT_FIELDS
GIT = os.environ.get("GIT", "git")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_COMMIT = re.compile(r"[0-9a-f]{40}\Z")
_PASSING = {"pass", "ok", "complete", "completed", "locked"}
_BOUND_FILE_FIELDS = {
    "path", "file", "sha256", "hash", "canonical_sha256", "bytes", "commit_verified",
    "declared_sha256", "commit_blob_sha256", "commit_canonical_sha256",
}

COVERAGE_MINIMUM_FIELDS = (
    "coverage_minimum", "evaluated_lemma_minimum", "min_evaluated_lemmas",
)
COVERAGE_MINIMUM_NESTED_FIELDS = (
    "minimum_distinct_lemmas", "min_distinct_lemmas", "evaluated_lemma_minimum",
    "coverage_minimum", "minimum",
)


def _coverage_minimum_value(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def frozen_coverage_minimum(config):
    """Return the phase-2 distinct-lemma minimum frozen in ``config``.

    The acceptance caller must not choose this value.  It is read only from
    the receipt-bound config, using one canonical field or a documented alias.
    """
    _require_mapping(config, "frozen config")
    found = []
    for key in COVERAGE_MINIMUM_FIELDS:
        if key in config:
            found.append((key, _coverage_minimum_value(config[key], key)))
    nested = config.get("coverage")
    if isinstance(nested, dict):
        for key in COVERAGE_MINIMUM_NESTED_FIELDS:
            if key in nested:
                found.append((f"coverage.{key}",
                              _coverage_minimum_value(nested[key], f"coverage.{key}")))
    if not found:
        raise ValueError("Frozen phase-2 coverage minimum is missing")
    values = {value for _, value in found}
    if len(values) != 1:
        raise ValueError("Conflicting frozen phase-2 coverage minimum fields")
    return found[0][1]


def canonical_bytes(data):
    """Return source bytes with only CRLF normalized to LF."""
    return bytes(data).replace(b"\r\n", b"\n")


def canonical_sha256(data):
    return hashlib.sha256(canonical_bytes(data)).hexdigest()


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _object_sha256(value):
    return _sha256_bytes(_json_bytes(value))


def _study_content_sha256(value):
    """Match study_v2.content_sha256: canonical JSON without a trailing LF."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return _sha256_bytes(payload)


def _file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _required_sha256(value, label):
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{label} must be a lowercase SHA-256 digest")
    return value


def _require_mapping(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a mapping")
    return value


def _int_field(value, label):
    if isinstance(value, bool):
        raise ValueError(f"{label} must be an integer")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be an integer")


def _git(repo, *args):
    result = subprocess.run([GIT, "--no-replace-objects", "-C", str(repo), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"git {' '.join(args)} failed in {repo}: {detail}")
    return result.stdout


def _resolve_commit(repo, commit):
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ValueError("A full 40-character lowercase source commit SHA is required")
    resolved = _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").decode("ascii").strip()
    if resolved != commit:
        raise ValueError(f"Source commit is not an exact commit in this repository: {commit}")
    tree = _git(repo, "show", "-s", "--format=%T", commit).decode("ascii").strip()
    if not _COMMIT.fullmatch(tree):
        raise ValueError(f"Cannot read the tree for source commit {commit}")
    return tree


def _committed_bytes(repo, commit, relative):
    result = subprocess.run(
        [GIT, "--no-replace-objects", "-C", str(repo), "show", f"{commit}:{relative}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise ValueError(f"Path is not tracked in source commit {commit}: {relative}")
    return result.stdout


def _declared_digest(value):
    """Return one supplied digest alias, rejecting empty/conflicting pins."""
    present = [key for key in ("sha256", "hash") if key in value]
    if not present:
        return None
    digests = [value[key] for key in present]
    if any(digest != digests[0] for digest in digests[1:]):
        raise ValueError(
            f"Conflicting SHA-256 aliases supplied for {value.get('path') or value.get('file')}")
    return _required_sha256(digests[0], "Declared SHA-256")


def _normalise_paths(paths):
    if paths is None:
        return []
    if isinstance(paths, dict):
        result = []
        for name, value in paths.items():
            if isinstance(value, dict):
                result.append((name, _declared_digest(value), value))
            else:
                result.append((name, value, None))
        return result
    if isinstance(paths, (str, Path)):
        paths = [paths]
    result = []
    for item in paths:
        if isinstance(item, dict):
            name = item.get("path") or item.get("file")
            if not name:
                raise ValueError(f"Path entry has no path: {item!r}")
            result.append((name, _declared_digest(item), item))
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            result.append((item[0], item[1], None))
        else:
            result.append((item, None, None))
    return result


def _resolve_path(root, relative):
    root = Path(root).resolve()
    path = Path(relative)
    if path.is_absolute():
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError:
            raise ValueError(f"Path is outside the repository: {path}")
    else:
        relative = path.as_posix()
        resolved = (root / relative).resolve()
        if resolved != root and root not in resolved.parents:
            raise ValueError(f"Path escapes the repository: {relative}")
    return relative, resolved


def _observe_file(root, item, *, commit=None, require_commit=False, commit_optional=False,
                  canonical=False, expected_key="declared"):
    relative, expected, extra = item
    relative, path = _resolve_path(root, relative)
    if not path.is_file():
        raise ValueError(f"Required {expected_key} file is missing: {relative}")
    content = path.read_bytes()
    if canonical:
        normalized = canonical_bytes(content)
        record = {
            "sha256": _sha256_bytes(normalized),
            "canonical_sha256": _sha256_bytes(normalized),
            "bytes": len(normalized),
            "commit_verified": False,
        }
    else:
        record = {
            "sha256": _sha256_bytes(content),
            "canonical_sha256": canonical_sha256(content),
            "bytes": len(content),
            "raw_sha256": _sha256_bytes(content),
            "raw_bytes": len(content),
            "commit_verified": False,
        }
    if extra:
        record.update({key: value for key, value in extra.items()
                       if key not in _BOUND_FILE_FIELDS})
    if expected is not None:
        expected = _required_sha256(expected, f"Declared SHA-256 for {relative}")
        matches = record["sha256"] == expected
        if canonical:
            matches = matches or record["canonical_sha256"] == expected
        if not matches:
            raise ValueError(
                f"Observed {expected_key} hash differs from its declared value: {relative}")
        record["declared_sha256"] = expected
    if commit is not None:
        try:
            committed = _committed_bytes(root, commit, relative)
        except ValueError:
            if not commit_optional:
                raise
        else:
            matches = (canonical_bytes(committed) == canonical_bytes(content) if canonical
                       else committed == content)
            if not matches:
                raise ValueError(f"{expected_key} differs from commit {commit}: {relative}")
            record["commit_verified"] = True
            record["commit_blob_sha256"] = _sha256_bytes(committed)
            record["commit_canonical_sha256"] = canonical_sha256(committed)
    elif require_commit:
        raise ValueError(f"Required {expected_key} file is not tracked in the named commit: {relative}")
    return relative, record


def _file_group(root, paths, *, commit=None, require_commit=False, commit_optional=False,
                canonical=False, expected_key="source"):
    files = {}
    for item in _normalise_paths(paths):
        relative, record = _observe_file(
            root, item, commit=commit, require_commit=require_commit,
            commit_optional=commit_optional, canonical=canonical, expected_key=expected_key)
        if relative in files:
            raise ValueError(f"Duplicate {expected_key} path: {relative}")
        files[relative] = record
    return {"hash_policy": HASH_POLICY if canonical else RAW_HASH_POLICY, "files": files}


def _combined_hash(group):
    payload = {name: record["canonical_sha256"]
               for name, record in sorted(group["files"].items())}
    return _object_sha256(payload)


def _identities(values, kind):
    if values is None:
        return []
    if isinstance(values, dict):
        values = [values]
    result = []
    for value in values:
        if isinstance(value, str):
            value = {"id": value}
        if not isinstance(value, dict) or not value.get("id"):
            raise ValueError(f"Each {kind} identity needs an explicit id")
        result.append(dict(value))
    return result


def _prompt_group(root, prompts):
    identities = []
    files = {}
    if prompts is None:
        prompts = []
    if isinstance(prompts, dict):
        prompts = [prompts]
    for prompt in prompts:
        if isinstance(prompt, str):
            prompt = {"id": prompt}
        if not isinstance(prompt, dict) or not prompt.get("id"):
            raise ValueError("Each prompt identity needs an explicit id")
        identity = dict(prompt)
        path = identity.get("path")
        if path:
            relative, record = _observe_file(
                root, (path, _declared_digest(identity), None),
                canonical=False, expected_key="prompt")
            files[relative] = record
            identity["sha256"] = record["sha256"]
            identity["canonical_sha256"] = record["canonical_sha256"]
        identities.append(identity)
    return {"hash_policy": RAW_HASH_POLICY, "identities": identities, "files": files}


def _probe_version(path, arguments, label):
    try:
        completed = subprocess.run([str(path), *arguments], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, check=False, timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"{label} version probe failed: {error}")
    version = completed.stdout.decode("utf-8", "replace").strip()
    if completed.returncode != 0:
        raise ValueError(f"{label} version probe exited with {completed.returncode}: {version}")
    if not version:
        raise ValueError(f"{label} version probe returned no version")
    return version, completed.returncode


def runtime_identity(runtime=None, expected=None, luajit_version=None, **overrides):
    """Observe runtime identity; explicit declarations must match observation.

    Missing optional runtimes are recorded as unavailable, never inferred from
    a label.  A supplied executable whose version probe fails is rejected.
    """
    if isinstance(runtime, (str, Path)):
        runtime = {"koreader": runtime}
    else:
        runtime = dict(runtime or {})
    runtime.update({key: value for key, value in overrides.items() if value is not None})
    if "luajit" not in runtime and runtime.get("luajit_path"):
        runtime["luajit"] = runtime.pop("luajit_path")
    if "koreader" not in runtime and runtime.get("runtime"):
        runtime["koreader"] = runtime.pop("runtime")

    def split(value):
        if isinstance(value, dict):
            expected_values = dict(value)
            path = expected_values.pop("path", None)
        else:
            expected_values, path = {}, value
        return path, expected_values

    result = {"schema": "lexiread-wsd-runtime-identity-v2"}
    luajit_path, luajit_expected = split(runtime.get("luajit"))
    luajit = {"available": False, "path": None, "version": None, "sha256": None}
    if luajit_path:
        path = Path(luajit_path)
        luajit["path"] = str(path)
        if path.is_file():
            luajit["available"] = True
            luajit["sha256"] = _file_sha256(path)
            luajit["version"], luajit["exit_code"] = _probe_version(path, ["-v"], "LuaJIT")
        elif not luajit_expected.get("allow_missing"):
            raise ValueError(f"LuaJIT runtime is unavailable: {path}")
    for key, expected_value in luajit_expected.items():
        if key == "allow_missing":
            continue
        if luajit.get(key) != expected_value:
            raise ValueError(f"LuaJIT runtime identity mismatch for {key}: "
                             f"expected {expected_value!r}, observed {luajit.get(key)!r}")
    result["luajit"] = luajit

    koreader_path, koreader_expected = split(runtime.get("koreader"))
    koreader = {"available": False, "path": None, "git_rev": None, "version": None,
                "reader_sha256": None}
    if koreader_path:
        path = Path(koreader_path)
        koreader["path"] = str(path)
        if path.is_dir():
            koreader["available"] = True
            for name in ("git-rev", "git-rev.txt", "VERSION"):
                candidate = path / name
                if candidate.is_file():
                    value = candidate.read_text(encoding="utf-8", errors="replace").strip()
                    if name in {"git-rev", "git-rev.txt"}:
                        koreader["git_rev"] = value
                    else:
                        koreader["version"] = value
            reader = path / "reader.lua"
            if reader.is_file():
                koreader["reader_sha256"] = _file_sha256(reader)
            if koreader["git_rev"] is None and koreader["version"] is None:
                koreader["identity_note"] = "no git-rev or VERSION file observed"
        elif not koreader_expected.get("allow_missing"):
            raise ValueError(f"KOReader runtime is unavailable: {path}")
    for key, expected_value in koreader_expected.items():
        if key == "allow_missing":
            continue
        if koreader.get(key) != expected_value:
            raise ValueError(f"KOReader runtime identity mismatch for {key}: "
                             f"expected {expected_value!r}, observed {koreader.get(key)!r}")
    result["koreader"] = koreader

    emulator_path, emulator_expected = split(runtime.get("emulator"))
    emulator = {"available": False, "path": None, "version": None, "sha256": None}
    if emulator_path:
        path = Path(emulator_path)
        emulator["path"] = str(path)
        if path.is_file():
            emulator["available"] = True
            emulator["sha256"] = _file_sha256(path)
            version_args = emulator_expected.pop("version_args", ["--version"])
            emulator["version"], emulator["exit_code"] = _probe_version(
                path, version_args, "Emulator")
        elif not emulator_expected.get("allow_missing"):
            raise ValueError(f"Emulator is unavailable: {path}")
    for key, expected_value in emulator_expected.items():
        if key in {"allow_missing", "version_args"}:
            continue
        if emulator.get(key) != expected_value:
            raise ValueError(f"Emulator runtime identity mismatch for {key}: "
                             f"expected {expected_value!r}, observed {emulator.get(key)!r}")
    result["emulator"] = emulator

    for key in ("host", "notes", "firmware", "abi", "device"):
        if key in runtime:
            result[key] = runtime[key]
    if luajit_version is not None:
        result["luajit"]["expected_version"] = luajit_version
        if luajit_version not in (result["luajit"].get("version") or ""):
            raise ValueError("LuaJIT runtime identity mismatch for version: "
                             f"expected {luajit_version!r}, "
                             f"observed {result['luajit'].get('version')!r}")
    result["identity_sha256"] = _runtime_fields_digest(result)
    if expected is not None:
        validate_runtime(expected, result)
    return result


def _runtime_fields_digest(runtime):
    return _object_sha256({key: value for key, value in runtime.items()
                           if key != "identity_sha256"})


def validate_runtime(expected, observed):
    """Fail closed unless observed runtime values satisfy the expectation."""
    if expected is None:
        return
    if not isinstance(expected, dict):
        raise ValueError("Expected runtime identity must be a mapping")
    if not isinstance(observed, dict):
        raise ValueError("Observed runtime identity must be a mapping")
    observed_digest = observed.get("identity_sha256")
    if not isinstance(observed_digest, str) or not _SHA256.fullmatch(observed_digest):
        raise ValueError("Observed runtime identity is missing a valid identity_sha256")
    recomputed = _runtime_fields_digest(observed)
    if observed_digest != recomputed:
        raise ValueError("Observed runtime identity digest does not match its fields")
    expected_digest = expected.get("identity_sha256")
    if expected_digest is not None:
        expected_digest = _required_sha256(expected_digest, "Expected runtime identity_sha256")
        if observed_digest != expected_digest or recomputed != expected_digest:
            raise ValueError("Observed runtime identity mismatch")
    for section, wanted in expected.items():
        if section in {"schema", "identity_sha256"}:
            continue
        if isinstance(wanted, dict):
            actual = observed.get(section)
            if not isinstance(actual, dict):
                raise ValueError(f"Observed runtime identity mismatch: missing {section}")
            for key, value in wanted.items():
                if key in {"path", "allow_missing", "version_args"}:
                    continue
                if actual.get(key) != value:
                    raise ValueError(f"Observed runtime identity mismatch for {section}.{key}: "
                                     f"expected {value!r}, observed {actual.get(key)!r}")
        elif observed.get(section) != wanted:
            raise ValueError(f"Observed runtime identity mismatch for {section}: "
                             f"expected {wanted!r}, observed {observed.get(section)!r}")


def source_identity(repo, commit, paths, *, runtime=None, lexical=None, licenses=None,
                    inputs=None, splits=None, labels=None, models=None, prompts=None,
                    emulator=None, **kwargs):
    """Return a fail-closed manifest for ``commit`` and observed study inputs.

    ``paths`` is the source-code set.  Only those paths must exist in the named
    commit.  Lexical, license/data, input, split, label and prompt files are
    raw-byte identities and may be private/untracked.  Model/provider fields
    are declarations; this function does not verify a remote model's identity.
    """
    root = Path(repo).resolve()
    if not root.is_dir():
        raise ValueError(f"Repository is unavailable: {root}")
    tree = _resolve_commit(root, commit)
    aliases = {
        "lexical_paths": "lexical", "lexical_sources": "lexical", "license_paths": "licenses",
        "licence_paths": "licenses", "input_paths": "inputs", "split_paths": "splits",
        "label_paths": "labels", "model_identities": "models", "prompt_identities": "prompts",
        "runtime_identity": "runtime", "emulator_path": "emulator",
    }
    groups = {"lexical": lexical, "licenses": licenses, "inputs": inputs, "splits": splits,
              "labels": labels, "models": models, "prompts": prompts, "runtime": runtime,
              "emulator": emulator}
    for key, value in kwargs.items():
        key = aliases.get(key, key)
        if key in groups and groups[key] is None:
            groups[key] = value
        elif key in groups:
            raise ValueError(f"Duplicate identity argument: {key}")
        else:
            raise TypeError(f"Unexpected source_identity argument: {key}")
    if isinstance(paths, dict) and any(key in paths for key in (
            "source", "sources", "lexical", "license", "licenses", "input", "inputs",
            "split", "splits", "labels", "model", "models", "prompt", "prompts")):
        nested = dict(paths)
        paths = nested.pop("source", nested.pop("sources", None))
        for key, value in nested.items():
            target = {"license": "licenses", "input": "inputs", "split": "splits",
                      "model": "models", "prompt": "prompts"}.get(key, key)
            if target in groups and groups[target] is None:
                groups[target] = value
            elif target in groups:
                groups[target] = groups[target] or value
            else:
                raise TypeError(f"Unexpected identity group: {key}")

    source = _file_group(root, paths, commit=commit, require_commit=True, canonical=True,
                         expected_key="source")
    lexical_group = _file_group(root, groups["lexical"], canonical=False,
                                expected_key="lexical")
    license_group = _file_group(root, groups["licenses"], canonical=False,
                                expected_key="license")
    input_group = _file_group(root, groups["inputs"], canonical=False, expected_key="input")
    split_group = _file_group(root, groups["splits"], canonical=False, expected_key="split")
    label_group = _file_group(root, groups["labels"], canonical=False, expected_key="labels")
    prompt_group = _prompt_group(root, groups["prompts"])
    model_identities = _identities(groups["models"], "model")
    runtime_spec = groups["runtime"]
    if groups["emulator"] is not None:
        if isinstance(runtime_spec, (str, Path)):
            runtime_spec = {"koreader": runtime_spec}
        runtime_spec = dict(runtime_spec or {})
        runtime_spec.setdefault("emulator", groups["emulator"])
    observed_runtime = runtime_identity(runtime_spec)
    expected_runtime = runtime_spec.get("expected") if isinstance(runtime_spec, dict) else None
    if expected_runtime:
        validate_runtime(expected_runtime, observed_runtime)

    manifest = {
        "schema": SCHEMA,
        "hash_policy": HASH_POLICY,
        "raw_hash_policy": RAW_HASH_POLICY,
        "repository": str(root),
        "commit": commit,
        "tree": tree,
        "source": source,
        "sources": source["files"],
        "source_sha256": {name: record["canonical_sha256"]
                          for name, record in source["files"].items()},
        "normalized_source_sha256": _combined_hash(source),
        "lexical": lexical_group,
        "lexical_source_sha256": {name: record["sha256"]
                                  for name, record in lexical_group["files"].items()},
        "license": license_group,
        "license_sha256": {name: record["sha256"]
                           for name, record in license_group["files"].items()},
        "input": input_group,
        "input_sha256": {name: record["sha256"]
                          for name, record in input_group["files"].items()},
        "split": split_group,
        "split_sha256": {name: record["sha256"]
                          for name, record in split_group["files"].items()},
        "labels": label_group,
        "label_sha256": {name: record["sha256"]
                          for name, record in label_group["files"].items()},
        "model": {"identities": model_identities,
                  "verification": "declared_metadata_only"},
        "prompt": prompt_group,
        "runtime": observed_runtime,
    }
    if expected_runtime is not None:
        manifest["expected_runtime"] = expected_runtime
    manifest["identity_sha256"] = _object_sha256(manifest)
    return manifest


def prediction_content_sha256(artifact):
    if not isinstance(artifact, dict):
        raise ValueError("Prediction artifact must be a JSON object")
    payload = {key: value for key, value in artifact.items()
               if key not in {"content_sha256", "artifact_sha256"}}
    return _object_sha256(payload)


def _hash_alias(expected, keys, label):
    present = [key for key in keys if key in expected]
    if not present:
        return None
    values = [expected[key] for key in present]
    if any(value != values[0] for value in values[1:]):
        raise ValueError(f"Conflicting {label} SHA-256 aliases")
    return _required_sha256(values[0], f"Expected {label} SHA-256")


def _expected_hashes(expected_hash):
    if isinstance(expected_hash, str):
        return _required_sha256(expected_hash, "Expected common config SHA-256"), None, None
    if not isinstance(expected_hash, dict):
        raise ValueError("Expected prediction hash must be a SHA-256 string or identity mapping")
    common = _hash_alias(expected_hash, (
        "common_config_sha256", "config_sha256", "frozen_config_sha256", "common_sha256"),
        "common config")
    content = _hash_alias(expected_hash, ("content_sha256", "prediction_sha256"), "content")
    raw = _hash_alias(expected_hash, ("artifact_sha256", "raw_sha256", "file_sha256"),
                      "raw artifact")
    if common is None and content is None and raw is None:
        raise ValueError(
            "Expected prediction hash does not name a common config, content or raw hash")
    return common, content, raw


def prediction_key_parts(key):
    """Return the method, policy and optional registered-point ID of a receipt key."""
    if not isinstance(key, str) or not key:
        raise ValueError("Prediction method must be a nonempty string")
    method, marker, point = key.partition("#")
    if marker and not re.fullmatch(r"[A-Za-z0-9_.-]+", point):
        raise ValueError(f"Invalid prediction point ID: {key}")
    for separator in ("/", ":"):
        if separator in method:
            base, policy = method.split(separator, 1)
            if not base or not policy:
                raise ValueError(f"Invalid method/policy key: {key}")
            return base, policy, point if marker else None
    if marker:
        raise ValueError(f"Prediction point requires a method/policy key: {key}")
    return method, None, None


def _method_parts(method):
    base, policy, _ = prediction_key_parts(method)
    return base, policy


def _validate_point_binding(method, artifact):
    _, _, point = prediction_key_parts(method)
    if point is None:
        if "point_id" in artifact:
            raise ValueError("Main prediction must not declare a point ID")
    elif artifact.get("point_id") != point:
        raise ValueError(f"Prediction point ID does not match key: {method}")


def _base_method(method):
    return _method_parts(method)[0]


def _artifact_policy(artifact):
    policy = artifact.get("policy")
    if policy is None:
        policy = artifact.get("arm")
    if policy is None and isinstance(artifact.get("config"), dict):
        policy = artifact["config"].get("policy")
    return policy


def seal_prediction(method, results, *, config, common_config_sha256, runtime_identity=None,
                    extra=None):
    """Build a hash-bound prediction artifact.

    ``method`` may be ``name``, ``name/policy`` or ``name/policy#point_id``.
    """
    base, policy, point = prediction_key_parts(method)
    common_config_sha256 = _required_sha256(common_config_sha256, "common_config_sha256")
    if not isinstance(config, dict):
        raise ValueError("Prediction config must be a mapping")
    artifact = {
        "schema": PREDICTION_SCHEMA,
        "method": base,
        "config": config,
        "config_sha256": _object_sha256(config),
        "common_config_sha256": common_config_sha256,
        "results": results,
    }
    if policy is not None:
        artifact["policy"] = policy
    if point is not None:
        artifact["point_id"] = point
    if runtime_identity is not None:
        if not isinstance(runtime_identity, dict):
            raise ValueError("Prediction runtime identity must be a mapping")
        runtime_sha = _required_sha256(runtime_identity.get("identity_sha256"),
                                       "runtime identity_sha256")
        validate_runtime({"identity_sha256": runtime_sha}, runtime_identity)
        artifact["runtime"] = runtime_identity
    if extra:
        for key, value in extra.items():
            if key in artifact or key == "point_id":
                raise ValueError(f"Prediction extra field would replace a bound field: {key}")
            artifact[key] = value
    artifact["content_sha256"] = prediction_content_sha256(artifact)
    return artifact


def _read_json_bytes(path, *, raw_expected=None, require_sidecar=False, label="JSON artifact"):
    path = Path(path)
    raw_bytes = path.read_bytes()
    raw = _sha256_bytes(raw_bytes)
    if raw_expected is not None:
        raw_expected = _required_sha256(raw_expected, f"{label} raw SHA-256")
        if raw != raw_expected:
            raise ValueError(f"{label} bytes differ from the trusted raw digest: {path}")
    sidecar = path.with_suffix(path.suffix + ".sha256")
    if sidecar.is_file():
        recorded = sidecar.read_text(encoding="ascii").strip()
        _required_sha256(recorded, f"{label} sidecar SHA-256")
        if raw != recorded:
            raise ValueError(f"{label} bytes differ from their SHA-256 sidecar: {path}")
    elif require_sidecar and raw_expected is None:
        raise ValueError(f"{label} bytes are not bound: missing SHA-256 sidecar: {path}")
    try:
        value = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"{label} is not valid UTF-8 JSON: {path}: {error}")
    return value, raw


def validate_prediction(method, expected_hash, artifact):
    """Validate a prediction artifact, failing closed on any identity mismatch.

    Mapping artifacts are canonical-content-only.  A raw pin requires file
    input; the file is read once and the same buffer is checked and parsed.
    """
    common, expected_content, expected_raw = _expected_hashes(expected_hash)
    expected = expected_hash if isinstance(expected_hash, dict) else None
    if isinstance(artifact, (str, Path)):
        artifact, _ = _read_json_bytes(
            artifact, raw_expected=expected_raw, require_sidecar=True,
            label="Prediction artifact")
    elif expected_raw is not None:
        raise ValueError("A trusted raw artifact digest requires file input, not a mapping")
    if not isinstance(artifact, dict):
        raise ValueError("Prediction artifact must be a JSON object")
    base, policy = _method_parts(method)
    _validate_point_binding(method, artifact)
    if artifact.get("method") != base:
        raise ValueError(f"Prediction method mismatch: expected {base!r}, "
                         f"found {artifact.get('method')!r}")
    if policy is not None and _artifact_policy(artifact) != policy:
        raise ValueError(f"Prediction method/policy mismatch: expected {method!r}, "
                         f"found {_artifact_policy(artifact)!r}")
    if common is not None and artifact.get("common_config_sha256") != common:
        raise ValueError("Prediction common config hash mismatch")
    config_sha = _required_sha256(artifact.get("config_sha256"), "Prediction config_sha256")
    if config_sha != _object_sha256(artifact.get("config")):
        raise ValueError("Prediction config hash mismatch: config bytes were altered")
    content_sha = _required_sha256(artifact.get("content_sha256"),
                                    "Prediction content_sha256")
    if prediction_content_sha256(artifact) != content_sha:
        raise ValueError("Prediction content hash mismatch: artifact content was altered")
    if expected_content is not None and content_sha != expected_content:
        raise ValueError("Prediction content hash mismatch")
    if expected is not None:
        runtime_expected = expected.get("runtime")
        if runtime_expected is None:
            runtime_expected = expected.get("runtime_identity")
        if isinstance(runtime_expected, str):
            runtime_expected = {"identity_sha256": runtime_expected}
        if expected.get("runtime_identity_sha256") is not None:
            runtime_expected = dict(runtime_expected or {})
            runtime_expected["identity_sha256"] = expected["runtime_identity_sha256"]
        if runtime_expected is not None:
            if not isinstance(artifact.get("runtime"), dict):
                raise ValueError("Prediction runtime identity is missing")
            validate_runtime(runtime_expected, artifact["runtime"])
        for key in ("method", "schema"):
            if expected.get(key) is not None and artifact.get(key) != expected[key]:
                raise ValueError(f"Prediction {key} mismatch")
    return None


def frozen_config_sha256(config):
    """Hash evaluator config without receipt/auth transport fields."""
    if not isinstance(config, dict):
        raise ValueError("Frozen config must be a mapping")
    return _object_sha256(_bound_config(config))


def _bound_config(config):
    if not isinstance(config, dict):
        raise ValueError("Frozen config must be a mapping")
    return {key: value for key, value in config.items()
            if key not in FROZEN_CONFIG_AUTH_FIELDS}


def _capture_index_binding(index):
    """Validate a real study_v2 capture index and derive phase-1 final sets."""
    _require_mapping(index, "phase-1 final capture index")
    if index.get("schema") != CAPTURE_INDEX_SCHEMA:
        raise ValueError("Phase-1 final index schema mismatch")
    captures = index.get("captures")
    rows = index.get("rows")
    if not isinstance(captures, list) or not isinstance(rows, list):
        raise ValueError("Phase-1 final index is missing captures or rows")
    if index.get("complete") is not True:
        raise ValueError("Phase-1 final index is not complete")
    if index.get("missing_required"):
        raise ValueError("Phase-1 final index has missing required captures")
    index_sha = _required_sha256(index.get("index_sha256"),
                                 "phase1_final_index_sha256")
    from tools.wsd.capture_index_identity import capture_index_digest
    computed = capture_index_digest(index)
    if computed != index_sha:
        raise ValueError("Phase-1 final index digest does not match its captures/rows")
    if index.get("config_sha256") is not None:
        _required_sha256(index["config_sha256"], "phase-1 final index config_sha256")
    final_captures = [capture for capture in captures
                      if isinstance(capture, dict) and capture.get("role") == "final"
                      and _int_field(capture.get("phase", 0), "capture phase") == 1]
    if not final_captures:
        raise ValueError("Phase-1 final index has no phase-1 final capture")
    final_capture_hashes = set()
    for capture in final_captures:
        final_capture_hashes.add(_required_sha256(
            capture.get("sha256"), "phase-1 final capture sha256"))
        if capture.get("status") not in _PASSING:
            raise ValueError("Phase-1 final capture is not passing")
    for capture in captures:
        if not isinstance(capture, dict):
            raise ValueError("Phase-1 final index captures must be mappings")
        capture_rows = [row for row in rows
                        if isinstance(row, dict)
                        and row.get("capture_role") == capture.get("role")
                        and _int_field(row.get("capture_phase", 0),
                                       "row capture phase") == _int_field(
                                           capture.get("phase", 0), "capture phase")
                        and row.get("capture_sha256") == capture.get("sha256")]
        if "row_count" in capture:
            declared_rows = _int_field(capture.get("row_count"), "capture row_count")
            if declared_rows != len(capture_rows):
                raise ValueError("Phase-1 final capture row_count does not match rows")
    row_capture_hashes = set()
    case_hashes = set()
    occurrence_ids = set()
    passage_hashes = set()
    found_final_row = False
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Phase-1 final index rows must be mappings")
        if row.get("passages") or _passage_texts(row):
            raise ValueError("Phase-1 final index must not contain raw passages")
        if row.get("capture_role") != "final" or _int_field(
                row.get("capture_phase", 0), "row capture phase") != 1:
            continue
        found_final_row = True
        row_capture = _required_sha256(row.get("capture_sha256"),
                                       "phase-1 final row capture sha256")
        if row_capture not in final_capture_hashes:
            raise ValueError("Phase-1 final row does not match a final capture")
        row_capture_hashes.add(row_capture)
        row_to_capture = {
            "capture_index": "index",
            "capture_role": "role",
            "capture_phase": "phase",
            "capture_path": "path",
            "capture_sha256": "sha256",
        }
        declared = {capture_key: row[row_key]
                    for row_key, capture_key in row_to_capture.items() if row_key in row}
        if declared:
            matching = [capture for capture in final_captures
                        if all(capture.get(key) == value
                               for key, value in declared.items())]
            if not matching:
                raise ValueError("Phase-1 final row capture metadata does not match its capture")
        case_hashes.add(_object_sha256(row))
        for key in ("occurrence_id", "case_id", "candidate_id", "review_id"):
            if row.get(key) is not None:
                occurrence_ids.add(str(row[key]))
        for key in ("exact_all", "normalized_all"):
            values = row.get(key) or []
            if not isinstance(values, list):
                raise ValueError(f"Phase-1 final row {key} must be a list")
            for value in values:
                passage_hashes.add(_required_sha256(value, f"phase-1 final {key} digest"))
    if not found_final_row:
        raise ValueError("Phase-1 final index has no phase-1 final rows")
    return {
        "phase1_final_index": index,
        "phase1_final_index_sha256": index_sha,
        "phase1_final_capture_sha256": sorted(final_capture_hashes),
        "phase1_final_row_capture_sha256": sorted(row_capture_hashes),
        "phase1_final_case_sha256": sorted(case_hashes),
        "phase1_final_occurrence_ids": sorted(occurrence_ids),
        "phase1_final_passage_sha256": sorted(passage_hashes),
    }


def _phase1_hashes(values):
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple, set)):
        raise ValueError("phase1_final_hashes must be a sequence of SHA-256 digests")
    result = []
    for value in values:
        _required_sha256(value, "phase-1 final hash")
        if value not in result:
            result.append(value)
    return sorted(result)


def _source_binding(source):
    _require_mapping(source, "source identity")
    if source.get("schema") != SCHEMA:
        raise ValueError("Source identity schema mismatch")
    identity_sha = _required_sha256(source.get("identity_sha256"),
                                    "source identity_sha256")
    recomputed = _object_sha256({key: value for key, value in source.items()
                                 if key != "identity_sha256"})
    if identity_sha != recomputed:
        raise ValueError("Source identity digest does not match its fields")
    commit = source.get("commit")
    tree = source.get("tree")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ValueError("Source identity commit is invalid")
    if not isinstance(tree, str) or not _COMMIT.fullmatch(tree):
        raise ValueError("Source identity tree is invalid")
    source_hashes = source.get("source_sha256")
    if not isinstance(source_hashes, dict) or not source_hashes:
        raise ValueError("Source identity is missing source hashes")
    for digest in source_hashes.values():
        _required_sha256(digest, "source_sha256 digest")
    normalized = _required_sha256(source.get("normalized_source_sha256"),
                                  "normalized_source_sha256")
    runtime = source.get("runtime")
    if not isinstance(runtime, dict):
        raise ValueError("Source identity is missing runtime identity")
    runtime_sha = _required_sha256(runtime.get("identity_sha256"),
                                   "runtime identity_sha256")
    validate_runtime({"identity_sha256": runtime_sha}, runtime)
    binding = {
        "source_identity_sha256": identity_sha,
        "source_commit": commit,
        "source_tree": tree,
        "source_sha256": source_hashes,
        "normalized_source_sha256": normalized,
        "runtime_identity_sha256": runtime_sha,
    }
    for name in ("lexical_source_sha256", "input_sha256", "split_sha256", "label_sha256"):
        values = source.get(name)
        if not isinstance(values, dict):
            raise ValueError(f"Source identity {name} must be a mapping")
        for digest in values.values():
            _required_sha256(digest, f"{name} digest")
        binding[name] = values
    return binding


def _inventory_bundle_spec(value):
    if isinstance(value, dict):
        runtime = value.get("runtime_path", value.get("runtime"))
        metadata = value.get("metadata_path", value.get("metadata"))
        if runtime is None or metadata is None:
            raise ValueError("Inventory bundle needs runtime and metadata paths")
        return runtime, metadata
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return value[0], value[1]
    raise ValueError("Inventory bundle must be a runtime/metadata mapping or pair")


def _verify_inventory_bundle(value):
    runtime, metadata = _inventory_bundle_spec(value)
    try:
        from tools.wsd import inventory_v2
    except ImportError as error:
        raise ValueError(f"Inventory bundle validator is unavailable: {error}")
    inventory, completion = inventory_v2.validate_inventory_bundle(
        runtime, metadata, with_evidence=True)
    runtime = Path(runtime)
    metadata = Path(metadata)
    marker = Path(str(runtime) + ".complete.json")
    binding = {
        "schema": "lexiread-wsd-inventory-bundle-binding-v2",
        "runtime_path": str(runtime),
        "metadata_path": str(metadata),
        "completion_path": str(marker),
        "runtime_sha256": _file_sha256(runtime),
        "metadata_sha256": _file_sha256(metadata),
        "completion_sha256": _file_sha256(marker),
        "inventory_id": inventory.get("inventory_id"),
        "inventory_sha256": _object_sha256(inventory),
        "completion": completion,
        "verification": "inventory_v2.validate_inventory_bundle",
    }
    if binding["inventory_id"] != completion.get("inventory_id"):
        raise ValueError("Verified inventory bundle identity mismatch")
    return inventory, binding


def _load_prediction_binding(value, method):
    """Return (artifact, raw_digest_or_None) from a mapping or one file read."""
    raw_pin = None
    if isinstance(value, dict) and "artifact" in value:
        wrapper = value
        value = wrapper.get("artifact")
        for key in ("artifact_sha256", "raw_sha256"):
            if key in wrapper:
                if raw_pin is not None and wrapper[key] != raw_pin:
                    raise ValueError(f"Conflicting raw prediction pins for {method}")
                raw_pin = _required_sha256(wrapper[key],
                                           f"prediction artifact_sha256 for {method}")
    if isinstance(value, (str, Path)):
        artifact, raw = _read_json_bytes(
            value, raw_expected=raw_pin, require_sidecar=True,
            label=f"Prediction artifact for {method}")
        return artifact, raw
    if raw_pin is not None:
        raise ValueError(f"Prediction raw bytes are required for {method}")
    if not isinstance(value, dict):
        raise ValueError(f"Prediction binding for {method} must be an artifact or path")
    if value.get("artifact_sha256") is not None:
        raise ValueError(f"Prediction raw bytes are required for {method}")
    return value, None


def _seal_prediction_bindings(predictions, *, frozen_config, runtime_sha):
    if not isinstance(predictions, dict) or not predictions:
        raise ValueError("Freeze receipt requires at least one prediction binding")
    bindings = {}
    for method, value in predictions.items():
        base, policy = _method_parts(method)
        artifact, raw = _load_prediction_binding(value, method)
        if not isinstance(artifact, dict):
            raise ValueError(f"Prediction binding for {method} must be a JSON object")
        _validate_point_binding(method, artifact)
        if artifact.get("method") != base:
            raise ValueError(f"Prediction method binding mismatch: {method}")
        if policy is not None and _artifact_policy(artifact) != policy:
            raise ValueError(f"Prediction method/policy binding mismatch: {method}")
        content = _required_sha256(artifact.get("content_sha256"),
                                   f"prediction content_sha256 for {method}")
        if prediction_content_sha256(artifact) != content:
            raise ValueError(f"Prediction content hash is invalid: {method}")
        config_sha = _required_sha256(artifact.get("config_sha256"),
                                      f"prediction config_sha256 for {method}")
        if config_sha != _object_sha256(artifact.get("config")):
            raise ValueError(f"Prediction config hash is invalid: {method}")
        common = _required_sha256(artifact.get("common_config_sha256"),
                                  f"prediction common_config_sha256 for {method}")
        if common != frozen_config:
            raise ValueError(f"Prediction common config does not match the freeze: {method}")
        runtime = artifact.get("runtime")
        if not isinstance(runtime, dict):
            raise ValueError(f"Prediction runtime identity is required for {method}")
        runtime_sha_actual = _required_sha256(
            runtime.get("identity_sha256"), f"prediction runtime identity for {method}")
        validate_runtime({"identity_sha256": runtime_sha_actual}, runtime)
        if runtime_sha_actual != runtime_sha:
            raise ValueError(f"Prediction runtime does not match the freeze: {method}")
        binding = {
            "content_sha256": content,
            "config_sha256": config_sha,
            "common_config_sha256": common,
            "runtime_identity_sha256": runtime_sha_actual,
        }
        if raw is not None:
            binding["artifact_sha256"] = raw
        bindings[method] = binding
    return bindings


def _optional_binding(value, label):
    if value is None:
        return {}
    _require_mapping(value, label)
    return {label: value, label + "_sha256": _object_sha256(value)}


def seal_freeze_receipt(*, custodian, config, source, predictions, phase, split,
                        cases, scorer=None, inventory=None, subset=None, policy=None,
                        final_custodian=None, phase1_final_hashes=None,
                        phase1_final_index=None, phase1_final_index_sha256=None,
                        inventory_bundle=None, require_inventory_bundle=False,
                        require_complete=True, extra=None):
    """Seal a custodian-issued freeze receipt over exact study artifacts.

    ``source`` must be a source_identity manifest.  ``predictions`` maps exact
    method or method/policy keys to sealed artifacts or JSON files.  Phase 2
    requires a real phase-1 final capture index and its separately supplied
    trusted ``phase1_final_index_sha256`` pin; a bare hash list is not a
    substitute.  ``require_complete`` requires scorer, inventory, subset and
    policy objects; it is intended for real freezes, not synthetic fixtures.
    """
    if phase not in {"phase1", "phase2"}:
        raise ValueError("Freeze receipt phase must be phase1 or phase2")
    if split not in {"development", "validation", "final"}:
        raise ValueError("Freeze receipt split must be development, validation or final")
    _require_mapping(custodian, "custodian")
    if not custodian.get("id"):
        raise ValueError("Freeze receipt requires a custodian id")
    if split == "final":
        _require_mapping(final_custodian, "final custodian")
        if not final_custodian.get("id"):
            raise ValueError("Final freeze receipt requires a final custodian id")
        if final_custodian.get("id") == custodian.get("id"):
            raise ValueError("Final custodian must be independent of the tuning custodian")
        if final_custodian.get("independent") is not True:
            raise ValueError("Final custodian must be explicitly independent")
    _require_mapping(config, "frozen config")
    if not isinstance(cases, (dict, list)):
        raise ValueError("cases must be a mapping or list")
    source_binding = _source_binding(source)
    bound_config = _bound_config(config)
    frozen_config = frozen_config_sha256(config)

    objects = {}
    for name, value in (("scorer", scorer), ("subset", subset), ("policy", policy)):
        objects.update(_optional_binding(value, name))
    bundle_spec = inventory_bundle
    if bundle_spec is None and isinstance(inventory, dict) and (
            "runtime_path" in inventory or "metadata_path" in inventory
            or ("runtime" in inventory and "metadata" in inventory
                and isinstance(inventory.get("runtime"), (str, Path))
                and isinstance(inventory.get("metadata"), (str, Path)))):
        bundle_spec = inventory
    if bundle_spec is not None:
        verified_inventory, bundle_binding = _verify_inventory_bundle(bundle_spec)
        if inventory is not None and inventory is not bundle_spec:
            _require_mapping(inventory, "inventory")
            if _object_sha256(inventory) != bundle_binding["inventory_sha256"]:
                raise ValueError("Inventory object does not match the verified bundle")
        objects["inventory"] = verified_inventory
        objects["inventory_sha256"] = _object_sha256(verified_inventory)
        objects["inventory_bundle"] = bundle_binding
    elif inventory is not None:
        objects.update(_optional_binding(inventory, "inventory"))
    if require_inventory_bundle and "inventory_bundle" not in objects:
        raise ValueError("A verified inventory bundle is required")
    if require_complete:
        missing = [name for name in ("scorer", "inventory", "subset", "policy")
                   if name not in objects]
        if missing:
            raise ValueError(f"Complete freeze receipt is missing: {', '.join(missing)}")
    if phase == "phase2" and require_complete:
        frozen_coverage_minimum(config)

    if phase == "phase2":
        if phase1_final_index is None:
            raise ValueError("Phase-2 freeze requires the phase-1 final capture index")
        if phase1_final_index_sha256 is None:
            raise ValueError("Phase-2 freeze requires a trusted phase-1 final index digest")
        phase1_final_index_sha256 = _required_sha256(
            phase1_final_index_sha256, "phase1_final_index_sha256")
        phase1_index = _capture_index_binding(phase1_final_index)
        if phase1_index["phase1_final_index_sha256"] != phase1_final_index_sha256:
            raise ValueError("Phase-1 final index does not match its trusted digest")
    elif phase1_final_index is not None:
        phase1_index = _capture_index_binding(phase1_final_index)
        if phase1_final_index_sha256 is not None:
            phase1_final_index_sha256 = _required_sha256(
                phase1_final_index_sha256, "phase1_final_index_sha256")
            if phase1_index["phase1_final_index_sha256"] != phase1_final_index_sha256:
                raise ValueError("Phase-1 final index does not match its trusted digest")
    else:
        if phase1_final_index_sha256 is not None:
            raise ValueError("A phase-1 final index digest requires the index")
        phase1_index = {}

    if phase == "phase2":
        guard = dict(source_binding)
        guard["cases_sha256"] = _object_sha256(cases)
        guard["phase1_final_sha256"] = _phase1_hashes(phase1_final_hashes)
        _phase1_used(guard, phase1_index, cases)
    bindings = _seal_prediction_bindings(
        predictions, frozen_config=frozen_config,
        runtime_sha=source_binding["runtime_identity_sha256"])
    receipt = {
        "schema": FREEZE_RECEIPT_SCHEMA,
        "hash_policy": FREEZE_RECEIPT_HASH_POLICY,
        "phase": phase,
        "split": split,
        "custodian": dict(custodian),
        "final_custodian": dict(final_custodian) if final_custodian else None,
        "config": bound_config,
        "config_sha256": _object_sha256(bound_config),
        "frozen_config_sha256": frozen_config,
        **objects,
        **source_binding,
        "cases": cases,
        "cases_sha256": _object_sha256(cases),
        "predictions": bindings,
        "phase1_final_sha256": _phase1_hashes(phase1_final_hashes),
        **phase1_index,
        "assurance": {
            "receipt_integrity": "trusted_external_digest_required",
            "model_identity": "declared_metadata_only",
            "custodian_independence": "declared_metadata_only",
            "inventory_binding": "verified_bundle" if "inventory_bundle" in objects
                               else "declared_object",
        },
    }
    if extra:
        for key, value in extra.items():
            if key in receipt:
                raise ValueError(f"Freeze receipt extra field would replace a bound field: {key}")
            receipt[key] = value
    receipt["receipt_sha256"] = _object_sha256(receipt)
    return receipt


def _assert_digest(actual, expected, label):
    if actual != expected:
        raise ValueError(f"Freeze receipt {label} mismatch")


def _receipt_digest(expected):
    present = [key for key in ("receipt_sha256", "freeze_receipt_sha256") if key in expected]
    if not present:
        raise ValueError(
            "A trusted external receipt_sha256 is required; a bare string is insufficient")
    values = [expected[key] for key in present]
    if any(value != values[0] for value in values[1:]):
        raise ValueError("Conflicting trusted freeze receipt digest aliases")
    return _required_sha256(values[0], "expected receipt_sha256")


def _case_rows(cases):
    if isinstance(cases, list):
        return cases
    if isinstance(cases, dict):
        for key in ("cases", "records"):
            if isinstance(cases.get(key), list):
                return cases[key]
        if any(key in cases for key in ("case_id", "candidate_id", "occurrence_id", "review_id")):
            return [cases]
    raise ValueError("cases must be a list or contain a case list")


def _normalize_passage(text):
    folded = unicodedata.normalize("NFKC", text).casefold()
    folded = folded.replace("\u2019", "'").replace("\u2018", "'")
    return " ".join(re.findall(r"[^\W_]+", folded, flags=re.UNICODE))


def _passage_texts(value):
    texts = []
    if not isinstance(value, dict):
        return texts
    for key in ("offline_excerpt", "sentence", "context", "excerpt", "passage",
                "target_sentence", "text"):
        item = value.get(key)
        if isinstance(item, str) and item.strip() and item not in texts:
            texts.append(item)
    native = value.get("native")
    if isinstance(native, dict):
        for item in _passage_texts(native):
            if item not in texts:
                texts.append(item)
    return texts


def _phase1_used(receipt, index_binding, actual_cases):
    used = set()
    for name in ("input_sha256", "split_sha256", "label_sha256"):
        used.update(receipt[name].values())
    used.add(receipt["cases_sha256"])
    final_captures = set(index_binding["phase1_final_capture_sha256"])
    final_row_captures = set(index_binding["phase1_final_row_capture_sha256"])
    if used.intersection(receipt.get("phase1_final_sha256") or []):
        raise ValueError("Phase-1 final data is off limits for phase-2 tuning")
    if used.intersection(final_captures) or used.intersection(final_row_captures):
        raise ValueError("Phase-1 final data is off limits for phase-2 tuning")
    case_hashes = set(index_binding["phase1_final_case_sha256"])
    occurrence_ids = set(index_binding["phase1_final_occurrence_ids"])
    passages = set(index_binding["phase1_final_passage_sha256"])
    for row in _case_rows(actual_cases):
        if not isinstance(row, dict):
            raise ValueError("cases must contain only mappings")
        if _object_sha256(row) in case_hashes:
            raise ValueError("Phase-1 final data is off limits for phase-2 tuning")
        aliases = {str(row.get(key)) for key in (
            "occurrence_id", "case_id", "candidate_id", "review_id") if row.get(key) is not None}
        if aliases.intersection(occurrence_ids):
            raise ValueError("Phase-1 final data is off limits for phase-2 tuning")
        for key in ("capture_sha256", "source_sha256", "raw_sha256"):
            value = row.get(key)
            if isinstance(value, str) and (value in final_captures or value in final_row_captures):
                raise ValueError("Phase-1 final data is off limits for phase-2 tuning")
        fingerprints = set()
        for key in ("exact_all", "normalized_all"):
            values = row.get(key) or []
            if isinstance(values, list):
                fingerprints.update(value for value in values if isinstance(value, str))
        for text in _passage_texts(row):
            fingerprints.add(_sha256_bytes(text.encode("utf-8")))
            normalized = _normalize_passage(text)
            if normalized:
                fingerprints.add(_sha256_bytes(normalized.encode("utf-8")))
        if fingerprints.intersection(passages):
            raise ValueError("Phase-1 final data is off limits for phase-2 tuning")


def _validate_inventory_binding_shape(binding):
    _require_mapping(binding, "inventory bundle binding")
    for key in ("runtime_sha256", "metadata_sha256", "completion_sha256", "inventory_sha256"):
        _required_sha256(binding.get(key), f"inventory bundle {key}")
    if not binding.get("inventory_id"):
        raise ValueError("Inventory bundle binding is missing inventory_id")


def validate_freeze_receipt(expected, receipt, *, config=None, source=None,
                            predictions=None, cases=None, phase1_final_index=None,
                            phase1_final_index_sha256=None, inventory_bundle=None,
                            require_inventory_bundle=False, require_complete=False):
    """Validate a receipt against trusted pins and optional actual artifacts.

    ``expected`` must contain a trusted external ``receipt_sha256`` (or
    ``freeze_receipt_sha256``).  With ``require_complete=True`` this is full
    live verification: config, source, predictions, cases and (for phase 2)
    the phase-1 final index plus its independent digest pin are mandatory.
    Without it, the call authenticates the envelope and any supplied bindings;
    it does not prove that live artifacts match the freeze.
    """
    if isinstance(expected, str) or not isinstance(expected, dict):
        raise ValueError("A trusted freeze receipt digest mapping is required, not a bare string")
    trusted_receipt_digest = _receipt_digest(expected)
    if require_complete:
        missing = [name for name, value in (("config", config), ("source", source),
                                            ("predictions", predictions), ("cases", cases))
                   if value is None]
        if missing:
            raise ValueError(f"Complete freeze verification requires: {', '.join(missing)}")
    if isinstance(receipt, (str, Path)):
        receipt, _ = _read_json_bytes(receipt, require_sidecar=False,
                                      label="Freeze receipt")
    _require_mapping(receipt, "freeze receipt")
    if receipt.get("schema") != FREEZE_RECEIPT_SCHEMA:
        raise ValueError("Freeze receipt schema mismatch")
    stored_digest = _required_sha256(receipt.get("receipt_sha256"), "receipt_sha256")
    recomputed = _object_sha256({key: value for key, value in receipt.items()
                                 if key != "receipt_sha256"})
    if stored_digest != recomputed:
        raise ValueError("Freeze receipt digest does not match its fields")
    _assert_digest(stored_digest, trusted_receipt_digest, "trusted digest")
    for key in ("config_sha256", "frozen_config_sha256", "source_identity_sha256",
                "source_sha256", "runtime_identity_sha256", "lexical_source_sha256",
                "input_sha256", "split_sha256", "label_sha256", "cases_sha256",
                "predictions", "scorer_sha256", "inventory_sha256", "subset_sha256",
                "policy_sha256", "phase1_final_sha256", "phase1_final_index",
                "phase1_final_index_sha256", "inventory_bundle"):
        if key in expected:
            _assert_digest(receipt.get(key), expected[key], key)
    if receipt.get("phase") not in {"phase1", "phase2"}:
        raise ValueError("Freeze receipt phase is invalid")
    if receipt.get("split") not in {"development", "validation", "final"}:
        raise ValueError("Freeze receipt split is invalid")
    custodian = receipt.get("custodian")
    if not isinstance(custodian, dict) or not custodian.get("id"):
        raise ValueError("Freeze receipt custodian is invalid")
    if receipt["split"] == "final":
        final_custodian = receipt.get("final_custodian")
        if not isinstance(final_custodian, dict) or not final_custodian.get("id"):
            raise ValueError("Final custody is missing from the freeze receipt")
        if final_custodian.get("independent") is not True:
            raise ValueError("Final custodian must be explicitly independent")
        if final_custodian.get("id") == custodian.get("id"):
            raise ValueError("Final custodian must be independent of the tuning custodian")

    actual_config = receipt.get("config") if config is None else config
    _require_mapping(actual_config, "frozen config")
    bound_actual_config = _bound_config(actual_config)
    _assert_digest(_object_sha256(bound_actual_config), receipt.get("config_sha256"), "config")
    _assert_digest(frozen_config_sha256(actual_config), receipt.get("frozen_config_sha256"),
                   "frozen config")
    actual_cases = receipt.get("cases") if cases is None else cases
    if not isinstance(actual_cases, (dict, list)):
        raise ValueError("cases must be a mapping or list")
    _assert_digest(_object_sha256(actual_cases), receipt.get("cases_sha256"), "cases")
    for name in ("scorer", "inventory", "subset", "policy"):
        digest = receipt.get(name + "_sha256")
        if digest is None:
            if require_complete:
                raise ValueError(f"Complete freeze verification is missing {name}")
            continue
        value = receipt.get(name)
        _require_mapping(value, name)
        _assert_digest(_object_sha256(value), digest, name)

    if source is not None:
        binding = _source_binding(source)
        for key, value in binding.items():
            _assert_digest(value, receipt.get(key), key)
    source_commit = receipt.get("source_commit")
    source_tree = receipt.get("source_tree")
    if not isinstance(source_commit, str) or not _COMMIT.fullmatch(source_commit):
        raise ValueError("Freeze receipt source commit is invalid")
    if not isinstance(source_tree, str) or not _COMMIT.fullmatch(source_tree):
        raise ValueError("Freeze receipt source tree is invalid")
    for key in ("config_sha256", "frozen_config_sha256", "cases_sha256"):
        _required_sha256(receipt.get(key), key)
    _required_sha256(receipt.get("source_identity_sha256"), "source_identity_sha256")
    _required_sha256(receipt.get("runtime_identity_sha256"), "runtime_identity_sha256")
    if not isinstance(receipt.get("source_sha256"), dict) or not receipt["source_sha256"]:
        raise ValueError("Freeze receipt is missing source hashes")
    for digest in receipt["source_sha256"].values():
        _required_sha256(digest, "source_sha256 digest")
    for name in ("lexical_source_sha256", "input_sha256", "split_sha256", "label_sha256"):
        value = receipt.get(name)
        if not isinstance(value, dict):
            raise ValueError(f"Freeze receipt {name} must be a mapping")
        for digest in value.values():
            _required_sha256(digest, f"{name} digest")

    receipt_bundle = receipt.get("inventory_bundle")
    if receipt_bundle is not None:
        _validate_inventory_binding_shape(receipt_bundle)
        if require_complete or inventory_bundle is not None or require_inventory_bundle:
            if inventory_bundle is None:
                raise ValueError("Live inventory bundle artifacts are required")
            _, live_bundle = _verify_inventory_bundle(inventory_bundle)
            _assert_digest(live_bundle, receipt_bundle, "inventory bundle")
    elif require_inventory_bundle:
        raise ValueError("Freeze receipt does not bind a verified inventory bundle")

    bindings = receipt.get("predictions")
    if not isinstance(bindings, dict) or not bindings:
        raise ValueError("Freeze receipt has no prediction bindings")
    for method, binding in bindings.items():
        _method_parts(method)
        if not isinstance(binding, dict):
            raise ValueError(f"Invalid prediction binding: {method}")
        _required_sha256(binding.get("content_sha256"),
                         f"prediction content_sha256 for {method}")
        if binding.get("common_config_sha256") != receipt.get("frozen_config_sha256"):
            raise ValueError(f"Prediction common config does not match the freeze: {method}")
        if binding.get("runtime_identity_sha256") != receipt.get("runtime_identity_sha256"):
            raise ValueError(f"Prediction runtime does not match the freeze: {method}")
        if binding.get("config_sha256") is not None:
            _required_sha256(binding["config_sha256"], f"prediction config_sha256 for {method}")
        if binding.get("artifact_sha256") is not None:
            _required_sha256(binding["artifact_sha256"],
                             f"prediction artifact_sha256 for {method}")
    if predictions is not None:
        if not isinstance(predictions, dict) or not predictions:
            raise ValueError("Actual prediction artifacts must be a nonempty mapping")
        if set(predictions) != set(bindings):
            missing = sorted(set(bindings) - set(predictions))
            extra = sorted(set(predictions) - set(bindings))
            raise ValueError(f"Prediction binding keys differ: missing={missing}, extra={extra}")
        for method, actual in predictions.items():
            binding = bindings[method]
            artifact, raw = _load_prediction_binding(actual, method)
            if binding.get("artifact_sha256") is not None:
                if raw is None:
                    raise ValueError(f"Prediction raw bytes are required for {method}")
                _assert_digest(raw, binding["artifact_sha256"],
                               f"prediction bytes for {method}")
            if not isinstance(artifact, dict):
                raise ValueError(f"Actual prediction for {method} must be an artifact")
            _assert_digest(artifact.get("content_sha256"), binding["content_sha256"],
                           f"prediction content for {method}")
            if binding.get("config_sha256") is not None:
                _assert_digest(_object_sha256(artifact.get("config")), binding["config_sha256"],
                               f"prediction config for {method}")
            expected_prediction = {
                "content_sha256": binding["content_sha256"],
                "common_config_sha256": receipt["frozen_config_sha256"],
                "runtime": {"identity_sha256": receipt["runtime_identity_sha256"]},
            }
            validate_prediction(method, expected_prediction, artifact)

    phase1 = _phase1_hashes(receipt.get("phase1_final_sha256"))
    if phase1 != receipt.get("phase1_final_sha256"):
        raise ValueError("Freeze receipt phase-1 final hashes are not canonical")
    if receipt["phase"] == "phase2":
        if receipt.get("phase1_final_index") is None:
            raise ValueError("Phase-2 freeze is missing the phase-1 final capture index")
        receipt_index = _capture_index_binding(receipt["phase1_final_index"])
        if receipt_index["phase1_final_index_sha256"] != receipt.get(
                "phase1_final_index_sha256"):
            raise ValueError("Phase-1 final index hash mismatch")
        if require_complete:
            if phase1_final_index is None or phase1_final_index_sha256 is None:
                raise ValueError(
                    "Complete phase-2 verification requires the live phase-1 final index "
                    "and its trusted digest")
            live_index = _capture_index_binding(phase1_final_index)
            live_pin = _required_sha256(phase1_final_index_sha256,
                                        "phase1_final_index_sha256")
            if live_index["phase1_final_index_sha256"] != live_pin:
                raise ValueError("Phase-1 final index does not match its trusted digest")
            if live_pin != receipt.get("phase1_final_index_sha256"):
                raise ValueError("Phase-1 final index does not match the freeze receipt")
            index_binding = live_index
        else:
            if phase1_final_index is not None:
                live_index = _capture_index_binding(phase1_final_index)
                if live_index["phase1_final_index_sha256"] != receipt.get(
                        "phase1_final_index_sha256"):
                    raise ValueError("Phase-1 final index does not match the freeze receipt")
            if phase1_final_index_sha256 is not None:
                live_pin = _required_sha256(phase1_final_index_sha256,
                                            "phase1_final_index_sha256")
                if live_pin != receipt.get("phase1_final_index_sha256"):
                    raise ValueError("Phase-1 final index does not match the freeze receipt")
            index_binding = receipt_index
        _phase1_used(receipt, index_binding, actual_cases)
    elif receipt.get("phase1_final_index") is not None:
        index_binding = _capture_index_binding(receipt["phase1_final_index"])
        if index_binding["phase1_final_index_sha256"] != receipt.get(
                "phase1_final_index_sha256"):
            raise ValueError("Phase-1 final index hash mismatch")
    return None


def verify_freeze_receipt_envelope(expected, receipt):
    """Authenticate receipt integrity/trusted pin only, not live artifacts."""
    validate_freeze_receipt(expected, receipt, require_complete=False)
    return {
        "scope": "envelope",
        "status": "envelope_verified",
        "receipt_bindings_verified": False,
        "live_artifacts_verified": False,
        "source_reobserved": False,
        "model_identity": "declared_metadata_only",
        "custodian_independence": "declared_metadata_only",
    }


def _source_reobserved(source, observation):
    """Re-observe source checkout/private files/runtime when requested."""
    if observation is None:
        return False
    if not isinstance(observation, dict):
        raise ValueError("source_observation must be a source_identity argument mapping")
    spec = dict(observation)
    repo = spec.pop("repo", None)
    commit = spec.pop("commit", None)
    paths = spec.pop("paths", None)
    if repo is None or commit is None or paths is None:
        raise ValueError("source_observation requires repo, commit and paths")
    observed = source_identity(repo, commit, paths, **spec)
    if observed.get("identity_sha256") != source.get("identity_sha256"):
        raise ValueError("Observed source identity does not match the supplied manifest")
    return True


def _score_authorization_inputs(*, phase, config, source, source_observation, cases, inventory_bundle,
                                phase1_final_index, phase1_final_index_sha256):
    """Observe the exact inputs used to authorize final scoring."""
    if not isinstance(config, (str, Path)) or not isinstance(cases, (str, Path)):
        raise ValueError("Score authorization requires raw config and cases files")
    config_value, config_raw = _read_json_bytes(config, label="Score authorization config")
    cases_value, cases_raw = _read_json_bytes(cases, label="Score authorization cases")
    _require_mapping(config_value, "score authorization config")
    _require_mapping(cases_value, "score authorization cases")
    phase_number = int(phase[-1])
    if (type(config_value.get("phase")) is not int or type(cases_value.get("phase")) is not int
            or config_value["phase"] != phase_number or cases_value["phase"] != phase_number):
        raise ValueError("Score authorization phase differs from the frozen config or cases")
    if cases_value.get("split") != "final":
        raise ValueError("Score authorization cases must be the final split")
    source_binding = _source_binding(source)
    if not _source_reobserved(source, source_observation):
        raise ValueError("Score authorization requires re-observed source and runtime")
    runtime = source.get("runtime", {})
    for name in ("luajit", "koreader"):
        component = runtime.get(name)
        if not isinstance(component, dict) or component.get("available") is not True:
            raise ValueError(f"Score authorization requires available {name} runtime")
    inventory, bundle = _verify_inventory_bundle(inventory_bundle)
    if config_value.get("inventory_id") != inventory.get("inventory_id"):
        raise ValueError("Score authorization inventory_id differs from the verified bundle")
    if config_value.get("inventory_sha256") != bundle["runtime_sha256"]:
        raise ValueError("Score authorization inventory_sha256 differs from the verified bundle")
    index_pin = None
    if phase == "phase2":
        if phase1_final_index is None or phase1_final_index_sha256 is None:
            raise ValueError("Phase-2 score authorization requires the phase-1 final index and pin")
        index = _capture_index_binding(phase1_final_index)
        index_pin = _required_sha256(phase1_final_index_sha256, "phase1_final_index_sha256")
        if index["phase1_final_index_sha256"] != index_pin:
            raise ValueError("Phase-1 final index differs from the trusted digest")
        guard = dict(source_binding)
        guard["cases_sha256"] = _object_sha256(cases_value)
        guard["phase1_final_sha256"] = []
        _phase1_used(guard, index, cases_value)
    elif phase1_final_index is not None or phase1_final_index_sha256 is not None:
        raise ValueError("Phase-1 score authorization does not accept a prior-final index")
    observed = {
        "config_sha256": frozen_config_sha256(config_value),
        "config_raw_sha256": config_raw,
        "cases_sha256": _object_sha256(cases_value),
        "cases_raw_sha256": cases_raw,
        "source_identity_sha256": source_binding["source_identity_sha256"],
        "runtime_identity_sha256": source_binding["runtime_identity_sha256"],
        "inventory_bundle": bundle,
        "phase1_final_index_sha256": index_pin,
    }
    return observed, config_value, cases_value


def seal_score_authorization(*, custodian, final_custodian, phase, split, config, source,
                             source_observation, cases, inventory_bundle, phase1_final_index=None,
                             phase1_final_index_sha256=None):
    """Freeze final scoring inputs before any predictions exist."""
    if phase not in {"phase1", "phase2"} or split != "final":
        raise ValueError("Score authorization requires a phase-1 or phase-2 final split")
    _require_mapping(custodian, "custodian")
    _require_mapping(final_custodian, "final custodian")
    if not custodian.get("id") or not final_custodian.get("id"):
        raise ValueError("Score authorization requires both custodian IDs")
    if final_custodian.get("independent") is not True or final_custodian["id"] == custodian["id"]:
        raise ValueError("Final custodian must be explicitly independent")
    observed, _, _ = _score_authorization_inputs(
        phase=phase, config=config, source=source, source_observation=source_observation, cases=cases,
        inventory_bundle=inventory_bundle, phase1_final_index=phase1_final_index,
        phase1_final_index_sha256=phase1_final_index_sha256)
    authorization = {"schema": "lexiread-wsd-score-authorization-v2", "phase": phase, "split": split,
                     "custodian": custodian, "final_custodian": final_custodian, **observed}
    authorization["authorization_sha256"] = _object_sha256(authorization)
    return authorization


def verify_score_authorization(expected_sha256, authorization, *, config, source, source_observation,
                               cases, inventory_bundle, phase1_final_index=None,
                               phase1_final_index_sha256=None):
    """Verify an externally pinned pre-score authorization against current files."""
    expected_sha256 = _required_sha256(expected_sha256, "trusted score authorization SHA-256")
    _require_mapping(authorization, "score authorization")
    if authorization.get("schema") != "lexiread-wsd-score-authorization-v2":
        raise ValueError("Score authorization schema mismatch")
    stored = _required_sha256(authorization.get("authorization_sha256"), "score authorization SHA-256")
    computed = _object_sha256({key: value for key, value in authorization.items()
                               if key != "authorization_sha256"})
    if stored != computed or stored != expected_sha256:
        raise ValueError("Score authorization digest mismatch")
    if authorization.get("phase") not in {"phase1", "phase2"} or authorization.get("split") != "final":
        raise ValueError("Score authorization phase or split is invalid")
    observed, config_value, cases_value = _score_authorization_inputs(
        phase=authorization["phase"], config=config, source=source, source_observation=source_observation,
        cases=cases, inventory_bundle=inventory_bundle, phase1_final_index=phase1_final_index,
        phase1_final_index_sha256=phase1_final_index_sha256)
    for key, value in observed.items():
        if authorization.get(key) != value:
            raise ValueError(f"Score authorization {key} mismatch")
    return {"authorization_sha256": stored, "common_config_sha256": observed["config_sha256"],
            "runtime_identity_sha256": observed["runtime_identity_sha256"], "source_reobserved": True,
            "config": config_value, "cases": cases_value,
            "model_identity": "declared_metadata_only", "custodian_independence": "declared_metadata_only"}


def verify_freeze_receipt_bindings(expected, receipt, *, config, source, predictions, cases,
                                   phase1_final_index=None, phase1_final_index_sha256=None,
                                   inventory_bundle=None, require_inventory_bundle=False,
                                   source_observation=None):
    """Verify receipt bindings; optionally re-observe source and runtime.

    Passing config/source/predictions/cases/index/bundle proves those supplied
    artifacts match the receipt.  It does not prove the source checkout or
    runtime still match unless ``source_observation`` is supplied.  Only that
    re-observation sets ``source_reobserved`` and ``live_artifacts_verified``.
    """
    validate_freeze_receipt(
        expected, receipt, config=config, source=source, predictions=predictions,
        cases=cases, phase1_final_index=phase1_final_index,
        phase1_final_index_sha256=phase1_final_index_sha256,
        inventory_bundle=inventory_bundle,
        require_inventory_bundle=require_inventory_bundle, require_complete=True)
    reobserved = _source_reobserved(source, source_observation)
    return {
        "scope": "bindings",
        "status": "bindings_verified",
        "receipt_bindings_verified": True,
        "live_artifacts_verified": reobserved,
        "source_reobserved": reobserved,
        "model_identity": "declared_metadata_only",
        "custodian_independence": "declared_metadata_only",
    }


def verify_coverage_bindings(expected, receipt, report, *, report_sha256, config, source,
                             predictions, cases, phase1_final_index,
                             phase1_final_index_sha256, inventory_bundle,
                             source_observation=None):
    """Verify report/receipt/inventory bindings without claiming acceptance.

    ``report`` must be the actual report file and ``report_sha256`` its
    independently trusted raw-byte pin.  The minimum is read from the
    receipt-bound frozen config, never from a caller-supplied threshold.
    Counting and the final ``verified``/acceptance status belong to the
    coverage caller after this function returns.
    """
    report_sha256 = _required_sha256(report_sha256, "trusted report SHA-256")
    report_value, observed_report_sha = _read_json_bytes(
        report, raw_expected=report_sha256, require_sidecar=False,
        label="Paired evaluation report")
    _require_mapping(report_value, "paired evaluation report")
    bindings = verify_freeze_receipt_bindings(
        expected, receipt, config=config, source=source, predictions=predictions,
        cases=cases, phase1_final_index=phase1_final_index,
        phase1_final_index_sha256=phase1_final_index_sha256,
        inventory_bundle=inventory_bundle, require_inventory_bundle=True,
        source_observation=source_observation)
    if receipt.get("phase") != "phase2" or receipt.get("split") != "final":
        raise ValueError("Coverage acceptance requires a phase-2 final freeze receipt")
    if report_value.get("phase") != 2 or report_value.get("split") != "final":
        raise ValueError("Coverage acceptance requires a phase-2 final report")
    minimum = frozen_coverage_minimum(receipt.get("config"))
    bundle = receipt.get("inventory_bundle")
    _validate_inventory_binding_shape(bundle)
    if report_value.get("inventory_id") != bundle.get("inventory_id"):
        raise ValueError("Paired report inventory does not match the verified bundle")
    universe = report_value.get("evaluation_universe")
    _require_mapping(universe, "paired evaluation universe")
    if universe.get("schema") != "lexiread-wsd-evaluation-universe-v2":
        raise ValueError("Paired evaluation universe schema mismatch")
    return {
        "schema": "lexiread-wsd-coverage-bindings-v2",
        "status": "bindings_verified",
        "receipt_bindings_verified": True,
        "live_artifacts_verified": bindings["live_artifacts_verified"],
        "source_reobserved": bindings["source_reobserved"],
        "coverage_counted": False,
        "report_sha256": observed_report_sha,
        "receipt_sha256": receipt["receipt_sha256"],
        "phase": 2,
        "split": "final",
        "minimum_distinct_lemmas": minimum,
        "inventory_id": bundle["inventory_id"],
        "inventory_bundle": bundle,
        "model_identity": "declared_metadata_only",
        "custodian_independence": "declared_metadata_only",
    }





def write_new(path, value):
    """Write canonical JSON plus a raw-byte SHA-256 sidecar, never overwriting."""
    path = Path(path)
    sidecar = path.with_suffix(path.suffix + ".sha256")
    if path.exists() or sidecar.exists():
        raise FileExistsError(f"Refusing to overwrite existing output or hash: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = _json_bytes(value)
    sidecar_created = False
    output_created = False
    try:
        with sidecar.open("x", encoding="ascii") as output:
            sidecar_created = True
            output.write(_sha256_bytes(payload) + "\n")
        with path.open("xb") as output:
            output_created = True
            output.write(payload)
    except FileExistsError:
        if sidecar_created and not output_created:
            sidecar.unlink(missing_ok=True)
        raise
    except BaseException:
        if output_created:
            path.unlink(missing_ok=True)
        if sidecar_created:
            sidecar.unlink(missing_ok=True)
        raise


def write_identity(path, value):
    write_new(path, value)


def write_prediction(path, value):
    write_new(path, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    source = sub.add_parser("source", help="observe and record source/data/runtime identity")
    source.add_argument("--repo", type=Path, default=Path.cwd())
    source.add_argument("--commit", required=True)
    source.add_argument("--path", action="append", default=[], required=True)
    source.add_argument("--lexical", action="append", default=[])
    source.add_argument("--license", action="append", default=[])
    source.add_argument("--input", action="append", default=[])
    source.add_argument("--split", action="append", default=[])
    source.add_argument("--labels", action="append", default=[])
    source.add_argument("--model", action="append", default=[])
    source.add_argument("--prompt", action="append", default=[])
    source.add_argument("--luajit")
    source.add_argument("--runtime", type=Path)
    source.add_argument("--emulator")
    source.add_argument("--out", type=Path, required=True)
    check = sub.add_parser("check-prediction",
                           help="validate a hash-bound prediction artifact")
    check.add_argument("--method", required=True)
    check.add_argument("--common-config-sha256", required=True)
    check.add_argument("--content-sha256")
    check.add_argument("--raw-sha256")
    check.add_argument("--runtime-identity-sha256")
    check.add_argument("artifact", type=Path)
    args = parser.parse_args()
    if args.command == "source":
        runtime = {"luajit": args.luajit, "koreader": args.runtime,
                   "emulator": args.emulator}
        manifest = source_identity(
            args.repo, args.commit, args.path, lexical=args.lexical,
            licenses=args.license, inputs=args.input, splits=args.split,
            labels=args.labels, models=args.model, prompts=args.prompt, runtime=runtime)
        write_identity(args.out, manifest)
        print(f"WSD IDENTITY commit={manifest['commit']} tree={manifest['tree']} "
              f"sources={len(manifest['sources'])}")
    else:
        expected = {"config_sha256": args.common_config_sha256}
        if args.content_sha256 is not None:
            expected["content_sha256"] = args.content_sha256
        if args.raw_sha256 is not None:
            expected["raw_sha256"] = args.raw_sha256
        if args.runtime_identity_sha256 is not None:
            expected["runtime"] = {"identity_sha256": args.runtime_identity_sha256}
        validate_prediction(args.method, expected, args.artifact)
        print(f"WSD PREDICTION VALID method={args.method}")


if __name__ == "__main__":
    main()