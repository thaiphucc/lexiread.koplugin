#!/usr/bin/env python3
"""Pure offline, prediction-blind multi-gloss teacher and QA records.

Blind views contain only an allowlisted public projection: opaque review IDs,
marked context, lemma, case status and anonymized glosses.  Custodian-only
material (source frame, occurrence mapping, ID key, block hash) never appears
in a teacher/reviewer view.

Real inventory use is an explicit file-backed path:
``make_review_block_from_bundle(frame, runtime_path, metadata_path, seed)``
calls ``inventory_v2.validate_inventory_bundle(..., with_evidence=True)`` and
binds the verified runtime/metadata hashes.  Synthetic unit tests must pass
``make_review_block(..., synthetic=True)``.  There is no implicit synthetic
fallback based on missing metadata.

Input frame contract (Task 4 aliases in parentheses)::

    {
      "seed": optional study seed,
      "cases" ("records", "occurrences"): [{
        "candidate_id" ("occurrence_id", "case_id", "id"): stable occurrence ID,
        "lemma": inventory key,
        "surface": exact lookup key; "display_surface" is the display form,
        "context" ("sentence", "target_sentence"): raw excerpt or marked text,
        "target_byte": 1-based UTF-8 byte offset of the displayed target,
        "status" ("case_status"): pre-teacher frame status,
        "context_status": optional context-availability override,
        "baseline_gloss" ("default_gloss"): exact default-policy gloss,
        "baseline_judgeable" ("default_judgeable"): bool, default true,
        "baseline_sense_id" ("default_sense_id"): optional stable identity,
        "stratum": optional QA probability stratum
      }]
    }

Task 4 statuses ``ready``, ``missing_inventory``,
``missing_context_and_inventory``, ``invalid_target_byte`` and
``missing_target_byte`` are accepted.  ``missing_inventory`` maps to
``missing_sense`` only when a default gloss remains judgeable; a missing
default is ``not_evaluable``, never a rejection.

Inventory is ``{"entries": {lemma: [{"id", "gloss", "display_gloss"?,
"judgeable"?}]}, "aliases": {alias: canonical}}`` or the bare entries
mapping/list for synthetic one-lemma fixtures.  Aliases are exact-string
runtime lookup entries and never create senses.

Case status is separate from the per-gloss verdict:

* ``clear`` (accepted alias: ``evaluable``) and ``missing_sense`` require one
  explicit verdict per presented gloss.  ``missing_sense`` only means no
  candidate sense survived; an acceptable default keeps the case judgeable.
* ``ambiguous`` also requires a complete verdict set.  It is a case status,
  not a reason to omit verdicts.
* ``missing_context``/``not_evaluable`` require every presented gloss to be
  explicitly ``unjudgeable``; they are never explicit rejections.
* a missing teacher output is absent (or an explicit ``teacher_failure``)
  and is never turned into an all-rejected label.  ``evaluable`` is accepted
  on input and canonicalized to the evaluator's ``clear`` status on output.

Response contract::

    {"case_id": opaque review ID, "case_status": one of CASE_STATUSES,
     "verdicts": {gloss_id: "accept"|"reject"|"unjudgeable"},
     "reason": non-empty string,
     "provenance": {...}}

AI provenance requires reviewer_id, reviewer_type="AI", actual provider,
model, model_version, prompt_version, prompt_sha256, input_sha256,
presentation_sha256, blind_to_predictions=True and independent=True.
Human provenance may omit provider/model fields (or set them to null) but
must remain input/presentation-bound.  These are caller-supplied metadata;
this module does not verify provider identity, fresh sessions, or rights.
Real AI labeling remains blocked until those external gates are verified.

``make_qa_plan(frame, seed, probabilities)`` freezes the full-frame draw.
A deterministic self-hashed plan is not proof of *when* it was chosen:
``validate_qa_plan(block, plan, trusted_draw_sha256=...)`` must match an
independently recorded pre-outcome commitment before ``preselected=True``
is reported.  Without that commitment, QA output is an unverified sample and
cannot change final labels or cohorts.

``evaluation_bundle(block, responses, ...)`` is the evaluator handoff.  It
contains a ``block`` and ``validated_batch`` for the evaluator's block intake,
plus a convenience ``cases`` list.  Presentation is carried once per batch;
responses are bound to its digest.  ``evaluation_cases`` remains as a
lower-level list adapter for fixtures.
"""

import copy
import hashlib
import json
import math

SCHEMA = "lexiread-wsd-review-block-v2"
PRESENTATION_SCHEMA = "lexiread-wsd-review-presentation-v2"
PRESENTATION_HASH_POLICY = "sha256:canonical-json-utf8-sort-keys-separators-no-newline"
QA_PLAN_SCHEMA = "lexiread-wsd-qa-plan-v2"
VERDICTS = ("accept", "reject", "unjudgeable")
CASE_STATUSES = (
    "clear",
    "evaluable",
    "ambiguous",
    "missing_sense",
    "missing_context",
    "not_evaluable",
    "teacher_failure",
)
JUDGEABLE_STATUSES = frozenset({"clear", "evaluable", "ambiguous", "missing_sense"})
AI_PIN_FIELDS = ("provider", "model", "model_version", "prompt_version", "prompt_sha256")
_HEX = frozenset("0123456789abcdef")
_MISSING = object()

_STATUS_ALIASES = {
    "": "",
    "painted": "",
    "eligible": "",
    "selected": "",
    "ok": "",
    "ready": "",
    "clear": "clear",
    "judgeable": "clear",
    "evaluated": "clear",
    "evaluable": "clear",
    "missing_inventory": "missing_sense",
    "missing_context_and_inventory": "missing_context",
    "invalid_target_byte": "not_evaluable",
    "missing_target_byte": "not_evaluable",
    "ambiguous": "ambiguous",
    "unclear": "ambiguous",
    "missing_sense": "missing_sense",
    "missing_context": "missing_context",
    "no_context": "missing_context",
    "not_evaluable": "not_evaluable",
    "unjudgeable": "not_evaluable",
    "teacher_failure": "teacher_failure",
    "failed": "teacher_failure",
    "failure": "teacher_failure",
}


def _is_sha256(value):
    return isinstance(value, str) and len(value) == 64 and all(c in _HEX for c in value)


def _require_sha256(value, label):
    if not _is_sha256(value):
        raise ValueError(f"{label} must be a lowercase SHA-256 hex digest")
    return value


def _verify_inventory_bundle_files(runtime_path, metadata_path):
    """Verify a real runtime/metadata bundle and return metadata + evidence."""
    from tools.wsd.inventory_v2 import validate_inventory_bundle
    result = validate_inventory_bundle(runtime_path, metadata_path, with_evidence=True)
    if not isinstance(result, tuple) or len(result) != 2:
        raise ValueError("Inventory bundle validation did not return evidence")
    metadata, evidence = result
    if not isinstance(metadata, dict) or not isinstance(evidence, dict):
        raise ValueError("Inventory bundle validation returned invalid evidence")
    if metadata.get("schema") != "lexiread-lesk-runtime-v2":
        raise ValueError("Inventory metadata schema is not lexiread-lesk-runtime-v2")
    _validate_inventory_evidence(metadata, evidence)
    return metadata, evidence


def validate_inventory_bundle_gate(runtime_path, metadata_path, *, required=False):
    """Validate a real inventory runtime/metadata bundle before annotation.

    Real labeling must call this explicitly.  The returned mapping contains
    ``inventory`` and the verified ``evidence`` (completion marker with
    runtime_sha256, metadata_sha256 and inventory_id).  Synthetic callers may
    keep passing mappings directly; the gate is never inferred from file
    existence.
    """
    if not required:
        raise ValueError("Real inventory validation must be explicitly required")
    metadata, evidence = _verify_inventory_bundle_files(runtime_path, metadata_path)
    return {"inventory": metadata, "evidence": evidence}


def _validate_inventory_evidence(inventory, evidence):
    if not isinstance(inventory, dict) or not isinstance(evidence, dict):
        raise ValueError("Inventory bundle evidence is required")
    required = {"schema", "inventory_id", "runtime_sha256", "metadata_sha256"}
    missing = required - set(evidence)
    if missing:
        raise ValueError("Inventory bundle evidence missing: " + ", ".join(sorted(missing)))
    if evidence["schema"] != "lexiread-wsd-inventory-bundle-v2":
        raise ValueError("Inventory bundle evidence schema is not lexiread-wsd-inventory-bundle-v2")
    _require_sha256(evidence["runtime_sha256"], "Inventory runtime hash")
    _require_sha256(evidence["metadata_sha256"], "Inventory metadata hash")
    if not isinstance(evidence["inventory_id"], str) or not evidence["inventory_id"]:
        raise ValueError("Invalid inventory bundle identity")
    if inventory.get("inventory_id") != evidence["inventory_id"]:
        raise ValueError("Inventory bundle evidence identity mismatch")
    return True


def make_review_block_from_bundle(frame, runtime_path, metadata_path, seed):
    """Real-file entry point: verify the inventory bundle before annotation.

    This is the only public real-input constructor.  It verifies the runtime
    and metadata files on every call; callers cannot supply proof dicts or
    booleans.  Synthetic fixtures must use ``synthetic=True`` explicitly.
    """
    metadata, evidence = _verify_inventory_bundle_files(runtime_path, metadata_path)
    return _build_review_block(frame, metadata, seed,
                               inventory_evidence=evidence, real_inventory=True)


def _build_review_block(frame, inventory, seed, *, inventory_evidence=None,
                        real_inventory=False):
    """Private shared implementation; callers select real or synthetic."""
    _check_prediction_free(frame)
    _check_prediction_free(inventory, "inventory")
    if not isinstance(seed, str) or not seed:
        raise ValueError("Review seed must be a non-empty string")
    records = _frame_records(frame)
    frame_sha256 = input_sha256(frame)
    inventory_sha256 = input_sha256(inventory)
    if real_inventory:
        if not isinstance(inventory, dict):
            raise ValueError("Real inventory metadata must be an object")
        if inventory.get("schema") != "lexiread-lesk-runtime-v2":
            raise ValueError("Real inventory metadata schema is not lexiread-lesk-runtime-v2")
        if inventory_evidence is None:
            raise ValueError("Real inventory requires verified bundle evidence")
        _validate_inventory_evidence(inventory, inventory_evidence)
    elif inventory_evidence is not None:
        raise ValueError("Synthetic inventory must not carry bundle evidence")
    id_key = _custodian_id_key(seed, frame_sha256, inventory_sha256)
    public_nonce = _public_nonce(seed, frame_sha256, inventory_sha256)
    return _build_review_block_body(
        frame, inventory, seed, real_inventory=real_inventory,
        inventory_evidence=inventory_evidence, id_key=id_key,
        public_nonce=public_nonce)


