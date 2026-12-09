"""Tests for the build-time L2 prevalence and word-levels readers.

Synthetic workbooks are assembled with :mod:`zipfile` and XML strings so the
tests need no third-party XLSX writer.  Private tests use the pinned OSF
snapshots and skip explicitly when those files are not present.
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.word_label_inputs import levels, prevalence

SOURCES = ROOT / ".lexiread-local" / "word-labels" / "sources"
PREVALENCE_WORKBOOK = SOURCES / "l2-prevalence-c3m4e.xlsx"
LEVELS_WORKBOOK = SOURCES / "l2-levels-w47r2.xlsx"
PREVALENCE_SHA256 = "9971b318a0c5a7aaf7a0e92350e445f74e2dd2aba4728d2a86439169b1b0e33d"
LEVELS_SHA256 = "4c0cf03820b4d691921254f25f2ac7ad7a9b30965b2cf88d311cb24578712108"

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def _shared_string_index(table: list[str], text: str) -> int:
    try:
        return table.index(text)
    except ValueError:
        table.append(text)
        return len(table) - 1


def _cell_xml(reference: str, value: object, shared: list[str]) -> str:
    if value is None:
        return f'<c r="{reference}"/>'
    if isinstance(value, tuple):
        kind = value[0]
        if kind == "inline":
            return (
                f'<c r="{reference}" t="inlineStr"><is><t>{value[1]}</t></is></c>'
            )
        if kind == "string":
            return f'<c r="{reference}" t="str"><v>{value[1]}</v></c>'
        if kind == "numeric":
            return f'<c r="{reference}"><v>{value[1]}</v></c>'
        if kind == "shared":
            return f'<c r="{reference}" t="s"><v>{value[1]}</v></c>'
        raise AssertionError(f"unknown cell kind {kind!r}")
    if isinstance(value, bool):
        return f'<c r="{reference}" t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)):
        return f'<c r="{reference}"><v>{value!r}</v></c>'
    if isinstance(value, str):
        index = _shared_string_index(shared, value)
        return f'<c r="{reference}" t="s"><v>{index}</v></c>'
    raise AssertionError(f"unsupported cell value {value!r}")


def _sheet_xml(rows: list[list[object]], shared: list[str]) -> str:
    rendered_rows = []
    for row_number, row in enumerate(rows, 1):
        cells = "".join(
            _cell_xml(f"{_column_name(column)}{row_number}", value, shared)
            for column, value in enumerate(row, 1)
        )
        rendered_rows.append(f'<row r="{row_number}">{cells}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{MAIN_NS}"><sheetData>'
        + "".join(rendered_rows)
        + "</sheetData></worksheet>"
    )


def build_xlsx(
    path: Path,
    sheets: list[tuple[str, list[list[object]]]],
    *,
    worksheet_targets: dict[str, str] | None = None,
) -> Path:
    """Write a minimal XLSX with a shared-strings table.

    ``sheets`` order is the workbook order.  ``worksheet_targets`` can override
    the relationship target for a sheet name, which lets tests put ``Words``
    somewhere other than ``sheet1.xml``.
    """
    worksheet_targets = worksheet_targets or {}
    shared: list[str] = []
    sheet_xml = {
        name: _sheet_xml(rows, shared) for name, rows in sheets
    }
    shared_items = "".join(
        f"<si><t>{text}</t></si>" for text in shared
    )
    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="{MAIN_NS}" count="{len(shared)}" uniqueCount="{len(shared)}">'
        + shared_items
        + "</sst>"
    )

    workbook_sheets = []
    workbook_rels = []
    content_overrides = []
    for index, (name, _rows) in enumerate(sheets, 1):
        rel_id = f"rId{index}"
        target = worksheet_targets.get(name, f"worksheets/sheet{index}.xml")
        workbook_sheets.append(
            f'<sheet name="{name}" sheetId="{index}" r:id="{rel_id}"/>'
        )
        workbook_rels.append(
            f'<Relationship Id="{rel_id}" '
            f'Type="{REL_NS}/worksheet" Target="{target}"/>'
        )
        content_overrides.append(
            '<Override PartName="/'
            + ("xl/" + target.lstrip("/"))
            + '" ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.worksheet+xml"/>'
        )
    shared_rel_id = f"rId{len(sheets) + 1}"
    workbook_rels.append(
        f'<Relationship Id="{shared_rel_id}" '
        f'Type="{REL_NS}/sharedStrings" Target="sharedStrings.xml"/>'
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
        f'<sheets>{"".join(workbook_sheets)}</sheets></workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        + "".join(workbook_rels)
        + "</Relationships>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL_NS}">'
        '<Relationship Id="rId1" '
        f'Type="{REL_NS}/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        + "".join(content_overrides)
        + "</Types>"
    )

    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        archive.writestr("xl/sharedStrings.xml", shared_xml)
        for index, (name, _rows) in enumerate(sheets, 1):
            target = worksheet_targets.get(name, f"worksheets/sheet{index}.xml")
            archive.writestr("xl/" + target.lstrip("/"), sheet_xml[name])
    return path


def prevalence_rows(
    *data_rows: list[object], include_header: bool = True
) -> list[list[object]]:
    rows: list[list[object]] = []
    if include_header:
        rows.append(
            [
                "spelling",
                "family",
                "nobs",
                "accuracy",
                "rank_L2",
                "acc_L1",
                "unrelated",
            ]
        )
    rows.extend(data_rows)
    return rows


def level_rows(
    *data_rows: list[object], include_header: bool = True
) -> list[list[object]]:
    rows: list[list[object]] = []
    if include_header:
        rows.append(["word", "family", "Zipf_word", "level", "accuracy"])
    rows.extend(data_rows)
    return rows


class PrevalenceSyntheticTests(unittest.TestCase):
    def test_reads_words_sheet_by_relationship_not_physical_name(self) -> None:
        # Workbook order and physical names intentionally disagree: Words is
        # sheet2.xml.  A parser that assumes sheet1 would read Legend.
        sheets = [
            ("Legend", [["notes"], ["not the vocabulary"]]),
            (
                "Words",
                prevalence_rows(
                    ["insulate", "insulate", 286, 0.87062937062936996, 11947, 0.98525798525798536, "ignored"],
                    ["conundrum", "conundrum", 324, 0.46604938271604901, 41007, None, "ignored"],
                ),
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(Path(tmp) / "fixture.xlsx", sheets)
            values = prevalence.load(path)

        self.assertEqual(
            values,
            {
                "insulate": (
                    0.87062937062936996,
                    286,
                    11947,
                    0.98525798525798536,
                ),
                "conundrum": (0.46604938271604901, 324, 41007, None),
            },
        )

    def test_supports_inline_and_formula_string_cells(self) -> None:
        sheets = [
            (
                "Words",
                prevalence_rows(
                    [
                        ("inline", "word"),
                        "word",
                        ("numeric", 229),
                        ("numeric", 0.5),
                        ("numeric", 299),
                        ("string", "Pknown"),
                        "ignored",
                    ],
                    [
                        "next",
                        "next",
                        ("numeric", 1),
                        ("numeric", 1),
                        ("numeric", 1),
                        ("inline", "0.25"),
                        "ignored",
                    ],
                ),
            )
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(Path(tmp) / "fixture.xlsx", sheets)
            values = prevalence.load(path)

        self.assertEqual(values["word"], (0.5, 229, 299, None))
        # A numeric-looking inline string is not a numeric cell, so optional
        # L1 data is absent rather than silently coerced.
        self.assertEqual(values["next"], (1.0, 1, 1, None))

    def test_optional_l1_nonnumeric_cell_is_none(self) -> None:
        sheets = [
            (
                "Words",
                prevalence_rows(
                    ["word", "word", 229, 0.99563318777292498, 299, "Pknown", "x"],
                    ["other", "other", 10, 0.5, 10, "Nobs", "x"],
                ),
            )
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(Path(tmp) / "fixture.xlsx", sheets)
            values = prevalence.load(path)

        self.assertIsNone(values["word"][3])
        self.assertIsNone(values["other"][3])

    def test_rejects_missing_required_header(self) -> None:
        for header in (
            ["spelling", "nobs", "accuracy", "rank_L2"],
            ["spelling", "nobs", "accuracy", "acc_L1"],
            ["word", "nobs", "accuracy", "rank_L2", "acc_L1"],
        ):
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                path = build_xlsx(
                    Path(tmp) / "fixture.xlsx",
                    [("Words", [header, ["x", 1, 0.5, 1, 0.5]])],
                )
                with self.assertRaisesRegex(
                    prevalence.XlsxFormatError, "missing required header"
                ):
                    prevalence.load(path)

    def test_rejects_duplicate_required_header(self) -> None:
        header = [
            "spelling",
            "nobs",
            "accuracy",
            "accuracy",
            "rank_L2",
            "acc_L1",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx",
                [("Words", [header, ["x", 1, 0.5, 0.5, 1, 0.5]])],
            )
            with self.assertRaisesRegex(
                prevalence.XlsxFormatError, "repeats required header 'accuracy'"
            ):
                prevalence.load(path)

    def test_rejects_missing_words_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx", [("Legend", [["notes"]])]
            )
            with self.assertRaisesRegex(
                prevalence.XlsxFormatError, "exactly one 'Words' sheet"
            ):
                prevalence.load(path)

    def test_rejects_missing_required_values_and_bad_types(self) -> None:
        cases = [
            ([None, "x", 1, 0.5, 1, 0.5, "x"], "spelling"),
            (["x", "x", None, 0.5, 1, 0.5, "x"], "nobs"),
            (["x", "x", 1, None, 1, 0.5, "x"], "accuracy"),
            (["x", "x", 1, 0.5, None, 0.5, "x"], "rank_L2"),
            (["x", "x", 1.5, 0.5, 1, 0.5, "x"], "must be an integer"),
            (["x", "x", 1, "0.5", 1, 0.5, "x"], "must be a number"),
            (["x", "x", 1, 0.5, 1.5, 0.5, "x"], "must be an integer"),
        ]
        for row, message in cases:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as tmp:
                path = build_xlsx(
                    Path(tmp) / "fixture.xlsx",
                    [("Words", prevalence_rows(row))],
                )
                with self.assertRaisesRegex(prevalence.XlsxFormatError, message):
                    prevalence.load(path)

    def test_rejects_out_of_range_values(self) -> None:
        cases = [
            (["x", "x", 0, 0.5, 1, 0.5, "x"], ">= 1"),
            (["x", "x", -1, 0.5, 1, 0.5, "x"], ">= 1"),
            (["x", "x", 1, -0.01, 1, 0.5, "x"], "between 0 and 1"),
            (["x", "x", 1, 1.01, 1, 0.5, "x"], "between 0 and 1"),
            (["x", "x", 1, 0.5, 0, 0.5, "x"], ">= 1"),
            (["x", "x", 1, 0.5, 1, 1.5, "x"], "between 0 and 1"),
        ]
        for row, message in cases:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as tmp:
                path = build_xlsx(
                    Path(tmp) / "fixture.xlsx",
                    [("Words", prevalence_rows(row))],
                )
                with self.assertRaisesRegex(prevalence.XlsxFormatError, message):
                    prevalence.load(path)

    def test_rejects_duplicate_spelling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx",
                [
                    (
                        "Words",
                        prevalence_rows(
                            ["same", "a", 1, 0.5, 1, 0.5, "x"],
                            ["same", "b", 2, 0.6, 2, 0.6, "x"],
                        ),
                    )
                ],
            )
            with self.assertRaisesRegex(
                prevalence.XlsxFormatError, "duplicates spelling 'same'"
            ):
                prevalence.load(path)

    def test_rejects_surrounding_whitespace_in_spelling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx",
                [("Words", prevalence_rows([" word ", "x", 1, 0.5, 1, 0.5, "x"]))],
            )
            with self.assertRaisesRegex(
                prevalence.XlsxFormatError, "surrounding whitespace"
            ):
                prevalence.load(path)

    def test_optional_sha256_is_checked_before_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx",
                [
                    (
                        "Words",
                        prevalence_rows(
                            ["word", "word", 1, 0.5, 1, 0.5, "x"]
                        ),
                    )
                ],
            )
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertIn("word", prevalence.load(path, expected_sha256=digest))
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                prevalence.load(path, expected_sha256="0" * 64)


class LevelsSyntheticTests(unittest.TestCase):
    def test_reads_word_and_level_columns(self) -> None:
        sheets = [
            ("Legend", [["notes"], ["ignore me"]]),
            (
                "Words",
                level_rows(
                    ["insulate", "insulate", 2.46, 7, 0.87],
                    ["conundrum", "conundrum", 2.70, 19, 0.47],
                ),
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(Path(tmp) / "fixture.xlsx", sheets)
            values = levels.load(path)

        self.assertEqual(values, {"insulate": 7, "conundrum": 19})

    def test_rejects_out_of_range_levels(self) -> None:
        for level in (0, -1, 21, 1.5):
            with self.subTest(level=level), tempfile.TemporaryDirectory() as tmp:
                path = build_xlsx(
                    Path(tmp) / "fixture.xlsx",
                    [
                        (
                            "Words",
                            level_rows(["word", "word", 2.0, level, 0.5]),
                        )
                    ],
                )
                with self.assertRaises(levels.XlsxFormatError):
                    levels.load(path)

    def test_rejects_missing_required_header(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx",
                [("Words", [["word", "family"], ["word", "word"]])],
            )
            with self.assertRaisesRegex(
                levels.XlsxFormatError, "missing required header"
            ):
                levels.load(path)

    def test_rejects_duplicate_word(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx",
                [
                    (
                        "Words",
                        level_rows(
                            ["same", "a", 1.0, 1, 0.5],
                            ["same", "b", 1.0, 2, 0.5],
                        ),
                    )
                ],
            )
            with self.assertRaisesRegex(
                levels.XlsxFormatError, "duplicates word 'same'"
            ):
                levels.load(path)

    def test_optional_sha256_is_checked_before_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = build_xlsx(
                Path(tmp) / "fixture.xlsx",
                [
                    (
                        "Words",
                        level_rows(["word", "word", 1.0, 1, 0.5]),
                    )
                ],
            )
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(levels.load(path, expected_sha256=digest), {"word": 1})
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                levels.load(path, expected_sha256="0" * 64)


@unittest.skipUnless(
    PREVALENCE_WORKBOOK.is_file(),
    "private pinned L2 prevalence workbook absent; "
    "place it in .lexiread-local/word-labels/sources",
)
class PinnedPrevalenceIntegrationTests(unittest.TestCase):
    def test_hash_and_independently_observed_values(self) -> None:
        digest = hashlib.sha256(PREVALENCE_WORKBOOK.read_bytes()).hexdigest()
        self.assertEqual(digest, PREVALENCE_SHA256)

        values = prevalence.load(
            PREVALENCE_WORKBOOK, expected_sha256=PREVALENCE_SHA256
        )
        self.assertEqual(len(values), 61851)
        self.assertEqual(
            {word: values[word] for word in (
                "insulate",
                "obstinate",
                "conundrum",
                "refutation",
                "ubiquitous",
                "word",
            )},
            {
                "insulate": (
                    0.87062937062936996,
                    286,
                    11947,
                    0.98525798525798536,
                ),
                "obstinate": (
                    0.65472312703583002,
                    307,
                    28939,
                    0.95381062355658197,
                ),
                "conundrum": (
                    0.46604938271604901,
                    324,
                    41007,
                    0.96551724137931016,
                ),
                "refutation": (
                    0.47826086956521702,
                    253,
                    40311,
                    0.75141242937853137,
                ),
                "ubiquitous": (
                    0.55645161290322498,
                    248,
                    35490,
                    0.93995381062355632,
                ),
                # Row 300: valid L2 values; the L1 column contains "Pknown".
                "word": (0.99563318777292498, 229, 299, None),
            },
        )
        for spelling, (accuracy, nobs, rank, acc_l1) in values.items():
            self.assertTrue(spelling and spelling == spelling.strip())
            self.assertGreaterEqual(accuracy, 0.0)
            self.assertLessEqual(accuracy, 1.0)
            self.assertGreaterEqual(nobs, 1)
            self.assertGreaterEqual(rank, 1)
            if acc_l1 is not None:
                self.assertGreaterEqual(acc_l1, 0.0)
                self.assertLessEqual(acc_l1, 1.0)

    def test_wrong_hash_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            prevalence.load(PREVALENCE_WORKBOOK, expected_sha256="0" * 64)


@unittest.skipUnless(
    LEVELS_WORKBOOK.is_file(),
    "private pinned L2 levels workbook absent; "
    "place it in .lexiread-local/word-labels/sources",
)
class PinnedLevelsIntegrationTests(unittest.TestCase):
    def test_hash_levels_are_twenty_groups_of_one_thousand(self) -> None:
        digest = hashlib.sha256(LEVELS_WORKBOOK.read_bytes()).hexdigest()
        self.assertEqual(digest, LEVELS_SHA256)

        values = levels.load(LEVELS_WORKBOOK, expected_sha256=LEVELS_SHA256)
        self.assertEqual(len(values), 20000)
        self.assertEqual(
            {word: values[word] for word in (
                "insulate",
                "obstinate",
                "conundrum",
                "ubiquitous",
                "word",
            )},
            {
                "insulate": 7,
                "obstinate": 14,
                "conundrum": 19,
                "ubiquitous": 17,
                "word": 1,
            },
        )
        counts = {level: 0 for level in range(1, 21)}
        for word, level in values.items():
            self.assertTrue(word and word == word.strip())
            self.assertIn(level, counts)
            counts[level] += 1
        self.assertEqual(counts, {level: 1000 for level in range(1, 21)})

    def test_wrong_hash_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            levels.load(LEVELS_WORKBOOK, expected_sha256="0" * 64)


if __name__ == "__main__":
    unittest.main()