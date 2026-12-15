"""Score the union of label headwords, forms, and glossary keys offline.

The union is counted once. Missing labels/evidence, unusable definitions, and
settings-blocked entries are reported separately; missing data is never
labelled "known". Per-word predictions stay local; the printed/exported report
is aggregate-only.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .common import (
    HINTS_DB,
    LABELS_DB,
    LOCAL,
    SCHEMA_VERSION,
    connect_read_only,
    is_finite_number,
    write_json,
)
from .model import load_profile, score_row

CASE_HINTS = {
    "ABA": None,
    "AID": None,
    "ERA": None,
    "March": "the month after February",
    "May": "the month between April and June",
    "Nice": "a French city on the Mediterranean",
    "Polish": "from or relating to Poland",
    "RIP": None,
    "US": "United States of America",
}
DEFAULT_PREDICTIONS = LOCAL / "predictions" / "predictions.jsonl"
DEFAULT_REPORT = LOCAL / "reports" / "score_coverage.json"


def clean_for_key(text: str) -> str:
    return " ".join(str(text).replace("\u00a0", " ").split())


def words_key(text: str) -> str:
    clean = clean_for_key(text).replace("’", "'")
    if len(clean.encode("utf-8")) > 512:
        return ""
    if clean in CASE_HINTS:
        return clean
    return "".join(chr(ord(ch) + 32) if "A" <= ch <= "Z" else ch for ch in clean)


class Glossary:
    def __init__(self, hints_path: Path = HINTS_DB):
        self.connection = connect_read_only(hints_path)
        self.cache = {}

    def close(self):
        self.connection.close()

    def usable(self, key: str):
        if not key:
            return None
        if key in CASE_HINTS:
            value = CASE_HINTS[key]
            return value if value else None
        lookup_key = words_key(key)
        if not lookup_key:
            return None
        if lookup_key in self.cache:
            return self.cache[lookup_key]
        row = self.connection.execute(
            "SELECT short_def FROM entries WHERE word = ? COLLATE NOCASE LIMIT 1",
            (lookup_key,),
        ).fetchone()
        result = None
        if row and isinstance(row[0], str):
            text = row[0].strip()
            if text and len(text.encode("utf-8")) <= 160 \
                    and not text.endswith("...") and not text.endswith("…"):
                result = text
        self.cache[lookup_key] = result
        return result


class LabelSource:
    def __init__(self, labels_path: Path = LABELS_DB):
        self.connection = connect_read_only(labels_path)
        self.connection.row_factory = None
        self.cache = {}

    def close(self):
        self.connection.close()

    def lookup(self, key: str):
        if not key:
            return None
        if key in self.cache:
            return self.cache[key]
        row = self.connection.execute(
            """
            SELECT e.word, e.band, e.specialist, e.cefr, e.zipf_x100,
                   e.l2_accuracy, e.l2_nobs, NULL, NULL, NULL
            FROM entries e WHERE e.word = ? COLLATE NOCASE
            UNION ALL
            SELECT e.word, f.band, e.specialist, e.cefr,
                   COALESCE(f.zipf_x100, e.zipf_x100),
                   COALESCE(f.l2_accuracy, e.l2_accuracy),
                   COALESCE(f.l2_nobs, e.l2_nobs),
                   f.zipf_x100, f.l2_accuracy, f.l2_nobs
            FROM forms f JOIN entries e ON e.word = f.word
            WHERE f.surface = ? COLLATE NOCASE LIMIT 1
            """,
            (key, key),
        ).fetchone()
        record = None
        if row:
            band = row[1]
            record = {
                "word": row[0],
                "canonical": row[0],
                "band": band if is_finite_number(band) and 1 <= band <= 6 and band == int(band) else None,
                "specialist": 1 if row[2] == 1 else 0,
                "cefr": row[3],
                "zipf_x100": row[4],
                "l2_accuracy": row[5],
                "l2_nobs": row[6],
                "form_zipf_x100": row[7],
                "form_l2_accuracy": row[8],
                "form_l2_nobs": row[9],
            }
        self.cache[key] = record
        return record


def union_keys(labels_path: Path, hints_path: Path):
    """Yield each distinct key once from headword, form, and glossary tables."""
    seen = {}
    labels = connect_read_only(labels_path)
    try:
        for word, in labels.execute("SELECT word FROM entries"):
            if word is None:
                continue
            identity = str(word).casefold()
            if identity not in seen:
                seen[identity] = str(word)
        for surface, in labels.execute("SELECT surface FROM forms"):
            if surface is None:
                continue
            identity = str(surface).casefold()
            if identity not in seen:
                seen[identity] = str(surface)
    finally:
        labels.close()
    hints = connect_read_only(hints_path)
    try:
        for word, in hints.execute("SELECT DISTINCT word FROM entries"):
            if word is None:
                continue
            identity = str(word).casefold()
            if identity not in seen:
                seen[identity] = str(word)
    finally:
        hints.close()
    return seen


def classify_row(row: dict | None, *, min_band: int = 5, include_specialist: bool = True) -> bool:
    if not row or row.get("band") is None:
        return False
    band = row["band"]
    if band < min_band:
        return False
    if row.get("specialist") and not include_specialist:
        return False
    return True


def score_database(profile: dict, *, labels_path: Path = LABELS_DB, hints_path: Path = HINTS_DB,
                   settings: dict | None = None, predictions_path: Path | None = DEFAULT_PREDICTIONS,
                   report_path: Path | None = DEFAULT_REPORT) -> dict:
    settings = {"min_band": 5, "include_specialist": True, **(settings or {})}
    labels = LabelSource(labels_path)
    glossary = Glossary(hints_path)
    keys = union_keys(labels_path, hints_path)
    categories = Counter()
    flags = Counter()
    decision_counts = Counter()
    predictions = []
    try:
        for identity, original in keys.items():
            row = labels.lookup(original)
            if row is None:
                row = labels.lookup(words_key(original))
            if row is None or row.get("band") is None:
                categories["insufficient_data"] += 1
                flags["missing_label_row"] += 1
                decision_counts["not_scored_missing_data"] += 1
                predictions.append({"key": original, "category": "insufficient_data", "score": None, "decision": None})
                continue
            flags["has_label_row"] += 1
            settings_ok = classify_row(row, min_band=settings["min_band"],
                                       include_specialist=settings["include_specialist"])
            if not settings_ok:
                flags["blocked_by_settings"] += 1
            surface_hint = glossary.usable(original)
            canonical_hint = glossary.usable(row.get("canonical") or "")
            has_definition = bool(surface_hint or canonical_hint)
            if not has_definition:
                flags["no_usable_definition"] += 1
            score = score_row(row, profile)
            if not settings_ok:
                category = "blocked_by_settings"
                decision = False
            elif not has_definition:
                category = "no_usable_definition"
                decision = False
            elif score is None:
                category = "insufficient_data"
                decision = False
            else:
                category = "scored"
                decision = score >= float(profile["threshold"])
            categories[category] += 1
            if decision:
                decision_counts["selected"] += 1
            elif category == "scored":
                decision_counts["filtered_by_model"] += 1
            predictions.append({
                "key": original,
                "category": category,
                "score": score,
                "decision": decision if category in ("scored", "blocked_by_settings", "no_usable_definition") else None,
                "band": row.get("band"),
                "specialist": row.get("specialist"),
                "has_definition": has_definition,
            })
    finally:
        labels.close()
        glossary.close()

    report = {
        "schema": SCHEMA_VERSION,
        "kind": "score_coverage",
        "model": {
            "kind": profile.get("kind"),
            "version": profile.get("version"),
            "threshold": profile.get("threshold"),
        },
        "settings": settings,
        "union_keys": len(keys),
        "categories": dict(categories),
        "flags": dict(flags),
        "decision_counts": dict(decision_counts),
        "coverage_note": "Scored coverage is not accuracy. Missing data is never treated as known.",
        "missing_data_treated_as_known": False,
    }
    if predictions_path is not None:
        predictions_path.parent.mkdir(parents=True, exist_ok=True)
        with predictions_path.open("w", encoding="utf-8") as stream:
            for prediction in predictions:
                stream.write(json.dumps(prediction, ensure_ascii=False, sort_keys=True) + "\n")
    if report_path is not None:
        write_json(report_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--labels", type=Path, default=LABELS_DB)
    parser.add_argument("--hints", type=Path, default=HINTS_DB)
    parser.add_argument("--min-band", type=int, default=5)
    parser.add_argument("--exclude-specialist", action="store_true")
    parser.add_argument("--predictions", type=Path, default=DEFAULT_PREDICTIONS)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    profile = load_profile(args.profile)
    report = score_database(
        profile, labels_path=args.labels, hints_path=args.hints,
        settings={"min_band": args.min_band, "include_specialist": not args.exclude_specialist},
        predictions_path=args.predictions, report_path=args.report,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    print(args.report)


if __name__ == "__main__":
    main()
