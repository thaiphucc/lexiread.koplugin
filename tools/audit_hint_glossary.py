#!/usr/bin/env python3
"""Check a bundled glossary or plugin ZIP against a private LDOCE6 extract.

The audit reports aggregate counts. It never writes or prints source text.
"""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


WORD = re.compile(r"[a-z0-9]+")
GLOSSARY_MEMBER = "lexiread.koplugin/lexiread-hints.db"


def tokens(text):
    return tuple(WORD.findall(text.lower()))


@dataclass
class Reference:
    all_definitions: set = field(default_factory=set)
    by_ref: dict = field(default_factory=dict)
    by_word: dict = field(default_factory=lambda: defaultdict(set))


def load_reference(path):
    reference = Reference()
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            keys = [tokens(key) for key in [row["entry_key"], *row["headwords"]]]
            for entry in row["entries"]:
                for sense in entry["senses"]:
                    definition = tokens(sense["gloss"] or "")
                    if definition:
                        reference.all_definitions.add(definition)
                        reference.by_ref["longman:" + sense["source_ref"]] = definition
                        for key in keys:
                            reference.by_word[key].add(definition)
    if not reference.all_definitions:
        raise ValueError("The private source contains no definitions")
    return reference


def find_overlaps(reference, word, definition, source_refs):
    definition = tokens(definition)
    cited = {reference.by_ref[ref] for ref in source_refs if ref in reference.by_ref}
    same_entry = reference.by_word.get(tokens(word), set())
    findings = set()

    if definition in cited:
        findings.add("exact cited sense")
    elif len(definition) >= 4 and definition in same_entry:
        findings.add("exact same headword")
    elif len(definition) >= 6 and definition in reference.all_definitions:
        findings.add("exact elsewhere")

    for candidates in (cited, same_entry):
        if definition in candidates:
            continue
        for candidate in candidates:
            shared = SequenceMatcher(None, definition, candidate, autojunk=False).find_longest_match().size
            if shared < 4:
                continue
            covers_source = shared * 4 >= len(candidate) * 3
            if shared == len(definition) and (shared >= 5 or covers_source):
                findings.add("contiguous excerpt")
            elif shared < len(definition) and shared * 4 >= len(definition) * 3:
                if covers_source or shared >= 6:
                    findings.add("near match")
    return findings


def audit(path, reference):
    counts = defaultdict(Counter)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # SQLite NOCASE is ASCII-only. entry_key preserves the exact lookup key.
        for origin, word, gloss, refs in db.execute(
            "SELECT p.provenance, x.word, x.short_def, p.source_refs "
            "FROM entry_provenance p JOIN entry_exact x ON x.word=p.entry_key "
            "JOIN entries e ON e.word=p.word AND e.short_def=x.short_def "
            "AND e.difficulty=x.difficulty AND e.pos IS x.pos"
        ):
            count = counts[origin]
            count["scanned"] += 1
            found = find_overlaps(reference, word, gloss, json.loads(refs))
            if found:
                count["flagged"] += 1
                count.update(found)

        scanned = sum(count["scanned"] for count in counts.values())
        if not scanned or any(
            db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] != scanned
            for table in ("entries", "entry_exact", "entry_provenance")
        ):
            raise ValueError("Glossary lookup and provenance tables disagree")
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glossary", type=Path, help="SQLite glossary or plugin ZIP")
    parser.add_argument("--longman-entries", type=Path, required=True, help="private entries.jsonl")
    args = parser.parse_args()
    reference = load_reference(args.longman_entries)

    if args.glossary.suffix == ".zip":
        with TemporaryDirectory() as temp, ZipFile(args.glossary) as archive:
            database = Path(temp) / "hints.db"
            database.write_bytes(archive.read(GLOSSARY_MEMBER))
            counts = audit(database, reference)
    else:
        counts = audit(args.glossary, reference)

    print(json.dumps(counts, sort_keys=True))
    return int(any(count["flagged"] for count in counts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
