"""Excel workbooks via openpyxl.

MarkItDown reads sheets through pandas, which turns empty cells into ``NaN`` and whole
numbers into floats. Reading cells directly keeps them as the author entered them.
"""

from __future__ import annotations

import datetime as dt
import warnings
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Final
from xml.etree.ElementTree import ParseError

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.utils.exceptions import InvalidFileException

from doc2md.converters.base import ConverterOutput, render_table
from doc2md.exceptions import ConversionError, CorruptDocumentError
from doc2md.models import ConvertOptions, DocumentFormat

if TYPE_CHECKING:
    from openpyxl.workbook.workbook import Workbook
    from openpyxl.worksheet.worksheet import Worksheet

_FORMULA: Final = "f"


class XlsxConverter:
    """Renders every worksheet as a ``##`` section containing one table."""

    name = "openpyxl"
    formats = frozenset({DocumentFormat.XLSX})

    def is_available(self) -> bool:
        return True

    def convert(
        self, path: Path, doc_format: DocumentFormat, options: ConvertOptions
    ) -> ConverterOutput:
        formulas = _load(path, cached_values=False)
        has_formulas = any(
            cell.data_type == _FORMULA for sheet in formulas.worksheets for cell in _cells(sheet)
        )
        # Cached results need a second parse, so only do it when there are formulas.
        values = _load(path, cached_values=True) if has_formulas else formulas

        sections: list[str] = []
        notes: list[str] = []
        uncached = comments = 0
        for sheet, value_sheet in zip(formulas.worksheets, values.worksheets, strict=True):
            table, sheet_uncached = _render_sheet(sheet, value_sheet)
            uncached += sheet_uncached
            comments += sum(1 for cell in _cells(sheet) if cell.comment)
            sections.append(f"## {sheet.title}\n\n{table}".rstrip())
            if sheet.sheet_state != "visible":
                notes.append(f"Sheet '{sheet.title}' is hidden in Excel but was included.")
        if uncached:
            notes.append(f"{uncached} formula(s) had no stored result; the formula is shown.")
        if comments:
            notes.append(f"{comments} cell comment(s) were not converted.")
        notes.extend(_lost_drawings(path))
        return ConverterOutput(
            text="\n\n".join(sections),
            title=formulas.properties.title or None,
            warnings=tuple(notes),
        )


def _load(path: Path, *, cached_values: bool) -> Workbook:
    try:
        with warnings.catch_warnings():
            # openpyxl warns about styling features it skips; they don't affect content.
            warnings.simplefilter("ignore")
            return openpyxl.load_workbook(path, data_only=cached_values)
    except (zipfile.BadZipFile, InvalidFileException, ParseError, KeyError) as exc:
        raise CorruptDocumentError("The workbook is damaged and cannot be read.") from exc
    except Exception as exc:
        raise ConversionError(f"Could not read the workbook: {exc}") from exc


def _cells(sheet: Worksheet) -> list[Cell]:
    # iter_rows() walks the whole bounding box, so one stray cell in the last row and
    # column would mean 17 billion steps. The sparse store holds only cells that exist.
    return [
        cell
        for _, cell in sorted(sheet._cells.items(), key=lambda item: item[0])
        if isinstance(cell, Cell) and cell.value is not None
    ]


def _render_sheet(sheet: Worksheet, value_sheet: Worksheet) -> tuple[str, int]:
    """Return the sheet as a table and how many formulas lacked a stored result."""
    uncached = 0
    grid: dict[int, dict[int, str]] = {}
    for cell in _cells(sheet):
        if cell.data_type == _FORMULA:
            value = value_sheet.cell(cell.row, cell.column).value
            if value is None:
                uncached += 1
                # Array formulas are objects that carry their source in ``text``.
                value = getattr(cell.value, "text", None) or cell.value
        else:
            value = cell.value
        text = _format_value(value)
        target = cell.hyperlink.target if cell.hyperlink else None
        if target and target != text:
            text = f"[{text}]({target})"
        grid.setdefault(cell.row, {})[cell.column] = text

    columns = sorted({column for row in grid.values() for column in row})
    rows: list[list[str]] = []
    previous: int | None = None
    for number in sorted(grid):
        # Blank rows often separate tables: keep one per gap, not hundreds.
        if previous is not None and number > previous + 1:
            rows.append([])
        rows.append([grid[number].get(column, "") for column in columns])
        previous = number
    return render_table(rows), uncached


def _format_value(value: object) -> str:
    match value:
        case bool():
            return "TRUE" if value else "FALSE"
        case float():
            # Excel stores 15 significant digits; more would expose binary rounding noise.
            return f"{value:.15g}"
        case dt.datetime():
            is_date_only = value.time() == dt.time()
            return value.date().isoformat() if is_date_only else value.isoformat(sep=" ")
        case _:
            return str(value)


def _lost_drawings(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
    kinds = {"chart": "xl/charts/chart", "image": "xl/media/"}
    return [
        f"{count} {kind}(s) were not converted."
        for kind, prefix in kinds.items()
        if (count := sum(name.startswith(prefix) for name in names))
    ]
