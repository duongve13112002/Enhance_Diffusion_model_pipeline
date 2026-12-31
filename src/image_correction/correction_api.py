"""Safe ASGI boundary for pre-registered reviewed correction executions."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import math
import re
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol, Self

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)
from starlette.responses import JSONResponse

from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.contracts import ImageSize, RegistryId, Sha256Digest
from image_correction.correction_pipeline import (
    CorrectionPipelineInput,
    CorrectionPipelineResult,
    PipelineStatus,
)
from image_correction.editor_contracts import (
    EditorCapabilities,
    EditorReferenceBinding,
    EditRequest,
    ImagePayload,
)
from image_correction.image_headers import validate_encoded_image_header
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded, validate_json_bounded

_BOUNDARY = re.compile(rb"[0-9A-Za-z'()+_,./:=?-]{1,70}")
_FILENAME = re.compile(rb"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_REFERENCE_PREFIX = "reference-"
# The one owner of the reference part-name grammar (protocol-bound: the multipart name of
# the ordered reference list). The digits carry no width: the number of references is the
# profile's ``max_parts``, applied by ``reference_index_within`` and ``check_payload_count``,
# never a source ceiling (decision 315). No leading zero, so a name has one spelling.
REFERENCE_PART_PATTERN = re.compile(_REFERENCE_PREFIX + r"(?:0|[1-9][0-9]*)")
_PART_NAME = re.compile(rf"(?:metadata|source|guide|mask|{REFERENCE_PART_PATTERN.pattern})")


def reference_part_name(index: int) -> str:
    """Multipart name of the reference at ``index`` (zero-based, input order)."""
    return f"{_REFERENCE_PREFIX}{index}"


def is_reference_part_name(name: str) -> bool:
    return REFERENCE_PART_PATTERN.fullmatch(name) is not None


def reference_index_within(name: str, part_limit: int) -> bool:
    """Whether a reference part name indexes below the profile's part count ``part_limit``.

    The digit count is compared first so an oversized name never reaches ``int()``.
    """
    digits = name.removeprefix(_REFERENCE_PREFIX)
    return len(digits) <= len(str(part_limit)) and int(digits) < part_limit


class CorrectionApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


@dataclass(frozen=True, slots=True)
class CorrectionApiLimits:
    """Finite in-memory multipart and execution limits."""

    max_metadata_bytes: int
    max_image_bytes: int
    max_total_body_bytes: int
    max_image_pixels: int
    max_parts: int
    max_deadline_seconds: float
    cleanup_timeout_seconds: float

    def __post_init__(self) -> None:
        integers = (
            self.max_metadata_bytes,
            self.max_image_bytes,
            self.max_total_body_bytes,
            self.max_image_pixels,
            self.max_parts,
        )
        if any(type(value) is not int or value < 1 for value in integers):
            raise ValueError("correction API limits must be positive integers")
        if self.max_total_body_bytes < self.max_metadata_bytes + self.max_image_bytes:
            raise ValueError("correction API body limit cannot hold metadata and one image")
        if not math.isfinite(self.max_deadline_seconds) or self.max_deadline_seconds <= 0:
            raise ValueError("correction API deadline limit is invalid")
        if not math.isfinite(self.cleanup_timeout_seconds) or self.cleanup_timeout_seconds <= 0:
            raise ValueError("correction API cleanup timeout is invalid")


class ExecutionPayloadRole(StrEnum):
    SOURCE = "source"
    REFERENCE = "reference"
    REGION_GUIDE = "region_guide"
    NATIVE_MASK = "native_mask"


class ExecutionBinaryMetadata(CorrectionApiModel):
    """Hash-addressed metadata for one binary multipart part."""

    part_name: str = Field(min_length=1)
    image_id: RegistryId
    role: ExecutionPayloadRole
    sha256: Sha256Digest
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    size: ImageSize
    byte_count: StrictInt = Field(ge=1)

    @field_validator("part_name")
    @classmethod
    def validate_part_name(cls, value: str) -> str:
        if not _PART_NAME.fullmatch(value) or value == "metadata":
            raise ValueError("binary multipart part name is invalid")
        return value

    @model_validator(mode="after")
    def validate_name_role(self) -> Self:
        expected = {
            "source": ExecutionPayloadRole.SOURCE,
            "guide": ExecutionPayloadRole.REGION_GUIDE,
            "mask": ExecutionPayloadRole.NATIVE_MASK,
        }.get(self.part_name)
        if expected is None and self.part_name.startswith("reference-"):
            expected = ExecutionPayloadRole.REFERENCE
        if self.role is not expected:
            raise ValueError("binary multipart name does not match its role")
        return self


class ReviewedCorrectionExecutionEnvelope(CorrectionApiModel):
    """Wire-safe binding to prevalidated internal objects.

    AuditPlan and EditRequest use context-bound and SkipValidation contracts, so
    this endpoint never reconstructs them directly from untrusted HTTP JSON.
    Instead, an application registry supplies the reviewed internal work and
    this envelope proves exact replay/editor/image identity equality.
    """

    schema_version: Literal["0.1"] = "0.1"
    execution_id: RegistryId
    job_id: RegistryId
    replay_id: RegistryId
    plan_id: RegistryId
    evidence_source: Literal["qwen_live", "luna_agent_simulation"]
    reviewed: Literal[True]
    frozen: Literal[True]
    prompt_sha256: Sha256Digest
    source_sha256: Sha256Digest
    plan_sha256: Sha256Digest
    config_sha256: Sha256Digest
    capability_id: RegistryId | None = None
    editor_metadata_sha256: Sha256Digest | None = None
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # The payload count is bounded by the profile's ``max_parts`` in ``check_payload_count``.
    payloads: Annotated[tuple[ExecutionBinaryMetadata, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_payload_order(self) -> Self:
        names = [item.part_name for item in self.payloads]
        image_ids = [item.image_id for item in self.payloads]
        if len(names) != len(set(names)) or len(image_ids) != len(set(image_ids)):
            raise ValueError("execution payload names and image IDs must be unique")
        if self.payloads[0].role is not ExecutionPayloadRole.SOURCE:
            raise ValueError("SOURCE must be the first execution payload")
        roles = [item.role for item in self.payloads]
        if roles.count(ExecutionPayloadRole.SOURCE) != 1:
            raise ValueError("execution requires exactly one SOURCE payload")
        if roles.count(ExecutionPayloadRole.REGION_GUIDE) > 1:
            raise ValueError("execution permits at most one REGION_GUIDE payload")
        if roles.count(ExecutionPayloadRole.NATIVE_MASK) > 1:
            raise ValueError("execution permits at most one NATIVE_MASK payload")
        rank = {
            ExecutionPayloadRole.SOURCE: 0,
            ExecutionPayloadRole.REFERENCE: 1,
            ExecutionPayloadRole.REGION_GUIDE: 2,
            ExecutionPayloadRole.NATIVE_MASK: 3,
        }
        if [rank[item] for item in roles] != sorted(rank[item] for item in roles):
            raise ValueError("execution payload roles are not in canonical order")
        reference_parts = [item.part_name for item in self.payloads if item.role == "reference"]
        if reference_parts != [reference_part_name(index) for index in range(len(reference_parts))]:
            raise ValueError("execution reference part names must be contiguous and ordered")
        if self.payloads[0].sha256 != self.source_sha256:
            raise ValueError("SOURCE payload hash does not match replay metadata")
        if (self.capability_id is None) != (self.editor_metadata_sha256 is None):
            raise ValueError("editor capability and metadata hashes must be supplied together")
        return self


class ReviewedExecutionValidationReceipt(CorrectionApiModel):
    execution_id: RegistryId
    job_id: RegistryId
    plan_sha256: Sha256Digest
    payload_count: StrictInt
    validated_only: Literal[True] = True


class CorrectionExecutionReceipt(CorrectionApiModel):
    """Bounded terminal receipt that cannot echo prompts or binary images."""

    job_id: RegistryId
    status: PipelineStatus
    terminal_stage: str = Field(min_length=1, max_length=64)
    reason_codes: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=128)]
    replay_disposition: str = Field(min_length=1, max_length=64)
    plan_sha256: Sha256Digest
    source_sha256: Sha256Digest
    # The raw editor candidate; a deterministic composite final has its own digest below.
    candidate_sha256: Sha256Digest | None = None
    composite_final_sha256: Sha256Digest | None = None
    restored_final_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    final_status: str | None = Field(default=None, max_length=64)
    visual_evidence_source: str | None = Field(default=None, max_length=64)
    images_returned: Literal[False] = False


class PipelineRunner(Protocol):
    def __call__(self, work: CorrectionPipelineInput) -> CorrectionPipelineResult: ...


@dataclass(frozen=True, slots=True)
class ReviewedCorrectionBinding:
    """A prevalidated work item and its real CorrectionPipeline callable."""

    execution_id: str
    work: CorrectionPipelineInput
    runner: PipelineRunner
    cancel_and_cleanup: Callable[[], None] | None = None
    whole_verifier: (
        Callable[
            [CorrectionPipelineInput, CorrectionPipelineResult, tuple[EditorReferenceBinding, ...]],
            CorrectionPipelineResult,
        ]
        | None
    ) = None
    _availability_lock: threading.Lock = field(
        default_factory=threading.Lock,
        init=False,
        repr=False,
        compare=False,
    )
    _available: bool = field(default=True, init=False, repr=False, compare=False)
    _claimed: bool = field(default=False, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.execution_id, str) or not self.execution_id:
            raise ValueError("reviewed execution ID is invalid")
        if not isinstance(self.work, CorrectionPipelineInput):
            raise TypeError("reviewed work must be a CorrectionPipelineInput")
        if not callable(self.runner):
            raise TypeError("reviewed execution runner must be callable")
        if self.work.edit_request is not None:
            callback = self.cancel_and_cleanup
            if callback is None or not callable(callback) or _is_async_callable(callback):
                raise ValueError(
                    "edit execution requires a synchronous bounded "
                    "cancellation and cleanup callback"
                )

    @property
    def available(self) -> bool:
        """Return false after this one-shot execution is claimed or becomes unhealthy."""

        with self._availability_lock:
            return self._available and not self._claimed

    def claim(self) -> Literal["claimed", "consumed", "unavailable"]:
        """Atomically consume this non-idempotent reviewed execution once."""

        with self._availability_lock:
            if not self._available:
                return "unavailable"
            if self._claimed:
                return "consumed"
            object.__setattr__(self, "_claimed", True)
            return "claimed"

    def mark_unavailable(self) -> None:
        """Prevent reuse after an indeterminate physical-work lifecycle."""

        with self._availability_lock:
            object.__setattr__(self, "_available", False)


ReviewedExecutionResolver = Callable[[str], ReviewedCorrectionBinding | None]
CapabilityProvider = Callable[[], tuple[EditorCapabilities, ...]]


def reviewed_editor_metadata_sha256(request: EditRequest) -> str:
    """Hash complete editor metadata while representing binary bytes only by identity."""

    if not isinstance(request, EditRequest):
        raise TypeError("request must be an EditRequest")

    def redact_binary(value: object) -> object:
        if isinstance(value, bytes):
            return {
                "binary_sha256": hashlib.sha256(value).hexdigest(),
                "binary_bytes": len(value),
            }
        if isinstance(value, Mapping):
            return {str(key): redact_binary(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [redact_binary(item) for item in value]
        if isinstance(value, (set, frozenset)):
            return sorted((redact_binary(item) for item in value), key=str)
        return value

    encoded = json.dumps(
        redact_binary(request.model_dump(mode="python")),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def create_correction_app(
    *,
    resolver: ReviewedExecutionResolver | None = None,
    capability_provider: CapabilityProvider | None = None,
    limits: CorrectionApiLimits,
) -> FastAPI:
    """Create an unconfigured-by-default app without loading any model or secret."""

    active_limits = limits
    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(
        title="Reviewed Image Correction API",
        version="0.1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.exception_handler(RequestValidationError)
    async def redact_validation_error(
        _request: Request,
        _error_value: RequestValidationError,
    ) -> JSONResponse:
        return _error(422, "request_validation_failed")

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "live"}

    @app.get("/health/ready")
    async def ready() -> JSONResponse:
        configured = resolver is not None
        return JSONResponse(
            status_code=200 if configured else 503,
            content={"status": "ready" if configured else "not_ready"},
        )

    @app.get("/v1/schemas/reviewed-correction")
    async def schemas() -> dict[str, object]:
        return {
            "schema_version": "0.1",
            "assembly_mode": "prevalidated_reviewed_registry",
            "direct_skipvalidation_assembly": False,
            "execution_envelope": served_envelope_schema(active_limits),
            "receipt": CorrectionExecutionReceipt.model_json_schema(),
            "models_loaded": False,
        }

    @app.get("/v1/editor-capabilities")
    async def capabilities() -> JSONResponse:
        if capability_provider is None:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "capabilities": [], "models_loaded": False},
            )
        try:
            values = capability_provider()
            if not isinstance(values, tuple) or any(
                not isinstance(item, EditorCapabilities) for item in values
            ):
                raise TypeError("capability provider returned invalid data")
        except Exception:
            return _error(503, "capability_discovery_failed")
        return JSONResponse(
            status_code=200,
            content={
                "status": "ready",
                "capabilities": [item.model_dump(mode="json") for item in values],
                "models_loaded": False,
            },
        )

    @app.post(
        "/v1/reviewed-corrections/validate", response_model=ReviewedExecutionValidationReceipt
    )
    async def validate_envelope(
        request: Request,
    ) -> ReviewedExecutionValidationReceipt | JSONResponse:
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > active_limits.max_metadata_bytes:
                    return _error(413, "correction_request_too_large")
                body.extend(chunk)
            envelope = validate_json_bounded(
                ReviewedCorrectionExecutionEnvelope, bytes(body), max_depth=MAX_REQUEST_JSON_DEPTH
            )
            check_payload_count(envelope, active_limits)
        except ValueError:
            return _error(422, "reviewed_execution_invalid")
        return ReviewedExecutionValidationReceipt(
            execution_id=envelope.execution_id,
            job_id=envelope.job_id,
            plan_sha256=envelope.plan_sha256,
            payload_count=len(envelope.payloads),
        )

    @app.post("/v1/reviewed-corrections/execute")
    async def execute(request: Request) -> JSONResponse:
        from .correction_jobs import CorrectionJobIntegrityError
        from .reviewed_authorizations import ReviewedAuthorizationError

        if resolver is None:
            return _error(503, "correction_executor_not_configured")
        try:
            metadata, binary, media_types = await _read_multipart(request, active_limits)
            envelope = _parse_envelope(metadata)
            if envelope.timeout_seconds > active_limits.max_deadline_seconds:
                return _error(422, "execution_deadline_exceeds_api_policy")
            if set(binary) != {item.part_name for item in envelope.payloads}:
                raise ValueError("multipart parts do not match the reviewed envelope")
            _validate_binary_payloads(envelope, binary, media_types, active_limits)
            try:
                binding = resolver(envelope.execution_id)
            except (ReviewedAuthorizationError, CorrectionJobIntegrityError):
                return _error(422, "reviewed_execution_invalid")
            except Exception:
                return _error(500, "reviewed_execution_registry_failed")
            if binding is None:
                return _error(404, "reviewed_execution_not_found")
            _validate_reviewed_binding(envelope, binding, binary)
            now = time.monotonic()
            effective_timeout = envelope.timeout_seconds
            existing = binding.work.deadline_monotonic
            if existing is not None:
                effective_timeout = min(effective_timeout, max(0.0, existing - now))
            if effective_timeout <= 0:
                return _error(504, "correction_deadline_exceeded")
            deadline = now + effective_timeout
            work = binding.work.model_copy(update={"deadline_monotonic": deadline})
            claim = binding.claim()
            if claim == "unavailable":
                return _error(503, "reviewed_execution_unavailable")
            if claim == "consumed":
                return _error(409, "reviewed_execution_already_consumed")
            runner_task = asyncio.create_task(asyncio.to_thread(binding.runner, work))
            try:
                result = await asyncio.wait_for(
                    asyncio.shield(runner_task),
                    timeout=effective_timeout,
                )
            except asyncio.CancelledError:
                if not await _cancel_cleanup_and_join(
                    binding,
                    runner_task,
                    active_limits.cleanup_timeout_seconds,
                ):
                    binding.mark_unavailable()
                raise
            except TimeoutError:
                if not await _cancel_cleanup_and_join(
                    binding,
                    runner_task,
                    active_limits.cleanup_timeout_seconds,
                ):
                    binding.mark_unavailable()
                    return _error(500, "correction_cleanup_failed")
                return _error(504, "correction_deadline_exceeded")
            except Exception:
                if not await _cleanup_failed_execution(
                    binding,
                    runner_task,
                    active_limits.cleanup_timeout_seconds,
                ):
                    return _error(500, "correction_cleanup_failed")
                return _error(500, "correction_execution_failed")
            if not isinstance(result, CorrectionPipelineResult):
                if not await _cleanup_failed_execution(
                    binding,
                    runner_task,
                    active_limits.cleanup_timeout_seconds,
                ):
                    return _error(500, "correction_cleanup_failed")
                return _error(500, "correction_execution_failed")
            return JSONResponse(
                status_code=200,
                content=_receipt(result).model_dump(mode="json"),
            )
        except asyncio.CancelledError:
            raise
        except ValueError:
            return _error(422, "reviewed_execution_invalid")
        except Exception:
            return _error(500, "correction_execution_failed")

    return app


class MultipartLimitError(ValueError):
    """A multipart body over a configured bound (part count, part bytes or total bytes)."""


async def _read_multipart(
    request: Request,
    limits: CorrectionApiLimits,
    *,
    part_names: re.Pattern[str] = _PART_NAME,
    bound_reference_index: bool = True,
) -> tuple[bytes, dict[str, bytes], dict[str, str]]:
    """Read one strict multipart body.

    ``part_names`` is the route's name grammar. ``bound_reference_index`` refuses a reference
    slot at or above the profile's ``max_parts`` (reviewed execution); the jobs routes turn it
    off and keep the base refusal codes, because they accept no reference part at all and only
    classify the slot names (``correction_jobs_api``).
    """
    from python_multipart.multipart import (  # 0.0.32 pinned; ``_parseparam`` is its tokeniser
        MultipartParser,
        MultipartState,
        _parseparam,
        parse_options_header,
    )

    values = request.headers.getlist("content-type")
    if len(values) != 1:
        raise ValueError("multipart content type is invalid")
    content_type, options = parse_options_header(values[0])
    boundary = options.get(b"boundary")
    if (
        content_type != b"multipart/form-data"
        or set(options) != {b"boundary"}
        or boundary is None
        or not _BOUNDARY.fullmatch(boundary)
    ):
        raise ValueError("multipart content type is invalid")
    payloads: dict[str, bytearray] = {}
    media: dict[str, str] = {}
    header_field: list[bytes] = []
    header_value: list[bytes] = []
    headers: dict[bytes, bytes] = {}
    current: str | None = None
    ended = False

    def on_part_begin() -> None:
        nonlocal headers, current
        headers = {}
        current = None

    def on_header_begin() -> None:
        header_field.clear()
        header_value.clear()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        header_field.append(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        header_value.append(data[start:end])

    def on_header_end() -> None:
        key = b"".join(header_field).lower()
        if key in headers or key not in {b"content-disposition", b"content-type"}:
            raise ValueError("multipart headers are invalid")
        headers[key] = b"".join(header_value)

    def on_headers_finished() -> None:
        nonlocal current
        if set(headers) != {b"content-disposition", b"content-type"}:
            raise ValueError("multipart headers are incomplete")
        raw_disposition = headers[b"content-disposition"]
        disposition, parameters = parse_options_header(raw_disposition)
        # The parser keeps the last of a repeated parameter and drops ``name*``/``filename*``;
        # a part identity is admitted only when its own split (same tokeniser) names
        # ``name`` and ``filename`` exactly once each and nothing else.
        keys = [
            segment.partition("=")[0] for segment in _parseparam(raw_disposition.decode("latin-1"))
        ][1:]
        if sorted(keys) != ["filename", "name"]:
            raise ValueError("multipart part is invalid")
        try:
            name = parameters.get(b"name", b"").decode("ascii")
            content = headers[b"content-type"].decode("ascii").casefold()
        except UnicodeError as error:
            raise ValueError("multipart headers are invalid") from error
        filename = parameters.get(b"filename", b"")
        if (
            disposition != b"form-data"
            or set(parameters) != {b"name", b"filename"}
            or _FILENAME.fullmatch(filename) is None
            or part_names.fullmatch(name) is None
            or name in payloads
            or (
                bound_reference_index
                and is_reference_part_name(name)
                and not reference_index_within(name, limits.max_parts)
            )
        ):
            raise ValueError("multipart part is invalid")
        if len(payloads) >= limits.max_parts:
            raise MultipartLimitError("multipart part count exceeds its bound")
        current = name
        payloads[name] = bytearray()
        media[name] = content

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if current is None:
            raise ValueError("multipart part has no identity")
        target = payloads[current]
        limit = limits.max_metadata_bytes if current == "metadata" else limits.max_image_bytes
        if len(target) + end - start > limit:
            raise MultipartLimitError("multipart part exceeds its bound")
        target.extend(data[start:end])

    def on_end() -> None:
        nonlocal ended
        ended = True

    parser = MultipartParser(
        boundary,
        callbacks={
            "on_part_begin": on_part_begin,
            "on_header_begin": on_header_begin,
            "on_header_field": on_header_field,
            "on_header_value": on_header_value,
            "on_header_end": on_header_end,
            "on_headers_finished": on_headers_finished,
            "on_part_data": on_part_data,
            "on_end": on_end,
        },
        max_size=limits.max_total_body_bytes,
        max_header_count=2,
        max_header_size=1_024,
    )
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limits.max_total_body_bytes:
            raise MultipartLimitError("multipart request exceeds its bound")
        if parser.write(chunk) != len(chunk):
            raise ValueError("multipart request is invalid")
    parser.finalize()
    if not ended or parser.state != MultipartState.END or "metadata" not in payloads:
        raise ValueError("multipart request is incomplete")
    metadata = bytes(payloads.pop("metadata"))
    return metadata, {name: bytes(value) for name, value in payloads.items()}, media


def _parse_envelope(metadata: bytes) -> ReviewedCorrectionExecutionEnvelope:
    def reject_constant(_: str) -> None:
        raise ValueError("non-finite JSON value")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    if not metadata:
        raise ValueError("execution metadata is empty")
    value = loads_bounded(
        metadata,
        parse_constant=reject_constant,
        object_pairs_hook=unique_object,
        max_depth=MAX_REQUEST_JSON_DEPTH,
    )
    return ReviewedCorrectionExecutionEnvelope.model_validate(value)


def check_payload_count(
    envelope: ReviewedCorrectionExecutionEnvelope, limits: CorrectionApiLimits
) -> None:
    """Refuse an envelope with more payloads than the profile's ``max_parts`` can carry.

    One multipart slot is the metadata part, so ``max_parts - 1`` binary payloads fit; every
    reference name must also index inside that count.
    """
    if len(envelope.payloads) > limits.max_parts - 1:
        raise ValueError("execution payload count exceeds the configured part count")
    for item in envelope.payloads:
        if is_reference_part_name(item.part_name) and not reference_index_within(
            item.part_name, limits.max_parts
        ):
            raise ValueError("execution reference part index exceeds the configured part count")


def served_envelope_schema(limits: CorrectionApiLimits) -> dict[str, Any]:
    """The envelope JSON schema with the wire bounds the loaded profile enforces.

    ``payloads`` holds at most ``max_parts - 1`` items (one multipart slot is the metadata
    part; 67 at the committed ``max_parts`` 68). A part name is at most the reference prefix
    plus the digits of the largest admitted index (``max_parts - 1``, the reader's bound),
    never shorter than the fixed names. Both follow ``max_parts``; neither is a constant.
    """
    schema: dict[str, Any] = ReviewedCorrectionExecutionEnvelope.model_json_schema()
    schema["properties"]["payloads"]["maxItems"] = limits.max_parts - 1
    longest_name = max(
        len(reference_part_name(limits.max_parts - 1)),
        *(len(name) for name in ("source", "guide", "mask")),
    )
    schema["$defs"]["ExecutionBinaryMetadata"]["properties"]["part_name"]["maxLength"] = (
        longest_name
    )
    return schema


def _validate_binary_payloads(
    envelope: ReviewedCorrectionExecutionEnvelope,
    binary: Mapping[str, bytes],
    media_types: Mapping[str, str],
    limits: CorrectionApiLimits,
) -> None:
    check_payload_count(envelope, limits)
    if media_types.get("metadata") != "application/json":
        raise ValueError("metadata media type is invalid")
    for metadata in envelope.payloads:
        data = binary[metadata.part_name]
        if media_types.get(metadata.part_name) != metadata.media_type:
            raise ValueError("binary media type does not match metadata")
        if len(data) != metadata.byte_count:
            raise ValueError("binary byte count does not match metadata")
        validate_encoded_image_header(
            data,
            expected_sha256=metadata.sha256,
            expected_width=metadata.size.width,
            expected_height=metadata.size.height,
            expected_media_type=metadata.media_type,
            max_image_pixels=limits.max_image_pixels,
        )


def _validate_reviewed_binding(
    envelope: ReviewedCorrectionExecutionEnvelope,
    binding: ReviewedCorrectionBinding,
    binary: Mapping[str, bytes],
) -> None:
    if binding.execution_id != envelope.execution_id:
        raise ValueError("reviewed execution registry identity changed")
    work = binding.work
    if work.reviewed_plan is None:
        # A plan-less dispatch (decision 1050) runs only through its own job, never this API.
        raise ValueError("reviewed execution has no reviewed plan")
    provenance = work.reviewed_plan.provenance
    expected = (
        work.job_id,
        provenance.replay_id,
        provenance.plan_id,
        provenance.evidence_source.value,
        provenance.prompt_sha256,
        provenance.source_sha256,
        provenance.plan_sha256,
        work.config_sha256,
    )
    actual = (
        envelope.job_id,
        envelope.replay_id,
        envelope.plan_id,
        envelope.evidence_source,
        envelope.prompt_sha256,
        envelope.source_sha256,
        envelope.plan_sha256,
        envelope.config_sha256,
    )
    if actual != expected:
        raise ValueError("reviewed replay identity does not match the registry")
    request = work.edit_request
    if request is None:
        if envelope.capability_id is not None or len(envelope.payloads) != 1:
            raise ValueError("no-op reviewed execution must carry only SOURCE")
        return
    if (
        envelope.capability_id != request.capabilities.capability_id
        or envelope.editor_metadata_sha256 != reviewed_editor_metadata_sha256(request)
    ):
        raise ValueError("editor metadata does not match the reviewed request")
    expected_payloads = _expected_payloads(request)
    if tuple(envelope.payloads) != expected_payloads:
        raise ValueError("binary metadata does not match the reviewed editor request")
    for metadata in expected_payloads:
        expected_image = _request_image(request, metadata.part_name)
        if binary[metadata.part_name] != expected_image.data:
            raise ValueError("binary payload differs from the reviewed editor request")


def _expected_payloads(request: EditRequest) -> tuple[ExecutionBinaryMetadata, ...]:
    payloads = [_binary_metadata("source", ExecutionPayloadRole.SOURCE, request.source)]
    for index, reference in enumerate(request.references):
        payloads.append(
            _binary_metadata(
                reference_part_name(index),
                ExecutionPayloadRole.REFERENCE,
                reference.image,
            )
        )
    if request.region_guide is not None:
        payloads.append(
            _binary_metadata(
                "guide",
                ExecutionPayloadRole.REGION_GUIDE,
                request.region_guide.image,
            )
        )
    if request.native_mask is not None:
        payloads.append(
            _binary_metadata(
                "mask",
                ExecutionPayloadRole.NATIVE_MASK,
                request.native_mask.image,
            )
        )
    return tuple(payloads)


def _binary_metadata(
    name: str,
    role: ExecutionPayloadRole,
    image: ImagePayload | AutomaticReferenceImage,
) -> ExecutionBinaryMetadata:
    descriptor = image.descriptor
    return ExecutionBinaryMetadata(
        part_name=name,
        image_id=descriptor.image_id,
        role=role,
        sha256=descriptor.sha256,
        media_type=descriptor.media_type.value,
        size=descriptor.size,
        byte_count=descriptor.byte_count,
    )


def _request_image(request: EditRequest, part_name: str) -> ImagePayload:
    if part_name == "source":
        return request.source
    if part_name == "guide" and request.region_guide is not None:
        return request.region_guide.image
    if part_name == "mask" and request.native_mask is not None:
        return request.native_mask.image
    if part_name.startswith("reference-"):
        index = int(part_name.removeprefix("reference-"))
        image = request.references[index].image
        if not isinstance(image, ImagePayload):
            raise ValueError("automatic reference images cannot be exported")
        return image
    raise ValueError("reviewed request image binding is invalid")


async def _cancel_cleanup_and_join(
    binding: ReviewedCorrectionBinding,
    runner_task: asyncio.Task[CorrectionPipelineResult],
    timeout_seconds: float,
) -> bool:
    """Request bounded cleanup once and confirm the retained runner has returned."""

    deadline = time.monotonic() + timeout_seconds
    callback = binding.cancel_and_cleanup
    if callback is not None:

        def invoke_cleanup() -> object:
            return callback()

        cleanup_task = asyncio.create_task(asyncio.to_thread(invoke_cleanup))
        try:
            result = await asyncio.wait_for(
                asyncio.shield(cleanup_task),
                timeout=timeout_seconds,
            )
        except Exception:
            cleanup_task.add_done_callback(_consume_background_task)
            runner_task.add_done_callback(_consume_background_task)
            return False
        if inspect.iscoroutine(result):
            result.close()
        if inspect.isawaitable(result):
            runner_task.add_done_callback(_consume_background_task)
            return False

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        runner_task.add_done_callback(_consume_background_task)
        return False
    try:
        await asyncio.wait_for(asyncio.shield(runner_task), timeout=remaining)
    except TimeoutError:
        runner_task.add_done_callback(_consume_background_task)
        return False
    except Exception:
        # A raised runner has still returned and released its physical work.
        return True
    return True


async def _cleanup_failed_execution(
    binding: ReviewedCorrectionBinding,
    runner_task: asyncio.Task[CorrectionPipelineResult],
    timeout_seconds: float,
) -> bool:
    """Run required physical cleanup after an edit runner fails its contract."""

    if binding.cancel_and_cleanup is None:
        return True
    if await _cancel_cleanup_and_join(binding, runner_task, timeout_seconds):
        return True
    binding.mark_unavailable()
    return False


def _consume_background_task(task: asyncio.Task[object]) -> None:
    """Retrieve a late task result without asserting that its work stopped in time."""

    with suppress(BaseException):
        task.result()


def _is_async_callable(value: Callable[[], None]) -> bool:
    return inspect.iscoroutinefunction(value) or inspect.iscoroutinefunction(type(value).__call__)


def _receipt(result: CorrectionPipelineResult) -> CorrectionExecutionReceipt:
    candidate_sha256 = None
    if result.editor_result is not None and result.editor_result.candidate is not None:
        candidate_sha256 = result.editor_result.candidate.descriptor.sha256
    final_status = None if result.final_decision is None else result.final_decision.status.value
    visual_source = (
        None
        if result.visual_report is None
        else result.visual_report.provenance.evidence_source.value
    )
    return CorrectionExecutionReceipt(
        job_id=result.job_id,
        status=result.status,
        terminal_stage=result.terminal_stage.value,
        reason_codes=result.reason_codes,
        replay_disposition=result.replay_disposition.value,
        plan_sha256=result.replay_key.plan_sha256,
        source_sha256=result.replay_key.source_sha256,
        candidate_sha256=candidate_sha256,
        composite_final_sha256=(
            None if result.composite is None else result.composite.provenance.final_sha256
        ),
        restored_final_sha256=(
            None
            if result.restored_candidate is None
            else result.restored_candidate.descriptor.sha256
        ),
        final_status=final_status,
        visual_evidence_source=visual_source,
    )


def _error(status_code: int, code: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": "Reviewed correction request failed.",
                "retryable": False,
            }
        },
    )
