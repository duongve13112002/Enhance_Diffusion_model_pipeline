"""Validated wire contracts owned by the correction application."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PlainSerializer,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from image_correction.immutables import deep_freeze, deep_thaw

WIRE_SCHEMA_VERSION: Literal["0.5"] = "0.5"
_SAFE_RUN_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}

RegistryId = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
]
Sha256Digest = Annotated[
    str,
    StringConstraints(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"),
]
FrozenJsonMapping = Annotated[
    Mapping[str, JsonValue],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, JsonValue]),
]


class ContractModel(BaseModel):
    """Base contract that rejects undocumented wire fields."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
    )


class ImageSize(ContractModel):
    """Canonical, EXIF-normalized image dimensions in pixels."""

    width: StrictInt = Field(gt=0)
    height: StrictInt = Field(gt=0)


class CorrectionPolicy(ContractModel):
    """Trusted user/application permissions for one correction request."""

    allow_cloud: StrictBool = False
    allow_pose_change: StrictBool = False
    allow_layout_change: StrictBool = False
    allow_global_edit: StrictBool = False
    placement_approval: Literal["review_required", "approved_scope"] = "review_required"
    preservation_mode: Literal["semantic", "pixel_exact"] = "pixel_exact"
    require_same_size: StrictBool = True
    reference_asset_paste: Literal[False] = False
    generated_region_reinsert: Literal[False] = False
    max_edit_rounds: StrictInt = Field(default=1, ge=0, le=100)
    allow_partial_result: StrictBool = False
    max_reference_images: StrictInt = Field(default=8, ge=0, le=1_000)
    max_extra_vlm_calls: StrictInt = Field(default=1, ge=0, le=100)

    @field_validator("reference_asset_paste", "generated_region_reinsert", mode="before")
    @classmethod
    def require_exact_false(cls, value: object) -> object:
        if value is not False:
            raise ValueError("safety invariant must be the boolean false")
        return value


class GeneratedImageRegistryMetadata(ContractModel):
    """Registry-owned identity for the generated image used by a request."""

    source_image_id: RegistryId
    source_sha256: Sha256Digest
    source_size: ImageSize
    upstream_metadata: FrozenJsonMapping

    @field_validator("upstream_metadata")
    @classmethod
    def require_registry_metadata(cls, value: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
        if not value:
            raise ValueError("upstream_metadata must contain registry metadata")
        return value


class CorrectionRequest(ContractModel):
    """Wire-schema 0.5 correction request.

    Prompt strings are validated without trimming or normalization. The source
    image is addressed only by application-controlled registry metadata; this
    contract does not accept an image path or URL from model output.
    """

    schema_version: Literal["0.5"] = WIRE_SCHEMA_VERSION
    request_id: RegistryId
    original_prompt: str = Field(min_length=1, max_length=65_536, repr=False)
    enhanced_prompt: str | None = Field(
        default=None,
        min_length=1,
        max_length=65_536,
        repr=False,
    )
    source_image_id: RegistryId
    source_sha256: Sha256Digest
    source_size: ImageSize
    user_selections: FrozenJsonMapping = Field(repr=False)
    explicit_reference_ids: tuple[RegistryId, ...]
    policy: CorrectionPolicy
    provider_profile_id: RegistryId
    output_dir: str = Field(min_length=1, max_length=4_096)
    upstream_metadata: FrozenJsonMapping = Field(repr=False)

    @field_validator("original_prompt", "enhanced_prompt")
    @classmethod
    def reject_blank_prompts(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("prompt must contain at least one non-whitespace character")
        return value

    @field_validator("explicit_reference_ids")
    @classmethod
    def reject_duplicate_reference_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("explicit_reference_ids must be unique")
        return value

    @field_validator("upstream_metadata")
    @classmethod
    def require_upstream_metadata(cls, value: Mapping[str, JsonValue]) -> Mapping[str, JsonValue]:
        if not value:
            raise ValueError("upstream_metadata must contain generated-image registry data")
        return value

    @model_validator(mode="after")
    def enforce_reference_budget(self) -> CorrectionRequest:
        if len(self.explicit_reference_ids) > self.policy.max_reference_images:
            raise ValueError("explicit references exceed policy.max_reference_images")
        return self

    @field_validator("output_dir")
    @classmethod
    def require_project_run_directory(cls, value: str) -> str:
        normalized = value.replace("\\", "/")
        path = PurePosixPath(normalized)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("output_dir must remain below the project run directory")
        if len(path.parts) < 2 or path.parts[0] != "runs":
            raise ValueError("output_dir must name a run-specific directory below runs")
        for segment in path.parts[1:]:
            if not _SAFE_RUN_SEGMENT.fullmatch(segment):
                raise ValueError("output_dir contains an unsafe path segment")
            trimmed = segment.rstrip(". ")
            if trimmed != segment:
                raise ValueError("output_dir contains a platform-ambiguous path segment")
            if trimmed.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
                raise ValueError("output_dir contains a reserved path segment")
        return path.as_posix()

    @property
    def generated_image(self) -> GeneratedImageRegistryMetadata:
        """Return the mandatory generated-image registry metadata as a unit."""

        return GeneratedImageRegistryMetadata(
            source_image_id=self.source_image_id,
            source_sha256=self.source_sha256,
            source_size=self.source_size,
            upstream_metadata=self.upstream_metadata,
        )

    @property
    def enhanced_prompt_is_authoritative(self) -> Literal[False]:
        """Make the wire contract's authority boundary explicit to callers."""

        return False
