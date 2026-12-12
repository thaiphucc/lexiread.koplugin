"""Synthetic regressions for the v2 painted-occurrence sampling frame.

No private books, captures, teacher labels or approved quotas are used here.
"""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.annotate_v2 import make_review_block
from tools.wsd.evaluate_v2 import _final_case
from tools.wsd.score_v2 import scoring_rows
from tools.wsd.study_v2 import (
    assert_independent_final,
    build_capture_index,
    build_frame,
    capture_identity_sha256,
    capture_index_digest,
    capture_source_identity_sha256,
    capture_sources_for_phase,
    content_sha256,
    derive_capture_index_maps,
    verify_capture_index_maps,
    draw_sample,
    find_duplicate_passages,
    freeze_splits,
    normalize_passage,
    source_identity_sha256,
    validate_study_config,
    verify_capture_index,
    passage_fingerprints,
    prior_capture_overlaps,
    resolve_inventory_entry,
    split_manifest,
    target_byte_status,
    to_scoring_cases,
    validate_capture_request,
    verified_capture_wrapper,
    verify_observation_parity,
    write_new_json,
)


def painted(book="synthetic-book", author="Synthetic Author", page=7, ordinal=None,
            lemma="bank", surface="bank", gloss="a financial institution",
            context="The bank approved the loan.", target_byte=5, locator=None,
            stratum=None, **extra):
    row = {
        "book": book,
        "author": author,
        "page": page,
        "lemma": lemma,
        "surface": surface,
        "baseline_gloss": gloss,
        "context": context,
        "target_byte": target_byte,
        "locator": locator or f"/body/p[{page}]/text().{ordinal or 1}",
        "layout": {"font_size": 28, "line_spacing": 175, "viewport": "430x620"},
    }
    if ordinal is not None:
        row["page_ordinal"] = ordinal
    if stratum is not None:
        row["stratum"] = stratum
    row.update(extra)
    return row


def synthetic_config(**overrides):
    config = {"seed": "synthetic-seed", "synthetic": True,
              "sampling": {"mode": "census"}}
    config.update(overrides)
    return config


def frame_for(observations, **config):
    base = synthetic_config()
    base.update(config)
    return build_frame(observations, base)


def write_report(directory, name, payload, digest=None, sidecar=True):
    path = Path(directory) / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    digest = digest or hashlib.sha256(path.read_bytes()).hexdigest()
    if sidecar:
        path.with_suffix(path.suffix + ".sha256").write_text(digest + "\n", encoding="ascii")
    return path, digest


def capture_report(book, author, rows, status="pass", schema="synthetic-capture-v1",
                   complete=True, mode="capture", phase=2, pages=None, role=None,
                   census=None):
    report = {"schema": schema, "status": status, "book": book, "author": author,
              "complete": complete, "capture_mode": mode, "phase": phase,
              "cases": rows}
    if pages is not None:
        report["pages"] = pages
    if role:
        report["role"] = role
    if census is not None:
        report["census"] = census
        report["final_page_count"] = census.get("page_count")
    return report


def capture_row(book, identifier, context, split="development", **extra):
    value = {"candidate_id": identifier, "book": book, "lemma": "bank",
             "surface": "bank", "planned_split": split,
             "offline_excerpt": context}
    value.update(extra)
    return value


def wrapped(path, payload, role, phase, book=None, required=True, **extra):
    value = {
        "path": str(path),
        "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "payload_sha256": content_sha256(payload),
        "report": payload,
        "role": role,
        "phase": phase,
        "book": book,
        "required": required,
    }
    value.update(extra)
    return value


def real_config(**overrides):
    config = {
        "schema": "lexiread-wsd-study-config-v2",
        "approved": True,
        "approved_by": "owner",
        "approved_at": "2026-12-10",
        "phase": 2,
        "seed": "real-seed",
        "sources": {
            "alpha": {"sha256": "a" * 64, "rights": "public domain",
                     "author": "Author A"},
            "beta": {"sha256": "c" * 64, "rights": "public domain",
                    "author": "Author B"},
        },
        "sampling": {"mode": "quota", "quotas": {"unassigned": {"alpha": 1, "beta": 1}}},
        "splits": {"targets": {"development": 1, "validation": 0, "final": 1},
                   "assignments": {"Author A": "development", "Author B": "final"},
                   "require_independent_final": True},
        "captures": [
            {"path": "pilot.json", "role": "pilot", "phase": 1, "required": True,
             "schema": "synthetic-capture-v1", "sha256": "1" * 64,
             "payload_sha256": "4" * 64},
            {"path": "reserve.json", "role": "reserve", "phase": 1, "required": True,
             "schema": "synthetic-capture-v1", "sha256": "2" * 64,
             "payload_sha256": "5" * 64},
            {"path": "final.json", "role": "final", "phase": 2, "required": True,
             "schema": "lexiread-wsd-capture-v2", "sha256": "3" * 64,
             "payload_sha256": "6" * 64},
        ],
    }
    config["captures"][2]["config_sha256"] = capture_identity_sha256(config, 2)
    config["captures"][2]["source_sha256"] = source_identity_sha256(config)
    phase1_identity = {key: copy.deepcopy(config[key]) for key in (
        "schema", "seed", "sources", "cap", "strata", "default_stratum",
        "sampling", "splits", "capture_policy") if key in config}
    phase1_identity["phase"] = 1
    config["capture_identities"] = {
        "1": {"config": phase1_identity,
              "source_sha256": source_identity_sha256(config)}}
    config.update(overrides)
    return config


def add_phase1_final(config, directory, name="phase1-final.json",
                     book="alpha", author="Author A", text="Phase one final."):
    """Register a frozen phase-1 identity and a real phase-1 final capture."""
    phase1 = copy.deepcopy(config)
    phase1["phase"] = 1
    phase1["captures"] = []
    config["capture_identities"] = {
        "1": {"config": phase1,
              "source_sha256": source_identity_sha256(phase1)}}
    row = capture_row(book, f"{book}:phase1:final", text, split="final",
                      page=1, page_ordinal=1, baseline_ordinal=1,
                      lemma="phase1lemma", surface="phase1word",
                      baseline_gloss="gloss", target_byte=1,
                      locator="/body/p[1]/text().1", author=author)
    row["context"] = text
    payload = capture_report(
        book, author, [row], schema="lexiread-wsd-capture-v2", phase=1,
        pages=[{"page": 1, "painted": 1}], role="final",
        census=v2_census([row]))
    payload["config_sha256"] = capture_identity_sha256(phase1)
    payload["source_sha256"] = source_identity_sha256(phase1)
    path, digest = write_report(directory, name, payload)
    spec = {
        "path": str(path), "sha256": digest,
        "payload_sha256": content_sha256(payload),
        "role": "final", "phase": 1, "book": book, "required": True,
        "schema": "lexiread-wsd-capture-v2",
        "config_sha256": capture_identity_sha256(phase1),
        "source_sha256": source_identity_sha256(phase1),
    }
    return payload, spec


def v2_census(rows):
    pages = {}
    for row in rows:
        key = str(row["page"])
        pages[key] = pages.get(key, 0) + 1
    return {"complete": True, "page_count": len(pages),
            "painted_total": len(rows), "pages": pages}


