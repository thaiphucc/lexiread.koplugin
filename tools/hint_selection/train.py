"""Train and compare word-hint selection policies from confirmed reader labels.

Only confirmed/know-all labels are used. Drafts, skipped sentences and unseen
sentences never train or evaluate a policy. Parameters and standardization are
fit on the training split only; the validation split selects the model
threshold and hyperparameter; the test split is never read here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from .common import (
    HINTS_DB,
    LABELS_DB,
    LOCAL,
    SCHEMA_VERSION,
    clean_text,
    connect_read_only,
    is_finite_number,
    read_json,
    tokenize_words,
    word_key,
    write_json,
)
from .corpus import DEFAULT_SELECTION
from .model import (
    FEATURE_NAMES,
    ProfileError,
    extract_features,
    profile_without_sensitive_keys,
    validate_profile,
)

DEFAULT_ANNOTATIONS = LOCAL / "annotations.sqlite3"
DEFAULT_PROFILE_DIR = LOCAL / "profiles"
DEFAULT_REPORT = LOCAL / "reports" / "training_report.json"
MIN_RETENTION = 0.70


class LabelRowLookup:
    """Resolve label evidence exactly as the runtime query does."""

    def __init__(self, labels_path: Path = LABELS_DB, hints_path: Path = HINTS_DB):
        self.labels = connect_read_only(labels_path)
        self.hints = connect_read_only(hints_path)
        self.cache = {}

    def close(self):
        self.labels.close()
        self.hints.close()

    def lookup(self, surface: str):
        key = word_key(surface)
        if not key:
            return None
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        row = self.labels.execute(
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
        if not row:
            self.cache[key] = None
            return None
        band = row[1]
        record = {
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

    def glossary(self, surface: str, canonical: str | None = None):
        for candidate in (surface, canonical):
            if not candidate:
                continue
            key = word_key(candidate)
            row = self.hints.execute(
                "SELECT short_def FROM entries WHERE word = ? COLLATE NOCASE LIMIT 1", (key,)
            ).fetchone()
            if row:
                text = row[0]
                if isinstance(text, str) and text.strip() and len(text.encode("utf-8")) <= 160 \
                        and not text.endswith("...") and not text.endswith("…"):
                    return text
        return None


def load_labeled_examples(selection: dict, annotations_db: Path, lookup: LabelRowLookup,
                         split: str, batch_ids: list[str] | None = None):
    """Return occurrence examples for confirmed first-round labels only."""
    import sqlite3
    connection = sqlite3.connect(f"file:{annotations_db.resolve().as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        checksum = connection.execute(
            "SELECT value FROM meta WHERE key = 'selection_checksum'"
        ).fetchone()
        if not checksum or checksum[0] != selection.get("checksum"):
            raise ValueError("Annotation database does not match this selection")
        allowed_ids = None
        if batch_ids:
            allowed_ids = {
                row[0] for row in connection.execute(
                    "SELECT DISTINCT sentence_id FROM batch_items WHERE batch_id IN ({})".format(
                        ",".join("?" for _ in batch_ids)
                    ), tuple(batch_ids),
                )
            }
        rows = connection.execute(
            "SELECT * FROM records WHERE status IN ('confirmed','know_all')"
        ).fetchall()
        examples = []
        seen_sentences = set()
        for row in rows:
            sentence_id = row["sentence_id"]
            if sentence_id in seen_sentences:
                continue
            sentence = selection.get("sentences", {}).get(sentence_id)
            if not sentence or sentence.get("split") != split:
                continue
            if allowed_ids is not None and sentence_id not in allowed_ids:
                continue
            seen_sentences.add(sentence_id)
            selected = set(json.loads(row["selected_word_ids"]))
            for word in sentence.get("words") or []:
                label_row = lookup.lookup(word.get("surface") or "")
                features = extract_features(label_row) if label_row else {}
                examples.append({
                    "sentence_id": sentence_id,
                    "book": sentence.get("book"),
                    "block_path": sentence.get("block_path"),
                    "word_id": word.get("id"),
                    "word_index": word.get("index"),
                    "surface": word.get("surface"),
                    "key": word.get("key"),
                    "canonical": (label_row or {}).get("canonical"),
                    "label": 1 if word.get("id") in selected else 0,
                    "band": (label_row or {}).get("band"),
                    "specialist": (label_row or {}).get("specialist"),
                    "has_label_row": label_row is not None,
                    "features": features,
                    "has_glossary": bool(lookup.glossary(word.get("surface") or "", (label_row or {}).get("canonical"))),
                })
        return examples
    finally:
        connection.close()


def _standardization(examples: list[dict]):
    columns = [[] for _ in FEATURE_NAMES]
    for example in examples:
        features = example.get("features") or {}
        if not features:
            continue
        for index, name in enumerate(FEATURE_NAMES):
            value = features.get(name)
            columns[index].append(0.0 if value is None else float(value))
    means, scales = [], []
    for column in columns:
        if not column:
            means.append(0.0)
            scales.append(1.0)
            continue
        mean = sum(column) / len(column)
        variance = sum((value - mean) ** 2 for value in column) / len(column)
        scale = math.sqrt(variance)
        if scale < 1e-9:
            scale = 1.0
        means.append(mean)
        scales.append(scale)
    return means, scales


def _vectorize(example: dict, means: list[float], scales: list[float]):
    features = example.get("features") or {}
    if not features:
        return None
    values = []
    for index, name in enumerate(FEATURE_NAMES):
        value = features.get(name)
        numeric = 0.0 if value is None else float(value)
        # Missing numeric evidence is imputed at the training mean: z=0,
        # while the corresponding missing flag stays 1.
        if value is None:
            numeric = means[index]
        values.append((numeric - means[index]) / scales[index])
    return values


def fit_logistic(examples: list[dict], *, l2: float = 0.1, iterations: int = 800,
                 learning_rate: float = 0.35):
    usable = [e for e in examples if e.get("features") and e.get("band") is not None]
    means, scales = _standardization(usable)
    weights = [0.0] * len(FEATURE_NAMES)
    intercept = 0.0
    if not usable:
        return {
            "mean": means, "scale": scales, "weights": weights,
            "intercept": intercept, "usable_examples": 0,
        }
    training = []
    for example in usable:
        vector = _vectorize(example, means, scales)
        training.append((vector, float(example["label"])))
    n = len(training)
    for iteration in range(iterations):
        grad_w = [0.0] * len(weights)
        grad_b = 0.0
        for vector, label in training:
            logit = intercept + sum(w * x for w, x in zip(weights, vector))
            logit = max(-40.0, min(40.0, logit))
            probability = 1.0 / (1.0 + math.exp(-logit))
            error = probability - label
            grad_b += error
            for index, value in enumerate(vector):
                grad_w[index] += error * value
        for index in range(len(weights)):
            # Standard L2 penalty excludes the intercept.
            weights[index] -= learning_rate * (grad_w[index] / n + l2 * weights[index])
        intercept -= learning_rate * (grad_b / n)
        # Small deterministic learning-rate decay keeps the fixed run stable.
        if (iteration + 1) % 200 == 0:
            learning_rate *= 0.7
    # Final loss for report only.
    loss = 0.0
    for vector, label in training:
        logit = intercept + sum(w * x for w, x in zip(weights, vector))
        logit = max(-40.0, min(40.0, logit))
        probability = 1.0 / (1.0 + math.exp(-logit))
        probability = max(1e-9, min(1 - 1e-9, probability))
        loss += -(label * math.log(probability) + (1 - label) * math.log(1 - probability))
    return {
        "mean": means,
        "scale": scales,
        "weights": weights,
        "intercept": intercept,
        "usable_examples": n,
        "loss": loss / n,
        "l2": l2,
    }


def probability_for(example: dict, fitted: dict) -> float | None:
    vector = _vectorize(example, fitted["mean"], fitted["scale"])
    if vector is None:
        return None
    logit = fitted["intercept"] + sum(w * x for w, x in zip(fitted["weights"], vector))
    logit = max(-40.0, min(40.0, logit))
    return 1.0 / (1.0 + math.exp(-logit))


def baseline_advanced(example: dict, min_band: int = 5, include_specialist: bool = True) -> bool:
    band = example.get("band")
    if not is_finite_number(band) or band < min_band or band != int(band):
        return False
    if example.get("specialist") and not include_specialist:
        return False
    return True


def baseline_most_difficult(example: dict) -> bool:
    return baseline_advanced(example, min_band=6, include_specialist=True)


def baseline_zipf(example: dict, threshold: float) -> bool:
    features = example.get("features") or {}
    zipf = features.get("zipf")
    if zipf is None:
        return False
    return zipf <= threshold


def evaluate_policy(examples: list[dict], decide, *, baseline: str = "advanced") -> dict:
    """Evaluate pre-layout decisions on labeled occurrences."""
    baseline_decisions = [baseline_advanced(example) for example in examples]
    decisions = [bool(decide(example)) for example in examples]
    unknown = sum(1 for example in examples if example["label"] == 1)
    hinted = sum(1 for decision in decisions if decision)
    hits = sum(1 for example, decision in zip(examples, decisions)
               if decision and example["label"] == 1)
    false_positives = hinted - hits
    baseline_hits = sum(1 for example, decision in zip(examples, baseline_decisions)
                        if decision and example["label"] == 1)
    retained = sum(1 for example, baseline_decision, decision in zip(examples, baseline_decisions, decisions)
                   if baseline_decision and example["label"] == 1 and decision)
    retention = (retained / baseline_hits) if baseline_hits else None
    precision = (hits / hinted) if hinted else None
    false_positive_per_1000 = (false_positives / len(examples) * 1000.0) if examples else None
    recall = (hits / unknown) if unknown else None
    return {
        "examples": len(examples),
        "unknown": unknown,
        "hinted": hinted,
        "hits": hits,
        "false_positives": false_positives,
        "precision": precision,
        "false_positive_per_1000_words": false_positive_per_1000,
        "unknown_helped": hits,
        "recall_unknown": recall,
        "baseline_hits": baseline_hits,
        "retained_baseline_hits": retained,
        "retention": retention,
    }


def _choose_threshold(validation: list[dict], scorer) -> dict:
    best = None
    # Grid is dense enough to exercise the boundary in tests and real data.
    thresholds = [round(0.02 * step, 2) for step in range(1, 50)]
    evaluations = []
    scored = [(example, scorer(example)) for example in validation]
    for threshold in thresholds:
        def decide_with_threshold(example, _threshold=threshold):
            score = scorer(example)
            return score is not None and score >= _threshold

        metrics = evaluate_policy(validation, decide_with_threshold)
        evaluations.append({"threshold": threshold, **metrics})
        if not metrics["hinted"]:
            continue
        if metrics["retention"] is None or metrics["retention"] < MIN_RETENTION:
            continue
        if best is None or (
            (metrics["precision"] or 0),
            metrics["retention"],
            threshold,
        ) > (
            (best["precision"] or -1),
            best["retention"] or 0,
            best["threshold"],
        ):
            best = {"threshold": threshold, **metrics}
    if best is None:
        # No threshold met the retention floor; keep the best precision with
        # retention reported honestly (the caller will mark insufficient).
        best = min(
            evaluations,
            key=lambda item: (-(item["retention"] if item["retention"] is not None else -1),
                              -(item["precision"] if item["precision"] is not None else -1)),
        )
        best = dict(best, retention_floor_met=False)
    else:
        best = dict(best, retention_floor_met=True)
    return best


def choose_zipf_threshold(validation: list[dict]) -> dict:
    results = []
    for threshold in [round(3.0 + 0.05 * step, 2) for step in range(0, 61)]:
        metrics = evaluate_policy(validation, lambda e, t=threshold: baseline_zipf(e, t))
        results.append({"threshold": threshold, **metrics})
    feasible = [r for r in results if r["retention"] is not None
                and r["retention"] >= MIN_RETENTION and r["hinted"]]
    if feasible:
        return dict(max(feasible, key=lambda r: (r["precision"] or 0, r["retention"] or 0)),
                    retention_floor_met=True)
    return dict(min(results, key=lambda r: -(r["retention"] or -1)), retention_floor_met=False)


def build_profile(selection: dict, annotations_db: Path, *,
                  labels_path: Path = LABELS_DB, hints_path: Path = HINTS_DB,
                  l2: float = 0.1, version: str = "hint-selection-logistic-v1") -> tuple[dict, dict]:
    lookup = LabelRowLookup(labels_path, hints_path)
    try:
        train = load_labeled_examples(selection, annotations_db, lookup, "train")
        validation = load_labeled_examples(selection, annotations_db, lookup, "validation")
    finally:
        lookup.close()
    if not train:
        raise ValueError("No confirmed training labels")
    fitted = fit_logistic(train, l2=l2)
    profile = {
        "schema": SCHEMA_VERSION,
        "kind": "logistic_l2",
        "version": version,
        "feature_order": list(FEATURE_NAMES),
        "mean": fitted["mean"],
        "scale": fitted["scale"],
        "weights": fitted["weights"],
        "intercept": fitted["intercept"],
        "threshold": 0.5,
        "training": {
            "sentence_count": len({e["sentence_id"] for e in train}),
            "occurrence_count": fitted["usable_examples"],
            "source": "one reader's confirmed labels",
            "l2": l2,
        },
    }
    validate_profile(profile)
    advanced_metrics = evaluate_policy(validation or train, baseline_advanced)
    most_difficult_metrics = evaluate_policy(validation or train, baseline_most_difficult)
    zipf_choice = choose_zipf_threshold(validation or train)
    model_choice = _choose_threshold(
        validation or train,
        lambda example: probability_for(example, fitted),
    )
    best_threshold = model_choice["threshold"]
    profile["threshold"] = best_threshold
    validate_profile(profile)
    # Prefer the simpler rule when the model does not beat it at equivalent
    # retention. This branch never changes coefficients silently; it records
    # the comparison and reports the simpler policy candidate.
    simple_precision = max(
        advanced_metrics["precision"] or 0,
        most_difficult_metrics["precision"] or 0,
        zipf_choice.get("precision") or 0,
    )
    model_precision = model_choice.get("precision") or 0
    prefer_simple = bool(
        model_choice.get("retention_floor_met")
        and simple_precision >= model_precision
    )
    report = {
        "schema": SCHEMA_VERSION,
        "kind": "training_report",
        "profile_version": version,
        "candidate_preferred": "simple_rule" if prefer_simple else "logistic_l2",
        "threshold": best_threshold,
        "train": {
            "sentences": len({e["sentence_id"] for e in train}),
            "occurrences": len(train),
            "usable_occurrences": fitted["usable_examples"],
            "unknown_occurrences": sum(1 for e in train if e["label"] == 1),
        },
        "validation": {
            "sentences": len({e["sentence_id"] for e in validation}),
            "occurrences": len(validation),
            "advanced": advanced_metrics,
            "most_difficult": most_difficult_metrics,
            "zipf_best": zipf_choice,
            "logistic_best": model_choice,
        },
        "threshold_floor": MIN_RETENTION,
        "note": "Validation selects model and threshold; test labels are never read by train.py.",
    }
    return profile, report


def publish_preset(profile: dict, report: dict, destination: Path, *,
                   attest_single_reader: bool, attest_licensing: bool,
                   efficacy_ok: bool) -> dict:
    """Gate a shareable preset; refuses on missing privacy/licensing/efficacy checks."""
    reasons = []
    try:
        validate_profile(profile)
    except ProfileError as exc:
        reasons.append(f"invalid profile: {exc}")
    if not profile_without_sensitive_keys(profile):
        reasons.append("profile contains word/sentence/identifier-like fields")
    if not attest_single_reader:
        reasons.append("missing disclosure that labels came from one reader")
    if not attest_licensing:
        reasons.append("missing licensing/provenance attestation for NC-SA source data")
    if not efficacy_ok:
        reasons.append("efficacy and uncertainty criteria were not met")
    if reasons:
        return {"published": False, "reasons": reasons}
    public = {
        "schema": profile["schema"],
        "kind": profile["kind"],
        "version": profile["version"],
        "feature_order": profile["feature_order"],
        "mean": profile["mean"],
        "scale": profile["scale"],
        "weights": profile["weights"],
        "intercept": profile["intercept"],
        "threshold": profile["threshold"],
        "training": profile["training"],
        "privacy": {"aggregate_only": True, "single_reader": True},
        "license": {"source_data": "NC-SA; coefficients do not relicense source data"},
    }
    validate_profile(public)
    write_json(destination, public)
    return {"published": True, "path": str(destination), "profile": public, "reasons": []}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=DEFAULT_SELECTION)
    parser.add_argument("--annotations", type=Path, default=DEFAULT_ANNOTATIONS)
    parser.add_argument("--labels", type=Path, default=LABELS_DB)
    parser.add_argument("--hints", type=Path, default=HINTS_DB)
    parser.add_argument("--l2", type=float, default=0.1)
    parser.add_argument("--output", type=Path, default=DEFAULT_PROFILE_DIR / "lexiread-hint-profile.json")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    selection = read_json(args.selection)
    profile, report = build_profile(
        selection, args.annotations, labels_path=args.labels, hints_path=args.hints, l2=args.l2
    )
    write_json(args.output, profile)
    write_json(args.report, report)
    print(f"Profile: {args.output}")
    print(f"Report: {args.report}")
    print(f"Preferred: {report['candidate_preferred']} threshold={report['threshold']}")
    if report["validation"].get("logistic_best"):
        print("Validation:", json.dumps(report["validation"]["logistic_best"], ensure_ascii=False))


if __name__ == "__main__":
    main()
