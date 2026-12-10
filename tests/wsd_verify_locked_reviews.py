import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.lesk.sample import file_sha256
from tools.wsd.verify_locked_reviews import verify_block


class LockedReviewHashTests(unittest.TestCase):
    def test_changed_original_answer_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("source-holdout", "first-holdout", "second-holdout", "answers-first-holdout", "answers-second-holdout"):
                (root / name).mkdir()
            for name in ("source-holdout", "first-holdout", "second-holdout"):
                (root / name / "block.csv").write_text(name, encoding="utf-8")
            for side in ("first", "second"):
                (root / f"answers-{side}-holdout" / "block.json").write_text('{"answers": []}', encoding="utf-8")
            block = {"source": "block.csv", "source_sha256": file_sha256(root / "source-holdout/block.csv"),
                     "adjudication_sha256": None}
            assignments = []
            for side in ("first", "second"):
                block[f"{side}_reviewer"] = side
                block[f"{side}_sha256"] = file_sha256(root / f"{side}-holdout/block.csv")
                block[f"{side}_answer_sha256"] = file_sha256(root / f"answers-{side}-holdout/block.json")
                assignments.append({"reviewer": side, "source_sha256": block["source_sha256"],
                                    "output_sha256": block[f"{side}_sha256"], "answers_sha256": block[f"{side}_answer_sha256"]})
            verify_block(block, root, "holdout", *assignments, {})
            (root / "answers-first-holdout/block.json").write_text('{"answers": [1]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                verify_block(block, root, "holdout", *assignments, {})


if __name__ == "__main__":
    unittest.main()
