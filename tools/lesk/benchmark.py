#!/usr/bin/env python3
"""Combine KOReader native measurements without mixing cold and warm paths."""
import argparse
import collections
import json
import subprocess
from pathlib import Path

try:
    from .percentiles import summarize
    from .sample import file_sha256, write_json
except ImportError:
    from percentiles import summarize
    from sample import file_sha256, write_json


def flatten(groups, name):
    return [sample for group in groups for sample in group.get(name, [])]


def trial_values(reports, name):
    return [trial[name] for report in reports for page in report["pages"] for trial in page["trials"]]


def aggregate(reports):
    if not reports:
        raise ValueError("At least one passing report is required")
    for report in reports:
        if report.get("status") != "pass":
            raise ValueError(f"Report is not passing: {report.get('book')}:{report.get('status')}")
        for page in report["pages"]:
            if len(page["scorer_ms"]) < 200:
                raise ValueError("Each native page requires at least 200 warm scorer rounds")
        if report["config"] != reports[0]["config"]:
            raise ValueError("Native configuration drift; A/B reports must share the exact configuration")

    pages = [page for report in reports for page in report["pages"]]
    observer = collections.defaultdict(int)
    for page in pages:
        for key, value in page["observer_stats"].items():
            observer[key] += value
    return {
        "desktop_only": True,
        "physical_device_performance": "untested",
        "real_pages": len(pages),
        "config": reports[0]["config"],
        "cold": {
            "page_changes_count": len(pages),
            "open_ms": summarize(report["resources"]["open_ms"] for report in reports),
            "lesk_module_load_ms": summarize(report["resources"]["lesk_module_load_ms"] for report in reports),
            "context_extraction_ms": summarize(page["context_cold_ms"] for page in pages),
            "scoring_ms": summarize(page["scoring_cold_ms"] for page in pages),
        },
        "scorer_warm": summarize(flatten(pages, "scorer_ms")),
        "context_extraction": summarize(trial_values(reports, "context_ms")),
        "observed_scoring": summarize(trial_values(reports, "scoring_ms")),
        "observed_assessment": summarize(trial_values(reports, "total_added_ms")),
        "baseline_paint_ms": summarize(trial_values(reports, "baseline_paint_ms")),
        "lesk_paint_ms": summarize(trial_values(reports, "lesk_paint_ms")),
        "paired_paint_delta_ms": summarize(trial_values(reports, "pair_paint_delta_ms"), signed=True),
        "observer": dict(sorted(observer.items())),
        "memory": {
            "lesk_heap_added_kib_per_process": [report["resources"]["lesk_heap_added_kib"] for report in reports],
            "experiment_heap_added_kib_per_process": [report["resources"].get("experiment_heap_added_kib") for report in reports],
            "lesk_heap_after_gc_note": "Absolute heap is process-global; corpus/evidence allocation is separate from prototype modules.",
            "physical_device_memory": "untested",
        },
        "assessment_p95_note": "Desktop WSL only; the 2 ms target remains unverified on an ARM e-reader.",
    }


def shared_module_deltas(repo, baseline_commit):
    deltas = {}
    for relative in ("lexiread.koplugin/lexiread/context.lua", "lexiread.koplugin/lexiread/lookup.lua"):
        baseline = subprocess.check_output(["git", "-C", str(repo), "show", f"{baseline_commit}:{relative}"])
        deltas[relative] = len((repo / relative).read_bytes()) - len(baseline)
    return deltas


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("summarize", choices=["summarize"])
    parser.add_argument("--report", type=Path, action="append", required=True)
    parser.add_argument("--sense-data", type=Path, required=True)
    parser.add_argument("--runtime-module", type=Path, action="append", default=[])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--baseline-commit", default="0ccc074b15d01125dca82e0f065cb88297e1e35b")
    args = parser.parse_args()
    sources = {}
    reports = []
    for path in args.report:
        reports.append(json.loads(path.read_text(encoding="utf-8")))
        sources[str(path)] = file_sha256(path)
    result = aggregate(reports)
    result["schema"] = "lexiread-lesk-native-benchmark-v1"
    result["source_sha256"] = sources
    result["storage"] = {
        "sense_data_bytes": args.sense_data.stat().st_size,
        "prototype_new_module_bytes": sum(path.stat().st_size for path in args.runtime_module),
        "sense_data_budget_bytes": 131072,
        "sense_data_within_budget": args.sense_data.stat().st_size <= 131072,
    }
    shared_deltas = shared_module_deltas(args.repo, args.baseline_commit)
    result["storage"]["shared_module_delta_bytes"] = shared_deltas
    result["storage"]["runtime_incremental_bytes"] = (result["storage"]["sense_data_bytes"]
        + result["storage"]["prototype_new_module_bytes"] + sum(shared_deltas.values()))
    result["runtime_module_sha256"] = {str(path): file_sha256(path) for path in args.runtime_module}
    result["sense_data_sha256"] = file_sha256(args.sense_data)
    write_json(args.out, result)
    print("BENCHMARK", "real_pages", result["real_pages"], "scorer_runs", result["scorer_warm"]["count"],
        "assessment_p95_ms", result["observed_assessment"]["p95_ms"],
        "lesk_heap_added_kib", result["memory"]["lesk_heap_added_kib_per_process"],
        "sense_data_bytes", result["storage"]["sense_data_bytes"],
        "runtime_incremental_bytes", result["storage"]["runtime_incremental_bytes"], "desktop_only=true")


if __name__ == "__main__":
    main()
