#!/usr/bin/env python3
"""Build LexiRead's deterministic, source-labelled difficulty database.

The plugin runtime never downloads or parses source data.  Build-time inputs
are pinned by ``word_label_sources.json`` and verified before use.  The only
non-stdlib build dependency is ``msgpack==1.1.2`` for wordfreq's cBpack.

Usage:
    python3 tools/build_word_labels.py --sources DIRECTORY --output FILE \
        [--fetch] [--without-cefrj] [--advanced-cutoff 340|345|350]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import urllib.request
from collections import defaultdict
from pathlib import Path
try:  # Support both ``python -m tools.build_word_labels`` and direct CLI use.
    from tools.word_label_inputs import normalize_key
except ImportError:  # pragma: no cover - exercised by direct script invocation
    from word_label_inputs import normalize_key


def _source_modules():
    """Import parsers only for a real build, keeping policy importable alone."""
    try:
        from tools.word_label_inputs import cefr, frequency, levels, prevalence, wordnet
    except ImportError:  # pragma: no cover - direct CLI invocation
        from word_label_inputs import cefr, frequency, levels, prevalence, wordnet
    return cefr, frequency, levels, prevalence, wordnet

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name("word_label_sources.json")
SCHEMA_VERSION = 1
BAND_POLICY = "l2-v1-cefr-v1-zipf-v1"
LEXICAL_POS = ("noun", "verb", "adjective", "adverb")
BASES = frozenset({"cefr", "l2", "zipf", "common_guard"})

SCHEMA = """
CREATE TABLE entries(
    word TEXT PRIMARY KEY COLLATE NOCASE,
    cefr INTEGER NULL CHECK (cefr IS NULL OR cefr BETWEEN 1 AND 6),
    zipf_x100 INTEGER NULL CHECK (zipf_x100 IS NULL OR zipf_x100 BETWEEN 0 AND 900),
    l2_accuracy REAL NULL CHECK (l2_accuracy IS NULL OR l2_accuracy BETWEEN 0 AND 1),
    l2_nobs INTEGER NULL CHECK (l2_nobs IS NULL OR l2_nobs > 0),
    l2_rank INTEGER NULL,
    l2_level INTEGER NULL CHECK (l2_level IS NULL OR l2_level BETWEEN 1 AND 20),
    l1_accuracy REAL NULL CHECK (l1_accuracy IS NULL OR l1_accuracy BETWEEN 0 AND 1),
    band INTEGER NOT NULL CHECK (band BETWEEN 1 AND 6),
    band_basis TEXT NOT NULL CHECK (band_basis IN ('cefr','l2','zipf','common_guard')),
    specialist INTEGER NOT NULL CHECK (specialist IN (0,1))
);
CREATE TABLE forms(
    surface TEXT PRIMARY KEY COLLATE NOCASE,
    word TEXT NOT NULL COLLATE NOCASE REFERENCES entries(word),
    zipf_x100 INTEGER NULL CHECK (zipf_x100 IS NULL OR zipf_x100 BETWEEN 0 AND 900),
    l2_accuracy REAL NULL CHECK (l2_accuracy IS NULL OR l2_accuracy BETWEEN 0 AND 1),
    l2_nobs INTEGER NULL CHECK (l2_nobs IS NULL OR l2_nobs > 0),
    l2_rank INTEGER NULL,
    l2_level INTEGER NULL CHECK (l2_level IS NULL OR l2_level BETWEEN 1 AND 20),
    l1_accuracy REAL NULL CHECK (l1_accuracy IS NULL OR l1_accuracy BETWEEN 0 AND 1),
    band INTEGER NOT NULL CHECK (band BETWEEN 1 AND 6),
    band_basis TEXT NOT NULL CHECK (band_basis IN ('cefr','l2','zipf','common_guard')),
    specialist INTEGER NOT NULL CHECK (specialist IN (0,1))
);
CREATE TABLE cefr_evidence(
    word TEXT NOT NULL COLLATE NOCASE,
    pos TEXT NOT NULL,
    level INTEGER NOT NULL CHECK (level BETWEEN 1 AND 6),
    source TEXT NOT NULL CHECK (source IN ('cefrj','octanove')),
    PRIMARY KEY (word,pos,level,source)
);
CREATE TABLE topic_evidence(
    word TEXT NOT NULL COLLATE NOCASE,
    synset TEXT NOT NULL,
    topic_synset TEXT NOT NULL,
    PRIMARY KEY (word,synset,topic_synset)
);
CREATE TABLE l2_evidence(
    spelling TEXT PRIMARY KEY COLLATE NOCASE,
    accuracy REAL NOT NULL CHECK (accuracy BETWEEN 0 AND 1),
    nobs INTEGER NOT NULL CHECK (nobs > 0),
    rank_L2 INTEGER,
    l2_level INTEGER CHECK (l2_level IS NULL OR l2_level BETWEEN 1 AND 20),
    acc_L1 REAL CHECK (acc_L1 IS NULL OR acc_L1 BETWEEN 0 AND 1)
);
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX entries_word_lookup ON entries(word, band, specialist);
CREATE INDEX forms_word_lookup ON forms(word, surface, band, specialist);
CREATE INDEX cefr_evidence_word ON cefr_evidence(word);
CREATE INDEX topic_evidence_word ON topic_evidence(word);
"""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest() -> dict:
    with MANIFEST.open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    if manifest.get("schema") != 1 or not isinstance(manifest.get("sources"), dict):
        raise ValueError("unsupported word-label source manifest")
    return manifest


def verify_sources(directory: Path, without_cefrj: bool = False) -> dict[str, Path]:
    """Return verified source paths; missing/mismatched inputs are fatal."""
    manifest = load_manifest()
    paths: dict[str, Path] = {}
    for key, meta in sorted(manifest["sources"].items()):
        if key == "cefrj" and without_cefrj:
            continue
        path = directory / meta["filename"]
        if not path.is_file():
            raise FileNotFoundError(f"missing pinned source {key}: {path}")
        actual = sha256_file(path)
        if actual != meta["sha256"]:
            raise ValueError(
                f"{key} SHA-256 mismatch: expected {meta['sha256']}, got {actual}"
            )
        paths[key] = path
    return paths


def fetch_sources(directory: Path) -> None:
    """Fetch only manifest-pinned inputs; publish each only after hash matches."""
    directory.mkdir(parents=True, exist_ok=True)
    for key, meta in sorted(load_manifest()["sources"].items()):
        target = directory / meta["filename"]
        request = urllib.request.Request(
            meta["url"], headers={"User-Agent": "LexiRead-word-label-builder/1"}
        )
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = response.read()
        actual = hashlib.sha256(payload).hexdigest()
        if actual != meta["sha256"]:
            raise ValueError(
                f"{key} SHA-256 mismatch: expected {meta['sha256']}, got {actual}"
            )
        fd, temporary = tempfile.mkstemp(prefix=f".{key}.", dir=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
            os.replace(temporary, target)
        except BaseException:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            raise
        print(f"verified {key}: {target}")


def zipf_band(zipf_x100: int, advanced_cutoff: int) -> int:
    if zipf_x100 >= 500:
        return 1
    if zipf_x100 >= 425:
        return 2
    if zipf_x100 >= 390:
        return 3
    if zipf_x100 >= advanced_cutoff:
        return 4
    if zipf_x100 >= 260:
        return 5
    return 6


def l2_band(accuracy: float) -> int:
    if accuracy >= 0.995:
        return 1
    if accuracy >= 0.980:
        return 2
    if accuracy >= 0.950:
        return 3
    if accuracy >= 0.900:
        return 4
    if accuracy >= 0.700:
        return 5
    return 6


def assign_band(cefr, zipf_x100, l2_accuracy, l2_nobs, advanced_cutoff):
    """Return ``(band, basis)`` or ``None``; never treat unlabeled as C2."""
    reliable_l2 = (
        l2_accuracy is not None and l2_nobs is not None and l2_nobs >= 100
    )
    if reliable_l2:
        band = l2_band(l2_accuracy)
        # CEFR prevents an L2 advanced label from promoting a word that is
        # independently B2 or easier. L2 still differentiates non-advanced
        # bands, matching the approved oracle (e.g. bang=4, briefly=4).
        if cefr is not None and cefr <= 4 and band >= 5:
            band = min(band, cefr)
        return band, "l2"
    if cefr is not None:
        if cefr >= 5 and zipf_x100 is not None and zipf_x100 >= 450:
            return zipf_band(zipf_x100, advanced_cutoff), "common_guard"
        return cefr, "cefr"
    if zipf_x100 is not None:
        return zipf_band(zipf_x100, advanced_cutoff), "zipf"
    return None


_MORPHY_RULES = None


def _morphy_rules(pos):
    """Use OEWN's own Morphy table; do not maintain a second rule set."""
    global _MORPHY_RULES
    if _MORPHY_RULES is None:
        try:
            from tools.word_label_inputs.wordnet import MORPHY_RULES
        except ImportError:  # pragma: no cover - direct script invocation
            from word_label_inputs.wordnet import MORPHY_RULES
        _MORPHY_RULES = MORPHY_RULES
    return _MORPHY_RULES.get(pos, ())


