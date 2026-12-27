"""DOCX, PPTX, HTML and PDF via Microsoft MarkItDown.

This calls MarkItDown's format converters directly rather than the ``MarkItDown`` class.
The class tries other converters when the right one fails, accepts URLs, and collapses
blank lines everywhere, including inside code blocks.
"""

from __future__ import annotations

import re
import warnings
import zipfile
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Final

from doc2md.converters.base import ConverterOutput
from doc2md.converters.pdf import selected_pages
from doc2md.converters.pdf_tables import extract_page_with_tables
from doc2md.exceptions import ConversionError, CorruptDocumentError
from doc2md.markdown import IMAGE_PLACEHOLDER, normalize_newlines
from doc2md.models import ConvertOptions, DocumentFormat

if TYPE_CHECKING:
    from markitdown import DocumentConverterResult
    from pypdf import PageObject, PdfReader

# Word's "Title" style would otherwise come out as an ordinary paragraph.
_DOCX_STYLE_MAP: Final = "p[style-name='Title'] => h1:fresh"

# Images MarkItDown could not link to: a truncated data URI, or for PowerPoint a file
# name it invents from the shape name.
_DATA_URI_IMAGE: Final = re.compile(r"(!\[[^\]]*\]\()data:[^)\s]*\)", re.IGNORECASE)
_PPTX_IMAGE: Final = re.compile(r"^(!\[[^\]]*\]\()\w*\.jpg\)$", re.MULTILINE)
_HTML_COMMENT: Final = re.compile(r"<!--.*?-->", re.DOTALL)
_DIAGRAM_PART: Final = re.compile(r"(?:word|ppt)/diagrams/data\d*\.xml")
_DROPPED_LINK: Final = re.compile(r"^(?:mailto:|tel:|ftp://)", re.IGNORECASE)

# PDF operators that stroke or fill a shape. Text may contain them too, which is harmless.
_PAINT_OPERATOR: Final = re.compile(rb"(?:^|\s)(?:[SsF]|[fBb]\*?)(?=\s|$)")

# Below this many visible characters per page, a PDF is probably scanned images.
_MIN_CHARS_PER_PAGE: Final = 25


class MarkItDownConverter:
    """Default backend for Office, HTML and PDF documents."""

    name = "markitdown"
    formats = frozenset(
        {DocumentFormat.DOCX, DocumentFormat.PPTX, DocumentFormat.HTML, DocumentFormat.PDF}
    )

    def is_available(self) -> bool:
        return True

    def convert(
        self, path: Path, doc_format: DocumentFormat, options: ConvertOptions
    ) -> ConverterOutput:
        data = path.read_bytes()
        if doc_format is DocumentFormat.PDF:
            return _convert_pdf(data, options)

        markdown, title, notes = _extract(data, doc_format)
        pattern = _PPTX_IMAGE if doc_format is DocumentFormat.PPTX else _DATA_URI_IMAGE
        markdown, images = pattern.subn(rf"\g<1>{IMAGE_PLACEHOLDER})", markdown)
        if images:
            notes.append(f"{images} embedded image(s) were replaced with placeholders.")
        if doc_format is DocumentFormat.DOCX and _has_comments(data):
            notes.append("Reviewer comments were not converted.")
        if doc_format is not DocumentFormat.HTML and (diagrams := _count_diagrams(data)):
            notes.append(f"{diagrams} SmartArt diagram(s) were not converted.")
        if not _HTML_COMMENT.sub("", markdown).strip():  # slide markers are comments
            notes.append("No text was found in the document.")
        return ConverterOutput(text=markdown.strip(), title=title, warnings=tuple(notes))


def _extract(data: bytes, doc_format: DocumentFormat) -> tuple[str, str | None, list[str]]:
    """Run one MarkItDown converter; returns Markdown, title and warnings."""
    # Imported here because it loads onnxruntime, which other formats don't need.
    from markitdown import StreamInfo  # noqa: PLC0415
    from markitdown.converters import (  # noqa: PLC0415
        DocxConverter,
        HtmlConverter,
        PptxConverter,
    )

    class SafeHtmlConverter(HtmlConverter):
        """Repairs the HTML before MarkItDown turns it into Markdown."""

        def convert(
            self, file_stream: BinaryIO, stream_info: StreamInfo, **kwargs: object
        ) -> DocumentConverterResult:
            html = _repair_html(file_stream.read(), stream_info.charset)
            utf8 = StreamInfo(extension=".html", charset="utf-8", url=stream_info.url)
            return super().convert(BytesIO(html), utf8, **kwargs)

    backend: DocxConverter | PptxConverter | HtmlConverter
    if doc_format is DocumentFormat.HTML:
        backend = SafeHtmlConverter()
    else:
        office = DocxConverter if doc_format is DocumentFormat.DOCX else PptxConverter
        backend = office()
        # Both render tables through this internal HTML step. It is a private
        # attribute; the golden tests fail if a MarkItDown update moves it.
        backend._html_converter = SafeHtmlConverter()
    extra = {"style_map": _DOCX_STYLE_MAP} if doc_format is DocumentFormat.DOCX else {}
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            result = backend.convert(
                BytesIO(data), StreamInfo(extension=f".{doc_format.value}"), **extra
            )
    except (zipfile.BadZipFile, KeyError, SyntaxError) as exc:  # lxml errors are SyntaxErrors
        raise CorruptDocumentError("The document is damaged and cannot be read.") from exc
    except Exception as exc:
        raise ConversionError(f"Could not extract the document: {exc}") from exc
    # Plain UserWarnings are MarkItDown reporting degraded output; subclasses are noise.
    notes = [str(w.message) for w in caught if w.category is UserWarning]
    title = result.title.strip() if result.title else None
    return normalize_newlines(result.markdown), title or None, notes