def _canonical_bytes(value):
    """Canonical JSON for immutable hashes; mapping key order is irrelevant."""
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ValueError(f"Input is not canonical JSON data: {error}") from error


def input_sha256(value):
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _frame_records(frame):
    if not isinstance(frame, dict):
        raise ValueError("Frame must be an object")
    records = None
    for name in ("cases", "records", "occurrences"):
        if name in frame:
            if records is not None:
                raise ValueError("Frame has ambiguous record collections")
            records = frame[name]
    if records is None:
        raise ValueError("Frame is missing cases")
    if not isinstance(records, (list, tuple)):
        raise ValueError("Frame cases must be a sequence")
    return list(records)


def _field(record, *names, default=_MISSING):
    found = [name for name in names if name in record]
    if len(found) > 1:
        raise ValueError(f"Ambiguous fields {found} for {record.get('candidate_id', record.get('id'))}")
    if found:
        return record[found[0]]
    if default is not _MISSING:
        return default
    raise ValueError(f"Missing {names[0]} for {record.get('candidate_id', record.get('id'))}")


def _identifier(record):
    value = _field(record, "candidate_id", "occurrence_id", "case_id", "id")
    if not isinstance(value, str) or not value:
        raise ValueError("Frame case ID must be a non-empty string")
    return value


def _check_prediction_free(value, path="frame"):
    """Reject prediction/answer payloads at the blind boundary."""
    if isinstance(value, dict):
        for key, child in value.items():
            lowered = str(key).casefold()
            if ("prediction" in lowered or "predicted" in lowered
                    or "emitted_gloss" in lowered or "emitted_text" in lowered
                    or lowered in {"emitted", "emission", "teacher_verdicts", "teacher_answers",
                                   "reviewer_verdicts", "gold_gloss_id", "gold_sense_id"}):
                raise ValueError(f"Blind annotation input contains prediction field: {path}.{key}")
            _check_prediction_free(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _check_prediction_free(child, f"{path}[{index}]")


def _canonical_lemma(inventory, surface, lemma):
    """Mirror dispatch alias precedence and declared alias chains exactly.

    Matching is exact-string; no normalization/lowercasing.  A surface alias
    wins over the requested lemma, then explicitly declared aliases are
    followed with a seen-set.  Cycles stop at the current canonical value
    rather than raising, matching the runtime dispatcher.
    """
    aliases = inventory.get("aliases", {}) if isinstance(inventory, dict) else {}
    if aliases is None:
        aliases = {}
    if not isinstance(aliases, dict):
        raise ValueError("Inventory aliases must be an object")
    requested = lemma or surface
    canonical = requested
    first_alias = aliases.get(surface) or aliases.get(requested)
    if first_alias is not None:
        canonical = first_alias
        seen = {surface, requested, first_alias}
        while aliases.get(canonical) is not None and aliases[canonical] not in seen:
            canonical = aliases[canonical]
            seen.add(canonical)
    if not isinstance(canonical, str) or not canonical:
        raise ValueError(f"Invalid inventory alias for {surface}/{lemma}")
    return canonical


def _inventory_entries(inventory, lemma, surface=None):
    """Resolve runtime aliases to their canonical lexical headword."""
    if not isinstance(inventory, dict):
        raise ValueError("Inventory must be an object")
    canonical = _canonical_lemma(inventory, surface or lemma, lemma)
    if "entries" in inventory:
        entries = inventory["entries"]
        if isinstance(entries, (list, tuple)):
            return list(entries)
        if not isinstance(entries, dict):
            raise ValueError("Inventory entries must be an object or sequence")
        value = entries.get(canonical, [])
    else:
        entries = inventory
        if isinstance(entries, (list, tuple)):
            return list(entries)
        if not isinstance(entries, dict):
            raise ValueError("Inventory entries must be an object or sequence")
        value = entries[canonical] if canonical in entries else []
    if isinstance(value, dict) and "senses" in value:
        value = value["senses"]
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"Inventory senses for {lemma} must be a sequence")
    return list(value)


def _normalize_frame_status(value):
    normalized = str(value or "").strip().casefold().replace("-", "_")
    if normalized not in _STATUS_ALIASES:
        raise ValueError(f"Unrecognized pre-teacher case status {value!r}")
    return _STATUS_ALIASES[normalized]


def _case_status(record, context, baseline_gloss):
    """Pre-teacher case status; absence is never represented as rejection."""
    identifier = _identifier(record)
    status = _normalize_frame_status(_field(record, "case_status", "status", default=""))
    context_status = _field(record, "context_status", default=None)
    if context_status is not None:
        normalized = str(context_status).strip().casefold().replace("-", "_")
        if normalized in {"missing", "missing_context", "no_context", "failed"}:
            status = "missing_context"
        elif normalized in {"not_evaluable", "unjudgeable"}:
            status = "not_evaluable"
        elif normalized not in {"", "ok", "present", "evaluable", "clear"}:
            raise ValueError(f"Unrecognized context status {context_status!r}: {identifier}")
    context_missing = not isinstance(context, str) or not context.strip()
    baseline_missing = not isinstance(baseline_gloss, str) or not baseline_gloss.strip()
    if context_missing:
        if status in {"teacher_failure", "not_evaluable"}:
            return status
        return "missing_context"
    if baseline_missing:
        if status in {"ambiguous", "teacher_failure", "not_evaluable"}:
            return status
        return "not_evaluable"
    return status or "clear"


def _mark_target(context, surface, target_byte):
    """Return (marked_context, marked, valid) without guessing a target.

    ``target_byte`` is Task 4's 1-based UTF-8 byte offset into the captured
    display form.  Already-marked text is accepted only when it has exactly
    one target span and the input contract supplies no separate locator;
    otherwise a supplied offset is required.
    """
    if not isinstance(context, str) or not context:
        return context, False, True
    if target_byte is None:
        if "⟦" in context and "⟧" in context:
            if context.count("⟦") == 1 and context.count("⟧") == 1:
                # A single explicit marker is the locator.  More than one
                # possible target is ambiguous and must fail closed.
                start = context.index("⟦")
                end = context.index("⟧")
                marked_text = context[start + 1:end]
                if (start < end and marked_text
                        and "⟦" not in marked_text and "⟧" not in marked_text
                        and (not surface or marked_text.casefold() == surface.casefold())):
                    return context, True, True
            return context, False, False
        return context, False, not bool(surface)
    if isinstance(target_byte, bool) or not isinstance(target_byte, int) or target_byte < 1:
        return context, False, False
    # A supplied offset is authoritative.  Escape existing marker characters
    # so exactly one target span is visible.
    context = context.replace("⟦", "⟪").replace("⟧", "⟫")
    raw = context.encode("utf-8")
    surface_bytes = (surface or "").encode("utf-8")
    start = target_byte - 1
    if not surface_bytes or start + len(surface_bytes) > len(raw):
        return context, False, False
    if raw[start:start + len(surface_bytes)].lower() != surface_bytes.lower():
        return context, False, False
    marked = (raw[:start].decode("utf-8") + "⟦" + raw[start:start + len(surface_bytes)].decode("utf-8")
              + "⟧" + raw[start + len(surface_bytes):].decode("utf-8"))
    return marked, True, True


def _normalize_inventory_senses(inventory, lemma, surface=None):
    senses = []
    seen_ids = set()
    for position, raw in enumerate(_inventory_entries(inventory, lemma, surface), 1):
        if not isinstance(raw, dict):
            raise ValueError(f"Inventory sense for {lemma} must be an object")
        sense_id = _field(raw, "id", "sense_id", default=str(position))
        gloss = _field(raw, "gloss", "text", default=None)
        judgeable = _field(raw, "judgeable", "evaluable", default=True)
        if not isinstance(sense_id, str) or not sense_id:
            raise ValueError(f"Invalid candidate sense ID for {lemma}")
        if sense_id in seen_ids:
            raise ValueError(f"Duplicate candidate sense ID: {lemma}/{sense_id}")
        display_gloss = _field(raw, "display_gloss", "display", default=None)
        if display_gloss is None:
            display_gloss = gloss
        if gloss is None:
            gloss = display_gloss
        if not isinstance(gloss, str) or not gloss.strip():
            raise ValueError(f"Invalid candidate gloss for {lemma}/{sense_id}")
        if not isinstance(display_gloss, str) or not display_gloss.strip():
            raise ValueError(f"Invalid candidate display gloss for {lemma}/{sense_id}")
        if type(judgeable) is not bool:
            raise ValueError(f"Candidate judgeable flag must be boolean: {lemma}/{sense_id}")
        seen_ids.add(sense_id)
        senses.append({"sense_id": sense_id, "gloss": display_gloss,
                       "source_gloss": gloss, "judgeable": judgeable})
    return senses


def _seeded_order(values, seed, label):
    """Deterministic, process-independent seeded order (no random module)."""
    def priority(item):
        return hashlib.sha256(_canonical_bytes([seed, label, item])).digest()
    return sorted(values, key=lambda item: (priority(item), item))


def _custodian_id_key(seed, frame_sha256, inventory_sha256):
    """Custodian-only key for opaque IDs; never exported to blind views."""
    return hashlib.sha256(_canonical_bytes(
        ["lexiread-wsd-blind-id-key-v2", seed, frame_sha256, inventory_sha256])).hexdigest()


def _review_id(id_key, occurrence_id):
    digest = hashlib.sha256(_canonical_bytes(["blind-review-id-v2", id_key, occurrence_id])).hexdigest()
    return "R" + digest[:20]


def _public_nonce(seed, frame_sha256, inventory_sha256):
    """Public presentation nonce; does not reveal the ID key or seed."""
    return hashlib.sha256(_canonical_bytes(
        ["lexiread-wsd-public-presentation-v2", seed, frame_sha256, inventory_sha256])).hexdigest()


def _public_case(case):
    """Allowlisted blind projection; never copy arbitrary private fields."""
    return {
        "case_id": case["case_id"],
        "lemma": case["lemma"],
        "context": case["context"],
        "case_status": case["case_status"],
        "evaluable": bool(case["evaluable"]),
        "glosses": [{"gloss_id": gloss["gloss_id"], "text": gloss["text"]}
                    for gloss in case["glosses"]],
    }


def _presentation_payload(public_nonce, cases):
    # Derive the digest from exactly the projection exposed to reviewers.
    return {
        "schema": PRESENTATION_SCHEMA,
        "public_nonce": public_nonce,
        "cases": [_public_case(case) for case in cases],
    }


