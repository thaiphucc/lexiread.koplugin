import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.lesk.sample import DEVELOPMENT_LEMMAS, HOLDOUT_LEMMAS, lock_corpus, occurrence_ids, select_candidates


def pool():
    rows = [{"candidate_id": "origin:insulated:1", "book": "origin", "lemma": "insulate",
             "surface": "insulated", "occurrence": 1, "chapter_spine": 1,
             "offline_excerpt": "mandatory diagnostic sentence", "native": None}]
    serial = 1
    for lemma in sorted(DEVELOPMENT_LEMMAS | HOLDOUT_LEMMAS):
        if lemma == "insulate":
            continue
        for number in range(1, 45):
            serial += 1
            book = "philosophy" if lemma in {"sober", "sublime", "temper", "warrant"} else "origin"
            rows.append({"candidate_id": f"{book}:{lemma}s:{number}", "book": book,
                         "lemma": lemma, "surface": lemma + "s", "occurrence": number,
                         "chapter_spine": (number % 5) + 1,
                         "offline_excerpt": f"unique sentence {serial}", "native": None})
    return rows


class SamplerTests(unittest.TestCase):
    def test_selection_is_deterministic_and_isolates_lemma_groups(self):
        records = pool()
        first = select_candidates(records)
        second = select_candidates(list(reversed(records)))
        self.assertEqual(first, second)
        self.assertEqual(sum(row["planned_split"] == "dev" for row in first), 45)
        self.assertEqual(sum(row["planned_split"] == "holdout" for row in first), 90)
        self.assertEqual(len({row["candidate_id"] for row in first}), len(first))
        self.assertEqual(len({row["offline_excerpt"] for row in first}), len(first))
        self.assertIn("origin:insulated:1", {row["candidate_id"] for row in first})
        self.assertFalse({row["lemma"] for row in first if row["planned_split"] == "dev"} & HOLDOUT_LEMMAS)
        self.assertEqual({row["lemma"] for row in first if row["planned_split"] == "holdout"}, HOLDOUT_LEMMAS)
        self.assertEqual({row["book"] for row in first}, {"origin", "philosophy"})

    def test_occurrence_ids_follow_surface_order_independently(self):
        text = "Strata and strata: one stratum; allied strata, allied allies."
        self.assertEqual(occurrence_ids(text, ["stratum", "strata", "allied", "allies"]), [
            ("strata", 1, 0), ("strata", 2, 11), ("stratum", 1, 23),
            ("allied", 1, 32), ("strata", 3, 39), ("allied", 2, 47), ("allies", 1, 54),
        ])

    def test_lock_uses_native_render_only_and_records_reserves(self):
        candidates = select_candidates(pool())
        for index, row in enumerate(candidates):
            rendered = index % 4 != 0 or row["candidate_id"] == "origin:insulated:1"
            row["native"] = {"rendered": rendered, "miss_reason": None if rendered else "fit",
                             "baseline_gloss": "baseline", "sentence": row["offline_excerpt"]}
        corpus = lock_corpus(candidates, {"schema": "test"})
        counts = {split: sum(row["split"] == split for row in corpus["cases"])
                  for split in ("development", "holdout")}
        self.assertEqual(counts, {"development": 30, "holdout": 60})
        self.assertTrue(corpus["config"]["split_locked"])
        self.assertTrue(all(row["native"]["rendered"] for row in corpus["cases"]))
        reasons = {row["exclusion_reason"] for row in corpus["excluded"]}
        self.assertIn("fit", reasons)
        self.assertIn("reserve_unneeded", reasons)

    def test_lock_refuses_to_silently_shrink_holdout(self):
        candidates = select_candidates(pool())
        for index, row in enumerate(candidates):
            row["native"] = {"rendered": row["planned_split"] == "dev" or index < 20, "miss_reason": "no_geometry",
                             "baseline_gloss": "baseline", "sentence": row["offline_excerpt"]}
        with self.assertRaisesRegex(ValueError, "holdout requires 60"):
            lock_corpus(candidates, {"schema": "test"})


if __name__ == "__main__":
    unittest.main()
