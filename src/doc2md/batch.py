"""Converts whole folders: finds documents, plans output names, isolates failures."""

from __future__ import annotations

import logging
import os
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from doc2md import api
from doc2md.converters import get_converter
from doc2md.exceptions import (
    Doc2MdError,
    InputError,
    InputFileNotFoundError,
    OutputError,
    OutputExistsError,
)
from doc2md.files import FORMAT_BY_EXTENSION, default_output_path
from doc2md.models import (
    DEFAULT_MAX_FILE_SIZE,
    BatchItem,
    BatchReport,
    BatchStatus,
    ConvertOptions,
    DocumentFormat,
    PdfEngine,
)

_logger = logging.getLogger(__name__)


def convert_batch(  # noqa: PLR0913 - keyword-only options are the public API
    source: str | os.PathLike[str],
    output: str | os.PathLike[str],
    *,
    recursive: bool = False,
    include: str | Sequence[str] = (),
    overwrite: bool = False,
    fail_fast: bool = False,
    optimize: bool = True,
    pdf_engine: PdfEngine = "auto",
    page_markers: bool = True,
    max_file_size: int = DEFAULT_MAX_FILE_SIZE,
    on_item: Callable[[BatchItem, int, int], None] | None = None,
) -> BatchReport:
    """Convert every supported document in a folder.

    A document that can't be converted is recorded in the report and doesn't stop the
    others. Hidden files and folders, Office lock files (``~$...``) and symlinked folders
    are ignored.

    Args:
        source: The folder with documents.
        output: The folder to write to; it gets the same subfolders as ``source``.
        recursive: Include subfolders.
        include: Only convert files whose name or relative path matches one of these
            patterns, such as ``"*.pdf"``. Upper and lower case are the same.
        overwrite: Replace existing files. Otherwise they are skipped.
        fail_fast: Stop at the first document that fails.
        optimize: As for :func:`doc2md.convert`.
        pdf_engine: As for :func:`doc2md.convert`.
        page_markers: As for :func:`doc2md.convert`.
        max_file_size: As for :func:`doc2md.convert`.
        on_item: Called after each document with its result, its position and the total.

    Raises:
        InputError: ``source`` is not a readable folder.
        OutputError: ``output`` is an existing file.
        MissingDependencyError: The requested PDF engine is not installed.
    """
    options = ConvertOptions(
        optimize=optimize,
        pdf_engine=pdf_engine,
        page_markers=page_markers,
        max_file_size=max_file_size,
    )
    root, output_root = Path(source), Path(output)
    if not root.exists():
        raise InputFileNotFoundError("Folder not found.", path=root)
    if not root.is_dir():
        raise InputError("Not a folder.", path=root)
    if output_root.exists() and not output_root.is_dir():
        raise OutputError("Output path is not a folder.", path=output_root)

    patterns = (include,) if isinstance(include, str) else tuple(include)
    found = _find_files(root, output_root, recursive=recursive)
    # Names are planned before filtering, so that 'include' never changes them.
    plan = [(p, name) for p, name in _plan_outputs(found.documents) if _matches(p, patterns)]
    if any(FORMAT_BY_EXTENSION[p.suffix.lower()] is DocumentFormat.PDF for p, _ in plan):
        # Report a missing engine once instead of for every PDF.
        get_converter(DocumentFormat.PDF, pdf_engine=options.pdf_engine)

    items = list(found.unreadable)
    written: set[tuple[int, int]] = set()
    total = len(items) + len(plan)
    if on_item is not None:
        for position, item in enumerate(items, start=1):
            on_item(item, position, total)
    for document, name in plan:
        if fail_fast and items and items[-1].status is BatchStatus.FAILED:
            break
        item = _convert_one(root / document, output_root, name, options, overwrite, written)
        items.append(item)
        if on_item is not None:
            on_item(item, len(items), total)
    return BatchReport(
        source=root,
        output=output_root,
        items=tuple(items),
        unsupported=tuple(root / p for p in found.unsupported if _matches(p, patterns)),
        not_attempted=total - len(items),
    )


