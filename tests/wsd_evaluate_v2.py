import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd import identity_v2
from tools.wsd.evaluate_v2 import (EVALUATOR_SOURCE_PATHS, cap_status, evaluate_paired, freeze_guard,
                                    full_page_ordinal)
from tools.wsd.study_v2 import content_sha256 as study_content_sha256, passage_fingerprints
from tools.wsd.capture_index_identity import capture_index_digest
from tools.wsd.inventory_v2 import _digest, write_inventory_bundle
from wsd_identity_v2 import commit_all, make_repo, runtime_fixture


_BASELINE = object()


def make_case(case_id, baseline="default", alternatives=("alt",),
              baseline_verdict="accept", alternative_verdicts=None, *,
              status="clear", book="book-a", lemma="lemma", weight=1,
              ordinal=1, page="page-1", stratum="representative",
              missing_output=False, omit=(), unjudgeable=(), split=None,
              targeted_qa=False, phase=1, extra=None):
    glosses = [{"gloss_id": "G1", "text": baseline}]
    gloss_key = {"G1": {"text": baseline, "sources": [
        {"role": "baseline", "sense_id": f"{lemma}-base"}]}}
    verdicts = {"G1": baseline_verdict}
    alternatives = list(alternatives)
    for index, text in enumerate(alternatives, 2):
        gloss_id = f"G{index}"
        if isinstance(alternative_verdicts, dict):
            verdict = alternative_verdicts.get(gloss_id, "reject")
        elif alternative_verdicts is None:
            verdict = "reject"
        else:
            verdict = alternative_verdicts[index - 2]
        glosses.append({"gloss_id": gloss_id, "text": text})
        gloss_key[gloss_id] = {"text": text, "sources": [
            {"role": "candidate", "sense_id": f"{lemma}-sense-{index}"}]}
        verdicts[gloss_id] = verdict
    for gloss_id in unjudgeable:
        verdicts[gloss_id] = "unjudgeable"
    for gloss_id in omit:
        verdicts.pop(gloss_id, None)
    accepted = sorted(gloss_id for gloss_id, verdict in verdicts.items()
                      if verdict == "accept")
    case = {
        "case_id": case_id,
        "book": book,
        "lemma": lemma,
        "sample_weight": weight,
        "stratum": stratum,
        "frame": {"page": page, "full_page_ordinal": ordinal,
                  "stratum": stratum},
        "glosses": glosses,
        "private": {"gloss_key": {case_id: gloss_key}},
        "response": {
            "case_id": case_id,
            "case_status": status,
            "verdicts": verdicts,
            "accepted_gloss_ids": [] if missing_output else accepted,
            "missing_output": missing_output,
        },
        "targeted_qa": targeted_qa,
        "phase": phase,
    }
    if split is not None:
        case["split"] = split
    if extra:
        case.update(extra)
    return case


def baseline_text(case):
    return case["glosses"][0]["text"]


def alternative_text(case, index=1):
    return case["glosses"][index]["text"]


def emission(case, policy, gloss, reason=None, **extra):
    row = {"candidate_id": case["case_id"], "case_id": case["case_id"],
           "policy": policy, "gloss": gloss, "emitted_gloss": gloss,
           "baseline_gloss": baseline_text(case),
           "changed": gloss != baseline_text(case), "painted": True,
           "candidate_lemma": None}
    if policy == "baseline":
        row["status"] = "baseline"
        row["fallback_reason"] = "baseline"
    else:
        row["candidate_lemma"] = "lemma"
        if reason in {"overflow", "weak_signal", "tie", "no_senses", "no_candidates",
                      "invalid_score", "invalid_scores", "fit", "unfit",
                      "unfit_replacement", "missing_context", "no_context"}:
            row["status"] = "unfit" if reason in {"fit", "unfit", "unfit_replacement"} else reason
            row["fallback_reason"] = reason
            if reason in {"fit", "unfit", "unfit_replacement"}:
                row["fit_fallback"] = True
            if reason == "overflow":
                row["candidate_lemma"] = None
        elif reason == "same_gloss" or (reason is None and gloss == baseline_text(case)):
            row["status"] = "selected"
            row["fallback_reason"] = "same_gloss"
        else:
            row["status"] = "selected"
            if reason is not None:
                row["fallback_reason"] = reason
    if row["status"] == "selected" and row["changed"]:
        row["sense_id"] = extra.get("sense_id", "synthetic-sense")
    row.update(extra)
    return row


def arms(case, confidence_gloss=_BASELINE, top_gloss=_BASELINE,
         confidence_reason=None, top_reason=None, **extra):
    baseline = baseline_text(case)
    if confidence_gloss is _BASELINE:
        confidence_gloss = baseline
    if top_gloss is _BASELINE:
        top_gloss = baseline
    return [
        emission(case, "baseline", baseline, "baseline",
                  **copy.deepcopy(extra.get("baseline", {}))),
        emission(case, "confidence", confidence_gloss, confidence_reason,
                  **copy.deepcopy(extra.get("confidence", {}))),
        emission(case, "top", top_gloss, top_reason,
                  **copy.deepcopy(extra.get("top", {}))),
    ]


def ranked(*rows):
    return [{"sense_id": sense_id, "gloss": gloss, "score": score}
            for sense_id, gloss, score in rows]


