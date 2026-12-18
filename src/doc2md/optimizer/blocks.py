"""Splits Markdown into blocks, so passes can tell prose from content they must not touch.

This is deliberately not a full Markdown parser. It only has to recognise protected
regions, and when in doubt it treats text as protected.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Final


class Kind(Enum):
    """What a block contains. Passes only edit the kinds they name."""

    TEXT = auto()
    """Paragraphs, headings and lists: consecutive non-blank lines."""
    BLANK = auto()
    RULE = auto()
    """A horizontal rule (``---``)."""
    TABLE = auto()
    PROTECTED = auto()
    """Code, math, raw HTML, comments and front matter: never modified."""


@dataclass(frozen=True, slots=True)
class Block:
    """A run of lines of one kind."""

    kind: Kind
    lines: tuple[str, ...]


# A fence may sit inside a list item or a quote, hence the loose prefix.
_FENCE: Final = re.compile(r"^[ \t>]*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?(`{3,}(?!.*`)|~{3,})")
_RULE: Final = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_INDENTED: Final = re.compile(r"^(?: {4}| {0,3}\t)[ \t]*\S")
_TABLE_DELIMITER: Final = re.compile(  # | --- | :-: |
    r"^ {0,3}\|?[ \t]*:?-+:?(?:[ \t]*\|[ \t]*:?-+:?)*(?:[ \t]*\|)?$"
)
_RAW_HTML: Final = re.compile(r"<(pre|script|style|textarea)\b", re.IGNORECASE)
_FRONT_MATTER_KEY: Final = re.compile(r"^[\w-]+[ \t]*:")


def is_table_delimiter(line: str) -> bool:
    """Whether ``line`` is the ``| --- | --- |`` row under a table header."""
    return "|" in line and _TABLE_DELIMITER.match(line.rstrip()) is not None


def parse(text: str) -> list[Block]:
    """Split ``text`` into blocks. ``render(parse(text)) == text`` always holds."""
    if not text:
        return []
    lines = text.split("\n")
    blocks: list[Block] = []
    position = _front_matter_end(lines)
    if position:
        blocks.append(Block(Kind.PROTECTED, tuple(lines[:position])))
    while position < len(lines):
        previous = blocks[-1].kind if blocks else Kind.BLANK
        kind, end = _next_block(lines, position, previous)
        blocks.append(Block(kind, tuple(lines[position:end])))
        position = end
    return blocks


def render(blocks: Iterable[Block]) -> str:
    """Turn blocks back into text."""
    return "\n".join(line for block in blocks for line in block.lines)


def _next_block(lines: list[str], start: int, previous: Kind) -> tuple[Kind, int]:
    line = lines[start]
    if not line.strip():
        return Kind.BLANK, _run_end(lines, start, lambda i: not lines[i].strip())
    protected_end = _protected_end(lines, start)
    if protected_end is not None:
        return Kind.PROTECTED, protected_end
    if _is_rule(line, below_text=previous is Kind.TEXT):
        return Kind.RULE, start + 1
    if _starts_table(lines, start):
        end = start + 2
        while end < len(lines) and "|" in lines[end]:
            end += 1
        return Kind.TABLE, end
    return Kind.TEXT, _run_end(lines, start, lambda i: _continues_text(lines, i))


def _is_rule(line: str, *, below_text: bool) -> bool:
    # Directly below text, "---" underlines a heading instead of drawing a rule.
    return _RULE.match(line) is not None and not (below_text and not line.strip().strip("-"))


def _run_end(lines: list[str], start: int, belongs: Callable[[int], bool]) -> int:
    end = start + 1
    while end < len(lines) and belongs(end):
        end += 1
    return end


def _continues_text(lines: list[str], index: int) -> bool:
    return (
        bool(lines[index].strip())
        and not _is_rule(lines[index], below_text=True)
        and _protected_end(lines, index) is None
        and not _starts_table(lines, index)
    )


def _starts_table(lines: list[str], index: int) -> bool:
    return "|" in lines[index] and index + 1 < len(lines) and is_table_delimiter(lines[index + 1])


def _protected_end(lines: list[str], start: int) -> int | None:
    """Return where the protected region starting at ``start`` ends, or ``None``.

    A region that is never closed extends to the end of the text.
    """
    line = lines[start]
    if _INDENTED.match(line) and not _FENCE.match(line):
        return _indented_end(lines, start)
    region = _opened_region(line)
    if region is None:
        return None
    closing, closes_on_same_line = region
    return start + 1 if closes_on_same_line else _end_after(lines, start + 1, closing)


def _opened_region(line: str) -> tuple[re.Pattern[str], bool] | None:
    """If ``line`` opens a region, return what closes it and whether it already has."""
    if fence := _FENCE.match(line):
        marker = fence.group(1)
        return re.compile(rf"^[ \t>]*{re.escape(marker[0])}{{{len(marker)},}}[ \t]*$"), False
    if line.count("$$") % 2:
        return re.compile(r"\$\$"), False
    comment = line.rfind("<!--")
    if comment >= 0 and ("-->" not in line[comment:] or line.lstrip().startswith("<!--")):
        return re.compile(r"-->"), "-->" in line[comment:]
    if tag := _RAW_HTML.search(line):
        closing = re.compile(rf"</{tag.group(1)}\s*>", re.IGNORECASE)
        return closing, closing.search(line, tag.end()) is not None
    return None


def _end_after(lines: list[str], start: int, closing: re.Pattern[str]) -> int:
    for index in range(start, len(lines)):
        if closing.search(lines[index]):
            return index + 1
    # Never closed: blank lines at the very end are padding, not content.
    end = len(lines)
    while end > start and not lines[end - 1].strip():
        end -= 1
    return end


def _indented_end(lines: list[str], start: int) -> int:
    """Indented code runs on across blank lines as long as the indentation resumes."""
    end = start + 1
    for index in range(start + 1, len(lines)):
        if _INDENTED.match(lines[index]):
            end = index + 1
        elif lines[index].strip():
            break
    return end


def _front_matter_end(lines: list[str]) -> int:
    """Return the line count of YAML front matter at the top of the file, or 0."""
    if lines[0].rstrip() != "---" or len(lines) < 3 or not _FRONT_MATTER_KEY.match(lines[1]):  # noqa: PLR2004
        return 0
    for index in range(2, len(lines)):
        if lines[index].rstrip() in {"---", "..."}:
            return index + 1
    return 0
