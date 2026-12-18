"""Maps document formats to converters.

Adding a format or backend means adding one entry to ``_CONVERTERS``; nothing else in
the package needs to change.
"""

from __future__ import annotations

from typing import Final

from doc2md.converters.base import Converter
from doc2md.converters.markitdown import MarkItDownConverter
from doc2md.converters.pymupdf import PyMuPdfConverter
from doc2md.converters.text import TextConverter
from doc2md.converters.xlsx import XlsxConverter
from doc2md.exceptions import MissingDependencyError, UnsupportedFormatError
from doc2md.models import DocumentFormat, PdfEngine

# In order of preference: the first available converter for a format wins.
_CONVERTERS: Final[tuple[Converter, ...]] = (
    PyMuPdfConverter(),
    MarkItDownConverter(),
    XlsxConverter(),
    TextConverter(),
)


def get_converter(doc_format: DocumentFormat, *, pdf_engine: PdfEngine = "auto") -> Converter:
    """Return the converter to use for ``doc_format``.

    ``pdf_engine`` only affects PDFs: ``"auto"`` picks the best installed engine, while a
    named engine is used or reported as missing, never silently replaced.

    Raises:
        MissingDependencyError: The requested PDF engine is not installed.
        UnsupportedFormatError: No converter handles the format.
    """
    candidates = [c for c in _CONVERTERS if doc_format in c.formats]
    if doc_format is DocumentFormat.PDF and pdf_engine != "auto":
        candidates = [c for c in candidates if c.name == pdf_engine]
    for converter in candidates:
        if converter.is_available():
            return converter
    if candidates:
        raise MissingDependencyError(
            f"The '{candidates[0].name}' engine is not installed. "
            f"Install it with: pip install 'doc2md-ai[{candidates[0].name}]'"
        )
    raise UnsupportedFormatError(f"No converter is available for '{doc_format.value}' files.")
