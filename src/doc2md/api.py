"""Public entry points. Orchestrates validation, conversion and output."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from doc2md import optimizer
from doc2md.converters import get_converter
from doc2md.converters.text import decode_text
from doc2md.exceptions import Doc2MdError, OutputError, UnsupportedFormatError
from doc2md.files import (
    check_destination,
    is_markdown,
    read_markdown_bytes,
    validate_input,
    write_text_atomic,
)
from doc2md.markdown import page_marker
from doc2md.models import (
    DEFAULT_MAX_FILE_SIZE,
    ConversionResult,
    ConvertOptions,
    OptimizedMarkdown,
    PdfEngine,
    TextSize,
    TokenizerName,
    TokenReport,
)
from doc2md.tokenizer import DEFAULT_ENCODING, TokenCounter, get_counter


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


def optimize_file(
    source: str | os.PathLike[str],
    *,
    output: str | os.PathLike[str] | None = None,
    overwrite: bool = False,
    in_place: bool = False,
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
) -> OptimizedMarkdown:
    """Optimize an existing Markdown file.

    Nothing is written to disk unless ``output`` or ``in_place`` is given.

    Args:
        source: Path of the Markdown file.
        output: Where to write the result, if anywhere.
        overwrite: Allow replacing an existing ``output`` file.
        in_place: Replace ``source`` itself, unless there is nothing to change.
        max_file_size: Reject inputs larger than this many bytes.

    Raises:
        UnsupportedFormatError: The file is not Markdown.
        Doc2MdError: The file cannot be read, optimized or written.
    """
    path = Path(source)
    if output is not None and in_place:
        raise ValueError("Use either 'output' or 'in_place', not both.")
    if not is_markdown(path):
        raise UnsupportedFormatError("Not a Markdown file (.md or .markdown).", path=path)
    if output is not None and path.exists():
        check_destination(output, overwrite=overwrite, source=path)

    original, optimized, warnings = _optimize_source(path, max_file_size)
    written: Path | None = None
    if output is not None:
        written = write_text_atomic(output, optimized.markdown, overwrite=overwrite)
    elif in_place and optimized.markdown != original:
        if warnings:
            # A wrong guess would garble the only copy.
            raise OutputError(
                "Not replaced, because the text encoding had to be guessed. "
                "Write to another file instead.",
                path=path,
            )
        # Resolved, so that a symlink keeps pointing at the updated file.
        written = write_text_atomic(path.resolve(), optimized.markdown, overwrite=True)
    return optimized.model_copy(update={"warnings": warnings, "output_path": written})


def _optimize_source(
    path: Path, max_file_size: int
) -> tuple[str, OptimizedMarkdown, tuple[str, ...]]:
    """Read and optimize a Markdown file: the original text, the result and warnings."""
    data = read_markdown_bytes(path, max_size=max_file_size)
    try:
        original, warnings = decode_text(data)
        return original, optimizer.optimize(original), warnings
    except Doc2MdError as exc:
        exc.path = exc.path or path
        raise


def analyze(
    source: str | os.PathLike[str],
    *,
    tokenizer: TokenizerName | TokenCounter = "tiktoken",
    encoding: str = DEFAULT_ENCODING,
    pdf_engine: PdfEngine = "auto",
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
) -> TokenReport:
    """Estimate how many tokens a document takes before and after optimization.

    Args:
        source: A Markdown file, or any document :func:`convert` accepts.
        tokenizer: ``"tiktoken"``, ``"heuristic"``, or your own ``TokenCounter``.
        encoding: The tiktoken encoding to count with.
        pdf_engine: PDF backend, as for :func:`convert`.
        max_file_size: Reject inputs larger than this many bytes.

    Raises:
        TokenizerUnavailableError: The tiktoken data has not been downloaded yet.
        Doc2MdError: The document cannot be converted.
    """
    # First, so that missing tokenizer data is reported before a slow conversion.
    counter = get_counter(tokenizer, encoding=encoding) if isinstance(tokenizer, str) else tokenizer
    path = Path(source)
    if is_markdown(path):
        original, optimized_markdown, warnings = _optimize_source(path, max_file_size)
        optimized = optimized_markdown.markdown
    else:
        result = convert(path, pdf_engine=pdf_engine, max_file_size=max_file_size)
        original, optimized, warnings = result.raw_markdown, result.markdown, result.warnings
    return TokenReport(
        source=path,
        source_bytes=path.stat().st_size,
        tokenizer=counter.name,
        original=_measure(original, counter),
        optimized=_measure(optimized, counter),
        warnings=warnings,
    )


def _measure(text: str, counter: TokenCounter) -> TextSize:
    return TextSize(
        tokens=counter.count(text), size_bytes=len(text.encode("utf-8", errors="replace"))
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
