import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.annotate_v2 import (
    _canonical_lemma as _canonical_lemma_for_test,
    compare_qa,
    draw_qa,
    evaluation_bundle,
    evaluation_cases,
    input_sha256,
    make_qa_plan,
    make_review_block,
    make_review_block_from_bundle,
    partition_qa,
    resolve_qa,
    reviewer_view,
    teacher_view,
    validate_adjudicator_contract,
    validate_batch,
    validate_inventory_bundle_gate,
    validate_model_identity,
    validate_qa_plan,
    validate_response,
    validate_responses,
    validate_reviewer_contract,
    verify_block_inputs,
)
from tools.wsd.evaluate_v2 import (_expand_block, _prepare_annotation, _stratum, _weight,
                               cap_status, evaluate_paired, full_page_ordinal)


TEACHER_PIN = {
    "provider": "Bioturing",
    "model": "K3.1 Pro",
    "model_version": "2026-11",
    "prompt_version": "gloss-v2.1",
    "prompt_sha256": "a" * 64,
}
REVIEWER_PIN = {
    "provider": "OpenAI",
    "model": "6.2 Sol",
    "model_version": "2026-10",
    "prompt_version": "gloss-v2.1-review",
    "prompt_sha256": "b" * 64,
}
ADJUDICATOR_PIN = {
    "provider": "Anthropic",
    "model": "Claude Adjudicator",
    "model_version": "2026-12",
    "prompt_version": "gloss-v2.1-adjudication",
    "prompt_sha256": "c" * 64,
}


def sense(identifier, gloss, judgeable=True):
    return {"id": identifier, "gloss": gloss, "judgeable": judgeable}


def occurrence(identifier="occ-1", **overrides):
    value = {
        "occurrence_id": identifier,
        "book": "book-A",
        "author": "author-A",
        "page": 17,
        "page_ordinal": 2,
        "baseline_ordinal": 2,
        "cap_eligible": True,
        "locator": "node.10",
        "surface": "bank",
        "lemma": "bank",
        "context": "She sat on the ⟦bank⟧ beside the river.",
        "baseline_gloss": "a financial institution",
        "baseline_judgeable": True,
        "stratum": "representative",
        "weight": 1.25,
        "status": "ready",
    }
    value.update(overrides)
    return value


def frame(*records):
    return {"schema": "lexiread-wsd-frame-v2", "records": list(records)}


def make_review_block_synthetic(frame_value, inventory_value, seed, **kwargs):
    return make_review_block(frame_value, inventory_value, seed, synthetic=True, **kwargs)


def inventory(*senses, lemma="bank", aliases=None, display=None):
    value = {"entries": {lemma: list(senses)}}
    if aliases is not None:
        value["aliases"] = aliases
    return value


def provenance(block, pin=None, **overrides):
    pin = pin or TEACHER_PIN
    value = {
        "reviewer_id": "teacher-k3",
        "reviewer_type": "AI",
        "provider": pin["provider"],
        "model": pin["model"],
        "model_version": pin["model_version"],
        "prompt_version": pin["prompt_version"],
        "prompt_sha256": pin["prompt_sha256"],
        "input_sha256": block["input_sha256"],
        "presentation_sha256": block["presentation_sha256"],
        "blind_to_predictions": True,
        "independent": True,
    }
    value.update(overrides)
    return value


def response(block, verdicts, case_id=None, status="clear", reason="Context decides the gloss.",
             pin=None, **prov):
    case = block["cases"][0] if case_id is None else next(
        c for c in block["cases"] if c["case_id"] == case_id)
    return {
        "case_id": case["case_id"],
        "case_status": status,
        "verdicts": dict(verdicts),
        "reason": reason,
        "provenance": provenance(block, pin, **prov),
    }


def all_verdicts(block, verdict, case_id=None):
    case = block["cases"][0] if case_id is None else next(
        c for c in block["cases"] if c["case_id"] == case_id)
    return {gloss["gloss_id"]: verdict for gloss in case["glosses"]}


def reviewer_response(block, verdicts, case_id=None, **overrides):
    values = {"reviewer_id": "reviewer-sol"}
    values.update(overrides)
    return response(block, verdicts, case_id=case_id, pin=REVIEWER_PIN, **values)


def adjudicator_response(block, verdicts, case_id=None, **overrides):
    values = {"reviewer_id": "adjudicator-ai"}
    values.update(overrides)
    return response(block, verdicts, case_id=case_id, pin=ADJUDICATOR_PIN, **values)


