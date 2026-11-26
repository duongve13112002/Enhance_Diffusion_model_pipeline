"""Strict text-only image requests, settings and independent qualification evidence.

Protocol literals are named below. Settings have no material source defaults.
The selected enhanced prompt is already supplied text; this module never invokes a VLM.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import io
import json
import math
import re
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal, Self, TypeGuard, cast

from PIL import Image
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    loads_bounded,
    validate_json_bounded,
)

from .image_headers import require_single_frame_image
from .paths import resolve_project_path

GENERATIONS_PATH = "/v1/images/generations"
GENERATION_PROTOCOL = "openai-images-generations-v1"
GENERATION_EVIDENCE = "qwen21-generation-qualification-v1"
FLUX_GENERATION_EVIDENCE = "flux2-generation-qualification-v1"
GEOMETRY_MULTIPLE = 32  # Artifact-bound: pinned Qwen21 DiT/VAE geometry.
# Artifact-bound: FLUX.2 Klein is a guidance-distilled checkpoint (no true CFG, no
# negative prompt); it was the single-value profile key ``guidance_mode`` (decision 369).
FLUX_GUIDANCE_POLICY = "distilled"
SEED_LIMIT = 2**63 - 1  # Protocol-bound: nonnegative signed-64 seed wire envelope.
WIRE_FIELDS = frozenset(
    {
        "model",
        "prompt",
        "enhanced_prompt",
        "size",
        "num_inference_steps",
        "true_cfg_scale",
        "negative_prompt",
        "seed",
        "n",
        "output_format",
        "response_format",
        "precision",
    }
)
EXTENSION_FIELDS = frozenset(
    {"num_inference_steps", "true_cfg_scale", "negative_prompt", "seed", "precision"}
)
# Protocol-bound: the request parser bound of ``n`` on the service routes (six decimal
# digits, the Images Edit form grammar); not a product maximum (decision 278). A route
# splits a larger-than-``max_n`` request into per-call requests (``normalize_generation_calls``).
ROUTE_N_PARSER_BOUND = 999_999
# Protocol-bound: digits of a candidate index in the generation job candidate route
# (``.../candidates/{index}``), so indexes 0..9999 are addressable. Owned here, beside the
# route bound, so the generator registry reads it without importing the job store.
CANDIDATE_INDEX_DIGITS: Final = 4
# Protocol-bound: the most candidates one job can hold, every index the candidate route can
# name. It is the request parser bound of a job's ``n``, not a product maximum (decision 278).
MAX_CANDIDATES_PER_JOB: Final = 10**CANDIDATE_INDEX_DIGITS
# Protocol-bound vocabulary shared by the server emitter and both client error mappers.
# Status is carried by the HTTP response: a code can legitimately have multiple statuses.
SERVER_ERROR_CODES = frozenset(
    {
        "cleanup_failed",
        "condition_geometry_exceeded",
        "condition_output_size_mismatch",
        "deadline_exceeded",
        "generation_batch_capacity",
        "generation_binding_mismatch",
        "generation_deadline_infeasible",
        "generation_disabled",
        "generation_encoder_not_configured",
        "generation_evidence_invalid",
        "generation_scope_missing",
        "gpu_lease_conflict",
        "guidance_negative_prompt_ineffective",
        "incompatible_batch",
        "inference_setting_out_of_bounds",
        "invalid_generation_batch",
        "invalid_generation_work_item",
        "invalid_json",
        "invalid_output",
        "invalid_prompt",
        "invalid_request",
        "json_required",
        "lifecycle_reuse_unsupported",
        "missing_geometry_observations",
        "model_mismatch",
        "no_exact_condition_scalar",
        "observed_condition_mismatch",
        "out_of_memory",
        "output_mode_unsupported",
        "overloaded",
        "prompt_reserved_token",
        "prompt_too_long",
        "qwen_non_finite_decode",
        "qwen_non_finite_denoise",
        "qwen_non_finite_latent_init",
        "qwen_non_finite_prompt",
        "qwen_non_finite_scheduler_step",
        "qwen_non_finite_transformer",
        "reference_generation_disabled",
        "reference_geometry_exceeded",
        "reference_limit_exceeded",
        "reference_pixel_budget_exceeded",
        "request_too_large",
        "resource_limited",
        "runtime_failed",
        "runtime_field_unsupported",
        "setup_required",
        "size_geometry_unsupported",
        "startup_timed_out",
        "unauthorized",
        "unsupported_field",
        "unsupported_output_format",
        "unsupported_precision",
        "unsupported_response_format",
        "unsupported_runtime",
    }
)

OUTPUT_TYPES = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}


def limit_detail(field: str, requested: int, limit: int, *, what: str = "limit") -> str:
    """Numbers of a limit refusal: ``field`` is a fixed name, never request text."""

    return f"{field}: {requested} requested, {what} {limit}"


class GenerationError(ValueError):
    """Fixed, payload-free error safe to return through the Images API.

    ``detail`` carries the numbers behind a limit refusal (``limit_detail``); it never
    holds request text.
    """

    def __init__(
        self, code: str, status: int = 400, *, param: str | None = None, detail: str = ""
    ) -> None:
        self.param = param if param in WIRE_FIELDS else None
        super().__init__(code if self.param is None else f"{code}: {self.param}")
        self.code, self.status, self.detail = code, status, detail


class GenerationModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=False,
        hide_input_in_errors=True,
        allow_inf_nan=False,
    )


class GenerationEncodingSettings(GenerationModel):
    """Managed encoder choices; external endpoints own their encoding policy."""

    png_compress_level: StrictInt = Field(ge=0, le=9)
    jpeg_quality: StrictInt = Field(ge=1, le=100)
    jpeg_subsampling: Literal[0, 1, 2]
    webp_quality: StrictFloat = Field(ge=0.0, le=100.0)
    webp_lossless: bool
    webp_method: StrictInt = Field(ge=0, le=6)

    @model_validator(mode="before")
    @classmethod
    def strict_choices(cls, value: Any) -> Any:
        if isinstance(value, dict) and (
            type(value.get("webp_lossless")) is not bool
            or type(value.get("jpeg_subsampling")) is not int
        ):
            raise ValueError("generation encoder choices invalid")
        return value

    def parameters(self, output_format: str) -> dict[str, Any]:
        if output_format == "png":
            return {"compress_level": self.png_compress_level, "optimize": False}
        if output_format == "jpeg":
            return {"quality": self.jpeg_quality, "subsampling": self.jpeg_subsampling}
        if output_format == "webp":
            return {
                "quality": self.webp_quality,
                "lossless": self.webp_lossless,
                "method": self.webp_method,
            }
        raise GenerationError("unsupported_output_format")


class GenerationSettings(GenerationModel):
    def geometry_divisor(self) -> int:
        return GEOMETRY_MULTIPLE

    def guidance_policy(self) -> str:
        return "true_cfg"

    def seed_minimum(self) -> int:
        # Protocol-bound nonnegative seed floor of the legacy Qwen wire policy.
        return 0

    mode: Literal["disabled", "qualification", "qualified"]
    size: StrictStr
    num_inference_steps: StrictInt
    true_cfg_scale: StrictFloat
    negative_prompt: StrictStr | None
    seed: StrictInt
    n: StrictInt
    output_format: Literal["png", "jpeg", "webp"]
    precision: Literal["bfloat16", "float32"]
    min_side: StrictInt = Field(ge=1)
    max_side: StrictInt = Field(ge=1)
    max_pixels: StrictInt = Field(ge=1)
    min_steps: StrictInt = Field(ge=1)
    max_steps: StrictInt = Field(ge=1)
    min_cfg: StrictFloat = Field(ge=1.0, allow_inf_nan=False)
    max_cfg: StrictFloat = Field(ge=1.0, allow_inf_nan=False)
    max_seed: StrictInt = Field(ge=0, le=SEED_LIMIT)
    # Protocol-bound per-call image count: it mirrors the worker batch limit
    # (``editor_worker_protocol.MAX_BATCH_ITEMS``, enforced again against the listener's
    # ``max_batch_size``), so ``le=8`` is not a product maximum. The product ``n`` has no
    # profile maximum (decision 278); ``generation_registry.plan_generation_calls`` splits it
    # into calls of at most this size and the rest are queued (decision 282a).
    max_n: StrictInt = Field(ge=1)
    max_prompt_characters: StrictInt = Field(ge=1)
    max_prompt_tokens: StrictInt = Field(ge=1)
    output_formats: tuple[Literal["png", "jpeg", "webp"], ...] = Field(min_length=1, max_length=3)
    encoding: GenerationEncodingSettings | None
    evidence_path: StrictStr | None
    evidence_sha256: StrictStr | None

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if (
            self.min_side > self.max_side
            or self.min_side % self.geometry_divisor()
            or self.max_side % self.geometry_divisor()
        ):
            raise ValueError("generation side bounds invalid")
        if (
            self.max_pixels < self.min_side**2
            or self.min_steps > self.max_steps
            or self.min_cfg > self.max_cfg
            or self.seed_minimum() > self.max_seed
        ):
            raise ValueError("generation bounds reversed or empty")
        if len(set(self.output_formats)) != len(self.output_formats):
            raise ValueError("generation output formats duplicated")
        if (self.evidence_path is None) != (self.evidence_sha256 is None):
            raise ValueError("generation evidence pair incomplete")
        if self.mode == "qualified" and self.evidence_path is None:
            raise ValueError("qualified generation requires evidence")
        if self.evidence_sha256 is not None and not re.fullmatch(
            r"[0-9a-f]{64}", self.evidence_sha256
        ):
            raise ValueError("generation evidence digest invalid")
        # Validate defaults through exactly the request validator used at admission.
        normalize_generation({"prompt": "x"}, self)
        return self

    def evidence_values(self) -> dict[str, Any]:
        """The JSON values evidence digests bind (policy digest, batch measurement binding)."""

        return self.model_dump(mode="json")

    def policy_digest(self) -> str:
        excluded = {"mode", "evidence_path", "evidence_sha256"}
        values = {
            key: value for key, value in self.evidence_values().items() if key not in excluded
        }
        return json_digest(values)


class FluxGenerationSettings(GenerationSettings):
    """Required FLUX fields; legacy Qwen policy and evidence bytes stay unchanged."""

    geometry_multiple: StrictInt = Field(ge=1)
    min_seed: StrictInt = Field(ge=0, le=SEED_LIMIT)

    def geometry_divisor(self) -> int:
        return self.geometry_multiple

    def guidance_policy(self) -> str:
        return FLUX_GUIDANCE_POLICY

    def seed_minimum(self) -> int:
        return self.min_seed

    def evidence_values(self) -> dict[str, Any]:
        # Evidence digests still name the guidance policy, so evidence bound while it was the
        # profile key ``guidance_mode`` keeps its bytes (decision 369).
        return {**super().evidence_values(), "guidance_mode": FLUX_GUIDANCE_POLICY}


def parse_generation_settings(value: str) -> GenerationSettings:
    raw = strict_generation_json(value.encode())
    model = FluxGenerationSettings if "geometry_multiple" in raw else GenerationSettings
    return model.model_validate(raw)


class GenerationRequest(GenerationModel):
    request_id: StrictStr = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    prompt: StrictStr
    plain_prompt_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    enhanced_prompt_sha256: StrictStr | None
    size: StrictStr
    num_inference_steps: StrictInt
    true_cfg_scale: StrictFloat
    negative_prompt: StrictStr | None
    seed: StrictInt
    n: StrictInt
    output_format: Literal["png", "jpeg", "webp"]
    precision: Literal["bfloat16", "float32"]
    policy_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")

    @property
    def dimensions(self) -> tuple[int, int]:
        return parse_size(self.size)

    @property
    def digest(self) -> str:
        return json_digest(self.model_dump(mode="json"))

    def compatibility_key(self) -> tuple[object, ...]:
        return (
            GENERATION_PROTOCOL,
            self.policy_sha256,
            self.size,
            self.num_inference_steps,
            self.true_cfg_scale,
            self.negative_prompt is not None,
            self.n,
            self.precision,
        )


@dataclass(frozen=True, slots=True)
class GenerationWorkItem:
    request: GenerationRequest
    deadline_monotonic: float
    admitted_monotonic: float | None = None

    def __post_init__(self) -> None:
        # Exactly the text request: a subclass (the reference-bound request of R3 GEN-WIRE)
        # carries inputs this text path would drop, so it has its own work item.
        if type(self.request) is not GenerationRequest or not math.isfinite(
            self.deadline_monotonic
        ):
            raise GenerationError("invalid_generation_work_item")
        if self.admitted_monotonic is not None and not math.isfinite(self.admitted_monotonic):
            raise GenerationError("invalid_generation_work_item")


class GenerationResult(GenerationModel):
    effective_seeds: tuple[StrictInt, ...] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    request_id: StrictStr = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    request_sha256: StrictStr
    identity: dict[str, str]
    images: tuple[StrictStr, ...]  # bounded base64 encoded bytes on worker wire
    image_sha256s: tuple[StrictStr, ...]
    output_format: Literal["png", "jpeg", "webp"]
    size: StrictStr

    def validate_for(
        self, request: GenerationRequest, *, identity: dict[str, str], max_bytes: int
    ) -> tuple[bytes, ...]:
        if (
            self.request_id != request.request_id
            or self.request_sha256 != request.digest
            or self.identity != identity
            or self.size != request.size
            or self.output_format != request.output_format
            or len(self.images) != request.n
            or len(self.image_sha256s) != request.n
            or (
                self.effective_seeds is not None
                and self.effective_seeds != tuple(request.seed + i for i in range(request.n))
            )
        ):
            raise GenerationError("generation_binding_mismatch", 502)
        images = tuple(decode_image(value, request, max_bytes=max_bytes) for value in self.images)
        if tuple(hashlib.sha256(value).hexdigest() for value in images) != self.image_sha256s:
            raise GenerationError("generation_binding_mismatch", 502)
        return images

    def response(
        self, request: GenerationRequest, *, identity: dict[str, str], max_bytes: int
    ) -> dict[str, Any]:
        self.validate_for(request, identity=identity, max_bytes=max_bytes)
        return {
            "created": int(time.time()),
            "data": [{"b64_json": value} for value in self.images],
            "generation": self.model_dump(mode="json", exclude={"images"}),
        }


def json_digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode()
    ).hexdigest()


def parse_size(value: str) -> tuple[int, int]:
    if (
        not isinstance(value, str)
        or re.fullmatch(r"[1-9][0-9]{0,3}x[1-9][0-9]{0,3}", value) is None
    ):
        raise GenerationError("size_geometry_unsupported")
    w, h = value.split("x")
    return int(w), int(h)


def normalize_generation(
    raw: dict[str, Any], settings: GenerationSettings, *, request_id: str = "configuration-check"
) -> GenerationRequest:
    if not isinstance(raw, dict):
        raise GenerationError("invalid_request")
    if set(raw) - WIRE_FIELDS:
        raise GenerationError("unsupported_field")
    if raw.get("response_format", "b64_json") != "b64_json":
        raise GenerationError("unsupported_response_format")
    plain = raw.get("prompt")
    enhanced = raw.get("enhanced_prompt")
    for field, text in (
        ("prompt", plain),
        ("enhanced_prompt", enhanced),
        ("negative_prompt", raw.get("negative_prompt", settings.negative_prompt)),
    ):
        if text is not None and (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > settings.max_prompt_characters
            or "\x00" in text
        ):
            too_long = isinstance(text, str) and len(text) > settings.max_prompt_characters
            raise GenerationError(
                "invalid_prompt",
                detail=limit_detail(
                    field, len(text), settings.max_prompt_characters, what="character limit"
                )
                if too_long
                else "",
            )
    if plain is None:
        raise GenerationError("invalid_prompt")
    selected = enhanced if enhanced is not None else plain
    size = raw.get("size", settings.size)
    width, height = parse_size(size)
    if width * height > settings.max_pixels:
        raise GenerationError(
            "size_geometry_unsupported",
            detail=limit_detail("size", width * height, settings.max_pixels, what="pixel limit"),
        )
    for side in (width, height):
        if side % settings.geometry_divisor() or not settings.min_side <= side <= settings.max_side:
            raise GenerationError(
                "size_geometry_unsupported",
                detail=f"size: side {side} requested; each side is a multiple of "
                f"{settings.geometry_divisor()} from {settings.min_side} to {settings.max_side}",
            )
    steps, seed, n = (
        raw.get(key, getattr(settings, key)) for key in ("num_inference_steps", "seed", "n")
    )
    for field, value, low, high in (
        ("num_inference_steps", steps, settings.min_steps, settings.max_steps),
        ("seed", seed, settings.seed_minimum(), settings.max_seed),
        ("n", n, 1, settings.max_n),
    ):
        if type(value) is not int or not low <= value <= high:
            raise GenerationError(
                "inference_setting_out_of_bounds",
                detail=""
                if type(value) is not int
                else limit_detail(field, value, low if value < low else high, what="bound"),
            )
    if seed + n - 1 > settings.max_seed:
        raise GenerationError(
            "inference_setting_out_of_bounds",
            detail=f"n: {n} requested from seed {seed}; the seeds end at {settings.max_seed}",
        )
    cfg = raw.get("true_cfg_scale", settings.true_cfg_scale)
    if type(cfg) not in (int, float) or not settings.min_cfg <= cfg <= settings.max_cfg:
        raise GenerationError(
            "inference_setting_out_of_bounds",
            detail=f"true_cfg_scale: bound {settings.min_cfg} to {settings.max_cfg}",
        )
    negative = raw.get("negative_prompt", settings.negative_prompt)
    if settings.guidance_policy() == "distilled" and (negative is not None or cfg != 1.0):
        raise GenerationError("runtime_field_unsupported")
    if settings.guidance_policy() == "true_cfg" and (cfg > 1.0) != (negative is not None):
        raise GenerationError("guidance_negative_prompt_ineffective")
    precision = raw.get("precision", settings.precision)
    if precision != settings.precision:
        # Precision is a loaded-service choice, never a per-request model reload.
        raise GenerationError("unsupported_precision")
    output = raw.get("output_format", settings.output_format)
    if output not in settings.output_formats:
        raise GenerationError("unsupported_output_format")
    return GenerationRequest(
        request_id=request_id,
        prompt=selected,
        plain_prompt_sha256=hashlib.sha256(plain.encode()).hexdigest(),
        enhanced_prompt_sha256=None
        if enhanced is None
        else hashlib.sha256(enhanced.encode()).hexdigest(),
        size=size,
        num_inference_steps=steps,
        true_cfg_scale=float(cfg),
        negative_prompt=negative,
        seed=seed,
        n=n,
        output_format=output,
        precision=precision,
        policy_sha256=settings.policy_digest(),
    )


def validate_normalized(request: GenerationRequest, settings: GenerationSettings) -> None:
    raw = request.model_dump(
        exclude={"request_id", "plain_prompt_sha256", "enhanced_prompt_sha256", "policy_sha256"}
    )
    normalized = normalize_generation(raw, settings, request_id=request.request_id)
    if (
        request.policy_sha256 != settings.policy_digest()
        or normalized.compatibility_key() != request.compatibility_key()
    ):
        raise GenerationError("generation_binding_mismatch")
    if (
        request.enhanced_prompt_sha256 is not None
        and request.enhanced_prompt_sha256 != hashlib.sha256(request.prompt.encode()).hexdigest()
    ):
        raise GenerationError("generation_binding_mismatch")
    if (
        request.enhanced_prompt_sha256 is None
        and request.plain_prompt_sha256 != hashlib.sha256(request.prompt.encode()).hexdigest()
    ):
        raise GenerationError("generation_binding_mismatch")


@dataclass(frozen=True, slots=True)
class GenerationCall:
    """One generator call of a split product request."""

    seed: int
    n: int


def plan_generation_calls(
    settings: GenerationSettings, n: int, seed: int | None = None
) -> tuple[GenerationCall, ...]:
    """Split a product ``n`` into calls of at most the generator's per-call ``max_n``.

    Seeds are consecutive across the calls in order (call i starts where call i-1 ended),
    so no seed repeats and the result matches ``effective_seeds = seed + i`` of a single
    larger call. The whole range must stay inside the generator's seed bounds.
    """

    first = settings.seed if seed is None else seed
    if (
        type(n) is not int
        or type(first) is not int
        or n < 1
        or first < settings.seed_minimum()
        or first + n - 1 > settings.max_seed
    ):
        raise GenerationError("inference_setting_out_of_bounds", 400)
    calls: list[GenerationCall] = []
    offset = 0
    while offset < n:
        size = min(settings.max_n, n - offset)
        calls.append(GenerationCall(first + offset, size))
        offset += size
    return tuple(calls)


def normalize_generation_calls(
    raw: dict[str, Any], settings: GenerationSettings, *, request_id: str
) -> tuple[GenerationRequest, ...]:
    """Normalize one service-route request whose ``n`` may exceed the per-call ``max_n``.

    ``n`` (absent: the policy default) is refused only above the route parser bound
    (decision 278). Up to ``max_n`` it is one unchanged request. Above, it is split by
    ``plan_generation_calls`` into consecutive-seed calls, each normalized exactly like a
    single request with request id ``<request_id>-<i>``, so every call is one the worker
    accepts; the whole seed range is checked before any call runs.
    """

    if not isinstance(raw, dict):
        raise GenerationError("invalid_request")
    n = raw.get("n", settings.n)
    if type(n) is not int or not 1 <= n <= ROUTE_N_PARSER_BOUND:
        raise GenerationError(
            "inference_setting_out_of_bounds",
            detail=limit_detail("n", n, ROUTE_N_PARSER_BOUND, what="request parser bound")
            if type(n) is int and n > ROUTE_N_PARSER_BOUND
            else "",
        )
    if n <= settings.max_n:
        return (normalize_generation(raw, settings, request_id=request_id),)
    calls = plan_generation_calls(settings, n, raw.get("seed", settings.seed))
    return tuple(
        normalize_generation(
            {**raw, "n": call.n, "seed": call.seed}, settings, request_id=f"{request_id}-{index}"
        )
        for index, call in enumerate(calls)
    )


def generation_calls_response(
    finished: Sequence[tuple[GenerationRequest, GenerationResult]],
    *,
    identity: dict[str, str],
    max_bytes: int,
) -> dict[str, Any]:
    """Return one Images body for the calls of one split request, ``data`` in seed order.

    One call returns its own response unchanged. Several calls are each checked by
    ``GenerationResult.validate_for`` (binding, count, seeds, image hashes); ``generation``
    keeps every call's record under ``calls`` and lists all image hashes and, when every
    call reports them, all seeds. A gap or overlap in the seeds is ``invalid_output``.
    """

    if not finished:
        raise GenerationError("invalid_output", 502)
    if len(finished) == 1:
        request, result = finished[0]
        return result.response(request, identity=identity, max_bytes=max_bytes)
    first = finished[0][0]
    expected = first.seed
    for request, result in finished:
        result.validate_for(request, identity=identity, max_bytes=max_bytes)
        if request.seed != expected:
            raise GenerationError("invalid_output", 502)
        expected += request.n
    results = [result for _, result in finished]
    generation: dict[str, Any] = {
        "identity": identity,
        "image_sha256s": [value for result in results for value in result.image_sha256s],
        "output_format": first.output_format,
        "size": first.size,
        "calls": [result.model_dump(mode="json", exclude={"images"}) for result in results],
    }
    if all(result.effective_seeds is not None for result in results):
        generation["effective_seeds"] = list(range(first.seed, expected))
    return {
        "created": int(time.time()),
        "data": [{"b64_json": value} for result in results for value in result.images],
        "generation": generation,
    }


def decode_image(value: object, request: GenerationRequest, *, max_bytes: int) -> bytes:
    if not isinstance(value, str) or len(value) > 4 * ((max_bytes + 2) // 3):
        raise GenerationError("invalid_output", 502)
    try:
        data = base64.b64decode(value, validate=True)
        if not 0 < len(data) <= max_bytes:
            raise ValueError
        with Image.open(io.BytesIO(data)) as image:
            if (
                image.size != request.dimensions
                or image.format != OUTPUT_TYPES[request.output_format]
            ):
                raise ValueError
            require_single_frame_image(data)
            image.load()
    except (ValueError, OSError, Image.DecompressionBombError) as error:
        raise GenerationError("invalid_output", 502) from error
    return data


def strict_generation_json(data: bytes) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate field")
            result[key] = value
        return result

    def reject_constant(_: str) -> Any:
        raise ValueError("nonfinite JSON")

    return loads_bounded(
        data,
        max_depth=MAX_STORED_JSON_DEPTH,
        object_pairs_hook=unique,
        parse_constant=reject_constant,
    )


async def read_generation_json(request: Any, *, max_bytes: int) -> dict[str, Any]:
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "application/json"
    ):
        raise GenerationError("json_required", 415)
    chunks = bytearray()
    async for part in request.stream():
        if len(chunks) + len(part) > max_bytes:
            raise GenerationError("request_too_large", 413)
        chunks.extend(part)

    try:
        raw = strict_generation_json(bytes(chunks))
        if not isinstance(raw, dict):
            raise ValueError
    except (ValueError, UnicodeError, RecursionError) as error:
        raise GenerationError("invalid_json") from error
    return raw


_SCOPE_ROOT_MODULES: Final = (
    "__init__",
    "image_generation",
    "image_generation_client",
    "editor_service",
    "editor_worker",
    "qwen21_editor",
    "managed_service_server",
    "external_openai_services",
)
# Node kinds with no descendant that can name a module: pruned from the closure traversal.
_PRUNED_NODE_TYPES: Final = frozenset({ast.Constant, ast.Name, ast.Load, ast.Store, ast.Del})
_SEQUENCE_NODE_TYPES: Final = frozenset({ast.List, ast.Tuple, ast.Set})


def _is_constant(node: object) -> TypeGuard[ast.Constant]:
    # ``ast.Constant`` has a Python-level ``__instancecheck__`` (deprecated Num/Str shims) that
    # made ``isinstance`` the dominant startup cost; ``ast.parse`` yields the exact class.
    return type(node) is ast.Constant


def _module_targets(tree: ast.AST) -> set[str]:
    """Names of package modules a parsed file imports, runs with ``-m`` or loads dynamically."""
    targets: set[str] = set()
    fields_of: dict[type[ast.AST], tuple[str, ...]] = {}
    stack: list[ast.AST] = [tree]
    while stack:
        node = stack.pop()
        kind = type(node)
        if kind in _PRUNED_NODE_TYPES:
            continue
        items: Sequence[ast.AST] = ()
        # ``kind`` is the exact class, so each cast below is a static narrowing only.
        if kind is ast.ImportFrom:
            import_from = cast(ast.ImportFrom, node)
            module = import_from.module or ""
            if (import_from.level == 1 and not module) or module == "image_correction":
                targets.update(alias.name for alias in import_from.names)
            elif import_from.level == 1:
                targets.add(module.split(".")[0])
            elif module.startswith("image_correction."):
                targets.add(module.split(".")[1])
        elif kind is ast.Import:
            targets.update(
                alias.name.split(".")[1]
                for alias in cast(ast.Import, node).names
                if alias.name.startswith("image_correction.")
            )
        elif kind is ast.Call:
            call = cast(ast.Call, node)
            items = call.args
            function = call.func
            method = (
                function.attr
                if isinstance(function, ast.Attribute)
                else getattr(function, "id", "")
            )
            if method in {"import_module", "__import__"} and items and _is_constant(items[0]):
                value = items[0].value
                if isinstance(value, str) and value.startswith("image_correction."):
                    targets.add(value.split(".")[1])
                elif isinstance(value, str) and value.startswith("."):
                    targets.add(value.lstrip(".").split(".")[0])
        elif kind in _SEQUENCE_NODE_TYPES:
            items = cast(ast.List | ast.Tuple | ast.Set, node).elts
        for index in range(len(items) - 1):
            flag = items[index]
            entry = items[index + 1]
            if (
                _is_constant(flag)
                and flag.value == "-m"
                and _is_constant(entry)
                and isinstance(entry.value, str)
            ):
                if entry.value == "image_correction":
                    targets.add("__main__")
                elif entry.value.startswith("image_correction."):
                    targets.add(entry.value.split(".")[1])
        fields = fields_of.get(kind)
        if fields is None:
            fields = fields_of[kind] = tuple(kind._fields)
        for field in fields:
            child = getattr(node, field, None)
            if isinstance(child, list):
                stack.extend(item for item in child if isinstance(item, ast.AST))
            elif isinstance(child, ast.AST):
                stack.append(child)
    return targets


def _closure_files(here: Path, roots: Sequence[str]) -> tuple[Path, ...]:
    modules = {path.stem for path in here.glob("*.py")}
    pending = list(roots)
    visited: set[str] = set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        path = here / (name + ".py")
        if not path.is_file():
            raise GenerationError("generation_scope_missing", 503)
        visited.add(name)
        pending.extend(
            _module_targets(ast.parse(path.read_text(encoding="utf-8-sig"))) & modules - visited
        )
    return tuple(here / (name + ".py") for name in sorted(visited))


def _walk_implementation_files() -> tuple[Path, ...]:
    """Full static/dynamic import and subprocess-entry closure, without exemptions."""
    return _closure_files(Path(__file__).parent, _SCOPE_ROOT_MODULES)


def _hash_implementation_files(files: Sequence[Path]) -> dict[str, str]:
    return {path.stem: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}


# Decision 449: the source scope (the import closure and its file hashes) is computed once per
# process. The running process executes the code it imported at startup, so this identity
# describes the code that serves; restart to pick up a source change. A failed walk (a
# missing file) caches nothing, so the next call fails again.
_SCOPE_LOCK: Final = threading.Lock()
_frozen_scope: tuple[tuple[Path, ...], dict[str, str]] | None = None


def _source_scope() -> tuple[tuple[Path, ...], dict[str, str]]:
    global _frozen_scope
    with _SCOPE_LOCK:
        if _frozen_scope is None:
            files = _walk_implementation_files()
            _frozen_scope = (files, _hash_implementation_files(files))
        return _frozen_scope


def freeze_source_scope() -> None:
    """Compute the scope now (idempotent), so a service hashes the code it starts with.

    A service entry point calls this before it serves or checks any evidence; a failed walk or
    read raises as ``implementation_digest`` does and caches nothing.
    """

    _source_scope()


def reset_source_scope_for_tests() -> None:
    """Test-only: drop the frozen scope so the next call recomputes it."""

    global _frozen_scope
    with _SCOPE_LOCK:
        _frozen_scope = None


def implementation_files() -> tuple[Path, ...]:
    return _source_scope()[0]


def implementation_digest() -> str:
    """Hash the closure's code (the source hashes frozen at startup)."""

    _, hashes = _source_scope()
    return json_digest(hashes)