class FrameTests(unittest.TestCase):
    def test_two_painted_hints_of_same_lemma_keep_distinct_ordinals(self):
        frame = frame_for([
            painted(ordinal=1, locator="/body/p[1]/text().1", context="The bank by the river."),
            painted(ordinal=2, locator="/body/p[1]/text().90", context="The bank by the river.",
                    baseline_gloss="a river edge"),
        ])
        self.assertEqual(frame["counts"]["painted"], 2)
        self.assertEqual([row["page_ordinal"] for row in frame["records"]], [1, 2])
        self.assertEqual(len({row["occurrence_id"] for row in frame["records"]}), 2)
        self.assertEqual([row["baseline_gloss"] for row in frame["records"]],
                         ["a financial institution", "a river edge"])
        self.assertTrue(all(row["cap_eligible"] for row in frame["records"]))
        self.assertEqual(frame["records"][0]["layout"]["font_size"], 28)
        self.assertTrue(all("candidate_id" not in row for row in frame["records"]))
        self.assertTrue(all("sentence" not in row for row in frame["records"]))

    def test_missing_context_and_missing_candidate_inventory_stay_in_denominator(self):
        inventory = {"entries": {"bank": {"senses": [{"id": "financial"}]}}}
        frame = frame_for([
            painted(ordinal=1, context="", target_byte=None),
            painted(ordinal=2, lemma="zephyr", surface="zephyr",
                    context="A zephyr moved the curtain.", target_byte=3),
        ], inventory=inventory)
        by_id = {row["surface"]: row for row in frame["records"]}
        self.assertEqual(frame["counts"]["painted"], 2)
        self.assertEqual(by_id["bank"]["status"], "missing_context")
        self.assertEqual(by_id["bank"]["target_byte_status"], "missing_context")
        self.assertEqual(by_id["zephyr"]["status"], "missing_inventory")
        self.assertEqual(by_id["zephyr"]["inventory_status"], "missing")
        self.assertEqual(by_id["zephyr"]["target_byte_status"], "valid")

    def test_alias_and_empty_candidate_inventory_are_resolved(self):
        inventory = {
            "aliases": {"zephyrs": "zephyr"},
            "entries": {"zephyr": {"senses": [{"id": "wind", "gloss": "a soft breeze"}]},
                        "empty": {"senses": []}},
        }
        canonical, entry, status = resolve_inventory_entry(inventory, "zephyrs", "zephyrs")
        self.assertEqual((canonical, status), ("zephyr", "present"))
        self.assertEqual(entry["senses"][0]["id"], "wind")
        self.assertEqual(resolve_inventory_entry(inventory, "empty", "empty")[2], "missing")
        self.assertEqual(resolve_inventory_entry(inventory, "absent", "absent")[2], "missing")
        frame = frame_for([
            painted(lemma="zephyrs", surface="zephyrs", context="A zephyr blew.", target_byte=3),
            painted(lemma="empty", surface="empty", context="An empty entry.", target_byte=3),
        ], inventory=inventory)
        statuses = {row["lemma"]: row["inventory_status"] for row in frame["records"]}
        self.assertEqual(statuses, {"zephyrs": "present", "empty": "missing"})

    def test_sampled_thirteenth_from_full_page_keeps_original_ordinal(self):
        observations = [
            painted(book="alpha", author="Author A", page=1, ordinal=ordinal,
                    lemma=f"word{ordinal}", surface=f"word{ordinal}",
                    locator=f"/body/p[1]/text().{ordinal * 10}",
                    context=f"Distinct synthetic context number {ordinal}.",
                    target_byte=1, stratum=f"s{ordinal}")
            for ordinal in range(1, 15)
        ]
        frame = frame_for(observations)
        quotas = {f"s{ordinal}": {"alpha": 1 if ordinal == 13 else 0}
                  for ordinal in range(1, 15)}
        sample = draw_sample(frame, synthetic_config(
            sampling={"mode": "quota", "quotas": quotas}))
        self.assertEqual(len(sample["records"]), 1)
        record = sample["records"][0]
        self.assertEqual(record["page_ordinal"], 13)
        self.assertEqual(record["baseline_ordinal"], 13)
        self.assertFalse(record["cap_eligible"])
        self.assertFalse(record["first_12_eligible"])
        self.assertEqual(record["weight"], 1.0)
        self.assertEqual(record["page"], 1)

    def test_partial_capture_and_bad_page_census_are_refused(self):
        with self.assertRaisesRegex(ValueError, "partial capture"):
            build_frame({"book": "alpha", "complete": False, "observations": [painted()]},
                        synthetic_config())
        with self.assertRaisesRegex(ValueError, "Painted census mismatch"):
            build_frame([painted(book="alpha", page=2, ordinal=1)],
                        synthetic_config(), page_totals={"alpha:2": 2})

    def test_invalid_target_byte_is_status_not_silent_exclusion(self):
        frame = frame_for([painted(context="The bank is here.", surface="bank", target_byte=99)])
        record = frame["records"][0]
        self.assertEqual(target_byte_status("The bank is here.", "bank", 99), "invalid")
        self.assertEqual(record["status"], "invalid_target_byte")
        self.assertTrue(record["cap_eligible"])

    def test_curly_display_surface_valid_target_byte_is_preserved(self):
        context = "The café’s bank is here."
        target = context.index("café’s") + 1
        frame = frame_for([painted(lemma="café", surface="cafe", display_surface="café’s",
                                   context=context, target_byte=target)])
        record = frame["records"][0]
        self.assertEqual(record["surface"], "cafe")
        self.assertEqual(record["display_surface"], "café’s")
        self.assertEqual(record["target_byte_status"], "valid")
        self.assertEqual(record["status"], "ready")


