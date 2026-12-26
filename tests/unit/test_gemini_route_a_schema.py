"""R3-VLMN-R3 A3: the route-A record schema names a Gemini provider only under record version 4.

Invariant under test: the provider decides the whole record shape (evidence class, route, window and
stage); ``gemini`` parses only under version 4, so a record of the earlier adapter-less build never
claims it; a Gemini record is never Qwen 2B evidence and never wears another provider's class; the
writers emit version 3 for ``claude`` and ``local`` (run 439 evidence is unchanged) and version 4
for ``gemini``; an unknown provider has no class, route or version mapping.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_selection_schema import (
    CURRENT_RECORD_VERSION,
    EVIDENCE_CLASS,
    EVIDENCE_CLASS_GEMINI,
    EVIDENCE_CLASS_LOCAL,
    GEMINI_CONCEPT_STAGE,
    PROVIDERS,
    RECORD_VERSION_3,
    RECORD_VERSION_4,
    ROUTE_GEMINI_CLOUD,
    ConceptSelectionRecord,
    StageFailureRecord,
    evidence_class_of,
    parse_record,
    record_version_of,
    route_of,
)
from image_correction.gemini_vlm_settings import GEMINI_VLM_STAGES
from tests.unit.gemini_vlm_fixtures import MODEL
from tests.unit.test_r3_e2e_preflight_gemini import gemini_block
from tests.unit.test_r3_e2e_preflight_route_a import good_block, local_block


def test_the_writers_emit_the_lowest_version_that_names_the_provider() -> None:
    assert record_version_of("gemini") == RECORD_VERSION_4 == "4"
    assert record_version_of("claude") == record_version_of("local") == CURRENT_RECORD_VERSION
    assert CURRENT_RECORD_VERSION == RECORD_VERSION_3
    assert good_block()["record_version"] == "3" and local_block()["record_version"] == "3"
    assert gemini_block()["record_version"] == "4"


def test_the_stage_name_is_the_gemini_stage_vocabulary() -> None:
    assert GEMINI_VLM_STAGES[0] == GEMINI_CONCEPT_STAGE


def test_a_version_4_gemini_record_parses_with_its_class_route_and_window() -> None:
    parsed = parse_record(gemini_block())

    assert isinstance(parsed, ConceptSelectionRecord)
    assert (parsed.provider_id, parsed.model_id) == ("gemini", MODEL)
    assert (parsed.evidence_class, parsed.route) == (EVIDENCE_CLASS_GEMINI, ROUTE_GEMINI_CLOUD)
    assert parsed.arm_role == GEMINI_CONCEPT_STAGE and parsed.vlm_stage is None


@pytest.mark.parametrize("version", ["1", "2", "3"])
def test_an_earlier_version_never_names_gemini(version: str) -> None:
    block = gemini_block()
    block["record_version"] = version

    with pytest.raises(ValidationError):
        parse_record(block)


@pytest.mark.parametrize(
    "edit",
    [
        lambda b: b.update(qwen_2b_evidence=True),
        lambda b: b.update(evidence_class=EVIDENCE_CLASS),
        lambda b: b.update(evidence_class=EVIDENCE_CLASS_LOCAL),
        lambda b: b.update(route="primary_cloud"),
        lambda b: b.update(route="local"),
        lambda b: b.update(arm_id=None),
        lambda b: b.update(window_decision=None),
        lambda b: b.update(arm_role=None),
        lambda b: b.update(arm_role="concept_select_primary"),
        lambda b: b.update(vlm_stage="planner"),
        lambda b: b.update(provider_id="gemini-api"),
        lambda b: b.update(provider_id="Gemini"),
        lambda b: b.update(provider_id="gemini "),
    ],
)
def test_a_gemini_record_of_another_shape_is_refused(edit: Any) -> None:
    block = copy.deepcopy(gemini_block())
    edit(block)

    with pytest.raises(ValidationError):
        parse_record(block)


@pytest.mark.parametrize(
    "edit",
    [
        lambda b: b.update(provider_id="gemini"),
        lambda b: b.update(evidence_class=EVIDENCE_CLASS_GEMINI),
        lambda b: b.update(route=ROUTE_GEMINI_CLOUD),
    ],
)
def test_a_claude_or_local_record_never_wears_the_gemini_identity(edit: Any) -> None:
    for block in (good_block(), local_block()):
        mutated = copy.deepcopy(block)
        edit(mutated)
        with pytest.raises(ValidationError):
            parse_record(mutated)


def test_a_gemini_failure_block_names_its_window_and_stage() -> None:
    failure = {
        "label": "experimental_gemini_route_a",
        "evidence_class": EVIDENCE_CLASS_GEMINI,
        "qwen_2b_evidence": False,
        "arm_role": GEMINI_CONCEPT_STAGE,
        "window_decision": "475",
        "stage_outcome": "stage_timeout",
    }

    assert isinstance(parse_record(failure), StageFailureRecord)
    for edit in (
        {"qwen_2b_evidence": True},
        {"arm_role": None},
        {"window_decision": None},
        {"arm_role": "concept_select_primary"},
        {"evidence_class": "experimental_other_route_a"},
    ):
        with pytest.raises(ValidationError):
            parse_record({**failure, **edit})


@pytest.mark.parametrize("provider", PROVIDERS)
def test_every_listed_provider_has_a_class_a_route_and_a_version(provider: str) -> None:
    assert evidence_class_of(provider).startswith("experimental_")
    assert route_of(provider)
    if provider == "openai":
        assert record_version_of(provider) == "5"
        assert evidence_class_of(provider) == "experimental_openai_route_a"
        assert route_of(provider) == "openai_cloud"
    else:
        assert record_version_of(provider) in {"3", "4"}


@given(st.text(max_size=30).filter(lambda text: text not in PROVIDERS))
def test_an_unknown_provider_spelling_has_no_class_and_no_route(provider: str) -> None:
    with pytest.raises(ValueError, match="unknown route-A provider"):
        evidence_class_of(provider)
    with pytest.raises(ValueError, match="unknown route-A provider"):
        route_of(provider)
