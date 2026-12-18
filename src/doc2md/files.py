"""Filesystem boundary: input validation, format detection and safe output writing.

This is the only module that decides whether a path is acceptable input and the only
one that writes Markdown to disk. Converters receive already-validated paths.
"""

from __future__ import annotations

import os
import secrets
import zipfile
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final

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
from doc2md.models import DEFAULT_MAX_FILE_SIZE, DocumentFormat, human_size

FORMAT_BY_EXTENSION: Final = MappingProxyType(
    {
        ".pdf": DocumentFormat.PDF,
        ".docx": DocumentFormat.DOCX,
        ".xlsx": DocumentFormat.XLSX,
        ".pptx": DocumentFormat.PPTX,
        ".html": DocumentFormat.HTML,
        ".htm": DocumentFormat.HTML,
        ".txt": DocumentFormat.TXT,
        ".csv": DocumentFormat.CSV,
        ".json": DocumentFormat.JSON,
    }
)
"""Lower-case file extension → format. The single source of truth for what is supported."""

MARKDOWN_EXTENSIONS: Final = frozenset({".md", ".markdown"})
"""Files that can be analyzed and optimized, but need no conversion."""

_TEXT_FORMATS: Final = frozenset(
    {DocumentFormat.HTML, DocumentFormat.TXT, DocumentFormat.CSV, DocumentFormat.JSON}
)

# Office Open XML files are ZIP archives; each kind has one mandatory main part.
_OOXML_MAIN_PART: Final = MappingProxyType(
    {
        DocumentFormat.DOCX: "word/document.xml",
        DocumentFormat.XLSX: "xl/workbook.xml",
        DocumentFormat.PPTX: "ppt/presentation.xml",
    }
)

_MAX_UNCOMPRESSED_SIZE: Final = 1024 * 1024 * 1024
"""Largest total size (1 GiB) an Office archive may expand to: stops ZIP bombs."""

# The PDF spec lets "%PDF-" appear anywhere in the first 1024 bytes.
_HEADER_PROBE_BYTES: Final = 1024
_PDF_SIGNATURE: Final = b"%PDF-"
# Legacy binary Office files (.doc/.xls/.ppt) use the OLE2 compound-file signature.
_OLE2_SIGNATURE: Final = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# UTF-16/32 text legitimately contains NUL bytes; recognise it by its byte-order mark.
_WIDE_TEXT_BOMS: Final = (b"\xff\xfe", b"\xfe\xff")


@dataclass(frozen=True, slots=True)
class ValidatedInput:
    """An input file that passed validation."""

    path: Path
    """Absolute path with symlinks resolved."""
    format: DocumentFormat
    size: int
    """Size in bytes."""


def supported_extensions() -> tuple[str, ...]:
    """Return the supported file extensions, sorted, each with a leading dot."""
    return tuple(sorted(FORMAT_BY_EXTENSION))


def detect_format(path: Path) -> DocumentFormat:
    """Determine the document format from the file extension (case-insensitive).

    Raises:
        UnsupportedFormatError: The extension is missing or not supported.
    """
    suffix = path.suffix.lower()
    try:
        return FORMAT_BY_EXTENSION[suffix]
    except KeyError:
        what = f"'{suffix}' files are" if suffix else "Files without an extension are"
        supported = ", ".join(supported_extensions())
        raise UnsupportedFormatError(
            f"{what} not supported. Supported extensions: {supported}.", path=path
        ) from None


def validate_input(
    path: str | os.PathLike[str], *, max_size: int = DEFAULT_MAX_FILE_SIZE
) -> ValidatedInput:
    """Check that ``path`` is a readable, supported document whose content matches its type.

    The checks are cheap (no full parse): existence, regular file, extension, size limit
    and a file-signature check, so obviously wrong inputs fail fast with a clear message.

    Raises:
        InputFileNotFoundError: The path does not exist.
        InputError: The path is not a regular file, is unreadable, or is empty.
        UnsupportedFormatError: The extension is not supported.
        FileTooLargeError: The file exceeds ``max_size`` bytes.
        FormatMismatchError: The content does not match the extension.
        CorruptDocumentError: An Office file is not a readable ZIP archive.
    """
    original = Path(path)
    resolved = _resolve_file(original)

    # Use the name the user gave: a symlink "spec.pdf" may point at an extension-less blob.
    doc_format = detect_format(original)
    size = _checked_size(resolved, max_size, display_path=original)
    if size == 0 and doc_format not in _TEXT_FORMATS:
        raise InputError("File is empty.", path=original)

    _check_signature(resolved, doc_format, display_path=original)
    return ValidatedInput(path=resolved, format=doc_format, size=size)


def is_markdown(path: Path) -> bool:
    """Whether the file name says this is already Markdown."""
    return path.suffix.lower() in MARKDOWN_EXTENSIONS


def read_markdown_bytes(path: Path, *, max_size: int = DEFAULT_MAX_FILE_SIZE) -> bytes:
    """Read an existing Markdown file after the same basic checks as for documents."""
    resolved = _resolve_file(path)
    _checked_size(resolved, max_size, display_path=path)
    try:
        return resolved.read_bytes()
    except OSError as exc:
        raise InputError(f"Cannot read file: {exc.strerror or exc}", path=path) from exc


