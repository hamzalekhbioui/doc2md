"""Public data models: conversion options and results.

Options are validated Pydantic models because they come from users (CLI flags, API
keyword arguments). Results are Pydantic too, so the CLI can serialize them with
``model_dump_json()`` for ``--json`` output. All models are immutable.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt

DEFAULT_MAX_FILE_SIZE: Final = 200 * 1024 * 1024
"""Default input size limit in bytes (200 MiB): guards against accidental or hostile
inputs that would exhaust memory during extraction."""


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


class OptimizedMarkdown(_Frozen):
    """Result of optimizing existing Markdown."""

    markdown: str
    report: OptimizationReport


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
