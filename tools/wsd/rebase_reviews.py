#!/usr/bin/env python3
"""Retain blind reviews only for unchanged occurrences after integrity exclusions."""
import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import fields, indexed, make_review_rows, read_csv
from tools.wsd.inventory_guard import validate_files


def retained_blocks(old_blocks, fresh_rows):
    fresh = indexed(fresh_rows, "new blind row")
    blocks = []
    for name, old_rows in old_blocks:
        retained = []
        for old in old_rows:
            current = fresh.pop(old["candidate_id"], None)
            if current is not None:
                if old != current:
                    raise ValueError(f"Retained review source changed: {old['candidate_id']}")
                retained.append(current)
        if retained:
            blocks.append((name, retained))
    return blocks, list(fresh.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--old-annotations", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--split", choices=["development", "holdout"], required=True)
    parser.add_argument("--new-block-size", type=int, default=25)
    args = parser.parse_args()
    if not 1 <= args.new_block_size <= 50:
        raise ValueError("Blind review block size must be 1-50")
    source_dir = args.out_dir / f"source-{args.split}"
    if source_dir.exists():
        raise FileExistsError(f"Refusing to overwrite source directory: {source_dir}")
    validate_files(args.selection, ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    fresh = make_review_rows({"cases": [row for row in corpus["cases"] if row["split"] == args.split]}, selection)
    old_source = args.old_annotations / f"source-{args.split}"
    protocol = json.loads((old_source / "manifest.json").read_text(encoding="utf-8"))
    old_blocks = []
    for block in protocol["blocks"]:
        path = old_source / block["name"]
        if file_sha256(path) != block["sha256"]:
            raise ValueError(f"Original blind source changed: {path}")
        old_blocks.append((block["name"], read_csv(path)))
    if protocol["selection_sha256"] != file_sha256(args.selection):
        raise ValueError("Reviewed sense selection changed")
    blocks, added = retained_blocks(old_blocks, fresh)
    source_dir.mkdir(parents=True)
    assignments = {}
    for side in ("first", "second"):
        assignments[side] = args.out_dir / f"answers-{side}-{args.split}"
        assignments[side].mkdir(parents=True)
    records = []
    for name, rows in blocks:
        ids = {row["candidate_id"] for row in rows}
        for side in ("first", "second"):
            old_answer = args.old_annotations / f"answers-{side}-{args.split}" / (Path(name).stem + ".json")
            payload = json.loads(old_answer.read_text(encoding="utf-8"))
            payload["answers"] = [row for row in payload["answers"] if row["candidate_id"] in ids]
            if {row["candidate_id"] for row in payload["answers"]} != ids:
                raise ValueError(f"Incomplete retained reviewer answers: {name}/{side}")
            write_json(assignments[side] / (Path(name).stem + ".json"), payload)
    for index in range(0, len(added), args.new_block_size):
        blocks.append((f"{args.split}-extra-{index // args.new_block_size + 1:02}.csv", added[index:index + args.new_block_size]))
    for name, rows in blocks:
        path = source_dir / name
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=fields())
            writer.writeheader()
            writer.writerows(rows)
        records.append({"name": name, "rows": len(rows), "sha256": file_sha256(path)})
    write_json(source_dir / "manifest.json", {"schema": "lexiread-wsd-blind-review-v1", "split": args.split,
               "corpus_sha256": file_sha256(args.corpus), "selection_sha256": file_sha256(args.selection),
               "blind_to_predictions": True, "block_max_rows": 50, "blocks": records})
    print(f"WSD REBASE split={args.split} retained={len(fresh)-len(added)} new={len(added)} new_blocks={(len(added)+args.new_block_size-1)//args.new_block_size}")


if __name__ == "__main__":
    main()
