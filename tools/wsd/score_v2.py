#!/usr/bin/env python3
"""Hash-bound v2 batch scoring for explicitly named inventory and weights.

Historical ``tools/wsd/score.py`` remains the frozen 32-lemma entry point. This
module never imports its source manifest and never writes its artifacts.
"""
import argparse
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256
from tools.wsd.annotate import indexed

from tools.wsd import identity_v2
from tools.wsd.splits_v2 import FINAL_SPLITS, normalize_split

SCHEMA_INVENTORY = "lexiread-lesk-runtime-v2"
SCHEMA_WEIGHTS = "lexiread-wsd-weights-v2"
PREDICTION_SCHEMA = identity_v2.PREDICTION_SCHEMA
FINAL_BUNDLE_REQUIRED = (
    "Final scoring requires a verified inventory bundle "
    "(runtime + private metadata + completion marker)")
METHODS = (
    "simplified_lesk",
    "weighted_lesk",
    "weighted_signature_idf",
    "bm25",
    "tfidf_cosine",
    "collocation",
    "pos_filter",
)
POLICIES = ("default", "confidence", "top")
DEFAULT_METHODS = ("simplified_lesk", "weighted_lesk")
DEFAULT_CONFIG = {
    "window_tokens": 10,
    "max_bytes": 512,
    "max_scores_per_page": 12,
    "max_hint_bytes": 160,
    "thresholds": {"min_score": 0, "min_margin": 0},
    "bm25": {"k1": 1.5, "b": 0.75, "query_tf": "raw", "document_tf": "unique"},
    "pos": {"boost": 1.1, "penalty": 0.9},
}


def _hash_key(path, root=ROOT):
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:16]
        return f"external:{digest}/{resolved.name}"


def source_hashes_v2(inventory, weights, signature_weights=None, phrases=None, extra=()):
    """Hash only v2 entry points and the runtime modules they actually use."""
    paths = [ROOT / relative for relative in EXECUTED_SOURCE_PATHS]
    paths.extend(Path(path) for path in (inventory, weights) if path)
    if signature_weights:
        paths.append(Path(signature_weights))
    if phrases:
        paths.append(Path(phrases))
    paths.extend(Path(path) for path in extra)
    return {_hash_key(path): file_sha256(path) for path in paths}


EXECUTED_SOURCE_PATHS = (
    "tools/wsd/dispatch_v2.lua",
    "tools/wsd/score_v2.lua",
    "tools/wsd/score_v2.py",
    "tools/wsd/evaluate_v2.py",
    "tools/wsd/annotate_v2.py",
    "tools/wsd/native_adapter_v2.lua",
    "tools/wsd/identity_v2.py",
    "tools/wsd/capture_index_identity.py",
    "tools/wsd/splits_v2.py",
    "tools/wsd/inventory_v2.py",
    "tools/wsd/annotate.py",
    "tools/wsd/inventory_guard.py",
    "tools/wsd/realized_split.py",
    "tools/lesk/sample.py",
    "tools/lesk/build_senses.py",
    "tools/lesk/review.py",
    "lexiread.koplugin/lexiread/lesk.lua",
    "lexiread.koplugin/lexiread/lesk_data.lua",
    "lexiread.koplugin/lexiread/words.lua",
    "lexiread.koplugin/lexiread/wsd/tokens.lua",
    "lexiread.koplugin/lexiread/wsd/scoring.lua",
    "lexiread.koplugin/lexiread/wsd/weighted.lua",
    "lexiread.koplugin/lexiread/wsd/bm25.lua",
    "lexiread.koplugin/lexiread/wsd/cosine.lua",
    "lexiread.koplugin/lexiread/wsd/collocation.lua",
    "lexiread.koplugin/lexiread/wsd/pos.lua",
    "lexiread.koplugin/lexiread/wsd/policy.lua",
)


def _final_split(manifest):
    """Reject final cases concealed by conflicting split metadata."""
    nonfinal = {"development", "dev", "validation", "valid"}

    def classify(item):
        values = {normalize_split(item.get(key))
                  for key in ("split", "partition", "_split", "phase_split", "role", "dataset_role")}
        return item.get("final") is True or bool(values & FINAL_SPLITS), bool(values & nonfinal)

    final, seen_nonfinal = classify(manifest)
    if final and seen_nonfinal:
        raise ValueError("Manifest final metadata conflicts with its non-final split")
    for case in manifest.get("cases", []):
        if not isinstance(case, dict):
            continue
        case_final, case_nonfinal = classify(case)
        if (case_final and (seen_nonfinal or case_nonfinal)) or (final and case_nonfinal):
            raise ValueError("Case final metadata conflicts with the manifest split")
        seen_nonfinal = seen_nonfinal or case_nonfinal
        final = final or case_final
    return final


