"""Read the pinned L2 word-levels workbook (OSF ``w47r2``) at build time.

The workbook is an XLSX package.  Only the ``Words`` sheet and the columns
``word`` and ``level`` are read; the sheet is resolved through the workbook
relationships rather than by assuming a worksheet filename.  Levels are the
1..20 groups of 1,000 word families.  They are stored for comparison/debugging
and are not used to compute a difficulty band.

The workbook is a build-time input only.  It must not be imported by runtime
code or shipped with the plugin.
"""

from __future__ import annotations

from pathlib import Path

from .prevalence import (
    PREVALENCE_SHEET,
    XlsxFormatError,
    _integer_value,
    _iter_table,
    _text_value,
)

LEVELS_SHEET = "Words"
LEVELS_COLUMNS = ("word", "level")
MIN_LEVEL = 1
MAX_LEVEL = 20


def load(path: Path, expected_sha256: str | None = None) -> dict[str, int]:
    """Return ``{word: level}`` from the ``Words`` sheet of ``w47r2``.

    ``expected_sha256`` is optional for callers that do not own the source
    manifest; when supplied, the file is verified before any XML is parsed.
    """
    path = Path(path)
    levels: dict[str, int] = {}
    for row, cells in _iter_table(
        path,
        sheet_name=LEVELS_SHEET,
        required_columns=LEVELS_COLUMNS,
        expected_sha256=expected_sha256,
    ):
        word = _text_value(
            cells["word"],
            path=path,
            sheet=LEVELS_SHEET,
            row=row,
            column="word",
        )
        if word is None:
            raise XlsxFormatError(
                f"{path}: sheet {LEVELS_SHEET!r} row {row} column 'word' is empty"
            )
        if word != word.strip():
            raise XlsxFormatError(
                f"{path}: sheet {LEVELS_SHEET!r} row {row} column 'word' "
                f"has surrounding whitespace: {word!r}"
            )
        level = _integer_value(
            cells["level"],
            path=path,
            sheet=LEVELS_SHEET,
            row=row,
            column="level",
            minimum=MIN_LEVEL,
        )
        if level is None:
            raise XlsxFormatError(
                f"{path}: sheet {LEVELS_SHEET!r} row {row} column 'level' is empty"
            )
        if level > MAX_LEVEL:
            raise XlsxFormatError(
                f"{path}: sheet {LEVELS_SHEET!r} row {row} column 'level' "
                f"must be <= {MAX_LEVEL}, got {level}"
            )
        if word in levels:
            raise XlsxFormatError(
                f"{path}: sheet {LEVELS_SHEET!r} row {row} duplicates "
                f"word {word!r}"
            )
        levels[word] = level
    return levels


__all__ = ["LEVELS_COLUMNS", "LEVELS_SHEET", "XlsxFormatError", "load"]

# Keep the imported name meaningful for static readers of this module.
_ = PREVALENCE_SHEET