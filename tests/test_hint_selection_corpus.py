import hashlib
import unittest

from tools.hint_selection.common import BOOK_META, SEED, tokenize_words, word_key
from tools.hint_selection.corpus import (
    _selection_checksum,
    build_selection,
    verify_selection_integrity,
)


def synthetic_capture(book: str, sha: str, sentences: list[str], *, include_toc=True,
                      include_license=True, unmatched_first=False):
    words = []
    scanner = []
    offset = 0
    order = 0
    pos_map = {}
    for sentence in sentences:
        for match in tokenize_words(sentence):
            surface = match[2]
            start = offset + match[0]
            end = offset + match[1]
            pos0 = f"/body/DocFragment[1]/body/p[1]/text().{start}"
            pos1 = f"/body/DocFragment[1]/body/p[1]/text().{end}"
            order += 1
            words.append({
                "text": surface,
                "key": word_key(surface),
                "pos0": pos0,
                "pos1": pos1,
                "page": 1,
                "order": order,
                "node_path": "/body/DocFragment[1]/body/p[1]/text()",
                "node_text_length": sum(len(s) + 1 for s in sentences),
                "scanner_match": not (unmatched_first and order == 1),
            })
            pos_map[(start, end)] = (pos0, pos1)
            if not (unmatched_first and order == 1):
                scanner.append({
                    "key": word_key(surface),
                    "text": surface,
                    "pos0": pos0,
                    "pos1": pos1,
                    "order": order,
                    "boxes": [{"x": 10, "y": 10 + (order % 5) * 20, "w": 30, "h": 12}],
                })
        offset += len(sentence) + 1
    text = " ".join(sentences)
    # Recompute offsets from the joined text so positions are exact.
    words = []
    scanner = []
    order = 0
    cursor = 0
    for sentence_index, sentence in enumerate(sentences):
        start_sentence = cursor
        for match in tokenize_words(sentence):
            surface = match[2]
            start = start_sentence + match[0]
            end = start_sentence + match[1]
            pos0 = f"/body/DocFragment[1]/body/p[1]/text().{start}"
            pos1 = f"/body/DocFragment[1]/body/p[1]/text().{end}"
            order += 1
            match_scanner = not (unmatched_first and order == 1)
            words.append({
                "text": surface,
                "key": word_key(surface),
                "pos0": pos0,
                "pos1": pos1,
                "page": 1,
                "order": order,
                "node_path": "/body/DocFragment[1]/body/p[1]/text()",
                "node_text_length": len(text),
                "scanner_match": match_scanner,
            })
            if match_scanner:
                scanner.append({
                    "key": word_key(surface),
                    "text": surface,
                    "pos0": pos0,
                    "pos1": pos1,
                    "order": order,
                    "boxes": [{"x": 10, "y": 10 + (order % 5) * 20, "w": 30, "h": 12}],
                })
        cursor += len(sentence) + 1

    blocks = []
    if include_license:
        blocks.append({
            "path": "/body/DocFragment[1]/body/div[1]",
            "tag": "div",
            "text": "This eBook is for the use of anyone anywhere in the United States and Project Gutenberg License.",
            "page_first": 1,
            "page_last": 1,
            "words": [],
        })
    if include_toc:
        blocks.append({
            "path": "/body/DocFragment[1]/body/nav[1]",
            "tag": "nav",
            "text": "Table of Contents Chapter I ........ 3",
            "page_first": 1,
            "page_last": 1,
            "words": [],
        })
    blocks.append({
        "path": "/body/DocFragment[1]/body/p[1]",
        "tag": "p",
        "text": text,
        "page_first": 1,
        "page_last": 1,
        "words": words,
    })
    return {
        "schema": 1,
        "kind": "hint_selection_capture",
        "book": book,
        "epub_sha256": sha,
        "page_count": 1,
        "layout": {"visible_width": 430, "visible_height": 620, "font_size": 24, "line_spacing": 175},
        "settings": {},
        "pages": [{
            "page": 1,
            "first": words[0]["pos0"] if words else None,
            "last": None,
            "scanner": scanner,
            "rendered": ([{
                "key": scanner[0]["key"], "text": scanner[0]["text"],
                "pos0": scanner[0]["pos0"], "pos1": scanner[0]["pos1"],
                "auto": True, "painted": True,
            }] if scanner else []),
            "words": [
                {"text": w["text"], "key": w["key"], "pos0": w["pos0"], "pos1": w["pos1"],
                 "order": w["order"], "block": "/body/DocFragment[1]/body/p[1]",
                 "scanner_match": w["scanner_match"]}
                for w in words
            ],
        }],
        "blocks": blocks,
        "hidden_pages": [],
        "coverage": {},
    }


