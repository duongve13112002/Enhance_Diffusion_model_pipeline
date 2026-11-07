"""D6 (decision 462): the placement guard serves any well-formed language tag.

A configured tag is compared in its case-folded form, with no fallback from ``pt-br`` to ``pt``
and no language table (decisions 576, 577): the tag syntax is the whole check, and the
attestation's ``prompt_language`` is the same tag type. Committed profiles keep ``["en"]``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import PlacementSemanticGuardSettings
from image_correction.reviewed_placement import (
    PlacementSourceAttestation,
    parse_source_attestation,
    placement_review_html,
    validate_source_attestation,
)
from tests.unit.reviewed_placement_fixtures import (
    TEST_GUARD,
    placement_fixture,
    valid_attestation,
)

ROOT = Path(__file__).resolve().parents[2]


def guard(**changes: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "supported_languages": ["en"],
        "veto_hypernyms": [{"term": "animal", "covers": ["dog", "cat"]}],
        "veto_synonyms": [["sofa", "couch"]],
    }
    raw.update(changes)
    return raw


@pytest.mark.parametrize("tags", [["en", "vi"], ["en", "xx"], ["pt", "pt-BR"], ["i-klingon"]])
def test_any_well_formed_tags_load_with_no_table_row(tags: list[str]) -> None:
    loaded = PlacementSemanticGuardSettings.model_validate(guard(supported_languages=tags))
    assert loaded.supported_languages == tuple(tag.lower() for tag in tags)


def test_a_regional_tag_is_its_own_entry_with_no_base_language_fallback() -> None:
    loaded = PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["pt-BR"]))
    assert loaded.supported_languages == ("pt-br",)
    assert "pt" not in loaded.supported_languages


def test_the_configured_tag_is_case_folded_and_a_folded_duplicate_is_refused() -> None:
    assert PlacementSemanticGuardSettings.model_validate(
        guard(supported_languages=["EN"])
    ).supported_languages == ("en",)
    with pytest.raises(ValidationError, match="unique"):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["en", "EN"]))


@pytest.mark.parametrize(
    "value", [[], [""], ["EN_us"], ["e"], ["en-"], "en", [None], [1], ["en", "en"], ["zz_Latn"]]
)
def test_an_invalid_language_list_is_refused(value: Any) -> None:
    with pytest.raises(ValidationError):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=value))


def test_the_language_list_is_required() -> None:
    raw = guard()
    del raw["supported_languages"]
    with pytest.raises(ValidationError, match="explicitly"):
        PlacementSemanticGuardSettings.model_validate(raw)


def test_no_language_data_file_is_read_for_the_guard() -> None:
    # The retired table is no longer a dependency: a profile loads whatever the data root holds.
    loaded = PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["zz-Latn"]))
    assert loaded.supported_languages == ("zz-latn",)


def _attested(proposal: Any, language: str) -> PlacementSourceAttestation:
    raw = valid_attestation(proposal)
    raw["prompt_language"] = language
    return parse_source_attestation(raw)


def test_the_attestation_language_is_the_same_tag_type() -> None:
    proposal = placement_fixture().proposal
    for good, folded in (("en", "en"), ("EN", "en"), ("pt-BR", "pt-br")):
        assert _attested(proposal, good).prompt_language == folded
    for bad in ("", "e", "en_us", "x" * 80):
        with pytest.raises(ValueError):
            _attested(proposal, bad)


def test_an_attestation_is_accepted_in_a_configured_language_whatever_its_case() -> None:
    proposal = placement_fixture().proposal
    validate_source_attestation(proposal, _attested(proposal, "EN"))


@pytest.mark.parametrize("language", ["fr", "en-US", "en-latn", "x-en"])
def test_an_attestation_in_an_unconfigured_language_is_refused_with_no_base_fallback(
    language: str,
) -> None:
    proposal = placement_fixture().proposal
    assert proposal.semantic_guard is not None
    assert proposal.semantic_guard.supported_languages == ("en",)
    with pytest.raises(ValueError, match="language is unsupported"):
        validate_source_attestation(proposal, _attested(proposal, language))


def test_the_review_page_prints_the_tags_and_the_veto_table_size() -> None:
    fixture = placement_fixture()
    page = placement_review_html(fixture.proposal, fixture.source_bytes).decode()
    assert "Supported languages: en." in page
    guard_settings = fixture.proposal.semantic_guard
    assert guard_settings is TEST_GUARD or guard_settings == TEST_GUARD
    assert (
        f"Veto table: {len(TEST_GUARD.veto_synonyms)} synonym groups, "
        f"{len(TEST_GUARD.veto_hypernyms)} hypernym relations."
    ) in page
