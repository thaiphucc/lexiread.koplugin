#!/usr/bin/env python3
"""Compare WSD predictions against paired baseline outcomes and explicit exclusions."""
import collections
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.evaluate import mcnemar_p
from tools.wsd.annotate import indexed
from tools.wsd.tune import evaluate

POS = {"1": "noun", "2": "verb", "3": "adjective", "4": "adverb", "5": "adjective"}


def group_metrics(cases, predictions, config, key):
    grouped = collections.defaultdict(list)
    by_id = indexed(predictions, "prediction")
    for row in cases:
        grouped[key(row)].append(row)
    return {name: evaluate(rows, [by_id[row["candidate_id"]] for row in rows], config)
            for name, rows in sorted(grouped.items())}


def pos_group(case):
    identifier = case["label"].get("gold_sense_id") or ""
    match = re.search(r"__([1-5])\.", identifier)
    return POS[match.group(1)] if match else "unknown"


def context_group(case):
    length = len((case["native"].get("sentence") or "").split())
    return "short (≤12 words)" if length <= 12 else "medium (13–30 words)" if length <= 30 else "long (>30 words)"


def compare_method(cases, predictions, config, heldout_lemmas, operating_points=()):
    overall = evaluate(cases, predictions, config)
    if overall["after_correct"] != overall["baseline_correct"] + overall["wrong_to_right"] - overall["right_to_wrong"]:
        raise ValueError("Paired accuracy transitions do not reconcile")
    heldout = [row for row in cases if row["lemma"] in heldout_lemmas]
    by_id = indexed(predictions, "prediction")
    heldout_predictions = [by_id[row["candidate_id"]] for row in heldout]
    curves = [{"thresholds": thresholds, "metrics": evaluate(cases, predictions, thresholds)}
              for thresholds in operating_points]
    return {"overall": overall,
            "mcnemar_exact_p": mcnemar_p(overall["right_to_wrong"], overall["wrong_to_right"]),
            "discordant_pairs": overall["right_to_wrong"] + overall["wrong_to_right"],
            "heldout_lemmas": evaluate(heldout, heldout_predictions, config),
            "by_book": group_metrics(cases, predictions, config, lambda row: row["book"]),
            "by_lemma": group_metrics(cases, predictions, config, lambda row: row["lemma"]),
            "by_pos": group_metrics(cases, predictions, config, pos_group),
            "by_sense_count": group_metrics(cases, predictions, config,
                                             lambda row: str(len(row["label"].get("candidate_sense_ids", [])))),
            "by_context_length": group_metrics(cases, predictions, config, context_group),
            "risk_accuracy_coverage": curves}
