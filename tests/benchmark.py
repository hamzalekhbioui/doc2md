"""Run with python -m tests.benchmark. Generated inputs only, JSON on stdout."""

from __future__ import annotations

import gc
import json
import platform
import sys
import tracemalloc
from importlib.util import find_spec
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from doc2md import __version__, convert
from doc2md.models import PdfEngine
from doc2md.tokenizer import HeuristicCounter
from tests.fixtures.generate import generate_all

REPEATS = 5


def measure(path: Path, engine: PdfEngine = "auto") -> dict[str, object]:
    """Warm the backend, then keep memory tracing out of the timing samples."""
    convert(path, pdf_engine=engine)
    times = []
    for _ in range(REPEATS):
        gc.collect()
        start = perf_counter()
        convert(path, pdf_engine=engine)
        times.append(perf_counter() - start)

    gc.collect()
    tracemalloc.start()
    try:
        result = convert(path, pdf_engine=engine)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    counter = HeuristicCounter()
    return {
        "sample": path.name,
        "engine": result.converter,
        "median_ms": round(median(times) * 1000, 3),
        "peak_python_bytes": peak,
        "raw_tokens": counter.count(result.raw_markdown),
        "optimized_tokens": counter.count(result.markdown),
    }


def main() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        generate_all(root)
        # Exercise page furniture, tables and blank lines on a larger reproducible input.
        pages = [
            f"<!-- page {n} -->\n\nLedger\n\nInvoice {n}\n\n\n"
            f"| Item     | EUR   |\n|----------|-------|\n| Service  | {n}.50  |\n\nPage {n}"
            for n in range(1, 501)
        ]
        (root / "ledger.txt").write_bytes(("\n\n".join(pages) + "\n").encode())
        results = []
        for path in sorted(root.iterdir()):
            if path.suffix == ".pdf":
                results.append(measure(path, "markitdown"))
                if find_spec("pymupdf4llm") is not None:
                    results.append(measure(path, "pymupdf"))
            else:
                results.append(measure(path))

    report = {
        "doc2md": __version__,
        "system": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "repeats": REPEATS,
        "tokenizer": "heuristic",
        "results": results,
    }
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
