"""Local 127.0.0.1 annotation UI for reader word-knowledge labels.

Drafts, skipped sentences and unseen sentences never become labels. Editing a
sentence replaces the same record and increments its revision; it never adds a
duplicate sample. All data stays below ``.lexiread-local/word-hint/``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .common import (
    HINTS_DB,
    LABELS_DB,
    LOCAL,
    SCHEMA_VERSION,
    clean_text,
    connect_read_only,
    read_json,
    word_key,
)
from .corpus import DEFAULT_SELECTION, verify_selection_integrity

WEB_DIR = Path(__file__).resolve().parent / "web"
DEFAULT_DB = LOCAL / "annotations.sqlite3"
MAX_BODY = 65536
MAX_WORDS = 600


def sentence_version(sentence: dict) -> str:
    payload = {
        "id": sentence.get("id"),
        "text": sentence.get("text"),
        "words": [
            [word.get("id"), word.get("surface"), word.get("start"), word.get("end")]
            for word in sentence.get("words") or []
        ],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


class AnnotatorError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class AnnotationStore:
    def __init__(self, db_path: Path, selection: dict):
        self.db_path = db_path
        self.selection = selection
        verify_selection_integrity(selection)
        self.checksum = selection["checksum"]
        self.sentences = selection.get("sentences") or {}
        self.splits = selection.get("splits") or {}
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(db_path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON;")
        self.connection.execute("PRAGMA journal_mode = WAL;")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS records(
                sentence_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('draft','confirmed','know_all','skipped')),
                selected_word_ids TEXT NOT NULL,
                sentence_version TEXT NOT NULL,
                selection_checksum TEXT NOT NULL,
                elapsed_ms INTEGER,
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS batch_items(
                batch_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                sentence_id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('primary','fallback')),
                replaces_sentence_id TEXT,
                first_seen_at INTEGER,
                PRIMARY KEY(batch_id, seq)
            );
            CREATE INDEX IF NOT EXISTS batch_items_sentence ON batch_items(batch_id, sentence_id);
            CREATE TABLE IF NOT EXISTS sessions(
                token TEXT PRIMARY KEY,
                created_at INTEGER NOT NULL,
                last_seen INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS skips(
                sentence_id TEXT PRIMARY KEY,
                batch_id TEXT NOT NULL,
                replaced_by TEXT,
                skipped_at INTEGER NOT NULL
            );
            """
        )
        stored_checksum = self._meta("selection_checksum")
        if stored_checksum is None:
            self._set_meta("selection_checksum", self.checksum)
            self._set_meta("schema_version", str(SCHEMA_VERSION))
        elif stored_checksum != self.checksum:
            count = self.connection.execute("SELECT COUNT(*) FROM records").fetchone()[0]
            if count:
                raise AnnotatorError(
                    409, "selection_changed",
                    "Selection changed after labels were saved. Use a new annotation database.",
                )
            self._set_meta("selection_checksum", self.checksum)
        self.session_token = self._meta("session_token")
        if not self.session_token:
            self.session_token = secrets.token_hex(24)
            self._set_meta("session_token", self.session_token)
        self.connection.execute(
            "INSERT OR IGNORE INTO sessions(token, created_at, last_seen) VALUES (?, ?, ?)",
            (self.session_token, int(time.time()), int(time.time())),
        )
        self.connection.commit()
        self.test_unlock_path = LOCAL / "test_unlocked.json"

    def close(self):
        self.connection.close()

    def _meta(self, key: str):
        row = self.connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def _set_meta(self, key: str, value: str):
        self.connection.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def sentence(self, sentence_id: str) -> dict:
        sentence = self.sentences.get(sentence_id)
        if not sentence:
            raise AnnotatorError(404, "unknown_sentence", "Sentence is not in the locked selection")
        return sentence

    def record(self, sentence_id: str):
        row = self.connection.execute(
            "SELECT * FROM records WHERE sentence_id = ?", (sentence_id,)
        ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["selected_word_ids"] = json.loads(result["selected_word_ids"])
        return result

    def _batch_definition(self, split: str, batch_id: str) -> dict:
        split_data = self.splits.get(split)
        if not split_data:
            raise AnnotatorError(404, "unknown_split", "Split is not in the locked selection")
        for batch in split_data.get("batches") or []:
            if batch.get("id") == batch_id:
                return batch
        raise AnnotatorError(404, "unknown_batch", "Batch is not in the locked selection")

    def _ensure_batch_items(self, split: str, batch_id: str):
        existing = self.connection.execute(
            "SELECT COUNT(*) FROM batch_items WHERE batch_id = ?", (batch_id,)
        ).fetchone()[0]
        if existing:
            return
        batch = self._batch_definition(split, batch_id)
        for seq, sentence_id in enumerate(batch.get("sentence_ids") or [], start=1):
            sentence = self.sentence(sentence_id)
            if sentence.get("split") != split:
                raise AnnotatorError(409, "split_leak", "Batch contains another split sentence")
            self.connection.execute(
                "INSERT OR IGNORE INTO batch_items(batch_id, seq, sentence_id, kind) VALUES (?, ?, ?, 'primary')",
                (batch_id, seq, sentence_id),
            )
        self.connection.commit()

    def batch_items(self, batch_id: str):
        rows = self.connection.execute(
            "SELECT * FROM batch_items WHERE batch_id = ? ORDER BY seq", (batch_id,)
        ).fetchall()
        items = []
        for row in rows:
            sentence = self.sentence(row["sentence_id"])
            record = self.record(row["sentence_id"])
            items.append({
                "seq": row["seq"],
                "sentence_id": row["sentence_id"],
                "kind": row["kind"],
                "replaces_sentence_id": row["replaces_sentence_id"],
                "book": sentence.get("book"),
                "genre": sentence.get("genre"),
                "status": record["status"] if record else "pending",
                "revision": record["revision"] if record else 0,
            })
        return items

    def _batch_answered(self, batch_id: str) -> int:
        rows = self.connection.execute(
            "SELECT r.status FROM batch_items b LEFT JOIN records r ON r.sentence_id = b.sentence_id "
            "WHERE b.batch_id = ?",
            (batch_id,),
        ).fetchall()
        return sum(1 for row in rows if row["status"] in ("confirmed", "know_all"))

    def _batch_skipped(self, batch_id: str) -> int:
        rows = self.connection.execute(
            "SELECT r.status FROM batch_items b LEFT JOIN records r ON r.sentence_id = b.sentence_id "
            "WHERE b.batch_id = ?",
            (batch_id,),
        ).fetchall()
        return sum(1 for row in rows if row["status"] == "skipped")

    def current_batch(self, split: str, requested_batch: str | None = None) -> str:
        split_data = self.splits.get(split)
        if not split_data:
            raise AnnotatorError(404, "unknown_split", "Split is not in the locked selection")
        batches = split_data.get("batches") or []
        if requested_batch:
            self._batch_definition(split, requested_batch)
            if split == "test" and not self.test_unlock_path.is_file():
                raise AnnotatorError(423, "test_locked", "Test split is locked until a fresh evaluation lock is recorded")
            self._ensure_batch_items(split, requested_batch)
            return requested_batch
        if split == "test" and not self.test_unlock_path.is_file():
            raise AnnotatorError(423, "test_locked", "Test split is locked until a fresh evaluation lock is recorded")
        for batch in batches:
            batch_id = batch.get("id")
            self._ensure_batch_items(split, batch_id)
            target = len(batch.get("sentence_ids") or [])
            if self._batch_answered(batch_id) < target:
                return batch_id
        if batches:
            return batches[-1]["id"]
        raise AnnotatorError(404, "no_batches", "Split has no annotation batches")

    def _next_fallback(self, split: str, sentence: dict, batch_id: str):
        group = sentence.get("book")
        split_data = self.splits.get(split) or {}
        fallback_ids = list((split_data.get("fallback_groups") or {}).get(group) or [])
        used = set()
        for row in self.connection.execute(
            "SELECT DISTINCT sentence_id FROM batch_items"
        ).fetchall():
            candidate_meta = self.sentences.get(row["sentence_id"])
            if candidate_meta and candidate_meta.get("split") == split:
                used.add(row["sentence_id"])
        used |= {
            row["sentence_id"]
            for row in self.connection.execute(
                "SELECT b.sentence_id FROM batch_items b WHERE b.batch_id = ?", (batch_id,)
            ).fetchall()
        }
        for identifier in fallback_ids:
            candidate = self.sentences.get(identifier)
            if not candidate:
                continue
            if candidate.get("split") != split or candidate.get("book") != group:
                continue
            if identifier in used:
                continue
            record = self.record(identifier)
            if record and record["status"] in ("confirmed", "know_all", "skipped"):
                continue
            return candidate
        return None

    def _touch_item_seen(self, batch_id: str, sentence_id: str):
        self.connection.execute(
            "UPDATE batch_items SET first_seen_at = ? WHERE batch_id = ? AND sentence_id = ? "
            "AND first_seen_at IS NULL",
            (int(time.time() * 1000), batch_id, sentence_id),
        )

    def _elapsed_for(self, batch_id: str, sentence_id: str, existing) -> int | None:
        if existing and existing.get("elapsed_ms") is not None and existing.get("status") in ("confirmed", "know_all"):
            return existing["elapsed_ms"]
        row = self.connection.execute(
            "SELECT first_seen_at FROM batch_items WHERE batch_id = ? AND sentence_id = ?",
            (batch_id, sentence_id),
        ).fetchone()
        if not row or row["first_seen_at"] is None:
            return None
        return max(0, int(time.time() * 1000) - int(row["first_seen_at"]))

    def _validate_words(self, sentence: dict, selected_word_ids) -> list[str]:
        if not isinstance(selected_word_ids, list):
            raise AnnotatorError(400, "invalid_words", "selected_word_ids must be a list")
        if len(selected_word_ids) > MAX_WORDS:
            raise AnnotatorError(400, "invalid_words", "Too many selected words")
        allowed = {word.get("id") for word in sentence.get("words") or []}
        seen = set()
        result = []
        for identifier in selected_word_ids:
            if not isinstance(identifier, str) or identifier not in allowed:
                raise AnnotatorError(400, "invalid_word_id", "Word ID does not belong to this sentence")
            if identifier in seen:
                raise AnnotatorError(400, "duplicate_word_id", "Duplicate word ID")
            seen.add(identifier)
            result.append(identifier)
        return result

    def _state_payload(self, split: str, batch_id: str, sentence_id: str | None = None) -> dict:
        self._ensure_batch_items(split, batch_id)
        items = self.batch_items(batch_id)
        selected_item = None
        if sentence_id:
            for item in items:
                if item["sentence_id"] == sentence_id:
                    selected_item = item
                    break
            if not selected_item:
                raise AnnotatorError(404, "not_in_batch", "Sentence is not in this batch")
        else:
            for item in items:
                if item["status"] in ("pending", "draft"):
                    selected_item = item
                    break
            if not selected_item and items:
                selected_item = items[-1]
        if not selected_item:
            raise AnnotatorError(404, "empty_batch", "Batch has no items")
        self._touch_item_seen(batch_id, selected_item["sentence_id"])
        self.connection.commit()
        sentence = self.sentence(selected_item["sentence_id"])
        record = self.record(sentence["id"])
        selected_ids = record["selected_word_ids"] if record else []
        if record and record["status"] == "skipped":
            selected_ids = []
        batch = self._batch_definition(split, batch_id)
        target = len(batch.get("sentence_ids") or [])
        answered = self._batch_answered(batch_id)
        skipped = self._batch_skipped(batch_id)
        current_index = next(
            (index for index, item in enumerate(items) if item["sentence_id"] == sentence["id"]), 0
        )
        payload = {
            "ok": True,
            "split": split,
            "batch": {
                "id": batch_id,
                "target": target,
                "answered": answered,
                "skipped": skipped,
                "complete": answered >= target,
                "items": items,
                "current_index": current_index,
            },
            "item": {
                "id": sentence["id"],
                "text": sentence["text"],
                "words": [
                    {
                        "id": word["id"],
                        "text": word["surface"],
                        "start": word["start"],
                        "end": word["end"],
                    }
                    for word in sentence.get("words") or []
                ],
                "status": record["status"] if record else "pending",
                "revision": record["revision"] if record else 0,
                "sentence_version": sentence_version(sentence),
                "selected_word_ids": selected_ids,
                "book": sentence.get("book"),
                "genre": sentence.get("genre"),
            },
        }
        return payload

    def get_state(self, split: str = "train", batch_id: str | None = None,
                  sentence_id: str | None = None) -> dict:
        with self.lock:
            chosen = self.current_batch(split, batch_id)
            return self._state_payload(split, chosen, sentence_id)

    def save_record(self, *, sentence_id: str, sentence_version_value: str,
                    expected_revision: int, selected_word_ids, status: str,
                    split: str = "train", batch_id: str | None = None) -> dict:
        if status not in ("draft", "confirmed", "know_all", "skipped"):
            raise AnnotatorError(400, "invalid_status", "Unknown annotation status")
        sentence = self.sentence(sentence_id)
        if split and sentence.get("split") != split:
            raise AnnotatorError(409, "split_mismatch", "Sentence belongs to another split")
        if sentence_version_value != sentence_version(sentence):
            raise AnnotatorError(409, "sentence_version", "Sentence version is stale; reload")
        words = self._validate_words(sentence, selected_word_ids)
        if status == "know_all" and words:
            raise AnnotatorError(400, "invalid_words", "Know-all cannot select unknown words")
        if status == "skipped" and words:
            raise AnnotatorError(400, "invalid_words", "Skipped cannot select unknown words")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool) or expected_revision < 0:
            raise AnnotatorError(400, "invalid_revision", "expected_revision must be a non-negative integer")
        with self.lock:
            try:
                chosen_batch = batch_id
                if not chosen_batch:
                    chosen_batch = self.current_batch(split)
                self._ensure_batch_items(split, chosen_batch)
                item = self.connection.execute(
                    "SELECT * FROM batch_items WHERE batch_id = ? AND sentence_id = ?",
                    (chosen_batch, sentence_id),
                ).fetchone()
                if not item:
                    raise AnnotatorError(409, "not_in_batch", "Sentence is not in the given batch")
                existing = self.record(sentence_id)
                current_revision = existing["revision"] if existing else 0
                if expected_revision != current_revision:
                    raise AnnotatorError(409, "revision_conflict", "Record changed in another tab; reload")
                revision = current_revision + 1
                now = int(time.time())
                self._touch_item_seen(chosen_batch, sentence_id)
                elapsed = None
                if status in ("confirmed", "know_all"):
                    elapsed = self._elapsed_for(chosen_batch, sentence_id, existing)
                self.connection.execute(
                    """
                    INSERT INTO records(
                        sentence_id, session_id, revision, status, selected_word_ids,
                        sentence_version, selection_checksum, elapsed_ms, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(sentence_id) DO UPDATE SET
                        session_id = excluded.session_id,
                        revision = excluded.revision,
                        status = excluded.status,
                        selected_word_ids = excluded.selected_word_ids,
                        sentence_version = excluded.sentence_version,
                        selection_checksum = excluded.selection_checksum,
                        elapsed_ms = excluded.elapsed_ms,
                        updated_at = excluded.updated_at
                    """,
                    (
                        sentence_id, self.session_token, revision, status,
                        json.dumps(words, ensure_ascii=False), sentence_version_value,
                        self.checksum, elapsed, now, now,
                    ),
                )
                replacement = None
                if status == "skipped":
                    existing_skip = self.connection.execute(
                        "SELECT sentence_id FROM skips WHERE sentence_id = ?", (sentence_id,)
                    ).fetchone()
                    if not existing_skip:
                        fallback = self._next_fallback(split, sentence, chosen_batch)
                        if fallback:
                            max_seq = self.connection.execute(
                                "SELECT COALESCE(MAX(seq), 0) FROM batch_items WHERE batch_id = ?",
                                (chosen_batch,),
                            ).fetchone()[0]
                            self.connection.execute(
                                "INSERT INTO batch_items(batch_id, seq, sentence_id, kind, replaces_sentence_id) "
                                "VALUES (?, ?, ?, 'fallback', ?)",
                                (chosen_batch, max_seq + 1, fallback["id"], sentence_id),
                            )
                            replacement = fallback["id"]
                        self.connection.execute(
                            "INSERT INTO skips(sentence_id, batch_id, replaced_by, skipped_at) VALUES (?, ?, ?, ?)",
                            (sentence_id, chosen_batch, replacement, now),
                        )
                self.connection.commit()
            except sqlite3.Error as exc:
                self.connection.rollback()
                raise AnnotatorError(500, "write_failed", f"Could not save annotation: {exc}") from exc
            return self._state_payload(split, chosen_batch)

    def stats(self, split: str = "train", batch_ids: list[str] | None = None) -> dict:
        with self.lock:
            return self._stats(split, batch_ids)

    def _stats(self, split: str = "train", batch_ids: list[str] | None = None) -> dict:
        # Sentence metadata is in the locked selection file; join in Python to
        # avoid storing book text in SQLite.
        allowed_ids = None
        if batch_ids:
            allowed_ids = {
                row["sentence_id"]
                for row in self.connection.execute(
                    "SELECT DISTINCT sentence_id FROM batch_items WHERE batch_id IN ({})".format(
                        ",".join("?" for _ in batch_ids)
                    ),
                    tuple(batch_ids),
                ).fetchall()
            }
        records = [
            dict(row) for row in self.connection.execute(
                "SELECT * FROM records WHERE status IN ('confirmed','know_all')"
            ).fetchall()
        ]
        skipped_rows = [
            dict(row) for row in self.connection.execute(
                "SELECT * FROM records WHERE status = 'skipped'"
            ).fetchall()
        ]
        selected_records = []
        for record in records:
            sentence = self.sentences.get(record["sentence_id"])
            if not sentence or sentence.get("split") != split:
                continue
            if allowed_ids is not None and record["sentence_id"] not in allowed_ids:
                continue
            record["selected_word_ids"] = json.loads(record["selected_word_ids"])
            selected_records.append((record, sentence))
        skipped = [
            row for row in skipped_rows
            if self.sentences.get(row["sentence_id"], {}).get("split") == split
            and (allowed_ids is None or row["sentence_id"] in allowed_ids)
        ]
        label_lookup = LabelLookup()
        try:
            return self._stats_with_lookup(
                split, batch_ids, selected_records, skipped, label_lookup
            )
        finally:
            label_lookup.close()

    def _stats_with_lookup(self, split, batch_ids, selected_records, skipped, label_lookup):
        distinct_words = set()
        unknown_occurrences = []
        unknown_keys = set()
        total_occurrences = 0
        total_duration = 0
        durations = []
        for record, sentence in selected_records:
            selected = set(record["selected_word_ids"])
            for word in sentence.get("words") or []:
                key = word["key"]
                distinct_words.add(key)
                total_occurrences += 1
                if word["id"] in selected:
                    unknown_occurrences.append((sentence, word, key))
                    unknown_keys.add(key)
            if record.get("elapsed_ms") is not None:
                durations.append(record["elapsed_ms"])
                total_duration += record["elapsed_ms"]
        hintable_keys = set()
        hintable_occurrences = 0
        for sentence, word, key in unknown_occurrences:
            if label_lookup.hintable(key):
                hintable_keys.add(key)
                hintable_occurrences += 1
        durations_sorted = sorted(durations)
        median = None
        if durations_sorted:
            middle = len(durations_sorted) // 2
            if len(durations_sorted) % 2:
                median = durations_sorted[middle]
            else:
                median = (durations_sorted[middle - 1] + durations_sorted[middle]) / 2
        return {
            "schema": SCHEMA_VERSION,
            "split": split,
            "batches": batch_ids or None,
            "sentences_confirmed": len(selected_records),
            "sentences_know_all": sum(1 for record, _ in selected_records if record["status"] == "know_all"),
            "sentences_skipped": len(skipped),
            "time_ms_total": total_duration,
            "time_ms_mean": (total_duration / len(durations)) if durations else None,
            "time_ms_median": median,
            "distinct_words": len(distinct_words),
            "total_word_occurrences": total_occurrences,
            "known_occurrences": total_occurrences - len(unknown_occurrences),
            "unknown_occurrences": len(unknown_occurrences),
            "unknown_distinct_words": len(unknown_keys),
            "unknown_hintable_occurrences": hintable_occurrences,
            "unknown_hintable_distinct_words": len(hintable_keys),
            "positive_labels": len(unknown_occurrences) > 0,
            "both_classes": len(unknown_occurrences) > 0 and total_occurrences > len(unknown_occurrences),
            "ready_for_full_dictionary_score": len(unknown_occurrences) > 0 and total_occurrences > len(unknown_occurrences),
            "note": "Hintability uses the installed labels and bundled glossary at Advanced settings; it is not model accuracy.",
        }


