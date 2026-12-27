"""The working document passes operate on, and the record of what they change."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from doc2md.models import OptimizationRule
from doc2md.optimizer.blocks import Block


@dataclass(frozen=True, slots=True)
class Page:
    """One page, or the whole document when the format has no pages."""

    number: int | None
    blocks: tuple[Block, ...]
    source_position: int | None = None


@dataclass(frozen=True, slots=True)
class Edit:
    """One change made by a pass.

    ``removed`` and ``added`` hold the exact text whenever words are affected. They stay
    empty for changes that only touch layout.
    """

    rule: OptimizationRule
    page: int | None = None
    removed: str = ""
    added: str = ""


type Document = tuple[Page, ...]
type Pass = Callable[[Document], tuple[Document, list[Edit]]]
