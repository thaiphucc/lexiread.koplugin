#!/usr/bin/env python3
"""Build bounded IDF data from OEWN definitions, never evaluation contexts."""
import argparse
import collections
import gzip
import json
import math
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk import build_senses


def require_source_hash(actual, expected):
    if actual != expected:
        raise ValueError(f"WordNet SHA-256 mismatch: expected {expected}, got {actual}")


def calculate_weights(document_count, frequencies, terms):
    if document_count <= 0:
        raise ValueError("WordNet definition corpus is empty")
    fallback = math.log(document_count)
    weights = {}
    for term in sorted(terms):
        frequency = frequencies.get(term, 0)
        if frequency < 0 or frequency > document_count:
            raise ValueError(f"Invalid document frequency for {term!r}: {frequency}")
        weights[term] = math.log(document_count / frequency) if frequency else fallback
    return weights, fallback


def definitions(path):
    with gzip.open(path, "rb") as source:
        for _, node in ET.iterparse(source, events=("end",)):
            if node.tag == "Synset":
                for definition in node.findall("Definition"):
                    text = "".join(definition.itertext()).strip()
                    if text:
                        yield text
                node.clear()
            elif node.tag == "LexicalEntry":
                node.clear()


def normalize_terms(terms, luajit, mode="content"):
    ordered = sorted(terms)
    result = subprocess.run(
        [str(luajit), str(ROOT / "tools/wsd/normalize.lua"), str(ROOT), mode],
        input="".join(term + "\n" for term in ordered),
        text=True, encoding="utf-8", capture_output=True, check=True,
    )
    if not result.stdout.endswith("\n"):
        raise ValueError("Lua normalizer returned incomplete output")
    values = result.stdout.split("\n")[:-1]
    if len(values) != len(ordered):
        raise ValueError("Lua normalizer changed the token count")
    return dict(zip(ordered, values))


def signature_terms(selection, wordnet, stopwords):
    wanted = {sense["id"] for choices in selection["entries"].values() for sense in choices}
    senses, synsets, synonyms = build_senses.scan_wordnet(wordnet, wanted)
    missing = wanted - senses.keys()
    if missing:
        raise ValueError("Missing selected WordNet IDs: " + ", ".join(sorted(missing)))
    terms = set()
    for identifier in wanted:
        record = senses[identifier]
        terms.update(build_senses.signature(identifier, synsets[record["synset"]],
                                           synonyms[record["synset"]], stopwords))
    if not terms:
        raise ValueError("No selected signature terms")
    return terms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wordnet", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--selection", type=Path, default=ROOT / "tools/lesk/sense_selection.json")
    parser.add_argument("--stopwords", type=Path, default=ROOT / "tools/lesk/stopwords.txt")
    parser.add_argument("--senses", type=Path, default=ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
    parser.add_argument("--luajit", default="luajit")
    parser.add_argument("--budget-bytes", type=int, default=131072)
    args = parser.parse_args()
    source_hash = build_senses.sha256(args.wordnet)
    require_source_hash(source_hash, build_senses.EXPECTED_WORDNET_SHA256)
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    stopwords = {line.strip().lower() for line in args.stopwords.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")}
    selected = signature_terms(selection, args.wordnet, stopwords)
    vocabulary = set(selected)
    for text in definitions(args.wordnet):
        vocabulary.update(build_senses.TOKEN_RE.findall(text))
    normalized = normalize_terms(vocabulary, args.luajit)
    terms = {normalized[token] for token in selected if normalized[token]}
    frequencies = collections.Counter()
    document_count = 0
    for text in definitions(args.wordnet):
        document_count += 1
        present = {normalized[token] for token in build_senses.TOKEN_RE.findall(text)}
        frequencies.update(present & terms)
    weights, fallback = calculate_weights(document_count, frequencies, terms)
    data = {"document_count": document_count, "source_sha256": source_hash,
            "fallback_weight": round(fallback, 8),
            "values": {term: round(weight, 8) for term, weight in weights.items()}}
    source = ("-- GENERATED from Open English WordNet 2025 definitions; no evaluation contexts.\n"
              "-- Princeton WordNet License and CC BY 4.0; see tools/lesk/sense_selection.json.\n"
              "local data = " + build_senses.lua(data) + "\n"
              "function data.get(token) return data.values[token] or data.fallback_weight end\n"
              "return data\n")
    size = len(source.encode("utf-8"))
    sense_size = len(args.senses.read_bytes().replace(b"\r\n", b"\n"))
    if size + sense_size > args.budget_bytes:
        raise ValueError(f"Sense plus IDF data exceed budget: {sense_size} + {size} > {args.budget_bytes}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(source, encoding="utf-8", newline="\n")
    print(f"WSD IDF documents={document_count} terms={len(weights)} idf_bytes={size} "
          f"sense_bytes={sense_size} source_sha256={source_hash}")


if __name__ == "__main__":
    main()
