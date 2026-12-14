from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

import pytest

from doc2md.exceptions import (
    CorruptDocumentError,
    FileTooLargeError,
    FormatMismatchError,
    InputError,
    InputFileNotFoundError,
    OutputError,
    OutputExistsError,
    UnsupportedFormatError,
)
from doc2md.files import (
    default_output_path,
    detect_format,
    supported_extensions,
    validate_input,
    write_text_atomic,
)
from doc2md.models import DocumentFormat

MINIMAL_PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def make_ooxml(path: Path, main_part: str) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(main_part, "<root/>")
    return path


# --- detect_format -----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("a.pdf", DocumentFormat.PDF),
        ("a.PDF", DocumentFormat.PDF),
        ("a.docx", DocumentFormat.DOCX),
        ("a.xlsx", DocumentFormat.XLSX),
        ("a.pptx", DocumentFormat.PPTX),
        ("a.html", DocumentFormat.HTML),
        ("a.htm", DocumentFormat.HTML),
        ("a.txt", DocumentFormat.TXT),
        ("a.csv", DocumentFormat.CSV),
        ("a.json", DocumentFormat.JSON),
        ("archive.tar.pdf", DocumentFormat.PDF),
    ],
)
def test_detect_format(name: str, expected: DocumentFormat) -> None:
    assert detect_format(Path(name)) is expected


@pytest.mark.parametrize("name", ["a.doc", "a.md", "Makefile", "a.pdf.bak"])
def test_detect_format_rejects_unsupported(name: str) -> None:
    with pytest.raises(UnsupportedFormatError, match=r"Supported extensions: \.csv"):
        detect_format(Path(name))


def test_every_format_has_an_extension() -> None:
    covered = {detect_format(Path(f"x{ext}")) for ext in supported_extensions()}
    assert covered == set(DocumentFormat)


# --- validate_input ----------------------------------------------------------


def test_valid_pdf(tmp_path: Path) -> None:
    pdf = tmp_path / "spec.pdf"
    pdf.write_bytes(MINIMAL_PDF)
    result = validate_input(pdf)
    assert result.format is DocumentFormat.PDF
    assert result.size == len(MINIMAL_PDF)
    assert result.path.is_absolute()


def test_pdf_header_may_follow_leading_bytes(tmp_path: Path) -> None:
    pdf = tmp_path / "junk-prefix.pdf"
    pdf.write_bytes(b"\x00" * 100 + MINIMAL_PDF)
    assert validate_input(pdf).format is DocumentFormat.PDF


@pytest.mark.parametrize(
    ("ext", "part"),
    [
        (".docx", "word/document.xml"),
        (".xlsx", "xl/workbook.xml"),
        (".pptx", "ppt/presentation.xml"),
    ],
)
def test_valid_ooxml(tmp_path: Path, ext: str, part: str) -> None:
    doc = make_ooxml(tmp_path / f"doc{ext}", part)
    assert validate_input(doc).format.value == ext[1:]


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(InputFileNotFoundError):
        validate_input(tmp_path / "nope.pdf")


def test_directory_is_rejected(tmp_path: Path) -> None:
    folder = tmp_path / "folder.pdf"
    folder.mkdir()
    with pytest.raises(InputError, match="Not a regular file"):
        validate_input(folder)


def test_unsupported_extension(tmp_path: Path) -> None:
    f = tmp_path / "notes.rtf"
    f.write_text("{\\rtf1}")
    with pytest.raises(UnsupportedFormatError):
        validate_input(f)


def test_too_large(tmp_path: Path) -> None:
    f = tmp_path / "big.txt"
    f.write_text("x" * 2048)
    with pytest.raises(FileTooLargeError, match=r"2\.0 KiB, above the 1\.0 KiB limit"):
        validate_input(f, max_size=1024)


def test_empty_text_file_is_allowed(tmp_path: Path) -> None:
    f = tmp_path / "empty.txt"
    f.touch()
    assert validate_input(f).size == 0


@pytest.mark.parametrize("ext", [".pdf", ".docx"])
def test_empty_binary_file_is_rejected(tmp_path: Path, ext: str) -> None:
    f = tmp_path / f"empty{ext}"
    f.touch()
    with pytest.raises(InputError, match="empty"):
        validate_input(f)


def test_pdf_that_is_really_html(tmp_path: Path) -> None:
    f = tmp_path / "fake.pdf"
    f.write_text("<html><body>not a pdf</body></html>")
    with pytest.raises(FormatMismatchError, match="PDF"):
        validate_input(f)


