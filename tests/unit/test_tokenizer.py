from __future__ import annotations

import inspect
import os
from pathlib import Path

import pytest
import tiktoken
import tiktoken.load
from tiktoken_ext import openai_public

from doc2md import TokenizerUnavailableError
from doc2md.tokenizer import (
    ENCODINGS,
    HeuristicCounter,
    TiktokenCounter,
    download_encoding,
    get_counter,
    tiktoken_counter,
)


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty tokenizer cache."""
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def byte_tokenizer(cache: Path, monkeypatch: pytest.MonkeyPatch) -> TiktokenCounter:
    """The real tiktoken engine with a tiny vocabulary: one token per byte."""
    encoding = tiktoken.Encoding(
        name="bytes",
        pat_str=r"\s+(?!\S)|\s+|\S+",
        mergeable_ranks={bytes([value]): value for value in range(256)},
        special_tokens={"<|endoftext|>": 256},
    )
    monkeypatch.setattr(tiktoken_counter, "_is_valid", lambda *_: True)
    monkeypatch.setattr(tiktoken, "get_encoding", lambda _: encoding)
    return TiktokenCounter()


# --- tiktoken ------------------------------------------------------------------------


def test_missing_data_is_explained_and_never_downloaded(cache: Path) -> None:
    # Sockets are blocked in tests, so an attempt to download would fail differently.
    with pytest.raises(TokenizerUnavailableError, match="doc2md tokenizer download"):
        TiktokenCounter()
    assert list(cache.iterdir()) == []


def test_damaged_data_is_not_silently_downloaded_again(cache: Path) -> None:
    path = tiktoken_counter._data_path("o200k_base")
    path.write_bytes(b"damaged")
    with pytest.raises(TokenizerUnavailableError, match="not downloaded"):
        TiktokenCounter()
    assert path.read_bytes() == b"damaged"


def test_unknown_encoding() -> None:
    with pytest.raises(TokenizerUnavailableError, match="Available: o200k_base"):
        TiktokenCounter("gpt-9")


def test_failed_download_is_reported(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> bytes:
        raise ConnectionError("no route to host")

    monkeypatch.setattr(tiktoken.load, "read_file", fail)
    with pytest.raises(TokenizerUnavailableError, match="no route to host"):
        download_encoding()


def test_tampered_download_is_rejected(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tiktoken.load, "read_file", lambda _: b"not the real data")
    with pytest.raises(TokenizerUnavailableError, match="Hash mismatch"):
        download_encoding()
    assert list(cache.iterdir()) == []


def test_default_cache_is_permanent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TIKTOKEN_CACHE_DIR", raising=False)
    assert "doc2md" in tiktoken_counter._data_path("o200k_base").parts


def test_environment_is_restored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TIKTOKEN_CACHE_DIR", raising=False)
    with tiktoken_counter._cache_folder(tmp_path):
        assert os.environ["TIKTOKEN_CACHE_DIR"] == str(tmp_path)
    assert "TIKTOKEN_CACHE_DIR" not in os.environ


def test_addresses_and_checksums_match_tiktoken() -> None:
    # If tiktoken moves its data, our offline check would look for the wrong file.
    for encoding, checksum in ENCODINGS.items():
        source = inspect.getsource(getattr(openai_public, encoding))
        assert tiktoken_counter._url(encoding) in source
        assert checksum in source


def test_special_tokens_in_documents_are_plain_text(byte_tokenizer: TiktokenCounter) -> None:
    assert byte_tokenizer.count("<|endoftext|>") == 13


def test_huge_whitespace_runs_do_not_crash(byte_tokenizer: TiktokenCounter) -> None:
    # Passed on whole, a run this long makes tiktoken's regex engine abort.
    assert byte_tokenizer.count("a" + " " * 1_500_000 + "b") == 1_500_002


@pytest.mark.network
@pytest.mark.enable_socket
@pytest.mark.parametrize(("encoding", "tokens"), [("o200k_base", 4), ("cl100k_base", 4)])
def test_real_data_downloads_once_and_then_works_offline(
    cache: Path, monkeypatch: pytest.MonkeyPatch, encoding: str, tokens: int
) -> None:
    path = download_encoding(encoding)
    assert [path] == list(cache.iterdir())

    def fail(*_: object) -> bytes:
        raise AssertionError("went online again")

    monkeypatch.setattr(tiktoken.load, "read_file", fail)
    assert download_encoding(encoding) == path
    counter = TiktokenCounter(encoding)
    assert counter.name == f"tiktoken:{encoding}"
    assert counter.count("Hello, world!") == tokens
    assert counter.count("a" + " " * 1_500_000 + "b") > 0


# --- heuristic -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "real"),  # real: tokens counted with o200k_base
    [
        (
            "Before you begin, make sure that the administrator has granted access to the "
            "shared folder. If installation fails, restart the computer and try again.",
            28,
        ),
        ("| Endpoint | Method | Limit |\n| --- | --- | --- |\n| /charge | POST | 100/min |", 24),
        ("def convert(path: str) -> int:\n    return len(path.split('/'))", 16),
        ("开始之前，请确保管理员已授予共享文件夹的访问权限。", 15),
    ],
)
def test_heuristic_is_close_to_a_real_tokenizer(text: str, real: int) -> None:
    assert HeuristicCounter().count(text) == pytest.approx(real, rel=0.3)


def test_heuristic_handles_odd_input() -> None:
    counter = HeuristicCounter()
    assert counter.count("") == 0
    assert counter.count(" " * 1_000_000) == 1
    assert counter.count("-" * 1_000_000) == 1
    assert counter.count("a\ud800b") > 0


def test_get_counter() -> None:
    assert get_counter("heuristic").name == "heuristic"
