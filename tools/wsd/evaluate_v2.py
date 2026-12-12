#!/usr/bin/env python3
"""Paired offline evaluation of actual emitted glosses for benchmark v2.

The evaluator is deliberately independent of provider, inventory, and policy
implementations.  It consumes the blind annotation boundary and the exact
glosses emitted by the baseline, confidence/default, and top-score arms.  A
case enters the paired denominator only when every presented gloss has an
explicit verdict and every arm emits a presented gloss.  That keeps all three
arms on the same preregistered denominator.

Public entry points:
    evaluate_paired(cases, predictions, frozen_config) -> report
    freeze_guard(predictions, frozen_config, cases=None) -> True
    full_page_ordinal(case) -> int
    cap_status(case, config=None) -> "eligible" | "overflow"
    resolve_policy(case, prediction, policy, config=None) -> decision
"""
import argparse
import collections
import hashlib
import json
import math
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json  # noqa: E402
from tools.wsd import annotate_v2, identity_v2  # noqa: E402
from tools.wsd.splits_v2 import FINAL_SPLITS, normalize_split as _split_name  # noqa: E402

EVALUATOR_SOURCE_PATHS = (
    "tools/wsd/evaluate_v2.py",
    "tools/wsd/annotate_v2.py",
    "tools/wsd/identity_v2.py",
    "tools/wsd/capture_index_identity.py",
    "tools/wsd/splits_v2.py",
    "tools/wsd/inventory_v2.py",
    "tools/lesk/sample.py",
    "tools/lesk/build_senses.py",
)

_VERIFIED_PRESENTATION = object()

POLICIES = ("baseline", "confidence", "top")
MAX_SCORED_PER_PAGE = 12
POLICY_ALIASES = {
    "baseline": "baseline", "default": "baseline", "dictionary": "baseline",
    "dictionary_baseline": "baseline",
    "confidence": "confidence", "confidence_default": "confidence",
    "confidence+default": "confidence", "confidence-default": "confidence",
    "top": "top", "top_score": "top", "top-score": "top", "topscore": "top",
}
EXCLUDED_CASE_STATUSES = {
    "missing_context": "missing_context",
    "no_context": "missing_context",
    "teacher_failure": "teacher_failure",
    "teacher_failed": "teacher_failure",
    "missing_output": "missing_output",
    "unjudgeable": "case_status_unjudgeable",
    "not_evaluable": "case_status_unjudgeable",
    "invalid": "case_status_invalid",
    "unclear": "case_status_unclear",
}
COUNTED_CASE_STATUSES = {
    None, "", "clear", "evaluable", "ok", "judgeable", "reviewed", "complete",
    "completed", "success", "succeeded", "ambiguous", "ambiguity", "missing_sense",
}
RECEIPT_KEYS = ("freeze_receipt_sha256", "freeze_receipt", "receipt_sha256")
from tools.wsd.identity_v2 import AUTH_TRANSPORT_FIELDS
# Live authentication/transport fields are not part of the frozen scientific
# configuration.  Keep this aligned with identity_v2's single source of
# truth; internal routing keys stay local.
AUTH_CONFIG_KEYS = frozenset(AUTH_TRANSPORT_FIELDS) | {
    "_authenticated_points", "_verified_points",
}
def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _weight(case):
    containers = [case]
    for key in ("frame", "sample"):
        value = case.get(key)
        if isinstance(value, dict):
            containers.append(value)
    for container in containers:
        for key in ("sample_weight", "weight", "occurrence_weight", "draw_weight"):
            if key in container:
                value = container[key]
                if not _number(value) or not math.isfinite(value) or value <= 0:
                    raise ValueError(f"Sample weight must be positive and finite: {case.get('case_id')}")
                return float(value)
    return 1.0


def _stratum(case):
    frame = case.get("frame") or {}
    value = (case.get("stratum") or case.get("sample_stratum")
             or case.get("sample_type") or frame.get("stratum")
             or frame.get("sample_stratum") or "representative")
    value = str(value).lower()
    if value in {"representative", "random", "natural", "population"}:
        return "representative"
    if value in {"challenge", "hard", "difficult", "targeted"}:
        return "challenge"
    return value


def _targeted_qa(case):
    """Only targeted-only QA leaves representative/challenge prevalence.

    Random/targeted overlap remains in the random prevalence sample, as the
    annotation owner's QA contract requires.
    """
    return bool(_qa_targeted(case))


def _private_for(case):
    private = case.get("_block_private")
    if private is None:
        private = case.get("private")
    if not isinstance(private, dict):
        private = {}
    gloss_key = private.get("gloss_key")
    if gloss_key is None and isinstance(case.get("gloss_key"), dict):
        gloss_key = case["gloss_key"]
    if gloss_key is None and isinstance(private.get(case.get("case_id")), dict):
        gloss_key = private
    if not isinstance(gloss_key, dict):
        return {}
    for identifier in _case_aliases(case):
        value = gloss_key.get(identifier)
        if isinstance(value, dict):
            return value
    return {}


def _is_block(value):
    return isinstance(value, dict) and isinstance(value.get("cases"), list)


def _canonical_bytes(value):
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False) + "\n"
    except (TypeError, ValueError) as error:
        raise ValueError(f"Value is not canonical JSON data: {error}") from error
    return text.encode("utf-8")


def _canonical_sha256(value):
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _is_case(value):
    return isinstance(value, dict) and any(
        key in value for key in ("case_id", "candidate_id", "occurrence_id", "id"))


def _response_index(value):
    """Return (case-id -> validated record, batch metadata)."""
    metadata = {}
    if isinstance(value, dict) and isinstance(value.get("records"), list):
        metadata = {key: item for key, item in value.items() if key != "records"}
        value = value["records"]
    if isinstance(value, dict) and "case_id" in value:
        return {value["case_id"]: value}, metadata
    if isinstance(value, dict):
        return value, metadata
    if isinstance(value, (list, tuple)):
        result = {}
        for record in value:
            if not isinstance(record, dict) or not record.get("case_id"):
                raise ValueError("Validated response record needs case_id")
            identifier = record["case_id"]
            if identifier in result:
                raise ValueError(f"Duplicate validated response: {identifier}")
            result[identifier] = record
        return result, metadata
    return {}, metadata


def _envelope_split(envelope):
    if not isinstance(envelope, dict):
        return None
    for key in ("split", "partition", "phase_split"):
        value = envelope.get(key)
        if isinstance(value, str):
            return value
    split = envelope.get("split")
    if isinstance(split, dict):
        return split
    return None


def _apply_envelope_split(row, envelope):
    split = _envelope_split(envelope)
    if isinstance(split, str):
        row.setdefault("split", split)
        row["_envelope_split"] = split
    elif isinstance(split, dict):
        identifiers = {row.get("case_id"), row.get("review_id"),
                       row.get("occurrence_id"), row.get("candidate_id")}
        identifiers.discard(None)
        for name, members in split.items():
            if isinstance(members, dict):
                members = (members.get("case_ids") or members.get("occurrence_ids")
                           or members.get("records") or [])
            if not isinstance(members, (list, tuple, set)):
                continue
            member_ids = set()
            for member in members:
                if isinstance(member, dict):
                    member_ids.update(member.get(key) for key in (
                        "case_id", "review_id", "occurrence_id", "candidate_id")
                        if member.get(key))
                else:
                    member_ids.add(member)
            if identifiers & member_ids:
                row.setdefault("split", name)
                row["_envelope_split"] = name
                break
    if isinstance(envelope, dict):
        row["_envelope"] = {
            key: envelope.get(key) for key in ("phase", "phase_name", "split", "partition")
            if key in envelope
        }


def _expand_block(block, envelope=None):
    private = block.get("private")
    if not isinstance(private, dict):
        private = {}
    raw_responses = block.get("responses")
    if raw_responses is None:
        raw_responses = block.get("validated_responses")
    batch = block.get("validated_batch") or block.get("validation")
    if isinstance(envelope, dict):
        if raw_responses is None:
            raw_responses = envelope.get("responses") or envelope.get("validated_responses")
        batch = batch or envelope.get("validated_batch") or envelope.get("validation")
        if envelope.get("private") and not private:
            private = envelope["private"]
    if batch is not None:
        raw_responses = batch
    responses, batch_meta = _response_index(raw_responses)
    presentation = None
    for source in (batch_meta, block, envelope or {}):
        if isinstance(source, dict) and isinstance(source.get("presentation"), dict):
            presentation = source["presentation"]
            break
    presentation_cases = None
    for source in (batch_meta, block, envelope or {}):
        if isinstance(source, dict) and isinstance(source.get("presentation_cases"), list):
            presentation_cases = source["presentation_cases"]
            break
    if presentation is None and isinstance(batch_meta.get("presentation_cases"), list):
        presentation = {"cases": batch_meta["presentation_cases"]}
    if presentation is None and isinstance(block.get("presentation_cases"), list):
        presentation = {"cases": block["presentation_cases"]}
    if presentation is None:
        presentation = {
            "cases": block["cases"],
            "public_nonce": block.get("public_nonce") or block.get("presentation_nonce"),
            "presentation_sha256": block.get("presentation_sha256"),
        }
    if presentation_cases is None and isinstance(presentation, dict):
        presentation_cases = presentation.get("cases")
    if presentation_cases is None:
        presentation_cases = presentation.get("cases") if isinstance(presentation, dict) else None
    expected_presentation = (presentation.get("presentation_sha256")
                             or block.get("presentation_sha256"))
    if expected_presentation:
        _verify_presentation_payload(presentation, expected_presentation)
        _verify_presentation_payload({
            "cases": block["cases"],
            "public_nonce": presentation.get("public_nonce") or presentation.get("presentation_nonce"),
        }, expected_presentation)
    final_records, _ = _response_index(batch_meta.get("final_records") or {})
    final_labels = batch_meta.get("final_labels") or {}
    resolutions = batch_meta.get("resolutions") or {}
    if resolutions and not isinstance(resolutions, dict):
        raise ValueError("Validated QA resolutions must be a mapping")
    qa = batch_meta.get("qa") or block.get("qa")
    if isinstance(envelope, dict):
        qa = qa or envelope.get("qa")
    qa_trusted = bool(batch_meta.get("qa_trusted")
                      or (isinstance(qa, dict) and qa.get("trusted")
                          and qa.get("preselected")))
    # Untrusted/pre-outcome QA is diagnostics only.  The annotation owner
    # keeps its full membership in qa_diagnostic while clearing qa, so never
    # substitute one for the other or let diagnostics change cohorts.
    diagnostic = batch_meta.get("qa_diagnostic")
    if diagnostic is None:
        diagnostic = block.get("qa_diagnostic")
    if diagnostic is None and isinstance(envelope, dict):
        diagnostic = envelope.get("qa_diagnostic")
    if diagnostic is None and not qa_trusted:
        diagnostic = qa
    random_ids, targeted_only, overlap_ids = set(), set(), set()
    if isinstance(qa, dict) and qa_trusted:
        random_ids = set(qa.get("random_estimate_ids") or ())
        overlap_ids = set(qa.get("overlap_ids") or ())
        targeted_only = set(qa.get("targeted_only_ids") or ())
    if diagnostic is not None and not isinstance(diagnostic, dict):
        raise ValueError("Diagnostic QA membership must be a mapping")
    source_cases = private.get("source_case") if isinstance(private, dict) else None
    result = []
    for item in block["cases"]:
        if not isinstance(item, dict):
            raise ValueError("Block case must be an object")
        public = dict(item)
        public_id = public.get("case_id") or public.get("review_id")
        if not public_id:
            raise ValueError("Block case needs case_id")
        public.setdefault("review_id", public_id)
        source = {}
        if isinstance(source_cases, dict):
            candidate = source_cases.get(public_id)
            if candidate is None:
                candidate = source_cases.get(public.get("review_id"))
            if isinstance(candidate, dict):
                source = candidate
        row = dict(source)
        row.update(public)
        row["_block_private"] = private
        row.setdefault("seed", block.get("seed"))
        row.setdefault("public_nonce", block.get("public_nonce")
                        or (presentation or {}).get("public_nonce"))
        row.setdefault("presentation_nonce", block.get("presentation_nonce")
                        or (presentation or {}).get("presentation_nonce"))
        row["presentation_sha256"] = public.get(
            "presentation_sha256", block.get(
                "presentation_sha256",
                (presentation or {}).get("presentation_sha256")))
        if expected_presentation:
            row["presentation_sha256"] = expected_presentation
        if presentation_cases is not None:
            row["_presentation_cases"] = presentation_cases
        elif isinstance(presentation, dict) and isinstance(presentation.get("cases"), list):
            row["_presentation_cases"] = presentation["cases"]
        row["_presentation_ref"] = row["presentation_sha256"]
        if expected_presentation:
            row["_presentation_digest_verified"] = _VERIFIED_PRESENTATION
        occurrence = (row.get("occurrence_id") or row.get("source_case_id")
                      or source.get("occurrence_id") or source.get("candidate_id"))
        if occurrence:
            row["occurrence_id"] = occurrence
        matched = None
        for key in ("case_id", "review_id", "occurrence_id", "candidate_id"):
            if row.get(key) in responses:
                matched = row[key]
                break
        if matched is None:
            if batch is None and isinstance(row.get("response"), dict):
                matched = row.get("case_id")
                responses = dict(responses)
                responses[matched] = row["response"]
            else:
                raise ValueError(f"Validated response is missing for case: {public_id}")
        disposition = final_labels.get(matched) if isinstance(final_labels, dict) else None
        if isinstance(disposition, dict):
            row["finality"] = disposition.get("finality")
            row["exclusion_reason"] = disposition.get("exclusion_reason")
            row["qa_resolution"] = disposition.get("qa_resolution")
            if "label_final" in disposition:
                row["label_final"] = disposition["label_final"]
        resolution = resolutions.get(matched)
        if resolution is not None:
            if not isinstance(resolution, dict) or resolution.get("case_id") not in (None, matched):
                raise ValueError(f"QA resolution does not bind case: {matched}")
            row["qa_resolution"] = resolution
            row["finality"] = resolution.get("finality")
            row["label_final"] = not bool(resolution.get("unresolved"))
            row["response"] = resolution.get("final_record")
        elif matched in final_records:
            row["response"] = final_records[matched]
        else:
            row["response"] = responses[matched]
        if row.get("finality") == "unresolved_qa" or (
                row.get("qa_resolution") or {}).get("unresolved"):
            row["response"] = None
            row["label_final"] = False
            row["label_source"] = "unresolved"
        elif row.get("response") is None and row.get("finality"):
            # Ordinary exclusions retain their annotation-supplied reason.
            row.setdefault("exclusion_reason", row["finality"])
        row["qa_trusted"] = qa_trusted
        case_diagnostic = row.get("qa_diagnostic")
        if case_diagnostic is not None and not isinstance(case_diagnostic, dict):
            raise ValueError(
                f"Case QA diagnostic must be a mapping: {public_id}")
        # Diagnostic membership is per-case audit metadata supplied by the
        # annotation owner.  The batch-level aggregate is never broadcast to
        # every row and never alters prevalence cohorts.
        if not qa_trusted and case_diagnostic is not None:
            if case_diagnostic.get("random"):
                row["qa_random"] = True
            if case_diagnostic.get("targeted"):
                row["qa_diagnostic_targeted"] = True
            if case_diagnostic.get("overlap"):
                row["qa_overlap"] = True
        identifiers = {row.get(key) for key in (
            "case_id", "review_id", "occurrence_id", "candidate_id") if row.get(key)}
        if identifiers & targeted_only:
            row["targeted_qa"] = True
            row["qa_targeted"] = True
        if identifiers & random_ids:
            row["qa_random"] = True
        if identifiers & overlap_ids:
            row["qa_overlap"] = True
            # Random/targeted overlap remains in the random prevalence
            # sample; only targeted-only IDs belong to the QA cohort.
            row.pop("targeted_qa", None)
            row.pop("qa_targeted", None)
        _apply_envelope_split(row, envelope or {})
        if isinstance(envelope, dict):
            for key in ("phase", "phase_name"):
                if key in envelope:
                    row.setdefault(key, envelope[key])
        result.append(row)
    return result


