"""Credential shapes and key forms for route-A reply evidence (decision 446 follow-up).

A leaf (standard library only) shared by the reply-capture wrapper, the excerpt redaction and the
record schema. A reply is model output: it may spell a credential in a JSON-escaped,
Unicode-escaped, case-changed, zero-width-split or space-split form. Two checks cover that:

* ``contains_key`` tests the exact configured key in every such form (the capture drops the reply
  text when it holds one);
* ``credential_shaped`` tests the shape of an Anthropic key or a bearer token in the same forms
  (the excerpt redaction falls back to a wholly redacted excerpt while one remains, and the record
  schema refuses an excerpt that still holds one).

Both are best effort on text the provider already screened; neither is a license to store replies.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Final

# Protocol-bound: the rounds of escape decoding (a doubly escaped ``\\u0073`` still decodes).
_DECODE_ROUNDS: Final = 4
_UNICODE_ESCAPE: Final = re.compile(r"\\u([0-9a-fA-F]{4})")
_BYTE_ESCAPE: Final = re.compile(r"\\x([0-9a-fA-F]{2})")
# Protocol-bound shapes: an Anthropic key (>= 8 body characters as one token, >= 24 with a digit
# when its whitespace was removed) and a bearer token.
_KEY_TOKEN: Final = re.compile(r"sk-ant-[a-z0-9_\-]{8,}")
_KEY_SPLIT: Final = re.compile(r"sk-ant-(?=[a-z0-9_\-]*\d)[a-z0-9_\-]{24,}")
_BEARER: Final = re.compile(r"bearer\s+[a-z0-9._\-]{16,}")


def _unescape(text: str) -> str:
    for _ in range(_DECODE_ROUNDS):
        decoded = _UNICODE_ESCAPE.sub(lambda hit: chr(int(hit.group(1), 16)), text)
        decoded = _BYTE_ESCAPE.sub(lambda hit: chr(int(hit.group(1), 16)), decoded)
        if decoded == text:
            break
        text = decoded
    # What remains of an escape (``\/``, ``\\``, a lone backslash) is only a separator.
    return text.replace("\\", "")


def fold(text: str, *, keep_space: bool) -> str:
    """``text`` with escapes decoded, NFKC-normalised, case-folded and zero-width characters
    removed; whitespace is removed too unless ``keep_space``."""

    folded = unicodedata.normalize("NFKC", _unescape(text)).casefold()
    return "".join(
        character
        for character in folded
        if unicodedata.category(character) != "Cf" and (keep_space or not character.isspace())
    )


def contains_key(text: str, key: str) -> bool:
    """Whether ``text`` holds ``key`` in any form ``fold`` reduces to the same string (an empty key
    holds nothing)."""

    if not key:
        return False
    return key in text or fold(key, keep_space=False) in fold(text, keep_space=False)


def credential_shaped(text: str) -> bool:
    """Whether ``text`` still holds an Anthropic-key or bearer-token shape in any folded form."""

    spaced = fold(text, keep_space=True)
    if _KEY_TOKEN.search(spaced) or _BEARER.search(spaced):
        return True
    return _KEY_SPLIT.search(fold(text, keep_space=False)) is not None


__all__ = ["contains_key", "credential_shaped", "fold"]
