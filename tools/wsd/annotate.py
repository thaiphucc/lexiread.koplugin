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
from tools.lesk.review import fields as legacy_fields, RESPONSE, STATUSES
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.inventory_guard import validate_files
from tools.wsd.realized_split import validate_realized_split


def fields():
    result = legacy_fields()
    position = result.index("chapter")
    result[position:position] = ["surface", "target_byte"]
    result.insert(result.index("baseline_gloss"), "target_sentence")
    return result


def marked_sentence(sentence, surface, target_byte):
    if target_byte is None:
        return ""
    text = sentence.encode("utf-8")
    start = target_byte - 1
    end = start + len(surface.encode("utf-8"))
    return text[:start].decode("utf-8") + "⟦" + text[start:end].decode("utf-8") + "⟧" + text[end:].decode("utf-8")


def indexed(rows, name):
    result = {}
    for row in rows:
        identifier = row["candidate_id"]
        if identifier in result:
            raise ValueError(f"Duplicate {name}: {identifier}")
        result[identifier] = row
    return result


def sentence_key(text):
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def lock_candidates(candidates, native_rows, targets, observed_pilot, minimum_holdout_only=2,
                    pilot_sentences=(), excluded_ids=()):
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
            normalized = sentence_key(sentence)
            excerpt = sentence_key(row.get("offline_excerpt"))
            chapter = sentence_key(native.get("chapter"))
            if split == "holdout" and identifier in observed_pilot:
                raise ValueError(f"Observed pilot occurrence in holdout candidate pool: {identifier}")
            if identifier in excluded_ids:
                reason = "blindness_compromised"
            elif native.get("rendered") is not True:
                reason = native.get("miss_reason") or "not_rendered"
            elif not sentence or not native.get("baseline_gloss"):
                reason = "missing_native_context_or_gloss"
            elif native.get("target_byte") is None:
                reason = "missing_native_target"
            elif not excerpt or not normalized or not (excerpt in normalized or normalized in excerpt):
                reason = "native_context_mismatch"
            elif "project gutenberg" in chapter and "license" in chapter:
                reason = "gutenberg_license_boilerplate"
            elif split == "holdout" and normalized in pilot_sentences:
                reason = "observed_pilot_sentence"
            elif normalized in seen_sentences:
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
                seen_sentences.add(normalized)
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


def require_heldout_support(corpus_cases, labels, frozen_groups):
    development = {row["lemma"] for row in corpus_cases if row["split"] == "development"}
    heldout_cases = {row["candidate_id"]: row for row in corpus_cases if row["split"] == "holdout"}
    heldout = set(frozen_groups) - development
    clear_groups = {heldout_cases[row["candidate_id"]]["lemma"] for row in labels
                    if row["review_status"] == "clear"} & heldout
    if len(clear_groups) < 2:
        raise ValueError("Need clear labels in at least two held-out-only lemma groups")


