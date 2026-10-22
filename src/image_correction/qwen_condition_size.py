"""Pinned Qwen condition geometry, immutable plans and measured observations."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

ConditionSizePolicy = Literal["runtime_default", "match_output", "match_condition"]
# Protocol-bound: pinned Diffusers scalar bounds/alignment and observation schema.
SCALAR_MIN = 256
SCALAR_MAX = 2048
GEOMETRY_MULTIPLE = 32
OBSERVATION_REVISION: Literal["qwen21-condition-observation-v1"] = "qwen21-condition-observation-v1"
# JSON readers use Python validation after decoding arrays. Relax only tuple
# containers, including nested sizes; scalar identities remain strict.
Size = Annotated[tuple[StrictInt, StrictInt], Field(strict=False)]


class QwenSizingError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def condition_dimensions(resolution: int, width: int, height: int) -> tuple[int, int]:
    ratio = width / height
    target_width = math.sqrt(resolution * resolution * ratio)
    target_height = target_width / ratio
    return (
        round(target_width / GEOMETRY_MULTIPLE) * GEOMETRY_MULTIPLE,
        round(target_height / GEOMETRY_MULTIPLE) * GEOMETRY_MULTIPLE,
    )


def condition_dimensions_for_area(area: int, width: int, height: int) -> tuple[int, int]:
    """Condition size of the SGLang Qwen-Image-2.1 encoding stage (v0.5.21).

    ``area`` is the requested output area; each side is the aspect-preserving square-root
    share of it rounded to the 32 multiple, never below one multiple. Mirrors
    ``QwenImage21EncodingStage.forward`` in ``qwen_image21.py`` line for line.
    """

    if min(area, width, height) <= 0:
        raise QwenSizingError("invalid_condition_geometry")
    return (
        max(
            GEOMETRY_MULTIPLE,
            round(math.sqrt(area * width / height) / GEOMETRY_MULTIPLE) * GEOMETRY_MULTIPLE,
        ),
        max(
            GEOMETRY_MULTIPLE,
            round(math.sqrt(area * height / width) / GEOMETRY_MULTIPLE) * GEOMETRY_MULTIPLE,
        ),
    )


def exact_condition_scalar(width: int, height: int) -> int:
    """Return nearest aligned exact scalar; rectangular aligned sizes may refuse."""
    if type(width) is not int or type(height) is not int or min(width, height) <= 0:
        raise QwenSizingError("invalid_condition_geometry")
    try:
        candidates = [
            r
            for r in range(SCALAR_MIN, SCALAR_MAX + 1, GEOMETRY_MULTIPLE)
            if condition_dimensions(r, width, height) == (width, height)
        ]
        ideal = math.sqrt(width * height)
    except (OverflowError, ZeroDivisionError) as error:
        raise QwenSizingError("invalid_condition_geometry") from error
    if not candidates:
        raise QwenSizingError("no_exact_condition_scalar")
    return min(candidates, key=lambda r: (abs(r - ideal), r))


class QwenSizingPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    condition_size_policy: ConditionSizePolicy
    configured_condition_resolution: StrictInt
    effective_condition_resolution: StrictInt
    source_size: Size
    condition_input_sizes: tuple[Size, ...] = Field(strict=False, min_length=1, max_length=10)
    expected_condition_sizes: tuple[Size, ...] = Field(strict=False, min_length=1, max_length=10)
    requested_output_size: Size

    @model_validator(mode="after")
    def consistent(self) -> Self:
        for r in (self.configured_condition_resolution, self.effective_condition_resolution):
            if not SCALAR_MIN <= r <= SCALAR_MAX or r % GEOMETRY_MULTIPLE:
                raise QwenSizingError("invalid_condition_resolution")
        if any(min(size) <= 0 for size in self.condition_input_sizes):
            raise QwenSizingError("invalid_condition_geometry")
        effective = (
            exact_condition_scalar(*self.source_size)
            if self.condition_size_policy == "match_output"
            else self.configured_condition_resolution
        )
        expected = tuple(condition_dimensions(effective, *s) for s in self.condition_input_sizes)
        output = (
            expected[0] if self.condition_size_policy == "match_condition" else self.source_size
        )
        if (
            self.source_size != self.condition_input_sizes[0]
            or self.effective_condition_resolution != effective
            or self.expected_condition_sizes != expected
            or self.requested_output_size != output
            or (self.condition_size_policy == "match_output" and expected[0] != self.source_size)
            or any(min(size) <= 0 for size in expected)
        ):
            raise QwenSizingError("sizing_plan_mismatch")
        return self

    @property
    def digest(self) -> str:
        return hashlib.sha256(
            json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


def build_sizing_plan(
    policy: ConditionSizePolicy,
    resolution: int,
    sizes: Sequence[tuple[int, int]],
    *,
    max_side: int | None,
    max_pixels: int | None,
    max_reference_pixels: int | None,
    diagnostic: bool = False,
) -> QwenSizingPlan:
    """Plan the condition sizes; a ``None`` bound is enforced by the caller's route, not here."""

    inputs = tuple(sizes)
    if not inputs or any(min(s) <= 0 for s in inputs):
        raise QwenSizingError("invalid_condition_geometry")
    effective = exact_condition_scalar(*inputs[0]) if policy == "match_output" else resolution
    expected = tuple(condition_dimensions(effective, *s) for s in inputs)
    plan = QwenSizingPlan(
        condition_size_policy=policy,
        configured_condition_resolution=resolution,
        effective_condition_resolution=effective,
        source_size=inputs[0],
        condition_input_sizes=inputs,
        expected_condition_sizes=expected,
        requested_output_size=expected[0] if policy == "match_condition" else inputs[0],
    )
    if policy == "match_condition" and not diagnostic:
        raise QwenSizingError("condition_output_size_mismatch")
    # Default preserves the existing request path. New policies enforce both raw
    # and post-scale bounds; no resource ceiling is raised to fit a request.
    if policy != "runtime_default":

        def too_large(size: tuple[int, int]) -> bool:
            return min(size) <= 0 or (
                (max_side is not None and max(size) > max_side)
                or (max_pixels is not None and size[0] * size[1] > max_pixels)
            )

        for index, (raw, scaled) in enumerate(zip(inputs, expected, strict=True)):
            if any(too_large(s) for s in (raw, scaled)):
                raise QwenSizingError(
                    "reference_geometry_exceeded" if index else "condition_geometry_exceeded"
                )
        if max_reference_pixels is not None and any(
            sum(w * h for w, h in group[1:]) > max_reference_pixels for group in (inputs, expected)
        ):
            raise QwenSizingError("reference_pixel_budget_exceeded")
        if too_large(plan.requested_output_size):
            raise QwenSizingError("condition_geometry_exceeded")
    return plan


