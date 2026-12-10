#!/usr/bin/env python3
"""Prepare fresh blind reviews without reusing any earlier answer or label."""
import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import fields, indexed, make_review_rows, read_csv
from tools.wsd.inventory_guard import validate_files


def partition_rows(fresh_rows, unchanged_sources):
    remaining = indexed(fresh_rows, "blind source row")
    for rows in unchanged_sources:
        for row in rows:
            current = remaining.pop(row["candidate_id"], None)
            if current is None or current != row:
                raise ValueError(f"Carried blind source differs from frozen corpus: {row['candidate_id']}")
    return list(remaining.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--existing-source-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--split", choices=["development", "holdout"], required=True)
    parser.add_argument("--block-size", type=int, default=25)
    args = parser.parse_args()
    if not 1 <= args.block_size <= 50:
        raise ValueError("Blind blocks must contain 1-50 rows")
    destination = args.out_dir / f"source-{args.split}"
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite blind source: {destination}")
    validate_files(args.selection, ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    fresh = make_review_rows({"cases": [row for row in corpus["cases"] if row["split"] == args.split]}, selection)
    protocol = json.loads((args.existing_source_dir / "manifest.json").read_text(encoding="utf-8"))
    if protocol["corpus_sha256"] != file_sha256(args.corpus) or protocol["selection_sha256"] != file_sha256(args.selection):
        raise ValueError("Existing blind source does not bind this corpus and selection")
    carry = [block for block in protocol["blocks"] if block["name"].startswith(f"{args.split}-extra-")]
    paths, original_rows = [], []
    for block in carry:
        path = args.existing_source_dir / block["name"]
        if file_sha256(path) != block["sha256"]:
            raise ValueError(f"Existing blind source changed: {path}")
        paths.append(path)
        original_rows.append(read_csv(path))
    remaining = partition_rows(fresh, original_rows)
    destination.mkdir(parents=True)
    for side in ("first", "second"):
        (args.out_dir / f"answers-{side}-{args.split}").mkdir(parents=True)
    blocks = []
    for index in range(0, len(remaining), args.block_size):
        rows = remaining[index:index + args.block_size]
        name = f"{args.split}-refresh-{index // args.block_size + 1:02}.csv"
        path = destination / name
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields())
            writer.writeheader()
            writer.writerows(rows)
        blocks.append({"name": name, "rows": len(rows), "sha256": file_sha256(path)})
    for block, source in zip(carry, paths):
        shutil.copyfile(source, destination / block["name"])
        blocks.append(block)
    write_json(destination / "manifest.json", {"schema": "lexiread-wsd-blind-review-v1", "split": args.split,
               "corpus_sha256": file_sha256(args.corpus), "selection_sha256": file_sha256(args.selection),
               "blind_to_predictions": True, "block_max_rows": 50, "blocks": blocks})
    print(f"WSD FRESH REVIEWS split={args.split} fresh={len(remaining)} carried_source_only={sum(map(len, original_rows))}")


if __name__ == "__main__":
    main()
