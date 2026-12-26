"""Exercise legacy spellings through the CLI parser, including short aliases."""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path

import pytest
from typer.testing import CliRunner

from doc2md.cli import app


def test_formats_and_default_pdf_engine() -> None:
    result = CliRunner().invoke(app, ["formats"])
    assert result.exit_code == 0
    engines = dict(line.split() for line in result.stdout.splitlines())
    expected = {
        ".pdf": "pymupdf" if find_spec("pymupdf4llm") else "markitdown",
        ".docx": "markitdown",
        ".pptx": "markitdown",
        ".html": "markitdown",
        ".htm": "markitdown",
        ".xlsx": "openpyxl",
        ".csv": "text",
        ".txt": "text",
        ".json": "text",
    }
    assert expected.items() <= engines.items()


@pytest.mark.parametrize(
    ("args", "code"),
    [
        ("convert notes.txt --stdout --report", 0),
        ("convert notes.txt --raw --output copy.md -f --page-markers --pdf-engine auto", 0),
        ("convert missing.txt --stdout", 1),
        ("convert notes.txt --raw --report", 2),
        ("optimize copy.md --output notes.md -f", 0),
        ("optimize copy.md -i --report", 0),
        ("optimize copy.md --stdout --in-place", 2),
        ("batch . --output out -r -f --fail-fast --include *.txt --pdf-engine auto", 0),
        ("batch . -o out --recursive --force --include *.txt --page-markers", 0),
        ("batch . -o out --recursive --include *.pdf", 1),
        ("batch . -o out --raw --no-page-markers", 3),
        ("analyze notes.txt --encoding o200k_base --tokenizer heuristic --pdf-engine auto", 0),
        ("tokenizer download --encoding unknown", 1),
    ],
)
def test_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: str, code: int) -> None:
    monkeypatch.chdir(tmp_path)
    Path("notes.txt").write_bytes(b"a\n\n\n\nb\n")
    Path("copy.md").write_bytes(b"old\n")
    Path("broken.pdf").write_bytes(b"wrong signature")
    result = CliRunner().invoke(app, args.split())
    assert result.exit_code == code, result.stderr
    if "--stdout" in args and code == 0:
        assert result.stdout_bytes == b"a\n\nb\n"
        assert "2  blank line" in result.stderr
    elif not args.startswith("analyze"):
        assert result.stdout == ""
