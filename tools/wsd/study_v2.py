#!/usr/bin/env python3
"""Build the private painted-occurrence frame and deterministic WSD v2 samples.

The frame is a census of baseline-painted automatic hints before WSD context or
inventory filtering.  Real study outputs contain book text and must stay under
``.lexiread-local/``.  No source, quota, split, seed or random-QA probability is
approved here: real work requires an approved, hash-pinned study config and
fails closed when it is absent.
"""
import argparse
import collections
import copy
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256
from tools.wsd.capture_index_identity import (
    capture_index_digest, derive_capture_index_maps, verify_capture_index_maps)

CONFIG_SCHEMA = "lexiread-wsd-study-config-v2"
FRAME_SCHEMA = "lexiread-wsd-study-frame-v2"
SAMPLE_SCHEMA = "lexiread-wsd-study-sample-v2"
CAPTURE_INDEX_SCHEMA = "lexiread-wsd-capture-index-v2"
FREEZE_SCHEMA = "lexiread-wsd-study-freeze-v2"
CAPTURE_SCHEMA = "lexiread-wsd-capture-v2"
DEFAULT_CAP = 12
PASSING_STATUSES = {"pass", "ok", "complete", "completed", "locked"}
SPLIT_ALIASES = {
    "dev": "development",
    "development": "development",
    "val": "validation",
    "validation": "validation",
    "final": "final",
    "holdout": "final",
}


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_sha256(value):
    return sha256_text(canonical_json(value))


def stable_priority(seed, *parts):
    text = "\0".join([str(seed)] + [str(part) for part in parts])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_split(name):
    key = str(name).strip().lower()
    if key not in SPLIT_ALIASES:
        raise ValueError(f"Unknown study split: {name}")
    return SPLIT_ALIASES[key]


def normalize_passage(text):
    """Case/Unicode/punctuation-folded passage used for near-duplicate checks."""
    if not isinstance(text, str):
        return ""
    folded = unicodedata.normalize("NFKC", text).casefold()
    folded = folded.replace("\u2019", "'").replace("\u2018", "'")
    return " ".join(re.findall(r"[^\W_]+", folded, flags=re.UNICODE))


def passage_fingerprints(text):
    exact = text if isinstance(text, str) else ""
    normalized = normalize_passage(exact)
    return {
        "exact": sha256_text(exact) if exact else None,
        "normalized": sha256_text(normalized) if normalized else None,
        "token_count": len(normalized.split()) if normalized else 0,
    }


def target_byte_status(context, surface, target_byte):
    """Validate the actual UTF-8 byte span; a native 'observed' label is not proof."""
    if not isinstance(context, str) or context == "":
        return "missing_context"
    if target_byte is None:
        return "missing"
    if isinstance(target_byte, bool) or not isinstance(target_byte, int):
        return "invalid"
    raw = context.encode("utf-8")
    surface_bytes = (surface or "").encode("utf-8")
    if not surface_bytes or target_byte < 1 or target_byte > len(raw):
        return "invalid"
    start = target_byte - 1
    if raw[start:start + len(surface_bytes)].lower() != surface_bytes.lower():
        return "invalid"
    return "valid"


def _is_synthetic(config):
    return bool(config and config.get("synthetic") is True)


def source_identity(study_config):
    """Approved source identity, excluding post-capture report hashes."""
    if study_config is None:
        return None
    if not isinstance(study_config, dict):
        raise ValueError("Study config must be an object")
    sources = study_config.get("sources")
    if not isinstance(sources, dict):
        return {}
    dynamic = {"capture_sha256", "capture_payload_sha256", "capture_path",
               "config_sha256", "source_sha256"}
    projected = {}
    for book, source in sources.items():
        if isinstance(source, dict):
            projected[str(book)] = {key: value for key, value in source.items()
                                    if key not in dynamic}
        else:
            projected[str(book)] = source
    return projected


def source_identity_sha256(study_config):
    identity = source_identity(study_config)
    return content_sha256(identity) if identity is not None else None


def _identity_projection(study_config, phase):
    return {
        "schema": study_config.get("schema"),
        "phase": int(phase),
        "seed": study_config.get("seed"),
        "sources": source_identity(study_config),
        "cap": study_config.get("cap", study_config.get("max_scores_per_page")),
        "strata": study_config.get("strata"),
        "default_stratum": study_config.get("default_stratum"),
        "sampling": study_config.get("sampling"),
        "splits": study_config.get("splits"),
        "capture_policy": study_config.get("capture_policy"),
    }


def _capture_identity_record(study_config, phase):
    """Return the owner-pinned identity record for a capture phase."""
    if not isinstance(study_config, dict):
        return None
    records = study_config.get("capture_identities")
    if isinstance(records, dict):
        record = records.get(str(int(phase)))
        if record is None:
            record = records.get(int(phase))
        return record
    return None


def capture_identity_sha256(study_config, phase=None):
    """Hash the approved identity of a capture at the time it was collected.

    Current-phase captures are bound to the current approved config.  A prior
    phase must carry a frozen identity record in ``capture_identities``; its
    config is never reconstructed from the newer phase's sources, sampling or
    split rules.  Records may be a digest, a frozen config snapshot, or an
    object with ``config`` and optional ``source_sha256``.
    """
    if not isinstance(study_config, dict):
        raise ValueError("Study config must be an object")
    phase = int(study_config.get("phase", 1) if phase is None else phase)
    current_phase = int(study_config.get("phase", 1))
    if phase == current_phase:
        return content_sha256(_identity_projection(study_config, phase))
    record = _capture_identity_record(study_config, phase)
    if record is None:
        raise ValueError(
            f"Capture phase {phase} has no frozen capture identity")
    if isinstance(record, str):
        if not re.fullmatch(r"[0-9a-f]{64}", record):
            raise ValueError(f"Invalid frozen capture identity for phase {phase}")
        return record
    if not isinstance(record, dict):
        raise ValueError(f"Invalid capture identity record for phase {phase}")
    declared = None
    for key in ("config_sha256", "sha256", "identity_sha256"):
        value = record.get(key)
        if isinstance(value, str):
            if not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(f"Invalid frozen capture identity for phase {phase}")
            declared = value
            break
    frozen = record.get("config", record.get("study_config"))
    if isinstance(frozen, dict):
        frozen_phase = int(record.get("phase", frozen.get("phase", phase)))
        computed = content_sha256(_identity_projection(frozen, frozen_phase))
        if declared is not None and declared != computed:
            raise ValueError(
                f"Frozen capture identity does not match frozen config for phase {phase}")
        return computed
    if declared is not None:
        return declared
    raise ValueError(f"Capture identity record for phase {phase} has no digest or config")


def capture_sources_for_phase(study_config, phase=None):
    """Approved source mapping at a capture's own phase.

    Current-phase captures use the current approved sources.  A prior capture
    is checked against the frozen config captured in ``capture_identities``;
    phase-2 source approval must not retroactively erase a phase-1 source.
    """
    if not isinstance(study_config, dict):
        raise ValueError("Study config must be an object")
    phase = int(study_config.get("phase", 1) if phase is None else phase)
    current_phase = int(study_config.get("phase", 1))
    if phase == current_phase:
        sources = study_config.get("sources")
        if not isinstance(sources, dict):
            raise ValueError("Current study config has no approved sources")
        return sources
    record = _capture_identity_record(study_config, phase)
    if record is None:
        raise ValueError(f"Capture phase {phase} has no frozen source list")
    if not isinstance(record, dict):
        raise ValueError(f"Invalid capture identity record for phase {phase}")
    frozen = record.get("config", record.get("study_config"))
    if not isinstance(frozen, dict) or not isinstance(frozen.get("sources"), dict):
        raise ValueError(
            f"Capture phase {phase} has no frozen source list")
    return frozen["sources"]


def capture_source_identity_sha256(study_config, phase=None):
    """Source identity at capture time, from a frozen phase record if needed."""
    if not isinstance(study_config, dict):
        raise ValueError("Study config must be an object")
    phase = int(study_config.get("phase", 1) if phase is None else phase)
    current_phase = int(study_config.get("phase", 1))
    if phase == current_phase:
        return source_identity_sha256(study_config)
    record = _capture_identity_record(study_config, phase)
    if record is None:
        raise ValueError(
            f"Capture phase {phase} has no frozen source identity")
    if not isinstance(record, dict):
        raise ValueError(f"Invalid capture identity record for phase {phase}")
    declared = None
    for key in ("source_sha256", "source_identity_sha256"):
        value = record.get(key)
        if isinstance(value, str):
            if not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(f"Invalid frozen source identity for phase {phase}")
            declared = value
            break
    frozen = record.get("config", record.get("study_config"))
    if isinstance(frozen, dict):
        computed = source_identity_sha256(frozen)
        if declared is not None and declared != computed:
            raise ValueError(
                f"Frozen source identity does not match frozen sources for phase {phase}")
        return computed
    if declared is not None:
        return declared
    raise ValueError(f"Capture identity record for phase {phase} has no source identity")


