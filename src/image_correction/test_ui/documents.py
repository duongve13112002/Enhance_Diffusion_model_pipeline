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
from typing import Any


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
