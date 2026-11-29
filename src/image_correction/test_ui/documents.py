"""Lossless on-disk documents of the R3 test UI (R-267).

Every JSON the UI writes (flow records, labels, exports, the rewritten prompt text, stored
details) is ASCII-only JSON (``ensure_ascii``): a text that carries a lone surrogate (a model reply
or a service document may) is written as its ``\\udXXX`` escape and read back identical, so a
strict UTF-8 encoder can never fail a stage that passed, and no text is ever altered, replaced or
invented. Text the user TYPES (prompt, edit instruction, note) is refused instead when it holds a
lone surrogate: no service can be sent it.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

# Safety-bound: maximum size of a stored driver or run JSON document the UI reads back.
MAX_UI_DOCUMENT_BYTES: Final = 4_194_304


def read_document(path: Path, *, max_bytes: int = MAX_UI_DOCUMENT_BYTES) -> Any:
    try:
        with path.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
        if len(raw) <= max_bytes:
            return loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
    except (OSError, ValueError):
        pass
    return None


def encode_document(document: Mapping[str, Any]) -> bytes:
    """The document as ASCII JSON bytes (``allow_nan=False``; lone surrogates stay escaped)."""

    return json.dumps(document, ensure_ascii=True, allow_nan=False, indent=2).encode("ascii")


def has_lone_surrogate(text: str) -> bool:
    """Whether ``text`` cannot be encoded as UTF-8 (a code point in the surrogate range)."""

    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False