def require_generation_evidence(
    root: Path,
    settings: GenerationSettings,
    identity: dict[str, str],
    *,
    deployment: dict[str, Any],
) -> dict[str, Any] | None:
    if settings.mode != "qualified":
        return None
    assert settings.evidence_path is not None
    try:
        path = resolve_project_path(
            root, settings.evidence_path, approved_directories={"runs"}, require_exists=True
        )
        with path.open("rb") as handle:
            data = handle.read((1 << 20) + 1)
        if len(data) > 1 << 20 or hashlib.sha256(data).hexdigest() != settings.evidence_sha256:
            raise ValueError
        report = strict_generation_json(data)
        if (
            not isinstance(report, dict)
            or set(report)
            != {
                "schema",
                "evidence_type",
                "identity",
                "policy_sha256",
                "implementation_sha256",
                "deployment",
                "supported_fields",
                "passed",
            }
            or report["schema"]
            != (
                FLUX_GENERATION_EVIDENCE
                if isinstance(settings, FluxGenerationSettings)
                else GENERATION_EVIDENCE
            )
            or report["evidence_type"] != "gpu_live"
            or report["passed"] is not True
            or report["identity"] != identity
            or report["policy_sha256"] != settings.policy_digest()
            or report["implementation_sha256"] != implementation_digest()
            or json_digest(report["deployment"]) != json_digest(deployment)
            or not isinstance(report["supported_fields"], list)
            or len(report["supported_fields"]) != len(set(report["supported_fields"]))
            or not set(report["supported_fields"]).issubset(WIRE_FIELDS)
        ):
            raise ValueError
    except (ValueError, OSError, TypeError, KeyError) as error:
        raise GenerationError("generation_evidence_invalid", 503) from error
    return report


