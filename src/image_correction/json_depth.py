"""Pre-parser JSON bounds shared by wire, storage and worker protocols.

Limits are protocol constants, not deployment defaults. Callers retain their byte,
identity and error boundaries. The scanner does not validate or rewrite JSON.
"""

from __future__ import annotations

import json
import re
from typing import Any, cast

MAX_STORED_JSON_DEPTH = 64
# Leave room for request metadata enclosed by durable evidence and authorizations.
MAX_REQUEST_JSON_DEPTH = 32
JSON_SCHEMA_ENVELOPE_DEPTH = 3
# Permit one extra schema level to retain the schema-specific refusal code.
JSON_SCHEMA_REFUSAL_MARGIN = 1

type JsonInput = str | bytes | bytearray | memoryview

# Skip complete strings and unterminated string tails in C, including escaped quotes.
# Alternatives consume disjoint characters, so scanning is linear in input length.
_TOKENS = re.compile(r'"[^"\\]*(?:\\[\s\S][^"\\]*)*(?:"|\\?\Z)|[\[\]{}]')


class JsonDepthError(ValueError):
    """A constant, payload-free protocol refusal before any recursive parser."""

    def __init__(self) -> None:
        super().__init__("JSON payload nesting is too deep")


class JsonEncodingError(ValueError):
    """Payload-free refusal when the parser's encoding cannot be scanned."""

    def __init__(self) -> None:
        super().__init__("JSON payload encoding is invalid")


def nesting_exceeds(text: str, maximum: int) -> bool:
    """Count the root container as one; invalid leading closers cannot buy depth."""
    if type(maximum) is not int or maximum < 0:
        raise ValueError("JSON depth limit must be a non-negative integer")
    if text.count("[") + text.count("{") <= maximum:
        return False
    depth = 0
    for match in _TOKENS.finditer(text):
        token = match[0]
        if token[0] in "[{":
            depth += 1
            if depth > maximum:
                return True
        elif token[0] in "]}":
            depth = max(0, depth - 1)
    return False


def require_json_depth(payload: JsonInput, *, max_depth: int, utf8_only: bool = False) -> None:
    """Scan the parser's characters, without changing its input object.

    CPython JSON bytes use detect_encoding and surrogatepass. Pydantic/jiter
    bytes use UTF-8; malformed encoding is refused without retaining the payload.
    """
    if isinstance(payload, str):
        text = payload
    else:
        data = bytes(payload)
        try:
            text = data.decode(
                "utf-8" if utf8_only else json.detect_encoding(data),
                "strict" if utf8_only else "surrogatepass",
            )
        except UnicodeError:
            raise JsonEncodingError() from None
        if utf8_only and "\x00" in text:
            # NUL is not JSON syntax; also reject UTF-16/32 ASCII byte spellings
            # which decode as UTF-8 with NULs but are not jiter's JSON characters.
            raise JsonEncodingError()
    if nesting_exceeds(text, max_depth):
        raise JsonDepthError()


def loads_bounded(payload: JsonInput, *, max_depth: int, **kwargs: Any) -> Any:
    """Guard and parse exactly one object using CPython's selected JSON options."""
    # Snapshot mutable buffers once; json.loads itself accepts only str/bytes/bytearray.
    data = payload if isinstance(payload, str | bytes) else bytes(payload)
    require_json_depth(data, max_depth=max_depth)
    return json.loads(data, **kwargs)


def validate_json_bounded[T](
    model: type[T], payload: JsonInput, *, max_depth: int, **kwargs: Any
) -> T:
    """Bound the real model's JSON parser without importing Pydantic in this leaf."""
    data = payload if isinstance(payload, str | bytes) else bytes(payload)
    require_json_depth(data, max_depth=max_depth, utf8_only=True)
    return cast(T, cast(Any, model).model_validate_json(data, **kwargs))


def decode_string_token(decoder: json.JSONDecoder, raw: str, index: int) -> tuple[Any, int]:
    """raw_decode is allowed only for a grammar-confirmed scalar string token."""
    if not 0 <= index < len(raw) or raw[index] != '"':
        raise ValueError("JSON token must start with a quote")
    return decoder.raw_decode(raw, index)