class ReviewBlockTests(unittest.TestCase):
    def test_context_precedes_anonymized_shuffled_glosses_and_seed_repeats(self):
        source = frame(
            occurrence("occ-1"),
            occurrence("occ-2", context="The ⟦bank⟧ approved the loan.",
                       baseline_gloss="a river edge"),
        )
        inv = inventory(
            sense("finance", "a financial institution"),
            sense("river", "a river edge"),
            sense("flight", "a flight maneuver"),
        )
        block = make_review_block_synthetic(source, inv, "blind-seed-A")
        self.assertEqual(block, make_review_block_synthetic(copy.deepcopy(source), copy.deepcopy(inv),
                                                  "blind-seed-A"))
        self.assertTrue(block["blind_to_predictions"])
        for case in block["cases"]:
            self.assertLess(list(case).index("context"), list(case).index("glosses"))
            self.assertEqual({g["gloss_id"] for g in case["glosses"]},
                             {f"G{i}" for i in range(1, len(case["glosses"]) + 1)})
            for gloss in case["glosses"]:
                self.assertEqual(set(gloss), {"gloss_id", "text"})
                self.assertNotIn("sense_id", gloss)
                self.assertNotIn("role", gloss)
            key = block["private"]["gloss_key"][case["case_id"]]
            baseline_id = block["private"]["baseline_gloss_id"][case["case_id"]]
            source_row = block["private"]["source_case"][case["case_id"]]
            self.assertEqual(key[baseline_id]["text"], source_row["baseline_gloss"])
            self.assertIn("baseline", {s["role"] for s in key[baseline_id]["sources"]})
        orders = [tuple(g["text"] for g in case["glosses"]) for case in block["cases"]]
        for candidate_seed in ("blind-seed-B", "blind-seed-C", "blind-seed-D"):
            other = make_review_block_synthetic(source, inv, candidate_seed)
            other_orders = [tuple(g["text"] for g in case["glosses"]) for case in other["cases"]]
            if other_orders != orders:
                break
        else:
            self.fail("seed did not change any presented gloss order")

    def test_opaque_review_ids_are_one_to_one_and_hide_location(self):
        source = frame(
            occurrence("book-A:17:2:bank"),
            occurrence("book-A:17:3:bank"),
        )
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "opaque")
        self.assertEqual(len(block["cases"]), 2)
        for case in block["cases"]:
            self.assertTrue(case["case_id"].startswith("R"))
            self.assertNotIn("book-A", case["case_id"])
            self.assertNotIn("book-A:17", case["case_id"])
        mapping = block["private"]["review_id_to_occurrence"]
        reverse = block["private"]["occurrence_to_review_id"]
        self.assertEqual(set(mapping.values()), {"book-A:17:2:bank", "book-A:17:3:bank"})
        self.assertEqual(len(set(mapping)), 2)
        for review_id, occurrence_id in mapping.items():
            self.assertEqual(reverse[occurrence_id], review_id)
        view_text = json.dumps(teacher_view(block))
        self.assertNotIn("book-A", view_text)
        self.assertNotIn("node.10", view_text)
        self.assertNotIn("review_id_to_occurrence", view_text)
        self.assertNotIn("source_case", view_text)
        self.assertNotIn("block_sha256", view_text)
        self.assertNotIn("id_key", view_text)
        self.assertNotIn('"seed"', view_text)
        self.assertIn("public_nonce", view_text)
        self.assertIn("presentation_nonce", view_text)

    def test_duplicate_gloss_text_merges_sources_without_duplicate_verdicts(self):
        source = frame(occurrence())
        inv = inventory(sense("finance-1", "a financial institution"),
                        sense("finance-2", "a financial institution"),
                        sense("river", "a river edge"))
        block = make_review_block_synthetic(source, inv, "dedupe")
        case = block["cases"][0]
        self.assertEqual(len(case["glosses"]), 2)
        shared = next(g for g in case["glosses"] if g["text"] == "a financial institution")
        sources = block["private"]["gloss_key"][case["case_id"]][shared["gloss_id"]]["sources"]
        self.assertEqual({s["role"] for s in sources}, {"baseline", "candidate"})
        self.assertEqual({s["sense_id"] for s in sources if s["role"] == "candidate"},
                         {"finance-1", "finance-2"})

    def test_alias_resolves_canonical_headword_without_becoming_a_sense(self):
        source = frame(occurrence(lemma="zephyrs"))
        inv = {"aliases": {"zephyrs": "zephyr"}, "entries": {
            "zephyr": [sense("z1", "a gentle breeze"),
                      sense("z2", "a west wind")],
            "zephyrs": [sense("alias-sense", "must not be used")],
        }}
        block = make_review_block_synthetic(source, inv, "alias")
        case = block["cases"][0]
        texts = {gloss["text"] for gloss in case["glosses"]}
        self.assertIn("a gentle breeze", texts)
        self.assertIn("a west wind", texts)
        self.assertNotIn("must not be used", texts)
        self.assertEqual(block["private"]["canonical_lemma"][case["case_id"]], "zephyr")
        candidate_senses = {source["sense_id"]
                            for value in block["private"]["gloss_key"][case["case_id"]].values()
                            for source in value["sources"] if source["role"] == "candidate"}
        self.assertEqual(candidate_senses, {"z1", "z2"})

    def test_surface_alias_precedes_lemma_alias_like_dispatch(self):
        source = frame(occurrence(surface="zephyrs", display_surface="Zephyrs", lemma="other"))
        inv = {"aliases": {"zephyrs": "zephyr", "other": "wrong"}, "entries": {
            "zephyr": [sense("z1", "a gentle breeze")],
            "wrong": [sense("w1", "wrong sense")],
            "other": [sense("o1", "other sense")],
        }}
        block = make_review_block_synthetic(source, inv, "surface-alias")
        texts = {gloss["text"] for gloss in block["cases"][0]["glosses"]}
        self.assertIn("a gentle breeze", texts)
        self.assertNotIn("wrong sense", texts)
        self.assertNotIn("other sense", texts)
        self.assertEqual(block["private"]["canonical_lemma"][block["cases"][0]["case_id"]],
                         "zephyr")

    def test_surface_alias_chain_and_cycle_match_dispatcher(self):
        source = frame(occurrence(surface="zephyrs", display_surface="Zephyrs", lemma="other"))
        inv = {"aliases": {"zephyrs": "zephyr", "zephyr": "west-wind"},
               "entries": {"west-wind": [sense("w1", "a west wind")],
                           "other": [sense("o1", "other sense")]}}
        block = make_review_block_synthetic(source, inv, "alias-chain")
        self.assertEqual(block["private"]["canonical_lemma"][block["cases"][0]["case_id"]],
                         "west-wind")
        texts = {gloss["text"] for gloss in block["cases"][0]["glosses"]}
        self.assertIn("a west wind", texts)
        self.assertNotIn("other sense", texts)
        cyclic = {"aliases": {"a": "b", "b": "a"}, "entries": {"a": [sense("a1", "A")]}}
        self.assertEqual(_canonical_lemma_for_test(cyclic, "a", "a"), "b")

    def test_display_gloss_is_judged_instead_of_source_definition(self):
        source = frame(occurrence())
        inv = inventory({"id": "r1", "gloss": "a long offline source definition",
                         "display_gloss": "river edge", "judgeable": True})
        block = make_review_block_synthetic(source, inv, "display-gloss")
        texts = {gloss["text"] for gloss in block["cases"][0]["glosses"]}
        self.assertIn("river edge", texts)
        self.assertNotIn("a long offline source definition", texts)
        candidate = next(value for value in block["private"]["gloss_key"][
            block["cases"][0]["case_id"]].values()
                         if any(source["role"] == "candidate" for source in value["sources"]))
        self.assertEqual(candidate["text"], "river edge")
        self.assertEqual(candidate["sources"][0]["source_gloss"],
                         "a long offline source definition")

    def test_predictions_and_emitted_fields_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "prediction"):
            make_review_block_synthetic(frame(occurrence(predictions={"sense_id": "river"})),
                              inventory(sense("river", "a river edge")), "blind")
        with self.assertRaisesRegex(ValueError, "emitted"):
            make_review_block_synthetic(frame(occurrence(context={"emitted_gloss": "secret"})),
                              inventory(sense("river", "a river edge")), "blind")
        with self.assertRaisesRegex(ValueError, "context"):
            make_review_block_synthetic(frame(occurrence(context={"text": "structured"})),
                              inventory(sense("river", "a river edge")), "blind")

    def test_input_hashes_bind_frame_inventory_seed_and_presentation(self):
        source = frame(occurrence())
        inv = inventory(sense("river", "a river edge"))
        block = make_review_block_synthetic(source, inv, "hash-seed")
        self.assertTrue(verify_block_inputs(block, source, inv))
        reordered = {"records": [dict(reversed(list(source["records"][0].items())))],
                     "schema": source["schema"]}
        self.assertEqual(block["input_sha256"],
                         make_review_block_synthetic(reordered, inv, "hash-seed")["input_sha256"])
        changed_frame = copy.deepcopy(source)
        changed_frame["records"][0]["context"] = "A different ⟦bank⟧ sentence."
        with self.assertRaisesRegex(ValueError, "frame"):
            verify_block_inputs(block, changed_frame, inv)
        changed_inventory = copy.deepcopy(inv)
        changed_inventory["entries"]["bank"][0]["gloss"] = "changed"
        with self.assertRaisesRegex(ValueError, "inventory"):
            verify_block_inputs(block, source, changed_inventory)
        self.assertNotEqual(block["input_sha256"],
                            make_review_block_synthetic(source, inv, "other-seed")["input_sha256"])
        stale = response(block, all_verdicts(block, "reject"))
        with self.assertRaisesRegex(ValueError, "Unknown response case|input hash"):
            validate_response(make_review_block_synthetic(source, inv, "other-seed"), stale)

    def test_presentation_swap_is_detected_even_if_block_hash_is_recomputed(self):
        block = make_review_block_synthetic(frame(occurrence()),
                                 inventory(sense("river", "a river edge")), "presentation")
        stale = response(block, all_verdicts(block, "reject"))
        block["cases"][0]["glosses"][0], block["cases"][0]["glosses"][1] = (
            {"gloss_id": "G1", "text": block["cases"][0]["glosses"][1]["text"]},
            {"gloss_id": "G2", "text": block["cases"][0]["glosses"][0]["text"]},
        )
        block["block_sha256"] = input_sha256({k: v for k, v in block.items() if k != "block_sha256"})
        with self.assertRaisesRegex(ValueError, "presentation"):
            teacher_view(block)
        block["presentation_sha256"] = "c" * 64
        block["block_sha256"] = input_sha256({k: v for k, v in block.items() if k != "block_sha256"})
        with self.assertRaisesRegex(ValueError, "presentation"):
            validate_response(block, stale)

    def test_public_projection_hash_binds_every_exposed_field(self):
        block = make_review_block_synthetic(frame(occurrence()),
                                  inventory(sense("river", "a river edge")), "projection")
        original = block["presentation_sha256"]
        block["cases"][0]["evaluable"] = not block["cases"][0]["evaluable"]
        block["block_sha256"] = input_sha256({k: v for k, v in block.items()
                                              if k != "block_sha256"})
        with self.assertRaisesRegex(ValueError, "presentation"):
            teacher_view(block)
        block["presentation_sha256"] = original
        block["block_sha256"] = input_sha256({k: v for k, v in block.items()
                                              if k != "block_sha256"})
        with self.assertRaisesRegex(ValueError, "presentation"):
            validate_response(block, response(block, all_verdicts(block, "reject")))

    def test_missing_context_is_case_status_and_requires_unjudgeable_glosses(self):
        source = frame(occurrence(context="", status="missing_context"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "no-context")
        case = block["cases"][0]
        self.assertEqual(case["case_status"], "missing_context")
        self.assertFalse(case["evaluable"])
        verdicts = all_verdicts(block, "unjudgeable")
        result = validate_response(block, response(block, verdicts, status="missing_context"))
        self.assertFalse(result["evaluable"])
        self.assertEqual(set(result["verdicts"].values()), {"unjudgeable"})
        with self.assertRaisesRegex(ValueError, "context"):
            validate_response(block, response(block, all_verdicts(block, "accept"), status="clear"))

    def test_non_evaluable_default_is_a_gloss_verdict_not_case_rejection(self):
        source = frame(occurrence(baseline_judgeable=False))
        inv = inventory(sense("river", "a river edge"))
        block = make_review_block_synthetic(source, inv, "default-unjudgeable")
        case = block["cases"][0]
        self.assertEqual(case["case_status"], "clear")
        self.assertFalse(block["private"]["default_judgeable"][case["case_id"]])
        baseline_id = block["private"]["baseline_gloss_id"][case["case_id"]]
        candidate_id = next(g["gloss_id"] for g in case["glosses"] if g["gloss_id"] != baseline_id)
        with self.assertRaisesRegex(ValueError, "unjudgeable"):
            validate_response(block, response(block, {baseline_id: "accept", candidate_id: "accept"}))
        result = validate_response(block, response(
            block, {baseline_id: "unjudgeable", candidate_id: "accept"}))
        self.assertFalse(result["evaluable"])
        self.assertEqual(result["finality"], "unjudgeable_gloss")
        self.assertIsNone(result["label_final"])
        self.assertEqual(result["accepted_gloss_ids"], [candidate_id])
        self.assertEqual(result["unjudgeable_gloss_ids"], [baseline_id])

    def test_task4_ready_and_missing_inventory_statuses(self):
        source = frame(
            occurrence("ready", status="ready"),
            occurrence("missing-inventory", status="missing_inventory"),
            occurrence("missing-both", status="missing_context_and_inventory", context=""),
        )
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "frame-v4")
        statuses = {case["case_id"]: case["case_status"] for case in block["cases"]}
        self.assertEqual(statuses[block["private"]["occurrence_to_review_id"]["ready"]], "clear")
        self.assertEqual(
            statuses[block["private"]["occurrence_to_review_id"]["missing-inventory"]],
            "missing_sense")
        self.assertEqual(
            statuses[block["private"]["occurrence_to_review_id"]["missing-both"]],
            "missing_context")
        review_id = block["private"]["occurrence_to_review_id"]["missing-inventory"]
        case = next(c for c in block["cases"] if c["case_id"] == review_id)
        self.assertTrue(case["evaluable"])
        baseline_id = block["private"]["baseline_gloss_id"][review_id]
        verdicts = all_verdicts(block, "reject", review_id)
        verdicts[baseline_id] = "accept"
        result = validate_response(block, response(
            block, verdicts, case_id=review_id, status="missing_sense"))
        self.assertEqual(result["accepted_gloss_ids"], [baseline_id])

    def test_same_context_two_target_bytes_marks_distinct_occurrences(self):
        text = "The bank is across from the river bank."
        first = text.index("bank") + 1
        second = text.index("bank", first) + 1
        source = frame(
            occurrence("occ-first", context=text, surface="bank", target_byte=first,
                       page_ordinal=7, baseline_ordinal=7),
            occurrence("occ-second", context=text, surface="bank", target_byte=second,
                       page_ordinal=8, baseline_ordinal=8),
        )
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "targets")
        first_id = block["private"]["occurrence_to_review_id"]["occ-first"]
        second_id = block["private"]["occurrence_to_review_id"]["occ-second"]
        first_case = next(c for c in block["cases"] if c["case_id"] == first_id)
        second_case = next(c for c in block["cases"] if c["case_id"] == second_id)
        self.assertEqual(first_case["context"], "The ⟦bank⟧ is across from the river bank.")
        self.assertEqual(second_case["context"], "The bank is across from the river ⟦bank⟧.")
        self.assertNotEqual(first_case["context"], second_case["context"])
        self.assertNotEqual(first_case["case_id"], second_case["case_id"])
        self.assertEqual(block["private"]["review_id_to_occurrence"][first_id], "occ-first")
        self.assertEqual(block["private"]["review_id_to_occurrence"][second_id], "occ-second")

    def test_pre_marked_target_without_offset_is_valid_only_if_unambiguous(self):
        source = frame(occurrence(context="The ⟦bank⟧ is clear.", target_byte=None,
                                  surface="bank"))
        block = make_review_block_synthetic(
            source, inventory(sense("river", "a river edge")), "premarked")
        self.assertEqual(block["cases"][0]["case_status"], "clear")
        self.assertEqual(block["cases"][0]["context"], "The ⟦bank⟧ is clear.")
        ambiguous = frame(occurrence(context="The ⟦bank⟧ and ⟦bank⟧.", target_byte=None,
                                     surface="bank"))
        block = make_review_block_synthetic(
            ambiguous, inventory(sense("river", "a river edge")), "ambiguous-mark")
        self.assertEqual(block["cases"][0]["case_status"], "not_evaluable")
        wrong = frame(occurrence(context="The ⟦river⟧ is clear.", target_byte=None,
                                  surface="bank"))
        block = make_review_block_synthetic(
            wrong, inventory(sense("river", "a river edge")), "wrong-mark")
        self.assertEqual(block["cases"][0]["case_status"], "not_evaluable")
        nested = frame(occurrence(context="The ⟦⟦bank⟧⟧ is clear.", target_byte=None,
                                   surface="bank"))
        block = make_review_block_synthetic(
            nested, inventory(sense("river", "a river edge")), "nested-mark")
        self.assertEqual(block["cases"][0]["case_status"], "not_evaluable")

    def test_supplied_target_wins_when_excerpt_has_brackets(self):
        text = "The ⟦bank⟧ is across from the river bank."
        second_char = text.index("bank", text.index("bank") + 1)
        second_byte = len(text[:second_char].encode("utf-8")) + 1
        source = frame(occurrence(context=text, surface="bank",
                                  display_surface="bank", target_byte=second_byte))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "bracket-target")
        case = block["cases"][0]
        self.assertEqual(case["context"],
                         "The ⟪bank⟫ is across from the river ⟦bank⟧.")
        self.assertEqual(case["context"].count("⟦"), 1)
        self.assertEqual(case["context"].count("⟧"), 1)

    def test_display_surface_is_used_for_target_byte(self):
        text = "She banked the plane."
        source = frame(occurrence(
            context=text, surface="bank", display_surface="banked",
            target_byte=text.index("banked") + 1))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "display")
        case = block["cases"][0]
        self.assertEqual(case["context"], "She ⟦banked⟧ the plane.")
        self.assertEqual(case["case_status"], "clear")

    def test_invalid_target_byte_does_not_guess_and_is_not_judgeable(self):
        source = frame(occurrence(context="The bank is here.", target_byte=99))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "bad-target")
        case = block["cases"][0]
        self.assertEqual(case["context"], "The bank is here.")
        self.assertEqual(case["case_status"], "not_evaluable")

    def test_exact_gloss_whitespace_is_preserved(self):
        source = frame(occurrence(baseline_gloss="river edge "))
        inv = inventory(sense("finance", "a financial institution "))
        block = make_review_block_synthetic(source, inv, "exact")
        texts = {g["text"] for g in block["cases"][0]["glosses"]}
        self.assertIn("river edge ", texts)
        self.assertIn("a financial institution ", texts)
        baseline_id = block["private"]["baseline_gloss_id"][block["cases"][0]["case_id"]]
        self.assertEqual(block["private"]["gloss_key"][block["cases"][0]["case_id"]][baseline_id]["text"],
                         "river edge ")


