#!/usr/bin/env python3
"""Score development occurrences only after both blind review gates are locked."""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json
from tools.wsd.annotate import indexed

METHODS = ("dictionary_baseline", "simplified_lesk", "weighted_lesk", "bm25", "tfidf_cosine")


def require_development_path(path, expected):
    if Path(path).resolve() != Path(expected).resolve():
        raise ValueError("Only the locked development manifest may be scored")


def check_review_gates(development, final, corpus_sha, development_sha):
    if not development or development.get("split") != "development" or development.get("clear", 0) < 60:
        raise ValueError("Development review gate is missing or incomplete")
    if not final or final.get("split") != "holdout" or final.get("clear", 0) < 200:
        raise ValueError("Final review gate is missing or incomplete")
    if development.get("corpus_sha256") != corpus_sha or final.get("corpus_sha256") != corpus_sha:
        raise ValueError("Review gates must bind the same corpus")
    if development.get("locked_sha256") != development_sha or not final.get("locked_sha256"):
        raise ValueError("Review gate does not bind the locked labels")


def development_rows(manifest):
    if manifest.get("split") != "development":
        raise ValueError("Only a development manifest may be scored")
    indexed(manifest["cases"], "development case")
    rows = []
    for case in manifest["cases"]:
        if case.get("split") != "development" or case.get("label", {}).get("review_status") not in {"clear", "unclear", "missing_sense"}:
            raise ValueError(f"Unexpected or unlocked development case: {case['candidate_id']}")
        native = case["native"]
        rows.append({"candidate_id": case["candidate_id"], "book": case["book"], "lemma": case["lemma"],
                     "surface": case["surface"], "sentence": native.get("sentence"),
                     "target_byte": native.get("target_byte"), "baseline_gloss": native["baseline_gloss"],
                     "locator": native.get("locator")})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["development"])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, default=ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--luajit", required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    args = parser.parse_args()
    expected = ROOT / ".lexiread-local/wsd/annotations/development-locked.json"
    require_development_path(args.manifest, expected)
    if args.inventory.resolve() != (ROOT / "lexiread.koplugin/lexiread/lesk_data.lua").resolve():
        raise ValueError("Only the frozen runtime sense inventory is accepted")
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    gate_dir = args.manifest.parent
    development_gate = json.loads((gate_dir / "development-review-lock.json").read_text(encoding="utf-8"))
    final_gate = json.loads((gate_dir / "final-review-lock.json").read_text(encoding="utf-8"))
    check_review_gates(development_gate, final_gate, manifest["corpus_sha256"], file_sha256(args.manifest))
    rows = development_rows(manifest)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    outputs = [args.out_dir / f"{method}.json" for method in METHODS]
    for output in outputs:
        if output.exists():
            raise FileExistsError(f"Refusing to overwrite predictions: {output}")
    with tempfile.TemporaryDirectory(prefix="lexiread-wsd-score-") as directory:
        lua_output = Path(directory) / "scores.json"
        command = [args.luajit, "-l", "setupkoenv", str(ROOT / "tools/wsd/score.lua"), str(ROOT), str(lua_output)]
        subprocess.run(command, input=json.dumps({"cases": rows}, ensure_ascii=False), text=True,
                       encoding="utf-8", cwd=args.runtime, check=True)
        results = json.loads(lua_output.read_text(encoding="utf-8"))
    expected_ids = [row["candidate_id"] for row in rows]
    source_paths = [ROOT / "lexiread.koplugin/lexiread/lesk.lua", args.inventory,
                    ROOT / "lexiread.koplugin/lexiread/wsd_idf.lua", ROOT / "tools/wsd/score.lua"]
    source_paths.extend(sorted((ROOT / "lexiread.koplugin/lexiread/wsd").glob("*.lua")))
    sources = {str(path.relative_to(ROOT)): file_sha256(path) for path in source_paths}
    for method, output in zip(METHODS, outputs):
        predictions = results[method]
        if [row["candidate_id"] for row in predictions] != expected_ids:
            raise ValueError(f"{method} predictions do not match development IDs")
        for prediction in predictions:
            if prediction.get("ranking") == {}:
                prediction["ranking"] = []
            if method == "dictionary_baseline" and prediction.get("gloss") != prediction["baseline_gloss"]:
                raise ValueError("Dictionary baseline changed")
        config = {"method": method, "window_tokens": 10, "max_bytes": 512, "sources": sources,
                  "bm25": {"k1": 1.5, "b": 0.75, "query_tf": "raw", "document_tf": "unique"}}
        config_sha = hashlib.sha256(json.dumps(config, sort_keys=True).encode("utf-8")).hexdigest()
        write_json(output, {"schema": "lexiread-wsd-development-predictions-v1", "method": method,
                            "config": config, "config_sha256": config_sha,
                            "manifest_sha256": file_sha256(args.manifest), "results": predictions})
    print(f"WSD DEVELOPMENT SCORES methods={len(METHODS)} cases={len(rows)}")


if __name__ == "__main__":
    main()
