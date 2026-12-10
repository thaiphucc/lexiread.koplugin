#!/usr/bin/env python3
"""Paired baseline/WSD evaluation with explicit abstention and replacement risk."""
import argparse
import collections
import json
import math
from pathlib import Path

try:
    from .sample import file_sha256, write_json
except ImportError:
    from sample import file_sha256, write_json


def indexed(rows, kind):
    result = {}
    for row in rows:
        identifier = row["candidate_id"]
        if identifier in result:
            raise ValueError(f"Duplicate {kind}: {identifier}")
        result[identifier] = row
    return result


def wilson(correct, total):
    if not total:
        return None
    z = 1.959963984540054
    ratio = correct / total
    denominator = 1 + z * z / total
    center = (ratio + z * z / (2 * total)) / denominator
    half = z * math.sqrt(ratio * (1 - ratio) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, center - half), min(1.0, center + half)]


def mcnemar_p(right_to_wrong, wrong_to_right):
    discordant = right_to_wrong + wrong_to_right
    if not discordant:
        return 1.0
    tail = sum(math.comb(discordant, index) for index in range(0, min(right_to_wrong, wrong_to_right) + 1)) / 2 ** discordant
    return min(1.0, 2 * tail)


def ranked_senses(prediction):
    scores = prediction.get("scores") or {}
    return sorted(scores, key=lambda sense: (-float(scores[sense]), sense))


def confidence(prediction):
    scores = sorted((float(value) for value in (prediction.get("scores") or {}).values()), reverse=True)
    if not scores:
        return None
    return scores[0], scores[0] - (scores[1] if len(scores) > 1 else 0)


def analyse(entries):
    clear = [row for row in entries if row["label"]["review_status"] == "clear"]
    total = len(entries)
    evaluated = len(clear)
    baseline_correct = sum(row["baseline_correct"] for row in clear)
    correct = sum(row["correct"] for row in clear)
    changed = [row for row in clear if row["changed"]]
    correct_changes = sum(row["correct"] for row in changed)
    selected = [row for row in clear if row["selected"]]
    raw_selected_correct = sum(row["selected_correct"] for row in selected)
    wrong_to_right = sum(not row["baseline_correct"] and row["correct"] for row in clear)
    right_to_wrong = sum(row["baseline_correct"] and not row["correct"] for row in clear)
    changed_wrong = sum(not row["baseline_correct"] and not row["correct"] for row in changed)
    top3 = 0
    reciprocal = 0.0
    for row in clear:
        try:
            rank = row["ranked"].index(row["gold_sense_id"]) + 1
        except ValueError:
            continue
        reciprocal += 1 / rank
        if rank <= 3:
            top3 += 1
    fallback = collections.Counter(row["fallback_reason"] for row in clear if not row["changed"])
    ordered = sorted(selected, key=lambda row: (row["confidence"][0], row["confidence"][1], row["candidate_id"]), reverse=True)
    curve = []
    index = 0
    while index < len(ordered):
        key = ordered[index]["confidence"]
        end = index + 1
        while end < len(ordered) and ordered[end]["confidence"] == key:
            end += 1
        group = ordered[:end]
        group_correct = sum(row["selected_correct"] for row in group)
        curve.append({
            "confidence": list(key), "coverage": len(group) / evaluated if evaluated else None,
            "selected": len(group), "correct": group_correct,
            "accuracy": group_correct / len(group),
            "risk": 1 - group_correct / len(group),
        })
        index = end
    available = sum(bool(row["label"]["candidate_sense_ids"]) and row["gold_sense_id"] in row["label"]["candidate_sense_ids"]
                    for row in clear)
    missing_sense = sum(row["label"]["review_status"] == "missing_sense" for row in entries)
    unclear = sum(row["label"]["review_status"] == "unclear" for row in entries)
    coverage_denominator = available + missing_sense
    return {
        "total": total,
        "evaluated": evaluated,
        "excluded": {"unclear": unclear, "missing_sense": missing_sense},
        "excluded_total": unclear + missing_sense,
        "candidate_coverage": {
            "available": available, "unclear_ignored": unclear, "definite_missing": missing_sense,
            "denominator": coverage_denominator,
            "rate": available / coverage_denominator if coverage_denominator else None,
        },
        "baseline_correct": baseline_correct,
        "correct": correct,
        "baseline_accuracy": baseline_correct / evaluated if evaluated else None,
        "raw_selected": len(selected),
        "raw_selected_correct": raw_selected_correct,
        "raw_top1_accuracy": raw_selected_correct / evaluated if evaluated else None,
        "raw_top1_accuracy_among_selected": raw_selected_correct / len(selected) if selected else None,
        "lesk_accuracy": correct / evaluated if evaluated else None,
        "accuracy_wilson_95": wilson(correct, evaluated),
        "net_accuracy_improvement": (correct - baseline_correct) / evaluated if evaluated else None,
        "prediction_coverage": len(selected) / evaluated if evaluated else None,
        "top3_accuracy": top3 / evaluated if evaluated else None,
        "mrr": reciprocal / evaluated if evaluated else None,
        "changed": len(changed),
        "correct_changes": correct_changes,
        "changed_accuracy": correct_changes / len(changed) if changed else None,
        "changed_accuracy_wilson_95": wilson(correct_changes, len(changed)),
        "replacement_rate": len(changed) / evaluated if evaluated else None,
        "wrong_to_right": wrong_to_right,
        "right_to_wrong": right_to_wrong,
        "changed_but_still_wrong": changed_wrong,
        "unchanged_correct": sum(row["baseline_correct"] and not row["changed"] for row in clear),
        "unchanged_wrong": sum(not row["baseline_correct"] and not row["changed"] for row in clear),
        "fallback_reasons": dict(sorted(fallback.items())),
        "accuracy_coverage_curve": curve,
        "mcnemar_exact_two_sided_p": mcnemar_p(right_to_wrong, wrong_to_right),
    }


