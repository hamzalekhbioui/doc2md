"""Token counting. All counts are estimates for one named tokenizer."""

from __future__ import annotations

from doc2md.models import TokenizerName
from doc2md.tokenizer.base import TokenCounter
from doc2md.tokenizer.heuristic import HeuristicCounter
from doc2md.tokenizer.tiktoken_counter import (
    DEFAULT_ENCODING,
    ENCODINGS,
    TiktokenCounter,
    download_encoding,
)

__all__ = [
    "DEFAULT_ENCODING",
    "ENCODINGS",
    "HeuristicCounter",
    "TiktokenCounter",
    "TokenCounter",
    "download_encoding",
    "get_counter",
]


def get_counter(
    name: TokenizerName = "tiktoken", *, encoding: str = DEFAULT_ENCODING
) -> TokenCounter:
    """Return a built-in counter. ``encoding`` only applies to tiktoken.

    Raises:
        TokenizerUnavailableError: The encoding is unknown or its data isn't downloaded.
    """
    return HeuristicCounter() if name == "heuristic" else TiktokenCounter(encoding)
