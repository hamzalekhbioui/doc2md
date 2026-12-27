# Extracting PDFs

The `convert` command and Python function accept the same optional PDF controls.
Existing calls keep their engine selection, extraction and optimization defaults.
Both the standard MarkItDown backend and the optional PyMuPDF backend support these options.
They use the existing local pdfplumber dependency for geometry analysis.

## Start with a few pages

```bash
doc2md convert report.pdf --pages 1,3-5 --stdout --diagnostics
doc2md convert report.pdf --pages 3-5 --layout enhanced --repair-hyphenation -o excerpt.md
```

Page numbers start at 1. Ranges include both ends. Duplicates and overlaps are
combined in source order. Empty, reversed, zero and out-of-bounds ranges fail before
output is written. The selected pages keep their original numbers in Markdown comments
and optimization reports. `page_count` counts selected pages, including blank pages.
Use `--no-page-markers` to omit the comments.

```python
from doc2md import convert

result = convert(
    "report.pdf",
    pages="1,3-5",
    pdf_engine="markitdown",
    layout="enhanced",
    tables="enhanced",
    repair_hyphenation=True,
    diagnostics=True,
)
print(result.markdown)
print(result.metadata["pdf.page.3"])
print(result.warnings)
```

Diagnostics go to stderr on the CLI and to `metadata` keys named `pdf.page.N` in Python.
They indicate pages without extracted text, geometry analysis, table evidence, rotation
correction and fallbacks where applicable. A page without text may be blank or scanned.
These options do not perform OCR.

## Reading order and text

`--layout enhanced` uses word positions to read two columns, estimate heading levels from
page font sizes, join close paragraph lines, indent lists and separate dotted contents
entries. It marks likely small numbered footnotes near the bottom as block quotes.
It also normalizes Unicode prose to NFC, expands common Latin ligatures and handles
sideways text caused by page rotation.

This is a second extraction pass. It can cost more time and memory, and complex layouts,
mixed text directions, sparse pages and unusual fonts may still need review. The enhanced
renderer may change a backend's formatting. If geometry analysis fails or cannot account
for extracted text, a warning identifies the fallback. Inspect the result before relying
on inferred reading order.

`--repair-hyphenation` joins alphabetic fragments across line breaks when the next
fragment begins with lowercase text. A genuine compound split at a line break can be
joined too. Leave the option off for literal transcription. Some engines already repair
split words. `--raw` skips the Markdown optimizer and retains the requested extraction
settings. To compare against standard extraction, omit the enhancement flags.

## Tables and CSV

```bash
doc2md convert ledger.pdf --tables enhanced --no-page-markers -o ledger.md
doc2md convert ledger.pdf --tables html --export-tables csv -o ledger-html.md
```

| Option | Behavior |
| --- | --- |
| `--tables standard` | Keeps the selected backend's table behavior with the standard layout. |
| `--tables enhanced` | Detects ruled grids and aligned borderless rows. Right-aligns numeric columns and preserves line breaks as `<br>`. |
| `--tables html` | Uses the same detection with escaped HTML cells and explicit row and column spans for merged cells. |
| `--export-tables DIR` | Writes numbered UTF-8 CSV files such as `csv/ledger-table-001.csv`. Used alone, this leaves Markdown unchanged. |

For a borderless table the detector requires at least three aligned rows including a
header and a labeled numeric column. Purely textual grids can remain prose. Detection
reports describe the evidence for a table, not a measured probability of correctness.

A table near the bottom of one page can continue near the top of the next when the
headers, geometry and type match, no prose intervenes and neither has merged cells.
CSV combines these fragments with a single header. Marked Markdown retains a complete
table on each page. With enhanced or HTML tables and no page markers the fragments
become one table. Skipping an intervening page prevents a join.

CSV preserves multiline cell text and leading zeros. A merged cell's value appears in
its top-left position. Open untrusted CSV as text if your spreadsheet program evaluates
formulas. Existing files require `--force` or `overwrite=True`. The converter checks
destinations before writing and replaces each file atomically. An I/O error can still
leave earlier files in a multi-file export. No detected tables produces a warning.

In Python, pass `export_tables="csv"` to write CSV files. Leave both `output` and
`export_tables` unset for in-memory conversion. These settings apply to single PDF
conversion. Batch, optimization and analysis commands keep their existing interfaces.
