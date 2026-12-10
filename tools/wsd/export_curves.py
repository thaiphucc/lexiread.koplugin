#!/usr/bin/env python3
"""Export descriptive final curves at thresholds fixed on development."""
import argparse
import csv
import json
from pathlib import Path

FIELDS = ("method", "thresholds", "clear_cases", "selected", "replacements", "replacement_correct",
          "prediction_coverage", "replacement_rate", "replacement_accuracy", "replacement_risk",
          "overall_accuracy", "wrong_to_right", "right_to_wrong")


def curve_rows(comparison):
    for method, record in sorted(comparison["methods"].items()):
        for point in record["risk_accuracy_coverage"]:
            metrics = point["metrics"]
            precision = metrics["replacement_accuracy"]
            yield {"method": method, "thresholds": json.dumps(point["thresholds"], sort_keys=True),
                   "clear_cases": metrics["cases"], "selected": metrics["selected"],
                   "replacements": metrics["replacements"], "replacement_correct": metrics["replacement_correct"],
                   "prediction_coverage": metrics["prediction_coverage"], "replacement_rate": metrics["replacement_rate"],
                   "replacement_accuracy": precision, "replacement_risk": 1 - precision if precision is not None else None,
                   "overall_accuracy": metrics["accuracy"], "wrong_to_right": metrics["wrong_to_right"],
                   "right_to_wrong": metrics["right_to_wrong"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    comparison = json.loads(args.comparison.read_text(encoding="utf-8"))
    rows = list(curve_rows(comparison))
    with args.out.open("x", encoding="utf-8", newline="") as destination:
        writer = csv.DictWriter(destination, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"WSD CURVES rows={len(rows)} descriptive_only=true")


if __name__ == "__main__":
    main()