def _expand_cases(cases, inherited_private=None, envelope=None):
    """Accept cases, annotation blocks, evaluator bundles, or lists."""
    if cases is None:
        return []
    if isinstance(cases, dict) and isinstance(cases.get("blocks"), list):
        result = []
        outer = {key: value for key, value in cases.items() if key != "blocks"}
        for block in cases["blocks"]:
            result.extend(_expand_cases(block, inherited_private, outer))
        return result
    if isinstance(cases, dict) and isinstance(cases.get("block"), dict):
        inner = dict(cases["block"])
        for key in ("validated_batch", "validation", "responses", "validated_responses",
                    "qa", "qa_diagnostic", "private", "split", "partition", "phase",
                    "presentation", "presentation_cases", "public_nonce",
                    "presentation_nonce", "presentation_sha256"):
            if key in cases and key not in inner:
                inner[key] = cases[key]
        return _expand_block(inner, cases)
    if isinstance(cases, dict) and isinstance(cases.get("cases"), list) \
            and ("presentation" in cases or "presentation_cases" in cases
                 or cases.get("schema") == "lexiread-wsd-evaluator-bundle-v2"):
        return _expand_block(cases, envelope if envelope is not None else cases)
    if _is_block(cases):
        return _expand_block(cases, envelope if envelope is not None else cases)
    if isinstance(cases, dict) and isinstance(cases.get("records"), list):
        batch_envelope = dict(envelope or {})
        batch_envelope.setdefault("validated_batch", cases)
        raise ValueError("A validated batch needs its annotation block")
    if _is_case(cases):
        return [dict(cases)]
    if isinstance(cases, dict):
        result = []
        for identifier, item in cases.items():
            if not isinstance(item, dict):
                raise ValueError(f"Invalid case entry: {identifier}")
            row = dict(item)
            row.setdefault("case_id", identifier)
            result.append(row)
        return result
    result = []
    for item in cases:
        if isinstance(item, dict) and isinstance(item.get("block"), dict):
            result.extend(_expand_cases(item, inherited_private, envelope))
        elif _is_block(item):
            result.extend(_expand_block(item, envelope if envelope is not None else item))
        elif isinstance(item, dict) and isinstance(item.get("blocks"), list):
            result.extend(_expand_cases(item, inherited_private, envelope))
        elif isinstance(item, dict):
            result.append(dict(item))
        else:
            raise ValueError("Cases must be mappings")
    return result


def _verify_shared_presentations(cases):
    """Verify each shared batch presentation once, then bind its case rows."""
    batches = {}
    for case in cases:
        presentation = case.get("_shared_presentation")
        if presentation is None:
            continue
        if not isinstance(presentation, dict):
            raise ValueError("Shared presentation must be a mapping")
        digest = presentation.get("presentation_sha256")
        if not digest or case.get("presentation_sha256") != digest:
            raise ValueError("Shared presentation digest mismatch")
        _verify_presentation_payload(presentation, digest)
        public = presentation["cases"]
        by_id = {item["case_id"]: item for item in public}
        if len(by_id) != len(public):
            raise ValueError("Duplicate case ID in shared presentation")
        batches[digest] = by_id
    for case in cases:
        if case.get("_presentation_digest_verified") is _VERIFIED_PRESENTATION:
            continue
        case.pop("_presentation_digest_verified", None)
        digest = case.get("presentation_sha256")
        if digest not in batches:
            continue
        presented = batches[digest].get(case.get("case_id"))
        if presented is None:
            raise ValueError("Case is missing from its shared presentation")
        for key in ("lemma", "context", "glosses"):
            if case.get(key) != presented.get(key):
                raise ValueError(f"Case {key} differs from its shared presentation")
        case["_presentation_digest_verified"] = _VERIFIED_PRESENTATION


def _response_for(case):
    for key in ("response", "validated_response", "annotation", "label"):
        value = case.get(key)
        if isinstance(value, dict):
            return value
    if isinstance(case.get("verdicts"), dict) or "missing_output" in case:
        return case
    return None


def _unresolved_case(case):
    resolution = case.get("qa_resolution") or {}
    if resolution.get("unresolved"):
        return True
    if case.get("label_source") == "unresolved":
        return True
    if case.get("finality") == "unresolved_qa":
        return True
    return False


def _qa_targeted(case):
    return bool(case.get("targeted_qa") or case.get("qa_targeted")
                or case.get("qa_role") in {"targeted", "hard", "dispute"})


def _status_of(case):
    if _unresolved_case(case):
        return "unresolved_qa"
    response = _response_for(case)
    status = response.get("case_status") if response else None
    if status is None:
        status = case.get("case_status")
    private = case.get("_block_private") or case.get("private") or {}
    if status is None and isinstance(private, dict):
        statuses = private.get("case_status") or {}
        if isinstance(statuses, dict):
            status = statuses.get(case.get("case_id"))
    return str(status).lower() if status is not None else None


def full_page_ordinal(case):
    """Read the immutable baseline-painted ordinal, never a sampled position."""
    containers = [case.get("frame") or {}, case.get("painted") or {},
                  case.get("native") or {}, case]
    keys = ("full_page_ordinal", "baseline_ordinal", "page_ordinal",
            "painted_ordinal", "original_page_ordinal", "cap_ordinal", "ordinal")
    for container in containers:
        if not isinstance(container, dict):
            continue
        for key in keys:
            if key in container:
                value = container[key]
                if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                    raise ValueError(f"Invalid full-page ordinal for {case.get('case_id')}: {value}")
                return value
    raise ValueError(f"Missing full-page baseline ordinal: {case.get('case_id')}")


def cap_status(case, config=None):
    """Return eligibility from the pre-sampling full-page baseline ordinal."""
    config = config or {}
    maximum = MAX_SCORED_PER_PAGE
    for key in ("max_scored_per_page", "page_cap", "max_per_page"):
        if key in config:
            maximum = config[key]
            break
    if not isinstance(maximum, int) or isinstance(maximum, bool) or maximum < 1:
        raise ValueError("Invalid per-page scoring cap")
    frame = case.get("frame") or {}
    explicit = case.get("cap_eligible", frame.get("cap_eligible"))
    if explicit is None:
        explicit = case.get("page_cap_eligible", frame.get("page_cap_eligible"))
    if explicit is False:
        return "overflow"
    return "overflow" if full_page_ordinal(case) > maximum else "eligible"


def _policy(value):
    key = str(value or "").strip().lower()
    if key not in POLICY_ALIASES:
        raise ValueError(f"Unknown emitted-gloss policy: {value}")
    return POLICY_ALIASES[key]


def _case_aliases(case):
    """IDs that may name one occurrence without confusing review and frame IDs."""
    private = case.get("_block_private") or case.get("private") or {}
    source = {}
    if isinstance(private, dict):
        source = (private.get("source_case") or {}).get(
            case.get("review_id") or case.get("case_id")) or {}
    values = [
        case.get("occurrence_id"), case.get("source_case_id"),
        case.get("candidate_id"), case.get("review_id"), case.get("case_id"),
        source.get("occurrence_id"), source.get("candidate_id"),
    ]
    result = []
    for value in values:
        if isinstance(value, str) and value and value not in result:
            result.append(value)
    return result


def _case_key(case):
    aliases = _case_aliases(case)
    if not aliases:
        raise ValueError("Case has no occurrence or review identifier")
    return aliases[0]


def _prediction_key(row):
    for key in ("occurrence_id", "source_case_id", "candidate_id", "case_id", "review_id"):
        value = row.get(key)
        if isinstance(value, str) and value:
            return value
    raise ValueError("Prediction is missing an occurrence identifier")


def _receipt_value(value):
    if isinstance(value, str) and value:
        return value
    if isinstance(value, dict):
        for key in ("sha256", "receipt_sha256", "freeze_receipt_sha256", "id"):
            if isinstance(value.get(key), str) and value[key]:
                return value[key]
    return None


def _config_receipt(config):
    for key in RECEIPT_KEYS:
        value = _receipt_value(config.get(key))
        if value:
            return value
    return None


def _receipt_material_present(config, rows=(), wrappers=()):
    if any(config.get(key) is not None for key in (
            "freeze_receipt", "freeze_receipt_path", "freeze_receipt_pin",
            "trusted_freeze_receipt", "trusted_freeze_receipt_sha256",
            "custodian_receipt", "custodian_receipt_sha256", "receipt",
            "freeze_receipt_sha256", "receipt_sha256", "phase1_final_index",
            "phase1_final_index_sha256")):
        return True
    for wrapper in wrappers:
        if any(wrapper.get(key) is not None for key in RECEIPT_KEYS):
            return True
    return any(
        any(row.get(key) is not None for key in RECEIPT_KEYS)
        or row.get("_artifact_receipt") is not None for row in rows)


def _looks_like_policy_map(value):
    return isinstance(value, dict) and any(
        str(key).strip().lower() in POLICY_ALIASES for key in value)


def _flatten_predictions(value, inherited_policy=None, inherited_method=None,
                        inherited_receipt=None, wrappers=None, point_name=None,
                        authenticated=False, sources=None):
    """Flatten batch, sealed, or per-policy artifacts.

    File artifacts are read once: their raw SHA is recorded for the freeze
    binding and the same bytes are parsed.  The source map is returned
    alongside the rows and wrappers.
    """
    wrappers = [] if wrappers is None else wrappers
    sources = {} if sources is None else sources
    rows = []
    if isinstance(value, (str, Path)):
        path = Path(value)
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        sidecar = path.with_suffix(path.suffix + ".sha256")
        if sidecar.is_file() and sidecar.read_text(encoding="ascii").strip() != digest:
            raise ValueError(f"Prediction artifact sidecar does not match bytes: {path}")
        before = len(wrappers)
        parsed = json.loads(raw.decode("utf-8"))
        part, wrappers, sources = _flatten_predictions(
            parsed, inherited_policy, inherited_method, inherited_receipt,
            wrappers, point_name, authenticated, sources)
        for wrapper in wrappers[before:]:
            sources[id(wrapper)] = {"path": str(path), "raw_sha256": digest}
        return part, wrappers, sources
    if isinstance(value, list):
        for item in value:
            part, wrappers, sources = _flatten_predictions(
                item, inherited_policy, inherited_method, inherited_receipt,
                wrappers, point_name, authenticated, sources)
            rows.extend(part)
        return rows, wrappers, sources
    if not isinstance(value, dict):
        raise ValueError("Predictions must be mappings")
    if any(key in value for key in ("case_id", "candidate_id", "occurrence_id", "review_id")) \
            and any(key in value for key in ("gloss", "emitted_gloss", "actual_gloss",
                                             "display_gloss", "status")):
        row = dict(value)
        if inherited_policy is not None:
            row["policy"] = inherited_policy
        if inherited_method is not None:
            row.setdefault("method", inherited_method)
        if inherited_receipt is not None:
            row.setdefault("_artifact_receipt", inherited_receipt)
        if point_name is not None:
            row["_point_name"] = point_name
        row["_authenticated"] = bool(authenticated)
        rows.append(row)
        return rows, wrappers, sources
    policy = inherited_policy
    for key in ("policy", "arm"):
        if value.get(key) is not None:
            policy = _policy(value[key])
    method = value.get("method", inherited_method)
    if method is not None and policy is None \
            and str(method).strip().lower() in POLICY_ALIASES:
        policy = _policy(method)
    receipt = inherited_receipt
    for key in RECEIPT_KEYS:
        if key in value:
            receipt = _receipt_value(value[key]) or receipt
    point = value.get("point_id") or point_name
    if "results" in value or "predictions" in value:
        wrappers.append(value)
        nested = value.get("results", value.get("predictions"))
        part, wrappers, sources = _flatten_predictions(
            nested, policy, method, receipt, wrappers, point, authenticated, sources)
        return part, wrappers, sources
    metadata = {
        "schema", "method", "policy", "arm", "config", "config_sha256",
        "common_config_sha256", "inventory_id", "inventory_sha256",
        "weights_id", "weights_sha256", "manifest_sha256", "source_sha256",
        "sources", "runtime", "content_sha256", "artifact_sha256",
        "freeze_receipt", "freeze_receipt_sha256", "receipt_sha256",
        "point_id", "phase", "split", "partition", "custodian",
        "final_custodian",
    }
    for key, nested in value.items():
        lowered = str(key).strip().lower()
        if lowered in POLICY_ALIASES:
            part, wrappers, sources = _flatten_predictions(
                nested, _policy(key), method, receipt, wrappers, point,
                authenticated, sources)
            rows.extend(part)
        elif key in metadata:
            continue
        elif isinstance(nested, dict) and _looks_like_policy_map(nested):
            part, wrappers, sources = _flatten_predictions(
                nested, policy, key, receipt, wrappers, point, authenticated,
                sources)
            rows.extend(part)
        elif isinstance(nested, dict) and (
                "results" in nested or "predictions" in nested):
            part, wrappers, sources = _flatten_predictions(
                nested, policy, key, receipt, wrappers, point, authenticated,
                sources)
            rows.extend(part)
        elif isinstance(nested, (dict, list)):
            if isinstance(nested, dict) and any(
                    item in nested for item in ("gloss", "emitted_gloss", "status")):
                child = dict(nested)
                child.setdefault("case_id", key)
                part, wrappers, sources = _flatten_predictions(
                    child, policy, method, receipt, wrappers, point,
                    authenticated, sources)
                rows.extend(part)
            else:
                part, wrappers, sources = _flatten_predictions(
                    nested, policy, key, receipt, wrappers, point,
                    authenticated, sources)
                rows.extend(part)
        else:
            raise ValueError(f"Invalid prediction entry: {key}")
    return rows, wrappers, sources