def morphy_candidates(surface: str, pos: str) -> set[str]:
    """Generate only candidates permitted by OEWN's documented Morphy rules."""
    if not surface or pos == "adverb":
        return set()
    candidates = set()
    for suffix, ending in _morphy_rules(pos):
        if len(surface) <= len(suffix) or not surface.endswith(suffix):
            continue
        candidate = surface[:-len(suffix)] + ending
        if candidate != surface and normalize_key(candidate) == candidate:
            candidates.add(candidate)
    return candidates


def derive_aliases(surfaces, target_words, target_pos, exceptions):
    """Map an unambiguous surface alias to a CEFR/OEWN canonical headword.

    ``exceptions`` maps ``(surface, pos)`` to canonical candidates.  An exact
    target headword wins and is never replaced by an alias.  A POS with an
    exception uses only that list; Morphy is applied only when no exception
    exists for that POS.
    """
    aliases: dict[str, str] = {}
    targets = set(target_words)
    for raw in sorted(set(surfaces)):
        surface = normalize_key(raw)
        if not surface or surface in targets:
            continue
        candidates: set[str] = set()
        for pos in LEXICAL_POS:
            pos_targets = target_pos.get(pos) or set()
            if not pos_targets:
                continue
            if (surface, pos) in exceptions:
                pos_candidates = set(exceptions[(surface, pos)])
            else:
                pos_candidates = morphy_candidates(surface, pos)
            candidates.update(pos_candidates & pos_targets)
        if len(candidates) == 1:
            aliases[surface] = next(iter(candidates))
    return aliases