class PairedEvaluationTests(unittest.TestCase):
    def test_default_correct_and_alternative_correct(self):
        case = make_case("c1", baseline_verdict="accept",
                         alternative_verdicts={"G2": "accept"})
        predictions = arms(case, confidence_gloss=alternative_text(case),
                           top_gloss=alternative_text(case))
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        top = report["overall"]["top"]
        self.assertEqual(top["baseline_correct"], 1)
        self.assertEqual(top["correct"], 1)
        self.assertEqual(top["replaced"], 1)
        self.assertEqual(top["replacement_precision"], 1)
        self.assertEqual(top["right_to_right"], 1)
        self.assertEqual(top["right_to_wrong"], 0)

    def test_default_correct_and_alternative_wrong(self):
        case = make_case("c1", baseline_verdict="accept",
                         alternative_verdicts={"G2": "reject"})
        predictions = arms(case, top_gloss=alternative_text(case))
        top = evaluate_paired([case], predictions, {})["overall"]["top"]
        self.assertEqual(top["right_to_wrong"], 1)
        self.assertEqual(top["wrong_to_right"], 0)
        self.assertEqual(top["correct"], 0)
        self.assertEqual(top["replacement_precision"], 0)

    def test_default_wrong_and_alternative_correct(self):
        case = make_case("c1", baseline_verdict="reject",
                         alternative_verdicts={"G2": "accept"})
        predictions = arms(case, top_gloss=alternative_text(case))
        top = evaluate_paired([case], predictions, {})["overall"]["top"]
        self.assertEqual(top["wrong_to_right"], 1)
        self.assertEqual(top["right_to_wrong"], 0)
        self.assertEqual(top["correct"], 1)
        self.assertEqual(top["net_correct_delta"], 1)

    def test_change_can_remain_wrong(self):
        case = make_case("c1", alternatives=("bad", "good"),
                         baseline_verdict="reject",
                         alternative_verdicts={"G2": "reject", "G3": "accept"})
        predictions = arms(case, top_gloss="bad")
        top = evaluate_paired([case], predictions, {})["overall"]["top"]
        self.assertEqual(top["wrong_to_wrong"], 1)
        self.assertEqual(top["changed_still_wrong"], 1)
        self.assertEqual(top["right_to_wrong"], 0)
        self.assertEqual(top["wrong_to_right"], 0)

    def test_all_rejected_is_judged_wrong(self):
        case = make_case("c1", baseline_verdict="reject",
                         alternative_verdicts={"G2": "reject"})
        predictions = arms(case, top_gloss=alternative_text(case))
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["overall"]["all_rejected"], 1)
        self.assertEqual(report["overall"]["baseline"]["correct"], 0)
        self.assertEqual(report["overall"]["top"]["correct"], 0)

    def test_omitted_verdict_excludes_jointly_even_when_not_emitted(self):
        case = make_case("c1", alternatives=("alt", "other"),
                         baseline_verdict="accept", omit=("G3",))
        predictions = arms(case, top_gloss=alternative_text(case))
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 0)
        self.assertEqual(report["case_accounting"]["jointly_excluded"], 1)
        self.assertEqual(
            report["case_accounting"]["exclusion_reasons"]["omitted_verdict"], 1)

    def test_unjudgeable_gloss_excludes_all_three_arms(self):
        case = make_case("c1", baseline_verdict="accept",
                         unjudgeable=("G2",))
        report = evaluate_paired([case], arms(case), {})
        self.assertEqual(report["overall"]["denominator"], 0)
        self.assertEqual(
            report["case_accounting"]["exclusion_reasons"]["unjudgeable_gloss"], 1)
        self.assertEqual(report["confidence"]["denominator"], 0)
        self.assertEqual(report["top"]["denominator"], 0)

    def test_missing_output_excludes_jointly(self):
        case = make_case("c1", missing_output=True)
        report = evaluate_paired([case], arms(case), {})
        self.assertEqual(report["overall"]["denominator"], 0)
        self.assertEqual(
            report["case_accounting"]["exclusion_reasons"]["missing_output"], 1)

    def test_no_candidate_fallback_is_judgeable_and_counted(self):
        case = make_case("c1", alternatives=())
        predictions = arms(case, confidence_reason="no_candidates",
                           top_reason="no_candidates")
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        confidence = report["overall"]["confidence"]
        self.assertEqual(confidence["fallbacks"], 1)
        self.assertEqual(confidence["fallback_reasons"], {"no_candidates": 1})
        self.assertEqual(confidence["correct"], 1)

    def test_missing_sense_with_judgeable_default_and_candidate_stays_paired(self):
        case = make_case("c1", status="missing_sense",
                         baseline_verdict="accept",
                         alternative_verdicts={"G2": "accept"})
        predictions = arms(case, top_gloss=alternative_text(case))
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["overall"]["missing_sense"], 1)
        self.assertEqual(report["case_accounting"]["missing_sense"], 1)
        self.assertEqual(report["overall"]["top"]["correct"], 1)

    def test_sampled_thirteenth_ordinal_stays_overflow_fallback(self):
        case = make_case("c13", ordinal=13, page="page-9")
        case["frame"]["sampled_alone"] = True
        self.assertEqual(full_page_ordinal(case), 13)
        self.assertEqual(cap_status(case), "overflow")
        predictions = arms(case, confidence_reason="overflow",
                           top_reason="overflow")
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["overall"]["top"]["fallbacks"], 1)
        self.assertEqual(report["overall"]["top"]["fallback_reasons"],
                         {"overflow": 1})
        self.assertEqual(report["overall"]["top"]["replaced"], 0)

    def test_ordinal_comes_from_frame_not_sampled_position(self):
        first = make_case("c1", ordinal=13, page="shared")
        second = make_case("c2", ordinal=2, page="shared")
        self.assertEqual([full_page_ordinal(first), full_page_ordinal(second)],
                         [13, 2])
        self.assertEqual(cap_status(first), "overflow")
        self.assertEqual(cap_status(second), "eligible")

    def test_long_unfit_candidate_retains_baseline(self):
        case = make_case("c1", baseline="short", alternatives=("a much longer gloss",))
        predictions = arms(case, confidence_reason="fit", top_reason="fit",
                           confidence={"fit_fallback": True},
                           top={"fit_fallback": True})
        report = evaluate_paired([case], predictions, {})
        top = report["overall"]["top"]
        self.assertEqual(top["replaced"], 0)
        self.assertEqual(top["correct"], 1)
        self.assertEqual(top["fallback_reasons"], {"fit": 1})
        claimed = arms(case, top_gloss=alternative_text(case),
                       top={"fit_fallback": True, "changed": True})
        with self.assertRaisesRegex(ValueError, "unfit"):
            evaluate_paired([case], claimed, {})

    def test_zero_score_tie_actual_emissions_are_accepted(self):
        case = make_case("c1", baseline_verdict="accept",
                         alternative_verdicts={"G2": "accept"})
        ranking = ranked(("lemma-sense-2", alternative_text(case), 0),
                         ("lemma-base", baseline_text(case), 0))
        predictions = arms(
            case,
            confidence_gloss=baseline_text(case), confidence_reason="tie",
            top_gloss=alternative_text(case), top_reason=None,
            confidence={"ranking": ranking},
            top={"ranking": ranking})
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["confidence"]["fallbacks"], 1)
        self.assertEqual(report["overall"]["top"]["fallbacks"], 0)
        self.assertEqual(report["overall"]["top"]["replaced"], 1)
        self.assertEqual(report["overall"]["top"]["correct"], 1)

    def test_unreviewed_actual_emission_excludes_jointly(self):
        case = make_case("c1")
        predictions = arms(case, top_gloss="not presented")
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 0)
        self.assertEqual(
            report["case_accounting"]["exclusion_reasons"]["unreviewed_emission"], 1)
        self.assertEqual(report["case_accounting"]["unreviewed_emissions"],
                         {"top": 1})

    def test_unpresented_overflow_replacement_fails_before_verdict_lookup(self):
        case = make_case("c13", ordinal=13)
        predictions = arms(case, top_gloss="not presented",
                           top={"changed": True})
        with self.assertRaisesRegex(ValueError, "overflow"):
            evaluate_paired([case], predictions, {})

    def test_missing_policy_prediction_fails_without_shrinking_denominator(self):
        case = make_case("c1")
        predictions = [row for row in arms(case) if row["policy"] != "top"]
        with self.assertRaisesRegex(ValueError, "Incomplete paired emissions"):
            evaluate_paired([case], predictions, {})
        with self.assertRaisesRegex(ValueError, "top"):
            evaluate_paired([case], predictions, {})

    def test_annotation_block_private_key_boundary_is_supported(self):
        case = make_case("c1", alternatives=("alt",),
                         alternative_verdicts={"G2": "accept"})
        private = case.pop("private")
        response = case.pop("response")
        public = {key: value for key, value in case.items()
                  if key not in {"glosses"}}
        public["glosses"] = case["glosses"]
        public["response"] = response
        block = {"cases": [public], "private": private,
                 "public_nonce": "nonce", "presentation_nonce": "nonce",
                 "presentation_sha256": None,
                 "presentation_cases": [{
                     "case_id": "c1", "lemma": "lemma",
                     "context": "", "case_status": "clear", "evaluable": True,
                     "glosses": case["glosses"],
                 }]}
        report = evaluate_paired([block], arms(case, top_gloss="alt"), {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["overall"]["top"]["correct"], 1)

        # Real annotation blocks keep book/lemma/weight/ordinal metadata in
        # the custodian-only source copy rather than the blind public case.
        private["source_case"] = {"c1": {
            "book": "source-book", "lemma": "source-lemma", "weight": 2,
            "page": "source-page", "page_ordinal": 13,
            "stratum": "challenge",
        }}
        for key in ("book", "lemma", "sample_weight", "stratum", "frame"):
            public.pop(key, None)
        report = evaluate_paired(
            [block], arms(case, top_reason="overflow"), {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["challenge"]["by_book"]["source-book"]["denominator"], 1)
        self.assertEqual(report["challenge"]["weighted_denominator"], 2)
        self.assertEqual(report["challenge"]["top"]["fallback_reasons"],
                         {"overflow": 1})


class ReviewContractTests(unittest.TestCase):
    def test_unresolved_qa_and_missing_output_are_not_scored(self):
        unresolved = make_case("u")
        unresolved["qa_resolution"] = {"unresolved": True}
        unresolved["label_final"] = False
        unresolved["response"] = None
        missing = make_case("m")
        missing["response"] = None
        predictions = arms(unresolved) + arms(missing)
        report = evaluate_paired([unresolved, missing], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 0)
        self.assertEqual(report["case_accounting"]["unresolved_qa"], 1)
        self.assertEqual(report["case_accounting"]["missing_output"], 1)
        self.assertEqual(report["case_accounting"]["all_rejected"], 0)

    def test_opaque_review_id_joins_occurrence_predictions(self):
        case = make_case("review-id", alternatives=("alt",),
                         alternative_verdicts={"G2": "accept"})
        case["occurrence_id"] = "book:page:7:word"
        case["source_case_id"] = case["occurrence_id"]
        case["frame_case_id"] = case["occurrence_id"]
        predictions = arms(case, top_gloss=alternative_text(case))
        for row in predictions:
            row.pop("case_id", None)
            row["candidate_id"] = case["occurrence_id"]
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["overall"]["top"]["correct"], 1)
        self.assertEqual(report["common_case_ids"], [case["occurrence_id"]])

    def test_validated_batch_records_and_qa_overlap_are_joined(self):
        random_case = make_case("r", baseline_verdict="reject",
                                alternative_verdicts={"G2": "accept"})
        targeted_case = make_case("t", baseline_verdict="accept")
        block = {
            "cases": [
                {key: value for key, value in random_case.items()
                 if key not in {"private", "response", "frame", "book", "lemma",
                                "sample_weight", "stratum", "targeted_qa"}},
                {key: value for key, value in targeted_case.items()
                 if key not in {"private", "response", "frame", "book", "lemma",
                                "sample_weight", "stratum", "targeted_qa"}},
            ],
            "private": {
                "gloss_key": {
                    "r": random_case["private"]["gloss_key"]["r"],
                    "t": targeted_case["private"]["gloss_key"]["t"],
                },
                "source_case": {
                    "r": {"book": "b", "lemma": "l", "weight": 2,
                          "page": "p", "page_ordinal": 1,
                          "stratum": "representative"},
                    "t": {"book": "b", "lemma": "l", "weight": 3,
                          "page": "p", "page_ordinal": 2,
                          "stratum": "challenge"},
                },
            },
            "validated_batch": {
                "records": [random_case["response"], targeted_case["response"]],
                "final_records": {"r": random_case["response"],
                                  "t": targeted_case["response"]},
                "final_labels": {
                    "r": {"case_id": "r", "label_final": True,
                          "finality": "final", "exclusion_reason": None,
                          "qa_resolution": None},
                    "t": {"case_id": "t", "label_final": True,
                          "finality": "final", "exclusion_reason": None,
                          "qa_resolution": None}},
                "qa": {"random_estimate_ids": ["r"],
                       "targeted_only_ids": ["r", "t"],
                       "overlap_ids": ["r"],
                       "combined_unique_ids": ["r", "t"],
                       "trusted": True, "preselected": True},
            },
        }
        predictions = arms(random_case, top_gloss=alternative_text(random_case)) \
            + arms(targeted_case)
        report = evaluate_paired([block], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["targeted_qa"]["denominator"], 1)
        self.assertEqual(report["representative"]["weighted_denominator"], 2)
        self.assertEqual(report["targeted_qa"]["weighted_denominator"], 3)

    def test_qa_diagnostic_membership_is_preserved_without_cohort_effect(self):
        random_case = make_case("r")
        targeted_case = make_case("t")
        block = {
            "cases": [
                dict({key: value for key, value in random_case.items()
                      if key not in {"private", "response", "frame", "book", "lemma",
                                     "sample_weight", "stratum", "targeted_qa"}},
                     qa_diagnostic={"reason": "preselected_false", "random": True,
                                    "targeted": False, "overlap": True}),
                {key: value for key, value in targeted_case.items()
                 if key not in {"private", "response", "frame", "book", "lemma",
                                "sample_weight", "stratum", "targeted_qa"}},
            ],
            "private": {
                "gloss_key": {
                    "r": random_case["private"]["gloss_key"]["r"],
                    "t": targeted_case["private"]["gloss_key"]["t"],
                },
                "source_case": {
                    "r": {"book": "b", "lemma": "l", "weight": 1,
                          "page": "p", "page_ordinal": 1,
                          "stratum": "representative"},
                    "t": {"book": "b", "lemma": "l", "weight": 3,
                          "page": "p", "page_ordinal": 2,
                          "stratum": "challenge"},
                },
            },
            "validated_batch": {
                "records": [random_case["response"], targeted_case["response"]],
                "final_records": {"r": random_case["response"],
                                  "t": targeted_case["response"]},
                "final_labels": {
                    "r": {"case_id": "r", "label_final": True,
                          "finality": "final", "exclusion_reason": None,
                          "qa_resolution": None},
                    "t": {"case_id": "t", "label_final": True,
                          "finality": "final", "exclusion_reason": None,
                          "qa_resolution": None}},
                # Untrusted/pre-outcome QA is cleared from the admitted slot.
                "qa": {"random_estimate_ids": [], "targeted_only_ids": [],
                       "overlap_ids": [], "trusted": False,
                       "preselected": False},
                "qa_trusted": False,
                # Deliberately misleading aggregate: only per-case
                # diagnostics may set row flags.
                "qa_diagnostic": {
                    "reason": "preselected_false", "random": ["r"],
                    "targeted": ["t"], "overlap": ["r"],
                    "random_estimate_ids": ["r"],
                    "targeted_only_ids": ["t"], "overlap_ids": ["r"],
                },
            },
        }
        predictions = arms(random_case) + arms(targeted_case)
        expanded = __import__("tools.wsd.evaluate_v2", fromlist=["_expand_block"]
                              )._expand_block(block)
        by_id = {row["case_id"]: row for row in expanded}
        self.assertFalse(any(row["qa_trusted"] for row in expanded))
        self.assertEqual(by_id["r"]["qa_diagnostic"]["random"], True)
        self.assertTrue(by_id["r"]["qa_random"])
        self.assertTrue(by_id["r"]["qa_overlap"])
        self.assertFalse(by_id["r"].get("qa_targeted", False))
        self.assertIsNone(by_id["t"].get("qa_diagnostic"))
        self.assertFalse(by_id["t"].get("qa_random", False))
        self.assertFalse(by_id["t"].get("qa_targeted", False))
        # Diagnostics are audit metadata only: representative/challenge
        # membership and the paired denominator stay unchanged.
        self.assertFalse(any(row.get("targeted_qa") for row in expanded))
        report = evaluate_paired([block], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 2)
        self.assertEqual(report["targeted_qa"]["denominator"], 0)
        self.assertEqual(report["representative"]["denominator"], 1)
        self.assertEqual(report["challenge"]["denominator"], 1)

    def test_direct_case_qa_diagnostic_flags_do_not_change_cohorts(self):
        case = make_case("d")
        case["qa_diagnostic"] = {"reason": "preselected_false", "random": True,
                                "targeted": True, "overlap": True}
        predictions = arms(case)
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["targeted_qa"]["denominator"], 0)

    def test_scorer_shaped_wrapper_replacement_and_fallback(self):
        case = make_case("c1", alternatives=("alt",),
                         alternative_verdicts={"G2": "accept"})
        replacement = emission(case, "top", alternative_text(case), None)
        replacement.pop("fallback_reason", None)
        fallback = emission(case, "confidence", baseline_text(case), "weak_signal")
        for row in (replacement, fallback):
            row.pop("case_id")
            row["candidate_id"] = "book:c1"
            row["policy"] = "top" if row is replacement else "confidence"
        case["occurrence_id"] = "book:c1"
        baseline = emission(case, "baseline", baseline_text(case), "baseline")
        baseline.pop("case_id")
        baseline["candidate_id"] = "book:c1"
        wrapper = {"schema": "lexiread-wsd-v2-predictions-v1",
                   "method": "bm25", "policy": "top", "results": [replacement]}
        report = evaluate_paired([case], [wrapper, fallback, baseline], {})
        self.assertEqual(report["overall"]["top"]["replaced"], 1)
        self.assertEqual(report["overall"]["top"]["correct"], 1)
        self.assertEqual(report["overall"]["confidence"]["fallbacks"], 1)

    def test_missing_context_coverage_is_per_stratum(self):
        representative = make_case("r")
        representative["response"] = {"case_id": "r", "case_status": "missing_context",
                                      "verdicts": {}, "accepted_gloss_ids": [],
                                      "missing_output": False}
        challenge = make_case("c", stratum="challenge")
        challenge["response"] = {"case_id": "c", "case_status": "missing_context",
                                 "verdicts": {}, "accepted_gloss_ids": [],
                                 "missing_output": False}
        predictions = arms(representative, confidence_reason="no_context",
                           top_reason="no_context") \
            + arms(challenge, confidence_reason="no_context",
                   top_reason="no_context")
        report = evaluate_paired([representative, challenge], predictions, {})
        self.assertEqual(report["representative"]["coverage"]["drawn"]["cases"], 1)
        self.assertEqual(report["representative"]["coverage"]["excluded"]["cases"], 1)
        self.assertEqual(
            report["representative"]["coverage"]["excluded"]["reasons"],
            {"missing_context": 1})
        self.assertEqual(report["challenge"]["coverage"]["excluded"]["cases"], 1)
        self.assertEqual(
            report["representative"]["coverage"]["fallback_reasons"]["top"],
            {"no_context": 1})
        self.assertEqual(
            report["representative"]["coverage"]["fallback_reasons"]["confidence"],
            {"no_context": 1})

    def test_case_envelope_split_enforces_tuning_guard(self):
        case = make_case("c1")
        case.pop("split", None)
        envelope = {"split": "final", "cases": [case]}
        with self.assertRaisesRegex(ValueError, "final"):
            evaluate_paired([envelope], arms(case), {"mode": "tuning"})


