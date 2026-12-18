"""Each sample document must convert to exactly the reviewed Markdown in ``golden/``.

``NAME.md`` is the raw converter output, ``NAME.optimized.md`` the final result.

After an intended change: ``uv run pytest --update-golden``, then review the diff.
"""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

import pytest

from doc2md import convert
from doc2md.models import PdfEngine

GOLDEN = Path(__file__).parent / "golden"
needs_pymupdf = pytest.mark.skipif(
    find_spec("pymupdf4llm") is None, reason="optional 'pymupdf' extra not installed"
)


@pytest.mark.parametrize(
    ("extension", "engine"),
    [
        ("docx", "auto"),
        ("xlsx", "auto"),
        ("pptx", "auto"),
        ("html", "auto"),
        ("txt", "auto"),
        ("csv", "auto"),
        ("json", "auto"),
        ("pdf", "markitdown"),
        pytest.param("pdf", "pymupdf", marks=needs_pymupdf),
    ],
)
def test_golden(
    samples: Path, request: pytest.FixtureRequest, extension: str, engine: PdfEngine
) -> None:
    result = convert(samples / f"sample.{extension}", pdf_engine=engine)
    name = f"{extension}-{engine}" if extension == "pdf" else extension
    warnings = "".join(f"\n[warning] {w}" for w in result.warnings)
    for expected, actual in (
        (GOLDEN / f"{name}.md", result.raw_markdown + warnings),
        (GOLDEN / f"{name}.optimized.md", result.markdown),
    ):
        if request.config.getoption("--update-golden"):
            expected.write_text(actual, encoding="utf-8", newline="\n")
        assert actual == expected.read_text(encoding="utf-8")
