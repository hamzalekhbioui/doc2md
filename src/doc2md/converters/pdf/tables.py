"""Conservative table recognition for the opt-in PDF renderer."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from html import escape
from typing import TYPE_CHECKING

from doc2md.converters.base import render_table
from doc2md.converters.pdf.layout import Line, plain, split_gaps
from doc2md.converters.pdf_tables import _characters, _is_inside

if TYPE_CHECKING:
    from pdfplumber.page import Page
    from pdfplumber.table import Table

type Box = tuple[float, float, float, float]
type Rows = list[list[str]]
_MIN_GRID = 2
_MIN_ALIGNED = 3
_ALIGNMENT = 5
_NUMBER = re.compile(r"[\s$€£¥(+\u2212-]*\d[\d.,\s]*(?:%|\)|[A-Z]{3})?")


def _numeric(values: list[str]) -> bool:
    filled = [v for v in values if v]
    return bool(filled) and all(_NUMBER.fullmatch(v) for v in filled)


@dataclass
class Grid:
    box: Box
    rows: Rows
    kind: str
    spans: dict[tuple[int, int], tuple[int, int]] = field(default_factory=dict)
    covered: set[tuple[int, int]] = field(default_factory=set)

    def render(self, *, html: bool, enhanced: bool) -> str:
        if html:
            return self._html()
        text = render_table(self.rows)
        if enhanced:
            cells = [
                "---:" if _numeric([row[i] for row in self.rows[1:]]) else "---"
                for i in range(len(self.rows[0]))
            ]
            lines = text.split("\n")
            lines[1] = "| " + " | ".join(cells) + " |"
            return "\n".join(lines)
        return text

    def _html(self) -> str:
        parts = ["<table>"]
        for r, row in enumerate(self.rows):
            tag = "th" if r == 0 else "td"
            parts.append("<tr>")
            for c, value in enumerate(row):
                if (r, c) in self.covered:
                    continue
                height, width = self.spans.get((r, c), (1, 1))
                attrs = f' rowspan="{height}"' if height > 1 else ""
                if width > 1:
                    attrs += f' colspan="{width}"'
                content = escape(value).replace("\n", "<br>")
                parts.append(f"<{tag}{attrs}>{content}</{tag}>")
            parts.append("</tr>")
        return "".join(parts) + "</table>"


def _spans(table: Table, grid: Grid) -> None:
    """Map the PDF cell rectangles onto row/column intervals, including merged cells."""
    xs = sorted({cell[0] for cell in table.cells} | {table.bbox[2]})
    ys = sorted({cell[1] for cell in table.cells} | {table.bbox[3]})
    x_index = {x: i for i, x in enumerate(xs)}
    y_index = {y: i for i, y in enumerate(ys)}
    for x, y, end_x, end_y in table.cells:
        r, c = y_index[y], x_index[x]
        bottom, right = y_index[end_y], x_index[end_x]
        if (bottom - r, right - c) == (1, 1):
            continue
        grid.spans[r, c] = (bottom - r, right - c)
        for i in range(r, bottom):
            for j in range(c, right):
                if (i, j) != (r, c):
                    if grid.rows[i][j]:
                        raise ValueError("Overlapping merged cells")
                    grid.covered.add((i, j))


def ruled(page: Page) -> list[Grid]:
    if not (page.lines or page.rects or page.curves):
        return []
    found = []
    for table in sorted(page.find_tables(), key=lambda t: t.bbox[1]):
        rows = [
            [(value or "").strip() for value in row]
            for row in table.extract(expand_ligatures=False)
        ]
        if len(rows) < _MIN_GRID or len(rows[0]) < _MIN_GRID:
            continue
        cells = [v for row in rows for v in row]
        if sum(map(bool, cells)) < _MIN_GRID:
            continue
        text = "".join(c["text"] for c in page.chars if _is_inside(c, table.bbox))
        if _characters("".join(cells)) != _characters(text):
            raise ValueError("Unaccounted text inside a table")
        grid = Grid(table.bbox, rows, "ruled")
        _spans(table, grid)
        found.append(grid)
    return found


def _aligned(first: list[Line], other: list[Line]) -> bool:
    return len(first) == len(other) and all(
        abs(a[0].left - b[0].left) <= _ALIGNMENT or abs(a[-1].right - b[-1].right) <= _ALIGNMENT
        for a, b in zip(first, other, strict=True)
    )


def _candidate(group: list[list[Line]]) -> Grid | None:
    rows = [[plain(cell) for cell in row] for row in group]
    # Require a labelled numeric column. Stable gutters alone also describe prose.
    if not any(
        any(ch.isalpha() for ch in title) and _numeric([row[i] for row in rows[1:]])
        for i, title in enumerate(rows[0])
    ):
        return None
    words = [word for row in group for cell in row for word in cell]
    box = (
        min(w.left for w in words),
        min(w.top for w in words),
        max(w.right for w in words),
        max(w.bottom for w in words),
    )
    return Grid(box, rows, "aligned")


def borderless(lines: list[Line]) -> Iterator[Grid]:
    """Find contiguous aligned runs and leave ambiguous prose unchanged."""
    split = [split_gaps(line) for line in lines]
    start = 0
    while start < len(lines):
        end = start + 1
        if len(split[start]) >= _MIN_GRID:
            while end < len(lines) and _aligned(split[start], split[end]):
                prev, current = lines[end - 1][0], lines[end][0]
                if current.top - prev.bottom > max(prev.size, current.size) * 2:
                    break
                end += 1
            if end - start >= _MIN_ALIGNED and (grid := _candidate(split[start:end])):
                yield grid
        start = end
