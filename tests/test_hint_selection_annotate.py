import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tools.hint_selection.annotate import (
    AnnotationStore,
    AnnotatorError,
    make_server,
    sentence_version,
)
from tools.hint_selection.common import SCHEMA_VERSION, word_key
from tools.hint_selection.corpus import _selection_checksum, verify_selection_integrity


def make_selection():
    def word(sid, index, surface, start, end):
        return {
            "id": f"{sid}:{index}",
            "index": index,
            "start": start,
            "end": end,
            "surface": surface,
            "key": word_key(surface),
            "xpointer_start": f"/p/text().{start}",
            "xpointer_end": f"/p/text().{end}",
            "page": 1,
            "scanner_match": True,
            "scanner_split": False,
            "native_match": True,
        }

    sentences = {}
    for number in range(1, 5):
        sid = hashlib.sha256(f"train-{number}".encode()).hexdigest()
        text = f"The don’t word word number {number}."
        words = []
        offset = 0
        for index, surface in enumerate(["The", "don’t", "word", "word", "number", str(number)], start=1):
            start = text.index(surface, offset)
            end = start + len(surface)
            words.append(word(sid, index, surface, start, end))
            offset = end
        sentences[sid] = {
            "id": sid, "book": "alice", "author": "Lewis Carroll", "genre": "fiction",
            "split": "train", "title": "Alice", "text": text,
            "block_path": "/p", "page": 1,
            "xpointer_start": words[0]["xpointer_start"],
            "xpointer_end": words[-1]["xpointer_end"],
            "epub_sha256": "a" * 64, "scanner_unmatched_words": 0, "words": words,
            "selection": "primary", "batch": "train-01",
        }
    train_ids = list(sentences)
    # Two batches to test progression; second split item is a fallback group member.
    fallback_id = hashlib.sha256(b"fallback-1").hexdigest()
    sentences[fallback_id] = dict(sentences[train_ids[0]])
    sentences[fallback_id]["id"] = fallback_id
    sentences[fallback_id]["text"] = "A fallback sentence with another word."
    sentences[fallback_id]["selection"] = "fallback"
    sentences[fallback_id]["batch"] = None
    fw = []
    ftext = sentences[fallback_id]["text"]
    cursor = 0
    for idx, surface in enumerate(["A", "fallback", "sentence", "with", "another", "word"], start=1):
        start = ftext.index(surface, cursor)
        end = start + len(surface)
        fw.append(word(fallback_id, idx, surface, start, end))
        cursor = end
    sentences[fallback_id]["words"] = fw
    sentences[fallback_id]["xpointer_start"] = fw[0]["xpointer_start"]
    sentences[fallback_id]["xpointer_end"] = fw[-1]["xpointer_end"]

    test_id = hashlib.sha256(b"test-1").hexdigest()
    sentences[test_id] = dict(sentences[train_ids[0]])
    sentences[test_id]["id"] = test_id
    sentences[test_id]["split"] = "test"
    sentences[test_id]["batch"] = "test-01"
    sentences[test_id]["selection"] = "primary"
    for idx, w in enumerate(sentences[test_id]["words"], start=1):
        w["id"] = f"{test_id}:{idx}"

    payload = {
        "schema": SCHEMA_VERSION,
        "kind": "hint_selection",
        "metadata": {
            "seed": 1, "tokenizer": {"version": "test"}, "identity": "test",
            "books": {"alice": {"sha256": "a" * 64, "author": "Lewis Carroll", "genre": "fiction", "split": "train"}},
            "splits": {"train": {"books": ["alice"], "quota": 4, "genres": ["fiction"]},
                       "test": {"books": ["alice"], "quota": 1, "genres": ["fiction"]}},
            "coverage": {},
        },
        "splits": {
            "train": {
                "quota": 4, "books": ["alice"], "authors": ["Lewis Carroll"], "genres": ["fiction"],
                "batch_size": 2,
                "batches": [
                    {"id": "train-01", "sentence_ids": train_ids[:2]},
                    {"id": "train-02", "sentence_ids": train_ids[2:]},
                ],
                "fallback_order": [fallback_id],
                "fallback_groups": {"alice": [fallback_id]},
                "selected_count": 4,
            },
            "test": {
                "quota": 1, "books": ["alice"], "authors": ["Test Author"], "genres": ["fiction"],
                "batch_size": 1, "batches": [{"id": "test-01", "sentence_ids": [test_id]}],
                "fallback_order": [], "fallback_groups": {}, "selected_count": 1,
            },
        },
        "sentences": sentences,
    }
    payload["checksum"] = _selection_checksum(payload)
    verify_selection_integrity(payload)
    return payload


