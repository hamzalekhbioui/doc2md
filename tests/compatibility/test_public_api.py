"""The 0.1.0 import surface and call patterns must survive additive changes."""

from __future__ import annotations

from inspect import Parameter, signature

import pytest

import doc2md

EXPORTS = [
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

# Literal defaults are independent of any future changes to the library constants.
CONVERSION = {
    "overwrite": False,
    "optimize": True,
    "pdf_engine": "auto",
    "page_markers": True,
    "max_file_size": 209715200,
}


def test_package_exports() -> None:
    assert set(EXPORTS) <= set(doc2md.__all__)
    for name in EXPORTS:
        assert hasattr(doc2md, name), name


@pytest.mark.parametrize(
    ("name", "required", "defaults"),
    [
        ("convert", ("source",), {"output": None, **CONVERSION}),
        (
            "convert_batch",
            ("source", "output"),
            {**CONVERSION, "recursive": False, "include": (), "fail_fast": False, "on_item": None},
        ),
        ("optimize", ("markdown",), {}),
        (
            "optimize_file",
            ("source",),
            {"output": None, "overwrite": False, "in_place": False, "max_file_size": 209715200},
        ),
        (
            "analyze",
            ("source",),
            {
                "tokenizer": "tiktoken",
                "encoding": "o200k_base",
                "pdf_engine": "auto",
                "max_file_size": 209715200,
            },
        ),
    ],
)
def test_call_contract(name: str, required: tuple[str, ...], defaults: dict[str, object]) -> None:
    contract = signature(getattr(doc2md, name))
    # Binding catches new mandatory arguments. Both positional and named callers exist.
    assert tuple(contract.bind(*required).arguments) == required
    contract.bind(**dict.fromkeys(required), **defaults)
    for key, value in defaults.items():
        parameter = contract.parameters[key]
        assert parameter.kind == Parameter.KEYWORD_ONLY
        assert parameter.default == value
