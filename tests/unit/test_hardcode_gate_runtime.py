"""CPU-only regression evidence for neutral spelling and explicit configuration authority."""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.count_source import ConceptBasis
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


@pytest.mark.parametrize("letter", ["đ", "ø", "ł", "ħ", "ƶ", "й", "ΐ"])
def test_named_bases_come_from_the_unicode_database(letter: str) -> None:
    name, separator, _ = unicodedata.name(letter).partition(" WITH ")
    if separator:
        try:
            expected = unicodedata.lookup(name)
        except KeyError:
            expected = letter
        assert base_letter(letter) == expected


@given(st.text(max_size=60))
def test_composed_letter_folding_has_no_script_exceptions_and_is_canonical(text: str) -> None:
    result = fold_composed_letters(text)
    assert fold_composed_letters(result) == result
    assert fold_composed_letters(unicodedata.normalize("NFD", text)) == result


@pytest.mark.parametrize("provider", ["local", "claude", "gemini"])
def test_paid_planner_provider_follows_the_validated_backend(provider: str) -> None:
    runtime = fake_runtime()
    runtime.requirement_planner.planner_provider_id = provider
    assert runtime_paid_providers(runtime, cloud_requested=False) == (
        frozenset() if provider == "local" else {provider}
    )


def test_unknown_and_unvalidated_planner_backends_are_never_assumed_claude() -> None:
    runtime = fake_runtime()
    for unknown in ("future", None, object()):
        runtime.requirement_planner.planner_provider_id = unknown
        with pytest.raises(PaidSurfaceUnreadableError):
            runtime_paid_providers(runtime, cloud_requested=False)


@pytest.mark.parametrize("section", ["gemini_vlm", "vlm_diagnostic", "requirement_planner"])
def test_absent_runtime_sections_do_not_silently_classify_as_free(section: str) -> None:
    runtime = fake_runtime()
    delattr(runtime, section)
    with pytest.raises(PaidSurfaceUnreadableError):
        runtime_paid_providers(runtime, cloud_requested=False)
