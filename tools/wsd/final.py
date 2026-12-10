#!/usr/bin/env python3
"""Freeze development choices before scoring an independently reviewed final holdout."""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.compare import compare_method
from tools.wsd.score import METHODS, check_review_gates, run_lua, scoring_rows, source_hashes, validate_predictions


def freeze_configuration(tuning, development_gate, final_gate, sources, commit, ablation, heldout_lemmas):
    check_review_gates(development_gate, final_gate, development_gate.get("corpus_sha256"), tuning["manifest_sha256"])
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("A full source commit SHA is required")
    if ablation.get("decision") not in {"no_hybrid", "hybrid"}:
        raise ValueError("An explicit development hybrid decision is required")
    if ablation["decision"] == "hybrid" and "hybrid" not in METHODS:
        raise ValueError("The selected hybrid has no Lua batch implementation")
    if tuning.get("source_sha256") != sources:
        raise ValueError("Scorer source changed since development tuning")
    if ablation.get("manifest_sha256") != tuning["manifest_sha256"] or ablation.get("source_sha256") != sources:
        raise ValueError("Ablation provenance differs from development tuning")
    methods = {"dictionary_baseline": {"abstain": True},
               "simplified_lesk": {"min_score": 2, "min_margin": 1}}
    curves = {"dictionary_baseline": [], "simplified_lesk": [
        {"min_score": score, "min_margin": margin} for score in (1, 2, 3) for margin in (1, 2)]}
    for method in METHODS:
        if method in methods:
            continue
        record = tuning["methods"].get(method)
        if not record:
            raise ValueError(f"Missing development tuning for {method}")
        methods[method] = record["selected_thresholds"]
        curves[method] = [item["thresholds"] for item in record["operating_points"]]
    return {"schema": "lexiread-wsd-final-config-v1", "source_commit": commit,
            "source_sha256": sources, "corpus_sha256": final_gate["corpus_sha256"],
            "development_labels_sha256": development_gate["locked_sha256"],
            "final_labels_sha256": final_gate["locked_sha256"], "hybrid": ablation,
            "heldout_only_lemmas": sorted(heldout_lemmas), "methods": methods, "risk_curve_thresholds": curves}