def generation_batch_payload(requests: Any, generation: int) -> dict[str, Any]:
    from .editor_worker_protocol import MAX_BATCH_ITEMS, envelope

    if (
        not 1 <= len(requests) <= MAX_BATCH_ITEMS
        or len({r.request_id for r in requests}) != len(requests)
        or any(type(r) is not GenerationRequest for r in requests)
    ):
        raise GenerationError("invalid_generation_batch")
    return envelope(
        generation, "run_generation", requests=[r.model_dump(mode="json") for r in requests]
    )


def parse_generation_requests(
    payload: dict[str, Any], generation: int
) -> tuple[GenerationRequest, ...]:
    from .editor_worker_protocol import MAX_BATCH_ITEMS, check_envelope

    check_envelope(payload, generation, "run_generation", {"requests"})
    raw = payload["requests"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_BATCH_ITEMS:
        raise GenerationError("invalid_generation_batch")
    requests = tuple(
        validate_json_bounded(
            GenerationRequest, json.dumps(row, allow_nan=False), max_depth=MAX_STORED_JSON_DEPTH
        )
        for row in raw
    )
    if len({r.request_id for r in requests}) != len(requests):
        raise GenerationError("invalid_generation_batch")
    return requests


def recheck_generation_evidence(
    root: Path, settings: GenerationSettings, report: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Recheck pinned evidence bytes; source/runtime/deployment describe the loaded instance.

    Call off the event loop. Resolve containment again so path replacement cannot widen authority.
    """
    if settings.mode != "qualified":
        return None
    try:
        if report is None or settings.evidence_path is None:
            raise ValueError
        path = resolve_project_path(
            root, settings.evidence_path, approved_directories={"runs"}, require_exists=True
        )
        with path.open("rb") as handle:
            data = handle.read((1 << 20) + 1)
        if len(data) > 1 << 20 or hashlib.sha256(data).hexdigest() != settings.evidence_sha256:
            raise ValueError
    except (OSError, ValueError, TypeError):
        raise GenerationError("generation_evidence_invalid", 503) from None
    return report
