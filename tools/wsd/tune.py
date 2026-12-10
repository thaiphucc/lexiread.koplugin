#!/usr/bin/env python3
"""Tune independent confidence thresholds on locked development labels only."""
import argparse
import collections
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import indexed
from tools.wsd.score import require_development_path, source_hashes


def require_development(manifest):
    if manifest.get("split") != "development" or any(row.get("split") != "development" for row in manifest["cases"]):
        raise ValueError("Only development occurrences can be used for tuning")


def top_margin(ranking):
    if not isinstance(ranking, list) or not ranking:
        return None
    scores = [row["score"] for row in ranking]
    if any(not isinstance(score, (int, float)) or not math.isfinite(score) for score in scores):
        raise ValueError("Non-finite or non-numeric sense score")
    if any(scores[index] < scores[index + 1] for index in range(len(scores) - 1)):
        raise ValueError("Sense ranking is not sorted")
    return scores[0], scores[0] - (scores[1] if len(scores) > 1 else 0)


def evaluate(cases, predictions, config):
    labels, scored = indexed(cases, "development case"), indexed(predictions, "prediction")
    if labels.keys() != scored.keys():
        raise ValueError("Predictions do not match the development corpus")
    counts = collections.Counter()
    excluded = collections.Counter()
    reciprocal_rank = 0.0
    for identifier, case in labels.items():
        label = case["label"]
        if label["review_status"] in {"clear", "missing_sense"}:
            counts["candidate_coverage_denominator"] += 1
            if label["review_status"] == "clear":
                counts["candidate_covered"] += label.get("gold_sense_id") in (label.get("candidate_sense_ids") or [])
        if label["review_status"] != "clear":
            excluded[label["review_status"]] += 1
            continue
        if not isinstance(label.get("baseline_correct"), bool) or not label.get("gold_sense_id"):
            raise ValueError(f"Incomplete clear label: {identifier}")
        row = scored[identifier]
        ranking = row.get("ranking") or []
        margins = top_margin(ranking)
        gold = label["gold_sense_id"]
        baseline = label["baseline_correct"]
        counts["cases"] += 1
        counts["baseline_correct"] += baseline
        if ranking:
            counts["raw_ranked"] += 1
            counts["raw_top1_correct"] += ranking[0]["sense_id"] == gold
            ids = [sense["sense_id"] for sense in ranking]
            counts["raw_top3_correct"] += gold in ids[:3]
            if gold in ids:
                reciprocal_rank += 1 / (ids.index(gold) + 1)
        chosen = (not config.get("abstain", False) and margins is not None and margins[0] > 0
                  and margins[1] > 1e-12 * max(1, abs(margins[0]))
                  and margins[0] >= config["min_score"] and margins[1] >= config["min_margin"])
        if chosen:
            counts["selected"] += 1
            top = ranking[0]
            changed = top["gloss"] != case["native"]["baseline_gloss"]
            if changed:
                counts["replacements"] += 1
                correct = top["sense_id"] == gold
                counts["replacement_correct"] += correct
                counts["wrong_to_right"] += not baseline and correct
                counts["right_to_wrong"] += baseline and not correct
                counts["changed_still_wrong"] += not baseline and not correct
            else:
                counts["selected_same_gloss"] += 1
                correct = baseline
        else:
            counts["fallbacks"] += 1
            correct = baseline
        counts["after_correct"] += correct
    total, replacements = counts["cases"], counts["replacements"]
    result = {name: counts[name] for name in (
        "cases", "baseline_correct", "after_correct", "raw_ranked", "raw_top1_correct", "raw_top3_correct",
        "candidate_coverage_denominator", "candidate_covered", "selected", "selected_same_gloss", "replacements",
        "replacement_correct", "wrong_to_right", "right_to_wrong", "changed_still_wrong", "fallbacks")}
    result.update({"excluded": dict(excluded), "net_correct_delta": counts["after_correct"] - counts["baseline_correct"],
                   "baseline_accuracy": counts["baseline_correct"] / total if total else None,
                   "accuracy": counts["after_correct"] / total if total else None,
                   "raw_top1_accuracy": counts["raw_top1_correct"] / total if total else None,
                   "raw_top3_accuracy": counts["raw_top3_correct"] / total if total else None,
                   "mrr": reciprocal_rank / total if total else None,
                   "prediction_coverage": counts["selected"] / total if total else None,
                   "replacement_rate": replacements / total if total else None,
                   "replacement_accuracy": counts["replacement_correct"] / replacements if replacements else None})
    return result


def tune(cases, predictions):
    tops, margins = {0.0}, {0.0}
    for row in predictions:
        pair = top_margin(row.get("ranking") or [])
        if pair and pair[0] > 0 and pair[1] > 0:
            tops.add(pair[0])
            margins.add(pair[1])
    choices = [{"abstain": True}]
    choices.extend({"min_score": top, "min_margin": margin} for top in sorted(tops) for margin in sorted(margins))
    results = []
    for config in choices:
        metrics = evaluate(cases, predictions, config)
        results.append((config, metrics))
    def quality(item):
        config, metrics = item
        return (metrics["right_to_wrong"], -metrics["net_correct_delta"], metrics["changed_still_wrong"],
                -metrics["replacements"], config.get("min_score", 0), config.get("min_margin", 0))
    selected, selected_metrics = min(results, key=quality)
    by_coverage = {}
    for config, metrics in results:
        key = metrics["replacements"]
        if key not in by_coverage or quality((config, metrics)) < quality(by_coverage[key]):
            by_coverage[key] = (config, metrics)
    curves = [{"thresholds": config, "metrics": metrics} for _, (config, metrics) in sorted(by_coverage.items())]
    return {"selected_thresholds": selected, "selected_metrics": selected_metrics,
            "operating_points": curves, "threshold_combinations": len(choices)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--predictions-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    expected = ROOT / ".lexiread-local/wsd/annotations/development-locked.json"
    require_development_path(args.manifest, expected)
    if args.predictions_dir.resolve() != (ROOT / ".lexiread-local/wsd/development-predictions").resolve():
        raise ValueError("Only the development predictions directory is accepted")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    require_development(manifest)
    if args.out.exists():
        raise FileExistsError(f"Refusing to overwrite tuning results: {args.out}")
    manifest_sha = file_sha256(args.manifest)
    sources = source_hashes(ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
    results = {}
    for method in ("weighted_lesk", "weighted_signature_idf", "bm25", "tfidf_cosine", "collocation", "pos_filter"):
        path = args.predictions_dir / f"{method}.json"
        predictions = json.loads(path.read_text(encoding="utf-8"))
        if predictions.get("method") != method or predictions.get("manifest_sha256") != manifest_sha:
            raise ValueError(f"Prediction provenance mismatch: {path}")
        if predictions.get("config", {}).get("sources") != sources:
            raise ValueError(f"Scorer source changed since development predictions: {path}")
        results[method] = dict(tune(manifest["cases"], predictions["results"]), prediction_sha256=file_sha256(path))
    write_json(args.out, {"schema": "lexiread-wsd-development-tuning-v1", "manifest_sha256": manifest_sha,
                          "source_sha256": sources,
                          "ranking_rule": "minimize correct-to-wrong, then maximize net gain, then minimize changed-still-wrong",
                          "methods": results})
    print(f"WSD TUNING methods={len(results)} development_cases={len(manifest['cases'])}")


if __name__ == "__main__":
    main()
