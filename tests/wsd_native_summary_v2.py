import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.native_summary_v2 import (  # noqa: E402
    COLD_EVIDENCE,
    compare_batch,
    native_results,
    summarize_reports,
    validate_report,
)

POLICIES = ("confidence", "top_score")


def painted_ids(count, prefix="occ"):
    return [f"{prefix}-{index}" for index in range(1, count + 1)]


def make_page(policy, count=16, *, document="synthetic-book", number=1,
              layout="28/175/430x620"):
    ids = painted_ids(count)
    ordinals = {occurrence_id: index for index, occurrence_id in enumerate(ids, 1)}
    overflow = ids[12:]
    eligible = ids[:12]
    scored = list(eligible)
    trials = []
    for trial in range(1, 9):
        order = "AB" if trial % 2 == 0 else "BA"
        trials.append({
            "trial": trial,
            "order": order,
            "baseline_painted_ids": list(ids),
            "variant_painted_ids": list(ids),
            "baseline_paint_ms": 4.0 + trial / 100,
            "variant_paint_ms": 4.2 + trial / 100,
            "context_ms": 0.2,
            "scoring_ms": 0.3,
            "render_fit_ms": 0.4,
            "page_work_ms": 4.9 + trial / 100,
            "cache_hit_ms": 0.05,
            "cache_miss_ms": 0.3,
            "cache_hit": trial > 1,
            "baseline_work": "baseline_surrogate",
            "variant_work": "baseline_surrogate+dispatch",
        })
    return {
        "document": document,
        "page": number,
        "layout": layout,
        "baseline_painted_ids": list(ids),
        "variant_painted_ids": list(ids),
        "baseline_ordinals": ordinals,
        "candidates": count,
        "baseline_painted": count,
        "eligible_ids": list(eligible),
        "scored_ids": scored,
        "expected_score_calls": len(eligible),
        "actual_score_calls": len(scored),
        "overflow": len(overflow),
        "overflow_fallback_ids": list(overflow),
        "fit_fallback_ids": [],
        "dense": True,
        "render_evidence": "synthetic_dispatcher",
        "cold": {
            "preparation_ms": 1.5,
            "context_ms": 0.8,
            "scoring_ms": 0.7,
            "render_fit_ms": 0.6,
            "page_work_ms": 6.0,
        },
        "warm": {
            "context_ms": [0.1] * 200,
            "scoring_ms": [0.2] * 200,
            "render_fit_ms": [0.3] * 200,
            "page_work_ms": [4.5] * 200,
            "cache_hit_ms": [0.05] * 200,
            "cache_miss_ms": [0.3] * 200,
        },
        "cache": {"hits": 200, "misses": 12},
        "trials": trials,
        "memory": {
            "baseline_after_gc_kib": 100.0,
            "variant_after_gc_kib": 130.0,
            "harness_after_gc_kib": 12.0,
            "baseline_retained_objects": 40,
            "variant_retained_objects": 40,
            "input_objects": 40,
            "harness_objects": 3,
        },
        "observer_stats": {
            "page_changes": 1,
            "computed": 12,
            "prepared_contexts": 12,
            "reused_contexts": 0,
            "cache_hits": 200,
            "overflow": len(overflow),
        },
    }


