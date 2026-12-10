#!/usr/bin/env python3
"""Extract independently disputed rows without showing either prior judgment."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import checked_label, indexed, load_assignments, read_csv, validate_reviewer_pair, write_csv


def disagreements(originals, first, second):
    source, a, b = indexed(originals, "source"), indexed(first, "first review"), indexed(second, "second review")
    if source.keys() != a.keys() or source.keys() != b.keys():
        raise ValueError("Reviewer IDs do not match blind source")
    output = []
    for identifier, original in source.items():
        left, right = checked_label(original, a[identifier]), checked_label(original, b[identifier])
        if any(left[name] != right[name] for name in ("review_status", "gold_sense_id", "baseline_correct")):
            output.append(original)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--first-dir", type=Path, required=True)
    parser.add_argument("--second-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    protocol_path = args.source_dir / "manifest.json"
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    protocol_sha = file_sha256(protocol_path)
    first = load_assignments(args.first_dir, protocol_sha)
    second = load_assignments(args.second_dir, protocol_sha)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out_dir / "manifest.json"
    if manifest_path.exists():
        raise FileExistsError(f"Refusing to overwrite adjudication blocks: {manifest_path}")
    blocks, total = [], 0
    for block in protocol["blocks"]:
        source_path = args.source_dir / block["name"]
        first_path, second_path = args.first_dir / block["name"], args.second_dir / block["name"]
        if file_sha256(source_path) != block["sha256"]:
            raise ValueError(f"Blind source hash changed: {source_path}")
        a, b = first[block["name"]], second[block["name"]]
        validate_reviewer_pair(block, a, b)
        if file_sha256(first_path) != a["output_sha256"] or file_sha256(second_path) != b["output_sha256"]:
            raise ValueError(f"Reviewer output hash changed: {block['name']}")
        rows = disagreements(read_csv(source_path), read_csv(first_path), read_csv(second_path))
        if rows:
            output = args.out_dir / block["name"]
            write_csv(output, rows)
            blocks.append({"name": output.name, "sha256": file_sha256(output), "rows": len(rows)})
            total += len(rows)
    write_json(manifest_path, {"schema": "lexiread-wsd-blind-adjudication-v1", "split": protocol["split"],
                               "corpus_sha256": protocol["corpus_sha256"], "source_protocol_sha256": protocol_sha,
                               "blind_to_predictions_and_prior_labels": True, "blocks": blocks})
    print(f"WSD ADJUDICATION split={protocol['split']} disputed={total} blocks={len(blocks)}")


if __name__ == "__main__":
    main()
