"""Cases where an extraction or cleanup change could silently move or drop text."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from tests.fixtures.generate import png

from doc2md import CorruptDocumentError, convert, optimize_file


def test_mixed_pdf_keeps_the_position_of_non_text_pages(tmp_path: Path) -> None:
    source = tmp_path / "mixed.pdf"
    first = "Invoice 00123 - line items on the following pages."
    last = "Invoice 00123 - total amount payable is 42.50 EUR."
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 90), first)
        pdf.new_page().insert_image(pymupdf.Rect(72, 90, 144, 162), stream=png())
        pdf.new_page()
        pdf.new_page().insert_text((72, 90), last)
        pdf.save(source)

    result = convert(source, pdf_engine="markitdown")
    assert result.page_count == 4
    assert result.warnings == (
        "Little or no text layer found; this may be a scanned PDF. OCR is not supported.",
        "Images on 1 page(s) were not extracted.",
    )
    expected = (
        f"<!-- page 1 -->\n\n{first}\n\n<!-- page 2 -->\n\n"
        f"<!-- page 3 -->\n\n<!-- page 4 -->\n\n{last}\n"
    )
    assert result.raw_markdown == result.markdown == expected


def test_multilingual_markdown_preserves_literal_page_markers(tmp_path: Path) -> None:
    source = tmp_path / "notes.markdown"
    literal = "```html\n<!-- page 2 -->\n\n\n• café  \n```"
    body = f"# العربية\n\n{literal}\n\n\n\n• 日本語\n"
    source.write_bytes(body.replace("\n", "\r\n").encode("utf-16"))
    target = tmp_path / "out.md"
    result = optimize_file(source, output=target)
    expected = f"# العربية\n\n{literal}\n\n- 日本語\n"
    assert result.markdown == expected
    assert target.read_bytes() == expected.encode()
    assert optimize_file(target).report.changes == {}


def test_failed_in_place_decode_leaves_original_bytes(tmp_path: Path) -> None:
    source = tmp_path / "broken.md"
    data = b"\xff\xfeA\x00B"  # UTF-16 LE with an incomplete final character
    source.write_bytes(data)
    with pytest.raises(CorruptDocumentError) as error:
        optimize_file(source, in_place=True)
    assert error.value.path == source
    assert source.read_bytes() == data
