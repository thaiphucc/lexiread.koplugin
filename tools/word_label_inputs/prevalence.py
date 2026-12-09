"""Read the pinned L2 prevalence workbook (OSF ``c3m4e``) at build time.

The workbook is an XLSX package.  Only the ``Words`` sheet and the columns
``spelling``, ``accuracy``, ``nobs``, ``rank_L2`` and ``acc_L1`` are read.
Sheet names are resolved through ``xl/workbook.xml`` and its relationships, so
the physical worksheet filename is not assumed.  Worksheet XML is streamed;
the 38 MB sheet is never loaded into a DOM.

``load`` returns ``{spelling: (accuracy, nobs, rank_L2, acc_L1)}``.  The L1
accuracy is optional in the source and is the only optional value.  The
workbook contains one data row (row 300, spelling ``word``) whose L1 cells hold
the header fragments ``Nobs``/``Pknown``; because those cells are not numeric,
their L1 accuracy is reported as ``None`` while the valid L2 values are kept.
All L2 fields and any numeric L1 value are validated strictly.

The workbook is a build-time input only.  It must not be imported by runtime
code or shipped with the plugin.
"""

from __future__ import annotations

import hashlib
import math
import posixpath
import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterator, Sequence
from zipfile import ZipFile

PREVALENCE_SHEET = "Words"
PREVALENCE_COLUMNS = ("spelling", "accuracy", "nobs", "rank_L2", "acc_L1")

_COLUMN_REFERENCE = re.compile(r"^([A-Za-z]+)")


class XlsxFormatError(ValueError):
    """Raised when an XLSX workbook does not match the required schema."""


@dataclass(frozen=True, slots=True)
class _Cell:
    kind: str
    value: str | None