class ReviewContractRegressionTests(unittest.TestCase):
    def test_bundle_shaped_input_uses_batch_presentation(self):
        case = make_case("c1")
        public = {"case_id": "c1", "lemma": "lemma", "context": "",
                  "case_status": "clear", "evaluable": True, "glosses": case["glosses"]}
        block = {
            "schema": "lexiread-wsd-review-block-v2",
            "public_nonce": "nonce",
            "presentation_nonce": "nonce",
            "presentation_sha256": "0" * 64,
            "presentation_cases": [copy.deepcopy(public)],
            "cases": [public],
            "private": {
                "gloss_key": {"c1": case["private"]["gloss_key"]["c1"]},
                "source_case": {"c1": {
                    "book": "b", "lemma": "lemma", "weight": 1,
                    "page": "p", "page_ordinal": 1,
                    "stratum": "representative",
                    "occurrence_id": "occ-1",
                }},
            },
        }
        batch = {
            "records": [dict(case["response"], presentation_sha256="0" * 64)],
            "final_records": {"c1": dict(
                case["response"], presentation_sha256="0" * 64)},
            "final_labels": {"c1": {
                "case_id": "c1", "label_final": True, "finality": "final",
                "exclusion_reason": None, "qa_resolution": None}},
            "qa": {"random_estimate_ids": [], "targeted_only_ids": [],
                   "overlap_ids": [], "combined_unique_ids": [],
                   "trusted": False, "preselected": False},
        }
        bundle = {"schema": "lexiread-wsd-evaluator-bundle-v2",
                  "block": block, "validated_batch": batch,
                  "cases": block["cases"],
                  "presentation": {
                      "public_nonce": "nonce",
                      "presentation_nonce": "nonce",
                      "presentation_sha256": "0" * 64,
                      "cases": block["presentation_cases"]},
                  "presentation_cases": block["presentation_cases"]}
        predictions = arms(case)
        with self.assertRaisesRegex(ValueError, "Presentation hash"):
            evaluate_paired(bundle, predictions, {})
        # Use the real digest so the bundle is accepted.
        digest = None
        from tools.wsd import annotate_v2
        digest = annotate_v2.input_sha256(
            annotate_v2._presentation_payload("nonce", block["presentation_cases"]))
        block["presentation_sha256"] = digest
        bundle["presentation"]["presentation_sha256"] = digest
        for row in batch["records"]:
            row["presentation_sha256"] = digest
        for row in batch["final_records"].values():
            row["presentation_sha256"] = digest
        predictions = arms(case)
        for row in predictions:
            row["candidate_id"] = "occ-1"
            row.pop("case_id", None)
        report = evaluate_paired(bundle, predictions, {})
        self.assertEqual(report["overall"]["denominator"], 1)
        altered = copy.deepcopy(bundle)
        altered["block"]["cases"][0]["context"] = "Different reading context."
        with self.assertRaisesRegex(ValueError, "Presentation hash mismatch"):
            evaluate_paired(altered, predictions, {})
        self.assertEqual(report["common_case_ids"], ["occ-1"])
        self.assertEqual(report["evaluation_universe"]["cases"][0][
            "candidate_lemma"], "lemma")


