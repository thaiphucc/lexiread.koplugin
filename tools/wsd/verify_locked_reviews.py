#!/usr/bin/env python3
"""Verify sealed review source, answer and adjudication hashes without showing labels."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256
from tools.wsd.annotate import load_assignments


def require_hash(path, expected):
    if not expected or file_sha256(path) != expected:
        raise ValueError(f"Locked review hash mismatch: {path}")


def verify_block(block, annotation, split, first, second, adjudications):
    name = block["source"]
    answer_name = Path(name).stem + ".json"
    require_hash(annotation / f"source-{split}" / name, block["source_sha256"])
    for side, assignment in (("first", first), ("second", second)):
        if assignment["reviewer"] != block[f"{side}_reviewer"]:
            raise ValueError(f"Locked reviewer changed: {name}/{side}")
        if (assignment["source_sha256"] != block["source_sha256"]
                or assignment["output_sha256"] != block[f"{side}_sha256"]
                or assignment["answers_sha256"] != block[f"{side}_answer_sha256"]):
            raise ValueError(f"Locked reviewer assignment changed: {name}/{side}")
        require_hash(annotation / f"{side}-{split}" / name, block[f"{side}_sha256"])
        raw = annotation / f"answers-{side}-{split}" / answer_name
        require_hash(raw, block[f"{side}_answer_sha256"])
        json.loads(raw.read_text(encoding="utf-8"))
    if block["adjudication_sha256"]:
        assignment = adjudications[name]
        if (assignment["reviewer"] != block["adjudicator"]
                or assignment["output_sha256"] != block["adjudication_sha256"]
                or assignment["answers_sha256"] != block["adjudication_answer_sha256"]):
            raise ValueError(f"Locked adjudicator assignment changed: {name}")
        require_hash(annotation / f"adjudication-{split}" / name, block["adjudication_sha256"])
        require_hash(annotation / f"disputes-{split}" / name, assignment["source_sha256"])
        raw = annotation / f"answers-adjudication-{split}" / answer_name
        require_hash(raw, block["adjudication_answer_sha256"])
        json.loads(raw.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--split", choices=["development", "holdout"], required=True)
    args = parser.parse_args()
    locked_path = args.annotations / ("development-locked.json" if args.split == "development" else "final-locked.json")
    gate_path = args.annotations / ("development-review-lock.json" if args.split == "development" else "final-review-lock.json")
    gate = json.loads(gate_path.read_text(encoding="utf-8"))
    require_hash(locked_path, gate["locked_sha256"])
    locked = json.loads(locked_path.read_text(encoding="utf-8"))
    source_manifest = args.annotations / f"source-{args.split}/manifest.json"
    require_hash(source_manifest, locked["review_protocol_sha256"])
    if locked["corpus_sha256"] != gate["corpus_sha256"]:
        raise ValueError("Locked review and gate have different corpora")
    first = load_assignments(args.annotations / f"first-{args.split}", locked["review_protocol_sha256"])
    second = load_assignments(args.annotations / f"second-{args.split}", locked["review_protocol_sha256"])
    dispute_manifest = args.annotations / f"disputes-{args.split}/manifest.json"
    adjudications = load_assignments(args.annotations / f"adjudication-{args.split}", file_sha256(dispute_manifest))
    for block in locked["review_blocks"]:
        verify_block(block, args.annotations, args.split, first[block["source"]], second[block["source"]], adjudications)
    print(f"WSD LOCKED REVIEW VERIFIED split={args.split} blocks={len(locked['review_blocks'])}")


if __name__ == "__main__":
    main()
