#!/usr/bin/env python3
"""Build a source-pinned WSD inventory and count evaluated held-out lemmas."""
import argparse
import gzip
import hashlib
import json
import os
import itertools
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.lesk import build_senses

_HASH = re.compile(r"[0-9a-f]{64}\Z")
PRIVATE_ROOT = Path(__file__).resolve().parents[2] / ".lexiread-local"


def _safe_key(value):
    return isinstance(value, str) and bool(value) and not any(
        ord(char) < 32 or 127 <= ord(char) <= 159 for char in value
    )


def _digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def runtime_stopwords():
    """Read the generated stopword table actually loaded by the Lua runtime."""
    runtime = Path(__file__).resolve().parents[2] / "lexiread.koplugin/lexiread/lesk_data.lua"
    source = runtime.read_text(encoding="utf-8")
    match = re.search(r'^\s*\["stopwords"\]\s*=\s*\{([^\n}]*)\}', source, re.MULTILINE)
    if not match:
        raise ValueError("runtime stopword table is unavailable")
    values = json.loads("[" + match.group(1) + "]")
    if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
        raise ValueError("runtime stopword table is invalid")
    return values


def _wordnet_records(path):
    """Stream entries/synsets without retaining cleared nodes under the root."""
    with gzip.open(path, "rb") as stream:
        stack = []
        for event, node in ET.iterparse(stream, events=("start", "end")):
            if event == "start":
                stack.append(node)
                continue
            if node.tag in ("LexicalEntry", "Synset"):
                yield node
                if len(stack) > 1:
                    stack[-2].remove(node)
                node.clear()
            stack.pop()


