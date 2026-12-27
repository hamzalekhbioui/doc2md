"""Command-line interface.

Kept thin on purpose: it parses arguments, calls the library, and formats output.
Results go to stdout and messages to stderr, so output can always be piped.
"""

from __future__ import annotations

import io
import logging
import sys
import warnings
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from enum import IntEnum
from pathlib import Path
from typing import Annotated

import typer

from doc2md import __version__, api, batch
from doc2md.converters import get_converter
from doc2md.converters.pdf import Layout, Tables
from doc2md.exceptions import Doc2MdError, OutputExistsError
from doc2md.files import (
    FORMAT_BY_EXTENSION,
    default_optimized_path,
    default_output_path,
    is_markdown,
)
from doc2md.models import BatchItem, BatchReport, BatchStatus, PdfEngine, TokenizerName
from doc2md.tokenizer import DEFAULT_ENCODING, ENCODINGS, download_encoding

app = typer.Typer(
    name="doc2md",
    help="Convert documents into clean, AI-ready Markdown, locally.",
    no_args_is_help=True,
    # Users get one-line error messages from us, never Typer's rich tracebacks.
    pretty_exceptions_enable=False,
)

tokenizer_app = typer.Typer(no_args_is_help=True)
app.add_typer(tokenizer_app, name="tokenizer")


class ExitCode(IntEnum):
    """Process exit codes. Usage errors exit with 2, which Typer does by itself."""

    OK = 0
    ERROR = 1
    PARTIAL_FAILURE = 3
    """Some documents of a batch failed, but not all."""


OutputOption = Annotated[
    Path | None, typer.Option("--output", "-o", help="Where to write the Markdown.")
]
StdoutOption = Annotated[
    bool, typer.Option("--stdout", help="Print the Markdown instead of writing a file.")
]
ForceOption = Annotated[
    bool, typer.Option("--force", "-f", help="Overwrite the output file if it exists.")
]
ReportOption = Annotated[
    bool, typer.Option("--report", help="Show what the optimizer changed and removed.")
]
RawOption = Annotated[bool, typer.Option("--raw", help="Skip the optimizer.")]
PageMarkersOption = Annotated[
    bool,
    typer.Option("--page-markers/--no-page-markers", help="Mark where each PDF page starts."),
]
PdfEngineOption = Annotated[
    PdfEngine, typer.Option(help="PDF engine. 'auto' uses pymupdf if it is installed.")
]


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"doc2md {__version__}")
        raise typer.Exit


@app.callback()
def _root(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
    debug: Annotated[
        bool, typer.Option("--debug", help="Show full error details and library messages.")
    ] = False,
) -> None:
    """Convert documents into clean, AI-ready Markdown, locally."""
    if not debug:
        # Extraction libraries log harmless oddities in documents; ours are reported anyway.
        warnings.simplefilter("ignore")
        logging.getLogger().addHandler(logging.NullHandler())


@app.command("convert")
def _convert(
    ctx: typer.Context,
    file: Annotated[Path, typer.Argument(help="The document to convert.", show_default=False)],
    output: OutputOption = None,
    stdout: StdoutOption = False,
    raw: RawOption = False,
    force: ForceOption = False,
    report: ReportOption = False,
    pdf_engine: PdfEngineOption = "auto",
    page_markers: PageMarkersOption = True,
    pages: Annotated[str | None, typer.Option(help="PDF pages, for example 1,3-5.")] = None,
    layout: Annotated[Layout, typer.Option(help="PDF reading order and headings.")] = "standard",
    tables: Annotated[
        Tables, typer.Option(help="PDF table recognition and rendering.")
    ] = "standard",
    repair_hyphenation: Annotated[bool, typer.Option(help="Join split PDF words.")] = False,
    export_tables: Annotated[
        Path | None, typer.Option(help="Folder for PDF table CSV files.")
    ] = None,
    diagnostics: Annotated[
        bool, typer.Option(help="Report PDF extraction details per page.")
    ] = False,
) -> None:
    """Convert a document to Markdown.

    Writes a .md file next to the document unless told otherwise.
    """
    _only_one(("--output", output is not None), ("--stdout", stdout))
    _only_one(("--raw", raw), ("--report", report))
    with _errors_reported(ctx):
        if is_markdown(file):
            raise Doc2MdError("Already Markdown. Use 'doc2md optimize' to clean it up.", path=file)
        _progress(f"Converting {file.name}...")
        result = api.convert(
            file,
            output=None if stdout else output or default_output_path(file),
            overwrite=force,
            optimize=not raw,
            pdf_engine=pdf_engine,
            page_markers=page_markers,
            pages=pages,
            layout=layout,
            tables=tables,
            repair_hyphenation=repair_hyphenation,
            export_tables=export_tables,
            diagnostics=diagnostics,
        )
        if stdout:
            _print_data(result.markdown)
        _print_warnings(result.warnings)
        if diagnostics:
            for key, value in result.metadata.items():
                if key.startswith("pdf.page."):
                    _message(f"Page {key.removeprefix('pdf.page.')}: {value}")
        if report:
            _message(str(result.optimization))
        if result.output_path is not None:
            _message(f"Wrote {result.output_path}")


