import sqlite3
import tempfile
import unittest
from pathlib import Path

from tools.hint_selection.model import FEATURE_NAMES
from tools.hint_selection.score import score_database, union_keys


def schema(connection):
    connection.executescript(
        """
        CREATE TABLE entries(
            word TEXT PRIMARY KEY COLLATE NOCASE,
            cefr INTEGER, zipf_x100 INTEGER, l2_accuracy REAL, l2_nobs INTEGER,
            l2_rank INTEGER, l2_level INTEGER, l1_accuracy REAL,
            band INTEGER, band_basis TEXT, specialist INTEGER
        );
        CREATE TABLE forms(
            surface TEXT PRIMARY KEY COLLATE NOCASE,
            word TEXT, zipf_x100 INTEGER, l2_accuracy REAL, l2_nobs INTEGER,
            l2_rank INTEGER, l2_level INTEGER, l1_accuracy REAL,
            band INTEGER, band_basis TEXT, specialist INTEGER
        );
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO meta VALUES('schema','1'),('version','1');
        """
    )


def profile():
    return {
        "schema": 1, "kind": "logistic_l2", "version": "test",
        "feature_order": list(FEATURE_NAMES),
        "mean": [0.0] * len(FEATURE_NAMES),
        "scale": [1.0] * len(FEATURE_NAMES),
        "weights": [0.0] * len(FEATURE_NAMES),
        "intercept": 0.0, "threshold": 0.5,
        "training": {"sentence_count": 1, "source": "synthetic"},
    }


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.labels = root / "labels.db"
        self.hints = root / "hints.db"
        con = sqlite3.connect(self.labels)
        schema(con)
        con.executemany(
            "INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            [
                ("conundrum", 5, 220, 0.70, 200, None, None, None, 6, "l2", 0),
                ("insulate", 4, 360, 0.87, 300, None, None, None, 5, "l2", 0),
                ("ubiquitous", 5, 280, 0.55, 150, None, None, None, 6, "l2", 0),
                ("ambiguous", None, None, None, None, None, None, None, None, "none", 0),
                ("stoichiometry", 6, 200, 0.40, 120, None, None, None, 6, "zipf", 1),
                ("bang", 3, 420, 0.93, 300, None, None, None, 4, "l2", 0),
            ],
        )
        con.execute("INSERT INTO forms VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ("insulated", "insulate", 340, 0.84, 290, None, None, None, 5, "l2", 0))
        con.commit()
        con.close()
        con = sqlite3.connect(self.hints)
        con.executescript(
            """
            CREATE TABLE entries(word TEXT PRIMARY KEY COLLATE NOCASE, short_def TEXT NOT NULL, difficulty INTEGER, pos TEXT);
            INSERT INTO entries VALUES('conundrum','a confusing problem or puzzle',1,'noun');
            INSERT INTO entries VALUES('insulate','cover to block heat or sound',1,'verb');
            INSERT INTO entries VALUES('ubiquitous','present almost everywhere',1,'adj');
            INSERT INTO entries VALUES('stoichiometry','a broken definition...',1,'noun');
            INSERT INTO entries VALUES('bang','a sudden loud noise',1,'noun');
            INSERT INTO entries VALUES('ghost','a glossary-only key',1,'noun');
            """,
        )
        con.commit()
        con.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_union_and_separate_coverage_categories(self):
        keys = union_keys(self.labels, self.hints)
        # Entries + forms + glossary keys are distinct; a form does not add a
        # second row for its headword when already present.
        self.assertEqual(len(keys), 8)
        self.assertIn("insulated", {k.casefold() for k in keys.values()})
        report = score_database(
            profile(), labels_path=self.labels, hints_path=self.hints,
            settings={"min_band": 5, "include_specialist": True},
            predictions_path=None, report_path=None,
        )
        self.assertEqual(report["union_keys"], 8)
        self.assertEqual(report["categories"]["scored"], 4)
        self.assertEqual(report["categories"]["blocked_by_settings"], 1)
        self.assertEqual(report["categories"]["no_usable_definition"], 1)
        self.assertEqual(report["categories"]["insufficient_data"], 2)
        self.assertFalse(report["missing_data_treated_as_known"])
        # missing label row is never reported as selected/known
        report2 = score_database(
            profile(), labels_path=self.labels, hints_path=self.hints,
            settings={"min_band": 5, "include_specialist": False},
            predictions_path=Path(self.temp.name) / "pred.jsonl",
            report_path=Path(self.temp.name) / "report.json",
        )
        self.assertEqual(report2["categories"]["blocked_by_settings"], 2,
                         "specialist cannot bypass word difficulty and settings block it")


if __name__ == "__main__":
    unittest.main()
