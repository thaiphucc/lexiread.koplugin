"""Shared split normalization for WSD scoring and evaluation gates."""

FINAL_SPLITS = frozenset({
    "final", "holdout", "final_holdout", "phase1_final", "phase2_final",
    "phase_1_final", "phase_2_final",
})


def normalize_split(value):
    if not isinstance(value, str):
        return None
    return value.strip().lower().replace("-", "_")
