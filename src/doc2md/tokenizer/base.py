"""The contract for token counters. Implement it to plug in another tokenizer."""

from __future__ import annotations

from typing import Protocol


class TokenCounter(Protocol):
    """Counts tokens the way one particular tokenizer would."""

    @property
    def name(self) -> str:
        """Shown next to every count, e.g. ``"tiktoken:o200k_base"``."""
        ...

    def count(self, text: str) -> int:
        """Return the number of tokens in ``text``."""
        ...
