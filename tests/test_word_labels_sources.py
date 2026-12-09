"""Integration checks for the pinned CEFR and OEWN source readers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.word_label_inputs import cefr, wordnet

SOURCES = ROOT / ".lexiread-local" / "word-labels" / "sources"


@unittest.skipUnless(
    (SOURCES / "cefrj-vocabulary-profile-1.5.csv").is_file()
    and (SOURCES / "octanove-vocabulary-profile-c1c2-1.0.csv").is_file(),
    "private pinned CEFR sources absent; use .lexiread-local/word-labels/sources",
)
class CefrIntegrationTests(unittest.TestCase):
    def test_source_counts_variants_and_cross_source_pos(self) -> None:
        rows = cefr.load(
            SOURCES / "cefrj-vocabulary-profile-1.5.csv",
            SOURCES / "octanove-vocabulary-profile-c1c2-1.0.csv",
        )
        self.assertEqual(len(rows), 9940)
        self.assertIn(("house", "noun", 1, "cefrj"), rows)
        self.assertIn(("house", "verb", 5, "octanove"), rows)
        self.assertIn(("acknowledgment", "noun", 3, "cefrj"), rows)
        self.assertIn(("acknowledgement", "noun", 3, "cefrj"), rows)
        self.assertIn(("cast", "verb", 4, "cefrj"), rows)
        self.assertIn(("cast", "verb", 5, "octanove"), rows)

    def test_octanove_only_mode(self) -> None:
        rows = cefr.load(None, SOURCES / "octanove-vocabulary-profile-c1c2-1.0.csv")
        self.assertEqual(len(rows), 2132)
        self.assertTrue(all(row[3] == "octanove" for row in rows))

    def test_normalize_key_rejects_non_ascii_and_non_tokens(self) -> None:
        normalize = cefr.normalize_key
        self.assertEqual(normalize("  DON’T "), "don't")
        self.assertEqual(normalize("A-B"), "a-b")
        self.assertIsNone(normalize("café"))
        self.assertIsNone(normalize("two words"))
        self.assertIsNone(normalize("a.m."))
        self.assertIsNone(normalize(""))


@unittest.skipUnless(
    (SOURCES / "english-wordnet-2025.zip").is_file(),
    "private pinned OEWN source absent; use .lexiread-local/word-labels/sources",
)
class OewnIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.wn = wordnet.load(
            SOURCES / "english-wordnet-2025.zip",
            expected_sha256="38b16326159f51853626b7d24a44c453fa88ab33f06fce5ec8fc5996d1c2be93",
        )

    def test_inflection_and_standalone_headword(self) -> None:
        self.assertEqual(self.wn.all_forms("insulated"), {"insulate"})
        self.assertEqual(self.wn.all_forms("refutation"), {"refutation"})
        self.assertFalse(self.wn.all_forms("insulation") == {"insulate"})

    def test_pos_targets_and_topics(self) -> None:
        self.assertTrue(self.wn.entry("house", "noun"))
        self.assertTrue(self.wn.entry("house", "verb"))
        self.assertIsNone(self.wn.entry("nature", "verb"))
        self.assertTrue(self.wn.entry("cast", "verb"))
        self.assertTrue(self.wn.topics("stoichiometry"))
        self.assertTrue(self.wn.topics("anaphylaxis"))
        self.assertEqual(self.wn.topics("eigenvalue"), [])

    def test_exception_precedes_morphy_and_adverbs_have_no_suffix(self) -> None:
        self.assertEqual(self.wn.all_forms("mice", "noun"), {"mouse"})
        self.assertEqual(self.wn.all_forms("friendlier", "adverb"), set())
        self.assertEqual(self.wn.all_forms("academically", "adverb"), {"academically"})


if __name__ == "__main__":
    unittest.main()