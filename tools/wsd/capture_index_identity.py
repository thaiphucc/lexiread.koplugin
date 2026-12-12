"""Shared canonical digest for the WSD v2 capture index and its consumers."""
import hashlib
import json


def derive_capture_index_maps(rows):
    """Build all lookup maps from the canonical row list only.

    ``rows`` is the single source of truth.  Derived maps are never accepted
    as independent evidence: they must equal this projection exactly.
    """
    if not isinstance(rows, list):
        raise ValueError("Capture index rows are malformed")
    rows_by_key = {}
    by_occurrence = {}
    by_exact = {}
    by_normalized = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("row_key"), str):
            raise ValueError("Capture index row has no row_key")
        row_key = row["row_key"]
        if row_key in rows_by_key:
            raise ValueError("Capture index rows have duplicate row_key")
        rows_by_key[row_key] = row
        occurrence = row.get("occurrence_id")
        if occurrence:
            by_occurrence.setdefault(str(occurrence), []).append(row_key)
        for field, target in (("exact_all", by_exact),
                              ("normalized_all", by_normalized)):
            values = row.get(field)
            if not isinstance(values, list):
                raise ValueError(f"Capture index row {field} must be a list")
            for value in values:
                if isinstance(value, str) and value:
                    target.setdefault(value, []).append(row_key)
    return {
        "rows_by_key": rows_by_key,
        "by_occurrence": by_occurrence,
        "by_exact": by_exact,
        "by_normalized": by_normalized,
    }


def verify_capture_index_maps(index):
    """Fail unless every lookup map exactly equals the projection of rows."""
    if not isinstance(index, dict):
        raise ValueError("Capture index must be an object")
    expected = derive_capture_index_maps(index.get("rows"))
    for key, expected_value in expected.items():
        if index.get(key) != expected_value:
            raise ValueError(f"Capture index {key} does not match rows")
    return expected


def capture_index_digest(index):
    if not isinstance(index, dict):
        raise ValueError("Capture index must be an object")
    value = {
        "config_sha256": index.get("config_sha256"),
        "captures": index.get("captures"),
        "rows": index.get("rows"),
        "row_set_sha256": index.get("row_set_sha256"),
        "source_sha256": index.get("source_sha256"),
        "capture_identity_sha256": index.get("capture_identity_sha256"),
    }
    payload = {key: item for key, item in value.items() if item is not None}
    # Gate state is always present in the digest, including explicit nulls.
    # A producer cannot silently downgrade complete/required/missing_required
    # without changing the index identity.
    for key in ("complete", "required", "missing_required"):
        payload[key] = index.get(key)
    # Lookup maps are bound into the digest as well as independently checked
    # against the canonical row projection by verify_capture_index.  Clearing
    # by_exact/by_normalized therefore changes the index identity even for a
    # consumer that only has the digest.
    for key in ("rows_by_key", "by_occurrence", "by_exact", "by_normalized"):
        payload[key] = index.get(key)
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