class WeightedCohortTests(unittest.TestCase):
    def test_weights_representative_challenge_and_targeted_qa_are_separate(self):
        a = make_case("a", book="book-a", lemma="alpha", weight=2,
                      baseline_verdict="accept")
        b = make_case("b", book="book-b", lemma="beta", weight=1,
                      baseline_verdict="reject",
                      alternative_verdicts={"G2": "accept"})
        c = make_case("c", book="book-b", lemma="beta", weight=5,
                      stratum="challenge", baseline_verdict="accept")
        qa = make_case("qa", book="book-a", lemma="alpha", weight=100,
                       baseline_verdict="accept", targeted_qa=True)
        predictions = []
        predictions += arms(a, top_gloss=alternative_text(a))
        predictions += arms(b, top_gloss=alternative_text(b))
        predictions += arms(c, top_reason="tie")
        predictions += arms(qa, top_gloss=alternative_text(qa))
        report = evaluate_paired([a, b, c, qa], predictions, {})
        representative = report["representative"]
        self.assertEqual(representative["denominator"], 2)
        self.assertEqual(representative["weighted_denominator"], 3)
        self.assertAlmostEqual(representative["top"]["weighted_accuracy"], 1 / 3)
        self.assertEqual(report["challenge"]["denominator"], 1)
        self.assertEqual(report["challenge"]["weighted_denominator"], 5)
        self.assertEqual(report["targeted_qa"]["denominator"], 1)
        self.assertEqual(report["overall"]["denominator"], 3)
        self.assertEqual(report["overall"]["weighted_denominator"], 8)
        self.assertNotIn("qa", report["common_case_ids"])
        self.assertIn("qa", report["targeted_qa"]["common_case_ids"])

    def test_positive_sample_weight_is_required(self):
        for weight in (0, -1):
            case = make_case("c1", weight=weight)
            with self.assertRaisesRegex(ValueError, "weight"):
                evaluate_paired([case], arms(case), {})

    def test_per_book_and_lemma_results(self):
        a = make_case("a", book="book-a", lemma="alpha")
        b = make_case("b", book="book-a", lemma="beta")
        c = make_case("c", book="book-b", lemma="beta")
        predictions = arms(a) + arms(b, top_gloss=alternative_text(b)) + arms(c)
        report = evaluate_paired([a, b, c], predictions, {})
        self.assertEqual(report["by_book"]["book-a"]["denominator"], 2)
        self.assertEqual(report["by_book"]["book-b"]["denominator"], 1)
        self.assertEqual(report["by_lemma"]["beta"]["denominator"], 2)
        self.assertEqual(report["representative"]["by_lemma"]["alpha"]["denominator"], 1)

    def test_ambiguity_and_missing_sense_counts(self):
        a = make_case("a", status="missing_sense")
        b = make_case("b", status="ambiguous",
                      alternative_verdicts={"G2": "accept"})
        report = evaluate_paired([a, b], arms(a) + arms(b), {})
        self.assertEqual(report["overall"]["missing_sense"], 1)
        self.assertEqual(report["overall"]["ambiguous"], 1)
        self.assertEqual(report["case_accounting"]["missing_sense"], 1)
        self.assertEqual(report["case_accounting"]["ambiguous"], 1)


