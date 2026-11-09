"""A checked count reading binds to its noun by quote (T-LANG-MODEL-FIRST G2).

A reading binds to a requirement by span only, so the thing counted is bound by the planner's own
quote (an ENTITY text or a SAM target): each quote must occur in the requirement text after
Unicode normalization. No quote, a blank one or one not in the text is never attested. These
tests hold no word list: the languages below are fixtures of the claim, not rules of the code.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementStatus
from image_correction.count_observation import (
    CountBound,
    attested_total,
    change_of,
    observe_count,
    quotes_bound,
    target_read,
)
from image_correction.language_fields import CountReading
from image_correction.sam_count_route import sam_reading

TOTAL_TWO = CountReading("total", 2, None, "single", False)
REMOVED_ONE = CountReading("removed", 1, None, "single", False)

# (requirement text, the entity quote it holds, a quote of another noun)
ROWS = [
    ("2 cats", "cats", "dogs"),
    ("Hai con mèo", "mèo", "chó"),
    ("Zwei Katzen", "Katzen", "Hunde"),
    ("两只猫", "猫", "狗"),
    ("قطتان", "قطتان", "كلبان"),
    ("Две кошки", "кошки", "собаки"),
    (chr(0xFF12) + " CATS", "CATS", "dogs"),  # full-width digit and case: NFKC + casefold
    ("two   red\tcats", "red\tcats", "cats red"),  # whitespace folds
]


@pytest.mark.parametrize(("text", "quote", "other"), ROWS)
def test_a_quote_in_the_text_binds_and_another_noun_does_not(
    text: str, quote: str, other: str
) -> None:
    assert quotes_bound(text, (quote,))
    assert not quotes_bound(text, (other,))
    # Every quote must occur, so one foreign quote among several unbinds the count.
    assert not quotes_bound(text, (quote, other))
    assert attested_total(text, (quote,), fields=True, reading=replace(TOTAL_TWO, noun=quote)) == 2
    assert attested_total(text, (other,), fields=True, reading=TOTAL_TWO) is None
    assert change_of(text, (quote,), fields=True, reading=replace(REMOVED_ONE, noun=quote)) == -1
    assert change_of(text, (other,), fields=True, reading=REMOVED_ONE) is None
    assert target_read(text, quote, fields=True, reading=replace(TOTAL_TWO, noun=quote))
    assert not target_read(text, other, fields=True, reading=TOTAL_TWO)


@pytest.mark.parametrize("quotes", [(), ("",), ("  ",), ("cats", "")])
def test_no_quote_or_a_blank_quote_never_binds(quotes: tuple[str, ...]) -> None:
    assert not quotes_bound("2 cats", quotes)
    assert attested_total("2 cats", quotes, fields=True, reading=TOTAL_TWO) is None


@pytest.mark.parametrize(("text", "quote", "other"), ROWS)
def test_an_unbound_quote_leaves_the_observation_untyped(text: str, quote: str, other: str) -> None:
    kwargs = {"fields": True, "reading": replace(TOTAL_TWO, noun=quote)}
    assert observe_count(text, CountBound.EXACT, 2, 2, (quote,), **kwargs).typed
    missing_quote = {"fields": True, "reading": replace(TOTAL_TWO, noun=other)}
    assert not observe_count(text, CountBound.EXACT, 2, 2, (quote,), **missing_quote).typed
    # Execution labels are model-selected; their spelling is not an identity veto.
    assert observe_count(text, CountBound.EXACT, 2, 2, ("execution label",), **kwargs).typed


@pytest.mark.parametrize(("text", "quote", "other"), ROWS)
def test_a_sam_row_attests_only_for_the_quoted_entity(text: str, quote: str, other: str) -> None:
    bound, observation = sam_reading(
        text, quote, 2, fields=True, reading=replace(TOTAL_TWO, noun=quote)
    )
    assert bound is RequirementStatus.SATISFIED and observation is not None
    foreign, record = sam_reading(text, other, 2, fields=True, reading=TOTAL_TWO)
    assert foreign is RequirementStatus.UNVERIFIABLE
    assert record is None or not record.typed
    relative, _ = sam_reading(
        text, other, 2, relative=True, source=3, fields=True, reading=REMOVED_ONE
    )
    assert relative is RequirementStatus.UNVERIFIABLE


_PARTS = st.text(
    alphabet=st.sampled_from(list("abcdefgxyz") + list("猫狗鸟") + list("мнк") + list("قطك")),
    min_size=1,
    max_size=8,
)


@given(before=_PARTS, quote=_PARTS, after=_PARTS)
def test_a_quote_inside_the_text_always_binds(before: str, quote: str, after: str) -> None:
    assert quotes_bound(f"{before} {quote} {after}", (quote,))


@given(text=_PARTS, quote=st.text(alphabet=st.sampled_from(list("12345")), min_size=1, max_size=4))
def test_a_quote_with_no_shared_character_never_binds(text: str, quote: str) -> None:
    assert not quotes_bound(text, (quote,))
    assert attested_total(text, (quote,), fields=True, reading=TOTAL_TWO) is None
