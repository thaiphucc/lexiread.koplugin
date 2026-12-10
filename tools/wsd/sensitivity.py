#!/usr/bin/env python3
"""Recalculate frozen outcomes after explicitly identified corpus exclusions; never retune."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.compare import compare_method


def exclude_cases(cases, predictions, excluded):
    case_ids = {row["candidate_id"] for row in cases}
    if not excluded or not excluded <= case_ids:
        raise ValueError("Sensitivity exclusions must be nonempty known occurrence IDs")
    return ([row for row in cases if row["candidate_id"] not in excluded],
            [row for row in predictions if row["candidate_id"] not in excluded])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exclusions", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    local = ROOT / ".lexiread-local/wsd"
    if args.out.exists():
        raise FileExistsError(f"Refusing to overwrite sensitivity result: {args.out}")
    config_path = local / "final-config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    comparison = json.loads((local / "final-results/comparison.json").read_text(encoding="utf-8"))
    if comparison["frozen_config_sha256"] != file_sha256(config_path):
        raise ValueError("Final comparison does not bind this frozen configuration")
    manifest_path = local / "annotations/final-locked.json"
    if file_sha256(manifest_path) != config["final_labels_sha256"]:
        raise ValueError("Final labels changed since the frozen comparison")
    cases = json.loads(manifest_path.read_text(encoding="utf-8"))["cases"]
    exclusion = json.loads(args.exclusions.read_text(encoding="utf-8"))
    excluded = set(exclusion["candidate_ids"])
    methods = {}
    for method, thresholds in config["methods"].items():
        path = local / f"final-results/predictions-{method}.json"
        predictions = json.loads(path.read_text(encoding="utf-8"))
        if predictions["frozen_config_sha256"] != comparison["frozen_config_sha256"]:
            raise ValueError(f"Prediction provenance mismatch: {method}")
        rows, selected = exclude_cases(cases, predictions["results"], excluded)
        value = compare_method(rows, selected, thresholds, set(config["heldout_only_lemmas"]))
        methods[method] = {"overall": value["overall"], "mcnemar_exact_p": value["mcnemar_exact_p"]}
    write_json(args.out, {"schema": "lexiread-wsd-posthoc-sensitivity-v1", "posthoc": True,
               "retuned": False, "excluded_ids": sorted(excluded), "reason": exclusion["reason"],
               "frozen_config_sha256": comparison["frozen_config_sha256"], "methods": methods})
    print(f"WSD SENSITIVITY excluded={len(excluded)} methods={len(methods)} retuned=false")


if __name__ == "__main__":
    main()
