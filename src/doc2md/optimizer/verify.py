"""The safety net: proves that no word vanished without being recorded."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from doc2md.exceptions import OptimizationIntegrityError
from doc2md.optimizer.edits import Edit


def verify_content(before: str, after: str, edits: Iterable[Edit]) -> None:
    """Check that ``after`` is ``before`` with exactly the recorded edits applied.

    Raises:
        OptimizationIntegrityError: A word was lost, duplicated or invented.
    """
    removed: Counter[str] = Counter()
    added: Counter[str] = Counter()
    for edit in edits:
        removed.update(_words(edit.removed))
        added.update(_words(edit.added))
    expected = _words(before)
    expected.update(added)
    actual = _words(after)
    actual.update(removed)
    if expected != actual:
        difference = (expected - actual) or (actual - expected)
        sample = ", ".join(repr(word[:40]) for word in list(difference)[:5])
        raise OptimizationIntegrityError(
            f"Optimization would have changed content without recording it ({sample}). "
            "This is a bug in doc2md; convert without optimization to work around it."
        )


def _words(text: str) -> Counter[str]:
    return Counter(re.findall(r"\w+", text))
