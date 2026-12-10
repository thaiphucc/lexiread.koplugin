#!/usr/bin/env python3
"""Build bounded source-only lexical phrases; never read book contexts or labels."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.lesk import build_senses
from tools.wsd.idf import normalize_terms, require_source_hash


def extract_phrases(sources, lemma, content_keys, phrase_keys, maximum=8):
    result, seen = [], set()
    target = content_keys.get(lemma, lemma.lower())
    for source in sources:
        matches = list(build_senses.TOKEN_RE.finditer(source))
        for start in range(len(matches)):
            for width in (3, 2):
                part = matches[start:start + width]
                if len(part) != width:
                    continue
                if any(not source[left.end():right.start()].isspace() for left, right in zip(part, part[1:])):
                    continue
                raw = [match.group(0) for match in part]
                normalized = [content_keys[token] for token in raw]
                if target in normalized or sum(bool(token) for token in normalized) < 2:
                    continue
                phrase = tuple(phrase_keys[token] for token in raw)
                if phrase not in seen:
                    seen.add(phrase)
                    result.append(list(phrase))
                    if len(result) == maximum:
                        return result
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wordnet", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--luajit", required=True)
    parser.add_argument("--selection", type=Path, default=ROOT / "tools/lesk/sense_selection.json")
    parser.add_argument("--senses", type=Path, default=ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")
    parser.add_argument("--idf", type=Path, default=ROOT / "lexiread.koplugin/lexiread/wsd_idf.lua")
    parser.add_argument("--budget-bytes", type=int, default=131072)
    args = parser.parse_args()
    source_hash = build_senses.sha256(args.wordnet)
    require_source_hash(source_hash, build_senses.EXPECTED_WORDNET_SHA256)
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    wanted = {sense["id"] for choices in selection["entries"].values() for sense in choices}
    senses, synsets, _ = build_senses.scan_wordnet(args.wordnet, wanted)
    missing = wanted - senses.keys()
    if missing:
        raise ValueError("Missing selected WordNet IDs: " + ", ".join(sorted(missing)))
    sources, vocabulary = {}, set(selection["entries"])
    for identifier in sorted(wanted):
        record = senses[identifier]
        synset = synsets[record["synset"]]
        texts = [synset["definition"]] + synset["examples"]
        sources[identifier] = texts
        for text in texts:
            vocabulary.update(build_senses.TOKEN_RE.findall(text))
    content_keys = normalize_terms(vocabulary, args.luajit)
    phrase_keys = normalize_terms(vocabulary, args.luajit, "phrase")
    entries = {identifier: extract_phrases(sources[identifier], senses[identifier]["lemma"], content_keys, phrase_keys)
               for identifier in sorted(wanted)}
    data = {"schema": "lexiread-wsd-collocations-v1", "source_sha256": source_hash,
            "max_phrases_per_sense": 8, "entries": entries}
    output = ("-- GENERATED from Open English WordNet 2025 definitions and examples.\n"
              "-- Princeton WordNet License and CC BY 4.0; no evaluation contexts or labels.\n"
              "return " + build_senses.lua(data) + "\n")
    size = len(output.encode("utf-8"))
    existing = sum(len(path.read_bytes().replace(b"\r\n", b"\n")) for path in (args.senses, args.idf))
    if size + existing > args.budget_bytes:
        raise ValueError(f"Lexical data exceed budget: {existing} + {size} > {args.budget_bytes}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(output, encoding="utf-8", newline="\n")
    print(f"WSD PHRASES senses={len(entries)} phrases={sum(map(len, entries.values()))} "
          f"bytes={size} combined_bytes={existing + size} source_sha256={source_hash}")


if __name__ == "__main__":
    main()
