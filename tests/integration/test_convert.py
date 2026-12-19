"""End-to-end behaviour of ``convert()`` on real documents, including bad ones."""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from importlib.util import find_spec
from pathlib import Path

import docx
import openpyxl
import pptx
import pymupdf
import pytest
from tests.fixtures.generate import HEADER, make_pdf

from doc2md import (
    ConversionError,
    CorruptDocumentError,
    FileTooLargeError,
    MissingDependencyError,
    OutputError,
    OutputExistsError,
    convert,
    optimize,
)
from doc2md import files as files_module
from doc2md.converters import pymupdf as pymupdf_module
from doc2md.converters import registry
from doc2md.models import DocumentFormat, PdfEngine

ENGINES: list[object] = [
    "markitdown",
    pytest.param(
        "pymupdf",
        marks=pytest.mark.skipif(find_spec("pymupdf4llm") is None, reason="extra not installed"),
    ),
]


def write(path: Path, content: str | bytes) -> Path:
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return path


# --- API -----------------------------------------------------------------------


def test_nothing_is_written_by_default(tmp_path: Path) -> None:
    source = write(tmp_path / "a.txt", "hello")
    assert convert(source).output_path is None
    assert list(tmp_path.iterdir()) == [source]


def test_output_is_written_on_request(tmp_path: Path) -> None:
    result = convert(write(tmp_path / "a.txt", "hello"), output=tmp_path / "out" / "a.md")
    assert result.output_path == tmp_path / "out" / "a.md"
    assert result.output_path.read_text() == result.markdown == "hello\n"


def test_existing_output_needs_overwrite(tmp_path: Path) -> None:
    source = write(tmp_path / "a.txt", "new")
    target = write(tmp_path / "a.md", "old")
    with pytest.raises(OutputExistsError):
        convert(source, output=target)
    convert(source, output=target, overwrite=True)
    assert target.read_text() == "new\n"


def test_source_is_never_overwritten(tmp_path: Path) -> None:
    source = write(tmp_path / "a.txt", "precious\r\n")
    with pytest.raises(OutputError, match="source document"):
        convert(source, output=source, overwrite=True)
    assert source.read_bytes() == b"precious\r\n"


def test_errors_name_the_file(tmp_path: Path) -> None:
    source = write(tmp_path / "bad.json", "{nope")
    with pytest.raises(CorruptDocumentError, match=r"bad\.json: Invalid JSON at line 1"):
        convert(source)


def test_optimization_is_on_by_default_and_reported(samples: Path) -> None:
    result = convert(samples / "sample.pdf", pdf_engine="markitdown")
    assert result.optimized
    assert result.optimization is not None
    assert {removal.text for removal in result.optimization.removed} == {
        HEADER,
        "Page 1 of 3",
        "Page 2 of 3",
        "Page 3 of 3",
    }
    assert result.markdown.count(HEADER) == 1
    assert result.raw_markdown.count(HEADER) == 3


def test_optimization_can_be_turned_off(samples: Path) -> None:
    result = convert(samples / "sample.pdf", optimize=False)
    assert not result.optimized
    assert result.optimization is None
    assert result.markdown == result.raw_markdown


def test_saved_raw_file_optimizes_to_the_same_result(samples: Path) -> None:
    result = convert(samples / "sample.pdf")
    assert optimize(result.raw_markdown).markdown == result.markdown


# --- registry --------------------------------------------------------------------


def test_every_format_has_a_converter() -> None:
    for doc_format in DocumentFormat:
        assert doc_format in registry.get_converter(doc_format).formats


def test_missing_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pymupdf_module, "find_spec", lambda _: None)
    assert registry.get_converter(DocumentFormat.PDF).name == "markitdown"
    with pytest.raises(MissingDependencyError, match=r"doc2md-ai\[pymupdf\]"):
        registry.get_converter(DocumentFormat.PDF, pdf_engine="pymupdf")


# --- PDF ---------------------------------------------------------------------------


