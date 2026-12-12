#!/usr/bin/env python3
"""Build source-only IDF weights bound to a v2 WSD inventory."""
import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.lesk import build_senses
from tools.wsd import idf
from tools.wsd.inventory_v2 import _digest, _publish_chunks, _wordnet_records, build_inventory, inventory_sha256 as expected_inventory_sha256
from tools.wsd.score_v2 import runtime_normalizer_sha256


def _definitions(path):
    for node in _wordnet_records(path):
        if node.tag == "Synset":
            for definition in node.findall("Definition"):
                text = "".join(definition.itertext()).strip()
                if text:
                    yield text


def build_weights(wordnet, inventory, luajit):
    """Calculate IDF over pinned WordNet definitions, never evaluation text."""
    if not isinstance(inventory, dict) or not inventory.get("inventory_id"):
        raise ValueError("pinned inventory is required")
    expected_id = _digest({key: value for key, value in inventory.items() if key != "inventory_id"})
    if inventory["inventory_id"] != expected_id:
        raise ValueError("inventory identity mismatch")
    source_hash = build_senses.sha256(Path(wordnet))
    if source_hash != inventory.get("source_sha256"):
        raise ValueError("source hash mismatch")
    if runtime_normalizer_sha256() != inventory.get("normalizer_sha256"):
        raise ValueError("runtime normalizer hash mismatch")
    selected = {term for senses in inventory["entries"].values()
                for sense in senses for term in sense["signature"]}
    if not selected:
        raise ValueError("inventory has no signature terms")
    vocabulary = set(selected)
    for text in _definitions(wordnet):
        vocabulary.update(build_senses.TOKEN_RE.findall(text))
    normalized = idf.normalize_terms(vocabulary, luajit)
    terms = {normalized[term] for term in selected if normalized[term]}
    if not terms:
        raise ValueError("inventory has no normalized signature terms")
    frequencies = collections.Counter()
    document_count = 0
    for text in _definitions(wordnet):
        document_count += 1
        present = {normalized[term] for term in build_senses.TOKEN_RE.findall(text)}
        frequencies.update(present & terms)
    values, fallback = idf.calculate_weights(document_count, frequencies, terms)
    if build_senses.sha256(Path(wordnet)) != source_hash:
        raise ValueError("source hash changed during generation")
    weights = {
        "schema": "lexiread-wsd-weights-v2",
        "inventory_id": inventory["inventory_id"],
        "normalizer_sha256": inventory["normalizer_sha256"],
        "generation_source_sha256": inventory["generation_source_sha256"],
        "source_sha256": source_hash,
        "builder_sha256": hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "idf_source_sha256": hashlib.sha256(Path(idf.__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "document_count": document_count,
        "fallback_weight": round(fallback, 8),
        "values": {term: round(value, 8) for term, value in values.items()},
    }
    weights["weights_id"] = _digest(weights)
    return weights


def weights_chunks(weights):
    metadata = {key: value for key, value in weights.items() if key != "values"}
    metadata["values"] = {}
    yield ("-- Generated from pinned Open English WordNet definitions.\n"
           "local data = " + build_senses.lua(metadata) + "\n").encode("utf-8")
    batch = []
    for term, value in sorted(weights["values"].items()):
        batch.append(f"data.values[{build_senses.lua_string(term)}] = {build_senses.lua(value)}\n")
        if len(batch) == 64:
            yield ("do local function chunk()\n" + "".join(batch) + "end chunk() end\n").encode("utf-8")
            batch.clear()
    if batch:
        yield ("do local function chunk()\n" + "".join(batch) + "end chunk() end\n").encode("utf-8")
    yield b"return data\n"


def write_weights(path, weights, *, inventory, inventory_file, inventory_sha256, budget_bytes=None):
    """Write once and, when requested, enforce the combined two-file budget."""
    inventory_file = Path(inventory_file)
    actual_hash = build_senses.sha256(inventory_file)
    expected_bytes_hash = expected_inventory_sha256(inventory)
    if actual_hash != inventory_sha256 or actual_hash != expected_bytes_hash:
        raise ValueError("inventory artifact hash mismatch")
    if weights.get("inventory_id") != inventory.get("inventory_id"):
        raise ValueError("weights inventory identity mismatch")
    return _publish_chunks(path, weights_chunks(weights), budget_bytes=budget_bytes,
                           existing_bytes=inventory_file.stat().st_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wordnet", required=True, type=Path)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--stopwords", required=True, type=Path)
    parser.add_argument("--display-glosses", type=Path)
    parser.add_argument("--inventory-file", required=True, type=Path)
    parser.add_argument("--inventory-sha256", required=True)
    parser.add_argument("--luajit", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--budget-bytes", type=int)
    args = parser.parse_args()
    normalizer_hash = runtime_normalizer_sha256()
    inventory = build_inventory(args.wordnet, args.source_sha256,
                                json.loads(args.selection.read_text(encoding="utf-8")),
                                json.loads(args.stopwords.read_text(encoding="utf-8")), normalizer_hash,
                                display_glosses=json.loads(args.display_glosses.read_text(encoding="utf-8"))
                                if args.display_glosses else None)
    weights = build_weights(args.wordnet, inventory, args.luajit)
    artifact_hash = write_weights(args.out, weights, inventory=inventory, inventory_file=args.inventory_file,
                                  inventory_sha256=args.inventory_sha256, budget_bytes=args.budget_bytes)
    print(json.dumps({"weights_id": weights["weights_id"], "artifact_sha256": artifact_hash,
                      "documents": weights["document_count"], "terms": len(weights["values"])}, sort_keys=True))


if __name__ == "__main__":
    main()
