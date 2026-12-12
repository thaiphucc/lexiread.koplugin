#!/usr/bin/env python3
"""Validate and summarize matched v2 synthetic page benchmarks.

The report contract keeps the immutable baseline painted frame separate from
WSD work. Baseline ordinals come from the complete baseline paint before
context extraction, inventory lookup, sampling, or scoring. A lone sampled
occurrence therefore still overflows when its original full-page ordinal is
greater than the scoring cap.

Synthetic reports never become physical-reader evidence. A physical claim
requires the real KOReader render probe, and emulated/desktop timings are
reported separately. The launcher and this validator also fail closed on
missing fit evidence, unbound batch comparisons, and unmatched retained memory.
"""
import argparse
import copy
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.percentiles import summarize  # noqa: E402
from tools.lesk.sample import file_sha256, write_json  # noqa: E402

SCHEMA = "lexiread-wsd-page-benchmark-v2"
SUMMARY_SCHEMA = "lexiread-wsd-native-summary-v2"
POLICIES = ("confidence", "top_score")
ENVIRONMENTS = ("desktop", "arm_emulated", "physical")
FINAL_SPLITS = {"final", "holdout", "locked_final", "final_holdout"}
DEFAULT_MAX_SCORES = 12
HEAP_BUDGET_KIB = 512.0
SENSE_DATA_BUDGET_BYTES = 131072
MIN_WARM_SAMPLES = 200
MIN_AB_PAIRS = 8
COLD_EVIDENCE = "first_adapter_and_page_use_after_module_load"
RENDER_EVIDENCE = "native_render"
SYNTHETIC_RENDER_EVIDENCE = "synthetic_dispatcher"
FALLBACK_REASONS = {
    "overflow", "fit", "unfit", "fit_unmeasurable", "fit_evidence_invalid",
    "fit_evidence_unbound", "fit_evidence_missing", "no_context", "no_senses",
    "no_lemma", "no_candidates", "weak_signal", "non_positive_score",
    "below_min_score", "below_min_margin", "tie", "invalid_target_byte",
    "invalid_score", "invalid_scores", "missing_inventory", "baseline",
    "same_gloss", "policy_default", "abstain",
}
FIT_REASONS = {"fit", "fit_unmeasurable", "fit_evidence_invalid",
               "fit_evidence_unbound", "fit_evidence_missing", "unfit"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _finite_number(value, label, *, nonnegative=True):
    _require(isinstance(value, (int, float)) and not isinstance(value, bool),
             f"{label} must be numeric")
    value = float(value)
    _require(math.isfinite(value), f"{label} must be finite")
    _require(not nonnegative or value >= 0, f"{label} must be non-negative")
    return value


def _sample_list(value, label, minimum=1):
    _require(isinstance(value, list) and len(value) >= minimum,
             f"{label} needs at least {minimum} samples"
             + (f"; {MIN_WARM_SAMPLES} warm rounds required" if minimum == MIN_WARM_SAMPLES else ""))
    for index, sample in enumerate(value):
        _finite_number(sample, f"{label}[{index}]")
    return value


def _id_list(value, label):
    _require(isinstance(value, list) and all(isinstance(item, str) and item for item in value),
             f"{label} must be a list of non-empty occurrence IDs")
    _require(len(set(value)) == len(value), f"{label} contains duplicate occurrence IDs")
    return value


def _stats(samples, signed=False):
    result = summarize(samples, signed=signed)
    result["p50_ms"] = result["median_ms"]
    return result


def _same_members(left, right):
    return len(left) == len(right) and set(left) == set(right)


def _validate_environment(environment):
    _require(isinstance(environment, dict), "environment must be an object")
    kind = environment.get("kind")
    _require(kind in ENVIRONMENTS, f"Unknown benchmark environment: {kind}")
    _require(kind != "physical",
             "synthetic page reports cannot establish physical render probe evidence")
    _require(environment.get("physical") is False,
             "non-physical environment cannot claim physical hardware")
    _require(environment.get("native_render") is not True,
             "synthetic page reports cannot establish native render evidence")
    _require(isinstance(environment.get("target_isa_parity"), bool),
             "environment must state whether target-ISA parity was executed")
    _require(isinstance(environment.get("host"), str) and environment["host"],
             "environment host is required")
    _require(isinstance(environment.get("runtime"), str) and environment["runtime"],
             "environment runtime identity is required")
    return kind


def _validate_config(config):
    _require(isinstance(config, dict), "config must be an object")
    cap = config.get("max_scores_per_page")
    _require(isinstance(cap, int) and not isinstance(cap, bool) and 0 < cap <= DEFAULT_MAX_SCORES,
             f"max_scores_per_page must be in 1..{DEFAULT_MAX_SCORES}")
    trials = config.get("page_trials")
    _require(isinstance(trials, int) and trials >= MIN_AB_PAIRS,
             f"each page needs at least {MIN_AB_PAIRS} interleaved A/B pairs (eight A/B minimum)")
    warm = config.get("scorer_warm")
    _require(isinstance(warm, int) and warm >= MIN_WARM_SAMPLES,
             f"each page needs at least {MIN_WARM_SAMPLES} warm rounds")
    return cap


def _validate_resources(resources, cap):
    _require(isinstance(resources, dict), "resources must be an object")
    module_load = _finite_number(resources.get("module_load_ms"), "resources.module_load_ms")
    first_preparation = _finite_number(resources.get("first_preparation_ms"),
                                       "resources.first_preparation_ms")
    _require(resources.get("cold_measurement") == COLD_EVIDENCE,
             "cold first-use measurement evidence is required")
    baseline = _finite_number(resources.get("baseline_heap_after_gc_kib"),
                              "resources.baseline_heap_after_gc_kib")
    variant = _finite_number(resources.get("variant_heap_after_gc_kib"),
                             "resources.variant_heap_after_gc_kib")
    harness_value = resources.get("harness_added_kib")
    for alias in ("harness_after_gc_kib", "harness_heap_after_gc_kib"):
        if harness_value is None:
            harness_value = resources.get(alias)
    harness = _finite_number(harness_value, "resources.harness_added_kib")
    _require(variant >= 0 and baseline >= 0 and harness >= 0,
             "heap accounting must be non-negative")
    baseline_objects = resources.get("baseline_retained_objects")
    variant_objects = resources.get("variant_retained_objects")
    input_objects = resources.get("input_objects")
    _require(isinstance(baseline_objects, int) and baseline_objects >= 0
             and baseline_objects == variant_objects,
             "baseline and variant must have the same retained baseline objects")
    _require(isinstance(input_objects, int) and input_objects >= 0,
             "memory accounting must state retained input objects")
    _require(input_objects == baseline_objects,
             "baseline and variant must retain the same input objects")
    harness_objects = resources.get("harness_objects")
    _require(isinstance(harness_objects, int) and harness_objects >= 0,
             "memory accounting must state harness-added objects")
    module_heap = resources.get("module_heap_after_gc_kib")
    if module_heap is not None:
        _finite_number(module_heap, "resources.module_heap_after_gc_kib")
    if "sense_data_bytes" in resources:
        _require(isinstance(resources["sense_data_bytes"], int)
                 and 0 <= resources["sense_data_bytes"] <= SENSE_DATA_BUDGET_BYTES,
                 "sense data exceed the 128 KiB budget")
    return {"baseline": baseline, "variant": variant, "harness": harness,
            "module_load_ms": module_load, "first_preparation_ms": first_preparation,
            "baseline_objects": baseline_objects, "variant_objects": variant_objects,
            "input_objects": input_objects, "harness_objects": harness_objects,
            "cap": cap}


def _validate_trials(page, baseline_ids, cap):
    trials = page.get("trials")
    _require(isinstance(trials, list) and len(trials) >= MIN_AB_PAIRS,
             f"each page needs at least {MIN_AB_PAIRS} interleaved A/B pairs (eight A/B minimum)")
    orders = set()
    checked = []
    for index, trial in enumerate(trials):
        _require(isinstance(trial, dict), f"trial {index + 1} must be an object")
        _require(trial.get("order") in {"AB", "BA"},
                 f"trial {index + 1} must record AB or BA order")
        orders.add(trial["order"])
        for key in ("baseline_painted_ids", "variant_painted_ids"):
            ids = _id_list(trial.get(key), f"trial {index + 1} {key}")
            _require(ids == baseline_ids,
                     f"trial {index + 1} changed painted occurrence IDs")
        baseline_paint = _finite_number(trial.get("baseline_paint_ms"),
                                         f"trial {index + 1} baseline_paint_ms")
        variant_paint = _finite_number(trial.get("variant_paint_ms"),
                                       f"trial {index + 1} variant_paint_ms")
        context_ms = _finite_number(trial.get("context_ms"),
                                    f"trial {index + 1} context_ms")
        scoring_ms = _finite_number(trial.get("scoring_ms"),
                                     f"trial {index + 1} scoring_ms")
        render_fit_ms = _finite_number(trial.get("render_fit_ms"),
                                       f"trial {index + 1} render_fit_ms")
        page_work_ms = _finite_number(trial.get("page_work_ms"),
                                      f"trial {index + 1} page_work_ms")
        _finite_number(trial.get("cache_hit_ms"), f"trial {index + 1} cache_hit_ms")
        _finite_number(trial.get("cache_miss_ms"), f"trial {index + 1} cache_miss_ms")
        _require(isinstance(trial.get("cache_hit"), bool),
                 f"trial {index + 1} cache_hit must be boolean")
        _require(trial.get("baseline_work") == "baseline_surrogate"
                 and trial.get("variant_work") == "baseline_surrogate+dispatch",
                 f"trial {index + 1} must time the same baseline work in both arms")
        checked.append({
            "trial": trial.get("trial", index + 1),
            "order": trial["order"],
            "baseline_paint_ms": baseline_paint,
            "variant_paint_ms": variant_paint,
            "context_ms": context_ms,
            "scoring_ms": scoring_ms,
            "render_fit_ms": render_fit_ms,
            "page_work_ms": page_work_ms,
            "paired_paint_delta_ms": variant_paint - baseline_paint,
            "paired_page_work_delta_ms": page_work_ms - baseline_paint,
            "added_ms": context_ms + scoring_ms + render_fit_ms,
            "cache_hit": trial["cache_hit"],
            "dense": bool(page.get("dense")),
        })
    _require(orders == {"AB", "BA"}, "A/B trials must include both interleaved orders")
    _require(cap >= 1, "invalid scoring cap")
    return checked


def _validate_page(page, cap):
    _require(isinstance(page, dict), "page must be an object")
    _require(isinstance(page.get("document"), str) and page["document"],
             "page.document is required")
    _require(isinstance(page.get("page"), int) and page["page"] > 0,
             "page.page must be positive")
    _require(isinstance(page.get("layout"), str) and page["layout"],
             "page.layout is required")
    baseline_ids = _id_list(page.get("baseline_painted_ids"), "baseline_painted_ids")
    variant_ids = _id_list(page.get("variant_painted_ids"), "variant_painted_ids")
    _require(variant_ids == baseline_ids,
             "variant changed the baseline painted occurrence IDs")
    ordinals = page.get("baseline_ordinals")
    _require(isinstance(ordinals, dict), "baseline_ordinals must be an object")
    for occurrence_id in baseline_ids:
        ordinal = ordinals.get(occurrence_id)
        _require(isinstance(ordinal, int) and not isinstance(ordinal, bool) and ordinal > 0,
                 f"missing full-page baseline ordinal for {occurrence_id}")
    extra_ordinals = set(ordinals) - set(baseline_ids)
    _require(not extra_ordinals,
             "baseline_ordinals includes an occurrence that was not painted")
    _require(len({ordinals[item] for item in baseline_ids}) == len(baseline_ids),
             "full-page baseline ordinals must be unique")
    baseline_painted = page.get("baseline_painted")
    _require(isinstance(baseline_painted, int) and baseline_painted == len(baseline_ids),
             "baseline_painted must equal the number of baseline painted IDs")
    candidates = page.get("candidates")
    _require(isinstance(candidates, int) and candidates >= len(baseline_ids),
             "candidates must cover all baseline painted occurrences")

    eligible = [item for item in baseline_ids if ordinals[item] <= cap]
    overflow = [item for item in baseline_ids if ordinals[item] > cap]
    eligible_ids = _id_list(page.get("eligible_ids"), "eligible_ids")
    _require(_same_members(eligible_ids, eligible),
             "eligible IDs must be exactly the cap-eligible baseline ordinals")
    scored = _id_list(page.get("scored_ids"), "scored_ids")
    _require(set(scored) <= set(eligible),
             "actual scored IDs must be a subset of cap-eligible IDs before context extraction")
    expected_score_calls = page.get("expected_score_calls")
    actual_score_calls = page.get("actual_score_calls")
    _require(isinstance(expected_score_calls, int) and expected_score_calls >= 0,
             "expected_score_calls must be a non-negative integer")
    _require(isinstance(actual_score_calls, int) and actual_score_calls >= 0,
             "actual_score_calls must be a non-negative integer")
    _require(actual_score_calls == len(scored),
             "actual score calls must equal recorded scored IDs")
    if "cold_scored_ids" in page:
        cold_scored = _id_list(page.get("cold_scored_ids"), "cold_scored_ids")
        _require(_same_members(cold_scored, scored),
                 "cold first-use scored IDs must match actual scored IDs")
    if "expected_score_calls" in page:
        _require(expected_score_calls <= len(eligible),
                 "expected score calls cannot exceed eligible occurrences")
    overflow_fallback = _id_list(page.get("overflow_fallback_ids"),
                                 "overflow_fallback_ids")
    _require(_same_members(overflow_fallback, overflow),
             "every ordinal beyond the cap must be an overflow fallback")
    _require(page.get("overflow") == len(overflow),
             "overflow count does not match baseline ordinals")
    fit_fallback = _id_list(page.get("fit_fallback_ids"), "fit_fallback_ids")
    _require(set(fit_fallback) <= set(eligible),
             "fit fallback must be cap-eligible")
    _require(not set(fit_fallback) & set(overflow),
             "overflow occurrence cannot also be a fit fallback")
    _require(page.get("render_evidence") in {SYNTHETIC_RENDER_EVIDENCE,
                                             "synthetic_surrogate", RENDER_EVIDENCE},
             "page render evidence is required")

    trials = _validate_trials(page, baseline_ids, cap)
    cold = page.get("cold")
    _require(isinstance(cold, dict), "page.cold must be an object")
    cold_values = {}
    for key in ("preparation_ms", "context_ms", "scoring_ms", "render_fit_ms", "page_work_ms"):
        cold_values[key] = _finite_number(cold.get(key), f"cold.{key}")
    warm = page.get("warm")
    _require(isinstance(warm, dict), "page.warm must be an object")
    warm_values = {}
    for key in ("context_ms", "scoring_ms", "render_fit_ms", "page_work_ms",
                "cache_hit_ms", "cache_miss_ms"):
        warm_values[key] = list(_sample_list(warm.get(key), f"warm.{key}", MIN_WARM_SAMPLES))
    cache = page.get("cache")
    _require(isinstance(cache, dict), "page.cache must be an object")
    _require(isinstance(cache.get("hits"), int) and cache["hits"] >= 0
             and isinstance(cache.get("misses"), int) and cache["misses"] >= 0,
             "cache hits and misses must be non-negative integers")

    memory = page.get("memory")
    _require(isinstance(memory, dict), "page.memory must be an object")
    memory_values = _validate_resources({
        "module_load_ms": 0,
        "first_preparation_ms": 0,
        "cold_measurement": COLD_EVIDENCE,
        "baseline_heap_after_gc_kib": memory.get("baseline_after_gc_kib"),
        "variant_heap_after_gc_kib": memory.get("variant_after_gc_kib"),
        "harness_added_kib": memory.get("harness_added_kib",
                                         memory.get("harness_after_gc_kib")),
        "baseline_retained_objects": memory.get("baseline_retained_objects"),
        "variant_retained_objects": memory.get("variant_retained_objects"),
        "input_objects": memory.get("input_objects"),
        "harness_objects": memory.get("harness_objects"),
    }, cap)

    observer = page.get("observer_stats")
    _require(isinstance(observer, dict), "page.observer_stats must be an object")
    _require(observer.get("overflow") == len(overflow),
             "observer overflow must equal baseline overflow")
    for key in ("page_changes", "computed", "prepared_contexts",
                "reused_contexts", "cache_hits"):
        _require(isinstance(observer.get(key), int) and observer[key] >= 0,
                 f"observer_stats.{key} must be a non-negative integer")
    _require(observer["computed"] == actual_score_calls,
             "observer computed count must equal actual scored IDs")
    _require(observer["prepared_contexts"] <= actual_score_calls,
             "prepared contexts cannot exceed actual scored IDs")
    return {
        "document": page["document"], "page": page["page"], "layout": page["layout"],
        "baseline_ids": list(baseline_ids), "ordinals": dict(ordinals),
        "baseline_painted": baseline_painted, "candidates": candidates,
        "eligible_ids": list(eligible_ids), "scored_ids": list(scored),
        "actual_score_calls": actual_score_calls,
        "expected_score_calls": expected_score_calls,
        "overflow": len(overflow),
        "overflow_fallback_ids": list(overflow),
        "fit_fallback_ids": list(fit_fallback),
        "trials": trials, "cold": cold_values, "warm": warm_values,
        "cache": {"hits": cache["hits"], "misses": cache["misses"]},
        "memory": memory_values, "observer": dict(observer),
        "dense": bool(page.get("dense")),
        "render_evidence": page.get("render_evidence"),
        "result_ids": list(baseline_ids),
    }


def _validate_results(results, page_info):
    _require(isinstance(results, list), "results must be a list")
    by_id = {}
    for index, row in enumerate(results):
        _require(isinstance(row, dict), f"result {index + 1} must be an object")
        occurrence_id = row.get("candidate_id")
        _require(isinstance(occurrence_id, str) and occurrence_id,
                 f"result {index + 1} has no candidate_id")
        _require(occurrence_id not in by_id, f"duplicate result for {occurrence_id}")
        by_id[occurrence_id] = row
    _require(set(by_id) == set(page_info["baseline_ids"]),
             "results must cover exactly the baseline painted occurrence IDs")
    cap = page_info["memory"]["cap"]
    ordinals = page_info["ordinals"]
    scored_from_results = []
    for occurrence_id, row in by_id.items():
        ordinal = row.get("baseline_ordinal")
        _require(ordinal == ordinals[occurrence_id],
                 f"result baseline ordinal changed for {occurrence_id}")
        baseline = row.get("baseline_gloss")
        _require(isinstance(baseline, str), f"baseline gloss missing for {occurrence_id}")
        _require(row.get("painted") is True,
                 f"baseline painted occurrence lost paint: {occurrence_id}")
        emitted = row.get("emitted_gloss")
        _require(isinstance(emitted, str) and emitted,
                 f"emitted gloss missing for {occurrence_id}")
        score_call = row.get("score_call")
        _require(isinstance(score_call, bool),
                 f"score_call must be explicit for {occurrence_id}")
        if score_call:
            scored_from_results.append(occurrence_id)
        reason = row.get("fallback_reason")
        # Dispatch uses the empty string as the explicit JSON-safe
        # no-fallback marker on a selected replacement.
        if reason == "":
            reason = None
        if ordinal > cap:
            _require(reason == "overflow",
                     f"overflow occurrence did not fall back: {occurrence_id}")
            _require(not score_call, f"overflow occurrence was scored: {occurrence_id}")
        else:
            _require(reason != "overflow",
                     f"cap-eligible occurrence marked overflow: {occurrence_id}")
        if reason is not None:
            _require(reason in FALLBACK_REASONS,
                     f"unknown fallback reason for {occurrence_id}: {reason}")
            if reason == "same_gloss":
                _require(row.get("status") == "selected",
                         f"same-gloss occurrence must retain selected status: {occurrence_id}")
                _require(emitted == baseline,
                         f"same-gloss occurrence changed the baseline gloss: {occurrence_id}")
                _require(score_call, f"same-gloss occurrence was not scored: {occurrence_id}")
            else:
                _require(row.get("status") != "selected",
                         f"fallback occurrence reported selected: {occurrence_id}")
                label = "fit fallback" if reason == "fit" else f"{reason} fallback"
                _require(emitted == baseline,
                         f"{label} did not retain the baseline gloss: {occurrence_id}")
        if occurrence_id in page_info["fit_fallback_ids"]:
            _require(reason == "fit", f"fit fallback missing for {occurrence_id}")
            _require(row.get("fit_fallback") is True,
                     f"fit fallback not marked for {occurrence_id}")
            _require(row.get("fit_evidence") is True
                 or row.get("fit_reason") in {"fit_evidence_missing", "fit_evidence_unbound",
                                             "fit_evidence_invalid", "fit"},
                 f"fit fallback must record why it did not paint: {occurrence_id}")
            if row.get("fit_evidence") is True:
                _require(row.get("fit_evidence_kind") in {
                    "synthetic_fit_oracle", "native_measure", "explicit", None,
                }, f"unknown fit evidence kind for {occurrence_id}")
            _require(row.get("fit_reason") in FIT_REASONS,
                     f"fit fallback must record the renderer rejection: {occurrence_id}")
            _require(emitted == baseline,
                     f"fit fallback changed the painted gloss: {occurrence_id}")
            candidate = row.get("candidate_gloss", row.get("gloss"))
            _require(isinstance(candidate, str) and candidate != baseline,
                     f"fit fallback must record the rejected longer candidate: {occurrence_id}")
        if row.get("fit_fallback") is True:
            _require(reason == "fit",
                     f"fit fallback has wrong reason for {occurrence_id}")
        if row.get("changed") is True:
            _require(row.get("status") == "selected",
                     f"changed gloss must be selected: {occurrence_id}")
            _require(row.get("fit_evidence") is True,
                     f"changed gloss requires renderer-derived fit evidence: {occurrence_id}")
        elif row.get("status") == "selected" and reason is None:
            _require(emitted == baseline,
                     f"selected replacement without fit evidence: {occurrence_id}")
        if row.get("lemma") is not None:
            _require(isinstance(row["lemma"], str) and row["lemma"], "lemma must be non-empty")
        if row.get("context_id") is not None:
            _require(isinstance(row["context_id"], str) and row["context_id"],
                     "context_id must be non-empty")
    _require(set(scored_from_results) == set(page_info["scored_ids"]),
             "scored IDs must match actual score_call markers in results")
    return by_id


def validate_report(report):
    """Validate one v2 page report and return a normalized internal view.

    The input object is not mutated. Validation fails closed on painted-ID
    drift, hidden final data, ordinal-cap violations, unscored identifiers,
    missing fit evidence, and unequal cold/warm/memory accounting.
    """
    _require(isinstance(report, dict), "report must be an object")
    _require(report.get("schema") == SCHEMA, f"schema must be {SCHEMA}")
    _require(report.get("status") == "pass", "native report must pass")
    environment = _validate_environment(report.get("environment"))
    split = report.get("split")
    _require(isinstance(split, str) and split, "split is required")
    _require(split.casefold() not in FINAL_SPLITS,
             "hidden final/holdout data must not be used by the v2 probe (final/holdout)")
    _require(report.get("tuning") is False,
             "benchmark reports must not tune or use tuning data")
    policy = report.get("policy")
    _require(isinstance(policy, str) and policy, "policy is required")
    cap = _validate_config(report.get("config"))
    workload = report.get("workload")
    _require(isinstance(workload, dict) and isinstance(workload.get("id"), str) and workload["id"],
             "workload.id is required")
    resource_values = _validate_resources(report.get("resources"), cap)
    pages = report.get("pages")
    _require(isinstance(pages, list) and pages, "at least one page is required")
    page_infos = [_validate_page(page, cap) for page in pages]
    if workload.get("dense") is True:
        _require(any(page["dense"] for page in page_infos),
                 "dense workload requires at least one dense page")
    seen_pages = set()
    for info in page_infos:
        key = (info["document"], info["page"], info["layout"])
        _require(key not in seen_pages, f"duplicate page measurement: {key}")
        seen_pages.add(key)
    result_ids = [row.get("candidate_id") for row in report.get("results", [])]
    _require(len(result_ids) == len(set(result_ids)),
             "duplicate result occurrence IDs")
    all_baseline_ids = [item for info in page_infos for item in info["baseline_ids"]]
    _require(len(all_baseline_ids) == len(set(all_baseline_ids)),
             "an occurrence appears on more than one measured page")
    _require(_same_members(result_ids, all_baseline_ids),
             "results do not match the measured baseline painted IDs")
    results_by_page = {}
    for info in page_infos:
        page_results = [row for row in report["results"]
                        if row.get("candidate_id") in set(info["baseline_ids"])]
        results_by_page[(info["document"], info["page"], info["layout"])] = \
            _validate_results(page_results, info)
    return {
        "policy": policy, "environment": environment,
        "environment_detail": copy.deepcopy(report["environment"]),
        "split": split, "workload": copy.deepcopy(workload),
        "config": copy.deepcopy(report["config"]),
        "resources": resource_values, "pages": page_infos,
        "results": results_by_page, "raw": report,
    }


def _dense_summary(pages):
    dense = [page for page in pages if page["dense"]]
    if not dense:
        # A non-dense workload legitimately has no dense subset. Do not
        # fabricate percentile samples; validate_report() separately rejects
        # workload.dense=true unless at least one page is marked dense.
        return {
            "pages": 0,
            "baseline_painted": 0,
            "overflow": 0,
            "trials": 0,
            "page_work_ms": None,
            "paired_page_work_delta_ms": None,
            "added_ms": None,
        }
    dense_trials = [trial for page in dense for trial in page["trials"]]
    return {
        "pages": len(dense),
        "baseline_painted": sum(page["baseline_painted"] for page in dense),
        "overflow": sum(page["overflow"] for page in dense),
        "trials": len(dense_trials),
        "page_work_ms": _stats([trial["page_work_ms"] for trial in dense_trials]),
        "paired_page_work_delta_ms": _stats(
            [trial["paired_page_work_delta_ms"] for trial in dense_trials], signed=True),
        "added_ms": _stats([trial["added_ms"] for trial in dense_trials]),
    }


def _policy_summary(validated):
    pages = validated["pages"]
    trials = [trial for page in pages for trial in page["trials"]]
    cold = {key: _stats([page["cold"][key] for page in pages])
            for key in ("preparation_ms", "context_ms", "scoring_ms",
                        "render_fit_ms", "page_work_ms")}
    cold["page_changes"] = len(pages)
    cold["module_load_ms"] = validated["resources"]["module_load_ms"]
    cold["first_preparation_ms"] = validated["resources"]["first_preparation_ms"]
    warm = {key: _stats([sample for page in pages for sample in page["warm"][key]])
            for key in ("context_ms", "scoring_ms", "render_fit_ms",
                        "page_work_ms", "cache_hit_ms", "cache_miss_ms")}
    observer = defaultdict(int)
    for page in pages:
        for key, value in page["observer"].items():
            observer[key] += value
    memory = {
        "baseline_after_gc_kib": [page["memory"]["baseline"] for page in pages],
        "variant_after_gc_kib": [page["memory"]["variant"] for page in pages],
        "post_gc_heap_delta_kib": [page["memory"]["variant"] - page["memory"]["baseline"]
                                    for page in pages],
        "harness_added_kib": [page["memory"]["harness"] for page in pages],
        "baseline_retained_objects": [page["memory"]["baseline_objects"] for page in pages],
        "variant_retained_objects": [page["memory"]["variant_objects"] for page in pages],
        "input_objects": [page["memory"]["input_objects"] for page in pages],
        "harness_objects": [page["memory"]["harness_objects"] for page in pages],
        "budget_kib": HEAP_BUDGET_KIB,
        "within_observed_heap_budget": all(
            page["memory"]["variant"] - page["memory"]["baseline"] <= HEAP_BUDGET_KIB
            for page in pages),
        "physical_device_memory": "untested",
    }
    return {
        "pages": len(pages),
        "baseline_painted": sum(page["baseline_painted"] for page in pages),
        "candidates": sum(page["candidates"] for page in pages),
        "scored": sum(len(page["scored_ids"]) for page in pages),
        "overflow": sum(page["overflow"] for page in pages),
        "overflow_fallback_ids": [item for page in pages
                                  for item in page["overflow_fallback_ids"]],
        "fit_fallback_ids": [item for page in pages for item in page["fit_fallback_ids"]],
        "dense_pages": _dense_summary(pages),
        "cold": cold,
        "warm": warm,
        "paired_paint_delta_ms": _stats(
            [trial["paired_paint_delta_ms"] for trial in trials], signed=True),
        "paired_page_work_delta_ms": _stats(
            [trial["paired_page_work_delta_ms"] for trial in trials], signed=True),
        "added_ms": _stats([trial["added_ms"] for trial in trials]),
        "baseline_paint_ms": _stats([trial["baseline_paint_ms"] for trial in trials]),
        "variant_paint_ms": _stats([trial["variant_paint_ms"] for trial in trials]),
        "cache": {
            "hits": sum(page["cache"]["hits"] for page in pages),
            "misses": sum(page["cache"]["misses"] for page in pages),
            "counter_scope": "all adapter row requests; timings are per page",
            "hit_ms": warm["cache_hit_ms"],
            "miss_ms": warm["cache_miss_ms"],
        },
        "observer": dict(sorted(observer.items())),
        "memory": memory,
        "trials": len(trials),
    }


def _assert_matched(validated):
    first = validated[0]
    for other in validated[1:]:
        _require(other["environment"] == first["environment"]
                 and other["environment_detail"] == first["environment_detail"],
                 "benchmark environment differs between reports")
        _require(other["workload"] == first["workload"],
                 "matched reports need the same workload")
        _require(other["split"] == first["split"],
                 "matched reports need the same split")
        _require(other["config"] == first["config"],
                 "matched reports need the same configuration")
        _require(len(other["pages"]) == len(first["pages"]),
                 "matched reports need the same pages")
        for left, right in zip(first["pages"], other["pages"]):
            _require((left["document"], left["page"], left["layout"])
                     == (right["document"], right["page"], right["layout"]),
                     "matched reports need the same document/page/layout")
            _require(left["baseline_ids"] == right["baseline_ids"],
                     "matched reports need the same baseline painted occurrence IDs")
            _require(left["ordinals"] == right["ordinals"],
                     "matched reports need the same full-page baseline ordinals")
            left_results = first["results"][
                (left["document"], left["page"], left["layout"])]
            right_results = other["results"][
                (right["document"], right["page"], right["layout"])]
            _require(set(left_results) == set(right_results),
                     "matched reports need the same result occurrence IDs")
            for occurrence_id in left_results:
                _require(left_results[occurrence_id].get("baseline_gloss")
                         == right_results[occurrence_id].get("baseline_gloss"),
                         "matched reports changed the baseline gloss")


def summarize_reports(reports):
    """Validate and summarize matched baseline/policy page reports.

    Cold first-use samples stay separate from warm rounds; every A/B trial
    uses the same baseline work in both arms and identical painted IDs.
    """
    _require(isinstance(reports, (list, tuple)) and reports,
             "at least one report is required")
    validated = [validate_report(report) for report in reports]
    _assert_matched(validated)
    grouped = defaultdict(list)
    for item in validated:
        grouped[item["policy"]].append(item)
    policies = {}
    for policy, group in sorted(grouped.items()):
        merged = dict(group[0])
        merged["pages"] = [page for item in group for page in item["pages"]]
        merged["results"] = {key: value for item in group
                             for key, value in item["results"].items()}
        policies[policy] = _policy_summary(merged)
    environment = validated[0]["environment"]
    return {
        "schema": SUMMARY_SCHEMA,
        "desktop_only": environment == "desktop",
        "environment": environment,
        "physical_reader": "untested",
        "target_isa_parity": (
            "declared_unverified" if validated[0]["environment_detail"].get("target_isa_parity")
            else "untested"),
        "native_integration": {
            "production_overlay_hook": False,
            "shared_dispatcher_required": True,
            "unmodified_production_paint": True,
            "harness_adds": "synthetic baseline frame, policy dispatcher, timing, cache and GC accounting",
            "device_gate": "unverified without a physical reader",
            "note": "A replacement that changes painted IDs must fall back to the baseline gloss; "
                    "synthetic fit oracles are not physical paint evidence.",
        },
        "arm_preflight": {
            "desktop_runtime": "WSL LexiRead-Test, KOReader v2026.07.1, LuaJIT 2.1.1783773675 (x86-64)",
            "paperwhite_5": "untested: no firmware/ABI candidate",
            "kobo": "untested: no specific model, firmware, ABI or runtime pinned",
            "arm_luajit_sysroot": "unavailable",
            "qemu_user": "unavailable: qemu-arm, qemu-aarch64 and qemu-arm-static not found",
            "emulator": "unavailable: adb, Android emulator, clang, gcc and make not found",
            "arm_functional_parity": "not run",
            "arm_timing": "not run",
            "physical_device": "untested",
            "note": "x86-64 WSL results are desktop evidence only; they are not ARM, Paperwhite 5, Kobo, "
                    "or physical-reader evidence. No emulator timing proves physical equivalence.",
        },
        "split": validated[0]["split"],
        "workload": copy.deepcopy(validated[0]["workload"]),
        "config": copy.deepcopy(validated[0]["config"]),
        "policies": policies,
        "policy_order": sorted(policies),
        "budgets": {
            "sense_data_bytes": SENSE_DATA_BUDGET_BYTES,
            "heap_kib": HEAP_BUDGET_KIB,
            "max_scores_per_page": DEFAULT_MAX_SCORES,
            "physical_device_2ms_p95_gate": "unverified",
        },
    }


def _deterministic_ranking(ranking):
    _require(isinstance(ranking, list), "ranking must be a list")
    if not ranking:
        return []
    normalized = []
    for index, row in enumerate(ranking):
        _require(isinstance(row, dict), f"ranking[{index}] must be an object")
        sense_id = row.get("sense_id")
        gloss = row.get("gloss")
        score = row.get("score")
        _require(isinstance(sense_id, str) and sense_id,
                 "ranked sense_id is required")
        _require(isinstance(gloss, str), "ranked gloss is required")
        _require(isinstance(score, (int, float)) and not isinstance(score, bool)
                 and math.isfinite(float(score)), "ranked score must be finite")
        normalized.append({"sense_id": sense_id, "gloss": gloss, "score": float(score)})
    normalized.sort(key=lambda row: (-row["score"], row["sense_id"]))
    return normalized


def _expected_decision(batch_row, config):
    cap = config.get("max_scores_per_page", DEFAULT_MAX_SCORES)
    ordinal = batch_row.get("baseline_ordinal")
    if ordinal is not None:
        _require(isinstance(ordinal, int) and ordinal > 0,
                 "baseline_ordinal must be positive")
        if ordinal > cap:
            return {"status": "baseline", "fallback_reason": "overflow"}
    if batch_row.get("fit_fallback") is True or batch_row.get("fit") is False \
            or batch_row.get("replacement_fits") is False:
        return {"status": "baseline", "fallback_reason": "fit"}
    if batch_row.get("fallback_reason") in FALLBACK_REASONS \
            and batch_row.get("fallback_reason") != "same_gloss" \
            and batch_row.get("status") != "selected":
        return {"status": "baseline", "fallback_reason": batch_row["fallback_reason"]}
    ranking = _deterministic_ranking(batch_row.get("ranking", []))
    if not ranking:
        return {"status": "baseline", "fallback_reason": "no_senses"}
    policy = config.get("policy")
    if policy not in POLICIES:
        raise ValueError(f"Unsupported v2 policy: {policy}")
    if policy == "top_score":
        best = ranking[0]
        return {"status": "selected", "sense_id": best["sense_id"],
                "gloss": best["gloss"]}
    min_score = config.get("min_score")
    min_margin = config.get("min_margin")
    _require(isinstance(min_score, (int, float))
             and isinstance(min_margin, (int, float)),
             "confidence policy requires min_score and min_margin")
    best = ranking[0]
    second = ranking[1]["score"] if len(ranking) > 1 else 0.0
    margin = best["score"] - second
    if best["score"] <= 0 or best["score"] < min_score:
        return {"status": "baseline", "fallback_reason": "weak_signal"}
    if margin <= 1e-12 * max(1.0, abs(best["score"])) or margin < min_margin:
        return {"status": "baseline", "fallback_reason": "tie"}
    return {"status": "selected", "sense_id": best["sense_id"],
            "gloss": best["gloss"]}


def native_results(report, policy=None):
    """Return the native rows from a validated report, not a caller payload.

    Rows stay in the report's original order so a batch payload can be bound
    to exactly the same occurrence sequence.
    """
    _require(isinstance(report, dict), "report must be an object")
    validated = validate_report(report)
    by_id = {}
    for page in validated["pages"]:
        key = (page["document"], page["page"], page["layout"])
        by_id.update(validated["results"][key])
    rows = []
    for raw in report["results"]:
        row = by_id[raw.get("candidate_id")]
        if policy is None or row.get("policy") in (None, policy):
            rows.append(row)
    return rows


def compare_batch(native, batch, config):
    """Compare native emitted decisions with the shared batch policy.

    ``native`` must be the native report's own result rows. ``main`` enforces
    that binding; direct callers must pass the report rows themselves.
    """
    _require(isinstance(native, list) and isinstance(batch, list),
             "native and batch must be lists")
    _require(isinstance(config, dict), "config must be an object")
    by_id = {}
    for row in batch:
        _require(isinstance(row, dict) and isinstance(row.get("candidate_id"), str),
                 "batch candidate_id is required")
        _require(row["candidate_id"] not in by_id,
                 f"duplicate batch candidate {row['candidate_id']}")
        by_id[row["candidate_id"]] = row
    _require(len(by_id) == len(batch), "duplicate batch candidate IDs")
    _require([row.get("candidate_id") for row in native]
             == [row.get("candidate_id") for row in batch],
             "native and batch occurrence IDs/order differ")
    for native_row, batch_row in zip(native, batch):
        expected = _expected_decision(batch_row, config)
        baseline = batch_row.get("baseline_gloss")
        _require(isinstance(baseline, str),
                 f"baseline gloss missing for {batch_row['candidate_id']}")
        emitted = native_row.get("emitted_gloss")
        if expected["status"] == "selected":
            native_reason = native_row.get("fallback_reason")
            if native_reason == "":
                native_reason = None
            # A selected gloss equal to the baseline is a same-gloss outcome,
            # not a replacement; the batch resolver records it explicitly.
            same_gloss = (native_reason == "same_gloss"
                          and expected["gloss"] == baseline
                          and emitted == baseline)
            if native_row.get("status") != "selected" \
                    or native_row.get("sense_id") != expected["sense_id"] \
                    or emitted != expected["gloss"] \
                    or (native_reason is not None and not same_gloss):
                raise ValueError(
                    f"Native and batch decisions differ: {batch_row['candidate_id']}")
        else:
            actual_reason = native_row.get("fallback_reason")
            if actual_reason == "":
                actual_reason = None
            if native_row.get("status") == "selected" \
                    or actual_reason != expected["fallback_reason"] \
                    or emitted != baseline:
                raise ValueError(
                    f"Native and batch decisions differ: {batch_row['candidate_id']}")
    return len(native)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, action="append", required=True,
                        help="passing v2 page report; repeat for each policy/environment")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--batch", type=Path, action="append", default=[],
                        help="optional batch decisions JSON for native/batch parity")
    parser.add_argument("--batch-policy", action="append", default=[],
                        help="policy name matching each --batch")
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(f"Refusing to overwrite native summary: {args.out}")
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in args.report]
    result = summarize_reports(reports)
    result["source_sha256"] = {str(path): file_sha256(path) for path in args.report}
    if args.batch:
        _require(len(args.batch) == len(args.batch_policy),
                 "each --batch needs a --batch-policy")
        comparisons = {}
        for path, policy in zip(args.batch, args.batch_policy):
            payload = json.loads(path.read_text(encoding="utf-8"))
            batch = payload.get("batch") if isinstance(payload, dict) else None
            _require(batch is not None, "batch JSON must contain a batch array")
            report = next((item for item in reports
                           if item.get("policy") == policy), None)
            _require(report is not None,
                     f"no native report for batch policy {policy}")
            config = dict(report["config"])
            config["policy"] = policy
            # Bind to the native rows from --report, never a separate array
            # supplied alongside the batch.
            comparisons[policy] = compare_batch(native_results(report), batch, config)
        result["native_batch_matches"] = comparisons
    write_json(args.out, result)
    print(f"WSD NATIVE V2 SUMMARY policies={len(result['policies'])} "
          f"pages={sum(item['pages'] for item in result['policies'].values())}")


if __name__ == "__main__":
    main()