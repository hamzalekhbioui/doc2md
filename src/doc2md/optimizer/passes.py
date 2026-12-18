"""Optimization passes. Each is a pure function returning a new document and its edits."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from typing import Final

from doc2md.markdown import IMAGE_PLACEHOLDER
from doc2md.models import OptimizationRule as Rule
from doc2md.optimizer.blocks import Block, Kind, is_table_delimiter
from doc2md.optimizer.edits import Document, Edit, Page, Pass

# Bullet characters PDFs and slides use that Markdown doesn't know. "*" and "+" are valid
# Markdown (and "+" may be a diff), and "○" or "□" may be an unticked option: all are kept.
# The \uf0xx characters are Word's bullets from the Symbol and Wingdings fonts.
_BULLET: Final = re.compile("^( {0,3})[•▪◦‣⁃●■\uf0b7\uf0a7\uf0d8][ \t\u00a0]+(?=\\S)")
_EMPTY_HEADING: Final = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+#+)?$")
# Short data URIs are more likely an example in documentation than an actual image.
_EMBEDDED_IMAGE: Final = re.compile(r"data:image/[\w.+-]+;base64,[A-Za-z0-9+/=]{100,}")
_CELL_PADDING: Final = re.compile(r"(?<=(?<!\\)\|)[ \t]{2,}|(?<![ \t])[ \t]{2,}(?=\|)")

_PIPE: Final = re.compile(r"(?<!\\)\|")

_BlockEditor = Callable[[Block, int | None], tuple[Block | None, list[Edit]]]


def _per_block(*kinds: Kind) -> Callable[[_BlockEditor], Pass]:
    """Build a pass from a function that edits one block (``None`` deletes it)."""

    def decorate(edit_block: _BlockEditor) -> Pass:
        def run(document: Document) -> tuple[Document, list[Edit]]:
            edits: list[Edit] = []
            pages: list[Page] = []
            for page in document:
                blocks: list[Block] = []
                for block in page.blocks:
                    if block.kind not in kinds:
                        blocks.append(block)
                        continue
                    edited, block_edits = edit_block(block, page.number)
                    edits.extend(block_edits)
                    if edited is not None:
                        blocks.append(edited)
                pages.append(replace(page, blocks=tuple(blocks)))
            return tuple(pages), edits

        return run

    return decorate


@_per_block(Kind.TEXT, Kind.TABLE, Kind.RULE)
def strip_trailing_whitespace(block: Block, page: int | None) -> tuple[Block, list[Edit]]:
    """Strip line ends, keeping the two spaces that mean a line break in a paragraph."""
    lines = []
    for index, line in enumerate(block.lines):
        stripped = line.rstrip(" \t")
        is_break = block.kind is Kind.TEXT and line.endswith("  ") and index + 1 < len(block.lines)
        lines.append(f"{stripped}  " if is_break else stripped)
    return _line_edits(block, lines, Rule.TRAILING_WHITESPACE, page)


@_per_block(Kind.TEXT)
def convert_bullets(block: Block, page: int | None) -> tuple[Block, list[Edit]]:
    """Turn typographic bullets such as ``•`` into Markdown list items."""
    lines = [_BULLET.sub(r"\1- ", line) for line in block.lines]
    return _line_edits(block, lines, Rule.BULLET, page)


@_per_block(Kind.TEXT)
def remove_empty_headings(block: Block, page: int | None) -> tuple[Block | None, list[Edit]]:
    """Drop headings without text that stand on their own."""
    if len(block.lines) == 1 and _EMPTY_HEADING.match(block.lines[0].rstrip()):
        return None, [Edit(Rule.EMPTY_HEADING, page)]
    return block, []


@_per_block(Kind.TEXT, Kind.TABLE)
def remove_embedded_images(block: Block, page: int | None) -> tuple[Block, list[Edit]]:
    """Replace base64 image data, which can cost more tokens than the whole text."""
    edits: list[Edit] = []

    def substitute(match: re.Match[str]) -> str:
        edits.append(Edit(Rule.EMBEDDED_IMAGE, page, match.group(), IMAGE_PLACEHOLDER))
        return IMAGE_PLACEHOLDER

    lines = tuple(_EMBEDDED_IMAGE.sub(substitute, line) for line in block.lines)
    return replace(block, lines=lines), edits


@_per_block(Kind.TABLE)
def clean_table(block: Block, page: int | None) -> tuple[Block, list[Edit]]:
    """Promote the first row over an empty header, and drop surplus empty rows.

    One empty row between filled rows is kept: in spreadsheets it separates tables.
    """
    header, delimiter, *rows = block.lines
    edits: list[Edit] = []
    kept: list[str] = []
    for row in rows:
        if _is_empty_row(row) and (not kept or _is_empty_row(kept[-1])):
            edits.append(Edit(Rule.EMPTY_TABLE_ROW, page))
        else:
            kept.append(row)
    if kept and _is_empty_row(kept[-1]):
        kept.pop()
        edits.append(Edit(Rule.EMPTY_TABLE_ROW, page))
    # A delimiter row that doesn't match the header width would stop being a table.
    can_promote = kept and _width(kept[0]) == _width(header) and not is_table_delimiter(kept[0])
    if can_promote and _is_empty_row(header):
        header = kept.pop(0)
        edits.append(Edit(Rule.TABLE_HEADER, page))
        if kept and _is_empty_row(kept[0]):
            kept.pop(0)
            edits.append(Edit(Rule.EMPTY_TABLE_ROW, page))
    return replace(block, lines=(header, delimiter, *kept)), edits


@_per_block(Kind.TABLE)
def compact_table(block: Block, page: int | None) -> tuple[Block, list[Edit]]:
    """Remove the padding that aligns columns; it renders the same without."""
    lines = [
        re.sub("-{4,}", "---", compact) if is_table_delimiter(compact) else compact
        for compact in (_CELL_PADDING.sub(" ", line) for line in block.lines)
    ]
    return _line_edits(block, lines, Rule.TABLE_PADDING, page)


def collapse_rules(document: Document) -> tuple[Document, list[Edit]]:
    """Merge consecutive horizontal rules; drop them at the start and end of the document."""
    edits: list[Edit] = []
    # Position of every block that isn't blank, across page boundaries.
    solid = [
        (p, b)
        for p, page in enumerate(document)
        for b, block in enumerate(page.blocks)
        if block.kind is not Kind.BLANK
    ]
    dropped: set[tuple[int, int]] = set()
    previous = Kind.RULE  # so that a rule at the very start counts as redundant
    for p, b in solid:
        kind = document[p].blocks[b].kind
        if kind is Kind.RULE and previous is Kind.RULE:
            dropped.add((p, b))
        previous = kind
    if solid and previous is Kind.RULE:
        last_kept = [position for position in solid if position not in dropped]
        dropped.update(last_kept[-1:])
    edits.extend(Edit(Rule.HORIZONTAL_RULE, document[p].number) for p, _ in sorted(dropped))
    pages = tuple(
        replace(page, blocks=tuple(x for b, x in enumerate(page.blocks) if (p, b) not in dropped))
        for p, page in enumerate(document)
    )
    return pages, edits


def collapse_blank_lines(document: Document) -> tuple[Document, list[Edit]]:
    """Leave one blank line between blocks and none at the edges of a page."""
    edits: list[Edit] = []
    pages: list[Page] = []
    for page in document:
        blocks: list[Block] = []
        surplus = 0
        pending = 0
        for block in page.blocks:
            if block.kind is Kind.BLANK:
                pending += len(block.lines)
                continue
            if pending:
                surplus += pending - 1 if blocks else pending
                if blocks:
                    blocks.append(Block(Kind.BLANK, ("",)))
            pending = 0
            blocks.append(block)
        edits.extend([Edit(Rule.BLANK_LINE, page.number)] * (surplus + pending))
        pages.append(replace(page, blocks=tuple(blocks)))
    return tuple(pages), edits


def _line_edits(
    block: Block, lines: list[str], rule: Rule, page: int | None
) -> tuple[Block, list[Edit]]:
    changed = sum(old != new for old, new in zip(block.lines, lines, strict=True))
    return replace(block, lines=tuple(lines)), [Edit(rule, page)] * changed


def _is_empty_row(row: str) -> bool:
    return not row.strip("| \t")


def _width(row: str) -> int:
    """Number of cells in a table row, ignoring escaped pipes."""
    inner = row.strip().removeprefix("|")
    return len(_PIPE.findall(inner[:-1] if inner.endswith("|") else inner)) + 1
