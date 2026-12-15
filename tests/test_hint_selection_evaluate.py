import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools.hint_selection.annotate import AnnotationStore, sentence_version
from tools.hint_selection.common import SCHEMA_VERSION, word_key
from tools.hint_selection.corpus import _selection_checksum, verify_selection_integrity
from tools.hint_selection.evaluate import (
    DEFAULT_SETTINGS,
    Policy,
    TestLockError,
    assess_target,
    consume_test_lock,
    create_test_lock,
    evaluate_policy,
    load_rendered_overlay,
    prepare_rendered_targets,
    verify_test_lock,
)
from tools.hint_selection.model import FEATURE_NAMES


def make_dbs(root: Path):
    labels = root / "labels.db"
    hints = root / "hints.db"
    con = sqlite3.connect(labels)
    con.executescript(
        """
        CREATE TABLE entries(
            word TEXT PRIMARY KEY COLLATE NOCASE, cefr INTEGER, zipf_x100 INTEGER,
            l2_accuracy REAL, l2_nobs INTEGER, l2_rank INTEGER, l2_level INTEGER,
            l1_accuracy REAL, band INTEGER, band_basis TEXT, specialist INTEGER);
        CREATE TABLE forms(
            surface TEXT PRIMARY KEY COLLATE NOCASE, word TEXT, zipf_x100 INTEGER,
            l2_accuracy REAL, l2_nobs INTEGER, l2_rank INTEGER, l2_level INTEGER,
            l1_accuracy REAL, band INTEGER, band_basis TEXT, specialist INTEGER);
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES('schema','1'),('version','1'),('band_policy','synthetic');
        """
    )
    rows = [
        ("alpha", 5, 400, 0.95, 300, None, None, None, 6, "l2", 0),
        ("beta", 5, 120, 0.60, 180, None, None, None, 6, "l2", 0),
        ("gamma", 4, 150, 0.85, 200, None, None, None, 5, "l2", 0),
        ("delta", 6, 120, 0.50, 150, None, None, None, 6, "l2", 0),
        ("epsilon", 4, 420, 0.95, 300, None, None, None, 4, "l2", 0),
        ("repeated", 4, 150, 0.80, 200, None, None, None, 6, "l2", 0),
    ]
    con.executemany("INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    con = sqlite3.connect(hints)
    con.executescript(
        """
        CREATE TABLE entries(word TEXT PRIMARY KEY COLLATE NOCASE, short_def TEXT NOT NULL, difficulty INTEGER, pos TEXT);
        INSERT INTO entries VALUES('alpha','first letter',1,'noun');
        INSERT INTO entries VALUES('beta','second letter',1,'noun');
        INSERT INTO entries VALUES('gamma','third letter',1,'noun');
        INSERT INTO entries VALUES('delta','fourth letter',1,'noun');
        INSERT INTO entries VALUES('repeated','said again',1,'adj');
        """
    )
    con.commit()
    con.close()
    return labels, hints


def logistic_profile(threshold=0.5):
    weights = [0.0] * len(FEATURE_NAMES)
    weights[FEATURE_NAMES.index("band")] = 1.0
    weights[FEATURE_NAMES.index("zipf")] = -4.0
    return {
        "schema": 1, "kind": "logistic_l2", "version": "synthetic-v1",
        "feature_order": list(FEATURE_NAMES),
        "mean": [0.0] * len(FEATURE_NAMES),
        "scale": [1.0] * len(FEATURE_NAMES),
        "weights": weights, "intercept": 2.0, "threshold": threshold,
        "training": {"sentence_count": 1, "source": "synthetic"},
    }


def make_selection():
    def sentence_meta(sid, book, split, text, words, batch):
        word_items = []
        cursor = 0
        for index, surface in enumerate(words, start=1):
            start = text.index(surface, cursor)
            end = start + len(surface)
            cursor = end
            word_items.append({
                "id": f"{sid}:{index}", "index": index, "start": start, "end": end,
                "surface": surface, "key": word_key(surface),
                "xpointer_start": f"/1:/p[1]:{start}",
                "xpointer_end": f"/1:/p[1]:{end}",
                "page": 1, "scanner_match": True, "scanner_split": False,
                "native_match": True,
            })
        return {
            "id": sid, "book": book, "author": "Synth Author", "genre": "fiction",
            "split": split, "title": "Synth", "text": text, "block_path": "/p[1]",
            "page": 1, "xpointer_start": word_items[0]["xpointer_start"],
            "xpointer_end": word_items[-1]["xpointer_end"],
            "epub_sha256": "b" * 64, "scanner_unmatched_words": 0, "words": word_items,
            "selection": "primary", "batch": batch,
        }

    val_id = hashlib.sha256(b"val-sentence").hexdigest()
    val_text = "alpha beta gamma delta repeated repeated"
    val_words = ["alpha", "beta", "gamma", "delta", "repeated", "repeated"]
    val = sentence_meta(val_id, "synth", "validation", val_text, val_words, "validation-01")
    test_id = hashlib.sha256(b"test-sentence").hexdigest()
    test = sentence_meta(test_id, "synth_test", "test", "delta beta", ["delta", "beta"], "test-01")
    sentences = {val_id: val, test_id: test}
    splits = {
        "train": {"quota": 0, "books": [], "authors": [], "genres": ["fiction"],
                  "batch_size": 25, "batches": [], "fallback_order": [], "fallback_groups": {},
                  "selected_count": 0},
        "validation": {
            "quota": 1, "books": ["synth"], "authors": ["Synth Author"], "genres": ["fiction"],
            "batch_size": 25,
            "batches": [{"id": "validation-01", "sentence_ids": [val_id]}],
            "fallback_order": [], "fallback_groups": {"synth": []}, "selected_count": 1,
        },
        "test": {
            "quota": 1, "books": ["synth_test"], "authors": ["Test Author"], "genres": ["fiction"],
            "batch_size": 25,
            "batches": [{"id": "test-01", "sentence_ids": [test_id]}],
            "fallback_order": [], "fallback_groups": {}, "selected_count": 1,
        },
    }
    payload = {
        "schema": SCHEMA_VERSION, "kind": "hint_selection",
        "metadata": {
            "seed": 1, "tokenizer": {"version": "test"}, "identity": "test",
            "books": {
                "synth": {"sha256": "b" * 64, "author": "Synth Author", "genre": "fiction", "split": "validation"},
                "synth_test": {"sha256": "c" * 64, "author": "Test Author", "genre": "fiction", "split": "test"},
            },
            "splits": {name: {"books": data["books"], "quota": data["quota"], "genres": data["genres"]}
                       for name, data in splits.items()},
            "coverage": {},
        },
        "splits": splits,
        "sentences": sentences,
    }
    payload["checksum"] = _selection_checksum(payload)
    verify_selection_integrity(payload)
    return payload


def page_capture(book, sentence, extra_scanner=None, rendered=None):
    scanner = []
    for index, word in enumerate(sentence["words"]):
        # First three words on line y=10, last three on y=60.
        y = 10 if index < 3 else 60
        scanner.append({
            "key": word["key"], "text": word["surface"],
            "pos0": word["xpointer_start"], "pos1": word["xpointer_end"],
            "order": (index + 1) * 10,
            "boxes": [{"x": 10 + index * 20, "y": y, "w": 18, "h": 12}],
        })
    if extra_scanner:
        scanner.extend(extra_scanner)
    return {
        "schema": 1, "book": book, "epub_sha256": "b" * 64,
        "pages": [{"page": 1, "first": sentence["words"][0]["xpointer_start"],
                   "last": None, "scanner": scanner, "rendered": rendered or [],
                   "rendered_stats": None}],
        "blocks": [], "coverage": {},
    }


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.labels, self.hints = make_dbs(self.root)
        self.selection = make_selection()
        self.db_path = self.root / "annotations.sqlite3"
        self.store = AnnotationStore(self.db_path, self.selection)
        self.store.test_unlock_path = self.root / "test_unlocked.json"
        self.val = next(s for s in self.selection["sentences"].values() if s["split"] == "validation")
        self.test_sentence = next(s for s in self.selection["sentences"].values() if s["split"] == "test")
        # Labels: alpha known, beta/gamma/delta unknown, repeated#1 unknown,
        # repeated#2 known.
        selected = [
            self.val["words"][1]["id"], self.val["words"][2]["id"],
            self.val["words"][3]["id"], self.val["words"][4]["id"],
        ]
        self.store.save_record(
            sentence_id=self.val["id"],
            sentence_version_value=sentence_version(self.val),
            expected_revision=0,
            selected_word_ids=selected,
            status="confirmed",
            split="validation",
            batch_id="validation-01",
        )
        self.capture = page_capture("synth", self.val)
        self.test_capture = page_capture("synth_test", self.test_sentence)
        self.captures = {"synth": self.capture, "synth_test": self.test_capture}

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def report(self, policy, **kwargs):
        options = {
            "labels_path": self.labels, "hints_path": self.hints,
            "split": "validation", "bootstrap_iterations": 60, "min_sentences": 1,
        }
        options.update(kwargs)
        return evaluate_policy(self.selection, self.captures, self.db_path, policy=policy, **options)

    def test_retention_exact_positions_new_hits_and_metrics(self):
        profile = logistic_profile()
        report = self.report(Policy("logistic_l2", profile=profile), profile=profile)
        painted = report["painted"]
        baseline = report["baseline_advanced"]["painted"]
        self.assertTrue(report["full_page_competition"])
        self.assertGreater(baseline["baseline_hits"], 0)
        # Candidate retains baseline hits, gains a new hit and cuts known hints.
        self.assertGreaterEqual(painted["retention"], 0.70)
        self.assertGreaterEqual(painted["new_hits"], 0)
        self.assertGreater(painted["precision"], baseline["precision"])
        self.assertLess(painted["false_positive_per_1000_words"],
                        baseline["false_positive_per_1000_words"])
        self.assertIn("precision_diff_ci95", report["bootstrap"])
        self.assertEqual(report["pre_layout"]["labeled_words"], painted["labeled_words"])
        self.assertIn("miss_reasons_unknown", report)
        self.assertIn("synth", report["per_book"])
        self.assertEqual(report["assessment"]["status"], "meets_target")
        self.assertIn("simple_comparison", report)
        self.assertIn("best_at_retention_floor", report["simple_comparison"])
        self.assertIn("simple_rule_preferred", report["simple_comparison"])
        self.assertIn("lemma_coverage", report)
        self.assertEqual(report["lemma_coverage"]["occurrences"], 6)
        self.assertEqual(report["painted_source"], "layout_simulation")
        self.assertTrue(report["layout_simulation"])
        # Recorded rendered evidence is kept separately from simulated paint.
        self.assertIn("recorded_rendered", report["baseline_advanced"])

    def test_full_page_words_outside_confirmed_sentences_compete(self):
        extra = {
            "key": "delta", "text": "delta",
            "pos0": "/extra/pos0", "pos1": "/extra/pos1",
            "order": 25, "boxes": [{"x": 100, "y": 10, "w": 18, "h": 12}],
        }
        self.capture["pages"][0]["scanner"].append(extra)
        profile = logistic_profile()
        report = self.report(Policy("logistic_l2", profile=profile), profile=profile)
        self.assertEqual(report["painted"]["labeled_words"], 6,
                         "out-of-sentence words must not enter labeled metrics")
        # The extra high-scoring word consumes a same-line density slot.
        self.assertLessEqual(report["painted"]["hinted"], 4)


    def test_recorded_rendered_overlay_is_reported_separately(self):
        profile = logistic_profile()
        val = self.val
        # Only beta and repeated occurrence 1 are actually painted in this
        # recorded candidate overlay; simulated layout is kept separately.
        beta = next(w for w in val["words"] if w["surface"] == "beta")
        repeated_one = next(w for w in val["words"] if w["surface"] == "repeated" and w["index"] == 5)
        overlay = {("synth", 1): {
            (beta["xpointer_start"], beta["xpointer_end"]),
            (repeated_one["xpointer_start"], repeated_one["xpointer_end"]),
        }}
        report = self.report(
            Policy("logistic_l2", profile=profile), profile=profile, rendered_overlay=overlay
        )
        self.assertEqual(report["painted_source"], "recorded_overlay")
        self.assertFalse(report["layout_simulation"])
        self.assertEqual(report["painted_recorded_candidate"]["labeled_words"], 6)
        self.assertEqual(report["painted"]["hinted"], 2)
        # Baseline recorded capture rendered is separate from simulation.
        self.assertIn("recorded_rendered", report["baseline_advanced"])
        self.assertTrue(report["layout_simulation_note"])

    def test_repeated_words_are_distinct_positions(self):
        report = self.report(Policy("advanced"))
        self.assertEqual(report["painted"]["labeled_words"], 6)
        self.assertEqual(report["painted"]["unknown"], 4)
        self.assertEqual(report["pre_layout"]["unknown"], 4)

    def test_insufficient_evidence_rules(self):
        record = self.store.record(self.val["id"])
        self.store.save_record(
            sentence_id=self.val["id"],
            sentence_version_value=sentence_version(self.val),
            expected_revision=record["revision"],
            selected_word_ids=[],
            status="know_all",
            split="validation",
            batch_id="validation-01",
        )
        report = self.report(Policy("advanced"))
        self.assertEqual(report["assessment"]["status"], "insufficient_evidence")
        self.assertIn("no_baseline_hint_hits", report["assessment"]["reasons"])
        metrics = {"retention": 0.9, "precision": 0.9, "hinted": 10, "baseline_hits": 5,
                   "false_positive_per_1000_words": 1.0}
        baseline = {"precision": 0.5, "false_positive_per_1000_words": 10.0}
        with_zero = assess_target(metrics, baseline=baseline,
                                  ci={"precision_diff_ci95": [-0.05, 0.4]},
                                  confirmed_sentences=100)
        self.assertEqual(with_zero["status"], "insufficient_evidence")
        self.assertIn("precision_diff_ci_contains_zero", with_zero["reasons"])
        low_retention = assess_target(dict(metrics, retention=0.5), baseline=baseline,
                                      ci={"precision_diff_ci95": [0.01, 0.3]},
                                      confirmed_sentences=100)
        self.assertEqual(low_retention["status"], "not_met")
        no_hint = assess_target(dict(metrics, hinted=0), baseline=baseline,
                                ci={"precision_diff_ci95": [0.01, 0.3]},
                                confirmed_sentences=100)
        self.assertEqual(no_hint["status"], "insufficient_evidence")
        self.assertIn("no_hints_displayed", no_hint["reasons"])

    def test_lock_rejects_changed_db_version_layout_and_density(self):
        profile = logistic_profile()
        policy = Policy("logistic_l2", profile=profile)
        lock = self.root / "mismatch-lock.json"
        unlock = self.root / "mismatch-unlock.json"
        labels_meta = {"schema": "1", "version": "1", "band_policy": "synthetic"}
        settings = dict(DEFAULT_SETTINGS)
        create_test_lock(
            lock, unlock, selection=self.selection, profile=profile,
            policy=policy.describe(), settings=settings, labels_meta=labels_meta,
        )
        verify_test_lock(
            lock, selection=self.selection, profile=profile,
            policy=policy.describe(), settings=settings, labels_meta=labels_meta,
        )
        with self.assertRaises(TestLockError):
            verify_test_lock(
                lock, selection=self.selection, profile=profile,
                policy=policy.describe(), settings=settings,
                labels_meta={"schema": "2", "version": "1", "band_policy": "synthetic"},
            )
        with self.assertRaises(TestLockError):
            verify_test_lock(
                lock, selection=self.selection, profile=profile,
                policy=policy.describe(),
                settings={**settings, "line_density": 1},
                labels_meta=labels_meta,
            )
        with self.assertRaises(TestLockError):
            verify_test_lock(
                lock, selection=self.selection, profile=profile,
                policy=policy.describe(),
                settings={**settings, "page_width": 430},
                labels_meta=labels_meta,
            )
        consumed = self.root / "mismatch-consumed"
        mismatch_cases = [
            {"labels_meta": {"schema": "2", "version": "1", "band_policy": "synthetic"}},
            {"settings": {**settings, "line_density": 1}, "labels_meta": labels_meta},
            {"settings": {**settings, "page_width": 430}, "labels_meta": labels_meta},
            {"settings": {**settings, "font_size": 20}, "labels_meta": labels_meta},
        ]
        for case in mismatch_cases:
            with self.assertRaises(TestLockError):
                consume_test_lock(
                    lock, consumed, selection=self.selection, profile=profile,
                    policy=policy.describe(), settings=case.get("settings", settings),
                    labels_meta=case["labels_meta"],
                )
            self.assertFalse(consumed.exists(), "a rejected lock mismatch must not consume the test")
        marker = consume_test_lock(
            lock, consumed, selection=self.selection, profile=profile,
            policy=policy.describe(), settings=settings, labels_meta=labels_meta,
        )
        self.assertTrue(marker.is_file())

    def test_rendered_target_and_overlay_helpers(self):
        targets_path = self.root / "targets.json"
        payload = prepare_rendered_targets(
            self.selection, self.db_path, "validation", "synth", targets_path
        )
        self.assertEqual(payload["book"], "synth")
        self.assertEqual(len(payload["pages"]), 1)
        self.assertEqual(len(payload["pages"][0]["words"]), 6)
        self.assertTrue(targets_path.is_file())
        rendered_dir = self.root / "rendered"
        rendered_dir.mkdir()
        (rendered_dir / "rendered-synth-advanced.json").write_text(
            json.dumps({
                "schema": 1, "book": "synth", "policy": "advanced",
                "pages": [{"page": 1, "rendered": [{
                    "pos0": self.val["words"][1]["xpointer_start"],
                    "pos1": self.val["words"][1]["xpointer_end"],
                    "painted": True,
                }]}],
            }),
            encoding="utf-8",
        )
        overlay = load_rendered_overlay(rendered_dir, "synth", "advanced")
        self.assertEqual(overlay[("synth", 1)], {
            (self.val["words"][1]["xpointer_start"], self.val["words"][1]["xpointer_end"])
        })
        with self.assertRaises(Exception):
            load_rendered_overlay(rendered_dir, "synth", "logistic_l2")

    def test_test_lock_consumed_once_and_rejects_changed_candidate(self):
        profile = logistic_profile()
        policy = Policy("logistic_l2", profile=profile)
        lock = self.root / "lock.json"
        unlock = self.root / "unlock.json"
        consumed = self.root / "consumed"
        create_test_lock(
            lock, unlock, selection=self.selection, profile=profile,
            policy=policy.describe(),
            settings={"min_band": 5, "include_specialist": True, "line_density": 2,
                      "hint_dictionary": "lexiread-hints", "hint_position": "above",
                      "font_size": 22, "line_spacing": 175,
                      "page_width": 600, "page_height": 800},
            labels_meta={"schema": "1", "version": "1", "band_policy": "synthetic"},
        )
        self.assertTrue(unlock.is_file())
        test_db = self.root / "test-annotations.sqlite3"
        test_store = AnnotationStore(test_db, self.selection)
        test_store.test_unlock_path = unlock
        try:
            test_store.save_record(
                sentence_id=self.test_sentence["id"],
                sentence_version_value=sentence_version(self.test_sentence),
                expected_revision=0,
                selected_word_ids=[self.test_sentence["words"][0]["id"]],
                status="confirmed",
                split="test",
                batch_id="test-01",
            )
        finally:
            test_store.close()
        report = evaluate_policy(
            self.selection, self.captures, test_db, policy=policy, profile=profile,
            labels_path=self.labels, hints_path=self.hints, split="test",
            bootstrap_iterations=20, min_sentences=1, lock_path=lock, consumed_dir=consumed,
        )
        self.assertEqual(report["split"], "test")
        with self.assertRaises(TestLockError):
            evaluate_policy(
                self.selection, self.captures, test_db, policy=policy, profile=profile,
                labels_path=self.labels, hints_path=self.hints, split="test",
                bootstrap_iterations=20, min_sentences=1, lock_path=lock, consumed_dir=consumed,
            )
        other_profile = logistic_profile(threshold=0.7)
        with self.assertRaises(TestLockError):
            evaluate_policy(
                self.selection, self.captures, test_db,
                policy=Policy("logistic_l2", profile=other_profile), profile=other_profile,
                labels_path=self.labels, hints_path=self.hints, split="test",
                bootstrap_iterations=20, min_sentences=1, lock_path=lock, consumed_dir=consumed,
            )


if __name__ == "__main__":
    unittest.main()