@dataclass(slots=True)
class _Found:
    """What a folder contains. Paths are relative to it, except in ``unreadable``."""

    documents: list[Path] = field(default_factory=list)
    unsupported: list[Path] = field(default_factory=list)
    unreadable: list[BatchItem] = field(default_factory=list)


def _find_files(root: Path, output_root: Path, *, recursive: bool) -> _Found:
    found = _Found()
    output_resolved = output_root.resolve()

    def record_unreadable(error: OSError) -> None:
        # A folder that can't be listed may hold documents, so it must not go unnoticed.
        found.unreadable.append(
            BatchItem(
                source=Path(error.filename or root),
                status=BatchStatus.FAILED,
                error=f"Cannot read folder: {error.strerror or error}",
            )
        )

    for folder, subfolders, names in os.walk(root, onerror=record_unreadable):
        here = Path(folder)
        # Changing the list in place is how os.walk is told where to go next.
        subfolders[:] = sorted(
            name
            for name in subfolders
            if recursive and not _is_hidden(name) and (here / name).resolve() != output_resolved
        )
        for name in sorted(names):
            if _is_hidden(name):
                continue
            path = (here / name).relative_to(root)
            supported = path.suffix.lower() in FORMAT_BY_EXTENSION
            (found.documents if supported else found.unsupported).append(path)
    return found


def _is_hidden(name: str) -> bool:
    return name.startswith((".", "~$"))


def _matches(path: Path, patterns: tuple[str, ...]) -> bool:
    candidates = (path.name.casefold(), path.as_posix().casefold())
    return not patterns or any(
        fnmatchcase(candidate, pattern.casefold())
        for pattern in patterns
        for candidate in candidates
    )


def _plan_outputs(documents: list[Path]) -> list[tuple[Path, Path]]:
    """Choose a relative output path for each document.

    ``report.pdf`` becomes ``report.md``. If ``report.docx`` is there too, both keep their
    full name: ``report.pdf.md`` and ``report.docx.md``.
    """
    outputs = {document: default_output_path(document) for document in documents}
    while True:
        # Ignoring case, because macOS and Windows do.
        uses = Counter(_key(output) for output in outputs.values())
        renamed = {
            document: full
            for document, output in outputs.items()
            if uses[_key(output)] > 1
            and (full := document.with_name(f"{document.name}.md")) != output
        }
        if not renamed:
            return list(outputs.items())
        # Repeat, as a longer name can clash with another file's output.
        outputs.update(renamed)


def _key(path: Path) -> str:
    return path.as_posix().casefold()


def _convert_one(  # noqa: PLR0913, PLR0917 - internal, called once
    document: Path,
    output_root: Path,
    name: Path,
    options: ConvertOptions,
    overwrite: bool,
    written: set[tuple[int, int]],
) -> BatchItem:
    destination = output_root / name
    try:
        _check_inside(destination, output_root)
        if destination.exists() and _identity(destination) in written:
            # Names that differ only in case are one file on some file systems.
            raise OutputError(f"'{name}' was already written for another document.")
        result = api.convert(
            document,
            output=destination,
            overwrite=overwrite,
            optimize=options.optimize,
            pdf_engine=options.pdf_engine,
            page_markers=options.page_markers,
            max_file_size=options.max_file_size,
        )
        written.add(_identity(destination))
    except OutputExistsError:
        return BatchItem(source=document, status=BatchStatus.SKIPPED, output_path=destination)
    except Doc2MdError as exc:
        return BatchItem(source=document, status=BatchStatus.FAILED, error=exc.message)
    except Exception as exc:
        _logger.exception("Unexpected error while converting %s", document)
        error = f"Unexpected {type(exc).__name__}: {exc}"
        return BatchItem(source=document, status=BatchStatus.FAILED, error=error)
    return BatchItem(
        source=document,
        status=BatchStatus.CONVERTED,
        output_path=destination,
        warnings=result.warnings,
    )


def _check_inside(destination: Path, output_root: Path) -> None:
    """Refuse to write through a symlinked folder that leads out of the output folder."""
    if not destination.parent.resolve().is_relative_to(output_root.resolve()):
        raise OutputError("Output would be written outside the output folder.", path=destination)


def _identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino
