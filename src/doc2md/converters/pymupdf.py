"""PDF via pymupdf4llm: detects headings and code, but is AGPL-licensed.

Only used when the user installs the optional ``pymupdf`` extra.
"""

from __future__ import annotations

import contextlib
from importlib.util import find_spec
from io import StringIO
from pathlib import Path

from doc2md.converters.base import ConverterOutput
from doc2md.converters.markitdown import pdf_warnings
from doc2md.exceptions import ConversionError, CorruptDocumentError
from doc2md.models import ConvertOptions, DocumentFormat


class PyMuPdfConverter:
    """Structured PDF extraction, one Markdown string per page."""

    name = "pymupdf"
    formats = frozenset({DocumentFormat.PDF})

    def is_available(self) -> bool:
        return find_spec("pymupdf4llm") is not None

    def convert(
        self, path: Path, doc_format: DocumentFormat, options: ConvertOptions
    ) -> ConverterOutput:
        # The library prints hints to stdout, which would corrupt piped Markdown.
        with contextlib.redirect_stdout(StringIO()):
            import pymupdf  # noqa: PLC0415 - optional dependency
            import pymupdf4llm  # noqa: PLC0415

            try:
                document = pymupdf.open(path, filetype="pdf")
            except Exception as exc:
                raise CorruptDocumentError("The PDF is damaged and cannot be read.") from exc
            with document:
                if document.needs_pass:
                    raise ConversionError("The PDF is password-protected.")
                if document.page_count == 0:
                    raise CorruptDocumentError("The PDF has no readable pages.")
                try:
                    chunks = pymupdf4llm.to_markdown(document, page_chunks=True)
                except Exception as exc:
                    raise ConversionError(f"Could not extract the PDF: {exc}") from exc
                title = (document.metadata or {}).get("title") or None
                image_pages = sum(1 for page in document if page.get_images())

        pages = tuple(str(chunk["text"]).strip() for chunk in chunks)
        return ConverterOutput(pages=pages, title=title, warnings=pdf_warnings(pages, image_pages))