class RiskCoverageTests(unittest.TestCase):
    def test_only_preregistered_points_are_reported_in_order(self):
        case = make_case("c1", baseline_verdict="accept",
                         alternative_verdicts={"G2": "accept"})
        ranking = ranked(("lemma-sense-2", alternative_text(case), 3),
                         ("lemma-base", baseline_text(case), 1))
        predictions = arms(case, confidence_reason="tie",
                           top_gloss=alternative_text(case),
                           confidence={"ranking": ranking},
                           top={"ranking": ranking})
        replacement = emission(case, "confidence", alternative_text(case),
                               None, sense_id="lemma-sense-2", method="bm25")
        strict_fallback = emission(case, "confidence", baseline_text(case),
                                   "below_min_score", method="bm25")
        config = {
            "risk_coverage_points": [
                {"name": "strict", "policy": "confidence",
                 "thresholds": {"min_score": 5, "min_margin": 1}},
                {"name": "lenient", "policy": "confidence",
                 "thresholds": {"min_score": 1, "min_margin": 0}},
                {"name": "top-zero-tie", "policy": "top"},
            ],
            "risk_coverage_predictions": {
                "strict": [strict_fallback],
                "lenient": [replacement],
                "top-zero-tie": [emission(case, "top", alternative_text(case),
                                          None, method="bm25")],
            },
        }
        points = evaluate_paired([case], predictions, config)["risk_coverage"]
        self.assertEqual([point["name"] for point in points],
                         ["strict", "lenient", "top-zero-tie"])
        self.assertEqual(points[0]["fallback_reasons"], {"below_min_score": 1})
        self.assertEqual(points[0]["replaced"], 0)
        self.assertEqual(points[1]["replaced"], 1)
        self.assertEqual(points[1]["replacement_precision"], 1)
        self.assertEqual(points[2]["replaced"], 1)
        self.assertIsNone(points[0]["selected_point"])
        self.assertNotIn("chosen_point", points[0])

    def test_threshold_point_requires_dispatch_emissions(self):
        case = make_case("c1")
        config = {"risk_coverage_points": [
            {"name": "strict", "policy": "confidence",
             "thresholds": {"min_score": 2, "min_margin": 1}}]}
        with self.assertRaisesRegex(ValueError, "dispatcher emissions"):
            evaluate_paired([case], arms(case), config)

    def test_top_score_point_uses_actual_dispatch_fallback_not_ranking(self):
        case = make_case("c1", baseline_verdict="accept",
                         alternative_verdicts={"G2": "accept"})
        ranking = ranked(("lemma-sense-2", alternative_text(case), 0),
                         ("lemma-base", baseline_text(case), 0))
        predictions = arms(case, top_reason="tie", top={"ranking": ranking})
        point_emission = emission(case, "top", alternative_text(case), None,
                                  sense_id="lemma-sense-2", method="bm25")
        config = {"risk_coverage_predictions": {"top": [point_emission]},
                  "risk_coverage_points": [{"name": "top", "policy": "top"}]}
        point = evaluate_paired([case], predictions, config)["risk_coverage"][0]
        self.assertEqual(point["emitted_glosses"], [alternative_text(case)])
        self.assertEqual(point["replaced"], 1)
        self.assertEqual(point["correct"], 1)
        self.assertIsNone(point["selected_point"])

    def test_fit_fallback_point_uses_dispatched_baseline_not_ranking(self):
        case = make_case("c1", baseline="short",
                         alternatives=("a much longer gloss",),
                         alternative_verdicts={"G2": "accept"})
        predictions = arms(case, top_gloss=alternative_text(case))
        fallback = emission(case, "top", baseline_text(case), "fit",
                            candidate_gloss=alternative_text(case),
                            fit_fallback=True, method="bm25")
        config = {"risk_coverage_predictions": {"top": [fallback]},
                  "risk_coverage_points": [{"name": "top", "policy": "top"}]}
        point = evaluate_paired([case], predictions, config)["risk_coverage"][0]
        self.assertEqual(point["emitted_glosses"], [baseline_text(case)])
        self.assertEqual(point["fallback_reasons"], {"fit": 1})
        self.assertEqual(point["replaced"], 0)
        self.assertEqual(point["correct"], 1)

    def test_top_point_reports_actual_emitted_fallback_without_reselection(self):
        case = make_case("c1", baseline_verdict="accept",
                         alternative_verdicts={"G2": "accept"})
        ranking = ranked(("lemma-sense-2", alternative_text(case), 0),
                         ("lemma-base", baseline_text(case), 0))
        predictions = arms(case, top_reason="tie", top={"ranking": ranking})
        config = {"risk_coverage_points": [
            {"name": "top-actual", "policy": "top"}],
            "risk_coverage_predictions": {
                "top-actual": [emission(case, "top", baseline_text(case),
                                        "tie", method="bm25")]}}
        point = evaluate_paired([case], predictions, config)["risk_coverage"][0]
        self.assertEqual(point["emitted_glosses"], [baseline_text(case)])
        self.assertEqual(point["fallback_reasons"], {"tie": 1})
        self.assertEqual(point["replaced"], 0)
        self.assertIsNone(point["selected_point"])

    def test_curves_are_per_stratum_not_pooled(self):
        representative = make_case("r", baseline_verdict="reject",
                                   alternative_verdicts={"G2": "accept"})
        challenge = make_case("c", stratum="challenge",
                              baseline_verdict="accept",
                              alternative_verdicts={"G2": "reject"})
        rep_point = emission(representative, "confidence",
                             alternative_text(representative), None,
                             sense_id="lemma-sense-2", method="bm25")
        challenge_point = emission(challenge, "confidence",
                                   alternative_text(challenge), None,
                                   sense_id="lemma-sense-2", method="bm25")
        predictions = arms(representative, top_gloss=alternative_text(representative)) \
            + arms(challenge, top_gloss=alternative_text(challenge))
        config = {
            "risk_coverage_points": [{"name": "p", "policy": "confidence"}],
            "risk_coverage_predictions": {"p": [rep_point, challenge_point]},
        }
        report = evaluate_paired([representative, challenge], predictions, config)
        self.assertEqual(report["representative"]["risk_coverage"][0]["correct"], 1)
        self.assertEqual(report["challenge"]["risk_coverage"][0]["correct"], 0)
        self.assertEqual(report["risk_coverage"][0]["correct"], 1)