def _repair_html(data: bytes, charset: str | None) -> bytes:
    """Fix two things MarkItDown loses: pipes in table cells and non-web link targets."""
    from bs4 import BeautifulSoup  # noqa: PLC0415

    soup = BeautifulSoup(data, "html.parser", from_encoding=charset or "utf-8")
    for cell in soup.find_all(["td", "th"]):
        # Skip outer cells of nested tables, or the inner text would be escaped twice.
        if cell.find(["td", "th"]) is None:
            for node in cell.find_all(string=lambda text: "|" in (text or "")):
                node.replace_with(node.replace("|", r"\|"))
    for link in soup.find_all("a", href=_DROPPED_LINK):
        address = re.sub(r"^(?:mailto|tel):", "", str(link["href"]), flags=re.IGNORECASE)
        if address not in link.get_text():
            link.append(f" ({address})")
    return soup.encode("utf-8")


def _convert_pdf(data: bytes, options: ConvertOptions) -> ConverterOutput:
    """Convert page by page.

    Tables are only recognized by their drawn borders. MarkItDown's ``PdfConverter`` also
    guesses them from word positions, which turns two-column pages into tables that mix
    both columns. So this uses only its text extraction, which reads column by column.
    """
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415
    from pypdf.errors import PyPdfError  # noqa: PLC0415

    try:
        reader = PdfReader(BytesIO(data))
        # Many PDFs are "encrypted" with an empty password just to restrict printing.
        if reader.is_encrypted and not reader.decrypt(""):
            raise ConversionError("The PDF is password-protected.")
        page_count = len(reader.pages)
    except ConversionError:
        raise
    except Exception as exc:
        raise CorruptDocumentError("The PDF is damaged and cannot be read.") from exc
    if page_count == 0:
        raise CorruptDocumentError("The PDF has no readable pages.")

    pages: list[str] = []
    image_pages = 0
    numbers = selected_pages(options, page_count)
    for number in numbers or range(1, page_count + 1):
        single = BytesIO()
        try:
            page = reader.pages[number - 1]
            writer = PdfWriter()
            writer.add_page(page)
            writer.write(single)
            image_pages += _has_xobject(page, "/Image")
            may_have_borders = _has_drawings(page)
        except (PyPdfError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise CorruptDocumentError(f"Page {number} is damaged and cannot be read.") from exc
        text = extract_page_with_tables(single.getvalue()) if may_have_borders else None
        if text is None:
            text = _extract_pdf_text(single)
        pages.append(text.replace("\f", "").strip())
    return ConverterOutput(
        pages=tuple(pages),
        title=_pdf_title(reader),
        warnings=pdf_warnings(pages, image_pages),
        page_numbers=numbers,
    )


def _extract_pdf_text(data: BytesIO) -> str:
    # Private, but unlike pdfminer itself it limits the memory a hostile file can use.
    from markitdown.converter_utils._pdf import extract_text  # noqa: PLC0415

    data.seek(0)
    try:
        return normalize_newlines(extract_text(data))
    except Exception as exc:
        raise ConversionError(f"Could not extract the document: {exc}") from exc


def _pdf_title(reader: PdfReader) -> str | None:
    try:
        title = reader.metadata.title if reader.metadata else None
    except Exception:  # damaged metadata must not fail an otherwise good conversion
        return None
    return title.strip() or None if title else None


def _has_drawings(page: PageObject) -> bool:
    """Cheaply rule out table borders, as looking for them means parsing the page twice."""
    contents = page.get_contents()
    if contents is not None and _PAINT_OPERATOR.search(contents.get_data()):
        return True
    return _has_xobject(page, "/Form")  # nested content that may contain drawings


def _has_xobject(page: PageObject, subtype: str) -> bool:
    resources = page.get("/Resources")
    xobjects = resources.get_object().get("/XObject") if resources is not None else None
    if xobjects is None:
        return False
    return any(x.get_object().get("/Subtype") == subtype for x in xobjects.get_object().values())


def pdf_warnings(pages: Sequence[str], image_pages: int) -> tuple[str, ...]:
    """Warnings common to all PDF engines: likely scans and images left behind."""
    visible = sum(len("".join(page.split())) for page in pages)
    notes = []
    if visible < _MIN_CHARS_PER_PAGE * len(pages):
        notes.append(
            "Little or no text layer found; this may be a scanned PDF. OCR is not supported."
        )
    if image_pages:
        notes.append(f"Images on {image_pages} page(s) were not extracted.")
    return tuple(notes)


def _has_comments(data: bytes) -> bool:
    with zipfile.ZipFile(BytesIO(data)) as archive:
        return "word/comments.xml" in archive.namelist() and b"<w:comment " in archive.read(
            "word/comments.xml"
        )


def _count_diagrams(data: bytes) -> int:
    with zipfile.ZipFile(BytesIO(data)) as archive:
        return sum(_DIAGRAM_PART.fullmatch(name) is not None for name in archive.namelist())
