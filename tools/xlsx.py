# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the cells of an .xlsx workbook with the standard library only.

The collectors of this folder read ARERA's workbooks with this module, not
with a spreadsheet library: the workflows install nothing for it, and the
tests build their workbooks by hand. Only what those workbooks use is read:
shared and inline strings and plain values, as text. Formulas count by the
value Excel saved with them; styles, dates and merged cells are ignored.
"""

import io
import re
import xml.etree.ElementTree as ET
import zipfile

_SPREADSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_RELATIONSHIP = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"

# A row: column letters ("B", "AA") -> text of the cell, in column order.
# Cells with no value are left out.
type Row = dict[str, str]


class WorkbookError(ValueError):
    """The bytes are not a workbook this module can read."""


def column_letters(number: int) -> str:
    """Return the letters of a column: 1 -> "A", 27 -> "AA"."""
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def column_number(letters: str) -> int:
    """Return the number of a column: "A" -> 1, "AA" -> 27."""
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - ord("A") + 1
    return number


def _text(node: ET.Element) -> str:
    return "".join(item.text or "" for item in node.iter(f"{_SPREADSHEET}t"))


def _rows(data: bytes, shared: list[str]) -> list[Row]:
    rows: list[Row] = []
    for row in ET.fromstring(data).iter(f"{_SPREADSHEET}row"):
        cells: Row = {}
        column = 0
        for cell in row.iter(f"{_SPREADSHEET}c"):
            # The reference is optional: without one, a cell follows the last.
            match = re.match(r"([A-Z]+)\d*$", cell.get("r") or "")
            column = column_number(match.group(1)) if match else column + 1
            value = cell.find(f"{_SPREADSHEET}v")
            if value is not None and value.text is not None:
                text = shared[int(value.text)] if cell.get("t") == "s" else value.text
            else:
                inline = cell.find(f"{_SPREADSHEET}is")
                if inline is None:
                    continue
                text = _text(inline)
            cells[column_letters(column)] = text
        rows.append(cells)
    return rows


def sheets(workbook: bytes) -> list[tuple[str, list[Row]]]:
    """Return each sheet's name and its rows, in the order of the workbook."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(workbook))
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = [_text(item) for item in root.iter(f"{_SPREADSHEET}si")]
        relations = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {
            item.get("Id"): item.get("Target")
            for item in relations.iter(f"{_PACKAGE}Relationship")
        }
        found: list[tuple[str, list[Row]]] = []
        root = ET.fromstring(archive.read("xl/workbook.xml"))
        for sheet in root.iter(f"{_SPREADSHEET}sheet"):
            target = str(targets[sheet.get(f"{_RELATIONSHIP}id")]).lstrip("/")
            path = target if target.startswith("xl/") else f"xl/{target}"
            found.append((str(sheet.get("name")), _rows(archive.read(path), shared)))
    except (zipfile.BadZipFile, KeyError, ValueError, IndexError, ET.ParseError) as err:
        raise WorkbookError(f"unreadable workbook: {err}") from err
    return found
