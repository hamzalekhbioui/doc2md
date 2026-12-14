"""Exception hierarchy for doc2md.

Every error doc2md raises on purpose derives from :class:`Doc2MdError`, so callers can
catch a single type. Messages are written for end users: the CLI prints ``str(error)``
as-is and only shows tracebacks when asked to.
"""

from __future__ import annotations

from pathlib import Path


class Doc2MdError(Exception):
    """Base class for all doc2md errors.

    Attributes:
        message: Human-readable description, without the path.
        path: The file the error relates to, if any.
    """

    def __init__(self, message: str, *, path: Path | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.path = path

    def __str__(self) -> str:
        return f"{self.path}: {self.message}" if self.path is not None else self.message


# --- input -----------------------------------------------------------------


class InputError(Doc2MdError):
    """The input file cannot be used (missing, unreadable, wrong type, ...)."""


class InputFileNotFoundError(InputError):
    """The input path does not exist."""


class UnsupportedFormatError(InputError):
    """The file extension is not one doc2md can convert."""


class FileTooLargeError(InputError):
    """The input file exceeds the configured size limit."""


class FormatMismatchError(InputError):
    """The file content does not match its extension (e.g. a ``.pdf`` that is HTML)."""


# --- conversion ------------------------------------------------------------


class ConversionError(Doc2MdError):
    """A converter failed to turn the document into Markdown."""


class CorruptDocumentError(ConversionError):
    """The document is damaged or truncated."""


class MissingDependencyError(ConversionError):
    """An optional dependency needed for this conversion is not installed."""


# --- later pipeline stages -------------------------------------------------


class OptimizationIntegrityError(Doc2MdError):
    """The optimizer removed content it did not record as removed.

    This signals a bug in an optimization pass; the optimized output is discarded
    rather than risking silent data loss.
    """


class TokenizerUnavailableError(Doc2MdError):
    """The tokenizer cannot run (e.g. its data has not been downloaded)."""


# --- output ----------------------------------------------------------------


class OutputError(Doc2MdError):
    """The Markdown output could not be written."""


class OutputExistsError(OutputError):
    """The output file already exists and overwriting was not allowed."""
