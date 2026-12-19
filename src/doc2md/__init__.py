"""doc2md: convert documents into clean, AI-ready Markdown, locally."""

from doc2md.api import analyze, convert, optimize_file
from doc2md.batch import convert_batch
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
    BatchItem,
    BatchReport,
    BatchStatus,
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
    "BatchItem",
    "BatchReport",
    "BatchStatus",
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
    "convert_batch",
    "optimize",
    "optimize_file",
]
