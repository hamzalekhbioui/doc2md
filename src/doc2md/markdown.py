"""Markdown conventions shared by the converters, the optimizer and the API."""

from __future__ import annotations

import re
from typing import Final

IMAGE_PLACEHOLDER: Final = "embedded-image-omitted"
"""Link target standing in for an image that exists only inside the source document."""

_PAGE_MARKER: Final = re.compile(r"^<!-- page (\d+) -->$")


def page_marker(number: int) -> str:
    """Return the marker that introduces a page."""
    return f"<!-- page {number} -->"


def parse_page_marker(line: str) -> int | None:
    """Return the page number if ``line`` is a page marker."""
    match = _PAGE_MARKER.match(line)
    return int(match.group(1)) if match else None


def normalize_newlines(text: str) -> str:
    r"""Convert Windows and old Mac line endings to ``\n``."""
    return text.replace("\r\n", "\n").replace("\r", "\n")