class ResponseValidationTests(unittest.TestCase):
    def setUp(self):
        self.source = frame(occurrence())
        self.inv = inventory(sense("finance", "a financial institution"),
                             sense("river", "a river edge"),
                             sense("flight", "a flight maneuver"))
        self.block = make_review_block_synthetic(self.source, self.inv, "responses")
        self.case_id = self.block["cases"][0]["case_id"]

    def test_two_equally_acceptable_glosses_are_both_retained(self):
        case = self.block["cases"][0]
        accepted = [case["glosses"][0]["gloss_id"], case["glosses"][1]["gloss_id"]]
        verdicts = {g["gloss_id"]: ("accept" if g["gloss_id"] in accepted else "reject")
                    for g in case["glosses"]}
        result = validate_response(self.block, response(self.block, verdicts))
        self.assertEqual(result["accepted_gloss_ids"], accepted)
        self.assertFalse(result["missing_output"])
        self.assertTrue(result["has_explicit_verdicts"])
        self.assertTrue(result["label_final"])

    def test_all_glosses_explicitly_rejected_is_a_complete_non_missing_label(self):
        result = validate_response(self.block, response(self.block, all_verdicts(self.block, "reject")))
        self.assertEqual(result["case_status"], "clear")
        self.assertEqual(result["accepted_gloss_ids"], [])
        self.assertEqual(set(result["verdicts"].values()), {"reject"})
        self.assertFalse(result["missing_output"])
        self.assertTrue(result["has_explicit_verdicts"])
        self.assertTrue(result["label_final"])
        resolved = resolve_qa(result, validate_response(self.block, reviewer_response(
            self.block, all_verdicts(self.block, "reject"))))
        self.assertFalse(resolved["unresolved"])
        self.assertEqual(resolved["gold_gloss_ids"], [])
        self.assertIsNotNone(resolved["final_record"])

    def test_one_omitted_null_or_extra_verdict_is_rejected(self):
        verdicts = all_verdicts(self.block, "accept")
        omitted = dict(verdicts)
        omitted.pop(next(iter(omitted)))
        with self.assertRaisesRegex(ValueError, "verdict"):
            validate_response(self.block, response(self.block, omitted))
        nulled = dict(verdicts)
        nulled[next(iter(nulled))] = None
        with self.assertRaisesRegex(ValueError, "Null"):
            validate_response(self.block, response(self.block, nulled))
        extra = dict(verdicts, G999="reject")
        with self.assertRaisesRegex(ValueError, "verdict"):
            validate_response(self.block, response(self.block, extra))
        invalid = dict(verdicts)
        invalid[next(iter(invalid))] = "accepted"
        with self.assertRaisesRegex(ValueError, "verdict"):
            validate_response(self.block, response(self.block, invalid))

    def test_acceptable_default_with_missing_candidate_sense_remains_judgeable(self):
        block = make_review_block_synthetic(self.source, inventory(), "missing-sense")
        case = block["cases"][0]
        self.assertEqual(case["case_status"], "missing_sense")
        self.assertTrue(case["evaluable"])
        baseline_id = block["private"]["baseline_gloss_id"][case["case_id"]]
        result = validate_response(block, response(block, {baseline_id: "accept"},
                                                   status="missing_sense"))
        self.assertEqual(result["accepted_gloss_ids"], [baseline_id])
        self.assertEqual(result["case_status"], "missing_sense")

    def test_explicit_teacher_failure_preserves_provenance_without_verdicts(self):
        block = self.block
        case_id = block["cases"][0]["case_id"]
        failed = response(block, {}, case_id=case_id, status="teacher_failure",
                          reason="Provider timed out.")
        result = validate_response(block, failed)
        self.assertEqual(result["case_status"], "teacher_failure")
        self.assertEqual(result["finality"], "teacher_failure")
        self.assertFalse(result["missing_output"])
        self.assertEqual(result["reason"], "Provider timed out.")
        self.assertEqual(result["provenance"]["model"], "K3.1 Pro")
        self.assertEqual(result["verdicts"], {})
        batch = validate_batch(block, {case_id: failed}, expected_teacher=TEACHER_PIN)
        self.assertEqual(batch["records"][0]["finality"], "teacher_failure")
        self.assertIsNotNone(batch["final_records"][case_id])
        self.assertEqual(batch["final_records"][case_id]["case_status"], "teacher_failure")
        self.assertEqual(batch["final_labels"][case_id]["finality"], "teacher_failure")
        self.assertIsNone(batch["final_labels"][case_id]["label_final"])
        changed = response(block, {}, case_id=case_id, status="teacher_failure",
                           reason="Provider timed out.", model="unapproved-model")
        with self.assertRaisesRegex(ValueError, "Model identity changed"):
            validate_batch(block, {case_id: changed}, expected_teacher=TEACHER_PIN)

    def test_missing_teacher_output_is_distinct_from_rejected_and_explicit_failure(self):
        source = frame(occurrence("case-1"), occurrence("case-2"), occurrence("case-3"))
        block = make_review_block_synthetic(source, self.inv, "missing-output")
        ids = [case["case_id"] for case in block["cases"]]
        rejected = response(block, all_verdicts(block, "reject", ids[0]), case_id=ids[0])
        failed = response(block, {}, case_id=ids[2], status="teacher_failure",
                          reason="Provider timed out.")
        records = validate_responses(block, {ids[0]: rejected, ids[1]: None, ids[2]: failed})
        by_id = {row["case_id"]: row for row in records}
        self.assertFalse(by_id[ids[0]]["missing_output"])
        self.assertEqual(set(by_id[ids[0]]["verdicts"].values()), {"reject"})
        self.assertTrue(by_id[ids[1]]["missing_output"])
        self.assertEqual(by_id[ids[1]]["case_status"], "teacher_failure")
        self.assertEqual(by_id[ids[1]]["verdicts"], {})
        self.assertFalse(by_id[ids[1]]["label_final"])
        self.assertFalse(by_id[ids[2]]["missing_output"])
        self.assertEqual(by_id[ids[2]]["case_status"], "teacher_failure")
        self.assertEqual(by_id[ids[2]]["verdicts"], {})
        self.assertFalse(by_id[ids[2]]["label_final"])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            validate_responses(block, {ids[0]: rejected, ids[1]: None, ids[2]: failed,
                                       "unknown": rejected})

    def test_prompt_and_presentation_hashes_must_be_lowercase_hex(self):
        verdicts = all_verdicts(self.block, "reject")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            validate_response(self.block, response(
                self.block, verdicts, prompt_sha256="z" * 64))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            validate_response(self.block, response(
                self.block, verdicts, presentation_sha256="g" * 64))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            validate_response(self.block, response(
                self.block, verdicts, input_sha256="A" * 64))

    def test_provenance_must_be_blind_independent_and_bound_to_input_and_presentation(self):
        verdicts = all_verdicts(self.block, "reject")
        with self.assertRaisesRegex(ValueError, "blind"):
            validate_response(self.block, response(self.block, verdicts, blind_to_predictions=False))
        with self.assertRaisesRegex(ValueError, "independent"):
            validate_response(self.block, response(self.block, verdicts, independent=False))
        with self.assertRaisesRegex(ValueError, "input hash"):
            validate_response(self.block, response(self.block, verdicts, input_sha256="0" * 64))
        with self.assertRaisesRegex(ValueError, "presentation"):
            validate_response(self.block, response(self.block, verdicts,
                                                   presentation_sha256="0" * 64))
        with self.assertRaisesRegex(ValueError, "model"):
            validate_response(self.block, response(self.block, verdicts, model=""))
        leaked = response(self.block, verdicts)
        leaked["teacher_verdicts"] = {"G1": "accept"}
        with self.assertRaisesRegex(ValueError, "teacher"):
            validate_response(self.block, leaked)

    def test_blind_independent_reviewer_contract(self):
        teacher = response(self.block, all_verdicts(self.block, "reject"))
        reviewer = reviewer_response(self.block, all_verdicts(self.block, "reject"))
        contract = validate_reviewer_contract(self.block, teacher, reviewer)
        self.assertTrue(contract["independent"])
        self.assertNotEqual(contract["teacher_id"], contract["reviewer_id"])
        same_reviewer = reviewer_response(self.block, all_verdicts(self.block, "reject"),
                                          reviewer_id="teacher-k3")
        with self.assertRaisesRegex(ValueError, "different"):
            validate_reviewer_contract(self.block, teacher, same_reviewer)
        same_model = response(self.block, all_verdicts(self.block, "reject"),
                              pin=TEACHER_PIN, reviewer_id="reviewer-sol")
        with self.assertRaisesRegex(ValueError, "model"):
            validate_reviewer_contract(self.block, teacher, same_model)
        view = reviewer_view(self.block)
        self.assertEqual(view, teacher_view(self.block))
        self.assertNotIn("private", view)
        self.assertNotIn("seed", view)
        self.assertNotIn("block_sha256", view)
        self.assertNotIn("id_key", view)
        self.assertNotIn("teacher_verdicts", json.dumps(view))
        self.assertNotIn("baseline_gloss_id", json.dumps(view))
        self.assertNotIn("source_case", json.dumps(view))
        for case in view["cases"]:
            for gloss in case["glosses"]:
                self.assertEqual(set(gloss), {"gloss_id", "text"})

    def test_teacher_and_reviewer_pins_reject_human_provenance(self):
        block = self.block
        case_id = block["cases"][0]["case_id"]
        human = response(block, all_verdicts(block, "reject", case_id), case_id=case_id,
                         reviewer_type="human", provider=None, model=None,
                         model_version=None, prompt_version=None, prompt_sha256=None)
        # Structural human provenance is allowed; an approved AI pin rejects it.
        self.assertEqual(validate_response(block, human)["case_status"], "clear")
        with self.assertRaisesRegex(ValueError, "AI-only|AI"):
            validate_batch(block, {case_id: human}, expected_teacher=TEACHER_PIN)

    def test_batch_requires_full_teacher_pin_and_enforces_it(self):
        teacher = response(self.block, all_verdicts(self.block, "reject"))
        with self.assertRaisesRegex(ValueError, "pin"):
            validate_batch(self.block, {self.case_id: teacher})
        with self.assertRaisesRegex(ValueError, "pin"):
            validate_batch(self.block, {self.case_id: teacher}, expected_teacher={"model": "K3.1 Pro"})
        batch = validate_batch(self.block, {self.case_id: teacher}, expected_teacher=TEACHER_PIN)
        self.assertEqual(len(batch["records"]), 1)
        self.assertFalse(batch["provider_identity_verified"])
        self.assertFalse(batch["reviewer_independence_verified"])
        self.assertFalse(batch["qa"]["preselected"])
        changed = response(self.block, all_verdicts(self.block, "reject"),
                           model="K3.1 Pro (fallback)")
        with self.assertRaisesRegex(ValueError, "Model identity changed"):
            validate_batch(self.block, {self.case_id: changed}, expected_teacher=TEACHER_PIN)


