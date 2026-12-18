"""Command-line interface.

Kept thin on purpose: it parses arguments, calls the library, and formats output.
Commands are added phase by phase (see PROJECT_SPEC.md §6).
"""

from __future__ import annotations

from typing import Annotated

import typer

from doc2md import __version__
from doc2md.exceptions import Doc2MdError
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
) -> None:
    """Convert documents into clean, AI-ready Markdown, locally."""


@tokenizer_app.callback()
def _tokenizer() -> None:
    """Manage the data used for token estimates."""


@tokenizer_app.command("download")
def _download(
    encoding: Annotated[
        str, typer.Option(help=f"Which encoding: {', '.join(ENCODINGS)}.")
    ] = DEFAULT_ENCODING,
) -> None:
    """Download tokenizer data once, so that token estimates work offline."""
    try:
        path = download_encoding(encoding)
    except Doc2MdError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"Tokenizer '{encoding}' is ready: {path}")


def main() -> None:
    """Console-script entry point."""
    app(prog_name="doc2md")