def test_docx_that_is_actually_a_workbook(tmp_path: Path) -> None:
    doc = make_ooxml(tmp_path / "renamed.docx", "xl/workbook.xml")
    with pytest.raises(FormatMismatchError, match=r"word/document\.xml"):
        validate_input(doc)


def test_docx_that_is_plain_text(tmp_path: Path) -> None:
    f = tmp_path / "plain.docx"
    f.write_text("hello")
    with pytest.raises(FormatMismatchError, match="not a ZIP"):
        validate_input(f)


def test_legacy_office_file(tmp_path: Path) -> None:
    f = tmp_path / "old.docx"
    f.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)
    with pytest.raises(FormatMismatchError, match="legacy binary Office"):
        validate_input(f)


def test_truncated_ooxml(tmp_path: Path) -> None:
    doc = make_ooxml(tmp_path / "full.docx", "word/document.xml")
    truncated = tmp_path / "truncated.docx"
    truncated.write_bytes(doc.read_bytes()[:40])
    with pytest.raises(CorruptDocumentError):
        validate_input(truncated)


def test_binary_content_in_text_format(tmp_path: Path) -> None:
    f = tmp_path / "data.csv"
    f.write_bytes(b"a,b\n\x00\x01\x02")
    with pytest.raises(FormatMismatchError, match="binary"):
        validate_input(f)


def test_utf16_text_is_not_mistaken_for_binary(tmp_path: Path) -> None:
    f = tmp_path / "wide.txt"
    f.write_text("héllo 日本語", encoding="utf-16")  # writes a BOM
    assert validate_input(f).format is DocumentFormat.TXT


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlink_uses_link_name_for_format(tmp_path: Path) -> None:
    target = tmp_path / "blob"
    target.write_bytes(MINIMAL_PDF)
    link = tmp_path / "spec.pdf"
    link.symlink_to(target)
    result = validate_input(link)
    assert result.format is DocumentFormat.PDF
    assert result.path == target.resolve()


def test_accepts_str_path(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("hi")
    assert validate_input(str(f)).format is DocumentFormat.TXT


# --- output ------------------------------------------------------------------


def test_default_output_path() -> None:
    assert default_output_path(Path("docs/spec.pdf")) == Path("docs/spec.md")


def test_write_creates_file_and_parents(tmp_path: Path) -> None:
    dest = tmp_path / "out" / "nested" / "spec.md"
    returned = write_text_atomic(dest, "# Title\n\ncafé 日本語\n")
    assert returned == dest
    assert dest.read_bytes() == "# Title\n\ncafé 日本語\n".encode()


def test_write_keeps_lf_line_endings(tmp_path: Path) -> None:
    dest = write_text_atomic(tmp_path / "a.md", "a\nb\n")
    assert b"\r\n" not in dest.read_bytes()


def test_write_refuses_to_overwrite_by_default(tmp_path: Path) -> None:
    dest = tmp_path / "a.md"
    dest.write_text("original")
    with pytest.raises(OutputExistsError):
        write_text_atomic(dest, "new")
    assert dest.read_text() == "original"


def test_write_overwrites_when_allowed(tmp_path: Path) -> None:
    dest = tmp_path / "a.md"
    dest.write_text("original")
    write_text_atomic(dest, "new", overwrite=True)
    assert dest.read_text() == "new"


def test_write_to_directory_fails(tmp_path: Path) -> None:
    with pytest.raises(OutputError, match="directory"):
        write_text_atomic(tmp_path, "x", overwrite=True)


def test_write_leaves_no_temp_files(tmp_path: Path) -> None:
    write_text_atomic(tmp_path / "a.md", "x")
    assert [p.name for p in tmp_path.iterdir()] == ["a.md"]


def test_write_rejects_unencodable_text(tmp_path: Path) -> None:
    with pytest.raises(OutputError, match="UTF-8"):
        write_text_atomic(tmp_path / "a.md", "bad \ud800 surrogate")
    assert not (tmp_path / "a.md").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission semantics")
def test_write_respects_umask(tmp_path: Path) -> None:
    old = os.umask(0o022)
    try:
        dest = write_text_atomic(tmp_path / "a.md", "x")
    finally:
        os.umask(old)
    assert dest.stat().st_mode & 0o777 == 0o644


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX non-root permissions"
)
def test_write_into_readonly_directory_fails_cleanly(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with pytest.raises(OutputError, match="Could not write"):
            write_text_atomic(locked / "a.md", "x")
    finally:
        locked.chmod(0o700)
    assert list(locked.iterdir()) == []
