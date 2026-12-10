#!/usr/bin/env python3
"""Summarize matched development-page native observer benchmarks."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.percentiles import summarize
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.tune import top_margin

METHODS = ("tfidf_cosine", "weighted_lesk")
BOOKS = ("origin", "moby_dick")


def summarize_reports(reports):
    if not reports or any(report.get("status") != "pass" for report in reports):
        raise ValueError("All native reports must pass")
    if any(report["config"] != reports[0]["config"] for report in reports):
        raise ValueError("Native configuration differs between books")
    pages = [page for report in reports for page in report["pages"]]
    if any(len(page["scorer_ms"]) < 200 or len(page["trials"]) < 8 for page in pages):
        raise ValueError("Each page needs at least 200 warm rounds and eight A/B pairs")
    trials = [trial for page in pages for trial in page["trials"]]
    return {"pages": len(pages), "pairs": len(trials),
            "warm_scorer_ms": summarize(sample for page in pages for sample in page["scorer_ms"]),
            "context_ms": summarize(row["context_ms"] for row in trials),
            "scoring_ms": summarize(row["scoring_ms"] for row in trials),
            "added_ms": summarize(row["total_added_ms"] for row in trials),
            "paired_paint_delta_ms": summarize((row["pair_paint_delta_ms"] for row in trials), signed=True),
            "cold_module_load_ms": [report["resources"]["lesk_module_load_ms"] for report in reports],
            "heap_added_kib": [report["resources"]["lesk_heap_added_kib"] for report in reports],
            "after_page_heap_added_kib": [report["resources"].get("experiment_heap_added_kib") for report in reports]}


def compare_batch(native, batch, config):
    by_id = {row["candidate_id"]: row for row in batch}
    mismatches = []
    for row in native:
        ranking = by_id[row["candidate_id"]].get("ranking") or []
        pair = top_margin(ranking)
        selected = (pair and pair[0] > 0 and pair[1] > 1e-12 * max(1, abs(pair[0]))
                    and pair[0] >= config["min_score"] and pair[1] >= config["min_margin"])
        expected = ranking[0]["sense_id"] if selected else None
        actual = row.get("sense_id") if row["status"] == "selected" else None
        if actual != expected:
            mismatches.append(row["candidate_id"])
    if mismatches:
        raise ValueError("Native and batch decisions differ: " + ", ".join(mismatches))
    return len(native)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    local = ROOT / ".lexiread-local/wsd"
    if args.out.exists():
        raise FileExistsError(f"Refusing to overwrite native summary: {args.out}")
    tuning = json.loads((local / "development-tuning.json").read_text(encoding="utf-8"))
    result, common_config, common_ids = {}, None, None
    for method in METHODS:
        paths = [local / f"native-comparison/{method}/{book}/benchmark-{book}-development.json" for book in BOOKS]
        reports = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
        config = {key: value for key, value in reports[0]["config"].items() if not key.startswith("wsd_")}
        ids = [row["candidate_id"] for report in reports for row in report["results"]]
        if common_config is not None and (config != common_config or ids != common_ids):
            raise ValueError("Native candidates do not share the same pages and layout")
        common_config, common_ids = config, ids
        batch_path = local / f"development-predictions/{method}.json"
        batch = json.loads(batch_path.read_text(encoding="utf-8"))["results"]
        summary = summarize_reports(reports)
        summary["native_batch_matches"] = compare_batch([row for report in reports for row in report["results"]],
                                                          batch, tuning["methods"][method]["selected_thresholds"])
        summary["report_sha256"] = {str(path.relative_to(ROOT).as_posix()): file_sha256(path) for path in paths}
        result[method] = summary
    write_json(args.out, {"schema": "lexiread-wsd-native-comparison-v1", "desktop_only": True,
                          "physical_reader": "untested", "methods": result})
    print(f"WSD NATIVE SUMMARY methods={len(result)} pages={len(common_ids)}")


if __name__ == "__main__":
    main()