def _presentation_object(block):
    """One batch-level presentation; never copy it into every case."""
    return {
        "public_nonce": block["public_nonce"],
        "presentation_nonce": block["public_nonce"],
        "presentation_sha256": block["presentation_sha256"],
        "presentation_hash_policy": block["presentation_hash_policy"],
        "cases": [_public_case(case) for case in block["cases"]],
    }


def make_review_block(frame, inventory, seed, *, synthetic=False):
    """Build a synthetic blinded review block.

    Real inputs must use :func:`make_review_block_from_bundle`; this public
    function requires an explicit ``synthetic=True`` and rejects any attempt
    to smuggle real evidence through it.
    """
    if not synthetic:
        raise ValueError(
            "Real inventory must use make_review_block_from_bundle(runtime_path, metadata_path)")
    return _build_review_block(frame, inventory, seed, real_inventory=False)


def _build_review_block_body(frame, inventory, seed, *, real_inventory,
                            inventory_evidence, id_key, public_nonce):
    """Populate the block after input selection and identity binding."""
    records = _frame_records(frame)
    block = {
        "schema": SCHEMA,
        "seed": seed,
        "public_nonce": public_nonce,
        "frame_sha256": input_sha256(frame),
        "inventory_sha256": input_sha256(inventory),
        "input_sha256": input_sha256({
            "frame": frame,
            "inventory": inventory,
            "seed": seed,
            **({"inventory_evidence": inventory_evidence} if real_inventory else {}),
        }),
        "blind_to_predictions": True,
        "presentation_hash_policy": PRESENTATION_HASH_POLICY,
        "cases": [],
        "private": {
            "real_inventory": real_inventory,
            "inventory_id": inventory.get("inventory_id") if real_inventory else None,
            "inventory_runtime_sha256": inventory_evidence.get("runtime_sha256")
                                       if real_inventory else None,
            "inventory_metadata_sha256": inventory_evidence.get("metadata_sha256")
                                        if real_inventory else None,
            "inventory_bundle_evidence": copy.deepcopy(inventory_evidence)
                                        if real_inventory else None,
            "inventory_bundle_verified": bool(real_inventory),
            "inventory_bundle_file_verified": bool(real_inventory),
            "provider_identity_verified": False,
            "inventory_generation_source_sha256": inventory.get("generation_source_sha256")
                                                 if real_inventory else None,
            "inventory_normalizer_sha256": inventory.get("normalizer_sha256")
                                           if real_inventory else None,
            "gloss_key": {},
            "baseline_gloss_id": {},
            "case_status": {},
            "default_judgeable": {},
            "source_case": {},
            "canonical_lemma": {},
            "review_id_to_occurrence": {},
            "occurrence_to_review_id": {},
            "source_frame": copy.deepcopy(frame),
            "id_key": id_key,
        },
    }
    seen_cases = set()
    seen_review_ids = set()
    for original in records:
        if not isinstance(original, dict):
            raise ValueError("Frame case must be an object")
        identifier = _identifier(original)
        if identifier in seen_cases:
            raise ValueError(f"Duplicate frame case ID: {identifier}")
        seen_cases.add(identifier)
        review_id = _review_id(id_key, identifier)
        if review_id in seen_review_ids:
            raise ValueError(f"Opaque review ID collision: {review_id}")
        seen_review_ids.add(review_id)
        lemma = _field(original, "lemma")
        if not isinstance(lemma, str) or not lemma:
            raise ValueError(f"Frame case lemma must be non-empty: {identifier}")
        context = _field(original, "context", "sentence", "target_sentence", default="")
        if context is None:
            context = ""
        if not isinstance(context, str):
            raise ValueError(f"Frame context must be text: {identifier}")
        lookup_surface = _field(original, "surface", default="")
        display_surface = original.get("display_surface")
        if not isinstance(display_surface, str) or not display_surface:
            display_surface = lookup_surface
        target_byte = _field(original, "target_byte", default=None)
        context, _marked, target_valid = _mark_target(context, display_surface, target_byte)
        baseline_gloss = _field(original, "baseline_gloss", "default_gloss", default="")
        baseline_judgeable = _field(original, "baseline_judgeable", "default_judgeable", default=True)
        if type(baseline_judgeable) is not bool:
            raise ValueError(f"Baseline judgeable flag must be boolean: {identifier}")
        baseline_sense = _field(original, "baseline_sense_id", "default_sense_id", default="baseline")
        status = _case_status(original, context, baseline_gloss)
        if not target_valid and status in JUDGEABLE_STATUSES:
            status = "not_evaluable"
        candidates = _normalize_inventory_senses(
            inventory, lemma, surface=lookup_surface or lemma)
        if status == "clear" and not candidates:
            status = "missing_sense"
        units = {}
        if isinstance(baseline_gloss, str) and baseline_gloss.strip():
            units[baseline_gloss] = {"text": baseline_gloss, "sources": [
                {"role": "baseline", "sense_id": str(baseline_sense), "judgeable": baseline_judgeable}
            ], "judgeable": baseline_judgeable}
        for sense in candidates:
            if sense["gloss"] in units:
                unit = units[sense["gloss"]]
                unit["judgeable"] = unit["judgeable"] or sense["judgeable"]
            else:
                unit = units[sense["gloss"]] = {"text": sense["gloss"], "sources": [],
                                               "judgeable": sense["judgeable"]}
            unit["sources"].append({"role": "candidate", "sense_id": sense["sense_id"],
                                    "source_gloss": sense.get("source_gloss"),
                                    "judgeable": sense["judgeable"]})
        glosses = []
        key = {}
        baseline_id = None
        shuffled = _seeded_order(list(units), seed, f"{review_id}\0{lemma}")
        for number, text in enumerate(shuffled, 1):
            gloss_id = f"G{number}"
            unit = units[text]
            glosses.append({"gloss_id": gloss_id, "text": text})
            key[gloss_id] = {"text": text, "sources": copy.deepcopy(unit["sources"]),
                             "judgeable": unit["judgeable"]}
            if any(source["role"] == "baseline" for source in unit["sources"]):
                baseline_id = gloss_id
        block["cases"].append({
            "case_id": review_id,
            "lemma": lemma,
            "context": context,
            "case_status": status,
            "evaluable": status in JUDGEABLE_STATUSES,
            "glosses": glosses,
        })
        block["private"]["gloss_key"][review_id] = key
        block["private"]["baseline_gloss_id"][review_id] = baseline_id
        block["private"]["case_status"][review_id] = status
        block["private"]["default_judgeable"][review_id] = baseline_judgeable
        block["private"]["source_case"][review_id] = copy.deepcopy(original)
        block["private"]["canonical_lemma"][review_id] = _canonical_lemma(
            inventory, lookup_surface or lemma, lemma)
        block["private"]["review_id_to_occurrence"][review_id] = identifier
        block["private"]["occurrence_to_review_id"][identifier] = review_id
    block["presentation_sha256"] = input_sha256(_presentation_payload(public_nonce, block["cases"]))
    block["presentation_nonce"] = public_nonce
    block["public_cases"] = [_public_case(case) for case in block["cases"]]
    block["presentation_cases"] = copy.deepcopy(block["public_cases"])
    block["block_sha256"] = input_sha256({key: value for key, value in block.items()
                                          if key != "block_sha256"})
    return block


def _require_block(block):
    if not isinstance(block, dict) or block.get("schema") != SCHEMA:
        raise ValueError("Not a v2 review block")
    if block.get("blind_to_predictions") is not True:
        raise ValueError("Review block is not prediction-blind")
    if not isinstance(block.get("cases"), list) or not isinstance(block.get("private"), dict):
        raise ValueError("Review block is incomplete")
    expected_presentation = block.get("presentation_sha256")
    if not _is_sha256(expected_presentation):
        raise ValueError("Review presentation hash is missing or invalid")
    actual_presentation = input_sha256(_presentation_payload(block.get("public_nonce"), block["cases"]))
    if actual_presentation != expected_presentation:
        raise ValueError("Review presentation hash changed")
    expected = block.get("block_sha256")
    if not _is_sha256(expected):
        raise ValueError("Review block hash is missing or invalid")
    actual = input_sha256({key: value for key, value in block.items() if key != "block_sha256"})
    if actual != expected:
        raise ValueError("Review block content hash changed")


def teacher_view(block):
    """Return only the allowlisted public projection; no private material."""
    _require_block(block)
    return {
        "schema": "lexiread-wsd-teacher-view-v2",
        "public_nonce": block["public_nonce"],
        "presentation_nonce": block["public_nonce"],
        "input_sha256": block["input_sha256"],
        "presentation_sha256": block["presentation_sha256"],
        "presentation_hash_policy": block["presentation_hash_policy"],
        "blind_to_predictions": True,
        "cases": [_public_case(case) for case in block["cases"]],
    }


def reviewer_view(block):
    """Return the independent reviewer's blind view, identical in content."""
    return teacher_view(block)


def verify_block_inputs(block, frame, inventory):
    """Fail closed if the source frame or inventory content changed."""
    _require_block(block)
    if input_sha256(frame) != block["frame_sha256"]:
        raise ValueError("Review frame hash changed")
    if input_sha256(inventory) != block["inventory_sha256"]:
        raise ValueError("Review inventory hash changed")
    if input_sha256({"frame": frame, "inventory": inventory, "seed": block["seed"]}) \
            != block["input_sha256"]:
        raise ValueError("Review input hash changed")
    return True


def _case_index(block):
    _require_block(block)
    result = {}
    for case in block["cases"]:
        if case["case_id"] in result:
            raise ValueError(f"Duplicate block case: {case['case_id']}")
        result[case["case_id"]] = case
    return result


