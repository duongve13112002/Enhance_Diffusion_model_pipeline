"""R-261: exact NFC occurrence and raw offsets, including partial combining clusters."""

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.prompt_segments import nfc_occurrences


@pytest.mark.parametrize(
    ("text", "quote", "expected"),
    [
        ("a\u0315", "a", ((0, 1),)),
        ("a\u0315", "\u0315", ((1, 2),)),
        ("e\u0301\u0315", "\u00e9", ((0, 2),)),
        ("a\u0315\u0300", "\u00e0", ()),
        ("a\u0315\u0300", "\u00e0\u0315", ((0, 3),)),
        ("\u0315\u0300", "\u0300\u0315", ((0, 2),)),
        ("\u0344", "\u0308", ()),
        ("\uac01\u0315", "\uac01", ((0, 1),)),
        ("\u1100\u1161\u11a8\u0315", "\uac01", ((0, 3),)),
        ("a\u0315 a", "a", ((0, 1), (3, 4))),
    ],
)
def test_nfc_quotes_need_exact_contiguous_raw_evidence(text, quote, expected):
    assert nfc_occurrences(text, quote) == expected


unicode_text = st.lists(
    st.one_of(
        st.characters(blacklist_categories=("Cs",)),
        st.sampled_from("\u0315\u0300\u0301\u0308\u0344\u1100\u1161\u11a8"),
    ),
    max_size=24,
).map("".join)


@given(text=unicode_text, data=st.data())
def test_every_subquote_of_nfc_text_has_the_literal_raw_offsets(text, data):
    raw = unicodedata.normalize("NFC", text)
    start = data.draw(st.integers(min_value=0, max_value=len(raw)))
    end = data.draw(st.integers(min_value=start, max_value=len(raw)))
    quote = unicodedata.normalize("NFC", raw[start:end])
    expected = []
    if quote:
        at = raw.find(quote)
        while at >= 0:
            expected.append((at, at + len(quote)))
            at = raw.find(quote, at + 1)
    assert nfc_occurrences(raw, quote) == tuple(expected)


@given(text=unicode_text, quote=unicode_text)
def test_every_mapped_quote_round_trips_exact_nfc_and_occurs_in_the_normalized_prompt(text, quote):
    needle = unicodedata.normalize("NFC", quote)
    hits = nfc_occurrences(text, quote)
    if hits:
        assert needle and needle in unicodedata.normalize("NFC", text)
    for start, end in hits:
        assert 0 <= start < end <= len(text)
        assert unicodedata.normalize("NFC", text[start:end]) == needle
