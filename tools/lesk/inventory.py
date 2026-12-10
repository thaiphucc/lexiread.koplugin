#!/usr/bin/env python3
"""Development-only inventory; no book text or gold labels enter runtime data."""
import argparse
import collections
import gzip
import hashlib
import html
import json
import re
import sqlite3
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

WORDNET_URL = "https://en-word.net/static/english-wordnet-2025.xml.gz"
WORDNET_RELEASE = "https://github.com/globalwordnet/english-wordnet/releases/tag/2025-edition"
WORDNET_LICENSE = "https://raw.githubusercontent.com/globalwordnet/english-wordnet/2025-edition/LICENSE.md"
WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def book_counts(path):
    counts = collections.Counter()
    chapters = collections.defaultdict(set)
    with ZipFile(path) as archive:
        container = ET.fromstring(archive.read("META-INF/container.xml"))
        opf_path = container.find(".//{*}rootfile").attrib["full-path"]
        opf = ET.fromstring(archive.read(opf_path))
        base = PurePosixPath(opf_path).parent
        manifest = {item.attrib["id"]: item.attrib for item in opf.findall(".//{*}manifest/{*}item")}
        for position, ref in enumerate(opf.findall(".//{*}spine/{*}itemref"), 1):
            item = manifest[ref.attrib["idref"]]
            if item.get("media-type") != "application/xhtml+xml":
                continue
            chapter = str(base / item["href"])
            source = archive.read(chapter).decode("utf-8")
            text = html.unescape(re.sub(r"<[^>]+>", " ", source))
            for match in WORD_RE.finditer(text):
                key = match.group(0).lower().replace("’", "'")
                counts[key] += 1
                chapters[key].add(position)
    return counts, chapters


def wordnet_senses(path, wanted):
    entries = collections.defaultdict(list)
    with gzip.open(path, "rb") as source:
        for event, element in ET.iterparse(source, events=("end",)):
            if event != "end" or element.tag != "LexicalEntry":
                continue
            lemma = element.find("Lemma")
            if lemma is None:
                element.clear()
                continue
            key = lemma.attrib["writtenForm"].lower().replace("’", "'")
            if key in wanted:
                pos = lemma.attrib.get("partOfSpeech", "")
                for sense in element.findall("Sense"):
                    synset = sense.attrib.get("synset", "")
                    entries[(key, synset)].append((sense.attrib.get("id", synset), pos))
            element.clear()
    definitions = {}
    examples = collections.defaultdict(list)
    with gzip.open(path, "rb") as source:
        for event, element in ET.iterparse(source, events=("end",)):
            if event != "end" or element.tag != "Synset":
                continue
            definition = element.find("Definition")
            if definition is not None:
                identifier = element.attrib["id"]
                definitions[identifier] = definition.text or ""
                examples[identifier] = [(node.text or "") for node in element.findall("Example")]
            element.clear()
    result = collections.defaultdict(list)
    for (key, synset), senses in entries.items():
        if synset in definitions:
            result[key].append({
                "id": senses[0][0], "pos": senses[0][1], "synset": synset,
                "definition": definitions[synset], "examples": examples[synset],
            })
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--book", action="append", required=True, help="name=EPUB")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    source_dir = args.out / "source"
    source_dir.mkdir(exist_ok=True)
    wordnet_path = source_dir / "english-wordnet-2025.xml.gz"
    if not wordnet_path.exists():
        with urllib.request.urlopen(WORDNET_URL, timeout=60) as response, wordnet_path.open("wb") as target:
            while block := response.read(1024 * 1024):
                target.write(block)

    labels = sqlite3.connect(args.repo / "lexiread.koplugin/lexiread-word-labels.db")
    glosses = sqlite3.connect(args.repo / "lexiread.koplugin/lexiread-hints.db")
    books = {}
    forms = {}
    wanted = set()
    for spec in args.book:
        name, raw_path = spec.split("=", 1)
        path = Path(raw_path)
        counts, chapters = book_counts(path)
        records = {}
        for surface, count in counts.items():
            row = labels.execute(
                "SELECT e.word,e.band,e.specialist FROM entries e WHERE e.word=?1 COLLATE NOCASE "
                "UNION ALL SELECT e.word,e.band,e.specialist FROM forms f JOIN entries e ON e.word=f.word "
                "WHERE f.surface=?1 COLLATE NOCASE LIMIT 1", (surface,)).fetchone()
            if not row or row[1] < 5:
                continue
            gloss = glosses.execute(
                "SELECT short_def FROM entries WHERE word IN (?1,?2) COLLATE NOCASE "
                "ORDER BY CASE WHEN word=?1 COLLATE NOCASE THEN 0 ELSE 1 END LIMIT 1",
                (surface, row[0])).fetchone()
            if not gloss:
                continue
            records[surface] = {
                "canonical": row[0].lower(), "band": row[1], "specialist": row[2],
                "count": count, "chapters": sorted(chapters[surface]), "baseline_gloss": gloss[0],
            }
            forms[surface] = row[0].lower()
            wanted.update((surface, row[0].lower()))
        books[name] = {"path": str(path), "sha256": sha256(path), "occurrences": records}

    senses = wordnet_senses(wordnet_path, wanted)
    inventory = []
    for book, record in books.items():
        for surface, occurrence in record["occurrences"].items():
            candidates = senses.get(occurrence["canonical"], senses.get(surface, []))
            if len(candidates) < 2:
                continue
            inventory.append({
                "book": book, "surface": surface, **occurrence,
                "sense_count": len(candidates), "senses": candidates,
            })
    inventory.sort(key=lambda row: (-row["count"], row["canonical"], row["book"], row["surface"]))
    result = {
        "config": {"min_band": 5, "include_specialist": True},
        "sources": {
            "wordnet": {"url": WORDNET_URL, "sha256": sha256(wordnet_path),
                        "release": WORDNET_RELEASE, "license": WORDNET_LICENSE},
            "books": {name: {"sha256": record["sha256"]} for name, record in books.items()},
        },
        "lemmas": inventory,
    }
    (args.out / "inventory.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = collections.Counter()
    for row in inventory:
        summary[row["canonical"]] += row["count"]
    for word, count in summary.most_common():
        rows = [row for row in inventory if row["canonical"] == word]
        print(f"{word:24} occurrences={count:4} surfaces={len(rows):2} senses={rows[0]['sense_count']:2} "
              f"books={','.join(sorted({r['book'] for r in rows}))} gloss={rows[0]['baseline_gloss']!r}")
    print(f"Wrote {len(inventory)} surfaces / {len(summary)} lemmas to {args.out / 'inventory.json'}")
    print(f"WordNet SHA256 {result['sources']['wordnet']['sha256']}")


if __name__ == "__main__":
    main()