def _provenance(block, value):
    if not isinstance(value, dict):
        raise ValueError("Review provenance is missing")
    required = {"reviewer_id", "reviewer_type", "input_sha256", "presentation_sha256",
                "blind_to_predictions", "independent"}
    missing = required - set(value)
    if missing:
        raise ValueError("Review provenance missing: " + ", ".join(sorted(missing)))
    if value["blind_to_predictions"] is not True:
        raise ValueError("Reviewer is not blind to predictions")
    if value["independent"] is not True:
        raise ValueError("Reviewer is not independent")
    if not isinstance(value["reviewer_id"], str) or not value["reviewer_id"].strip():
        raise ValueError("Reviewer identity is missing")
    if value["reviewer_type"] not in {"AI", "human"}:
        raise ValueError("Reviewer type must be AI or human")
    if value["reviewer_type"] == "AI":
        for name in ("provider", "model", "model_version", "prompt_version"):
            if not isinstance(value.get(name), str) or not value[name].strip():
                raise ValueError(f"Reviewer model/provenance is missing: {name}")
        _require_sha256(value.get("prompt_sha256"), "Prompt hash")
    else:
        for name in ("provider", "model", "model_version", "prompt_version", "prompt_sha256"):
            if value.get(name) is not None and not isinstance(value.get(name), str):
                raise ValueError(f"Invalid human reviewer provenance: {name}")
    for name in ("input_sha256", "presentation_sha256"):
        _require_sha256(value[name], name)
    if value["input_sha256"] != block["input_sha256"]:
        raise ValueError("Reviewer response input hash does not match review block")
    if value["presentation_sha256"] != block["presentation_sha256"]:
        raise ValueError("Reviewer response presentation hash does not match review block")
    return copy.deepcopy(value)


def validate_response(block, response, *, case_index=None):
    """Validate one teacher/reviewer response into an explicit gloss record."""
    cases = _case_index(block) if case_index is None else case_index
    if not isinstance(response, dict):
        raise ValueError("Response must be an object")
    required = {"case_id", "case_status", "verdicts", "reason", "provenance"}
    if set(response) != required:
        raise ValueError(f"Invalid response fields: {sorted(set(response) ^ required)}")
    identifier = response["case_id"]
    if identifier not in cases:
        raise ValueError(f"Unknown response case: {identifier}")
    case = cases[identifier]
    status = response["case_status"]
    if status not in CASE_STATUSES:
        raise ValueError(f"Invalid case status {status!r}: {identifier}")
    if status == "evaluable":
        status = "clear"
    presented_status = case["case_status"]
    if presented_status == "missing_context" and status in JUDGEABLE_STATUSES:
        raise ValueError(f"Missing context cannot become an evaluable case: {identifier}")
    if presented_status == "not_evaluable" and status in JUDGEABLE_STATUSES:
        raise ValueError(f"Non-evaluable case cannot become evaluable: {identifier}")
    if presented_status == "missing_context" and status == "missing_sense":
        raise ValueError(f"Missing context cannot be relabeled missing_sense: {identifier}")
    reason = response["reason"]
    if not isinstance(reason, str) or len(reason.strip()) < 3:
        raise ValueError(f"Response reason is missing: {identifier}")
    verdicts = response["verdicts"]
    if not isinstance(verdicts, dict):
        raise ValueError(f"Verdicts must be an object: {identifier}")
    provenance = _provenance(block, response["provenance"])
    if status == "teacher_failure":
        if verdicts:
            raise ValueError(f"Teacher failure must not carry gloss verdicts: {identifier}")
        return _record(identifier, case, status, {}, reason.strip(), provenance,
                       missing_output=False)
    present_ids = [gloss["gloss_id"] for gloss in case["glosses"]]
    expected = set(present_ids)
    supplied = set(verdicts)
    if supplied - expected:
        raise ValueError(f"Unknown presented gloss verdict: {identifier}: {sorted(supplied - expected)}")
    if status in JUDGEABLE_STATUSES:
        if supplied != expected:
            missing = sorted(expected - supplied)
            raise ValueError(f"Omitted explicit gloss verdict: {identifier}: {missing}")
    elif supplied != expected:
        missing = sorted(expected - supplied)
        raise ValueError(f"Non-evaluable case needs an unjudgeable verdict for every gloss: {identifier}: {missing}")
    normalized = {}
    private_key = block["private"]["gloss_key"][identifier]
    for gloss_id in present_ids:
        verdict = verdicts.get(gloss_id)
        if verdict is None:
            raise ValueError(f"Null gloss verdict: {identifier}/{gloss_id}")
        if verdict not in VERDICTS:
            raise ValueError(f"Invalid gloss verdict {verdict!r}: {identifier}/{gloss_id}")
        if status not in JUDGEABLE_STATUSES and verdict != "unjudgeable":
            raise ValueError(f"Non-evaluable case gloss must be unjudgeable: {identifier}/{gloss_id}")
        if status in JUDGEABLE_STATUSES and private_key[gloss_id].get("judgeable") is False \
                and verdict != "unjudgeable":
            raise ValueError(f"Known-unjudgeable gloss must be unjudgeable: {identifier}/{gloss_id}")
        normalized[gloss_id] = verdict
    if status == "missing_sense" and not case["glosses"]:
        raise ValueError(f"Missing-sense case has no judgeable default gloss: {identifier}")
    return _record(identifier, case, status, normalized, reason.strip(), provenance,
                   missing_output=False)


def _finality(status, verdicts, missing_output):
    if missing_output:
        return "missing_output"
    if status == "teacher_failure":
        return "teacher_failure"
    if status == "missing_context":
        return "missing_context"
    if status == "not_evaluable":
        return "not_evaluable"
    if status in JUDGEABLE_STATUSES:
        if not verdicts:
            return "incomplete_verdicts"
        if any(value == "unjudgeable" for value in verdicts.values()):
            return "unjudgeable_gloss"
        return "final"
    return "not_evaluable"


def _record(identifier, case, status, verdicts, reason, provenance, missing_output):
    accepted = [gloss["gloss_id"] for gloss in case["glosses"]
                if verdicts.get(gloss["gloss_id"]) == "accept"]
    rejected = [gloss["gloss_id"] for gloss in case["glosses"]
                if verdicts.get(gloss["gloss_id"]) == "reject"]
    unjudgeable = [gloss["gloss_id"] for gloss in case["glosses"]
                   if verdicts.get(gloss["gloss_id"]) == "unjudgeable"]
    finality = _finality(status, verdicts, missing_output)
    evaluable = finality == "final"
    return {
        "case_id": identifier,
        "case_status": status,
        "evaluable": evaluable,
        "verdicts": dict(verdicts),
        "accepted_gloss_ids": accepted,
        "rejected_gloss_ids": rejected,
        "unjudgeable_gloss_ids": unjudgeable,
        "reason": reason,
        "provenance": provenance,
        "missing_output": missing_output,
        "has_explicit_verdicts": bool(verdicts),
        "label_final": True if evaluable else None,
        "finality": finality,
        "exclusion_reason": None if evaluable else finality,
        "presented_case_status": case["case_status"],
        "input_sha256": provenance.get("input_sha256") if provenance else None,
        "presentation_sha256": provenance.get("presentation_sha256") if provenance else None,
    }


def validate_responses(block, responses):
    """Validate a whole batch without confusing absent output with rejection."""
    cases = _case_index(block)
    if not isinstance(responses, dict):
        raise ValueError("Responses must be an object keyed by case ID")
    unknown = set(responses) - set(cases)
    if unknown:
        raise ValueError(f"Unknown response case IDs: {sorted(unknown)}")
    output = []
    for identifier, case in cases.items():
        response = responses.get(identifier)
        if response is None:
            output.append(_record(identifier, case, "teacher_failure", {}, "",
                                  None, missing_output=True))
            continue
        if not isinstance(response, dict):
            raise ValueError(f"Response for {identifier} must be an object")
        if response.get("case_id") != identifier:
            raise ValueError(f"Response case ID mismatch: {identifier}")
        output.append(validate_response(block, response, case_index=cases))
    return output


def _require_complete_ai_pin(pin, label):
    if not isinstance(pin, dict):
        raise ValueError(f"Approved {label} identity pin is required")
    missing = set(AI_PIN_FIELDS) - set(pin)
    if missing:
        raise ValueError(f"Approved {label} identity pin incomplete: {sorted(missing)}")
    unknown = set(pin) - set(AI_PIN_FIELDS)
    if unknown:
        raise ValueError(f"Unknown {label} identity pin fields: {sorted(unknown)}")
    for name in AI_PIN_FIELDS:
        if not isinstance(pin[name], str) or not pin[name]:
            raise ValueError(f"Approved {label} identity pin is invalid: {name}")
    _require_sha256(pin["prompt_sha256"], f"Approved {label} prompt hash")
    return True


def validate_model_identity(provenance, expected):
    """Fail closed when actual provenance differs from the approved AI pin.

    This verifies consistency with caller-supplied metadata only.  It does
    not prove provider identity, prompt bytes, session independence, rights,
    or retention settings.
    """
    if not isinstance(provenance, dict):
        raise ValueError("Review provenance is missing")
    if provenance.get("reviewer_type") != "AI":
        raise ValueError("AI-only protocol requires reviewer_type=AI")
    _require_complete_ai_pin(expected, "model")
    for name in AI_PIN_FIELDS:
        wanted = expected[name]
        actual = provenance.get(name)
        if actual != wanted:
            raise ValueError(f"Model identity changed for {name}: {actual!r} != {wanted!r}")
    return True


def _qa_probability_for(record, default, strata, statuses):
    stratum = record.get("stratum")
    raw_status = str(record.get("status", record.get("case_status", "")) or "").strip()
    status = _normalize_frame_status(raw_status)
    probability = default
    if stratum is not None:
        if not isinstance(stratum, str):
            raise ValueError(f"Frame stratum must be a string: {_identifier(record)}")
        if stratum in strata:
            probability = strata[stratum]
        elif "*" in strata:
            probability = strata["*"]
    if raw_status in statuses:
        probability = statuses[raw_status]
    elif status in statuses:
        probability = statuses[status]
    elif "*" in statuses:
        probability = statuses["*"]
    _check_probability(probability)
    return float(probability)


def _qa_probabilities(probabilities):
    if isinstance(probabilities, (int, float)) and not isinstance(probabilities, bool):
        _check_probability(probabilities)
        return float(probabilities), {}, {}
    if not isinstance(probabilities, dict):
        raise ValueError("QA probabilities must be a number or object")
    unknown = set(probabilities) - {"default", "strata", "statuses"}
    if unknown:
        raise ValueError(f"Unknown QA probability fields: {sorted(unknown)}")
    default = probabilities.get("default", 0.0)
    strata = probabilities.get("strata", {})
    statuses = probabilities.get("statuses", {})
    if not isinstance(strata, dict) or not isinstance(statuses, dict):
        raise ValueError("QA strata/statuses probabilities must be objects")
    _check_probability(default)
    for name, value in list(strata.items()) + list(statuses.items()):
        if not isinstance(name, str):
            raise ValueError("QA probability keys must be strings")
        _check_probability(value)
    return float(default), dict(strata), dict(statuses)


