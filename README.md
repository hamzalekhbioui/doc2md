# doc2md

Convert documents into clean, structured Markdown for AI coding agents, **locally**.



## Why

AI assistants such as Claude Code, Cursor and Copilot work best with plain, well-structured
text. PDFs, Word files, spreadsheets and slide decks carry layout noise: repeated
headers and footers, page numbers, excess whitespace. `doc2md` will:

- convert PDF, DOCX, XLSX, PPTX, HTML, TXT, CSV and JSON to Markdown;
- remove noise **conservatively**: content fidelity comes before token savings, and
  every removal is recorded;
- report **measured** token estimates before and after optimization (estimates for a
  named tokenizer encoding, not exact counts for every model);
- run entirely offline: no API keys, no LLM calls, no telemetry.

## Usage

Conversion works today from Python:

```python
from doc2md import convert

result = convert("specification.pdf")                    # nothing is written to disk
print(result.markdown)
print(result.warnings)                                   # anything that was left out

convert("specification.pdf", output="specification.md")  # writes the file
```

### Optimization

`convert()` removes layout noise by default and records every piece of text it takes out:

```python
from doc2md import convert, optimize

result = convert("report.pdf")
result.markdown                # optimized
result.raw_markdown            # exactly what the converter extracted
for item in result.optimization.removed:
    print(item.page, item.rule, item.text)

convert("report.pdf", optimize=False)        # skip it
optimize(existing_markdown).markdown         # any Markdown text
```

- Repeated page headers and footers are kept once and removed from later pages. Page
  numbers are dropped when they match the page markers.
- Empty table headers, table padding, extra blank lines and base64 image data are cleaned up.
- Code, math, raw HTML and front matter are never changed.
- Afterwards, every word is accounted for: if one disappeared without being recorded, you
  get an error instead of an incomplete document.

### Token estimates

Token counts need tokenizer data, which is downloaded once (2 to 4 MB). This is the only
time doc2md uses the network:

```bash
doc2md tokenizer download
```

```python
from doc2md import analyze

print(analyze("report.pdf"))
```

```text
report.pdf (57.0 KiB)

Markdown          Tokens        Size
Original           1,092     3.9 KiB
Optimized          1,011     3.6 KiB

Token reduction: 7.4%
Estimated with tiktoken:o200k_base. Other models count differently.
```

"Original" is the Markdown before optimization, since a PDF or Word file has no token count
of its own. How much is saved depends on the document: a clean one may save nothing.

`analyze("report.pdf", tokenizer="heuristic")` needs no download. Compared with
`o200k_base` it is usually within about 10% for European languages, code and tables, and
within about 25% for Arabic, Chinese and Japanese. You can also pass your own tokenizer:
any object with a `name` and a `count(text)` method.

### Command line

Converting from the command line is not available yet. Planned:

```bash
doc2md convert specification.pdf
doc2md analyze specification.pdf
doc2md batch ./documents -o ./markdown --recursive
```

## Supported formats

| Format | Notes |
| --- | --- |
| PDF | One `<!-- page N -->` marker per page. The default engine keeps ruled tables but not headings; the `pymupdf` extra also detects headings and code. |
| DOCX | Headings, lists, tables, links. Page headers/footers and reviewer comments are not converted. |
| XLSX | One table per sheet, with stored formula results. Charts and images are not converted. |
| PPTX | Slide text, tables, chart data and speaker notes. Bullet nesting is flattened. |
| HTML | Scripts and styles are dropped. |
| CSV | Detects `,` `;` tab and `\|` separators. |
| JSON, TXT | Content is kept as is. |

Limitations: no OCR, so scanned PDFs produce a warning instead of text. Images are replaced
by placeholders. In PDFs, tables without ruled lines may come out column by column.

## Development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-extras         # create .venv with runtime, dev and optional dependencies
uv run pytest                # tests (network access is blocked in tests)
uv run ruff check .          # lint
uv run ruff format .         # format
uv run mypy                  # strict type checking
uv run doc2md --version
```

## License

MIT. The optional `doc2md-ai[pymupdf]` extra installs PyMuPDF, which is licensed under the
AGPL (or a commercial license); installing it is opt-in.
