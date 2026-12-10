import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.lesk.review import lock_labels, prepare


class ReviewTests(unittest.TestCase):
    def fixture(self):
        corpus = {"cases": [
            {"candidate_id": "origin:insulated:1", "split": "development", "book": "origin", "lemma": "insulate",
             "native": {"chapter": "chapter", "sentence": "a sentence", "baseline_gloss": "heat"}},
            {"candidate_id": "origin:insulated:2", "split": "development", "book": "origin", "lemma": "insulate",
             "native": {"chapter": "chapter", "sentence": "another sentence", "baseline_gloss": "heat"}},
        ]}
        senses = {"entries": {"insulate": [{"id": "heat-id", "gloss": "heat"}, {"id": "apart-id", "gloss": "apart"}]}}
        return corpus, senses

    def test_prepare_has_blank_labels_and_no_model_output(self):
        corpus, senses = self.fixture()
        with tempfile.TemporaryDirectory() as directory:
            prepare(corpus, senses, Path(directory))
            with (Path(directory) / "blind-review.csv").open(encoding="utf-8", newline="") as source:
                rows = list(csv.DictReader(source))
            self.assertEqual(len(rows), 2)
            self.assertEqual({row["review_status"] for row in rows}, {"pending"})
            self.assertEqual({row["gold_choice"] for row in rows}, {""})
            self.assertFalse({"prediction", "lesk_sense", "scores"} & set(rows[0]))
            with self.assertRaisesRegex(FileExistsError, "Refusing to overwrite"):
                prepare(corpus, senses, Path(directory))

    def test_lock_requires_complete_labels_and_preserves_exclusions(self):
        corpus, senses = self.fixture()
        with tempfile.TemporaryDirectory() as directory:
            prepare(corpus, senses, Path(directory))
            path = Path(directory) / "blind-review.csv"
            with path.open(encoding="utf-8", newline="") as source:
                reader = csv.DictReader(source)
                names, rows = reader.fieldnames, list(reader)
            with self.assertRaisesRegex(ValueError, "pending"):
                lock_labels(corpus, rows, "corpus-hash", "review-hash")
            rows[0].update(review_status="clear", gold_choice="S2", baseline_correct="no", reason="separate meaning")
            rows[1].update(review_status="unclear", reason="insufficient evidence")
            result = lock_labels(corpus, rows, "corpus-hash", "review-hash")
            self.assertEqual(result["cases"][0]["gold_sense_id"], "apart-id")
            self.assertFalse(result["cases"][0]["baseline_correct"])
            self.assertEqual(result["cases"][1]["review_status"], "unclear")
            self.assertIsNone(result["cases"][1]["gold_sense_id"])
            self.assertEqual(result["corpus_sha256"], "corpus-hash")
            ai_result = lock_labels(corpus, rows, "corpus-hash", "review-hash", reviewer="user-designated-ai")
            self.assertEqual(ai_result["cases"][0]["reviewer"], "user-designated-ai")
            self.assertFalse(ai_result["cases"][0]["independent_human_review"])


if __name__ == "__main__":
    unittest.main()