def _check_probability(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Invalid QA probability: {value!r}")
    if not math.isfinite(value) or not 0.0 <= float(value) <= 1.0:
        raise ValueError(f"QA probability must be in [0,1]: {value!r}")


def draw_qa(frame, seed, probabilities):
    """Preselect random QA IDs from the entire batch, blind to outcomes."""
    if not isinstance(seed, str) or not seed:
        raise ValueError("QA seed must be a non-empty string")
    records = _frame_records(frame)
    default, strata, statuses = _qa_probabilities(probabilities)
    selected = []
    seen = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Frame case must be an object")
        identifier = _identifier(record)
        if identifier in seen:
            raise ValueError(f"Duplicate frame case ID: {identifier}")
        seen.add(identifier)
        probability = _qa_probability_for(record, default, strata, statuses)
        digest = hashlib.sha256(_canonical_bytes(["lexiread-wsd-qa-v2", seed, identifier])).digest()
        threshold = int.from_bytes(digest[:8], "big") / float(1 << 64)
        if threshold < probability:
            selected.append(identifier)
    return selected


def make_qa_plan(frame, seed, probabilities):
    """Freeze the full-frame random QA draw before teacher outcomes exist.

    The returned plan is deterministic.  Its ``draw_sha256`` must be recorded
    independently (for example in the frozen study config) and supplied back
    as ``trusted_draw_sha256``; self-hashing alone is not a time commitment.
    """
    records = _frame_records(frame)
    default, strata, statuses = _qa_probabilities(probabilities)
    normalized = {"default": default, "strata": strata, "statuses": statuses}
    inclusion = {}
    seen = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Frame case must be an object")
        identifier = _identifier(record)
        if identifier in seen:
            raise ValueError(f"Duplicate frame case ID: {identifier}")
        seen.add(identifier)
        inclusion[identifier] = _qa_probability_for(record, default, strata, statuses)
    plan = {
        "schema": QA_PLAN_SCHEMA,
        "frame_sha256": input_sha256(frame),
        "frame_size": len(records),
        "seed": seed,
        "probabilities": normalized,
        "random_ids": draw_qa(frame, seed, normalized),
        "inclusion_probabilities": inclusion,
    }
    plan["draw_sha256"] = input_sha256(plan)
    return plan


def _trusted_commitment_digest(trusted_draw_sha256):
    if trusted_draw_sha256 is None:
        return None
    if isinstance(trusted_draw_sha256, str):
        digest = trusted_draw_sha256
    elif isinstance(trusted_draw_sha256, dict):
        digest = trusted_draw_sha256.get("draw_sha256")
    else:
        raise ValueError("Trusted QA commitment must be a draw hash or object")
    return _require_sha256(digest, "Trusted QA draw commitment")


def validate_qa_plan(block, plan, trusted_draw_sha256=None):
    """Bind a QA plan to the block and an external pre-outcome commitment."""
    _require_block(block)
    if not isinstance(plan, dict) or plan.get("schema") != QA_PLAN_SCHEMA:
        raise ValueError("Invalid QA plan")
    required = {"schema", "frame_sha256", "frame_size", "seed", "probabilities",
                "random_ids", "inclusion_probabilities", "draw_sha256"}
    if set(plan) != required:
        raise ValueError(f"Invalid QA plan fields: {sorted(set(plan) ^ required)}")
    if plan["frame_sha256"] != block["frame_sha256"]:
        raise ValueError("QA plan frame hash does not match review block")
    digest = _require_sha256(plan["draw_sha256"], "QA plan draw hash")
    actual = input_sha256({key: value for key, value in plan.items() if key != "draw_sha256"})
    if actual != digest:
        raise ValueError("QA plan draw hash changed")
    source_frame = block["private"].get("source_frame")
    if not isinstance(source_frame, dict):
        raise ValueError("QA plan source frame is missing")
    if input_sha256(source_frame) != plan["frame_sha256"]:
        raise ValueError("QA plan source frame does not match frozen frame")
    source_cases = block["private"]["source_case"]
    occurrence_to_review = block["private"]["occurrence_to_review_id"]
    ordered = [source_cases[case["case_id"]] for case in block["cases"]]
    recomputed_ids = draw_qa(source_frame, plan["seed"], plan["probabilities"])
    if _unique_ids(plan["random_ids"], "QA plan random") != recomputed_ids:
        raise ValueError("QA plan random IDs do not match the frozen draw")
    if plan["frame_size"] != len(ordered) or plan["frame_size"] != len(_frame_records(source_frame)):
        raise ValueError("QA plan frame size changed")
    if set(plan["inclusion_probabilities"]) != set(occurrence_to_review):
        raise ValueError("QA inclusion probabilities do not cover the frozen frame")
    random_review_ids = []
    for identifier in plan["random_ids"]:
        if identifier not in occurrence_to_review:
            raise ValueError(f"QA plan ID is outside the review block: {identifier}")
        random_review_ids.append(occurrence_to_review[identifier])
    default, strata, statuses = _qa_probabilities(plan["probabilities"])
    inclusion = {}
    for record in ordered:
        identifier = _identifier(record)
        probability = _qa_probability_for(record, default, strata, statuses)
        if plan["inclusion_probabilities"].get(identifier) != probability:
            raise ValueError(f"QA inclusion probability changed: {identifier}")
        inclusion[occurrence_to_review[identifier]] = probability
    trusted = _trusted_commitment_digest(trusted_draw_sha256)
    preselected = trusted is not None
    if preselected and trusted != digest:
        raise ValueError("QA draw does not match the trusted pre-outcome commitment")
    return {
        "plan": copy.deepcopy(plan),
        "random_review_ids": random_review_ids,
        "inclusion_probabilities_by_review_id": inclusion,
        "preselected": preselected,
        "trusted": preselected,
        "commitment_sha256": trusted,
    }


def _unique_ids(values, name):
    if not isinstance(values, (list, tuple, set, frozenset)):
        raise ValueError(f"{name} QA IDs must be a sequence")
    result = []
    seen = set()
    for value in values:
        if not isinstance(value, str) or not value:
            raise ValueError(f"Invalid {name} QA case ID: {value!r}")
        if value in seen:
            raise ValueError(f"Duplicate {name} QA case ID: {value}")
        seen.add(value)
        result.append(value)
    return result


def partition_qa(random_ids, targeted_ids):
    """Keep targeted hard/disputed cases out of the random estimate."""
    random = _unique_ids(random_ids, "random")
    targeted = _unique_ids(targeted_ids, "targeted")
    random_set, targeted_set = set(random), set(targeted)
    return {
        "random_estimate_ids": random,
        "targeted_only_ids": [identifier for identifier in targeted if identifier not in random_set],
        "overlap_ids": [identifier for identifier in random if identifier in targeted_set],
        "combined_unique_ids": random + [identifier for identifier in targeted
                                          if identifier not in random_set],
    }


def _by_case(records, name):
    if not isinstance(records, (list, tuple)):
        raise ValueError(f"{name} records must be a sequence")
    result = {}
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("case_id"), str):
            raise ValueError(f"Invalid {name} record")
        if record["case_id"] in result:
            raise ValueError(f"Duplicate {name} case: {record['case_id']}")
        result[record["case_id"]] = record
    return result


def _agreement(left, right):
    """Return True/False only for two explicit judgeable labels, else None."""
    if left.get("missing_output") or right.get("missing_output"):
        return None
    if left.get("finality") not in (None, "final") or right.get("finality") not in (None, "final"):
        return None
    if left.get("case_status") not in JUDGEABLE_STATUSES \
            or right.get("case_status") not in JUDGEABLE_STATUSES:
        return None
    if not left.get("evaluable") or not right.get("evaluable"):
        return None
    if not left.get("has_explicit_verdicts") or not right.get("has_explicit_verdicts"):
        return None
    if left.get("unjudgeable_gloss_ids") or right.get("unjudgeable_gloss_ids"):
        return None
    if left["case_status"] != right["case_status"]:
        return False
    return left["verdicts"] == right["verdicts"]


def _validate_record_presentation(record, presentation, label):
    """Bind a response to the exact presentation used for scoring."""
    if record is None or record.get("missing_output"):
        return True
    digest = presentation.get("presentation_sha256")
    if not digest:
        raise ValueError("Presentation is missing its digest")
    if record.get("presentation_sha256") != digest:
        raise ValueError(f"{label} response presentation hash does not match scoring presentation")
    return True


def _validate_record_block_binding(block, record, label):
    if record.get("missing_output"):
        return True
    if record.get("input_sha256") != block["input_sha256"]:
        raise ValueError(f"{label} record input hash does not match review block")
    if record.get("presentation_sha256") != block["presentation_sha256"]:
        raise ValueError(f"{label} record presentation hash does not match review block")
    if record.get("case_id") not in block["private"]["review_id_to_occurrence"]:
        raise ValueError(f"{label} record is outside the review block")
    return True


def _validate_record_independence(block, teacher, reviewer):
    if teacher.get("missing_output") or reviewer.get("missing_output"):
        return False
    _validate_record_block_binding(block, teacher, "Teacher")
    _validate_record_block_binding(block, reviewer, "Reviewer")
    left = teacher.get("provenance") or {}
    right = reviewer.get("provenance") or {}
    if not left or not right:
        raise ValueError("Reviewer provenance is missing")
    if left.get("reviewer_id") == right.get("reviewer_id"):
        raise ValueError("Independent review requires different reviewer IDs")
    left_model = (left.get("provider"), left.get("model"), left.get("model_version"))
    right_model = (right.get("provider"), right.get("model"), right.get("model_version"))
    if left_model == right_model:
        raise ValueError("Independent review requires a different model identity")
    return True


def _normalize_qa_ids(block, values, name):
    """Accept opaque review IDs or source occurrence IDs, never both."""
    ids = _unique_ids(values, name)
    occurrence_to_review = block["private"]["occurrence_to_review_id"]
    known = set(block["private"]["review_id_to_occurrence"])
    result = []
    for identifier in ids:
        if identifier in known:
            result.append(identifier)
        elif identifier in occurrence_to_review:
            result.append(occurrence_to_review[identifier])
        else:
            raise ValueError(f"{name} QA ID is outside the review block: {identifier}")
    return _unique_ids(result, name)