@app.command("batch")
def _batch(
    ctx: typer.Context,
    folder: Annotated[Path, typer.Argument(help="The folder with documents.", show_default=False)],
    output: Annotated[
        Path,
        typer.Option("--output", "-o", help="The folder to write to.", show_default=False),
    ],
    recursive: Annotated[
        bool, typer.Option("--recursive", "-r", help="Include subfolders.")
    ] = False,
    include: Annotated[
        list[str] | None,
        typer.Option(help="Only convert matching files, e.g. '*.pdf'. Can be repeated."),
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", "-f", help="Overwrite existing files, not skip them.")
    ] = False,
    fail_fast: Annotated[
        bool, typer.Option("--fail-fast", help="Stop at the first document that fails.")
    ] = False,
    raw: RawOption = False,
    pdf_engine: PdfEngineOption = "auto",
    page_markers: PageMarkersOption = True,
    as_json: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
) -> None:
    """Convert all documents in a folder.

    Keeps the subfolders, and continues when a document fails. Exits with 3 if some
    documents failed, and with 1 if all did.
    """

    def show(item: BatchItem, position: int, total: int) -> None:
        name = item.source.relative_to(folder)
        outcome = {
            BatchStatus.CONVERTED: f"-> {item.output_path}",
            BatchStatus.SKIPPED: f"skipped, {item.output_path} already exists",
            BatchStatus.FAILED: f"failed: {item.error}",
        }[item.status]
        color = typer.colors.RED if item.status is BatchStatus.FAILED else None
        typer.secho(f"[{position}/{total}] {name} {outcome}", err=True, fg=color)
        _print_warnings(item.warnings)

    with _errors_reported(ctx):
        result = batch.convert_batch(
            folder,
            output,
            recursive=recursive,
            include=include or (),
            overwrite=force,
            fail_fast=fail_fast,
            optimize=not raw,
            pdf_engine=pdf_engine,
            page_markers=page_markers,
            on_item=show,
        )
        if as_json:
            _print_data(f"{result.model_dump_json(indent=2)}\n")
        if not result.items:
            hint = "" if recursive else " Add --recursive to include subfolders."
            raise Doc2MdError(f"No documents to convert.{hint}", path=folder)
        _message(f"\n{result}")
        if result.skipped:
            _message("\nUse --force to overwrite existing files.")
        raise typer.Exit(_batch_exit_code(result))


def _batch_exit_code(report: BatchReport) -> ExitCode:
    if not report.failed:
        return ExitCode.OK
    return ExitCode.PARTIAL_FAILURE if report.converted or report.skipped else ExitCode.ERROR


@app.command("optimize")
def _optimize(
    ctx: typer.Context,
    file: Annotated[Path, typer.Argument(help="The Markdown file.", show_default=False)],
    output: OutputOption = None,
    in_place: Annotated[
        bool, typer.Option("--in-place", "-i", help="Replace the file itself.")
    ] = False,
    stdout: StdoutOption = False,
    force: ForceOption = False,
    report: ReportOption = False,
) -> None:
    """Clean up an existing Markdown file.

    Writes NAME.optimized.md next to the file unless told otherwise.
    """
    _only_one(("--output", output is not None), ("--in-place", in_place), ("--stdout", stdout))
    with _errors_reported(ctx):
        destination = None if stdout or in_place else output or default_optimized_path(file)
        result = api.optimize_file(file, output=destination, overwrite=force, in_place=in_place)
        if stdout:
            _print_data(result.markdown)
        _print_warnings(result.warnings)
        if report:
            _message(str(result.report))
        if in_place:
            written = result.output_path is not None
            _message(f"Updated {file}" if written else f"Nothing to change in {file}")
        elif destination is not None:
            _message(f"Wrote {destination}")