def validate_source_hashes(root, sources):
    root = Path(root).resolve()
    for relative, expected in sources.items():
        path = (root / relative).resolve()
        if root not in path.parents:
            raise ValueError(f"Invalid source path: {relative}")
        if file_sha256(path) != expected:
            raise ValueError(f"Source hash changed after freeze: {relative}")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def require_path(path, expected):
    if Path(path).resolve() != Path(expected).resolve():
        raise ValueError(f"Unexpected experiment path: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--tuning", type=Path, required=True)
    freeze.add_argument("--ablation", type=Path, required=True)
    freeze.add_argument("--split-metadata", type=Path, required=True)
    freeze.add_argument("--source-commit", required=True)
    freeze.add_argument("--out", type=Path, required=True)
    final = sub.add_parser("evaluate")
    final.add_argument("--config", type=Path, required=True)
    final.add_argument("--manifest", type=Path, required=True)
    final.add_argument("--out-dir", type=Path, required=True)
    final.add_argument("--luajit", required=True)
    final.add_argument("--runtime", type=Path, required=True)
    args = parser.parse_args()
    local = ROOT / ".lexiread-local/wsd"
    annotation = local / "annotations"
    inventory = ROOT / "lexiread.koplugin/lexiread/lesk_data.lua"
    if args.command == "freeze":
        require_path(args.tuning, local / "development-tuning.json")
        require_path(args.ablation, local / "development-ablation.json")
        require_path(args.split_metadata, local / "split-metadata.json")
        require_path(args.out, local / "final-config.json")
        sidecar = args.out.with_suffix(args.out.suffix + ".sha256")
        if args.out.exists() or sidecar.exists():
            raise FileExistsError(f"Refusing to overwrite frozen configuration or hash: {args.out}")
        tuning, ablation = read_json(args.tuning), read_json(args.ablation)
        development_gate = read_json(annotation / "development-review-lock.json")
        final_gate = read_json(annotation / "final-review-lock.json")
        if file_sha256(annotation / "development-locked.json") != development_gate.get("locked_sha256"):
            raise ValueError("Development review lock no longer matches the labels")
        if file_sha256(annotation / "final-locked.json") != final_gate.get("locked_sha256"):
            raise ValueError("Final review lock no longer matches the labels")
        split = read_json(args.split_metadata)
        if split["candidate_sha256"] != development_gate.get("candidate_sha256") or split["candidate_sha256"] != final_gate.get("candidate_sha256"):
            raise ValueError("Split metadata does not match the reviewed candidate pool")
        if split.get("schema") != "lexiread-wsd-realized-split-v1" or split.get("corpus_sha256") != final_gate["corpus_sha256"]:
            raise ValueError("Realized split metadata does not match the final corpus")
        if final_gate.get("split_metadata_sha256") != file_sha256(args.split_metadata):
            raise ValueError("Frozen split metadata changed after final review")
        config = freeze_configuration(tuning, development_gate, final_gate, source_hashes(inventory), args.source_commit,
                                      ablation, split["heldout_only_lemmas"])
        config["tuning_sha256"] = file_sha256(args.tuning)
        config["ablation_sha256"] = file_sha256(args.ablation)
        config["split_metadata_sha256"] = file_sha256(args.split_metadata)
        write_json(args.out, config)
        sidecar.write_text(file_sha256(args.out) + "\n", encoding="ascii")
        print(f"WSD FROZEN methods={len(config['methods'])} source_commit={args.source_commit}")
    else:
        require_path(args.config, local / "final-config.json")
        require_path(args.manifest, annotation / "final-locked.json")
        require_path(args.out_dir, local / "final-results")
        config = read_json(args.config)
        expected_config_hash = args.config.with_suffix(args.config.suffix + ".sha256").read_text(encoding="ascii").strip()
        if file_sha256(args.config) != expected_config_hash:
            raise ValueError("Frozen configuration hash changed")
        validate_source_hashes(ROOT, config["source_sha256"])
        if file_sha256(args.manifest) != config["final_labels_sha256"]:
            raise ValueError("Final reviewed labels changed after freeze")
        manifest = read_json(args.manifest)
        if manifest.get("corpus_sha256") != config["corpus_sha256"]:
            raise ValueError("Final labels are bound to a different corpus")
        rows = scoring_rows(manifest, "holdout")
        results = run_lua(rows, args.luajit, args.runtime)
        predictions, metrics = {}, {}
        for method in METHODS:
            predictions[method] = results[method]
            validate_predictions(method, predictions[method], rows)
            metrics[method] = compare_method(manifest["cases"], predictions[method], config["methods"][method],
                                             set(config["heldout_only_lemmas"]), config["risk_curve_thresholds"][method])
            if method == "dictionary_baseline":
                for name in ("raw_top1_accuracy", "raw_top3_accuracy", "mrr"):
                    metrics[method]["overall"][name] = None
        if args.out_dir.exists():
            raise FileExistsError(f"Refusing to overwrite final results: {args.out_dir}")
        args.out_dir.mkdir(parents=True)
        for method in METHODS:
            write_json(args.out_dir / f"predictions-{method}.json", {"schema": "lexiread-wsd-final-predictions-v1",
                       "method": method, "frozen_config_sha256": expected_config_hash, "results": predictions[method]})
        write_json(args.out_dir / "comparison.json", {"schema": "lexiread-wsd-final-comparison-v1",
                   "frozen_config_sha256": expected_config_hash, "source_commit": config["source_commit"],
                   "final_labels_sha256": config["final_labels_sha256"],
                   "risk_curve_note": "Descriptive only: all threshold points were frozen on development before final evaluation.",
                   "methods": metrics})
        print(f"WSD FINAL methods={len(metrics)} occurrences={len(rows)}")


if __name__ == "__main__":
    main()