class QaTests(unittest.TestCase):
    def make_frame(self, count=4):
        return frame(*[
            occurrence(f"occ-{index}", status="painted" if index == 0 else
                       ("ambiguous" if index == 1 else
                        ("teacher_failure" if index == 2 else "missing_context")),
                       context="" if index == 3 else "She sat on the ⟦bank⟧ beside the river.")
            for index in range(count)
        ])

    def test_seeded_qa_includes_failed_and_ambiguous_cases_before_outcomes(self):
        source = self.make_frame()
        self.assertEqual(set(draw_qa(source, "qa-seed", 1.0)),
                         {"occ-0", "occ-1", "occ-2", "occ-3"})
        self.assertEqual(draw_qa(source, "qa-seed", 0.0), [])
        self.assertEqual(draw_qa(source, "qa-seed", 1.0),
                         draw_qa(copy.deepcopy(source), "qa-seed", 1.0))
        targeted = draw_qa(source, "qa-seed", {"default": 0.0, "statuses": {
            "ambiguous": 1.0, "teacher_failure": 1.0, "missing_context": 1.0}})
        self.assertEqual(set(targeted), {"occ-1", "occ-2", "occ-3"})
        augmented = copy.deepcopy(source)
        for case in augmented["records"]:
            case["teacher_outcome"] = "reject"
            case["teacher_accepted_gloss_ids"] = []
        self.assertEqual(draw_qa(source, "qa-seed", 0.5),
                         draw_qa(augmented, "qa-seed", 0.5))
        for bad in (-0.01, 1.01, float("nan")):
            with self.assertRaisesRegex(ValueError, "probability"):
                draw_qa(source, "qa-seed", bad)

    def test_qa_plan_binds_full_frame_and_detects_tampered_draw(self):
        source = self.make_frame()
        plan = make_qa_plan(source, "qa-seed", {"default": 0.5, "strata": {"x": 1.0}})
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "qa-plan")
        info = validate_qa_plan(block, plan)
        self.assertFalse(info["preselected"])
        self.assertFalse(info["trusted"])
        info = validate_qa_plan(block, plan, trusted_draw_sha256=plan["draw_sha256"])
        self.assertTrue(info["preselected"])
        self.assertEqual(info["random_review_ids"],
                         [block["private"]["occurrence_to_review_id"][x] for x in plan["random_ids"]])
        tampered = copy.deepcopy(plan)
        tampered["random_ids"] = []
        tampered["draw_sha256"] = input_sha256({k: v for k, v in tampered.items()
                                                 if k != "draw_sha256"})
        with self.assertRaisesRegex(ValueError, "frozen draw"):
            validate_qa_plan(block, tampered, trusted_draw_sha256=plan["draw_sha256"])
        other = make_review_block_synthetic(frame(occurrence("other")),
                                  inventory(sense("river", "a river edge")), "qa-plan")
        with self.assertRaisesRegex(ValueError, "frame"):
            validate_qa_plan(other, plan, trusted_draw_sha256=plan["draw_sha256"])
        with self.assertRaisesRegex(ValueError, "probability"):
            make_qa_plan(source, "qa-seed", -1)
        self.assertTrue(all(0.0 <= p <= 1.0 for p in plan["inclusion_probabilities"].values()))

    def test_targeted_qa_is_separate_and_never_double_counted_in_random_estimate(self):
        random_ids = ["a", "b"]
        targeted_ids = ["b", "c"]
        split = partition_qa(random_ids, targeted_ids)
        self.assertEqual(split["random_estimate_ids"], ["a", "b"])
        self.assertEqual(split["targeted_only_ids"], ["c"])
        self.assertEqual(split["overlap_ids"], ["b"])
        self.assertEqual(split["combined_unique_ids"], ["a", "b", "c"])

        source = frame(occurrence("a"), occurrence("b"), occurrence("c"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "qa-report")
        review_ids = [block["private"]["occurrence_to_review_id"][x] for x in ("a", "b", "c")]
        plan = make_qa_plan(source, "qa-seed", 1.0)
        teacher, reviewer = [], []
        for review_id in review_ids:
            verdicts = all_verdicts(block, "reject", review_id)
            teacher.append(validate_response(block, response(
                block, verdicts, case_id=review_id)))
            reviewer.append(validate_response(block, reviewer_response(
                block, verdicts, case_id=review_id)))
        reviewer[2]["verdicts"] = dict(reviewer[2]["verdicts"],
                                        **{next(iter(reviewer[2]["verdicts"])): "accept"})
        reviewer[2]["accepted_gloss_ids"] = [next(iter(reviewer[2]["verdicts"]))]
        report = compare_qa(teacher, reviewer, qa_plan=plan, block=block,
                            expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                            trusted_draw_sha256=plan["draw_sha256"])
        self.assertTrue(report["preselected_random"])
        self.assertEqual(report["random"]["n"], 3)
        self.assertEqual(report["random"]["agreement"], 2)
        self.assertEqual(report["random"]["disagreement"], 1)
        self.assertEqual(report["targeted"]["n"], 0)
        self.assertEqual(report["targeted_all"]["n"], 0)
        self.assertEqual(report["random"]["design_adjusted"], True)
        self.assertIn("weighted_disagreement_rate", report["random"])

    def test_occurrence_targeted_ids_join_the_same_review_ids_as_opaque_ids(self):
        source = frame(
            occurrence("occ-a", stratum="random"),
            occurrence("occ-b", stratum="random"),
            occurrence("occ-c", stratum="targeted"),
        )
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "targeted-join")
        review_ids = [block["private"]["occurrence_to_review_id"][name]
                      for name in ("occ-a", "occ-b", "occ-c")]
        plan = make_qa_plan(source, "qa-seed", {"default": 0.0,
                                                "strata": {"random": 1.0, "targeted": 0.0}})
        self.assertEqual(plan["random_ids"], ["occ-a", "occ-b"])
        teacher, reviewer = [], []
        for review_id in review_ids:
            verdicts = all_verdicts(block, "reject", review_id)
            teacher.append(validate_response(block, response(
                block, verdicts, case_id=review_id)))
            reviewer.append(validate_response(block, reviewer_response(
                block, verdicts, case_id=review_id)))
        by_occurrence = compare_qa(
            teacher, reviewer, qa_plan=plan, block=block,
            targeted_ids=["occ-c", "occ-b"],
            expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                            trusted_draw_sha256=plan["draw_sha256"])
        by_review = compare_qa(
            teacher, reviewer, qa_plan=plan, block=block,
            targeted_ids=[review_ids[2], review_ids[1]],
            expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                            trusted_draw_sha256=plan["draw_sha256"])
        self.assertEqual(by_occurrence["targeted_only_ids"], [review_ids[2]])
        self.assertEqual(by_occurrence["overlap_ids"], [review_ids[1]])
        self.assertEqual(by_occurrence["targeted_all"]["n"], 2)
        self.assertEqual(by_occurrence["targeted_all"], by_review["targeted_all"])
        self.assertEqual(by_occurrence["combined_unique_ids"],
                         by_review["combined_unique_ids"])
        self.assertEqual(by_occurrence["random"], by_review["random"])
        self.assertTrue(by_occurrence["preselected_random"])

        responses = {review_id: response(
            block, all_verdicts(block, "reject", review_id), case_id=review_id)
            for review_id in review_ids}
        reviewer_responses = {review_id: reviewer_response(
            block, all_verdicts(block, "reject", review_id), case_id=review_id)
            for review_id in review_ids}
        batch = validate_batch(
            block, responses, expected_teacher=TEACHER_PIN,
            expected_reviewer=REVIEWER_PIN, qa_plan=plan,
            reviewer_responses=reviewer_responses,
            targeted_ids=["occ-c", "occ-b"],
            trusted_draw_sha256=plan["draw_sha256"])
        self.assertEqual(batch["qa"]["targeted_only_ids"], [review_ids[2]])
        self.assertEqual(batch["qa"]["overlap_ids"], [review_ids[1]])

    def test_qa_weighted_estimate_uses_inclusion_probabilities(self):
        records = []
        for index in range(10):
            records.append(occurrence(f"hard-{index}", stratum="hard"))
        for index in range(90):
            records.append(occurrence(f"easy-{index}", stratum="easy"))
        source = frame(*records)
        plan = make_qa_plan(source, "weighted-seed", {"default": 0.1, "strata": {"hard": 1.0,
                                                                                "easy": 0.1}})
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "weighted")
        teacher, reviewer = [], []
        for case in block["cases"]:
            review_id = case["case_id"]
            verdicts = all_verdicts(block, "reject", review_id)
            teacher.append(validate_response(block, response(block, verdicts, case_id=review_id)))
            source_id = block["private"]["review_id_to_occurrence"][review_id]
            if source_id.startswith("hard-"):
                disagree = dict(verdicts)
                disagree[next(iter(disagree))] = "accept"
                reviewer.append(validate_response(block, reviewer_response(
                    block, disagree, case_id=review_id)))
            else:
                reviewer.append(validate_response(block, reviewer_response(
                    block, verdicts, case_id=review_id)))
        report = compare_qa(teacher, reviewer, qa_plan=plan, block=block,
                            expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                            trusted_draw_sha256=plan["draw_sha256"])
        random = report["random"]
        self.assertTrue(random["design_adjusted"])
        self.assertEqual(report["inclusion_probabilities"][
            block["private"]["occurrence_to_review_id"]["hard-0"]], 1.0)
        self.assertEqual(report["inclusion_probabilities"][
            block["private"]["occurrence_to_review_id"]["easy-0"]], 0.1)
        easy_selected = sum(1 for source_id in plan["random_ids"] if source_id.startswith("easy-"))
        expected_rate = 10.0 / (10.0 + 10.0 * easy_selected)
        self.assertAlmostEqual(random["weighted_disagreement_rate"], expected_rate)
        raw_rate = random["disagreement"] / random["comparable"]
        self.assertNotAlmostEqual(random["weighted_disagreement_rate"], raw_rate)

    def test_failed_and_nonjudgeable_reviews_are_not_resolved_as_empty_gold(self):
        source = frame(occurrence())
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "resolve")
        case_id = block["cases"][0]["case_id"]
        teacher_failure = validate_responses(block, {case_id: None})[0]
        reviewer = validate_response(block, reviewer_response(
            block, all_verdicts(block, "reject", case_id), case_id=case_id))
        resolved = resolve_qa(teacher_failure, reviewer)
        self.assertTrue(resolved["unresolved"])
        self.assertIsNone(resolved["gold_gloss_ids"])
        self.assertIsNone(resolved["final_record"])

        not_evaluable = validate_response(block, response(
            block, all_verdicts(block, "unjudgeable", case_id), case_id=case_id,
            status="not_evaluable"))
        resolved = resolve_qa(not_evaluable, not_evaluable)
        self.assertTrue(resolved["unresolved"])
        self.assertIsNone(resolved["gold_gloss_ids"])
        self.assertIsNone(resolved["final_record"])

        adjudicated_failure = resolve_qa(teacher_failure, reviewer, teacher_failure)
        self.assertTrue(adjudicated_failure["unresolved"])
        self.assertIsNone(adjudicated_failure["gold_gloss_ids"])

    def test_pre_adjudication_disagreement_is_unresolved_and_never_forces_one_gold_id(self):
        source = frame(occurrence())
        inv = inventory(sense("river", "a river edge"), sense("finance", "a financial institution"))
        block = make_review_block_synthetic(source, inv, "adjudicate")
        case = block["cases"][0]
        case_id = case["case_id"]
        first, second = case["glosses"][0]["gloss_id"], case["glosses"][1]["gloss_id"]
        teacher_response = response(block, {first: "accept",
                                            **{g["gloss_id"]: "reject" for g in case["glosses"][1:]}},
                                    case_id=case_id)
        reviewer = reviewer_response(block, {second: "accept",
                                             **{g["gloss_id"]: "reject" for g in case["glosses"]
                                                if g["gloss_id"] != second}}, case_id=case_id)
        teacher = validate_response(block, teacher_response)
        reviewer_record = validate_response(block, reviewer)
        unresolved = resolve_qa(teacher, reviewer_record)
        self.assertTrue(unresolved["unresolved"])
        self.assertIsNone(unresolved["gold_gloss_ids"])
        self.assertEqual(unresolved["pre_adjudication"]["teacher_accepted_gloss_ids"], [first])
        self.assertEqual(unresolved["pre_adjudication"]["reviewer_accepted_gloss_ids"], [second])
        self.assertNotIn("gold_gloss_id", unresolved)

        adjudicator = adjudicator_response(
            block, {first: "accept", second: "accept",
                    **{g["gloss_id"]: "reject" for g in case["glosses"]
                       if g["gloss_id"] not in {first, second}}}, case_id=case_id)
        self.assertTrue(validate_adjudicator_contract(
            block, teacher_response, reviewer, adjudicator,
            expected_adjudicator=ADJUDICATOR_PIN))
        adjudicator_record = validate_response(block, adjudicator)
        resolved = resolve_qa(teacher, reviewer_record, adjudicator_record)
        self.assertFalse(resolved["unresolved"])
        self.assertTrue(resolved["adjudicated"])
        self.assertEqual(resolved["gold_gloss_ids"], [first, second])
        self.assertEqual(resolved["final_record"]["case_status"], "clear")
        self.assertNotIn("gold_gloss_id", resolved)

    def test_missing_output_is_unresolved_not_a_rejection(self):
        source = frame(occurrence("case-1"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "missing-resolve")
        case_id = block["cases"][0]["case_id"]
        reviewer = validate_response(block, reviewer_response(
            block, all_verdicts(block, "reject", case_id), case_id=case_id))
        missing = validate_responses(block, {case_id: None})[0]
        resolved = resolve_qa(missing, reviewer)
        self.assertTrue(resolved["unresolved"])
        self.assertIsNone(resolved["gold_gloss_ids"])
        self.assertEqual(resolved["reason"], "missing_teacher_output")

    def test_validate_batch_requires_reviewer_for_preselected_qa_and_same_teacher_cannot_review(self):
        source = frame(occurrence("occ-1"), occurrence("occ-2"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "qa-admit")
        plan = make_qa_plan(source, "qa-seed", 1.0)
        responses = {case["case_id"]: response(block, all_verdicts(block, "reject", case["case_id"]),
                                               case_id=case["case_id"])
                     for case in block["cases"]}
        with self.assertRaisesRegex(ValueError, "reviewer identity pin"):
            validate_batch(block, responses, expected_teacher=TEACHER_PIN, qa_plan=plan)
        reviewer = {case["case_id"]: reviewer_response(
            block, all_verdicts(block, "reject", case["case_id"]), case_id=case["case_id"])
            for case in block["cases"]}
        batch = validate_batch(block, responses, expected_teacher=TEACHER_PIN,
                               expected_reviewer=REVIEWER_PIN, qa_plan=plan,
                               reviewer_responses=reviewer,
                               trusted_draw_sha256=plan["draw_sha256"])
        self.assertTrue(batch["qa"]["preselected"])
        self.assertTrue(batch["qa"]["trusted"])
        self.assertEqual(len(batch["resolutions"]), 2)
        self.assertFalse(batch["reviewer_independence_verified"])
        same = {case["case_id"]: response(
            block, all_verdicts(block, "reject", case["case_id"]), case_id=case["case_id"],
            reviewer_id="teacher-k3")
            for case in block["cases"]}
        with self.assertRaisesRegex(ValueError, "different"):
            validate_batch(block, responses, expected_teacher=TEACHER_PIN,
                           expected_reviewer=TEACHER_PIN, qa_plan=plan,
                           reviewer_responses=same,
                           trusted_draw_sha256=plan["draw_sha256"])


class EvaluationHandoffTests(unittest.TestCase):
    def test_handoff_preserves_frame_metadata_and_exact_emission_for_evaluator(self):
        source = frame(occurrence("occ-13", page=9, page_ordinal=13, baseline_ordinal=13,
                                  cap_eligible=False, baseline_gloss="river edge ",
                                  stratum="challenge", weight=2.5))
        block = make_review_block_synthetic(source, inventory(sense("finance", "a financial institution ")),
                                  "handoff")
        case_id = block["cases"][0]["case_id"]
        verdicts = all_verdicts(block, "reject", case_id)
        baseline_id = block["private"]["baseline_gloss_id"][case_id]
        verdicts[baseline_id] = "accept"
        joined = evaluation_cases(block, {case_id: response(block, verdicts, case_id=case_id)})
        self.assertEqual(len(joined), 1)
        case = joined[0]
        self.assertEqual(case["occurrence_id"], "occ-13")
        self.assertEqual(case["source_case_id"], "occ-13")
        self.assertEqual(case["frame_case_id"], "occ-13")
        self.assertEqual(case["book"], "book-A")
        self.assertEqual(case["page"], 9)
        self.assertEqual(full_page_ordinal(case), 13)
        self.assertEqual(cap_status(case), "overflow")
        self.assertEqual(_weight(case), 2.5)
        self.assertEqual(_stratum(case), "challenge")
        self.assertEqual(case["baseline_gloss"], "river edge ")
        self.assertEqual(case["presentation_sha256"], block["presentation_sha256"])
        self.assertEqual(case["response"]["accepted_gloss_ids"], [baseline_id])
        self.assertEqual(case["response"]["verdicts"], verdicts)
        self.assertTrue(case["label_final"])
        self.assertEqual(case["frame"]["page_ordinal"], 13)
        self.assertEqual(case["_block_private"]["occurrence_id"], "occ-13")
        self.assertNotIn("teacher", json.dumps(case["glosses"]).casefold())

    def test_unresolved_disagreement_is_not_scored_as_teacher_gold(self):
        source = frame(occurrence("occ-1"))
        inv = inventory(sense("river", "a river edge"), sense("finance", "a financial institution"))
        block = make_review_block_synthetic(source, inv, "unresolved-handoff")
        case_id = block["cases"][0]["case_id"]
        first, second = (block["cases"][0]["glosses"][0]["gloss_id"],
                         block["cases"][0]["glosses"][1]["gloss_id"])
        teacher = response(block, {first: "accept",
                                   **{g["gloss_id"]: "reject" for g in block["cases"][0]["glosses"][1:]}},
                           case_id=case_id)
        reviewer = reviewer_response(block, {second: "accept",
                                             **{g["gloss_id"]: "reject"
                                                for g in block["cases"][0]["glosses"]
                                                if g["gloss_id"] != second}}, case_id=case_id)
        plan = make_qa_plan(source, "qa-seed", 1.0)
        joined = evaluation_cases(block, {case_id: teacher},
                                  reviewer_responses={case_id: reviewer}, qa_plan=plan,
                                  expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                            trusted_draw_sha256=plan["draw_sha256"])
        case = joined[0]
        self.assertIsNone(case["response"])
        self.assertFalse(case["label_final"])
        self.assertEqual(case["label_source"], "unresolved")
        self.assertTrue(case["qa_resolution"]["unresolved"])
        self.assertIsNone(case["qa_resolution"]["gold_gloss_ids"])

        adjudicator = adjudicator_response(
            block, {first: "accept", second: "accept",
                    **{g["gloss_id"]: "reject" for g in block["cases"][0]["glosses"]
                       if g["gloss_id"] not in {first, second}}}, case_id=case_id)
        with self.assertRaisesRegex(ValueError, "adjudicator pin"):
            evaluation_cases(block, {case_id: teacher},
                             reviewer_responses={case_id: reviewer},
                             adjudications={case_id: adjudicator}, qa_plan=plan,
                             expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                             trusted_draw_sha256=plan["draw_sha256"])
        joined = evaluation_cases(block, {case_id: teacher},
                                  reviewer_responses={case_id: reviewer},
                                  adjudications={case_id: adjudicator}, qa_plan=plan,
                                  expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                                  trusted_draw_sha256=plan["draw_sha256"],
                                  expected_adjudicator=ADJUDICATOR_PIN)
        case = joined[0]
        self.assertTrue(case["label_final"])
        self.assertEqual(case["label_source"], "adjudication")
        self.assertEqual(set(case["response"]["accepted_gloss_ids"]), {first, second})
        human = adjudicator_response(
            block, {first: "accept", second: "accept"},
            case_id=case_id, reviewer_id="human-1", reviewer_type="human",
            provider=None, model=None, model_version=None, prompt_version=None,
            prompt_sha256=None)
        with self.assertRaisesRegex(ValueError, "AI-only|AI|Model identity changed|Human"):
            evaluation_cases(block, {case_id: teacher},
                             reviewer_responses={case_id: reviewer},
                             adjudications={case_id: human}, qa_plan=plan,
                             expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                             trusted_draw_sha256=plan["draw_sha256"],
                             expected_adjudicator=ADJUDICATOR_PIN)

    def test_missing_output_remains_missing_not_all_rejected(self):
        source = frame(occurrence("occ-1"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")), "missing-handoff")
        case_id = block["cases"][0]["case_id"]
        joined = evaluation_cases(block, {case_id: None})
        self.assertTrue(joined[0]["response"]["missing_output"])
        self.assertIsNone(joined[0]["label_final"])
        self.assertEqual(joined[0]["finality"], "missing_output")
        self.assertEqual(joined[0]["response"]["case_status"], "teacher_failure")
        self.assertEqual(joined[0]["response"]["verdicts"], {})
        self.assertEqual(joined[0]["occurrence_id"], "occ-1")


class QaIdentityJoinTests(unittest.TestCase):
    def test_synthetic_mode_is_explicit_and_real_requires_files(self):
        source = frame(occurrence())
        inv = inventory(sense("river", "a river edge"))
        with self.assertRaisesRegex(ValueError, "make_review_block_from_bundle"):
            make_review_block(source, inv, "implicit-real")
        block = make_review_block_synthetic(source, inv, "synthetic")
        self.assertFalse(block["private"]["real_inventory"])
        with self.assertRaisesRegex(TypeError, "inventory_evidence"):
            make_review_block(source, inv, "bad-synthetic",
                              inventory_evidence={"inventory_id": "x"}, synthetic=True)
        with self.assertRaisesRegex(ValueError, "make_review_block_from_bundle"):
            make_review_block(source, dict(inv, inventory_id="abc"), "missing-files")
        evidence = {"inventory_id": "abc", "runtime_sha256": "a" * 64,
                    "metadata_sha256": "b" * 64}
        real = dict(inv, schema="lexiread-lesk-runtime-v2", inventory_id="abc")
        with self.assertRaisesRegex(TypeError, "inventory_evidence|_real_inventory"):
            make_review_block(source, real, "fake-evidence",
                              inventory_evidence=evidence,
                              _real_inventory=True)
        with self.assertRaisesRegex(TypeError, "inventory_evidence|_real_inventory"):
            make_review_block(source, real, "fake-evidence-2",
                              inventory_evidence=evidence)

    def test_real_builder_verifies_files_and_binds_evidence(self):
        from tools.wsd import inventory_v2
        source = frame(occurrence())
        inv = {
            "schema": "lexiread-lesk-runtime-v2",
            "source": "synthetic",
            "generation_source_sha256": "1" * 64,
            "normalizer_sha256": "2" * 64,
            "entries": {"bank": [{"id": "river", "gloss": "a river edge"}]},
            "aliases": {},
            "omitted_senses": [],
        }
        inv["inventory_id"] = inventory_v2._digest(
            {key: value for key, value in inv.items() if key != "inventory_id"})
        with tempfile.TemporaryDirectory(dir=inventory_v2.PRIVATE_ROOT) as directory:
            root = Path(directory)
            runtime = root / "inventory.lua"
            metadata = root / "inventory.json"
            runtime_hash, metadata_hash = inventory_v2.write_inventory_bundle(
                runtime, metadata, inv)
            block = make_review_block_from_bundle(source, runtime, metadata, "real-files")
            self.assertTrue(block["private"]["real_inventory"])
            self.assertTrue(block["private"]["inventory_bundle_verified"])
            self.assertTrue(block["private"]["inventory_bundle_file_verified"])
            self.assertFalse(block["private"]["provider_identity_verified"])
            self.assertEqual(block["private"]["inventory_runtime_sha256"], runtime_hash)
            self.assertEqual(block["private"]["inventory_metadata_sha256"], metadata_hash)
            self.assertNotIn("inventory_runtime_sha256", inv)
            self.assertNotIn("inventory_bundle_evidence", inv)
            with self.assertRaisesRegex(ValueError, "make_review_block_from_bundle"):
                make_review_block(source, inv, "still-not-real")

    def test_real_builder_rejects_bundle_evidence_with_wrong_schema(self):
        from tools.wsd import annotate_v2
        source = frame(occurrence())
        inv = {"schema": "lexiread-lesk-runtime-v2", "inventory_id": "abc",
               "entries": {}, "aliases": {}}
        evidence = {"schema": "wrong", "inventory_id": "abc",
                    "runtime_sha256": "a" * 64, "metadata_sha256": "b" * 64}
        with self.assertRaisesRegex(ValueError, "schema"):
            annotate_v2._validate_inventory_evidence(inv, evidence)

    def test_real_builder_does_not_accept_forged_evidence_or_missing_marker(self):
        from tools.wsd import inventory_v2
        source = frame(occurrence())
        inv = {
            "schema": "lexiread-lesk-runtime-v2",
            "source": "synthetic",
            "generation_source_sha256": "1" * 64,
            "normalizer_sha256": "2" * 64,
            "entries": {"bank": [{"id": "river", "gloss": "a river edge"}]},
            "aliases": {},
            "omitted_senses": [],
        }
        inv["inventory_id"] = inventory_v2._digest(
            {key: value for key, value in inv.items() if key != "inventory_id"})
        with tempfile.TemporaryDirectory(dir=inventory_v2.PRIVATE_ROOT) as directory:
            root = Path(directory)
            runtime = root / "inventory.lua"
            metadata = root / "inventory.json"
            inventory_v2.write_inventory_bundle(runtime, metadata, inv)
            marker = Path(str(runtime) + ".complete.json")
            marker.unlink()
            with self.assertRaisesRegex(ValueError, "completion marker"):
                make_review_block_from_bundle(source, runtime, metadata, "missing-marker")

    def test_bundle_is_evaluator_consumable_and_digest_bound(self):
        source = frame(occurrence("occ-1"))
        block = make_review_block_synthetic(
            source, inventory(sense("river", "a river edge")), "bundle")
        case_id = block["cases"][0]["case_id"]
        verdicts = all_verdicts(block, "reject", case_id)
        responses = {case_id: response(block, verdicts, case_id=case_id)}
        bundle = evaluation_bundle(block, responses, expected_teacher=TEACHER_PIN)
        self.assertIn("block", bundle)
        self.assertIn("validated_batch", bundle)
        expanded = _expand_block(bundle["block"], {"validated_batch": bundle["validated_batch"]})
        self.assertEqual(len(expanded), 1)
        self.assertTrue(_prepare_annotation(expanded[0])["judgeable"])
        altered = copy.deepcopy(bundle["block"])
        altered["cases"][0]["context"] = "Different context for the same word."
        with self.assertRaisesRegex(ValueError, "Presentation hash mismatch"):
            _expand_block(altered, {"validated_batch": bundle["validated_batch"]})
        stale = dict(bundle["validated_batch"]["final_records"][case_id])
        stale["presentation_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "presentation"):
            _validate_presentation = __import__(
                "tools.wsd.annotate_v2", fromlist=["_validate_record_presentation"]
            )._validate_record_presentation
            _validate_presentation(stale, bundle["presentation"], "stale")

    def test_teacher_only_bundle_requires_ai_pin_and_diagnostic_is_preserved(self):
        source = frame(occurrence("occ-1"), occurrence("occ-2"))
        block = make_review_block_synthetic(
            source, inventory(sense("river", "a river edge")), "teacher-only")
        ids = [case["case_id"] for case in block["cases"]]
        responses = {case_id: response(
            block, all_verdicts(block, "reject", case_id), case_id=case_id)
            for case_id in ids}
        with self.assertRaisesRegex(ValueError, "pin"):
            evaluation_bundle(block, responses)
        human = response(block, all_verdicts(block, "reject", ids[0]), case_id=ids[0],
                         reviewer_type="human", provider=None, model=None,
                         model_version=None, prompt_version=None, prompt_sha256=None)
        with self.assertRaisesRegex(ValueError, "AI-only|AI"):
            evaluation_bundle(block, {ids[0]: human, ids[1]: responses[ids[1]]},
                              expected_teacher=TEACHER_PIN)
        plan = make_qa_plan(source, "qa-seed", 1.0)
        reviewer = {case_id: reviewer_response(
            block, all_verdicts(block, "reject", case_id), case_id=case_id)
            for case_id in ids}
        bundle = evaluation_bundle(block, responses, qa_plan=plan,
                                  reviewer_responses=reviewer,
                                  expected_teacher=TEACHER_PIN,
                                  expected_reviewer=REVIEWER_PIN)
        self.assertIsInstance(bundle["qa_diagnostic"], dict)
        self.assertTrue(bundle["qa_diagnostic_mode"])
        self.assertEqual(bundle["qa"]["random_estimate_ids"], [])
        self.assertTrue(all(isinstance(case["qa_diagnostic"], dict)
                            for case in bundle["cases"]))
        self.assertTrue(any(case["qa_diagnostic"]["random"] for case in bundle["cases"]))


    def test_reviewer_and_adjudication_keys_must_be_admitted_opaque_ids(self):
        source = frame(occurrence("occ-1"), occurrence("occ-2"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "qa-keys")
        ids = [case["case_id"] for case in block["cases"]]
        responses = {case_id: response(block, all_verdicts(block, "reject", case_id),
                                       case_id=case_id) for case_id in ids}
        reviewer = {case_id: reviewer_response(
            block, all_verdicts(block, "reject", case_id), case_id=case_id)
            for case_id in ids}
        occurrence_keyed = dict(reviewer)
        occurrence_keyed["occ-1"] = occurrence_keyed.pop(ids[0])
        plan = make_qa_plan(source, "qa-seed", 1.0)
        with self.assertRaisesRegex(ValueError, "Reviewer response IDs"):
            validate_batch(block, responses, expected_teacher=TEACHER_PIN,
                           expected_reviewer=REVIEWER_PIN, qa_plan=plan,
                           reviewer_responses=occurrence_keyed,
                           trusted_draw_sha256=plan["draw_sha256"])
        with self.assertRaisesRegex(ValueError, "Adjudication IDs"):
            validate_batch(block, responses, expected_teacher=TEACHER_PIN,
                           expected_reviewer=REVIEWER_PIN, qa_plan=plan,
                           reviewer_responses=reviewer,
                           adjudications={"occ-1": adjudicator_response(
                               block, all_verdicts(block, "reject", ids[0]),
                               case_id=ids[0])},
                           trusted_draw_sha256=plan["draw_sha256"])

    def test_response_digest_must_match_scoring_presentation(self):
        source = frame(occurrence("occ-1"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "digest-a")
        case_id = block["cases"][0]["case_id"]
        record = validate_response(block, response(
            block, all_verdicts(block, "reject", case_id), case_id=case_id))
        other = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "digest-b")
        other_case_id = other["cases"][0]["case_id"]
        stale = response(other, all_verdicts(other, "reject", other_case_id),
                         case_id=other_case_id,
                         presentation_sha256=record["presentation_sha256"])
        with self.assertRaisesRegex(ValueError, "presentation"):
            validate_batch(other, {other_case_id: stale}, expected_teacher=TEACHER_PIN)

    def test_large_batch_does_not_copy_full_presentation_per_case(self):
        records = [occurrence(f"occ-{index}") for index in range(250)]
        source = frame(*records)
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "large")
        responses = {}
        for case in block["cases"]:
            responses[case["case_id"]] = response(
                block, all_verdicts(block, "reject", case["case_id"]),
                case_id=case["case_id"])
        bundle = evaluation_bundle(block, responses, expected_teacher=TEACHER_PIN)
        self.assertEqual(len(bundle["presentation"]["cases"]), 250)
        self.assertEqual(len(bundle["presentation_cases"]), 250)
        for case in bundle["cases"]:
            self.assertNotIn("_presentation_cases", case)
            self.assertEqual(case["_presentation_ref"], block["presentation_sha256"])

    def test_inventory_bundle_gate_requires_explicit_real_path(self):
        with self.assertRaisesRegex(ValueError, "explicitly required"):
            validate_inventory_bundle_gate("runtime.lua", "metadata.json")
        with self.assertRaisesRegex(Exception, "."):
            validate_inventory_bundle_gate("missing-runtime.lua", "missing.json",
                                           required=True)


class UntrustedAndIndependenceTests(unittest.TestCase):
    def test_untrusted_draw_is_diagnostic_and_does_not_change_labels_or_cohorts(self):
        source = frame(occurrence("occ-1"), occurrence("occ-2"))
        inv = inventory(sense("river", "a river edge"),
                        sense("finance", "a financial institution"))
        block = make_review_block_synthetic(source, inv, "untrusted")
        ids = [case["case_id"] for case in block["cases"]]
        responses, reviewer = {}, {}
        for case_id in ids:
            verdicts = all_verdicts(block, "reject", case_id)
            responses[case_id] = response(block, verdicts, case_id=case_id)
            reviewer[case_id] = reviewer_response(block, verdicts, case_id=case_id)
        plan = make_qa_plan(source, "post-outcome-seed", 1.0)
        cases = evaluation_cases(block, responses, reviewer_responses=reviewer,
                                 qa_plan=plan, targeted_ids=["occ-2"],
                                 expected_teacher=TEACHER_PIN,
                                 expected_reviewer=REVIEWER_PIN)
        self.assertTrue(all(case["qa_diagnostic"] for case in cases))
        self.assertFalse(any(case["qa_trusted"] for case in cases))
        self.assertFalse(any(case.get("qa_random") for case in cases))
        self.assertFalse(any(case.get("targeted_qa") for case in cases))
        self.assertTrue(all(case["qa_resolution"] is None for case in cases))
        self.assertTrue(all(case["response"] is not None for case in cases))
        self.assertTrue(all(case["label_source"] == "teacher" for case in cases))
        batch = validate_batch(block, responses, expected_teacher=TEACHER_PIN,
                               expected_reviewer=REVIEWER_PIN, qa_plan=plan,
                               reviewer_responses=reviewer, targeted_ids=["occ-2"])
        self.assertFalse(batch["qa"]["preselected"])
        self.assertFalse(batch["qa_trusted"])
        self.assertEqual(batch["resolutions"], {})
        self.assertTrue(all(item["qa_resolution"] is None
                            for item in batch["final_labels"].values()))
        self.assertTrue(all(item is not None for item in batch["final_records"].values()))

    def test_targeted_qa_requires_independent_reviewer_even_without_random_plan(self):
        source = frame(occurrence("occ-1"))
        block = make_review_block_synthetic(source, inventory(sense("river", "a river edge")),
                                  "targeted-independence")
        case_id = block["cases"][0]["case_id"]
        teacher = validate_response(block, response(
            block, all_verdicts(block, "reject", case_id), case_id=case_id))
        with self.assertRaisesRegex(ValueError, "different"):
            compare_qa([teacher], [teacher], block=block, targeted_ids=[case_id],
                       expected_teacher=TEACHER_PIN, expected_reviewer=TEACHER_PIN)


class EvaluatorIntegrationTests(unittest.TestCase):
    def test_presentation_and_final_dispositions_work_on_both_evaluator_paths(self):
        source = frame(occurrence("occ-1"), occurrence("occ-2"))
        inv = inventory(sense("river", "a river edge"),
                        sense("finance", "a financial institution"))
        block = make_review_block_synthetic(source, inv, "evaluator")
        ids = [case["case_id"] for case in block["cases"]]
        responses = {}
        reviewer = {}
        for index, case_id in enumerate(ids):
            verdicts = all_verdicts(block, "reject", case_id)
            if index == 0:
                verdicts[next(iter(verdicts))] = "accept"
            responses[case_id] = response(block, verdicts, case_id=case_id)
            reviewer[case_id] = reviewer_response(block, verdicts, case_id=case_id)
        plan = make_qa_plan(source, "qa-seed", 1.0)
        batch = validate_batch(block, responses, expected_teacher=TEACHER_PIN,
                               expected_reviewer=REVIEWER_PIN, qa_plan=plan,
                               reviewer_responses=reviewer,
                               trusted_draw_sha256=plan["draw_sha256"])
        cases = evaluation_cases(block, responses, reviewer_responses=reviewer,
                                 qa_plan=plan, expected_teacher=TEACHER_PIN,
                                 expected_reviewer=REVIEWER_PIN,
                                 trusted_draw_sha256=plan["draw_sha256"])
        expanded = _expand_block(block, {"validated_batch": batch})
        for case in expanded:
            result = _prepare_annotation(case)
            self.assertTrue(result["judgeable"])
            self.assertEqual(case["presentation_sha256"], block["presentation_sha256"])
            self.assertEqual(case["public_nonce"], block["public_nonce"])
            self.assertEqual(case["_presentation_cases"], block["public_cases"])
        self.assertTrue(all("_presentation_cases" not in case for case in cases))
        self.assertTrue(all(case["_presentation_ref"] == block["presentation_sha256"]
                            for case in cases))
        self.assertTrue(batch["final_records"])
        self.assertTrue(batch["final_labels"])
        self.assertEqual(batch["presentation_cases"], block["public_cases"])
        predictions = {}
        for case in cases:
            for policy in ("baseline", "confidence", "top"):
                predictions[f"{case['occurrence_id']}:{policy}"] = {
                    "case_id": case["occurrence_id"],
                    "policy": policy,
                    "emitted_gloss": case["baseline_gloss"],
                    "glosses": {case["baseline_gloss"]: 1.0},
                    "ranking": [{"gloss": case["baseline_gloss"], "score": 1.0}],
                }
        report = evaluate_paired(expanded, predictions, {"require_freeze_receipt": False})
        self.assertEqual(report["overall"]["denominator"], 2)
        direct = evaluate_paired(json.loads(json.dumps(cases)), predictions,
                                 {"require_freeze_receipt": False})
        self.assertEqual(direct["overall"]["denominator"], 2)
        altered = copy.deepcopy(cases)
        altered[1]["context"] = "A different target context."
        with self.assertRaisesRegex(ValueError, "shared presentation"):
            evaluate_paired(altered, predictions, {"require_freeze_receipt": False})

        # Both evaluator input paths expose identical final labels/cohort.
        expanded = _expand_block(block, {"validated_batch": batch})
        self.assertEqual(batch["presentation_cases"], block["public_cases"])
        self.assertEqual(batch["presentation"]["cases"], block["public_cases"])
        for case in cases:
            self.assertNotIn("_presentation_cases", case)
            self.assertEqual(case["_presentation_ref"], block["presentation_sha256"])
            self.assertIn(case["case_id"], batch["final_labels"])
            self.assertIn(case["case_id"], batch["resolutions"])
        self.assertTrue(all(item["qa_resolution"] is not None for item in
                            batch["final_labels"].values()))
        self.assertTrue(all(item["label_final"] for item in batch["final_labels"].values()))
        self.assertTrue(all(item["response"] is not None for item in expanded))
        self.assertTrue(all(item["qa_resolution"] is not None for item in expanded))
        self.assertEqual({item["case_id"] for item in expanded},
                         {item["case_id"] for item in cases})
        bundle = evaluation_bundle(block, responses, expected_teacher=TEACHER_PIN)
        self.assertEqual(bundle["presentation"]["cases"], block["public_cases"])
        self.assertTrue(all("_presentation_cases" not in item for item in bundle["cases"]))

    def test_unresolved_qa_and_ordinary_exclusions_use_distinct_reasons(self):
        source = frame(
            occurrence("occ-1", stratum="qa"),
            occurrence("occ-2", context="", status="missing_context", stratum="none"),
        )
        inv = inventory(sense("river", "a river edge"),
                        sense("finance", "a financial institution"))
        block = make_review_block_synthetic(source, inv, "reasons")
        first_id = block["private"]["occurrence_to_review_id"]["occ-1"]
        second_id = block["private"]["occurrence_to_review_id"]["occ-2"]
        first, second = (block["cases"][0]["glosses"][0]["gloss_id"],
                         block["cases"][0]["glosses"][1]["gloss_id"])
        teacher = response(block, {first: "accept",
                                   **{g["gloss_id"]: "reject"
                                      for g in block["cases"][0]["glosses"][1:]}},
                           case_id=first_id)
        reviewer = reviewer_response(
            block, {second: "accept",
                    **{g["gloss_id"]: "reject" for g in block["cases"][0]["glosses"]
                       if g["gloss_id"] != second}}, case_id=first_id)
        plan = make_qa_plan(source, "qa-seed", {"default": 0.0,
                                                "strata": {"qa": 1.0, "none": 0.0}})
        self.assertEqual(plan["random_ids"], ["occ-1"])
        responses = {first_id: teacher, second_id: None}
        batch = validate_batch(block, responses, expected_teacher=TEACHER_PIN,
                               expected_reviewer=REVIEWER_PIN, qa_plan=plan,
                               reviewer_responses={first_id: reviewer},
                               trusted_draw_sha256=plan["draw_sha256"])
        cases = _expand_block(block, {"validated_batch": batch})
        by_occ = {case["occurrence_id"]: case for case in cases}
        unresolved = _prepare_annotation(by_occ["occ-1"])
        missing = _prepare_annotation(by_occ["occ-2"])
        self.assertFalse(unresolved["judgeable"])
        self.assertEqual(unresolved["reason"], "unresolved_qa")
        self.assertEqual(by_occ["occ-1"]["finality"], "unresolved_qa")
        self.assertFalse(missing["judgeable"])
        self.assertEqual(missing["reason"], "missing_output")
        self.assertIsNone(by_occ["occ-2"]["label_final"])
        self.assertEqual(by_occ["occ-2"]["finality"], "missing_output")

    def test_record_from_another_block_is_rejected_for_qa(self):
        source = frame(occurrence("occ-1"), occurrence("occ-2"))
        inv = inventory(sense("river", "a river edge"))
        first_block = make_review_block_synthetic(source, inv, "bind-a")
        other_frame = frame(occurrence("occ-1", context="A different ⟦bank⟧."),
                            occurrence("occ-2"))
        other_block = make_review_block_synthetic(other_frame, inv, "bind-b")
        plan = make_qa_plan(source, "qa-seed", 1.0)
        teacher = [validate_response(first_block, response(
            first_block, all_verdicts(first_block, "reject", case["case_id"]),
            case_id=case["case_id"])) for case in first_block["cases"]]
        reviewer = [validate_response(first_block, reviewer_response(
            first_block, all_verdicts(first_block, "reject", case["case_id"]),
            case_id=case["case_id"])) for case in first_block["cases"]]
        with self.assertRaisesRegex(ValueError, "block"):
            compare_qa(teacher, reviewer, qa_plan=plan, block=other_block,
                       expected_teacher=TEACHER_PIN, expected_reviewer=REVIEWER_PIN,
                       trusted_draw_sha256=plan["draw_sha256"])


class BlockIntegrityTests(unittest.TestCase):
    def test_block_self_hash_detects_tampering(self):
        block = make_review_block_synthetic(frame(occurrence()),
                                  inventory(sense("river", "a river edge")), "tamper")
        block["cases"][0]["glosses"][0]["text"] = "tampered"
        with self.assertRaisesRegex(ValueError, "hash"):
            teacher_view(block)


if __name__ == "__main__":
    unittest.main()