def report(policy="confidence", **overrides):
    value = {
        "schema": "lexiread-wsd-page-benchmark-v2",
        "status": "pass",
        "environment": {
            "kind": "desktop",
            "host": "synthetic-test-host",
            "runtime": "synthetic-luajit",
            "physical": False,
            "target_isa_parity": False,
            "native_render": False,
            "render_path": "synthetic_surrogate",
            "measurement_evidence": "synthetic_dispatcher",
        },
        "split": "synthetic",
        "tuning": False,
        "policy": policy,
        "config": {
            "max_scores_per_page": 12,
            "page_trials": 8,
            "scorer_warm": 200,
            "min_score": 1,
            "min_margin": 1,
        },
        "workload": {"id": "synthetic-page-v2", "dense": True},
        "resources": {
            "module_load_ms": 2.0,
            "first_preparation_ms": 1.5,
            "cold_measurement": COLD_EVIDENCE,
            "baseline_heap_after_gc_kib": 100.0,
            "variant_heap_after_gc_kib": 130.0,
            "harness_heap_after_gc_kib": 12.0,
            "baseline_retained_objects": 40,
            "variant_retained_objects": 40,
            "input_objects": 40,
            "harness_objects": 3,
        },
        "pages": [make_page(policy)],
        "results": [],
    }
    for index, occurrence_id in enumerate(painted_ids(16), 1):
        overflow = index > 12
        value["results"].append({
            "candidate_id": occurrence_id,
            "baseline_ordinal": index,
            "baseline_gloss": "default",
            "emitted_gloss": "default",
            "status": "baseline" if overflow else "selected",
            "fallback_reason": "overflow" if overflow else None,
            "painted": True,
            "score_call": not overflow,
            "fit_evidence": False,
            "fit_evidence_kind": "synthetic_fit_oracle",
        })
    value.update(overrides)
    return value


