"""Read the pinned CEFR-J 1.5 and Octanove 1.0 vocabulary profiles.

The CSV files are build-time inputs only.  ``load`` returns one tuple per
accepted surface form, ``(word, pos, level, source)``, where ``level`` is
A1=1 .. C2=6 and ``source`` is ``"cefrj"`` or ``"octanove"``.

Headwords containing ``/`` are spelling variants, so each variant is emitted
with the row's POS/level.  Notes and entries that are not a single token after
``normalize_key`` (phrases, abbreviations with dots, non-ASCII letters) are
ignored.  Octanove can be loaded without CEFR-J by passing ``None`` for the
CEFR-J path.
"""

from __future__ import annotations

import csv
import hashlib
import re
from pathlib import Path

CEFRJ_HEADER = ["headword", "pos", "CEFR", "CoreInventory 1", "CoreInventory 2", "Threshold"]
OCTANOVE_HEADER = ["headword", "pos", "CEFR", "notes"]

LEVELS = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6}

# Only curly single quotation marks are folded; other Unicode is left alone so
# the ASCII-only key rule below rejects it.
_CURLY_APOSTROPHES = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
}
_KEY_PATTERN = re.compile(r"[a-z]+(?:['-][a-z]+)*")


def normalize_key(text: str) -> str | None:
    """Return the ASCII lookup key for ``text``, or ``None`` if it is not one token.

    The transform is deliberately narrow: trim surrounding whitespace, fold
    curly apostrophes to ``'``, lowercase ASCII ``A``-``Z`` only, then require
    ``^[a-z]+(?:['-][a-z]+)*$``.  No other Unicode normalization is applied, so
    accented letters, non-ASCII digits, and punctuation make the key invalid.
    """
    if not isinstance(text, str):
        raise TypeError(f"normalize_key expects str, got {type(text).__name__}")
    chars: list[str] = []
    for char in text.strip():
        char = _CURLY_APOSTROPHES.get(char, char)
        codepoint = ord(char)
        if 0x41 <= codepoint <= 0x5A:
            char = chr(codepoint + 0x20)
        chars.append(char)
    key = "".join(chars)
    return key if _KEY_PATTERN.fullmatch(key) else None


def _check_sha256(path: Path, expected: str | None) -> None:
    if expected is None:
        return
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected.lower():
        raise ValueError(
            f"{path.name} SHA-256 mismatch: expected {expected.lower()}, got {digest}"
        )


def _read_source(
    path: Path,
    expected_header: list[str],
    source: str,
    expected_sha256: str | None,
) -> list[tuple[str, str, int, str]]:
    _check_sha256(path, expected_sha256)
    rows: list[tuple[str, str, int, str]] = []
    with path.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError(f"{path.name}: missing CSV header") from None
        if header != expected_header:
            raise ValueError(
                f"{path.name}: expected header {expected_header!r}, got {header!r}"
            )
        width = len(expected_header)
        for line_number, row in enumerate(reader, start=2):
            if not row:
                continue
            if len(row) != width:
                raise ValueError(
                    f"{path.name}:{line_number}: expected {width} fields, got {len(row)}"
                )
            level_text = row[2].strip()
            if level_text not in LEVELS:
                raise ValueError(
                    f"{path.name}:{line_number}: unknown CEFR level {level_text!r}"
                )
            level = LEVELS[level_text]
            pos = row[1].strip()
            if not pos:
                continue
            for variant in row[0].split("/"):
                word = normalize_key(variant)
                if word is not None:
                    rows.append((word, pos, level, source))
    return rows


def load(
    cefrj_path: Path | None,
    octanove_path: Path | None,
    *,
    cefrj_sha256: str | None = None,
    octanove_sha256: str | None = None,
) -> list[tuple[str, str, int, str]]:
    """Return CEFR-J rows followed by Octanove rows, in source order.

    Exact duplicate evidence tuples are collapsed while preserving first
    occurrence order; the same word/POS at different levels, or from different
    sources, remains distinct.  Optional SHA-256 arguments are checked before
    the corresponding file is parsed.
    """
    rows: list[tuple[str, str, int, str]] = []
    if cefrj_path is not None:
        rows.extend(
            _read_source(Path(cefrj_path), CEFRJ_HEADER, "cefrj", cefrj_sha256)
        )
    if octanove_path is not None:
        rows.extend(
            _read_source(Path(octanove_path), OCTANOVE_HEADER, "octanove", octanove_sha256)
        )
    return list(dict.fromkeys(rows))