def _local_name(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _column_index(reference: str) -> int:
    match = _COLUMN_REFERENCE.match(reference)
    if match is None:
        raise XlsxFormatError(f"invalid cell reference: {reference!r}")
    index = 0
    for letter in match.group(1).upper():
        index = index * 26 + ord(letter) - ord("A") + 1
    return index


def _relationship_member(part: str) -> str:
    directory, filename = posixpath.split(part)
    return posixpath.join(directory, "_rels", filename + ".rels")


def _resolve_member(base_part: str, target: str) -> str:
    if target.startswith("/"):
        member = posixpath.normpath(target.lstrip("/"))
    else:
        member = posixpath.normpath(
            posixpath.join(posixpath.dirname(base_part), target)
        )
    if member == ".." or member.startswith("../"):
        raise XlsxFormatError(f"relationship target escapes the package: {target!r}")
    return member


def _relationships(archive: ZipFile, part: str) -> list[tuple[str, str, str]]:
    member = _relationship_member(part)
    if member not in archive.namelist():
        return []
    root = ElementTree.fromstring(archive.read(member))
    relationships = []
    for element in root.iter():
        if _local_name(element.tag) != "Relationship":
            continue
        if element.get("TargetMode", "").lower() == "external":
            continue
        rel_id = element.get("Id")
        rel_type = element.get("Type", "")
        target = element.get("Target")
        if rel_id and target:
            relationships.append((rel_id, rel_type, target))
    return relationships


def _workbook_part(archive: ZipFile) -> str:
    names = set(archive.namelist())
    if "_rels/.rels" in names:
        root = ElementTree.fromstring(archive.read("_rels/.rels"))
        for element in root.iter():
            if _local_name(element.tag) != "Relationship":
                continue
            if not element.get("Type", "").endswith("/officeDocument"):
                continue
            if element.get("TargetMode", "").lower() == "external":
                continue
            target = element.get("Target")
            if target:
                return _resolve_member("", target)
    return "xl/workbook.xml"


def _sheet_members(archive: ZipFile, sheet_name: str) -> tuple[str, str | None]:
    """Return ``(worksheet_member, shared_strings_member)`` for a sheet name."""
    names = set(archive.namelist())
    workbook = _workbook_part(archive)
    if workbook not in names:
        raise XlsxFormatError(f"workbook part is missing: {workbook}")
    root = ElementTree.fromstring(archive.read(workbook))

    sheet_ids: list[str] = []
    for element in root.iter():
        if _local_name(element.tag) != "sheet" or element.get("name") != sheet_name:
            continue
        rel_id = None
        for attribute, value in element.attrib.items():
            if _local_name(attribute) == "id":
                rel_id = value
                break
        if rel_id is None:
            raise XlsxFormatError(f"sheet {sheet_name!r} has no relationship id")
        sheet_ids.append(rel_id)
    if len(sheet_ids) != 1:
        raise XlsxFormatError(
            f"workbook must contain exactly one {sheet_name!r} sheet; "
            f"found {len(sheet_ids)}"
        )

    relationships = {
        rel_id: (rel_type, target)
        for rel_id, rel_type, target in _relationships(archive, workbook)
    }
    try:
        rel_type, target = relationships[sheet_ids[0]]
    except KeyError as error:
        raise XlsxFormatError(
            f"sheet {sheet_name!r} relationship {sheet_ids[0]!r} is missing"
        ) from error
    if not rel_type.endswith("/worksheet"):
        raise XlsxFormatError(
            f"sheet {sheet_name!r} relationship is not a worksheet: {rel_type!r}"
        )
    worksheet = _resolve_member(workbook, target)
    if worksheet not in names:
        raise XlsxFormatError(f"worksheet part is missing: {worksheet}")

    shared_strings = None
    for rel_type, target in relationships.values():
        if rel_type.endswith("/sharedStrings"):
            shared_strings = _resolve_member(workbook, target)
            break
    if shared_strings is not None and shared_strings not in names:
        raise XlsxFormatError(
            f"shared strings part is missing: {shared_strings}"
        )
    return worksheet, shared_strings


def _shared_string_text(item: ElementTree.Element) -> str:
    parts: list[str] = []
    for child in item:
        name = _local_name(child.tag)
        if name == "t":
            parts.append(child.text or "")
        elif name == "r":
            parts.extend(node.text or "" for node in child.iter() if _local_name(node.tag) == "t")
    return "".join(parts)


def _load_shared_strings(archive: ZipFile, member: str | None) -> list[str]:
    if member is None:
        return []
    strings: list[str] = []
    with archive.open(member) as handle:
        root = None
        for event, element in ElementTree.iterparse(handle, events=("start", "end")):
            if event == "start":
                if root is None:
                    root = element
                continue
            if _local_name(element.tag) != "si":
                continue
            strings.append(_shared_string_text(element))
            element.clear()
            if root is not None:
                root.clear()
    return strings


def _parse_cell(
    cell: ElementTree.Element, shared_strings: Sequence[str], location: str
) -> _Cell:
    cell_type = cell.get("t", "n")
    value_element = None
    inline_element = None
    for child in cell:
        name = _local_name(child.tag)
        if name == "v":
            value_element = child
        elif name == "is":
            inline_element = child

    if cell_type == "inlineStr":
        if inline_element is None:
            return _Cell("blank", None)
        text = "".join(
            node.text or ""
            for node in inline_element.iter()
            if _local_name(node.tag) == "t"
        )
        return _Cell("inlineStr", text)
    if value_element is None or value_element.text is None:
        return _Cell("blank", None)
    text = value_element.text
    if cell_type == "s":
        try:
            index = int(text)
        except ValueError as error:
            raise XlsxFormatError(
                f"{location}: invalid shared string index {text!r}"
            ) from error
        if index < 0 or index >= len(shared_strings):
            raise XlsxFormatError(
                f"{location}: shared string index out of range: {index}"
            )
        return _Cell("s", shared_strings[index])
    return _Cell(cell_type, text)


def _iter_sheet_rows(
    archive: ZipFile, worksheet: str, shared_strings: Sequence[str], path: Path
) -> Iterator[tuple[int, dict[int, _Cell]]]:
    with archive.open(worksheet) as handle:
        sheet_data = None
        sequential_row = 0
        for event, element in ElementTree.iterparse(handle, events=("start", "end")):
            if event == "start":
                if _local_name(element.tag) == "sheetData":
                    sheet_data = element
                continue
            if _local_name(element.tag) != "row":
                continue
            sequential_row += 1
            row_text = element.get("r")
            if row_text is None:
                row_number = sequential_row
            else:
                try:
                    row_number = int(row_text)
                except ValueError as error:
                    raise XlsxFormatError(
                        f"{path}: invalid row number {row_text!r}"
                    ) from error
            cells: dict[int, _Cell] = {}
            next_column = 1
            for child in element:
                if _local_name(child.tag) != "c":
                    continue
                reference = child.get("r")
                if reference is None:
                    column = next_column
                    next_column += 1
                else:
                    column = _column_index(reference)
                    next_column = column + 1
                if column in cells:
                    raise XlsxFormatError(
                        f"{path}: row {row_number} repeats column {reference or column}"
                    )
                location = f"{path}: row {row_number}, column {reference or column}"
                cells[column] = _parse_cell(child, shared_strings, location)
            yield row_number, cells
            element.clear()
            if sheet_data is not None:
                sheet_data.clear()


def _is_blank(cell: _Cell | None) -> bool:
    return (
        cell is None
        or cell.kind == "blank"
        or cell.value is None
        or (cell.kind in {"s", "inlineStr", "str"} and cell.value == "")
    )


def _verify_sha256(path: Path, expected_sha256: str) -> None:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    if actual.lower() != expected_sha256.lower():
        raise ValueError(
            f"{path}: SHA-256 mismatch: expected {expected_sha256}, got {actual}"
        )


def _iter_table(
    path: Path,
    *,
    sheet_name: str,
    required_columns: Sequence[str],
    expected_sha256: str | None,
) -> Iterator[tuple[int, dict[str, _Cell]]]:
    """Yield ``(row_number, {required_column: cell})`` for a workbook sheet."""
    if expected_sha256 is not None:
        _verify_sha256(path, expected_sha256)
    with ZipFile(path) as archive:
        worksheet, shared_member = _sheet_members(archive, sheet_name)
        shared_strings = _load_shared_strings(archive, shared_member)
        rows = _iter_sheet_rows(archive, worksheet, shared_strings, path)
        try:
            header_row, header_cells = next(rows)
        except StopIteration as error:
            raise XlsxFormatError(
                f"{path}: sheet {sheet_name!r} is empty"
            ) from error

        header: dict[str, int] = {}
        for column, cell in header_cells.items():
            if _is_blank(cell) or cell.kind not in {"s", "inlineStr", "str"}:
                continue
            name = cell.value
            assert name is not None
            if name in required_columns:
                if name in header:
                    raise XlsxFormatError(
                        f"{path}: sheet {sheet_name!r} row {header_row} "
                        f"repeats required header {name!r}"
                    )
                header[name] = column
        missing = [name for name in required_columns if name not in header]
        if missing:
            raise XlsxFormatError(
                f"{path}: sheet {sheet_name!r} row {header_row} is missing "
                f"required header(s): {', '.join(missing)}"
            )
        wanted = {name: header[name] for name in required_columns}

        for row_number, cells in rows:
            if not any(not _is_blank(cell) for cell in cells.values()):
                continue
            yield row_number, {name: cells.get(column) for name, column in wanted.items()}


def _text_value(
    cell: _Cell | None, *, path: Path, sheet: str, row: int, column: str
) -> str | None:
    if _is_blank(cell):
        return None
    assert cell is not None
    if cell.kind not in {"s", "inlineStr", "str"}:
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be text, got cell type {cell.kind!r}"
        )
    return cell.value


