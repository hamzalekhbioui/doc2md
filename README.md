# doc2md

Convert documents into clean, structured Markdown for AI coding agents, **locally**.

> **Status: pre-alpha.** The project foundation is in place, but document conversion is
> not implemented yet. The commands below show the planned interface.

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

## Planned usage

```bash
doc2md convert specification.pdf            # writes specification.md
doc2md analyze specification.pdf            # token estimates, converted vs optimized
doc2md batch ./documents -o ./markdown --recursive
```

```python
from doc2md import convert

result = convert("specification.pdf")
print(result.markdown)
```

## Development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                      # create .venv with runtime + dev dependencies
uv run pytest                # tests (network access is blocked in tests)
uv run ruff check .          # lint
uv run ruff format .         # format
uv run mypy                  # strict type checking
uv run doc2md --version
```

## License

MIT. Some optional extras (planned: `doc2md-ai[pymupdf]` for higher-quality PDF
conversion) depend on AGPL-licensed libraries; installing them is opt-in.
