"""Plain-text formats (TXT, CSV, JSON), handled with the standard library."""

from __future__ import annotations

import codecs
import csv
import json
import re
from io import StringIO
from pathlib import Path
from typing import Final

from charset_normalizer import from_bytes

from doc2md.converters.base import ConverterOutput, render_table
from doc2md.exceptions import ConversionError, CorruptDocumentError
from doc2md.markdown import normalize_newlines
from doc2md.models import ConvertOptions, DocumentFormat

# UTF-32-LE starts with the UTF-16-LE mark, so it has to be tested first.
_BOM_ENCODINGS: Final = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
# Accented letters and punctuation of Western European languages. Icelandic letters are
# left out on purpose: in Cyrillic text misread as cp1252 they are everywhere.
_WESTERN_CHARS: Final = frozenset(
    "àâäáãåæçéèêëîïíìñôöóòõøœùûüúÿßÀÂÄÁÃÅÆÇÉÈÊËÎÏÍÌÑÔÖÓÒÕØŒÙÛÜÚŸ"
    "‘’‚“”„«»‹›–—…•·€£¥§©®™°ºª¿¡²½¼¾±×´\u00a0"
)
# Comma first: it wins ties.
_CSV_DELIMITERS: Final = (",", ";", "\t", "|")
_CSV_SAMPLE_ROWS: Final = 50

_MAX_JSON_DEPTH: Final = 500
# Strings are matched whole so that brackets inside them are not counted.
_JSON_STRUCTURE: Final = re.compile(r'"(?:[^"\\]|\\.)*"|[\[\]{}]', re.DOTALL)


class TextConverter:
    """TXT is passed through, CSV becomes a table, JSON goes into a code fence."""

    name = "text"
    formats = frozenset({DocumentFormat.TXT, DocumentFormat.CSV, DocumentFormat.JSON})

    def is_available(self) -> bool:
        return True

    def convert(
        self,
        path: Path,
        doc_format: DocumentFormat,
        options: ConvertOptions,
    ) -> ConverterOutput:
        text, warnings = decode_text(path.read_bytes())
        if doc_format is DocumentFormat.CSV:
            text = _csv_to_table(text)
        else:
            text = normalize_newlines(text)
            if doc_format is DocumentFormat.JSON:
                text = _fence_json(text)
        return ConverterOutput(text=text, warnings=warnings)


def decode_text(data: bytes) -> tuple[str, tuple[str, ...]]:
    """Decode text of unknown encoding; returns the text and any warnings.

    A byte-order mark is trusted, then strict UTF-8 is tried. Anything else is a guess,
    which is reported because a wrong guess garbles accented characters.
    """
    try:
        for bom, encoding in _BOM_ENCODINGS:
            if data.startswith(bom):
                return data.decode(encoding), ()
    except UnicodeDecodeError as exc:
        raise CorruptDocumentError(f"Text is not valid {exc.encoding}.") from exc
    try:
        return data.decode("utf-8"), ()
    except UnicodeDecodeError:
        pass
    western = _decode_western(data)
    if western is not None:
        return western, (_guess_note("cp1252"),)
    best = from_bytes(data).best()
    if best is None:
        raise ConversionError("Could not determine the text encoding.")
    return str(best), (_guess_note(best.encoding),)


def _guess_note(encoding: str) -> str:
    return f"Not UTF-8; decoded as {encoding} (best guess)."


def _decode_western(data: bytes) -> str | None:
    """Decode as Windows-1252 if the result reads like Western European text.

    charset-normalizer tends to prefer the Central European cp1250, which turns "très"
    into "trčs", so this far more common case is recognised first.
    """
    try:
        text = data.decode("cp1252")
    except UnicodeDecodeError:
        return None
    special = [char for char in text if not char.isascii()]
    ascii_letters = sum(char.isascii() and char.isalpha() for char in text)
    # Other scripts misread as cp1252 are mostly accented letters, unlike real text.
    if len(special) < ascii_letters and _WESTERN_CHARS.issuperset(special):
        return text
    return None


def _csv_to_table(text: str) -> str:
    try:
        rows = _parse_csv(text, _detect_delimiter(text))
    except csv.Error as exc:
        raise CorruptDocumentError(f"Invalid CSV: {exc}.") from exc
    return render_table(rows)


def _parse_csv(text: str, delimiter: str, limit: int | None = None) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in csv.reader(StringIO(text, newline=""), delimiter=delimiter):
        if any(cell.strip() for cell in row):
            rows.append(row)
            if len(rows) == limit:
                break
    return rows


def _detect_delimiter(text: str) -> str:
    """Pick the delimiter that splits the most sample rows into the same number of columns.

    Spreadsheets in many locales export ``;`` because ``,`` is the decimal separator, so
    consistency matters more than how often a character occurs.
    """

    def score(delimiter: str) -> tuple[float, int]:
        widths = [len(row) for row in _parse_csv(text, delimiter, _CSV_SAMPLE_ROWS)]
        # The header row defines the expected width.
        if not widths or widths[0] == 1:
            return (0.0, 0)
        return (widths.count(widths[0]) / len(widths), widths[0])

    return max(_CSV_DELIMITERS, key=score)


def _nesting_exceeds(text: str, limit: int) -> bool:
    if text.count("[") + text.count("{") <= limit:
        return False
    depth = 0
    for match in _JSON_STRUCTURE.finditer(text):
        part = match.group()
        if part in "[{":
            depth += 1
            if depth > limit:
                return True
        elif part in "]}":
            depth -= 1
    return False


def _fence_json(text: str) -> str:
    # Checked up front: on some platforms the parser overflows the C stack on hostile
    # input, which kills the process instead of raising RecursionError.
    if _nesting_exceeds(text, _MAX_JSON_DEPTH):
        raise ConversionError(f"JSON is nested more than {_MAX_JSON_DEPTH} levels deep.")
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        raise CorruptDocumentError(
            f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}."
        ) from exc
    # A fence must be longer than any backtick run inside it.
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}json\n{text.strip()}\n{fence}"