class LabelLookup:
    """Read-only lookup mirroring the Advanced bundled-gloss eligibility check."""

    def __init__(self, labels_path: Path = LABELS_DB, hints_path: Path = HINTS_DB):
        self.labels = connect_read_only(labels_path)
        self.hints = connect_read_only(hints_path)
        self.cache = {}

    def close(self):
        self.labels.close()
        self.hints.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def _glossary(self, key: str):
        if not key:
            return None
        row = self.hints.execute(
            "SELECT short_def FROM entries WHERE word = ? COLLATE NOCASE LIMIT 1", (key,)
        ).fetchone()
        if not row:
            return None
        text = row[0]
        if not isinstance(text, str) or not text.strip():
            return None
        if len(text.encode("utf-8")) > 160 or text.endswith("...") or text.endswith("…"):
            return None
        return text

    def hintable(self, surface: str, min_band: int = 5, include_specialist: bool = True) -> bool:
        key = word_key(surface)
        if not key:
            return False
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        row = self.labels.execute(
            """
            SELECT word, band, specialist FROM entries WHERE word = ? COLLATE NOCASE
            UNION ALL
            SELECT e.word, f.band, e.specialist
            FROM forms f JOIN entries e ON e.word = f.word
            WHERE f.surface = ? COLLATE NOCASE
            LIMIT 1
            """,
            (key, key),
        ).fetchone()
        ok = False
        if row:
            canonical, band, specialist = row[0], row[1], row[2]
            if isinstance(band, (int, float)) and band >= min_band and band == int(band):
                if include_specialist or not specialist:
                    if self._glossary(surface) or self._glossary(key):
                        ok = True
                    elif canonical and str(canonical).lower() != key:
                        ok = bool(self._glossary(str(canonical)))
        self.cache[key] = ok
        return ok