def _normalized_values(values, normalizer=normalize_key):
    result = {}
    for raw, value in (values or {}).items():
        key = normalizer(raw)
        if not key:
            continue
        if key not in result:
            result[key] = value
        elif isinstance(value, (int, float)) and isinstance(result[key], (int, float)):
            result[key] = max(result[key], value)
    return result


def _l2_parts(value):
    if len(value) == 4:
        accuracy, nobs, rank, l1 = value
        return accuracy, nobs, rank, None, l1
    if len(value) == 5:
        accuracy, nobs, rank, level, l1 = value
        return accuracy, nobs, rank, level, l1
    raise ValueError(f"invalid L2 row: {value!r}")


def _norm_l2(values):
    result = {}
    for raw, value in (values or {}).items():
        key = normalize_key(raw)
        if not key:
            continue
        parts = _l2_parts(value)
        if key not in result or raw == key:
            result[key] = parts
    return result


def _norm_levels(values):
    result = {}
    for raw, value in (values or {}).items():
        key = normalize_key(raw)
        if key and key not in result:
            result[key] = int(value)
    return result


def _select_l2(surface, surface_l2, canonical_l2, reliable_only=False):
    if surface_l2 is not None and (
        not reliable_only or (surface_l2[1] is not None and surface_l2[1] >= 100)
    ):
        return surface_l2
    return canonical_l2


