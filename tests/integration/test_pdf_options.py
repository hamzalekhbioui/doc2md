"""Opt-in PDF features exercised through both public entry points."""

from __future__ import annotations

import csv
from importlib.util import find_spec
from pathlib import Path

import pymupdf
import pytest
from typer.testing import CliRunner

from doc2md import InputError, OutputError, OutputExistsError, convert
from doc2md.cli import app
from doc2md.converters.pdf.layout import Line
from doc2md.converters.pdf.tables import Grid, borderless
from doc2md.models import PdfEngine

ENGINES = [
    "markitdown",
    pytest.param(
        "pymupdf",
        marks=pytest.mark.skipif(find_spec("pymupdf4llm") is None, reason="optional PDF engine"),
    ),
]


@pytest.mark.parametrize("engine", ENGINES)
def test_selected_pages(samples: Path, engine: PdfEngine) -> None:
    source = samples / "sample.pdf"
    result = convert(source, pages=" 3, 1-1, 3 ", pdf_engine=engine)
    assert result.page_count == 2
    assert result.markdown.startswith("<!-- page 1 -->")
    assert result.markdown.count("<!-- page 3 -->") == 1
    assert "Section 2" not in result.raw_markdown
    assert "日本語" in result.markdown
    assert convert(source, pages="1-3,2", pdf_engine=engine) == convert(source, pdf_engine=engine)
    assert (
        "<!-- page"
        not in convert(source, pages="2", page_markers=False, pdf_engine=engine).markdown
    )


@pytest.mark.parametrize(
    "selection", ["", "0", "4", "3-1", "1,", "-1", "2-", "1-9999999999", "2.0"]
)
def test_invalid_pages_do_not_write(selection: str, samples: Path, tmp_path: Path) -> None:
    with pytest.raises(InputError, match="page"):
        convert(
            samples / "sample.pdf",
            pages=selection,
            output=tmp_path / "result.md",
            export_tables=tmp_path / "tables",
        )
    assert not list(tmp_path.iterdir())


def test_non_pdf_options_rejected(samples: Path) -> None:
    with pytest.raises(InputError, match="PDF"):
        convert(samples / "sample.txt", layout="enhanced")


def test_report_uses_original_numbers(tmp_path: Path) -> None:
    source = tmp_path / "selected.pdf"
    with pymupdf.open() as pdf:
        for i in range(1, 7):
            page = pdf.new_page()
            page.insert_text((72, 70), "Company")
            page.insert_text((72, 120), f"Line of text for client number {i}.")
            page.insert_text((72, 790), f"Page {i} of 6")
        pdf.save(source)
    result = convert(source, pages="2,4,6", pdf_engine="markitdown", page_markers=False)
    assert result.optimization
    assert [r.page for r in result.optimization.removed if r.text == "Company"] == [4, 6]
    assert "Page 4" not in result.markdown
    assert result.markdown.count("Line of text") == 3


@pytest.mark.parametrize("engine", ENGINES)
def test_enhanced_sample(samples: Path, engine: PdfEngine) -> None:
    result = convert(
        samples / "sample.pdf",
        pdf_engine=engine,
        layout="enhanced",
        tables="enhanced",
        diagnostics=True,
    )
    assert not result.warnings
    assert "# Section 2" in result.markdown
    assert "| /charge | POST | 100/min |" in result.markdown
    assert "日本語のテキスト" in result.markdown
    assert "ruled table" in result.metadata["pdf.page.2"]


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_structure_and_rotation(tmp_path: Path, angle: int) -> None:
    source = tmp_path / "guide.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for top, size, text in [
            (80, 22, "Guide"),
            (120, 16, "Chapter One"),
            (145, 11, "Use inter-"),
            (160, 11, "national examples"),
            (175, 11, "across the system."),
            (210, 11, "First..............1"),
            (225, 11, "Second.........2"),
            (260, 11, "- Parent"),
            (275, 11, "- Child"),
            (740, 8, "1 An example"),
        ]:
            page.insert_text((100 if top == 275 else 72, top), text, fontsize=size)
        page.set_rotation(angle)
        pdf.save(source)
    result = convert(source, layout="enhanced", repair_hyphenation=True, pdf_engine="markitdown")
    assert not result.warnings
    assert result.markdown == (
        "<!-- page 1 -->\n\n# Guide\n\n## Chapter One\n\n"
        "Use international examples across the system."
        "\n\nFirst..............1\n\nSecond.........2\n\n- Parent\n\n  - Child\n\n> 1 An example\n"
    )
    assert (
        "inter-\nnational" in convert(source, layout="enhanced", pdf_engine="markitdown").markdown
    )