class AnnotationHandler(BaseHTTPRequestHandler):
    server_version = "LexiReadAnnotate/1"
    protocol_version = "HTTP/1.0"
    store: AnnotationStore
    origin: str
    initial_split: str = "train"

    def log_message(self, format, *args):
        # Keep console quiet during normal annotation.
        if os.environ.get("LEXIREAD_ANNOTATE_VERBOSE") == "1":
            super().log_message(format, *args)

    def _send(self, status: int, body: bytes, content_type: str, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'none'; base-uri 'none'; form-action 'none'",
        )
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # A closed local tab can abort delivery after the handler may
            # already have committed state. The store result is authoritative;
            # the client must reload rather than assume the write failed.
            pass

    def _json(self, status: int, payload: dict):
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _check_host(self):
        host = (self.headers.get("Host") or "").strip()
        expected_host = f"127.0.0.1:{self.server.server_port}"
        if host not in (expected_host, f"localhost:{self.server.server_port}"):
            raise AnnotatorError(403, "bad_host", "Requests must use the local 127.0.0.1 address")
        return host

    def _check_session(self):
        token = self.headers.get("X-Session-Token") or ""
        if not token or not secrets.compare_digest(token, self.store.session_token):
            raise AnnotatorError(403, "bad_session", "Missing or invalid session token")

    def _check_origin(self):
        origin = self.headers.get("Origin")
        if origin != self.origin:
            raise AnnotatorError(403, "bad_origin", "Request origin is not the local annotation page")

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError as exc:
            raise AnnotatorError(400, "bad_length", "Invalid Content-Length") from exc
        if length < 0 or length > MAX_BODY:
            raise AnnotatorError(413, "too_large", "Request body is too large")
        data = self.rfile.read(length) if length else b""
        self._body_drained = True
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            raise AnnotatorError(415, "bad_content_type", "Use application/json")
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AnnotatorError(400, "bad_json", "Malformed JSON body") from exc
        if not isinstance(payload, dict):
            raise AnnotatorError(400, "bad_json", "JSON body must be an object")
        return payload

    def _drain_body(self):
        if getattr(self, "_body_drained", False):
            return
        self._body_drained = True
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return
        if 0 < length <= MAX_BODY:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def _handle(self, callback, drain_body=False):
        try:
            callback()
        except AnnotatorError as exc:
            if drain_body:
                self._drain_body()
            self._json(exc.status, {"ok": False, "error": exc.code, "message": exc.message})
        except Exception as exc:  # pragma: no cover - defensive server boundary
            if drain_body:
                self._drain_body()
            self._json(500, {"ok": False, "error": "server_error", "message": str(exc)})

    def do_GET(self):
        def handle():
            self._check_host()
            parsed = urlparse(self.path)
            if parsed.path == "/":
                html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
                html = html.replace("{{SESSION_TOKEN}}", self.store.session_token)
                html = html.replace("{{INITIAL_SPLIT}}", self.initial_split)
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", {
                    "Set-Cookie": f"lexiread_session={self.store.session_token}; HttpOnly; SameSite=Strict; Path=/",
                })
                return
            if parsed.path == "/app.js":
                self._send(200, (WEB_DIR / "app.js").read_bytes(), "application/javascript; charset=utf-8")
                return
            if parsed.path == "/style.css":
                self._send(200, (WEB_DIR / "style.css").read_bytes(), "text/css; charset=utf-8")
                return
            if parsed.path == "/api/state":
                self._check_session()
                query = parse_qs(parsed.query)
                split = (query.get("split") or ["train"])[0]
                batch_id = (query.get("batch") or [None])[0]
                sentence_id = (query.get("sentence") or [None])[0]
                self._json(200, self.store.get_state(split, batch_id, sentence_id))
                return
            raise AnnotatorError(404, "not_found", "Unknown local path")
        self._handle(handle)

    def do_POST(self):
        self._body_drained = False

        def handle():
            self._check_host()
            self._check_origin()
            self._check_session()
            parsed = urlparse(self.path)
            payload = self._read_json()
            if parsed.path == "/api/draft":
                result = self.store.save_record(
                    sentence_id=payload.get("sentence_id"),
                    sentence_version_value=payload.get("sentence_version"),
                    expected_revision=payload.get("expected_revision"),
                    selected_word_ids=payload.get("selected_word_ids"),
                    status="draft",
                    split=payload.get("split") or "train",
                    batch_id=payload.get("batch_id"),
                )
                self._json(200, result)
                return
            if parsed.path == "/api/confirm":
                mode = payload.get("mode")
                if mode == "selected":
                    status = "confirmed"
                elif mode == "know_all":
                    status = "know_all"
                elif mode == "skip":
                    status = "skipped"
                else:
                    raise AnnotatorError(400, "invalid_mode", "Unknown confirmation mode")
                selected = payload.get("selected_word_ids")
                if mode in ("know_all", "skip"):
                    selected = []
                result = self.store.save_record(
                    sentence_id=payload.get("sentence_id"),
                    sentence_version_value=payload.get("sentence_version"),
                    expected_revision=payload.get("expected_revision"),
                    selected_word_ids=selected,
                    status=status,
                    split=payload.get("split") or "train",
                    batch_id=payload.get("batch_id"),
                )
                self._json(200, result)
                return
            raise AnnotatorError(404, "not_found", "Unknown local path")
        self._handle(handle, drain_body=True)


