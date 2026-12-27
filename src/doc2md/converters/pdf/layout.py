"""Reconstruct PDF prose from positioned words, keeping table regions separate."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from statistics import median
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pdfplumber.page import Page

_LINE_TOLERANCE = 3
_MIN_COLUMN_LINES = 3
_COLUMN_OFFSET = 100
_MIN_GAP = 18
_HEADING_RATIO = 1.22
_SMALL_PRINT = 0.9
_BOTTOM = 0.75
_LIST = re.compile(r"^(?:[-*+•▪◦‣●■]|\d{1,3}[.)]|[a-z][.)])\s+")
_CONTENTS = re.compile(r"(?:\.{3,}|…{2,})\s*\d+\s*$")
_NOTE = re.compile(r"^(?:\d{1,3}[.)]?|[*†‡])\s+")
_JOIN = re.compile(r"\b([^\W\d_]{2,})[-\u00ad]\n([^\W\d_]+)")
_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"})


def repair(text: str) -> str:
    """Only join alphabetic fragments with a lowercase continuation across one line."""
    return _JOIN.sub(lambda m: m[1] + m[2] if m[2][0].islower() else m[0], text)


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    left: float
    right: float
    top: float
    bottom: float
    size: float


type Line = list[Word]


def lines_of(page: Page) -> list[Line]:
    words = [
        Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"], w["size"])
        for w in page.extract_words(extra_attrs=["size"], expand_ligatures=False)
    ]
    lines: list[Line] = []
    for word in sorted(words, key=lambda w: w.bottom):
        if not lines or word.bottom - lines[-1][0].bottom > _LINE_TOLERANCE:
            lines.append([])
        lines[-1].append(word)
    for line in lines:
        line.sort(key=lambda w: w.left)
    return lines


def split_gaps(line: Line) -> list[Line]:
    cells = [line[:1]]
    for left, right in pairwise(line):
        if right.left - left.right >= max(_MIN_GAP, left.size * 1.6):
            cells.append([])
        cells[-1].append(right)
    return cells


def plain(line: Line) -> str:
    parts = [line[0].text]
    for left, right in pairwise(line):
        if right.left - left.right > 1:
            parts.append(" ")
        parts.append(right.text)
    return "".join(parts)


def _gutter(lines: list[Line]) -> float | None:
    """Look for a repeated gap, or separate margins on staggered baselines."""
    boundaries = Counter(
        round(group[0].left / 5) * 5 for line in lines for group in split_gaps(line)[1:]
    )
    if boundaries and max(boundaries.values()) >= _MIN_COLUMN_LINES:
        return boundaries.most_common(1)[0][0] - _MIN_GAP / 2
    margins = Counter(round(line[0].left / 5) * 5 for line in lines)
    if len(margins) < 2:  # noqa: PLR2004 - one margin per column
        return None
    (left, _), (right, count) = margins.most_common(2)
    if count < _MIN_COLUMN_LINES or abs(right - left) < _COLUMN_OFFSET:
        return None
    edge = max(left, right) - _MIN_GAP / 2
    # Distinct text sections with different indents should stay in sequence.
    sides = [line[0].left >= edge for line in lines]
    return edge if sum(a != b for a, b in pairwise(sides)) >= _MIN_COLUMN_LINES else None


def _columns(lines: list[Line]) -> list[list[Line]]:
    """Read the left column first, stopping at full-width lines."""
    edge = _gutter(lines)
    if edge is None:
        return [lines]
    sections: list[list[Line]] = []
    left: list[Line] = []
    right: list[Line] = []
    for line in lines:
        if any(group[0].left < edge < group[-1].right for group in split_gaps(line)):
            sections.extend((left, right, [line]))
            left, right = [], []
            continue
        for column, words in (
            (left, [w for w in line if w.left < edge]),
            (right, [w for w in line if w.left >= edge]),
        ):
            if words:
                column.append(words)
    sections.extend((left, right))
    return [section for section in sections if section]


@dataclass(frozen=True)
class Typography:
    body: float
    headings: dict[int, int]
    height: float

    @classmethod
    def from_lines(cls, lines: list[Line], height: float) -> Typography:
        sizes = [round(median(w.size for w in line)) for line in lines]
        body = median(sizes) if sizes else 11
        large = sorted({s for s in sizes if s >= body * _HEADING_RATIO}, reverse=True)
        return cls(body, {s: min(i, 6) for i, s in enumerate(large, 1)}, height)


def _prefix(line: Line, style: Typography, indents: list[float]) -> str | None:
    text = plain(line)
    size = round(median(w.size for w in line))
    if _CONTENTS.search(text):
        return ""
    if (
        line[0].top >= style.height * _BOTTOM
        and size < style.body * _SMALL_PRINT
        and _NOTE.match(text)
    ):
        return "> "
    if size in style.headings:
        return "#" * style.headings[size] + " "
    if _LIST.match(text):
        x = line[0].left
        while indents and indents[-1] > x + _LINE_TOLERANCE:
            indents.pop()
        if not indents or x > indents[-1] + _LINE_TOLERANCE:
            indents.append(x)
        return "  " * (len(indents) - 1)
    return None


def _paragraphs(lines: list[Line], style: Typography, hyphens: bool) -> str:
    blocks: list[str] = []
    indents: list[float] = []
    previous: Line | None = None
    for line in lines:
        text = plain(line)
        prefix = _prefix(line, style, indents)
        if prefix is not None:
            blocks.append(prefix + text)
            previous = None
            continue
        indents.clear()
        if previous and _continues(previous, line):
            sep = " " if not blocks[-1].endswith(("-", "\u00ad")) else "\n"
            blocks[-1] += sep + text
        else:
            blocks.append(text)
        previous = line
    return "\n\n".join(repair(block) if hyphens else block for block in blocks)


def _continues(previous: Line, line: Line) -> bool:
    first, second = previous[0], line[0]
    return (
        abs(first.size - second.size) < 1
        and abs(first.left - second.left) <= first.size
        and 0 < second.bottom - first.bottom <= 1.65 * first.size
        and not previous[-1].text.endswith((".", "!", "?", ":"))
    )


def prose(lines: list[Line], style: Typography, *, enhanced: bool, hyphens: bool) -> str:
    if not enhanced:
        text = "\n".join(plain(line) for line in lines)
        return repair(text) if hyphens else text
    text = "\n\n".join(_paragraphs(column, style, hyphens) for column in _columns(lines))
    return unicodedata.normalize("NFC", text.translate(_LIGATURES))
