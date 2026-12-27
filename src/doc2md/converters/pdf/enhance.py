"""Optional geometry pass. Keep the engine's page on any ambiguous extraction."""

from __future__ import annotations

import unicodedata
from collections import Counter
from copy import copy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from doc2md.converters.pdf import PdfOptions
from doc2md.converters.pdf.layout import Line, Typography, lines_of, plain, prose, repair
from doc2md.converters.pdf.tables import Grid, Rows, borderless, ruled
from doc2md.converters.pdf_tables import _characters, _is_inside

if TYPE_CHECKING:
    from pdfplumber.page import Page

    from doc2md.converters.base import ConverterOutput

_MAX_CHARS = 100_000
_EDGE = 0.25
_MARGIN_TOLERANCE = 5
type Part = str | Grid


@dataclass
class Sheet:
    number: int
    height: float
    parts: list[Part]
    status: str
    use_layout: bool = False

    def render(self, options: PdfOptions) -> str:
        return "\n\n".join(
            part
            if isinstance(part, str)
            else part.render(html=options.tables == "html", enhanced=options.tables != "standard")
            for part in self.parts
        )


def _upright(page: Page) -> Page:
    """Undo display rotation only if it turned horizontal text sideways or upside down."""
    if not page.rotation or not page.chars:
        return page
    if sum(c["matrix"][0] > 0 for c in page.chars) * 2 > len(page.chars):
        return page
    from pdfplumber.page import Page as PlumberPage  # noqa: PLC0415

    original = copy(page.page_obj)
    original.rotate = 0
    original.attrs = {**original.attrs, "Rotate": 0}
    return PlumberPage(page.pdf, original, page.page_number)


def _letters(text: str) -> Counter[str]:
    return Counter(c for c in unicodedata.normalize("NFKC", text) if c.isalnum())


def _check_content(page: Page, native: str, grids: list[Grid], lines: list[Line]) -> None:
    """Account for each glyph once before adding markup or rejoining words."""
    source = "".join(c["text"] for c in page.chars)
    cells = "".join(cell for grid in grids for row in grid.rows for cell in row)
    body = "".join(plain(line) for line in lines)
    if _characters(source) != _characters(cells + body) or _letters(native) - _letters(source):
        raise ValueError("Text coverage mismatch")


def _parts(
    lines: list[Line], grids: list[Grid], style: Typography, options: PdfOptions
) -> list[Part]:
    parts: list[Part] = []
    position = 0
    for grid in grids:
        start = position
        while position < len(lines) and lines[position][0].bottom <= grid.box[1]:
            position += 1
        if start < position:
            parts.append(
                prose(
                    lines[start:position],
                    style,
                    enhanced=options.layout == "enhanced",
                    hyphens=options.repair_hyphenation,
                )
            )
        parts.append(grid)
    if position < len(lines):
        parts.append(
            prose(
                lines[position:],
                style,
                enhanced=options.layout == "enhanced",
                hyphens=options.repair_hyphenation,
            )
        )
    return parts


def _outside(page: Page, grids: list[Grid]) -> list[Line]:
    if not grids:
        return lines_of(page)
    return lines_of(page.filter(lambda obj: not any(_is_inside(obj, g.box) for g in grids)))


def _extract(page: Page, native: str, options: PdfOptions) -> Sheet:
    if len(page.chars) > _MAX_CHARS:
        raise ValueError("Page too dense")
    original = page
    page = _upright(page)
    grids = ruled(page)
    lines = _outside(page, grids)
    if options.tables != "standard" or options.export_tables is not None:
        extra = list(borderless(lines))
        if extra:
            grids = sorted(grids + extra, key=lambda g: g.box[1])
            lines = _outside(page, grids)
    _check_content(page, native, grids, lines)
    style = Typography.from_lines(lines, float(page.height))
    parts = _parts(lines, grids, style, options)
    status = "empty text layer" if not parts else "positioned text"
    if page is not original:
        status += f"; corrected {original.rotation} degree rotation"
    for grid in grids:
        status += (
            "; ruled table (high confidence)"
            if grid.kind == "ruled"
            else "; borderless table (inferred from alignment and numeric values)"
        )
        if grid.spans:
            status += f"; {len(grid.spans)} merged cell(s)"
    render_layout = options.layout == "enhanced" or (bool(grids) and options.tables != "standard")
    return Sheet(page.page_number, float(page.height), parts, status, render_layout)


