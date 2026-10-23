"""Tie tests for the retained bounds and defaults that mirror a contract value (A4, decision 457).

``tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md`` classifies a source number as protocol-bound only while
it equals the wire or contract constant it follows; each test pins one such pair, so a change of
the constant fails here instead of leaving a silent clamp or a stale default.
"""

from __future__ import annotations

from typing import Annotated, Any

import pytest
from annotated_types import Le, MaxLen
from pydantic import StrictInt, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo

from image_correction.concept_pool_contracts import MAX_WIRE_POOL_CONCEPTS
from image_correction.config import (
    GenerationConceptSelectionSettings,
    SegmentationSettings,
    VisionSettings,
    VisionStageOverrides,
)
from image_correction.sam3_contracts import SAM_REQUEST_MAX_QUERIES, SamRequest
from image_correction.visual_verifier import (
    GenerationVerificationRequest,
    VisualVerificationRequest,
    VisualVerifierSettings,
)
from image_correction.vlm_prompts import PromptBudget
from image_correction.vlm_runtime import INT32_MAX, MAX_TOP_K

SOURCE_AND_CANDIDATE = 2  # the verifier sees the source and the candidate besides the references


def _field(model: type, name: str) -> FieldInfo:
    return model.model_fields[name]  # type: ignore[attr-defined, no-any-return]


def _upper(info: FieldInfo) -> int | float | None:
    bounds = [item.le for item in info.metadata if isinstance(item, Le)]
    assert len(bounds) <= 1
    return bounds[0] if bounds else None


def _max_length(info: FieldInfo) -> int:
    lengths = [item.max_length for item in info.metadata if isinstance(item, MaxLen)]
    assert len(lengths) == 1
    return lengths[0]


def _validate(info: FieldInfo, value: object) -> Any:
    return TypeAdapter(Annotated[StrictInt, *info.metadata]).validate_python(value)


def test_verifier_prompt_bytes_default_is_the_prompt_budget() -> None:
    default = _field(VisualVerifierSettings, "max_prompt_bytes").default
    assert default == PromptBudget().max_total_bytes


@pytest.mark.parametrize(
    "request_model", [VisualVerificationRequest, GenerationVerificationRequest]
)
def test_verifier_image_default_covers_the_request_references(request_model: type) -> None:
    references = _max_length(_field(request_model, "references"))
    default = _field(VisualVerifierSettings, "max_images").default
    assert default >= references + (1 if request_model is GenerationVerificationRequest else 0)
    if request_model is VisualVerificationRequest:
        assert default == SOURCE_AND_CANDIDATE + references


def test_concept_pool_candidate_limit_is_the_wire_pool_size() -> None:
    info = _field(GenerationConceptSelectionSettings, "max_pool_candidates")
    assert _upper(info) == MAX_WIRE_POOL_CONCEPTS == 256


def test_sam_queries_setting_follows_the_request_schema() -> None:
    info = _field(SegmentationSettings, "max_queries_per_request")
    assert _upper(info) == SAM_REQUEST_MAX_QUERIES == _max_length(_field(SamRequest, "queries"))
    assert _validate(info, SAM_REQUEST_MAX_QUERIES) == SAM_REQUEST_MAX_QUERIES
    assert _validate(info, 1) == 1
    for refused in (0, SAM_REQUEST_MAX_QUERIES + 1):
        with pytest.raises(ValidationError):
            _validate(info, refused)


@pytest.mark.parametrize("model", [VisionSettings, VisionStageOverrides])
def test_top_k_bound_is_the_int32_wire_width(model: type) -> None:
    info = _field(model, "sampling_top_k")
    assert MAX_TOP_K == INT32_MAX == 2**31 - 1
    assert _upper(info) == MAX_TOP_K