def build_database(output, *, cefr_rows, frequency, aliases, topics, l2, levels,
                   sources, advanced_cutoff, distribution, without_cefrj=False,
                   oewn_entries=None):
    """Build the labels DB atomically from already parsed source data.

    ``aliases`` maps surface to a canonical word, or to ``None`` for an
    explicitly ambiguous candidate.  ``l2`` values are
    ``(accuracy,nobs,rank_L2,acc_L1)``; a five-item form may include
    ``l2_level`` for tests.  ``oewn_entries`` maps canonical words to their
    lexical POS sets.
    """
    if advanced_cutoff not in (340, 345, 350):
        raise ValueError("advanced_cutoff must be 340, 345 or 350")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    cefr_by_word: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    cefr_level: dict[str, int] = {}
    for raw_word, pos, level, source in cefr_rows:
        word = normalize_key(raw_word)
        if not word or pos not in LEXICAL_POS and pos not in {
            "determiner", "pronoun", "preposition", "conjunction", "number",
            "modal auxiliary", "be-verb", "do-verb", "have-verb",
            "infinitive-to", "interjection",
        }:
            continue
        if not 1 <= int(level) <= 6 or source not in {"cefrj", "octanove"}:
            raise ValueError(f"invalid CEFR row: {(raw_word, pos, level, source)!r}")
        row = (pos, int(level), source)
        if row not in cefr_by_word[word]:
            cefr_by_word[word].append(row)
        cefr_level[word] = max(cefr_level.get(word, 0), int(level))

    oewn_entries = {
        normalize_key(word): set(poses)
        for word, poses in (oewn_entries or {}).items() if normalize_key(word)
    }
    freq = _normalized_values(frequency)
    l2_all = _norm_l2(l2)
    level_all = _norm_levels(levels)
    # L2 supplies aliases and bands; only CEFR/OEWN headwords become entries.
    # A bare wordfreq or L2 surface must not become an independent headword.
    target_words = set(cefr_level) | set(oewn_entries)
    target_pos = {
        pos: {word for word, poses in oewn_entries.items() if pos in poses}
        for pos in LEXICAL_POS
    }

    # Keep the source's L2 record for every normalized spelling. The runtime
    # label table remains CEFR/OEWN-led unless L2 directly labels the word.
    l2_evidence = {}
    for spelling in sorted(l2_all):
        accuracy, nobs, rank, embedded_level, l1 = l2_all[spelling]
        if nobs is None or nobs <= 0:
            raise ValueError(f"L2 nobs must be positive for {spelling}")
        l2_evidence[spelling] = (
            accuracy, nobs, rank,
            embedded_level if embedded_level is not None else level_all.get(spelling),
            l1,
        )

    topic_map: dict[str, list[tuple[str, str]]] = {}
    specialist_words = set()
    for raw_word, rows in (topics or {}).items():
        word = normalize_key(raw_word)
        if not word:
            continue
        clean = sorted({(str(synset), str(topic)) for synset, topic in rows})
        if clean:
            topic_map[word] = clean
            specialist_words.add(word)

    entry_rows = []
    entry_info = {}
    for word in sorted(target_words):
        cefr = cefr_level.get(word)
        zipf = freq.get(word)
        own_l2 = l2_all.get(word)
        if cefr is None and zipf is None and own_l2 is None:
            continue
        accuracy, nobs, rank, embedded_level, l1 = own_l2 or (None, None, None, None, None)
        level = embedded_level if embedded_level is not None else level_all.get(word)
        assigned = assign_band(cefr, zipf, accuracy, nobs, advanced_cutoff)
        if assigned is None:
            continue
        band, basis = assigned
        specialist = 1 if word in specialist_words else 0
        entry_rows.append((
            word, cefr, zipf, accuracy, nobs, rank, level, l1, band, basis, specialist,
        ))
        entry_info[word] = {
            "cefr": cefr, "zipf": zipf, "l2": own_l2,
            "level": level, "l1": l1, "band": band, "basis": basis,
            "specialist": specialist,
        }

    form_rows = []
    for word in sorted(entry_info):
        info = entry_info[word]
        accuracy, nobs, rank, level, l1 = info["l2"] or (None, None, None, None, None)
        form_rows.append((
            word, word, info["zipf"], accuracy, nobs, rank,
            info["level"], info["l1"], info["band"], info["basis"], info["specialist"],
        ))

    for raw_surface, raw_canonical in sorted((aliases or {}).items()):
        surface = normalize_key(raw_surface)
        canonical = normalize_key(raw_canonical) if raw_canonical else None
        if not surface or not canonical or surface == canonical:
            continue
        if surface in target_words:
            continue  # an exact headword wins over an alias
        info = entry_info.get(canonical)
        if info is None:
            continue  # never write an alias without a canonical entry
        surface_zipf = freq.get(surface)
        surface_l2 = l2_all.get(surface)
        selected_l2 = _select_l2(surface, surface_l2, info["l2"], reliable_only=True)
        accuracy, nobs, rank, embedded_level, l1 = selected_l2 or (None, None, None, None, None)
        if selected_l2 is surface_l2 and surface_l2 is not None:
            level = embedded_level if embedded_level is not None else level_all.get(surface)
            if level is None:
                level = info["level"]
        else:
            level = info["level"]
            l1 = info["l1"]
        effective_zipf = surface_zipf
        if effective_zipf is None:
            effective_zipf = info["zipf"]
        elif info["zipf"] is not None:
            effective_zipf = max(effective_zipf, info["zipf"])
        assigned = assign_band(info["cefr"], effective_zipf, accuracy, nobs, advanced_cutoff)
        if assigned is None:
            continue
        band, basis = assigned
        form_rows.append((
            surface, canonical, surface_zipf, accuracy, nobs, rank, level, l1,
            band, basis, info["specialist"],
        ))

    form_rows.sort(key=lambda row: row[0])
    if len({row[0] for row in form_rows}) != len(form_rows):
        raise ValueError("duplicate surface forms")

    meta = {
        "schema": str(SCHEMA_VERSION),
        "version": str(SCHEMA_VERSION),
        "band_policy": BAND_POLICY,
        "distribution": distribution,
        "advanced_cutoff": str(advanced_cutoff),
        "cefr_mode": "without_cefrj" if without_cefrj else "with_cefrj",
        "entries": str(len(entry_rows)),
        "forms": str(len(form_rows)),
        "l2_evidence": str(len(l2_evidence)),
        "cefr_evidence": str(sum(len(rows) for rows in cefr_by_word.values())),
        "topic_evidence": str(sum(len(rows) for rows in topic_map.values())),
    }
    for key, value in sorted((sources or {}).items()):
        meta[f"source_{key}_sha256"] = str(value)
    for key, value in sorted((sources or {}).items()):
        if isinstance(value, int):
            meta[f"source_{key}_bytes"] = str(value)

    fd, temporary = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent)
    os.close(fd)
    try:
        db = sqlite3.connect(temporary)
        try:
            db.execute("PRAGMA page_size=4096")
            db.execute("PRAGMA encoding='UTF-8'")
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            db.executemany(
                "INSERT INTO entries(word,cefr,zipf_x100,l2_accuracy,l2_nobs,l2_rank,"
                "l2_level,l1_accuracy,band,band_basis,specialist) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)", entry_rows,
            )
            db.executemany(
                "INSERT INTO forms(surface,word,zipf_x100,l2_accuracy,l2_nobs,l2_rank,"
                "l2_level,l1_accuracy,band,band_basis,specialist) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)", form_rows,
            )
            cefr_evidence = [
                (word, pos, level, source)
                for word in sorted(cefr_by_word)
                for pos, level, source in sorted(set(cefr_by_word[word]))
            ]
            db.executemany(
                "INSERT INTO cefr_evidence(word,pos,level,source) VALUES (?,?,?,?)",
                cefr_evidence,
            )
            topic_evidence = [
                (word, synset, topic_synset)
                for word in sorted(topic_map)
                for synset, topic_synset in topic_map[word]
            ]
            db.executemany(
                "INSERT INTO topic_evidence(word,synset,topic_synset) VALUES (?,?,?)",
                topic_evidence,
            )
            db.executemany(
                "INSERT INTO l2_evidence(spelling,accuracy,nobs,rank_L2,l2_level,acc_L1) "
                "VALUES (?,?,?,?,?,?)",
                [(key,) + l2_evidence[key] for key in sorted(l2_evidence)],
            )
            db.executemany(
                "INSERT INTO meta(key,value) VALUES (?,?)", sorted(meta.items())
            )
            db.commit()
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise ValueError(f"labels DB integrity_check failed: {integrity}")
            foreign_keys = db.execute("PRAGMA foreign_key_check").fetchall()
            if foreign_keys:
                raise ValueError(f"labels DB foreign-key violations: {foreign_keys[:3]}")
            if db.execute("SELECT count(*) FROM entries").fetchone()[0] != len(entry_rows):
                raise ValueError("entries count changed while writing")
        finally:
            db.close()
        os.replace(temporary, output)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    return {
        "output": str(output),
        "entries": len(entry_rows),
        "forms": len(form_rows),
        "l2_evidence": len(l2_evidence),
        "cefr_evidence": sum(len(rows) for rows in cefr_by_word.values()),
        "topic_evidence": sum(len(rows) for rows in topic_map.values()),
        "sha256": sha256_file(output),
    }