def _read(path: Path, sheets: list[Sheet], options: PdfOptions, warnings: list[str]) -> None:
    import pdfplumber  # noqa: PLC0415

    numbers = [sheet.number for sheet in sheets]
    try:
        with pdfplumber.open(path, pages=numbers if options.pages else None) as pdf:
            by_number = {page.page_number: page for page in pdf.pages}
            for i, sheet in enumerate(sheets):
                try:
                    page = by_number[sheet.number]
                    parsed = _extract(page, sheet.render(options), options)
                except Exception as exc:
                    sheet.status += "; fallback"
                    warnings.append(
                        f"Page {sheet.number}: kept engine output because layout "
                        f"analysis failed ({type(exc).__name__})."
                    )
                    continue
                finally:
                    if sheet.number in by_number:
                        by_number[sheet.number].close()
                sheets[i] = parsed
    except Exception as exc:
        warnings.append(f"PDF layout analysis unavailable ({type(exc).__name__}).")


def _continues(previous: Sheet, grid: Grid, current: Sheet) -> bool:
    if not current.parts or not isinstance(current.parts[0], Grid):
        return False
    other = current.parts[0]
    return (
        current.number == previous.number + 1
        and grid.rows[0] == other.rows[0]
        and any(grid.rows[0])
        and grid.kind == other.kind
        and grid.box[3] >= previous.height * (1 - _EDGE)
        and other.box[1] <= current.height * _EDGE
        and abs(grid.box[0] - other.box[0]) <= _MARGIN_TOLERANCE
        and abs(grid.box[2] - other.box[2]) <= _MARGIN_TOLERANCE
        and not grid.spans
        and not other.spans
    )


def _join_tables(sheets: list[Sheet], options: PdfOptions) -> list[Rows]:
    """Collect CSV rows. Keep independent headers on marked pages for valid Markdown."""
    exports: list[Rows] = []
    previous: Sheet | None = None
    tail: Grid | None = None
    head: Grid | None = None
    for sheet in sheets:
        parts: list[Part] = []
        for i, part in enumerate(sheet.parts):
            if isinstance(part, Grid):
                if i == 0 and previous and tail and head and _continues(previous, tail, sheet):
                    sheet.status += f"; table continued from page {previous.number}"
                    exports[-1].extend(part.rows[1:])
                    if not options.page_markers:
                        head.rows.extend(part.rows[1:])
                        continue
                else:
                    head = part
                    exports.append(part.rows.copy())
            parts.append(part)
        previous = sheet
        last = sheet.parts[-1] if sheet.parts else None
        tail = last if isinstance(last, Grid) else None
        sheet.parts = parts
    return exports


def enhance(
    path: Path, result: ConverterOutput, options: PdfOptions
) -> tuple[ConverterOutput, list[Rows]]:
    pages = result.pages or ()
    numbers = result.page_numbers or range(1, len(pages) + 1)
    native_pages = tuple(repair(text) for text in pages) if options.repair_hyphenation else pages
    sheets = [
        Sheet(n, 0, [text], "engine text" if text else "empty text layer")
        for n, text in zip(numbers, native_pages, strict=True)
    ]
    warnings = list(result.warnings)
    if options.needs_geometry:
        _read(path, sheets, options, warnings)
    exports = (
        _join_tables(sheets, options)
        if options.tables != "standard" or options.export_tables
        else []
    )
    if options.export_tables and not exports:
        warnings.append("No tables were available for CSV export.")
    metadata = result.metadata.copy()
    if options.diagnostics:
        for sheet in sheets:
            metadata[f"pdf.page.{sheet.number}"] = sheet.status
    # Export and inspection alone must never reformat the Markdown. With just
    # --tables, leave pages without grids to the selected backend as well.
    output = tuple(
        sheet.render(options) if sheet.use_layout else native
        for sheet, native in zip(sheets, native_pages, strict=True)
    )
    return replace(result, pages=output, warnings=tuple(warnings), metadata=metadata), exports