def _integer_value(
    cell: _Cell | None,
    *,
    path: Path,
    sheet: str,
    row: int,
    column: str,
    minimum: int | None = None,
) -> int | None:
    if _is_blank(cell):
        return None
    assert cell is not None
    if cell.kind != "n":
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be an integer, got cell type {cell.kind!r}"
        )
    assert cell.value is not None
    try:
        number = Decimal(cell.value.strip())
    except InvalidOperation as error:
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be an integer, got {cell.value!r}"
        ) from error
    if not number.is_finite() or number != number.to_integral_value():
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be an integer, got {cell.value!r}"
        )
    value = int(number)
    if minimum is not None and value < minimum:
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be >= {minimum}, got {value}"
        )
    return value


def _unit_interval_value(
    cell: _Cell | None,
    *,
    path: Path,
    sheet: str,
    row: int,
    column: str,
    optional_nonnumeric: bool = False,
) -> float | None:
    if _is_blank(cell):
        return None
    assert cell is not None
    if cell.kind != "n":
        if optional_nonnumeric:
            # Optional L1 data: a non-numeric cell carries no usable value.
            return None
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be a number, got cell type {cell.kind!r}"
        )
    assert cell.value is not None
    try:
        value = float(cell.value.strip())
    except ValueError as error:
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be a number, got {cell.value!r}"
        ) from error
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise XlsxFormatError(
            f"{path}: sheet {sheet!r} row {row} column {column!r} "
            f"must be between 0 and 1, got {cell.value!r}"
        )
    return value


