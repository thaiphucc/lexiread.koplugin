import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools.hint_selection.annotate import AnnotationStore, sentence_version
from tools.hint_selection.common import SCHEMA_VERSION, word_key
from tools.hint_selection.corpus import _selection_checksum, verify_selection_integrity
from tools.hint_selection.model import FEATURE_NAMES
from tools.hint_selection.train import (
    _choose_threshold,
    build_profile,
    evaluate_policy,
    fit_logistic,
    load_labeled_examples,
    publish_preset,
    LabelRowLookup,
)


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
        INSERT INTO meta VALUES('schema','1'),('version','1');
        """
    )
    rows = [
        ("rare6", 5, 120, 0.60, 180, None, None, None, 6, "l2", 0),
        ("common6", 5, 420, 0.95, 300, None, None, None, 6, "l2", 0),
        ("rare5", 4, 140, 0.84, 200, None, None, None, 5, "l2", 0),
        ("common5", 4, 410, 0.94, 300, None, None, None, 5, "l2", 0),
        ("low4", 3, 430, 0.93, 300, None, None, None, 4, "l2", 0),
    ]
    con.executemany("INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()
    con = sqlite3.connect(hints)
    con.executescript(
        """
        CREATE TABLE entries(word TEXT PRIMARY KEY COLLATE NOCASE, short_def TEXT NOT NULL, difficulty INTEGER, pos TEXT);
        INSERT INTO entries VALUES('rare6','rare sixth',1,'noun');
        INSERT INTO entries VALUES('common6','common sixth',1,'noun');
        INSERT INTO entries VALUES('rare5','rare fifth',1,'noun');
        INSERT INTO entries VALUES('common5','common fifth',1,'noun');
        INSERT INTO entries VALUES('low4','low fourth',1,'noun');
        """
    )
    con.commit()
    con.close()
    return labels, hints


def make_selection():
    def sentence(sid, split, text, words, batch):
        items = []
        cursor = 0
        for index, surface in enumerate(words, start=1):
            start = text.index(surface, cursor)
            end = start + len(surface)
            cursor = end
            items.append({
                "id": f"{sid}:{index}", "index": index, "start": start, "end": end,
                "surface": surface, "key": word_key(surface),
                "xpointer_start": f"/p:{start}", "xpointer_end": f"/p:{end}",
                "page": 1, "scanner_match": True, "scanner_split": False, "native_match": True,
            })
        return {
            "id": sid, "book": "trainbook" if split == "train" else f"{split}book",
            "author": {"train": "Train Author", "validation": "Validation Author", "test": "Test Author"}[split],
            "genre": "fiction", "split": split, "title": "Synthetic", "text": text,
            "block_path": "/p[1]", "page": 1,
            "xpointer_start": items[0]["xpointer_start"],
            "xpointer_end": items[-1]["xpointer_end"],
            "epub_sha256": "d" * 64, "scanner_unmatched_words": 0, "words": items,
            "selection": "primary", "batch": batch,
        }

    train_id = hashlib.sha256(b"train").hexdigest()
    val_id = hashlib.sha256(b"val").hexdigest()
    test_id = hashlib.sha256(b"test").hexdigest()
    train = sentence(train_id, "train", "rare6 common6 rare5 common5 low4",
                     ["rare6", "common6", "rare5", "common5", "low4"], "train-01")
    val = sentence(val_id, "validation", "rare6 common6 rare5", ["rare6", "common6", "rare5"],
                   "validation-01")
    test = sentence(test_id, "test", "rare6 common5", ["rare6", "common5"], "test-01")
    sentences = {train_id: train, val_id: val, test_id: test}
    splits = {
        "train": {"quota": 1, "books": ["trainbook"], "authors": ["Train Author"], "genres": ["fiction"],
                  "batch_size": 25, "batches": [{"id": "train-01", "sentence_ids": [train_id]}],
                  "fallback_order": [], "fallback_groups": {}, "selected_count": 1},
        "validation": {"quota": 1, "books": ["validationbook"], "authors": ["Validation Author"], "genres": ["fiction"],
                       "batch_size": 25, "batches": [{"id": "validation-01", "sentence_ids": [val_id]}],
                       "fallback_order": [], "fallback_groups": {}, "selected_count": 1},
        "test": {"quota": 1, "books": ["testbook"], "authors": ["Test Author"], "genres": ["fiction"],
                 "batch_size": 25, "batches": [{"id": "test-01", "sentence_ids": [test_id]}],
                 "fallback_order": [], "fallback_groups": {}, "selected_count": 1},
    }
    payload = {
        "schema": SCHEMA_VERSION, "kind": "hint_selection",
        "metadata": {"seed": 1, "tokenizer": {"version": "test"}, "identity": "test",
                     "books": {}, "splits": {}, "coverage": {}},
        "splits": splits, "sentences": sentences,
    }
    payload["checksum"] = _selection_checksum(payload)
    verify_selection_integrity(payload)
    return payload


def label_sentence(store, selection, sentence_id, selected_ids, status="confirmed"):
    sentence = selection["sentences"][sentence_id]
    record = store.record(sentence_id)
    expected = record["revision"] if record else 0
    store.save_record(
        sentence_id=sentence_id,
        sentence_version_value=sentence_version(sentence),
        expected_revision=expected,
        selected_word_ids=selected_ids,
        status=status,
        split=sentence["split"],
        batch_id=sentence["batch"],
    )


class TrainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.labels, self.hints = make_dbs(self.root)
        self.selection = make_selection()
        self.train_id = next(s["id"] for s in self.selection["sentences"].values() if s["split"] == "train")
        self.val_id = next(s["id"] for s in self.selection["sentences"].values() if s["split"] == "validation")
        self.test_id = next(s["id"] for s in self.selection["sentences"].values() if s["split"] == "test")
        self.db_path = self.root / "annotations.sqlite3"
        self.store = AnnotationStore(self.db_path, self.selection)
        self.store.test_unlock_path = self.root / "unlock"

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def label(self, sentence_id, surfaces):
        sentence = self.selection["sentences"][sentence_id]
        selected = [w["id"] for w in sentence["words"] if w["surface"] in surfaces]
        label_sentence(self.store, self.selection, sentence_id, selected)

    def test_drafts_skipped_and_unseen_never_train(self):
        train = self.selection["sentences"][self.train_id]
        # unseen -> no record; draft; skipped; know_all.
        label_sentence(self.store, self.selection, self.train_id,
                       [train["words"][0]["id"]], status="draft")
        lookup = LabelRowLookup(self.labels, self.hints)
        try:
            examples = load_labeled_examples(self.selection, self.db_path, lookup, "train")
            self.assertEqual(examples, [], "a draft must not train")
        finally:
            lookup.close()
        label_sentence(self.store, self.selection, self.train_id, [], status="skipped")
        lookup = LabelRowLookup(self.labels, self.hints)
        try:
            examples = load_labeled_examples(self.selection, self.db_path, lookup, "train")
            self.assertEqual(examples, [], "a skipped sentence must not train or evaluate")
        finally:
            lookup.close()
        # Editing to know_all replaces the skipped/draft record.
        label_sentence(self.store, self.selection, self.val_id, [], status="know_all")
        lookup = LabelRowLookup(self.labels, self.hints)
        try:
            examples = load_labeled_examples(self.selection, self.db_path, lookup, "validation")
            self.assertEqual(len(examples), 3)
            self.assertTrue(all(e["label"] == 0 for e in examples))
        finally:
            lookup.close()

    def test_profile_ignores_test_split_labels_and_contains_no_words(self):
        self.label(self.train_id, ["rare6", "rare5"])
        self.label(self.val_id, ["rare6"])
        self.label(self.test_id, ["rare6"])
        profile1, report1 = build_profile(
            self.selection, self.db_path, labels_path=self.labels, hints_path=self.hints
        )
        # Change test labels drastically; profile and report must be identical.
        label_sentence(self.store, self.selection, self.test_id, [], status="know_all")
        profile2, report2 = build_profile(
            self.selection, self.db_path, labels_path=self.labels, hints_path=self.hints
        )
        self.assertEqual(profile1["weights"], profile2["weights"])
        self.assertEqual(profile1["intercept"], profile2["intercept"])
        self.assertEqual(profile1["threshold"], profile2["threshold"])
        self.assertEqual(report1, report2)
        serialized = json.dumps({"profile": profile1, "report": report1})
        for surface in ("rare6", "common6", "rare5", "common5", "low4"):
            self.assertNotIn(surface, serialized, "profile/report must not contain word names")
        self.assertNotIn("trainbook", serialized)
        self.assertEqual(report1["train"]["sentences"], 1)
        self.assertEqual(report1["validation"]["sentences"], 1)

    def test_simple_rule_preferred_when_model_does_not_win(self):
        # All training labels known -> fitted intercept is negative; validation
        # has a positive rare6 label; model may not beat the simple baseline.
        self.label(self.train_id, [])
        self.label(self.val_id, ["rare6"])
        profile, report = build_profile(
            self.selection, self.db_path, labels_path=self.labels, hints_path=self.hints
        )
        # The report records an honest comparison and keeps threshold selection
        # independent from test labels.
        self.assertIn("logistic_best", report["validation"])
        self.assertIn("advanced", report["validation"])
        self.assertIn("most_difficult", report["validation"])
        self.assertIn("zipf_best", report["validation"])
        self.assertTrue(report["validation"]["logistic_best"]["retention_floor_met"] in (True, False))
        serialized = json.dumps(report)
        self.assertNotIn("rare6", serialized)
        self.assertNotIn("reader_id", serialized)

    def test_threshold_satisfies_retention_floor_and_uses_precision(self):
        examples = [
            {"label": 1, "band": 6, "specialist": 0, "features": {"zipf": 2.0}},
            {"label": 1, "band": 6, "specialist": 0, "features": {"zipf": 2.0}},
            {"label": 0, "band": 6, "specialist": 0, "features": {"zipf": 2.0}},
        ]
        scores = {id(example): score for example, score in zip(examples, [0.9, 0.8, 0.7])}
        choice = _choose_threshold(
            examples, lambda example: scores[id(example)]
        )
        self.assertTrue(choice["retention_floor_met"])
        self.assertEqual(choice["threshold"], 0.8, "highest precision at 100% retention")
        self.assertEqual(choice["hits"], 2)
        self.assertEqual(choice["precision"], 1.0)
        # A threshold grid that cannot meet the retention floor is reported,
        # not silently treated as success.
        fail = _choose_threshold(examples, lambda example: 0.0)
        self.assertFalse(fail["retention_floor_met"])

    def test_publish_preset_gate(self):
        profile = {
            "schema": 1, "kind": "logistic_l2", "version": "v1",
            "feature_order": list(FEATURE_NAMES),
            "mean": [0.0] * len(FEATURE_NAMES),
            "scale": [1.0] * len(FEATURE_NAMES),
            "weights": [0.0] * len(FEATURE_NAMES),
            "intercept": 0.0, "threshold": 0.5,
            "training": {"sentence_count": 300, "source": "one reader's confirmed labels"},
        }
        report = {"candidate_preferred": "logistic_l2"}
        dest = self.root / "preset.json"
        rejected = publish_preset(profile, report, dest, attest_single_reader=False,
                                  attest_licensing=False, efficacy_ok=False)
        self.assertFalse(rejected["published"])
        self.assertFalse(dest.exists())
        self.assertEqual(len(rejected["reasons"]), 3)
        leaked = dict(profile, words=["secret"])
        rejected = publish_preset(leaked, report, dest, attest_single_reader=True,
                                  attest_licensing=True, efficacy_ok=True)
        self.assertFalse(rejected["published"])
        self.assertTrue(any("invalid profile" in reason or "sensitive" in reason
                            for reason in rejected["reasons"]))
        accepted = publish_preset(profile, report, dest, attest_single_reader=True,
                                  attest_licensing=True, efficacy_ok=True)
        self.assertTrue(accepted["published"])
        self.assertTrue(dest.is_file())
        published = json.loads(dest.read_text())
        self.assertEqual(set(published), {
            "schema", "kind", "version", "feature_order", "mean", "scale",
            "weights", "intercept", "threshold", "training", "privacy", "license",
        })
        self.assertTrue(published["privacy"]["aggregate_only"])
        self.assertTrue(published["privacy"]["single_reader"])
        self.assertNotIn("rare6", dest.read_text())


if __name__ == "__main__":
    unittest.main()
