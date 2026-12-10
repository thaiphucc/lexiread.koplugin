#!/usr/bin/env python3
"""Build an alternative IDF from frozen sense signatures, not book contexts."""
import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk import build_senses
from tools.wsd.idf import calculate_weights, normalize_terms, require_source_hash


def signature_weights(documents):
    frequencies = collections.Counter()
    for terms in documents:
        frequencies.update(terms)
    return calculate_weights(len(documents), frequencies, frequencies.keys())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wordnet", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--luajit", required=True)
    parser.add_argument("--selection", type=Path, default=ROOT / "tools/lesk/sense_selection.json")
    parser.add_argument("--stopwords", type=Path, default=ROOT / "tools/lesk/stopwords.txt")
    parser.add_argument("--budget-bytes", type=int, default=131072)
    args = parser.parse_args()
    source_hash = build_senses.sha256(args.wordnet)
    require_source_hash(source_hash, build_senses.EXPECTED_WORDNET_SHA256)
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    stopwords = {line.strip().lower() for line in args.stopwords.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")}
    wanted = {sense["id"] for choices in selection["entries"].values() for sense in choices}
    senses, synsets, synonyms = build_senses.scan_wordnet(args.wordnet, wanted)
    missing = wanted - senses.keys()
    if missing:
        raise ValueError("Missing selected WordNet IDs: " + ", ".join(sorted(missing)))
    signatures = []
    for identifier in sorted(wanted):
        record = senses[identifier]
        signatures.append(build_senses.signature(identifier, synsets[record["synset"]], synonyms[record["synset"]], stopwords))
    normalized = normalize_terms({token for signature in signatures for token in signature}, args.luajit)
    documents = [{normalized[token] for token in signature if normalized[token]} for signature in signatures]
    weights, fallback = signature_weights(documents)
    data = {"document_count": len(documents), "source_sha256": source_hash,
            "source_scope": "selected_sense_signatures", "fallback_weight": round(fallback, 8),
            "values": {term: round(weight, 8) for term, weight in weights.items()}}
    output = ("-- GENERATED from the frozen Open English WordNet sense signatures only.\n"
              "-- Princeton WordNet License and CC BY 4.0; no book contexts or gold labels.\n"
              "local data = " + build_senses.lua(data) + "\n"
              "function data.get(token) return data.values[token] or data.fallback_weight end\n"
              "return data\n")
    size = len(output.encode("utf-8"))
    other = (ROOT / "lexiread.koplugin/lexiread/lesk_data.lua", ROOT / "lexiread.koplugin/lexiread/wsd_idf.lua",
             ROOT / "lexiread.koplugin/lexiread/wsd_collocations.lua")
    existing = sum(len(path.read_bytes().replace(b"\r\n", b"\n")) for path in other)
    if size + existing > args.budget_bytes:
        raise ValueError(f"Lexical data exceed budget: {existing} + {size} > {args.budget_bytes}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(output, encoding="utf-8", newline="\n")
    print(f"WSD SIGNATURE IDF documents={len(documents)} terms={len(weights)} bytes={size} combined_bytes={existing + size}")


if __name__ == "__main__":
    main()