class ConfigAndLauncherTests(unittest.TestCase):
    def test_real_config_requires_approval_sources_rights_and_explicit_mode(self):
        validate_study_config(real_config())
        with self.assertRaisesRegex(ValueError, "owner-approved"):
            validate_study_config(real_config(approved=False))
        broken = real_config()
        del broken["sources"]["alpha"]["rights"]
        with self.assertRaisesRegex(ValueError, "rights"):
            validate_study_config(broken)
        broken = real_config()
        del broken["sampling"]["mode"]
        with self.assertRaisesRegex(ValueError, "sampling.mode"):
            validate_study_config(broken)
        with self.assertRaisesRegex(ValueError, "explicit seed"):
            validate_study_config(real_config(seed=""))
        with self.assertRaisesRegex(ValueError, "approved captures"):
            validate_study_config(real_config(captures=[]))

    def test_capture_request_rejects_unapproved_or_wrong_digest_books(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "alpha.epub").write_bytes(b"alpha")
            (root / "beta.epub").write_bytes(b"beta")
            config = real_config()
            config["sources"]["alpha"]["sha256"] = hashlib.sha256(b"alpha").hexdigest()
            config["sources"]["beta"]["sha256"] = hashlib.sha256(b"beta").hexdigest()
            approved = validate_capture_request(config, ["alpha", "beta"], root)
            self.assertEqual({row["book"] for row in approved}, {"alpha", "beta"})
            with self.assertRaisesRegex(ValueError, "not in the approved source list"):
                validate_capture_request(config, ["gamma"], root)
            config["sources"]["alpha"]["sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                validate_capture_request(config, ["alpha"], root)
            with self.assertRaisesRegex(ValueError, "real owner-approved"):
                validate_capture_request(synthetic_config(), ["alpha"], root)

    def test_sampling_requires_explicit_mode_and_seed(self):
        frame = frame_for([painted()])
        with self.assertRaisesRegex(ValueError, "explicit seed"):
            draw_sample(frame, {"synthetic": True, "sampling": {"mode": "census"}})
        with self.assertRaisesRegex(ValueError, "sampling.mode"):
            draw_sample(frame, {"synthetic": True, "seed": "s"})
        with self.assertRaisesRegex(ValueError, "explicit quotas"):
            draw_sample(frame, synthetic_config(sampling={"mode": "quota"}))


class SamplingTests(unittest.TestCase):
    def observations(self):
        rows = []
        for book, author in (("alpha", "Author A"), ("beta", "Author B"),
                             ("gamma", "Author C")):
            for page in range(1, 5):
                for ordinal in range(1, 5):
                    number = (page - 1) * 4 + ordinal
                    rows.append(painted(
                        book=book, author=author, page=page, ordinal=ordinal,
                        lemma="bank" if number % 2 else "light",
                        surface="bank" if number % 2 else "light",
                        locator=f"/body/p[{page}]/text().{ordinal * 7}",
                        context=f"{book} page {page} occurrence {ordinal} unique words {number}.",
                        target_byte=1,
                    ))
        return rows

    def config(self, **overrides):
        sampling = {
            "mode": "quota",
            "seed": "draw-seed",
            "quotas": {"unassigned": {"alpha": 3, "beta": 3, "gamma": 3}},
        }
        sampling.update(overrides.pop("sampling", {}))
        config = {"seed": "draw-seed", "synthetic": True, "sampling": sampling}
        config.update(overrides)
        return config

    def test_seeded_selection_is_deterministic_and_order_independent(self):
        frame = frame_for(self.observations())
        first = draw_sample(frame, self.config())
        second = draw_sample(frame, self.config())
        reversed_frame = frame_for(list(reversed(self.observations())))
        third = draw_sample(reversed_frame, self.config())
        self.assertEqual(first["records"], second["records"])
        self.assertEqual(first["records"], third["records"])
        self.assertEqual(first["counts"]["selected"], 9)
        self.assertTrue(all(row["draw_probability"] == 3 / 16 for row in first["records"]))
        self.assertTrue(all(row["weight"] == 16 / 3 for row in first["records"]))
        self.assertEqual({row["book"] for row in first["records"]}, {"alpha", "beta", "gamma"})

    def test_quota_shortage_fails_loudly_without_inventing_rows(self):
        frame = frame_for(self.observations()[:2])
        config = {"seed": "s", "synthetic": True,
                  "sampling": {"mode": "quota",
                               "quotas": {"unassigned": {"alpha": 3}}}}
        with self.assertRaisesRegex(ValueError, "requires 3"):
            draw_sample(frame, config)

    def test_configured_empty_quota_cell_fails_even_with_empty_pool(self):
        frame = frame_for(self.observations()[:2])
        config = {"seed": "s", "synthetic": True,
                  "sampling": {"mode": "quota",
                               "quotas": {"unassigned": {"alpha": 1, "absent": 2}}}}
        with self.assertRaisesRegex(ValueError, "found 0"):
            draw_sample(frame, config)

    def test_boilerplate_is_rejected_before_draw_with_counts_only(self):
        rows = self.observations()
        rows[0]["context"] = "Project Gutenberg LICENSE and terms of use"
        frame = frame_for(rows)
        sample = draw_sample(frame, self.config())
        self.assertEqual(sample["exclusion_log"].get("gutenberg_license"), 1)
        self.assertNotIn("excerpt", json.dumps(sample["exclusion_log"]))
        self.assertNotIn("Project Gutenberg", json.dumps(sample["exclusion_log"]))
        rejected = [row for row in sample["excluded"]
                    if row["exclusion_reason"] == "gutenberg_license"]
        self.assertEqual(len(rejected), 1)

    def test_page_cap_is_deterministic_and_records_original_ordinals(self):
        frame = frame_for(self.observations())
        config = self.config(sampling={"per_page_max": 2})
        sample = draw_sample(frame, config)
        page_capped = [row for row in sample["excluded"]
                       if row["exclusion_reason"] == "page_cap"]
        self.assertEqual(len(page_capped), 24)
        for row in sample["records"]:
            self.assertIn(row["page_ordinal"], (1, 2))
            self.assertEqual(row["page_inclusion_probability"], 1.0)
            self.assertEqual(row["inclusion_probability"], 3 / 8)

    def test_mixed_stratum_page_caps_apply_to_each_stratum(self):
        rows = []
        for ordinal in range(1, 5):
            rows.append(painted(book="alpha", author="A", page=1, ordinal=ordinal,
                                stratum="rare" if ordinal <= 2 else "common",
                                lemma=f"lemma{ordinal}", surface=f"word{ordinal}",
                                context=f"Context {ordinal}.", target_byte=1))
        frame = frame_for(rows)
        sample = draw_sample(frame, synthetic_config(
            sampling={"mode": "quota", "per_page_max": {"rare": 1, "common": 1},
                      "quotas": {"rare": {"alpha": 1}, "common": {"alpha": 1}}}))
        self.assertEqual(len(sample["records"]), 2)
        self.assertEqual({row["stratum"] for row in sample["records"]}, {"rare", "common"})
        for row in sample["records"]:
            self.assertEqual(row["page_inclusion_probability"], 1.0)
            self.assertEqual(row["inclusion_probability"], 1.0)
            self.assertEqual(row["weight"], 1.0)

    def test_sampling_weight_composes_with_freeze_split_probability(self):
        rows = []
        for book, author in (("alpha", "Author A"), ("beta", "Author B")):
            for number in range(1, 5):
                rows.append(painted(book=book, author=author, page=number, ordinal=1,
                                    lemma=f"lemma-{book}", surface=f"word{number}",
                                    context=f"{book} unique {number}.", target_byte=1))
        frame = frame_for(rows)
        config = {
            "seed": "s", "synthetic": True,
            "sampling": {"mode": "quota", "quotas": {"unassigned": {"alpha": 2, "beta": 2}}},
            "splits": {"targets": {"development": 1, "validation": 0, "final": 1},
                       "assignments": {"Author A": "development", "Author B": "final"},
                       "require_independent_final": False},
        }
        frozen = freeze_splits(frame, config)
        self.assertEqual(frozen["sampling"]["counts"]["selected"], 4)
        for split in frozen["splits"].values():
            for record in split["records"]:
                self.assertAlmostEqual(record["inclusion_probability"], 0.25)
                self.assertAlmostEqual(record["weight"], 4.0)
                self.assertEqual(record["split"], split["split"])
                self.assertEqual(record["partition"], split["split"])
                self.assertEqual(record["final"], split["split"] == "final")


class FreezeTests(unittest.TestCase):
    def observations(self):
        rows = []
        for index, (book, author) in enumerate((("alpha", "Author A"),
                                                ("beta", "Author B"),
                                                ("gamma", "Author C"),
                                                ("delta", "Author D"))):
            for number in range(1, 7):
                rows.append(painted(
                    book=book, author=author, page=number, ordinal=1,
                    lemma=f"lemma{index}", surface=f"word{index}",
                    locator=f"/body/p[{number}]/text().1",
                    context=f"{book} distinct context {number} with word{index}.",
                    target_byte=1))
        return rows

    def config(self, targets=None, assignments=None, **overrides):
        config = {
            "seed": "freeze-seed",
            "synthetic": True,
            "sampling": {"mode": "census"},
            "phase": 2,
            "splits": {
                "targets": targets or {"development": 6, "validation": 6, "final": 6},
                "assignments": assignments or {"Author A": "development",
                                               "Author B": "validation",
                                               "Author C": "final",
                                               "Author D": "final"},
            },
        }
        config.update(overrides)
        return config

    def test_freeze_by_author_records_seen_and_unseen_lemmas(self):
        frame = frame_for(self.observations())
        frozen = freeze_splits(frame, self.config())
        self.assertEqual(set(frozen["splits"]), {"development", "validation", "final"})
        self.assertEqual(frozen["splits"]["development"]["count"], 6)
        self.assertTrue(set(frozen["splits"]["final"]["books"]) <= {"delta", "gamma"})
        for split in frozen["splits"].values():
            self.assertEqual(split["count"], 6)
            self.assertTrue(set(split["seen_lemmas"]).isdisjoint(split["unseen_lemmas"]))
            self.assertEqual(len(split["cases"]), split["count"])
        self.assertTrue(set(frozen["splits"]["development"]["books"]).isdisjoint(
            frozen["splits"]["final"]["books"]))

    def test_short_freeze_split_fails_loudly(self):
        frame = frame_for(self.observations())
        config = self.config(targets={"development": 6, "validation": 6, "final": 99})
        with self.assertRaisesRegex(ValueError, "requires 99"):
            freeze_splits(frame, config)

    def test_missing_author_cannot_be_assigned_silently_when_explicit(self):
        frame = frame_for([painted(book="alpha", author="", ordinal=1)])
        config = self.config(targets={"development": 1, "validation": 0, "final": 0},
                             assignments={"alpha": "development"})
        frozen = freeze_splits(frame, config)
        self.assertEqual(frozen["splits"]["development"]["count"], 1)

    def test_missing_context_does_not_split_book_or_author_across_partitions(self):
        rows = [
            painted(book="alpha", author="Author A", page=1, ordinal=1,
                    lemma="lemma0", surface="word0", context="", target_byte=None),
            painted(book="alpha", author="Author A", page=2, ordinal=1,
                    lemma="lemma1", surface="word1", context="Second context.",
                    target_byte=1),
        ]
        frame = frame_for(rows)
        config = self.config(targets={"development": 1, "validation": 0, "final": 1},
                             assignments={"Author A": "final"})
        with self.assertRaisesRegex(ValueError, "requires 1"):
            freeze_splits(frame, config)
        config = self.config(targets={"development": 2, "validation": 0, "final": 0},
                             assignments={"Author A": "development"})
        frozen = freeze_splits(frame, config)
        self.assertEqual(frozen["splits"]["development"]["count"], 2)
        self.assertEqual(frozen["splits"]["final"]["count"], 0)

    def test_frozen_cases_feed_scorer_and_final_guard(self):
        frame = frame_for(self.observations())
        frozen = freeze_splits(frame, self.config())
        development = split_manifest(frozen, "development")
        final = split_manifest(frozen, "final")
        self.assertEqual(development["split"], "development")
        self.assertEqual(final["split"], "final")
        rows = scoring_rows(development)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["sentence"], development["cases"][0]["sentence"])
        self.assertEqual(rows[0]["candidate_id"], development["cases"][0]["candidate_id"])
        self.assertTrue(all(_final_case(case) for case in final["cases"]))
        self.assertFalse(any(_final_case(case) for case in development["cases"]))
        blocks = make_review_block({"records": final["annotation_frame"]["records"]},
                                  {"entries": {}}, "seed", synthetic=True)
        self.assertEqual(len(blocks["cases"]), 6)
        self.assertEqual(to_scoring_cases(final["cases"], "final")[0]["candidate_id"],
                         final["cases"][0]["candidate_id"])

    def test_real_final_requires_capture_membership_and_independent_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            final_row = capture_row("beta", "beta:1:1:word1", "Beta context.", split="final")
            final_row["context"] = "Beta context."
            final_row.update({"lemma": "lemma1", "surface": "word1", "page": 1,
                              "page_ordinal": 1, "baseline_ordinal": 1,
                              "baseline_gloss": "a financial institution",
                              "target_byte": 1, "locator": "/body/p[1]/text().1",
                              "author": "Author B"})
            final_census = v2_census([final_row])
            final_payload = capture_report(
                "beta", "Author B", [final_row], schema="lexiread-wsd-capture-v2",
                phase=2, pages=[{"page": 1, "painted": 1}], role="final",
                census=final_census)
            final_payload["config_sha256"] = capture_identity_sha256(config, 2)
            final_payload["source_sha256"] = source_identity_sha256(config)
            final_path, final_sha = write_report(directory, "final.json", final_payload)
            alpha_observation = painted(
                book="alpha", author="Author A", page=1, ordinal=1,
                lemma="lemma0", surface="word0", context="Alpha context.",
                target_byte=1)
            alpha_observation["candidate_id"] = "alpha:1:1:word0"
            alpha_census = v2_census([alpha_observation])
            alpha_payload = capture_report(
                "alpha", "Author A", [alpha_observation],
                schema="lexiread-wsd-capture-v2", phase=2,
                pages=[{"page": 1, "painted": 1}], role="final", census=alpha_census)
            alpha_payload["config_sha256"] = capture_identity_sha256(config, 2)
            alpha_payload["source_sha256"] = source_identity_sha256(config)
            alpha_path, alpha_sha = write_report(directory, "alpha-final.json", alpha_payload)
            config["captures"] = [
                {"path": "pilot.json", "role": "pilot", "phase": 1, "required": True,
                 "schema": "lexiread-wsd-capture-v2", "sha256": "1" * 64,
                 "payload_sha256": "4" * 64,
                 "config_sha256": capture_identity_sha256(config, 1),
                 "source_sha256": source_identity_sha256(config),
                 "book": "alpha"},
                {"path": "reserve.json", "role": "reserve", "phase": 1, "required": True,
                 "schema": "lexiread-wsd-capture-v2", "sha256": "2" * 64,
                 "payload_sha256": "5" * 64,
                 "config_sha256": capture_identity_sha256(config, 1),
                 "source_sha256": source_identity_sha256(config),
                 "book": "alpha"},
                {"path": str(alpha_path), "role": "final", "phase": 2, "required": True,
                 "schema": "lexiread-wsd-capture-v2", "sha256": alpha_sha,
                 "payload_sha256": content_sha256(alpha_payload),
                 "config_sha256": capture_identity_sha256(config, 2),
                 "source_sha256": source_identity_sha256(config), "book": "alpha"},
                {"path": str(final_path), "role": "final", "phase": 2, "required": True,
                 "schema": "lexiread-wsd-capture-v2", "sha256": final_sha,
                 "payload_sha256": content_sha256(final_payload),
                 "config_sha256": capture_identity_sha256(config, 2),
                 "source_sha256": source_identity_sha256(config), "book": "beta"},
            ]
            frame = build_frame([
                wrapped(alpha_path, alpha_payload, "final", 2, book="alpha",
                        config_sha256=capture_identity_sha256(config, 2),
                        source_sha256=source_identity_sha256(config)),
                wrapped(final_path, final_payload, "final", 2, book="beta",
                        config_sha256=capture_identity_sha256(config, 2),
                        source_sha256=source_identity_sha256(config)),
            ], config)
            with self.assertRaisesRegex(ValueError, "capture index"):
                freeze_splits(frame, config)
            index = {"schema": "lexiread-wsd-capture-index-v2",
                     "config_sha256": content_sha256(config),
                     "capture_identity_sha256": capture_identity_sha256(config),
                     "source_sha256": source_identity_sha256(config),
                     "captures": [], "rows": [], "rows_by_key": {},
                     "by_occurrence": {}, "by_exact": {}, "by_normalized": {},
                     "required": [], "missing_required": [], "complete": False,
                     "row_count": 0, "row_set_sha256": content_sha256([])}
            index["index_sha256"] = capture_index_digest(index)
            with self.assertRaisesRegex(ValueError, "row count|missing required|not bound"):
                freeze_splits(frame, config, index)
            pilot_payload = capture_report(
                "alpha", "Author A", [capture_row("alpha", "alpha:pilot:1:word0", "Alpha pilot context.")],
                schema="lexiread-wsd-capture-v2", phase=1, role="pilot",
                pages=[{"page": 1, "painted": 1}],
                census={"complete": True, "page_count": 1, "painted_total": 1,
                        "pages": {"1": 1}})
            pilot_payload["config_sha256"] = capture_identity_sha256(config, 1)
            pilot_payload["source_sha256"] = source_identity_sha256(config)
            reserve_payload = capture_report(
                "alpha", "Author A", [capture_row("alpha", "alpha:reserve:2:word0", "Alpha reserve context.")],
                schema="lexiread-wsd-capture-v2", phase=1, role="reserve",
                pages=[{"page": 2, "painted": 1}],
                census={"complete": True, "page_count": 1, "painted_total": 1,
                        "pages": {"2": 1}})
            reserve_payload["config_sha256"] = capture_identity_sha256(config, 1)
            reserve_payload["source_sha256"] = source_identity_sha256(config)
            pilot, pilot_sha = write_report(directory, "pilot.json", pilot_payload)
            reserve, reserve_sha = write_report(directory, "reserve.json", reserve_payload)
            config["captures"][0].update({
                "path": str(pilot), "sha256": pilot_sha,
                "payload_sha256": content_sha256(pilot_payload),
                "config_sha256": capture_identity_sha256(config, 1),
                "source_sha256": source_identity_sha256(config), "book": "alpha"})
            config["captures"][1].update({
                "path": str(reserve), "sha256": reserve_sha,
                "payload_sha256": content_sha256(reserve_payload),
                "config_sha256": capture_identity_sha256(config, 1),
                "source_sha256": source_identity_sha256(config), "book": "alpha"})
            phase1_payload, phase1_spec = add_phase1_final(
                config, directory, name="phase1-final.json")
            config["captures"].append(phase1_spec)
            frame = build_frame([
                wrapped(alpha_path, alpha_payload, "final", 2, book="alpha",
                        config_sha256=capture_identity_sha256(config, 2),
                        source_sha256=source_identity_sha256(config)),
                wrapped(final_path, final_payload, "final", 2, book="beta",
                        config_sha256=capture_identity_sha256(config, 2),
                        source_sha256=source_identity_sha256(config)),
            ], config)
            index = build_capture_index(
                config["captures"], required_roles=("pilot", "reserve", "final"),
                study_config=config, base_dir=root)
            frozen = freeze_splits(frame, config, index)
            self.assertEqual(frozen["splits"]["final"]["count"], 1)
            self.assertEqual(frozen["splits"]["final"]["records"][0]["occurrence_id"],
                             "beta:1:1:word1")


