"""Framed JSON protocol ``ocr-worker-1`` between the OCR front and one reader worker.

Standard library only: the file is imported as ``image_correction.ocr_worker_wire`` by the
front and loaded by path by the worker scripts, which run in reader venvs that hold neither
this package nor FastAPI/Pydantic. A frame is a 4-byte big-endian length followed by one
UTF-8 JSON object. Every frame carries ``{version, generation, kind}`` plus the exact field
set of its kind; unknown, missing, duplicated or non-finite content is a protocol error.
"""

from __future__ import annotations

import json
import struct
from typing import Any, BinaryIO, Final

VERSION: Final = "ocr-worker-1"
# Protocol-bound: the 4-byte length prefix (``!I``) allows just under 4 GiB. One frame is held in
# memory whole while it is parsed, so a profile chooses the actual limit, up to this width. The
# value equals ``wait_limits.UINT32_MAX``; this module may not import the package (reader venvs).
MAX_FRAME_BYTES: Final = 2**32 - 1
MAX_GENERATION: Final = 2**63 - 1
# Protocol-bound parser limit on nesting inside a frame.
MAX_DEPTH: Final = 16
# Protocol-bound: the chunk of one stream read, so a declared frame size never becomes one
# allocation (the editor and SAM 3 worker protocols read in the same 1 MiB chunks).
_READ_CHUNK_BYTES: Final = 1024 * 1024

# Exact field sets per frame kind. Parent to child: init, run, shutdown. Child to parent:
# ready, result, error, closed.
FIELDS: Final[dict[str, frozenset[str]]] = {
    "init": frozenset({"config"}),
    "run": frozenset({"batch", "items"}),
    "shutdown": frozenset(),
    "ready": frozenset({"report"}),
    "result": frozenset({"batch", "items"}),
    "error": frozenset({"code"}),
    "closed": frozenset({"release"}),
}
# Protocol-bound: codes a worker may report; the front maps each to an ``ocr-v1`` code.
WORKER_ERROR_CODES: Final = frozenset(
    {
        "runtime_incompatible",
        "device_unavailable",
        "precision_unsupported",
        "resource_unavailable",
        "setup_refused",
        "reader_failed",
        "cleanup_failed",
    }
)


class WireError(RuntimeError):
    """A generation-fatal protocol violation; the front kills the worker."""


def validate_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= MAX_FRAME_BYTES:
        raise ValueError("OCR worker frame limit is invalid")


def envelope(generation: int, kind: str, **fields: Any) -> dict[str, Any]:
    if type(generation) is not int or not 1 <= generation <= MAX_GENERATION:
        raise WireError("OCR worker generation is invalid")
    if kind not in FIELDS or set(fields) != FIELDS[kind]:
        raise WireError("OCR worker frame fields are invalid")
    return {"version": VERSION, "generation": generation, "kind": kind, **fields}


def check_envelope(payload: dict[str, Any], generation: int, kinds: frozenset[str]) -> str:
    """Return the validated kind; the generation and exact field set must match."""
    kind = payload.get("kind")
    if (
        type(kind) is not str
        or kind not in kinds
        or set(payload) != {"version", "generation", "kind"} | FIELDS[kind]
        or payload["version"] != VERSION
        or type(payload["generation"]) is not int
        or payload["generation"] != generation
    ):
        raise WireError("OCR worker envelope identity mismatch")
    return kind


def encode_frame(payload: dict[str, Any], limit: int) -> bytes:
    validate_limit(limit)
    try:
        data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeError) as error:
        raise WireError("OCR worker payload is not bounded JSON") from error
    if not 0 < len(data) <= limit:
        raise WireError("OCR worker frame exceeds its bound")
    return struct.pack("!I", len(data)) + data


def write_frame(stream: BinaryIO, payload: dict[str, Any], limit: int) -> None:
    remaining = memoryview(encode_frame(payload, limit))
    while remaining:
        written = stream.write(remaining)
        if not written:
            raise WireError("OCR worker pipe closed")
        remaining = remaining[written:]
    stream.flush()


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    # ``read(n)`` on a buffered stream allocates ``n`` up front, and a frame header can
    # declare up to ``UINT32_MAX`` bytes: read in bounded chunks so that stays a clean failure.
    chunks: list[bytes] = []
    remaining = size
    while remaining:
        chunk = stream.read(min(remaining, _READ_CHUNK_BYTES))
        if not chunk:
            raise WireError("OCR worker stream ended inside a frame")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def read_frame_or_eof(stream: BinaryIO, limit: int) -> dict[str, Any] | None:
    """One frame, or ``None`` when the peer closed the stream between frames."""
    validate_limit(limit)
    first = stream.read(1)
    if not first:
        return None
    return _body(stream, limit, first + _read_exact(stream, 3))


def read_frame(stream: BinaryIO, limit: int) -> dict[str, Any]:
    validate_limit(limit)
    return _body(stream, limit, _read_exact(stream, 4))


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_: str) -> Any:
    raise ValueError("non-finite JSON constant")


def _depth(value: Any) -> int:
    deepest, stack = 0, [(value, 1)]
    while stack:
        item, level = stack.pop()
        if isinstance(item, dict):
            children: Any = item.values()
        elif isinstance(item, list):
            children = item
        else:
            continue
        deepest = max(deepest, level)
        if deepest > MAX_DEPTH:
            return deepest
        stack.extend((child, level + 1) for child in children)
    return deepest


def _body(stream: BinaryIO, limit: int, header: bytes) -> dict[str, Any]:
    size = struct.unpack("!I", header)[0]
    if not 0 < size <= limit:
        raise WireError("OCR worker frame exceeds its bound")
    data = _read_exact(stream, size)
    try:
        value = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise WireError("OCR worker frame is invalid JSON") from error
    if not isinstance(value, dict) or _depth(value) > MAX_DEPTH:
        raise WireError("OCR worker frame must be a shallow object")
    return value