def compare_qa(teacher_records, reviewer_records, random_ids=(), targeted_ids=(),
               qa_plan=None, block=None, expected_teacher=None, expected_reviewer=None,
               trusted_draw_sha256=None):
    """Report pre-adjudication QA agreement without mixing sampling arms."""
    if block is None:
        raise ValueError("Review block is required for QA reporting")
    _require_block(block)
    if (qa_plan is None) != (trusted_draw_sha256 is None):
        raise ValueError("QA plan and trusted draw commitment are required together")
    targeted = _normalize_qa_ids(block, targeted_ids, "targeted")
    if qa_plan is not None:
        _require_complete_ai_pin(expected_teacher, "teacher")
        _require_complete_ai_pin(expected_reviewer, "reviewer")
        plan_info = validate_qa_plan(block, qa_plan, trusted_draw_sha256)
        random = plan_info["random_review_ids"]
        inclusion = plan_info["inclusion_probabilities_by_review_id"]
        preselected = plan_info["preselected"]
    else:
        _require_complete_ai_pin(expected_teacher, "teacher")
        _require_complete_ai_pin(expected_reviewer, "reviewer")
        random = _normalize_qa_ids(block, random_ids, "random")
        inclusion = {identifier: 1.0 for identifier in random}
        preselected = False
    for identifier in targeted:
        inclusion.setdefault(identifier, 1.0)
    teacher = _by_case(teacher_records, "teacher")
    reviewer = _by_case(reviewer_records, "reviewer")
    split = partition_qa(random, targeted)
    needed = set(split["combined_unique_ids"])
    missing = needed - set(teacher) | needed - set(reviewer)
    if missing:
        raise ValueError(f"QA records missing for case IDs: {sorted(missing)}")
    if expected_teacher is not None:
        _require_complete_ai_pin(expected_teacher, "teacher")
        for record in teacher.values():
            if not record.get("missing_output"):
                validate_model_identity(record["provenance"], expected_teacher)
    if expected_reviewer is not None:
        _require_complete_ai_pin(expected_reviewer, "reviewer")
        for record in reviewer.values():
            if not record.get("missing_output"):
                validate_model_identity(record["provenance"], expected_reviewer)
    for identifier in needed:
        _validate_record_block_binding(block, teacher[identifier], "Teacher")
        _validate_record_block_binding(block, reviewer[identifier], "Reviewer")
        _validate_record_independence(block, teacher[identifier], reviewer[identifier])

    def measure(ids, weighted):
        comparable = 0
        agreement = 0
        disagreement = 0
        unresolved = []
        missing_ids = []
        nonjudgeable_ids = []
        zero_probability_ids = []
        weighted_comparable = 0.0
        weighted_agreement = 0.0
        weighted_disagreement = 0.0
        for identifier in ids:
            probability = inclusion.get(identifier)
            if probability is None:
                raise ValueError(f"Missing QA inclusion probability for {identifier}")
            if weighted and probability <= 0:
                zero_probability_ids.append(identifier)
                continue
            outcome = _agreement(teacher[identifier], reviewer[identifier])
            if outcome is None:
                if teacher[identifier].get("missing_output") or reviewer[identifier].get("missing_output"):
                    missing_ids.append(identifier)
                else:
                    nonjudgeable_ids.append(identifier)
                unresolved.append(identifier)
                continue
            comparable += 1
            weight = 1.0 / probability if weighted else 1.0
            weighted_comparable += weight
            if outcome:
                agreement += 1
                weighted_agreement += weight
            else:
                disagreement += 1
                weighted_disagreement += weight
                unresolved.append(identifier)
        rate = weighted_disagreement / weighted_comparable if weighted_comparable else None
        return {
            "n": len(ids),
            "comparable": comparable,
            "agreement": agreement,
            "disagreement": disagreement,
            "unresolved_ids": unresolved,
            "missing_output_ids": missing_ids,
            "nonjudgeable_ids": nonjudgeable_ids,
            "zero_probability_ids": zero_probability_ids,
            "sample_counts": True,
            "design_adjusted": bool(weighted and preselected),
            "inclusion_weighted_comparable": weighted_comparable,
            "inclusion_weighted_agreement": weighted_agreement,
            "inclusion_weighted_disagreement": weighted_disagreement,
            "weighted_disagreement_rate": rate,
        }

    random_result = measure(split["random_estimate_ids"], weighted=preselected)
    covered = sum(1 for value in inclusion.values() if value > 0)
    random_result["frame_size"] = len(block["cases"])
    random_result["positive_probability_frame_size"] = covered
    random_result["covers_full_frame"] = covered == len(block["cases"])
    return {
        "random": random_result,
        "targeted": measure(split["targeted_only_ids"], weighted=False),
        "targeted_all": measure(targeted, weighted=False),
        "random_estimate_ids": split["random_estimate_ids"],
        "targeted_only_ids": split["targeted_only_ids"],
        "overlap_ids": split["overlap_ids"],
        "combined_unique_ids": split["combined_unique_ids"],
        "inclusion_probabilities": inclusion,
        "preselected_random": preselected,
        "qa_plan_sha256": qa_plan.get("draw_sha256") if qa_plan is not None else None,
        "trusted_draw_sha256": _trusted_commitment_digest(trusted_draw_sha256),
        "note": ("Random arm is the trusted pre-outcome full-frame draw; targeted "
                 "hard/disputed cases are reported separately with unit weights."
                 if preselected else
                 "Caller-supplied IDs are an unverified sample, not a verified preselected "
                 "random estimate; targeted cases are excluded from the random counts."),
    }


def _record_failure(record):
    finality = record.get("finality")
    if finality == "final":
        return None
    if record.get("missing_output"):
        return "missing_output"
    if finality:
        return str(finality)
    if record.get("case_status") == "teacher_failure":
        return "teacher_failure"
    if record.get("case_status") not in JUDGEABLE_STATUSES:
        return str(record.get("case_status") or "not_evaluable")
    if not record.get("evaluable") or not record.get("has_explicit_verdicts"):
        return "incomplete_verdicts"
    if record.get("unjudgeable_gloss_ids"):
        return "unjudgeable_gloss"
    return None


def resolve_qa(teacher_record, reviewer_record, adjudication_record=None):
    """Resolve QA without forcing a single gold sense.

    Failed, missing, or nonjudgeable reviews never become an empty gold set.
    An empty ``gold_gloss_ids`` list is reserved for a completed judgment
    that explicitly rejected every presented gloss.
    """
    if not isinstance(teacher_record, dict) or not isinstance(reviewer_record, dict):
        raise ValueError("QA records are required")
    if teacher_record.get("case_id") != reviewer_record.get("case_id"):
        raise ValueError("QA case IDs do not match")
    identifier = teacher_record["case_id"]
    teacher_failure = _record_failure(teacher_record)
    reviewer_failure = _record_failure(reviewer_record)
    agreed = _agreement(teacher_record, reviewer_record)
    pre = {
        "teacher_accepted_gloss_ids": list(teacher_record.get("accepted_gloss_ids", [])),
        "reviewer_accepted_gloss_ids": list(reviewer_record.get("accepted_gloss_ids", [])),
        "teacher_case_status": teacher_record.get("case_status"),
        "reviewer_case_status": reviewer_record.get("case_status"),
        "verdicts_agree": agreed,
    }
    if teacher_failure is not None or reviewer_failure is not None:
        reason = teacher_failure or reviewer_failure
        if teacher_record.get("missing_output"):
            reason = "missing_teacher_output"
        elif reviewer_record.get("missing_output"):
            reason = "missing_reviewer_output"
        return {
            "case_id": identifier,
            "unresolved": True,
            "adjudicated": False,
            "gold_gloss_ids": None,
            "final_record": None,
            "finality": "unresolved_qa",
            "reason": reason,
            "pre_adjudication": pre,
        }
    if adjudication_record is None:
        if agreed:
            return {
                "case_id": identifier,
                "unresolved": False,
                "adjudicated": False,
                "gold_gloss_ids": list(teacher_record.get("accepted_gloss_ids", [])),
                "final_record": copy.deepcopy(teacher_record),
                "finality": "final",
                "reason": "independent_agreement",
                "pre_adjudication": pre,
            }
        return {
            "case_id": identifier,
            "unresolved": True,
            "adjudicated": False,
            "gold_gloss_ids": None,
            "final_record": None,
            "finality": "unresolved_qa",
            "reason": "pre_adjudication_disagreement",
            "pre_adjudication": pre,
        }
    if adjudication_record.get("case_id") != identifier:
        raise ValueError("Adjudication case ID does not match")
    adjudication_failure = _record_failure(adjudication_record)
    if adjudication_failure is not None:
        return {
            "case_id": identifier,
            "unresolved": True,
            "adjudicated": True,
            "gold_gloss_ids": None,
            "final_record": None,
            "finality": "unresolved_qa",
            "reason": "missing_adjudication_output" if adjudication_record.get("missing_output")
                      else f"nonjudgeable_adjudication:{adjudication_failure}",
            "pre_adjudication": pre,
        }
    return {
        "case_id": identifier,
        "unresolved": False,
        "adjudicated": True,
        "gold_gloss_ids": list(adjudication_record.get("accepted_gloss_ids", [])),
        "final_record": copy.deepcopy(adjudication_record),
        "finality": "final",
        "reason": "adjudicated",
        "pre_adjudication": pre,
    }


