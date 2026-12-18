"""The commands as a user sees them: files, output streams and exit codes."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from doc2md import OutputError, api, convert, optimize_file
from doc2md.cli import app


def run(*args: object) -> Result:
    return CliRunner().invoke(app, [str(arg) for arg in args])


@pytest.fixture
def pdf(samples: Path, tmp_path: Path) -> Path:
    return Path(shutil.copy(samples / "sample.pdf", tmp_path / "report.pdf"))


# --- convert -------------------------------------------------------------------------


def test_convert_writes_next_to_the_document(pdf: Path) -> None:
    result = run("convert", pdf)
    assert result.exit_code == 0
    assert result.stdout == ""
    assert "Wrote" in result.stderr
    assert pdf.with_suffix(".md").read_text(encoding="utf-8") == convert(pdf).markdown


def test_convert_to_chosen_file(pdf: Path, tmp_path: Path) -> None:
    assert run("convert", pdf, "-o", tmp_path / "new" / "r.md").exit_code == 0
    assert (tmp_path / "new" / "r.md").exists()
    assert not pdf.with_suffix(".md").exists()


def test_convert_needs_force_to_overwrite(pdf: Path) -> None:
    target = pdf.with_suffix(".md")
    target.write_text("mine")
    result = run("convert", pdf)
    assert result.exit_code == 1
    assert "Use --force" in result.stderr
    assert target.read_text() == "mine"
    assert run("convert", pdf, "--force").exit_code == 0
    assert target.read_text(encoding="utf-8") != "mine"


def test_convert_stdout_is_exactly_the_markdown(samples: Path, pdf: Path) -> None:
    result = run("convert", pdf, "--stdout")
    assert result.stdout_bytes == convert(pdf).markdown.encode()
    assert list(pdf.parent.iterdir()) == [pdf]
    # Warnings must not end up in the piped Markdown.
    result = run("convert", samples / "sample.docx", "--stdout")
    assert "Warning: 1 embedded image" in result.stderr
    assert "Warning" not in result.stdout


def test_convert_raw_and_page_markers(pdf: Path) -> None:
    raw = run("convert", pdf, "--stdout", "--raw").stdout
    assert raw == convert(pdf, optimize=False).markdown
    assert "<!-- page" not in run("convert", pdf, "--stdout", "--no-page-markers").stdout


def test_convert_report_lists_removed_text(pdf: Path) -> None:
    result = run("convert", pdf, "--report")
    assert "page 2: ACME Corp Confidential" in result.stderr


@pytest.mark.parametrize(
    "options",
    [("--stdout", "-o", "x.md"), ("--raw", "--report"), ("--pdf-engine", "nope")],
)
def test_wrong_usage_exits_with_2(pdf: Path, options: tuple[str, ...]) -> None:
    assert run("convert", pdf, *options).exit_code == 2
    assert list(pdf.parent.iterdir()) == [pdf]


# --- optimize ------------------------------------------------------------------------


def test_optimize_writes_a_second_file(tmp_path: Path) -> None:
    source = tmp_path / "notes.md"
    source.write_bytes(b"a\n\n\n\nb\n")
    assert run("optimize", source).exit_code == 0
    assert (tmp_path / "notes.optimized.md").read_bytes() == b"a\n\nb\n"
    assert source.read_bytes() == b"a\n\n\n\nb\n"


def test_optimize_in_place_only_writes_if_needed(tmp_path: Path) -> None:
    source = tmp_path / "notes.md"
    source.write_bytes(b"a\n\n\n\nb\n")
    assert "Updated" in run("optimize", source, "--in-place").stderr
    assert source.read_bytes() == b"a\n\nb\n"
    before = source.stat()
    result = run("optimize", source, "--in-place", "--report")
    assert "Nothing to change" in result.stderr
    assert "Nothing to optimize." in result.stderr
    assert source.stat().st_mtime_ns == before.st_mtime_ns
    assert source.stat().st_ino == before.st_ino


def test_optimize_in_place_refuses_a_guessed_encoding(tmp_path: Path) -> None:
    source = tmp_path / "old.md"
    data = "Le café est très bon.\n\n\n\nFin.\n".encode("cp1252")
    source.write_bytes(data)
    result = run("optimize", source, "--in-place")
    assert result.exit_code == 1
    assert "encoding had to be guessed" in result.stderr
    assert source.read_bytes() == data
    assert run("optimize", source, "--stdout").stdout == "Le café est très bon.\n\nFin.\n"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions and symlinks")
def test_optimize_in_place_keeps_symlink_and_permissions(tmp_path: Path) -> None:
    real = tmp_path / "real.md"
    real.write_bytes(b"a\n\n\n\nb\n")
    real.chmod(0o600)
    link = tmp_path / "link.md"
    link.symlink_to(real)
    assert run("optimize", link, "--in-place").exit_code == 0
    assert link.is_symlink()
    assert real.read_bytes() == b"a\n\nb\n"
    assert real.stat().st_mode & 0o777 == 0o600


def test_optimize_file_from_python(tmp_path: Path) -> None:
    source = tmp_path / "notes.md"
    source.write_bytes(b"a\n\n\n\nb\n")
    assert optimize_file(source).output_path is None
    assert source.read_bytes() == b"a\n\n\n\nb\n"
    target = tmp_path / "clean.md"
    assert optimize_file(source, output=target).output_path == target
    with pytest.raises(OutputError):
        optimize_file(source, output=target)
    with pytest.raises(ValueError, match="in_place"):
        optimize_file(source, output=target, in_place=True)


def test_optimize_rejects_documents_and_missing_files(pdf: Path) -> None:
    assert "Not a Markdown file" in run("optimize", pdf).stderr
    assert "File not found" in run("optimize", pdf.with_name("none.md")).stderr
    assert "doc2md optimize" in run("convert", pdf.with_name("none.md")).stderr


# --- analyze and formats -------------------------------------------------------------


def test_analyze(pdf: Path) -> None:
    result = run("analyze", pdf, "--tokenizer", "heuristic")
    assert result.exit_code == 0
    assert "Token reduction:" in result.stdout
    assert list(pdf.parent.iterdir()) == [pdf]


def test_analyze_json_is_valid_even_with_warnings(samples: Path) -> None:
    result = run("analyze", samples / "sample.docx", "--tokenizer", "heuristic", "--json")
    assert json.loads(result.stdout)["tokenizer"] == "heuristic"
    assert "Warning" in result.stderr


def test_formats() -> None:
    result = run("formats")
    assert result.exit_code == 0
    assert ".xlsx   openpyxl" in result.stdout


# --- errors --------------------------------------------------------------------------


def test_unexpected_errors_are_one_line_unless_debugging(
    pdf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object, **__: object) -> None:
        raise ZeroDivisionError("oops")

    monkeypatch.setattr(api, "convert", fail)
    result = run("convert", pdf)
    assert result.exit_code == 1
    assert result.stderr.count("\n") == 1
    assert "Unexpected ZeroDivisionError: oops" in result.stderr
    assert isinstance(run("--debug", "convert", pdf).exception, ZeroDivisionError)


def test_real_process_with_a_non_unicode_terminal(samples: Path, tmp_path: Path) -> None:
    source = Path(shutil.copy(samples / "sample.docx", tmp_path / "日本.docx"))
    proc = subprocess.run(
        [sys.executable, "-m", "doc2md", "convert", str(source), "--stdout"],
        capture_output=True,
        check=False,
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == convert(source).markdown.encode()