@pytest.mark.parametrize("engine", ENGINES)
def test_pdf_pages(samples: Path, engine: PdfEngine) -> None:
    result = convert(samples / "sample.pdf", pdf_engine=engine, optimize=False)
    assert result.page_count == 3
    for number, page in enumerate(result.markdown.split("<!-- page ")[1:], start=1):
        assert page.startswith(f"{number} -->")
        assert f"Page {number} of 3" in page
    without = convert(samples / "sample.pdf", pdf_engine=engine, page_markers=False)
    assert "<!--" not in without.markdown


@pytest.mark.parametrize("engine", ENGINES)
def test_two_column_pages_do_not_mix_the_columns(tmp_path: Path, engine: PdfEngine) -> None:
    # MarkItDown's own table detection mistakes this layout for a table.
    document = pymupdf.open()
    page = document.new_page()
    for side, x in (("L", 60), ("R", 312)):
        words = " ".join(f"{side}{n}{'abcdefghi'[: n * 7 % 10]}" for n in range(1, 151))
        page.insert_textbox((x, 80, x + 200, 780), words, fontsize=11, align=3)
    document.save(tmp_path / "paper.pdf")
    markdown = convert(tmp_path / "paper.pdf", pdf_engine=engine).markdown
    assert "|" not in markdown
    assert "".join(re.findall(r"([LR])\d+", markdown)) == "L" * 150 + "R" * 150


def draw_table(page: pymupdf.Page, top: int, rows: list[list[str]]) -> None:
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            cell = pymupdf.Rect(72 + c * 120, top + r * 24, 192 + c * 120, top + 24 + r * 24)
            page.draw_rect(cell)
            page.insert_text((cell.x0 + 5, cell.y0 + 16), value, fontsize=10)


def test_ruled_pdf_tables_keep_their_rows_and_position(tmp_path: Path) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 80), "Above both tables.")
    # Plain text extraction would list these column by column.
    draw_table(page, 100, [["Key", "Value"], ["a|b", "1"]])
    page.insert_text((72, 200), "Between the tables.")
    draw_table(page, 220, [["Name", "Size", ""], ["x", "", "9 MB"]])
    page.insert_text((72, 320), "Below both tables.")
    document.save(tmp_path / "t.pdf")
    result = convert(tmp_path / "t.pdf", pdf_engine="markitdown", page_markers=False)
    assert result.raw_markdown == (
        "Above both tables.\n\n"
        "| Key | Value |\n| --- | --- |\n| a\\|b | 1 |\n\n"
        "Between the tables.\n\n"
        "| Name | Size |  |\n| --- | --- | --- |\n| x |  | 9 MB |\n\n"
        "Below both tables.\n"
    )


def test_drawings_are_not_mistaken_for_tables(tmp_path: Path) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 80), "A chart with an empty grid and one label follows here.")
    draw_table(page, 100, [["", "", ""], ["", "peak", ""], ["", "", ""]])
    document.save(tmp_path / "chart.pdf")
    markdown = convert(tmp_path / "chart.pdf", pdf_engine="markitdown").markdown
    assert "peak" in markdown
    assert "---" not in markdown


@pytest.mark.parametrize("engine", ENGINES)
def test_blank_pages_keep_their_number(tmp_path: Path, engine: PdfEngine) -> None:
    document = pymupdf.open()
    for number in (1, 2, 3):
        page = document.new_page()
        if number != 2:
            page.insert_text((72, 90), f"This is the only text on page {number}, enough to count.")
    document.save(tmp_path / "gap.pdf")
    result = convert(tmp_path / "gap.pdf", pdf_engine=engine)
    assert result.page_count == 3
    assert (
        "<!-- page 2 -->\n\n<!-- page 3 -->\n\nThis is the only text on page 3" in result.markdown
    )


@pytest.mark.parametrize("engine", ENGINES)
def test_password_protected_pdf(tmp_path: Path, engine: PdfEngine) -> None:
    with pytest.raises(ConversionError, match="password"):
        convert(make_pdf(tmp_path / "locked.pdf", password="secret"), pdf_engine=engine)


@pytest.mark.parametrize("engine", ENGINES)
def test_pdf_restricted_with_empty_password_opens(tmp_path: Path, engine: PdfEngine) -> None:
    result = convert(make_pdf(tmp_path / "restricted.pdf", password=""), pdf_engine=engine)
    assert HEADER in result.markdown


