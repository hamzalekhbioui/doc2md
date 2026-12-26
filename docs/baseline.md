# Phase 0 compatibility and performance baseline

The reference is doc2md-ai 0.1.0 at `ac06226` with its committed `uv.lock`. Use the same
engine and dependency versions on both sides of a comparison. The package version stays
at 0.1.0 for this test and documentation change.

## How a document moves through the package

1. `cli.py` translates Typer arguments into library calls. `__init__.py` exports the
   Python API. `models.py` defines validated options and serializable results.
2. `api.convert` validates the input through `files.py` and checks any requested output
   before extraction. The default input limit is 200 MiB. Office archives also have a
   1 GiB limit on the declared uncompressed total.
3. `converters/registry.py` selects a converter. PDF auto-selection prefers the optional
   PyMuPDF4LLM backend when installed. Otherwise the MarkItDown path uses pypdf to split
   pages and pdfplumber for ruled tables. A named missing engine raises an error.
   DOCX, PPTX and HTML use MarkItDown, XLSX uses openpyxl, and TXT, CSV and JSON use
   the text converter.
4. Converters return text or separate PDF pages. The API assembles `raw_markdown`.
   The optimizer can use the original page boundaries even when the caller hides page
   markers. It parses blocks, repeats ordered passes until stable, then checks word
   frequencies against recorded edits. This check alone cannot detect reordered words,
   punctuation changes or missing content from extraction.
5. The API returns a result with warnings and an optional optimization report.
   `files.write_text_atomic` writes requested UTF-8 output through a temporary sibling
   file. The overwrite check does not serialize concurrent writers.

## What must keep working

| Interface | Reference behavior |
| --- | --- |
| `convert(source)` | Returns raw and optimized Markdown in memory. Optimization and PDF page markers default on. The CLI writes a sibling `.md` unless given `--stdout` or `-o`. |
| `optimize(markdown)` | Cleans a string. Recognizes saved page markers outside protected regions. |
| `optimize_file(source)` | Accepts `.md` and `.markdown`. Python writes only when requested. The CLI defaults to a separate `.optimized` file. In-place updates refuse guessed encodings. |
| `convert_batch(source, output)` | Sequential, non-recursive by default. Plans names before filtering, skips existing output, isolates failures and reports progress in order. |
| `analyze(source)` | Compares raw and optimized Markdown. The default tokenizer requires cached `o200k_base` data. The heuristic works without a download. |
| CLI | Markdown and JSON go to stdout. Progress and warnings go to stderr. Exit codes are 0 for success, 1 for failure, 2 for usage errors and 3 for partial batch failure. |

The tests in [compatibility](../tests/compatibility/) check exports, argument binding,
defaults, CLI spellings, exit codes and reviewed JSON values. New optional arguments and
exports are allowed. Review any change to serialized fields, including nulls and computed
totals. The [regression cases](../tests/regression/) cover mixed PDF pages, literal page
markers inside multilingual Markdown and failed in-place decoding.

The [golden files](../tests/integration/golden/) capture raw output with warnings and
optimized Markdown for every supported format and both PDF engines. Keep these fixtures
unchanged for default behavior. Add separate expectations for opt-in behavior. Never
regenerate snapshots just to make a test pass.

## Reproduce the checks

Run from the repository root with uv. Use `--no-sync` after each locked sync to preserve
the selected extra.

```sh
uv sync --locked --python 3.12
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync mypy
uv run --no-sync pytest --cov --cov-report=term

uv sync --locked --python 3.12 --all-extras
uv run --no-sync pytest --cov --cov-report=term
uv run --no-sync python -m tests.benchmark
uv build
```

The standard suite disables network sockets. Run `uv run --no-sync pytest -m network`
separately to check the two public tokenizer downloads with temporary caches.
For a focused check use `uv run --no-sync pytest tests/compatibility tests/regression`.

## Recorded results

Windows AMD64, CPython 3.12.13, uv 0.11.6. Coverage includes branches and has an 80%
minimum. The initial run covered the original unit and integration suites. Phase 0
adds 26 cases. The two network cases passed separately. The offline runs used
`-p no:cacheprovider` after a Windows cache permission error.

| Suite | Passed | Skipped | Coverage |
| --- | ---: | ---: | ---: |
| Original, default dependencies | 311 | 16 | 95.08% |
| Phase 0, default dependencies | 337 | 16 | 95.27% |
| Phase 0, all extras | 346 | 7 | 96.19% |

Seven skips concern POSIX permissions or symlinks. The other nine require the optional
PDF engine. The GitHub Actions matrix covers Python 3.12–3.14 on Linux, macOS and Windows.
It runs on pushes to `main` and `develop/v2`, and on pull requests.

### Performance reference

[The benchmark](../tests/benchmark.py) creates temporary samples for all eight formats and
a larger synthetic ledger with 500 page markers. Each row measures `convert()` in memory
after one warm-up. Times are medians of five calls. A separate call measures peak Python
allocations with `tracemalloc`, which excludes most native library memory. Token counts are
offline heuristic estimates computed after measurement. Output file writes, input generation
and tokenizer loading are outside the timed interval.

| Input | Engine | Median ms | Peak Python bytes | Raw tokens | Optimized tokens |
| --- | --- | ---: | ---: | ---: | ---: |
| ledger.txt | text | 225.581 | 1778556 | 19250 | 13752 |
| sample.csv | text | 3.980 | 21497 | 42 | 42 |
| sample.docx | markitdown | 462.975 | 14616811 | 92 | 86 |
| sample.html | markitdown | 11.753 | 88830 | 96 | 96 |
| sample.json | text | 3.326 | 12537 | 22 | 22 |
| sample.pdf | markitdown | 54.572 | 738919 | 134 | 112 |
| sample.pdf | pymupdf | 87.970 | 377440 | 134 | 112 |
| sample.pptx | markitdown | 42.033 | 274839 | 93 | 93 |
| sample.txt | text | 2.630 | 12533 | 5 | 5 |
| sample.xlsx | openpyxl | 31.017 | 303775 | 143 | 132 |

Compare repeated runs on the same machine using the same interpreter, inputs, engine and
lockfile. Investigate sustained increases over 5% in time or 10% in peak Python allocations.
Small samples are sensitive to background load. These are review thresholds, not CI failures.
Use the golden comparisons to check content independently of token savings.

## Dependency upgrades

1. Keep dependency updates separate from feature changes. Record the reason and the
   package versions involved. Check Python support, license and offline behavior.
2. Update the intended package with `uv lock --upgrade-package NAME` and inspect the
   transitive diff. Keep optional backends optional. Check MarkItDown's internal HTML
   and PDF helpers, openpyxl's sparse cell access and tiktoken's vocabulary cache contract
   when those dependencies change.
3. Run both locked configurations, compare the benchmark and review golden and JSON
   differences. Investigate changed results before accepting a new baseline. Run the
   network tests when tokenizer data or caching changes.
4. Build and smoke-test the wheel in isolation. Keep the prior dependency constraints
   and lockfile available together for rollback if compatibility checks fail.