class NativeSummaryV2Tests(unittest.TestCase):
    def test_matched_ab_summary_has_cold_warm_dense_cache_and_memory(self):
        reports = [report("confidence"), report("top_score")]
        summary = summarize_reports(reports)
        self.assertEqual(summary["schema"], "lexiread-wsd-native-summary-v2")
        self.assertTrue(summary["desktop_only"])
        self.assertEqual(summary["physical_reader"], "untested")
        self.assertEqual(summary["target_isa_parity"], "untested")
        self.assertFalse(summary["native_integration"]["production_overlay_hook"])
        self.assertEqual(summary["policies"]["confidence"]["pages"], 1)
        self.assertIn("row requests", summary["policies"]["confidence"]["cache"]["counter_scope"])
        dense = summary["policies"]["confidence"]["dense_pages"]
        self.assertEqual(dense["pages"], 1)
        self.assertEqual(dense["overflow"], 4)
        self.assertEqual(dense["baseline_painted"], 16)
        self.assertEqual(dense["trials"], 8)
        self.assertEqual(dense["page_work_ms"]["count"], 8)
        self.assertIn("p50_ms", dense["paired_page_work_delta_ms"])
        for key in ("cold", "warm", "paired_page_work_delta_ms", "cache"):
            self.assertIn(key, summary["policies"]["confidence"])
        warm = summary["policies"]["confidence"]["warm"]
        for key in ("context_ms", "scoring_ms", "render_fit_ms", "page_work_ms"):
            self.assertIn("p50_ms", warm[key])
            self.assertIn("p95_ms", warm[key])
            self.assertIn("p99_ms", warm[key])
        self.assertEqual(
            summary["policies"]["confidence"]["memory"]["post_gc_heap_delta_kib"],
            [30.0])
        self.assertEqual(summary["policies"]["confidence"]["memory"]["harness_added_kib"], [12.0])
        self.assertEqual(summary["policies"]["confidence"]["overflow"], 4)

    def test_p50_p95_p99_are_reported_for_matched_ab_trials(self):
        result = summarize_reports([report()])
        policy = result["policies"]["confidence"]
        self.assertIn("p50_ms", policy["paired_page_work_delta_ms"])
        self.assertIn("p95_ms", policy["paired_page_work_delta_ms"])
        self.assertIn("p99_ms", policy["paired_page_work_delta_ms"])
        self.assertEqual(policy["paired_page_work_delta_ms"]["count"], 8)
        self.assertEqual(policy["dense_pages"]["page_work_ms"]["count"], 8)

    def test_exact_painted_id_mismatch_is_an_error(self):
        changed = report()
        changed["pages"][0]["variant_painted_ids"] = list(
            reversed(changed["pages"][0]["variant_painted_ids"]))
        with self.assertRaisesRegex(ValueError, "painted occurrence IDs"):
            validate_report(changed)
        changed = report()
        changed["pages"][0]["variant_painted_ids"][0] = "different"
        with self.assertRaisesRegex(ValueError, "painted occurrence IDs"):
            validate_report(changed)

    def test_layout_document_and_workload_must_match(self):
        changed = report("top_score")
        changed["pages"][0]["layout"] = "24/150/430x620"
        with self.assertRaisesRegex(ValueError, "same document/page/layout"):
            summarize_reports([report("confidence"), changed])
        first, second = report("confidence"), report("top_score")
        second["pages"][0]["document"] = "another-book"
        with self.assertRaisesRegex(ValueError, "same document/page/layout"):
            summarize_reports([first, second])

    def test_actual_scored_ids_are_not_inferred_from_ordinals(self):
        changed = report()
        changed["pages"][0]["scored_ids"].append("occ-13")
        with self.assertRaisesRegex(ValueError, "subset"):
            validate_report(changed)
        changed = report()
        changed["pages"][0]["scored_ids"].remove("occ-3")
        with self.assertRaisesRegex(ValueError, "actual score calls"):
            validate_report(changed)

    def test_same_work_must_be_timed_in_both_ab_arms(self):
        changed = report()
        changed["pages"][0]["trials"][0]["baseline_work"] = "painted_ids_only"
        with self.assertRaisesRegex(ValueError, "same baseline work"):
            validate_report(changed)

    def test_real_baseline_ordinal_cap_is_applied_before_scoring(self):
        changed = report()
        changed["pages"][0]["scored_ids"].append("occ-13")
        with self.assertRaisesRegex(ValueError, "subset"):
            validate_report(changed)
        changed = report()
        changed["pages"][0]["overflow_fallback_ids"] = \
            changed["pages"][0]["overflow_fallback_ids"][:-1]
        with self.assertRaisesRegex(ValueError, "overflow"):
            validate_report(changed)
        changed = report()
        changed["results"][12]["fallback_reason"] = "selected"
        with self.assertRaisesRegex(ValueError, "overflow"):
            validate_report(changed)

    def test_sampled_lone_occurrence_keeps_original_overflow_ordinal(self):
        lone = report()
        lone["pages"] = [make_page("confidence", count=1)]
        lone["pages"][0]["baseline_painted_ids"] = ["occ-13"]
        lone["pages"][0]["variant_painted_ids"] = ["occ-13"]
        lone["pages"][0]["baseline_ordinals"] = {"occ-13": 13}
        lone["pages"][0]["candidates"] = 1
        lone["pages"][0]["baseline_painted"] = 1
        lone["pages"][0]["eligible_ids"] = []
        lone["pages"][0]["scored_ids"] = []
        lone["pages"][0]["expected_score_calls"] = 0
        lone["pages"][0]["actual_score_calls"] = 0
        lone["pages"][0]["overflow"] = 1
        lone["pages"][0]["overflow_fallback_ids"] = ["occ-13"]
        lone["pages"][0]["observer_stats"].update({
            "overflow": 1, "computed": 0, "prepared_contexts": 0, "cache_hits": 0,
        })
        for trial in lone["pages"][0]["trials"]:
            trial["baseline_painted_ids"] = ["occ-13"]
            trial["variant_painted_ids"] = ["occ-13"]
        lone["results"] = [{
            "candidate_id": "occ-13",
            "baseline_ordinal": 13,
            "baseline_gloss": "default",
            "emitted_gloss": "default",
            "status": "overflow",
            "fallback_reason": "overflow",
            "painted": True,
            "score_call": False,
            "fit_evidence": False,
        }]
        validate_report(lone)
        lone["pages"][0]["scored_ids"] = ["occ-13"]
        with self.assertRaisesRegex(ValueError, "subset"):
            validate_report(lone)

    def test_two_occurrences_of_one_lemma_keep_distinct_ids_and_contexts(self):
        value = report()
        value["results"][0]["lemma"] = "bank"
        value["results"][1]["lemma"] = "bank"
        value["results"][0]["context_id"] = "bank-context-a"
        value["results"][1]["context_id"] = "bank-context-b"
        validate_report(value)
        self.assertNotEqual(value["results"][0]["candidate_id"],
                            value["results"][1]["candidate_id"])
        self.assertNotEqual(value["results"][0]["context_id"],
                            value["results"][1]["context_id"])

    def test_fit_fallback_is_required_when_replacement_would_change_ids(self):
        changed = report()
        changed["pages"][0]["fit_fallback_ids"] = ["occ-2"]
        changed["results"][1].update({
            "status": "unfit",
            "fallback_reason": "fit",
            "emitted_gloss": "default",
            "candidate_gloss": "a much longer replacement gloss",
            "fit_fallback": True,
            "fit_evidence": True,
            "fit_reason": "fit",
            "score_call": True,
        })
        validate_report(changed)
        changed["results"][1]["emitted_gloss"] = "a much longer replacement gloss"
        with self.assertRaisesRegex(ValueError, "fit fallback"):
            validate_report(changed)

    def test_changed_gloss_requires_renderer_fit_evidence(self):
        changed = report()
        changed["results"][1].update({
            "status": "selected",
            "emitted_gloss": "replacement",
            "changed": True,
            "fit_evidence": False,
        })
        with self.assertRaisesRegex(ValueError, "fit evidence"):
            validate_report(changed)
        changed["results"][1]["fit_evidence"] = True
        validate_report(changed)

    def test_memory_requires_equal_retained_baseline_and_input_objects(self):
        changed = report()
        changed["pages"][0]["memory"]["variant_retained_objects"] = 41
        with self.assertRaisesRegex(ValueError, "retained"):
            validate_report(changed)
        changed = report()
        changed["pages"][0]["memory"]["input_objects"] = 39
        with self.assertRaisesRegex(ValueError, "input objects"):
            validate_report(changed)
        changed = report()
        changed["resources"]["baseline_retained_objects"] = 40
        changed["resources"]["variant_retained_objects"] = 41
        with self.assertRaisesRegex(ValueError, "retained"):
            validate_report(changed)

    def test_cold_evidence_and_samples_are_required(self):
        changed = report()
        changed["resources"]["cold_measurement"] = "warm_replay"
        with self.assertRaisesRegex(ValueError, "cold first-use"):
            validate_report(changed)
        result = summarize_reports([report()])["policies"]["confidence"]
        self.assertEqual(result["cold"]["context_ms"]["count"], 1)
        self.assertEqual(result["warm"]["context_ms"]["count"], 200)
        self.assertNotEqual(result["cold"]["context_ms"]["p50_ms"],
                            result["warm"]["context_ms"]["p50_ms"])

    def test_short_warm_run_is_rejected(self):
        changed = report()
        changed["pages"][0]["warm"]["scoring_ms"] = [0.1] * 199
        with self.assertRaisesRegex(ValueError, "200 warm"):
            validate_report(changed)
        changed = report()
        changed["pages"][0]["trials"] = changed["pages"][0]["trials"][:7]
        with self.assertRaisesRegex(ValueError, "eight A/B"):
            validate_report(changed)

    def test_hidden_final_or_tuning_reports_are_rejected(self):
        for split in ("final", "holdout"):
            changed = report()
            changed["split"] = split
            with self.assertRaisesRegex(ValueError, "final|holdout|tuning"):
                validate_report(changed)
        changed = report()
        changed["tuning"] = True
        with self.assertRaisesRegex(ValueError, "tuning"):
            validate_report(changed)

    def test_environments_are_not_merged_or_promoted_to_device_claims(self):
        first, second = report("confidence"), report("top_score")
        second["environment"] = dict(second["environment"], kind="arm_emulated")
        with self.assertRaisesRegex(ValueError, "environment"):
            summarize_reports([first, second])
        physical = report()
        physical["environment"] = dict(physical["environment"],
                                       kind="physical", physical=True)
        with self.assertRaisesRegex(ValueError, "render probe"):
            validate_report(physical)
        physical["environment"].update({
            "native_render": True,
            "render_path": "production_overlay",
            "measurement_evidence": "native_render",
        })
        with self.assertRaisesRegex(ValueError, "physical render probe"):
            validate_report(physical)
        physical["pages"][0]["render_evidence"] = "native_render"
        with self.assertRaisesRegex(ValueError, "physical render probe"):
            validate_report(physical)
        claimed_native = report()
        claimed_native["environment"]["native_render"] = True
        with self.assertRaisesRegex(ValueError, "native render evidence"):
            validate_report(claimed_native)

    def test_native_decisions_match_batch_policy_and_actual_emitted_gloss(self):
        batch = [{
            "candidate_id": "a",
            "baseline_gloss": "default",
            "ranking": [
                {"sense_id": "correct", "gloss": "right", "score": 3},
                {"sense_id": "other", "gloss": "wrong", "score": 1},
            ],
        }]
        config = {"policy": "confidence", "min_score": 2, "min_margin": 1}
        native = [{
            "candidate_id": "a",
            "status": "selected",
            "sense_id": "correct",
            "emitted_gloss": "right",
            "baseline_gloss": "default",
        }]
        self.assertEqual(compare_batch(native, batch, config), 1)
        with self.assertRaisesRegex(ValueError, "decisions differ"):
            compare_batch([dict(native[0], emitted_gloss="wrong")], batch, config)
        top = dict(config, policy="top_score")
        tied = [dict(batch[0], ranking=[
            {"sense_id": "b", "gloss": "bee", "score": 0},
            {"sense_id": "a", "gloss": "aye", "score": 0},
        ])]
        selected = [{
            "candidate_id": "a",
            "status": "selected",
            "sense_id": "a",
            "emitted_gloss": "aye",
            "baseline_gloss": "default",
        }]
        self.assertEqual(compare_batch(selected, tied, top), 1)
        fallback = [{
            "candidate_id": "a",
            "status": "baseline",
            "fallback_reason": "tie",
            "emitted_gloss": "default",
            "baseline_gloss": "default",
        }]
        self.assertEqual(compare_batch(fallback, batch, config | {"min_margin": 5}), 1)

    def test_batch_comparison_uses_native_report_rows_not_payload_native(self):
        value = report()
        value["results"][0]["status"] = "selected"
        value["results"][0]["emitted_gloss"] = "default"
        self.assertEqual(native_results(value)[0]["candidate_id"], "occ-1")
        self.assertEqual(len(native_results(value)), 16)

    def test_overflow_and_fit_fallback_are_part_of_batch_comparison(self):
        batch = [{
            "candidate_id": "overflow",
            "baseline_gloss": "default",
            "baseline_ordinal": 13,
            "ranking": [{"sense_id": "x", "gloss": "changed", "score": 9}],
        }]
        native = [{
            "candidate_id": "overflow",
            "status": "overflow",
            "fallback_reason": "overflow",
            "emitted_gloss": "default",
            "baseline_gloss": "default",
            "baseline_ordinal": 13,
        }]
        config = {"policy": "top_score", "max_scores_per_page": 12}
        self.assertEqual(compare_batch(native, batch, config), 1)
        with self.assertRaisesRegex(ValueError, "decisions differ"):
            compare_batch([dict(native[0], emitted_gloss="changed")], batch, config)

    def test_shared_dispatcher_same_gloss_and_no_lemma_vocabulary(self):
        value = report()
        # Keep the existing scored set intact: same-gloss is still a real
        # scored outcome, not an unscorable occurrence.
        value["results"][1].update({
            "status": "selected",
            "fallback_reason": "same_gloss",
            "emitted_gloss": "default",
            "sense_id": "occ-2",
            "changed": False,
            "score_call": True,
        })
        value["results"][2].update({
            "status": "no_senses",
            "fallback_reason": "no_lemma",
            "emitted_gloss": "default",
            "changed": False,
            "score_call": True,
        })
        validate_report(value)
        value["results"][2]["emitted_gloss"] = "wrong"
        with self.assertRaisesRegex(ValueError, "no_lemma"):
            validate_report(value)

    def test_dense_workload_must_have_a_dense_page(self):
        changed = report()
        changed["pages"][0]["dense"] = False
        with self.assertRaisesRegex(ValueError, "dense"):
            validate_report(changed)

    def test_non_dense_workload_has_explicit_empty_dense_summary(self):
        changed = report()
        changed["workload"] = {"id": "synthetic-page-v2", "dense": False}
        changed["pages"][0]["dense"] = False
        summary = summarize_reports([changed])
        dense = summary["policies"]["confidence"]["dense_pages"]
        self.assertEqual(dense["pages"], 0)
        self.assertEqual(dense["trials"], 0)
        self.assertEqual(dense["baseline_painted"], 0)
        self.assertEqual(dense["overflow"], 0)
        self.assertIsNone(dense["page_work_ms"])
        self.assertIsNone(dense["paired_page_work_delta_ms"])
        self.assertIsNone(dense["added_ms"])

    def test_cold_scored_ids_must_match_actual_scored_ids(self):
        changed = report()
        changed["pages"][0]["cold_scored_ids"] = ["occ-1"]
        with self.assertRaisesRegex(ValueError, "cold first-use"):
            validate_report(changed)

    def test_selected_replacement_without_fit_evidence_is_rejected(self):
        changed = report()
        changed["results"][1].update({
            "status": "selected",
            "emitted_gloss": "replacement",
            "changed": False,
            "fit_evidence": False,
            "score_call": True,
        })
        with self.assertRaisesRegex(ValueError, "without fit evidence"):
            validate_report(changed)

    def test_same_gloss_does_not_require_renderer_fit_evidence(self):
        changed = report()
        changed["results"][1].update({
            "status": "selected",
            "emitted_gloss": "default",
            "fallback_reason": "same_gloss",
            "changed": False,
            "fit_evidence": False,
            "score_call": True,
        })
        validate_report(changed)

    def test_fit_fallback_rejects_unknown_evidence_kind(self):
        changed = report()
        changed["pages"][0]["fit_fallback_ids"] = ["occ-2"]
        changed["results"][1].update({
            "status": "unfit",
            "fallback_reason": "fit",
            "emitted_gloss": "default",
            "candidate_gloss": "a much longer replacement gloss",
            "fit_fallback": True,
            "fit_evidence": True,
            "fit_evidence_kind": "made_up",
            "fit_reason": "fit",
            "score_call": True,
        })
        with self.assertRaisesRegex(ValueError, "evidence kind"):
            validate_report(changed)

    def test_native_batch_rejects_same_gloss_marker_for_replacement(self):
        batch = [{
            "candidate_id": "a",
            "baseline_gloss": "default",
            "ranking": [
                {"sense_id": "correct", "gloss": "right", "score": 3},
                {"sense_id": "other", "gloss": "wrong", "score": 1},
            ],
        }]
        native = [{
            "candidate_id": "a",
            "status": "selected",
            "sense_id": "correct",
            "emitted_gloss": "right",
            "baseline_gloss": "default",
            "fallback_reason": "same_gloss",
        }]
        config = {"policy": "confidence", "min_score": 2, "min_margin": 1}
        with self.assertRaisesRegex(ValueError, "decisions differ"):
            compare_batch(native, batch, config)

    def test_report_is_not_mutated(self):
        value = report()
        snapshot = copy.deepcopy(value)
        summarize_reports([value])
        self.assertEqual(value, snapshot)


if __name__ == "__main__":
    unittest.main()