def evaluate(corpus, gold, predictions):
    labels = indexed(gold.get("cases", []), "gold label")
    emitted = indexed(predictions.get("results", []), "prediction")
    locked_ids = {case["candidate_id"] for case in corpus.get("cases", [])}
    errors = [f"gold label outside corpus: {identifier}" for identifier in sorted(set(labels) - locked_ids)]
    errors.extend(f"prediction outside corpus: {identifier}" for identifier in sorted(set(emitted) - locked_ids))
    if errors:
        raise ValueError("; ".join(errors))
    entries = []
    for case in corpus.get("cases", []):
        identifier = case["candidate_id"]
        if identifier not in labels:
            errors.append(f"missing gold label: {identifier}")
            continue
        if identifier not in emitted:
            errors.append(f"missing prediction: {identifier}")
            continue
        label = labels[identifier]
        prediction = emitted[identifier]
        selected = prediction.get("status") == "selected"
        baseline = case["native"]["baseline_gloss"]
        gloss = prediction.get("gloss")
        sense = prediction.get("sense_id")
        if selected and (not sense or not gloss):
            errors.append(f"selected prediction lacks sense/gloss: {identifier}")
            continue
        if selected and sense not in label["candidate_sense_ids"]:
            errors.append(f"prediction sense outside candidates: {identifier}: {sense}")
            continue
        changed = selected and gloss != baseline
        baseline_correct = label["baseline_correct"]
        gold_sense_id = label["gold_sense_id"]
        selected_correct = selected and sense == gold_sense_id
        correct = selected_correct if changed else baseline_correct
        ranked = ranked_senses(prediction)
        entries.append({
            "candidate_id": identifier, "split": case["split"], "book": case["book"], "lemma": case["lemma"],
            "sense_count": len(label["candidate_sense_ids"]), "label": label, "prediction": prediction,
            "baseline_correct": baseline_correct, "gold_sense_id": gold_sense_id,
            "selected": selected, "selected_correct": selected_correct, "changed": changed,
            "correct": correct, "ranked": ranked,
            "fallback_reason": None if changed else ("same_gloss" if selected else prediction.get("status")),
            "confidence": confidence(prediction) if selected else None,
        })
    if errors:
        raise ValueError("; ".join(errors))

    splits = {}
    for split in sorted({entry["split"] for entry in entries}):
        rows = [entry for entry in entries if entry["split"] == split]
        report = analyse(rows)
        report["by_book"] = {book: analyse([row for row in rows if row["book"] == book])
                             for book in sorted({row["book"] for row in rows})}
        report["by_lemma"] = {lemma: analyse([row for row in rows if row["lemma"] == lemma])
                              for lemma in sorted({row["lemma"] for row in rows})}
        report["by_sense_count"] = {str(count): analyse([row for row in rows if row["sense_count"] == count])
                                    for count in sorted({row["sense_count"] for row in rows})}
        splits[split] = report
    holdout = splits.get("holdout", analyse([]))
    changed_accuracy_met = bool(holdout["changed"] >= 20 and holdout["changed_accuracy"] >= 0.90)
    change_count_met = bool(holdout["changed"] >= 20)
    gain_met = bool(holdout["net_accuracy_improvement"] is not None and holdout["net_accuracy_improvement"] >= 0.05)
    sufficient = holdout["evaluated"] >= 60 and holdout["changed"] >= 20
    decision = {
        "evaluated_minimum_met": holdout["evaluated"] >= 60,
        "changed_count_met": change_count_met,
        "changed_accuracy_met": changed_accuracy_met,
        "accuracy_gain_met": gain_met,
        "status": ("insufficient_evidence" if not sufficient
                   else "thresholds_met" if changed_accuracy_met and gain_met else "thresholds_not_met"),
    }
    return {"splits": splits, "decision": decision, "details": entries}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", choices=["run"])
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    actual_sha = file_sha256(args.corpus)
    if gold.get("corpus_sha256") and gold["corpus_sha256"] != actual_sha:
        raise ValueError("Gold labels are bound to another corpus")
    results = []
    prediction_hashes = {}
    for path in args.predictions:
        report = json.loads(path.read_text(encoding="utf-8"))
        results.extend(report.get("results", []))
        prediction_hashes[str(path)] = file_sha256(path)
    report = evaluate(corpus, gold, {"results": results})
    report["schema"] = "lexiread-lesk-quality-v1"
    report["source_sha256"] = {"corpus": actual_sha, "gold": file_sha256(args.gold), "predictions": prediction_hashes}
    report["decision"]["inputs"] = "30 development / 60 holdout targets; no threshold changes after review"
    write_json(args.out, report)
    for split, metrics in report["splits"].items():
        print("QUALITY", split, "evaluated", metrics["evaluated"], "changed", metrics["changed"],
              "changed_correct", metrics["correct_changes"], "net", metrics["net_accuracy_improvement"])
    print("QUALITY DECISION", report["decision"])


if __name__ == "__main__":
    main()
