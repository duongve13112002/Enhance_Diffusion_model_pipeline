"""Language tags by RFC 5646 syntax, with no registry of languages (R3-CONFIG-CLEANUP D6).

Decision 462: any well-formed tag is a valid configured language. Which tags a deployment
serves is its profile's choice; this module only decides whether a string is a tag. It checks
the ``Language-Tag`` production of RFC 5646 section 2.1 (``langtag``, ``privateuse`` and the
``irregular`` grandfathered tags; the ``regular`` ones match ``langtag``) and nothing of the
IANA subtag registry, so ``zz`` and ``pt-BR`` are equally well formed. A tag is compared in
its case-folded form (RFC 5646 section 2.1.1: tags are case-insensitive), so the one stored
form is lower case.
"""

from __future__ import annotations

import re
from typing import Annotated, Final

from pydantic import BeforeValidator

# Protocol-bound parser limit, not an RFC figure: a profile list entry or an attestation field
# longer than this is refused before the pattern runs.
MAX_LANGUAGE_TAG_CHARACTERS: Final = 64

_ALNUM = "[a-z0-9]"
_LANGUAGE = r"(?:[a-z]{2,3}(?:-[a-z]{3}){0,3}|[a-z]{4}|[a-z]{5,8})"
_SCRIPT = "[a-z]{4}"
_REGION = "(?:[a-z]{2}|[0-9]{3})"
_VARIANT = f"(?:{_ALNUM}{{5,8}}|[0-9]{_ALNUM}{{3}})"
_EXTENSION = f"[0-9a-wy-z](?:-{_ALNUM}{{2,8}})+"
_PRIVATE_USE = f"x(?:-{_ALNUM}{{1,8}})+"
_LANGTAG = (
    f"{_LANGUAGE}(?:-{_SCRIPT})?(?:-{_REGION})?(?:-{_VARIANT})*(?:-{_EXTENSION})*"
    f"(?:-{_PRIVATE_USE})?"
)
# RFC 5646 section 2.1 ``irregular``: grandfathered tags that do not match ``langtag``.
_IRREGULAR = (
    "en-gb-oed",
    "i-ami",
    "i-bnn",
    "i-default",
    "i-enochian",
    "i-hak",
    "i-klingon",
    "i-lux",
    "i-mingo",
    "i-navajo",
    "i-pwn",
    "i-tao",
    "i-tay",
    "i-tsu",
    "sgn-be-fr",
    "sgn-be-nl",
    "sgn-ch-de",
)
# Matched against the lower-cased, ASCII-only candidate, so no flag widens a class.
_LANGUAGE_TAG: Final = re.compile(
    "(?:" + "|".join((_LANGTAG, _PRIVATE_USE, *map(re.escape, _IRREGULAR))) + ")"
)


def normalize_language_tag(value: object) -> str:
    """Return the case-folded tag, or raise ``ValueError`` when ``value`` is not well formed."""

    if (
        type(value) is not str
        or not value.isascii()
        or not 1 <= len(value) <= MAX_LANGUAGE_TAG_CHARACTERS
    ):
        raise ValueError("a language tag must be an ASCII RFC 5646 tag")
    folded = value.lower()
    if _LANGUAGE_TAG.fullmatch(folded) is None:
        raise ValueError("a language tag must be well formed by RFC 5646 section 2.1")
    return folded


def require_canonical_language_tag(value: str) -> str:
    """Return ``value`` when it is a well-formed tag already in its case-folded form."""

    if normalize_language_tag(value) != value:
        raise ValueError("a language tag must be written in lower case")
    return value


# The configured and the attested form: any case in, the case-folded tag stored.
LanguageTag = Annotated[str, BeforeValidator(normalize_language_tag)]