def _wordnet_entries(wordnet):
    """Map canonical headwords to POS sets across parser API versions."""
    entries = getattr(wordnet, "entries", None)
    if callable(entries):
        result = {}
        for pos in LEXICAL_POS:
            for word in entries(pos):
                key = normalize_key(word)
                if key:
                    result.setdefault(key, set()).add(pos)
        return result
    raw = wordnet.get("entries", {}) if isinstance(wordnet, dict) else {}
    if isinstance(raw, dict):
        return {
            normalize_key(word): set(poses) for word, poses in raw.items()
            if normalize_key(word)
        }
    result = {}
    for word, pos in raw:
        key = normalize_key(word)
        if key:
            result.setdefault(key, set()).add(pos)
    return result


def _wordnet_exceptions(wordnet):
    """Return ``(surface,pos) -> canonicals`` for exact exception facts."""
    exceptions = getattr(wordnet, "exceptions", None)
    result = {}
    if callable(exceptions):
        for pos in LEXICAL_POS:
            for surface in wordnet.surface_forms:
                canonicals = exceptions(surface, pos)
                if canonicals:
                    result[(normalize_key(surface), pos)] = set(canonicals)
        return result
    raw = wordnet.get("exceptions", {}) if isinstance(wordnet, dict) else {}
    for (surface, pos), canonicals in raw.items():
        result[(normalize_key(surface), pos)] = set(canonicals)
    return result