def request_json(url, method="GET", payload=None, headers=None):
    headers = dict(headers or {})
    data = None
    if method == "POST":
        data = json.dumps(payload).encode()
        headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode())


class AnnotationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "annotations.sqlite3"
        self.selection = make_selection()
        self.store = AnnotationStore(self.db_path, self.selection)
        self.store.test_unlock_path = Path(self.temp.name) / "test_unlocked.json"

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def sentence_id(self, number=1):
        return list(self.selection["sentences"])[number - 1]

    def confirm(self, sentence_id, words, *, expected=0, mode="selected"):
        sentence = self.selection["sentences"][sentence_id]
        status = {"selected": "confirmed", "know_all": "know_all", "skip": "skipped"}[mode]
        return self.store.save_record(
            sentence_id=sentence_id,
            sentence_version_value=sentence_version(sentence),
            expected_revision=expected,
            selected_word_ids=words,
            status=status,
            split=sentence["split"],
            batch_id=sentence["batch"] or "train-01",
        )

    def test_draft_skip_unseen_do_not_create_labels(self):
        sid = self.sentence_id(1)
        sentence = self.selection["sentences"][sid]
        draft = self.store.save_record(
            sentence_id=sid,
            sentence_version_value=sentence_version(sentence),
            expected_revision=0,
            selected_word_ids=[sentence["words"][1]["id"]],
            status="draft",
            split="train",
            batch_id="train-01",
        )
        self.assertEqual(draft["item"]["status"], "draft")
        stats = self.store.stats("train")
        self.assertEqual(stats["sentences_confirmed"], 0)
        self.assertEqual(stats["unknown_occurrences"], 0)
        # A skipped sentence never becomes a label, and replenishes from the same group.
        self.confirm(sid, [], expected=1, mode="skip")
        stats = self.store.stats("train")
        self.assertEqual(stats["sentences_confirmed"], 0)
        self.assertEqual(stats["sentences_skipped"], 1)
        state = self.store.get_state("train", "train-01")
        self.assertEqual(state["batch"]["skipped"], 1)
        fallback_items = [i for i in state["batch"]["items"] if i["kind"] == "fallback"]
        self.assertEqual(len(fallback_items), 1)
        self.assertEqual(fallback_items[0]["book"], "alice")

    def test_stats_distinguish_all_known_from_mixed_classes(self):
        sid = self.sentence_id(1)
        sentence = self.selection["sentences"][sid]
        self.confirm(sid, [], expected=0, mode="know_all")
        self.assertEqual(self.store.record(sid)["status"], "know_all")
        stats = self.store.stats("train")
        self.assertEqual(stats["sentences_confirmed"], 1)
        self.assertFalse(stats["both_classes"])
        self.assertFalse(stats["positive_labels"])
        self.assertEqual(stats["total_word_occurrences"], 6)
        self.assertEqual(stats["known_occurrences"], 6)
        self.assertEqual(stats["unknown_occurrences"], 0)
        self.confirm(sid, [sentence["words"][2]["id"]], expected=1, mode="selected")
        stats = self.store.stats("train")
        self.assertTrue(stats["both_classes"])
        self.assertTrue(stats["positive_labels"])
        self.assertEqual(stats["total_word_occurrences"], 6)
        self.assertEqual(stats["known_occurrences"], 5)
        self.assertEqual(stats["unknown_occurrences"], 1)

    def test_edit_replaces_version_without_duplicate_sample(self):
        sid = self.sentence_id(1)
        sentence = self.selection["sentences"][sid]
        first_word = sentence["words"][1]["id"]
        second_word = sentence["words"][2]["id"]
        self.confirm(sid, [first_word], expected=0)
        self.confirm(sid, [second_word], expected=1, mode="selected")
        rows = self.store.connection.execute("SELECT COUNT(*) FROM records WHERE sentence_id = ?", (sid,)).fetchone()[0]
        self.assertEqual(rows, 1, "editing must replace the record, not duplicate the sample")
        stats = self.store.stats("train")
        self.assertEqual(stats["sentences_confirmed"], 1)
        # The revised selection is the only label.
        record = self.store.record(sid)
        self.assertEqual(record["selected_word_ids"], [second_word])
        self.assertEqual(record["revision"], 2)

    def test_know_all_repeated_words_and_revision_conflict(self):
        sid = self.sentence_id(1)
        sentence = self.selection["sentences"][sid]
        word_ids = [w["id"] for w in sentence["words"] if w["surface"] == "word"]
        self.assertEqual(len(word_ids), 2)
        self.confirm(sid, word_ids, expected=0)
        stats = self.store.stats("train")
        self.assertEqual(stats["unknown_occurrences"], 2)
        self.assertEqual(stats["unknown_distinct_words"], 1)
        self.assertEqual(stats["total_word_occurrences"], 6)
        self.assertEqual(stats["known_occurrences"], 4)
        self.assertTrue(stats["both_classes"])
        self.assertTrue(stats["ready_for_full_dictionary_score"])
        with self.assertRaises(AnnotatorError) as context:
            self.confirm(sid, [word_ids[0]], expected=0)
        self.assertEqual(context.exception.status, 409)

        sid2 = self.sentence_id(2)
        state = self.confirm(sid2, [], expected=0, mode="know_all")
        self.assertEqual(state["item"]["status"], "know_all")
        self.assertTrue(all(item["id"] for item in sentence["words"]))
        # bad word ID and bad sentence version are rejected
        with self.assertRaises(AnnotatorError) as context:
            self.confirm(sid2, ["not-a-word"], expected=1)
        self.assertEqual(context.exception.status, 400)
        with self.assertRaises(AnnotatorError) as context:
            self.store.save_record(
                sentence_id=sid2,
                sentence_version_value="wrong",
                expected_revision=1,
                selected_word_ids=[],
                status="draft",
                split="train",
                batch_id="train-01",
            )
        self.assertEqual(context.exception.status, 409)

    def test_draft_persists_and_test_split_is_locked(self):
        sid = self.sentence_id(1)
        sentence = self.selection["sentences"][sid]
        self.store.save_record(
            sentence_id=sid,
            sentence_version_value=sentence_version(sentence),
            expected_revision=0,
            selected_word_ids=[sentence["words"][0]["id"]],
            status="draft",
            split="train",
            batch_id="train-01",
        )
        self.store.close()
        reopened = AnnotationStore(self.db_path, self.selection)
        reopened.test_unlock_path = self.store.test_unlock_path
        try:
            state = reopened.get_state("train", "train-01")
            self.assertEqual(state["item"]["status"], "draft")
            self.assertEqual(state["item"]["selected_word_ids"], [sentence["words"][0]["id"]])
            with self.assertRaises(AnnotatorError) as context:
                reopened.get_state("test")
            self.assertEqual(context.exception.status, 423)
            reopened.test_unlock_path.write_text("{}", encoding="utf-8")
            test_state = reopened.get_state("test")
            self.assertEqual(test_state["split"], "test")
        finally:
            reopened.close()

    def test_write_failure_is_reported_and_preserves_record(self):
        sid = self.sentence_id(1)
        sentence = self.selection["sentences"][sid]
        connection = self.store.connection

        class FailingConnection:
            def execute(self, sql, *args):
                if "INSERT INTO records" in sql:
                    raise sqlite3.OperationalError("disk full")
                return connection.execute(sql, *args)

            def __getattr__(self, name):
                return getattr(connection, name)

        self.store.connection = FailingConnection()
        try:
            with self.assertRaises(AnnotatorError) as context:
                self.store.save_record(
                    sentence_id=sid,
                    sentence_version_value=sentence_version(sentence),
                    expected_revision=0,
                    selected_word_ids=[],
                    status="confirmed",
                    split="train",
                    batch_id="train-01",
                )
            self.assertEqual(context.exception.status, 500)
            self.assertIn("disk full", context.exception.message)
            self.store.connection = connection
            self.assertIsNone(self.store.record(sid))
        finally:
            self.store.connection = connection


class AnnotationServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.selection = make_selection()
        self.store = AnnotationStore(Path(self.temp.name) / "annotations.sqlite3", self.selection)
        self.store.test_unlock_path = Path(self.temp.name) / "test_unlocked.json"
        self.server = make_server(self.store, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.token = self.store.session_token

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.store.close()
        self.temp.cleanup()

    def headers(self, origin=None):
        return {
            "X-Session-Token": self.token,
            "Origin": self.origin if origin is None else origin,
        }

    def test_initial_split_meta_matches_configured_server_split(self):
        server = make_server(self.store, 0, split="validation")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            with urllib.request.urlopen(origin + "/", timeout=5) as response:
                html = response.read().decode()
            self.assertIn('<meta name="lexiread-initial-split" content="validation">', html)
            with urllib.request.urlopen(origin + "/app.js", timeout=5) as response:
                script = response.read().decode()
            self.assertIn("lexiread-initial-split", script)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_origin_session_version_and_word_id_validation(self):
        status, state = request_json(
            f"{self.origin}/api/state?split=train",
            headers={"X-Session-Token": self.token},
        )
        self.assertEqual(status, 200)
        self.assertEqual(state["item"]["status"], "pending")
        self.assertNotIn("hint", json.dumps(state).lower())
        self.assertNotIn("score", json.dumps(state).lower())
        self.assertNotIn("definition", json.dumps(state).lower())
        sid = state["item"]["id"]
        version = state["item"]["sentence_version"]
        payload = {
            "sentence_id": sid, "sentence_version": version, "expected_revision": 0,
            "selected_word_ids": [], "split": "train", "batch_id": "train-01",
        }
        # Missing/wrong session token.
        status, body = request_json(f"{self.origin}/api/draft", "POST", payload,
                                    {"Origin": self.origin, "Content-Type": "application/json"})
        self.assertEqual(status, 403)
        # Wrong origin.
        status, body = request_json(f"{self.origin}/api/draft", "POST", payload,
                                    self.headers("http://evil.example"))
        self.assertEqual(status, 403)
        # Wrong content type.
        status, body = request_json(f"{self.origin}/api/draft", "POST", payload,
                                    {**self.headers(), "Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        # Unknown word ID.
        bad = dict(payload, selected_word_ids=["no-such-word"])
        status, body = request_json(f"{self.origin}/api/draft", "POST", bad, self.headers())
        self.assertEqual(status, 400)
        # Bad revision.
        bad = dict(payload, expected_revision=5)
        status, body = request_json(f"{self.origin}/api/draft", "POST", bad, self.headers())
        self.assertEqual(status, 409)
        # Bad sentence version.
        bad = dict(payload, sentence_version="stale")
        status, body = request_json(f"{self.origin}/api/draft", "POST", bad, self.headers())
        self.assertEqual(status, 409)
        # Valid draft saves.
        status, body = request_json(f"{self.origin}/api/draft", "POST", payload, self.headers())
        self.assertEqual(status, 200)
        self.assertEqual(body["item"]["revision"], 1)
        # Origin check also blocks Host header spoofing.
        status, body = request_json(f"{self.origin}/api/state?split=train", headers={
            "X-Session-Token": self.token, "Host": "evil.example",
        })
        self.assertEqual(status, 403)

    def test_confirm_advances_only_after_success_and_page_has_no_external_assets(self):
        status, html = self._raw_get("/")
        self.assertEqual(status, 200)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("The don’t word", html, "sentence text must not be rendered in the shell")
        for asset in ("app.js", "style.css"):
            _, body = self._raw_get("/" + asset)
            self.assertNotIn("http://", body)
            self.assertNotIn("https://", body)
            self.assertNotIn("innerHTML", body)
        status, state = request_json(
            f"{self.origin}/api/state?split=train",
            headers={"X-Session-Token": self.token},
        )
        sid = state["item"]["id"]
        payload = {
            "sentence_id": sid, "sentence_version": state["item"]["sentence_version"],
            "expected_revision": 0, "selected_word_ids": [], "mode": "selected",
            "split": "train", "batch_id": "train-01",
        }
        status, body = request_json(f"{self.origin}/api/confirm", "POST", payload, self.headers())
        self.assertEqual(status, 200)
        self.assertEqual(body["batch"]["answered"], 1)
        self.assertEqual(body["item"]["id"] != sid or body["item"]["status"] == "confirmed", True)

    def _raw_get(self, path):
        with urllib.request.urlopen(self.origin + path, timeout=5) as response:
            return response.status, response.read().decode()


if __name__ == "__main__":
    unittest.main()
