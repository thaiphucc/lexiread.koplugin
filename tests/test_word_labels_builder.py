"""Tests for deterministic label construction and shared band policy."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.build_word_labels import assign_band, build_database


class AssignBandTests(unittest.TestCase):
    def test_l2_bands_are_direct_and_not_cefr(self) -> None:
        self.assertEqual(assign_band(6, 283, 0.8706, 200, 345), (5, "l2"))
        self.assertEqual(assign_band(None, None, 0.6547, 200, 345), (6, "l2"))
        self.assertEqual(assign_band(None, None, 0.9302, 200, 345), (4, "l2"))
        self.assertEqual(assign_band(None, None, 0.9683, 200, 345), (3, "l2"))
        self.assertEqual(assign_band(None, None, 0.9923, 200, 345), (2, "l2"))
        self.assertEqual(assign_band(None, None, 0.996, 200, 345), (1, "l2"))

    def test_cefr_caps_l2_below_c1(self) -> None:
        self.assertEqual(assign_band(2, 300, 0.40, 200, 345), (2, "l2"))
        self.assertEqual(assign_band(5, 200, 0.40, 200, 345), (6, "l2"))

    def test_l2_advanced_is_capped_but_nonadvanced_is_preserved(self) -> None:
        self.assertEqual(assign_band(2, 300, 0.40, 200, 345), (2, "l2"))
        self.assertEqual(assign_band(5, 200, 0.40, 200, 345), (6, "l2"))
        self.assertEqual(assign_band(3, 432, 0.9302, 215, 345), (4, "l2"))
        self.assertEqual(assign_band(3, 422, 0.9067, 225, 345), (4, "l2"))
        self.assertEqual(assign_band(4, 450, None, None, 345), (4, "cefr"))
        self.assertEqual(assign_band(None, 345, None, None, 345), (4, "zipf"))
        self.assertEqual(assign_band(None, 344, None, None, 345), (5, "zipf"))

    def test_no_labels_is_not_c2(self) -> None:
        self.assertIsNone(assign_band(None, None, None, None, 345))
        self.assertEqual(assign_band(6, None, None, None, 345), (6, "cefr"))

    def test_cutoffs_change_only_zipf_bands(self) -> None:
        self.assertEqual(assign_band(None, 340, None, None, 340), (4, "zipf"))
        self.assertEqual(assign_band(None, 340, None, None, 345), (5, "zipf"))
        self.assertEqual(assign_band(None, 345, None, None, 345), (4, "zipf"))
        self.assertEqual(assign_band(None, 350, None, None, 345), (4, "zipf"))


class BuildDatabaseTests(unittest.TestCase):
    def test_schema_and_ordered_insert(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "labels.db"
            build_database(
                path,
                cefr_rows=[("Insulate", "verb", 5, "octanove")],
                frequency={"insulate": 283, "insulated": 338},
                aliases={"insulated": "insulate"},
                topics={},
                l2={"insulate": (0.8706, 200, 1000, 10, None),
                    "insulated": (0.8467, 200, 1100, 11, None)},
                levels={"insulate": 10, "insulated": 11},
                sources={"fixture": "a" * 64},
                advanced_cutoff=345,
                distribution="fixture",
            )
            db = sqlite3.connect(path)
            try:
                db.execute("PRAGMA foreign_keys=ON")
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(db.execute(
                    "SELECT word, cefr, band, band_basis, specialist FROM entries"
                ).fetchall(), [("insulate", 5, 5, "l2", 0)])
                self.assertEqual(db.execute(
                    "SELECT surface, word, zipf_x100, band, band_basis FROM forms ORDER BY surface"
                ).fetchall(), [
                    ("insulate", "insulate", 283, 5, "l2"),
                    ("insulated", "insulate", 338, 5, "l2"),
                ])
                self.assertEqual(db.execute(
                    "SELECT spelling, l2_level FROM l2_evidence ORDER BY spelling"
                ).fetchall(), [("insulate", 10), ("insulated", 11)])
                self.assertEqual(db.execute(
                    "SELECT word, pos, level, source FROM cefr_evidence"
                ).fetchall(), [("insulate", "verb", 5, "octanove")])
                self.assertEqual(db.execute(
                    "SELECT value FROM meta WHERE key='advanced_cutoff'"
                ).fetchone()[0], "345")
            finally:
                db.close()

    def test_alias_ambiguity_and_missing_canonical_are_not_written(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "labels.db"
            build_database(
                path,
                cefr_rows=[], frequency={"mice": 300},
                aliases={"mice": None, "absent": "ghost"},
                topics={}, l2={}, levels={}, sources={}, advanced_cutoff=345,
                distribution="fixture",
            )
            db = sqlite3.connect(path)
            try:
                self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM forms").fetchone()[0], 0)
            finally:
                db.close()

    def test_l2_only_alias_inherits_canonical(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "labels.db"
            build_database(
                path,
                cefr_rows=[], frequency={"better": 500, "good": 600},
                aliases={"better": "good"}, topics={},
                l2={"good": (0.999, 150, 5, 1, 1.0)}, levels={},
                sources={}, advanced_cutoff=345, distribution="fixture",
                oewn_entries={"good": {"adjective"}},
            )
            db = sqlite3.connect(path)
            try:
                self.assertEqual(db.execute(
                    "SELECT word, band, band_basis FROM entries"
                ).fetchall(), [("good", 1, "l2")])
                self.assertEqual(db.execute(
                    "SELECT surface, word, zipf_x100, band, band_basis FROM forms ORDER BY surface"
                ).fetchall(), [
                    ("better", "good", 500, 1, "l2"),
                    ("good", "good", 600, 1, "l2"),
                ])
                self.assertEqual(db.execute(
                    "SELECT spelling, l2_level FROM l2_evidence"
                ).fetchall(), [("good", 1)])
            finally:
                db.close()

    def test_frequency_only_surface_does_not_become_a_headword(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "labels.db"
            build_database(
                path,
                cefr_rows=[], frequency={"frumious": 250},
                aliases={"frumious": "bandersnatch"}, topics={}, l2={}, levels={},
                sources={}, advanced_cutoff=345, distribution="fixture",
                oewn_entries={},
            )
            db = sqlite3.connect(path)
            try:
                self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM forms").fetchone()[0], 0)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()