class QwenGeometryObservation(BaseModel):
    """Measured sizes are mandatory and distinct from predicted sizes."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    observation_revision: Literal["qwen21-condition-observation-v1"]
    plan: QwenSizingPlan
    plan_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    condition_vlm_sizes: tuple[Size, ...] = Field(strict=False)
    condition_vae_sizes: tuple[Size, ...] = Field(strict=False)
    actual_output_size: Size
    size_mismatch_action: Literal["none"]

    @model_validator(mode="after")
    def observed(self) -> Self:
        if self.plan_digest != self.plan.digest:
            raise QwenSizingError("geometry_record_digest_mismatch")
        if not self.condition_vlm_sizes or not self.condition_vae_sizes:
            raise QwenSizingError("missing_geometry_observations")
        if (
            self.condition_vlm_sizes != self.plan.expected_condition_sizes
            or self.condition_vae_sizes != self.plan.expected_condition_sizes
            or self.actual_output_size != self.plan.requested_output_size
        ):
            raise QwenSizingError("observed_condition_mismatch")
        return self


class QwenGeometryTransport(BaseModel):
    """Optional managed response extension bound to the exact inputs and raw bytes."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    geometry: QwenGeometryObservation
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reference_sha256s: tuple[str, ...] = Field(strict=False, max_length=9)
    raw_candidate_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    capability_id: str
    provider_id: str
    model_id: str
    runtime_revision: str


@contextmanager
def observe_condition_geometry(
    pipeline: Any, plan: QwenSizingPlan
) -> Iterator[dict[str, tuple[tuple[int, int], ...]]]:
    """Observe pinned vision keywords and VAE positional inputs; restore on BaseException."""
    observed: dict[str, tuple[tuple[int, int], ...]] = {}
    saved: dict[str, Any] = {}
    owned: dict[str, bool] = {}
    try:
        for name, key, argument in (
            ("encode_prompt", "condition_vlm_sizes", "image"),
            ("prepare_latents", "condition_vae_sizes", "images"),
        ):
            original = getattr(pipeline, name)
            owned[name] = name in vars(pipeline)
            saved[name] = original

            def wrapper(
                *args: Any,
                _original: Any = original,
                _key: str = key,
                _argument: str = argument,
                **kwargs: Any,
            ) -> Any:
                values = kwargs.get(_argument, args[0] if args else None)
                if values is None:
                    raise QwenSizingError("missing_geometry_observations")
                sizes = tuple(
                    tuple(value.size)
                    if _argument == "image"
                    else (int(value.shape[-1]), int(value.shape[-2]))
                    for value in values
                )
                if sizes != plan.expected_condition_sizes:
                    raise QwenSizingError("observed_condition_mismatch")
                observed[_key] = sizes
                return _original(*args, **kwargs)

            setattr(pipeline, name, wrapper)
        yield observed
        if len(observed) != 2:
            raise QwenSizingError("missing_geometry_observations")
    finally:
        for name, original in saved.items():
            if owned[name]:
                setattr(pipeline, name, original)
            else:
                delattr(pipeline, name)
