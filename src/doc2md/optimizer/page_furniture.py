"""Removes running headers, footers and page numbers repeated across pages.

This is the only pass that deletes words, so it is strict about what qualifies:

* A line must sit at the very top or bottom of the page, with only other repeated lines
  between it and the edge.
* It must be identical on most pages, or differ only in a page number that really counts
  along with the pages. "Section 1", "Section 2" are headings, not page numbers.
* The first occurrence stays, so the information itself is never lost. Only bare page
  numbers that agree with the ``<!-- page N -->`` markers disappear completely.
* Labels ("Name:") and list items never qualify, because they are usually content.
* If more lines repeat than a header would have, the pages are probably a form or
  template, and nothing is removed from that edge.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Final

from doc2md.models import OptimizationRule
from doc2md.optimizer.blocks import Block, Kind
from doc2md.optimizer.edits import Document, Edit, Page

MAX_EDGE_LINES: Final = 3
"""A header or footer has at most this many lines."""
MAX_LINE_LENGTH: Final = 300
"""Longer lines are paragraphs. Also keeps the patterns below fast on hostile input."""
MIN_PAGES: Final = 3
"""Fewer pages than this are not enough evidence of repetition."""
MIN_PAGE_SHARE: Final = 0.6
"""Share of pages a line must appear on. Below 1 because title pages often differ."""

_OF: Final = r"\s*(?:/|of|sur|de|von|di|van)\s*\d{1,5}"
# An explicit "Page 3 of 9" may sit anywhere in a line; a bare number must be set apart.
_PAGE_PHRASE: Final = re.compile(
    rf"\b(?:page|página|pagina|seite|p\.|pg\.?)\s*(?P<n>\d{{1,5}})(?:{_OF})?(?!\w)", re.IGNORECASE
)
_EDGE_NUMBER: Final = re.compile(
    rf"^(?P<n>\d{{1,5}})(?:{_OF})?(?=\s*[|•·–—]|\s{{3,}})"  # "3 | Annual report"
    rf"|(?:(?<=[|•·–—])\s*|\s{{3,}})(?P<m>\d{{1,5}})(?:{_OF})?$",  # "Annual report | 3"
    re.IGNORECASE,
)
_BARE_NUMBER: Final = re.compile(
    rf"^[-–—\[(|\s]*(?P<n>\d{{1,5}})(?:{_OF})?[-–—\])|\s]*$", re.IGNORECASE
)

_UNDERLINE: Final = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_LIST_ITEM: Final = re.compile(r"^(?:[-*+•▪◦‣⁃●■]|\d{1,9}[.)]) ")


@dataclass(frozen=True, slots=True)
class _Key:
    """What makes two lines on different pages "the same" line."""

    text: str
    offset: int | None = None
    """Printed page number minus actual position, when the line has a page number."""

    @property
    def is_bare_page_number(self) -> bool:
        return self.offset is not None and not re.search(r"\w", self.text)


@dataclass(frozen=True, slots=True)
class _Line:
    block: int
    index: int
    text: str
    key: _Key | None
    """``None`` for lines that may never be removed."""


def remove_page_furniture(document: Document) -> tuple[Document, list[Edit]]:
    """Remove repeated lines from the top and bottom of pages."""
    pages = [list(_lines(page, position)) for position, page in enumerate(document, start=1)]
    doomed: list[dict[tuple[int, int], _Line]] = [{} for _ in pages]
    for edge in (pages, [lines[::-1] for lines in pages]):
        for found, lines in zip(doomed, _repeated_edge_lines(edge, document), strict=True):
            found.update({(line.block, line.index): line for line in lines})

    edits = [
        Edit(OptimizationRule.PAGE_FURNITURE, page.number, removed=found[position].text)
        for page, found in zip(document, doomed, strict=True)
        for position in sorted(found)
    ]
    cleaned = tuple(
        _without(page, found) if found else page
        for page, found in zip(document, doomed, strict=True)
    )
    return cleaned, edits


def _lines(page: Page, position: int) -> Iterator[_Line]:
    for b, block in enumerate(page.blocks):
        if block.kind is Kind.BLANK:
            continue
        for i, text in enumerate(block.lines):
            key = _key(text, page.source_position or position) if block.kind is Kind.TEXT else None
            yield _Line(b, i, text, key)


def _key(line: str, position: int) -> _Key | None:
    if len(line) > MAX_LINE_LENGTH:
        return None
    text = " ".join(line.split())
    # A label such as "Name:" belongs to the value that follows it.
    if text.endswith(":") or not re.search(r"\w", text):
        return None
    for pattern in (_BARE_NUMBER, _PAGE_PHRASE, _EDGE_NUMBER):
        # Matched on the raw line, because wide gaps set page numbers apart.
        if match := pattern.search(line.strip()):
            number = next(value for value in match.groupdict().values() if value)
            rest = line.strip()[: match.start()] + " " + line.strip()[match.end() :]
            return _Key(" ".join(rest.split()), int(number) - position)
    return None if _LIST_ITEM.match(text) else _Key(text)


def _repeated_edge_lines(pages: list[list[_Line]], document: Document) -> Iterator[list[_Line]]:
    """For each page, yield the lines to remove from the edge its list starts at."""
    filled = sum(bool(lines) for lines in pages)
    needed = max(MIN_PAGES, math.ceil(filled * MIN_PAGE_SHARE))
    window = MAX_EDGE_LINES + 1
    counts = Counter(
        key for lines in pages for key in {line.key for line in lines[:window]} if key is not None
    )
    repeated = {key for key, count in counts.items() if count >= needed}

    runs: list[list[_Line]] = []
    for lines in pages:
        run: list[_Line] = []
        for line in lines[:window]:
            if line.key not in repeated:
                break
            run.append(line)
        runs.append(run)
    if any(len(run) > MAX_EDGE_LINES for run in runs):
        runs = [[] for _ in runs]

    seen: set[_Key] = set()
    for page, run in zip(document, runs, strict=True):
        removable: list[_Line] = []
        for line in run:
            key = line.key
            if key is None:
                continue
            redundant = key.is_bare_page_number and key.offset == 0 and page.number is not None
            if redundant or key in seen:
                removable.append(line)
            seen.add(key)
        yield removable


def _without(page: Page, found: dict[tuple[int, int], _Line]) -> Page:
    blocks: list[Block] = []
    for b, block in enumerate(page.blocks):
        lines = tuple(line for i, line in enumerate(block.lines) if (b, i) not in found)
        # "Title" over "---" is a heading: without its text, the underline has to go too.
        if len(lines) < len(block.lines) and lines and _UNDERLINE.match(lines[0]):
            lines = lines[1:]
        if lines:
            blocks.append(replace(block, lines=lines))
    return replace(page, blocks=tuple(blocks))
