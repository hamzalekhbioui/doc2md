from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import settings

from tests.fixtures.generate import generate_all

# Deadlines make slow CI machines fail at random. For a thorough search, run:
#   uv run pytest --hypothesis-profile=thorough tests/unit/test_optimizer.py
settings.register_profile("default", deadline=None)
settings.register_profile("thorough", deadline=None, max_examples=8000)
settings.load_profile("default")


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