def load(
    path: Path, expected_sha256: str | None = None
) -> dict[str, tuple[float, int, int, float | None]]:
    """Return ``{spelling: (accuracy, nobs, rank_L2, acc_L1)}`` from ``Words``.

    ``expected_sha256`` is optional for callers that do not own the source
    manifest; when supplied, the file is verified before any XML is parsed.
    """
    path = Path(path)
    values: dict[str, tuple[float, int, int, float | None]] = {}
    for row, cells in _iter_table(
        path,
        sheet_name=PREVALENCE_SHEET,
        required_columns=PREVALENCE_COLUMNS,
        expected_sha256=expected_sha256,
    ):
        spelling = _text_value(
            cells["spelling"],
            path=path,
            sheet=PREVALENCE_SHEET,
            row=row,
            column="spelling",
        )
        if spelling is None:
            raise XlsxFormatError(
                f"{path}: sheet {PREVALENCE_SHEET!r} row {row} column 'spelling' "
                "is empty"
            )
        if spelling != spelling.strip():
            raise XlsxFormatError(
                f"{path}: sheet {PREVALENCE_SHEET!r} row {row} column 'spelling' "
                f"has surrounding whitespace: {spelling!r}"
            )
        accuracy = _unit_interval_value(
            cells["accuracy"],
            path=path,
            sheet=PREVALENCE_SHEET,
            row=row,
            column="accuracy",
        )
        nobs = _integer_value(
            cells["nobs"],
            path=path,
            sheet=PREVALENCE_SHEET,
            row=row,
            column="nobs",
            minimum=1,
        )
        rank = _integer_value(
            cells["rank_L2"],
            path=path,
            sheet=PREVALENCE_SHEET,
            row=row,
            column="rank_L2",
            minimum=1,
        )
        if accuracy is None or nobs is None or rank is None:
            missing = [
                name
                for name, value in (
                    ("accuracy", accuracy),
                    ("nobs", nobs),
                    ("rank_L2", rank),
                )
                if value is None
            ]
            raise XlsxFormatError(
                f"{path}: sheet {PREVALENCE_SHEET!r} row {row} is missing "
                f"required value(s): {', '.join(missing)}"
            )
        acc_l1 = _unit_interval_value(
            cells["acc_L1"],
            path=path,
            sheet=PREVALENCE_SHEET,
            row=row,
            column="acc_L1",
            optional_nonnumeric=True,
        )
        if spelling in values:
            raise XlsxFormatError(
                f"{path}: sheet {PREVALENCE_SHEET!r} row {row} duplicates "
                f"spelling {spelling!r}"
            )
        values[spelling] = (accuracy, nobs, rank, acc_l1)
    return values