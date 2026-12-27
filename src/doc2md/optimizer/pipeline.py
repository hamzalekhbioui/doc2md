"""Runs the passes in order and verifies the result."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Final

from doc2md.markdown import normalize_newlines, page_marker, parse_page_marker
from doc2md.models import OptimizationReport, OptimizedMarkdown, RemovedText
from doc2md.optimizer.blocks import Block, Kind, parse, render
from doc2md.optimizer.edits import Document, Edit, Page, Pass
from doc2md.optimizer.page_furniture import remove_page_furniture
from doc2md.optimizer.passes import (
    clean_table,
    collapse_blank_lines,
    collapse_rules,
    compact_table,
    convert_bullets,
    remove_embedded_images,
    remove_empty_headings,
    strip_trailing_whitespace,
)
from doc2md.optimizer.verify import verify_content

# Order matters: page furniture goes first so later passes see the final blocks, and
# blank lines last because every other pass can leave some behind.
_PASSES: Final[tuple[Pass, ...]] = (
    remove_page_furniture,
    remove_embedded_images,
    convert_bullets,
    remove_empty_headings,
    clean_table,
    compact_table,
    strip_trailing_whitespace,
    collapse_rules,
    collapse_blank_lines,
)

_MAX_REPORTED_CHARS: Final = 200


def optimize(markdown: str) -> OptimizedMarkdown:
    """Remove noise from Markdown without losing content.

    Code, math, raw HTML and front matter are never modified. ``<!-- page N -->`` markers
    written by :func:`doc2md.convert` are understood, so repeated page headers and footers
    can be removed from a saved file too.

    Raises:
        OptimizationIntegrityError: A pass lost content. This would be a bug in doc2md.
    """
    source = normalize_newlines(markdown)
    # The final newline ends the last line; it is not an extra blank line.
    document, edits = _run(_split_pages(parse(source.removesuffix("\n"))))
    sections = []
    for page in document:
        if page.number is not None:
            sections.append(page_marker(page.number))
        if page.blocks:
            sections.append(render(page.blocks))
    text = "\n\n".join(sections)
    text = f"{text}\n" if text else ""
    return OptimizedMarkdown(markdown=text, report=_verified_report(source, text, edits))


def optimize_pages(
    pages: Sequence[str], *, numbers: Sequence[int] | None = None, protect_html_tables: bool = False
) -> tuple[tuple[str, ...], OptimizationReport]:
    """Optimize a paged document; returns as many pages, in the same order."""
    sources = [normalize_newlines(page) for page in pages]

    def blocks_of(text: str) -> tuple[Block, ...]:
        blocks = parse(text)
        if protect_html_tables:
            # A generated HTML table may occupy an entire page. Repeated copies
            # are data and must never be treated as running headers or footers.
            return tuple(
                Block(Kind.PROTECTED, b.lines) if b.lines[0].startswith("<table>") else b
                for b in blocks
            )
        return tuple(blocks)

    document, edits = _run(
        tuple(
            Page(number, blocks_of(text), number if numbers else None)
            for number, text in zip(numbers or range(1, len(sources) + 1), sources, strict=True)
        )
    )
    optimized = tuple(render(page.blocks) for page in document)
    return optimized, _verified_report("\n".join(sources), "\n".join(optimized), edits)


def _run(document: Document) -> tuple[Document, list[Edit]]:
    """Repeat the passes until none finds anything, as one can expose work for another.

    This is what makes optimizing twice the same as optimizing once. It always ends,
    because no pass ever undoes another's change.
    """
    edits: list[Edit] = []
    while True:
        round_edits: list[Edit] = []
        for optimization_pass in _PASSES:
            document, pass_edits = optimization_pass(document)
            round_edits.extend(pass_edits)
        if not round_edits:
            return document, edits
        edits.extend(round_edits)


def _verified_report(before: str, after: str, edits: list[Edit]) -> OptimizationReport:
    verify_content(before, after, edits)
    return OptimizationReport(
        chars_before=len(before),
        chars_after=len(after),
        changes=dict(Counter(edit.rule for edit in edits)),
        removed=tuple(
            RemovedText(rule=edit.rule, page=edit.page, text=_shorten(edit.removed))
            for edit in edits
            if edit.removed
        ),
    )


def _shorten(text: str) -> str:
    if len(text) <= _MAX_REPORTED_CHARS:
        return text
    return f"{text[:_MAX_REPORTED_CHARS]}… ({len(text)} characters)"


def _split_pages(blocks: list[Block]) -> Document:
    """Split at page markers. Text before the first marker becomes an unnumbered page."""
    pages: list[Page] = []
    number: int | None = None
    current: list[Block] = []
    for block in blocks:
        marker = parse_page_marker(block.lines[0]) if block.kind is Kind.PROTECTED else None
        if marker is None:
            current.append(block)
            continue
        if number is not None or any(b.kind is not Kind.BLANK for b in current):
            pages.append(Page(number, _without_separators(current, number, is_last=False)))
        number, current = marker, []
    pages.append(Page(number, _without_separators(current, number, is_last=True)))
    return tuple(pages)


def _without_separators(
    blocks: list[Block], number: int | None, *, is_last: bool
) -> tuple[Block, ...]:
    """Drop the blank line next to each page marker, so it isn't reported as noise."""
    trimmed = list(blocks)
    if trimmed and number is not None and trimmed[0].kind is Kind.BLANK:
        trimmed[0] = Block(Kind.BLANK, trimmed[0].lines[1:])
    if trimmed and not is_last and trimmed[-1].kind is Kind.BLANK:
        trimmed[-1] = Block(Kind.BLANK, trimmed[-1].lines[1:])
    return tuple(block for block in trimmed if block.lines)
