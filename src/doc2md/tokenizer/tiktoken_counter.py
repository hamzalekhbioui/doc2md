"""OpenAI's tiktoken, kept strictly offline.

tiktoken downloads its vocabulary on first use and stores it in a temporary folder that is
cleared on reboot. Here, downloading only ever happens in :func:`download_encoding`, and
the data goes to a permanent per-user cache.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import Final

from platformdirs import user_cache_path

from doc2md.exceptions import TokenizerUnavailableError

DEFAULT_ENCODING: Final = "o200k_base"

# Address and SHA-256 of each vocabulary, as hard-coded in tiktoken. They are needed here to
# tell whether tiktoken would find its data or go online. A test compares them with tiktoken.
_BASE_URL: Final = "https://openaipublic.blob.core.windows.net/encodings"
ENCODINGS: Final = MappingProxyType(
    {
        "o200k_base": "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
        "cl100k_base": "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
    }
)
"""Supported encodings and the checksum of their data."""

_CACHE_VARIABLE: Final = "TIKTOKEN_CACHE_DIR"
# tiktoken's regex engine aborts on whitespace runs of about a million characters.
_LONG_SPACE_RUN: Final = re.compile(r"(\s{10000})")


class TiktokenCounter:
    """Exact for OpenAI models using this encoding, an estimate for any other model."""

    def __init__(self, encoding: str = DEFAULT_ENCODING) -> None:
        """Load the encoding from the local cache, without network access.

        Raises:
            TokenizerUnavailableError: The encoding is unknown or its data isn't downloaded.
        """
        path = _data_path(encoding)
        if not _is_valid(path, encoding):
            raise TokenizerUnavailableError(
                f"The data for tokenizer '{encoding}' is not downloaded. Get it once with "
                f"'doc2md tokenizer download --encoding {encoding}', "
                "or use the 'heuristic' tokenizer, which needs no data."
            )
        import tiktoken  # noqa: PLC0415 - slow import, not needed for conversion

        with _cache_folder(path.parent):
            self._encoding = tiktoken.get_encoding(encoding)
        self.name = f"tiktoken:{encoding}"

    def count(self, text: str) -> int:
        """Return the number of tokens in ``text``."""
        # encode_ordinary: text such as "<|endoftext|>" in a document is just text.
        return sum(
            len(self._encoding.encode_ordinary(part)) for part in _LONG_SPACE_RUN.split(text)
        )


def download_encoding(encoding: str = DEFAULT_ENCODING) -> Path:
    """Download the data of an encoding (2 to 4 MB) unless it is already there.

    This is the only function in doc2md that uses the network. It sends nothing about you
    or your documents.

    Raises:
        TokenizerUnavailableError: The encoding is unknown or the download failed.
    """
    path = _data_path(encoding)
    if _is_valid(path, encoding):
        return path
    from tiktoken.load import read_file_cached  # noqa: PLC0415

    try:
        with _cache_folder(path.parent):
            read_file_cached(_url(encoding), ENCODINGS[encoding])
    except (OSError, ValueError) as exc:  # network errors are OSErrors, bad data ValueErrors
        raise TokenizerUnavailableError(
            f"Could not download the data for '{encoding}': {exc}"
        ) from exc
    return path


def _url(encoding: str) -> str:
    return f"{_BASE_URL}/{encoding}.tiktoken"


def _data_path(encoding: str) -> Path:
    if encoding not in ENCODINGS:
        raise TokenizerUnavailableError(
            f"Unknown encoding '{encoding}'. Available: {', '.join(ENCODINGS)}."
        )
    configured = os.environ.get(_CACHE_VARIABLE)
    folder = Path(configured) if configured else user_cache_path("doc2md") / "tiktoken"
    # tiktoken names cached files after the hash of their address.
    name = hashlib.sha1(_url(encoding).encode(), usedforsecurity=False).hexdigest()
    return folder / name


def _is_valid(path: Path, encoding: str) -> bool:
    # On a checksum mismatch tiktoken would silently download again, so check it first.
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() == ENCODINGS[encoding]
    except OSError:
        return False


@contextmanager
def _cache_folder(folder: Path) -> Iterator[None]:
    """Point tiktoken at ``folder``; an environment variable is the only way to do so."""
    previous = os.environ.get(_CACHE_VARIABLE)
    os.environ[_CACHE_VARIABLE] = str(folder)
    try:
        yield
    finally:
        if previous is None:
            del os.environ[_CACHE_VARIABLE]
        else:
            os.environ[_CACHE_VARIABLE] = previous
