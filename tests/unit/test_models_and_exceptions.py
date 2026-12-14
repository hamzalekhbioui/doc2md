from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

import doc2md
from doc2md.exceptions import (
    ConversionError,
    CorruptDocumentError,
    Doc2MdError,
    InputError,
    InputFileNotFoundError,
    OutputError,
    OutputExistsError,
)
from doc2md.models import (
    DEFAULT_MAX_FILE_SIZE,
    ConversionResult,
    ConvertOptions,
    DocumentFormat,
)


def test_convert_options_defaults() -> None:
    opts = ConvertOptions()
    assert opts.optimize is True
    assert opts.pdf_engine == "auto"
    assert opts.page_markers is True
    assert opts.max_file_size == DEFAULT_MAX_FILE_SIZE


@pytest.mark.parametrize(
    "kwargs",
    [
        {"pdf_engine": "pdfplumber"},
        {"max_file_size": 0},
        {"unknown_option": True},
    ],
)
def test_convert_options_rejects_invalid(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ConvertOptions.model_validate(kwargs)


def test_convert_options_are_immutable() -> None:
    opts = ConvertOptions()
    with pytest.raises(ValidationError):
        opts.optimize = False  # type: ignore[misc]


def test_conversion_result_round_trips_through_json() -> None:
    result = ConversionResult(
        source=Path("spec.pdf"),
        format=DocumentFormat.PDF,
        converter="markitdown",
        markdown="# Spec\n",
        raw_markdown="# Spec\n\n\n",
        optimized=True,
        page_count=3,
        warnings=("possibly scanned",),
    )
    restored = ConversionResult.model_validate_json(result.model_dump_json())
    assert restored == result
    assert restored.output_path is None


def test_exception_str_includes_path() -> None:
    err = InputFileNotFoundError("File not found.", path=Path("a.pdf"))
    assert str(err) == "a.pdf: File not found."
    assert err.message == "File not found."


def test_exception_str_without_path() -> None:
    assert str(Doc2MdError("boom")) == "boom"


@pytest.mark.parametrize(
    ("exc", "parent"),
    [
        (InputFileNotFoundError, InputError),
        (CorruptDocumentError, ConversionError),
        (OutputExistsError, OutputError),
        (InputError, Doc2MdError),
        (ConversionError, Doc2MdError),
        (OutputError, Doc2MdError),
    ],
)
def test_exception_hierarchy(exc: type[Exception], parent: type[Exception]) -> None:
    assert issubclass(exc, parent)


def test_public_api_exports_resolve() -> None:
    for name in doc2md.__all__:
        assert hasattr(doc2md, name), name
