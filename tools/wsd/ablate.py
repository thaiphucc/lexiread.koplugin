#!/usr/bin/env python3
"""Evaluate a normalized lexical/POS/collocation hybrid on development only."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.score import require_development_path, source_hashes
from tools.wsd.tune import require_development, tune

COMPONENTS = ("tfidf_cosine", "pos_filter", "collocation")


def combine_predictions(components):
    if not components:
        raise ValueError("A hybrid needs at least one component")
    identifiers = [row["candidate_id"] for row in components[0]]
    if any([row["candidate_id"] for row in group] != identifiers for group in components):
        raise ValueError("Component occurrence IDs differ")
    combined = []
    for rows in zip(*components):
        scores, glosses = {}, {}
        for row in rows:
            ranking = row.get("ranking") or []
            maximum = max((item["score"] for item in ranking), default=0)
            for item in ranking:
                identifier = item["sense_id"]
                if identifier in glosses and glosses[identifier] != item["gloss"]:
                    raise ValueError("Component glosses disagree")
                glosses[identifier] = item["gloss"]
                scores[identifier] = scores.get(identifier, 0) + (item["score"] / maximum if maximum > 0 else 0)
        ranking = [{"sense_id": identifier, "gloss": glosses[identifier], "score": score / len(rows)}
                   for identifier, score in scores.items()]
        ranking.sort(key=lambda item: (-item["score"], item["sense_id"]))
        combined.append({"candidate_id": rows[0]["candidate_id"], "ranking": ranking})
    return combined


def hybrid_decision(results):
    baseline = results["tfidf_cosine"]["selected_metrics"]
    hybrid = results["all"]["selected_metrics"]
    return "hybrid" if (hybrid["net_correct_delta"] > baseline["net_correct_delta"]
                        and hybrid["right_to_wrong"] <= baseline["right_to_wrong"]) else "no_hybrid"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--predictions-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    local = ROOT / ".lexiread-local/wsd"
    require_development_path(args.manifest, local / "annotations/development-locked.json")
    if args.predictions_dir.resolve() != (local / "development-predictions").resolve():
        raise ValueError("Only development predictions are accepted")
    if args.out.resolve() != (local / "development-ablation.json").resolve() or args.out.exists():
        raise ValueError("Unexpected or already existing ablation output")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    require_development(manifest)
    manifest_sha = file_sha256(args.manifest)
    expected_sources = source_hashes(ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
    predictions, hashes = {}, {}
    for method in COMPONENTS:
        path = args.predictions_dir / f"{method}.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("method") != method or value.get("manifest_sha256") != manifest_sha or value.get("config", {}).get("sources") != expected_sources:
            raise ValueError(f"Development prediction provenance mismatch: {path}")
        predictions[method], hashes[method] = value["results"], file_sha256(path)
    combinations = {name: (name,) for name in COMPONENTS}
    combinations.update({"all": COMPONENTS, **{"without_" + name: tuple(item for item in COMPONENTS if item != name)
                                               for name in COMPONENTS}})
    results = {name: tune(manifest["cases"], predictions[methods[0]] if len(methods) == 1
                          else combine_predictions([predictions[component] for component in methods]))
               for name, methods in combinations.items()}
    output = {"schema": "lexiread-wsd-development-ablation-v1", "decision": hybrid_decision(results),
              "rule": "hybrid must improve development net correct over cosine without more correct-to-wrong cases",
              "normalization": "each component score divided by its per-occurrence maximum, then averaged",
              "manifest_sha256": manifest_sha, "source_sha256": expected_sources,
              "prediction_sha256": hashes, "components": list(COMPONENTS), "results": results}
    write_json(args.out, output)
    print(f"WSD ABLATION decision={output['decision']} combinations={len(results)}")


if __name__ == "__main__":
    main()
