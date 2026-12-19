# doc2md

Convert documents into clean Markdown for AI tools, **locally**. Your files never leave your
computer.

Supports PDF, DOCX, XLSX, PPTX, HTML, CSV, JSON and TXT.

## Install

Requires Python 3.12+. Not on PyPI yet, so install from GitHub with
[uv](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/hamzalekhbioui/doc2md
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

## Python

To use it in your own project: `uv add git+https://github.com/hamzalekhbioui/doc2md`

```python
from doc2md import convert

result = convert("report.pdf")  
print(result.markdown)
print(result.warnings)  
```
## Development

```bash
uv sync --all-extras
uv run pytest
uv run ruff check .
uv run mypy
```

## License

MIT. The optional `pymupdf` engine is licensed under the AGPL.
