#!/usr/bin/env python3
"""Extract pre-ranked holdout reserves without changing the existing split."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import indexed


def make_reserve(previous, current):
    for key in ("seed", "pilot_sha256", "inventory_sha256", "heldout_only_lemmas"):
        if previous[key] != current[key]:
            raise ValueError(f"Reserve source changed: {key}")
    old = indexed(previous["cases"], "previous candidate")
    indexed(current["cases"], "current candidate")
    for split in ("dev", "holdout"):
        before = [row for row in previous["cases"] if row["planned_split"] == split]
        after = [row for row in current["cases"] if row["planned_split"] == split]
        if after[:len(before)] != before:
            raise ValueError(f"{split} candidate prefix changed")
        if split == "dev" and len(after) != len(before):
            raise ValueError("Reserve cannot add development candidates")
    return [row for row in current["cases"] if row["candidate_id"] not in old]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(f"Refusing to overwrite reserve: {args.out}")
    previous = json.loads(args.previous.read_text(encoding="utf-8"))
    current = json.loads(args.current.read_text(encoding="utf-8"))
    rows = make_reserve(previous, current)
    if not rows:
        raise ValueError("No new reserve candidates")
    write_json(args.out, {"schema": "lexiread-wsd-reserve-v1", "previous_sha256": file_sha256(args.previous),
                          "current_sha256": file_sha256(args.current), "cases": rows})
    print(f"WSD RESERVE new_holdout_candidates={len(rows)}")


if __name__ == "__main__":
    main()
