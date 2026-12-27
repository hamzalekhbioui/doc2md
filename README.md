# doc2md

Convert documents into clean Markdown for AI tools, **locally**. Your files never leave your
computer.

Supports PDF, DOCX, XLSX, PPTX, HTML, CSV, JSON and TXT.

## Install

Requires Python 3.12+. Install with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install doc2md-ai
```

## Command line

```bash
doc2md convert report.pdf            
doc2md convert report.pdf -o out.md  
doc2md convert report.pdf --raw      
doc2md batch docs -o out --recursive
doc2md optimize notes.md             
doc2md tokenizer download            
doc2md analyze report.pdf            
```

`convert` and `optimize` don't overwrite an existing output file unless you add `--force`.
`batch` converts a whole folder: it skips existing files and continues if a document fails.
Run `doc2md convert --help` or `doc2md batch --help` for all options.

## PDF extraction options

Select original page numbers, reconstruct the layout, or export tables locally.
These options are available on `convert` and leave existing commands unchanged.

```bash
doc2md convert report.pdf --pages 1,3-5 --layout enhanced --diagnostics
doc2md convert report.pdf --tables enhanced --export-tables tables --stdout
```

See the [PDF guide](docs/pdf.md) for merged cells, multi-page tables, hyphenation
and examples for both PDF engines.

## Python

To use it in your own project: `uv add doc2md-ai`

```python
from doc2md import convert

result = convert("report.pdf")  
print(result.markdown)
print(result.warnings)  
```
## Development

See the [compatibility and performance baseline](docs/baseline.md) for the architecture,
public contracts, benchmark procedure and dependency upgrade checklist.

```bash
uv sync --all-extras
uv run pytest
uv run ruff check .
uv run mypy
```

## License

MIT. The optional `pymupdf` engine is licensed under the AGPL.