@app.command("analyze")
def _analyze(
    ctx: typer.Context,
    file: Annotated[
        Path, typer.Argument(help="A Markdown file or any document.", show_default=False)
    ],
    tokenizer: Annotated[
        TokenizerName,
        typer.Option(help="'heuristic' is less accurate but needs no downloaded data."),
    ] = "tiktoken",
    encoding: Annotated[
        str, typer.Option(help=f"tiktoken encoding: {', '.join(ENCODINGS)}.")
    ] = DEFAULT_ENCODING,
    pdf_engine: PdfEngineOption = "auto",
    as_json: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
) -> None:
    """Estimate tokens before and after optimization. Writes no files."""
    with _errors_reported(ctx):
        if not is_markdown(file):
            _progress(f"Converting {file.name}...")
        result = api.analyze(file, tokenizer=tokenizer, encoding=encoding, pdf_engine=pdf_engine)
        _print_data(f"{result.model_dump_json(indent=2) if as_json else result}\n")
        _print_warnings(result.warnings)


@app.command("formats")
def _formats(ctx: typer.Context) -> None:
    """List supported formats and the engine used for each."""
    with _errors_reported(ctx):
        for extension, doc_format in FORMAT_BY_EXTENSION.items():
            typer.echo(f"{extension:<8}{get_converter(doc_format).name}")


@tokenizer_app.callback()
def _tokenizer() -> None:
    """Manage the data used for token estimates."""


@tokenizer_app.command("download")
def _download(
    ctx: typer.Context,
    encoding: Annotated[
        str, typer.Option(help=f"Which encoding: {', '.join(ENCODINGS)}.")
    ] = DEFAULT_ENCODING,
) -> None:
    """Download tokenizer data once, so that token estimates work offline."""
    with _errors_reported(ctx):
        path = download_encoding(encoding)
        _message(f"Tokenizer '{encoding}' is ready: {path}")


def _only_one(*options: tuple[str, bool]) -> None:
    used = [name for name, is_used in options if is_used]
    if len(used) > 1:
        raise typer.BadParameter(f"{' and '.join(used)} cannot be used together.")


@contextmanager
def _errors_reported(ctx: typer.Context) -> Iterator[None]:
    """Turn exceptions into one-line messages, or let them through with ``--debug``."""
    try:
        yield
    except (typer.Exit, typer.Abort):
        raise
    except Exception as exc:
        # A closed pipe ("doc2md ... | head") is not an error; Typer handles it.
        if ctx.find_root().params.get("debug") or isinstance(exc, BrokenPipeError):
            raise
        if isinstance(exc, Doc2MdError):
            hint = " Use --force to overwrite it." if isinstance(exc, OutputExistsError) else ""
            text = f"{exc}{hint}"
        else:
            text = (
                f"Unexpected {type(exc).__name__}: {exc}. Add --debug after 'doc2md' for details."
            )
        typer.secho(f"Error: {text}", err=True, fg=typer.colors.RED)
        raise typer.Exit(ExitCode.ERROR) from None


def _print_data(text: str) -> None:
    # As bytes, because Windows would change line endings and fail on many characters.
    typer.echo(text.encode("utf-8", errors="replace"), nl=False)


def _message(text: str) -> None:
    typer.echo(text, err=True)


def _print_warnings(messages: Iterable[str]) -> None:
    for message in messages:
        typer.secho(f"Warning: {message}", err=True, fg=typer.colors.YELLOW)


def _progress(text: str) -> None:
    """Show that something is happening, but only to a person watching."""
    if sys.stderr.isatty():
        _message(text)


def main() -> None:
    """Console-script entry point."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            # Never fail because a file name can't be shown in the terminal's encoding.
            stream.reconfigure(errors="backslashreplace")
    app(prog_name="doc2md")
