"""Reads PDF pages that contain tables with drawn borders.

MarkItDown guesses tables from word positions and misses many, in which case the cells
come out column by column and rows can no longer be told apart. Where borders are drawn,
there is no need to guess.
"""

from __future__ import annotations

from collections import Counter
from io import BytesIO
from typing import TYPE_CHECKING, Any, Final

from doc2md.converters.base import render_table

if TYPE_CHECKING:
    from pdfplumber.page import Page
    from pdfplumber.table import Table

_MIN_ROWS: Final = 2
_MIN_COLUMNS: Final = 2
_MIN_FILLED: Final = 0.5
"""Grids emptier than this are more likely charts or drawings."""
_MAX_CHARS: Final = 100_000
"""Leave absurdly dense pages to MarkItDown, which enforces its own limits."""


def extract_page_with_tables(data: bytes) -> str | None:
    """Extract a single-page PDF, or return ``None`` if it has no usable ruled table."""
    import pdfplumber  # noqa: PLC0415 - slow import, only needed for PDFs

    try:
        with pdfplumber.open(BytesIO(data)) as pdf:
            page = pdf.pages[0]
            if not (page.lines or page.rects or page.curves) or len(page.chars) > _MAX_CHARS:
                return None
            tables = []
            for table in sorted(page.find_tables(), key=lambda t: t.bbox[1]):
                rows = _read(page, table)
                if rows is not None:
                    tables.append((table.bbox, rows))
            return _interleave(page, tables) if tables else None
    except Exception:  # this is an improvement over MarkItDown, never a reason to fail
        return None


def _read(page: Page, table: Table) -> list[list[str]] | None:
    """Return the cells, or ``None`` if this isn't a proper table or text would be lost."""
    rows = [[" ".join((cell or "").split()) for cell in row] for row in table.extract()]
    cells = [cell for row in rows for cell in row]
    if len(rows) < _MIN_ROWS or len(rows[0]) < _MIN_COLUMNS:
        return None
    if sum(map(bool, cells)) < _MIN_FILLED * len(cells):
        return None
    inside = page.filter(lambda obj: _is_inside(obj, table.bbox))
    if _characters("".join(cells)) != _characters("".join(c["text"] for c in inside.chars)):
        return None
    return rows


def _interleave(page: Page, tables: list[tuple[Any, list[list[str]]]]) -> str:
    """Put each table between the text above and below it."""
    boxes = [bbox for bbox, _ in tables]
    # Every character goes into exactly one band: before the first table, between two, ...
    outside = page.filter(lambda obj: not any(_is_inside(obj, bbox) for bbox in boxes))
    parts = []
    for index in range(len(tables) + 1):
        parts.append(_band(outside, boxes, index).extract_text().strip())
        if index < len(tables):
            parts.append(render_table(tables[index][1]))
    return "\n\n".join(filter(None, parts))


def _band(page: Page, boxes: list[Any], index: int) -> Page:
    """Keep only what lies below exactly ``index`` table tops."""

    def belongs(obj: dict[str, Any]) -> bool:
        return bool(sum(_middle(obj)[1] >= bbox[1] for bbox in boxes) == index)

    return page.filter(belongs)


def _middle(obj: dict[str, Any]) -> tuple[float, float]:
    return (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2


def _is_inside(obj: dict[str, Any], bbox: tuple[float, float, float, float]) -> bool:
    x, y = _middle(obj)
    return bbox[0] <= x < bbox[2] and bbox[1] <= y < bbox[3]


def _characters(text: str) -> Counter[str]:
    return Counter("".join(text.split()))
