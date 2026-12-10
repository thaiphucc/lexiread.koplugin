#!/usr/bin/env python3
"""Freeze rendered occurrences and validate independent, prediction-blind reviews."""
import argparse
import copy
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.review import fields, RESPONSE, STATUSES
from tools.lesk.sample import file_sha256, write_json


def indexed(rows, name):
    result = {}
    for row in rows:
        identifier = row["candidate_id"]
        if identifier in result:
            raise ValueError(f"Duplicate {name}: {identifier}")
        result[identifier] = row
    return result


def lock_candidates(candidates, native_rows, targets, observed_pilot, minimum_holdout_only=2):
    candidates_by_id = indexed(candidates, "candidate")
    native_by_id = indexed(native_rows, "native candidate")
    bad_splits = {row["planned_split"] for row in candidates} - {"dev", "development", "holdout", "final"}
    if bad_splits:
        raise ValueError("Unrecognized candidate splits: " + ", ".join(sorted(bad_splits)))
    extra = native_by_id.keys() - candidates_by_id.keys()
    if extra:
        raise ValueError("Unknown native candidate IDs: " + ", ".join(sorted(extra)))
    missing = candidates_by_id.keys() - native_by_id.keys()
    if missing:
        raise ValueError("Missing native candidate IDs: " + ", ".join(sorted(missing)))
    result = {"schema": "lexiread-wsd-corpus-v1", "cases": [], "excluded": []}
    seen_sentences = set()
    for split, aliases in (("development", {"dev", "development"}), ("holdout", {"holdout", "final"})):
        selected = 0
        rows = sorted((row for row in candidates if row["planned_split"] in aliases),
                      key=lambda row: (row["priority"], row["candidate_id"]))
        for row in rows:
            identifier = row["candidate_id"]
            record = native_by_id[identifier]
            if record.get("book") != row["book"]:
                raise ValueError(f"Native book mismatch: {identifier}")
            native = record.get("native") or {}
            sentence = re.sub(r"\s+", " ", native.get("sentence") or "").strip()
            sentence_key = sentence.casefold()
            if split == "holdout" and identifier in observed_pilot:
                raise ValueError(f"Observed pilot occurrence in holdout candidate pool: {identifier}")
            if native.get("rendered") is not True:
                reason = native.get("miss_reason") or "not_rendered"
            elif not sentence or not native.get("baseline_gloss"):
                reason = "missing_native_context_or_gloss"
            elif sentence_key in seen_sentences:
                reason = "duplicate_native_sentence"
            elif selected >= targets[split]:
                reason = "reserve_unneeded"
            else:
                target = native.get("target_byte")
                if target is not None:
                    raw = (native.get("sentence") or "").encode("utf-8")
                    surface = row["surface"].encode("utf-8")
                    if type(target) is not int or target < 1 or raw[target-1:target-1+len(surface)].lower() != surface.lower():
                        raise ValueError(f"Invalid native target byte for {identifier}: {target}")
                case = {key: copy.deepcopy(value) for key, value in row.items() if key != "planned_split"}
                case["split"], case["native"] = split, copy.deepcopy(native)
                result["cases"].append(case)
                seen_sentences.add(sentence_key)
                selected += 1
                continue
            result["excluded"].append({"candidate_id": identifier, "split": split, "reason": reason})
        if selected != targets[split]:
            raise ValueError(f"{split} needs {targets[split]} native-rendered unique cases; found {selected}")
    development = {row["lemma"] for row in result["cases"] if row["split"] == "development"}
    holdout = {row["lemma"] for row in result["cases"] if row["split"] == "holdout"}
    if len(holdout - development) < minimum_holdout_only:
        raise ValueError(f"Need {minimum_holdout_only} held-out-only lemma groups; found {len(holdout - development)}")
    return result


def make_review_rows(corpus, selection):
    rows = []
    for case in corpus["cases"]:
        native = case["native"]
        row = {"candidate_id": case["candidate_id"], "split": case["split"], "book": case["book"],
               "lemma": case["lemma"], "chapter": native.get("chapter") or "", "sentence": native["sentence"],
               "baseline_gloss": native["baseline_gloss"], "baseline_correct": "", "gold_choice": "",
               "review_status": "pending", "reason": ""}
        choices = selection["entries"][case["lemma"]]
        if not 1 <= len(choices) <= 4:
            raise ValueError(f"Invalid sense inventory for {case['lemma']}")
        for number, sense in enumerate(choices, 1):
            row[f"S{number}_id"], row[f"S{number}_gloss"] = sense["id"], sense["gloss"]
        for name in fields():
            row.setdefault(name, "")
        rows.append(row)
    return rows


