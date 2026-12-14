"""Command-line interface.

Kept thin on purpose: it parses arguments, calls the library, and formats output.
Commands are added phase by phase (see PROJECT_SPEC.md §6).
"""

from __future__ import annotations

from typing import Annotated

import typer

from doc2md import __version__

app = typer.Typer(
    name="doc2md",
    help="Convert documents into clean, AI-ready Markdown, locally.",
    no_args_is_help=True,
    # Users get one-line error messages from us, never Typer's rich tracebacks.
    pretty_exceptions_enable=False,
)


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


def main() -> None:
    """Console-script entry point."""
    app(prog_name="doc2md")
