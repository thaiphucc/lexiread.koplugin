#!/usr/bin/env python3
"""Select reproducible real-book candidates and lock native baseline cases."""
import argparse
import collections
import copy
import hashlib
import html
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
SEED = "lexiread-lesk-v1"
DEVELOPMENT_LEMMAS = {
    "insulate", "venture", "sobriety", "inheritance", "render", "allied", "hereafter", "obscure",
    "inferior", "savage", "prey", "wax", "graft", "tumbler", "stigma", "till", "latitude",
    "eminent", "monstrous", "lofty", "marvel", "tract", "fin", "endowment", "crust", "sober",
}
HOLDOUT_LEMMAS = {"affinity", "stratum", "liable", "sublime", "temper", "warrant"}
DEVELOPMENT_TARGET = 45
HOLDOUT_TARGET = 90
LOCKED_TARGETS = {"dev": 30, "holdout": 60}
DIAGNOSTIC = "origin:insulated:1"


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(serialized, encoding="utf-8", newline="\n")
    temporary.replace(path)
    path.with_suffix(path.suffix + ".sha256").write_text(file_sha256(path) + "\n", encoding="ascii")


def occurrence_ids(text, surfaces):
    """Return (lowercase surface, per-surface ordinal, text offset) in text order."""
    wanted = {surface.lower() for surface in surfaces}
    ordinals = collections.Counter()
    result = []
    for match in WORD_RE.finditer(text):
        surface = match.group(0).lower().replace("’", "'")
        if surface not in wanted:
            continue
        ordinals[surface] += 1
        result.append((surface, ordinals[surface], match.start()))
    return result


def excerpt(text, position, word_length):
    left = max(0, position - 320)
    right = min(len(text), position + word_length + 320)
    prefix = text[left:position]
    suffix = text[position + word_length:right]
    start = left + max(prefix.rfind(". "), prefix.rfind("? "), prefix.rfind("! ")) + 2
    if start < left + 2:
        start = left
    endpoints = [point for point in (suffix.find(". "), suffix.find("? "), suffix.find("! ")) if point >= 0]
    end = position + word_length + (min(endpoints) + 1 if endpoints else len(suffix))
    return re.sub(r"\s+", " ", text[start:end]).strip()


def book_chapters(path):
    with ZipFile(path) as archive:
        container = ET.fromstring(archive.read("META-INF/container.xml"))
        opf_path = container.find(".//{*}rootfile").attrib["full-path"]
        opf = ET.fromstring(archive.read(opf_path))
        base = PurePosixPath(opf_path).parent
        manifest = {item.attrib["id"]: item.attrib for item in opf.findall(".//{*}manifest/{*}item")}
        chapters = []
        for ref in opf.findall(".//{*}spine/{*}itemref"):
            item = manifest[ref.attrib["idref"]]
            if item.get("media-type") != "application/xhtml+xml":
                continue
            chapter = str(base / item["href"])
            source = archive.read(chapter).decode("utf-8")
            text = html.unescape(re.sub(r"<[^>]+>", " ", source))
            chapters.append((chapter, re.sub(r"\s+", " ", text)))
        return chapters


def priority_for(candidate_id):
    if candidate_id == DIAGNOSTIC:
        return "0" * 64
    return hashlib.sha256(f"{SEED}\0{candidate_id}".encode()).hexdigest()


def build_pool(inventory, books):
    pool = []
    for book, path in books.items():
        records = [row for row in inventory["lemmas"] if row["book"] == book
                   and row["canonical"] in DEVELOPMENT_LEMMAS | HOLDOUT_LEMMAS]
        surfaces = {row["surface"]: row["canonical"] for row in records}
        ordinals = collections.Counter()
        for chapter_spine, (chapter, text) in enumerate(book_chapters(path), 1):
            for surface, _, position in occurrence_ids(text, surfaces):
                ordinals[surface] += 1
                lemma = surfaces[surface]
                candidate_id = f"{book}:{surface}:{ordinals[surface]}"
                pool.append({
                    "candidate_id": candidate_id, "book": book, "lemma": lemma, "surface": surface,
                    "occurrence": ordinals[surface], "chapter_spine": chapter_spine,
                    "chapter_path": chapter, "offline_excerpt": excerpt(text, position, len(surface)),
                    "priority": priority_for(candidate_id),
                })
        mismatches = [f"{row['surface']} expected={row['count']} actual={ordinals[row['surface']]}"
                      for row in records if row["count"] != ordinals[row["surface"]]]
        if mismatches:
            raise ValueError(f"EPUB ordinal parity failed for {book}: " + "; ".join(mismatches))
    expected = {row["candidate_id"]: row for row in pool}
    if len(expected) != len(pool):
        raise ValueError("Duplicate candidate ID while extracting EPUBs")
    if DIAGNOSTIC not in expected:
        raise ValueError(f"Mandatory diagnostic occurrence missing: {DIAGNOSTIC}")
    return pool


