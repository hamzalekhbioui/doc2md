"""Generates the sample documents used by the tests.

Documents are built at test time, so no opaque binaries live in the repository. To look at
them: ``uv run python -m tests.fixtures.generate <folder>``.
"""

from __future__ import annotations

import datetime as dt
import sys
from io import BytesIO
from pathlib import Path
from typing import Final

import docx
import openpyxl
import pptx
import pymupdf
from openpyxl.comments import Comment

HEADER: Final = "ACME Corp Confidential"
ROWS: Final = (
    ("Endpoint", "Method", "Limit"),
    ("/charge", "POST", "100/min"),
    ("/refund", "POST", "20/min"),
    ("/status", "GET", "600/min"),
)
HTML: Final = """<!doctype html>
<html><head><title>API guide</title><style>p{color:red}</style></head>
<body><h1>API guide</h1><script>alert("never include me")</script>
<p>See the <a href="https://example.com/docs?a=1&amp;b=2">reference</a>.
Write to <a href="mailto:help@example.com">support</a>.</p>
<ul><li>first<ul><li>nested</li></ul></li><li>second</li></ul>
<pre><code>def f():
    x = 1



    return x
</code></pre>
<table><tr><th>Key</th><th>Value</th></tr><tr><td>a|b</td><td>café</td></tr></table>
<img alt="inline" src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAA">
<img alt="logo" src="img/logo.png"></body></html>
"""


def png() -> bytes:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8))
    pixmap.clear_with(120)
    return bytes(pixmap.tobytes("png"))


def make_pdf(path: Path, *, image: bool = False, password: str | None = None) -> Path:
    """Three pages with running header/footer; page 2 has a ruled table, page 3 is CJK."""
    document = pymupdf.open()
    for number in (1, 2, 3):
        page = document.new_page()
        page.insert_text((72, 40), HEADER, fontsize=8)
        page.insert_text((72, 90), f"Section {number}", fontsize=20)
        page.insert_text((72, 120), f"Body text of section {number}, café.", fontsize=11)
        page.insert_text((72, 800), f"Page {number} of 3", fontsize=8)
        if number == 2:
            for r, row in enumerate(ROWS):
                for c, value in enumerate(row):
                    cell = pymupdf.Rect(72 + c * 120, 160 + r * 24, 192 + c * 120, 184 + r * 24)
                    page.draw_rect(cell)
                    page.insert_text((cell.x0 + 5, cell.y0 + 16), value, fontsize=10)
        if number == 3:
            page.insert_text((72, 150), "日本語のテキスト", fontname="japan", fontsize=11)
        if image:
            page.insert_image(pymupdf.Rect(72, 300, 172, 400), stream=png())
    if password is None:
        document.save(path)
    else:
        document.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password)
    return path


def make_docx(path: Path) -> Path:
    document = docx.Document()
    document.add_heading("Payment Service", 0)
    document.add_heading("Overview", 1)
    paragraph = document.add_paragraph("Handles ")
    paragraph.add_run("card").bold = True
    paragraph.add_run(" payments: café, 日本語, العربية.")
    for item in ("validate input", "charge card"):
        document.add_paragraph(item, style="List Bullet")
    document.add_heading("Limits", 2)
    table = document.add_table(rows=len(ROWS), cols=len(ROWS[0]))
    for r, row in enumerate(ROWS):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    document.add_picture(BytesIO(png()))
    document.save(str(path))
    return path


def make_xlsx(path: Path) -> Path:
    workbook = openpyxl.Workbook()
    budget = workbook.worksheets[0]
    budget.title = "Budget"
    budget.append(["Item", "Cost", "Paid", "Due"])
    budget.append(["Server | EU", 1200, True, dt.datetime(2026, 3, 1)])
    budget.append(["Licence", 0.1 + 0.2, False, dt.datetime(2026, 3, 1, 9, 30)])
    budget.append(["Gap", None, None, "line one\nline two"])
    budget["A8"] = "Total"
    budget["B8"] = "=SUM(B2:B3)"
    budget["A9"] = "Docs"
    budget["A9"].hyperlink = "https://example.com/docs"
    budget["A9"].comment = Comment("check this", "reviewer")
    # A stray cell in the last row and column must not blow up time or output size.
    stray = workbook.create_sheet("Stray")
    stray["A1"] = "start"
    stray["XFD1048576"] = "end"
    workbook.create_sheet("Secret").sheet_state = "hidden"
    workbook.save(path)
    return path


def make_pptx(path: Path) -> Path:
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Roadmap"
    slide.placeholders[1].text = "Phase 1\nPhase 2"
    slide.notes_slide.notes_text_frame.text = "Mention the budget."
    second = deck.slides.add_slide(deck.slide_layouts[5])
    second.shapes.title.text = "Limits"
    inch = pptx.util.Inches(1)
    table = second.shapes.add_table(4, 3, inch, inch * 2, inch * 6, inch * 2).table
    for r, row in enumerate(ROWS):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    second.shapes.add_picture(BytesIO(png()), inch, inch * 5)
    deck.save(str(path))
    return path


def generate_all(folder: Path) -> None:
    make_pdf(folder / "sample.pdf")
    make_docx(folder / "sample.docx")
    make_xlsx(folder / "sample.xlsx")
    make_pptx(folder / "sample.pptx")
    (folder / "sample.html").write_text(HTML, encoding="utf-8")
    (folder / "sample.txt").write_bytes("Notes\r\n\r\n    indented café\r\n".encode())
    (folder / "sample.csv").write_bytes(
        'nom;prix;note\r\ncafé;1,50;"a|b"\r\nthé;2,00;"two\nlines"\r\n'.encode()
    )
    (folder / "sample.json").write_text('{"name": "café", "items": [1, 2.50]}', encoding="utf-8")


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    generate_all(target)