@pytest.mark.parametrize("engine", ENGINES)
def test_damaged_pdf(tmp_path: Path, engine: PdfEngine) -> None:
    with pytest.raises(ConversionError):
        convert(write(tmp_path / "bad.pdf", b"%PDF-1.7\ngarbage"), pdf_engine=engine)


@pytest.mark.parametrize("engine", ENGINES)
def test_scanned_pdf_warns(tmp_path: Path, engine: PdfEngine) -> None:
    document = pymupdf.open()
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50))
    pixmap.clear_with(200)
    document.new_page().insert_image(pymupdf.Rect(0, 0, 500, 700), pixmap=pixmap)
    document.save(tmp_path / "scan.pdf")
    warnings = " ".join(convert(tmp_path / "scan.pdf", pdf_engine=engine).warnings)
    assert "OCR is not supported" in warnings
    assert "Images on 1 page(s)" in warnings


@pytest.mark.parametrize("engine", ENGINES)
def test_conversion_prints_nothing(
    samples: Path, capfd: pytest.CaptureFixture[str], engine: PdfEngine
) -> None:
    convert(samples / "sample.pdf", pdf_engine=engine)
    assert capfd.readouterr().out == ""


# --- Office and HTML ---------------------------------------------------------------


def test_pipes_in_table_cells_stay_in_their_column(tmp_path: Path) -> None:
    document = docx.Document()
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "a|b"
    table.cell(0, 1).text = "c"
    document.save(str(tmp_path / "t.docx"))
    assert r"| a\|b | c |" in convert(tmp_path / "t.docx").markdown


def test_html_nested_table_pipes_escaped_once(tmp_path: Path) -> None:
    html = "<table><tr><td><table><tr><td>x|y</td></tr></table></td></tr></table>"
    markdown = convert(write(tmp_path / "n.html", html)).markdown
    assert r"x\|y" in markdown
    assert r"\\|" not in markdown


def test_html_in_legacy_encoding(tmp_path: Path) -> None:
    html = '<meta charset="iso-8859-1"><p>café déjà vu</p>'.encode("iso-8859-1")
    assert "café déjà vu" in convert(write(tmp_path / "old.html", html)).markdown


