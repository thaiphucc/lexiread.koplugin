#!/usr/bin/env python3
"""Reuse independent adjudications only for unchanged blind dispute rows."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import read_csv


def retain_answers(payload, ids):
    answers = [row for row in payload["answers"] if row["candidate_id"] in ids]
    if len(answers) != len(ids) or {row["candidate_id"] for row in answers} != ids:
        raise ValueError("Prior adjudication does not cover the retained disputes")
    return {**payload, "answers": answers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--old-answers-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.out_dir.exists():
        raise FileExistsError(f"Refusing to overwrite adjudication answers: {args.out_dir}")
    protocol = json.loads((args.source_dir / "manifest.json").read_text(encoding="utf-8"))
    if protocol.get("blind_to_predictions_and_prior_labels") is not True:
        raise ValueError("Dispute sources are not blind")
    args.out_dir.mkdir(parents=True)
    retained = pending = 0
    for block in protocol["blocks"]:
        source = args.source_dir / block["name"]
        if file_sha256(source) != block["sha256"]:
            raise ValueError(f"Blind dispute source changed: {source}")
        ids = {row["candidate_id"] for row in read_csv(source)}
        name = Path(block["name"]).stem + ".json"
        old = args.old_answers_dir / name
        if not old.exists():
            pending += len(ids)
            continue
        payload = retain_answers(json.loads(old.read_text(encoding="utf-8")), ids)
        write_json(args.out_dir / name, payload)
        retained += len(ids)
    print(f"WSD ADJUDICATION REBASE retained={retained} pending={pending}")


if __name__ == "__main__":
    main()
