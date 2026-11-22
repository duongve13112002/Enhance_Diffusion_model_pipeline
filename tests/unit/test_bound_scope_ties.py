"""Tie tests for the retained bounds and defaults that mirror a contract value (A4, decision 457).

``tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md`` classifies a source number as protocol-bound only while
it equals the wire or contract constant it follows; each test pins one such pair, so a change of
the constant fails here instead of leaving a silent clamp or a stale default.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import pytest
import yaml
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
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
SOURCE_AND_CANDIDATE = 2  # the verifier sees the source and the candidate besides the references
MIN_VERIFICATION_PROFILES = 10  # coverage guard (57 tracked profiles carry the keys today)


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


def _tracked_verification_blocks(key: str) -> list[tuple[str, dict[str, Any]]]:
    """The top-level ``verification:`` block of every tracked profile that declares ``key``.

    ``VisualVerifierSettings.max_prompt_bytes`` and ``max_images`` are required profile values
    (no source default), so the tie to the prompt budget and the request wire is checked on the
    value each committed profile carries. A partial overlay under ``configs/overlays`` that does
    not declare the key inherits it from its base profile and cannot break the tie.
    """

    blocks: list[tuple[str, dict[str, Any]]] = []
    for path in tracked_configs(ROOT):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            continue
        block = document.get("verification")
        if isinstance(block, dict) and key in block:
            blocks.append((path.relative_to(ROOT).as_posix(), block))
    return blocks


def test_the_verifier_fields_have_no_source_default() -> None:
    for name in ("max_prompt_bytes", "max_images"):
        assert _field(VisualVerifierSettings, name).is_required(), name


def test_verifier_prompt_bytes_profile_value_is_the_prompt_budget() -> None:
    blocks = _tracked_verification_blocks("max_prompt_bytes")
    assert len(blocks) >= MIN_VERIFICATION_PROFILES
    for name, block in blocks:
        assert block["max_prompt_bytes"] == PromptBudget().max_total_bytes, name


@pytest.mark.parametrize(
    "request_model", [VisualVerificationRequest, GenerationVerificationRequest]
)
def test_verifier_image_profile_value_covers_the_request_references(request_model: type) -> None:
    references = _max_length(_field(request_model, "references"))
    blocks = _tracked_verification_blocks("max_images")
    assert len(blocks) >= MIN_VERIFICATION_PROFILES
    for name, block in blocks:
        value = block["max_images"]
        extra = 1 if request_model is GenerationVerificationRequest else 0
        assert value >= references + extra, name
        if request_model is VisualVerificationRequest:
            assert value == SOURCE_AND_CANDIDATE + references, name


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