def build_inventory(wordnet, expected_source_sha256, lemmas, stopwords, normalizer_sha256, *, display_glosses=None):
    """Generate source senses for explicit canonical headwords.

    Runtime aliases are independent of source headwords. An alias that is also
    a different source headword is ambiguous and cannot be guessed safely.
    Source and normalizer hashes are pinned before inventory construction.
    """
    if not isinstance(expected_source_sha256, str) or not _HASH.fullmatch(expected_source_sha256):
        raise ValueError("invalid source hash")
    if not isinstance(normalizer_sha256, str) or not _HASH.fullmatch(normalizer_sha256):
        raise ValueError("invalid normalizer hash")
    from tools.wsd.score_v2 import runtime_normalizer_sha256
    if normalizer_sha256 != runtime_normalizer_sha256():
        raise ValueError("runtime normalizer hash mismatch")
    source = Path(wordnet)
    actual = build_senses.sha256(source)
    if actual != expected_source_sha256:
        raise ValueError("source hash mismatch")
    if not isinstance(lemmas, dict) or not lemmas:
        raise ValueError("explicit lemma groups are required")
    aliases, headwords = {}, {}
    for canonical, group in lemmas.items():
        if not _safe_key(canonical) or not isinstance(group, dict):
            raise ValueError("invalid lemma group")
        headword, forms = group.get("headword"), group.get("aliases")
        if not _safe_key(headword) or not isinstance(forms, list):
            raise ValueError("explicit headword and aliases are required")
        if headword in headwords:
            raise ValueError("duplicate source headword")
        headwords[headword] = canonical
        for form in forms:
            if not _safe_key(form) or form in aliases or form in lemmas:
                raise ValueError("invalid or ambiguous lemma alias")
            aliases[form] = canonical
    if not isinstance(stopwords, list) or any(not isinstance(word, str) or not word for word in stopwords):
        raise ValueError("invalid stopwords")
    if len(set(stopwords)) != len(stopwords):
        raise ValueError("duplicate stopwords")
    if set(stopwords) != set(runtime_stopwords()):
        raise ValueError("runtime stopwords mismatch")

    selected = {canonical: [] for canonical in lemmas}
    positions, sense_synsets = {}, {}
    for node in _wordnet_records(source):
        if node.tag == "LexicalEntry":
            lemma = node.find("Lemma")
            form = lemma.get("writtenForm") if lemma is not None else None
            if form in aliases and (form not in headwords or aliases[form] != headwords[form]):
                raise ValueError("ambiguous alias is another source headword: " + form)
            if form in headwords:
                for sense in node.findall("Sense"):
                    identifier = sense.get("id")
                    if not identifier or identifier in positions:
                        raise ValueError("missing or duplicate source sense ID")
                    pos = lemma.get("partOfSpeech")
                    if not pos:
                        raise ValueError("missing source part of speech")
                    positions[identifier] = pos
                    synset = sense.get("synset")
                    if not synset:
                        raise ValueError("missing source synset")
                    sense_synsets[identifier] = synset
                    selected[headwords[form]].append(identifier)
    missing = sorted(lemma for lemma, ids in selected.items() if not ids)
    if missing:
        raise ValueError("missing source lemmas: " + ", ".join(missing))
    if display_glosses is None:
        display_glosses = {}
    if not isinstance(display_glosses, dict) or set(display_glosses) - set(positions):
        raise ValueError("approved display glosses must reference selected senses")
    required_synsets = set(sense_synsets.values())
    synsets, synonyms = {}, {identifier: [] for identifier in required_synsets}
    for node in _wordnet_records(source):
        if node.tag == "LexicalEntry":
            lemma = node.find("Lemma")
            form = lemma.get("writtenForm", "") if lemma is not None else ""
            for sense in node.findall("Sense"):
                synset = sense.get("synset")
                if synset in synonyms and form and form not in synonyms[synset]:
                    synonyms[synset].append(form)
        elif node.tag == "Synset":
            identifier = node.get("id")
            if identifier in required_synsets:
                synsets[identifier] = {
                    "definition": node.findtext("Definition") or "",
                    "examples": [item.text or "" for item in node.findall("Example")],
                    "pos": node.get("partOfSpeech"),
                }
    entries, omitted = {}, []
    stopword_set = set(stopwords)
    for lemma, identifiers in sorted(selected.items()):
        grouped = {}
        for identifier in identifiers:
            grouped.setdefault(sense_synsets[identifier], []).append(identifier)
        rows = []
        for synset_id, source_ids in grouped.items():
            identifier = source_ids[0]
            if synset_id not in synsets or not synsets[synset_id]["definition"]:
                raise ValueError("missing source definition for " + identifier)
            synset_pos = synsets[synset_id]["pos"]
            if not synset_pos or any(
                positions[sense_id] != synset_pos
                and {positions[sense_id], synset_pos} != {"a", "s"}
                for sense_id in source_ids
            ):
                raise ValueError("source part of speech mismatch for " + identifier)
            definition = synsets[synset_id]["definition"]
            approved = [display_glosses[sense_id] for sense_id in source_ids if sense_id in display_glosses]
            if any(not isinstance(value, str) for value in approved) or len(set(approved)) > 1:
                raise ValueError("invalid or conflicting approved display glosses")
            raw_display = approved[0] if approved else definition
            display = re.sub(r"[ \t\r\n\f\v]+", " ", raw_display.replace("\u00a0", " ")).strip(" ")
            if not display:
                raise ValueError("empty display gloss for " + identifier)
            if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in display):
                raise ValueError("display gloss contains a control character")
            if len(display.encode("utf-8")) > 160 or display.endswith(("...", "…")):
                if approved:
                    raise ValueError("approved display gloss is unpaintable")
                omitted.append({"id": identifier, "source_ids": source_ids, "source_synset": synset_id,
                                "source_definition": definition, "reason": "missing_bounded_display"})
                continue
            rows.append({
                "id": identifier,
                "source_ids": source_ids,
                "gloss": display,
                "display_source": "approved" if approved else "source_definition",
                "source_definition": definition,
                "signature": build_senses.signature(identifier, synsets[synset_id], synonyms[synset_id], stopword_set),
                "source_synset": synset_id,
                "pos": positions[identifier],
            })
        entries[lemma] = rows
    if build_senses.sha256(source) != actual:
        raise ValueError("source hash changed during inventory generation")
    generation = {
        "wordnet_sha256": actual,
        "selection_sha256": _digest(lemmas),
        "stopwords_sha256": _digest(stopwords),
        "display_glosses_sha256": _digest(display_glosses),
        "normalizer_sha256": normalizer_sha256,
        "generator_sha256": hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "signature_builder_sha256": hashlib.sha256(
            Path(build_senses.__file__).read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
    }
    inventory = {
        "schema": "lexiread-lesk-runtime-v2",
        "source": "Open English WordNet",
        "source_license": "Princeton WordNet License and Open English WordNet CC BY 4.0",
        "selection_sha256": generation["selection_sha256"],
        "stopwords_sha256": generation["stopwords_sha256"],
        "source_sha256": actual,
        "generation_source_sha256": _digest(generation),
        "generation": generation,
        "normalizer_sha256": normalizer_sha256,
        "stopwords": stopwords,
        "aliases": aliases,
        "display_glosses_sha256": generation["display_glosses_sha256"],
        "omitted_senses": omitted,
        "entries": entries,
    }
    inventory["inventory_id"] = _digest(inventory)
    return inventory


def inventory_stats(inventory):
    entries = inventory["entries"]
    return {"selected_lemmas": len(entries),
            "candidate_lemmas": sum(bool(senses) for senses in entries.values()),
            "senses": sum(len(senses) for senses in entries.values()),
            "omitted_senses": len(inventory.get("omitted_senses", []))}


def inventory_chunks(inventory):
    """Emit bounded Lua functions so large inventories avoid chunk limits."""
    metadata = {key: value for key, value in inventory.items()
                if key not in ("entries", "aliases", "omitted_senses")}
    metadata.update({"entries": {}, "aliases": {}, "omitted_sense_count": len(inventory["omitted_senses"])})
    yield ("-- Generated from Open English WordNet; retain its license and attribution.\n"
           "local data = " + build_senses.lua(metadata) + "\n").encode("utf-8")

    def assignments():
        for lemma, senses in sorted(inventory["entries"].items()):
            key = build_senses.lua_string(lemma)
            yield f"data.entries[{key}] = {{}}\n"
            for index, sense in enumerate(senses, 1):
                compact = {name: value for name, value in sense.items() if name != "source_definition"}
                yield f"data.entries[{key}][{index}] = {build_senses.lua(compact)}\n"
        for form, canonical in sorted(inventory["aliases"].items()):
            yield f"data.aliases[{build_senses.lua_string(form)}] = {build_senses.lua_string(canonical)}\n"

    batch = []
    for statement in assignments():
        batch.append(statement)
        if len(batch) == 64:
            yield ("do local function chunk()\n" + "".join(batch) + "end chunk() end\n").encode("utf-8")
            batch.clear()
    if batch:
        yield ("do local function chunk()\n" + "".join(batch) + "end chunk() end\n").encode("utf-8")
    yield b"return data\n"


def inventory_sha256(inventory):
    digest = hashlib.sha256()
    for chunk in inventory_chunks(inventory):
        digest.update(chunk)
    return digest.hexdigest()


def _stage_chunks(path, chunks, *, budget_bytes=None, existing_bytes=0):
    if budget_bytes is not None and (
        not isinstance(budget_bytes, int) or isinstance(budget_bytes, bool) or budget_bytes <= 0
    ):
        raise ValueError("invalid device budget")
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    digest, size = hashlib.sha256(), existing_bytes
    try:
        with os.fdopen(descriptor, "wb") as output:
            for chunk in chunks:
                size += len(chunk)
                if budget_bytes is not None and size > budget_bytes:
                    raise ValueError("artifact exceeds device budget")
                output.write(chunk)
                digest.update(chunk)
    except BaseException:
        os.unlink(temporary)
        raise
    return temporary, digest.hexdigest()


def _publish_chunks(path, chunks, *, budget_bytes=None, existing_bytes=0):
    """Stage, then atomically link without replacing another writer's file."""
    temporary, digest = _stage_chunks(path, chunks, budget_bytes=budget_bytes, existing_bytes=existing_bytes)
    try:
        os.link(temporary, path)
    finally:
        os.unlink(temporary)
    return digest


def write_inventory(path, inventory, *, budget_bytes=None):
    """Publish a complete runtime artifact once, with an optional byte cap."""
    return _publish_chunks(path, inventory_chunks(inventory), budget_bytes=budget_bytes)


def require_private_metadata(path, private_root):
    requested_root = Path(private_root)
    root = requested_root.resolve()
    if root != requested_root.parent.resolve() / requested_root.name:
        raise ValueError("private directory must not redirect outside its location")
    destination = Path(path).resolve()
    if destination == root or not destination.is_relative_to(root):
        raise ValueError("metadata must be inside the private directory")
    if not root.is_dir() or not destination.parent.is_dir():
        raise FileNotFoundError("private metadata directory does not exist")
    return destination


def write_inventory_bundle(path, metadata_path, inventory, *, budget_bytes=None):
    """Publish runtime and private metadata, then a completion marker."""
    path = Path(path)
    metadata_path = require_private_metadata(metadata_path, PRIVATE_ROOT)
    marker = Path(str(path) + ".complete.json")
    if len({path.resolve(), metadata_path, marker.resolve()}) != 3:
        raise ValueError("bundle output paths must be different")
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    metadata_chunks = itertools.chain((piece.encode("utf-8") for piece in encoder.iterencode(inventory)), (b"\n",))
    staged, published = [], []
    try:
        runtime_tmp, runtime_hash = _stage_chunks(path, inventory_chunks(inventory), budget_bytes=budget_bytes)
        staged.append(runtime_tmp)
        metadata_tmp, metadata_hash = _stage_chunks(metadata_path, metadata_chunks)
        staged.append(metadata_tmp)
        completion = {"schema": "lexiread-wsd-inventory-bundle-v2", "inventory_id": inventory["inventory_id"],
                      "runtime_sha256": runtime_hash, "metadata_sha256": metadata_hash}
        marker_bytes = (json.dumps(completion, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        marker_tmp, _ = _stage_chunks(marker, (marker_bytes,))
        staged.append(marker_tmp)
        for temporary, destination in ((runtime_tmp, path), (metadata_tmp, metadata_path), (marker_tmp, marker)):
            os.link(temporary, destination)
            published.append((temporary, destination))
    except BaseException:
        for temporary, destination in reversed(published):
            if destination.exists() and os.path.samefile(temporary, destination):
                os.unlink(destination)
        raise
    finally:
        for temporary in staged:
            os.unlink(temporary)
    return runtime_hash, metadata_hash


def validate_inventory_bundle(path, metadata_path, *, with_evidence=False):
    """Reject incomplete or changed bundles; a freeze receipt remains required."""
    path = Path(path)
    metadata_path = require_private_metadata(metadata_path, PRIVATE_ROOT)
    marker = Path(str(path) + ".complete.json")
    try:
        completion = json.loads(marker.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ValueError("inventory bundle completion marker is missing") from error
    if completion.get("schema") != "lexiread-wsd-inventory-bundle-v2":
        raise ValueError("invalid inventory bundle completion marker")
    metadata_bytes = metadata_path.read_bytes()
    if hashlib.sha256(metadata_bytes).hexdigest() != completion.get("metadata_sha256"):
        raise ValueError("inventory metadata hash mismatch")
    if build_senses.sha256(path) != completion.get("runtime_sha256"):
        raise ValueError("inventory runtime hash mismatch")
    inventory = json.loads(metadata_bytes)
    if inventory.get("inventory_id") != completion.get("inventory_id"):
        raise ValueError("inventory bundle identity mismatch")
    if inventory["inventory_id"] != _digest({key: value for key, value in inventory.items() if key != "inventory_id"}):
        raise ValueError("inventory metadata identity mismatch")
    if inventory_sha256(inventory) != completion["runtime_sha256"]:
        raise ValueError("runtime serialization does not match inventory metadata")
    return (inventory, completion) if with_evidence else inventory


def evaluated_coverage(report, inventory, *, minimum):
    """Count candidate-covered lemmas in the paired phase-2 final denominator.

    The caller must first verify the evaluator report and its freeze receipt.
    Inventory coverage is derived from the pinned entries and alias map, not
    caller-supplied judgeability or coverage flags.
    """
    if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum <= 0:
        raise ValueError("invalid coverage minimum")
    if report.get("phase") != 2 or report.get("split") != "final":
        raise ValueError("phase-2 final report is required")
    if not inventory.get("inventory_id") or report.get("inventory_id") != inventory["inventory_id"]:
        raise ValueError("inventory identity mismatch")
    universe = report.get("evaluation_universe")
    if not isinstance(universe, dict) or universe.get("schema") != "lexiread-wsd-evaluation-universe-v2":
        raise ValueError("paired evaluation universe is required")
    cases, case_ids = universe.get("cases"), universe.get("case_ids")
    if not isinstance(cases, list) or not isinstance(case_ids, list) or universe.get("denominator") != len(cases):
        raise ValueError("paired denominator does not reconcile")
    observed = [case.get("occurrence_id") for case in cases]
    if any(not isinstance(identifier, str) or not identifier for identifier in observed):
        raise ValueError("paired occurrence ID is required")
    if len(set(observed)) != len(observed) or len(case_ids) != len(observed) or set(case_ids) != set(observed):
        raise ValueError("paired occurrence IDs do not reconcile")
    entries, aliases = inventory.get("entries"), inventory.get("aliases")
    if not isinstance(entries, dict) or not isinstance(aliases, dict):
        raise ValueError("inventory entries and aliases are required")
    eligible, covered = set(), 0
    for case in cases:
        if "candidate_lemma" not in case:
            raise ValueError("authenticated scorer candidate lemma is required")
        canonical = case["candidate_lemma"]
        if canonical is None:
            continue
        if not isinstance(canonical, str) or not canonical:
            raise ValueError("invalid scorer candidate lemma")
        canonical = aliases.get(canonical, canonical)
        if canonical in entries and entries[canonical]:
            eligible.add(canonical)
            covered += 1
    result = {"distinct_lemmas": len(eligible), "covered_occurrences": covered,
              "paired_occurrences": len(cases), "minimum": minimum}
    if len(eligible) < minimum:
        raise ValueError(f"evaluated coverage {len(eligible)} is below {minimum}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wordnet", required=True, type=Path)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--selection", required=True, type=Path, help="JSON canonical headwords and runtime aliases")
    parser.add_argument("--stopwords", required=True, type=Path, help="JSON array pinned to runtime stopwords")
    parser.add_argument("--normalizer-sha256", required=True)
    parser.add_argument("--display-glosses", type=Path, help="approved sense-ID to bounded display-gloss mapping")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--metadata-out", type=Path, help="private full inventory JSON for annotation")
    parser.add_argument("--budget-bytes", type=int, help="limit a device subset; omit for offline inventory")
    args = parser.parse_args()
    if args.metadata_out:
        args.metadata_out = require_private_metadata(args.metadata_out, PRIVATE_ROOT)
    inventory = build_inventory(args.wordnet, args.source_sha256,
                                json.loads(args.selection.read_text(encoding="utf-8")),
                                json.loads(args.stopwords.read_text(encoding="utf-8")),
                                args.normalizer_sha256,
                                display_glosses=json.loads(args.display_glosses.read_text(encoding="utf-8"))
                                if args.display_glosses else None)
    if args.metadata_out:
        artifact_sha256, _ = write_inventory_bundle(args.out, args.metadata_out, inventory, budget_bytes=args.budget_bytes)
    else:
        artifact_sha256 = write_inventory(args.out, inventory, budget_bytes=args.budget_bytes)
    print(json.dumps({"inventory_id": inventory["inventory_id"], "artifact_sha256": artifact_sha256,
                      **inventory_stats(inventory)}, sort_keys=True))


if __name__ == "__main__":
    main()
