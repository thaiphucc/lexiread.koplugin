import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.lexical import extract_phrases
from tools.lesk.build_senses import TOKEN_RE, signature


class LexicalPhraseTests(unittest.TestCase):
    def test_accented_source_cues_are_whole_and_not_fragments(self):
        source = "naïve café caféЖmoney"
        self.assertEqual(TOKEN_RE.findall(source), ["naïve", "café"])
        synset = {"definition": "NAÏVE café", "examples": []}
        self.assertEqual(signature(None, synset, [], set()), ["naÏve", "café"])

    def test_typographic_punctuation_and_multiple_apostrophes(self):
        source = "“bank” O’Connor’s café'猫"
        self.assertEqual(TOKEN_RE.findall(source), ["bank", "O’Connor’s"])
        for source in ("猫'café", "猫’café", "café'猫'money", "café’猫’money"):
            self.assertEqual(TOKEN_RE.findall(source), [], source)
        self.assertEqual(TOKEN_RE.findall("«bank» deposit"), ["bank", "deposit"])
        self.assertEqual(TOKEN_RE.findall("café\u2060téria"), [])

    def test_accented_phrase_keeps_whole_words(self):
        values = {"naïve": "naïve", "café": "café"}
        self.assertEqual(extract_phrases(["naïve café"], "bank", values, values), [["naïve", "café"]])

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
