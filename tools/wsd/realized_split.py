#!/usr/bin/env python3
"""Record both preregistered and realized unseen-lemma groups without labels."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk.sample import file_sha256, write_json


def realized_split(metadata, corpus, corpus_sha):
    if metadata["candidate_sha256"] != corpus["provenance"]["candidate_sha256"]:
        raise ValueError("Split metadata and corpus use different candidate pools")
    development = {row["lemma"] for row in corpus["cases"] if row["split"] == "development"}
    holdout = {row["lemma"] for row in corpus["cases"] if row["split"] == "holdout"}
    preregistered = set(metadata["heldout_only_lemmas"])
    actual = holdout - development
    return {**metadata, "schema": "lexiread-wsd-realized-split-v1", "corpus_sha256": corpus_sha,
            "preregistered_heldout_only_lemmas": sorted(preregistered),
            "heldout_only_lemmas": sorted(actual),
            "preregistered_without_holdout_coverage": sorted(preregistered - holdout),
            "additional_heldout_only_lemmas": sorted(actual - preregistered)}


def validate_realized_split(metadata, corpus, corpus_sha):
    source = {**metadata, "heldout_only_lemmas": metadata["preregistered_heldout_only_lemmas"]}
    expected = realized_split(source, corpus, corpus_sha)
    keys = ("schema", "corpus_sha256", "heldout_only_lemmas", "preregistered_heldout_only_lemmas",
            "preregistered_without_holdout_coverage", "additional_heldout_only_lemmas")
    if any(metadata.get(key) != expected[key] for key in keys):
        raise ValueError("Realized unseen-lemma metadata does not match the locked corpus")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(f"Refusing to overwrite realized split metadata: {args.out}")
    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    value = realized_split(metadata, corpus, file_sha256(args.corpus))
    write_json(args.out, value)
    print(f"WSD REALIZED SPLIT unseen={len(value['heldout_only_lemmas'])} missing_preregistered={len(value['preregistered_without_holdout_coverage'])}")


if __name__ == "__main__":
    main()