def synthetic_sentences(count: int, book: str):
    templates = [
        "The curious reader carefully marked the unknown word in {book} sentence number {number}.",
        "She said she don’t understand the remarkable argument in {book} passage {number}.",
        "Every repeated word appears twice: word word in {book} example {number}.",
        "Another ordinary sentence about the quiet garden and the distant house {number}.",
    ]
    return [
        templates[index % len(templates)].format(book=book, number=index)
        for index in range(count)
    ]


class CorpusTests(unittest.TestCase):
    def make_captures(self, count=12, *, unmatched=False):
        captures = {}
        hashes = {}
        for index, (book, meta) in enumerate(BOOK_META.items()):
            sha = hashlib.sha256(f"book-{book}".encode()).hexdigest()
            hashes[book] = sha
            captures[book] = synthetic_capture(
                book, sha, synthetic_sentences(count, book),
                unmatched_first=unmatched and book == "alice",
            )
        return captures, hashes

    def test_seeded_split_is_locked_and_deterministic(self):
        captures, hashes = self.make_captures()
        quotas = {"train": 12, "validation": 6, "test": 6}
        first, report = build_selection(captures, source_hashes=hashes, quotas=quotas, seed=SEED)
        second, _ = build_selection(captures, source_hashes=hashes, quotas=quotas, seed=SEED)
        other, _ = build_selection(captures, source_hashes=hashes, quotas=quotas, seed=SEED + 1)
        self.assertEqual(first["checksum"], second["checksum"])
        self.assertNotEqual(first["checksum"], other["checksum"])
        verify_selection_integrity(first)
        self.assertEqual(first["metadata"]["seed"], SEED)
        self.assertEqual(first["metadata"]["tokenizer"]["version"], "hint-selection-tokenizer-v1")
        self.assertEqual(report["splits"]["train"]["selected"], 12)

        train_authors = set(first["splits"]["train"]["authors"])
        validation_authors = set(first["splits"]["validation"]["authors"])
        test_authors = set(first["splits"]["test"]["authors"])
        self.assertFalse(train_authors & validation_authors)
        self.assertFalse(train_authors & test_authors)
        self.assertFalse(validation_authors & test_authors)
        for split in ("train", "validation", "test"):
            self.assertEqual(set(first["splits"][split]["genres"]), {"fiction", "nonfiction"})
            for batch in first["splits"][split]["batches"]:
                self.assertLessEqual(len(batch["sentence_ids"]), 25)
                for identifier in batch["sentence_ids"]:
                    self.assertEqual(first["sentences"][identifier]["split"], split)

        # No test sentence may enter a train/validation batch.
        test_ids = {s["id"] for s in first["sentences"].values() if s["split"] == "test"}
        for split in ("train", "validation"):
            for batch in first["splits"][split]["batches"]:
                self.assertFalse(set(batch["sentence_ids"]) & test_ids)

    def test_exclusions_duplicates_and_unmatched_are_reported(self):
        captures, hashes = self.make_captures(unmatched=True)
        # Add a duplicate passage and a duplicate sentence in another block.
        alice = captures["alice"]
        duplicate_block = dict(alice["blocks"][-1])
        duplicate_block["path"] = "/body/DocFragment[1]/body/p[99]"
        alice["blocks"].append(duplicate_block)
        selection, report = build_selection(
            captures, source_hashes=hashes,
            quotas={"train": 8, "validation": 4, "test": 4}, seed=SEED,
        )
        coverage = report["coverage"]["alice"]
        self.assertEqual(coverage["blocks_excluded"].get("license_or_front_matter"), 1)
        self.assertEqual(coverage["blocks_excluded"].get("toc"), 1)
        self.assertEqual(coverage["duplicate_passages"], 1)
        self.assertGreaterEqual(coverage["scanner_unmatched_words"], 1)
        self.assertGreaterEqual(coverage["sentences_with_unmatched_scanner"], 1)
        self.assertGreaterEqual(coverage["rendered_items_total"], 1)
        self.assertGreaterEqual(coverage["rendered_items_matching_scanner"], 1)
        # Unmatched scanner word remains in the sentence and is flagged.
        sentences = [s for s in selection["sentences"].values() if s["book"] == "alice"]
        unmatched = [w for s in sentences for w in s["words"] if not w["scanner_match"]]
        self.assertTrue(unmatched, "unmatched scanner word must be recorded, not dropped")

    def test_identity_contraction_and_repeated_occurrences(self):
        captures, hashes = self.make_captures()
        selection, _ = build_selection(
            captures, source_hashes=hashes,
            quotas={"train": 12, "validation": 6, "test": 6}, seed=SEED,
        )
        sentence = next(
            s for s in selection["sentences"].values()
            if "don’t" in s["text"] and s["book"] == "alice"
        )
        surfaces = [w["surface"] for w in sentence["words"]]
        self.assertIn("don’t", surfaces)
        self.assertNotIn("don", surfaces)
        repeated = next(
            s for s in selection["sentences"].values()
            if s["book"] == "alice" and "word word" in s["text"]
        )
        word_indices = [w["index"] for w in repeated["words"] if w["surface"] == "word"]
        self.assertEqual(len(word_indices), len(set(word_indices)))
        self.assertGreaterEqual(len(word_indices), 2)
        expected_id = hashlib.sha256(
            f"{sentence['epub_sha256']}|{sentence['xpointer_start']}|{sentence['xpointer_end']}".encode()
        ).hexdigest()
        self.assertEqual(sentence["id"], expected_id)

    def test_integrity_rejects_checksum_and_author_leak(self):
        captures, hashes = self.make_captures()
        selection, _ = build_selection(
            captures, source_hashes=hashes,
            quotas={"train": 8, "validation": 4, "test": 4}, seed=SEED,
        )
        broken = dict(selection)
        broken["metadata"] = dict(selection["metadata"], seed=999)
        with self.assertRaises(ValueError):
            verify_selection_integrity(broken)
        leaked = dict(selection)
        leaked["splits"] = {k: dict(v) for k, v in selection["splits"].items()}
        leaked["splits"]["train"] = dict(leaked["splits"]["train"])
        leaked["splits"]["train"]["batches"] = [
            {"id": "leak", "sentence_ids": [next(
                i for i, s in selection["sentences"].items() if s["split"] == "test"
            )]}
        ]
        leaked["checksum"] = _selection_checksum(leaked)
        with self.assertRaises(ValueError):
            verify_selection_integrity(leaked)

    def test_fallback_groups_reference_only_stored_sentences(self):
        captures, hashes = self.make_captures(count=30)
        selection, _ = build_selection(
            captures, source_hashes=hashes,
            quotas={"train": 8, "validation": 4, "test": 4}, seed=SEED,
        )
        for split, data in selection["splits"].items():
            stored = []
            for book, identifiers in data["fallback_groups"].items():
                stored.extend(identifiers)
                for identifier in identifiers:
                    self.assertIn(identifier, selection["sentences"],
                                  "fallback group references an unstored sentence")
                    sentence = selection["sentences"][identifier]
                    self.assertEqual(sentence["split"], split)
                    self.assertEqual(sentence["book"], book)
                    self.assertEqual(sentence["selection"], "fallback")
            self.assertEqual(len(stored), len(data["fallback_order"]))
            self.assertEqual(set(stored), set(data["fallback_order"]))

    def test_word_key_matches_lua_case_hints(self):
        self.assertEqual(word_key("  May "), "May")
        self.assertEqual(word_key("DON’T"), "don't")
        self.assertEqual(word_key("Insulated"), "insulated")


if __name__ == "__main__":
    unittest.main()
