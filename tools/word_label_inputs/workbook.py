"""Minimal streaming XLSX reader for the pinned OSF workbooks (stdlib only)."""

from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DOC_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CELL = re.compile(r"([A-Z]+)[0-9]+$")


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    values: list[str] = []
    with archive.open("xl/sharedStrings.xml") as stream:
        for _event, element in ET.iterparse(stream, events=("end",)):
            if element.tag == MAIN + "si":
                values.append("".join(node.text or "" for node in element.iter(MAIN + "t")))
                element.clear()
    return values


def _sheet_path(archive: zipfile.ZipFile, sheet_name: str) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    sheet = next(
        (node for node in workbook.iter(MAIN + "sheet")
         if node.attrib.get("name") == sheet_name),
        None,
    )
    if sheet is None:
        raise ValueError(f"workbook has no sheet named {sheet_name!r}")
    relation_id = sheet.attrib.get(DOC_REL + "id")
    if not relation_id:
        raise ValueError(f"sheet {sheet_name!r} has no relationship id")
    relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    relation = next(
        (node for node in relationships.iter(PKG_REL + "Relationship")
         if node.attrib.get("Id") == relation_id),
        None,
    )
    if relation is None:
        raise ValueError(f"missing workbook relationship {relation_id!r}")
    target = relation.attrib.get("Target", "")
    if target.startswith("/"):
        path = target.lstrip("/")
    else:
        path = posixpath.normpath(posixpath.join("xl", target))
    if path not in archive.namelist():
        raise ValueError(f"missing worksheet {path!r}")
    return path


def rows(path: Path, sheet_name: str = "Words"):
    """Yield ``(row_number, {column_letters: value})`` from one worksheet."""
    with zipfile.ZipFile(path) as archive:
        shared = _shared_strings(archive)
        worksheet = _sheet_path(archive, sheet_name)
        with archive.open(worksheet) as stream:
            for _event, row in ET.iterparse(stream, events=("end",)):
                if row.tag != MAIN + "row":
                    continue
                values: dict[str, object] = {}
                for cell in row.findall(MAIN + "c"):
                    match = CELL.fullmatch(cell.attrib.get("r", ""))
                    if not match:
                        continue
                    column = match.group(1)
                    kind = cell.attrib.get("t")
                    raw = cell.find(MAIN + "v")
                    if kind == "inlineStr":
                        value = "".join(
                            node.text or "" for node in cell.iter(MAIN + "t")
                        )
                    elif raw is None or raw.text is None:
                        value = None
                    elif kind == "s":
                        try:
                            value = shared[int(raw.text)]
                        except (ValueError, IndexError) as error:
                            raise ValueError(f"invalid shared string index {raw.text!r}") from error
                    elif kind == "b":
                        value = raw.text == "1"
                    else:
                        value = raw.text
                    values[column] = value
                yield int(row.attrib.get("r", "0") or 0), values
                row.clear()