@pytest.mark.parametrize("offset", [0, 9])
def test_columns_are_not_a_table(tmp_path: Path, offset: int) -> None:
    source = tmp_path / "columns.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for i in range(4):
            for x, label in [(72, "Left"), (320, "Right")]:
                y = 100 + i * 25 + (offset if label == "Right" else 0)
                page.insert_text((x, y), f"{label} body line {i}.")
        pdf.save(source)
    result = convert(source, layout="enhanced", tables="enhanced")
    assert "|" not in result.markdown
    assert result.markdown.index("Left body line 3") < result.markdown.index("Right body line 0")


@pytest.fixture
def budget(tmp_path: Path) -> Path:
    source = tmp_path / "budget.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 60), "Inventory")
        for i, row in enumerate(
            [
                ("Item", "Count", "Cost"),
                ("Books", "1", "1234.99"),
                ("Reading glasses", "20", "3.45"),
            ]
        ):
            for j, cell in enumerate(row):
                page.insert_text((72 + 140 * j, 100 + 20 * i), cell)
        page.insert_text((72, 190), "End of report.")
        pdf.new_page()
        pdf.save(source)
    return source


def test_borderless_table_and_empty_page(budget: Path) -> None:
    result = convert(budget, tables="enhanced", diagnostics=True, pdf_engine="markitdown")
    assert result.markdown == (
        "<!-- page 1 -->\n\nInventory\n\n| Item | Count | Cost |\n| --- | ---: | ---: |\n"
        "| Books | 1 | 1234.99 |\n| Reading glasses | 20 | 3.45 |\n\nEnd of report.\n\n"
        "<!-- page 2 -->\n"
    )
    assert "borderless" in result.metadata["pdf.page.1"]
    assert "empty" in result.metadata["pdf.page.2"]


def test_cli_and_csv(budget: Path, tmp_path: Path) -> None:
    folder = tmp_path / "csv"
    result = CliRunner().invoke(
        app,
        [
            "convert",
            str(budget),
            "--pages",
            "1",
            "--layout",
            "enhanced",
            "--tables",
            "enhanced",
            "--repair-hyphenation",
            "--diagnostics",
            "--export-tables",
            str(folder),
            "--stdout",
            "--pdf-engine",
            "markitdown",
        ],
    )
    assert result.exit_code == 0, result.stderr
    assert "Page 1: " in result.stderr
    assert "borderless" not in result.stdout
    assert "| Reading glasses | 20 | 3.45 |" in result.stdout
    assert "<!-- page 2" not in result.stdout
    table = folder / "budget-table-001.csv"
    assert (
        table.read_bytes() == b"Item,Count,Cost\r\nBooks,1,1234.99\r\nReading glasses,20,3.45\r\n"
    )
    with pytest.raises(OutputExistsError):
        convert(budget, export_tables=folder)
    with pytest.raises(OutputError, match="conflict"):
        convert(budget, export_tables=folder, output=table, overwrite=True)


def test_merged_and_multiline_cells(tmp_path: Path) -> None:
    source = tmp_path / "merged.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.draw_rect((60, 100, 300, 130))
        page.insert_text((70, 120), "A & <B>")
        for x in (60, 180):
            page.draw_rect((x, 130, x + 120, 170))
        page.insert_text((70, 144), "A|B")
        page.insert_text((70, 160), "second line")
        page.insert_text((190, 144), "002")
        pdf.save(source)
    result = convert(source, tables="html", export_tables=tmp_path, pdf_engine="markitdown")
    assert '<th colspan="2">A &amp; &lt;B&gt;</th>' in result.markdown
    assert "<td>A|B<br>second line</td><td>002</td>" in result.markdown
    with (tmp_path / "merged-table-001.csv").open(newline="", encoding="utf-8") as file:
        assert list(csv.reader(file)) == [["A & <B>", ""], ["A|B\nsecond line", "002"]]
    assert (
        r"A\|B<br>second line"
        in convert(source, tables="enhanced", pdf_engine="markitdown").markdown
    )


