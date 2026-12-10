import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.lexical import extract_phrases


class LexicalPhraseTests(unittest.TestCase):
    def test_stopword_is_kept_inside_a_real_phrase(self):
        content = {"river": "river", "of": "", "shore": "shore"}
        phrase = {"river": "river", "of": "of", "shore": "shore"}
        self.assertIn(["river", "of", "shore"], extract_phrases(["river of shore"], "bank", content, phrase))

    def test_punctuation_does_not_create_false_source_adjacency(self):
        values = {"river": "river", "shore": "shore"}
        self.assertEqual(extract_phrases(["river, shore"], "bank", values, values), [])

    def test_phrase_crossing_target_lemma_is_not_generated(self):
        values = {"river": "river", "bank": "bank", "shore": "shore"}
        self.assertEqual(extract_phrases(["river bank shore"], "bank", values, values), [])

    def test_duplicate_source_phrase_is_emitted_once(self):
        values = {"river": "river", "shore": "shore"}
        self.assertEqual(extract_phrases(["river shore", "river shore"], "bank", values, values), [["river", "shore"]])


if __name__ == "__main__":
    unittest.main()