def _validate_qa_admission(block, teacher_by_id, reviewer_responses, adjudications,
                           qa_plan, expected_teacher, expected_reviewer, targeted_ids,
                           trusted_draw_sha256, expected_adjudicator=None):
    """Validate reviewer/adjudicator contracts for a frozen QA sample."""
    _require_complete_ai_pin(expected_teacher, "teacher")
    _require_complete_ai_pin(expected_reviewer, "reviewer")
    if reviewer_responses is None:
        raise ValueError("Reviewer responses are required for QA admission")
    if expected_adjudicator is not None:
        _require_complete_ai_pin(expected_adjudicator, "adjudicator")
    plan_info = validate_qa_plan(block, qa_plan, trusted_draw_sha256)
    random = plan_info["random_review_ids"]
    targeted = _normalize_qa_ids(block, targeted_ids, "targeted")
    trusted = plan_info["preselected"]
    known = set(teacher_by_id)
    unknown = set(random) | set(targeted)
    unknown -= known
    if unknown:
        raise ValueError(f"QA IDs outside review block: {sorted(unknown)}")
    adjudications = adjudications or {}
    allowed_responses = set(random) | set(targeted)
    unknown_reviewer = set(reviewer_responses) - allowed_responses
    if unknown_reviewer:
        raise ValueError(f"Reviewer response IDs are outside the admitted QA sample: "
                         f"{sorted(unknown_reviewer)}")
    unknown_adjudications = set(adjudications) - allowed_responses
    if unknown_adjudications:
        raise ValueError(f"Adjudication IDs are outside the admitted QA sample: "
                         f"{sorted(unknown_adjudications)}")
    for record in teacher_by_id.values():
        if not record["missing_output"]:
            validate_model_identity(record["provenance"], expected_teacher)
    reviewer_records = {}
    resolutions = {}
    case_index = _case_index(block)
    for identifier in dict.fromkeys(random + targeted):
        response = reviewer_responses.get(identifier)
        teacher_record = teacher_by_id[identifier]
        if response is None:
            reviewer_record = _record(identifier, case_index[identifier],
                                      "teacher_failure", {}, "", None, missing_output=True)
            reviewer_records[identifier] = reviewer_record
            resolutions[identifier] = resolve_qa(teacher_record, reviewer_record)
            continue
        if not isinstance(response, dict) or response.get("case_id") != identifier:
            raise ValueError(f"Reviewer response case ID mismatch: {identifier}")
        validate_model_identity(_provenance(block, response.get("provenance")), expected_reviewer)
        reviewer_record = validate_response(block, response, case_index=case_index)
        reviewer_records[identifier] = reviewer_record
        if not teacher_record["missing_output"]:
            validate_reviewer_contract(block, {"case_id": identifier,
                                               "provenance": teacher_record["provenance"]},
                                       response)
        adjudication_record = None
        if identifier in adjudications and adjudications[identifier] is not None:
            if not trusted:
                raise ValueError("Untrusted QA draw is diagnostic only; adjudication cannot change labels")
            if expected_adjudicator is None:
                raise ValueError("Approved AI adjudicator pin is required for adjudication")
            if teacher_record["missing_output"]:
                raise ValueError(f"Adjudication cannot replace missing teacher output: {identifier}")
            validate_model_identity(_provenance(block, adjudications[identifier].get("provenance")),
                                    expected_adjudicator)
            adjudication_record = validate_response(block, adjudications[identifier],
                                                    case_index=case_index)
            validate_adjudicator_contract(block,
                                          {"case_id": identifier,
                                           "provenance": teacher_record["provenance"]},
                                          response,
                                          adjudications[identifier],
                                          expected_adjudicator=expected_adjudicator)
        if trusted:
            resolutions[identifier] = resolve_qa(teacher_record, reviewer_record, adjudication_record)
    if not trusted:
        resolutions = {}
    return plan_info, reviewer_records, resolutions


def _final_dispositions(block, records, resolutions):
    """Return final record/label maps for both evaluator handoff paths."""
    final_records = {}
    final_labels = {}
    for record in records:
        identifier = record["case_id"]
        resolution = resolutions.get(identifier)
        if resolution is None:
            is_final = record["finality"] == "final"
            # Preserve explicit exclusions so the evaluator reports their
            # real reason instead of treating a missing response as missing_output.
            final_records[identifier] = copy.deepcopy(record)
            final_labels[identifier] = {
                "case_id": identifier,
                "label_final": True if is_final else None,
                "finality": record["finality"],
                "exclusion_reason": record["exclusion_reason"],
                "qa_resolution": None,
            }
            continue
        final_labels[identifier] = {
            "case_id": identifier,
            "label_final": not resolution["unresolved"],
            "finality": resolution["finality"],
            "exclusion_reason": None if not resolution["unresolved"] else resolution["reason"],
            "qa_resolution": copy.deepcopy(resolution),
        }
        final_records[identifier] = (copy.deepcopy(resolution["final_record"])
                                     if not resolution["unresolved"] else None)
    return final_records, final_labels


def validate_batch(block, responses, expected_teacher=None, expected_reviewer=None,
                   random_ids=(), targeted_ids=(), qa_plan=None,
                   reviewer_responses=None, adjudications=None,
                   trusted_draw_sha256=None, expected_adjudicator=None):
    """Validate a teacher batch and bind any QA claims to frozen inputs."""
    _require_block(block)
    _require_complete_ai_pin(expected_teacher, "teacher")
    records = validate_responses(block, responses)
    teacher_by_id = {record["case_id"]: record for record in records}
    for record in records:
        if not record["missing_output"]:
            validate_model_identity(record["provenance"], expected_teacher)
    reviewer_records = {}
    resolutions = {}
    if qa_plan is not None:
        plan_info, reviewer_records, resolutions = _validate_qa_admission(
            block, teacher_by_id, reviewer_responses, adjudications, qa_plan,
            expected_teacher, expected_reviewer, targeted_ids, trusted_draw_sha256,
            expected_adjudicator=expected_adjudicator)
        random = plan_info["random_review_ids"]
        targeted = _normalize_qa_ids(block, targeted_ids, "targeted")
        qa = partition_qa(random, targeted)
        qa.update({
            "preselected": plan_info["preselected"],
            "trusted": plan_info["trusted"],
            "qa_plan_sha256": qa_plan["draw_sha256"],
            "trusted_draw_sha256": plan_info["commitment_sha256"],
            "inclusion_probabilities": plan_info["inclusion_probabilities_by_review_id"],
            "design_adjusted": plan_info["preselected"],
        })
    else:
        if trusted_draw_sha256 is not None:
            raise ValueError("Trusted QA commitment requires a QA plan")
        if reviewer_responses is not None or adjudications is not None or expected_reviewer is not None:
            raise ValueError("QA plan is required when reviewer outputs or pins are supplied")
        random = _normalize_qa_ids(block, random_ids, "random")
        targeted = _normalize_qa_ids(block, targeted_ids, "targeted")
        known = set(teacher_by_id)
        unknown = set(random) | set(targeted)
        unknown -= known
        if unknown:
            raise ValueError(f"QA IDs outside review block: {sorted(unknown)}")
        qa = partition_qa(random, targeted)
        qa.update({
            "preselected": False,
            "trusted": False,
            "qa_plan_sha256": None,
            "trusted_draw_sha256": None,
            "inclusion_probabilities": {identifier: 1.0 for identifier in qa["combined_unique_ids"]},
            "design_adjusted": False,
        })
    final_records, final_labels = _final_dispositions(block, records, resolutions)
    qa_diagnostic = None
    if qa_plan is not None and not qa.get("trusted"):
        plan_info = validate_qa_plan(block, qa_plan, None)
        diagnostic_targeted = _normalize_qa_ids(block, targeted_ids, "targeted")
        diagnostic_split = partition_qa(plan_info["random_review_ids"], diagnostic_targeted)
        qa_diagnostic = {
            "reason": "untrusted_draw",
            "preselected": False,
            "trusted": False,
            "random_ids": plan_info["random_review_ids"],
            "inclusion_probabilities": plan_info["inclusion_probabilities_by_review_id"],
            **diagnostic_split,
        }
        qa = {
            "preselected": False,
            "trusted": False,
            "qa_plan_sha256": None,
            "trusted_draw_sha256": None,
            "inclusion_probabilities": {},
            "design_adjusted": False,
            "random_estimate_ids": [],
            "targeted_only_ids": [],
            "overlap_ids": [],
            "combined_unique_ids": [],
        }
    return {
        "records": records,
        "teacher_records": copy.deepcopy(records),
        "final_records": final_records,
        "final_labels": final_labels,
        "reviewer_records": [reviewer_records[key] for key in sorted(reviewer_records)],
        "resolutions": resolutions,
        "qa": qa,
        "qa_diagnostic": qa_diagnostic,
        "qa_diagnostic_mode": qa_diagnostic is not None,
        "public_nonce": block["public_nonce"],
        "presentation_nonce": block["public_nonce"],
        "presentation": _presentation_object(block),
        "presentation_cases": [_public_case(case) for case in block["cases"]],
        "input_sha256": block["input_sha256"],
        "presentation_sha256": block["presentation_sha256"],
        "presentation_hash_policy": block["presentation_hash_policy"],
        "block_sha256": block["block_sha256"],
        "teacher_model_pin": copy.deepcopy(expected_teacher),
        "reviewer_model_pin": copy.deepcopy(expected_reviewer),
        "adjudicator_model_pin": copy.deepcopy(expected_adjudicator),
        "adjudication_allowed": expected_adjudicator is not None,
        "qa_trusted": bool(qa.get("trusted")),
        "provider_identity_verified": False,
        "reviewer_independence_verified": False,
    }


def validate_reviewer_contract(block, teacher_response, reviewer_response):
    """Require a blind independent reviewer, distinct from the teacher.

    This checks declared metadata only; it does not prove provider or session
    independence.
    """
    _case_index(block)
    if teacher_response.get("case_id") != reviewer_response.get("case_id"):
        raise ValueError("Reviewer response case ID mismatch")
    teacher = _provenance(block, teacher_response.get("provenance"))
    reviewer = _provenance(block, reviewer_response.get("provenance"))
    if teacher["reviewer_id"] == reviewer["reviewer_id"]:
        raise ValueError("Independent review requires different reviewer IDs")
    teacher_model = (teacher.get("provider"), teacher.get("model"), teacher.get("model_version"))
    reviewer_model = (reviewer.get("provider"), reviewer.get("model"), reviewer.get("model_version"))
    if teacher_model == reviewer_model:
        raise ValueError("Independent review requires a different model identity")
    if reviewer["input_sha256"] != block["input_sha256"] \
            or teacher["input_sha256"] != block["input_sha256"]:
        raise ValueError("Reviewer response input hash does not match review block")
    if reviewer["presentation_sha256"] != block["presentation_sha256"] \
            or teacher["presentation_sha256"] != block["presentation_sha256"]:
        raise ValueError("Reviewer response presentation hash does not match review block")
    for response in (teacher_response, reviewer_response):
        for key in response:
            lowered = str(key).casefold()
            if "teacher" in lowered or "prediction" in lowered:
                raise ValueError(f"Reviewer payload leaks teacher answers or predictions: {key}")
    return {
        "independent": True,
        "blind_to_predictions": True,
        "teacher_id": teacher["reviewer_id"],
        "reviewer_id": reviewer["reviewer_id"],
        "teacher_model": teacher_model,
        "reviewer_model": reviewer_model,
        "input_sha256": block["input_sha256"],
        "presentation_sha256": block["presentation_sha256"],
    }


def validate_adjudicator_contract(block, teacher_response, reviewer_response,
                                 adjudicator_response, expected_adjudicator=None):
    """Require an approved AI adjudicator distinct from both review models."""
    if expected_adjudicator is None:
        raise ValueError("Approved AI adjudicator pin is required for adjudication")
    _require_complete_ai_pin(expected_adjudicator, "adjudicator")
    teacher = _provenance(block, teacher_response.get("provenance"))
    reviewer = _provenance(block, reviewer_response.get("provenance"))
    adjudicator = _provenance(block, adjudicator_response.get("provenance"))
    if adjudicator.get("reviewer_type") != "AI":
        raise ValueError("Human adjudication is not allowed by the AI-only protocol")
    if adjudicator["reviewer_id"] in {teacher["reviewer_id"], reviewer["reviewer_id"]}:
        raise ValueError("A different adjudicator is required")
    adjudicator_model = (adjudicator.get("provider"), adjudicator.get("model"),
                         adjudicator.get("model_version"))
    teacher_model = (teacher.get("provider"), teacher.get("model"), teacher.get("model_version"))
    reviewer_model = (reviewer.get("provider"), reviewer.get("model"), reviewer.get("model_version"))
    if adjudicator_model in {teacher_model, reviewer_model}:
        raise ValueError("Adjudicator model must differ from teacher and reviewer models")
    validate_model_identity(adjudicator, expected_adjudicator)
    for key in adjudicator_response:
        if "prediction" in str(key).casefold():
            raise ValueError("Adjudicator payload leaks predictions")
    return True


