from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from doc2md import (
    FileTooLargeError,
    InputFileNotFoundError,
    TokenizerUnavailableError,
    UnsupportedFormatError,
    analyze,
    convert,
)
from doc2md.cli import app


class CharacterCounter:
    """A user-supplied tokenizer: one token per character."""

    name = "characters"

    def count(self, text: str) -> int:
        return len(text)


def test_analyze_document_compares_raw_and_optimized(samples: Path) -> None:
    source = samples / "sample.pdf"
    report = analyze(source, tokenizer=CharacterCounter())
    result = convert(source)
    assert report.tokenizer == "characters"
    assert report.source_bytes == source.stat().st_size
    assert report.original.tokens == len(result.raw_markdown)
    assert report.optimized.tokens == len(result.markdown)
    assert report.optimized.size_bytes == len(result.markdown.encode())
    assert report.saved_tokens == len(result.raw_markdown) - len(result.markdown) > 0


def test_analyze_markdown_file(tmp_path: Path) -> None:
    source = tmp_path / "notes.md"
    source.write_bytes(b"a\n\n\n\n\n\n\nb\n")
    report = analyze(source, tokenizer=CharacterCounter())
    assert (report.original.tokens, report.optimized.tokens) == (10, 5)
    assert report.reduction_percent == 50.0
    assert source.read_bytes() == b"a\n\n\n\n\n\n\nb\n"


def test_nothing_to_save_is_reported_as_zero(tmp_path: Path) -> None:
    source = tmp_path / "clean.md"
    source.write_bytes(b"# Title\n\nText.\n")
    assert analyze(source, tokenizer="heuristic").reduction_percent == 0.0
    source.write_bytes(b"")
    assert analyze(source, tokenizer="heuristic").reduction_percent == 0.0


def test_conversion_warnings_are_passed_on(samples: Path) -> None:
    report = analyze(samples / "sample.docx", tokenizer="heuristic")
    assert any("image" in warning for warning in report.warnings)


def test_report_text_and_json(samples: Path) -> None:
    report = analyze(samples / "sample.pdf", tokenizer="heuristic")
    text = str(report)
    assert text.startswith("sample.pdf (")
    assert f"{report.reduction_percent:.1f}%" in text
    assert "Estimated with heuristic. Other models count differently." in text
    data = json.loads(report.model_dump_json())
    assert data["saved_tokens"] == report.saved_tokens
    assert data["reduction_percent"] == report.reduction_percent


def test_missing_tokenizer_data_fails_before_converting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path / "empty"))
    with pytest.raises(TokenizerUnavailableError):
        analyze(tmp_path / "does-not-exist.pdf")


def test_bad_inputs(tmp_path: Path) -> None:
    with pytest.raises(InputFileNotFoundError):
        analyze(tmp_path / "none.md", tokenizer="heuristic")
    (tmp_path / "x.rtf").touch()
    with pytest.raises(UnsupportedFormatError):
        analyze(tmp_path / "x.rtf", tokenizer="heuristic")
    (tmp_path / "big.md").write_text("x" * 100)
    with pytest.raises(FileTooLargeError, match=r"big\.md"):
        analyze(tmp_path / "big.md", tokenizer="heuristic", max_file_size=10)


def test_download_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("doc2md.cli.download_encoding", lambda name: tmp_path / name)
    result = CliRunner().invoke(app, ["tokenizer", "download"])
    assert result.exit_code == 0
    assert "o200k_base" in result.output


def test_download_command_reports_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    result = CliRunner().invoke(app, ["tokenizer", "download", "--encoding", "nope"])
    assert result.exit_code == 1
    assert "Unknown encoding 'nope'" in result.output
