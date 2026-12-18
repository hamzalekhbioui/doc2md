"""A token estimate that needs no data files.

Dividing characters by four is off by 40% for plain English and for Markdown tables, in
opposite directions. Counting words, numbers and symbols separately, as real tokenizers
do, is far closer. The constants were fitted to ``o200k_base``: expect about 10% error for
European languages, code and tables, and up to about 25% for Arabic, Chinese and Japanese.
"""

from __future__ import annotations

import math
import re
from typing import Final

_PIECES: Final = re.compile(
    r"(?P<latin>[A-Za-z\u00c0-\u024f]+)"
    r"|(?P<number>\d+)"
    r"|(?P<cjk>[\u2e80-\ud7ff\uf900-\ufaff]+)"
    r"|(?P<other>[^\W\d_]+)"  # letters of all remaining scripts
    r"|(?P<symbols>_+|[^\w\s]+)"
    r"|(?P<space>\s*\n\s*|[^\S\n]{2,})"  # single spaces belong to the next word
)
_LATIN_WHOLE_WORD: Final = 8
_LATIN_CHARS_PER_EXTRA_TOKEN: Final = 4
_ACCENTED_WORD_EXTRA: Final = 0.6
_DIGITS_PER_TOKEN: Final = 3
_TOKENS_PER_CJK_CHAR: Final = 0.7
_OTHER_CHARS_PER_TOKEN: Final = 4
_TOKENS_PER_SPACE_RUN: Final = 0.5


class HeuristicCounter:
    """Estimates tokens from the structure of the text. Works offline without setup."""

    name = "heuristic"

    def count(self, text: str) -> int:
        """Estimate the number of tokens in ``text``."""
        return math.ceil(sum(map(_cost, _PIECES.finditer(text))))


def _cost(piece: re.Match[str]) -> float:
    text = piece.group()
    length = len(text)
    match piece.lastgroup:
        case "latin":
            extra = max(0, length - _LATIN_WHOLE_WORD) / _LATIN_CHARS_PER_EXTRA_TOKEN
            return 1 + extra + (0 if text.isascii() else _ACCENTED_WORD_EXTRA)
        case "number":
            return math.ceil(length / _DIGITS_PER_TOKEN)
        case "cjk":
            return length * _TOKENS_PER_CJK_CHAR
        case "other":
            return max(1, length / _OTHER_CHARS_PER_TOKEN)
        case "symbols":
            # Runs such as "-----" are single tokens; mixed ones pair up roughly.
            return 1 if len(set(text)) == 1 else math.ceil(length / 2)
        case _:
            return _TOKENS_PER_SPACE_RUN
