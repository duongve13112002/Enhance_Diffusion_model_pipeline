"""Route-A evidence of an invalid reply: a closed code and a bounded, redacted excerpt.

A leaf module (standard library and the schema vocabulary only). The excerpt is what a person needs
to see why a reply failed, without echoing the prompt or a credential: the system text, the sent
payload and the sent sentence are replaced before the byte cut (so a prompt echo cannot survive at
the cut edge), credential-shaped tokens are replaced, and the cut is made on a UTF-8 boundary at a
cap that is a profile value (``reply_excerpt_bytes``). The redaction is a best effort on text the
capture wrapper already verified to hold no form of the configured key; it is not a license to
store arbitrary replies.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Final

from image_correction.concept_selection_schema import REPLY_FAILURE_CODES, REPLY_UNCLASSIFIED
from image_correction.route_a_credential_shape import credential_shaped

# Protocol-bound marker that replaces a redacted span in an excerpt.
REDACTED: Final = "[redacted]"


def _spelled(word: str) -> str:
    """A pattern for ``word`` where each character may also be a ``\\uXXXX`` escape (of its lower-
    or upper-case form; the hex digits themselves match in either case)."""

    return "".join(
        rf"(?:{re.escape(char)}|\\u{ord(char.lower()):04x}|\\u{ord(char.upper()):04x})"
        for char in word
    )


# Protocol-bound shapes of a credential, matched case-insensitively (so also upper-case hex
# escapes): an Anthropic key and a bearer token, whose characters may be ``\uXXXX``- or
# ``\/``-escaped. A form these do not reach (a space-split or doubly escaped one) is caught by
# ``credential_shaped`` after the replacement.
_KEY_BODY: Final = r"(?:[a-z0-9_\-]|\\/|\\u[0-9a-f]{4})"
_GAP: Final = r"(?:\s|\\[nrt]|\\u0020)+"
_CREDENTIAL: Final = re.compile(
    rf"{_spelled('sk-ant-')}{_KEY_BODY}{{8,}}"
    rf"|{_spelled('bearer')}{_GAP}(?:[a-z0-9._\-]|\\u[0-9a-f]{{4}}){{16,}}",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ReplyExcerpt:
    """The excerpt (``None``: no text or a zero cap), whether it is shorter than the redacted
    reply, and how many spans were replaced."""

    text: str | None
    cut: bool
    redactions: int


def redact(text: str, forbidden: Iterable[str]) -> tuple[str, int]:
    """``text`` with every occurrence of a ``forbidden`` fragment (case-insensitive, also in its
    JSON-escaped forms) and every credential-shaped token replaced by ``REDACTED``, and the number
    of spans replaced.

    The spans are all found on ``text`` as given and merged before one replacement, so a short
    fragment can never match inside a marker. Only a whole fragment is recognised: a partial
    quotation is not. A credential shape that survives the replacement redacts the whole text.
    """

    # A model echoes text inside a JSON string, where quotes, newlines and (often) non-ASCII
    # characters are escaped: the escaped forms of a fragment are redacted as well.
    variants = {
        form
        for item in forbidden
        if item
        for form in (
            item,
            json.dumps(item, ensure_ascii=False)[1:-1],
            json.dumps(item, ensure_ascii=True)[1:-1],
        )
    }
    spans = [hit.span() for hit in _CREDENTIAL.finditer(text)]
    if variants:
        longest_first = sorted(variants, key=len, reverse=True)
        fragments = re.compile("|".join(re.escape(form) for form in longest_first), re.IGNORECASE)
        spans.extend(hit.span() for hit in fragments.finditer(text))
    merged: list[list[int]] = []
    for low, high in sorted(spans):
        if merged and low <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    pieces: list[str] = []
    cursor = 0
    for low, high in merged:
        pieces.append(text[cursor:low])
        pieces.append(REDACTED)
        cursor = high
    pieces.append(text[cursor:])
    result = "".join(pieces)
    if credential_shaped(result):
        return REDACTED, len(merged) + 1
    return result, len(merged)


def build_excerpt(text: str | None, cap_bytes: int, forbidden: Iterable[str]) -> ReplyExcerpt:
    """The redacted reply cut to at most ``cap_bytes`` UTF-8 bytes (never inside a character)."""

    if text is None or cap_bytes <= 0:
        return ReplyExcerpt(None, False, 0)
    redacted, count = redact(text, forbidden)
    data = redacted.encode("utf-8", errors="replace")
    if len(data) <= cap_bytes:
        return ReplyExcerpt(data.decode("utf-8"), False, count)
    return ReplyExcerpt(data[:cap_bytes].decode("utf-8", errors="ignore"), True, count)


def reply_failure_row(
    code: str | None, text: str | None, cap_bytes: int, forbidden: Iterable[str]
) -> dict[str, Any]:
    """The ``reply_failure`` block of a ``reply_invalid`` row; a code outside the closed set (or
    none) is recorded as ``response_unclassified`` rather than invented."""

    excerpt = build_excerpt(text, cap_bytes, forbidden)
    row: dict[str, Any] = {
        "code": code if code in REPLY_FAILURE_CODES else REPLY_UNCLASSIFIED,
        "excerpt": excerpt.text,
        "excerpt_bytes": 0,
        "excerpt_sha256": None,
        "cut": excerpt.cut,
        "redactions": excerpt.redactions,
    }
    if excerpt.text is not None:
        data = excerpt.text.encode("utf-8")
        row["excerpt_bytes"] = len(data)
        row["excerpt_sha256"] = hashlib.sha256(data).hexdigest()
    return row


__all__ = ["REDACTED", "ReplyExcerpt", "build_excerpt", "redact", "reply_failure_row"]
