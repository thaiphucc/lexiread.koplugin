#!/usr/bin/env python3
"""Audit word-label eligibility against a glossary and independently labeled TSV.

Output columns:
word,canonical,cefr,l2_accuracy,l2_nobs,l2_rank,l2_level,zipf_x100,band,
band_basis,specialist,eligible,gloss_available,failure

A trial cutoff reuses ``assign_band`` and does not modify the database.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

try:
    from tools.build_word_labels import assign_band, l2_band, zipf_band
except ImportError:  # pragma: no cover - direct script invocation
    from build_word_labels import assign_band, l2_band, zipf_band

FIELDS = [
    "word", "canonical", "cefr", "l2_accuracy", "l2_nobs", "l2_rank",
    "l2_level", "zipf_x100", "band", "band_basis", "specialist",
    "eligible", "gloss_available", "failure",
]


def open_readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)


def lookup(db: sqlite3.Connection, surface: str):
    row = db.execute(
        "SELECT e.word,e.cefr,e.l2_accuracy,e.l2_nobs,e.l2_rank,e.l2_level,"
        "e.zipf_x100,e.band,e.band_basis,e.specialist,f.zipf_x100,"
        "f.l2_accuracy,f.l2_nobs,f.l2_rank,f.l2_level "
        "FROM forms f JOIN entries e ON e.word=f.word WHERE f.surface=?1 COLLATE NOCASE",
        (surface,),
    ).fetchone()
    if row:
        return row
    row = db.execute(
        "SELECT e.word,e.cefr,e.l2_accuracy,e.l2_nobs,e.l2_rank,e.l2_level,"
        "e.zipf_x100,e.band,e.band_basis,e.specialist,e.zipf_x100,"
        "e.l2_accuracy,e.l2_nobs,e.l2_rank,e.l2_level "
        "FROM entries e WHERE e.word=?1 COLLATE NOCASE",
        (surface,),
    ).fetchone()
    return row


def gloss_lookup(db: sqlite3.Connection, key: str):
    row = db.execute(
        "SELECT short_def FROM entries WHERE word=?1 COLLATE NOCASE LIMIT 1", (key,)
    ).fetchone()
    return bool(row and row[0] and not row[0].endswith(("...", "…")))


def read_cases(path: Path):
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != ["word", "expected_advanced", "stratum", "why"]:
            raise ValueError(f"unexpected case header: {reader.fieldnames!r}")
        return list(reader)


def effective_band(row, advanced_cutoff):
    if row is None:
        return None
    cefr = row[1]
    form_zipf = row[10]
    form_l2 = row[11]
    form_nobs = row[12]
    return assign_band(cefr, form_zipf, form_l2, form_nobs, advanced_cutoff)


def audit(database: Path, glossary: Path, cases: Path, advanced_cutoff: int,
          l2_ranks=None, strict=True):
    labels = open_readonly(database)
    glosses = open_readonly(glossary)
    try:
        rows = []
        counts = defaultdict(Counter)
        for case in read_cases(cases):
            word = case["word"]
            stratum = case["stratum"]
            expected = case["expected_advanced"] == "1"
            row = lookup(labels, word)
            canonical = row[0] if row else ""
            cefr = row[1] if row else None
            l2_accuracy = row[2] if row else None
            l2_nobs = row[3] if row else None
            l2_rank = row[4] if row else None
            l2_level = row[5] if row else None
            zipf = row[10] if row else None
            assigned = effective_band(row, advanced_cutoff)
            band, basis = assigned if assigned else (None, "")
            specialist = row[9] if row else 0
            eligible = bool(band is not None and band >= 5)
            gloss_available = bool(
                gloss_lookup(glosses, word)
                or (canonical and canonical != word and gloss_lookup(glosses, canonical))
            )
            if row is None:
                failure = "no_label"
            elif not eligible:
                failure = "below_threshold"
            elif not gloss_available:
                failure = "no_gloss"
            else:
                failure = ""
            result = {
                "word": word, "canonical": canonical, "cefr": cefr,
                "l2_accuracy": l2_accuracy, "l2_nobs": l2_nobs,
                "l2_rank": l2_rank, "l2_level": l2_level,
                "zipf_x100": zipf, "band": band, "band_basis": basis,
                "specialist": specialist, "eligible": int(eligible),
                "gloss_available": int(gloss_available), "failure": failure,
            }
            rows.append(result)
            counts[stratum]["cases"] += 1
            if expected:
                counts[stratum]["expected_advanced"] += 1
                counts[stratum]["recall_hits"] += int(eligible)
            else:
                counts[stratum]["expected_easy"] += 1
                counts[stratum]["false_positives"] += int(eligible)
            if row is None:
                counts[stratum]["no_label"] += 1
            if eligible:
                counts[stratum]["eligible"] += 1
            if gloss_available:
                counts[stratum]["gloss_available"] += 1
        summary = {key: dict(value) for key, value in counts.items()}
        if strict:
            ok = (
                all(counts["easy"]["false_positives"] <= 1 for _ in [0])
                and counts["advanced"]["recall_hits"] >= 16
                and counts["specialist"]["recall_hits"] >= 16
                and all(
                    counts[stratum]["cases"] > 0
                    for stratum in ("easy", "advanced", "specialist")
                )
            )
        else:
            ok = True
        return {"advanced_cutoff": advanced_cutoff, "ok": ok,
                "counts": summary, "rows": rows}
    finally:
        labels.close()
        glosses.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--glossary", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--advanced-cutoff", type=int, choices=(340, 345, 350), default=345)
    parser.add_argument("--l2-ranks", type=Path)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--no-gate", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = audit(
            args.database, args.glossary, args.cases, args.advanced_cutoff,
            l2_ranks=args.l2_ranks, strict=not args.no_gate,
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"audit failed: {error}", file=sys.stderr)
        return 1
    writer = csv.DictWriter(sys.stdout, fieldnames=FIELDS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(report["rows"])
    print("# summary " + json.dumps(report["counts"], sort_keys=True), file=sys.stderr)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())