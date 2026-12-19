"""Public data models: conversion options and results.

Options are validated Pydantic models because they come from users (CLI flags, API
keyword arguments). Results are Pydantic too, so the CLI can serialize them with
``model_dump_json()`` for ``--json`` output. All models are immutable.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    computed_field,
)

DEFAULT_MAX_FILE_SIZE: Final = 200 * 1024 * 1024
"""Default input size limit in bytes (200 MiB): guards against accidental or hostile
inputs that would exhaust memory during extraction."""


TokenizerName = Literal["tiktoken", "heuristic"]
"""Built-in token counters. ``heuristic`` is less accurate but needs no data files."""


def human_size(num_bytes: int) -> str:
    """Format a size for people, e.g. ``"1.5 MiB"``."""
    size = float(num_bytes)
    for unit in ("B", "KiB", "MiB"):
        if size < 1024:  # noqa: PLR2004 - binary unit step
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GiB"


class DocumentFormat(StrEnum):
    """Input formats doc2md can convert."""

    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    PPTX = "pptx"
    HTML = "html"
    TXT = "txt"
    CSV = "csv"
    JSON = "json"


PdfEngine = Literal["auto", "markitdown", "pymupdf"]
"""PDF backend selection. ``auto`` uses pymupdf4llm when the optional extra is installed
and falls back to MarkItDown otherwise."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ConvertOptions(_Frozen):
    """Options controlling a single conversion."""

    optimize: bool = True
    """Run the conservative Markdown optimizer on the converter output."""

    pdf_engine: PdfEngine = "auto"
    """Which PDF backend to use."""

    page_markers: bool = True
    """Insert ``<!-- page N -->`` markers between PDF pages."""

    max_file_size: PositiveInt = DEFAULT_MAX_FILE_SIZE
    """Reject inputs larger than this many bytes."""


class OptimizationRule(StrEnum):
    """The kinds of change the optimizer makes."""

    PAGE_FURNITURE = "page-furniture"
    """A repeated page header, footer or page number was removed."""
    EMBEDDED_IMAGE = "embedded-image"
    """Base64 image data was replaced by a placeholder."""
    BULLET = "bullet"
    EMPTY_HEADING = "empty-heading"
    EMPTY_TABLE_ROW = "empty-table-row"
    TABLE_HEADER = "table-header"
    """The first row was promoted to replace an empty table header."""
    TABLE_PADDING = "table-padding"
    TRAILING_WHITESPACE = "trailing-whitespace"
    HORIZONTAL_RULE = "horizontal-rule"
    BLANK_LINE = "blank-line"


class RemovedText(_Frozen):
    """One piece of text the optimizer took out."""

    rule: OptimizationRule
    page: int | None
    """Page it was on, for documents with pages."""
    text: str
    """The removed text, shortened if it is very long (embedded images)."""


class OptimizationReport(_Frozen):
    """Everything the optimizer changed."""

    chars_before: NonNegativeInt
    chars_after: NonNegativeInt
    changes: dict[OptimizationRule, int] = Field(default_factory=dict)
    """How many times each rule was applied. Most rules only affect layout."""
    removed: tuple[RemovedText, ...] = ()
    """Every removal of actual text, so it can be reviewed."""

    def __str__(self) -> str:
        if not self.changes:
            return "Nothing to optimize."
        lines = [f"{count:>6}  {rule.replace('-', ' ')}" for rule, count in self.changes.items()]
        if self.removed:
            lines += ["", "Removed text:"]
            lines += [
                f"  {f'page {item.page}: ' if item.page is not None else ''}{item.text}"
                for item in self.removed
            ]
        return "\n".join(["Changes:", *lines])


class OptimizedMarkdown(_Frozen):
    """Result of optimizing existing Markdown."""

    markdown: str
    report: OptimizationReport
    warnings: tuple[str, ...] = ()
    """Problems reading the source file, when it was read from disk."""
    output_path: Path | None = None
    """Where the result was written, or ``None`` if nothing was written."""


