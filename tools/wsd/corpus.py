#!/usr/bin/env python3
"""Select a reproducible blind WSD corpus without consulting sense labels."""
import argparse
import collections
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.fetch_test_books import BOOKS
from tools.lesk import build_senses, inventory, sample

SEED = "lexiread-wsd-compare-v1"
DIAGNOSTIC = "origin:insulated:1"


def priority(value):
    return hashlib.sha256((SEED + "\0" + value).encode("utf-8")).hexdigest()


def build_inventory(repo, books_dir, wordnet, selection_path, books=BOOKS):
    source_sha = build_senses.sha256(wordnet)
    if source_sha != build_senses.EXPECTED_WORDNET_SHA256:
        raise ValueError(f"WordNet SHA-256 mismatch: {source_sha}")
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    allowed = selection["entries"]
    labels_path = repo / "lexiread.koplugin/lexiread-word-labels.db"
    hints_path = repo / "lexiread.koplugin/lexiread-hints.db"
    if not labels_path.is_file() or not hints_path.is_file():
        raise FileNotFoundError("Built-in labels or glossary database is missing")
    result = {"schema": "lexiread-wsd-inventory-v1",
              "config": {"min_band": 5, "include_specialist": True},
              "sources": {"wordnet_sha256": source_sha, "selection_sha256": sample.file_sha256(selection_path),
                          "books": {}}, "lemmas": []}
    cache = {}
    with sqlite3.connect(labels_path.resolve().as_uri() + "?mode=ro", uri=True) as labels, \
         sqlite3.connect(hints_path.resolve().as_uri() + "?mode=ro", uri=True) as hints:
        for filename, metadata in sorted(books.items()):
            path = books_dir / filename
            digest = sample.file_sha256(path)
            if digest != metadata["sha256"]:
                raise ValueError(f"EPUB SHA-256 mismatch: {filename}")
            book = path.stem
            result["sources"]["books"][book] = {"sha256": digest, "source": metadata["source"],
                                                  "title": metadata["title"]}
            counts, chapters = inventory.book_counts(path)
            for surface, count in counts.items():
                if surface not in cache:
                    row = labels.execute(
                        "SELECT e.word,e.band,e.specialist FROM entries e WHERE e.word=?1 COLLATE NOCASE "
                        "UNION ALL SELECT e.word,e.band,e.specialist FROM forms f JOIN entries e ON e.word=f.word "
                        "WHERE f.surface=?1 COLLATE NOCASE LIMIT 1", (surface,)).fetchone()
                    record = None
                    if row and row[1] >= 5 and row[0].lower() in allowed:
                        gloss = hints.execute(
                            "SELECT short_def FROM entries WHERE word IN (?1,?2) COLLATE NOCASE "
                            "ORDER BY CASE WHEN word=?1 COLLATE NOCASE THEN 0 ELSE 1 END LIMIT 1",
                            (surface, row[0])).fetchone()
                        if gloss:
                            record = {"canonical": row[0].lower(), "band": row[1],
                                      "specialist": row[2], "baseline_gloss": gloss[0]}
                    cache[surface] = record
                if cache[surface] is not None:
                    result["lemmas"].append({"book": book, "surface": surface, **cache[surface],
                                               "count": count, "chapters": sorted(chapters[surface]),
                                               "sense_count": len(allowed[cache[surface]["canonical"]])})
    result["lemmas"].sort(key=lambda row: (row["book"], row["canonical"], row["surface"]))
    return result


def collect_book(book, chapters, surfaces):
    ordinals = collections.Counter()
    rows = []
    for spine, (chapter, text) in enumerate(chapters, 1):
        for surface, _, position in sample.occurrence_ids(text, surfaces):
            ordinals[surface] += 1
            rows.append({"candidate_id": f"{book}:{surface}:{ordinals[surface]}", "book": book,
                         "lemma": surfaces[surface], "surface": surface, "occurrence": ordinals[surface],
                         "chapter_spine": spine, "chapter_path": chapter,
                         "offline_excerpt": sample.excerpt(text, position, len(surface))})
    return rows


