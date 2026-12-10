#!/usr/bin/env python3
"""Validate a complete set of blind answers without displaying decisions."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256
from tools.wsd.annotate import read_csv
from tools.wsd.assemble import assemble


def validate_payload(source, payload):
    if not isinstance(payload, dict) or set(payload) != {"reviewer", "answers"} or not payload["reviewer"]:
        raise ValueError("Reviewer provenance is missing")
    return assemble(source, payload["answers"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--answers-dir", type=Path, required=True)
    args = parser.parse_args()
    protocol = json.loads((args.source_dir / "manifest.json").read_text(encoding="utf-8"))
    errors, total = [], 0
    for block in protocol["blocks"]:
        source_path = args.source_dir / block["name"]
        answer_path = args.answers_dir / (Path(block["name"]).stem + ".json")
        try:
            if file_sha256(source_path) != block["sha256"]:
                raise ValueError("Blind source hash changed")
            rows = validate_payload(read_csv(source_path), json.loads(answer_path.read_text(encoding="utf-8")))
            total += len(rows)
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(f"{block['name']}: {type(error).__name__}: {error}")
    if errors:
        raise ValueError("Invalid blind review blocks:\n" + "\n".join(errors))
    print(f"WSD ANSWERS VALIDATED blocks={len(protocol['blocks'])} rows={total}")


if __name__ == "__main__":
    main()