def checked_label(original, row):
    for name in fields():
        if name not in RESPONSE and row.get(name, "") != original.get(name, ""):
            raise ValueError(f"Review changed immutable field {name}: {original['candidate_id']}")
    status = row.get("review_status", "").strip()
    choice = row.get("gold_choice", "").strip()
    baseline = row.get("baseline_correct", "").strip()
    reason = row.get("reason", "").strip()
    if status not in STATUSES or len(reason) < 3:
        raise ValueError(f"Invalid or incomplete review: {original['candidate_id']}")
    choices = {f"S{i}": original.get(f"S{i}_id", "") for i in range(1, 5)}
    if status == "clear":
        if choice not in choices or not choices[choice] or baseline not in {"yes", "no"}:
            raise ValueError(f"Invalid clear sense/baseline choice: {original['candidate_id']}")
        gold, baseline_correct = choices[choice], baseline == "yes"
    else:
        if choice or baseline:
            raise ValueError(f"Non-clear review contains a gold choice: {original['candidate_id']}")
        gold, baseline_correct = None, None
    return {"candidate_id": original["candidate_id"], "review_status": status,
            "gold_sense_id": gold, "baseline_correct": baseline_correct, "reason": reason,
            "candidate_sense_ids": [value for value in choices.values() if value]}


def validate_reviews(originals, first, second, adjudication):
    source = indexed(originals, "source review")
    reviewers = [indexed(first, "first review"), indexed(second, "second review")]
    resolved = indexed(adjudication or [], "adjudication")
    for values in reviewers:
        if values.keys() != source.keys():
            raise ValueError("Review block does not match source candidate IDs")
    if resolved.keys() - source.keys():
        raise ValueError("Unknown adjudication candidate IDs")
    results = []
    for identifier, original in source.items():
        a = checked_label(original, reviewers[0][identifier])
        b = checked_label(original, reviewers[1][identifier])
        signature = lambda row: (row["review_status"], row["gold_sense_id"], row["baseline_correct"])
        if signature(a) != signature(b):
            if identifier not in resolved:
                raise ValueError(f"Independent reviews disagree; adjudication required: {identifier}")
            chosen = checked_label(original, resolved[identifier])
            chosen["adjudicated"] = True

        else:
            if identifier in resolved:
                raise ValueError(f"Unnecessary adjudication: {identifier}")
            chosen = dict(a, adjudicated=False)
        chosen["first_review"], chosen["second_review"] = a, b
        results.append(chosen)
    return results


def require_review_gate(labels, split):
    if split not in {"development", "holdout"}:
        raise ValueError(f"Unknown review split: {split}")
    clear = sum(row["review_status"] == "clear" for row in labels)
    minimum = 60 if split == "development" else 200
    if clear < minimum:
        raise ValueError(f"{split} gate requires {minimum} clear labels; found {clear}")
    return clear


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def write_csv(path, rows):
    with path.open("x", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields())
        writer.writeheader()
        writer.writerows(rows)


