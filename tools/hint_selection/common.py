"""Shared read-only database, tokenization, and privacy helpers."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path

from tools.fetch_test_books import BOOKS

SCHEMA_VERSION = 1
SEED = 20261215

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "lexiread.koplugin"
LABELS_DB = PLUGIN / "lexiread-word-labels.db"
HINTS_DB = PLUGIN / "lexiread-hints.db"
LOCAL = ROOT / ".lexiread-local" / "word-hint"

# Public-domain Project Gutenberg test books. The genre is an editorial
# grouping for stratified sampling, not a claim about every passage.
BOOK_META = {
    "alice": {
        "file": "alice.epub",
        "author": "Lewis Carroll",
        "title": "Alice's Adventures in Wonderland",
        "genre": "fiction",
        "split": "train",
    },
    "sherlock": {
        "file": "sherlock.epub",
        "author": "Arthur Conan Doyle",
        "title": "The Adventures of Sherlock Holmes",
        "genre": "fiction",
        "split": "train",
    },
    "emma": {
        "file": "emma.epub",
        "author": "Jane Austen",
        "title": "Emma",
        "genre": "fiction",
        "split": "validation",
    },
    "philosophy": {
        "file": "philosophy.epub",
        "author": "Bertrand Russell",
        "title": "The Problems of Philosophy",
        "genre": "nonfiction",
        "split": "train",
    },
    "origin": {
        "file": "origin.epub",
        "author": "Charles Darwin",
        "title": "On the Origin of Species",
        "genre": "nonfiction",
        "split": "validation",
    },
    "beyond_good_evil": {
        "file": "beyond_good_evil.epub",
        "author": "Friedrich Nietzsche",
        "title": "Beyond Good and Evil",
        "genre": "nonfiction",
        "split": "test",
    },
    "moby_dick": {
        "file": "moby_dick.epub",
        "author": "Herman Melville",
        "title": "Moby Dick",
        "genre": "fiction",
        "split": "test",
    },
}

SPLIT_QUOTAS = {"train": 300, "validation": 100, "test": 100}
SPLIT_BOOKS = {
    split: tuple(name for name, meta in BOOK_META.items() if meta["split"] == split)
    for split in SPLIT_QUOTAS
}

# Keys whose capitalization can change the concept. Keep in sync with
# lexiread.koplugin/lexiread/words.lua.
CASE_HINTS = {
    "ABA", "AID", "ERA", "March", "May", "Nice", "Polish", "RIP", "US",
}

WORD_RE = re.compile(r"[^\W_]+(?:[’'\-][^\W_]+)*", re.UNICODE)

ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "no", "vol", "vols",
    "p", "pp", "ed", "eds", "ch", "chap", "fig", "figs", "e.g", "i.e", "etc",
    "vs", "cf", "al", "inc", "co", "ltd", "gen", "col", "capt", "lieut", "rev",
    "hon", "pres", "gov", "sen", "rep", "mt", "ft", "h.m", "a.m", "p.m",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def connect_read_only(path: Path) -> sqlite3.Connection:
    resolved = path.resolve()
    connection = sqlite3.connect(f"file:{resolved.as_posix()}?mode=ro", uri=True)
    connection.execute("PRAGMA query_only = ON;")
    return connection


def book_sha256(name: str) -> str:
    meta = BOOK_META[name]
    expected = BOOKS[meta["file"]]["sha256"]
    path = ROOT / ".lexiread-local" / "books" / meta["file"]
    if not path.is_file():
        raise FileNotFoundError(f"Missing {path}; run python tools/fetch_test_books.py")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {path}: {actual}")
    return actual


def clean_text(text: str) -> str:
    if not isinstance(text, str) or "\x00" in text:
        return ""
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ")).strip()


def word_key(text: str) -> str:
    """Mirror Words.key for annotation/evaluation identity checks."""
    clean = clean_text(text).replace("’", "'")
    if len(clean.encode("utf-8")) > 512:
        return ""
    if clean in CASE_HINTS:
        return clean
    return "".join(chr(ord(ch) + 32) if "A" <= ch <= "Z" else ch for ch in clean)


def tokenize_words(text: str):
    """Return (start, end, surface) for orthographic word occurrences.

    Internal apostrophes (straight or curly) and hyphens are kept inside one
    word. ``don’t`` therefore remains a single occurrence; repeated words
    stay separate entries with distinct offsets.
    """
    return [(match.start(), match.end(), match.group(0)) for match in WORD_RE.finditer(text)]


def _is_abbreviation(text: str, period_index: int) -> bool:
    start = period_index
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] in ".'"):
        start -= 1
    token = text[start:period_index].strip("'\"“‘(").lower()
    if not token:
        return False
    if token in ABBREVIATIONS:
        return True
    if len(token) == 1 and token.isalpha():
        return True
    if token.endswith(".") and token[:-1] in ABBREVIATIONS:
        return True
    # Initials such as "J. R. R." or abbreviated place names.
    parts = token.split(".")
    if len(parts) > 1 and all(len(part) == 1 and part.isalpha() for part in parts if part):
        return True
    return False


def split_sentence_spans(text: str):
    """Deterministically split prose into sentence character spans."""
    spans = []
    start = 0
    length = len(text)
    i = 0
    while i < length:
        if text[i] not in ".!?":
            i += 1
            continue
        j = i + 1
        while j < length and text[j] in ".!?":
            j += 1
        k = j
        while k < length and text[k] in "\"'”’)]":
            k += 1
        if k < length and not text[k].isspace():
            i = j
            continue
        if text[i] == "." and j == i + 1 and _is_abbreviation(text, i):
            i = j
            continue
        if text[i] == "." and i > 0 and text[i - 1].isdigit() and j < length and text[j].isdigit():
            i = j
            continue
        next_index = k
        while next_index < length and text[next_index].isspace():
            next_index += 1
        if next_index < length and text[next_index].islower():
            i = j
            continue
        spans.append((start, k))
        start = next_index
        i = next_index
    if start < length:
        spans.append((start, length))
    cleaned = []
    for begin, end in spans:
        while begin < end and text[begin].isspace():
            begin += 1
        while end > begin and text[end - 1].isspace():
            end -= 1
        if begin < end:
            cleaned.append((begin, end))
    return cleaned


def sentence_is_candidate(text: str, min_chars: int = 24, max_chars: int = 500, min_words: int = 3) -> bool:
    stripped = text.strip()
    if not (min_chars <= len(stripped) <= max_chars):
        return False
    if len(tokenize_words(stripped)) < min_words:
        return False
    if stripped[-1] not in ".?!\"'”’)]":
        return False
    return True


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def is_finite_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def finite_or_none(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None