def _normalise_predictions(predictions, default_policy=None, authenticated=False):
    rows, wrappers, sources = _flatten_predictions(
        predictions, authenticated=authenticated)
    result = []
    for row in rows:
        identifier = (row.get("occurrence_id") or row.get("source_case_id")
                      or row.get("candidate_id") or row.get("case_id")
                      or row.get("review_id"))
        if not identifier:
            raise ValueError("Prediction is missing candidate_id/case_id")
        row.setdefault("case_id", identifier)
        emitted = row.get("emitted_gloss")
        gloss = row.get("gloss")
        if emitted is None:
            for alias in ("actual_gloss", "display_gloss"):
                if alias in row:
                    emitted = row[alias]
                    break
        if gloss is None:
            gloss = emitted
        if emitted is None:
            emitted = gloss
        if not isinstance(gloss, str) or not isinstance(emitted, str):
            raise ValueError(
                f"Prediction is missing its actual emitted gloss: {identifier}")
        if gloss != emitted:
            raise ValueError(f"emitted_gloss disagrees with gloss: {identifier}")
        row["gloss"] = gloss
        row["emitted_gloss"] = emitted
        row["policy"] = _policy(row.get("policy") or default_policy)
        row["_prediction_key"] = _prediction_key(row)
        status = row.get("status")
        reason = row.get("fallback_reason")
        if reason is None:
            if row.get("fit_fallback"):
                reason = "fit"
            elif status in {"baseline", "default"}:
                reason = "baseline"
            elif status in {"unfit"}:
                reason = "fit"
            elif status in {"no_senses", "no_candidates", "weak_signal", "tie",
                            "overflow", "invalid_score", "invalid_scores",
                            "missing_context", "no_context", "missing_sense",
                            "abstain"}:
                reason = status
        row["fallback_reason"] = reason
        result.append(row)
    return result, wrappers, sources


def _final_case(case):
    if case.get("final") is True:
        return True
    for key in ("split", "_split", "partition", "phase_split", "_envelope_split"):
        value = _split_name(case.get(key))
        if value in FINAL_SPLITS:
            return True
    role = _split_name(case.get("role") or case.get("dataset_role"))
    if role in FINAL_SPLITS:
        return True
    envelope = case.get("_envelope") or {}
    if isinstance(envelope, dict):
        for key in ("split", "partition"):
            value = _split_name(envelope.get(key))
            if value in FINAL_SPLITS:
                return True
        if envelope.get("final") is True:
            return True
    return False


def _tuning(config):
    mode = str(config.get("mode") or config.get("purpose") or "").lower()
    return bool(config.get("tuning") is True or mode in {
        "tuning", "tune", "development_tuning", "phase2_tuning"})


def _has_final_content(value):
    if isinstance(value, dict):
        for key in ("records", "cases", "occurrence_ids", "case_ids"):
            if value.get(key):
                return True
        return bool(value)
    if isinstance(value, (list, tuple, set)):
        return bool(value)
    return bool(value)


def _contains_final_metadata(node):
    """Detect final artifacts without needing to load their contexts/labels."""
    if isinstance(node, list):
        return any(_contains_final_metadata(item) for item in node)
    if not isinstance(node, dict):
        return False
    if node.get("final") is True:
        return True
    for key in ("split", "_split", "partition", "phase_split"):
        value = node.get(key)
        if isinstance(value, str) and _split_name(value) in FINAL_SPLITS:
            return True
        if isinstance(value, dict):
            for name, content in value.items():
                if _split_name(name) in FINAL_SPLITS and _has_final_content(content):
                    return True
                if isinstance(content, str) and _split_name(content) in FINAL_SPLITS:
                    return True
    if node.get("schema") == "lexiread-wsd-study-freeze-v2":
        return True
    for key in ("cases", "records", "blocks", "splits"):
        if key in node and _contains_final_metadata(node[key]):
            return True
    return False


def _row_signature(row):
    return (
        row.get("_prediction_key") or _prediction_key(row),
        row.get("policy"), row.get("_point_name"), row.get("method"),
        row.get("gloss"), row.get("emitted_gloss"), row.get("status"),
        row.get("fallback_reason"), bool(row.get("changed")),
    )


def _normalise_tuning_inputs(config):
    value = config.get("tuning_input")
    if value is None:
        value = config.get("tuning_inputs")
    if isinstance(value, dict) and "path" in value:
        value = [value]
    if not isinstance(value, list) or not value:
        raise ValueError(
            "Tuning requires a pinned development/validation input path and digest")
    result = []
    for item in value:
        if not isinstance(item, dict) or not item.get("path") or not item.get("sha256"):
            raise ValueError("Tuning input must include path and sha256")
        split = _split_name(item.get("split") or config.get("split"))
        if split in FINAL_SPLITS or split not in {"development", "dev", "validation", "valid"}:
            raise ValueError("Tuning input must be development or validation")
        result.append((Path(item["path"]), item["sha256"]))
    return result


def authorise_tuning_input(config, path):
    """Authorize the exact input bytes before deserializing private cases."""
    if not _tuning(config):
        return True
    requested = Path(path).resolve()
    for pinned, expected in _normalise_tuning_inputs(config):
        if pinned.resolve() != requested:
            continue
        digest = hashlib.sha256(requested.read_bytes()).hexdigest()
        if digest != expected:
            raise ValueError("Tuning input bytes do not match the pinned digest")
        return True
    raise ValueError("Tuning input path is not pinned as development/validation")


def guard_tuning_metadata(cases, frozen_config):
    """Fail before contexts/labels are loaded when tuning names final data."""
    config = frozen_config or {}
    if not _tuning(config):
        return True
    if _contains_final_metadata(cases):
        raise ValueError("final cases are off limits during tuning")
    for key in ("split", "partition", "phase_split"):
        value = _split_name(config.get(key))
        if value in FINAL_SPLITS:
            raise ValueError("final cases are off limits during tuning")
    return True


def _path_input_key(source, path, observation=None):
    """Find the source-manifest input key that names ``path``."""
    if not isinstance(source, dict):
        return None
    mapping = source.get("input_sha256")
    if not isinstance(mapping, dict):
        return None
    resolved = Path(path).resolve()
    candidates = []
    roots = [source.get("repository")]
    if isinstance(observation, dict):
        roots.append(observation.get("repo"))
    for root in roots:
        if not root:
            continue
        try:
            relative = resolved.relative_to(Path(root).resolve()).as_posix()
        except ValueError:
            continue
        if relative not in candidates:
            candidates.append(relative)
    supplied = Path(path)
    if not supplied.is_absolute():
        relative = supplied.as_posix()
        if relative not in candidates:
            candidates.append(relative)
    found = [key for key in candidates if key in mapping]
    if len(found) > 1 and len({mapping[key] for key in found}) > 1:
        raise ValueError("Ambiguous raw input pins for evaluation file")
    return found[0] if found else None


def _raw_file_bytes(path, expected, label):
    """Read bytes once and check an independently supplied raw SHA-256."""
    raw = Path(path).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected is not None:
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(f"{label} raw SHA-256 must be a lowercase SHA-256 digest")
        if digest != expected:
            raise ValueError(f"{label} bytes do not match the trusted raw SHA-256")
    return raw, digest


def _authorise_final_raw_bytes(config, path, digest, label,
                               explicit_pin=None):
    """Bind final case/config bytes to source inputs or an explicit pin.

    Receipt `cases_sha256`/`frozen_config_sha256` are canonical JSON hashes,
    not raw-file hashes.  Raw transport is authenticated by the receipt-bound
    source manifest's `input_sha256` map or an independent CLI pin.
    """
    if explicit_pin is not None:
        if digest != explicit_pin:
            raise ValueError(
                f"Final {label} bytes do not match the independent raw SHA-256")
        return True
    source = config.get("source_identity") or config.get("source")
    if not isinstance(source, dict):
        raise ValueError("Final verification requires the source identity manifest")
    key = _path_input_key(source, path, config.get("source_observation"))
    if key is None:
        raise ValueError(
            f"Final {label} file is not raw-pinned by source_identity.inputs: {path}")
    if digest != source["input_sha256"][key]:
        raise ValueError(
            f"Final {label} bytes do not match the source identity input pin")
    return True


def _load_final_raw_json(config, path, label, explicit_pin=None):
    """Read final JSON from the exact bytes that passed raw authorization."""
    raw, digest = _raw_file_bytes(path, None, label)
    _authorise_final_raw_bytes(config, path, digest, label, explicit_pin)
    try:
        return json.loads(raw.decode("utf-8")), digest
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Final {label} file is not valid UTF-8 JSON: {path}: {error}")


