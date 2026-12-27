"""Opt-in PDF extraction settings shared by both backends."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from doc2md.exceptions import InputError
from doc2md.models import ConvertOptions

Layout = Literal["standard", "enhanced"]
Tables = Literal["standard", "enhanced", "html"]


class PdfOptions(ConvertOptions):
    """Keep the original ConvertOptions serialization unchanged."""

    pages: str | None = None
    layout: Layout = "standard"
    tables: Tables = "standard"
    export_tables: Path | None = None
    repair_hyphenation: bool = False
    diagnostics: bool = False

    @property
    def needs_geometry(self) -> bool:
        return (
            self.layout == "enhanced" or self.tables != "standard" or self.export_tables is not None
        )

    @property
    def enabled(self) -> bool:
        return (
            self.needs_geometry
            or self.pages is not None
            or self.repair_hyphenation
            or self.diagnostics
        )


def selected_pages(options: ConvertOptions, count: int) -> tuple[int, ...] | None:
    """One-based source numbers in document order. Bound endpoints before expanding."""
    if not isinstance(options, PdfOptions) or options.pages is None:
        return None
    ranges = []
    for part in options.pages.split(","):
        match = re.fullmatch(r"([0-9]{1,10})(?:\s*-\s*([0-9]{1,10}))?", part.strip())
        if not match:
            raise InputError("Invalid page selection. Use numbers or ranges such as 1,3-5.")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise InputError(
                f"Invalid page range '{part.strip()}'. Choose pages from 1 to {count}."
            )
        ranges.append((first, last))

    result: list[int] = []
    for first, last in sorted(ranges):
        start = max(result[-1] + 1, first) if result else first
        result.extend(range(start, last + 1))
    return tuple(result)