def evaluation_cases(block, responses, reviewer_responses=None, adjudications=None,
                     qa_plan=None, expected_teacher=None, expected_reviewer=None,
                     random_ids=(), targeted_ids=(), trusted_draw_sha256=None,
                     expected_adjudicator=None):
    """Join validated responses and final QA dispositions to evaluator cases."""
    _require_block(block)
    if expected_teacher is not None:
        _require_complete_ai_pin(expected_teacher, "teacher")
    records = validate_responses(block, responses)
    teacher_by_id = {record["case_id"]: record for record in records}
    if expected_teacher is not None:
        for record in records:
            if not record["missing_output"]:
                validate_model_identity(record["provenance"], expected_teacher)
    resolutions = {}
    random_set = set()
    targeted_set = set()
    diagnostic_random = set()
    diagnostic_targeted = set()
    if qa_plan is not None:
        plan_info, _reviewer_records, resolutions = _validate_qa_admission(
            block, teacher_by_id, reviewer_responses, adjudications, qa_plan,
            expected_teacher, expected_reviewer, targeted_ids, trusted_draw_sha256,
            expected_adjudicator=expected_adjudicator)
        diagnostic_random = set(plan_info["random_review_ids"])
        diagnostic_targeted = set(_normalize_qa_ids(block, targeted_ids, "targeted"))
        if plan_info["trusted"]:
            random_set = set(diagnostic_random)
            targeted_set = set(diagnostic_targeted)
    elif reviewer_responses is not None or adjudications is not None or targeted_ids:
        raise ValueError("QA plan is required when reviewer outputs, adjudications or targeted QA are supplied")
    elif trusted_draw_sha256 is not None:
        raise ValueError("Trusted QA commitment requires a QA plan")
    elif random_ids:
        random_set = set(_normalize_qa_ids(block, random_ids, "random"))
    targeted_only = targeted_set - random_set
    overlap = targeted_set & random_set
    public_cases = {case["case_id"]: case for case in block["cases"]}
    output = []
    for record in records:
        identifier = record["case_id"]
        source = block["private"]["source_case"][identifier]
        public = public_cases[identifier]
        case = copy.deepcopy(source)
        case["case_id"] = identifier
        case["occurrence_id"] = block["private"]["review_id_to_occurrence"][identifier]
        case["source_case_id"] = case["occurrence_id"]
        case["frame_case_id"] = case["occurrence_id"]
        if "baseline_gloss" not in case and "default_gloss" in source:
            case["baseline_gloss"] = source["default_gloss"]
        case["lemma"] = public["lemma"]
        case["canonical_lemma"] = block["private"].get("canonical_lemma", {}).get(
            identifier, public["lemma"])
        case["context"] = public["context"]
        case["case_status"] = record["case_status"]
        case["evaluable"] = record["evaluable"]
        case["glosses"] = copy.deepcopy(public["glosses"])
        case["frame"] = copy.deepcopy(source)
        case["seed"] = block["public_nonce"]
        case["public_nonce"] = block["public_nonce"]
        case["presentation_nonce"] = block["public_nonce"]
        case["presentation_sha256"] = block["presentation_sha256"]
        case["presentation_hash_policy"] = block["presentation_hash_policy"]
        case["_presentation_ref"] = block["presentation_sha256"]
        case["block_sha256"] = block["block_sha256"]
        case["_block_private"] = {
            "gloss_key": {identifier: copy.deepcopy(block["private"]["gloss_key"][identifier])},
            "baseline_gloss_id": {identifier: block["private"]["baseline_gloss_id"][identifier]},
            "case_status": {identifier: record["case_status"]},
            "occurrence_id": case["occurrence_id"],
            "source_case": copy.deepcopy(source),
            "seed": block["public_nonce"],
            "public_nonce": block["public_nonce"],
            "presentation_nonce": block["public_nonce"],
            "presentation_sha256": block["presentation_sha256"],
            "presentation_hash_policy": block["presentation_hash_policy"],
            "canonical_lemma": case["canonical_lemma"],
        }
        trusted = bool(qa_plan is not None and trusted_draw_sha256 is not None)
        case["qa_trusted"] = trusted
        if qa_plan is not None and not trusted:
            case["qa_diagnostic"] = {
                "reason": "untrusted_draw",
                "random": identifier in diagnostic_random,
                "targeted": identifier in diagnostic_targeted,
                "overlap": identifier in (diagnostic_random & diagnostic_targeted),
            }
        if trusted and identifier in random_set:
            case["qa_random"] = True
        if trusted and identifier in targeted_only:
            case["targeted_qa"] = True
            case["qa_targeted"] = True
            case["qa_role"] = "targeted"
        if trusted and identifier in overlap:
            case["qa_overlap"] = True
        resolution = resolutions.get(identifier)
        if resolution is not None:
            case["qa_resolution"] = copy.deepcopy(resolution)
            case["finality"] = resolution["finality"]
            if resolution["unresolved"]:
                case["response"] = None
                case["label_final"] = False
                case["label_source"] = "unresolved"
                case["exclusion_reason"] = resolution["reason"]
            else:
                case["response"] = copy.deepcopy(resolution["final_record"])
                case["label_final"] = True
                case["label_source"] = "adjudication" if resolution["adjudicated"] \
                    else "reviewer_agreement"
                case["exclusion_reason"] = None
        else:
            case["qa_resolution"] = None
            case["response"] = copy.deepcopy(record)
            case["finality"] = record["finality"]
            case["exclusion_reason"] = record["exclusion_reason"]
            if record["finality"] == "final":
                case["label_final"] = True
                case["label_source"] = "teacher"
            else:
                # Do not let an ordinary exclusion look like unresolved QA.
                case["label_final"] = None
                case["label_source"] = record["finality"]
        output.append(case)
    if output:
        output[0]["_shared_presentation"] = _presentation_object(block)
    return output


def evaluation_bundle(block, responses, reviewer_responses=None, adjudications=None,
                      qa_plan=None, expected_teacher=None, expected_reviewer=None,
                      random_ids=(), targeted_ids=(), trusted_draw_sha256=None,
                      expected_adjudicator=None):
    """Return an evaluator-consumable block, batch and presentation envelope."""
    if expected_teacher is None:
        raise ValueError("Approved teacher identity pin is required for evaluator bundles")
    cases = evaluation_cases(
        block, responses, reviewer_responses=reviewer_responses,
        adjudications=adjudications, qa_plan=qa_plan,
        expected_teacher=expected_teacher, expected_reviewer=expected_reviewer,
        random_ids=random_ids, targeted_ids=targeted_ids,
        trusted_draw_sha256=trusted_draw_sha256,
        expected_adjudicator=expected_adjudicator)
    presentation = _presentation_object(block)
    batch = validate_batch(
        block, responses, expected_teacher=expected_teacher,
        expected_reviewer=expected_reviewer, random_ids=random_ids,
        targeted_ids=targeted_ids, qa_plan=qa_plan,
        reviewer_responses=reviewer_responses, adjudications=adjudications,
        trusted_draw_sha256=trusted_draw_sha256,
        expected_adjudicator=expected_adjudicator)
    for case in cases:
        response = case.get("response")
        if response is not None:
            _validate_record_presentation(response, presentation, "Case")
    evaluator_block = {
        "schema": SCHEMA,
        "seed": block["public_nonce"],
        "public_nonce": block["public_nonce"],
        "presentation_nonce": block["public_nonce"],
        "presentation_sha256": block["presentation_sha256"],
        "presentation_hash_policy": block["presentation_hash_policy"],
        "presentation_cases": copy.deepcopy(presentation["cases"]),
        "public_cases": copy.deepcopy(presentation["cases"]),
        "cases": copy.deepcopy(presentation["cases"]),
        "blind_to_predictions": True,
        "private": {
            "source_case": copy.deepcopy(block["private"]["source_case"]),
            "gloss_key": copy.deepcopy(block["private"]["gloss_key"]),
            "baseline_gloss_id": copy.deepcopy(block["private"]["baseline_gloss_id"]),
            "case_status": copy.deepcopy(block["private"]["case_status"]),
        },
    }
    return {
        "schema": "lexiread-wsd-evaluator-bundle-v2",
        "block": evaluator_block,
        "validated_batch": batch,
        "cases": cases,
        "presentation": presentation,
        "presentation_cases": presentation["cases"],
        "public_nonce": presentation["public_nonce"],
        "presentation_nonce": presentation["presentation_nonce"],
        "presentation_sha256": presentation["presentation_sha256"],
        "presentation_hash_policy": presentation["presentation_hash_policy"],
        "qa": batch["qa"],
        "qa_diagnostic": batch["qa_diagnostic"],
        "qa_diagnostic_mode": batch["qa_diagnostic_mode"],
        "resolutions": batch["resolutions"],
        "final_labels": batch["final_labels"],
        "final_records": batch["final_records"],
        "input_sha256": block["input_sha256"],
        "block_sha256": block["block_sha256"],
    }


__all__ = [
    "AI_PIN_FIELDS",
    "CASE_STATUSES",
    "JUDGEABLE_STATUSES",
    "PRESENTATION_HASH_POLICY",
    "PRESENTATION_SCHEMA",
    "QA_PLAN_SCHEMA",
    "SCHEMA",
    "VERDICTS",
    "compare_qa",
    "draw_qa",
    "evaluation_bundle",
    "evaluation_cases",
    "input_sha256",
    "make_qa_plan",
    "make_review_block",
    "make_review_block_from_bundle",
    "partition_qa",
    "resolve_qa",
    "reviewer_view",
    "teacher_view",
    "validate_adjudicator_contract",
    "validate_batch",
    "validate_inventory_bundle_gate",
    "validate_model_identity",
    "validate_qa_plan",
    "validate_response",
    "validate_responses",
    "validate_reviewer_contract",
    "verify_block_inputs",
]