def verify_launched_runtime(luajit, runtime, source):
    """Return the observed identity after binding it to the source identity."""
    if not isinstance(source, dict):
        raise ValueError("Final scoring requires observed source identity")
    observed = identity_v2.runtime_identity({
        "luajit": luajit,
        "koreader": runtime,
    })
    if source.get("runtime", {}).get("identity_sha256") != observed.get("identity_sha256"):
        raise ValueError("Source identity runtime does not match the launched runtime")
    identity_v2.validate_runtime(source.get("runtime"), observed)
    return observed


def _canonical_source_sha256(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def runtime_normalizer_sha256():
    """Canonical source identity: CRLF -> LF only, framed by relative path."""
    parts = []
    for relative in ("lexiread.koplugin/lexiread/wsd/tokens.lua",
                     "lexiread.koplugin/lexiread/lesk.lua",
                     "lexiread.koplugin/lexiread/words.lua"):
        parts.append(relative.encode("utf-8") + b"\0"
                     + _canonical_source_sha256(ROOT / relative).encode("ascii"))
    return hashlib.sha256(b"\n".join(parts)).hexdigest()


def _require_digest(value, label):
    if not isinstance(value, str) or len(value) != 64 or any(
            char not in "0123456789abcdef" for char in value.lower()):
        raise ValueError(f"{label} must be a SHA-256 hex digest")
    return value.lower()


def pin_artifacts(inventory, weights, *, inventory_sha256, weights_sha256,
                  signature_weights=None, signature_weights_sha256=None,
                  phrases=None, phrases_sha256=None):
    """Verify explicit artifact bytes before any runtime loads them."""
    pins = [
        ("inventory", inventory, inventory_sha256),
        ("weights", weights, weights_sha256),
    ]
    if signature_weights:
        pins.append(("signature_weights", signature_weights, signature_weights_sha256))
    if phrases:
        pins.append(("phrases", phrases, phrases_sha256))
    for label, path, expected in pins:
        expected = _require_digest(expected, f"{label} SHA-256")
        actual = file_sha256(path)
        if actual != expected:
            raise ValueError(f"{label} SHA-256 mismatch: expected {expected}, got {actual}")
    return True


def scoring_rows(manifest):
    """Strip labels; retain the immutable full-page baseline ordinal."""
    indexed(manifest["cases"], f"{manifest.get('split', 'v2')} case")
    rows = []
    normalizer = manifest.get("normalizer_sha256")
    generation = manifest.get("generation_source_sha256")
    for case in manifest["cases"]:
        ordinal = case.get("baseline_ordinal")
        if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1:
            raise ValueError(f"Missing full-page baseline ordinal: {case.get('candidate_id')}")
        eligible = case.get("cap_eligible")
        if eligible is not None and not isinstance(eligible, bool):
            raise ValueError(f"cap_eligible must be boolean: {case['candidate_id']}")
        if eligible is not None and eligible != (ordinal <= 12):
            raise ValueError(f"cap_eligible disagrees with baseline ordinal: {case['candidate_id']}")
        native = case.get("native")
        if not isinstance(native, dict):
            native = case
        row = {
            "candidate_id": case["candidate_id"],
            "book": case.get("book"),
            "author": case.get("author"),
            "page": case.get("page", native.get("page")),
            "baseline_ordinal": ordinal,
            "cap_eligible": ordinal <= 12 if eligible is None else eligible,
            "surface": case.get("surface") or native.get("surface"),
            "lemma": case.get("lemma") or native.get("lemma"),
            "sentence": native.get("sentence") or native.get("context")
                       or case.get("sentence") or case.get("context"),
            "target_byte": native.get("target_byte") or case.get("target_byte"),
            "baseline_gloss": native.get("baseline_gloss") or case.get("baseline_gloss"),
            "locator": native.get("locator") or case.get("locator"),
        }
        for key in ("window_tokens", "max_bytes", "fit_result", "fit", "k1", "b"):
            value = case.get(key)
            if value is None:
                value = native.get(key)
            if value is not None:
                row[key] = value
        # A renderer's explicit fit boolean is evidence only when bound to
        # this occurrence. Do not infer paintability from nonempty text.
        if "fit_result" not in row and isinstance(row.get("fit"), bool):
            row["fit_result"] = row["fit"]
        if normalizer:
            row["normalizer_sha256"] = normalizer
        if generation:
            row["generation_source_sha256"] = generation
        if not isinstance(row["baseline_gloss"], str) or not row["baseline_gloss"]:
            raise ValueError(f"Missing baseline gloss: {case['candidate_id']}")
        if row["page"] is None:
            row["page"] = case.get("page")
        rows.append(row)
    return rows


def run_lua(rows, inventory, weights, luajit, runtime, config, signature_weights=None, phrases=None):
    with tempfile.TemporaryDirectory(prefix="lexiread-wsd-score-v2-") as directory:
        lua_output = Path(directory) / "scores.json"
        stdin_config = dict(config)
        stdin_config["inventory_id"] = config["inventory_id"]
        stdin_config["weights_id"] = config["weights_id"]
        stdin_config["inventory_sha256"] = config["inventory_sha256"]
        stdin_config["weights_sha256"] = config["weights_sha256"]
        if signature_weights:
            stdin_config["signature_weights_path"] = str(Path(signature_weights).resolve())
            stdin_config["signature_weights_sha256"] = config["signature_weights_sha256"]
            stdin_config["signature_weights_id"] = config.get("signature_weights_id")
        if phrases:
            stdin_config["phrases_path"] = str(Path(phrases).resolve())
            stdin_config["phrases_sha256"] = config["phrases_sha256"]
        payload = {"cases": rows, "config": stdin_config}
        command = [
            str(luajit), "-l", "setupkoenv", str(ROOT / "tools/wsd/score_v2.lua"),
            str(ROOT), str(lua_output), str(Path(inventory).resolve()), str(Path(weights).resolve()),
        ]
        completed = subprocess.run(
            command,
            input=json.dumps(payload, ensure_ascii=False, allow_nan=False),
            text=True,
            encoding="utf-8",
            cwd=runtime,
            check=True,
            capture_output=True,
        )
        if not lua_output.exists():
            raise RuntimeError(f"v2 scorer produced no output: {completed.stderr}\n{completed.stdout}")
        return json.loads(lua_output.read_text(encoding="utf-8"))


def validate_predictions_v2(method, policy, predictions, rows, max_scores_per_page=12):
    if not isinstance(predictions, list):
        raise ValueError(f"{method}/{policy} predictions must be a list")
    if len(predictions) != len(rows):
        raise ValueError(f"{method}/{policy} predictions do not match occurrence IDs")
    for index, (prediction, source) in enumerate(zip(predictions, rows)):
        if not isinstance(prediction, dict):
            raise ValueError(f"{method}/{policy} prediction row must be an object")
        identifier = source["candidate_id"]
        if prediction.get("candidate_id") != identifier:
            raise ValueError(f"{method}/{policy} predictions do not match occurrence IDs or order")
        if prediction.get("method") not in (None, method):
            raise ValueError(f"{method}/{policy} row method mismatch")
        if prediction.get("policy") not in (None, policy):
            raise ValueError(f"{method}/{policy} row policy mismatch")
        gloss = prediction.get("gloss")
        if not isinstance(gloss, str) or not gloss:
            raise ValueError(f"{method}/{policy} emitted an empty gloss: {identifier}")
        baseline = prediction.get("baseline_gloss")
        if not isinstance(baseline, str) or not baseline:
            raise ValueError(f"{method}/{policy} lost the baseline gloss: {identifier}")
        if baseline != source["baseline_gloss"]:
            raise ValueError(f"{method}/{policy} changed the input baseline gloss: {identifier}")
        if prediction.get("baseline_ordinal") != source["baseline_ordinal"]:
            raise ValueError(f"{method}/{policy} changed the input baseline ordinal: {identifier}")
        if prediction.get("cap_eligible") != source["cap_eligible"]:
            raise ValueError(f"{method}/{policy} changed input cap eligibility: {identifier}")
        if prediction.get("emitted_gloss") not in (None, gloss):
            raise ValueError(f"{method}/{policy} emitted_gloss disagrees with gloss")
        if prediction.get("painted") is not True:
            raise ValueError(f"{method}/{policy} lost baseline paint: {identifier}")
        candidate_lemma = prediction.get("candidate_lemma")
        if candidate_lemma is not None and (not isinstance(candidate_lemma, str) or not candidate_lemma):
            raise ValueError(f"{method}/{policy} emitted an invalid candidate_lemma: {identifier}")
        if prediction.get("status") == "selected" and not prediction.get("sense_id"):
            raise ValueError(f"{method}/{policy} selected without a sense_id")
        if gloss == baseline:
            if prediction.get("changed"):
                raise ValueError(f"{method}/{policy} marks an unchanged gloss as changed")
        elif not prediction.get("changed"):
            raise ValueError(f"{method}/{policy} changed the gloss without marking changed")
        reason = prediction.get("fallback_reason")
        if reason == "overflow":
            if source["baseline_ordinal"] <= max_scores_per_page:
                raise ValueError(f"{method}/{policy} overflow has an eligible input ordinal")
            if gloss != baseline:
                raise ValueError(f"{method}/{policy} overflow changed the baseline")
        if candidate_lemma is not None and (reason == "overflow" or reason == "no_lemma"):
            raise ValueError(f"{method}/{policy} emitted candidate_lemma without an inventory lookup: {identifier}")
        if reason in {"unfit", "fit"} and gloss != baseline:
            raise ValueError(f"{method}/{policy} unfit replacement escaped")
        if source["cap_eligible"] is False and gloss != baseline:
            raise ValueError(f"{method}/{policy} processed an overflow occurrence")
        if gloss != baseline and prediction.get("fit_evidence") is not True:
            raise ValueError(f"{method}/{policy} replacement lacks renderer fit evidence")
        if prediction.get("status") == "selected" and reason not in (None, "", "same_gloss"):
            raise ValueError(f"{method}/{policy} selected row has a fallback reason")
        for field in ("scores", "ranking"):
            value = prediction.get(field)
            if value is None:
                continue
            if field == "scores" and isinstance(value, dict):
                values = value.values()
            elif field == "ranking" and isinstance(value, list):
                values = [row.get("score") for row in value if isinstance(row, dict)]
            elif field == "ranking" and isinstance(value, dict) and not value:
                # Lua's empty table round-trips through JSON as {}; it is a
                # valid empty ranking, not a score map.
                values = []
            else:
                raise ValueError(f"{method}/{policy} invalid {field} diagnostic")
            for score in values:
                if not isinstance(score, (int, float)) or isinstance(score, bool)                         or not math.isfinite(score):
                    raise ValueError(f"{method}/{policy} emitted a non-finite {field} score")
    return predictions


def seal_predictions(results, config, *, methods=DEFAULT_METHODS, policies=POLICIES,
                     runtime_identity=None, common_config_sha256=None,
                     config_for=None, point_config_for=None, extra=None,
                     point_predictions=None, point_config=None):
    """Seal scorer rows into the exact method/policy artifacts a freeze binds.

    The returned mapping is suitable for identity_v2.seal_freeze_receipt.
    ``common_config_sha256`` must be the frozen study config hash.  For a
    self-contained scorer config it defaults to
    identity_v2.frozen_config_sha256(config); the final CLI uses the already
    validated receipt's frozen hash instead.
    """
    if not isinstance(config, dict):
        raise ValueError("Prediction sealing requires the scorer config")
    common = common_config_sha256 or identity_v2.frozen_config_sha256(config)
    sealed = {}
    for method in methods:
        if method not in results:
            raise ValueError(f"v2 scorer omitted method: {method}")
        for policy in policies:
            if policy not in results[method]:
                raise ValueError(f"v2 scorer omitted {method}/{policy}")
            artifact_config = config_for(method, policy) if config_for else config
            sealed[f"{method}/{policy}"] = identity_v2.seal_prediction(
                f"{method}/{policy}", results[method][policy],
                config=artifact_config,
                common_config_sha256=common,
                runtime_identity=runtime_identity,
                extra=dict(extra or {}))
    for point_id, payload in (point_predictions or {}).items():
        if not isinstance(point_id, str) or not point_id:
            raise ValueError("risk-coverage point id must be a nonempty string")
        if not isinstance(payload, dict):
            raise ValueError(f"Risk-coverage point {point_id} must map method/policy rows")
        for method, policy_rows in payload.items():
            if not isinstance(policy_rows, dict):
                raise ValueError(f"Risk-coverage point {point_id} must map policy to rows")
            for policy, rows in policy_rows.items():
                key = f"{method}/{policy}#{point_id}"
                if point_config_for:
                    artifact_config = point_config_for(method, policy, point_id)
                elif config_for:
                    artifact_config = config_for(method, policy)
                else:
                    artifact_config = _point_dispatch_config(
                        config, point_id, point_config)
                # identity_v2 owns the key grammar and derives the canonical
                # hash-bound point_id; never duplicate it in extra.
                parsed_method, parsed_policy, parsed_point = \
                    identity_v2.prediction_key_parts(key)
                if (parsed_method, parsed_policy, parsed_point) != (method, policy, point_id):
                    raise ValueError(f"Invalid risk-coverage point key: {key}")
                sealed[key] = identity_v2.seal_prediction(
                    key, rows, config=artifact_config,
                    common_config_sha256=common,
                    runtime_identity=runtime_identity,
                    extra=dict(extra or {}))
    return sealed


def write_sealed_predictions(paths, sealed):
    """Write each sealed artifact and its raw-byte sidecar, never overwriting."""
    for key, artifact in sealed.items():
        if key not in paths:
            raise ValueError(f"Missing output path for {key}")
        identity_v2.write_prediction(Path(paths[key]), artifact)


def build_config(inventory_id, weights_id, methods=DEFAULT_METHODS, policies=POLICIES, **overrides):
    config = {
        "inventory_id": inventory_id,
        "weights_id": weights_id,
        "methods": list(methods),
        "policies": list(policies),
        "fit_basis": "bytes",
    }
    for key, value in DEFAULT_CONFIG.items():
        config[key] = value
    config.update({key: value for key, value in overrides.items() if value is not None})
    return config


def validate_inventory_bundle_artifacts(inventory, metadata_path=None, *, required=False,
                                        with_evidence=False):
    """Validate a completed inventory bundle before its metadata is trusted.

    A lone runtime left by an interrupted publication has a marker-adjacent
    incomplete state; only an explicit metadata path may authorize a bundle.
    Final scoring requires ``required=True`` so a crash remnant can never be
    treated as a complete bundle.  The import is intentionally lazy:
    inventory_v2 imports runtime_normalizer_sha256 from this module.
    """
    inventory = Path(inventory)
    marker = Path(str(inventory) + ".complete.json")
    if metadata_path is None:
        if required:
            raise ValueError(FINAL_BUNDLE_REQUIRED)
        if marker.exists():
            raise ValueError("inventory bundle marker requires its private metadata")
        return None
    from tools.wsd.inventory_v2 import validate_inventory_bundle
    return validate_inventory_bundle(
        inventory, metadata_path, with_evidence=with_evidence)


POINT_THRESHOLD_KEYS = {"min_score", "min_margin"}
POINT_NON_DISPATCH_KEYS = {
    "name", "policy", "thresholds", "description", "emissions",
    "predictions", "results", "method",
}


def _load_json_value(value, label):
    if isinstance(value, (str, Path)):
        return json.loads(Path(value).read_text(encoding="utf-8"))
    if value is None:
        raise ValueError(f"{label} is required")
    return value


def registered_points(config):
    """Return registered point configs keyed by canonical point_id."""
    points = config.get("risk_coverage_points") or []
    if isinstance(points, dict):
        points = [dict(value, name=name) if isinstance(value, dict)
                  else {"name": name, "policy": value}
                  for name, value in points.items()]
    result = {}
    for point in points:
        if not isinstance(point, dict):
            raise ValueError("Risk-coverage point must be an object")
        name = point.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("Risk-coverage point needs a name")
        if name in result:
            raise ValueError(f"Duplicate risk-coverage point: {name}")
        result[name] = point
    return result


def _point_dispatch_config(base, point_id, point_config=None):
    """Build the exact dispatch config for one registered point.

    Threshold values live only in ``config.thresholds``; non-dispatch metadata
    is excluded.  ``point_config`` is accepted only as the registered point
    mapping itself, never as a second copy of thresholds.
    """
    point = point_config if point_config is not None else {}
    config = dict(base)
    unsupported = set(point) - POINT_NON_DISPATCH_KEYS
    if unsupported:
        key = sorted(unsupported)[0]
        raise ValueError(
            f"Point {point_id} has unsupported dispatch key: {key}")
    nested = point.get("thresholds")
    if nested is not None and not isinstance(nested, dict):
        raise ValueError("Point thresholds must be a mapping")
    nested = nested or {}
    unsupported_thresholds = set(nested) - POINT_THRESHOLD_KEYS
    if unsupported_thresholds:
        key = sorted(unsupported_thresholds)[0]
        raise ValueError(
            f"Point {point_id} has unsupported threshold: {key}; "
            "only min_score and min_margin may vary")
    thresholds = dict(config.get("thresholds") or {})
    thresholds.update(nested)
    config["thresholds"] = thresholds
    config["point_id"] = point_id
    return config


def _validated_point_specs(config, methods):
    """Validate registered points before invoking the scorer."""
    result = []
    for name, point in registered_points(config).items():
        policy = _point_policy(point)
        if policy == "baseline":
            continue
        method = point.get("method")
        if not isinstance(method, str) or not method:
            raise ValueError(f"Point {name} must name exactly one frozen method")
        if method not in methods:
            raise ValueError(f"Point method is not frozen: {method}")
        identity_v2.prediction_key_parts(f"{method}/{policy}#{name}")
        result.append((name, method, policy, _point_dispatch_config(config, name, point)))
    return result


def _point_policy(point):
    policy = point.get("policy", "confidence")
    if policy == "baseline":
        return "baseline"
    if policy == "confidence":
        return "confidence"
    if policy in {"top", "top_score", "top-score", "topscore"}:
        return "top"
    raise ValueError(f"Unsupported risk-coverage point policy: {policy}")


def _dispatch_config_from_frozen(frozen, inventory_id, weights_id, methods, policies):
    reserved = {
        "phase", "split", "inventory_id", "weights_id", "inventory_sha256",
        "weights_sha256", "methods", "policies",
    }
    if not isinstance(frozen.get("methods"), list) or not frozen["methods"]:
        raise ValueError("Frozen config must name nonempty methods")
    if not isinstance(frozen.get("policies"), list) or not frozen["policies"]:
        raise ValueError("Frozen config must name nonempty policies")
    if not frozen.get("weights_id"):
        raise ValueError("Frozen config must name weights_id")
    extra = {key: value for key, value in frozen.items() if key not in reserved}
    selected_methods = tuple(frozen["methods"])
    selected_policies = tuple(frozen["policies"])
    config = build_config(inventory_id, weights_id, methods=selected_methods,
                          policies=selected_policies, **extra)
    config["fit_basis"] = "explicit"
    return config


def _verify_score_authorization_inputs(identity, *, authorization, authorization_sha256,
                                       authorization_config, source, source_observation,
                                       cases_path, inventory, inventory_metadata,
                                       phase1_final_index, phase1_final_index_sha256):
    if identity is None or not hasattr(identity, "verify_score_authorization"):
        raise ValueError("Final scoring requires score authorization support")
    if authorization is None:
        raise ValueError("Final scoring requires a pre-score authorization")
    if not authorization_sha256:
        raise ValueError("Final scoring requires a trusted score authorization digest")
    if authorization_config is None or cases_path is None:
        raise ValueError("Final scoring requires frozen config and cases files")
    if source is None or source_observation is None:
        raise ValueError("Final scoring requires source identity and live observation")
    if inventory_metadata is None:
        raise ValueError(FINAL_BUNDLE_REQUIRED)
    authorization = _load_json_value(authorization, "score authorization")
    source_observation = _load_json_value(source_observation, "source observation")
    if not isinstance(source_observation, dict):
        raise ValueError("source observation must be an object")
    if Path(source_observation.get("repo", "")).resolve() != ROOT.resolve():
        raise ValueError("Source observation repo does not match the executed scorer")
    observed_paths = set(source_observation.get("paths") or ())
    missing_paths = [path for path in EXECUTED_SOURCE_PATHS if path not in observed_paths]
    if missing_paths:
        raise ValueError(
            "Source observation does not cover executed runtime sources: "
            + ", ".join(missing_paths))
    index = _load_json_value(phase1_final_index, "phase-1 final index") \
        if phase1_final_index is not None else None
    verified = identity.verify_score_authorization(
        authorization_sha256, authorization,
        config=authorization_config, source=source,
        source_observation=source_observation, cases=cases_path,
        inventory_bundle=(inventory, inventory_metadata),
        phase1_final_index=index,
        phase1_final_index_sha256=phase1_final_index_sha256)
    if not isinstance(verified, dict) or not verified.get("common_config_sha256"):
        raise ValueError("Score authorization did not return the frozen config digest")
    if verified.get("config") is None or verified.get("cases") is None:
        raise ValueError("Score authorization did not return its raw-bound inputs")
    return verified


def resolve_final_artifact_pins(frozen_config, *, inventory, weights,
                               inventory_sha256=None, weights_sha256=None,
                               signature_weights=None, signature_weights_sha256=None,
                               phrases=None, phrases_sha256=None):
    """Verify every artifact against the frozen config, never the caller.

    The frozen config is authoritative.  Explicit arguments may only restate
    the same digests, and bytes are always checked on disk.
    """
    expected_inventory = _require_digest(
        frozen_config.get("inventory_sha256"), "frozen config inventory_sha256")
    expected_weights = _require_digest(
        frozen_config.get("weights_sha256"), "frozen config weights_sha256")
    if inventory_sha256 and inventory_sha256 != expected_inventory:
        raise ValueError("Inventory SHA-256 differs from the frozen config")
    if weights_sha256 and weights_sha256 != expected_weights:
        raise ValueError("Weights SHA-256 differs from the frozen config")
    resolved = {
        "inventory_sha256": expected_inventory,
        "weights_sha256": expected_weights,
    }
    for label, path, supplied, config_key in (
            ("signature weights", signature_weights, signature_weights_sha256,
             "signature_weights_sha256"),
            ("phrases", phrases, phrases_sha256, "phrases_sha256")):
        expected = frozen_config.get(config_key)
        if expected is None:
            if path is not None:
                raise ValueError(f"Unexpected {label} artifact is not frozen")
            continue
        expected = _require_digest(expected, f"frozen config {config_key}")
        if path is None:
            raise ValueError(f"Frozen {label} artifact is missing")
        if supplied and supplied != expected:
            raise ValueError(f"{label} SHA-256 differs from the frozen config")
        resolved[config_key] = expected
    pin_artifacts(
        inventory, weights,
        inventory_sha256=expected_inventory,
        weights_sha256=expected_weights,
        signature_weights=signature_weights,
        signature_weights_sha256=resolved.get("signature_weights_sha256"),
        phrases=phrases,
        phrases_sha256=resolved.get("phrases_sha256"))
    return resolved


def score_manifest(manifest, inventory, weights, luajit, runtime, methods=DEFAULT_METHODS,
                   policies=POLICIES, inventory_id=None, weights_id=None,
                   inventory_sha256=None, weights_sha256=None,
                   signature_weights=None, signature_weights_sha256=None,
                   phrases=None, phrases_sha256=None, freeze_receipt=None,
                   trusted_receipt_sha256=None, source=None, inventory_metadata=None,
                   seal=False, common_config_sha256=None,
                   manifest_path=None,
                   authorization=None, authorization_sha256=None,
                   authorization_config=None, source_observation=None,
                   phase1_final_index=None, phase1_final_index_sha256=None,
                   **overrides):
    """Score and, when sealed, produce freeze-ready prediction artifacts.

    Final scoring is authorized before any prediction exists.  The frozen
    config, final cases, source, runtime, inventory bundle and optional phase-1
    final index are verified from their raw files; only the returned parsed
    objects are used.  Registered points are then dispatched for real.
    """
    final = _final_split(manifest)
    if final:
        if manifest_path is None:
            raise ValueError("Final scoring requires the raw cases file")
        if _load_json_value(manifest_path, "cases") != manifest:
            raise ValueError("Final cases file does not match the parsed manifest")
        if freeze_receipt is not None:
            raise ValueError("Final pre-score authorization does not accept a prediction receipt")
        bundle_inventory, bundle_evidence = validate_inventory_bundle_artifacts(
            inventory, inventory_metadata, required=True, with_evidence=True)
        verified = _verify_score_authorization_inputs(
            identity_v2, authorization=authorization,
            authorization_sha256=authorization_sha256,
            authorization_config=authorization_config, source=source,
            source_observation=source_observation, cases_path=manifest_path,
            inventory=inventory, inventory_metadata=inventory_metadata,
            phase1_final_index=phase1_final_index,
            phase1_final_index_sha256=phase1_final_index_sha256)
        frozen_config = verified["config"]
        if common_config_sha256 and common_config_sha256 != verified["common_config_sha256"]:
            raise ValueError("Common config digest differs from the score authorization")
        common = verified["common_config_sha256"]
        inventory_id = frozen_config.get("inventory_id")
        weights_id = frozen_config.get("weights_id")
        if not inventory_id or not weights_id:
            raise ValueError("Frozen config must name inventory_id and weights_id")
        if not isinstance(frozen_config.get("methods"), list) or not frozen_config["methods"]:
            raise ValueError("Frozen config must name nonempty methods")
        if not isinstance(frozen_config.get("policies"), list) or not frozen_config["policies"]:
            raise ValueError("Frozen config must name nonempty policies")
        if frozen_config.get("inventory_id") != bundle_inventory.get("inventory_id"):
            raise ValueError("Frozen config inventory_id differs from the verified bundle")
        if frozen_config.get("inventory_sha256") != bundle_evidence["runtime_sha256"]:
            raise ValueError("Frozen config inventory_sha256 differs from the verified bundle")
        methods = tuple(frozen_config["methods"])
        policies = tuple(frozen_config["policies"])
        config = _dispatch_config_from_frozen(
            frozen_config, inventory_id, weights_id, methods, policies)
        pins = resolve_final_artifact_pins(
            frozen_config, inventory=inventory, weights=weights,
            inventory_sha256=inventory_sha256, weights_sha256=weights_sha256,
            signature_weights=signature_weights,
            signature_weights_sha256=signature_weights_sha256,
            phrases=phrases, phrases_sha256=phrases_sha256)
        config.update(pins)
        rows = scoring_rows(verified["cases"])
        launched_runtime = verify_launched_runtime(luajit, runtime, source)
        seal = True
    else:
        if manifest_path is not None and _load_json_value(manifest_path, "cases") != manifest:
            raise ValueError("Cases file does not match the parsed manifest")
        bundle = validate_inventory_bundle_artifacts(
            inventory, inventory_metadata, required=False)
        if bundle:
            inventory_id = inventory_id or bundle.get("inventory_id")
        inventory_id = inventory_id or manifest.get("inventory_id")
        weights_id = weights_id or manifest.get("weights_id")
        if not inventory_id or not weights_id:
            raise ValueError("Explicit inventory_id and weights_id are required")
        inventory_sha256 = inventory_sha256 or manifest.get("inventory_sha256")
        weights_sha256 = weights_sha256 or manifest.get("weights_sha256")
        pin_artifacts(inventory, weights,
                      inventory_sha256=inventory_sha256, weights_sha256=weights_sha256,
                      signature_weights=signature_weights,
                      signature_weights_sha256=signature_weights_sha256,
                      phrases=phrases, phrases_sha256=phrases_sha256)
        config = build_config(inventory_id, weights_id, methods=methods, policies=policies,
                              inventory_sha256=inventory_sha256,
                              weights_sha256=weights_sha256,
                              signature_weights_sha256=signature_weights_sha256,
                              phrases_sha256=phrases_sha256, **overrides)
        generation = (bundle or {}).get("generation_source_sha256") \
            or manifest.get("generation_source_sha256")
        if generation:
            config["generation_source_sha256"] = generation
        config["normalizer_sha256"] = (
            (bundle or {}).get("normalizer_sha256")
            or manifest.get("normalizer_sha256") or runtime_normalizer_sha256())
        if signature_weights:
            config["signature_weights_sha256"] = signature_weights_sha256
        if phrases:
            config["phrases_sha256"] = phrases_sha256
        config["fit_basis"] = "explicit"
        rows = scoring_rows(manifest)
        common = common_config_sha256
        launched_runtime = None
        if seal:
            launched_runtime = identity_v2.runtime_identity({
                "luajit": luajit, "koreader": runtime,
            })

    point_specs = _validated_point_specs(config, methods)
    results = run_lua(rows, inventory, weights, luajit, runtime, config,
                      signature_weights=signature_weights, phrases=phrases)
    for method in methods:
        if method not in results:
            raise ValueError(f"v2 scorer omitted method: {method}")
        for policy in policies:
            if policy not in results[method]:
                raise ValueError(f"v2 scorer omitted {method}/{policy}")
            validate_predictions_v2(method, policy, results[method][policy], rows,
                                   max_scores_per_page=config["max_scores_per_page"])

    point_results, point_configs = {}, {}
    for name, point_method, policy, point_config_value in point_specs:
        point_methods = (point_method,)
        point_config_value["methods"] = list(point_methods)
        point_config_value["policies"] = [policy]
        dispatched = run_lua(rows, inventory, weights, luajit, runtime,
                             point_config_value,
                             signature_weights=signature_weights, phrases=phrases)
        point_results[name] = {}
        for method in point_methods:
            if method not in dispatched or policy not in dispatched[method]:
                raise ValueError(f"v2 point scorer omitted {method}/{policy}#{name}")
            validate_predictions_v2(
                method, policy, dispatched[method][policy], rows,
                max_scores_per_page=point_config_value["max_scores_per_page"])
            point_results[name].setdefault(method, {})[policy] = \
                dispatched[method][policy]
        point_configs[name] = point_config_value

    if not seal:
        return results
    if common is None:
        common = identity_v2.frozen_config_sha256(config)
    sealed = seal_predictions(
        results, config, methods=methods, policies=policies,
        runtime_identity=launched_runtime, common_config_sha256=common,
        config_for=lambda method, policy: config,
        point_config_for=lambda method, policy, name: point_configs[name],
        point_predictions=point_results or None)
    return results, sealed


def _output_paths(base, sealed):
    """Map sealed method/policy[#point] keys to distinct output paths."""
    base = Path(base)
    paths = {}
    for key in sealed:
        method, policy, point = identity_v2.prediction_key_parts(key)
        if point is None:
            if len(sealed) == 1:
                output = base
            else:
                output = base.with_name(
                    f"{base.stem}.{method}.{policy}{base.suffix}")
        else:
            output = base.with_name(
                f"{base.stem}.{method}.{policy}.{point}{base.suffix}")
        paths[key] = output
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["score"])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--signature-weights", type=Path)
    parser.add_argument("--phrases", type=Path)
    parser.add_argument("--method", action="append", choices=METHODS)
    parser.add_argument("--policy", action="append", choices=POLICIES)
    parser.add_argument("--inventory-id")
    parser.add_argument("--weights-id")
    parser.add_argument("--inventory-sha256")
    parser.add_argument("--inventory-metadata", type=Path)
    parser.add_argument("--weights-sha256")
    parser.add_argument("--signature-weights-sha256")
    parser.add_argument("--phrases-sha256")
    parser.add_argument("--source-identity", type=Path)
    parser.add_argument("--source-observation", type=Path)
    parser.add_argument("--score-authorization", type=Path)
    parser.add_argument("--score-authorization-sha256")
    parser.add_argument("--authorization-config", type=Path)
    parser.add_argument("--phase1-final-index", type=Path)
    parser.add_argument("--phase1-final-index-sha256")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--luajit", required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    final = _final_split(manifest)
    methods = tuple(args.method) if args.method else DEFAULT_METHODS
    policies = tuple(args.policy) if args.policy else POLICIES
    source = json.loads(args.source_identity.read_text(encoding="utf-8")) \
        if args.source_identity else None
    _, sealed = score_manifest(
        manifest, args.inventory, args.weights, args.luajit, args.runtime,
        methods=methods, policies=policies,
        inventory_id=args.inventory_id, weights_id=args.weights_id,
        inventory_sha256=args.inventory_sha256, weights_sha256=args.weights_sha256,
        signature_weights=args.signature_weights,
        signature_weights_sha256=args.signature_weights_sha256,
        phrases=args.phrases, phrases_sha256=args.phrases_sha256,
        source=source, inventory_metadata=args.inventory_metadata,
        seal=True, manifest_path=args.manifest,
        authorization=args.score_authorization,
        authorization_sha256=args.score_authorization_sha256,
        authorization_config=args.authorization_config,
        source_observation=args.source_observation,
        phase1_final_index=args.phase1_final_index,
        phase1_final_index_sha256=args.phase1_final_index_sha256)
    outputs = _output_paths(args.out, sealed)
    for output in outputs.values():
        if output.exists():
            raise FileExistsError(f"Refusing to overwrite v2 predictions: {output}")
    write_sealed_predictions(outputs, sealed)
    print(f"WSD V2 SCORES methods={len(methods)} policies={len(policies)} "
          f"artifacts={len(sealed)}")


if __name__ == "__main__":
    main()
