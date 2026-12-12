#!/usr/bin/env python3
"""Build the small runtime sense table from pinned Open English WordNet data."""
import argparse
import gzip
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

# Unsupported letters adjacent to a Latin word invalidate that whole word.
# Unicode general punctuation and NBSP are boundaries, as in the Lua scanner.
_LETTER = r"A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u0300-\u036f"
_ADJACENT = r"A-Za-z\u0080-\u009f\u00a1-\u00aa\u00ac-\u00ba\u00bc-\u1fff\u2060\u2070-\U0010ffff"
TOKEN_RE = re.compile(
    rf"(?<![{_ADJACENT}])(?<![{_ADJACENT}]['’])[{_LETTER}]+(?:['’][{_LETTER}]+)*"
    rf"(?![{_ADJACENT}]|['’][{_ADJACENT}])"
)
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
EXPECTED_WORDNET_SHA256 = "9ca6d1dcb75f822fdd66617f7d9da48142ace38dd544d6ad5e2feca1674ad3fe"


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def lua_string(value):
    return json.dumps(value, ensure_ascii=False).replace("\\/", "/")


def lua(value, indent=0):
    prefix = " " * indent
    if isinstance(value, str):
        return lua_string(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "{ " + ", ".join(lua(item) for item in value) + " }"
    if isinstance(value, dict):
        lines = ["{"]
        for key in sorted(value):
            lines.append(" " * (indent + 4) + "[" + lua_string(key) + "] = " + lua(value[key], indent + 4) + ",")
        lines.append(prefix + "}")
        return "\n".join(lines)
    raise TypeError(type(value))


def scan_wordnet(path, wanted):
    senses = {}
    synsets = {}
    with gzip.open(path, "rb") as source:
        for _, entry in ET.iterparse(source, events=("end",)):
            if entry.tag == "LexicalEntry":
                lemma = entry.find("Lemma")
                for sense in entry.findall("Sense"):
                    identifier = sense.attrib.get("id", "")
                    if identifier in wanted:
                        senses[identifier] = {
                            "synset": sense.attrib["synset"],
                            "lemma": lemma.attrib["writtenForm"] if lemma is not None else "",
                        }
                entry.clear()
            elif entry.tag == "Synset":
                synsets[entry.attrib["id"]] = {
                    "definition": (entry.findtext("Definition") or ""),
                    "examples": [(node.text or "") for node in entry.findall("Example")],
                }
                entry.clear()
    selected_synsets = {record["synset"] for record in senses.values()}
    synonyms = {identifier: [] for identifier in selected_synsets}
    with gzip.open(path, "rb") as source:
        for _, entry in ET.iterparse(source, events=("end",)):
            if entry.tag == "LexicalEntry":
                lemma = entry.find("Lemma")
                written = lemma.attrib["writtenForm"] if lemma is not None else ""
                for sense in entry.findall("Sense"):
                    synset = sense.attrib.get("synset")
                    if synset in synonyms and written not in synonyms[synset]:
                        synonyms[synset].append(written)
                entry.clear()
    return senses, synsets, synonyms


def signature(sense, synset, synonyms, stopwords):
    sources = synonyms + [synset["definition"]] + synset["examples"]
    result = []
    seen = set()
    for source in sources:
        for match in TOKEN_RE.finditer(source):
            token = match.group(0).translate(ASCII_LOWER).replace("’", "'").strip("'")
            if not token or token in stopwords or token in seen:
                continue
            seen.add(token)
            result.append(token)
    # Source lemmas and the definition precede examples; cap diagnostic
    # material deterministically without selecting tokens against book gold.
    return result[:24]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--wordnet", type=Path, required=True)
    parser.add_argument("--stopwords", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    actual_sha = sha256(args.wordnet)
    if actual_sha != EXPECTED_WORDNET_SHA256:
        raise SystemExit(f"WordNet SHA-256 mismatch: expected {EXPECTED_WORDNET_SHA256}, got {actual_sha}")
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    stopwords = [line.strip().lower() for line in args.stopwords.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.startswith("#")]
    if len(stopwords) != len(set(stopwords)):
        raise SystemExit("Duplicate stopword")
    wanted = {sense["id"] for entry in selection["entries"].values() for sense in entry}
    if len(selection["entries"]) != 32 or not 20 <= len(selection["entries"]) <= 40:
        raise SystemExit("The experiment requires exactly the preregistered 32 lemmas")
    senses, synsets, synonyms = scan_wordnet(args.wordnet, wanted)
    missing = wanted - senses.keys()
    if missing:
        raise SystemExit("Missing Open English WordNet senses: " + ", ".join(sorted(missing)))
    entries = {}
    for lemma in sorted(selection["entries"]):
        choices = selection["entries"][lemma]
        if not 1 <= len(choices) <= 4:
            raise SystemExit(f"{lemma}: expected 1–4 senses")
        if len({sense["id"] for sense in choices}) != len(choices):
            raise SystemExit(f"{lemma}: duplicate sense ID")
        rows = []
        for choice in choices:
            identifier = choice["id"]
            record = senses[identifier]
            if record["lemma"].lower().replace("’", "'") != lemma:
                raise SystemExit(f"{lemma}: sense {identifier} belongs to {record['lemma']}")
            tokens = signature(identifier, synsets[record["synset"]], synonyms[record["synset"]], set(stopwords))
            gloss = choice["gloss"].strip()
            if not gloss or len(gloss.encode("utf-8")) > 80:
                raise SystemExit(f"{lemma}/{identifier}: display gloss is empty or too long")
            rows.append({"id": identifier, "gloss": gloss, "signature": tokens,
                         "source_synset": record["synset"]})
        entries[lemma] = rows
    data = {
        "schema": "lexiread-lesk-runtime-v1",
        "source": selection["source"],
        "source_sha256": actual_sha,
        "stopwords": stopwords,
        "entries": entries,
    }
    header = """-- GENERATED by tools/lesk/build_senses.py; DO NOT EDIT.
-- Lexical data: Open English WordNet 2025, derived from Princeton WordNet.
-- Princeton WordNet license + Open English WordNet CC BY 4.0.
-- Attribution: Princeton WordNet and the Open English WordNet team.
-- License: https://raw.githubusercontent.com/globalwordnet/english-wordnet/2025-edition/LICENSE.md
-- Display glosses are short editorial abridgements; signatures come from
-- source lemmas, definitions, and examples. No book excerpts or gold labels.
"""
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.out.with_suffix(args.out.suffix + ".tmp")
    temporary.write_text(header + "return " + lua(data) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(args.out)
    print(f"LESK DATA lemmas={len(entries)} senses={sum(map(len, entries.values()))} "
          f"bytes={args.out.stat().st_size} source_sha256={actual_sha}")
    print("LESK DATA max_senses=" + str(max(map(len, entries.values())))
          + " max_signature=" + str(max(len(sense["signature"]) for row in entries.values() for sense in row)))


if __name__ == "__main__":
    main()
