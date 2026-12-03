"""``ocr-v1`` wire contract: request parsing, response shapes and error codes.

One request carries one or more images as base64 data URIs; the answer carries, per image,
the lines a reader found in the caller's original pixels. Nothing here depends on a reader:
Surya, PaddleOCR-VL and the VLM reader all fill the same shapes, and ``service-info`` says
which optional parts (boxes, polygons, confidence) a configured reader can provide.
"""

from __future__ import annotations

import json
import math
from typing import Annotated, Any, Final, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from .json_depth import JsonDepthError, loads_bounded
from .ocr_identity import OCR_MODEL_ID_PATTERN

WIRE_VERSION: Final = "ocr-v1"
EVIDENCE_WIRE_VERSION: Final = "ocr-v2"
EVIDENCE_REQUEST_HEADER: Final = "X-Ocr-Evidence"
CLOUD_OCR_READERS: Final = frozenset({"gemini", "claude"})
OBSERVED_READERS: Final = CLOUD_OCR_READERS | {"vlm"}
READER_BUDGET_EXHAUSTED: Final = "reader_budget_exhausted"
# Protocol-bound: the request grammar is an object holding a string and a list of strings.
MAX_OCR_REQUEST_JSON_DEPTH: Final = 4
CoordinateFrame = Literal["stored_pixels", "oriented_pixels"]

# Protocol-bound: stable, payload-free error codes and the HTTP status each one maps to.
ERROR_STATUS: Final[dict[str, int]] = {
    "invalid_request": 400,
    "image_invalid": 400,
    "request_too_large": 413,
    "image_too_large": 413,
    "json_depth_exceeded": 422,
    "service_busy": 503,
    "gpu_lease_conflict": 503,
    "resource_unavailable": 503,
    "setup_refused": 503,
    "runtime_incompatible": 503,
    "device_unavailable": 503,
    "precision_unsupported": 503,
    "service_closed": 503,
    "cleanup_failed": 503,
    "request_timeout": 504,
    "reader_failed": 502,
    "reader_output_invalid": 502,
    READER_BUDGET_EXHAUSTED: 403,
    "worker_protocol_error": 502,
    "response_too_large": 502,
}


class OcrError(RuntimeError):
    """A fixed, payload-free failure code; never carries input, paths or upstream text."""

    def __init__(self, code: str) -> None:
        if code not in ERROR_STATUS:
            raise ValueError("unknown OCR error code")
        super().__init__(code)
        self.code = code


class _Wire(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class OcrRequest(_Wire):
    model: StrictStr = Field(min_length=1, max_length=256)
    images: list[StrictStr] = Field(min_length=1)


def unique_ocr_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_: str) -> Any:
    raise ValueError("non-finite JSON constant")


def parse_ocr_request(raw: bytes) -> OcrRequest:
    """Strict UTF-8, bounded depth, unique keys, no NaN, no unknown field."""
    try:
        text = raw.decode("utf-8")
        value = loads_bounded(
            text,
            max_depth=MAX_OCR_REQUEST_JSON_DEPTH,
            object_pairs_hook=unique_ocr_pairs,
            parse_constant=_reject_constant,
        )
        return OcrRequest.model_validate(value)
    except JsonDepthError:
        raise OcrError("json_depth_exceeded") from None
    except (UnicodeError, ValueError, RecursionError, ValidationError):
        raise OcrError("invalid_request") from None


Number = Annotated[StrictFloat | StrictInt, Field(allow_inf_nan=False)]


class OcrSize(_Wire):
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)


class OcrLine(_Wire):
    text: StrictStr
    plain_text: StrictStr
    confidence: StrictFloat | None
    box: tuple[Number, Number, Number, Number] | None
    polygon: tuple[tuple[Number, Number], ...] | None

    @field_validator("confidence")
    @classmethod
    def unit_confidence(cls, value: float | None) -> float | None:
        if value is not None and not (math.isfinite(value) and 0.0 <= value <= 1.0):
            raise ValueError("confidence must be a finite value in [0, 1]")
        return value

    @model_validator(mode="after")
    def valid_geometry(self) -> OcrLine:
        if self.box is not None:
            x1, y1, x2, y2 = self.box
            if not (x1 < x2 and y1 < y2):
                raise ValueError("box must have positive area")
        if self.polygon is not None and len(self.polygon) != 4:
            raise ValueError("polygon must hold exactly four vertices")
        return self


class OcrModelObservation(_Wire):
    status: Literal["matched", "missing", "malformed", "mismatch"]
    model: StrictStr | None = Field(pattern=OCR_MODEL_ID_PATTERN)
    source_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def check_status(self) -> OcrModelObservation:
        if (self.model is not None) != (self.status in {"matched", "mismatch"}):
            raise ValueError("OCR model observation status and model disagree")
        return self


class OcrImageResult(_Wire):
    index: StrictInt = Field(ge=0)
    image_size: OcrSize
    reader_input_size: OcrSize
    coordinate_frame: CoordinateFrame
    text: StrictStr
    plain_text: StrictStr
    lines: tuple[OcrLine, ...]
    # False when the reader stopped at a limit or dropped rows; true only for a clean stop.
    complete: StrictBool
    truncated: StrictBool
    malformed_rows: StrictInt = Field(ge=0)
    observation: OcrModelObservation | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def boxes_inside_image(self) -> OcrImageResult:
        for line in self.lines:
            if line.box is not None:
                x1, y1, x2, y2 = line.box
                if x1 < 0 or y1 < 0 or x2 > self.image_size.width or y2 > self.image_size.height:
                    raise ValueError("box must lie inside the image")
        return self


class OcrResponse(_Wire):
    schema_: Literal["ocr-v1", "ocr-v2"] = Field(alias="schema")
    model: StrictStr
    reader: StrictStr
    identity_sha256: StrictStr
    results: tuple[OcrImageResult, ...]

    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, populate_by_name=True, hide_input_in_errors=True
    )

    @model_validator(mode="after")
    def check_evidence_version(self) -> OcrResponse:
        evidence = self.schema_ == EVIDENCE_WIRE_VERSION
        if evidence and self.reader not in OBSERVED_READERS:
            raise ValueError("OCR model observations require a VLM reader")
        if any((item.observation is not None) != evidence for item in self.results):
            raise ValueError("OCR observations do not match the response version")
        return self


def response_bytes(response: OcrResponse) -> bytes:
    """Serialise once, with the key spelled ``schema`` and no NaN.

    ASCII escapes keep any lone surrogate a tokenizer could emit encodable.
    """
    body = response.model_dump(mode="json", by_alias=True)
    return json.dumps(body, allow_nan=False, separators=(",", ":")).encode("ascii")
