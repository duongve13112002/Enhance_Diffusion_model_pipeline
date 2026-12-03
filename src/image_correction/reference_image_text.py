"""Decision 760: the text a kept reference image shows, read with the configured OCR readers.

Used only when ``generation_pipeline.enhancement.reference_text_check`` is true. Each image is
read once per cache (the caller owns one cache per job, keyed by the image SHA-256); every
configured reader reads it. A reader that fails, or that reports an incomplete, truncated or
malformed reading, makes the whole read unavailable: a reference whose text could not be read
never passes the check (fail closed, never a silent skip). The text is held in memory only and
never enters a record; the caller records hashes and counts.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Sequence
from typing import Final

from .text_check import ReaderFailure, TextReader, reading_from_response

# Protocol-bound closed reason: a reference's text could not be read completely.
REFERENCE_TEXT_UNREADABLE: Final = "reference_text_unreadable"


class ReferenceTextUnreadableError(RuntimeError):
    """At least one configured reader could not read one reference image completely."""


class ReferenceImageTextReader:
    """The configured ``text_verification`` readers, applied to one reference image at a time."""

    def __init__(self, readers: Sequence[TextReader]) -> None:
        if not readers:
            raise ValueError("a reference text check needs at least one OCR reader")
        ids = [reader.reader_id for reader in readers]
        if len(set(ids)) != len(ids):
            raise ValueError("reference text readers must have distinct reader_id values")
        self._readers = tuple(readers)

    @property
    def reader_ids(self) -> tuple[str, ...]:
        return tuple(reader.reader_id for reader in self._readers)

    async def texts(
        self, sha256: str, data: bytes, cache: dict[str, tuple[str, ...]]
    ) -> tuple[str, ...]:
        """One text per reader (its lines joined), cached by ``sha256`` in ``cache``."""

        cached = cache.get(sha256)
        if cached is not None:
            return cached
        outcomes = await asyncio.gather(*(self._ask(reader, data) for reader in self._readers))
        cache[sha256] = tuple(outcomes)
        return cache[sha256]

    @staticmethod
    async def _ask(reader: TextReader, data: bytes) -> str:
        try:
            # The reader blocks on its own event loop, so it runs in a worker thread.
            response = await asyncio.to_thread(reader.read, data)
        except Exception:
            raise ReferenceTextUnreadableError(reader.reader_id) from None
        reading = reading_from_response(
            reader.reader_id, response, source_sha256=hashlib.sha256(data).hexdigest()
        )
        if isinstance(reading, ReaderFailure) or not reading.is_complete:
            raise ReferenceTextUnreadableError(reader.reader_id)
        return "\n".join(reading.lines)


__all__ = [
    "REFERENCE_TEXT_UNREADABLE",
    "ReferenceImageTextReader",
    "ReferenceTextUnreadableError",
]
