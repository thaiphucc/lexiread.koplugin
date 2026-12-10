#!/usr/bin/env python3
"""Add pre-ranked native reserves when independent gold leaves too few clear cases."""
import argparse
import copy
import json
from pathlib import Path

try:
    from .sample import file_sha256, write_json
except ImportError:
    from sample import file_sha256, write_json


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def add_reserves(candidates, locked, native_by_id, amount):
    present = {row["candidate_id"] for row in locked["cases"]}
    exclusions = {row["candidate_id"]: row["exclusion_reason"] for row in locked["excluded"]}
    sentences = {(row["book"], row["native"]["sentence"]) for row in locked["cases"]}
    reserves = sorted((row for row in candidates["cases"]
                       if row["planned_split"] == "holdout" and row["candidate_id"] not in present
                       and exclusions.get(row["candidate_id"]) == "reserve_unneeded"),
                      key=lambda row: (row["priority"], row["candidate_id"]))
    added = []
    for row in reserves:
        native = native_by_id.get(row["candidate_id"], {})
        if native.get("rendered") is not True or not native.get("sentence"):
            continue
        key = (row["book"], native["sentence"])
        if key in sentences:
            continue
        item = {key: copy.deepcopy(value) for key, value in row.items() if key != "planned_split"}
        item["split"] = "holdout"
        item["native"] = native
        added.append(item)
        sentences.add(key)
        if len(added) == amount:
            break
    if len(added) != amount:
        raise ValueError(f"Requested {amount} clean native reserves, got {len(added)}")
    result = copy.deepcopy(locked)
    result["cases"].extend(added)
    result["config"].update({
        "split_locked": True, "parent_corpus_sha256": locked.get("_sha256"),
        "supplement_reason": "Reach at least 60 independently clear holdout cases before any holdout prediction",
        "supplement_native_reserves": len(added),
    })
    result["config"]["locked_targets"]["holdout"] = len(result["cases"]) - 30
    return result, added


def merge_gold(corpus, parent, supplement):
    labels = {row["candidate_id"]: row for row in parent["cases"] + supplement["cases"]}
    if len(labels) != len(parent["cases"]) + len(supplement["cases"]):
        raise ValueError("Duplicate label across parent and supplement")
    missing = [row["candidate_id"] for row in corpus["cases"] if row["candidate_id"] not in labels]
    extra = sorted(set(labels) - {row["candidate_id"] for row in corpus["cases"]})
    if missing or extra:
        raise ValueError(f"Supplement gold mismatch: missing={missing}, extra={extra}")
    for label in labels.values():
        label.setdefault("independent_human_review", label["reviewer"] == "independent human user")
    return {
        "schema": "lexiread-lesk-reviewed-gold-v1", "cases": [labels[row["candidate_id"]] for row in corpus["cases"]],
        "parent_gold_sha256": parent.get("_sha256"), "supplement_gold_sha256": supplement.get("_sha256"),
    }


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("--candidates", type=Path, required=True)
    create.add_argument("--locked", type=Path, required=True)
    create.add_argument("--baseline", type=Path, action="append", required=True)
    create.add_argument("--amount", type=int, required=True)
    create.add_argument("--out", type=Path, required=True)
    create.add_argument("--supplement-corpus", type=Path, required=True)
    merge = commands.add_parser("merge-gold")
    merge.add_argument("--corpus", type=Path, required=True)
    merge.add_argument("--parent-gold", type=Path, required=True)
    merge.add_argument("--supplement-gold", type=Path, required=True)
    merge.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "create":
        candidates = load(args.candidates)
        locked = load(args.locked)
        locked["_sha256"] = file_sha256(args.locked)
        native = {}
        for path in args.baseline:
            for row in load(path)["cases"]:
                identifier = row["candidate_id"]
                if identifier in native:
                    raise ValueError(f"Duplicate native baseline: {identifier}")
                native[identifier] = row["native"]
        result, added = add_reserves(candidates, locked, native, args.amount)
        result["config"]["parent_corpus_sha256"] = locked["_sha256"]
        result["config"]["candidate_manifest_sha256v2"] = file_sha256(args.candidates)
        result["config"]["baseline_inputs_v2"] = {str(path): file_sha256(path) for path in args.baseline}
        write_json(args.out, result)
        pilot = copy.deepcopy(result)
        pilot["cases"] = added
        pilot["excluded"] = []
        write_json(args.supplement_corpus, pilot)
        print(f"HOLDOUT SUPPLEMENT cases={len(added)} corpus={args.out} blind_corpus={args.supplement_corpus}")
    else:
        corpus = load(args.corpus)
        parent = load(args.parent_gold)
        supplement = load(args.supplement_gold)
        parent["_sha256"] = file_sha256(args.parent_gold)
        supplement["_sha256"] = file_sha256(args.supplement_gold)
        result = merge_gold(corpus, parent, supplement)
        result["corpus_sha256"] = file_sha256(args.corpus)
        result["source_sha256"] = {key: result.pop(key) for key in ("parent_gold_sha256", "supplement_gold_sha256")}
        write_json(args.out, result)
        print(f"GOLD V2 cases={len(result['cases'])} path={args.out}")


if __name__ == "__main__":
    main()