def test_continued_table(tmp_path: Path) -> None:
    source = tmp_path / "totals.pdf"
    with pymupdf.open() as pdf:
        for top, label in [(710, "first"), (40, "second")]:
            page = pdf.new_page()
            for row, values in enumerate([("City", "Total"), (label, "12")]):
                for col, value in enumerate(values):
                    x, y = 60 + col * 100, top + row * 24
                    page.draw_rect((x, y, x + 100, y + 24))
                    page.insert_text((x + 5, y + 16), value)
        pdf.save(source)
    marked = convert(source, tables="enhanced", export_tables=tmp_path, diagnostics=True)
    assert marked.markdown.count("| City | Total |") == 2
    assert "continued from page 1" in marked.metadata["pdf.page.2"]
    assert (
        tmp_path / "totals-table-001.csv"
    ).read_bytes() == b"City,Total\r\nfirst,12\r\nsecond,12\r\n"
    assert not (tmp_path / "totals-table-002.csv").exists()
    merged = convert(source, tables="enhanced", page_markers=False)
    assert merged.markdown == "| City | Total |\n| --- | ---: |\n| first | 12 |\n| second | 12 |\n"


def test_failed_geometry_falls_back(budget: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise ValueError("table error")

    monkeypatch.setattr("doc2md.converters.pdf.enhance.ruled", fail)
    result = convert(budget, tables="enhanced", pages="1", diagnostics=True)
    assert result.markdown == convert(budget, pages="1").markdown
    assert "fallback" in result.metadata["pdf.page.1"]
    assert "Page 1: kept engine output" in result.warnings[-1]


def test_export_and_diagnostics_do_not_reformat(samples: Path, tmp_path: Path) -> None:
    source = samples / "sample.pdf"
    original = convert(source)
    inspected = convert(source, diagnostics=True, export_tables=tmp_path)
    assert inspected.markdown == original.markdown
    assert inspected.raw_markdown == original.raw_markdown
    assert (tmp_path / "sample-table-001.csv").is_file()
    empty = convert(source, pages="1", export_tables=tmp_path / "none", tables="enhanced")
    assert empty.markdown == convert(source, pages="1").markdown
    assert "No tables" in empty.warnings[-1]
    assert not (tmp_path / "none").exists()


def test_hyphenation_without_layout(tmp_path: Path) -> None:
    path = tmp_path / "split.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "An inter-\nnational statement on finance.")
        pdf.save(path)
    assert "inter-\nnational" in convert(path, pdf_engine="markitdown").markdown
    assert (
        "international"
        in convert(
            path, pdf_engine="markitdown", repair_hyphenation=True, optimize=False
        ).raw_markdown
    )


def test_repeated_html_grids_are_not_headers(tmp_path: Path) -> None:
    source = tmp_path / "repeated.pdf"
    with pymupdf.open() as pdf:
        for _ in range(3):
            page = pdf.new_page()
            for i, row in enumerate([("Item", "Amount"), ("Tea", "17"), ("Coffee", "20")]):
                for j, cell in enumerate(row):
                    page.insert_text((70 + j * 140, 80 + i * 20), cell)
        pdf.save(source)
    result = convert(source, tables="html")
    assert result.markdown.count("<table>") == 3
    assert result.markdown.count("<td>Coffee</td>") == 3


def test_missing_cell_cancels_page_and_csv(
    budget: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lose_cell(lines: list[Line]) -> list[Grid]:
        grids = list(borderless(lines))
        grids[0].rows[1][0] = ""
        return grids

    monkeypatch.setattr("doc2md.converters.pdf.enhance.borderless", lose_cell)
    target = tmp_path / "csv"
    result = convert(budget, pages="1", tables="enhanced", export_tables=target)
    assert result.markdown == convert(budget, pages="1").markdown
    assert any("kept engine output" in w for w in result.warnings)
    assert not target.exists()
