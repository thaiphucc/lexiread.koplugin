import re
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import native_wsd_fixture as fixture  # noqa: E402


class NativeWsdFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="native-wsd-fixture-")
        self.directory = Path(self.temporary.name) / "fixture"
        self.manifest = fixture.generate(self.directory, ROOT)

    def tearDown(self):
        self.temporary.cleanup()

    def test_fixture_is_separate_from_existing_first_and_second_epubs(self):
        self.assertEqual(
            {path.name for path in self.directory.iterdir()},
            {fixture.EPUB_NAME, fixture.MANIFEST_NAME},
        )
        self.assertFalse((self.directory / "first.epub").exists())
        self.assertFalse((self.directory / "second.epub").exists())
        self.assertEqual(self.manifest["schema"], fixture.SCHEMA)
        self.assertEqual(self.manifest["book"], "native-hints")
        self.assertEqual(self.manifest["target"], "acumen")
        self.assertEqual(self.manifest["neighbor"], "afire")
        self.assertEqual(len(self.manifest["expected_words"]), 16)
        self.assertEqual(len(set(self.manifest["expected_words"])), 16)
        self.assertGreaterEqual(self.manifest["minimum_baseline"], 13)
        self.assertEqual(self.manifest["cap"], 12)

    def test_each_pair_has_two_targets_eight_token_positions_apart(self):
        lines = fixture.fixture_lines()
        self.assertEqual(len(lines), 8)
        for line, (left, right) in zip(lines, fixture.PAIRS, strict=True):
            tokens = line.rstrip(".").split()
            self.assertEqual(len(tokens), 9)
            self.assertEqual(tokens[0], left)
            self.assertEqual(tokens[-1], right)
            self.assertEqual(tokens[1:-1], [fixture.FILLER] * 7)
            self.assertEqual(tokens.index(right) - tokens.index(left), 8)

    def test_every_fixture_word_has_a_real_auto_hint_and_band(self):
        labels = sqlite3.connect(ROOT / "lexiread.koplugin/lexiread-word-labels.db")
        hints = sqlite3.connect(ROOT / "lexiread.koplugin/lexiread-hints.db")
        try:
            for word in fixture.WORDS:
                label = labels.execute(
                    "SELECT band FROM entries WHERE word = ?1 COLLATE NOCASE", (word,)
                ).fetchone()
                hint = hints.execute(
                    "SELECT short_def FROM entries WHERE word = ?1 COLLATE NOCASE", (word,)
                ).fetchone()
                self.assertIsNotNone(label, word)
                self.assertGreaterEqual(label[0], fixture.AUTO_MIN_BAND, word)
                self.assertIsNotNone(hint, word)
                self.assertLessEqual(len(hint[0].encode("utf-8")), fixture.MAX_HINT_BYTES, word)
            filler = labels.execute(
                "SELECT band FROM entries WHERE word = ?1 COLLATE NOCASE",
                (fixture.FILLER,),
            ).fetchone()
            self.assertIsNotNone(filler)
            self.assertLess(filler[0], fixture.AUTO_MIN_BAND)
        finally:
            labels.close()
            hints.close()

    def test_epub_contains_each_target_exactly_once_and_keeps_candidate_in_byte_gate(self):
        with zipfile.ZipFile(self.directory / fixture.EPUB_NAME) as epub:
            self.assertEqual(epub.read("mimetype"), b"application/epub+zip")
            chapter = epub.read("chapter-1.xhtml").decode("utf-8")
        for word in fixture.WORDS:
            self.assertEqual(len(re.findall(rf"\b{re.escape(word)}\b", chapter)), 1, word)
        self.assertGreater(self.manifest["candidate_bytes"],
                           len(self.manifest["target_baseline_hint"].encode("utf-8")))
        self.assertLessEqual(self.manifest["candidate_bytes"], fixture.MAX_HINT_BYTES)
        self.assertEqual(self.manifest["layout"], {
            "font_size": 24,
            "line_spacing": 150,
            "viewport": "430x620",
            "auto_min_band": 5,
            "line_density": 2,
        })

    def test_generation_refuses_to_overwrite_existing_output(self):
        with self.assertRaises(FileExistsError):
            fixture.generate(self.directory, ROOT)

    def test_missing_databases_do_not_create_files_in_checkout(self):
        empty_repo = Path(self.temporary.name) / "empty"
        (empty_repo / "lexiread.koplugin").mkdir(parents=True)
        with self.assertRaises(sqlite3.OperationalError):
            fixture.generate(Path(self.temporary.name) / "other", empty_repo)
        self.assertFalse((empty_repo / "lexiread.koplugin/lexiread-word-labels.db").exists())
        self.assertFalse((empty_repo / "lexiread.koplugin/lexiread-hints.db").exists())

if __name__ == "__main__":
    unittest.main()
