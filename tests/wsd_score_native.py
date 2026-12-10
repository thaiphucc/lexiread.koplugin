import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NativeBatchTests(unittest.TestCase):
    def test_same_page_occurrences_are_scored_at_their_own_positions(self):
        runtime = Path(os.environ["LEXIREAD_KOREADER_RUNTIME"])
        luajit = runtime / "luajit"
        sentence = "the fin organ of locomotion and balance " + "filler " * 22 + "the fin shoe for swimming paddle"
        second = sentence.rfind("fin") + 1
        rows = [
            {"candidate_id": "first", "lemma": "fin", "surface": "fin", "sentence": sentence,
             "target_byte": 5, "baseline_gloss": "a fish part"},
            {"candidate_id": "second", "lemma": "fin", "surface": "fin", "sentence": sentence,
             "target_byte": second, "baseline_gloss": "a fish part"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "scores.json"
            subprocess.run([str(luajit), "-l", "setupkoenv", str(ROOT / "tools/wsd/score.lua"), str(ROOT), str(out)],
                           input=json.dumps({"cases": rows}), text=True, cwd=runtime, check=True)
            result = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual([row["gloss"] for row in result["dictionary_baseline"]], ["a fish part", "a fish part"])
        for method in ("simplified_lesk", "weighted_lesk", "weighted_signature_idf", "bm25", "tfidf_cosine"):
            self.assertEqual(result[method][0]["ranking"][0]["sense_id"], "oewn-fin__1.05.00..", method)
            self.assertEqual(result[method][1]["ranking"][0]["sense_id"], "oewn-fin__1.06.02..", method)
        self.assertGreater(result["collocation"][0]["scores"]["oewn-fin__1.05.00.."], 0)
        self.assertGreater(result["collocation"][1]["scores"]["oewn-fin__1.06.02.."], 0)
        self.assertEqual(result["pos_filter"][0]["pos_inferred"], "n")
        self.assertAlmostEqual(result["pos_filter"][0]["scores"]["oewn-fin__1.05.00.."],
                               result["simplified_lesk"][0]["scores"]["oewn-fin__1.05.00.."] * 1.1)


if __name__ == "__main__":
    unittest.main()
