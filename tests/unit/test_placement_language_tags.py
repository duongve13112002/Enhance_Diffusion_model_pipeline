"""D6 (decision 462): the placement guard serves any well-formed language tag.

A configured tag is compared in its case-folded form, its keyword-gate row must be keyed by
that exact tag (no fallback from ``pt-br`` to ``pt``), and the attestation's ``prompt_language``
is the same tag type. Committed profiles keep ``["en"]``.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction import language_tables
from image_correction.config import PlacementSemanticGuardSettings
from image_correction.language_tables import (
    KEYWORD_GATE_RELATIVE_PATH,
    LanguageTablesError,
    activate_keyword_gate_tables,
    active_keyword_gate_tables,
    content_digest,
    load_keyword_gate_tables,
)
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


def with_rows(*extra: str) -> None:
    """Install the committed tables plus a row for each ``extra`` tag (a test-only table)."""

    real = active_keyword_gate_tables()
    activate_keyword_gate_tables(dataclasses.replace(real, languages=(*real.languages, *extra)))


@pytest.fixture(autouse=True)
def committed_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(language_tables, "_ROOT", ROOT)
    monkeypatch.setattr(language_tables, "_KEYWORD_GATE", None)


def test_two_languages_load_only_when_both_rows_exist() -> None:
    assert {"en", "vi"} <= set(active_keyword_gate_tables().languages)
    loaded = PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["en", "vi"]))
    assert loaded.supported_languages == ("en", "vi")
    with pytest.raises(ValidationError, match="have no keyword gate rows"):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["en", "xx"]))


def test_a_regional_tag_with_only_the_base_language_row_is_refused_without_fallback() -> None:
    with_rows("pt")
    assert PlacementSemanticGuardSettings.model_validate(
        guard(supported_languages=["pt"])
    ).supported_languages == ("pt",)
    with pytest.raises(ValidationError, match=r"\['pt-br'\] have no keyword gate rows"):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["pt-BR"]))


def test_a_regional_tag_loads_when_its_own_row_exists() -> None:
    with_rows("pt-br")
    loaded = PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["pt-BR"]))
    assert loaded.supported_languages == ("pt-br",)


def test_the_configured_tag_is_case_folded_and_a_folded_duplicate_is_refused() -> None:
    assert PlacementSemanticGuardSettings.model_validate(
        guard(supported_languages=["EN"])
    ).supported_languages == ("en",)
    with pytest.raises(ValidationError, match="unique"):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["en", "EN"]))


@pytest.mark.parametrize(
    "value", [[], [""], ["EN_us"], ["e"], ["en-"], "en", [None], [1], ["en", "en"], ["i-unknown"]]
)
def test_an_invalid_language_list_is_refused(value: Any) -> None:
    with pytest.raises(ValidationError):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=value))


def test_the_language_list_is_required() -> None:
    raw = guard()
    del raw["supported_languages"]
    with pytest.raises(ValidationError, match="explicitly"):
        PlacementSemanticGuardSettings.model_validate(raw)


def test_a_row_without_the_data_root_is_not_checked_but_the_syntax_still_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(language_tables, "_ROOT", None)
    assert PlacementSemanticGuardSettings.model_validate(
        guard(supported_languages=["zz-Latn"])
    ).supported_languages == ("zz-latn",)
    with pytest.raises(ValidationError):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=["zz_Latn"]))


@pytest.mark.parametrize("tag", ["zz", "pt-BR", "i-klingon"])
def test_the_row_check_runs_only_with_a_data_root_and_nothing_else_reads_a_row(
    monkeypatch: pytest.MonkeyPatch, tag: str
) -> None:
    """A2 review A finding 1, decided to stay: the same list is refused with a configured data
    root (no row of that exact tag) and loads without one. The guard's gate is membership in
    ``supported_languages``; no guard path reads a per-language row, so nothing turns off."""

    with pytest.raises(ValidationError, match="have no keyword gate rows"):
        PlacementSemanticGuardSettings.model_validate(guard(supported_languages=[tag]))
    monkeypatch.setattr(language_tables, "_ROOT", None)
    loaded = PlacementSemanticGuardSettings.model_validate(guard(supported_languages=[tag]))
    assert loaded.supported_languages == (tag.lower(),)


def hyphenated_data_root(tmp_path: Path, key: str) -> Path:
    """A project root whose keyword-gate file also holds rows for ``key`` (digest recomputed)."""

    data = json.loads((ROOT / KEYWORD_GATE_RELATIVE_PATH).read_text(encoding="utf-8"))
    for row in data["index_concepts"].values():
        row[key] = row["en"]
    data["subject_prepositions"][key] = copy.deepcopy(data["subject_prepositions"]["en"])
    data["digest"] = content_digest(data)
    target = tmp_path / KEYWORD_GATE_RELATIVE_PATH
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(data), encoding="utf-8")
    shutil.copy(ROOT / "configs/languages/numerals.json", target.parent / "numerals.json")
    return tmp_path


def test_the_data_file_may_key_rows_by_a_regional_tag(tmp_path: Path) -> None:
    root = hyphenated_data_root(tmp_path, "pt-br")
    assert "pt-br" in load_keyword_gate_tables(root).languages


def test_the_data_file_refuses_a_key_that_is_not_a_canonical_tag(tmp_path: Path) -> None:
    for key in ("pt-BR", "pt_br"):
        root = hyphenated_data_root(tmp_path / key, key)
        with pytest.raises(LanguageTablesError, match="invalid"):
            load_keyword_gate_tables(root)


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
