"""Recompute label/glossary coverage from the installed databases read-only."""

from __future__ import annotations

import json
from pathlib import Path

from .common import HINTS_DB, LABELS_DB, LOCAL, connect_read_only, write_json


def _table_exists(connection, name: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone() is not None


def audit(labels_path: Path = LABELS_DB, hints_path: Path = HINTS_DB) -> dict:
    labels = connect_read_only(labels_path)
    try:
        meta = dict(labels.execute("SELECT key, value FROM meta"))
        entries = labels.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        forms_total = labels.execute("SELECT COUNT(*) FROM forms").fetchone()[0]
        forms_only = labels.execute(
            "SELECT COUNT(*) FROM forms WHERE surface NOT IN (SELECT word FROM entries)"
        ).fetchone()[0]
        union_keys = labels.execute(
            "SELECT COUNT(*) FROM (SELECT word FROM entries UNION SELECT surface FROM forms)"
        ).fetchone()[0]
        band56 = labels.execute(
            "SELECT COUNT(*) FROM ("
            " SELECT word, band FROM entries"
            " UNION ALL"
            " SELECT surface, band FROM forms"
            " WHERE surface NOT IN (SELECT word FROM entries)"
            ") WHERE band >= 5"
        ).fetchone()[0]
        exact_entry_keys = labels.execute(
            "SELECT COUNT(*) FROM entries WHERE band IS NOT NULL"
        ).fetchone()[0]
        exact_form_keys = labels.execute(
            "SELECT COUNT(*) FROM forms WHERE band IS NOT NULL"
        ).fetchone()[0]
        label_meta = {
            "schema": meta.get("schema"),
            "version": meta.get("version"),
            "entries_meta": meta.get("entries"),
            "forms_meta": meta.get("forms"),
            "advanced_cutoff": meta.get("advanced_cutoff"),
            "band_policy": meta.get("band_policy"),
        }
        missing_features = {}
        for table, name_column in (("entries", "word"), ("forms", "surface")):
            row = labels.execute(
                f"SELECT "
                f"SUM(zipf_x100 IS NULL), SUM(l2_accuracy IS NULL), "
                f"SUM(l2_nobs IS NULL), SUM(cefr IS NULL) "
                f"FROM {table}"
            ).fetchone() if table == "entries" else labels.execute(
                "SELECT SUM(zipf_x100 IS NULL), SUM(l2_accuracy IS NULL), "
                "SUM(l2_nobs IS NULL), 0 FROM forms"
            ).fetchone()
            missing_features[table] = {
                "keys": labels.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
                "missing_zipf": row[0] or 0,
                "missing_l2_accuracy": row[1] or 0,
                "missing_l2_nobs": row[2] or 0,
                "missing_cefr": row[3] or 0,
            }
    finally:
        labels.close()

    hints = connect_read_only(hints_path)
    try:
        hint_keys = hints.execute(
            "SELECT COUNT(DISTINCT word) FROM entries WHERE short_def IS NOT NULL "
            "AND trim(short_def) <> ''"
        ).fetchone()[0]
        hint_rows = hints.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        hint_usable = hints.execute(
            "SELECT COUNT(*) FROM entries WHERE short_def IS NOT NULL "
            "AND trim(short_def) <> '' AND length(CAST(short_def AS BLOB)) <= 160 "
            "AND short_def NOT LIKE '%...' AND short_def NOT LIKE '%…'"
        ).fetchone()[0]
        hint_exact = hints.execute("SELECT COUNT(*) FROM entry_exact").fetchone()[0]
    finally:
        hints.close()

    return {
        "read_only": True,
        "missing_data_treated_as_known": False,
        "labels_database": {
            "file": str(labels_path.relative_to(LABELS_DB.parents[1]))
            if labels_path.is_relative_to(LABELS_DB.parents[1]) else labels_path.name,
            "size_bytes": labels_path.stat().st_size,
            "entries_rows": entries,
            "forms_rows": forms_total,
            "forms_only_keys": forms_only,
            "distinct_union_keys": union_keys,
            "band_5_or_6_keys": band56,
            "entries_with_band": exact_entry_keys,
            "forms_with_band": exact_form_keys,
            "meta": label_meta,
            "missing_features": missing_features,
        },
        "hints_database": {
            "file": hints_path.name,
            "size_bytes": hints_path.stat().st_size,
            "entry_rows": hint_rows,
            "distinct_usable_keys": hint_keys,
            "displayable_short_defs": hint_usable,
            "entry_exact_rows": hint_exact,
        },
        "combined": {
            "note": "Counts come from each installed database separately; they are never added together or treated as displayable.",
            "labels_union_keys": union_keys,
            "hints_distinct_keys": hint_keys,
            "label_keys_without_glossary": None,
        },
    }


def main() -> None:
    report = audit()
    # Count label keys that also have a glossary entry without treating the
    # glossary row count as labels.
    labels = connect_read_only(LABELS_DB)
    hints = connect_read_only(HINTS_DB)
    try:
        glossary_keys = {
            row[0] for row in hints.execute(
                "SELECT word FROM entries WHERE short_def IS NOT NULL AND trim(short_def) <> ''"
            )
        }
        label_keys = {
            row[0] for row in labels.execute("SELECT word FROM entries")
        } | {
            row[0] for row in labels.execute("SELECT surface FROM forms")
        }
        report["combined"]["label_keys_with_glossary"] = len(label_keys & glossary_keys)
        report["combined"]["label_keys_without_glossary"] = len(label_keys - glossary_keys)
        report["combined"]["glossary_keys_without_labels"] = len(glossary_keys - label_keys)
    finally:
        labels.close()
        hints.close()
    output = LOCAL / "reports" / "database_audit.json"
    write_json(output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    print(output)


if __name__ == "__main__":
    main()
