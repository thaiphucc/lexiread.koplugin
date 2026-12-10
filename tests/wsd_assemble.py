import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.assemble import assemble
from tools.wsd.annotate import validate_adjudicator, validate_reviewer_pair


def source():
    return {"candidate_id": "book:bank:1", "split": "development", "book": "book", "lemma": "bank",
            "surface": "bank", "target_byte": "5", "chapter": "one", "sentence": "The bank.",
            "target_sentence": "The ⟦bank⟧.", "baseline_gloss": "institution", "baseline_correct": "",
            "gold_choice": "", "review_status": "pending", "reason": "", "S1_id": "finance",
            "S1_gloss": "financial institution", "S2_id": "", "S2_gloss": "", "S3_id": "",
            "S3_gloss": "", "S4_id": "", "S4_gloss": ""}


def answer():
    return {"candidate_id": "book:bank:1", "baseline_correct": "yes", "gold_choice": "S1",
            "review_status": "clear", "reason": "The institution is intended."}


class AssembleTests(unittest.TestCase):
    def test_answers_only_fill_review_fields(self):
        row = assemble([source()], [answer()])[0]
        self.assertEqual(row["gold_choice"], "S1")
        self.assertEqual(row["target_sentence"], "The ⟦bank⟧.")
        self.assertEqual(row["S1_id"], "finance")

    def test_missing_answers_fail(self):
        with self.assertRaisesRegex(ValueError, "candidate IDs"):
            assemble([source()], [])

    def test_extra_fields_cannot_change_original_evidence(self):
        altered = dict(answer(), S1_id="invented")
        with self.assertRaisesRegex(ValueError, "answer fields"):
            assemble([source()], [altered])

    def test_same_reviewer_cannot_approve_both_sides(self):
        block = {"name": "development-01.csv", "sha256": "source"}
        first = {"block": block["name"], "source_sha256": "source", "reviewer": "agent"}
        second = dict(first)
        with self.assertRaisesRegex(ValueError, "different reviewers"):
            validate_reviewer_pair(block, first, second)

    def test_adjudicator_must_be_independent(self):
        with self.assertRaisesRegex(ValueError, "different adjudicator"):
            validate_adjudicator({"reviewer": "first"}, {"reviewer": "first"}, {"reviewer": "second"})


if __name__ == "__main__":
    unittest.main()