def _wordnet_topics(wordnet, targets):
    topics = getattr(wordnet, "topics", None)
    if callable(topics):
        result = {}
        for word in targets:
            rows = topics(word)
            if rows:
                result[word] = list(rows)
        return result
    raw = wordnet.get("topics", {}) if isinstance(wordnet, dict) else {}
    return {normalize_key(word): list(rows) for word, rows in raw.items()}


def build_from_sources(sources_dir: Path, output: Path, *, without_cefrj=False,
                       advanced_cutoff=345, distribution="public") -> dict:
    cefr_source, frequency_source, levels_source, prevalence_source, wordnet_source = _source_modules()
    paths = verify_sources(sources_dir, without_cefrj=without_cefrj)
    manifest = load_manifest()["sources"]
    cefr_rows = cefr_source.load(
        None if without_cefrj else paths["cefrj"], paths["octanove"]
    )
    frequency = frequency_source.load(
        paths["wordfreq"], expected_sha256=manifest["wordfreq"]["sha256"]
    )
    wordnet = wordnet_source.load(
        paths["oewn"], expected_sha256=manifest["oewn"]["sha256"]
    )
    prevalence = prevalence_source.load(
        paths["l2_prevalence"],
        expected_sha256=manifest["l2_prevalence"]["sha256"],
    )
    levels = levels_source.load(
        paths["l2_levels"], expected_sha256=manifest["l2_levels"]["sha256"]
    )

    oewn_entries = _wordnet_entries(wordnet)
    target_words = set(oewn_entries) | {
        normalize_key(word) for word, _pos, _level, _source in cefr_rows
    }
    target_pos = {
        pos: {word for word, poses in oewn_entries.items() if pos in poses}
        for pos in LEXICAL_POS
    }
    for raw_word, pos, _level, _source in cefr_rows:
        word = normalize_key(raw_word)
        if word and pos in target_pos:
            target_pos[pos].add(word)
    exceptions = _wordnet_exceptions(wordnet)
    normalized_exceptions = {}
    for (surface, pos), canonicals in exceptions.items():
        values = {normalize_key(value) for value in canonicals}
        values.discard("")
        if surface and values:
            normalized_exceptions[(surface, pos)] = values
    surfaces = set(frequency) | set(prevalence)
    surfaces.update(surface for surface, _pos in normalized_exceptions)
    aliases = derive_aliases(surfaces, target_words, target_pos, normalized_exceptions)
    topics = _wordnet_topics(wordnet, target_words)
    source_hashes = {
        key: meta["sha256"] for key, meta in manifest.items()
        if key in paths
    }
    return build_database(
        output,
        cefr_rows=cefr_rows,
        frequency=frequency,
        aliases=aliases,
        topics=topics,
        l2=prevalence,
        levels=levels,
        sources=source_hashes,
        advanced_cutoff=advanced_cutoff,
        distribution=distribution,
        without_cefrj=without_cefrj,
        oewn_entries=oewn_entries,
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--without-cefrj", action="store_true")
    parser.add_argument("--advanced-cutoff", type=int, choices=(340, 345, 350), default=345)
    parser.add_argument("--distribution", default="public")
    args = parser.parse_args(argv)
    try:
        if args.fetch:
            fetch_sources(args.sources)
        report = build_from_sources(
            args.sources,
            args.output,
            without_cefrj=args.without_cefrj,
            advanced_cutoff=args.advanced_cutoff,
            distribution=args.distribution,
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"word-label build failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())