def _apply_final_transport_args(config, args):
    """Overlay CLI-supplied live-verification material on loaded config."""
    if args.source_identity is not None:
        manifest = json.loads(Path(args.source_identity).read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("source_identity must be a JSON object")
        config["source_identity"] = manifest
    if args.freeze_receipt is not None:
        config["freeze_receipt_path"] = args.freeze_receipt
    if args.trusted_receipt_sha256 is not None:
        config["trusted_freeze_receipt_sha256"] = args.trusted_receipt_sha256
    if args.source_observation is not None:
        observation = json.loads(
            Path(args.source_observation).read_text(encoding="utf-8"))
        if not isinstance(observation, dict):
            raise ValueError("source_observation must be a JSON object")
        config["source_observation"] = observation
    if args.phase1_final_index is not None:
        index = json.loads(Path(args.phase1_final_index).read_text(encoding="utf-8"))
        if not isinstance(index, dict):
            raise ValueError("phase1_final_index must be a JSON object")
        config["phase1_final_index"] = index
    if args.phase1_final_index_sha256 is not None:
        config["phase1_final_index_sha256"] = args.phase1_final_index_sha256
    return config


def _final_raw_pins(args):
    """Validate independent raw case/config pins supplied on the CLI."""
    for key, value in (("cases", args.cases_sha256),
                       ("config", args.config_sha256)):
        if value is not None:
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(
                    f"--{key}-sha256 must be a lowercase SHA-256 digest")
    return args.cases_sha256, args.config_sha256


def _final_run_requested(config, args=None):
    """Whether the CLI must authenticate final raw inputs before reading them."""
    if _tuning(config):
        return False
    if _split_name(config.get("split") or config.get("partition")) in FINAL_SPLITS:
        return True
    for key in ("freeze_receipt", "custodian_receipt", "receipt"):
        value = config.get(key)
        if (isinstance(value, dict)
                and _split_name(value.get("split")) in FINAL_SPLITS):
            return True
    if (config.get("freeze_receipt_path")
            or isinstance(config.get("freeze_receipt"), (str, Path))
            or isinstance(config.get("custodian_receipt"), (str, Path))):
        try:
            receipt = _load_receipt_artifact(config)
        except ValueError:
            return True
        return _split_name(receipt.get("split")) in FINAL_SPLITS
    if args is not None:
        # CLI-supplied final authentication material must not bypass raw
        # input authorization merely because the config omitted `split`.
        if any(getattr(args, name, None) is not None for name in (
                "freeze_receipt", "trusted_receipt_sha256",
                "source_identity", "source_observation",
                "phase1_final_index", "phase1_final_index_sha256")):
            return True
    return False


def _config_for_hash(config):
    return {key: value for key, value in (config or {}).items()
            if key not in AUTH_CONFIG_KEYS}


def _frozen_config_sha256(config):
    semantic = _config_for_hash(config)
    try:
        from tools.wsd import identity_v2
        return identity_v2.frozen_config_sha256(semantic)
    except (ImportError, AttributeError):
        return _canonical_sha256(semantic)


def _artifact_content_sha256(artifact):
    if not isinstance(artifact, dict):
        raise ValueError("Prediction artifact must be an object")
    payload = {key: value for key, value in artifact.items()
               if key not in {"content_sha256", "artifact_sha256"}}
    return _canonical_sha256(payload)


def _receipt_predictions(receipt):
    predictions = receipt.get("predictions")
    if not isinstance(predictions, dict) or not predictions:
        raise ValueError("Freeze receipt does not bind predictions")
    result = {}
    for key, value in predictions.items():
        if isinstance(value, str):
            result[key] = {"content_sha256": value}
        elif isinstance(value, dict):
            result[key] = value
        else:
            raise ValueError("Invalid freeze receipt prediction binding")
    return result


def _binding_method_policy(key):
    """Use identity_v2's single source of truth for method/policy/point."""
    try:
        from tools.wsd import identity_v2
    except ImportError as error:
        raise ValueError(f"Freeze identity parser is unavailable: {error}") from error
    method, policy, point_id = identity_v2.prediction_key_parts(key)
    return method, (_policy(policy) if policy is not None else None), point_id


def _wrapper_method_policy(wrapper):
    method = wrapper.get("method")
    policy = wrapper.get("policy") or wrapper.get("arm")
    config = wrapper.get("config")
    if policy is None and isinstance(config, dict):
        policy = config.get("policy") or config.get("arm")
    if not isinstance(method, str) or not method:
        raise ValueError("Prediction artifact is missing its method")
    if "#" in method:
        raise ValueError("Prediction artifact method must be the base method")
    point_id = wrapper.get("point_id")
    if point_id is not None and (
            not isinstance(point_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", point_id)):
        raise ValueError("Prediction artifact has an invalid point_id")
    return method, (_policy(policy) if policy is not None else None), point_id


def _match_bound_predictions(receipt, wrappers, sources=None):
    """Match each live artifact to its exact method/policy[/point] binding.

    Digest equality alone is insufficient: two policy arms or scorers may be
    byte-identical at the content level.  Exact key identity is matched
    first; content and raw-file digests are verified second.
    """
    bindings = _receipt_predictions(receipt)
    sources = sources or {}
    parsed_bindings = []
    for key, value in bindings.items():
        digest = value.get("content_sha256")
        if digest:
            method, policy, point_id = _binding_method_policy(key)
            parsed_bindings.append(
                (key, method, policy, point_id, digest, value))
    matched = {}
    used_keys = set()
    for wrapper in wrappers:
        if not isinstance(wrapper, dict) or "results" not in wrapper:
            continue
        digest = wrapper.get("content_sha256")
        if not digest:
            digest = _artifact_content_sha256(wrapper)
        elif digest != _artifact_content_sha256(wrapper):
            raise ValueError("Prediction content_sha256 does not match its artifact")
        method, policy, point_id = _wrapper_method_policy(wrapper)
        exact = [item for item in parsed_bindings
                 if item[0] not in used_keys and item[1] == method
                 and item[2] == policy and item[3] == point_id
                 and item[4] == digest]
        if not exact and point_id is None:
            # A method-only receipt key is a policy wildcard, but only after
            # exact method/policy and point bindings have had first choice.
            exact = [item for item in parsed_bindings
                     if item[0] not in used_keys and item[1] == method
                     and item[2] is None and item[3] is None
                     and item[4] == digest]
        if not exact:
            label = f"{method}/{policy or '*'}"
            if point_id is not None:
                label += "#" + point_id
            raise ValueError(
                "Prediction artifact is not bound by the freeze receipt: " + label)
        key, _method, _policy_name, _point_id, _digest, binding = exact[0]
        if binding.get("config_sha256"):
            artifact_config = wrapper.get("config")
            if artifact_config is None \
                    or _canonical_sha256(artifact_config) != binding["config_sha256"]:
                raise ValueError("Prediction config does not match the freeze binding")
        if binding.get("common_config_sha256"):
            if wrapper.get("common_config_sha256") != binding["common_config_sha256"]:
                raise ValueError("Prediction common config does not match the freeze binding")
        if wrapper.get("common_config_sha256") != receipt.get("frozen_config_sha256"):
            raise ValueError("Prediction common config does not match the freeze binding")
        if binding.get("runtime_identity_sha256"):
            runtime = wrapper.get("runtime") or {}
            if runtime.get("identity_sha256") != binding["runtime_identity_sha256"]:
                raise ValueError("Prediction runtime does not match the freeze binding")
        if binding.get("artifact_sha256"):
            source = sources.get(id(wrapper))
            if not source or source.get("raw_sha256") != binding["artifact_sha256"]:
                raise ValueError(
                    "Raw-pinned prediction artifact bytes are required: " + key)
        matched[key] = wrapper
        used_keys.add(key)
    if not matched:
        raise ValueError("No receipt-bound prediction artifact was supplied")
    if set(matched) != set(bindings):
        missing = sorted(set(bindings) - set(matched))
        raise ValueError(f"Freeze receipt predictions were not all used: {missing}")
    return matched


def _load_receipt_artifact(config):
    value = config.get("freeze_receipt")
    if value is None:
        value = config.get("custodian_receipt")
    path = config.get("freeze_receipt_path")
    if isinstance(value, (str, Path)):
        candidate = Path(value)
        if candidate.is_file():
            path = candidate
            value = None
        elif isinstance(value, str) and value.startswith("{"):
            value = json.loads(value)
        else:
            raise ValueError("Custodian freeze receipt artifact is unavailable")
    if path is not None:
        path = Path(path)
        raw = path.read_bytes()
        sidecar = path.with_suffix(path.suffix + ".sha256")
        if sidecar.is_file():
            pin = sidecar.read_text(encoding="ascii").strip()
            if hashlib.sha256(raw).hexdigest() != pin:
                raise ValueError("Freeze receipt sidecar does not match the file bytes")
        value = json.loads(raw.decode("utf-8"))
    if value is None and isinstance(config.get("receipt"), dict):
        value = config["receipt"]
    if not isinstance(value, dict):
        raise ValueError("A custodian freeze receipt artifact is required")
    return value


def _identity_validator(name, override=None):
    if override is not None:
        return override
    try:
        from tools.wsd import identity_v2
    except ImportError as error:
        raise ValueError(f"Freeze identity validator is unavailable: {error}") from error
    validator = getattr(identity_v2, name, None)
    if validator is None:
        raise ValueError(f"Freeze identity validator is unavailable: {name}")
    return validator


def _verify_receipt_bindings(receipt, config, cases, wrappers, final_required,
                             sources=None):
    if receipt.get("schema") != "lexiread-wsd-freeze-receipt-v2":
        raise ValueError("Unrecognized freeze receipt schema")
    if not receipt.get("receipt_sha256"):
        raise ValueError("Freeze receipt is not hash-bound")
    body = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
    if _canonical_sha256(body) != receipt["receipt_sha256"]:
        raise ValueError("Freeze receipt hash does not match its contents")
    expected_config = _frozen_config_sha256(config)
    if receipt.get("frozen_config_sha256", receipt.get("config_sha256")) != expected_config:
        raise ValueError("Freeze receipt does not bind the evaluation configuration")
    if receipt.get("config_sha256") != _canonical_sha256(receipt.get("config")):
        raise ValueError("Freeze receipt config bytes do not match its digest")
    if receipt.get("cases_sha256") != _canonical_sha256(cases):
        raise ValueError("Freeze receipt does not bind the evaluation cases")
    if not receipt.get("source_identity_sha256"):
        raise ValueError("Freeze receipt does not bind source identity")
    if not receipt.get("runtime_identity_sha256"):
        raise ValueError("Freeze receipt does not bind runtime identity")
    if not isinstance(receipt.get("custodian"), dict) or not receipt["custodian"].get("id"):
        raise ValueError("Freeze receipt has no custodian")
    if final_required:
        if _split_name(receipt.get("split")) not in FINAL_SPLITS:
            raise ValueError("Final evaluation requires a final freeze receipt")
        custodian = receipt["custodian"]
        final_custodian = receipt.get("final_custodian")
        if not isinstance(final_custodian, dict) \
                or final_custodian.get("independent") is not True \
                or not final_custodian.get("id") \
                or final_custodian.get("id") == custodian.get("id"):
            raise ValueError("Final freeze receipt needs an independent final custodian")
    _match_bound_predictions(receipt, wrappers, sources)


def _independent_receipt_pin(config):
    pin = (config.get("trusted_freeze_receipt_sha256")
           or config.get("custodian_receipt_sha256")
           or config.get("freeze_receipt_sha256")
           or config.get("receipt_sha256"))
    if not pin:
        raise ValueError(
            "An independently supplied freeze receipt digest is required; "
            "the receipt cannot pin itself")
    if isinstance(pin, dict):
        digest = pin.get("receipt_sha256") or pin.get("freeze_receipt_sha256")
    else:
        digest = pin
    if not isinstance(digest, str) or not digest:
        raise ValueError("The independent freeze receipt digest is invalid")
    return pin, digest


def _point_payloads(config):
    """Return the single canonical point-emission mapping."""
    result = {}
    container = config.get("risk_coverage_predictions")
    if isinstance(container, dict):
        for name, payload in container.items():
            if name in result and result[name] is not payload:
                raise ValueError(f"Duplicate risk-coverage emissions for {name}")
            result[name] = payload
    return result


def _point_name_of(value):
    """Return the canonical registered point_id, if this is a point artifact."""
    if not isinstance(value, dict):
        return None
    point_id = value.get("point_id")
    if point_id is not None and (
            not isinstance(point_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", point_id)):
        raise ValueError("Prediction artifact has an invalid point_id")
    return point_id


def _artifact_identity(value, sources=None):
    """Identity for duplicate detection, preserving file-backed evidence."""
    sources = sources or {}
    if isinstance(value, (str, Path)):
        return ("path", str(Path(value).resolve()))
    if not isinstance(value, dict):
        return None
    source = sources.get(id(value))
    if source and source.get("path"):
        return ("path", str(Path(source["path"]).resolve()))
    digest = value.get("content_sha256")
    if not digest:
        digest = _artifact_content_sha256(value)
    method, policy, point_id = _wrapper_method_policy(value)
    return ("artifact", digest, method, policy, point_id)


def _unique_wrappers(wrappers, sources=None):
    """Deduplicate artifacts by identity/content while retaining raw sources."""
    sources = {} if sources is None else sources
    result = []
    seen = {}
    for wrapper in wrappers:
        if not isinstance(wrapper, dict):
            continue
        identity = _artifact_identity(wrapper, sources)
        if identity in seen:
            index = seen[identity]
            if id(wrapper) in sources and id(result[index]) not in sources:
                result[index] = wrapper
            continue
        seen[identity] = len(result)
        result.append(wrapper)
    return result


def _verify_evaluator_source(source):
    """Bind the executed evaluator source to the receipt's source identity."""
    hashes = source.get("source_sha256") if isinstance(source, dict) else None
    if not isinstance(hashes, dict):
        raise ValueError("Final evaluation requires frozen evaluator source hashes")
    for relative in EVALUATOR_SOURCE_PATHS:
        expected = hashes.get(relative)
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(f"Final source identity does not cover evaluator dependency: {relative}")
        actual = hashlib.sha256(identity_v2.canonical_bytes((ROOT / relative).read_bytes())).hexdigest()
        if actual != expected:
            raise ValueError(f"Executed evaluator source differs from the frozen identity: {relative}")


def _verify_predictions(predictions, config, cases, receipt_validator=None,
                        prediction_validator=None, final_required=None,
                        source_observation=None):
    """Return only rows from artifacts authenticated by the custodian freeze."""
    case_rows = _expand_cases(cases) if cases is not None else None
    rows, wrappers, sources = _normalise_predictions(predictions)
    point_payloads = _point_payloads(config)
    # Top-level point artifacts are already in `wrappers`; register them by
    # their canonical point_id without turning their rows into a second copy.
    for wrapper in wrappers:
        name = _point_name_of(wrapper)
        if not name:
            continue
        if name in point_payloads:
            existing = _artifact_identity(point_payloads[name], sources)
            incoming = _artifact_identity(wrapper, sources)
            if existing != incoming:
                raise ValueError(
                    f"Duplicate risk-coverage emissions for {name}")
        point_payloads[name] = wrapper
    for payload in point_payloads.values():
        _, found, found_sources = _normalise_predictions(payload)
        sources.update(found_sources)
        wrappers.extend(found)
    # A wrapper supplied both as a top-level artifact and through config must
    # only consume one receipt binding.  Preserve the file-backed copy so its
    # raw bytes remain the ones verified.
    wrappers = _unique_wrappers(wrappers, sources)
    if final_required is None:
        final_required = bool(
            (case_rows is not None and any(_final_case(case) for case in case_rows))
            or _split_name(config.get("split") or config.get("partition")) in FINAL_SPLITS
            or any(_split_name(row.get("split")) in FINAL_SPLITS for row in rows)
        )
    pin, pin_digest = _independent_receipt_pin(config)
    receipt = _load_receipt_artifact(config)
    if receipt.get("receipt_sha256") != pin_digest:
        raise ValueError("Freeze receipt does not match the trusted receipt digest")
    _verify_receipt_bindings(receipt, config, cases, wrappers, final_required,
                            sources)
    expected = {}
    if isinstance(pin, dict):
        expected.update(pin)
    expected["receipt_sha256"] = pin_digest
    extra_pins = config.get("freeze_receipt_pins")
    if isinstance(extra_pins, dict):
        expected.update(extra_pins)
        expected["receipt_sha256"] = pin_digest
    phase1_index = config.get("phase1_final_index")
    if phase1_index is not None:
        index_sha = config.get("phase1_final_index_sha256")
        if not isinstance(phase1_index, dict) or not index_sha:
            raise ValueError("A pinned phase-1 final index digest is required")
        if phase1_index.get("index_sha256") != index_sha:
            raise ValueError("Phase-1 final index does not match its trusted digest")
        expected["phase1_final_index"] = phase1_index
        expected["phase1_final_index_sha256"] = index_sha
    if receipt.get("phase1_final_index") is not None:
        if phase1_index is None:
            raise ValueError("The phase-1 final index must be supplied and pinned")
        if receipt.get("phase1_final_index_sha256") != index_sha:
            raise ValueError("Phase-1 final index does not match the freeze receipt")
    source = config.get("source_identity") or config.get("source")
    if final_required and source is None:
        raise ValueError("Final verification requires the source identity manifest")
    bound = _match_bound_predictions(receipt, wrappers, sources)
    bound_inputs = {
        key: sources[id(wrapper)]["path"] if id(wrapper) in sources else wrapper
        for key, wrapper in bound.items()
    }
    validate_kwargs = {
        "config": receipt.get("config"),
        "source": source,
        "predictions": bound_inputs,
        "cases": cases,
        "phase1_final_index": phase1_index,
        "phase1_final_index_sha256": (
            config.get("phase1_final_index_sha256")
            if phase1_index is not None else None),
        "inventory_bundle": config.get("inventory_bundle"),
    }
    if final_required:
        # Final acceptance verifies the actual receipt bindings and, when
        # supplied, re-observes source/runtime.  It never upgrades a declared
        # source manifest into a live observation on its own.
        validator = _identity_validator(
            "verify_freeze_receipt_bindings", receipt_validator)
        validate_kwargs.pop("require_complete", None)
        observation = (source_observation if source_observation is not None
                       else config.get("source_observation"))
        if observation is None:
            raise ValueError(
                "Final verification requires source_observation so the "
                "source checkout and runtime are re-observed")
        if not isinstance(observation, dict):
            raise ValueError("source_observation must be a mapping")
        _verify_evaluator_source(source)
        validate_kwargs["source_observation"] = observation
        validate_kwargs["require_inventory_bundle"] = True
        verification = validator(expected, receipt, **validate_kwargs)
        if not isinstance(verification, dict) \
                or not verification.get("source_reobserved") \
                or not verification.get("live_artifacts_verified"):
            raise ValueError(
                "Final verification requires re-observed source and runtime")
    else:
        validator = _identity_validator(
            "validate_freeze_receipt", receipt_validator)
        verification = validator(
            expected, receipt, require_complete=False, **validate_kwargs)
    verified_rows, _, _ = _normalise_predictions(
        list(bound.values()), authenticated=True)
    for row in verified_rows:
        row["_authenticated"] = True
    supplied_rows = list(rows)
    for payload in point_payloads.values():
        point_rows, _, _ = _normalise_predictions(payload)
        supplied_rows.extend(point_rows)
    supplied = {_row_signature(row) for row in supplied_rows}
    verified = {_row_signature(row) for row in verified_rows}
    if supplied != verified:
        raise ValueError(
            "Every supplied prediction row must come from a freeze-bound artifact")
    methods = {row.get("method") for row in verified_rows if row.get("method")}
    if final_required and not verified_rows:
        raise ValueError("No authenticated prediction rows are available")
    authenticated_points = {}
    verified_points = {}
    for key, wrapper in bound.items():
        name = _point_name_of(wrapper)
        if not name:
            continue
        if name in authenticated_points:
            raise ValueError(f"Duplicate risk-coverage point artifact: {name}")
        if name not in point_payloads:
            raise ValueError(f"Unregistered risk-coverage point artifact: {name}")
        if final_required and wrapper.get("point_id") != name:
            raise ValueError(
                f"Risk-coverage point {name} artifact lacks its bound point_id")
        supplied = point_payloads[name]
        supplied_wrappers = supplied if isinstance(supplied, list) else [supplied]
        identity = _artifact_identity(wrapper, sources)
        if not any(_artifact_identity(item, sources) == identity for item in supplied_wrappers):
            raise ValueError(
                f"Risk-coverage point {name} was substituted after freeze")
        wrapper["_authenticated"] = True
        authenticated_points[name] = wrapper
        verified_points[name] = wrapper
    if final_required:
        missing = set(point_payloads) - set(authenticated_points)
        if missing:
            raise ValueError(
                "Risk-coverage points are not authenticated by the freeze: "
                + ", ".join(sorted(missing)))
    return {"receipt": receipt, "bound": bound, "rows": verified_rows,
            "final_required": final_required, "methods": methods,
            "pin": pin_digest, "points": verified_points,
            "verification": verification}


def freeze_guard(predictions, frozen_config, cases=None, *,
                 receipt_validator=None, prediction_validator=None,
                 source_observation=None):
    """Verify a custodian freeze receipt and keep final data out of tuning.

    A receipt string is not evidence.  The caller must supply the custodian
    receipt artifact (or its path), an independent trusted digest, and the
    actual predictions/cases/config; the shared identity validator recomputes
    the bindings.
    """
    config = frozen_config or {}
    case_rows = _expand_cases(cases) if cases is not None else None
    if _tuning(config):
        guard_tuning_metadata(cases, config)
        if case_rows is not None and any(_final_case(case) for case in case_rows):
            raise ValueError("final cases are off limits during tuning")
        rows, _, _ = _normalise_predictions(predictions)
        if any(_final_case(row) for row in rows):
            raise ValueError("final cases are off limits during tuning")
    final_required = bool(
        (case_rows is not None and any(_final_case(case) for case in case_rows))
        or _split_name(config.get("split") or config.get("partition")) in FINAL_SPLITS
    )
    if not final_required:
        rows, wrappers, sources = _normalise_predictions(predictions)
        if not _receipt_material_present(config, rows, wrappers):
            return True
    _verify_predictions(predictions, config, cases, receipt_validator,
                        prediction_validator, final_required=final_required,
                        source_observation=source_observation)
    return True


def _presented_glosses(case, private):
    presented = case.get("glosses")
    if presented is None:
        presented = case.get("presented_glosses")
    if presented is None:
        return [{"gloss_id": gloss_id, "text": value.get("text")}
                for gloss_id, value in private.items()]
    if not isinstance(presented, list):
        raise ValueError(f"Presented glosses must be a list: {case.get('case_id')}")
    result = []
    for row in presented:
        if not isinstance(row, dict) or not row.get("gloss_id") or not isinstance(row.get("text"), str):
            raise ValueError(f"Invalid presented gloss: {case.get('case_id')}")
        result.append({"gloss_id": row["gloss_id"], "text": row["text"]})
    return result


def _baseline_text(case, presented, private):
    baseline_ids = []
    for gloss_id, value in private.items():
        if not isinstance(value, dict):
            continue
        for source in value.get("sources") or []:
            if isinstance(source, dict) and source.get("role") == "baseline":
                baseline_ids.append(gloss_id)
    texts = {private[gloss_id].get("text") for gloss_id in baseline_ids}
    texts.discard(None)
    if len(texts) > 1:
        raise ValueError(f"Conflicting baseline glosses: {case.get('case_id')}")
    if texts:
        baseline = next(iter(texts))
        # Shuffling can present the same text more than once.  The exact text
        # is the judged unit, so prefer the presented baseline row when it is
        # unambiguous; duplicate text with conflicting verdicts is rejected
        # later as a joint exclusion.
        for row in presented:
            if row["text"] == baseline and row["gloss_id"] in baseline_ids:
                return row["text"]
        for row in presented:
            if row["text"] == baseline:
                return row["text"]
        return baseline
    for container in (case, case.get("native") or {}, case.get("frame") or {}):
        if isinstance(container, dict) and isinstance(container.get("baseline_gloss"), str):
            return container["baseline_gloss"]
    for row in presented:
        if row["gloss_id"] == "G1":
            return row["text"]
    if presented:
        return presented[0]["text"]
    raise ValueError(f"No baseline gloss: {case.get('case_id')}")


def _verify_presentation_payload(presentation, expected):
    cases = presentation.get("cases")
    if not isinstance(cases, list):
        raise ValueError("Presentation cases are required")
    nonce = (presentation.get("public_nonce")
             or presentation.get("presentation_nonce"))
    actual = annotate_v2.input_sha256(annotate_v2._presentation_payload(nonce, cases))
    if actual != expected:
        raise ValueError("Presentation hash mismatch")
    return True


def _verify_presentation(case):
    expected = case.get("presentation_sha256")
    private = case.get("_block_private") or {}
    if not expected and isinstance(private, dict):
        expected = private.get("presentation_sha256")
    if not expected:
        return True
    response = _response_for(case)
    if response is not None and not response.get("missing_output") \
            and response.get("presentation_sha256") != expected:
        raise ValueError(
            f"Response presentation hash mismatch: {case.get('case_id')}")
    if case.get("_presentation_digest_verified") is _VERIFIED_PRESENTATION:
        return True
    nonce = (case.get("public_nonce") or case.get("presentation_nonce")
             or private.get("public_nonce") or private.get("presentation_nonce"))
    if nonce is None:
        nonce = case.get("seed") if case.get("seed") is not None else private.get("seed")
    payload = annotate_v2._presentation_payload(
        nonce,
        case.get("_presentation_cases") or [{
            "case_id": case.get("case_id"), "lemma": case.get("lemma"),
            "context": case.get("context"), "case_status": case.get("case_status"),
            "evaluable": case["evaluable"], "glosses": case.get("glosses"),
        }])
    actual = annotate_v2.input_sha256(payload)
    if actual != expected:
        raise ValueError(f"Presentation hash mismatch: {case.get('case_id')}")
    return True


def _prepare_annotation(case):
    """Resolve exact-gloss verdicts without ever using sense IDs as gold."""
    identifier = case.get("case_id") or _case_key(case)
    _verify_presentation(case)
    private = _private_for(case)
    presented = _presented_glosses(case, private)
    if not presented:
        return {"judgeable": False, "reason": "missing_output", "detail": "no presented glosses"}
    ids = [row["gloss_id"] for row in presented]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate presented gloss ID: {identifier}")
    if private:
        if set(private) != set(ids):
            raise ValueError(f"Private gloss key does not match presented glosses: {identifier}")
        for row in presented:
            value = private[row["gloss_id"]]
            if not isinstance(value, dict) or value.get("text") != row["text"]:
                raise ValueError(f"Private gloss text differs from presented gloss: {identifier}")
    baseline = _baseline_text(case, presented, private)
    if baseline not in {row["text"] for row in presented}:
        raise ValueError(f"Baseline gloss was not presented for judging: {identifier}")
    if _unresolved_case(case):
        return {"judgeable": False, "reason": "unresolved_qa", "baseline": baseline,
                "presented": presented}
    response = _response_for(case)
    if response is None:
        return {"judgeable": False, "reason": "missing_output", "baseline": baseline,
                "presented": presented}
    response_ids = {response.get("case_id"), response.get("review_id"),
                    response.get("occurrence_id"), response.get("candidate_id")}
    response_ids.discard(None)
    if response_ids and identifier not in response_ids and not response_ids.intersection(
            _case_aliases(case)):
        raise ValueError(f"Response case_id mismatch: {identifier}")
    missing_output = bool(response.get("missing_output") or case.get("missing_output"))
    if response.get("has_explicit_verdicts") is False and response.get("verdicts"):
        raise ValueError(f"Response marks explicit verdicts as absent: {identifier}")
    if missing_output:
        return {"judgeable": False, "reason": "missing_output", "baseline": baseline,
                "presented": presented}
    status = response.get("case_status", case.get("case_status", "clear"))
    if status is not None:
        status = str(status).lower()
    if status in EXCLUDED_CASE_STATUSES:
        return {"judgeable": False, "reason": EXCLUDED_CASE_STATUSES[status],
                "case_status": status, "baseline": baseline, "presented": presented}
    if status not in COUNTED_CASE_STATUSES:
        raise ValueError(f"Unknown case_status {status!r}: {identifier}")
    verdicts = response.get("verdicts")
    if not isinstance(verdicts, dict) or not verdicts:
        return {"judgeable": False, "reason": "omitted_verdict", "case_status": status,
                "baseline": baseline, "presented": presented}
    unknown = set(verdicts) - set(ids)
    if unknown:
        raise ValueError(f"Verdicts reference unknown glosses for {identifier}: {sorted(unknown)}")
    missing = [gloss_id for gloss_id in ids if gloss_id not in verdicts]
    if missing:
        return {"judgeable": False, "reason": "omitted_verdict", "case_status": status,
                "baseline": baseline, "presented": presented,
                "missing_verdicts": missing}
    invalid = {gloss_id: value for gloss_id, value in verdicts.items()
               if value not in {"accept", "reject", "unjudgeable"}}
    if invalid:
        raise ValueError(f"Invalid gloss verdict for {identifier}: {invalid}")
    if any(value == "unjudgeable" for value in verdicts.values()):
        return {"judgeable": False, "reason": "unjudgeable_gloss", "case_status": status,
                "baseline": baseline, "presented": presented}
    accepted = sorted(gloss_id for gloss_id, value in verdicts.items() if value == "accept")
    if "accepted_gloss_ids" in response:
        supplied = response["accepted_gloss_ids"]
        if not isinstance(supplied, list) or set(supplied) != set(accepted):
            raise ValueError(f"accepted_gloss_ids disagrees with verdicts: {identifier}")
    by_text = {}
    for row in presented:
        verdict = verdicts[row["gloss_id"]]
        previous = by_text.setdefault(row["text"], verdict)
        if previous != verdict:
            return {"judgeable": False, "reason": "conflicting_duplicate_gloss",
                    "case_status": status, "baseline": baseline, "presented": presented}
    baseline_correct = by_text[baseline] == "accept"
    return {
        "judgeable": True, "case_status": status, "baseline": baseline,
        "baseline_correct": baseline_correct, "presented": presented,
        "verdicts": verdicts, "by_text": by_text,
        "all_rejected": not accepted,
        "ambiguous": status in {"ambiguous", "ambiguity"},
        "missing_sense": status == "missing_sense",
    }


def _validate_ranking(ranking):
    if ranking is None:
        return []
    if not isinstance(ranking, list):
        raise ValueError("Prediction ranking must be a list")
    result = []
    for row in ranking:
        if not isinstance(row, dict) or not isinstance(row.get("gloss"), str):
            raise ValueError("Invalid ranking entry")
        score = row.get("score")
        if not _number(score) or not math.isfinite(score):
            raise ValueError("Non-finite or non-numeric sense score")
        result.append(row)
    return result


def _deterministic_ranking(ranking):
    rows = _validate_ranking(ranking)
    return sorted(rows, key=lambda row: (-row["score"], str(row.get("sense_id") or ""),
                                         row["gloss"]))


def resolve_policy(case, prediction, policy, config=None):
    """Resolve one policy from a ranking with the preregistered guardrails.

    This is the arithmetic used for risk–coverage points.  Actual evaluation
    still consumes the emitted gloss in ``prediction``; this helper lets the
    batch/native dispatch and the evaluator share the same fallback rules.
    """
    config = config or {}
    policy = _policy(policy)
    baseline = _baseline_text(case, _presented_glosses(case, _private_for(case)),
                              _private_for(case))
    if policy == "baseline":
        return {"policy": policy, "gloss": baseline, "fallback_reason": "baseline",
                "chosen": False, "replaced": False}
    if cap_status(case, config) == "overflow":
        return {"policy": policy, "gloss": baseline, "fallback_reason": "overflow",
                "chosen": False, "replaced": False}
    if config.get("abstain"):
        return {"policy": policy, "gloss": baseline, "fallback_reason": "abstain",
                "chosen": False, "replaced": False}
    ranking = prediction.get("ranking")
    if ranking is None and isinstance(prediction.get("scores"), dict):
        glosses = prediction.get("glosses") or {}
        ranking = [{"sense_id": sense_id, "gloss": glosses.get(sense_id, sense_id),
                   "score": score}
                  for sense_id, score in prediction["scores"].items()]
    try:
        ordered = _deterministic_ranking(ranking or [])
    except ValueError:
        return {"policy": policy, "gloss": baseline, "fallback_reason": "invalid_score",
                "chosen": False, "replaced": False}
    if not ordered:
        return {"policy": policy, "gloss": baseline, "fallback_reason": "no_candidates",
                "chosen": False, "replaced": False}
    best = ordered[0]
    if policy == "top":
        chosen, reason = True, None
    else:
        if "min_score" not in config or "min_margin" not in config:
            raise ValueError("Confidence operating point needs min_score and min_margin")
        second = ordered[1]["score"] if len(ordered) > 1 else 0.0
        margin = best["score"] - second
        tolerance = 1e-12 * max(1.0, abs(best["score"]))
        if best["score"] <= 0:
            chosen, reason = False, "non_positive_score"
        elif best["score"] < config["min_score"]:
            chosen, reason = False, "below_min_score"
        elif margin <= tolerance:
            chosen, reason = False, "tie"
        elif margin < config["min_margin"]:
            chosen, reason = False, "below_min_margin"
        else:
            chosen, reason = True, None
    if not chosen:
        return {"policy": policy, "gloss": baseline, "fallback_reason": reason,
                "chosen": False, "replaced": False}
    if prediction.get("fit") is False and best["gloss"] != baseline:
        return {"policy": policy, "gloss": baseline,
                "fallback_reason": "unfit_replacement", "chosen": False,
                "replaced": False}
    replaced = best["gloss"] != baseline
    return {"policy": policy, "gloss": best["gloss"],
            "fallback_reason": None if replaced else "same_gloss",
            "chosen": True, "replaced": replaced,
            "sense_id": best.get("sense_id"), "score": best["score"]}


def _actual_decision(case, prediction, policy, annotation):
    """Validate the actual painted emission before consulting verdicts."""
    baseline = annotation["baseline"]
    gloss = prediction["gloss"]
    reason = prediction.get("fallback_reason")
    status = prediction.get("status")
    if policy == "baseline":
        if gloss != baseline:
            raise ValueError(f"baseline arm changed the baseline gloss: {_case_key(case)}")
        if prediction.get("changed"):
            raise ValueError(f"baseline arm marked a change: {_case_key(case)}")
        return {"policy": policy, "gloss": gloss, "fallback_reason": None,
                "chosen": False, "replaced": False}
    overflow = cap_status(case) == "overflow"
    if overflow and (gloss != baseline or prediction.get("changed")):
        raise ValueError(f"overflow occurrence emitted a replacement: {_case_key(case)}")
    if prediction.get("cap_eligible") is False and gloss != baseline:
        raise ValueError(f"cap-ineligible occurrence emitted a replacement: {_case_key(case)}")
    if prediction.get("painted") is False:
        raise ValueError(f"emitted gloss was not painted: {_case_key(case)}")
    if prediction.get("fit_fallback") and gloss != baseline:
        raise ValueError(f"unfit replacement was emitted: {_case_key(case)}")
    if prediction.get("fit") is False and gloss != baseline:
        raise ValueError(f"unfit replacement was emitted: {_case_key(case)}")
    if reason in {"fit", "unfit", "unfit_replacement"} and gloss != baseline:
        raise ValueError(f"unfit replacement was emitted: {_case_key(case)}")
    ranking = prediction.get("ranking")
    if ranking is not None:
        try:
            _validate_ranking(ranking)
        except ValueError:
            if gloss != baseline:
                raise
            if reason not in (None, "", "same_gloss", "invalid_score", "invalid_scores"):
                raise ValueError(
                    f"invalid score fallback has inconsistent reason: {_case_key(case)}")
            reason = "invalid_score"
    if status == "overflow" and gloss != baseline:
        raise ValueError(f"overflow occurrence emitted a replacement: {_case_key(case)}")
    if overflow and reason in (None, "", "same_gloss"):
        reason = "overflow"
    if status in {"unfit"} and reason in (None, "", "same_gloss"):
        reason = "fit"
    if reason == "fit" and gloss != baseline:
        raise ValueError(f"unfit replacement was emitted: {_case_key(case)}")
    fallback = reason not in (None, "", "same_gloss")
    if fallback and gloss != baseline:
        raise ValueError(
            f"fallback prediction emitted a non-baseline gloss: {_case_key(case)}")
    if reason == "same_gloss" and gloss != baseline:
        raise ValueError(f"same-gloss fallback emitted a replacement: {_case_key(case)}")
    changed = prediction.get("changed")
    replaced = gloss != baseline
    if changed is not None and bool(changed) != replaced:
        raise ValueError(f"changed flag disagrees with emitted gloss: {_case_key(case)}")
    if status == "selected" and not prediction.get("sense_id") and replaced:
        raise ValueError(f"selected replacement lacks sense_id: {_case_key(case)}")
    if prediction.get("candidate_gloss") is not None and replaced \
            and prediction.get("candidate_gloss") != gloss:
        raise ValueError(f"candidate_gloss disagrees with emitted gloss: {_case_key(case)}")
    chosen = not fallback and not overflow
    if overflow:
        chosen = False
    return {"policy": policy, "gloss": gloss,
            "fallback_reason": reason if fallback or overflow else None,
            "chosen": chosen, "replaced": replaced and chosen}


def _empty_metrics():
    return {
        "denominator": 0, "weight": 0.0, "correct": 0, "baseline_correct": 0,
        "weighted_correct": 0.0, "weighted_baseline_correct": 0.0,
        "chosen": 0, "chosen_same_gloss": 0, "replaced": 0, "fallbacks": 0,
        "replacement_correct": 0, "wrong_to_right": 0, "right_to_wrong": 0,
        "wrong_to_wrong": 0, "right_to_right": 0,
        "unchanged_correct": 0, "unchanged_wrong": 0,
        "weighted_replaced": 0.0, "weighted_replacement_correct": 0.0,
        "weighted_wrong_to_right": 0.0, "weighted_right_to_wrong": 0.0,
        "weighted_wrong_to_wrong": 0.0,
        "fallback_reasons": collections.Counter(),
        "emitted_glosses": set(),
    }


def _accumulate(metrics, record, decision, weight):
    correct = record["by_text"][decision["gloss"]] == "accept"
    baseline_correct = record["baseline_correct"]
    replaced = decision["replaced"]
    metrics["denominator"] += 1
    metrics["weight"] += weight
    metrics["correct"] += correct
    metrics["baseline_correct"] += baseline_correct
    metrics["weighted_correct"] += weight * correct
    metrics["weighted_baseline_correct"] += weight * baseline_correct
    metrics["chosen"] += decision["chosen"]
    metrics["chosen_same_gloss"] += decision["chosen"] and not replaced
    metrics["replaced"] += replaced
    metrics["weighted_replaced"] += weight * replaced
    metrics["emitted_glosses"].add(decision["gloss"])
    if decision["policy"] != "baseline" and not decision["chosen"]:
        reason = decision.get("fallback_reason") or "unspecified"
        metrics["fallbacks"] += 1
        metrics["fallback_reasons"][reason] += 1
    if replaced:
        metrics["replacement_correct"] += correct
        metrics["weighted_replacement_correct"] += weight * correct
        if baseline_correct and correct:
            metrics["right_to_right"] += 1
        elif baseline_correct and not correct:
            metrics["right_to_wrong"] += 1
            metrics["weighted_right_to_wrong"] += weight
        elif not baseline_correct and correct:
            metrics["wrong_to_right"] += 1
            metrics["weighted_wrong_to_right"] += weight
        else:
            metrics["wrong_to_wrong"] += 1
            metrics["weighted_wrong_to_wrong"] += weight
    elif baseline_correct:
        metrics["unchanged_correct"] += 1
    else:
        metrics["unchanged_wrong"] += 1
    return correct


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _finish_metrics(metrics):
    denominator = metrics["denominator"]
    weight = metrics["weight"]
    replaced = metrics["replaced"]
    result = {key: value for key, value in metrics.items()
              if key not in {"weight", "fallback_reasons", "emitted_glosses"}}
    result["weighted_denominator"] = weight
    result["accuracy"] = _ratio(metrics["correct"], denominator)
    result["baseline_accuracy"] = _ratio(metrics["baseline_correct"], denominator)
    result["weighted_accuracy"] = _ratio(metrics["weighted_correct"], weight)
    result["weighted_baseline_accuracy"] = _ratio(metrics["weighted_baseline_correct"], weight)
    result["net_correct_delta"] = metrics["correct"] - metrics["baseline_correct"]
    result["weighted_net_correct_delta"] = metrics["weighted_correct"] - metrics["weighted_baseline_correct"]
    result["coverage"] = _ratio(metrics["chosen"], denominator)
    result["replacement_rate"] = _ratio(replaced, denominator)
    result["replacement_precision"] = _ratio(metrics["replacement_correct"], replaced)
    result["replacement_risk"] = (1 - result["replacement_precision"]
                                  if result["replacement_precision"] is not None else None)
    result["weighted_replacement_precision"] = _ratio(
        metrics["weighted_replacement_correct"], metrics["weighted_replaced"])
    result["changed_still_wrong"] = metrics["wrong_to_wrong"]
    result["changed_but_still_wrong"] = metrics["wrong_to_wrong"]
    result["after_correct"] = metrics["correct"]
    result["changed"] = replaced
    result["correct_changes"] = metrics["replacement_correct"]
    result["replacement_accuracy"] = result["replacement_precision"]
    result["prediction_coverage"] = result["coverage"]
    result["fallback_reasons"] = dict(sorted(metrics["fallback_reasons"].items()))
    result["emitted_glosses"] = sorted(metrics["emitted_glosses"])
    result["weighted"] = {
        "denominator": weight,
        "correct": metrics["weighted_correct"],
        "baseline_correct": metrics["weighted_baseline_correct"],
        "accuracy": result["weighted_accuracy"],
        "baseline_accuracy": result["weighted_baseline_accuracy"],
        "replaced": metrics["weighted_replaced"],
        "replacement_precision": result["weighted_replacement_precision"],
        "wrong_to_right": metrics["weighted_wrong_to_right"],
        "right_to_wrong": metrics["weighted_right_to_wrong"],
        "wrong_to_wrong": metrics["weighted_wrong_to_wrong"],
    }
    return result


def _arm_metrics(records, policy):
    metrics = _empty_metrics()
    for record in records:
        decision = record["decisions"][policy]
        _accumulate(metrics, record, decision, record["weight"])
    return _finish_metrics(metrics)


def _combined_metrics(records):
    return {
        "denominator": len(records),
        "weighted_denominator": sum(record["weight"] for record in records),
        "baseline": _arm_metrics(records, "baseline"),
        "confidence": _arm_metrics(records, "confidence"),
        "top": _arm_metrics(records, "top"),
    }


def _group_records(records, key):
    grouped = collections.defaultdict(list)
    for record in records:
        grouped[key(record["case"])].append(record)
    return {name: _combined_metrics(grouped[name]) for name in sorted(grouped)}


def _quantile(values, probability):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _weighted_accuracy(records, policy):
    total = sum(record["weight"] for record in records)
    if not total:
        return None
    correct = sum(record["weight"] for record in records
                  if record["by_text"][record["decisions"][policy]["gloss"]] == "accept")
    return correct / total


def _cluster_bootstrap(records, policy, cluster_key, config):
    settings = config.get("bootstrap") or {}
    seed = settings.get("seed", config.get("seed", 0))
    replicates = int(settings.get("replicates", settings.get("iterations", 1000)))
    level = float(settings.get("confidence_level", settings.get("level", 0.95)))
    if replicates < 1 or not 0 < level < 1:
        raise ValueError("Invalid bootstrap replicates or confidence level")
    clusters = collections.defaultdict(list)
    for record in records:
        clusters[cluster_key(record["case"])].append(record)
    names = sorted(clusters, key=str)
    warnings = []
    if len(names) < 5:
        warnings.append(
            f"small number of {cluster_key.__name__} clusters ({len(names)}); "
            "cluster-bootstrap intervals are unstable")
    if len(names) < 2:
        warnings.append(f"only one {cluster_key.__name__} cluster; interval unavailable")
    observed = _weighted_accuracy(records, policy)
    baseline = _weighted_accuracy(records, "baseline")
    delta = observed - baseline if observed is not None and baseline is not None else None
    result = {
        "clusters": len(names), "replicates": replicates, "seed": seed,
        "confidence_level": level, "warnings": warnings,
        "accuracy": observed, "baseline_accuracy": baseline,
        "delta_accuracy": delta, "delta_accuracy_ci": None,
        "accuracy_ci": None,
    }
    if len(names) < 2:
        return result
    rng = random.Random(seed)
    deltas, accuracies = [], []
    for _ in range(replicates):
        sampled = []
        for _ in names:
            sampled.extend(clusters[names[rng.randrange(len(names))]])
        arm_accuracy = _weighted_accuracy(sampled, policy)
        base_accuracy = _weighted_accuracy(sampled, "baseline")
        if arm_accuracy is not None and base_accuracy is not None:
            deltas.append(arm_accuracy - base_accuracy)
            accuracies.append(arm_accuracy)
    if deltas:
        tail = (1 - level) / 2
        result["delta_accuracy_ci"] = [_quantile(deltas, tail),
                                       _quantile(deltas, 1 - tail)]
        result["accuracy_ci"] = [_quantile(accuracies, tail),
                                 _quantile(accuracies, 1 - tail)]
    return result


def _bootstrap(records, config):
    result = {}
    for policy in POLICIES:
        book = _cluster_bootstrap(records, policy,
                                  lambda case: case.get("book") or "unknown", config)
        lemma = _cluster_bootstrap(records, policy,
                                   lambda case: case.get("lemma") or "unknown", config)
        result[policy] = {"book": book, "lemma": lemma}
    # Concise aliases expose the preregistered top-score arm while retaining
    # every policy's paired result.  ``by_book``/``by_lemma`` are aliases for
    # the same structure, not independent tests.
    book_alias = dict(result["top"]["book"])
    lemma_alias = dict(result["top"]["lemma"])
    for policy in POLICIES:
        book_alias[policy] = result[policy]["book"]
        lemma_alias[policy] = result[policy]["lemma"]
    result["book"] = book_alias
    result["lemma"] = lemma_alias
    result["by_book"] = book_alias
    result["by_lemma"] = lemma_alias
    result["clusters"] = {
        "book": {
            str(book): {"cases": len(rows),
                       "weight": sum(row["weight"] for row in rows)}
            for book, rows in sorted(
                _cluster_members(records, lambda case: case.get("book") or "unknown").items(),
                key=lambda item: str(item[0]))
        },
        "lemma": {
            str(lemma): {"cases": len(rows),
                        "weight": sum(row["weight"] for row in rows)}
            for lemma, rows in sorted(
                _cluster_members(records, lambda case: case.get("lemma") or "unknown").items(),
                key=lambda item: str(item[0]))
        },
    }
    return result


def _cluster_members(records, key):
    grouped = collections.defaultdict(list)
    for record in records:
        grouped[key(record["case"])].append(record)
    return grouped


def _cohort(records, config, include_bootstrap=True, status_counts=None):
    combined = _combined_metrics(records)
    status_counts = status_counts or collections.Counter()
    result = {
        "denominator": combined["denominator"],
        "weighted_denominator": combined["weighted_denominator"],
        "common_case_ids": [record["case"]["case_id"] for record in records],
        "all_rejected": sum(record["all_rejected"] for record in records),
        "missing_sense": status_counts.get("missing_sense", 0),
        "ambiguous": (status_counts.get("ambiguous", 0)
                      + status_counts.get("ambiguity", 0)),
        "case_statuses": dict(sorted(status_counts.items())),
        "baseline": combined["baseline"],
        "confidence": combined["confidence"],
        "top": combined["top"],
        "by_book": _group_records(records, lambda case: case.get("book") or "unknown"),
        "by_lemma": _group_records(records, lambda case: case.get("lemma") or "unknown"),
    }
    if include_bootstrap:
        result["bootstrap"] = _bootstrap(records, config)
    return result


def _point_settings(point):
    # Canonical preregistration: thresholds live in one nested mapping.
    # Reject duplicate top-level copies rather than silently preferring one.
    thresholds = point.get("thresholds")
    if thresholds is None:
        thresholds = {}
    if not isinstance(thresholds, dict):
        raise ValueError("Risk-coverage point thresholds must be a mapping")
    if set(thresholds) - {"min_score", "min_margin"}:
        raise ValueError("Risk-coverage points may vary only min_score and min_margin")
    allowed = {"name", "policy", "thresholds", "description", "method"}
    duplicates = set(point) - allowed
    if duplicates:
        raise ValueError(
            "Risk-coverage point has non-canonical threshold fields: "
            + ", ".join(sorted(duplicates)))
    return dict(thresholds)


def _point_thresholds(point):
    return _point_settings(point)


def _artifact_thresholds(config):
    """Normalize the scorer's nested ``config.thresholds`` for comparison."""
    if not isinstance(config, dict):
        return {}
    nested = config.get("thresholds")
    if nested is not None and not isinstance(nested, dict):
        raise ValueError("Prediction artifact thresholds must be a mapping")
    result = dict(nested or {})
    for key in ("min_score", "min_margin", "abstain", "max_scored_per_page",
                "max_hint_bytes"):
        if key in config:
            if key in result and result[key] != config[key]:
                raise ValueError("Prediction artifact has conflicting thresholds")
            result[key] = config[key]
    return result


def _artifact_point_id(wrapper):
    if not isinstance(wrapper, dict):
        return None
    point_id = wrapper.get("point_id")
    if point_id is not None and (
            not isinstance(point_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", point_id)):
        raise ValueError("Prediction artifact has an invalid point_id")
    return point_id


def _validate_point_artifact(wrapper, point, name, policy, method,
                             final_required):
    if not isinstance(wrapper, dict):
        raise ValueError(f"Risk-coverage point {name} artifact must be an object")
    if _artifact_point_id(wrapper) != name:
        raise ValueError(
            f"Risk-coverage point {name} artifact lacks its bound point_id")
    if wrapper.get("policy") not in (None, policy, policy.replace("top", "top_score")):
        raise ValueError(f"Risk-coverage point {name} policy mismatch")
    if method and wrapper.get("method") not in (None, method):
        raise ValueError(f"Risk-coverage point {name} uses a different scorer")
    expected_thresholds = _point_thresholds(point)
    config = wrapper.get("config") if isinstance(wrapper.get("config"), dict) else {}
    dispatched = _artifact_thresholds(config)
    actual_thresholds = {key: dispatched[key] for key in expected_thresholds
                         if key in dispatched}
    if expected_thresholds and actual_thresholds != expected_thresholds:
        raise ValueError(f"Risk-coverage point {name} thresholds were not dispatched")
    if final_required:
        if not wrapper.get("content_sha256"):
            raise ValueError(f"Risk-coverage point {name} is not freeze-bound")
        if not wrapper.get("_authenticated"):
            raise ValueError(
                f"Risk-coverage point {name} was not authenticated by the freeze")
    return True


def _named_point_predictions(point, config, name, policy, method, final_required):
    """Return verified dispatcher emissions for one preregistered point."""
    container = config.get("risk_coverage_predictions")
    if not isinstance(container, dict) or name not in container:
        return None
    payload = container[name]
    if final_required:
        bound = config.get("_verified_points") or {}
        if name not in bound:
            raise ValueError(
                f"Risk-coverage point {name} was not authenticated by the freeze")
        # Consume the wrapper authenticated by the freeze, never a freshly
        # parsed copy of the caller-supplied payload.
        payload = bound[name]
    wrappers = payload if isinstance(payload, list) else [payload]
    for wrapper in wrappers:
        if isinstance(wrapper, dict) and "results" in wrapper:
            _validate_point_artifact(wrapper, point, name, policy, method,
                                     final_required)
    rows, _, _ = _normalise_predictions(
        payload, default_policy=policy, authenticated=final_required)
    if not rows:
        raise ValueError(f"Risk-coverage point {name} has no emissions")
    result = {}
    for row in rows:
        if row["policy"] != policy:
            raise ValueError(
                f"Risk-coverage point {name} contains {row['policy']} emissions")
        if method and row.get("method") not in (None, method):
            raise ValueError(
                f"Risk-coverage point {name} contains a different scorer")
        if final_required and not row.get("_authenticated"):
            raise ValueError(
                f"Risk-coverage point {name} contains unauthenticated emissions")
        keys = {row.get("_prediction_key"), row.get("occurrence_id"),
                row.get("candidate_id"), row.get("case_id"),
                row.get("review_id")}
        keys.discard(None)
        for key in keys:
            if key in result and result[key] is not row:
                raise ValueError(f"Duplicate point emission for {key}: {name}")
            result[key] = row
    return result


def _point_emission(record, policy, supplied, name):
    if policy == "baseline":
        return {"policy": policy, "gloss": record["baseline"],
                "fallback_reason": "baseline", "chosen": False, "replaced": False}
    if supplied is None:
        raise ValueError(
            f"Risk-coverage point {name} needs shared dispatcher emissions; "
            "the main arm cannot stand in for a configured point")
    row = None
    for key in (record["case"].get("occurrence_id"), record["case"].get("case_id"),
                record["case"].get("review_id"), _case_key(record["case"])):
        if key in supplied:
            row = supplied[key]
            break
    if row is None:
        raise ValueError(
            f"Risk-coverage point {name} lacks emission for {_case_key(record['case'])}")
    return _actual_decision(record["case"], row, policy,
                            {"baseline": record["baseline"]})


def _risk_coverage(records, config, method=None, final_required=False):
    points = config.get("risk_coverage_points") or []
    if isinstance(points, dict):
        points = [dict(value, name=name) if isinstance(value, dict)
                  else {"name": name, "policy": value}
                  for name, value in points.items()]
    result = []
    for index, point in enumerate(points):
        if not isinstance(point, dict):
            raise ValueError("Risk–coverage point must be a mapping")
        name = point.get("name") or f"point-{index + 1}"
        policy = _policy(point.get("policy", "confidence"))
        metrics = _empty_metrics()
        supplied = (_named_point_predictions(point, config, name, policy, method, final_required)
                    if records and policy != "baseline" else None)
        for record in records:
            decision = _point_emission(record, policy, supplied, name)
            if decision["gloss"] not in record["by_text"]:
                raise ValueError(
                    f"Risk–coverage point {name} emitted an unreviewed gloss: "
                    f"{_case_key(record['case'])}")
            _accumulate(metrics, record, decision, record["weight"])
        finished = _finish_metrics(metrics)
        thresholds = _point_settings(point)
        result.append({
            "name": name, "policy": policy, "thresholds": thresholds,
            "denominator": finished["denominator"],
            "weighted_denominator": finished["weighted_denominator"],
            "correct": finished["correct"], "accuracy": finished["accuracy"],
            "weighted_accuracy": finished["weighted_accuracy"],
            "coverage": finished["coverage"], "chosen": finished["chosen"],
            "replaced": finished["replaced"],
            "replacement_precision": finished["replacement_precision"],
            "replacement_risk": finished["replacement_risk"],
            "risk": finished["replacement_risk"],
            "wrong_to_right": finished["wrong_to_right"],
            "right_to_wrong": finished["right_to_wrong"],
            "wrong_to_wrong": finished["wrong_to_wrong"],
            "fallback_reasons": finished["fallback_reasons"],
            "emitted_glosses": finished["emitted_glosses"],
            "selected_point": None,
        })
    return result


def _case_accounting(records, excluded, total_cases, targeted_count,
                     status_counts=None, drawn=None, missing_predictions=None,
                     unreviewed=None):
    reasons = collections.Counter(item["reason"] for item in excluded)
    status_counts = status_counts or collections.Counter()
    missing = collections.Counter(missing_predictions or {})
    unreviewed = collections.Counter(unreviewed or {})
    drawn = drawn or {}
    return {
        "total_cases": total_cases,
        "targeted_qa_cases": targeted_count,
        "drawn": dict(drawn),
        "denominator": len(records),
        "common_case_ids": [record["case"].get("occurrence_id")
                            or record["case"].get("case_id") for record in records],
        "excluded": len(excluded),
        "jointly_excluded": len(excluded),
        "exclusion_reasons": dict(sorted(reasons.items())),
        "missing_output": reasons.get("missing_output", 0),
        "omitted_verdict": reasons.get("omitted_verdict", 0),
        "unjudgeable_gloss": reasons.get("unjudgeable_gloss", 0),
        "unresolved_qa": reasons.get("unresolved_qa", 0),
        "missing_prediction": reasons.get("missing_prediction", 0),
        "unreviewed_emission": reasons.get("unreviewed_emission", 0),
        "missing_predictions": dict(sorted(missing.items())),
        "unreviewed_emissions": dict(sorted(unreviewed.items())),
        "all_rejected": sum(record["all_rejected"] for record in records),
        "missing_sense": status_counts.get("missing_sense", 0),
        "ambiguous": status_counts.get("ambiguous", 0) + status_counts.get("ambiguity", 0),
        "missing_context": status_counts.get("missing_context", 0),
        "teacher_failure": status_counts.get("teacher_failure", 0),
        "case_statuses": dict(sorted(status_counts.items())),
    }


def _drawn_summary(case_rows, predicate):
    selected = [case for case in case_rows if predicate(case)]
    return {
        "cases": len(selected),
        "weight": sum(_weight(case) for case in selected),
        "case_ids": [case.get("occurrence_id") or case.get("case_id")
                     for case in selected],
    }


def _operational_coverage(records, case_rows, excluded, label, predictions_by_policy):
    """Report operational outcomes over the drawn cohort, not only accuracy."""
    drawn = _drawn_summary(case_rows, lambda case: True)
    judgeable_ids = {record["case"].get("occurrence_id") or record["case"].get("case_id")
                     for record in records}
    fallback_reasons = {policy: collections.Counter() for policy in POLICIES}
    arm_outcomes = {policy: collections.Counter() for policy in POLICIES}
    for case in case_rows:
        key = _case_key(case)
        baseline = _baseline_text(case, _presented_glosses(case, _private_for(case)),
                                  _private_for(case))
        for policy in POLICIES:
            prediction = predictions_by_policy[policy].get(key)
            if prediction is None:
                arm_outcomes[policy]["missing_emission"] += 1
                continue
            reason = prediction.get("fallback_reason") or "unspecified"
            if prediction.get("gloss") == baseline:
                arm_outcomes[policy]["baseline_or_same_gloss"] += 1
            else:
                arm_outcomes[policy]["replacement"] += 1
            if reason not in (None, "", "same_gloss", "baseline"):
                fallback_reasons[policy][reason] += 1
                arm_outcomes[policy]["fallback"] += 1
    return {
        "population": label,
        "drawn": drawn,
        "judgeable": {
            "cases": len(records),
            "weight": sum(record["weight"] for record in records),
            "case_ids": [record["case"].get("occurrence_id")
                         or record["case"].get("case_id") for record in records],
        },
        "excluded": {
            "cases": len(excluded),
            "weight": sum(_weight(record["case"]) for record in excluded
                          if isinstance(record, dict) and "case" in record),
            "reasons": dict(sorted(collections.Counter(
                item["reason"] for item in excluded).items())),
        },
        "coverage_rate": _ratio(len(records), drawn["cases"]),
        "arm_outcomes": {policy: dict(sorted(counts.items()))
                         for policy, counts in arm_outcomes.items()},
        "fallback_reasons": {policy: dict(sorted(counts.items()))
                             for policy, counts in fallback_reasons.items()},
        "judgeable_ids": sorted(judgeable_ids),
    }


def evaluation_universe(records):
    """Private-safe denominator evidence for downstream inventory coverage.

    Contains identifiers, lemmas and alias fields only; no book text, context,
    verdicts, or glosses.  Inventory v2 can resolve aliases against its pinned
    inventory and count distinct evaluated lemmas from exactly the paired
    judgeable denominator.
    """
    entries = []
    for record in records:
        case = record["case"]
        source = (case.get("_block_private") or {}).get("source_case") or {}
        if not isinstance(source, dict):
            source = {}
        prediction = record["predictions"].get("top") or {}
        # The authenticated scorer row is the only source of candidate
        # identity.  Missing/None means no lookup (for example overflow),
        # never a license to infer coverage from the frame or baseline.
        candidate_lemma = prediction.get("candidate_lemma")
        entry = {
            "case_id": case.get("case_id"),
            "occurrence_id": case.get("occurrence_id") or source.get("occurrence_id")
                             or source.get("candidate_id") or case.get("case_id"),
            "review_id": case.get("review_id"),
            "lemma": case.get("lemma") or source.get("lemma"),
            "book": case.get("book") or source.get("book"),
            "candidate_lemma": candidate_lemma,
            "surface": case.get("surface") or source.get("surface"),
            "aliases": case.get("aliases") or source.get("aliases"),
            "lemma_alias": case.get("lemma_alias") or source.get("lemma_alias"),
            "case_status": record.get("annotation", {}).get("case_status"),
            "stratum": _stratum(case),
            "weight": record["weight"],
        }
        entries.append(entry)
    return {
        "schema": "lexiread-wsd-evaluation-universe-v2",
        "denominator": len(entries),
        "cases": entries,
        "case_ids": [entry["occurrence_id"] for entry in entries],
        "lemmas": sorted({entry["lemma"] for entry in entries if entry["lemma"]}),
        "note": (
            "Same paired judgeable denominator as the reported accuracy. "
            "Resolve lemma aliases with the pinned v2 inventory; do not use "
            "inventory membership booleans supplied by a caller."
        ),
    }


def _route_point_rows(rows, config):
    """Keep tagged operating-point emissions out of the main paired arms."""
    main = []
    tagged = {}
    for row in rows:
        name = row.get("_point_name")
        if name:
            tagged.setdefault(name, []).append(row)
        else:
            main.append(row)
    if tagged:
        points = config.setdefault("risk_coverage_predictions", {})
        for name, payload in tagged.items():
            if name in points:
                existing, _, _ = _normalise_predictions(
                    points[name],
                    default_policy=payload[0].get("policy"))
                if {_row_signature(row) for row in existing} != {
                        _row_signature(row) for row in payload}:
                    raise ValueError(
                        f"Conflicting risk-coverage emissions for {name}")
            else:
                points[name] = payload
    return main


def _report_provenance(case_rows, auth):
    receipt = auth["receipt"] if auth else {}
    phases = set()
    for case in case_rows:
        value = case.get("phase")
        if isinstance(value, str) and value.startswith("phase"):
            suffix = value[5:]
            if suffix.isdigit():
                value = int(suffix)
        if value is not None:
            phases.add(value)
    splits = {_split_name(case.get("split") or case.get("_split")
                          or case.get("_envelope_split"))
              for case in case_rows}
    splits.discard(None)
    if len(phases) > 1:
        raise ValueError("Paired evaluation cannot mix phases")
    if len(splits) > 1:
        raise ValueError("Paired evaluation cannot mix splits")
    receipt_phase = receipt.get("phase")
    if isinstance(receipt_phase, str):
        receipt_phase_number = {"phase1": 1, "phase2": 2}.get(receipt_phase)
    else:
        receipt_phase_number = receipt_phase
    if receipt_phase_number is not None and phases and receipt_phase_number not in phases:
        raise ValueError("Paired evaluation cases do not match the frozen phase")
    phase_number = receipt_phase_number if receipt_phase_number is not None \
        else (next(iter(phases)) if phases else None)
    if phase_number not in (None, 1, 2):
        raise ValueError("Invalid study phase")
    receipt_split = _split_name(receipt.get("split"))
    split = receipt_split or (next(iter(splits)) if splits else None)
    if receipt_split and splits and receipt_split not in splits:
        raise ValueError("Paired evaluation cases do not match the frozen split")
    inventory_ids = set()
    for wrapper in (auth or {}).get("bound", {}).values():
        if wrapper.get("inventory_id"):
            inventory_ids.add(wrapper["inventory_id"])
    inventory = receipt.get("inventory")
    bundle = receipt.get("inventory_bundle")
    inventory_id = bundle.get("inventory_id") if isinstance(bundle, dict) else None
    if inventory_id is None and isinstance(inventory, dict):
        inventory_id = inventory.get("inventory_id") or inventory.get("id")
    inventory_id = inventory_id or (next(iter(inventory_ids)) if len(inventory_ids) == 1 else None)
    if len(inventory_ids) > 1:
        raise ValueError("Paired evaluation cannot mix inventory identities")
    return {"phase": phase_number, "split": split, "inventory_id": inventory_id}


def evaluate_paired(cases, predictions, frozen_config, *,
                    source_observation=None):
    """Evaluate actual baseline, confidence/default, and top-score emissions.

    ``cases`` may be evaluator-ready annotation cases, an annotation block
    (with an optional validated batch), or a list of blocks.  Every emitted
    gloss is judged by exact presented text.  Judgeable preregistered cases
    must have complete emissions for all three arms: a missing arm fails the
    run rather than shrinking the common denominator.
    """
    config = dict(frozen_config or {})
    guard_tuning_metadata(cases, config)
    case_rows = _expand_cases(cases)
    _verify_shared_presentations(case_rows)
    for row in case_rows:
        if not row.get("case_id") and row.get("occurrence_id"):
            row["case_id"] = row["occurrence_id"]
    keys = [_case_key(case) for case in case_rows]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate occurrence/case_id in evaluation input")
    case_by_key = {}
    for case, key in zip(case_rows, keys):
        case_by_key[key] = case
        for alias in _case_aliases(case):
            case_by_key.setdefault(alias, case)
    rows, wrappers, sources = _normalise_predictions(predictions)
    final_present = any(_final_case(case) for case in case_rows) or _split_name(
        config.get("split") or config.get("partition")) in FINAL_SPLITS
    needs_guard = (final_present or _receipt_material_present(config, rows, wrappers)
                   or _tuning(config) and config.get("require_freeze_receipt"))
    auth = None
    if needs_guard:
        auth = _verify_predictions(predictions, config, cases,
                                   final_required=final_present,
                                   source_observation=source_observation)
        rows = _route_point_rows(auth["rows"], config)
        if auth.get("points"):
            config["_verified_points"] = auth["points"]
        if auth["final_required"]:
            final_present = True
    else:
        rows = _route_point_rows(rows, config)
    methods = {row.get("method") for row in rows if row.get("method")}
    if len(methods) > 1:
        raise ValueError("Paired comparison requires one scorer: " + ", ".join(sorted(methods)))
    method = next(iter(methods), None)
    if method:
        methods.update(set(auth["methods"]) if auth else set())
    predictions_by_policy = {policy: {} for policy in POLICIES}
    for row in rows:
        key = row["_prediction_key"]
        if key not in case_by_key:
            raise ValueError(f"Prediction outside evaluation cases: {key}")
        case = case_by_key[key]
        canonical = _case_key(case)
        policy = row["policy"]
        if canonical in predictions_by_policy[policy]:
            raise ValueError(f"Duplicate {policy} prediction: {canonical}")
        predictions_by_policy[policy][canonical] = row

    # Determine judgeability first.  Once a case is judgeable, all three arms
    # must emit; missing arms make the whole comparison incomplete.
    judgeable_cases = []
    primary_excluded, targeted_excluded = [], []
    primary_statuses = collections.Counter()
    targeted_statuses = collections.Counter()
    stratum_statuses = collections.defaultdict(collections.Counter)
    targeted_count = 0
    missing_predictions = collections.Counter()
    unreviewed = collections.Counter()
    for case in case_rows:
        targeted = _targeted_qa(case)
        status = _status_of(case)
        if targeted:
            targeted_count += 1
            if status:
                targeted_statuses[status] += 1
        else:
            if status:
                primary_statuses[status] += 1
                stratum_statuses[_stratum(case)][status] += 1
        annotation = _prepare_annotation(case)
        if not annotation["judgeable"]:
            item = {"case_id": case.get("occurrence_id") or case.get("case_id"),
                    "reason": annotation["reason"], "case": case}
            (targeted_excluded if targeted else primary_excluded).append(item)
            continue
        judgeable_cases.append((case, annotation, targeted))

    for case, _annotation, _targeted in judgeable_cases:
        key = _case_key(case)
        missing = [policy for policy in POLICIES
                   if key not in predictions_by_policy[policy]]
        if missing:
            for policy in missing:
                missing_predictions[policy] += 1
            raise ValueError(
                f"Incomplete paired emissions for judgeable case {key}: "
                + ", ".join(missing))

    primary_records, targeted_records = [], []
    for case, annotation, targeted in judgeable_cases:
        key = _case_key(case)
        decisions = {}
        unreviewed_policies = []
        for policy in POLICIES:
            prediction = predictions_by_policy[policy][key]
            # Validate invariants before verdict lookup so a malformed
            # replacement cannot hide as an unreviewed-gloss exclusion.
            decision = _actual_decision(case, prediction, policy, annotation)
            if prediction["gloss"] not in annotation["by_text"]:
                unreviewed_policies.append(policy)
                continue
            decisions[policy] = decision
        if unreviewed_policies:
            for policy in unreviewed_policies:
                unreviewed[policy] += 1
            item = {"case_id": case.get("occurrence_id") or case.get("case_id"),
                    "reason": "unreviewed_emission", "case": case,
                    "unreviewed_policies": unreviewed_policies}
            (targeted_excluded if targeted else primary_excluded).append(item)
            continue
        record = {
            "case": case, "weight": _weight(case),
            "baseline": annotation["baseline"],
            "baseline_correct": annotation["baseline_correct"],
            "by_text": annotation["by_text"],
            "all_rejected": annotation["all_rejected"],
            "missing_sense": annotation["missing_sense"],
            "ambiguous": annotation["ambiguous"],
            "annotation": {"case_status": annotation.get("case_status"),
                          "all_rejected": annotation["all_rejected"]},
            "method": method,
            "decisions": decisions,
            "predictions": {policy: predictions_by_policy[policy][key]
                            for policy in POLICIES},
        }
        (targeted_records if targeted else primary_records).append(record)

    overall = _cohort(primary_records, config)
    accounting = _case_accounting(
        primary_records, primary_excluded, len(case_rows) - targeted_count,
        targeted_count, primary_statuses,
        drawn=_drawn_summary(case_rows, lambda case: not _targeted_qa(case)),
        missing_predictions=missing_predictions, unreviewed=unreviewed)
    overall["case_accounting"] = accounting
    for key in ("all_rejected", "missing_sense", "ambiguous", "denominator",
                "weighted_denominator", "common_case_ids"):
        if key in accounting:
            overall[key] = accounting[key]
    overall["weighted_denominator"] = sum(record["weight"] for record in primary_records)
    overall["targeted_qa_excluded"] = targeted_count
    overall["coverage"] = _operational_coverage(
        primary_records, [case for case in case_rows if not _targeted_qa(case)],
        primary_excluded, "all_non_targeted", predictions_by_policy)

    def cohort_for(name):
        selected = [record for record in primary_records
                    if _stratum(record["case"]) == name]
        result = _cohort(selected, config, status_counts=stratum_statuses.get(name))
        excluded = [item for item in primary_excluded
                    if _stratum(item["case"]) == name]
        result["coverage"] = _operational_coverage(
            selected, [case for case in case_rows
                       if not _targeted_qa(case) and _stratum(case) == name],
            excluded, name, predictions_by_policy)
        result["evaluation_universe"] = evaluation_universe(selected)
        result["risk_coverage"] = _risk_coverage(
            selected, config, method=method, final_required=final_present)
        result["risk_coverage_points"] = result["risk_coverage"]
        return result

    representative = cohort_for("representative")
    challenge = cohort_for("challenge")
    other = [record for record in primary_records
             if _stratum(record["case"]) not in {"representative", "challenge"}]
    targeted = _cohort(targeted_records, config, include_bootstrap=False,
                       status_counts=targeted_statuses)
    targeted["case_accounting"] = _case_accounting(
        targeted_records, targeted_excluded, targeted_count, targeted_count,
        targeted_statuses)
    targeted["coverage"] = _operational_coverage(
        targeted_records, [case for case in case_rows if _targeted_qa(case)],
        targeted_excluded, "targeted_qa", predictions_by_policy)
    targeted["evaluation_universe"] = evaluation_universe(targeted_records)
    targeted["risk_coverage"] = _risk_coverage(
        targeted_records, config, method=method, final_required=final_present)
    targeted["risk_coverage_points"] = targeted["risk_coverage"]

    provenance = _report_provenance(case_rows, auth)
    report = {
        "schema": "lexiread-wsd-paired-evaluation-v2",
        "policies": list(POLICIES),
        **provenance,
        "common_case_ids": overall["common_case_ids"],
        "case_accounting": accounting,
        "overall": overall,
        "baseline": overall["baseline"],
        "confidence": overall["confidence"],
        "top": overall["top"],
        "by_book": overall["by_book"],
        "by_lemma": overall["by_lemma"],
        "representative": representative,
        "challenge": challenge,
        "targeted_qa": targeted,
        "coverage": overall["coverage"],
        "evaluation_universe": evaluation_universe(primary_records),
        "risk_coverage": _risk_coverage(
            primary_records, config, method=method, final_required=final_present),
        "bootstrap": overall["bootstrap"],
        "small_cluster_warnings": (
            list(overall["bootstrap"]["book"].get("warnings", []))
            + list(overall["bootstrap"]["lemma"].get("warnings", []))),
        "thresholds_selected_on_final": False,
        "risk_coverage_note": (
            "Preregistered operating points only; descriptive on final. "
            "Every point is evaluated from shared dispatcher emissions, "
            "including fit and page-cap fallbacks; no threshold is selected "
            "from final outcomes."),
        "targeted_qa_note": (
            "Targeted-only QA is reported separately and excluded from "
            "representative/challenge prevalence. Random/targeted overlap "
            "remains in the random prevalence sample."),
    }
    report["risk_coverage_points"] = report["risk_coverage"]
    if other:
        other_statuses = collections.Counter()
        for name, counts in stratum_statuses.items():
            if name not in {"representative", "challenge"}:
                other_statuses.update(counts)
        other_excluded = [item for item in primary_excluded
                         if _stratum(item["case"]) not in {"representative", "challenge"}]
        report["other_strata"] = _cohort(other, config, status_counts=other_statuses)
        report["other_strata"]["coverage"] = _operational_coverage(
            other, [case for case in case_rows
                    if not _targeted_qa(case)
                    and _stratum(case) not in {"representative", "challenge"}],
            other_excluded, "other", predictions_by_policy)
        report["other_strata"]["evaluation_universe"] = evaluation_universe(other)
        report["other_strata"]["risk_coverage"] = _risk_coverage(
            other, config, method=method, final_required=final_present)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["evaluate"])
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--cases-sha256",
                        help="independent raw SHA-256 of the final cases file")
    parser.add_argument("--predictions", type=Path, action="append", required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--config-sha256",
                        help="independent raw SHA-256 of the final config file")
    parser.add_argument("--source-identity", type=Path,
                        help="source_identity manifest for final verification")
    parser.add_argument("--source-observation", type=Path,
                        help="JSON kwargs for identity_v2.source_identity")
    parser.add_argument("--freeze-receipt", type=Path,
                        help="custodian freeze receipt JSON")
    parser.add_argument("--trusted-receipt-sha256",
                        help="independently pinned receipt digest")
    parser.add_argument("--phase1-final-index", type=Path,
                        help="phase-1 final capture index JSON")
    parser.add_argument("--phase1-final-index-sha256",
                        help="independent phase-1 final index digest")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(f"Refusing to overwrite evaluation: {args.out}")

    # Parse exactly the bytes whose digest is subsequently authenticated.
    config_bytes, config_digest = _raw_file_bytes(args.config, None, "config")
    config = json.loads(config_bytes.decode("utf-8"))
    if not isinstance(config, dict):
        raise ValueError("Evaluation config must be a mapping")
    cases_pin, config_pin = _final_raw_pins(args)
    final_run = _final_run_requested(config, args)
    config = _apply_final_transport_args(config, args)
    if final_run:
        if config.get("source_identity") is None:
            raise ValueError(
                "Final evaluation requires --source-identity with the "
                "receipt-bound source manifest")
        _authorise_final_raw_bytes(config, args.config, config_digest, "config", config_pin)
        cases, cases_digest = _load_final_raw_json(
            config, args.cases, "cases", cases_pin)
    else:
        authorise_tuning_input(config, args.cases)
        cases = json.loads(args.cases.read_text(encoding="utf-8"))
        cases_digest = file_sha256(args.cases)

    # Paths, not parsed mappings, are passed to the evaluator so raw-pinned
    # prediction artifacts are verified from the exact bytes on disk.
    predictions = list(args.predictions)
    report = evaluate_paired(cases, predictions, config,
                             source_observation=config.get("source_observation"))
    report["input_sha256"] = {
        "cases": cases_digest,
        "predictions": {str(path): file_sha256(path) for path in args.predictions},
        "config": config_digest,
    }
    write_json(args.out, report)
    print(f"WSD PAIRED denominator={report['overall']['denominator']} "
          f"representative={report['representative']['denominator']} "
          f"challenge={report['challenge']['denominator']}")


if __name__ == "__main__":
    main()