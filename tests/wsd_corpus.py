import copy
import collections
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.corpus import collect_book, select_candidates, split_metadata, spread


def pool_fixture():
    rows = []
    for lemma in ("insulate", "bank", "light", "sound", "temper", "subject"):
        for book in ("origin", "other"):
            for number in range(1, 7):
                surface = "insulated" if lemma == "insulate" else lemma
                rows.append({"candidate_id": f"{book}:{surface}:{number}", "book": book,
                             "lemma": lemma, "surface": surface, "occurrence": number,
                             "chapter_spine": number, "chapter_path": f"chapter-{number}",
                             "offline_excerpt": f"Unique context for {book} {lemma} occurrence {number}."})
    return rows

def reserve_pool_fixture():
    rows = []
    for lemma_index in range(10):
        for book_index in range(1 if lemma_index < 5 else 7):
            for number in range(40):
                identifier = f"book{book_index}:word{lemma_index}:{number}"
                rows.append({"candidate_id": identifier, "book": f"book{book_index}",
                             "lemma": f"word{lemma_index}", "offline_excerpt": identifier})
    return rows




class CorpusTests(unittest.TestCase):
    def test_chapter_ordinals_are_book_scoped(self):
        chapters = [("one.xhtml", "Bank, bank."), ("two.xhtml", "The bank.")]
        one = collect_book("one", chapters, {"bank": "bank"})
        two = collect_book("two", [("one.xhtml", "Bank.")], {"bank": "bank"})
        self.assertEqual([row["candidate_id"] for row in one], ["one:bank:1", "one:bank:2", "one:bank:3"])
        self.assertEqual(two[0]["candidate_id"], "two:bank:1")
        self.assertEqual(one[2]["chapter_spine"], 2)

    def test_split_is_deterministic_and_has_heldout_only_lemmas(self):
        first, groups = select_candidates(pool_fixture(), set(), 12, 18, 2)
        second, second_groups = select_candidates(copy.deepcopy(pool_fixture()), set(), 12, 18, 2)
        self.assertEqual(first, second)
        self.assertEqual(groups, second_groups)
        development = {row["lemma"] for row in first if row["planned_split"] == "dev"}
        holdout = {row["lemma"] for row in first if row["planned_split"] == "holdout"}
        self.assertGreaterEqual(len(holdout - development), 2)
        self.assertFalse(groups & development)

    def test_final_excludes_every_observed_pilot_occurrence(self):
        pilot = {"other:bank:1", "other:light:2", "origin:insulated:1"}
        rows, _ = select_candidates(pool_fixture(), pilot, 12, 18, 2)
        holdout_ids = {row["candidate_id"] for row in rows if row["planned_split"] == "holdout"}
        self.assertFalse(holdout_ids & pilot)

    def test_candidates_are_balanced_across_available_books(self):
        rows, _ = select_candidates(pool_fixture(), set(), 12, 18, 2)
        development = collections.Counter(row["book"] for row in rows if row["planned_split"] == "dev")
        holdout = collections.Counter(row["book"] for row in rows if row["planned_split"] == "holdout")
        self.assertEqual(development, {"origin": 6, "other": 6})
        self.assertEqual(holdout, {"origin": 9, "other": 9})

    def test_extending_preranked_reserve_preserves_existing_candidates(self):
        pool = reserve_pool_fixture()
        first = spread(pool, 300, "holdout", set(), set(), set())
        extended = spread(pool, 360, "holdout", set(), set(), set())
        self.assertEqual(first, extended[:300])

    def test_split_metadata_excludes_occurrence_text(self):
        metadata = split_metadata({"seed": "s", "pilot_sha256": "p", "inventory_sha256": "i",
                                   "heldout_only_lemmas": ["bank"], "cases": [{"offline_excerpt": "secret"}]}, "c")
        self.assertEqual(metadata["heldout_only_lemmas"], ["bank"])
        self.assertNotIn("secret", str(metadata))
        self.assertNotIn("cases", metadata)

    def test_diagnostic_is_development_only(self):
        rows, _ = select_candidates(pool_fixture(), set(), 12, 18, 2)
        diagnostic = [row for row in rows if row["candidate_id"] == "origin:insulated:1"]
        self.assertEqual(len(diagnostic), 1)
        self.assertEqual(diagnostic[0]["planned_split"], "dev")

    def test_candidate_deficits_fail_loudly(self):
        with self.assertRaisesRegex(ValueError, "requires"):
            select_candidates(pool_fixture(), set(), 200, 18, 2)

    def test_duplicate_sentences_do_not_cross_splits(self):
        rows = pool_fixture()
        rows[1]["offline_excerpt"] = rows[0]["offline_excerpt"]
        selected, _ = select_candidates(rows, set(), 12, 18, 2)
        sentences = [row["offline_excerpt"] for row in selected]
        self.assertEqual(len(sentences), len(set(sentences)))


if __name__ == "__main__":
    unittest.main()
