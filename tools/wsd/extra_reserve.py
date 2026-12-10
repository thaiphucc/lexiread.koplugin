#!/usr/bin/env python3
"""Append an outcome-blind reserve from additional pinned public-domain EPUBs."""
import argparse
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk import sample
from tools.wsd.corpus import build_inventory, collect_book, spread, split_metadata

BOOKS = {
    "war_of_worlds.epub": {"sha256": "2d9d587f10019149e70c0d0270a712d03aae04538b6ba2a58be31e0f54fe8eac", "source": "https://www.gutenberg.org/ebooks/36.epub3.images", "title": "The War of the Worlds"},
    "douglass.epub": {"sha256": "06f8180f28127c2a6c21bfd327018612f73ac59780d8d1c62375f72a27e12711", "source": "https://www.gutenberg.org/ebooks/23.epub3.images", "title": "Narrative of the Life of Frederick Douglass"},
    "relativity.epub": {"sha256": "d72163123dab44b5c2d90fd17ac251b4b76de71ae3ebb04b3f3b5caa1334577f", "source": "https://www.gutenberg.org/ebooks/5001.epub3.images", "title": "Relativity: The Special and General Theory"},
    "treasure_island.epub": {"sha256": "c274f65c8aebe39a1dbda31e632a08face75b5668ef0aefbd07ed484cc422507", "source": "https://www.gutenberg.org/ebooks/120.epub3.images", "title": "Treasure Island"},
}


def append_reserve(previous, rows, inventory_sha):
    old_ids = {row["candidate_id"] for row in previous["cases"]}
    if len(old_ids) != len(previous["cases"]):
        raise ValueError("Duplicate existing candidate")
    if any(row["candidate_id"] in old_ids or row["planned_split"] != "holdout" for row in rows):
        raise ValueError("Extra reserve overlaps existing candidates or changes split")
    if len({row["candidate_id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate extra reserve candidate")
    result = copy.deepcopy(previous)
    offset = sum(row["planned_split"] == "holdout" for row in previous["cases"])
    for index, row in enumerate(rows):
        item = dict(row)
        item["priority"] = f"{offset + index:08d}:" + row["priority"].split(":", 1)[1]
        result["cases"].append(item)
    result["candidates"]["holdout"] = offset + len(rows)
    result["extra_inventory_sha256"] = inventory_sha
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--books-dir", type=Path, default=ROOT / ".lexiread-local/books")
    parser.add_argument("--wordnet", type=Path, default=ROOT / ".lexiread-local/lesk/source/english-wordnet-2025.xml.gz")
    parser.add_argument("--selection", type=Path, default=ROOT / "tools/lesk/sense_selection.json")
    args = parser.parse_args()
    paths = [args.out_dir / name for name in ("extra-inventory.json", "candidates.json", "extra-capture.json", "split-metadata.json")]
    if any(path.exists() for path in paths):
        raise FileExistsError("Refusing to overwrite reserve artifacts")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    previous = json.loads(args.previous.read_text(encoding="utf-8"))
    inventory = build_inventory(ROOT, args.books_dir, args.wordnet, args.selection, BOOKS)
    sample.write_json(paths[0], inventory)
    pool = []
    for filename in sorted(BOOKS):
        book = Path(filename).stem
        surfaces = {row["surface"]: row["canonical"] for row in inventory["lemmas"] if row["book"] == book}
        pool.extend(collect_book(book, sample.book_chapters(args.books_dir / filename), surfaces))
    blocked = {row["candidate_id"] for row in previous["cases"]}
    seen = {row["offline_excerpt"].casefold() for row in previous["cases"]}
    rows = spread(pool, args.count, "holdout", blocked, set(), seen, book_percent=45)
    result = append_reserve(previous, rows, sample.file_sha256(paths[0]))
    sample.write_json(paths[1], result)
    appended = result["cases"][-len(rows):]
    sample.write_json(paths[2], {"schema": "lexiread-wsd-extra-reserve-v1", "cases": appended})
    sample.write_json(paths[3], split_metadata(result, sample.file_sha256(paths[1])))
    print(f"WSD EXTRA RESERVE books={len(BOOKS)} candidates={len(rows)}")


if __name__ == "__main__":
    main()
