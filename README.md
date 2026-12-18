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

### Command line

Not available yet. Planned:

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
