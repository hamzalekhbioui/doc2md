"""doc2md: convert documents into clean, AI-ready Markdown, locally."""

from doc2md.api import analyze, convert, optimize_file
from doc2md.exceptions import (
    ConversionError,
    CorruptDocumentError,
    Doc2MdError,
    FileTooLargeError,
    FormatMismatchError,
    InputError,
    InputFileNotFoundError,
    MissingDependencyError,
    OptimizationIntegrityError,
    OutputError,
    OutputExistsError,
    TokenizerUnavailableError,
    UnsupportedFormatError,
)
from doc2md.models import (
    ConversionResult,
    ConvertOptions,
    DocumentFormat,
    OptimizationReport,
    OptimizationRule,
    OptimizedMarkdown,
    TokenReport,
)
from doc2md.optimizer import optimize

__version__ = "0.1.0.dev0"

__all__ = [
    "ConversionError",
    "ConversionResult",
    "ConvertOptions",
    "CorruptDocumentError",
    "Doc2MdError",
    "DocumentFormat",
    "FileTooLargeError",
    "FormatMismatchError",
    "InputError",
    "InputFileNotFoundError",
    "MissingDependencyError",
    "OptimizationIntegrityError",
    "OptimizationReport",
    "OptimizationRule",
    "OptimizedMarkdown",
    "OutputError",
    "OutputExistsError",
    "TokenReport",
    "TokenizerUnavailableError",
    "UnsupportedFormatError",
    "__version__",
    "analyze",
    "convert",
    "optimize",
    "optimize_file",
]
