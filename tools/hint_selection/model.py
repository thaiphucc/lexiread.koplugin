"""Shared feature extraction, logistic scoring, and profile validation.

The Python and Lua implementations must agree on every feature, imputation,
standardization step, score, and threshold decision. Keep this file and
``lexiread.koplugin/lexiread/hint_selection.lua`` in lockstep.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .common import is_finite_number

SCHEMA_VERSION = 1
FEATURE_NAMES = [
    "band",
    "zipf",
    "cefr",
    "l2_accuracy",
    "l2_nobs_log",
    "specialist",
    "missing_zipf",
    "missing_cefr",
    "missing_l2_accuracy",
    "missing_l2_nobs",
]
MAX_PROFILE_BYTES = 65536
ALLOWED_PROFILE_KEYS = {
    "schema", "kind", "model", "version", "feature_order", "mean", "scale",
    "weights", "intercept", "threshold", "training", "privacy", "license",
}


class ProfileError(ValueError):
    pass


def extract_features(row: dict) -> dict:
    """Return feature values/flags from a label row.

    ``row`` follows the extended WordLabels lookup shape. Band is required for
    a score; missing optional evidence is represented by a flag and imputed at
    training mean (z=0), never treated as known.
    """
    band = row.get("band")
    if not is_finite_number(band):
        return {}
    zipf_x100 = row.get("zipf_x100")
    cefr = row.get("cefr")
    l2_accuracy = row.get("l2_accuracy")
    l2_nobs = row.get("l2_nobs")
    # Form-specific evidence is already coalesced into the effective columns
    # by the runtime query; explicit form columns win when present.
    form_zipf = row.get("form_zipf_x100")
    form_acc = row.get("form_l2_accuracy")
    form_nobs = row.get("form_l2_nobs")
    if form_zipf is not None:
        zipf_x100 = form_zipf
    if form_acc is not None:
        l2_accuracy = form_acc
    if form_nobs is not None:
        l2_nobs = form_nobs
    specialist = row.get("specialist")
    specialist = 1.0 if specialist in (1, True, 1.0) else 0.0
    missing_zipf = 1.0 if not is_finite_number(zipf_x100) else 0.0
    missing_cefr = 1.0 if not is_finite_number(cefr) else 0.0
    missing_acc = 1.0 if not is_finite_number(l2_accuracy) else 0.0
    missing_nobs = 1.0 if not is_finite_number(l2_nobs) or float(l2_nobs) < 0 else 0.0
    values = {
        "band": float(band),
        "zipf": (float(zipf_x100) / 100.0) if not missing_zipf else None,
        "cefr": float(cefr) if not missing_cefr else None,
        "l2_accuracy": float(l2_accuracy) if not missing_acc else None,
        "l2_nobs_log": math.log(1.0 + float(l2_nobs)) if not missing_nobs else None,
        "specialist": specialist,
        "missing_zipf": missing_zipf,
        "missing_cefr": missing_cefr,
        "missing_l2_accuracy": missing_acc,
        "missing_l2_nobs": missing_nobs,
    }
    return values


def vectorize(row: dict, feature_order: list[str] | None = None) -> list[float | None] | None:
    features = extract_features(row)
    if not features:
        return None
    order = feature_order or FEATURE_NAMES
    vector = []
    for name in order:
        value = features.get(name)
        # Keep missing values as None: score_features imputes them at the
        # training mean (z=0) while the missing flag stays 1.
        vector.append(None if value is None else float(value))
    return vector


def sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp_value = math.exp(value)
    return exp_value / (1.0 + exp_value)


def score_features(vector: list[float | None] | None, profile: dict) -> float | None:
    if vector is None:
        return None
    mean = profile["mean"]
    scale = profile["scale"]
    weights = profile["weights"]
    if not (len(vector) == len(mean) == len(scale) == len(weights)):
        raise ProfileError("Feature vector length mismatch")
    logit = float(profile["intercept"])
    for value, center, spread, weight in zip(vector, mean, scale, weights):
        if spread <= 0:
            raise ProfileError("Profile scale must be positive")
        z = 0.0 if value is None else (float(value) - center) / spread
        logit += weight * z
    return sigmoid(logit)


def score_row(row: dict, profile: dict) -> float | None:
    if not profile_allows_row(row):
        return None
    vector = vectorize(row, profile.get("feature_order") or FEATURE_NAMES)
    return score_features(vector, profile)


def profile_allows_row(row: dict) -> bool:
    band = row.get("band") if isinstance(row, dict) else None
    return is_finite_number(band) and 1 <= float(band) <= 6 and float(band) == int(float(band))


def decision(row: dict, profile: dict) -> tuple[float | None, bool]:
    score = score_row(row, profile)
    if score is None:
        return None, False
    return score, score >= float(profile["threshold"])


def validate_profile(profile: dict) -> dict:
    if not isinstance(profile, dict):
        raise ProfileError("Profile must be a JSON object")
    unknown = set(profile) - ALLOWED_PROFILE_KEYS
    if unknown:
        raise ProfileError(f"Unknown profile keys: {sorted(unknown)}")
    if profile.get("schema") != SCHEMA_VERSION:
        raise ProfileError("Unsupported profile schema")
    if profile.get("kind") not in ("logistic_l2", "baseline"):
        raise ProfileError("Unsupported profile kind")
    if profile.get("kind") == "baseline":
        # Baseline profiles may rank/filter with simple rules, no coefficients.
        if not is_finite_number(profile.get("threshold")):
            raise ProfileError("Baseline profile needs a finite threshold")
        return profile
    order = profile.get("feature_order")
    if not isinstance(order, list) or order != FEATURE_NAMES:
        raise ProfileError("Profile feature_order must match the runtime feature contract")
    for key in ("mean", "scale", "weights"):
        values = profile.get(key)
        if not isinstance(values, list) or len(values) != len(FEATURE_NAMES):
            raise ProfileError(f"Profile {key} has the wrong length")
        if not all(is_finite_number(value) for value in values):
            raise ProfileError(f"Profile {key} must contain finite numbers")
    if any(float(scale) <= 0 for scale in profile["scale"]):
        raise ProfileError("Profile scales must be positive")
    if not is_finite_number(profile.get("intercept")):
        raise ProfileError("Profile intercept must be finite")
    if not is_finite_number(profile.get("threshold")) or not (0 <= float(profile["threshold"]) <= 1):
        raise ProfileError("Profile threshold must be between 0 and 1")
    if not isinstance(profile.get("version"), (str, int)) or str(profile.get("version")) == "":
        raise ProfileError("Profile version is required")
    return profile


def load_profile(path: Path, max_bytes: int = MAX_PROFILE_BYTES) -> dict:
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ProfileError(f"Cannot read profile: {exc}") from exc
    if size <= 0 or size > max_bytes:
        raise ProfileError(f"Profile size {size} is outside 1..{max_bytes} bytes")
    try:
        raw = path.read_text(encoding="utf-8")
        profile = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"Malformed profile JSON: {exc}") from exc
    return validate_profile(profile)


def profile_without_sensitive_keys(profile: dict) -> bool:
    """Check that a shareable profile has no per-word/sentence payloads."""
    def walk(value, depth=0):
        if depth > 6:
            return False
        if isinstance(value, dict):
            for key, item in value.items():
                lowered = str(key).lower()
                if lowered in {"words", "sentences", "labels", "word_ids", "text", "passage", "book", "books", "reader_id", "session_id"}:
                    return False
                if not walk(item, depth + 1):
                    return False
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, (str, dict, list)) and isinstance(item, str):
                    # Free-form string lists are not allowed in shareable
                    # coefficients; feature_order is checked separately.
                    return False
                if not walk(item, depth + 1):
                    return False
        elif isinstance(value, str):
            if len(value) > 200:
                return False
        return True
    allowed_top = ALLOWED_PROFILE_KEYS
    if not set(profile) <= allowed_top:
        return False
    return walk({k: v for k, v in profile.items() if k != "feature_order"})
