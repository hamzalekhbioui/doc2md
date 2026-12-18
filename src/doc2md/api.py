"""Public entry points. Orchestrates validation, conversion and output."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from doc2md import optimizer
from doc2md.converters import get_converter
from doc2md.exceptions import Doc2MdError
from doc2md.files import check_destination, validate_input, write_text_atomic
from doc2md.markdown import page_marker
from doc2md.models import DEFAULT_MAX_FILE_SIZE, ConversionResult, ConvertOptions, PdfEngine


def convert(  # noqa: PLR0913 - keyword-only options are the public API
    source: str | os.PathLike[str],
    *,
    output: str | os.PathLike[str] | None = None,
    overwrite: bool = False,
    optimize: bool = True,
    pdf_engine: PdfEngine = "auto",
    page_markers: bool = True,
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
) -> ConversionResult:
    """Convert a document to Markdown.

    Nothing is written to disk unless ``output`` is given.

    Args:
        source: Path of the document.
        output: Where to write the Markdown, if anywhere.
        overwrite: Allow replacing an existing ``output`` file.
        optimize: Remove layout noise such as repeated page headers. The converter output
            stays available as ``raw_markdown``, and ``optimization`` lists the changes.
        pdf_engine: PDF backend; ``"auto"`` uses the best one installed.
        page_markers: Put ``<!-- page N -->`` before each PDF page.
        max_file_size: Reject inputs larger than this many bytes.

    Raises:
        Doc2MdError: Any failure; see :mod:`doc2md.exceptions` for the specific types.
    """
    options = ConvertOptions(
        optimize=optimize,
        pdf_engine=pdf_engine,
        page_markers=page_markers,
        max_file_size=max_file_size,
    )
    source_path = Path(source)
    document = validate_input(source_path, max_size=options.max_file_size)
    if output is not None:
        # Fail before a possibly slow conversion, not after it.
        check_destination(output, overwrite=overwrite, source=document.path)

    converter = get_converter(document.format, pdf_engine=options.pdf_engine)
    try:
        extracted = converter.convert(document.path, document.format, options)
        pages = extracted.pages
        markdown = raw_markdown = _assemble(extracted.text, pages, options)
        report = None
        if options.optimize and pages is not None:
            pages, report = optimizer.optimize_pages(pages)
            markdown = _assemble("", pages, options)
        elif options.optimize:
            optimized = optimizer.optimize(raw_markdown)
            markdown, report = optimized.markdown, optimized.report
    except Doc2MdError as exc:
        # Converters and the optimizer don't know the path the user typed; add it to the message.
        if exc.path is None:
            exc.path = source_path
        raise

    written = (
        write_text_atomic(output, markdown, overwrite=overwrite) if output is not None else None
    )
    return ConversionResult(
        source=source_path,
        format=document.format,
        converter=converter.name,
        markdown=markdown,
        raw_markdown=raw_markdown,
        optimized=options.optimize,
        optimization=report,
        title=extracted.title,
        page_count=len(extracted.pages) if extracted.pages is not None else None,
        metadata=extracted.metadata,
        warnings=extracted.warnings,
        output_path=written,
    )


def _assemble(text: str, pages: Sequence[str] | None, options: ConvertOptions) -> str:
    """Join pages (if any) into one document ending in a single newline."""
    if pages is not None:
        sections = []
        for number, page in enumerate(pages, start=1):
            if options.page_markers:
                sections.append(page_marker(number))
            if page:
                sections.append(page)
        text = "\n\n".join(sections)
    text = text.rstrip()
    return f"{text}\n" if text else ""
