"""Converting folders: traversal, output names, failure isolation and exit codes."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from doc2md import (
    BatchItem,
    BatchStatus,
    InputError,
    InputFileNotFoundError,
    MissingDependencyError,
    OutputError,
    api,
    convert,
    convert_batch,
)
from doc2md.cli import app
from doc2md.converters import pymupdf as pymupdf_module

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions and symlinks")


def run(*args: object) -> Result:
    return CliRunner().invoke(app, ["batch", *(str(arg) for arg in args)])


def tree(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def write(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"text of {name}\n", encoding="utf-8")


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    folder = tmp_path / "docs"
    folder.mkdir()
    return folder


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "out"


# --- traversal and names -------------------------------------------------------------


def test_every_format_matches_a_single_conversion(samples: Path, out: Path) -> None:
    report = convert_batch(samples, out)
    assert report.failed == 0
    assert report.converted == len(report.items) >= 8
    for item in report.items:
        assert item.output_path is not None
        expected = convert(item.source)
        assert item.output_path.read_bytes() == expected.markdown.encode()
        assert item.warnings == expected.warnings


def test_subfolders_are_mirrored_only_when_recursive(docs: Path, out: Path) -> None:
    write(docs, "a.txt", "sub/b.txt", "sub/deep/c.txt")
    assert convert_batch(docs, out).converted == 1
    assert tree(out) == ["a.md"]
    assert convert_batch(docs, out, recursive=True).skipped == 1
    assert tree(out) == ["a.md", "sub/b.md", "sub/deep/c.md"]


def test_hidden_and_lock_files_are_ignored(docs: Path, out: Path) -> None:
    write(docs, "a.txt", ".secret.txt", "~$report.docx", ".git/config.txt", "photo.jpg")
    report = convert_batch(docs, out, recursive=True)
    assert tree(out) == ["a.md"]
    assert report.unsupported == (docs / "photo.jpg",)


def test_output_inside_the_source_is_not_searched(docs: Path) -> None:
    write(docs, "a.txt", "out/old.txt")
    report = convert_batch(docs, docs / "out", recursive=True)
    assert [item.source for item in report.items] == [docs / "a.txt"]


def test_writing_next_to_the_documents(docs: Path) -> None:
    write(docs, "a.txt", "sub/b.txt")
    assert convert_batch(docs, docs, recursive=True).converted == 2
    assert tree(docs) == ["a.md", "a.txt", "sub/b.md", "sub/b.txt"]


def test_clashing_names_keep_their_extension(docs: Path, out: Path) -> None:
    # "r.txt.csv" would become "r.txt.md", which "r.txt" needs after its own clash.
    write(docs, "r.txt", "R.csv", "r.txt.csv", "other.txt")
    assert convert_batch(docs, out).converted == 4
    assert tree(out) == ["R.csv.md", "other.md", "r.txt.csv.md", "r.txt.md"]
    assert (out / "r.txt.md").read_text(encoding="utf-8") == "text of r.txt\n"


def test_include_filters_but_does_not_change_names(docs: Path, out: Path) -> None:
    write(docs, "r.txt", "r.csv", "x.htm", "sub/y.TXT", "z.doc")
    report = convert_batch(docs, out, recursive=True, include="*.txt")
    assert tree(out) == ["r.txt.md", "sub/y.md"]
    assert report.unsupported == ()
    convert_batch(docs, out, recursive=True, include=["sub/*", "x*"])
    assert tree(out) == ["r.txt.md", "sub/y.md", "x.md"]


@posix_only
def test_symlinks(docs: Path, out: Path, tmp_path: Path) -> None:
    write(tmp_path / "elsewhere", "e.txt")
    write(docs, "sub/a.txt")
    (docs / "linked").symlink_to(tmp_path / "elsewhere")
    (docs / "file.txt").symlink_to(tmp_path / "elsewhere" / "e.txt")
    out.mkdir()
    (out / "sub").symlink_to(tmp_path / "elsewhere")
    report = convert_batch(docs, out, recursive=True)
    assert [(i.source.name, i.status.value) for i in report.items] == [
        ("file.txt", "converted"),
        ("a.txt", "failed"),
    ]
    assert "outside the output folder" in (report.items[1].error or "")
    assert tree(tmp_path / "elsewhere") == ["e.txt"]


@posix_only
def test_two_names_for_one_output_file_never_overwrite(docs: Path, out: Path) -> None:
    # Stands in for a file system where both names are the same file.
    write(docs, "a.txt", "b.txt")
    write(out, "a.md")
    os.link(out / "a.md", out / "b.md")
    calls = []

    def write_in_place(dest: Path, text: str, *, overwrite: bool = False) -> Path:
        calls.append(overwrite)
        dest.write_text(text, encoding="utf-8")
        return dest

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("doc2md.api.write_text_atomic", write_in_place)
        report = convert_batch(docs, out, overwrite=True)
    assert calls == [True]
    assert report.failed == 1
    assert "already written for another document" in (report.items[1].error or "")
    assert (out / "a.md").read_text(encoding="utf-8") == "text of a.txt\n"


# --- failures ------------------------------------------------------------------------


def test_one_bad_file_does_not_stop_the_rest(samples: Path, docs: Path, out: Path) -> None:
    write(docs, "a.txt", "broken.pdf", "z.txt")
    shutil.copy(samples / "sample.pdf", docs / "good.pdf")
    report = convert_batch(docs, out)
    assert (report.converted, report.failed) == (3, 1)
    assert tree(out) == ["a.md", "good.md", "z.md"]
    failed = report.items[1]
    assert failed == BatchItem(
        source=docs / "broken.pdf",
        status=BatchStatus.FAILED,
        error="File does not look like a PDF (no %PDF header).",
    )


def test_unexpected_errors_are_isolated_and_logged(
    docs: Path, out: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    write(docs, "a.txt", "b.txt")
    real = api.convert

    def flaky(source: Path, **options: object) -> object:
        if source.name == "a.txt":
            raise ZeroDivisionError("oops")
        return real(source, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(api, "convert", flaky)
    report = convert_batch(docs, out)
    assert report.items[0].error == "Unexpected ZeroDivisionError: oops"
    assert report.converted == 1
    assert "Traceback" in caplog.text


def test_fail_fast_reports_what_was_not_attempted(docs: Path, out: Path) -> None:
    write(docs, "a.txt", "b.pdf", "c.txt", "d.txt")
    report = convert_batch(docs, out, fail_fast=True)
    assert (report.converted, report.failed, report.not_attempted) == (1, 1, 2)
    assert tree(out) == ["a.md"]


@posix_only
def test_unreadable_folder_is_a_failure(docs: Path, out: Path) -> None:
    write(docs, "a.txt", "locked/b.txt")
    (docs / "locked").chmod(0)
    try:
        if os.access(docs / "locked", os.R_OK):
            pytest.skip("running as root")
        report = convert_batch(docs, out, recursive=True)
    finally:
        (docs / "locked").chmod(0o700)
    assert (report.converted, report.failed) == (1, 1)
    assert report.items[0].source == docs / "locked"
    assert "Cannot read folder" in (report.items[0].error or "")


def test_wrong_folders(docs: Path, out: Path) -> None:
    write(docs, "a.txt")
    with pytest.raises(InputFileNotFoundError):
        convert_batch(docs / "none", out)
    with pytest.raises(InputError, match="Not a folder"):
        convert_batch(docs / "a.txt", out)
    with pytest.raises(OutputError, match="not a folder"):
        convert_batch(docs, docs / "a.txt")


def test_missing_engine_is_reported_once(
    samples: Path, docs: Path, out: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pymupdf_module, "find_spec", lambda _: None)
    write(docs, "a.txt")
    assert convert_batch(docs, out, pdf_engine="pymupdf").converted == 1
    shutil.copy(samples / "sample.pdf", docs)
    with pytest.raises(MissingDependencyError):
        convert_batch(docs, out, pdf_engine="pymupdf")


# --- command line --------------------------------------------------------------------


def test_cli_partial_failure(docs: Path, out: Path) -> None:
    write(docs, "a.txt", "b.pdf", "c.jpg")
    result = run(docs, "-o", out)
    assert result.exit_code == 3
    assert result.stdout == ""
    assert "[1/2] a.txt -> " in result.stderr
    assert "[2/2] b.pdf failed: File does not look like a PDF" in result.stderr
    assert "1  converted\n     1  failed\n     1  ignored" in result.stderr
    assert "Failed:\n" in result.stderr


def test_cli_all_failed_or_nothing_found(docs: Path, out: Path) -> None:
    result = run(docs, "-o", out)
    assert result.exit_code == 1
    assert "Add --recursive" in result.stderr
    write(docs, "b.pdf")
    assert run(docs, "-o", out).exit_code == 1
    assert not out.exists()


def test_cli_skips_existing_files_without_force(docs: Path, out: Path) -> None:
    write(docs, "a.txt")
    write(out, "a.md")
    result = run(docs, "-o", out)
    assert result.exit_code == 0
    assert "Use --force" in result.stderr
    assert (out / "a.md").read_text(encoding="utf-8") == "text of a.md\n"
    assert run(docs, "-o", out, "--force").exit_code == 0
    assert (out / "a.md").read_text(encoding="utf-8") == "text of a.txt\n"


def test_cli_options_reach_the_conversion(samples: Path, out: Path) -> None:
    result = run(samples, "-o", out, "--include", "sample.pdf", "--raw", "--no-page-markers")
    assert result.exit_code == 0
    expected = convert(samples / "sample.pdf", optimize=False, page_markers=False)
    assert (out / "sample.pdf.md").read_bytes() == expected.markdown.encode()


def test_cli_json_is_valid_despite_warnings_and_failures(
    samples: Path, docs: Path, out: Path
) -> None:
    shutil.copy(samples / "sample.docx", docs)
    write(docs, "b.pdf")
    result = run(docs, "-o", out, "--json")
    assert result.exit_code == 3
    data = json.loads(result.stdout)
    assert (data["converted"], data["failed"]) == (1, 1)
    assert data["items"][0]["status"] == "failed"
    assert "Warning" in result.stderr


def test_cli_needs_an_output_folder(docs: Path) -> None:
    assert run(docs).exit_code == 2
