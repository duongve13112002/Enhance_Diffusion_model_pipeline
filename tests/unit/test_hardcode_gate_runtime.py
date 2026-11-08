"""CPU-only regression evidence for neutral spelling and explicit configuration authority."""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import PlannerChainMember
from image_correction.count_source import ConceptBasis
from image_correction.sam_count_route import concept_copies_entity, fold_letters
from image_correction.test_ui.paid_surfaces import (
    PaidSurfaceUnreadableError,
    runtime_paid_providers,
)
from image_correction.unicode_folding import base_letter, fold_composed_letters
from tests.unit.test_test_ui_core import fake_runtime


def test_missing_tags_use_the_profile_language_set_without_an_english_default() -> None:
    basis = ConceptBasis(None, False, frozenset({"vi", "fr"}))
    assert basis.languages(()) == {"vi", "fr"}
    assert basis.languages(("de",)) == {"de"}
    assert ConceptBasis(None, True, frozenset({"vi"})).languages(()) == frozenset()
    with pytest.raises(ValueError, match="non-empty"):
        ConceptBasis(None, False, frozenset())


def test_the_configured_copy_distance_is_not_clamped_for_short_words() -> None:
    assert concept_copies_entity("a", "b", 1)
    assert concept_copies_entity("ab", "cd", 2)
    assert not concept_copies_entity("ab", "cd", 1)
    with pytest.raises(ValueError, match="non-negative"):
        concept_copies_entity("a", "b", -1)


@pytest.mark.parametrize("letter", ["đ", "ø", "ł", "ħ", "ƶ", "й", "ΐ"])
def test_named_bases_come_from_the_unicode_database(letter: str) -> None:
    name, separator, _ = unicodedata.name(letter).partition(" WITH ")
    if separator:
        try:
            expected = unicodedata.lookup(name)
        except KeyError:
            expected = letter
        assert base_letter(letter) == expected


@pytest.mark.parametrize("letter", ["œ", "æ", "ð", "þ", "ŋ", "\u0131"])
def test_unsupported_transliterations_stay_as_written(letter: str) -> None:
    assert fold_letters(letter) == letter


@given(st.text(max_size=60))
def test_composed_letter_folding_has_no_script_exceptions_and_is_canonical(text: str) -> None:
    result = fold_composed_letters(text)
    assert fold_composed_letters(result) == result
    assert fold_composed_letters(unicodedata.normalize("NFD", text)) == result


@pytest.mark.parametrize(
    ("member", "provider"),
    [("local_vlm", "local"), ("claude", "claude"), ("gemini", "gemini")],
)
def test_paid_chain_providers_follow_validated_entries(member: str, provider: str) -> None:
    entry = PlannerChainMember.model_validate(
        {"member": member, **({"attempts": 1} if member == "local_vlm" else {})}
    )
    runtime = fake_runtime()
    runtime.requirement_planner.chain = (entry,)
    assert runtime_paid_providers(runtime, cloud_requested=False) == (
        frozenset() if provider == "local" else {provider}
    )


def test_unknown_and_unvalidated_planner_members_are_never_assumed_claude() -> None:
    runtime = fake_runtime()
    runtime.requirement_planner.chain = (PlannerChainMember.model_construct(member="future"),)
    with pytest.raises(PaidSurfaceUnreadableError):
        runtime_paid_providers(runtime, cloud_requested=False)
    runtime.requirement_planner.chain = (object(),)
    with pytest.raises(PaidSurfaceUnreadableError):
        runtime_paid_providers(runtime, cloud_requested=False)
    with pytest.raises(ValueError):
        PlannerChainMember.model_validate({"member": "future"})


@pytest.mark.parametrize("section", ["gemini_vlm", "vlm_diagnostic", "requirement_planner"])
def test_absent_runtime_sections_do_not_silently_classify_as_free(section: str) -> None:
    runtime = fake_runtime()
    delattr(runtime, section)
    with pytest.raises(PaidSurfaceUnreadableError):
        runtime_paid_providers(runtime, cloud_requested=False)
