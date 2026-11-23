"""Read a snapshot of a JSONL stream from newest to oldest."""

from __future__ import annotations

from collections.abc import Iterator
from typing import BinaryIO


def reverse_lf_lines(stream: BinaryIO, end: int, chunk_bytes: int) -> Iterator[bytes]:
    """Read through BOF when needed, keeping only one unfinished record across chunks."""
    if chunk_bytes <= 0:
        raise ValueError("JSONL chunk size must be positive")
    pending: list[bytes] = []
    position = end
    while position:
        width = min(position, chunk_bytes)
        position -= width
        stream.seek(position)
        raw = stream.read(width)
        if len(raw) != width:
            raise OSError("JSONL stream was truncated during the read")
        first, *rest = raw.split(b"\n")
        if not rest:
            pending.append(first)
            continue
        yield b"".join((rest[-1], *reversed(pending)))
        yield from reversed(rest[:-1])
        pending = [first]
    if pending:
        yield b"".join(reversed(pending))
