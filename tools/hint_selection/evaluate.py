"""Evaluate word-selection policies on the same page positions and settings.

Metrics use only confirmed sentence labels. Full page candidates still compete
for line density, spacing, and the page geometry budget. Pre-layout decisions
and simulated painted decisions are reported separately; missing data and
unmatched scanner positions are never silently dropped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sqlite3
import time
from collections import Counter, defaultdict
from pathlib import Path

from .common import (
    HINTS_DB,
    LABELS_DB,
    LOCAL,
    SCHEMA_VERSION,
    SEED,
    connect_read_only,
    is_finite_number,
    read_json,
    word_key,
    write_json,
)
from .corpus import DEFAULT_CAPTURE_DIR, DEFAULT_SELECTION
from .model import load_profile, score_row
from .score import CASE_HINTS, Glossary, LabelSource, classify_row
from .train import MIN_RETENTION

DEFAULT_ANNOTATIONS = LOCAL / "annotations.sqlite3"
DEFAULT_LOCK = LOCAL / "evaluation_lock.json"
DEFAULT_TEST_UNLOCK = LOCAL / "test_unlocked.json"
DEFAULT_TEST_CONSUMED = LOCAL / "test_consumed"
DEFAULT_EVAL_REPORT = LOCAL / "reports" / "evaluation_report.json"
DEFAULT_SETTINGS = {
    "min_band": 5,
    "include_specialist": True,
    "line_density": 2,
    "hint_dictionary": "lexiread-hints",
    "hint_position": "above",
    "font_size": 22,
    "line_spacing": 175,
    "page_width": 600,
    "page_height": 800,
}
MAX_HINTS_PER_PAGE = 64
MAX_WORDS_SCANNED = 1400


class EvaluationError(RuntimeError):
    pass


class TestLockError(EvaluationError):
    pass


def _canonical_hash(payload) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def profile_hash(profile: dict) -> str:
    return _canonical_hash(profile)


def config_signature(selection: dict, profile: dict | None, policy: dict, settings: dict,
                     layout: dict | None = None, labels_meta: dict | None = None) -> str:
    payload = {
        "selection_checksum": selection.get("checksum"),
        "profile_sha256": profile_hash(profile) if profile else None,
        "policy": policy,
        "settings": settings,
        "layout": layout,
        "labels_db": labels_meta or {},
    }
    return _canonical_hash(payload)


def labels_db_meta(labels_path: Path) -> dict:
    connection = connect_read_only(labels_path)
    try:
        meta = dict(connection.execute("SELECT key, value FROM meta"))
        return {
            "schema": meta.get("schema"),
            "version": meta.get("version"),
            "band_policy": meta.get("band_policy"),
        }
    finally:
        connection.close()


def _lock_layout(settings: dict, layout: dict | None = None) -> dict:
    if layout is not None:
        return layout
    return {
        "font_size": settings.get("font_size"),
        "line_spacing": settings.get("line_spacing"),
        "page_width": settings.get("page_width"),
        "page_height": settings.get("page_height"),
    }


def create_test_lock(lock_path: Path, unlock_path: Path, *, selection: dict, profile: dict | None,
                     policy: dict, settings: dict, layout: dict | None = None,
                     labels_meta: dict | None = None) -> dict:
    layout = _lock_layout(settings, layout)
    lock = {
        "schema": SCHEMA_VERSION,
        "kind": "evaluation_lock",
        "selection_checksum": selection.get("checksum"),
        "profile_sha256": profile_hash(profile) if profile else None,
        "policy": policy,
        "settings": settings,
        "layout": layout,
        "signature": config_signature(selection, profile, policy, settings, layout,
                                      labels_meta or {}),
        "labels_db": labels_meta or {},
        "comparison": {
            "baseline": "Advanced (min_band=5, specialist on, 2 hints per line, bundled glossary)",
            "primary_retention_floor": MIN_RETENTION,
            "metrics": "confirmed labeled sentence positions; full-page competition; paired passage bootstrap CI by book",
        },
        "created_at": int(time.time()),
    }
    write_json(lock_path, lock)
    unlock_path.parent.mkdir(parents=True, exist_ok=True)
    unlock_path.write_text(json.dumps({"lock": lock["signature"], "created_at": lock["created_at"]}, indent=2) + "\n", encoding="utf-8")
    return lock


def verify_test_lock(lock_path: Path, *, selection: dict, profile: dict | None,
                     policy: dict, settings: dict, layout: dict | None = None,
                     labels_meta: dict | None = None) -> dict:
    if not lock_path.is_file():
        raise TestLockError("Test lock is missing; lock the validation candidate before opening test")
    layout = _lock_layout(settings, layout)
    lock = read_json(lock_path)
    recorded_meta = lock.get("labels_db") or {}
    current_meta = labels_meta or recorded_meta
    if recorded_meta and current_meta and recorded_meta != current_meta:
        raise TestLockError("Labels database version differs from the recorded test lock")
    expected = config_signature(selection, profile, policy, settings, layout, current_meta)
    if lock.get("signature") != expected:
        raise TestLockError("Candidate, threshold, comparison, or configuration differs from the recorded test lock")
    if lock.get("selection_checksum") != selection.get("checksum"):
        raise TestLockError("Selection checksum differs from the recorded test lock")
    return lock


def consume_test_lock(lock_path: Path, consumed_dir: Path, *, selection: dict, profile: dict | None,
                      policy: dict, settings: dict, layout: dict | None = None,
                      labels_meta: dict | None = None) -> Path:
    lock = verify_test_lock(lock_path, selection=selection, profile=profile, policy=policy,
                            settings=settings, layout=layout, labels_meta=labels_meta)
    consumed_dir.mkdir(parents=True, exist_ok=True)
    marker = consumed_dir / f"test-consumed-{lock['signature'][:24]}.json"
    if marker.exists():
        raise TestLockError("The test split was already opened once for this locked candidate")
    # Consume before reading labels so an interrupted run still cannot peek twice.
    write_json(marker, {"consumed_at": int(time.time()), "signature": lock["signature"]})
    return marker


def load_annotations(selection: dict, annotations_db: Path, split: str, batch_ids: list[str] | None = None):
    connection = sqlite3.connect(f"file:{annotations_db.resolve().as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        checksum = connection.execute("SELECT value FROM meta WHERE key = 'selection_checksum'").fetchone()
        if not checksum or checksum[0] != selection.get("checksum"):
            raise EvaluationError("Annotation database does not match the locked selection")
        allowed_ids = None
        if batch_ids:
            allowed_ids = {
                row[0] for row in connection.execute(
                    "SELECT DISTINCT sentence_id FROM batch_items WHERE batch_id IN ({})".format(
                        ",".join("?" for _ in batch_ids)
                    ), tuple(batch_ids),
                )
            }
        records = connection.execute(
            "SELECT * FROM records WHERE status IN ('confirmed','know_all')"
        ).fetchall()
        labels = []
        confirmed_sentences = 0
        for row in records:
            sentence_id = row["sentence_id"]
            sentence = selection.get("sentences", {}).get(sentence_id)
            if not sentence or sentence.get("split") != split:
                continue
            if allowed_ids is not None and sentence_id not in allowed_ids:
                continue
            confirmed_sentences += 1
            selected = set(json.loads(row["selected_word_ids"]))
            for word in sentence.get("words") or []:
                labels.append({
                    "sentence_id": sentence_id,
                    "word_id": word.get("id"),
                    "word_index": word.get("index"),
                    "surface": word.get("surface"),
                    "key": word.get("key"),
                    "label": 1 if word.get("id") in selected else 0,
                    "book": sentence.get("book"),
                    "page": word.get("page") or sentence.get("page") or 1,
                    "block_path": sentence.get("block_path") or "",
                    "xpointer_start": word.get("xpointer_start"),
                    "xpointer_end": word.get("xpointer_end"),
                    "scanner_match": bool(word.get("scanner_match")),
                })
        return labels, confirmed_sentences
    finally:
        connection.close()


def _label_row(labels: LabelSource, surface: str):
    row = labels.lookup(surface)
    if row is None:
        row = labels.lookup(word_key(surface))
    return row


def _has_definition(glossary: Glossary, surface: str, row: dict | None):
    if row is None:
        return False
    if glossary.usable(surface):
        return True
    canonical = row.get("canonical")
    return bool(canonical and glossary.usable(canonical))


class Policy:
    def __init__(self, name: str, *, profile: dict | None = None, zipf_threshold: float | None = None):
        self.name = name
        self.profile = profile
        self.zipf_threshold = zipf_threshold

    def describe(self) -> dict:
        return {
            "name": self.name,
            "profile_sha256": profile_hash(self.profile) if self.profile else None,
            "threshold": self.profile.get("threshold") if self.profile and self.profile.get("kind") == "logistic_l2" else self.zipf_threshold,
        }

    def filter_and_rank(self, word: dict):
        """Return (eligible_after_settings, rank_key, score, reason)."""
        row = word.get("row")
        if row is None or row.get("band") is None:
            return False, None, None, "no_label"
        if not word.get("settings_ok"):
            return False, None, None, "settings"
        if not word.get("has_definition"):
            return False, None, None, "no_definition"
        band = row.get("band")
        specialist = row.get("specialist") or 0
        old_rank = (-band, -specialist, word.get("order") or 0)
        if self.name == "advanced":
            return True, old_rank, None, None
        if self.name == "most_difficult":
            if band < 6:
                return False, None, None, "model"
            return True, old_rank, None, None
        if self.name == "zipf":
            features = word.get("features") or {}
            zipf = features.get("zipf")
            if zipf is None or self.zipf_threshold is None or zipf > self.zipf_threshold:
                return False, None, None, "model"
            return True, old_rank, None, None
        if self.name == "logistic_l2":
            score = word.get("score")
            if score is None or score < float(self.profile["threshold"]):
                return False, None, score, "model"
            # Score descending; ties use the old band/specialist/order ranking.
            rank = (-score, old_rank)
            return True, rank, score, None
        raise EvaluationError(f"Unknown policy {self.name}")


def _page_layout(page_words: list[dict], policy: Policy, settings: dict):
    """Simulate overlay ranking and line/spacing/budget competition on a page."""
    candidates = []
    misses = {}
    for word in page_words:
        eligible, rank, score, reason = policy.filter_and_rank(word)
        if eligible:
            candidates.append((rank, word))
        else:
            misses[word["id"]] = reason or "model"
    candidates.sort(key=lambda item: item[0])
    selected = []
    selected_by_line_y = []
    geometry_count = 0
    max_hints = MAX_HINTS_PER_PAGE
    line_limit = int(settings.get("line_density", 2))
    for rank, word in candidates:
        if geometry_count >= max_hints:
            misses[word["id"]] = "layout_budget"
            continue
        boxes = word.get("boxes") or []
        if not boxes:
            misses[word["id"]] = "layout_geometry"
            continue
        first = boxes[0]
        y = first.get("y", 0)
        rejected = None
        line_count = 0
        for other in selected:
            other_box = (other.get("boxes") or [{}])[0]
            other_y = other_box.get("y", 0)
            if abs(y - other_y) < 2:
                line_count += 1
                if abs((word.get("order") or 0) - (other.get("order") or 0)) < 8:
                    rejected = "layout_spacing"
                    break
        if rejected:
            misses[word["id"]] = rejected
            continue
        if line_count >= line_limit:
            misses[word["id"]] = "layout_density"
            continue
        geometry_count += 1
        selected.append(word)
    return selected, misses


def _word_from_scanner(item: dict, page: int, labels: LabelSource, glossary: Glossary, settings: dict):
    surface = item.get("text") or item.get("key") or ""
    row = _label_row(labels, surface)
    features = None
    if row is not None:
        from .model import extract_features
        features = extract_features(row)
    return {
        "id": f"{page}:{item.get('pos0')}:{item.get('pos1')}:{item.get('order')}",
        "page": page,
        "order": item.get("order") or 0,
        "surface": surface,
        "key": item.get("key") or word_key(surface),
        "pos0": item.get("pos0"),
        "pos1": item.get("pos1"),
        "boxes": item.get("boxes") or [],
        "row": row,
        "features": features,
        "settings_ok": classify_row(row, min_band=settings.get("min_band", 5),
                                    include_specialist=settings.get("include_specialist", True)),
        "has_definition": _has_definition(glossary, surface, row),
        "canonical": (row or {}).get("canonical"),
    }


def _attach_score(word: dict, profile: dict | None):
    if profile is None or word.get("row") is None:
        word["score"] = None
    else:
        word["score"] = score_row(word["row"], profile)
    return word


def _decision_metric(rows: list[dict], painted_ids: set, baseline_painted_ids: set):
    """rows are labeled positions with candidate/baseline decisions."""
    hinted = sum(1 for row in rows if row["id"] in painted_ids)
    hits = sum(1 for row in rows if row["id"] in painted_ids and row["label"] == 1)
    false_positive = hinted - hits
    unknown = sum(1 for row in rows if row["label"] == 1)
    baseline_hits = sum(1 for row in rows if row["id"] in baseline_painted_ids and row["label"] == 1)
    retained = sum(1 for row in rows if row["id"] in painted_ids and row["id"] in baseline_painted_ids
                   and row["label"] == 1)
    precision = (hits / hinted) if hinted else None
    return {
        "labeled_words": len(rows),
        "unknown": unknown,
        "hinted": hinted,
        "hits": hits,
        "false_positives": false_positive,
        "precision": precision,
        "false_positive_per_1000_words": (false_positive / len(rows) * 1000.0) if rows else None,
        "unknown_helped": hits,
        "recall_unknown": (hits / unknown) if unknown else None,
        "baseline_hits": baseline_hits,
        "retained_baseline_hits": retained,
        "retention": (retained / baseline_hits) if baseline_hits else None,
        "new_hits": sum(1 for row in rows if row["id"] in painted_ids
                        and row["id"] not in baseline_painted_ids and row["label"] == 1),
    }


def _percentile(values: list[float], fraction: float):
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * fraction
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return values[lower]
    weight = position - lower
    return values[lower] * (1 - weight) + values[upper] * weight


def _paired_bootstrap(labeled_rows: list[dict], candidate_painted: set, baseline_painted: set,
                      *, iterations: int = 500, seed: int = SEED):
    passages = defaultdict(list)
    for row in labeled_rows:
        key = (row["book"], row["block_path"])
        passages[key].append(row)
    by_book = defaultdict(list)
    for (book, _), items in passages.items():
        by_book[book].append(items)
    books = sorted(by_book)
    if not books or not labeled_rows:
        return {"precision_diff_ci95": None, "iterations": 0}
    rng = random.Random(seed)
    diffs = []
    for _ in range(iterations):
        collected = []
        for book in books:
            blocks = by_book[book]
            if not blocks:
                continue
            for _ in range(len(blocks)):
                collected.extend(blocks[rng.randrange(len(blocks))])
        if not collected:
            continue
        candidate_hinted = candidate_hits = baseline_hinted = baseline_hits = 0
        for row in collected:
            identifier = row["id"]
            if identifier in candidate_painted:
                candidate_hinted += 1
                if row["label"] == 1:
                    candidate_hits += 1
            if identifier in baseline_painted:
                baseline_hinted += 1
                if row["label"] == 1:
                    baseline_hits += 1
        if candidate_hinted == 0 or baseline_hinted == 0:
            continue
        diffs.append(candidate_hits / candidate_hinted - baseline_hits / baseline_hinted)
    if len(diffs) < max(20, iterations // 5):
        return {"precision_diff_ci95": None, "iterations": len(diffs)}
    low = _percentile(diffs, 0.025)
    high = _percentile(diffs, 0.975)
    return {
        "precision_diff_ci95": [low, high],
        "iterations": len(diffs),
        "method": "paired passage bootstrap within each book",
        "seed": seed,
    }


def assess_target(metrics: dict, *, baseline: dict, ci: dict, confirmed_sentences: int,
                  min_sentences: int = 100) -> dict:
    reasons = []
    insufficient = []
    if metrics.get("baseline_hits", 0) <= 0:
        insufficient.append("no_baseline_hint_hits")
    if confirmed_sentences < min_sentences:
        insufficient.append("insufficient_confirmed_sentences")
    if metrics.get("hinted", 0) <= 0:
        insufficient.append("no_hints_displayed")
    interval = ci.get("precision_diff_ci95")
    if interval is None:
        insufficient.append("precision_ci_unavailable")
    elif interval[0] <= 0:
        insufficient.append("precision_diff_ci_contains_zero")
    if insufficient:
        return {"status": "insufficient_evidence", "reasons": insufficient}
    if metrics.get("retention") is None or metrics["retention"] < MIN_RETENTION:
        reasons.append("retention_below_floor")
    if (metrics.get("precision") or 0) <= (baseline.get("precision") or 0):
        reasons.append("precision_not_higher_than_advanced")
    if (metrics.get("false_positive_per_1000_words") or 0) >= (baseline.get("false_positive_per_1000_words") or 0):
        reasons.append("false_positives_not_lower_than_advanced")
    if reasons:
        return {"status": "not_met", "reasons": reasons}
    return {"status": "meets_target", "reasons": []}


def _canonical_lemma(label_source: LabelSource, surface: str) -> str:
    row = _label_row(label_source, surface)
    canonical = (row or {}).get("canonical")
    return str(canonical) if canonical else word_key(surface)


def lemma_coverage(selection: dict, annotations_db: Path, split: str, label_source: LabelSource,
                   labels: list[dict], batch_ids: list[str] | None = None) -> dict:
    prior = set()
    prior_splits = {"test": ("train", "validation"), "validation": ("train", "train")}.get(split, ())
    for prior_split in prior_splits:
        try:
            prior_labels, _ = load_annotations(selection, annotations_db, prior_split)
        except EvaluationError:
            continue
        for row in prior_labels:
            prior.add(_canonical_lemma(label_source, row["surface"]))
    all_lemmas = {_canonical_lemma(label_source, row["surface"]) for row in labels}
    unknown_rows = [row for row in labels if row["label"] == 1]
    unknown_lemmas = {_canonical_lemma(label_source, row["surface"]) for row in unknown_rows}
    unseen = all_lemmas - prior
    unseen_unknown = unknown_lemmas - prior
    return {
        "prior_splits": list(dict.fromkeys(prior_splits)),
        "occurrences": len(labels),
        "distinct_surface_keys": len({row["key"] for row in labels}),
        "distinct_canonical_lemmas": len(all_lemmas),
        "unknown_occurrences": len(unknown_rows),
        "unknown_distinct_canonical_lemmas": len(unknown_lemmas),
        "unseen_canonical_lemmas": len(unseen),
        "unseen_occurrences": sum(1 for row in labels
                                  if _canonical_lemma(label_source, row["surface"]) in unseen),
        "unseen_unknown_canonical_lemmas": len(unseen_unknown),
        "unseen_unknown_occurrences": sum(
            1 for row in unknown_rows
            if _canonical_lemma(label_source, row["surface"]) in unseen
        ),
    }


def _evaluate_policy_impl(selection: dict, captures: dict[str, dict], annotations_db: Path, *,
                          policy: Policy, settings: dict,
                          labels_path: Path, hints_path: Path, split: str,
                          batch_ids: list[str] | None, min_sentences: int,
                          bootstrap_iterations: int, profile: dict | None,
                          lock_path: Path | None, consumed_dir: Path | None,
                          rendered_overlay: dict | None = None) -> dict:
    settings = {**DEFAULT_SETTINGS, **(settings or {})}
    if split == "test":
        if lock_path is None or consumed_dir is None:
            raise TestLockError("Test evaluation requires an explicit lock path and consumed directory")
        consume_test_lock(lock_path, consumed_dir, selection=selection, profile=profile,
                          policy=policy.describe(), settings=settings,
                          labels_meta=labels_db_meta(labels_path))
    labels, confirmed_sentences = load_annotations(selection, annotations_db, split, batch_ids)
    if not labels:
        return _empty_report(selection, policy, split, confirmed_sentences, settings)

    label_source = LabelSource(labels_path)
    glossary = Glossary(hints_path)
    try:
        # Build scanner word maps only for pages that contain confirmed labels.
        needed_pages = {(label["book"], label["page"]) for label in labels}
        scanner_pages = {}
        recorded_positions = defaultdict(set)
        for book, capture in captures.items():
            if isinstance(capture, (str, Path)):
                capture = read_json(Path(capture))
            for page_record in capture.get("pages") or []:
                page_number = page_record.get("page")
                key = (book, page_number)
                if key not in needed_pages:
                    continue
                words = []
                for item in page_record.get("scanner") or []:
                    word = _word_from_scanner(item, page_number, label_source, glossary, settings)
                    word["book"] = book
                    _attach_score(word, profile)
                    words.append(word)
                scanner_pages[key] = words
                for item in page_record.get("rendered") or []:
                    if item.get("painted", True):
                        recorded_positions[key].add((item.get("pos0"), item.get("pos1")))
        # Match each labeled sentence word to its page scanner position.
        labeled_rows = []
        page_labeled = defaultdict(list)
        for label in labels:
            key = (label["book"], label["page"])
            match = None
            for word in scanner_pages.get(key, []):
                if word["pos0"] == label["xpointer_start"] and word["pos1"] == label["xpointer_end"]:
                    match = word
                    break
            if match is None:
                row = _label_row(label_source, label["surface"])
                match = {
                    "id": f"unmatched:{label['sentence_id']}:{label['word_id']}",
                    "page": label["page"],
                    "order": 0,
                    "surface": label["surface"],
                    "key": label["key"],
                    "pos0": label["xpointer_start"],
                    "pos1": label["xpointer_end"],
                    "boxes": [],
                    "row": row,
                    "settings_ok": classify_row(row, min_band=settings["min_band"],
                                                include_specialist=settings["include_specialist"]),
                    "has_definition": _has_definition(glossary, label["surface"], row),
                    "canonical": (row or {}).get("canonical"),
                    "book": label["book"],
                }
                _attach_score(match, profile)
                match["in_scanner"] = False
            else:
                match["in_scanner"] = True
            row_for_metrics = dict(label)
            row_for_metrics["id"] = label["word_id"]
            row_for_metrics["page_word_id"] = match["id"]
            row_for_metrics["page_word"] = match
            labeled_rows.append(row_for_metrics)
            page_labeled[key].append(row_for_metrics)

        baseline_policy = Policy("advanced")
        recorded_painted = set()
        for row in labeled_rows:
            page_word = row["page_word"]
            if page_word.get("in_scanner", True):
                pos = (page_word.get("pos0"), page_word.get("pos1"))
                if pos in recorded_positions.get((row["book"], row["page"]), set()):
                    recorded_painted.add(row["word_id"])

        def prelayout_for(policy_obj):
            result = set()
            for row in labeled_rows:
                page_word = dict(row["page_word"])
                page_word["score"] = _score_for_word(page_word, policy_obj.profile)
                eligible, _, _, _ = policy_obj.filter_and_rank(page_word)
                if eligible:
                    result.add(row["word_id"])
            return result

        def painted_for(policy_obj, overlay_positions=None):
            painted = set()
            misses = Counter()
            for (book, page_number), rows in page_labeled.items():
                if overlay_positions is not None:
                    positions = overlay_positions.get((book, page_number), set())
                    page_misses = {}
                else:
                    base_words = scanner_pages.get((book, page_number), [])
                    page_words = [dict(word, score=_score_for_word(word, policy_obj.profile))
                                  for word in base_words]
                    selected, page_misses = _page_layout(page_words, policy_obj, settings)
                    positions = {(word["pos0"], word["pos1"]) for word in selected}
                for row in rows:
                    page_word = row["page_word"]
                    identifier = row["word_id"]
                    pos = (page_word.get("pos0"), page_word.get("pos1"))
                    if page_word.get("in_scanner", True) and pos in positions:
                        painted.add(identifier)
                    elif row["label"] == 1:
                        if not page_word.get("in_scanner", True):
                            misses["unmatched_scanner"] += 1
                        elif overlay_positions is not None:
                            misses["rendered_omitted"] += 1
                        elif page_misses.get(page_word["id"]):
                            misses[page_misses[page_word["id"]]] += 1
                        else:
                            misses["not_painted"] += 1
            return painted, misses

        baseline_prelayout = prelayout_for(baseline_policy)
        baseline_painted, baseline_misses = painted_for(baseline_policy)
        candidate_prelayout = prelayout_for(policy)
        candidate_painted, miss_reasons = painted_for(policy, rendered_overlay)
        painted_source = "recorded_overlay" if rendered_overlay is not None else "layout_simulation"

        # Simple alternatives are evaluated on the same pages and settings so
        # the report shows the best simple filter at the same retention floor.
        simple_reports = []
        simple_defs = [baseline_policy, Policy("most_difficult")]
        for threshold in (2.0, 2.5, 3.0, 3.5, 4.0):
            simple_defs.append(Policy("zipf", zipf_threshold=threshold))
        seen_simple = set()
        for simple in simple_defs:
            description = simple.describe()
            key = (description.get("name"), description.get("threshold"))
            if key in seen_simple:
                continue
            seen_simple.add(key)
            if simple is baseline_policy or simple.name == "advanced":
                painted_set = baseline_painted
                simple_misses = baseline_misses
            else:
                painted_set, simple_misses = painted_for(simple)
            metrics = _decision_metric(labeled_rows, painted_set, baseline_painted)
            simple_reports.append({
                "policy": description,
                "metrics": metrics,
                "miss_reasons_unknown": dict(simple_misses),
            })
        feasible_simple = [
            item for item in simple_reports
            if item["metrics"]["retention"] is not None
            and item["metrics"]["retention"] >= MIN_RETENTION
            and item["metrics"]["hinted"] > 0
        ]
        simple_best = None
        if feasible_simple:
            simple_best = max(
                feasible_simple,
                key=lambda item: (
                    item["metrics"]["precision"] or 0,
                    item["metrics"]["retention"] or 0,
                ),
            )

        pre_metrics = _decision_metric(labeled_rows, candidate_prelayout, baseline_prelayout)
        painted_metrics = _decision_metric(labeled_rows, candidate_painted, baseline_painted)
        per_book = {}
        for book in sorted({row["book"] for row in labeled_rows}):
            rows = [row for row in labeled_rows if row["book"] == book]
            per_book[book] = {
                "painted": _decision_metric(rows, candidate_painted, baseline_painted),
                "pre_layout": _decision_metric(rows, candidate_prelayout, baseline_prelayout),
            }
        ci = _paired_bootstrap(labeled_rows, candidate_painted, baseline_painted,
                               iterations=bootstrap_iterations)
        baseline_metrics = _decision_metric(labeled_rows, baseline_painted, baseline_painted)
        recorded_metrics = _decision_metric(labeled_rows, recorded_painted, recorded_painted)
        assessment = assess_target(
            painted_metrics, baseline=baseline_metrics, ci=ci,
            confirmed_sentences=confirmed_sentences, min_sentences=min_sentences,
        )
        simple_rule_preferred = bool(
            simple_best is not None
            and (painted_metrics.get("precision") or 0)
            <= (simple_best["metrics"].get("precision") or 0)
        )
        if rendered_overlay is not None:
            recorded_candidate_metrics = _decision_metric(
                labeled_rows, candidate_painted, baseline_painted
            )
        else:
            recorded_candidate_metrics = None
        return {
            "schema": SCHEMA_VERSION,
            "kind": "evaluation_report",
            "split": split,
            "policy": policy.describe(),
            "settings": settings,
            "confirmed_sentences": confirmed_sentences,
            "pre_layout": pre_metrics,
            "painted": painted_metrics,
            "painted_source": painted_source,
            "painted_recorded_candidate": recorded_candidate_metrics,
            "baseline_advanced": {
                "painted": baseline_metrics,
                "pre_layout": _decision_metric(labeled_rows, baseline_prelayout, baseline_prelayout),
                "recorded_rendered": recorded_metrics,
            },
            "simple_comparison": {
                "policies": simple_reports,
                "best_at_retention_floor": simple_best,
                "simple_rule_preferred": simple_rule_preferred,
            },
            "lemma_coverage": lemma_coverage(
                selection, annotations_db, split, label_source, labels, batch_ids
            ),
            "per_book": per_book,
            "bootstrap": ci,
            "miss_reasons_unknown": dict(miss_reasons),
            "assessment": assessment,
            "full_page_competition": True,
            "metrics_scope": "confirmed labeled sentence positions only; full pages compete for layout",
            "layout_simulation": painted_source == "layout_simulation",
            "layout_simulation_note": (
                "spacing, line density, geometry budget; actual pixels need a KOReader run"
                if painted_source == "layout_simulation" else
                "candidate uses recorded KOReader overlay positions; simulation comparison remains separate"
            ),
        }
    finally:
        label_source.close()
        glossary.close()


def _score_for_word(word: dict, profile: dict | None):
    if profile is None or word.get("row") is None:
        return None
    return score_row(word["row"], profile)


def _empty_report(selection, policy, split, confirmed_sentences, settings):
    return {
        "schema": SCHEMA_VERSION,
        "kind": "evaluation_report",
        "split": split,
        "policy": policy.describe(),
        "settings": settings,
        "confirmed_sentences": confirmed_sentences,
        "pre_layout": _decision_metric([], set(), set()),
        "painted": _decision_metric([], set(), set()),
        "per_book": {},
        "bootstrap": {"precision_diff_ci95": None, "iterations": 0},
        "miss_reasons_unknown": {},
        "assessment": {"status": "insufficient_evidence",
                       "reasons": ["no_confirmed_sentences"]},
    }


def evaluate_policy(selection: dict, captures: dict[str, dict], annotations_db: Path, *,
                          policy: Policy, settings: dict | None = None,
                          labels_path: Path = LABELS_DB, hints_path: Path = HINTS_DB,
                          split: str = "validation", batch_ids: list[str] | None = None,
                          min_sentences: int = 100, bootstrap_iterations: int = 500,
                          profile: dict | None = None, lock_path: Path | None = None,
                          consumed_dir: Path | None = None,
                          rendered_overlay: dict | None = None) -> dict:
    merged = {**DEFAULT_SETTINGS, **(settings or {})}
    return _evaluate_policy_impl(
        selection, captures, annotations_db, policy=policy, settings=merged,
        labels_path=labels_path, hints_path=hints_path, split=split, batch_ids=batch_ids,
        min_sentences=min_sentences, bootstrap_iterations=bootstrap_iterations,
        profile=profile, lock_path=lock_path, consumed_dir=consumed_dir,
        rendered_overlay=rendered_overlay,
    )



def prepare_rendered_targets(selection: dict, annotations_db: Path, split: str,
                             book: str, output_path: Path,
                             batch_ids: list[str] | None = None) -> dict:
    labels, _ = load_annotations(selection, annotations_db, split, batch_ids)
    pages = defaultdict(list)
    for label in labels:
        if label["book"] != book:
            continue
        pages[label["page"]].append({
            "sentence_id": label["sentence_id"],
            "word_id": label["word_id"],
            "pos0": label["xpointer_start"],
            "pos1": label["xpointer_end"],
        })
    payload = {
        "schema": SCHEMA_VERSION,
        "kind": "hint_eval_targets",
        "selection_checksum": selection.get("checksum"),
        "split": split,
        "book": book,
        "pages": [
            {"page": page, "words": words}
            for page, words in sorted(pages.items(), key=lambda item: item[0])
        ],
    }
    write_json(output_path, payload)
    return payload


def load_rendered_overlay(directory: Path, book: str, policy: str) -> dict:
    path = Path(directory) / f"rendered-{book}-{policy}.json"
    if not path.is_file():
        raise EvaluationError(f"Missing rendered overlay {path}")
    payload = read_json(path)
    if payload.get("book") != book or payload.get("policy") != policy:
        raise EvaluationError("Rendered overlay book/policy mismatch")
    positions = defaultdict(set)
    for page in payload.get("pages") or []:
        for item in page.get("rendered") or []:
            if item.get("painted", True):
                positions[(book, page.get("page"))].add((item.get("pos0"), item.get("pos1")))
    return dict(positions)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=DEFAULT_SELECTION)
    parser.add_argument("--captures", type=Path, default=DEFAULT_CAPTURE_DIR)
    parser.add_argument("--annotations", type=Path, default=DEFAULT_ANNOTATIONS)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--policy", choices=("advanced", "most_difficult", "zipf", "logistic_l2"),
                        default="advanced")
    parser.add_argument("--zipf-threshold", type=float, default=None)
    parser.add_argument("--split", default="validation", choices=("train", "validation", "test"))
    parser.add_argument("--min-sentences", type=int, default=100)
    parser.add_argument("--bootstrap", type=int, default=500)
    parser.add_argument("--prepare-targets", metavar="BOOK",
                        help="write confirmed-page targets for tests/hint_selection_eval.lua")
    parser.add_argument("--targets-out", type=Path)
    parser.add_argument("--render-dir", type=Path,
                        help="use rendered-<book>-<policy>.json from eval-hints as actual overlay")
    parser.add_argument("--book", help="book key for --render-dir")
    parser.add_argument("--lock-test", action="store_true",
                        help="record the candidate lock and unlock test annotation")
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--unlock", type=Path, default=DEFAULT_TEST_UNLOCK)
    parser.add_argument("--consumed-dir", type=Path, default=DEFAULT_TEST_CONSUMED)
    parser.add_argument("--report", type=Path, default=DEFAULT_EVAL_REPORT)
    args = parser.parse_args()
    selection = read_json(args.selection)
    profile = load_profile(args.profile) if args.profile else None
    if args.policy == "logistic_l2" and profile is None:
        parser.error("--profile is required for logistic_l2")
    policy = Policy(args.policy, profile=profile, zipf_threshold=args.zipf_threshold)
    if args.prepare_targets:
        if not args.targets_out:
            parser.error("--targets-out is required with --prepare-targets")
        prepare_rendered_targets(
            selection, args.annotations, args.split, args.prepare_targets,
            args.targets_out, batch_ids=args.batch_ids if hasattr(args, "batch_ids") else None,
        )
        print(args.targets_out)
        return
    if args.lock_test:
        labels_meta = labels_db_meta(LABELS_DB)
        lock = create_test_lock(
            args.lock, args.unlock, selection=selection, profile=profile,
            policy=policy.describe(), settings=DEFAULT_SETTINGS,
            labels_meta=labels_meta,
        )
        print(f"Recorded test lock {lock['signature']} and unlocked test annotation")
        return
    captures = {}
    for book in {sentence.get("book") for sentence in selection.get("sentences", {}).values()
                 if sentence.get("split") == args.split}:
        path = args.captures / f"capture-{book}.json"
        if not path.is_file():
            raise SystemExit(f"Missing capture {path}")
        captures[book] = path
    rendered_overlay = None
    if args.render_dir:
        if not args.book:
            parser.error("--book is required with --render-dir")
        rendered_overlay = load_rendered_overlay(args.render_dir, args.book, args.policy)
    report = evaluate_policy(
        selection, captures, args.annotations, policy=policy, profile=profile,
        split=args.split, min_sentences=args.min_sentences,
        bootstrap_iterations=args.bootstrap, lock_path=args.lock,
        consumed_dir=args.consumed_dir, rendered_overlay=rendered_overlay,
    )
    write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    print(args.report)


if __name__ == "__main__":
    main()