class BootstrapTests(unittest.TestCase):
    def test_seeded_weighted_paired_book_and_lemma_bootstrap(self):
        cases = [
            make_case("a", book="book-a", lemma="alpha", weight=2,
                      baseline_verdict="reject",
                      alternative_verdicts={"G2": "accept"}),
            make_case("b", book="book-a", lemma="beta", weight=1,
                      baseline_verdict="accept"),
            make_case("c", book="book-b", lemma="alpha", weight=3,
                      baseline_verdict="reject",
                      alternative_verdicts={"G2": "accept"}),
            make_case("d", book="book-c", lemma="gamma", weight=1,
                      baseline_verdict="accept"),
        ]
        predictions = []
        for case in cases:
            predictions += arms(case, top_gloss=alternative_text(case)
                                if case["case_id"] in {"a", "c"} else _BASELINE)
        config = {"bootstrap": {"seed": 17, "replicates": 60,
                                "confidence_level": 0.9}}
        first = evaluate_paired(cases, predictions, config)
        second = evaluate_paired(cases, predictions, config)
        self.assertEqual(first["bootstrap"], second["bootstrap"])
        book = first["bootstrap"]["book"]
        lemma = first["bootstrap"]["lemma"]
        self.assertEqual(book["clusters"], 3)
        self.assertEqual(lemma["clusters"], 3)
        self.assertTrue(book["warnings"])
        self.assertIn("delta_accuracy", book)
        self.assertIn("delta_accuracy_ci", book)
        self.assertEqual(book["delta_accuracy"],
                         first["overall"]["top"]["weighted_accuracy"]
                         - first["overall"]["baseline"]["weighted_accuracy"])
        self.assertEqual(first["bootstrap"]["top"]["book"]["delta_accuracy"],
                         book["delta_accuracy"])
        self.assertEqual(first["bootstrap"]["top"]["book"]["delta_accuracy_ci"],
                         book["delta_accuracy_ci"])
        self.assertEqual(book["top"], first["bootstrap"]["top"]["book"])
        self.assertEqual(first["bootstrap"]["by_book"], book)
        self.assertIn("by_book", first["bootstrap"])
        self.assertIn("by_lemma", first["bootstrap"])
        self.assertIn("bootstrap", first["representative"])

    def test_weighted_paired_cluster_intervals_match_hand_computation(self):
        # Book A has weighted delta 3 - 1 = +2; book B has 0.
        # Book A/A gives (3 - 1) / 4 = +1/2; book B/B gives 0.
        # Lemma L1/L1 gives +3/4; lemma L2/L2 gives -1/2.  Seed 3 draws
        # both clusters in pairs, so the percentile-50 intervals are [0, 1/2]
        # by book and [-1/2, 3/4] by lemma.  Occurrence-level or unweighted
        # resampling gives different endpoints.
        cases = [
            make_case("a", book="A", lemma="L1", weight=3,
                      baseline_verdict="reject",
                      alternative_verdicts={"G2": "accept"}),
            make_case("b", book="A", lemma="L2", weight=1,
                      baseline_verdict="accept",
                      alternative_verdicts={"G2": "reject"}),
            make_case("c", book="B", lemma="L1", weight=1,
                      baseline_verdict="accept"),
            make_case("d", book="B", lemma="L2", weight=1,
                      baseline_verdict="reject"),
        ]
        predictions = []
        predictions += arms(cases[0], top_gloss=alternative_text(cases[0]))
        predictions += arms(cases[1], top_gloss=alternative_text(cases[1]))
        predictions += arms(cases[2])
        predictions += arms(cases[3])
        config = {"bootstrap": {"seed": 3, "replicates": 4,
                                "confidence_level": 0.5}}
        report = evaluate_paired(cases, predictions, config)
        self.assertEqual(report["bootstrap"]["book"]["delta_accuracy_ci"],
                         [0.0, 0.5])
        self.assertEqual(report["bootstrap"]["lemma"]["delta_accuracy_ci"],
                         [-0.5, 0.75])
        self.assertEqual(
            report["bootstrap"]["confidence"]["book"]["delta_accuracy"], 0)
        self.assertEqual(
            report["bootstrap"]["confidence"]["book"]["delta_accuracy_ci"],
            [0, 0])
        self.assertEqual(
            report["bootstrap"]["confidence"]["lemma"]["delta_accuracy_ci"],
            [0, 0])

    def test_single_cluster_warns_and_has_no_interval(self):
        case = make_case("only", book="one-book", lemma="one-lemma")
        config = {"bootstrap": {"seed": 1, "replicates": 20}}
        report = evaluate_paired([case], arms(case), config)
        book = report["bootstrap"]["book"]
        self.assertEqual(book["clusters"], 1)
        self.assertTrue(any("small" in warning.lower() or "one" in warning.lower()
                            for warning in book["warnings"]))
        self.assertIsNone(book["delta_accuracy_ci"])



def capture_index_for(config, occurrence="phase1:occ:1", passage="Phase one final passage.",
                      capture_sha=None, complete=True):
    """Synthetic phase-1 final index; distinct from the phase-2 cases."""
    capture_sha = capture_sha or hashlib.sha256(b"phase1-final-capture").hexdigest()
    fingerprints = passage_fingerprints(passage)
    exact = fingerprints["exact"]
    normalized_sha = fingerprints["normalized"]
    row = {
        "row_key": "0:occ",
        "occurrence_id": occurrence,
        "capture_role": "final",
        "capture_phase": 1,
        "capture_sha256": capture_sha,
        "exact_all": [exact],
        "normalized_all": [normalized_sha],
    }
    captures = [{
        "index": 0, "path": "phase1-final.json", "sha256": capture_sha,
        "role": "final", "phase": 1, "status": "pass", "row_count": 1,
    }]
    config_sha = study_content_sha256(config)
    index = {
        "schema": identity_v2.CAPTURE_INDEX_SCHEMA,
        "config_sha256": config_sha,
        "captures": captures,
        "rows": [row],
        "rows_by_key": {row["row_key"]: row},
        "by_occurrence": {occurrence: [row["row_key"]]},
        "by_exact": {exact: [row["row_key"]]},
        "by_normalized": {normalized_sha: [row["row_key"]]},
        "required": ["final"],
        "missing_required": [] if complete else ["final"],
        "complete": complete,
    }
    index["index_sha256"] = capture_index_digest(index)
    return index


class EvaluationCliTests(unittest.TestCase):
    def test_development_cli_records_digest_of_the_evaluated_config(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            case = make_case("development-case", split="development")
            cases_path, predictions_path = root / "cases.json", root / "predictions.json"
            config_path, output = root / "config.json", root / "report.json"
            cases_path.write_text(json.dumps([case]), encoding="utf-8")
            predictions_path.write_text(json.dumps(arms(case)), encoding="utf-8")
            config_path.write_text(json.dumps({"split": "development"}), encoding="utf-8")
            subprocess.run([
                sys.executable, str(Path(__file__).resolve().parents[1] / "tools/wsd/evaluate_v2.py"),
                "evaluate", "--cases", str(cases_path), "--predictions", str(predictions_path),
                "--config", str(config_path), "--out", str(output),
            ], check=True, capture_output=True, text=True)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["overall"]["denominator"], 1)
            self.assertEqual(report["input_sha256"]["config"],
                             hashlib.sha256(config_path.read_bytes()).hexdigest())


    def test_custodian_receipt_path_requires_final_authorization_before_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            receipt, config, output = root / "receipt.json", root / "config.json", root / "out.json"
            receipt.write_text(json.dumps({"split": "final"}), encoding="utf-8")
            config.write_text(json.dumps({"custodian_receipt": str(receipt)}), encoding="utf-8")
            completed = subprocess.run([
                sys.executable, str(Path(__file__).resolve().parents[1] / "tools/wsd/evaluate_v2.py"),
                "evaluate", "--cases", str(root / "unreadable-final.json"),
                "--predictions", str(root / "predictions.json"), "--config", str(config), "--out", str(output),
            ], capture_output=True, text=True)
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("Final evaluation requires", completed.stderr)
            self.assertFalse(output.exists())


class FreezeGuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        runtime = runtime_fixture(root / "runtime")
        project = Path(__file__).resolve().parents[1]
        repo = make_repo(root, {name: (project / name).read_bytes()
                               for name in EVALUATOR_SOURCE_PATHS})
        commit = commit_all(repo)
        self.source = identity_v2.source_identity(
            repo, commit, list(EVALUATOR_SOURCE_PATHS), runtime=runtime)
        self.observation = {
            "repo": str(repo), "commit": commit, "paths": list(EVALUATOR_SOURCE_PATHS),
            "runtime": {"luajit": runtime["luajit"]["path"],
                        "koreader": runtime["koreader"]["path"]},
        }
        private = root / "private"
        private.mkdir()
        private_root = patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private)
        private_root.start()
        self.addCleanup(private_root.stop)
        runtime_path, metadata_path = root / "inventory.lua", private / "inventory.json"
        inventory = {"schema": "lexiread-lesk-runtime-v2", "entries": {}, "aliases": {},
                     "omitted_senses": []}
        inventory["inventory_id"] = _digest(inventory)
        write_inventory_bundle(runtime_path, metadata_path, inventory)
        self.inventory_bundle = {"runtime": str(runtime_path), "metadata": str(metadata_path)}
        self.policy_predictions = {}
        for policy in ("baseline", "confidence", "top"):
            self.policy_predictions[policy] = {
                "schema": identity_v2.PREDICTION_SCHEMA,
                "method": "bm25",
                "policy": policy,
                "config": {"method": "bm25", "policy": policy},
                "config_sha256": "e" * 64,
                "common_config_sha256": "f" * 64,
                "results": [],
            }
            self.policy_predictions[policy]["content_sha256"] = \
                identity_v2.prediction_content_sha256(self.policy_predictions[policy])

    def receipt_config(self, case, config, predictions, split="final", phase="phase1",
                       final_custodian="default", phase1_final_index=None,
                       phase1_final_index_sha256=None):
        if final_custodian == "default":
            final_custodian = {"id": "final-custodian", "independent": True}
        seal_config = copy.deepcopy(config)
        config["source_observation"] = self.observation
        config["inventory_bundle"] = self.inventory_bundle
        frozen_hash = identity_v2.frozen_config_sha256(seal_config)
        wrapped = identity_v2.seal_prediction(
            "bm25", predictions, config={"method": "bm25", "policy": "top_score"},
            common_config_sha256=frozen_hash,
            runtime_identity=self.source["runtime"])
        wrapped["policy"] = "top_score"
        wrapped["content_sha256"] = identity_v2.prediction_content_sha256(wrapped)
        receipt = identity_v2.seal_freeze_receipt(
            custodian={"id": "tuning-custodian"},
            final_custodian=final_custodian,
            config=seal_config, source=self.source,
            predictions={"bm25/top_score": wrapped}, phase=phase, split=split,
            cases=case, scorer={"id": "bm25"}, inventory_bundle=self.inventory_bundle,
            subset={"id": "subset"}, policy={"name": "top_score"},
            phase1_final_index=phase1_final_index,
            phase1_final_index_sha256=phase1_final_index_sha256)
        return receipt, [wrapped]

    def test_final_file_backed_arms_and_point_share_the_paired_denominator(self):
        case = make_case("final-case", split="final", baseline_verdict="reject",
                         alternative_verdicts={"G2": "accept"})
        config = {"split": "final", "policy": "top_score",
                  "risk_coverage_points": [{"name": "strict", "method": "bm25",
                                             "policy": "confidence",
                                             "thresholds": {"min_score": 5, "min_margin": 1}}]}
        common = identity_v2.frozen_config_sha256(config)
        rows = arms(case, confidence_gloss=alternative_text(case), top_gloss=alternative_text(case))
        point = emission(case, "confidence", baseline_text(case), "weak_signal", method="bm25")
        predictions = {}
        for key, item, thresholds in (
                ("bm25/baseline", rows[0], {}),
                ("bm25/confidence", rows[1], {}),
                ("bm25/top", rows[2], {}),
                ("bm25/confidence#strict", point, {"min_score": 5, "min_margin": 1})):
            method, policy, _ = identity_v2.prediction_key_parts(key)
            artifact = identity_v2.seal_prediction(
                key, [item], config={"method": method, "policy": policy, "thresholds": thresholds},
                common_config_sha256=common, runtime_identity=self.source["runtime"])
            path = Path(self.observation["repo"]).parent / (key.replace("/", "-").replace("#", "-") + ".json")
            identity_v2.write_prediction(path, artifact)
            predictions[key] = path
        receipt = identity_v2.seal_freeze_receipt(
            custodian={"id": "tuning-custodian"},
            final_custodian={"id": "final-custodian", "independent": True},
            config=config, source=self.source, predictions=predictions, phase="phase1", split="final",
            cases=[case], scorer={"id": "bm25"}, inventory_bundle=self.inventory_bundle,
            subset={"id": "subset"}, policy={"name": "top_score"})
        config.update({"source_identity": self.source, "source_observation": self.observation,
                       "inventory_bundle": self.inventory_bundle, "freeze_receipt": receipt,
                       "freeze_receipt_sha256": receipt["receipt_sha256"]})
        report = evaluate_paired([case], list(predictions.values()), config)
        self.assertEqual(report["overall"]["denominator"], 1)
        self.assertEqual(report["overall"]["top"]["correct"], 1)
        inventory_id = receipt["inventory_bundle"]["inventory_id"]
        self.assertEqual(report["inventory_id"], inventory_id)
        self.assertEqual(report["risk_coverage"][0]["fallback_reasons"], {"weak_signal": 1})
        self.assertNotIn("risk_coverage_predictions", config)
        config["risk_coverage_predictions"] = {"strict": str(predictions["bm25/confidence#strict"])}
        arms_only = [path for key, path in predictions.items() if "#" not in key]
        second = evaluate_paired([case], arms_only, config)
        self.assertEqual(second["inventory_id"], inventory_id)
        self.assertEqual(second["risk_coverage"][0]["fallback_reasons"], {"weak_signal": 1})

    def test_receipt_bound_predictions_are_accepted(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score"}
        receipt, wrapped = self.receipt_config(case, config, predictions)
        config["freeze_receipt"] = receipt
        config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
        config["source_identity"] = self.source
        self.assertTrue(freeze_guard(wrapped, config, cases=case))

    def test_transport_only_config_fields_do_not_change_frozen_hash(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {
            "split": "final", "policy": "top_score",
            # Live authentication transport, not scientific configuration.
            "source_identity": self.source,
            "inventory_bundle": {"runtime": "runtime.lua",
                                "metadata": "metadata.json"},
        }
        receipt, wrapped = self.receipt_config(case, config, predictions)
        self.assertNotIn("source_identity", receipt["config"])
        self.assertNotIn("inventory_bundle", receipt["config"])
        config["freeze_receipt"] = receipt
        config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
        self.assertTrue(freeze_guard(wrapped, config, cases=case))
        self.assertEqual(
            receipt["frozen_config_sha256"],
            identity_v2.frozen_config_sha256(config))

    def test_receipt_digest_alone_is_not_evidence(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {"split": "final", "freeze_receipt": "receipt-1"}
        with self.assertRaisesRegex(ValueError, "custodian freeze receipt|hash|schema|receipt"):
            freeze_guard(predictions, config, cases=case)

    def test_self_consistent_receipt_without_external_pin_fails(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score"}
        receipt, wrapped = self.receipt_config(case, config, predictions)
        config["freeze_receipt"] = receipt
        config["source_identity"] = self.source
        with self.assertRaisesRegex(ValueError, "independently supplied"):
            freeze_guard(wrapped, config, cases=case)

    def test_raw_rows_outside_authenticated_artifact_are_rejected(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score"}
        receipt, wrapped = self.receipt_config(case, config, predictions)
        config["freeze_receipt"] = receipt
        config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
        config["source_identity"] = self.source
        extra = arms(case)
        with self.assertRaisesRegex(ValueError, "freeze-bound"):
            freeze_guard(wrapped + extra, config, cases=case)

    def test_prediction_binding_prefers_exact_method_policy_over_digest(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score"}
        frozen = identity_v2.frozen_config_sha256(config)
        artifact = identity_v2.seal_prediction(
            "bm25/top_score", predictions,
            config={"method": "bm25", "policy": "top_score"},
            common_config_sha256=frozen,
            runtime_identity=self.source["runtime"])
        # Both the base-method key and the exact method/policy key can
        # legitimately bind this one artifact.  Matching must allocate the
        # exact key first and leave the base key for a separate artifact,
        # never select a binding by leaked loop state or digest alone.
        receipt = identity_v2.seal_freeze_receipt(
            custodian={"id": "tuning-custodian"},
            final_custodian={"id": "final-custodian", "independent": True},
            config=config, source=self.source,
            predictions={"bm25": artifact, "bm25/top_score": artifact},
            phase="phase1", split="final", cases=case,
            scorer={"id": "bm25"}, inventory_bundle=self.inventory_bundle,
            subset={"id": "subset"}, policy={"name": "top_score"})
        config["source_observation"] = self.observation
        config["inventory_bundle"] = self.inventory_bundle
        config["freeze_receipt"] = receipt
        config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
        config["source_identity"] = self.source
        with self.assertRaisesRegex(ValueError, "not all used"):
            freeze_guard([artifact, artifact], config, cases=case)
        with self.assertRaisesRegex(ValueError, "not all used"):
            freeze_guard([artifact], config, cases=case)

    def test_receipt_sidecar_is_checked_against_file_bytes(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score"}
        receipt, wrapped = self.receipt_config(case, config, predictions)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            identity_v2.write_new(path, receipt)
            config["freeze_receipt"] = path
            config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
            config["source_identity"] = self.source
            self.assertTrue(freeze_guard(wrapped, config, cases=case))
            path.write_text(path.read_text(encoding="utf-8") + "\n",
                            encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "sidecar"):
                freeze_guard(wrapped, config, cases=case)

    def test_tampered_config_cases_or_predictions_are_rejected(self):
        case = make_case("c1", split="final", alternative_verdicts={"G2": "accept"})
        predictions = arms(case, top_gloss=alternative_text(case))
        config = {"split": "final", "policy": "top_score"}
        receipt, wrapped = self.receipt_config(case, config, predictions)
        config["freeze_receipt"] = receipt
        config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
        config["source_identity"] = self.source
        changed_config = dict(config, policy="confidence")
        with self.assertRaisesRegex(ValueError, "configuration|config"):
            freeze_guard(wrapped, changed_config, cases=case)
        changed_cases = copy.deepcopy(case)
        changed_cases["response"]["verdicts"]["G2"] = "reject"
        with self.assertRaisesRegex(ValueError, "cases"):
            freeze_guard(wrapped, config, cases=changed_cases)
        changed_predictions = copy.deepcopy(wrapped)
        changed_predictions[0]["results"][2]["gloss"] = "changed"
        changed_predictions[0]["results"][2]["emitted_gloss"] = "changed"
        with self.assertRaisesRegex(ValueError, "content|emitted|bound|Prediction"):
            freeze_guard(changed_predictions, config, cases=case)

    def test_final_uses_live_bindings_not_envelope_only(self):
        case = make_case("c1", split="final")
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score"}
        calls = []

        def live(expected, receipt, **kwargs):
            calls.append((expected, receipt, kwargs))
            return identity_v2.verify_freeze_receipt_bindings(
                expected, receipt, **kwargs)

        receipt, wrapped = self.receipt_config(case, config, predictions)
        config["freeze_receipt"] = receipt
        config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
        config["source_identity"] = self.source
        self.assertTrue(freeze_guard(wrapped, config, cases=case,
                                     receipt_validator=live))
        self.assertEqual(len(calls), 1)
        expected, _, kwargs = calls[0]
        self.assertEqual(expected["receipt_sha256"], receipt["receipt_sha256"])
        self.assertEqual(kwargs["source"], self.source)
        self.assertIs(kwargs["cases"], case)
        self.assertIn("bm25/top_score", kwargs["predictions"])
        self.assertNotIn("require_complete", kwargs)

    def test_phase2_requires_live_phase1_final_index_and_pin(self):
        case = make_case("c2", split="final", phase=2)
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score",
                  "coverage_minimum": 2000}
        index = capture_index_for(config)
        receipt, wrapped = self.receipt_config(
            case, config, predictions, phase="phase2",
            phase1_final_index=index,
            phase1_final_index_sha256=index["index_sha256"])
        config["freeze_receipt"] = receipt
        config["freeze_receipt_sha256"] = receipt["receipt_sha256"]
        config["source_identity"] = self.source
        with self.assertRaisesRegex(ValueError, "phase-1 final index"):
            freeze_guard(wrapped, config, cases=case)
        config["phase1_final_index"] = index
        with self.assertRaisesRegex(ValueError, "pin|digest"):
            freeze_guard(wrapped, config, cases=case)
        config["phase1_final_index_sha256"] = index["index_sha256"]
        self.assertTrue(freeze_guard(wrapped, config, cases=case))
        wrong = dict(index)
        wrong["index_sha256"] = "0" * 64
        config["phase1_final_index"] = wrong
        with self.assertRaisesRegex(ValueError, "trusted digest"):
            freeze_guard(wrapped, config, cases=case)

    def test_phase2_rejects_phase1_final_overlap_before_freeze(self):
        case = make_case("c2", split="final", phase=2)
        case["occurrence_id"] = "phase1:occ:1"
        predictions = arms(case)
        config = {"split": "final", "policy": "top_score",
                  "coverage_minimum": 2000}
        index = capture_index_for(config)
        with self.assertRaisesRegex(ValueError, "off limits"):
            self.receipt_config(
                case, config, predictions, phase="phase2",
                phase1_final_index=index,
                phase1_final_index_sha256=index["index_sha256"])

    def test_final_is_rejected_during_tuning_without_duplicate_split_flag(self):
        case = make_case("c1")
        case["_split"] = "final"
        predictions = arms(case)
        config = {"mode": "tuning"}
        with self.assertRaisesRegex(ValueError, "final"):
            freeze_guard(predictions, config, cases=case)
        with self.assertRaisesRegex(ValueError, "final"):
            evaluate_paired([case], predictions, config)

    def test_final_evaluation_requires_receipt(self):
        case = make_case("c1", split="final")
        with self.assertRaisesRegex(ValueError, "receipt"):
            evaluate_paired([case], arms(case), {"split": "final"})

    def test_baseline_change_and_nonbaseline_fallback_are_rejected(self):
        case = make_case("c1")
        changed = arms(case)
        changed[0]["gloss"] = "changed baseline"
        changed[0]["emitted_gloss"] = "changed baseline"
        changed[0]["changed"] = True
        with self.assertRaisesRegex(ValueError, "baseline"):
            evaluate_paired([case], changed, {})
        bad_fallback = arms(case, confidence_gloss=alternative_text(case),
                            confidence_reason="tie")
        with self.assertRaisesRegex(ValueError, "fallback"):
            evaluate_paired([case], bad_fallback, {})

    def test_invalid_scores_may_only_report_baseline_fallback(self):
        case = make_case("c1", baseline_verdict="accept")
        predictions = arms(
            case, top_reason="invalid_scores",
            top={"ranking": ranked(("lemma-sense-2", alternative_text(case),
                                    float("inf")))})
        report = evaluate_paired([case], predictions, {})
        self.assertEqual(report["overall"]["top"]["fallback_reasons"],
                         {"invalid_score": 1})
        self.assertEqual(report["overall"]["top"]["correct"], 1)

    def test_nonfinite_selected_score_is_rejected(self):
        case = make_case("c1")
        predictions = arms(
            case, top_gloss=alternative_text(case),
            top={"ranking": ranked(("lemma-sense-2", alternative_text(case),
                                    float("nan")))})
        with self.assertRaisesRegex(ValueError, "score"):
            evaluate_paired([case], predictions, {})


if __name__ == "__main__":
    unittest.main()