def write_blind_blocks(rows, split, out_dir):
    indexed(rows, "source review")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / f"{split}-{start // 50 + 1:02}.csv" for start in range(0, len(rows), 50)]
    for path in paths:
        if path.exists():
            raise FileExistsError(f"Refusing to overwrite blind review: {path}")
    if (out_dir / "manifest.json").exists():
        raise FileExistsError(f"Refusing to overwrite review manifest: {out_dir}")
    blocks = []
    for index, path in enumerate(paths):
        part = rows[index * 50:(index + 1) * 50]
        write_csv(path, part)
        blocks.append({"name": path.name, "sha256": file_sha256(path), "rows": len(part)})
    return blocks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    lock = sub.add_parser("lock-candidates")
    lock.add_argument("--candidates", type=Path, required=True)
    lock.add_argument("--native", type=Path, nargs="+", required=True)
    lock.add_argument("--pilot", type=Path, required=True)
    lock.add_argument("--out", type=Path, required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--corpus", type=Path, required=True)
    prepare.add_argument("--selection", type=Path, required=True)
    prepare.add_argument("--out-dir", type=Path, required=True)
    prepare.add_argument("--split", choices=["development", "holdout"], required=True)
    final = sub.add_parser("lock-reviews")
    final.add_argument("--corpus", type=Path, required=True)
    final.add_argument("--source-dir", type=Path, required=True)
    final.add_argument("--first-dir", type=Path, required=True)
    final.add_argument("--second-dir", type=Path, required=True)
    final.add_argument("--adjudication-dir", type=Path)
    final.add_argument("--first-reviewer", required=True)
    final.add_argument("--second-reviewer", required=True)
    final.add_argument("--adjudicator")
    final.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "lock-candidates":
        candidates = json.loads(args.candidates.read_text(encoding="utf-8"))["cases"]
        pilot = json.loads(args.pilot.read_text(encoding="utf-8"))["cases"]
        native_rows = []
        for path in args.native:
            report = json.loads(path.read_text(encoding="utf-8"))
            if report.get("status") != "pass":
                raise ValueError(f"Native report is not passing: {path}")
            native_rows.extend(report["cases"])
        corpus = lock_candidates(candidates, native_rows, {"development": 70, "holdout": 240},
                                 {row["candidate_id"] for row in pilot})
        if not any(row["candidate_id"] == "origin:insulated:1" and row["split"] == "development" for row in corpus["cases"]):
            raise ValueError("Mandatory development diagnostic is missing")
        corpus["provenance"] = {"candidate_sha256": file_sha256(args.candidates),
                                "pilot_sha256": file_sha256(args.pilot),
                                "native_sha256": {str(path): file_sha256(path) for path in args.native}}
        write_json(args.out, corpus)
        print(f"LOCKED development=70 holdout=240 excluded={len(corpus['excluded'])}")
    elif args.command == "prepare":
        corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
        selection = json.loads(args.selection.read_text(encoding="utf-8"))
        selected = {"cases": [row for row in corpus["cases"] if row["split"] == args.split]}
        rows = make_review_rows(selected, selection)
        if not rows:
            raise ValueError(f"No {args.split} cases")
        blocks = write_blind_blocks(rows, args.split, args.out_dir)
        manifest = {"schema": "lexiread-wsd-blind-review-v1", "split": args.split,
                    "corpus_sha256": file_sha256(args.corpus), "selection_sha256": file_sha256(args.selection),
                    "blind_to_predictions": True, "block_max_rows": 50, "blocks": blocks}
        write_json(args.out_dir / "manifest.json", manifest)
        print(f"BLIND REVIEW split={args.split} rows={len(rows)} blocks={len(blocks)}")
    else:
        if args.first_reviewer == args.second_reviewer:
            raise ValueError("Reviewers must be different")
        manifest = json.loads((args.source_dir / "manifest.json").read_text(encoding="utf-8"))
        if file_sha256(args.corpus) != manifest["corpus_sha256"]:
            raise ValueError("Corpus hash changed since blind review preparation")
        corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
        cases = indexed([row for row in corpus["cases"] if row["split"] == manifest["split"]], "corpus case")
        labels, review_blocks = [], []
        for block in manifest["blocks"]:
            source_path = args.source_dir / block["name"]
            if file_sha256(source_path) != block["sha256"]:
                raise ValueError(f"Blind source block hash changed: {source_path}")
            source_rows = read_csv(source_path)
            first_path, second_path = args.first_dir / block["name"], args.second_dir / block["name"]
            adjudication_path = args.adjudication_dir / block["name"] if args.adjudication_dir else None
            adjudication = read_csv(adjudication_path) if adjudication_path and adjudication_path.exists() else None
            if adjudication and (not args.adjudicator or args.adjudicator in {args.first_reviewer, args.second_reviewer}):
                raise ValueError("Adjudication requires a different named reviewer")
            labels.extend(validate_reviews(source_rows, read_csv(first_path), read_csv(second_path), adjudication))
            review_blocks.append({
                "source": block["name"], "source_sha256": block["sha256"],
                "first_sha256": file_sha256(first_path), "second_sha256": file_sha256(second_path),
                "adjudication_sha256": file_sha256(adjudication_path) if adjudication else None,
            })
        indexed(labels, "locked label")
        if {row["candidate_id"] for row in labels} != cases.keys():
            raise ValueError("Locked labels do not match corpus split")
        clear = require_review_gate(labels, manifest["split"])
        gate_name = "development-review-lock.json" if manifest["split"] == "development" else "final-review-lock.json"
        gate_path = args.out.parent / gate_name
        if args.out.exists() or gate_path.exists():
            raise FileExistsError("Refusing to overwrite a locked review or its gate")
        output = {"schema": "lexiread-wsd-reviewed-corpus-v1", "split": manifest["split"],
                  "corpus_sha256": manifest["corpus_sha256"], "review_protocol_sha256": file_sha256(args.source_dir / "manifest.json"),
                  "reviewers": {"first": args.first_reviewer, "second": args.second_reviewer, "adjudicator": args.adjudicator},
                  "review_blocks": review_blocks,
                  "cases": [dict(cases[row["candidate_id"]], label=row) for row in labels]}
        write_json(args.out, output)
        write_json(gate_path, {"schema": "lexiread-wsd-review-gate-v1", "split": manifest["split"],
                               "corpus_sha256": manifest["corpus_sha256"], "clear": clear,
                               "total": len(labels), "locked_sha256": file_sha256(args.out)})
        print(f"LOCKED REVIEWS split={manifest['split']} clear={clear} total={len(labels)}")


if __name__ == "__main__":
    main()