class LocalServer(HTTPServer):
    allow_reuse_address = True


def make_server(store: AnnotationStore, port: int = 0, split: str = "train") -> HTTPServer:
    handler = type("BoundAnnotationHandler", (AnnotationHandler,), {
        "store": store,
        "initial_split": split,
    })
    server = LocalServer(("127.0.0.1", port), handler)
    handler.origin = f"http://127.0.0.1:{server.server_port}"
    server.origin = handler.origin
    return server


def serve(args) -> None:
    selection = read_json(args.selection)
    store = AnnotationStore(args.db, selection)
    # Validate the requested split early.
    store.current_batch(args.split, args.batch)
    server = make_server(store, args.port, split=args.split)
    print(f"Open {server.origin}/ in your browser (Ctrl+C to stop)")
    print(f"Split: {args.split}  Database: {args.db}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()


def stats_command(args) -> None:
    selection = read_json(args.selection)
    store = AnnotationStore(args.db, selection)
    try:
        report = store.stats(args.split, args.batches)
    finally:
        store.close()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    report_path = LOCAL / "reports" / f"annotation_stats_{args.split}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(report_path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=DEFAULT_SELECTION)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--split", default="train", choices=("train", "validation", "test"))
    parser.add_argument("--batch", default=None)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--stats", action="store_true", help="print annotation summary and exit")
    parser.add_argument("--batches", nargs="*", default=None)
    args = parser.parse_args()
    if args.stats:
        stats_command(args)
        return
    serve(args)


if __name__ == "__main__":
    main()
