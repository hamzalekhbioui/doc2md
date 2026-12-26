"""Reviewed JSON values for the public results, including the two CLI JSON streams."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import doc2md
from doc2md.cli import app


@pytest.fixture
def notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    source = Path("notes.txt")
    text = "\n\n".join(f"<!-- page {i} -->\n\nSummary\nItem {i}" for i in range(1, 4))
    source.write_bytes(f"{text}\n".encode())
    return source


def test_conversion_and_optimization_json(notes: Path) -> None:
    raw = notes.read_text(encoding="utf-8")
    clean = (
        "<!-- page 1 -->\n\nSummary\nItem 1\n\n"
        "<!-- page 2 -->\n\nItem 2\n\n<!-- page 3 -->\n\nItem 3\n"
    )
    report = {
        "chars_before": 98,
        "chars_after": 82,
        "changes": {"page-furniture": 2},
        "removed": [
            {"rule": "page-furniture", "page": 2, "text": "Summary"},
            {"rule": "page-furniture", "page": 3, "text": "Summary"},
        ],
    }
    assert json.loads(doc2md.convert(notes).model_dump_json()) == {
        "source": "notes.txt",
        "format": "txt",
        "converter": "text",
        "markdown": clean,
        "raw_markdown": raw,
        "optimized": True,
        "optimization": report,
        "title": None,
        "page_count": None,
        "metadata": {},
        "warnings": [],
        "output_path": None,
    }
    markdown = notes.with_suffix(".md")
    markdown.write_bytes(raw.encode())
    for result in (doc2md.optimize(raw), doc2md.optimize_file(markdown)):
        assert json.loads(result.model_dump_json()) == {
            "markdown": clean,
            "report": report,
            "warnings": [],
            "output_path": None,
        }


def test_analyze_json(notes: Path) -> None:
    expected = {
        "source": "notes.txt",
        "source_bytes": 98,
        "tokenizer": "heuristic",
        "original": {"tokens": 32, "size_bytes": 98},
        "optimized": {"tokens": 29, "size_bytes": 82},
        "warnings": [],
        "saved_tokens": 3,
        "reduction_percent": 9.4,
    }
    report = doc2md.analyze(notes, tokenizer="heuristic")
    assert json.loads(report.model_dump_json()) == expected
    args = ["analyze", str(notes), "--tokenizer", "heuristic", "--json"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == expected


def test_batch_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    docs, out = Path("docs"), Path("out")
    docs.mkdir()
    out.mkdir()
    for name in ("a.txt", "b.pdf", "c.txt", "d.unknown"):
        (docs / name).write_bytes(b"abc")
    (out / "c.md").write_bytes(b"existing")
    expected = {
        "source": "docs",
        "output": "out",
        "items": [
            {
                "source": str(docs / "a.txt"),
                "status": "converted",
                "output_path": str(out / "a.md"),
                "error": None,
                "warnings": [],
            },
            {
                "source": str(docs / "b.pdf"),
                "status": "failed",
                "output_path": None,
                "error": "File does not look like a PDF (no %PDF header).",
                "warnings": [],
            },
            {
                "source": str(docs / "c.txt"),
                "status": "skipped",
                "output_path": str(out / "c.md"),
                "error": None,
                "warnings": [],
            },
        ],
        "unsupported": [str(docs / "d.unknown")],
        "not_attempted": 0,
        "converted": 1,
        "skipped": 1,
        "failed": 1,
    }
    result = CliRunner().invoke(app, ["batch", "docs", "-o", "out", "--json"])
    assert result.exit_code == 3
    assert json.loads(result.stdout) == expected
    assert (out / "c.md").read_bytes() == b"existing"
    (out / "a.md").unlink()
    assert json.loads(doc2md.convert_batch(docs, out).model_dump_json()) == expected