class CaptureIndexTests(unittest.TestCase):
    def report(self, book, rows, status="pass", schema="synthetic-capture-v1",
               complete=True, mode="capture", phase=1, author="Author A"):
        return capture_report(book, author, rows, status, schema, complete, mode, phase)

    def row(self, book, identifier, context, split="development", **extra):
        return capture_row(book, identifier, context, split, **extra)

    def test_missing_required_capture_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot, pilot_sha = write_report(directory, "pilot.json",
                                            self.report("alpha", [self.row("alpha", "a:1", "One.")]))
            index = build_capture_index(
                [{"path": str(pilot), "role": "pilot", "phase": 1,
                  "schema": "synthetic-capture-v1", "sha256": pilot_sha}],
                required_roles=("pilot", "reserve"))
            self.assertFalse(index["complete"])
            self.assertIn("reserve", index["missing_required"])
            with self.assertRaisesRegex(ValueError, "missing required capture"):
                assert_independent_final(index, phase=2)

    def test_hash_binding_includes_excluded_and_unused_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot_payload = self.report("alpha", [self.row("alpha", "a:1", "One.")])
            pilot_payload["excluded"] = [{"candidate_id": "a:2", "split": "holdout",
                                          "reason": "fit", "offline_excerpt": "Excluded passage."}]
            reserve_payload = self.report("beta", [self.row("beta", "b:1", "Two.")])
            reserve_payload["cases"][0]["planned_split"] = "reserve_unneeded"
            pilot, pilot_sha = write_report(directory, "pilot.json", pilot_payload)
            reserve, reserve_sha = write_report(directory, "reserve.json", reserve_payload)
            index = build_capture_index([
                {"path": str(pilot), "role": "pilot", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": pilot_sha},
                {"path": str(reserve), "role": "reserve", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": reserve_sha},
            ], required_roles=("pilot", "reserve"))
            self.assertEqual(len(index["captures"]), 2)
            self.assertEqual(len(index["rows"]), 3)
            self.assertIn("a:2", index["by_occurrence"])
            self.assertIn("b:1", index["by_occurrence"])
            self.assertEqual(index["captures"][1]["sha256"], reserve_sha)
            self.assertTrue(index["captures"][1]["payload_sha256"])

    def test_required_phase_schema_and_hash_are_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            path, digest = write_report(directory, "phase1-final.json",
                                        self.report("alpha", [self.row("alpha", "a:1", "One.")],
                                                    phase=1, schema="synthetic-capture-v1"))
            with self.assertRaisesRegex(ValueError, "pinned SHA-256"):
                build_capture_index([{"path": str(path), "role": "final", "phase": 1,
                                      "required": True, "schema": "synthetic-capture-v1"}])
            with self.assertRaisesRegex(ValueError, "schema mismatch"):
                build_capture_index([{"path": str(path), "role": "final", "phase": 1,
                                      "required": True, "schema": "wrong", "sha256": digest}])
            index = build_capture_index(
                [{"path": str(path), "role": "final", "phase": 1,
                  "required": True, "schema": "synthetic-capture-v1", "sha256": digest}])
            self.assertTrue(index["complete"])

    def test_v2_required_capture_needs_census_and_role(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = capture_report(
                "alpha", "Author A", [self.row("alpha", "a:1", "One.")],
                schema="lexiread-wsd-capture-v2", phase=1, role="pilot")
            payload["config_sha256"] = "a" * 64
            payload["source_sha256"] = "b" * 64
            path, digest = write_report(directory, "no-census.json", payload)
            with self.assertRaisesRegex(ValueError, "census"):
                build_capture_index([{"path": str(path), "role": "pilot", "phase": 1,
                                      "required": True, "schema": "lexiread-wsd-capture-v2",
                                      "sha256": digest,
                                      "payload_sha256": content_sha256(payload)}])
            census = {"complete": True, "page_count": 1, "painted_total": 1,
                      "pages": {"1": 1}}
            payload = capture_report(
                "alpha", "Author A", [self.row("alpha", "a:1", "One.")],
                schema="lexiread-wsd-capture-v2", phase=1, census=census)
            path, digest = write_report(directory, "with-census.json", payload)
            with self.assertRaisesRegex(ValueError, "explicit role"):
                build_capture_index([{"path": str(path), "role": "pilot", "phase": 1,
                                      "required": True, "schema": "lexiread-wsd-capture-v2",
                                      "sha256": digest,
                                      "payload_sha256": content_sha256(payload)}])

    def test_statusless_or_empty_capture_cannot_satisfy_required_role(self):
        with tempfile.TemporaryDirectory() as directory:
            path, digest = write_report(directory, "empty.json", {"schema": "synthetic-capture-v1"})
            with self.assertRaisesRegex(ValueError, "pass status"):
                build_capture_index([{"path": str(path), "role": "reserve", "phase": 1,
                                      "required": True, "schema": "synthetic-capture-v1",
                                      "sha256": digest}])
            path, digest = write_report(directory, "empty-pass.json",
                                        {"schema": "synthetic-capture-v1", "status": "pass",
                                         "book": "alpha"})
            with self.assertRaisesRegex(ValueError, "no occurrence rows"):
                build_capture_index([{"path": str(path), "role": "reserve", "phase": 1,
                                      "required": True, "schema": "synthetic-capture-v1",
                                      "sha256": digest}])

    def test_exact_and_normalized_near_duplicates_across_books_editions_splits(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot, pilot_sha = write_report(directory, "pilot.json", self.report("alpha", [
                self.row("alpha", "a:1", "The quick, brown fox jumps over the lazy dog!",
                         split="development"),
                self.row("alpha", "a:2", "An exact shared passage.", split="holdout"),
                self.row("alpha", "a:3", "A shared passage in the first edition.",
                         split="holdout"),
            ]))
            reserve, reserve_sha = write_report(directory, "reserve.json", self.report("beta", [
                self.row("beta", "b:1", "the QUICK brown fox jumps over the lazy dog",
                         split="holdout"),
                self.row("beta", "b:2", "An exact shared passage.", split="development"),
            ]))
            prior, prior_sha = write_report(directory, "phase1-final.json", self.report("alpha", [
                self.row("alpha", "old:1", "An independent phase one passage.", split="final")]))
            final, final_sha = write_report(directory, "final.json", self.report("gamma", [
                self.row("gamma", "g:1", "A shared passage in the first edition!",
                         split="holdout"),
                self.row("gamma", "g:2", "An exact shared passage.", split="holdout"),
            ], phase=2))
            index = build_capture_index([
                {"path": str(pilot), "role": "pilot", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": pilot_sha},
                {"path": str(reserve), "role": "reserve", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": reserve_sha},
                {"path": str(prior), "role": "final", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": prior_sha},
                {"path": str(final), "role": "final", "phase": 2,
                 "schema": "synthetic-capture-v1", "sha256": final_sha},
            ], required_roles=("pilot", "reserve", "final"))
            normalized = find_duplicate_passages(index, "normalized")
            self.assertTrue(any(group["cross_book"] for group in normalized))
            exact = find_duplicate_passages(index, "exact")
            self.assertTrue(any(group["cross_book"] and group["cross_split"]
                                for group in exact))
            overlaps = prior_capture_overlaps(index, phase=2)
            self.assertTrue(any(item["final"]["occurrence_id"] == "g:1"
                                for item in overlaps))
            self.assertTrue(any(item["final"]["occurrence_id"] == "g:2"
                                for item in overlaps))
            self.assertNotIn("shared passage", json.dumps(overlaps))
            with self.assertRaisesRegex(ValueError, "previously captured"):
                assert_independent_final(index, phase=2, required_captures=[
                    {"role": "final", "phase": 1, "sha256": prior_sha},
                    {"role": "final", "phase": 2, "sha256": final_sha}])

    def test_altered_capture_bytes_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path, _ = write_report(directory, "pilot.json",
                                   self.report("alpha", [self.row("alpha", "a:1", "One.")]))
            path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "sidecar"):
                build_capture_index({"pilot": str(path)}, required_roles=("pilot",))

    def test_failed_capture_is_not_accepted_as_final_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot, _ = write_report(directory, "pilot.json",
                                    self.report("alpha", [], status="fail"))
            with self.assertRaisesRegex(ValueError, "not a passing report"):
                build_capture_index({"pilot": str(pilot)}, required_roles=("pilot",))

    def test_phase_one_final_capture_is_required_for_phase_two(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot, pilot_sha = write_report(directory, "pilot.json",
                                            self.report("alpha", [self.row("alpha", "a:1", "One.")],
                                                        phase=1))
            reserve, reserve_sha = write_report(
                directory, "reserve.json",
                self.report("alpha", [self.row("alpha", "a:2", "Two.")], phase=1))
            final2, final2_sha = write_report(
                directory, "final2.json",
                self.report("beta", [self.row("beta", "b:1", "Phase two final.")], phase=2))
            index = build_capture_index([
                {"path": str(pilot), "role": "pilot", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": pilot_sha},
                {"path": str(reserve), "role": "reserve", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": reserve_sha},
                {"path": str(final2), "role": "final", "phase": 2,
                 "schema": "synthetic-capture-v1", "sha256": final2_sha},
            ], required_roles=("pilot", "reserve", "final"))
            required = [
                {"path": str(pilot), "role": "pilot", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": pilot_sha},
                {"path": str(reserve), "role": "reserve", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": reserve_sha},
                {"path": str(final2), "role": "final", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": "0" * 64},
            ]
            with self.assertRaisesRegex(ValueError, "missing required capture"):
                assert_independent_final(index, phase=2, required_captures=required)

    def test_phase_one_final_capture_blocks_phase_two_tuning(self):
        with tempfile.TemporaryDirectory() as directory:
            phase1_final_text = "Phase one final context must never tune phase two."
            phase1, phase1_sha = write_report(directory, "phase1.json", self.report("alpha", [
                self.row("alpha", "a:1", phase1_final_text, split="holdout")], phase=1))
            index = build_capture_index([
                {"path": str(phase1), "role": "final", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": phase1_sha},
            ], required_roles=("final",))
            frame = frame_for([
                painted(book="beta", author="B", page=1, ordinal=1, lemma="lemma0",
                        surface="word0", context=phase1_final_text, target_byte=1),
                painted(book="gamma", author="C", page=1, ordinal=1, lemma="lemma1",
                        surface="word1", context="Independent phase two context.", target_byte=1),
            ])
            config = {
                "seed": "freeze", "synthetic": True, "sampling": {"mode": "census"},
                "phase": 2,
                "splits": {"targets": {"development": 1, "validation": 0, "final": 0},
                           "assignments": {"B": "final", "C": "development"},
                           "require_independent_final": False},
            }
            frozen = freeze_splits(frame, config, index)
            reasons = {row["reason"] for row in frozen["excluded"]}
            self.assertIn("phase1_final_tuning_exclusion", reasons)

    def test_native_sentence_is_indexed_even_when_offline_excerpt_is_present(self):
        with tempfile.TemporaryDirectory() as directory:
            path, digest = write_report(directory, "pilot.json", self.report("alpha", [
                self.row("alpha", "a:1", "Offline excerpt different.", native={
                    "sentence": "Native sentence that must be indexed.", "page": 2}),
            ]))
            index = build_capture_index([{"path": str(path), "role": "pilot", "phase": 1,
                                          "schema": "synthetic-capture-v1", "sha256": digest}])
            fingerprints = passage_fingerprints("Native sentence that must be indexed.")
            self.assertIn(fingerprints["exact"], index["by_exact"])

    def test_same_occurrence_id_is_prior_overlap_without_context(self):
        with tempfile.TemporaryDirectory() as directory:
            pilot, pilot_sha = write_report(directory, "pilot.json", self.report("alpha", [
                self.row("alpha", "shared:1", "", split="holdout")], phase=1))
            final, final_sha = write_report(directory, "final.json", self.report("beta", [
                self.row("beta", "shared:1", "Different extracted context.", split="holdout")],
                phase=2))
            index = build_capture_index([
                {"path": str(pilot), "role": "pilot", "phase": 1,
                 "schema": "synthetic-capture-v1", "sha256": pilot_sha},
                {"path": str(final), "role": "final", "phase": 2,
                 "schema": "synthetic-capture-v1", "sha256": final_sha},
            ], required_roles=("pilot", "final"))
            overlaps = prior_capture_overlaps(index, phase=2)
            self.assertEqual(len(overlaps), 1)
            self.assertEqual(overlaps[0]["prior"]["occurrence_id"], "shared:1")




class CaptureIntegrityTests(unittest.TestCase):
    """Fail-closed tests for capture identity, provenance and index integrity."""

    def v2_payload(self, config, book, author, role, phase, rows):
        payload = capture_report(
            book, author, rows, schema="lexiread-wsd-capture-v2", phase=phase,
            pages=[{"page": row["page"], "painted": 1} for row in rows],
            role=role, census=v2_census(rows))
        payload["config_sha256"] = capture_identity_sha256(config, phase)
        payload["source_sha256"] = source_identity_sha256(config)
        return payload

    def spec(self, config, path, payload, role, phase, book, digest):
        return {
            "path": str(path), "sha256": digest,
            "payload_sha256": content_sha256(payload),
            "role": role, "phase": phase, "book": book, "required": True,
            "schema": "lexiread-wsd-capture-v2",
            "config_sha256": capture_identity_sha256(config, phase),
            "source_sha256": source_identity_sha256(config),
        }

    @staticmethod
    def recompute_index_hash(index):
        index["index_sha256"] = capture_index_digest(index)

    def reseal(self, index):
        index["row_count"] = len(index["rows"])
        index["row_set_sha256"] = content_sha256(index["rows"])
        for capture in index["captures"]:
            capture_rows = [row for row in index["rows"]
                            if row["capture_index"] == capture["index"]]
            capture["row_count"] = len(capture_rows)
            capture["row_fingerprint"] = content_sha256(capture_rows)
        self.recompute_index_hash(index)

    def one_final_config(self, directory, book="alpha", author="Author A"):
        config = real_config()
        config["sources"] = {
            "alpha": {"sha256": "a" * 64, "rights": "public domain", "author": "Author A"},
            "beta": {"sha256": "c" * 64, "rights": "public domain", "author": "Author B"},
        }
        row = capture_row(book, f"{book}:1:1:word0", "Approved final context.",
                          split="final", page=1, page_ordinal=1, baseline_ordinal=1,
                          lemma="lemma0", surface="word0", baseline_gloss="gloss",
                          target_byte=1, locator="/body/p[1]/text().1", author=author)
        payload = self.v2_payload(config, book, author, "final", 2, [row])
        path, digest = write_report(directory, "approved-final.json", payload)
        config["captures"] = [self.spec(config, path, payload, "final", 2, book, digest)]
        return config, payload, path

    def test_basename_collision_is_not_an_approved_capture_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            row = capture_row("alpha", "alpha:1:1:word0", "Approved context.",
                              page=1, author="Author A")
            payload = self.v2_payload(config, "alpha", "Author A", "final", 2, [row])
            approved_dir = root / "approved"
            other_dir = root / "other"
            approved_dir.mkdir()
            other_dir.mkdir()
            approved_path = approved_dir / "same-name.json"
            approved_path.write_text(json.dumps(payload), encoding="utf-8")
            other_path = other_dir / "same-name.json"
            other_path.write_text(json.dumps(payload), encoding="utf-8")
            digest = hashlib.sha256(other_path.read_bytes()).hexdigest()
            config["captures"] = [self.spec(
                config, approved_path, payload, "final", 2, "alpha", digest)]
            with self.assertRaisesRegex(ValueError, "not in the approved capture index"):
                build_frame([wrapped(other_path, payload, "final", 2)], config)

    def test_capture_config_source_and_role_phase_mismatches_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            config, payload, path = self.one_final_config(directory)
            index = build_capture_index(
                config["captures"], required_roles=("final",),
                study_config=config, base_dir=Path(directory))
            self.assertTrue(verify_capture_index(index, config))

            bad = copy.deepcopy(index)
            bad["captures"][0]["config_sha256"] = "0" * 64
            self.recompute_index_hash(bad)
            with self.assertRaisesRegex(ValueError, "approved capture"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["captures"][0]["source_sha256"] = "0" * 64
            self.recompute_index_hash(bad)
            with self.assertRaisesRegex(ValueError, "approved capture"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["captures"][0]["phase"] = 1
            for row in bad["rows"]:
                row["capture_phase"] = 1
            self.reseal(bad)
            with self.assertRaisesRegex(ValueError, "missing required|approved capture"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["captures"][0]["role"] = "reserve"
            for row in bad["rows"]:
                row["capture_role"] = "reserve"
            self.reseal(bad)
            with self.assertRaisesRegex(ValueError, "missing required|approved capture"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["captures"][0]["book"] = "beta"
            for row in bad["rows"]:
                row["book"] = "beta"
            self.reseal(bad)
            with self.assertRaisesRegex(ValueError, "missing required|approved capture"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["capture_identity_sha256"] = "0" * 64
            self.recompute_index_hash(bad)
            with self.assertRaisesRegex(ValueError, "config identity"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["source_sha256"] = "0" * 64
            self.recompute_index_hash(bad)
            with self.assertRaisesRegex(ValueError, "source hash"):
                verify_capture_index(bad, config)

    def test_index_row_count_and_fingerprint_tampering_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            config, payload, path = self.one_final_config(directory)
            index = build_capture_index(
                config["captures"], required_roles=("final",),
                study_config=config, base_dir=Path(directory))

            bad = copy.deepcopy(index)
            bad["captures"][0]["row_count"] += 1
            self.recompute_index_hash(bad)
            with self.assertRaisesRegex(ValueError, "row count mismatch"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["rows"][0]["lemma"] = "tampered"
            bad["row_set_sha256"] = content_sha256(bad["rows"])
            self.recompute_index_hash(bad)
            with self.assertRaisesRegex(ValueError, "row fingerprint mismatch"):
                verify_capture_index(bad, config)

            bad = copy.deepcopy(index)
            bad["rows"][0]["capture_phase"] = 1
            self.reseal(bad)
            with self.assertRaisesRegex(ValueError, "row provenance mismatch"):
                verify_capture_index(bad, config)

    def test_development_and_validation_need_not_come_from_final_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            config["sources"]["gamma"] = {
                "sha256": "d" * 64, "rights": "public domain", "author": "Author C"}
            config["sampling"] = {"mode": "census"}
            config["splits"] = {
                "targets": {"development": 1, "validation": 1, "final": 1},
                "assignments": {"Author A": "development", "Author C": "validation",
                                "Author B": "final"},
                "require_independent_final": True,
            }
            specs = []
            wrappers = []
            for book, author, role, phase, ordinal in (
                    ("alpha", "Author A", "pilot", 2, 0),
                    ("gamma", "Author C", "reserve", 2, 1),
                    ("beta", "Author B", "final", 2, 2)):
                context = f"Distinct {role} context {ordinal}."
                row = capture_row(
                    book, f"{book}:1:1:word{ordinal}", context,
                    split="development", page=1, page_ordinal=1,
                    baseline_ordinal=1, lemma=f"lemma{ordinal}",
                    surface=f"word{ordinal}", baseline_gloss="gloss",
                    target_byte=1, locator="/body/p[1]/text().1",
                    author=author)
                row["context"] = context
                payload = self.v2_payload(config, book, author, role, phase, [row])
                path, digest = write_report(directory, f"{role}.json", payload)
                specs.append(self.spec(config, path, payload, role, phase, book, digest))
                wrappers.append(wrapped(path, payload, role, phase, book=book))
            config["captures"] = specs
            _, phase1_spec = add_phase1_final(
                config, directory, name="phase1-final.json")
            config["captures"].append(phase1_spec)
            frame = build_frame(wrappers, config)
            index = build_capture_index(
                config["captures"], required_roles=("pilot", "reserve", "final"),
                study_config=config, base_dir=root)
            frozen = freeze_splits(frame, config, index)
            self.assertEqual(frozen["splits"]["development"]["count"], 1)
            self.assertEqual(frozen["splits"]["validation"]["count"], 1)
            self.assertEqual(frozen["splits"]["final"]["count"], 1)
            self.assertEqual(
                frozen["splits"]["development"]["records"][0]["capture_role"], "pilot")
            self.assertEqual(
                frozen["splits"]["validation"]["records"][0]["capture_role"], "reserve")
            self.assertEqual(
                frozen["splits"]["final"]["records"][0]["capture_role"], "final")

    def test_final_membership_requires_the_rows_own_final_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            config["phase"] = 2
            config["sampling"] = {"mode": "census"}
            config["splits"] = {
                "targets": {"development": 0, "validation": 0, "final": 1},
                "assignments": {"Author A": "final", "Author B": "final"},
                "require_independent_final": True,
            }
            rows = []
            wrappers = []
            specs = []
            for book, author, role, phase, ordinal in (
                    ("alpha", "Author A", "final", 2, 0),
                    ("beta", "Author B", "final", 2, 1)):
                context = f"Distinct {role} {book} context {ordinal}."
                row = capture_row(
                    book, f"{book}:1:1:word{ordinal}", context,
                    split="final", page=1, page_ordinal=1, baseline_ordinal=1,
                    lemma=f"lemma{ordinal}", surface=f"word{ordinal}",
                    baseline_gloss="gloss", target_byte=1,
                    locator="/body/p[1]/text().1", author=author)
                row["context"] = context
                payload = self.v2_payload(config, book, author, role, phase, [row])
                path, digest = write_report(directory, f"{role}-{book}.json", payload)
                specs.append(self.spec(config, path, payload, role, phase, book, digest))
                wrappers.append(wrapped(path, payload, role, phase, book=book))
                if role == "final":
                    rows.append((book, row))
            config["captures"] = specs
            _, phase1_spec = add_phase1_final(
                config, directory, name="phase1-final.json")
            config["captures"].append(phase1_spec)
            index = build_capture_index(
                config["captures"], required_roles=("final",),
                study_config=config, base_dir=root)
            frame = build_frame(wrappers, config)
            by_book = {record["book"]: record for record in frame["records"]}
            alpha_row = by_book["alpha"]
            # The row must be a member of its own indexed final capture, not
            # merely of another approved final capture in the same phase.
            other_final = next(capture for capture in index["captures"]
                               if capture["book"] == "beta")
            forged = copy.deepcopy(alpha_row)
            forged["capture_sha256"] = other_final["sha256"]
            forged["capture_payload_sha256"] = other_final["payload_sha256"]
            from tools.wsd.study_v2 import _final_capture_membership
            self.assertFalse(_final_capture_membership(forged, index, 2))
            self.assertTrue(_final_capture_membership(alpha_row, index, 2))

    def test_final_row_from_unapproved_capture_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            approved_row = capture_row(
                "alpha", "alpha:1:1:word0", "Approved final context.", page=1,
                author="Author A")
            approved_payload = self.v2_payload(
                config, "alpha", "Author A", "final", 2, [approved_row])
            approved_path, approved_digest = write_report(
                directory, "approved.json", approved_payload)
            config["captures"] = [self.spec(
                config, approved_path, approved_payload, "final", 2, "alpha",
                approved_digest)]

            rogue_row = capture_row(
                "beta", "beta:1:1:word1", "Unapproved final context.", page=1,
                author="Author B")
            rogue_payload = self.v2_payload(
                config, "beta", "Author B", "final", 2, [rogue_row])
            rogue_path, _ = write_report(directory, "rogue.json", rogue_payload)
            with self.assertRaisesRegex(ValueError, "not in the approved capture index"):
                build_frame([wrapped(rogue_path, rogue_payload, "final", 2)], config)

class ReviewFindingRegressionTests(unittest.TestCase):
    def test_inventory_sequence_membership_is_not_vacuously_present(self):
        from tools.wsd.study_v2 import resolve_inventory_entry
        entries = ["bank", "zephyr"]
        canonical, entry, status = resolve_inventory_entry(entries, "zephyr", "zephyrs")
        self.assertEqual((canonical, entry, status), ("zephyr", "zephyr", "present"))
        self.assertEqual(
            resolve_inventory_entry(entries, "absent", "absent")[2], "missing")
        self.assertEqual(
            resolve_inventory_entry(["bank"], "zephyr", "zephyrs")[2], "missing")

    def test_capture_index_omits_verbatim_passages(self):
        with tempfile.TemporaryDirectory() as directory:
            secret = "A private final passage that must not leak."
            config = real_config()
            payload, spec = add_phase1_final(
                config, directory, text=secret)
            config["captures"] = [spec]
            index = build_capture_index(
                [spec], required_roles=("final",), study_config=config,
                base_dir=Path(directory))
            self.assertNotIn("passages", index["rows"][0])
            self.assertNotIn(secret, json.dumps(index))
            self.assertIn("exact_all", index["rows"][0])

    def test_shared_capture_index_digest_matches_producer(self):
        with tempfile.TemporaryDirectory() as directory:
            config = real_config()
            _, spec = add_phase1_final(config, directory)
            config["captures"] = [spec]
            index = build_capture_index(
                [spec], required_roles=("final",), study_config=config,
                base_dir=Path(directory))
            self.assertEqual(index["index_sha256"], capture_index_digest(index))
            self.assertTrue(verify_capture_index(index, config))

    def test_capture_index_gate_flags_are_bound_by_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            config = real_config()
            _, spec = add_phase1_final(config, directory)
            config["captures"] = [spec]
            index = build_capture_index(
                [spec], required_roles=("final",), study_config=config,
                base_dir=Path(directory))
            self.assertTrue(index["complete"])
            baseline_digest = capture_index_digest(index)
            for field, replacement in (
                    ("complete", False),
                    ("required", []),
                    ("missing_required", ["final"])):
                tampered = copy.deepcopy(index)
                tampered[field] = replacement
                self.assertNotEqual(
                    baseline_digest, capture_index_digest(tampered),
                    f"{field} must be part of the capture-index digest")
                # The stored pin no longer matches; verify_capture_index must
                # reject the altered bytes before any semantic gate is used.
                with self.assertRaisesRegex(ValueError, "content hash"):
                    verify_capture_index(tampered, config)
            # Removing a gate field is not equivalent to leaving it absent.
            del tampered["complete"]
            self.assertNotEqual(
                baseline_digest, capture_index_digest(tampered),
                "a missing gate field must not collide with its prior value")
            self.assertTrue(verify_capture_index(index, config))

    def test_cleared_lookup_maps_cannot_hide_overlap(self):
        with tempfile.TemporaryDirectory() as directory:
            config = real_config()
            shared = "Shared private final passage."
            phase1_payload, phase1_spec = add_phase1_final(
                config, directory, text=shared)
            row = capture_row(
                "beta", "beta:1:1:word1", shared, split="final",
                page=1, page_ordinal=1, baseline_ordinal=1,
                lemma="lemma1", surface="word1", baseline_gloss="gloss",
                target_byte=1, locator="/body/p[1]/text().1",
                author="Author B")
            row["context"] = shared
            payload = capture_report(
                "beta", "Author B", [row], schema="lexiread-wsd-capture-v2",
                phase=2, pages=[{"page": 1, "painted": 1}], role="final",
                census=v2_census([row]))
            payload["config_sha256"] = capture_identity_sha256(config, 2)
            payload["source_sha256"] = source_identity_sha256(config)
            path, digest = write_report(directory, "phase2-final.json", payload)
            spec = {"path": str(path), "sha256": digest, "payload_sha256": content_sha256(payload),
                    "role": "final", "phase": 2, "book": "beta", "required": True,
                    "schema": "lexiread-wsd-capture-v2",
                    "config_sha256": capture_identity_sha256(config, 2),
                    "source_sha256": source_identity_sha256(config)}
            config["captures"] = [phase1_spec, spec]
            index = build_capture_index(
                config["captures"], required_roles=("final",),
                study_config=config, base_dir=Path(directory))
            self.assertTrue(prior_capture_overlaps(index, 2))
            self.assertTrue(find_duplicate_passages(index, "normalized"))
            expected_maps = derive_capture_index_maps(index["rows"])
            self.assertEqual(verify_capture_index_maps(index), expected_maps)
            for key, value in expected_maps.items():
                self.assertEqual(index[key], value)

            tampered = copy.deepcopy(index)
            original_digest = tampered["index_sha256"]
            tampered["by_exact"] = {}
            tampered["by_normalized"] = {}
            tampered["by_occurrence"] = {}
            tampered["rows_by_key"] = {}
            self.assertNotEqual(original_digest, capture_index_digest(tampered))
            with self.assertRaisesRegex(ValueError, "by_exact|does not match rows"):
                verify_capture_index_maps(tampered)
            with self.assertRaisesRegex(ValueError, "does not match rows"):
                verify_capture_index(tampered, config)
            # Leakage checks do not trust caller maps even if validation is
            # bypassed; rows remain the single source of truth.
            self.assertTrue(prior_capture_overlaps(tampered, 2))
            self.assertTrue(find_duplicate_passages(tampered, "normalized"))

    def test_old_phase_capture_uses_frozen_identity_not_phase2_config(self):
        with tempfile.TemporaryDirectory() as directory:
            config = real_config()
            phase1 = copy.deepcopy(config)
            phase1["phase"] = 1
            phase1["sources"] = {
                "alpha": {"sha256": "a" * 64, "rights": "public domain",
                          "author": "Author A"}}
            phase1["sampling"] = {"mode": "quota", "quotas": {"old": 1}}
            phase1["captures"] = []
            payload, spec = add_phase1_final(config, directory)
            # Replace the helper's phase-1 identity with a different old config.
            config["capture_identities"] = {
                "1": {"config": phase1,
                      "source_sha256": source_identity_sha256(phase1)}}
            spec["config_sha256"] = capture_identity_sha256(phase1)
            spec["source_sha256"] = source_identity_sha256(phase1)
            payload["config_sha256"] = spec["config_sha256"]
            payload["source_sha256"] = spec["source_sha256"]
            path = Path(spec["path"])
            path.write_text(json.dumps(payload), encoding="utf-8")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            path.with_suffix(path.suffix + ".sha256").write_text(digest + "\n")
            spec["sha256"] = digest
            spec["payload_sha256"] = content_sha256(payload)
            config["captures"] = [spec]
            index = build_capture_index(
                [spec], required_roles=("final",), study_config=config,
                base_dir=Path(directory))
            self.assertTrue(verify_capture_index(index, config))
            # A phase-2 config change must not invalidate the frozen capture.
            config["sources"]["beta"]["author"] = "Changed Author"
            config["sampling"] = {"mode": "census"}
            with self.assertRaisesRegex(ValueError, "config identity mismatch"):
                verify_capture_index(index, config)
            rebuilt = build_capture_index([spec], required_roles=("final",),
                                          study_config=config, base_dir=Path(directory))
            self.assertTrue(verify_capture_index(rebuilt, config))

    def test_prior_capture_book_is_checked_against_frozen_phase_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            # Phase 2 approves only the newly collected source.
            config["sources"] = {
                "beta": {"sha256": "c" * 64, "rights": "public domain",
                         "author": "Author B"}}
            phase1 = copy.deepcopy(config)
            phase1["phase"] = 1
            phase1["sources"] = {
                "alpha": {"sha256": "a" * 64, "rights": "public domain",
                          "author": "Author A"}}
            phase1["captures"] = []
            config["capture_identities"] = {
                "1": {"config": phase1,
                      "source_sha256": source_identity_sha256(phase1)}}
            self.assertEqual(
                set(capture_sources_for_phase(config, 1)), {"alpha"})
            self.assertEqual(
                set(capture_sources_for_phase(config, 2)), {"beta"})

            row = capture_row(
                "alpha", "alpha:phase1:final", "Phase one final.",
                split="final", page=1, page_ordinal=1, baseline_ordinal=1,
                lemma="lemma0", surface="word0", baseline_gloss="gloss",
                target_byte=1, locator="/body/p[1]/text().1",
                author="Author A")
            row["context"] = "Phase one final."
            payload = capture_report(
                "alpha", "Author A", [row], schema="lexiread-wsd-capture-v2",
                phase=1, pages=[{"page": 1, "painted": 1}], role="final",
                census=v2_census([row]))
            payload["config_sha256"] = capture_identity_sha256(phase1)
            payload["source_sha256"] = source_identity_sha256(phase1)
            path, digest = write_report(directory, "phase1-old-source.json", payload)
            spec = {
                "path": str(path), "sha256": digest,
                "payload_sha256": content_sha256(payload),
                "role": "final", "phase": 1, "book": "alpha", "required": True,
                "schema": "lexiread-wsd-capture-v2",
                "config_sha256": capture_identity_sha256(phase1),
                "source_sha256": source_identity_sha256(phase1),
            }
            config["captures"] = [spec]
            index = build_capture_index(
                [spec], required_roles=("final",), study_config=config,
                base_dir=root)
            self.assertTrue(verify_capture_index(index, config))

            # A current-phase capture for a book outside current sources is
            # still rejected.
            current_row = capture_row(
                "alpha", "alpha:phase2:final", "Phase two context.",
                split="final", page=1, page_ordinal=1, baseline_ordinal=1,
                lemma="lemma0", surface="word0", baseline_gloss="gloss",
                target_byte=1, locator="/body/p[1]/text().1",
                author="Author A")
            current_row["context"] = "Phase two context."
            current_payload = capture_report(
                "alpha", "Author A", [current_row],
                schema="lexiread-wsd-capture-v2", phase=2,
                pages=[{"page": 1, "painted": 1}], role="final",
                census=v2_census([current_row]))
            current_payload["config_sha256"] = capture_identity_sha256(config, 2)
            current_payload["source_sha256"] = source_identity_sha256(config)
            current_path, current_digest = write_report(
                directory, "phase2-alpha.json", current_payload)
            current_spec = {
                "path": str(current_path), "sha256": current_digest,
                "payload_sha256": content_sha256(current_payload),
                "role": "final", "phase": 2, "book": "alpha", "required": True,
                "schema": "lexiread-wsd-capture-v2",
                "config_sha256": capture_identity_sha256(config, 2),
                "source_sha256": source_identity_sha256(config),
            }
            with self.assertRaisesRegex(ValueError, "not an approved source"):
                build_capture_index(
                    [current_spec], required_roles=("final",),
                    study_config=config, base_dir=root)

    def test_frozen_source_hash_must_match_frozen_sources(self):
        config = real_config()
        phase1 = copy.deepcopy(config)
        phase1["phase"] = 1
        phase1["sources"] = {
            "alpha": {"sha256": "a" * 64, "rights": "public domain",
                      "author": "Author A"}}
        phase1["captures"] = []
        config["capture_identities"] = {
            "1": {"config": phase1,
                  "source_sha256": "0" * 64}}
        with self.assertRaisesRegex(ValueError, "does not match frozen sources"):
            capture_source_identity_sha256(config, 1)

    def test_frozen_config_hash_must_match_frozen_snapshot(self):
        config = real_config()
        phase1 = copy.deepcopy(config)
        phase1["phase"] = 1
        phase1["sources"] = {
            "alpha": {"sha256": "a" * 64, "rights": "public domain",
                      "author": "Author A"}}
        phase1["captures"] = []
        config["capture_identities"] = {
            "1": {"config": phase1,
                  "config_sha256": "0" * 64}}
        with self.assertRaisesRegex(
                ValueError, "does not match frozen config"):
            capture_identity_sha256(config, 1)

    def test_historical_v1_capture_keeps_optional_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            phase1 = copy.deepcopy(config)
            phase1["phase"] = 1
            phase1["sources"] = {
                "alpha": {"sha256": "a" * 64, "rights": "public domain",
                          "author": "Author A"}}
            phase1["captures"] = []
            config["capture_identities"] = {
                "1": {"config": phase1,
                      "source_sha256": source_identity_sha256(phase1)}}
            row = capture_row("alpha", "alpha:historical:1", "Historical v1.",
                              split="final", page=1, author="Author A")
            payload = capture_report(
                "alpha", "Author A", [row], schema="synthetic-capture-v1",
                phase=1)
            path, digest = write_report(directory, "historical-v1.json", payload)
            spec = {
                "path": str(path), "sha256": digest,
                "role": "final", "phase": 1, "book": "alpha",
                "required": True, "schema": "synthetic-capture-v1",
            }
            config["captures"] = [spec]
            index = build_capture_index(
                [spec], required_roles=("final",), study_config=config,
                base_dir=root)
            capture = index["captures"][0]
            self.assertIsNone(capture["config_sha256"])
            self.assertIsNone(capture["source_sha256"])
            self.assertTrue(verify_capture_index(index, config))

    def test_phase2_index_with_prior_capture_uses_only_current_phase_for_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = real_config()
            phase1_payload, phase1_spec = add_phase1_final(config, directory)
            config["captures"] = [phase1_spec]
            row = capture_row("beta", "beta:1:1:word1", "Current phase context.",
                              split="final", page=1, page_ordinal=1,
                              baseline_ordinal=1, lemma="lemma1", surface="word1",
                              baseline_gloss="gloss", target_byte=1,
                              locator="/body/p[1]/text().1", author="Author B")
            row["context"] = "Current phase context."
            payload = capture_report(
                "beta", "Author B", [row], schema="lexiread-wsd-capture-v2",
                phase=2, pages=[{"page": 1, "painted": 1}], role="final",
                census=v2_census([row]))
            payload["config_sha256"] = capture_identity_sha256(config, 2)
            payload["source_sha256"] = source_identity_sha256(config)
            path, digest = write_report(directory, "phase2-final.json", payload)
            config["captures"].append({
                "path": str(path), "sha256": digest,
                "payload_sha256": content_sha256(payload),
                "role": "final", "phase": 2, "book": "beta", "required": True,
                "schema": "lexiread-wsd-capture-v2",
                "config_sha256": capture_identity_sha256(config, 2),
                "source_sha256": source_identity_sha256(config)})
            index = build_capture_index(
                config["captures"], required_roles=("final",),
                study_config=config, base_dir=root)
            current = [capture for capture in index["captures"]
                       if capture["phase"] == 2]
            wrappers = [verified_capture_wrapper(index, capture)
                        for capture in current]
            frame = build_frame(wrappers, config, capture_base_dir=root)
            self.assertEqual({record["book"] for record in frame["records"]}, {"beta"})
            self.assertEqual(len(index["captures"]), 2)

    def test_config_relative_capture_path_resolves_in_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_dir = root / "config"
            config_dir.mkdir()
            config = real_config()
            row = capture_row("alpha", "alpha:1:1:word0", "Approved context.",
                              split="final", page=1, page_ordinal=1,
                              baseline_ordinal=1, lemma="lemma0", surface="word0",
                              baseline_gloss="gloss", target_byte=1,
                              locator="/body/p[1]/text().1", author="Author A")
            row["context"] = "Approved context."
            payload = capture_report(
                "alpha", "Author A", [row], schema="lexiread-wsd-capture-v2",
                phase=2, pages=[{"page": 1, "painted": 1}], role="final",
                census=v2_census([row]))
            payload["config_sha256"] = capture_identity_sha256(config, 2)
            payload["source_sha256"] = source_identity_sha256(config)
            path = config_dir / "capture.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            path.with_suffix(".json.sha256").write_text(digest + "\n")
            config["captures"] = [{
                "path": "capture.json", "sha256": digest,
                "payload_sha256": content_sha256(payload),
                "role": "final", "phase": 2, "book": "alpha", "required": True,
                "schema": "lexiread-wsd-capture-v2",
                "config_sha256": capture_identity_sha256(config, 2),
                "source_sha256": source_identity_sha256(config)}]
            frame = build_frame(
                [{"path": str(path), "sha256": digest,
                  "payload_sha256": content_sha256(payload), "report": payload,
                  "role": "final", "phase": 2, "book": "alpha"}],
                config, capture_base_dir=config_dir)
            self.assertEqual(len(frame["records"]), 1)


class NativeProbeContractTests(unittest.TestCase):
    def test_page_filter_pattern_and_live_document_contract_are_present(self):
        source = (Path(__file__).resolve().parents[1] / "tests" / "wsd_capture_v2.lua").read_text(
            encoding="utf-8")
        self.assertIn('gmatch("([^,]+)")', source)
        self.assertNotIn('gmatch("[^,]+)")', source)
        self.assertIn("local function liveDocument()", source)
        self.assertIn("text = row.display_surface or row.surface", source)
        self.assertIn("target_byte_status = target_status", source)
        self.assertIn("report.census", source)
        self.assertIn('capture_role = os.getenv("LEXIREAD_WSD_CAPTURE_ROLE")', source)
        self.assertIn('config_sha256 = os.getenv("LEXIREAD_WSD_STUDY_CONFIG_SHA256")', source)
        self.assertIn('source_sha256 = os.getenv("LEXIREAD_WSD_SOURCE_SHA256")', source)
        self.assertIn("local covered, page_starts = {}, {}", source)
        self.assertIn("page_starts[page] = first", source)
        self.assertIn("if count > total then", source)
        self.assertIn("Page start moved during capture", source)
        self.assertIn("page_starts[walked]", source)
        self.assertIn("report.page_growth", source)
        self.assertIn("report.census", source)
        self.assertIn("report.final_page_count = D.assertFullPagination()", source)
        self.assertIn("baseline-painted", source)
        self.assertIn("final_page_count", source)


class OutputAndParityTests(unittest.TestCase):
    def test_outputs_refuse_overwrite_and_bind_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.json"
            digest = write_new_json(path, {"schema": "synthetic"})
            self.assertEqual(path.with_suffix(".json.sha256").read_text().strip(), digest)
            with self.assertRaises(FileExistsError):
                write_new_json(path, {"schema": "different"})

    def test_dry_run_observation_preserves_lookup_counts_and_painted_ids(self):
        before = {
            "painted_occurrence_ids": ["book:1:1", "book:1:2", "book:2:1"],
            "lookup_counts": {"bank": 0, "light": 3},
        }
        after = copy.deepcopy(before)
        result = verify_observation_parity(before, after)
        self.assertTrue(result["painted_ids_equal"])
        self.assertTrue(result["lookup_counts_equal"])
        self.assertEqual(result["painted_before"], 3)
        changed = copy.deepcopy(after)
        changed["lookup_counts"]["bank"] = 1
        with self.assertRaisesRegex(ValueError, "lookup counts"):
            verify_observation_parity(before, changed)
        changed = copy.deepcopy(after)
        changed["painted_occurrence_ids"] = changed["painted_occurrence_ids"][:-1]
        with self.assertRaisesRegex(ValueError, "painted occurrence IDs"):
            verify_observation_parity(before, changed)

    def test_normalization_is_unicode_and_punctuation_folded(self):
        self.assertEqual(normalize_passage("  The QUICK, brown-fox! "),
                         normalize_passage("the quick brown fox"))
        self.assertNotEqual(normalize_passage("First edition."),
                            normalize_passage("Second edition."))


if __name__ == "__main__":
    unittest.main()
