"""RFC 5646 language tags (R3-CONFIG-CLEANUP D6, decision 462): syntax only, no registry.

The reference below is a deliberately different construction (a subtag state machine over the
RFC 5646 section 2.1 productions) from the production pattern, so a Hypothesis disagreement is a
real defect in one of them.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from image_correction.language_tag import (
    MAX_LANGUAGE_TAG_CHARACTERS,
    LanguageTag,
    normalize_language_tag,
    require_canonical_language_tag,
)

IRREGULAR = {
    "en-gb-oed", "i-ami", "i-bnn", "i-default", "i-enochian", "i-hak", "i-klingon", "i-lux",
    "i-mingo", "i-navajo", "i-pwn", "i-tao", "i-tay", "i-tsu", "sgn-be-fr", "sgn-be-nl",
    "sgn-ch-de",
}  # fmt: skip


def _private_use(parts: list[str]) -> bool:
    return (
        len(parts) >= 2
        and parts[0] == "x"
        and all(1 <= len(part) <= 8 and part.isalnum() for part in parts[1:])
    )


def reference_is_well_formed(tag: str) -> bool:
    low = tag.lower()
    if not tag.isascii() or low in IRREGULAR:
        return low in IRREGULAR and tag.isascii()
    parts = low.split("-")
    if any(not part or not part.isalnum() for part in parts):
        return False
    if parts[0] == "x":
        return _private_use(parts)
    head = parts[0]
    if not head.isalpha() or not 2 <= len(head) <= 8:
        return False
    index = 1
    if len(head) <= 3:
        extlangs = 0
        while (
            index < len(parts)
            and extlangs < 3
            and len(parts[index]) == 3
            and parts[index].isalpha()
        ):
            index += 1
            extlangs += 1
    if index < len(parts) and len(parts[index]) == 4 and parts[index].isalpha():
        index += 1
    if index < len(parts) and (
        (len(parts[index]) == 2 and parts[index].isalpha())
        or (len(parts[index]) == 3 and parts[index].isdigit())
    ):
        index += 1
    while index < len(parts) and (
        5 <= len(parts[index]) <= 8 or (len(parts[index]) == 4 and parts[index][0].isdigit())
    ):
        index += 1
    while index < len(parts) and len(parts[index]) == 1 and parts[index] != "x":
        index += 1
        start = index
        while index < len(parts) and 2 <= len(parts[index]) <= 8:
            index += 1
        if index == start:
            return False
    if index < len(parts) and parts[index] == "x":
        return _private_use(parts[index:])
    return index == len(parts)


class Holder(BaseModel):
    tag: LanguageTag


@pytest.mark.parametrize(
    "tag",
    [
        "en", "vi", "zz", "pt-BR", "pt-br", "zh-Hant-TW", "zh-yue-HK", "sl-rozaj-biske",
        "de-CH-1901", "es-419", "en-a-bbb-x-a-ccc", "x-private", "i-klingon", "sgn-BE-FR",
        "en-GB-oed", "art-lojban", "zh-min-nan", "ab", "abc", "abcd", "abcdefgh", "en-u-ca-gregory",
    ],
)  # fmt: skip
def test_a_well_formed_tag_is_accepted_and_case_folded(tag: str) -> None:
    assert normalize_language_tag(tag) == tag.lower()
    assert Holder(tag=tag).tag == tag.lower()


@pytest.mark.parametrize(
    "tag",
    [
        "", "e", "en_us", "EN_us", "english-language-tag", "en-", "-en", "en--us", "en us",
        " en", "en ", "en\n", "x", "x-", "en-a", "en-x", "i-unknown", "abcdefghi", "en-1",
        "en-US-US", "en-Latn-Latn", "tiếng", "én", chr(0xFF45) + chr(0xFF4E),
        "en-" + chr(0x17F), "en\x00",
        # Kelvin sign: str.lower() folds it to ASCII k, so only the isascii() check refuses it.
        chr(0x212A) + "a", "en-" + chr(0x212A) + "aa", chr(0x212A) + "o",
        # Dotted capital I folds to "i" plus a combining dot, outside the grammar either way.
        chr(0x130) + "d",
        "a" * (MAX_LANGUAGE_TAG_CHARACTERS + 1), "en-abcd-abcd", "de-1901-1901-x",
    ],
)  # fmt: skip
def test_a_malformed_tag_is_refused(tag: str) -> None:
    with pytest.raises(ValueError, match="language tag"):
        normalize_language_tag(tag)
    with pytest.raises(ValidationError):
        Holder(tag=tag)


@pytest.mark.parametrize("value", [None, 1, 1.5, True, b"en", ["en"], ("en",)])
def test_a_non_string_is_refused(value: object) -> None:
    with pytest.raises(ValueError, match="language tag"):
        normalize_language_tag(value)


def test_the_longest_accepted_tag_is_the_parser_limit() -> None:
    tag = "x-" + "-".join(["abcdefgh"] * 6)
    assert len(tag) <= MAX_LANGUAGE_TAG_CHARACTERS
    assert normalize_language_tag(tag) == tag
    assert len("x-" + "-".join(["abcdefgh"] * 8)) > MAX_LANGUAGE_TAG_CHARACTERS
    with pytest.raises(ValueError):
        normalize_language_tag("x-" + "-".join(["abcdefgh"] * 8))


def test_the_canonical_form_check_refuses_upper_case_data_keys() -> None:
    assert require_canonical_language_tag("pt-br") == "pt-br"
    with pytest.raises(ValueError, match="lower case"):
        require_canonical_language_tag("pt-BR")


_SUBTAGS = st.one_of(
    st.sampled_from(
        ["en", "pt", "zh", "yue", "Hant", "BR", "419", "rozaj", "1901", "a", "u", "x", "gb", "oed"]
    ),
    st.text(alphabet="abxzAZ0159", min_size=1, max_size=9),
)
_TAGS = st.one_of(
    st.lists(_SUBTAGS, min_size=1, max_size=7).map("-".join),
    st.text(alphabet="abixz09-_ AZé", max_size=14),
    st.sampled_from(sorted(IRREGULAR)).map(lambda tag: tag.upper() if len(tag) % 2 else tag),
)


@settings(max_examples=600, deadline=None)
@given(tag=_TAGS)
def test_the_validator_agrees_with_the_independent_reference_over_generated_strings(
    tag: str,
) -> None:
    expected = reference_is_well_formed(tag) and len(tag) <= MAX_LANGUAGE_TAG_CHARACTERS
    try:
        folded: str | None = normalize_language_tag(tag)
    except ValueError:
        folded = None
    assert (folded is not None) == expected
    if folded is not None:
        assert folded == tag.lower()
        assert normalize_language_tag(folded) == folded
