from __future__ import annotations

from pathlib import Path

import pytest

from tests.fixtures.generate import generate_all


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-golden",
        action="store_true",
        help="Rewrite the expected Markdown files instead of comparing against them.",
    )


@pytest.fixture(scope="session")
def samples(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Directory with one generated sample document per format."""
    folder = tmp_path_factory.mktemp("samples")
    generate_all(folder)
    return folder