def choose_groups(pool, pilot_ids, count):
    available = collections.defaultdict(list)
    for row in pool:
        if row["candidate_id"] not in pilot_ids and row["lemma"] != "insulate":
            available[row["lemma"]].append(row)
    ranked = sorted(available, key=lambda lemma: (
        -len({row["book"] for row in available[lemma]}),
        -min(len(available[lemma]), 100), priority("heldout:" + lemma)))
    if len(ranked) < count:
        raise ValueError(f"holdout requires {count} lemma groups; found {len(ranked)}")
    return set(ranked[:count])


def spread(pool, target, split, blocked_ids, blocked_lemmas, seen_sentences, initial=(), book_percent=30):
    grouped = collections.defaultdict(lambda: collections.defaultdict(list))
    for row in pool:
        if row["candidate_id"] not in blocked_ids and row["lemma"] not in blocked_lemmas:
            grouped[row["lemma"]][row["book"]].append(row)
    available_books = {book for by_book in grouped.values() for book in by_book}
    if not available_books:
        raise ValueError(f"{split} requires {target} candidates; no books available")
    book_limit = max((min(target, 300) * book_percent + 99) // 100, (target + len(available_books) - 1) // len(available_books))
    book_counts = collections.Counter()
    queues, books = {}, {}
    for lemma, by_book in grouped.items():
        books[lemma] = collections.deque(sorted(by_book, key=lambda book: priority(lemma + ":" + book)))
        queues[lemma] = {book: collections.deque(sorted(rows, key=lambda row: priority(row["candidate_id"])))
                         for book, rows in by_book.items()}
    selected = []

    def take(row):
        selected.append(dict(row, planned_split=split,
                             priority=f"{len(selected):08d}:{priority(row['candidate_id'])}"))
        blocked_ids.add(row["candidate_id"])
        book_counts[row["book"]] += 1
        seen_sentences.add(row["offline_excerpt"].casefold())

    for row in initial:
        if row["candidate_id"] in blocked_ids or row["offline_excerpt"].casefold() in seen_sentences:
            raise ValueError("Mandatory diagnostic overlaps another selected case")
        take(row)
    while len(selected) < target:
        progressed = False
        for lemma in sorted(queues, key=lambda value: priority("lemma:" + value)):
            order = books[lemma]
            found = None
            for _ in range(len(order)):
                book = order[0]
                order.rotate(-1)
                if book_counts[book] >= book_limit:
                    continue
                queue = queues[lemma][book]
                while queue:
                    row = queue.popleft()
                    if row["candidate_id"] not in blocked_ids and row["offline_excerpt"].casefold() not in seen_sentences:
                        found = row
                        break
                if found:
                    break
            if found:
                take(found)
                progressed = True
                if len(selected) == target:
                    break
        if not progressed:
            raise ValueError(f"{split} requires {target} unique candidates; found {len(selected)}")
    return selected


def select_candidates(pool, pilot_ids, development_candidates=95, holdout_candidates=300, heldout_count=4):
    by_id = {row["candidate_id"]: row for row in pool}
    if len(by_id) != len(pool):
        raise ValueError("Duplicate occurrence IDs in candidate pool")
    if DIAGNOSTIC not in by_id:
        raise ValueError(f"Missing mandatory diagnostic: {DIAGNOSTIC}")
    groups = choose_groups(pool, pilot_ids, heldout_count)
    selected_ids, seen_sentences = set(), set()
    development = spread(pool, development_candidates, "dev", selected_ids, groups,
                         seen_sentences, initial=(by_id[DIAGNOSTIC],))
    selected_ids.update(pilot_ids)
    holdout = spread(pool, holdout_candidates, "holdout", selected_ids, set(), seen_sentences)
    return development + holdout, groups


def split_metadata(candidates, candidate_sha):
    return {"schema": "lexiread-wsd-split-metadata-v1", "candidate_sha256": candidate_sha,
            "seed": candidates["seed"], "pilot_sha256": candidates["pilot_sha256"],
            "inventory_sha256": candidates["inventory_sha256"],
            "heldout_only_lemmas": candidates["heldout_only_lemmas"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["inventory", "candidates", "metadata"])
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--books-dir", type=Path, default=ROOT / ".lexiread-local/books")
    parser.add_argument("--wordnet", type=Path, default=ROOT / ".lexiread-local/lesk/source/english-wordnet-2025.xml.gz")
    parser.add_argument("--selection", type=Path, default=ROOT / "tools/lesk/sense_selection.json")
    parser.add_argument("--pilot", type=Path, default=ROOT / ".lexiread-local/lesk/corpus-locked-v2.json")
    parser.add_argument("--holdout-candidates", type=int, default=360)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.command == "inventory":
        value = build_inventory(ROOT, args.books_dir, args.wordnet, args.selection)
        sample.write_json(args.out_dir / "inventory.json", value)
        print(f"WSD INVENTORY books={len(value['sources']['books'])} surfaces={len(value['lemmas'])} "
              f"lemmas={len({row['canonical'] for row in value['lemmas']})}")
        return
    if args.command == "metadata":
        candidate_path = args.out_dir / "candidates.json"
        destination = args.out_dir / "split-metadata.json"
        if destination.exists():
            raise FileExistsError(f"Refusing to overwrite split metadata: {destination}")
        value = json.loads(candidate_path.read_text(encoding="utf-8"))
        sample.write_json(destination, split_metadata(value, sample.file_sha256(candidate_path)))
        print(f"WSD SPLIT METADATA heldout_only={','.join(value['heldout_only_lemmas'])}")
        return
    path = args.out_dir / "inventory.json"
    inventory_data = json.loads(path.read_text(encoding="utf-8"))
    pool = []
    for filename, metadata in sorted(BOOKS.items()):
        book = Path(filename).stem
        path = args.books_dir / filename
        if sample.file_sha256(path) != metadata["sha256"] or inventory_data["sources"]["books"][book]["sha256"] != metadata["sha256"]:
            raise ValueError(f"Book or inventory SHA-256 mismatch: {filename}")
        records = [row for row in inventory_data["lemmas"] if row["book"] == book]
        surfaces = {row["surface"]: row["canonical"] for row in records}
        rows = collect_book(book, sample.book_chapters(path), surfaces)
        counts = collections.Counter(row["surface"] for row in rows)
        mismatches = [f"{row['surface']}={counts[row['surface']]}/{row['count']}" for row in records
                      if counts[row["surface"]] != row["count"]]
        if mismatches:
            raise ValueError(f"EPUB ordinal parity failed for {book}: " + ", ".join(mismatches))
        pool.extend(rows)
    pilot = json.loads(args.pilot.read_text(encoding="utf-8"))
    rows, groups = select_candidates(pool, {row["candidate_id"] for row in pilot["cases"]},
                                     holdout_candidates=args.holdout_candidates)
    result = {"schema": "lexiread-wsd-candidates-v1", "seed": SEED,
              "pilot_sha256": sample.file_sha256(args.pilot), "inventory_sha256": sample.file_sha256(args.out_dir / "inventory.json"),
              "heldout_only_lemmas": sorted(groups), "native_targets": {"development": 70, "holdout": 240},
              "candidates": {"development": 95, "holdout": args.holdout_candidates}, "cases": rows}
    sample.write_json(args.out_dir / "candidates.json", result)
    print(f"WSD CANDIDATES development=95 holdout={args.holdout_candidates} heldout_only={','.join(sorted(groups))}")


if __name__ == "__main__":
    main()