def make_review_rows(corpus, selection):
    rows = []
    for case in corpus["cases"]:
        native = case["native"]
        row = {"candidate_id": case["candidate_id"], "split": case["split"], "book": case["book"],
               "lemma": case["lemma"], "surface": case["surface"],
               "target_byte": str(native["target_byte"]) if native.get("target_byte") is not None else "",
               "chapter": native.get("chapter") or "", "sentence": native["sentence"],
               "target_sentence": marked_sentence(native["sentence"], case["surface"], native.get("target_byte")),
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


def validate_reviewer_pair(block, first, second):
    for assignment in (first, second):
        if assignment["block"] != block["name"] or assignment["source_sha256"] != block["sha256"]:
            raise ValueError(f"Reviewer assignment does not bind source block: {block['name']}")
    if not first["reviewer"] or not second["reviewer"] or first["reviewer"] == second["reviewer"]:
        raise ValueError(f"Review block requires different reviewers: {block['name']}")


def validate_adjudicator(adjudication, first, second):
    reviewer = adjudication.get("reviewer")
    if not reviewer or reviewer in {first["reviewer"], second["reviewer"]}:
        raise ValueError("A different adjudicator is required")


def load_assignments(directory, protocol_sha):
    value = json.loads((directory / "reviewer-assignments.json").read_text(encoding="utf-8"))
    if value.get("blind_to_predictions") is not True or value.get("source_protocol_sha256") != protocol_sha:
        raise ValueError(f"Reviewer provenance does not bind the blind protocol: {directory}")
    result = {}
    for assignment in value["assignments"]:
        name = assignment["block"]
        if name in result:
            raise ValueError(f"Duplicate reviewer assignment: {name}")
        result[name] = assignment
    return result


def validate_answer_hash(assignment, path):
    if file_sha256(path) != assignment["answers_sha256"]:
        raise ValueError(f"Reviewer answer hash changed: {path}")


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
    lock.add_argument("--exclude-ids", type=Path)
    lock.add_argument("--out", type=Path, required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--corpus", type=Path, required=True)
    prepare.add_argument("--selection", type=Path, required=True)
    prepare.add_argument("--out-dir", type=Path, required=True)
    prepare.add_argument("--split", choices=["development", "holdout"], required=True)
    final = sub.add_parser("lock-reviews")
    final.add_argument("--first-answers-dir", type=Path, required=True)
    final.add_argument("--second-answers-dir", type=Path, required=True)
    final.add_argument("--adjudication-answers-dir", type=Path)
    final.add_argument("--split-metadata", type=Path)
    final.add_argument("--corpus", type=Path, required=True)
    final.add_argument("--source-dir", type=Path, required=True)
    final.add_argument("--first-dir", type=Path, required=True)
    final.add_argument("--second-dir", type=Path, required=True)
    final.add_argument("--adjudication-dir", type=Path)
    final.add_argument("--adjudication-source-dir", type=Path)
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
        excluded_ids = set(json.loads(args.exclude_ids.read_text(encoding="utf-8"))) if args.exclude_ids else set()
        pilot_sentences = {sentence_key(row.get("native", {}).get("sentence")) for row in pilot}
        corpus = lock_candidates(candidates, native_rows, {"development": 70, "holdout": 240},
                                 {row["candidate_id"] for row in pilot}, pilot_sentences=pilot_sentences,
                                 excluded_ids=excluded_ids)
        if not any(row["candidate_id"] == "origin:insulated:1" and row["split"] == "development" for row in corpus["cases"]):
            raise ValueError("Mandatory development diagnostic is missing")
        corpus["provenance"] = {"candidate_sha256": file_sha256(args.candidates),
                                "pilot_sha256": file_sha256(args.pilot),
                                "excluded_ids_sha256": file_sha256(args.exclude_ids) if args.exclude_ids else None,
                                "native_sha256": {str(path): file_sha256(path) for path in args.native}}
        write_json(args.out, corpus)
        print(f"LOCKED development=70 holdout=240 excluded={len(corpus['excluded'])}")
    elif args.command == "prepare":
        validate_files(args.selection, ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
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
        protocol_sha = file_sha256(args.source_dir / "manifest.json")
        first_assignments = load_assignments(args.first_dir, protocol_sha)
        second_assignments = load_assignments(args.second_dir, protocol_sha)
        adjudication_assignments = {}
        if args.adjudication_dir:
            if not args.adjudication_source_dir:
                raise ValueError("Adjudication source protocol is required")
            adjudication_protocol_path = args.adjudication_source_dir / "manifest.json"
            adjudication_protocol = json.loads(adjudication_protocol_path.read_text(encoding="utf-8"))
            if (adjudication_protocol.get("source_protocol_sha256") != protocol_sha
                    or adjudication_protocol.get("blind_to_predictions_and_prior_labels") is not True):
                raise ValueError("Adjudication source is not bound to the blind review protocol")
            adjudication_assignments = load_assignments(args.adjudication_dir, file_sha256(adjudication_protocol_path))
        labels, review_blocks = [], []
        for block in manifest["blocks"]:
            source_path = args.source_dir / block["name"]
            if file_sha256(source_path) != block["sha256"]:
                raise ValueError(f"Blind source block hash changed: {source_path}")
            source_rows = read_csv(source_path)
            first_path, second_path = args.first_dir / block["name"], args.second_dir / block["name"]
            first_assignment = first_assignments[block["name"]]
            second_assignment = second_assignments[block["name"]]
            validate_reviewer_pair(block, first_assignment, second_assignment)
            answer_name = Path(block["name"]).stem + ".json"
            validate_answer_hash(first_assignment, args.first_answers_dir / answer_name)
            validate_answer_hash(second_assignment, args.second_answers_dir / answer_name)
            if file_sha256(first_path) != first_assignment["output_sha256"] or file_sha256(second_path) != second_assignment["output_sha256"]:
                raise ValueError(f"Reviewer output hash changed: {block['name']}")
            adjudication_path = args.adjudication_dir / block["name"] if args.adjudication_dir else None
            adjudication = read_csv(adjudication_path) if adjudication_path and adjudication_path.exists() else None
            adjudicator = adjudication_assignments.get(block["name"]) if adjudication else None
            if adjudication:
                if not args.adjudicator or not adjudicator:
                    raise ValueError("Adjudication requires a named reviewer and provenance")
                validate_adjudicator(adjudicator, first_assignment, second_assignment)
                if not args.adjudication_answers_dir:
                    raise ValueError("Adjudication answer provenance is required")
                validate_answer_hash(adjudicator, args.adjudication_answers_dir / answer_name)
                if file_sha256(adjudication_path) != adjudicator["output_sha256"]:
                    raise ValueError(f"Adjudication output hash changed: {block['name']}")
            labels.extend(validate_reviews(source_rows, read_csv(first_path), read_csv(second_path), adjudication))
            review_blocks.append({
                "source": block["name"], "source_sha256": block["sha256"],
                "first_reviewer": first_assignment["reviewer"], "second_reviewer": second_assignment["reviewer"],
                "first_reviewer_type": first_assignment["reviewer_type"], "second_reviewer_type": second_assignment["reviewer_type"],
                "first_sha256": file_sha256(first_path), "second_sha256": file_sha256(second_path),
                "first_answer_sha256": first_assignment["answers_sha256"],
                "second_answer_sha256": second_assignment["answers_sha256"],
                "adjudication_answer_sha256": adjudicator["answers_sha256"] if adjudicator else None,
                "adjudication_sha256": file_sha256(adjudication_path) if adjudication else None,
                "adjudicator": adjudicator["reviewer"] if adjudicator else None,
            })
        indexed(labels, "locked label")
        if {row["candidate_id"] for row in labels} != cases.keys():
            raise ValueError("Locked labels do not match corpus split")
        clear = require_review_gate(labels, manifest["split"])
        if manifest["split"] == "holdout":
            if not args.split_metadata:
                raise ValueError("Frozen split metadata is required for held-out lemma support")
            split_metadata = json.loads(args.split_metadata.read_text(encoding="utf-8"))
            validate_realized_split(split_metadata, corpus, manifest["corpus_sha256"])
            require_heldout_support(corpus["cases"], labels, split_metadata["preregistered_heldout_only_lemmas"])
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
                               "candidate_sha256": corpus["provenance"]["candidate_sha256"],
                               "selection_sha256": manifest["selection_sha256"],
                               "split_metadata_sha256": file_sha256(args.split_metadata) if args.split_metadata else None,
                               "total": len(labels), "locked_sha256": file_sha256(args.out)})
        print(f"LOCKED REVIEWS split={manifest['split']} clear={clear} total={len(labels)}")


if __name__ == "__main__":
    main()
