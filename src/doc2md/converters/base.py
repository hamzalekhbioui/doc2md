"""The contract every converter implements, plus helpers shared by the backends."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Protocol

from doc2md.models import ConvertOptions, DocumentFormat

IMAGE_PLACEHOLDER: Final = "embedded-image-omitted"
"""Link target standing in for an image that exists only inside the source document."""


@dataclass(frozen=True, slots=True)
class ConverterOutput:
    """What a converter extracted, before any optimization.

    Formats with real pages (PDF) fill ``pages``; everything else fills ``text``.
    Keeping pages separate lets later stages detect repeated headers and footers from
    true page boundaries instead of guessing.
    """

    text: str = ""
    pages: tuple[str, ...] | None = None
    title: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


class Converter(Protocol):
    """Turns one validated file into Markdown. Never writes files, never optimizes."""

    @property
    def name(self) -> str:
        """Backend name reported in results, e.g. ``"markitdown"``."""
        ...

    @property
    def formats(self) -> frozenset[DocumentFormat]:
        """Formats this converter can handle."""
        ...

    def is_available(self) -> bool:
        """Whether the backend's (possibly optional) dependencies are installed."""
        ...

    def convert(
        self, path: Path, doc_format: DocumentFormat, options: ConvertOptions
    ) -> ConverterOutput:
        """Extract ``path`` as Markdown, raising ``ConversionError`` on failure."""
        ...


def render_table(rows: Sequence[Sequence[str]]) -> str:
    """Render rows as a Markdown table, using the first row as the header.

    Short rows are padded, pipes escaped, and line breaks inside cells kept as ``<br>``.
    """
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    lines = [_table_row(row, width) for row in rows]
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
    return "\n".join(lines)


def _table_row(row: Sequence[str], width: int) -> str:
    cells = [
        re.sub(r"\r\n|\r|\n", "<br>", cell.strip()).replace("|", r"\|")
        for cell in [*row, *[""] * (width - len(row))]
    ]
    return "| " + " | ".join(cells) + " |"
