# ruff: noqa: RUF001 (digits of other scripts are the fixtures under test)
"""The structural polarity reading shared by generation and correction (decisions 576, 577, 589).

Invariants under test (``polarity_authority``): no word of any language is read. What a
requirement earns comes from the planner item(s) overlapping its own source span: a checked
affirmative item with a listed identity earns non-removal authority; a denied, unlocated, absent
or ``off`` record earns nothing; a numeral character in any script refuses; an item that states
an ``image_index`` or says its noun phrase is not plain refuses; automatic reference authority
needs an item that spans the text and states ``plain_noun_phrase``. A caller-typed value is
never a checked item. Planner replies are labelled doubles (``tests/support``), never live
evidence. Languages: en, vi, zh, tr, ru and a mixed-script prompt.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.language_fields import AuthorityDecision, AuthorityScope
from image_correction.polarity_authority import (
    IMAGE_REFERENCE,
    NO_PLANNER_ITEM,
    NOT_PLAIN_NOUN_PHRASE,
    TYPED_BY_STRUCTURE,
    checked_item_ok,
    has_numeric_character,
    overlapping_items,
    planner_item_refusal,
    polarity_decisions,
    polarity_ok,
    user_span_refusal,
)
from image_correction.requirement_ledger import LanguageImageRecord, RequirementLedger
from tests.unit.test_generation_polarity_per_item import MIXED, _decided, _ledger
from tests.unit.test_generation_retrieval import PLANNER

NON_REMOVAL = AuthorityDecision(AuthorityScope.NON_REMOVAL, "affirmative")


def _with_items(ledger: RequirementLedger, **updates: Any) -> RequirementLedger:
    """``ledger`` whose every planner item carries ``updates`` (a labelled model statement)."""

    record = ledger.language_fields
    assert record is not None
    items = tuple(item.model_copy(update=updates) for item in record.items)
    return ledger.model_copy(update={"language_fields": record.model_copy(update={"items": items})})


def _entity(ledger: RequirementLedger) -> Any:
    return next(item for item in ledger.requirements if item.kind.value == "entity")


@pytest.mark.parametrize("text", ["2", "٣", "२", "Ⅷ", "²", "½", "２", "hat 3", "a๓"])
def test_a_numeric_character_of_any_script_is_found(text: str) -> None:
    assert has_numeric_character(text)


@pytest.mark.parametrize("text", ["", "red hat", "mũ đỏ", "红色帽子", "шляпа", "قبعة", "a-b c"])
def test_text_without_a_numeric_character_has_none(text: str) -> None:
    assert not has_numeric_character(text)


@given(st.text(alphabet=st.characters(categories=("Nd", "Nl", "No")), min_size=1, max_size=8))
def test_any_numeric_category_character_is_found_whatever_its_script(text: str) -> None:
    assert has_numeric_character(text)
    assert has_numeric_character("hat " + text)


def test_polarity_ok_needs_the_non_removal_scope() -> None:
    assert polarity_ok(NON_REMOVAL)
    assert not polarity_ok(None)
    assert not polarity_ok(AuthorityDecision(AuthorityScope.REMOVAL_ONLY, "removal"))
    assert not polarity_ok(AuthorityDecision(AuthorityScope.NONE, "unproven"))


def test_a_checked_item_is_not_a_caller_typed_value() -> None:
    typed = AuthorityDecision(AuthorityScope.NON_REMOVAL, TYPED_BY_STRUCTURE)
    assert polarity_ok(typed)
    assert not checked_item_ok(typed)
    assert checked_item_ok(NON_REMOVAL)
    assert not checked_item_ok(None)
    assert not checked_item_ok(AuthorityDecision(AuthorityScope.NONE, "unproven"))


@pytest.mark.parametrize(("language", "clause", "commas", "wanted", "denied", "bystander"), MIXED)
def test_each_requirement_earns_its_own_item_in_every_language(
    language: str, clause: str, commas: str, wanted: str, denied: str, bystander: str
) -> None:
    envelope, ledger = _ledger(
        clause,
        [("entity", wanted, None), ("entity", denied, "negative"), ("entity", bystander, None)],
    )
    decided = _decided(envelope, ledger)
    assert decided[wanted][0] and decided[bystander][0], language
    assert not decided[denied][0], language


def test_no_decision_without_the_checked_record() -> None:
    envelope, ledger = _ledger("A cat", [("entity", "A cat", None)])
    bare = ledger.model_copy(update={"language_fields": None, "planner_attempts": ()})
    decisions = polarity_decisions(bare, envelope, PLANNER)
    assert not any(polarity_ok(decision) for decision in decisions.values())


def test_an_unlisted_planner_identity_earns_nothing() -> None:
    envelope, ledger = _ledger("A cat", [("entity", "A cat", None)])
    stranger = ledger.planner_attempts[0].model_copy(update={"model_id": "someone-else"})
    other = ledger.model_copy(update={"planner_attempts": (stranger,)})
    decisions = polarity_decisions(other, envelope, PLANNER)
    assert not any(polarity_ok(decision) for decision in decisions.values())


def test_overlapping_items_follow_the_requirement_span() -> None:
    _, ledger = _ledger("A cat, a lamp", [("entity", "A cat", None), ("entity", "a lamp", None)])
    first, second = ledger.requirements
    assert [item.item for item in overlapping_items(ledger, first)] == [0]
    assert [item.item for item in overlapping_items(ledger, second)] == [1]
    assert overlapping_items(ledger.model_copy(update={"language_fields": None}), first) == []


def test_an_item_that_states_an_image_index_refuses_the_entity() -> None:
    _, ledger = _ledger("A cat", [("entity", "A cat", None)])
    record = ledger.language_fields
    assert record is not None
    item = record.items[0]
    pointed = _with_items(
        ledger,
        image_index=LanguageImageRecord(index=2, start=item.start or 0, end=item.end or 0),
    )
    assert planner_item_refusal(pointed, _entity(pointed)) == IMAGE_REFERENCE
    assert user_span_refusal(pointed, _entity(pointed)) == IMAGE_REFERENCE


def test_an_item_that_says_the_noun_phrase_is_not_plain_refuses_the_entity() -> None:
    _, ledger = _ledger("A cat", [("entity", "A cat", None)])
    not_plain = _with_items(ledger, plain_noun_phrase=False)
    assert planner_item_refusal(not_plain, _entity(not_plain)) == NOT_PLAIN_NOUN_PHRASE
    assert user_span_refusal(not_plain, _entity(not_plain)) == NOT_PLAIN_NOUN_PHRASE


def test_an_unstated_plain_noun_phrase_earns_no_automatic_reference_authority() -> None:
    _, ledger = _ledger("A cat", [("entity", "A cat", None)])
    assert planner_item_refusal(ledger, _entity(ledger)) is None
    assert user_span_refusal(ledger, _entity(ledger)) == NOT_PLAIN_NOUN_PHRASE


def test_a_plain_noun_phrase_item_earns_automatic_reference_authority() -> None:
    _, ledger = _ledger("A cat", [("entity", "A cat", None)])
    plain = _with_items(ledger, plain_noun_phrase=True)
    assert user_span_refusal(plain, _entity(plain)) is None


def test_no_overlapping_item_means_no_authority() -> None:
    _, ledger = _ledger("A cat", [("entity", "A cat", None)])
    bare = ledger.model_copy(update={"language_fields": None})
    assert user_span_refusal(bare, _entity(bare)) == NO_PLANNER_ITEM
    blind = _with_items(ledger, start=None, end=None)
    assert user_span_refusal(blind, _entity(blind)) == NO_PLANNER_ITEM


def test_one_plain_item_does_not_hide_a_neighbouring_image_pointer() -> None:
    _, ledger = _ledger("A cat", [("entity", "A cat", None)])
    record = ledger.language_fields
    assert record is not None
    first = record.items[0]
    pointer = first.model_copy(
        update={
            "plain_noun_phrase": None,
            "image_index": LanguageImageRecord(index=1, start=0, end=1),
        }
    )
    plain = first.model_copy(update={"plain_noun_phrase": True})
    mixed = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": (plain, pointer)})}
    )
    assert user_span_refusal(mixed, _entity(mixed)) == IMAGE_REFERENCE