def validate_study_config(study_config, require_approved=None):
    """Validate the owner-approved study config.

    Synthetic configs may omit approval, sources and capture metadata, but must
    declare an explicit seed when they sample or freeze.  Real configs must be
    approved, schema-tagged, source/rights/hash pinned, seeded, and carry an
    explicit sampling mode and split targets.
    """
    if not isinstance(study_config, dict):
        raise ValueError("Study config must be an object")
    synthetic = _is_synthetic(study_config)
    if require_approved is None:
        require_approved = not synthetic
    if not str(study_config.get("seed") or ""):
        raise ValueError("Study config requires an explicit seed")
    if synthetic:
        return study_config
    if study_config.get("schema") != CONFIG_SCHEMA:
        raise ValueError(f"Real study config must use schema {CONFIG_SCHEMA}")
    if require_approved:
        if study_config.get("approved") is not True:
            raise ValueError("Real study config is not owner-approved")
        if not study_config.get("approved_by") or not study_config.get("approved_at"):
            raise ValueError("Real study config lacks approval identity")
    sources = study_config.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise ValueError("Real study config requires approved sources")
    for book, source in sources.items():
        if not isinstance(source, dict):
            raise ValueError(f"Invalid approved source: {book}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(source.get("sha256") or "")):
            raise ValueError(f"Approved source has no SHA-256: {book}")
        if not str(source.get("rights") or "").strip():
            raise ValueError(f"Approved source has no rights record: {book}")
        if not str(source.get("author") or "").strip():
            raise ValueError(f"Approved source has no author: {book}")
    captures = study_config.get("captures")
    if not isinstance(captures, list) or not captures:
        raise ValueError("Real study config requires approved captures")
    if not any(isinstance(capture, dict) and capture.get("required") for capture in captures):
        raise ValueError("Real study config requires at least one required capture")
    sampling = study_config.get("sampling")
    if not isinstance(sampling, dict) or sampling.get("mode") not in {"census", "quota"}:
        raise ValueError("Real study config requires sampling.mode=census or quota")
    if sampling["mode"] == "quota" and not sampling.get("quotas"):
        raise ValueError("Quota sampling requires approved quotas")
    if sampling["mode"] == "census" and sampling.get("quotas"):
        raise ValueError("Census sampling cannot also set quotas")
    targets = (study_config.get("splits") or {}).get("targets")
    if not isinstance(targets, dict) or not targets:
        raise ValueError("Real study config requires explicit split targets")
    for name, value in targets.items():
        canonical_split(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Invalid split target for {name}: {value}")
    return study_config


def load_study_config(path, require_approved=True):
    """Load a config; real configs must have a matching frozen sidecar hash."""
    path = Path(path)
    config = json.loads(path.read_text(encoding="utf-8"))
    if require_approved and not _is_synthetic(config):
        sidecar = path.with_suffix(path.suffix + ".sha256")
        if not sidecar.is_file():
            raise FileNotFoundError(f"Approved config has no frozen hash: {sidecar}")
        recorded = sidecar.read_text(encoding="ascii").split()
        if not recorded or recorded[0] != file_sha256(path):
            raise ValueError(f"Approved config hash changed: {path}")
    return validate_study_config(config)


def validate_capture_request(study_config, books, books_dir):
    """Validate approved source identity before the native launcher starts."""
    if _is_synthetic(study_config):
        raise ValueError("Native capture requires a real owner-approved study config")
    validate_study_config(study_config, require_approved=True)
    sources = study_config["sources"]
    capture_identity_sha256(study_config)
    result = []
    for book in books:
        if book not in sources:
            raise ValueError(f"Book is not in the approved source list: {book}")
        path = Path(books_dir) / f"{book}.epub"
        if not path.is_file():
            raise FileNotFoundError(f"Missing EPUB: {path}")
        digest = file_sha256(path)
        if digest != sources[book]["sha256"]:
            raise ValueError(f"EPUB SHA-256 mismatch for {book}: {digest}")
        result.append({"book": book, "sha256": digest, "author": sources[book]["author"],
                       "rights": sources[book]["rights"]})
    return result


def _capture_specs(captures):
    if isinstance(captures, dict):
        if "path" in captures or "report" in captures:
            raw_specs = [captures]
        else:
            raw_specs = []
            for role, value in captures.items():
                values = value if isinstance(value, (list, tuple)) else [value]
                for item in values:
                    if isinstance(item, (str, Path)):
                        raw_specs.append({"path": str(item), "role": role})
                    else:
                        spec = dict(item)
                        spec.setdefault("role", role)
                        raw_specs.append(spec)
    else:
        raw_specs = list(captures or ())
    specs = []
    seen = set()
    for item in raw_specs:
        if isinstance(item, (str, Path)):
            item = {"path": str(item)}
        else:
            item = dict(item)
        if not item.get("role"):
            raise ValueError("Every capture needs a role")
        if not item.get("path"):
            raise ValueError(f"Capture {item['role']} has no path")
        key = (item.get("role"), int(item.get("phase", 1)),
               str(item.get("book") or ""), str(item.get("path")))
        if key in seen:
            raise ValueError(f"Duplicate capture spec: {key}")
        seen.add(key)
        specs.append(item)
    return specs


def _walk_capture_rows(node, path="$"):
    if isinstance(node, dict):
        if "candidate_id" in node or "occurrence_id" in node:
            yield path, node
            return
        for key, value in node.items():
            yield from _walk_capture_rows(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk_capture_rows(value, f"{path}[{index}]")


def _row_passages(row):
    """All distinct passage representations, so one field cannot hide another."""
    values = []
    for key in ("offline_excerpt", "sentence", "context", "excerpt", "passage",
                "target_sentence", "text"):
        value = row.get(key)
        if isinstance(value, str) and value.strip() and value not in values:
            values.append(value)
    native = row.get("native")
    if isinstance(native, dict):
        for value in _row_passages(native):
            if value not in values:
                values.append(value)
    return values


def _row_text(row):
    passages = _row_passages(row)
    return passages[0] if passages else ""


def _validate_v2_census(payload, book):
    census = payload.get("census")
    if not isinstance(census, dict) or census.get("complete") is not True:
        raise ValueError(f"Capture census is not complete: {book}")
    if census.get("page_count") != payload.get("final_page_count"):
        raise ValueError(f"Capture census page count changed: {book}")
    if not isinstance(census.get("pages"), dict) or not census["pages"]:
        raise ValueError(f"Capture census has no page totals: {book}")
    if int(census.get("painted_total", -1)) != len(_observations_list(payload)):
        raise ValueError(f"Capture census painted total mismatch: {book}")


def _validate_capture_payload(payload, spec, path):
    if not isinstance(payload, dict):
        raise ValueError(f"Capture is not an object: {path}")
    expected_schema = spec.get("schema")
    if spec.get("required") and not expected_schema:
        raise ValueError(f"Required capture lacks a pinned schema: {path}")
    if expected_schema and payload.get("schema") != expected_schema:
        raise ValueError(
            f"Capture schema mismatch for {path}: {payload.get('schema')!r}")
    status = payload.get("status")
    if status is not None and status not in PASSING_STATUSES:
        raise ValueError(f"Capture {path} is not a passing report: {status}")
    if spec.get("required") and status is None:
        raise ValueError(f"Required capture lacks a pass status: {path}")
    if payload.get("complete") is False:
        raise ValueError(f"Partial capture is not census evidence: {path}")
    if payload.get("capture_mode") == "dry-run":
        raise ValueError(f"Dry-run parity report is not capture evidence: {path}")
    if payload.get("schema") == CAPTURE_SCHEMA:
        if payload.get("role") not in {"pilot", "reserve", "final"}:
            raise ValueError(f"V2 capture has no explicit role: {path}")
        if status != "pass" or payload.get("complete") is not True:
            raise ValueError(f"V2 capture is not a complete passing report: {path}")
        if payload.get("capture_mode") != "capture":
            raise ValueError(f"V2 capture is not a real capture: {path}")
        if spec.get("required"):
            if not payload.get("config_sha256"):
                raise ValueError(f"V2 capture lacks study config hash: {path}")
            if not payload.get("source_sha256"):
                raise ValueError(f"V2 capture lacks source hash: {path}")
        for field, label in (("config_sha256", "config"),
                             ("source_sha256", "source"),
                             ("phase", "phase"),
                             ("role", "role")):
            if spec.get(field) is not None and payload.get(field) != spec[field]:
                raise ValueError(f"V2 capture {label} mismatch: {path}")
        _validate_v2_census(payload, payload.get("book") or path)
    return payload


def _row_summary(row, source, capture):
    identifier = row.get("candidate_id") or row.get("occurrence_id")
    native = row.get("native") if isinstance(row.get("native"), dict) else {}
    passages = _row_passages(row)
    fingerprints = [passage_fingerprints(text) for text in passages]
    page = row.get("page", native.get("page"))
    return {
        "row_key": f"{capture['index']}:{source}",
        "occurrence_id": str(identifier) if identifier is not None else None,
        "book": row.get("book") or capture.get("book") or "",
        "author": row.get("author") or native.get("author") or "",
        "page": page,
        "split": row.get("split") or row.get("planned_split") or capture.get("split") or "",
        "lemma": row.get("lemma") or row.get("canonical") or "",
        "surface": row.get("surface") or row.get("word") or "",
        "reason": row.get("reason") or row.get("exclusion_reason") or "",
        "capture_index": capture["index"],
        "capture_role": capture["role"],
        "capture_phase": capture["phase"],
        "capture_path": capture["path"],
        "capture_sha256": capture["sha256"],
        "capture_payload_sha256": capture["payload_sha256"],
        "source": source,
        "exact": fingerprints[0]["exact"] if fingerprints else None,
        "normalized": fingerprints[0]["normalized"] if fingerprints else None,
        "exact_all": [item["exact"] for item in fingerprints if item["exact"]],
        "normalized_all": [item["normalized"] for item in fingerprints if item["normalized"]],
        "token_count": max((item["token_count"] for item in fingerprints), default=0),
    }


def _required_missing(captures, required):
    missing = []
    for requirement in required or ():
        if isinstance(requirement, dict):
            role = requirement.get("role")
            phase = requirement.get("phase")
            book = requirement.get("book")
            schema = requirement.get("schema")
            digest = requirement.get("sha256") or requirement.get("expected_sha256")
        else:
            role, phase, book, schema, digest = requirement, None, None, None, None
        found = any(
            capture["role"] == role
            and (phase is None or capture["phase"] == int(phase))
            and (book is None or capture.get("book") == book)
            and (schema is None or capture.get("schema") == schema)
            and (digest is None or capture.get("sha256") == digest)
            for capture in captures)
        if not found:
            missing.append(requirement)
    return missing


def build_capture_index(captures, required_roles=(), required=None, study_config=None,
                        base_dir=None, require_approved=None):
    """Hash-bind raw pilot/reserve/final captures and every row they contain.

    Required captures must pin ``role``, ``phase``, ``schema`` and ``sha256``;
    a status-less or schema-less placeholder cannot satisfy the gate.
    """
    if required is not None:
        required_roles = required
    specs = _capture_specs(captures)
    config_sha = content_sha256(study_config) if study_config is not None else None
    approved_sources_sha = source_identity_sha256(study_config)
    capture_config_sha = capture_identity_sha256(study_config) if study_config is not None else None
    if study_config is not None:
        validate_study_config(study_config, require_approved=require_approved)
        if require_approved is not False and not _is_synthetic(study_config):
            for capture in _required_specs(study_config):
                if not capture.get("sha256") and not capture.get("expected_sha256"):
                    raise ValueError(
                        f"Required capture has no pinned SHA-256: {capture.get('path')}")
                if capture.get("schema") == CAPTURE_SCHEMA:
                    if not capture.get("payload_sha256"):
                        raise ValueError(
                            f"Required capture has no pinned payload SHA-256: {capture.get('path')}")
                    capture_phase = int(capture.get("phase", 1))
                    if capture.get("config_sha256") != capture_identity_sha256(
                            study_config, capture_phase):
                        raise ValueError(
                            f"Required capture config hash is not approved: {capture.get('path')}")
                    if capture.get("source_sha256") != capture_source_identity_sha256(
                            study_config, capture_phase):
                        raise ValueError(
                            f"Required capture source hash is not approved: {capture.get('path')}")
                    if not capture.get("book"):
                        raise ValueError(
                            f"Required capture has no book: {capture.get('path')}")
                    if capture.get("book") not in capture_sources_for_phase(
                            study_config, capture_phase):
                        raise ValueError(
                            f"Required capture book is not an approved source: {capture.get('path')}")
                elif capture.get("book"):
                    # Historical v1 reports may predate phase-aware source
                    # hashes; only enforce the source list when the book is
                    # actually available in the frozen phase.
                    if capture.get("book") not in capture_sources_for_phase(
                            study_config, int(capture.get("phase", 1))):
                        raise ValueError(
                            f"Required capture book is not an approved source: {capture.get('path')}")
                if not capture.get("schema"):
                    raise ValueError(
                        f"Required capture has no pinned schema: {capture.get('path')}")
                if "phase" not in capture:
                    raise ValueError(
                        f"Required capture has no pinned phase: {capture.get('path')}")
                if capture.get("role") not in {"pilot", "reserve", "final"}:
                    raise ValueError(
                        f"Required capture has no approved role: {capture.get('path')}")
                if not capture.get("required"):
                    raise ValueError(
                        f"Required capture flag missing: {capture.get('path')}")
    indexed_captures = []
    rows = []
    for index, spec in enumerate(specs):
        role = str(spec["role"])
        phase = int(spec.get("phase", 1))
        path = Path(spec["path"])
        if base_dir is not None and not path.is_absolute():
            path = Path(base_dir) / path
        if not path.is_file():
            raise FileNotFoundError(f"Missing required capture: {path}")
        digest = file_sha256(path)
        expected = spec.get("sha256") or spec.get("expected_sha256")
        if spec.get("required") and not expected:
            raise ValueError(f"Required capture has no pinned SHA-256: {path}")
        if expected and digest != expected:
            raise ValueError(f"Capture hash mismatch: {path}")
        sidecar = path.with_suffix(path.suffix + ".sha256")
        if sidecar.is_file():
            recorded = sidecar.read_text(encoding="ascii").split()
            if not recorded or recorded[0] != digest:
                raise ValueError(f"Capture sidecar hash mismatch: {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        _validate_capture_payload(payload, spec, path)
        expected_payload = spec.get("payload_sha256")
        if payload.get("schema") == CAPTURE_SCHEMA and spec.get("required") and not expected_payload:
            raise ValueError(f"Required capture has no pinned payload SHA-256: {path}")
        if expected_payload and content_sha256(payload) != expected_payload:
            raise ValueError(f"Capture payload hash mismatch: {path}")
        if study_config is not None and not _is_synthetic(study_config):
            capture_book = spec.get("book") or payload.get("book")
            if capture_book and capture_book not in capture_sources_for_phase(
                    study_config, phase):
                raise ValueError(
                    f"Capture book is not an approved source: {path}")
        path = path.resolve()
        capture = {
            "index": index,
            "path": str(path),
            "sha256": digest,
            "payload_sha256": content_sha256(payload),
            "role": role,
            "phase": phase,
            "split": spec.get("split") or "",
            "book": spec.get("book") or payload.get("book") or "",
            "schema": payload.get("schema"),
            "status": payload.get("status") or "unknown",
            "required": bool(spec.get("required")),
            "config_sha256": spec.get("config_sha256") or (
                capture_identity_sha256(study_config, phase)
                if study_config is not None
                and payload.get("schema") == CAPTURE_SCHEMA else None),
            "source_sha256": spec.get("source_sha256") or (
                capture_source_identity_sha256(study_config, phase)
                if study_config is not None
                and payload.get("schema") == CAPTURE_SCHEMA else None),
            "bytes": path.stat().st_size,
        }
        capture_rows = [_row_summary(row, source, capture)
                        for source, row in _walk_capture_rows(payload)]
        if spec.get("required") and not capture_rows and not spec.get("allow_empty"):
            raise ValueError(f"Required capture has no occurrence rows: {path}")
        capture["row_count"] = len(capture_rows)
        capture["row_fingerprint"] = content_sha256(capture_rows)
        indexed_captures.append(capture)
        rows.extend(capture_rows)
    missing = _required_missing(indexed_captures, required_roles)
    if study_config is not None:
        missing.extend(_required_missing(indexed_captures, _required_specs(study_config)))
    derived = derive_capture_index_maps(rows)
    row_set_sha256 = content_sha256(rows)
    index = {
        "schema": CAPTURE_INDEX_SCHEMA,
        "config_sha256": content_sha256(study_config) if study_config is not None else None,
        "capture_identity_sha256": capture_config_sha,
        "captures": indexed_captures,
        "rows": rows,
        "rows_by_key": derived["rows_by_key"],
        "by_occurrence": derived["by_occurrence"],
        "by_exact": derived["by_exact"],
        "by_normalized": derived["by_normalized"],
        "required": list(required_roles),
        "missing_required": missing,
        "complete": not missing,
        "row_count": len(rows),
        "row_set_sha256": row_set_sha256,
    }
    index["source_sha256"] = approved_sources_sha
    index["index_sha256"] = capture_index_digest(index)
    return index


def verify_capture_index(index, study_config=None):
    """Recompute row accounting so a crafted index cannot drop exclusions.

    This validates the index's internal row set against each capture's
    declared row count and fingerprint.  It does not replace raw capture hash
    validation, which build_capture_index performs from the report bytes.
    """
    if not isinstance(index, dict) or index.get("schema") != CAPTURE_INDEX_SCHEMA:
        raise ValueError("Invalid capture index schema")
    rows = index.get("rows")
    captures = index.get("captures")
    if not isinstance(rows, list) or not isinstance(captures, list):
        raise ValueError("Capture index rows/captures are malformed")
    if index.get("row_count") != len(rows):
        raise ValueError("Capture index row count does not match rows")
    if index.get("row_set_sha256") != content_sha256(rows):
        raise ValueError("Capture index row set hash mismatch")
    verify_capture_index_maps(index)
    rows_by_capture = collections.defaultdict(list)
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("capture_index"), int):
            raise ValueError("Capture index row has no capture identity")
        rows_by_capture[row["capture_index"]].append(row)
    seen_indices = set()
    for capture in captures:
        capture_index = capture.get("index")
        if not isinstance(capture_index, int) or capture_index in seen_indices:
            raise ValueError("Capture index has duplicate capture positions")
        seen_indices.add(capture_index)
        capture_rows = rows_by_capture.get(capture_index, [])
        if capture.get("row_count") != len(capture_rows):
            raise ValueError(
                f"Capture row count mismatch: {capture.get('path')}")
        if capture.get("row_fingerprint") != content_sha256(capture_rows):
            raise ValueError(
                f"Capture row fingerprint mismatch: {capture.get('path')}")
        for row in capture_rows:
            if row.get("capture_sha256") != capture.get("sha256"):
                raise ValueError(
                    f"Capture row source hash mismatch: {capture.get('path')}")
            if (row.get("capture_role"), row.get("capture_phase"),
                    row.get("capture_path"), row.get("capture_payload_sha256"),
                    row.get("capture_index")) != (
                        capture.get("role"), capture.get("phase"),
                        capture.get("path"), capture.get("payload_sha256"),
                        capture.get("index")):
                raise ValueError(
                    f"Capture row provenance mismatch: {capture.get('path')}")
            if row.get("book") and capture.get("book") and row["book"] != capture["book"]:
                raise ValueError(
                    f"Capture row book mismatch: {capture.get('path')}")
        if capture.get("required") and capture.get("schema") == CAPTURE_SCHEMA:
            if not capture.get("config_sha256") or not capture.get("source_sha256"):
                raise ValueError(
                    f"Capture lacks config/source hash: {capture.get('path')}")
        if capture.get("required") and not capture_rows and not capture.get("allow_empty"):
            raise ValueError(
                f"Required capture has no occurrence rows: {capture.get('path')}")
    if set(rows_by_capture) - seen_indices:
        raise ValueError("Capture index rows reference unknown captures")
    expected_index_hash = capture_index_digest(index)
    if index.get("index_sha256") != expected_index_hash:
        raise ValueError("Capture index content hash mismatch")
    if study_config is not None and not _is_synthetic(study_config):
        if index.get("capture_identity_sha256") != capture_identity_sha256(study_config):
            raise ValueError("Capture index config identity mismatch")
        required = _required_specs(study_config)
        missing = _required_missing(captures, required)
        if missing:
            raise ValueError(f"Capture index is missing required capture(s): {missing}")
        expected_config = content_sha256(study_config)
        expected_sources = source_identity_sha256(study_config)
        for spec in required:
            capture_phase = int(spec.get("phase", 1))
            if spec.get("book") not in capture_sources_for_phase(
                    study_config, capture_phase):
                raise ValueError(
                    f"Required capture book is not an approved source: {spec.get('path')}")
            if spec.get("schema") == CAPTURE_SCHEMA:
                expected_capture_config = capture_identity_sha256(
                    study_config, capture_phase)
                expected_capture_sources = capture_source_identity_sha256(
                    study_config, capture_phase)
            else:
                expected_capture_config = spec.get("config_sha256")
                expected_capture_sources = spec.get("source_sha256")
            key = (spec.get("role"), capture_phase,
                   spec.get("book"), spec.get("schema"),
                   spec.get("sha256") or spec.get("expected_sha256"),
                   expected_capture_config, expected_capture_sources)
            payload_pin = spec.get("payload_sha256")
            if not any(
                    (capture.get("role"), capture.get("phase"),
                     capture.get("book"), capture.get("schema"), capture.get("sha256"),
                     capture.get("config_sha256"), capture.get("source_sha256")) == key
                    and (payload_pin is None or capture.get("payload_sha256") == payload_pin)
                    for capture in captures):
                raise ValueError(f"Capture index does not match approved capture: {key}")
        for capture in captures:
            if not capture.get("required"):
                continue
            if (capture.get("schema") != CAPTURE_SCHEMA
                    and capture.get("source_sha256") is None):
                continue
            expected_capture_source = capture_source_identity_sha256(
                study_config, capture.get("phase", 1))
            if capture.get("source_sha256") != expected_capture_source:
                raise ValueError(
                    f"Capture source identity mismatch: {capture.get('path')}")
        expected_index_sources = capture_source_identity_sha256(
            study_config, study_config.get("phase", 1))
        if index.get("source_sha256") != expected_index_sources:
            raise ValueError("Capture index source hash mismatch")
        if index.get("config_sha256") != expected_config:
            raise ValueError("Capture index config hash mismatch")
    return True


def verified_capture_wrapper(index, capture):
    """Return a hash-bound wrapper that frame construction can re-verify."""
    verify_capture_index(index)
    if capture.get("row_count") != len([
            row for row in index["rows"]
            if row.get("capture_index") == capture.get("index")]):
        raise ValueError(f"Capture row count changed: {capture['path']}")
    payload = json.loads(Path(capture["path"]).read_text(encoding="utf-8"))
    if content_sha256(payload) != capture["payload_sha256"]:
        raise ValueError(f"Capture payload hash changed: {capture['path']}")
    return {"path": capture["path"], "sha256": capture["sha256"],
            "payload_sha256": capture["payload_sha256"], "report": payload,
            "role": capture["role"], "phase": capture["phase"],
            "book": capture["book"], "required": capture.get("required", False)}


def _public_overlap(row, kind):
    return {
        "occurrence_id": row["occurrence_id"],
        "book": row["book"],
        "page": row["page"],
        "split": row["split"],
        "capture_role": row["capture_role"],
        "capture_phase": row["capture_phase"],
        "capture_path": row["capture_path"],
        "kind": kind,
    }


def _is_prior(other, phase):
    return other["capture_role"] in {"pilot", "reserve"} or other["capture_phase"] < phase


def prior_capture_overlaps(index, phase):
    """Return final rows sharing a passage or occurrence ID with prior captures."""
    phase = int(phase)
    derived = derive_capture_index_maps(index["rows"])
    current = [row for row in index["rows"]
               if row["capture_role"] == "final" and row["capture_phase"] == phase]
    found = {}
    for row in current:
        candidates = []
        for kind in ("exact_all", "normalized_all"):
            for fingerprint in row[kind]:
                candidates.extend(derived[f"by_{kind[:-4]}"].get(fingerprint, ()))
        if row["occurrence_id"]:
            candidates.extend(derived["by_occurrence"].get(row["occurrence_id"], ()))
        for other_key in candidates:
            other = derived["rows_by_key"][other_key]
            if other["row_key"] == row["row_key"]:
                continue
            if other["capture_path"] == row["capture_path"]:
                continue
            if not _is_prior(other, phase):
                continue
            kind = "occurrence_id" if other["occurrence_id"] == row["occurrence_id"] else "passage"
            found.setdefault((row["row_key"], other["row_key"]), {
                "final": _public_overlap(row, kind),
                "prior": _public_overlap(other, kind),
            })
    return [found[key] for key in sorted(found)]


def find_duplicate_passages(index, kind="normalized"):
    """Group repeated passages without returning any excerpt text."""
    if kind not in {"exact", "normalized"}:
        raise ValueError("Duplicate kind must be exact or normalized")
    groups = []
    derived = derive_capture_index_maps(index["rows"])
    for fingerprint, keys in derived[f"by_{kind}"].items():
        unique_keys = sorted(set(keys))
        if len(unique_keys) < 2:
            continue
        rows = [derived["rows_by_key"][key] for key in unique_keys]
        rows.sort(key=lambda row: row["row_key"])
        groups.append({
            "kind": kind,
            "fingerprint": fingerprint,
            "entries": [_public_overlap(row, kind) for row in rows],
            "cross_book": len({row["book"] for row in rows}) > 1,
            "cross_split": len({row["split"] for row in rows if row["split"]}) > 1,
            "cross_phase": len({row["capture_phase"] for row in rows}) > 1,
            "cross_capture": len({row["capture_path"] for row in rows}) > 1,
        })
    groups.sort(key=lambda group: group["fingerprint"])
    return groups


def _required_specs(study_config):
    captures = (study_config or {}).get("captures") or ()
    specs = [dict(spec) for spec in _capture_specs(captures) if spec.get("required")]
    seen = set()
    result = []
    for spec in specs:
        key = (str(spec.get("role")), int(spec.get("phase", 1)),
               str(spec.get("book") or ""),
               str(spec.get("sha256") or spec.get("expected_sha256") or ""))
        if key in seen:
            raise ValueError(f"Duplicate required capture: {key}")
        seen.add(key)
        result.append(spec)
    return result


def assert_independent_final(index, phase=2, required_roles=("pilot", "reserve", "final"),
                            required_captures=None, study_config=None):
    """Fail closed unless every required capture is present and final is clean."""
    verify_capture_index(index, study_config)
    requirements = list(required_captures or ())
    if study_config is not None:
        requirements.extend(_required_specs(study_config))
    missing = _required_missing(index["captures"], requirements)
    missing.extend(_required_missing(index["captures"], required_roles))
    if missing or not index.get("complete", False):
        raise ValueError(f"Independent final is missing required capture(s): {missing}")
    if int(phase) == 2:
        phase1_final = [spec for spec in requirements
                        if isinstance(spec, dict)
                        and spec.get("role") == "final"
                        and int(spec.get("phase", 1)) == 1]
        if not phase1_final:
            raise ValueError(
                "Phase-2 independent final requires a pinned phase-1 final capture")
        if not any(capture.get("role") == "final" and capture.get("phase") == 1
                   for capture in index["captures"]):
            raise ValueError("Phase-1 final capture is absent from the index")
    finals = [capture for capture in index["captures"]
              if capture["role"] == "final" and capture["phase"] == int(phase)]
    if not finals:
        raise ValueError(f"No final capture exists for phase {phase}")
    if requirements:
        matched = []
        for req in requirements:
            if not isinstance(req, dict):
                continue
            for capture in index["captures"]:
                if (capture["role"] == req.get("role", capture["role"])
                        and capture["phase"] == int(req.get("phase", capture["phase"]))
                        and (not req.get("book") or capture.get("book") == req["book"])
                        and (not req.get("schema") or capture.get("schema") == req["schema"])):
                    matched.append(capture)
        if not any(capture in finals for capture in matched):
            raise ValueError(f"No approved final capture exists for phase {phase}")
    overlaps = prior_capture_overlaps(index, phase)
    if overlaps:
        raise ValueError(
            f"Final phase {phase} reuses {len(overlaps)} previously captured passage(s)")
    final_keys = {row["row_key"] for row in index["rows"]
                  if row["capture_role"] == "final" and row["capture_phase"] == int(phase)}
    duplicates = []
    rows_by_key = derive_capture_index_maps(index["rows"])["rows_by_key"]
    for group in find_duplicate_passages(index, "normalized"):
        final_entries = [entry for entry in group["entries"]
                         if any(rows_by_key[key]["occurrence_id"] == entry["occurrence_id"]
                                and rows_by_key[key]["capture_path"] == entry["capture_path"]
                                for key in final_keys)]
        if len(final_entries) > 1:
            duplicates.append(group["fingerprint"])
    if duplicates:
        raise ValueError(
            f"Final phase {phase} contains {len(duplicates)} duplicate passage group(s)")
    return {
        "phase": phase,
        "final_captures": [capture["path"] for capture in finals],
        "prior_overlaps": 0,
        "duplicate_groups": 0,
    }


def _overlaps_for_record(record, index, phase):
    if not index:
        return []
    phase = int(phase)
    own_hash = record.get("capture_sha256")
    found = {}
    fingerprints = passage_fingerprints(record.get("context") or "")
    derived = derive_capture_index_maps(index["rows"])
    candidates = []
    if fingerprints["exact"]:
        candidates.extend(derived["by_exact"].get(fingerprints["exact"], ()))
    if fingerprints["normalized"]:
        candidates.extend(derived["by_normalized"].get(fingerprints["normalized"], ()))
    if record.get("occurrence_id"):
        candidates.extend(derived["by_occurrence"].get(record["occurrence_id"], ()))
    for key in candidates:
        other = derived["rows_by_key"][key]
        if own_hash and other["capture_sha256"] == own_hash:
            continue
        if not _is_prior(other, phase):
            continue
        kind = "occurrence_id" if other["occurrence_id"] == record.get("occurrence_id") else "passage"
        found[(key, kind)] = _public_overlap(other, kind)
    return [found[key] for key in sorted(found)]


def _inventory_entries(inventory):
    if inventory is None:
        return None
    if isinstance(inventory, dict):
        if isinstance(inventory.get("entries"), dict):
            return inventory["entries"]
        if isinstance(inventory.get("lemmas"), list):
            entries = {}
            for row in inventory["lemmas"]:
                if not isinstance(row, dict):
                    continue
                for key in (row.get("lemma"), row.get("canonical"), row.get("surface")):
                    if key:
                        entries[key] = row
            return entries
        return inventory
    if isinstance(inventory, (list, tuple, set)):
        return set(inventory)
    return None


def _inventory_aliases(inventory):
    if isinstance(inventory, dict) and isinstance(inventory.get("aliases"), dict):
        return inventory["aliases"]
    return {}


def resolve_inventory_entry(inventory, lemma, surface):
    """Resolve aliases exactly like dispatch_v2.lookup_entry, then require senses.

    Returns ``(canonical, entry, status)`` where status is ``present`` only when
    the resolved canonical entry has at least one candidate sense.
    """
    entries = _inventory_entries(inventory)
    if entries is None:
        return lemma, None, "not_provided"
    aliases = _inventory_aliases(inventory)
    canonical = aliases.get(lemma, lemma)
    if canonical is None:
        canonical = lemma
    if canonical != lemma and aliases.get(canonical) and aliases[canonical] != canonical:
        canonical = aliases[canonical]
    if not canonical:
        canonical = surface
        canonical = aliases.get(canonical, canonical)
    if not isinstance(entries, dict):
        for key in (canonical, lemma, surface):
            if key and key in entries:
                return key, key, "present"
        return canonical, None, "missing"
    entry = entries.get(canonical)
    if entry is None:
        # The bare mapping form may key entries by lemma/surface directly.
        for key in (lemma, surface):
            if key in entries:
                canonical = key
                entry = entries[key]
                break
    senses = None
    if isinstance(entry, dict):
        senses = entry.get("senses")
        if senses is None and "gloss" in entry:
            senses = [entry]
    elif isinstance(entry, (list, tuple)):
        senses = entry
    if entry is not None and isinstance(senses, (list, tuple)) and len(senses) > 0:
        return canonical, entry, "present"
    if entry is not None and senses is None:
        # A non-empty mapping entry without an explicit sense list is assumed
        # covered; empty dicts/lists are not candidate coverage.
        if isinstance(entry, dict) and entry:
            return canonical, entry, "present"
    return canonical, entry, "missing"


def inventory_status(inventory, lemma, surface):
    return resolve_inventory_entry(inventory, lemma, surface)[2]


def _merge_native(row):
    native = row.get("native")
    if isinstance(native, dict):
        return dict(native, **{key: value for key, value in row.items() if key != "native"})
    return dict(row)


def _observations_list(observations):
    if isinstance(observations, dict):
        for key in ("observations", "occurrences", "records", "cases"):
            value = observations.get(key)
            if isinstance(value, list):
                return [_merge_native(row) if isinstance(row, dict) else row
                        for row in value]
        if "book" in observations:
            return [observations]
        raise ValueError("Observation payload has no occurrence list")
    return [_merge_native(row) if isinstance(row, dict) else row
            for row in observations]


def _matches_rule(observation, rule):
    if not isinstance(rule, dict):
        return False
    for rule_key, obs_key in (("book", "book"), ("author", "author"),
                              ("lemma", "lemma"), ("surface", "surface"),
                              ("mode", "mode"), ("stratum", "stratum")):
        if rule_key in rule and observation.get(obs_key) != rule[rule_key]:
            return False
    for rule_key, obs_key in (("books", "book"), ("authors", "author"),
                              ("lemmas", "lemma"), ("surfaces", "surface")):
        if rule_key in rule and observation.get(obs_key) not in rule[rule_key]:
            return False
    page = observation.get("page")
    if "pages" in rule and page not in rule["pages"]:
        return False
    if "page_min" in rule and (page is None or page < rule["page_min"]):
        return False
    if "page_max" in rule and (page is None or page > rule["page_max"]):
        return False
    return True


def assign_stratum(observation, study_config):
    if observation.get("stratum"):
        return str(observation["stratum"])
    rules = study_config.get("strata")
    default = str(study_config.get("default_stratum", "unassigned"))
    if isinstance(rules, dict) and isinstance(rules.get("rules"), list):
        default = str(rules.get("default", default))
        rules = rules["rules"]
    elif isinstance(rules, dict):
        for name, rule in rules.items():
            if _matches_rule(observation, rule):
                return str(name)
        return default
    if isinstance(rules, list):
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            name = rule.get("name")
            if name and _matches_rule(observation, rule.get("match", rule)):
                return str(name)
    return default


def _assign_page_ordinals(rows):
    grouped = collections.defaultdict(list)
    for index, row in enumerate(rows):
        grouped[(row["book"], row["page"])].append(index)
    assigned = {}
    for indices in grouped.values():
        used = set()
        for index in indices:
            row = rows[index]
            explicit = row.get("page_ordinal", row.get("baseline_ordinal", row.get("ordinal")))
            if explicit is None:
                continue
            if isinstance(explicit, bool) or not isinstance(explicit, int) or explicit < 1:
                raise ValueError(f"Invalid page ordinal for {row['book']} page {row['page']}: {explicit}")
            if explicit in used:
                raise ValueError(f"Duplicate page ordinal {explicit} on {row['book']} page {row['page']}")
            used.add(explicit)
            assigned[index] = explicit
        following = 1
        for index in indices:
            if index in assigned:
                continue
            while following in used:
                following += 1
            assigned[index] = following
            used.add(following)
    return assigned


def _record_status(context_present, inv_status, target_status):
    if not context_present and inv_status == "missing":
        return "missing_context_and_inventory"
    if not context_present:
        return "missing_context"
    if inv_status == "missing":
        return "missing_inventory"
    if target_status == "invalid":
        return "invalid_target_byte"
    if target_status == "missing":
        return "missing_target_byte"
    return "ready"


def _resolve_author(row, study_config):
    author = row.get("author") or row.get("authors") or ""
    if author:
        return str(author)
    book = row["book"]
    configured = (study_config.get("authors") or {}).get(book)
    if configured:
        return str(configured)
    source = (study_config.get("sources") or {}).get(book) or {}
    return str(source.get("author") or "")


def _normalize_capture_envelope(payload, study_config, source_path=None, source_sha=None,
                                capture_base_dir=None):
    """Validate a capture report before flattening its observation rows."""
    if not isinstance(payload, dict):
        raise ValueError("Capture report must be an object")
    payload_sha = content_sha256(payload)
    book = payload.get("book")
    if not book:
        raise ValueError("Capture report has no book")
    book = str(book)
    if not _is_synthetic(study_config):
        if payload.get("schema") != CAPTURE_SCHEMA:
            raise ValueError(f"Real frame requires {CAPTURE_SCHEMA} reports")
        if payload.get("role") not in {"pilot", "reserve", "final"}:
            raise ValueError(f"Real capture requires an explicit role: {book}")
        if payload.get("status") != "pass" or payload.get("complete") is not True:
            raise ValueError("Real frame requires complete passing captures")
        if payload.get("capture_mode") != "capture":
            raise ValueError("Real frame cannot use dry-run capture output")
        _validate_v2_census(payload, book)
        phase = int(study_config.get("phase", 1))
        if int(payload.get("phase", -1)) != phase:
            raise ValueError(f"Capture phase mismatch for {book}")
        source = (study_config.get("sources") or {}).get(book)
        if not source:
            raise ValueError(f"Capture book is not an approved source: {book}")
        expected_capture = source.get("capture_sha256")
        if source_path is not None and expected_capture and expected_capture != source_sha:
            raise ValueError(f"Capture report hash mismatch for {book}")
    elif payload.get("complete") is False:
        raise ValueError("Cannot build a full painted frame from a partial capture")
    elif payload.get("capture_mode") == "dry-run":
        raise ValueError("Cannot build a sampling frame from dry-run parity output")
    rows = _observations_list(payload)
    if not _is_synthetic(study_config):
        for index, row in enumerate(rows):
            if not isinstance(row, dict) or row.get("page") is None:
                raise ValueError(
                    f"Capture row lacks page metadata for census: {book} row {index}")
            row.setdefault("book", book)
    page_totals = {}
    census = payload.get("census")
    if isinstance(census, dict) and isinstance(census.get("pages"), dict):
        for page, painted in census["pages"].items():
            if str(page).isdigit() and isinstance(painted, int) and not isinstance(painted, bool):
                page_totals[(book, int(page))] = painted
    elif isinstance(payload.get("pages"), list):
        for page in payload["pages"]:
            if isinstance(page, dict) and isinstance(page.get("page"), int):
                painted = page.get("painted")
                if isinstance(painted, int) and not isinstance(painted, bool):
                    page_totals[(book, page["page"])] = painted
    if not _is_synthetic(study_config) and not page_totals:
        raise ValueError(f"Capture has no per-page painted census: {book}")
    candidates = _capture_specs((study_config or {}).get("captures") or ())
    source_spec = None
    if source_path is not None:
        wanted = str(Path(source_path).resolve())
        for candidate in candidates:
            candidate_path = Path(candidate["path"])
            if capture_base_dir is not None and not candidate_path.is_absolute():
                candidate_path = Path(capture_base_dir) / candidate_path
            if str(candidate_path.resolve()) == wanted:
                source_spec = candidate
                break
    if source_spec is None and not _is_synthetic(study_config):
        raise ValueError(f"Capture report is not in the approved capture index: {book}")
    if not _is_synthetic(study_config):
        if source_spec is None:
            raise ValueError(f"Capture report is not in the approved capture index: {book}")
        if source_path is None:
            raise ValueError(f"Real capture must be supplied as a hash-bound report file: {book}")
        if source_spec.get("role") != payload.get("role"):
            raise ValueError(
                f"Capture role {payload.get('role')} does not match approved role {source_spec.get('role')}: {book}")
        if int(source_spec.get("phase", 1)) != int(payload.get("phase", -1)):
            raise ValueError(f"Capture phase does not match approved capture: {book}")
        if source_spec.get("book") and source_spec["book"] != book:
            raise ValueError(f"Capture book does not match approved capture: {book}")
        if source_spec.get("config_sha256") != payload.get("config_sha256"):
            raise ValueError(f"Capture config hash does not match approved capture: {book}")
        if int(payload.get("phase", 1)) == int(study_config.get("phase", 1)):
            if payload.get("config_sha256") != capture_identity_sha256(
                    study_config, payload.get("phase", 1)):
                raise ValueError(
                    f"Capture config identity does not match approved capture: {book}")
        if source_spec.get("source_sha256") != payload.get("source_sha256"):
            raise ValueError(f"Capture source hash does not match approved capture: {book}")
        phase_for_identity = int(payload.get("phase", 1))
        expected_capture_source = capture_source_identity_sha256(
            study_config, phase_for_identity)
        if payload.get("source_sha256") != expected_capture_source:
            raise ValueError(f"Capture source identity does not match approved sources: {book}")
    author = payload.get("author") or ""
    role = (payload.get("role") or payload.get("capture_role")
            or (source_spec or {}).get("role"))
    if role is None:
        if not _is_synthetic(study_config):
            raise ValueError(f"Real capture role is not approved: {book}")
        role = "pilot"
    phase = payload.get("phase")
    if phase is None:
        phase = (source_spec or {}).get("phase")
    if source_sha is None and source_spec is not None:
        source_sha = source_spec.get("sha256") or source_spec.get("expected_sha256")
    enriched = []
    for row in rows:
        item = dict(row)
        item.setdefault("book", book)
        if author and not item.get("author"):
            item["author"] = author
        if source_path is not None:
            item.setdefault("capture_path", str(source_path))
        if source_sha:
            # The hash-bound wrapper is authoritative; a row copied from a
            # previous report must not carry stale provenance.
            item["capture_sha256"] = source_sha
        item["capture_payload_sha256"] = payload_sha
        item.setdefault("capture_schema", payload.get("schema"))
        item.setdefault("capture_phase", phase)
        item.setdefault("capture_role", role)
        enriched.append(item)
    return enriched, page_totals


def _normalize_observations(observations, study_config, page_totals=None, normalized=False,
                           capture_base_dir=None):
    rows = []
    totals = dict(page_totals or {})
    if normalized:
        return list(observations), totals
    raw_items = observations if isinstance(observations, list) else [observations]
    if not _is_synthetic(study_config):
        wrapped = []
        for item in raw_items:
            if not isinstance(item, dict) or not isinstance(item.get("report"), dict):
                raise ValueError(
                    "Real frame requires hash-bound {report, sha256, payload_sha256, path} wrappers")
            digest, path = item.get("sha256"), item.get("path")
            if not digest or not path:
                raise ValueError("Real capture wrapper requires path and SHA-256")
            if not Path(path).is_file():
                raise FileNotFoundError(f"Missing capture report: {path}")
            if file_sha256(path) != digest:
                raise ValueError(f"Capture file hash mismatch: {path}")
            payload = item["report"]
            if not item.get("payload_sha256") or content_sha256(payload) != item["payload_sha256"]:
                raise ValueError(f"Capture payload hash mismatch: {path}")
            wrapped.append((payload, path, digest, item["payload_sha256"]))
        for payload, path, digest, payload_sha in wrapped:
            values, envelope_totals = _normalize_capture_envelope(
                payload, study_config, source_path=path, source_sha=digest,
                capture_base_dir=capture_base_dir)
            for value in values:
                value["capture_payload_sha256"] = payload_sha
            rows.extend(values)
            totals.update(envelope_totals)
        return rows, totals
    envelopes = []
    for item in raw_items:
        if isinstance(item, dict) and "book" in item:
            envelopes.append(item)
        else:
            envelopes = []
            break
    if envelopes:
        for envelope in envelopes:
            values, envelope_totals = _normalize_capture_envelope(envelope, study_config)
            rows.extend(values)
            totals.update(envelope_totals)
        return rows, totals
    return list(observations), totals


def build_frame(observations, study_config, page_totals=None, normalized=False,
                capture_base_dir=None):
    """Return every baseline-painted occurrence before WSD filtering."""
    study_config = study_config or {}
    validate_study_config(study_config)
    rows, totals = _normalize_observations(
        observations, study_config, page_totals, normalized,
        capture_base_dir=capture_base_dir)
    prepared = []
    page_counts = collections.Counter()
    for index, raw in enumerate(rows):
        if not isinstance(raw, dict):
            raise ValueError(f"Observation {index} is not an object")
        row = dict(raw)
        book = row.get("book") or row.get("book_id")
        if not book:
            raise ValueError(f"Observation {index} has no book")
        page = row.get("page")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise ValueError(f"Observation {index} has invalid page: {page}")
        row["book"] = str(book)
        row["page"] = page
        page_counts[(str(book), page)] += 1
        prepared.append(row)
    for key, expected in sorted(totals.items()):
        if isinstance(key, tuple) and len(key) == 2:
            book, page = key
        else:
            book, separator, page_text = str(key).rpartition(":")
            if not separator or not book or not page_text.isdigit():
                raise ValueError(f"Invalid painted census key: {key}")
            page = int(page_text)
        found = page_counts.get((str(book), int(page)), 0)
        if found != int(expected):
            raise ValueError(
                f"Painted census mismatch for {book} page {page}: "
                f"expected {expected}, found {found}")
    ordinals = _assign_page_ordinals(prepared)
    cap = int(study_config.get("cap", study_config.get("max_scores_per_page", DEFAULT_CAP)))
    if cap < 1:
        raise ValueError("The scoring cap must be positive")
    inventory = study_config.get("inventory")
    records = []
    seen_ids = set()
    for index, row in enumerate(prepared):
        ordinal = ordinals[index]
        lookup_key = str(row.get("lookup_key") or row.get("surface")
                         or row.get("word") or row.get("key") or "")
        display_surface = str(row.get("display_surface") or row.get("surface")
                               or row.get("word") or row.get("key") or lookup_key)
        surface = lookup_key or display_surface
        lemma = str(row.get("lemma") or row.get("canonical") or lookup_key or surface)
        context = row.get("context")
        if context is None:
            context = row.get("sentence")
        if context is None:
            context = row.get("excerpt")
        context = context if isinstance(context, str) else ""
        target_byte = row.get("target_byte")
        target_status = target_byte_status(context, display_surface or surface, target_byte)
        inv_status = inventory_status(inventory, lemma, surface)
        author = _resolve_author(row, study_config)
        if not _is_synthetic(study_config) and not author:
            raise ValueError(f"No author identity for {row['book']}")
        locator = row.get("locator") or row.get("pos0") or ""
        end_locator = row.get("end_locator") or row.get("pos1") or ""
        occurrence_id = row.get("occurrence_id") or row.get("candidate_id")
        if not occurrence_id:
            occurrence_id = f"{row['book']}:{row['page']}:{ordinal}:{surface}"
        if occurrence_id in seen_ids:
            raise ValueError(f"Duplicate painted occurrence ID: {occurrence_id}")
        seen_ids.add(occurrence_id)
        layout = row.get("layout")
        if not isinstance(layout, dict):
            layout = {}
        for key in ("font_size", "line_spacing", "viewport", "hint_position",
                    "min_band", "line_density", "include_specialist", "page_count"):
            if key in row and key not in layout:
                layout[key] = row[key]
        status = _record_status(bool(context.strip()), inv_status, target_status)
        record = {
            "occurrence_id": str(occurrence_id),
            "book": row["book"],
            "author": author,
            "page": row["page"],
            "page_ordinal": ordinal,
            "baseline_ordinal": ordinal,
            "cap_limit": cap,
            "cap_eligible": ordinal <= cap,
            "first_12_eligible": ordinal <= DEFAULT_CAP,
            "locator": locator,
            "end_locator": end_locator,
            "surface": surface,
            "display_surface": display_surface,
            "lookup_key": lookup_key or surface,
            "lemma": lemma,
            "baseline_gloss": str(row.get("baseline_gloss") or row.get("gloss")
                                  or row.get("hint_text") or ""),
            "layout": copy.deepcopy(layout),
            "stratum": assign_stratum(row, study_config),
            "mode": row.get("mode") or row.get("capture_mode_label"),
            "random_qa": copy.deepcopy(row.get("random_qa")),
            "challenge": bool(row.get("challenge", False)),
            "context": context,
            "target_byte": target_byte,
            "target_byte_status": target_status,
            "inventory_status": inv_status,
            "status": status,
            "drawable": True,
            "draw_probability": 1.0,
            "inclusion_probability": 1.0,
            "weight": 1.0,
            "capture_path": row.get("capture_path"),
            "capture_sha256": row.get("capture_sha256"),
            "capture_payload_sha256": row.get("capture_payload_sha256"),
            "capture_schema": row.get("capture_schema"),
            "capture_role": row.get("capture_role"),
            "capture_phase": row.get("capture_phase"),
            "chapter": row.get("chapter") or "",
            "title": row.get("title") or "",
        }
        records.append(record)
    records.sort(key=lambda row: (row["book"], row["page"], row["page_ordinal"],
                                  row["occurrence_id"]))
    status_counts = collections.Counter(row["status"] for row in records)
    stratum_counts = collections.Counter(row["stratum"] for row in records)
    frame = {
        "schema": FRAME_SCHEMA,
        "seed": str(study_config.get("seed", "")),
        "synthetic": _is_synthetic(study_config),
        "cap": cap,
        "config_sha256": content_sha256(study_config),
        "records": records,
        "counts": {
            "painted": len(records),
            "by_status": dict(sorted(status_counts.items())),
            "by_stratum": dict(sorted(stratum_counts.items())),
            "cap_eligible": sum(1 for row in records if row["cap_eligible"]),
            "overflow": sum(1 for row in records if not row["cap_eligible"]),
        },
    }
    frame["content_sha256"] = content_sha256(records)
    return frame


def boilerplate_reason(record, study_config):
    config = (study_config or {}).get("boilerplate") or {}
    text = "\n".join(str(record.get(key) or "") for key in ("context", "chapter", "title"))
    folded = text.casefold()
    if "project gutenberg" in folded and ("license" in folded or "licence" in folded):
        return "gutenberg_license"
    for pattern in config.get("patterns", ()):
        if re.search(pattern, text, flags=re.IGNORECASE):
            return "configured_pattern"
    fingerprints = set(config.get("normalized_sha256", ()))
    if fingerprints:
        normalized = normalize_passage(record.get("context") or "")
        if normalized and sha256_text(normalized) in fingerprints:
            return "configured_fingerprint"
    return None


def _repeated_boilerplate(records, study_config):
    config = (study_config or {}).get("boilerplate") or {}
    threshold = config.get("repeat_threshold")
    if not threshold:
        return set()
    threshold = int(threshold)
    max_tokens = int(config.get("repeat_max_tokens", 80))
    locations = collections.defaultdict(set)
    for index, record in enumerate(records):
        normalized = normalize_passage(record.get("context") or "")
        if not normalized or len(normalized.split()) > max_tokens:
            continue
        locations[sha256_text(normalized)].add((record["book"], record["page"]))
    repeated = {fingerprint for fingerprint, places in locations.items()
                if len(places) >= threshold}
    result = set()
    for index, record in enumerate(records):
        normalized = normalize_passage(record.get("context") or "")
        if normalized and sha256_text(normalized) in repeated:
            result.add(index)
    return result


def prepare_records(frame, study_config, capture_index=None, apply_page_cap=True, phase=None):
    """Mark pre-draw exclusions and page-cap probabilities on private copies."""
    study_config = study_config or {}
    if phase is None:
        phase = int(study_config.get("phase", 1))
    sampling = study_config.get("sampling") or {}
    seed = str(sampling.get("seed") or study_config.get("seed") or "")
    records = [copy.deepcopy(record) for record in frame["records"]]
    if not seed:
        raise ValueError("Sampling requires an explicit seed")
    for record in records:
        record["capture_path"] = record.get("capture_path")
        record["capture_sha256"] = record.get("capture_sha256")
        record["capture_role"] = record.get("capture_role")
        record["capture_phase"] = record.get("capture_phase")
        record["draw_status"] = "eligible"
        record["exclusion_reason"] = None
        record["draw_probability"] = 0.0
        record["inclusion_probability"] = 0.0
        record["page_inclusion_probability"] = 1.0
        record["weight"] = 0.0
    log = collections.Counter()
    for record in records:
        reason = boilerplate_reason(record, study_config)
        if reason:
            record["draw_status"] = "rejected_boilerplate"
            record["exclusion_reason"] = reason
            log[reason] += 1
    repeated = _repeated_boilerplate(records, study_config)
    for index in sorted(repeated):
        record = records[index]
        if record["draw_status"] == "eligible":
            record["draw_status"] = "rejected_boilerplate"
            record["exclusion_reason"] = "repeated_boilerplate"
            log["repeated_boilerplate"] += 1
    # Duplicate passages are flagged as conflicts, not silently removed from
    # the frame.  A draw fails closed if a conflict would be sampled twice.
    groups = collections.defaultdict(list)
    for index, record in enumerate(records):
        if record["draw_status"] != "eligible":
            continue
        normalized = normalize_passage(record.get("context") or "")
        if normalized:
            groups[sha256_text(normalized)].append(index)
    for indices in groups.values():
        if len(indices) < 2:
            continue
        indices.sort(key=lambda index: (
            records[index]["book"], records[index]["page"],
            records[index]["page_ordinal"],
            stable_priority(seed, "dedupe", records[index]["occurrence_id"])))
        for index in indices:
            records[index]["duplicate_group_size"] = len(indices)
        log["duplicate_passage_groups"] += 1
        log["duplicate_passage_rows"] += len(indices)
    for record in records:
        overlaps = _overlaps_for_record(record, capture_index, phase)
        record["_prior_overlaps"] = overlaps
        record["_prior_final_tuning_block"] = any(
            overlap["capture_role"] == "final"
            and overlap["capture_phase"] < int(phase) for overlap in overlaps)
        record["_prior_capture_overlap"] = bool(overlaps)
    if apply_page_cap:
        page_max = sampling.get("page_max", sampling.get("per_page_max"))
        if page_max is not None:
            pages = collections.defaultdict(list)
            for index, record in enumerate(records):
                if record["draw_status"] != "eligible":
                    continue
                key = (record["book"], record["page"])
                if isinstance(page_max, dict):
                    if record["stratum"] not in page_max:
                        raise ValueError(
                            f"No page cap for stratum={record['stratum']}")
                    key = (record["book"], record["page"], record["stratum"])
                pages[key].append(index)
            for key, indices in pages.items():
                stratum = key[2] if len(key) == 3 else None
                limit = page_max.get(stratum) if isinstance(page_max, dict) else page_max
                if limit is None:
                    continue
                limit = int(limit)
                if limit < 0:
                    raise ValueError("Page cap cannot be negative")
                indices.sort(key=lambda index: (
                    records[index]["baseline_ordinal"],
                    stable_priority(seed, "page", records[index]["occurrence_id"])))
                for position, index in enumerate(indices):
                    record = records[index]
                    record["page_inclusion_probability"] = 1.0 if position < limit else 0.0
                    if position >= limit:
                        record["draw_status"] = "rejected_page_cap"
                        record["exclusion_reason"] = "page_cap"
                        record["draw_probability"] = 0.0
                        record["inclusion_probability"] = 0.0
                        record["weight"] = 0.0
                        log["page_cap"] += 1
    return records, dict(sorted(log.items()))


def _quota_cells(sampling):
    spec = sampling.get("quotas", sampling.get("quota"))
    if spec is None:
        return None, None
    if isinstance(spec, bool):
        raise ValueError("Invalid sampling quota")
    if isinstance(spec, int):
        if spec < 0:
            raise ValueError("Sampling quota cannot be negative")
        return "total", spec
    cells = {}
    if isinstance(spec, list):
        for item in spec:
            if not isinstance(item, dict) or "quota" not in item:
                raise ValueError("Quota cells need stratum/book and quota")
            quota = int(item["quota"])
            if quota < 0:
                raise ValueError("Sampling quota cannot be negative")
            cells[(item.get("stratum"), item.get("book"))] = quota
        return "cells", cells
    if not isinstance(spec, dict):
        raise ValueError("Unsupported sampling quota configuration")
    if "cells" in spec or "per_book" in spec or "per_stratum" in spec:
        for item in spec.get("cells", ()):
            quota = int(item["quota"])
            cells[(item.get("stratum"), item.get("book"))] = quota
        for stratum, quota in (spec.get("per_stratum") or {}).items():
            cells[(stratum, None)] = int(quota)
        for book, quota in (spec.get("per_book") or {}).items():
            cells[(None, book)] = int(quota)
        return "cells", cells
    for key, value in spec.items():
        if isinstance(value, dict):
            for book, quota in value.items():
                cells[(key, book)] = int(quota)
        elif isinstance(value, int) and not isinstance(value, bool):
            if "|" in key:
                stratum, book = key.split("|", 1)
                cells[(stratum, book)] = int(value)
            else:
                cells[(key, None)] = int(value)
        else:
            raise ValueError(f"Invalid quota for {key}")
    if any(quota < 0 for quota in cells.values()):
        raise ValueError("Sampling quota cannot be negative")
    return "cells", cells


def _cell_for(record, mode, quotas):
    if mode == "total":
        return ("*", "*")
    exact = (record["stratum"], record["book"])
    if exact in quotas:
        return exact
    by_stratum = (record["stratum"], None)
    if by_stratum in quotas:
        return by_stratum
    by_book = (None, record["book"])
    if by_book in quotas:
        return by_book
    raise ValueError(
        f"No sampling quota for stratum={record['stratum']} book={record['book']}")


def _sample(frame, study_config, capture_index=None):
    study_config = study_config or {}
    validate_study_config(study_config)
    if not str(study_config.get("seed") or ""):
        raise ValueError("Sampling requires an explicit seed")
    _require_frame_binding(frame, study_config, capture_index)
    sampling = study_config.get("sampling") or {}
    mode_name = sampling.get("mode")
    if mode_name not in {"census", "quota"}:
        raise ValueError("Sampling requires explicit sampling.mode=census or quota")
    seed = str(sampling.get("seed") or study_config.get("seed") or "")
    records, exclusion_log = prepare_records(
        frame, study_config, capture_index, phase=int(study_config.get("phase", 1)))
    for record in records:
        if record["_prior_final_tuning_block"] and record["draw_status"] == "eligible":
            record["draw_status"] = "rejected_prior_final"
            record["exclusion_reason"] = "phase1_final_tuning_exclusion"
            exclusion_log["phase1_final_tuning_exclusion"] = (
                exclusion_log.get("phase1_final_tuning_exclusion", 0) + 1)
    eligible = [record for record in records if record["draw_status"] == "eligible"]
    mode, quotas = _quota_cells(sampling)
    if mode_name == "census" and mode is not None:
        raise ValueError("Census mode cannot include quotas")
    if mode_name == "quota" and mode is None:
        raise ValueError("Quota mode requires explicit quotas")
    selected = []
    if mode_name == "census":
        for record in eligible:
            probability = record["page_inclusion_probability"]
            record["draw_probability"] = probability
            record["inclusion_probability"] = probability
            record["weight"] = 1.0 / probability if probability > 0 else 0.0
            record["draw_status"] = "selected"
            selected.append(record)
    else:
        grouped = collections.defaultdict(list)
        for record in eligible:
            grouped[_cell_for(record, mode, quotas)].append(record)
        if mode == "total":
            if quotas > len(eligible):
                raise ValueError(
                    f"Sampling requires {quotas} occurrence(s); found {len(eligible)}")
            configured_cells = [("*", "*")]
        else:
            configured_cells = list(quotas)
            for cell in configured_cells:
                if cell not in grouped and quotas[cell] > 0:
                    raise ValueError(
                        f"Sampling cell {cell} requires {quotas[cell]} occurrence(s); found 0")
        for cell in configured_cells:
            members = grouped.get(cell, [])
            quota = quotas if mode == "total" else quotas[cell]
            members.sort(key=lambda record: stable_priority(
                seed, "draw", record["occurrence_id"]))
            if quota > len(members):
                raise ValueError(
                    f"Sampling cell {cell} requires {quota} occurrence(s); "
                    f"found {len(members)}")
            if quota == 0:
                conditional = 0.0
            elif quota == len(members):
                conditional = 1.0
            else:
                conditional = quota / len(members)
            for position, record in enumerate(members):
                probability = conditional * record["page_inclusion_probability"]
                record["draw_probability"] = probability
                record["inclusion_probability"] = probability
                record["weight"] = 1.0 / probability if probability > 0 else 0.0
                if position < quota:
                    record["draw_status"] = "selected"
                    selected.append(record)
                else:
                    record["draw_status"] = "reserve_unneeded"
                    record["exclusion_reason"] = "sampling_quota"
    selected_groups = collections.Counter(
        normalize_passage(record.get("context") or "") for record in selected
        if normalize_passage(record.get("context") or ""))
    conflicts = [text for text, count in selected_groups.items() if count > 1]
    if conflicts:
        raise ValueError(
            f"Sampling selected {len(conflicts)} duplicate passage group(s); "
            "resolve the conflict before drawing")
    selected.sort(key=lambda record: (record["stratum"], record["book"],
                                      record["page"], record["page_ordinal"],
                                      record["occurrence_id"]))
    selected_ids = {record["occurrence_id"] for record in selected}
    inclusion = []
    excluded = []
    for record in records:
        item = {
            "occurrence_id": record["occurrence_id"],
            "book": record["book"],
            "page": record["page"],
            "page_ordinal": record["page_ordinal"],
            "baseline_ordinal": record["baseline_ordinal"],
            "cap_eligible": record["cap_eligible"],
            "stratum": record["stratum"],
            "draw_status": record["draw_status"],
            "draw_probability": record["draw_probability"],
            "inclusion_probability": record["inclusion_probability"],
            "weight": record["weight"],
            "exclusion_reason": record["exclusion_reason"],
        }
        inclusion.append(item)
        if record["occurrence_id"] not in selected_ids:
            excluded.append(item)
    counts = collections.Counter(record["draw_status"] for record in records)
    sample = {
        "schema": SAMPLE_SCHEMA,
        "seed": seed,
        "mode": mode_name,
        "frame_sha256": frame.get("content_sha256") or content_sha256(frame["records"]),
        "config_sha256": content_sha256(study_config),
        "records": selected,
        "inclusion": inclusion,
        "excluded": excluded,
        "exclusion_log": exclusion_log,
        "counts": {
            "frame": len(records),
            "eligible": len(eligible),
            "selected": len(selected),
            "by_draw_status": dict(sorted(counts.items())),
        },
    }
    sample["all_records"] = records
    return sample, records


def draw_sample(frame, study_config, capture_index=None):
    """Deterministically draw the approved sampling design."""
    sample, _ = _sample(frame, study_config, capture_index)
    sample.pop("all_records", None)
    return sample


def _split_targets(split_config):
    targets = split_config.get("targets", split_config.get("quotas"))
    if not isinstance(targets, dict) or not targets:
        raise ValueError("Freeze requires explicit per-split targets")
    result = {}
    canonical_names = set()
    for name, value in targets.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Invalid target for split {name}: {value}")
        canonical = canonical_split(name)
        if canonical in canonical_names:
            raise ValueError(f"Duplicate split target for {canonical}")
        canonical_names.add(canonical)
        result[str(name)] = value
    return result


def _components(records):
    """Union book and author identities so missing context cannot split a book."""
    parent = {}

    def find(item):
        parent.setdefault(item, item)
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(left, right):
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left

    for record in records:
        book = ("book", record["book"])
        find(book)
        if record.get("author"):
            union(book, ("author", record["author"]))
    components = collections.defaultdict(list)
    for record in records:
        components[find(("book", record["book"]))].append(record)
    result = {}
    for members in components.values():
        key = stable_priority("component", *sorted(
            {f"book:{record['book']}" for record in members}
            | {f"author:{record['author']}" for record in members if record.get("author")}))
        for record in members:
            result[record["occurrence_id"]] = key
    return result


def _component_split(members, assignments, split_names):
    found = set()
    for record in members:
        for key in (record["book"], record.get("author")):
            if key and key in assignments:
                found.add(assignments[key])
    if not found:
        raise ValueError(f"No split assignment for book {members[0]['book']}")
    if len(found) > 1:
        raise ValueError(
            f"Book/author identity maps to multiple splits: {sorted(found)}")
    split = found.pop()
    if split not in split_names:
        raise ValueError(f"Assignment names unknown split: {split}")
    return split


def _group_assignments(records, split_names, targets, seed):
    components = collections.defaultdict(list)
    for record in records:
        components[record["_component"]].append(record)
    remaining = {name: targets[name] for name in split_names}
    assignments = {}
    ordered = sorted(components, key=lambda key: stable_priority(seed, "split-group", key))
    for component in ordered:
        available = [name for name in split_names if remaining[name] > 0]
        if not available:
            available = list(split_names)
        chosen = sorted(available, key=lambda name: (-remaining[name], name))[0]
        assignments[component] = chosen
        remaining[chosen] -= len(components[component])
    return assignments


def _require_frame_binding(frame, study_config, capture_index):
    if frame.get("content_sha256") != content_sha256(frame.get("records")):
        raise ValueError("Frame content hash mismatch")
    if bool(frame.get("synthetic")) != _is_synthetic(study_config):
        raise ValueError("Frame synthetic status differs from the study config")
    if not _is_synthetic(study_config):
        if not _required_specs(study_config):
            raise ValueError("Real study requires approved capture reports")
        if frame.get("config_sha256") != content_sha256(study_config):
            raise ValueError("Frame was built from a different study config")
        if capture_index is None:
            raise ValueError("Real sampling/freeze requires a capture index")
        if capture_index.get("config_sha256") != content_sha256(study_config):
            raise ValueError("Capture index was built from a different study config")
        verify_capture_index(capture_index, study_config)
        captures_by_hash = {}
        for capture in capture_index["captures"]:
            captures_by_hash.setdefault(capture["sha256"], []).append(capture)
        captures_by_payload = {}
        for capture in capture_index["captures"]:
            captures_by_payload.setdefault(capture["payload_sha256"], []).append(capture)
        for record in frame["records"]:
            candidates = [capture for capture in captures_by_hash.get(
                              record.get("capture_sha256"), ())
                          if capture in captures_by_payload.get(
                              record.get("capture_payload_sha256"), ())]
            matches = [capture for capture in candidates
                       if (capture.get("role"), capture.get("phase"),
                           capture.get("book"), capture.get("schema"),
                           capture.get("config_sha256"))
                       == (record.get("capture_role"), record.get("capture_phase"),
                           record.get("book"), record.get("capture_schema"),
                           capture_identity_sha256(
                               study_config, record.get("capture_phase", 1)))]
            if len(matches) != 1:
                raise ValueError(
                    f"Frame row is not bound to exactly one indexed capture: {record['occurrence_id']}")
            capture = matches[0]
            if capture.get("required") is not True:
                raise ValueError(
                    f"Frame row comes from an unrequired capture: {record['occurrence_id']}")
            source = (capture_sources_for_phase(
                study_config, record.get("capture_phase", 1)).get(record["book"]) or {})
            if source.get("capture_sha256") and source["capture_sha256"] != record.get("capture_sha256"):
                raise ValueError(
                    f"Frame row capture hash differs from approved source: {record['occurrence_id']}")


def _final_capture_membership(record, capture_index, phase):
    if not capture_index or not record.get("capture_sha256"):
        return False
    if record.get("capture_role") != "final" or record.get("capture_phase") != int(phase):
        return False
    indexed_capture = None
    for capture in capture_index.get("captures", ()):
        if capture.get("sha256") == record.get("capture_sha256"):
            if indexed_capture is not None:
                return False
            indexed_capture = capture
    if indexed_capture is None:
        return False
    if not (indexed_capture.get("required") is True
            and indexed_capture.get("role") == "final"
            and indexed_capture.get("phase") == int(phase)
            and indexed_capture.get("book") == record.get("book")
            and indexed_capture.get("schema") == record.get("capture_schema")):
        return False
    fingerprints = passage_fingerprints(record.get("context") or "")
    derived = derive_capture_index_maps(capture_index["rows"])
    for key in derived["by_occurrence"].get(record["occurrence_id"], ()):
        other = derived["rows_by_key"][key]
        if other["capture_sha256"] != record.get("capture_sha256"):
            continue
        if other.get("capture_payload_sha256") != record.get("capture_payload_sha256"):
            continue
        if fingerprints["exact"] and fingerprints["exact"] in other["exact_all"]:
            return True
        if fingerprints["normalized"] and fingerprints["normalized"] in other["normalized_all"]:
            return True
        if not fingerprints["exact"] and not other["exact_all"]:
            return True
    return False


def _scoring_case(record, split_name):
    identifier = record.get("occurrence_id") or record.get("candidate_id")
    if not identifier:
        raise ValueError("Scoring case has no occurrence/candidate ID")
    context = record["context"] if "context" in record else record.get("sentence", "")
    return {
        "candidate_id": identifier,
        "book": record["book"],
        "author": record["author"],
        "page": record["page"],
        "baseline_ordinal": record["baseline_ordinal"],
        "page_ordinal": record["page_ordinal"],
        "cap_eligible": record["cap_eligible"],
        "surface": record["surface"],
        "display_surface": record.get("display_surface") or record["surface"],
        "lemma": record["lemma"],
        "sentence": context,
        "target_byte": record["target_byte"],
        "baseline_gloss": record["baseline_gloss"],
        "locator": record["locator"],
        "end_locator": record["end_locator"],
        "layout": copy.deepcopy(record["layout"]),
        "stratum": record["stratum"],
        "split": canonical_split(split_name),
        "partition": canonical_split(split_name),
        "final": canonical_split(split_name) == "final",
        "lemma_status": record.get("lemma_status"),
        "status": record.get("status"),
        "target_byte_status": record.get("target_byte_status"),
        "inclusion_probability": record["inclusion_probability"],
        "weight": record["weight"],
        "capture_sha256": record.get("capture_sha256"),
        "capture_payload_sha256": record.get("capture_payload_sha256"),
        "capture_path": record.get("capture_path"),
        "capture_role": record.get("capture_role"),
        "capture_phase": record.get("capture_phase"),
    }


def to_scoring_cases(records, split_name="development"):
    """Convert frame/frozen records to score_v2.scoring_rows-compatible cases."""
    return [_scoring_case(record, split_name) for record in records]


def split_manifest(frozen, split_name):
    """Return a single-split manifest consumable by score_v2.scoring_rows."""
    if not frozen.get("synthetic"):
        local = (ROOT / ".lexiread-local").resolve()
        if not local.exists():
            raise ValueError("Private study directory is unavailable")
    if split_name not in frozen["splits"]:
        raise ValueError(f"Unknown frozen split: {split_name}")
    split = frozen["splits"][split_name]
    return {
        "schema": "lexiread-wsd-study-split-v2",
        "split": canonical_split(split_name),
        "phase": frozen["phase"],
        "frame_sha256": frozen["frame_sha256"],
        "capture_index_sha256": frozen.get("capture_index_sha256"),
        "cases": split["cases"],
        "annotation_frame": {"records": split["records"]},
    }


def freeze_splits(frame, study_config, capture_index=None):
    """Freeze development/validation/final by book/author with no overlap."""
    study_config = study_config or {}
    validate_study_config(study_config)
    if not str(study_config.get("seed") or ""):
        raise ValueError("Freeze requires an explicit seed")
    _require_frame_binding(frame, study_config, capture_index)
    split_config = study_config.get("splits") or {}
    targets = _split_targets(split_config)
    phase = int(study_config.get("phase", 1))
    seed = str(split_config.get("seed") or study_config.get("seed") or "")
    split_names = list(targets)
    final_names = [name for name in split_names if canonical_split(name) == "final"]
    needs_final = any(targets[name] > 0 for name in final_names)
    require_independent = bool(
        split_config.get("require_independent_final")
        or study_config.get("require_independent_final")
        or (needs_final and not _is_synthetic(study_config)))
    if require_independent:
        if capture_index is None:
            raise ValueError("Independent final requires a capture index")
        required_specs = _required_specs(study_config)
        if not _is_synthetic(study_config) and not required_specs:
            raise ValueError("Real independent final requires pinned required captures")
        required_roles = split_config.get("required_captures", ("pilot", "reserve", "final"))
        assert_independent_final(capture_index, phase=phase, required_roles=required_roles,
                                 required_captures=required_specs, study_config=study_config)
    sample, records = _sample(frame, study_config, capture_index)
    component = _components(records)
    for record in records:
        record["_component"] = component[record["occurrence_id"]]
        record["_split"] = None
        record["_indexed_capture_ok"] = (
            _is_synthetic(study_config) or bool(record.get("capture_sha256")))
        record["_final_capture_ok"] = (
            _is_synthetic(study_config) or not needs_final
            or _final_capture_membership(record, capture_index, phase))
    assignments = split_config.get("assignments")
    if assignments:
        normalized = {}
        for key, value in assignments.items():
            canonical = canonical_split(value)
            if value not in targets and canonical not in targets:
                raise ValueError(f"Assignment names unknown split: {value}")
            normalized[str(key)] = value if value in targets else canonical
        assignments = normalized
        members = collections.defaultdict(list)
        for record in records:
            members[record["_component"]].append(record)
        component_split = {
            key: _component_split(values, assignments, split_names)
            for key, values in members.items()
        }
        for record in records:
            record["_split"] = component_split[record["_component"]]
    else:
        selected = [record for record in records if record["draw_status"] == "selected"]
        group_assignments = _group_assignments(selected, split_names, targets, seed)
        for record in records:
            record["_split"] = group_assignments.get(record["_component"])
    split_records = {name: [] for name in split_names}
    selected_passages = collections.Counter()
    for record in records:
        if record["draw_status"] != "selected" or record["_split"] not in split_records:
            continue
        passage = normalize_passage(record.get("context") or "")
        if passage and selected_passages[passage]:
            raise ValueError("Frozen splits contain duplicate passages")
        selected_passages[passage] += 1
        split_records[record["_split"]].append(record)
    output_splits = {}
    development_name = next((name for name in split_names
                             if canonical_split(name) == "development"), split_names[0])
    for name in split_names:
        target = targets[name]
        members = split_records[name]
        eligible_members = []
        for record in members:
            if record["_prior_final_tuning_block"]:
                record["draw_status"] = "rejected_prior_final"
                record["exclusion_reason"] = "phase1_final_tuning_exclusion"
                continue
            if not record["_indexed_capture_ok"]:
                record["draw_status"] = "rejected_not_indexed_capture"
                record["exclusion_reason"] = "not_indexed_capture"
                continue
            if canonical_split(name) == "final" and record["_prior_capture_overlap"]:
                record["draw_status"] = "rejected_prior_capture"
                record["exclusion_reason"] = "prior_capture_overlap"
                continue
            if canonical_split(name) == "final" and not record["_final_capture_ok"]:
                record["draw_status"] = "rejected_not_final_capture"
                record["exclusion_reason"] = "not_current_final_capture"
                continue
            eligible_members.append(record)
        if len(eligible_members) < target:
            raise ValueError(
                f"Split {name} requires {target} occurrence(s); found {len(eligible_members)}")
        eligible_members.sort(key=lambda record: stable_priority(
            seed, "freeze", name, record["occurrence_id"]))
        if target == 0:
            conditional = 0.0
        elif target == len(eligible_members):
            conditional = 1.0
        else:
            conditional = target / len(eligible_members)
        chosen = eligible_members[:target]
        chosen_ids = {record["occurrence_id"] for record in chosen}
        for record in eligible_members:
            base_probability = record["inclusion_probability"]
            probability = base_probability * conditional
            record["split_inclusion_probability"] = conditional
            record["draw_probability"] = probability
            record["inclusion_probability"] = probability
            record["weight"] = 1.0 / probability if probability > 0 else 0.0
            if record["occurrence_id"] in chosen_ids:
                record["draw_status"] = "selected"
            else:
                record["draw_status"] = "reserve_unneeded"
                record["exclusion_reason"] = "split_quota"
        lemmas = {record["lemma"] for record in chosen}
        output_splits[name] = {
            "split": canonical_split(name),
            "target": target,
            "available": len(eligible_members),
            "count": len(chosen),
            "records": chosen,
            "cases": [],
            "occurrence_ids": [record["occurrence_id"] for record in chosen],
            "lemmas": sorted(lemmas),
            "seen_lemmas": [],
            "unseen_lemmas": [],
            "inclusion_probability": conditional,
            "books": sorted({record["book"] for record in chosen}),
            "authors": sorted({record["author"] for record in chosen if record["author"]}),
        }
    development_lemmas = {record["lemma"]
                          for record in output_splits[development_name]["records"]}
    for name, split in output_splits.items():
        lemmas = set(split["lemmas"])
        split["seen_lemmas"] = sorted(lemmas & development_lemmas)
        split["unseen_lemmas"] = sorted(lemmas - development_lemmas)
        for record in split["records"]:
            record["lemma_status"] = (
                "seen" if record["lemma"] in development_lemmas else "unseen")
            record["split"] = canonical_split(name)
            record["partition"] = canonical_split(name)
            record["final"] = canonical_split(name) == "final"
            record["study_phase"] = phase
        split["cases"] = to_scoring_cases(split["records"], name)
    # Structural isolation assertion for both assignment modes.
    for field in ("book", "author"):
        seen = collections.defaultdict(set)
        for name, split in output_splits.items():
            for record in split["records"]:
                if record.get(field):
                    seen[record[field]].add(canonical_split(name))
        leaked = {key: value for key, value in seen.items() if len(value) > 1}
        if leaked:
            raise ValueError(f"{field} assigned to multiple splits: {sorted(leaked)}")
    excluded = []
    for record in records:
        if record["draw_status"] == "selected":
            continue
        excluded.append({
            "occurrence_id": record["occurrence_id"],
            "book": record["book"],
            "page": record["page"],
            "split": record.get("_split"),
            "reason": record["exclusion_reason"] or record["draw_status"],
        })
    return {
        "schema": FREEZE_SCHEMA,
        "phase": phase,
        "synthetic": _is_synthetic(study_config),
        "seed": seed,
        "frame_sha256": frame.get("content_sha256") or content_sha256(frame["records"]),
        "capture_index_sha256": capture_index.get("index_sha256") if capture_index else None,
        "config_sha256": content_sha256(study_config),
        "development_split": development_name,
        "sampling": {"mode": sample["mode"], "counts": sample["counts"]},
        "splits": output_splits,
        "excluded": excluded,
        "exclusion_log": sample["exclusion_log"],
    }


def _painted_ids(report):
    if isinstance(report, (str, Path)):
        report = json.loads(Path(report).read_text(encoding="utf-8"))
    if isinstance(report.get("painted_occurrence_ids"), list):
        return [str(value) for value in report["painted_occurrence_ids"]]
    observations = report.get("observations") or report.get("occurrences") or []
    return [str(row.get("occurrence_id") or row.get("candidate_id"))
            for row in observations if row.get("occurrence_id") or row.get("candidate_id")]


def _lookup_counts(report):
    if isinstance(report, (str, Path)):
        report = json.loads(Path(report).read_text(encoding="utf-8"))
    if isinstance(report.get("lookup_counts"), dict):
        return {str(key): int(value) for key, value in report["lookup_counts"].items()}
    counts = {}
    for row in report.get("observations") or report.get("occurrences") or []:
        key = row.get("lookup_key") or row.get("surface") or row.get("word") or row.get("key")
        if key is None:
            continue
        if "lookup_count_after" in row:
            counts[str(key)] = int(row["lookup_count_after"])
        elif "lookup_count_unchanged" in row:
            counts[str(key)] = int(row["lookup_count_unchanged"])
    return counts


def verify_observation_parity(before, after):
    before_ids, after_ids = _painted_ids(before), _painted_ids(after)
    before_counts, after_counts = _lookup_counts(before), _lookup_counts(after)
    result = {
        "painted_ids_equal": before_ids == after_ids and set(before_ids) == set(after_ids),
        "lookup_counts_equal": before_counts == after_counts,
        "painted_before": len(before_ids),
        "painted_after": len(after_ids),
        "lookup_keys_before": len(before_counts),
        "lookup_keys_after": len(after_counts),
    }
    if not result["painted_ids_equal"]:
        raise ValueError("Native observation changed the set of painted occurrence IDs")
    if not result["lookup_counts_equal"]:
        raise ValueError("Native observation changed lookup counts")
    return result


def write_new_json(path, value):
    """Write deterministic JSON plus a SHA-256 sidecar, refusing any overwrite."""
    path = Path(path)
    sidecar = path.with_suffix(path.suffix + ".sha256")
    if path.exists() or sidecar.exists():
        raise FileExistsError(f"Refusing to overwrite study output: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    created = []
    try:
        with path.open("x", encoding="utf-8", newline="\n") as target:
            target.write(serialized)
        created.append(path)
        digest = file_sha256(path)
        with sidecar.open("x", encoding="ascii", newline="\n") as target:
            target.write(digest + "\n")
        created.append(sidecar)
    except BaseException:
        for created_path in reversed(created):
            created_path.unlink()
        raise
    return digest


def _require_private_output(path, study_config):
    if _is_synthetic(study_config):
        return
    local = (ROOT / ".lexiread-local").resolve()
    target = Path(path).resolve()
    if target != local and local not in target.parents:
        raise ValueError("Real study outputs must stay under .lexiread-local")


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _read_bound_json(path, require_sidecar=False):
    path = Path(path)
    value = _read_json(path)
    sidecar = path.with_suffix(path.suffix + ".sha256")
    if sidecar.is_file():
        recorded = sidecar.read_text(encoding="ascii").split()
        if not recorded or recorded[0] != file_sha256(path):
            raise ValueError(f"Input sidecar hash mismatch: {path}")
    elif require_sidecar:
        raise FileNotFoundError(f"Input has no frozen hash: {sidecar}")
    return value


def _config_for_command(path):
    config = load_study_config(path)
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    identity = sub.add_parser("capture-identity")
    identity.add_argument("--config", type=Path, required=True)
    validate = sub.add_parser("validate-capture")
    validate.add_argument("--config", type=Path, required=True)
    validate.add_argument("--books-dir", type=Path, required=True)
    validate.add_argument("--book", action="append", required=True)
    frame_parser = sub.add_parser("frame")
    frame_parser.add_argument("--config", type=Path, required=True)
    frame_parser.add_argument("--observations", type=Path, action="append")
    frame_parser.add_argument("--capture-index", type=Path)
    frame_parser.add_argument("--out", type=Path, required=True)
    index_parser = sub.add_parser("index")
    index_parser.add_argument("--config", type=Path, required=True)
    index_parser.add_argument("--out", type=Path, required=True)
    sample_parser = sub.add_parser("sample")
    sample_parser.add_argument("--config", type=Path, required=True)
    sample_parser.add_argument("--frame", type=Path, required=True)
    sample_parser.add_argument("--capture-index", type=Path)
    sample_parser.add_argument("--out", type=Path, required=True)
    freeze_parser = sub.add_parser("freeze")
    freeze_parser.add_argument("--config", type=Path, required=True)
    freeze_parser.add_argument("--frame", type=Path, required=True)
    freeze_parser.add_argument("--capture-index", type=Path)
    freeze_parser.add_argument("--out", type=Path, required=True)
    manifest_parser = sub.add_parser("split-manifest")
    manifest_parser.add_argument("--freeze", type=Path, required=True)
    manifest_parser.add_argument("--split", required=True)
    manifest_parser.add_argument("--out", type=Path, required=True)
    parity_parser = sub.add_parser("verify-parity")
    parity_parser.add_argument("--before", type=Path, required=True)
    parity_parser.add_argument("--after", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "verify-parity":
        print(json.dumps(verify_observation_parity(args.before, args.after), sort_keys=True))
        return
    if args.command == "capture-identity":
        config = load_study_config(args.config)
        print(json.dumps({
            "capture_identity_sha256": capture_identity_sha256(config),
            "source_sha256": source_identity_sha256(config),
        }, sort_keys=True))
        return
    if args.command == "validate-capture":
        config = load_study_config(args.config)
        value = {"schema": "lexiread-wsd-capture-request-v2",
                 "config_sha256": file_sha256(args.config),
                 "books": validate_capture_request(config, args.book, args.books_dir)}
        print(json.dumps(value, sort_keys=True))
        return
    if args.command == "split-manifest":
        frozen = _read_bound_json(args.freeze, require_sidecar=not _is_synthetic(_read_json(args.freeze)))
        if not frozen.get("synthetic"):
            _require_private_output(args.out, {"synthetic": False})
        write_new_json(args.out, split_manifest(frozen, args.split))
        print(f"WSD STUDY V2 split-manifest {args.split}")
        return
    config = _config_for_command(args.config)
    _require_private_output(args.out, config)
    if args.out.exists() or args.out.with_suffix(args.out.suffix + ".sha256").exists():
        raise FileExistsError(f"Refusing to overwrite study output: {args.out}")
    if args.command == "frame":
        observations = []
        if _is_synthetic(config):
            for path in args.observations:
                payload = _read_json(path)
                if isinstance(payload, list):
                    observations.extend(payload)
                elif isinstance(payload, dict) and "book" in payload:
                    observations.append(payload)
                else:
                    raise ValueError(f"Observation file is not a capture report: {path}")
            value = build_frame(observations, config)
        else:
            if not args.capture_index:
                raise ValueError("Real frame requires --capture-index")
            capture_index = _read_bound_json(args.capture_index, require_sidecar=True)
            phase = int(config.get("phase", 1))
            current = [capture for capture in capture_index["captures"]
                       if capture.get("phase") == phase]
            if not current:
                raise ValueError(f"Capture index has no phase-{phase} captures")
            wrappers = [verified_capture_wrapper(capture_index, capture)
                        for capture in current]
            value = build_frame(wrappers, config,
                                capture_base_dir=args.config.parent)
    elif args.command == "index":
        captures = config.get("captures")
        if captures is None:
            raise ValueError("Study config has no capture index specification")
        required = config.get("required_captures", ())
        value = build_capture_index(captures, required_roles=required,
                                    study_config=config, base_dir=args.config.parent)
    else:
        real = not _is_synthetic(config)
        frame = _read_bound_json(args.frame, require_sidecar=real)
        capture_index = (_read_bound_json(args.capture_index, require_sidecar=real)
                         if args.capture_index else None)
        if args.command == "sample":
            value = draw_sample(frame, config, capture_index)
        else:
            value = freeze_splits(frame, config, capture_index)
    digest = write_new_json(args.out, value)
    print(f"WSD STUDY V2 {args.command} sha256={digest}")


if __name__ == "__main__":
    main()