#!/usr/bin/env python3
"""Attach independently written answers to immutable blind-review blocks."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import RESPONSE, checked_label, indexed, read_csv, write_csv


def assemble(source, answers):
    expected, supplied = indexed(source, "source case"), indexed(answers, "review answer")
    if expected.keys() != supplied.keys():
        raise ValueError("Review answer candidate IDs do not match the source block")
    output = []
    for identifier, original in expected.items():
        answer = supplied[identifier]
        if set(answer) != {"candidate_id", *RESPONSE}:
            raise ValueError(f"Invalid answer fields: {identifier}")
        row = dict(original, **{key: answer[key] for key in RESPONSE})
        checked_label(original, row)
        output.append(row)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--answers-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    protocol = json.loads((args.source_dir / "manifest.json").read_text(encoding="utf-8"))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out_dir / "reviewer-assignments.json"
    if manifest_path.exists():
        raise FileExistsError(f"Refusing to overwrite reviewer provenance: {manifest_path}")
    assignments = []
    for block in protocol["blocks"]:
        source_path = args.source_dir / block["name"]
        if file_sha256(source_path) != block["sha256"]:
            raise ValueError(f"Blind source block hash changed: {source_path}")
        answer_path = args.answers_dir / (Path(block["name"]).stem + ".json")
        payload = json.loads(answer_path.read_text(encoding="utf-8"))
        if set(payload) != {"reviewer", "answers"} or not payload["reviewer"]:
            raise ValueError(f"Review provenance missing: {answer_path}")
        output_path = args.out_dir / block["name"]
        rows = assemble(read_csv(source_path), payload["answers"])
        write_csv(output_path, rows)
        assignments.append({"block": block["name"], "reviewer": payload["reviewer"],
                            "reviewer_type": "AI", "answers_sha256": file_sha256(answer_path),
                            "output_sha256": file_sha256(output_path), "source_sha256": block["sha256"]})
    write_json(manifest_path, {"schema": "lexiread-wsd-reviewers-v1", "blind_to_predictions": True,
                               "source_protocol_sha256": file_sha256(args.source_dir / "manifest.json"),
                               "assignments": assignments})
    print(f"WSD REVIEW ASSEMBLED blocks={len(assignments)} reviewer_type=AI")


if __name__ == "__main__":
    main()
