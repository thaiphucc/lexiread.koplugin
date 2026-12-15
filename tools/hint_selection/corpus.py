"""Build the locked, seeded sentence sample from captured KOReader pages.

The output stays under ``.lexiread-local/word-hint/``. It is derived from
public-domain Project Gutenberg test books, never from the reader's lookup
history, Known/Hidden list, review cards, or the target list in
``tests/real_world.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import time
from collections import Counter, defaultdict
from pathlib import Path

from .common import (
    BOOK_META,
    LOCAL,
    SCHEMA_VERSION,
    SEED,
    SPLIT_BOOKS,
    SPLIT_QUOTAS,
    WORD_RE,
    book_sha256,
    clean_text,
    read_json,
    sentence_is_candidate,
    sha256_bytes,
    split_sentence_spans,
    tokenize_words,
    word_key,
    write_json,
)

TOKENIZER_VERSION = "hint-selection-tokenizer-v1"
TOKENIZER_PATTERN = WORD_RE.pattern
DEFAULT_CAPTURE_DIR = LOCAL / "captures"
DEFAULT_SELECTION = LOCAL / "selection.json"

FRONT_MATTER_MARKERS = (
    "project gutenberg",
    "gutenberg license",
    "this ebook is for",
    "end of the project",
    "start of the project",
    "produced by",
    "transcriber",
    "table of contents",
    "prepared by",
    "all rights reserved",
    "return to table of contents",
)

TOC_LINE_RE = re.compile(r"(?:\.\s*){2,}\d+\s*$|\.{3,}\s*\d+")


def _canonical_hash_sort_key(seed: int, book: str, identifier: str) -> bytes:
    return hashlib.sha256(f"{seed}:{book}:{identifier}".encode("utf-8")).digest()


def _exclusion_reason(block: dict, text: str) -> str | None:
    tag = (block.get("tag") or "").lower()
    path = (block.get("path") or "").lower()
    lowered = text.casefold()
    if tag in {"nav", "script", "style", "title"} or "toc" in path:
        return "toc"
    for marker in FRONT_MATTER_MARKERS:
        if marker in lowered:
            return "license_or_front_matter"
    if TOC_LINE_RE.search(text):
        return "toc"
    if text.count("\n") >= 4 and sum(1 for line in text.splitlines() if TOC_LINE_RE.search(line)) >= 2:
        return "toc"
    if len(text) > 12000:
        return "oversized_block"
    return None


def _find_word(text: str, surface: str, cursor: int) -> int:
    if not surface:
        return -1
    start = cursor
    while True:
        index = text.find(surface, start)
        if index < 0:
            return -1
        before = text[index - 1] if index > 0 else ""
        after = text[index + len(surface)] if index + len(surface) < len(text) else ""
        if (not before or not before.isalnum()) and (not after or not after.isalnum()):
            return index
        start = index + 1


def _align_tokens(text: str, tokens: list[dict]) -> tuple[list[dict], int]:
    aligned = []
    seen = set()
    cursor = 0
    unmatched = 0
    for token in tokens:
        pos_key = (token.get("pos0"), token.get("pos1"))
        if pos_key in seen:
            continue
        seen.add(pos_key)
        surface = clean_text(str(token.get("text") or ""))
        if not surface:
            unmatched += 1
            continue
        index = _find_word(text, surface, cursor)
        if index < 0:
            unmatched += 1
            continue
        end = index + len(surface)
        aligned.append({
            "char_start": index,
            "char_end": end,
            "surface": surface,
            "key": word_key(surface),
            "pos0": token.get("pos0"),
            "pos1": token.get("pos1"),
            "page": token.get("page"),
            "order": token.get("order"),
            "node_path": token.get("node_path"),
            "scanner_match": bool(token.get("scanner_match")),
        })
        cursor = end
    aligned.sort(key=lambda item: (item["char_start"], item["char_end"]))
    return aligned, unmatched


def _align_scanner(text: str, native: list[dict], pages: list[dict]) -> tuple[list[dict], int]:
    """Map page scanner candidates to block character spans by XPointer.

    Raw scanner order can differ by one token at a page edge, so matching uses
    the native XPointer endpoints (start of the first fragment and end of the
    last fragment for contractions) rather than token order.
    """
    pos0_map = {}
    pos1_map = {}
    for token in native:
        if token.get("pos0"):
            pos0_map[token["pos0"]] = token
        if token.get("pos1"):
            pos1_map[token["pos1"]] = token
    aligned = []
    unmatched = 0
    seen = set()
    for page in pages:
        for item in page.get("scanner") or []:
            span_key = (item.get("pos0"), item.get("pos1"))
            if span_key in seen:
                continue
            start_token = pos0_map.get(item.get("pos0"))
            end_token = pos1_map.get(item.get("pos1"))
            if start_token is None and end_token is None:
                continue
            if start_token is None or end_token is None:
                unmatched += 1
                seen.add(span_key)
                continue
            char_start = start_token["char_start"]
            char_end = end_token["char_end"]
            if char_end <= char_start:
                unmatched += 1
                seen.add(span_key)
                continue
            surface = clean_text(str(item.get("text") or ""))
            if not surface:
                unmatched += 1
                seen.add(span_key)
                continue
            # Keep the scanner's own key and span; the text slice confirms
            # the block alignment for coverage diagnostics.
            slice_text = text[char_start:char_end]
            aligned.append({
                "char_start": char_start,
                "char_end": char_end,
                "surface": surface,
                "key": word_key(surface),
                "pos0": item.get("pos0"),
                "pos1": item.get("pos1"),
                "page": page.get("page"),
                "order": item.get("order"),
                "boxes": item.get("boxes") or [],
                "slice_matches": clean_text(slice_text).casefold() == surface.casefold(),
            })
            seen.add(span_key)
    aligned.sort(key=lambda item: (item["char_start"], item["char_end"]))
    return aligned, unmatched


def _sentence_words(text: str, sentence_start: int, sentence_end: int,
                    native: list[dict], scanner: list[dict], *, page: int | None) -> tuple[list[dict], int]:
    sentence_text = text[sentence_start:sentence_end]
    words = []
    unmatched = 0
    for index, (rel_start, rel_end, surface) in enumerate(tokenize_words(sentence_text), start=1):
        start = sentence_start + rel_start
        end = sentence_start + rel_end
        overlapping_native = [
            token for token in native
            if token["char_start"] < end and token["char_end"] > start
        ]
        overlapping_scanner = [
            item for item in scanner
            if item["char_start"] <= start and item["char_end"] >= end
        ]
        exact_scanner = [
            item for item in overlapping_scanner
            if item["char_start"] == start and item["char_end"] == end
            and item["key"] == word_key(surface)
        ]
        pos0 = None
        pos1 = None
        if overlapping_native:
            first = min(overlapping_native, key=lambda item: item["char_start"])
            last = max(overlapping_native, key=lambda item: item["char_end"])
            pos0, pos1 = first.get("pos0"), last.get("pos1")
        if (not pos0 or not pos1) and exact_scanner:
            pos0, pos1 = exact_scanner[0].get("pos0"), exact_scanner[0].get("pos1")
        scanner_matched = bool(exact_scanner)
        native_whole = bool(overlapping_native) and all(
            token["char_start"] >= start and token["char_end"] <= end
            for token in overlapping_native
        ) and (
            min(token["char_start"] for token in overlapping_native) == start
            and max(token["char_end"] for token in overlapping_native) == end
        )
        if not scanner_matched:
            unmatched += 1
        words.append({
            "index": index,
            "start": rel_start,
            "end": rel_end,
            "surface": surface,
            "key": word_key(surface),
            "xpointer_start": pos0,
            "xpointer_end": pos1,
            "page": page,
            "scanner_match": scanner_matched,
            "scanner_split": bool(overlapping_scanner) and not scanner_matched,
            "native_match": native_whole,
        })
    return words, unmatched


def _sentence_id(epub_sha: str, start: str | None, end: str | None) -> str:
    raw = f"{epub_sha.lower()}|{start or ''}|{end or ''}".encode("utf-8")
    return sha256_bytes(raw)


def _extract_sentences(book: str, capture: dict, meta: dict, seen_blocks: set | None = None,
                       seen_sentences: set | None = None) -> tuple[list[dict], dict, list[dict]]:
    text_counts = Counter()
    sentences = []
    unmatched_scanner_records = []
    coverage = {
        "blocks_total": len(capture.get("blocks") or []),
        "blocks_excluded": Counter(),
        "duplicate_passages": 0,
        "duplicate_sentences": 0,
        "sentences_total": 0,
        "sentences_excluded": Counter(),
        "unmatched_scanner_tokens": 0,
        "unmatched_native_tokens": 0,
        "missing_xpointer_sentences": 0,
        "cross_page_sentences": 0,
        "scanner_unmatched_words": 0,
        "sentences_with_unmatched_scanner": 0,
        "rendered_items_total": 0,
        "rendered_items_matching_scanner": 0,
        "rendered_items_unmatched_scanner": 0,
        "words_without_native_match": 0,
        "words_total": 0,
    }
    pages = capture.get("pages") or []
    pages_by_page = {page.get("page"): page for page in pages}
    scanner_positions = set()
    for page in pages:
        for item in page.get("scanner") or []:
            scanner_positions.add((item.get("pos0"), item.get("pos1")))
    for page in pages:
        for item in page.get("rendered") or []:
            if not item.get("painted", True):
                continue
            coverage["rendered_items_total"] += 1
            if (item.get("pos0"), item.get("pos1")) in scanner_positions:
                coverage["rendered_items_matching_scanner"] += 1
            else:
                coverage["rendered_items_unmatched_scanner"] += 1

    seen_blocks = seen_blocks if seen_blocks is not None else set()
    seen_sentences = seen_sentences if seen_sentences is not None else set()
    epub_sha = capture.get("epub_sha256", "")
    ordered_blocks = sorted(
        capture.get("blocks") or [],
        key=lambda block: (
            block.get("page_first") or 0,
            min((word.get("order") or 0 for word in block.get("words") or []), default=0),
            block.get("path") or "",
        ),
    )
    for block in ordered_blocks:
        text = block.get("text")
        if not isinstance(text, str) or not text.strip():
            coverage["blocks_excluded"]["empty_block"] += 1
            continue
        reason = _exclusion_reason(block, text)
        if reason:
            coverage["blocks_excluded"][reason] += 1
            continue
        normalized_block = clean_text(text).casefold()
        block_digest = sha256_bytes(normalized_block.encode("utf-8"))
        if block_digest in seen_blocks:
            coverage["duplicate_passages"] += 1
            continue
        seen_blocks.add(block_digest)

        native, native_unmatched = _align_tokens(text, block.get("words") or [])
        coverage["unmatched_native_tokens"] += native_unmatched
        relevant_pages = [
            pages_by_page[number]
            for number in range(
                int(block.get("page_first") or 1),
                int(block.get("page_last") or block.get("page_first") or 1) + 1,
            )
            if number in pages_by_page
        ]
        scanner, scanner_unmatched = _align_scanner(text, native, relevant_pages)
        coverage["unmatched_scanner_tokens"] += scanner_unmatched

        for span_start, span_end in split_sentence_spans(text):
            sentence_text = text[span_start:span_end].strip()
            if not sentence_is_candidate(sentence_text):
                if len(sentence_text) < 24:
                    reason = "too_short"
                elif len(sentence_text) > 500:
                    reason = "too_long"
                elif not sentence_text or sentence_text[-1] not in ".?!\"'”’)]":
                    reason = "no_terminal_punctuation"
                else:
                    reason = "too_few_words"
                coverage["sentences_excluded"][reason] += 1
                continue
            normalized_sentence = clean_text(sentence_text).casefold()
            sentence_digest = sha256_bytes(normalized_sentence.encode("utf-8"))
            if sentence_digest in seen_sentences:
                coverage["duplicate_sentences"] += 1
                continue
            seen_sentences.add(sentence_digest)

            words, unmatched_words = _sentence_words(
                text, span_start, span_end, native, scanner, page=None
            )
            coverage["words_total"] += len(words)
            coverage["scanner_unmatched_words"] += unmatched_words
            if unmatched_words:
                coverage["sentences_with_unmatched_scanner"] += 1
            coverage["words_without_native_match"] += sum(
                1 for word in words if not word.get("native_match")
            )
            if not words:
                coverage["sentences_excluded"]["no_words"] += 1
                continue
            if not words[0].get("xpointer_start") or not words[-1].get("xpointer_end"):
                coverage["missing_xpointer_sentences"] += 1
                coverage["sentences_excluded"]["missing_xpointer"] += 1
                unmatched_scanner_records.append({
                    "book": book,
                    "text": sentence_text,
                    "words": words,
                })
                continue
            pages_for_words = []
            for word in words:
                overlapping_native = [
                    token for token in native
                    if token["char_start"] < span_start + word["end"]
                    and token["char_end"] > span_start + word["start"]
                ]
                word_pages = [token.get("page") for token in overlapping_native if token.get("page")]
                word["page"] = word_pages[0] if word_pages else block.get("page_first")
                pages_for_words.append(word["page"])
            if len(set(pages_for_words)) > 1:
                coverage["cross_page_sentences"] += 1
                coverage["sentences_excluded"]["cross_page"] += 1
                continue
            page = pages_for_words[0] or block.get("page_first") or 1
            for word in words:
                word["page"] = page
            xp_start = words[0]["xpointer_start"]
            xp_end = words[-1]["xpointer_end"]
            identifier = _sentence_id(epub_sha, xp_start, xp_end)
            words_for_sentence = []
            for ordinal, word in enumerate(words, start=1):
                item = dict(word)
                item["id"] = f"{identifier}:{ordinal}"
                words_for_sentence.append(item)
            sentences.append({
                "id": identifier,
                "book": book,
                "author": meta["author"],
                "genre": meta["genre"],
                "split": meta["split"],
                "title": meta["title"],
                "text": sentence_text,
                "block_path": block.get("path") or "",
                "page": page,
                "xpointer_start": xp_start,
                "xpointer_end": xp_end,
                "epub_sha256": epub_sha.lower(),
                "scanner_unmatched_words": unmatched_words,
                "words": words_for_sentence,
            })
            coverage["sentences_total"] += 1
    return sentences, coverage, unmatched_scanner_records


def _selection_checksum(payload: dict) -> str:
    unsigned = {key: value for key, value in payload.items() if key != "checksum"}
    import json
    data = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(data)


def build_selection(
    captures: dict[str, dict],
    *,
    book_meta: dict = BOOK_META,
    source_hashes: dict[str, str] | None = None,
    quotas: dict[str, int] = SPLIT_QUOTAS,
    seed: int = SEED,
    verify_sources: bool = True,
) -> tuple[dict, dict]:
    """Return (selection, aggregate_report) for synthetic or real captures."""
    coverage = {}
    sentences_by_book = {}
    unmatched_sentences = []
    shared_blocks = set()
    shared_sentences = set()
    for book, meta in sorted(book_meta.items(), key=lambda item: list(book_meta).index(item[0])):
        if book not in captures:
            raise ValueError(f"Missing capture for book {book}")
        capture = captures[book]
        if isinstance(capture, (str, Path)):
            capture = read_json(Path(capture))
        if capture.get("schema") != 1:
            raise ValueError(f"Unsupported capture schema for {book}: {capture.get('schema')}")
        expected_sha = (source_hashes or {}).get(book)
        actual_sha = str(capture.get("epub_sha256") or "").lower()
        if verify_sources and expected_sha and actual_sha != expected_sha.lower():
            raise ValueError(f"Capture EPUB hash mismatch for {book}")
        sentences, book_coverage, unmatched = _extract_sentences(
            book, capture, meta, shared_blocks, shared_sentences
        )
        sentences_by_book[book] = sentences
        coverage[book] = {
            key: (dict(value) if isinstance(value, Counter) else value)
            for key, value in book_coverage.items()
        }
        unmatched_sentences.extend(unmatched)

    split_books = defaultdict(list)
    for book, meta in book_meta.items():
        split_books[meta["split"]].append(book)

    allocation = {}
    fallback_groups = {}
    for split, quota in quotas.items():
        books = sorted(
            [book for book in split_books.get(split, []) if book in book_meta],
            key=lambda name: list(book_meta).index(name),
        )
        if not books:
            continue
        per_book = {book: [] for book in books}
        for book in books:
            ordered = sorted(
                sentences_by_book[book],
                key=lambda sentence: _canonical_hash_sort_key(seed, book, sentence["id"]),
            )
            per_book[book] = ordered
        selected = []
        cursors = {book: 0 for book in books}
        while len(selected) < quota:
            progressed = False
            for book in books:
                if len(selected) >= quota:
                    break
                cursor = cursors[book]
                if cursor < len(per_book[book]):
                    sentence = per_book[book][cursor]
                    cursors[book] = cursor + 1
                    selected.append(sentence)
                    progressed = True
                else:
                    # Fall through to another book that still has candidates.
                    for alternate in books:
                        alt_cursor = cursors[alternate]
                        if alt_cursor < len(per_book[alternate]):
                            selected.append(per_book[alternate][alt_cursor])
                            cursors[alternate] = alt_cursor + 1
                            progressed = True
                            break
            if not progressed:
                break
        allocation[split] = selected
        groups = {}
        for book in books:
            remaining = per_book[book][cursors[book]:]
            groups[book] = [sentence["id"] for sentence in remaining]
        fallback_groups[split] = groups

    sentences_payload = {}
    split_payload = {}
    for split, quota in quotas.items():
        selected = allocation.get(split, [])
        for sentence in selected:
            sentence["selection"] = "primary"
        # Batches are fixed slices of 25 in the locked primary order.
        batches = []
        for start in range(0, len(selected), 25):
            batch_slice = selected[start:start + 25]
            batch_id = f"{split}-{len(batches) + 1:02d}"
            for sentence in batch_slice:
                sentence["batch"] = batch_id
            batches.append({
                "id": batch_id,
                "sentence_ids": [sentence["id"] for sentence in batch_slice],
            })
        for sentence in selected:
            sentences_payload[sentence["id"]] = sentence
        # Fallback entries are also stored so the annotator can replenish a
        # skipped sentence from the same book/genre group without bias.
        fallback_ids = []
        stored_fallback_groups = {}
        for book, ids in fallback_groups.get(split, {}).items():
            by_id = {sentence["id"]: sentence for sentence in sentences_by_book[book]}
            stored = []
            for identifier in ids[: max(25, quota)]:
                sentence = dict(by_id[identifier])
                sentence["split"] = split
                sentence["selection"] = "fallback"
                sentence["batch"] = None
                sentences_payload[identifier] = sentence
                fallback_ids.append(identifier)
                stored.append(identifier)
            stored_fallback_groups[book] = stored
        split_payload[split] = {
            "quota": quota,
            "books": [book for book in split_books.get(split, [])],
            "authors": [book_meta[book]["author"] for book in split_books.get(split, [])],
            "genres": sorted({book_meta[book]["genre"] for book in split_books.get(split, [])}),
            "batch_size": 25,
            "batches": batches,
            "primary_sentence_ids": [sentence["id"] for sentence in selected],
            "passage_keys": sorted({
                f"{sentence['book']}|{sentence['block_path']}" for sentence in selected
            }),
            "fallback_order": fallback_ids,
            "fallback_groups": stored_fallback_groups,
            "selected_count": len(selected),
        }

    metadata = {
        "seed": seed,
        "hash_algorithm": "sha256",
        "fallback_order": "sha256(seed:book:sentence_id) ascending per book, round-robin across split books",
        "tokenizer": {
            "version": TOKENIZER_VERSION,
            "pattern": TOKENIZER_PATTERN,
            "rules": "Unicode letters/digits with internal straight/curly apostrophe or hyphen kept in one word",
        },
        "identity": "sha256(epub_sha256 + '|' + xpointer_start + '|' + xpointer_end)",
        "books": {
            book: {
                "file": meta["file"],
                "sha256": ((source_hashes or {}).get(book) or
                           (captures.get(book) or {}).get("epub_sha256") or "").lower(),
                "author": meta["author"],
                "title": meta["title"],
                "genre": meta["genre"],
                "split": meta["split"],
            }
            for book, meta in book_meta.items()
        },
        "splits": {
            split: {
                "books": [book for book in split_books.get(split, [])],
                "quota": quotas.get(split, 0),
                "genres": sorted({book_meta[book]["genre"] for book in split_books.get(split, [])}),
            }
            for split in quotas
        },
        "coverage": coverage,
        "unmatched_sentences": len(unmatched_sentences),
        "source_lists_excluded": "tests/real_world.py target list is never used for sampling",
        "hard_cases": {
            "note": "Intentional hard cases stay in a separate local list and are never mixed into the measured sample.",
            "sentence_ids": [],
        },
        "limitations": [
            "Project Gutenberg classics do not represent all modern books or readers.",
            "The sample is locked before labels; changing the seed produces a different locked sample.",
        ],
    }
    payload = {
        "schema": SCHEMA_VERSION,
        "kind": "hint_selection",
        "metadata": metadata,
        "splits": split_payload,
        "sentences": sentences_payload,
    }
    payload["checksum"] = _selection_checksum(payload)
    report = {
        "schema": SCHEMA_VERSION,
        "kind": "corpus_report",
        "seed": seed,
        "checksum": payload["checksum"],
        "splits": {
            split: {
                "quota": data["quota"],
                "selected": data["selected_count"],
                "books": data["books"],
                "genres": data["genres"],
                "batches": len(data["batches"]),
                "fallback": len(data["fallback_order"]),
            }
            for split, data in split_payload.items()
        },
        "coverage": coverage,
        "unmatched_sentences": len(unmatched_sentences),
    }
    return payload, report


def verify_selection_integrity(selection: dict) -> None:
    if selection.get("schema") != SCHEMA_VERSION:
        raise ValueError("Unsupported selection schema")
    checksum = selection.get("checksum")
    if checksum != _selection_checksum(selection):
        raise ValueError("Selection checksum mismatch")
    splits = selection.get("splits") or {}
    sentence_split = {}
    seen_authors = defaultdict(set)
    for split, data in splits.items():
        authors = set(data.get("authors") or [])
        for author in authors:
            if any(author in seen_authors[other] for other in seen_authors if other != split):
                raise ValueError(f"Author leak across splits: {author}")
            seen_authors[split].add(author)
        for batch in data.get("batches") or []:
            ids = batch.get("sentence_ids") or []
            for identifier in ids:
                sentence = selection.get("sentences", {}).get(identifier)
                if not sentence:
                    raise ValueError(f"Batch references missing sentence: {identifier}")
                if sentence.get("split") != split:
                    raise ValueError(f"Batch leaks sentence from another split: {identifier}")
                if identifier in sentence_split and sentence_split[identifier] != split:
                    raise ValueError(f"Sentence assigned to two splits: {identifier}")
                sentence_split[identifier] = split
    for identifier, sentence in (selection.get("sentences") or {}).items():
        if sentence.get("split") not in splits:
            raise ValueError(f"Sentence has unknown split: {identifier}")


def load_captures(capture_dir: Path, book_meta: dict = BOOK_META) -> tuple[dict[str, dict], dict[str, str]]:
    captures = {}
    hashes = {}
    for book, meta in book_meta.items():
        path = capture_dir / f"capture-{book}.json"
        if not path.is_file():
            raise FileNotFoundError(
                f"Missing capture {path}; run bash tests/windows.sh capture-hints {book}"
            )
        captures[book] = read_json(path)
        hashes[book] = book_sha256(book)
    return captures, hashes


def prepare(capture_dir: Path, output: Path, seed: int = SEED) -> dict:
    hashes = {}
    paths = {}
    for book, meta in BOOK_META.items():
        path = capture_dir / f"capture-{book}.json"
        if not path.is_file():
            raise FileNotFoundError(
                f"Missing capture {path}; run bash tests/windows.sh capture-hints {book}"
            )
        paths[book] = path
        hashes[book] = book_sha256(book)
    # Capture files are large; load one book at a time to keep memory bounded.
    selection, report = build_selection(
        paths, source_hashes=hashes, seed=seed, verify_sources=True
    )
    verify_selection_integrity(selection)
    if output.is_file():
        backup_dir = LOCAL / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"selection-{time.strftime('%Y%m%d-%H%M%S')}.json"
        shutil.copy2(output, backup)
    write_json(output, selection)
    report_path = LOCAL / "reports" / "corpus_report.json"
    write_json(report_path, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captures", type=Path, default=DEFAULT_CAPTURE_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_SELECTION)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--verify", action="store_true", help="only verify an existing selection")
    args = parser.parse_args()
    if args.verify:
        verify_selection_integrity(read_json(args.output))
        print(f"Verified {args.output}")
        return
    report = prepare(args.captures, args.output, args.seed)
    print(f"Selection checksum: {report['checksum']}")
    for split, data in report["splits"].items():
        print(f"{split}: {data['selected']}/{data['quota']} selected, "
              f"{data['batches']} batches, {data['fallback']} fallback, genres={data['genres']}")
    for book, data in report["coverage"].items():
        print(f"  {book}: sentences={data['sentences_total']} "
              f"duplicates={data['duplicate_passages']} unmatched_scanner_words={data['scanner_unmatched_words']}")


if __name__ == "__main__":
    main()