class ConversionResult(_Frozen):
    """The outcome of converting one document.

    ``raw_markdown`` is the converter output; ``markdown`` is the final text, which is
    the optimized version when ``optimized`` is true and identical to ``raw_markdown``
    otherwise.
    """

    source: Path
    format: DocumentFormat
    converter: str
    """Name of the backend that produced the Markdown, e.g. ``"markitdown"``."""

    markdown: str
    raw_markdown: str
    optimized: bool

    optimization: OptimizationReport | None = None
    """What the optimizer changed, or ``None`` if it did not run."""

    title: str | None = None
    page_count: NonNegativeInt | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    output_path: Path | None = None
    """Where the Markdown was written, or ``None`` if it was only returned in memory."""


class BatchStatus(StrEnum):
    """What happened to one document of a batch."""

    CONVERTED = "converted"
    SKIPPED = "skipped"
    """The output file already exists and overwriting was not allowed."""
    FAILED = "failed"


class BatchItem(_Frozen):
    """One document of a batch. The Markdown itself is only on disk."""

    source: Path
    """The document, or a folder that could not be read."""
    status: BatchStatus
    output_path: Path | None = None
    """The Markdown file, or ``None`` if the document failed."""
    error: str | None = None
    warnings: tuple[str, ...] = ()


class BatchReport(_Frozen):
    """The outcome of converting a folder. ``str(report)`` gives a readable summary."""

    source: Path
    output: Path
    items: tuple[BatchItem, ...]
    unsupported: tuple[Path, ...] = ()
    """Files that were ignored because doc2md can't convert them."""
    not_attempted: NonNegativeInt = 0
    """Documents left out because ``fail_fast`` stopped the batch."""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def converted(self) -> int:
        """Number of documents converted."""
        return self._count(BatchStatus.CONVERTED)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def skipped(self) -> int:
        """Number of documents skipped because their output exists."""
        return self._count(BatchStatus.SKIPPED)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def failed(self) -> int:
        """Number of documents that could not be converted."""
        return self._count(BatchStatus.FAILED)

    def _count(self, status: BatchStatus) -> int:
        return sum(item.status is status for item in self.items)

    def __str__(self) -> str:
        counts = (
            (self.converted, "converted"),
            (self.skipped, "skipped (output already exists)"),
            (self.failed, "failed"),
            (self.not_attempted, "not attempted"),
            (len(self.unsupported), "ignored (unsupported format)"),
        )
        lines = [f"{count:>6}  {label}" for count, label in counts if count]
        if self.failed:
            lines += ["", "Failed:"]
            lines += [
                f"  {item.source}: {item.error}"
                for item in self.items
                if item.status is BatchStatus.FAILED
            ]
        return "\n".join(lines) or "No documents found."


class TextSize(_Frozen):
    """Size of a piece of Markdown."""

    tokens: NonNegativeInt
    size_bytes: NonNegativeInt
    """Size as UTF-8, which is how doc2md writes files."""


class TokenReport(_Frozen):
    """Estimated tokens of a document before and after optimization.

    ``original`` is the Markdown before optimization, not the source file: a PDF or Word
    file has no token count of its own. ``str(report)`` gives a readable summary.
    """

    source: Path
    source_bytes: NonNegativeInt
    tokenizer: str
    """Tokenizer the counts are estimates for, e.g. ``"tiktoken:o200k_base"``."""
    original: TextSize
    optimized: TextSize
    warnings: tuple[str, ...] = ()
    """Warnings from the conversion; text that wasn't extracted isn't counted either."""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def saved_tokens(self) -> int:
        """Tokens removed by the optimizer."""
        return self.original.tokens - self.optimized.tokens

    @computed_field  # type: ignore[prop-decorator]
    @property
    def reduction_percent(self) -> float:
        """Share of tokens removed by the optimizer, rounded to one decimal."""
        if not self.original.tokens:
            return 0.0
        return round(100 * self.saved_tokens / self.original.tokens, 1)

    def __str__(self) -> str:
        rows = (("Original", self.original), ("Optimized", self.optimized))
        table = "\n".join(
            f"{label:<12}{size.tokens:>12,}{human_size(size.size_bytes):>12}"
            for label, size in rows
        )
        return (
            f"{self.source.name} ({human_size(self.source_bytes)})\n\n"
            f"{'Markdown':<12}{'Tokens':>12}{'Size':>12}\n{table}\n\n"
            f"Token reduction: {self.reduction_percent:.1f}%\n"
            f"Estimated with {self.tokenizer}. Other models count differently."
        )
