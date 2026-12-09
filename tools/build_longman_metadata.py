#!/usr/bin/env python3
"""Build a private, label-only Longman editorial index.

This legacy utility no longer feeds automatic hints. LexiRead runtime labels
come from lexiread-word-labels.db, built by tools/build_word_labels.py.
Keep the source MDX and this output outside Git. No definition, example,
audio, image, or entry text is written.

Usage:
    python tools/build_longman_metadata.py \
        --source C:/path/to/LDOCE6.mdx \
        --output .lexiread-local/longman-metadata.db
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sqlite3
from pathlib import Path

from bs4 import BeautifulSoup
from mdict_utils.base.readmdict import MDX

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / ".lexiread-local" / "longman-metadata.db"
EXTRACTOR_VERSION = 1
SOURCE_NAME = "LDOCE6"

STYLE_LABELS = {
    "formal", "informal", "spoken", "written", "literary", "old-fashioned",
    "dated", "archaic", "rare", "slang", "taboo", "offensive", "derogatory",
    "vulgar", "humorous", "ironic", "sarcastic", "poetic", "non-standard",
    "approving", "disapproving", "euphemistic", "trademark", "american",
    "british", "australian", "canadian", "irish", "scottish", "welsh",
    "indian", "south african", "new zealand", "caribbean",
}
TECHNICAL_LABELS = {"technical"}
SUBJECT_LABELS = {
    "law", "medical", "medicine", "biology", "chemistry", "physics",
    "mathematics", "maths", "computing", "computer", "economics", "business",
    "finance", "politics", "military", "sport", "sports", "music", "religion",
    "linguistics", "psychology", "education", "engineering", "agriculture",
    "botany", "zoology", "geology", "astronomy", "nautical", "printing",
    "photography", "art", "architecture", "theatre", "theater", "film",
    "television", "journalism", "grammar", "phonetics", "literature",
    "philosophy", "sociology", "anthropology", "archaeology", "geography",
    "history", "statistics", "geometry", "algebra", "logic", "rhetoric",
    "poetry", "baseball", "cricket", "golf", "tennis", "football", "soccer",
    "basketball", "boxing", "wrestling", "chess", "cards", "cooking",
    "clothing", "furniture", "building", "construction", "tools", "vehicles",
    "railways", "shipping", "navy", "army", "air force",
}
POS = {
    "noun": "noun", "verb": "verb", "adjective": "adjective",
    "adverb": "adverb", "adj": "adjective", "adv": "adverb",
}
SINGLE_WORD = re.compile(r"^[a-z][a-z'\-]*$", re.IGNORECASE)
VOWELS = set("aeiou")


def clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().lower()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def level_count(text: str) -> int | None:
    dots = text.count("●")
    return dots if 1 <= dots <= 3 else None


def owned(node, css: str):
    for element in node.select(css):
        if element.find_parent(class_="entry") is node:
            yield element


def parse_entry(key: str, html: str, words: dict) -> None:
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.select(".entry"):
        if node.find_parent(class_="entry") is not None:
            continue
        head = node.select_one(".entryhead .hwd")
        word = clean(head.get_text(" ", strip=True)) if head else ""
        if not word or not SINGLE_WORD.fullmatch(word) or word[:1].isupper():
            continue
        record = words.setdefault(word, {
            "levels": {}, "communication": [], "awl": False,
            "labels": set(), "technical": False, "subject": False,
            "domain_entries": [], "positions": set(), "entry_keys": set(),
            "entry_count": 0, "forms": set(),
        })
        pos_node = node.select_one(".entryhead .pos")
        pos = POS.get(clean(pos_node.get_text(" ", strip=True)) if pos_node else "")
        if pos:
            record["positions"].add(pos)
        for freq in owned(node, ".freq"):
            for letter, level in re.findall(r"([WS])([123])",
                                            freq.get_text(" ", strip=True).upper()):
                record["levels"].setdefault(letter.lower(), []).append(int(level))
        for level in owned(node, ".level"):
            value = level_count(level.get_text(" ", strip=True))
            if value:
                record["communication"].append(value)
        for ac in owned(node, ".ac"):
            title = clean(ac.get("title") or ac.get_text(" ", strip=True))
            if "academic word list" in title or title == "awl":
                record["awl"] = True

        technical = False
        subject = False
        for reg in owned(node, ".registerlab"):
            label = clean(reg.get_text(" ", strip=True))
            if not label:
                continue
            record["labels"].add(label)
            if label in TECHNICAL_LABELS:
                technical = True
            elif label in SUBJECT_LABELS:
                subject = True
        record["technical"] = record["technical"] or technical
        record["subject"] = record["subject"] or subject
        record["domain_entries"].append(technical or subject)
        record["entry_keys"].add(key)
        record["entry_count"] += 1
        if SINGLE_WORD.fullmatch(key):
            record["forms"].add(clean(key))
        record["forms"].add(word)


def inflections(word: str, positions: set[str]) -> set[str]:
    forms = set()
    if "-" in word or "'" in word or len(word) < 3:
        return forms

    def plural() -> str:
        if word.endswith(("s", "x", "z", "ch", "sh")):
            return word + "es"
        if word.endswith("y") and word[-2] not in VOWELS:
            return word[:-1] + "ies"
        return word + "s"

    if "noun" in positions or "verb" in positions:
        forms.add(plural())
    if "verb" in positions:
        if word.endswith("e"):
            forms.add(word + "d")
            forms.add(word[:-1] + "ing")
        elif word.endswith("y") and word[-2] not in VOWELS:
            forms.add(word[:-1] + "ied")
            forms.add(word + "ing")
        else:
            forms.add(word + "ed")
            forms.add(word + "ing")
    if "adjective" in positions:
        if word.endswith("y") and word[-2] not in VOWELS:
            forms.add(word[:-1] + "ier")
            forms.add(word[:-1] + "iest")
        elif word.endswith("e"):
            forms.add(word + "r")
            forms.add(word + "st")
        else:
            forms.add(word + "er")
            forms.add(word + "est")
    return forms


def build(source: Path, output: Path) -> dict:
    if not source.is_file():
        raise SystemExit(f"Longman source is missing: {source}")
    source_hash = sha256(source)
    md = MDX(str(source))
    words: dict[str, dict] = {}
    for key_bytes, html_bytes in md.items():
        key = key_bytes.decode("utf-8", "replace")
        if key.startswith("@"):
            continue
        parse_entry(key, html_bytes.decode("utf-8", "replace"), words)

    entries = []
    forms = set()
    for word, record in sorted(words.items()):
        w_levels = sorted(record["levels"].get("w", []))
        s_levels = sorted(record["levels"].get("s", []))
        communication = max(record["communication"] or [0])
        domain_all = bool(record["domain_entries"]) and all(record["domain_entries"])
        labels = sorted(record["labels"])
        style = 0
        if "formal" in labels and "informal" not in labels:
            style = 1
        elif "informal" in labels and "formal" not in labels:
            style = -1
        positions = sorted(record["positions"])
        entries.append((
            word,
            w_levels[0] if w_levels else None,
            s_levels[0] if s_levels else None,
            communication if communication else None,
            1 if record["awl"] else 0,
            1 if record["technical"] else 0,
            1 if record["subject"] else 0,
            1 if domain_all else 0,
            style,
            len(word),
            ",".join(positions),
            ",".join(labels),
            ",".join(sorted(record["entry_keys"]))[:4096],
            record["entry_count"],
        ))
        forms.add((word, word))
        for surface in record["forms"]:
            if SINGLE_WORD.fullmatch(surface):
                forms.add((surface, word))
        for surface in inflections(word, set(positions)):
            if SINGLE_WORD.fullmatch(surface):
                forms.add((surface, word))

    exact_words = {row[0] for row in entries}
    forms = {(clean(surface), clean(word)) for surface, word in forms
             if clean(surface) == clean(word) or clean(surface) not in exact_words}

    if output.exists():
        output.unlink()
    conn = sqlite3.connect(output)
    conn.executescript("""
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        CREATE TABLE meta(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE entries(
            word TEXT PRIMARY KEY COLLATE NOCASE,
            w_level INTEGER,
            s_level INTEGER,
            communication INTEGER,
            awl INTEGER NOT NULL DEFAULT 0,
            technical INTEGER NOT NULL DEFAULT 0,
            subject INTEGER NOT NULL DEFAULT 0,
            domain_all INTEGER NOT NULL DEFAULT 0,
            style INTEGER NOT NULL DEFAULT 0,
            length INTEGER NOT NULL,
            pos TEXT NOT NULL DEFAULT '',
            labels TEXT NOT NULL DEFAULT '',
            entry_keys TEXT NOT NULL DEFAULT '',
            entry_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE forms(
            surface TEXT NOT NULL COLLATE NOCASE,
            word TEXT NOT NULL COLLATE NOCASE,
            PRIMARY KEY(surface, word)
        );
        CREATE INDEX forms_surface ON forms(surface);
    """)
    conn.executemany(
        "INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", entries)
    conn.executemany("INSERT INTO forms VALUES (?,?)", sorted(forms))
    meta = {
        "source": SOURCE_NAME,
        "source_sha256": source_hash,
        "source_bytes": str(source.stat().st_size),
        "extractor_version": str(EXTRACTOR_VERSION),
        "labels_only": "1",
        "definitions": "none",
        "entries": str(len(entries)),
        "forms": str(len(forms)),
    }
    conn.executemany("INSERT INTO meta VALUES (?,?)", sorted(meta.items()))
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    return {**meta, "output": str(output), "output_bytes": str(output.stat().st_size)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = build(args.source, args.output)
    for key in ("source", "source_sha256", "entries", "forms", "output", "output_bytes"):
        print(f"{key}={result[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