def _resolve_file(original: Path) -> Path:
    try:
        resolved = original.resolve(strict=True)
    except FileNotFoundError:
        raise InputFileNotFoundError("File not found.", path=original) from None
    except OSError as exc:  # e.g. symlink loop, permission denied on a parent
        raise InputError(f"Cannot access file: {exc.strerror or exc}", path=original) from exc
    if not resolved.is_file():
        raise InputError("Not a regular file.", path=original)
    return resolved


def _checked_size(path: Path, max_size: int, *, display_path: Path) -> int:
    size = path.stat().st_size
    if size > max_size:
        raise FileTooLargeError(
            f"File is {human_size(size)}, above the {human_size(max_size)} limit.",
            path=display_path,
        )
    return size


def _check_signature(path: Path, doc_format: DocumentFormat, *, display_path: Path) -> None:
    try:
        with path.open("rb") as fh:
            head = fh.read(_HEADER_PROBE_BYTES)
    except OSError as exc:
        raise InputError(f"Cannot read file: {exc.strerror or exc}", path=display_path) from exc

    if doc_format is DocumentFormat.PDF:
        if _PDF_SIGNATURE not in head:
            raise FormatMismatchError(
                "File does not look like a PDF (no %PDF header).", path=display_path
            )
    elif doc_format in _OOXML_MAIN_PART:
        _check_ooxml(path, head, doc_format, display_path=display_path)
    elif b"\x00" in head and not head.startswith(_WIDE_TEXT_BOMS):
        raise FormatMismatchError(
            f"File looks binary, not like a .{doc_format.value} text file.", path=display_path
        )


def _check_ooxml(
    path: Path, head: bytes, doc_format: DocumentFormat, *, display_path: Path
) -> None:
    expected = f"a .{doc_format.value} file"
    if head.startswith(_OLE2_SIGNATURE):
        raise FormatMismatchError(
            f"This is a legacy binary Office file (.doc/.xls/.ppt), not {expected}. "
            "Re-save it in the modern format.",
            path=display_path,
        )
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
    except zipfile.BadZipFile:
        if not head.startswith(b"PK"):
            raise FormatMismatchError(
                f"File is not {expected} (not a ZIP archive).", path=display_path
            ) from None
        raise CorruptDocumentError(
            "File is damaged or truncated (unreadable ZIP archive).", path=display_path
        ) from None
    # Extraction never reads past a member's declared size, so the declared total is a
    # safe upper bound.
    if sum(member.file_size for member in members) > _MAX_UNCOMPRESSED_SIZE:
        raise FileTooLargeError(
            f"Archive expands to more than {human_size(_MAX_UNCOMPRESSED_SIZE)}.",
            path=display_path,
        )
    if _OOXML_MAIN_PART[doc_format] not in {member.filename for member in members}:
        raise FormatMismatchError(
            f"ZIP archive is not {expected} (missing {_OOXML_MAIN_PART[doc_format]}).",
            path=display_path,
        )


def default_output_path(source: Path) -> Path:
    """Return the default Markdown path for ``source``: same directory, ``.md`` suffix."""
    return source.with_suffix(".md")


def check_destination(
    destination: str | os.PathLike[str], *, overwrite: bool, source: Path | None = None
) -> Path:
    """Check that ``destination`` may be written, without touching it.

    Raises:
        OutputExistsError: The destination exists and ``overwrite`` is false.
        OutputError: The destination is a directory, or is the ``source`` document itself.
    """
    dest = Path(destination)
    if dest.is_dir():
        raise OutputError("Output path is a directory.", path=dest)
    if source is not None and dest.exists() and dest.samefile(source):
        raise OutputError("Output would overwrite the source document.", path=dest)
    if not overwrite and (dest.exists() or dest.is_symlink()):
        raise OutputExistsError("Output file already exists.", path=dest)
    return dest


def default_optimized_path(source: Path) -> Path:
    """Return the default output for optimizing ``notes.md``: ``notes.optimized.md``."""
    return source.with_suffix(f".optimized{source.suffix}")


def write_text_atomic(
    destination: str | os.PathLike[str], text: str, *, overwrite: bool = False
) -> Path:
    """Write ``text`` as UTF-8 to ``destination`` atomically and return the path.

    The text goes to a temporary file in the same directory, which is then renamed over
    the destination, so readers never see a half-written file. Missing parent
    directories are created. Bytes are written as-is (no newline translation). A replaced
    file keeps its permissions.

    The existence check and the rename are separate steps, so ``overwrite=False`` is a
    safety net against mistakes, not a guarantee against concurrent writers.

    Raises:
        OutputExistsError: The destination exists and ``overwrite`` is false.
        OutputError: The destination is a directory, or writing failed.
    """
    dest = check_destination(destination, overwrite=overwrite)

    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise OutputError(
            f"Text contains characters that cannot be encoded as UTF-8: {exc.reason}.",
            path=dest,
        ) from exc

    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OutputError(
            f"Cannot create output directory: {exc.strerror or exc}", path=dest.parent
        ) from exc

    tmp = dest.parent / f".{dest.name}.{secrets.token_hex(6)}.tmp"
    try:
        # os.open with mode 0o666 lets the user's umask decide permissions, unlike
        # tempfile, which always creates files readable only by the owner.
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o666)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if dest.exists():
            tmp.chmod(dest.stat().st_mode & 0o777)
        tmp.replace(dest)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise OutputError(f"Could not write file: {exc.strerror or exc}", path=dest) from exc
    return dest