def spread(records, split, target):
    groups = collections.defaultdict(list)
    for row in records:
        if row["lemma"] in (DEVELOPMENT_LEMMAS if split == "dev" else HOLDOUT_LEMMAS):
            groups[row["lemma"]].append(row)
    for rows in groups.values():
        rows.sort(key=lambda row: (row["priority"], row["candidate_id"]))
    selected = []
    seen_sentences = set()

    def take(row):
        selected.append(dict(row, planned_split=split))
        seen_sentences.add((row["book"], row["offline_excerpt"]))

    if split == "dev":
        diagnostic = next(row for rows in groups.values() for row in rows if row["candidate_id"] == DIAGNOSTIC)
        take(diagnostic)
        groups["insulate"] = [row for row in groups["insulate"] if row["candidate_id"] != DIAGNOSTIC]

    while len(selected) < target:
        progressed = False
        for lemma in sorted(groups):
            rows = groups[lemma]
            while rows:
                row = rows.pop(0)
                key = (row["book"], row["offline_excerpt"])
                if key in seen_sentences:
                    continue
                take(row)
                progressed = True
                break
            if len(selected) == target:
                break
        if not progressed:
            break
    if len(selected) != target:
        raise ValueError(f"{split} requires {target} candidates; only {len(selected)} unique rendered candidates possible")
    if len({row["candidate_id"] for row in selected}) != len(selected):
        raise ValueError("Candidate selection contains duplicate IDs")
    if split == "dev" and any(row["lemma"] in HOLDOUT_LEMMAS for row in selected):
        raise ValueError("Holdout-only lemma leaked into development")
    return selected


def select_candidates(pool):
    normalized = [dict(row, priority=priority_for(row["candidate_id"])) for row in pool]
    return spread(normalized, "dev", DEVELOPMENT_TARGET) + spread(normalized, "holdout", HOLDOUT_TARGET)


def lock_corpus(candidates, preregistration):
    output = {"schema": "lexiread-lesk-locked-corpus-v1", "config": copy.deepcopy(preregistration),
              "cases": [], "excluded": []}
    output["config"]["split_locked"] = True
    output["config"]["locked_targets"] = {"development": 30, "holdout": 60}
    seen_sentences = set()
    for split, wanted in (("dev", "development"), ("holdout", "holdout")):
        rows = sorted((row for row in candidates if row["planned_split"] == split),
                      key=lambda row: (row["priority"], row["candidate_id"]))
        count = 0
        for row in rows:
            native = row.get("native") or {}
            rendered = native.get("rendered") is True
            sentence = re.sub(r"\s+", " ", native.get("sentence") or "").strip()
            sentence_key = (row["book"], sentence)
            if not rendered or not sentence:
                reason = native.get("miss_reason") or ("missing_native_context" if rendered else "missing_native_record")
            elif sentence_key in seen_sentences:
                reason = "duplicate_native_sentence"
            elif count < LOCKED_TARGETS[split]:
                locked = {key: value for key, value in row.items() if key != "planned_split"}
                locked["split"] = wanted
                output["cases"].append(locked)
                seen_sentences.add(sentence_key)
                count += 1
                continue
            else:
                reason = "reserve_unneeded"
            output["excluded"].append({"candidate_id": row["candidate_id"], "split": wanted,
                                       "exclusion_reason": reason, "native": native})
        if count != LOCKED_TARGETS[split]:
            raise ValueError(f"{wanted} requires {LOCKED_TARGETS[split]} rendered cases; got {count}")
    if not any(row["candidate_id"] == DIAGNOSTIC and row["split"] == "development" for row in output["cases"]):
        raise ValueError("Locked corpus lost the mandatory development diagnostic")
    if {row["lemma"] for row in output["cases"] if row["split"] == "development"} & HOLDOUT_LEMMAS:
        raise ValueError("Locked corpus leaked a holdout-only lemma")
    return output


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    candidates = subparsers.add_parser("candidates")
    candidates.add_argument("--inventory", type=Path, required=True)
    candidates.add_argument("--config", type=Path, required=True)
    candidates.add_argument("--book", action="append", required=True)
    candidates.add_argument("--out", type=Path, required=True)
    lock = subparsers.add_parser("lock")
    lock.add_argument("--candidates", type=Path, required=True)
    lock.add_argument("--config", type=Path, required=True)
    lock.add_argument("--baseline", type=Path, action="append", required=True)
    lock.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "candidates":
        inventory = json.loads(args.inventory.read_text(encoding="utf-8"))
        books = dict(spec.split("=", 1) for spec in args.book)
        selected = select_candidates(build_pool(inventory, books))
        config = json.loads(args.config.read_text(encoding="utf-8"))
        output = {"schema": "lexiread-lesk-candidates-v1", "config": config,
                  "sources": inventory["sources"], "cases": selected}
        write_json(args.out, output)
        print(f"CANDIDATES total={len(selected)} dev=45 holdout=90 diagnostic={DIAGNOSTIC}")
    else:
        manifest = json.loads(args.candidates.read_text(encoding="utf-8"))
        native_by_id = {}
        for path in args.baseline:
            report = json.loads(path.read_text(encoding="utf-8"))
            for row in report["cases"]:
                identifier = row["candidate_id"]
                if identifier in native_by_id:
                    raise ValueError(f"Duplicate native baseline record: {identifier}")
                native_by_id[identifier] = row["native"]
        for row in manifest["cases"]:
            row["native"] = native_by_id.get(row["candidate_id"], {})
        config = json.loads(args.config.read_text(encoding="utf-8"))
        config["baseline_inputs"] = {str(path): file_sha256(path) for path in args.baseline}
        config["candidate_manifest_sha256"] = file_sha256(args.candidates)
        locked = lock_corpus(manifest["cases"], config)
        write_json(args.out, locked)
        print(f"LOCKED development=30 holdout=60 excluded={len(locked['excluded'])} "
              f"diagnostic={DIAGNOSTIC}")


if __name__ == "__main__":
    main()