def test_damaged_docx(samples: Path, tmp_path: Path) -> None:
    broken = tmp_path / "broken.docx"
    with zipfile.ZipFile(samples / "sample.docx") as src, zipfile.ZipFile(broken, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            dst.writestr(name, data[:300] if name == "word/document.xml" else data)
    with pytest.raises(ConversionError):
        convert(broken)


def test_zip_bomb_is_rejected(samples: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files_module, "_MAX_UNCOMPRESSED_SIZE", 1000)
    with pytest.raises(FileTooLargeError, match="expands to more than"):
        convert(samples / "sample.docx")


def test_empty_workbook(tmp_path: Path) -> None:
    openpyxl.Workbook().save(tmp_path / "e.xlsx")
    assert convert(tmp_path / "e.xlsx").markdown == "## Sheet\n"


def test_xlsx_uses_stored_formula_results(samples: Path, tmp_path: Path) -> None:
    # openpyxl can't store results, so add one the way Excel does.
    target = tmp_path / "cached.xlsx"
    with zipfile.ZipFile(samples / "sample.xlsx") as src, zipfile.ZipFile(target, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data, found = re.subn(
                    rb"(<f>SUM\(B2:B3\)</f>)<v\s*(?:/>|></v>)", rb"\1<v>1200.3</v>", data
                )
                assert found == 1
            dst.writestr(name, data)
    result = convert(target)
    assert "| Total | 1200.3 |" in result.markdown
    assert not any("formula" in warning for warning in result.warnings)


# --- text formats ------------------------------------------------------------------


@pytest.mark.parametrize("extension", ["txt", "csv", "html"])
def test_empty_files_give_empty_markdown(tmp_path: Path, extension: str) -> None:
    assert convert(write(tmp_path / f"e.{extension}", b"")).markdown == ""


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_text_encodings(tmp_path: Path, encoding: str) -> None:
    result = convert(write(tmp_path / "t.txt", "héllo 日本語".encode(encoding)))
    assert result.markdown == "héllo 日本語\n"
    assert result.warnings == ()


@pytest.mark.parametrize(
    ("text", "encoding"),
    [
        ("Le café est très bon et la crème brûlée était délicieuse à Noël. " * 5, "cp1252"),
        ("nom;prix\ncafé;1,50 €", "cp1252"),
        ("Привет, это обычный русский текст для проверки кодировки. " * 5, "cp1251"),
        ("Zażółć gęślą jaźń, to jest zwykły polski tekst do sprawdzenia. " * 5, "cp1250"),
    ],
)
def test_guessed_encoding_is_reported(tmp_path: Path, text: str, encoding: str) -> None:
    result = convert(write(tmp_path / "t.txt", text.encode(encoding)))
    assert result.markdown.strip() == text.strip()
    assert "best guess" in result.warnings[0]


@pytest.mark.parametrize(
    ("content", "header"),
    [
        ("a,b\n1,2\n", "| a | b |"),
        ("a;b\n1,5;2,5\n", "| a | b |"),
        ("a\tb\n1\t2\n", "| a | b |"),
        ('name,note\nx,"one; two; three"\n', "| name | note |"),
        ("single\nvalue\n", "| single |"),
    ],
)
def test_csv_delimiters(tmp_path: Path, content: str, header: str) -> None:
    assert convert(write(tmp_path / "d.csv", content)).markdown.startswith(header + "\n")


def test_csv_short_and_long_rows_lose_nothing(tmp_path: Path) -> None:
    markdown = convert(write(tmp_path / "r.csv", "a,b\n1\n1,2,3\n")).raw_markdown
    assert markdown.splitlines()[2:] == ["| 1 |  |  |", "| 1 | 2 | 3 |"]


def test_json_text_is_kept_verbatim_and_fence_is_safe(tmp_path: Path) -> None:
    text = json.dumps({"doc": "```py\ncode\n```", "n": 1}, indent=4)
    assert convert(write(tmp_path / "j.json", text)).markdown == f"````json\n{text}\n````\n"


def test_absurdly_nested_json_fails_cleanly(tmp_path: Path) -> None:
    with pytest.raises(ConversionError, match="500 levels"):
        convert(write(tmp_path / "deep.json", "[" * 200_000 + "]" * 200_000))


def test_brackets_inside_json_strings_are_not_nesting(tmp_path: Path) -> None:
    text = json.dumps(["[" * 2000, '\\"' + "{" * 2000])
    assert text in convert(write(tmp_path / "s.json", text)).markdown


def test_windows_line_endings_in_html(tmp_path: Path) -> None:
    html = "<p>hi</p>\r\n<pre><code>a\r\n\r\nb\r\n</code></pre>\r\n<p>x\r\ny</p>"
    markdown = convert(write(tmp_path / "w.html", html)).markdown
    assert "\r" not in markdown
    assert "```\na\n\nb\n```" in markdown


@pytest.mark.slow
def test_large_pdf(tmp_path: Path) -> None:
    document = pymupdf.open()
    for number in range(300):
        document.new_page().insert_text((72, 90), f"Unique marker {number} with enough text.")
    document.save(tmp_path / "big.pdf")
    result = convert(tmp_path / "big.pdf", pdf_engine="markitdown")
    assert result.page_count == 300
    assert "Unique marker 299" in result.markdown


def test_smartart_and_empty_documents_warn(samples: Path, tmp_path: Path) -> None:
    deck = tmp_path / "smart.pptx"
    shutil.copy(samples / "sample.pptx", deck)
    with zipfile.ZipFile(deck, "a") as archive:
        archive.writestr("ppt/diagrams/data1.xml", "<x/>")
    assert "1 SmartArt diagram(s) were not converted." in convert(deck).warnings

    empty = "No text was found in the document."
    blank = pptx.Presentation()
    blank.slides.add_slide(blank.slide_layouts[6])
    blank.save(str(tmp_path / "blank.pptx"))
    assert empty in convert(tmp_path / "blank.pptx").warnings
    docx.Document().save(str(tmp_path / "blank.docx"))
    assert empty in convert(tmp_path / "blank.docx").warnings
    assert empty not in convert(samples / "sample.pptx").warnings
