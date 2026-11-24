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

``secret_value_shaped`` is the third, unfolded check: the one plain-text credential shape
(Anthropic, OpenAI, Hugging Face and Google keys, a PEM private-key header) shared by the public
service contracts, the rented-host credential scan and the Gemini reply check, so no site keeps
its own.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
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
# The same two shapes once the whitespace of a split token is removed: a bearer token needs a digit
# there, so that ordinary words after "bearer" do not count as one.
_BEARER_SPLIT: Final = re.compile(r"bearer(?=[a-z0-9._\-]*\d)[a-z0-9._\-]{16,}")
_BEARER_LOOSE: Final = re.compile(r"bearer[a-z0-9._\-]{16,}")
_CONTROL_ESCAPE: Final = re.compile(r"\\[nrt]")
# Safety-bound shapes of a credential written out in plain (unfolded) text, the one definition the
# public-contract check, the rented-host check and the Gemini reply check share. Each prefix has
# the floor under which no former site lost a match it had: an Anthropic or OpenAI project key is
# refused from its prefix alone (the host check always did), an ``sk-`` key, a Hugging Face token
# and a Google key need 20 body characters (the Gemini reply check used 35, the other two 20), and
# a PEM private-key header is refused whatever its algorithm word. A site that must accept one
# family names the families it refuses (the rented host keeps the Hugging Face token the project
# itself places there, and an ``sk-`` plus 20 characters test would refuse about 1 in 10,700 random
# urlsafe service keys of the host kit, measured).
_SECRET_FAMILIES: Final = {
    "anthropic": re.compile(r"sk-ant-"),
    "openai_project": re.compile(r"sk-proj-"),
    "openai_key": re.compile(r"sk-[A-Za-z0-9]{20,}"),
    "huggingface": re.compile(r"hf_[A-Za-z0-9]{20,}"),
    "google": re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    "pem_private_key": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
}
SECRET_FAMILIES: Final = tuple(_SECRET_FAMILIES)


def _unescape(text: str) -> str:
    for _ in range(_DECODE_ROUNDS):
        decoded = _UNICODE_ESCAPE.sub(lambda hit: chr(int(hit.group(1), 16)), text)
        decoded = _BYTE_ESCAPE.sub(lambda hit: chr(int(hit.group(1), 16)), decoded)
        if decoded == text:
            break
        text = decoded
    # An escaped newline, return or tab is a gap, as the character it stands for.
    text = _CONTROL_ESCAPE.sub(" ", text)
    # What remains of an escape (``\/``, ``\\``, a lone backslash) is only a separator.
    return text.replace("\\", "")


def _folded_character(character: str) -> str:
    # Every dash (a non-breaking hyphen, a minus sign, ...) and a slash (``sk\/ant\/``) stands
    # for the hyphen of the key shape.
    if character in ("/", "\N{MINUS SIGN}") or unicodedata.category(character) == "Pd":
        return "-"
    return character


# Protocol-bound: what can sit inside a token without being seen. By category: format and control
# characters, combining marks (this includes every variation selector and U+034F), surrogates,
# private-use and unassigned code points. By name: the letters and symbols that render as blanks.
_GAP_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Mn", "Me", "Mc"})
_BLANK_FILLERS: Final = frozenset(
    chr(code) for code in (0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800)
)


def _is_gap(character: str, *, keep_space: bool) -> bool:
    if character.isspace():  # every Zs, Zl and Zp, and the whitespace controls
        return not keep_space
    return unicodedata.category(character) in _GAP_CATEGORIES or character in _BLANK_FILLERS


def fold(text: str, *, keep_space: bool) -> str:
    """``text`` with escapes decoded, decomposed (NFKD, so a combining mark never fuses with its
    letter), case-folded, dashes and slashes unified and every invisible or combining character
    removed; whitespace is removed too unless ``keep_space``."""

    folded = unicodedata.normalize(
        "NFKD", unicodedata.normalize("NFKD", _unescape(text)).casefold()
    )
    return "".join(
        _folded_character(character)
        for character in folded
        if not _is_gap(character, keep_space=keep_space)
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
    stripped = fold(text, keep_space=False)
    return _KEY_SPLIT.search(stripped) is not None or _BEARER_SPLIT.search(stripped) is not None


def secret_value_shaped(text: str, *, families: Iterable[str] = SECRET_FAMILIES) -> bool:
    """Whether ``text`` holds a credential of one of ``families`` in plain form (default: every
    family in ``SECRET_FAMILIES``: an Anthropic key prefix, an OpenAI project key prefix, an
    ``sk-`` key, a Hugging Face token, a Google key, a PEM private-key header).

    This is the unfolded check of text a host or contract already holds exactly; the folded
    ``credential_shaped`` is for model replies that may disguise a key. A family name outside
    ``SECRET_FAMILIES`` is a ``ValueError`` (a misspelt family would otherwise refuse nothing)."""

    chosen = tuple(families)
    unknown = [name for name in chosen if name not in _SECRET_FAMILIES]
    if unknown or not chosen:
        raise ValueError(f"credential families must be a non-empty subset of {SECRET_FAMILIES}")
    return any(_SECRET_FAMILIES[name].search(text) is not None for name in chosen)


def key_split_shaped(text: str) -> bool:
    """Whether ``text`` holds an Anthropic-key shape once its gaps are removed (a looser test than
    ``credential_shaped``: no length or digit floor, so it also fires on a short split key)."""

    return _KEY_TOKEN.search(fold(text, keep_space=False)) is not None


def bearer_split_shaped(text: str) -> bool:
    """The same for a bearer token (no digit floor)."""

    return _BEARER_LOOSE.search(fold(text, keep_space=False)) is not None


__all__ = [
    "SECRET_FAMILIES",
    "bearer_split_shaped",
    "contains_key",
    "credential_shaped",
    "fold",
    "key_split_shaped",
    "secret_value_shaped",
]
