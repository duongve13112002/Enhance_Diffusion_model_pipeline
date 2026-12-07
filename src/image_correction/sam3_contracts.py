"""Strict, path-free contracts for the SAM 3 segmentation service."""

from __future__ import annotations

import base64
import binascii
import math
import re
from dataclasses import dataclass
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
# Protocol-bound contract versions. ``0.2`` (R3-COUNT-ROUTES, design section 2) is opted into
# by the request; its response reports the postprocessing thresholds it applied, which the
# ``sam`` count route binds. A ``0.1`` request keeps the ``0.1`` response byte for byte.
SamContractVersion = Literal["0.1", "0.2"]
SAM_THRESHOLDS_VERSION: Literal["0.2"] = "0.2"
_SHA256 = re.compile(r"[0-9a-f]{64}")
# Protocol-bound: queries one SAM request can carry (versioned request schema). The service
# setting ``segmentation.max_queries_per_request`` follows this bound, never the reverse.
SAM_REQUEST_MAX_QUERIES = 64
SAM_QUERY_MAX_CANDIDATES = 128
SAM_QUERY_MAX_TEXT_CHARACTERS = 512
MAX_MASK_BYTES = 32 * 1024 * 1024


class SamContractModel(BaseModel):
    """Immutable service model that rejects unknown or coerced fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class NormalizedBox(SamContractModel):
    """Canonical XYXY box normalized to the unchanged source canvas."""

    x0: StrictFloat = Field(ge=0, le=1)
    y0: StrictFloat = Field(ge=0, le=1)
    x1: StrictFloat = Field(ge=0, le=1)
    y1: StrictFloat = Field(ge=0, le=1)

    @model_validator(mode="after")
    def non_empty(self) -> NormalizedBox:
        if not self.x0 < self.x1 or not self.y0 < self.y1:
            raise ValueError("normalized box must have positive area")
        return self


class PixelBox(SamContractModel):
    """Half-open XYXY source-pixel box."""

    x0: StrictInt = Field(ge=0)
    y0: StrictInt = Field(ge=0)
    x1: StrictInt = Field(ge=1)
    y1: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def non_empty(self) -> PixelBox:
        if not self.x0 < self.x1 or not self.y0 < self.y1:
            raise ValueError("pixel box must have positive area")
        return self


class SamQuery(SamContractModel):
    """One text, geometry, or combined grounding request."""

    query_id: str
    text: str | None = Field(default=None, max_length=SAM_QUERY_MAX_TEXT_CHARACTERS)
    boxes: tuple[NormalizedBox, ...] = Field(default=(), max_length=32)
    box_labels: tuple[Literal[0, 1], ...] = Field(default=(), max_length=32)
    selection: Literal["one", "all"] = "all"
    # Protocol-bound (R3-CEILING-SWEEP Q2): the versioned SAM request schema; the count route
    # asks for ``max_count + 1`` candidates, so ``SAM_COUNT_MAX`` follows this bound.
    max_candidates: StrictInt = Field(ge=1, le=SAM_QUERY_MAX_CANDIDATES)

    @field_validator("query_id")
    @classmethod
    def identifier_is_bounded(cls, value: str) -> str:
        if not _IDENTIFIER.fullmatch(value):
            raise ValueError("query identifier is invalid")
        return value

    @model_validator(mode="after")
    def prompt_is_complete(self) -> SamQuery:
        if self.text is None and not self.boxes:
            raise ValueError("query requires text, boxes, or both")
        if self.text is not None and not self.text:
            raise ValueError("query text must not be empty")
        if bool(self.boxes) != bool(self.box_labels):
            raise ValueError("boxes and labels must be supplied together")
        if len(self.boxes) != len(self.box_labels):
            raise ValueError("every box requires one label")
        return self


class SamRequest(SamContractModel):
    """Versioned request metadata; image bytes travel separately."""

    schema_version: SamContractVersion = "0.1"
    request_id: str
    image_id: str
    image_sha256: str
    image_width: StrictInt = Field(ge=1)
    image_height: StrictInt = Field(ge=1)
    queries: tuple[SamQuery, ...] = Field(min_length=1, max_length=SAM_REQUEST_MAX_QUERIES)
    # No source default: the caller states the deadline of this request (the service enforces it).
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)

    @field_validator("request_id", "image_id")
    @classmethod
    def identifiers_are_bounded(cls, value: str) -> str:
        if not _IDENTIFIER.fullmatch(value):
            raise ValueError("request identifier is invalid")
        return value

    @field_validator("image_sha256")
    @classmethod
    def digest_is_lower_hex(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("image digest is invalid")
        return value

    @model_validator(mode="after")
    def query_ids_are_unique(self) -> SamRequest:
        identifiers = [query.query_id for query in self.queries]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("query identifiers must be unique")
        return self


class SamCandidate(SamContractModel):
    """One original-canvas binary instance mask and its provenance."""

    candidate_id: str
    query_id: str
    score: StrictFloat = Field(ge=0, le=1)
    box: PixelBox
    area_pixels: StrictInt = Field(ge=1)
    mask_png_base64: str
    mask_sha256: str

    @field_validator("candidate_id", "query_id")
    @classmethod
    def identifiers_are_bounded(cls, value: str) -> str:
        if not _IDENTIFIER.fullmatch(value):
            raise ValueError("candidate identifier is invalid")
        return value

    @field_validator("score")
    @classmethod
    def score_is_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("candidate score must be finite")
        return value

    @field_validator("mask_sha256")
    @classmethod
    def digest_is_lower_hex(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("mask digest is invalid")
        return value

    @field_validator("mask_png_base64")
    @classmethod
    def mask_payload_is_bounded_base64(cls, value: str) -> str:
        if len(value) > (MAX_MASK_BYTES * 4 // 3) + 8:
            raise ValueError("mask payload exceeds the service bound")
        try:
            decoded = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error) as error:
            raise ValueError("mask payload is not valid base64") from error
        if not decoded or len(decoded) > MAX_MASK_BYTES:
            raise ValueError("mask payload exceeds the service bound")
        return value


class SamQueryResult(SamContractModel):
    """Deterministically ordered candidates or an explicit review/no-detection state."""

    query_id: str
    status: Literal["detected", "not_detected", "review_required", "resource_limited"]
    candidates: tuple[SamCandidate, ...] = Field(default=(), max_length=SAM_QUERY_MAX_CANDIDATES)

    @model_validator(mode="after")
    def status_matches_candidates(self) -> SamQueryResult:
        if self.status in {"not_detected", "resource_limited"} and self.candidates:
            raise ValueError("empty-result status cannot contain candidates")
        if self.status not in {"not_detected", "resource_limited"} and not self.candidates:
            raise ValueError("candidate-bearing state cannot be empty")
        if any(candidate.query_id != self.query_id for candidate in self.candidates):
            raise ValueError("candidate is bound to a different query")
        return self


class SamProvenance(SamContractModel):
    """Pinned backend identity returned by managed and external deployments."""

    backend: Literal["transformers_sam3"] = "transformers_sam3"
    model_repository: Literal["facebook/sam3"] = "facebook/sam3"
    model_revision: Literal["3c879f39826c281e95690f02c7821c4de09afae7"]
    transformers_version: Literal["5.17.0"]
    device: Literal["cpu", "cuda"]
    dtype: Literal["float32", "float16", "bfloat16"]
    tf32: dict[str, StrictBool]

    @model_validator(mode="after")
    def validate_precision_flags(self) -> SamProvenance:
        from .resources import validate_tf32_evidence

        validate_tf32_evidence(self.tf32)
        return self


class SamThresholds(SamContractModel):
    """The postprocessing thresholds a deployment applied (contract ``0.2``).

    Server-reported: the client cannot see an external server's configuration, so the
    ``sam`` count route compares these with its qualified identity (design section 2).
    """

    instance_threshold: StrictFloat = Field(ge=0, le=1, allow_inf_nan=False)
    mask_threshold: StrictFloat = Field(ge=0, le=1, allow_inf_nan=False)


class SamResponse(SamContractModel):
    """Complete segmentation result with no caller-controlled path fields."""

    schema_version: SamContractVersion = "0.1"
    request_id: str
    image_id: str
    results: tuple[SamQueryResult, ...]
    provenance: SamProvenance
    # Contract 0.2 only; left out of a 0.1 response, so its dump and digest are unchanged.
    thresholds: SamThresholds | None = Field(default=None, exclude_if=lambda value: value is None)
    # Observations are response metadata, not fabricated configured provenance.
    tf32_environment: dict[str, Literal["0", "1"] | None] | None = None
    precision_owner: dict[str, object] | None = None

    @model_validator(mode="after")
    def validate_environment(self) -> SamResponse:
        from .resources import validate_precision_owner, validate_tf32_environment

        if (self.thresholds is not None) != (self.schema_version == SAM_THRESHOLDS_VERSION):
            raise ValueError("SAM response thresholds belong to contract 0.2 exactly")

        if self.tf32_environment is not None:
            try:
                validate_tf32_environment(
                    self.provenance.tf32["requested_allow_tf32"], self.tf32_environment
                )
            except (RuntimeError, ValueError) as error:
                raise ValueError("SAM TF32 environment evidence is inconsistent") from error
        if self.precision_owner is not None:
            validate_precision_owner(
                self.precision_owner, self.provenance.tf32["requested_allow_tf32"]
            )
        elif self.tf32_environment is not None:
            raise ValueError("Managed SAM evidence requires verified process ownership")
        return self


@dataclass(frozen=True, slots=True)
class SamWorkItem:
    """Validated metadata plus bounded image bytes inside a trusted service process."""

    request: SamRequest
    image_bytes: bytes
    deadline_monotonic: float | None = None
