"""Reference-conditioned generation on the Images Edit wire, without a canvas (R3 GEN-WIRE).

N078 section 2: generation and editing are the same service idea; the only difference is
the added input images. ``POST /v1/images/edits`` with the declared extension field
``canvas=none`` selects the capability ``reference_generation``: ``image[]`` holds the
ordered references only (image 1..N), there is no source, no mask and no preservation
goal, ``size`` is required (both pipelines otherwise take geometry from a reference) and
the output geometry is exactly that size. Without the field the listener keeps its edit
semantics. Text-only generation stays on ``/v1/images/generations``.

This module owns the request and work-item models bound to the received reference bytes,
the strict form builder, the worker wire codec, the shared result encoder used by both
backends and the ``ReferenceGenerationClient``. The Diffusers pipelines share one
condition list across the whole batch (``pipeline_flux2_klein.py:763-811``,
``pipeline_qwenimage21.py:598-627``), so a request with references never shares a batch
with another request: the scheduler key is unique and the backends accept one item.

The module must not import ``config`` (``config`` imports it for the artifact-bound
constants below).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import io
import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self
from uuid import uuid4

from PIL import Image
from pydantic import Field, StrictBool, StrictInt, StrictStr, ValidationError, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
from image_correction.wait_limits import bounded_wait

from .contracts import ImageSize
from .editor_contracts import (
    MAX_REFERENCE_IMAGE_BYTES,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from .image_generation import (
    EXTENSION_FIELDS,
    OUTPUT_TYPES,
    SERVER_ERROR_CODES,
    FluxGenerationSettings,
    GenerationError,
    GenerationModel,
    GenerationRequest,
    GenerationResult,
    GenerationSettings,
    decode_image,
    normalize_generation,
    normalize_generation_calls,
    recheck_generation_evidence,
    require_generation_evidence,
    strict_generation_json,
)
from .image_headers import read_encoded_image_header, require_single_frame_image
from .images_edit_endpoint import (
    CANVAS_FIELD,
    IMAGES_EDIT_PATH,
    ImagesEditEndpointConfig,
    ImagesEditInputError,
    ImagesEditUpload,
    build_image_payload,
    parse_seed_text,
)

if TYPE_CHECKING:
    from .image_generation_client import GenerationClientSettings

# Artifact-bound: the Qwen-Image-2.1 model card documents up to ten input images. With no
# canvas there is no SOURCE, so all ten are references (``QWEN21_MAX_CONDITION_IMAGES`` is
# the Qwen ceiling; ``QWEN21_MAX_REFERENCE_IMAGES`` = 9 counts the SOURCE of an edit and
# stays for that path).
QWEN21_MAX_CONDITION_IMAGES = 10
# Protocol-bound parser and schema bound of the ordered reference list on this wire: the
# largest list any listener or client block may declare. It is not a model limit. The
# FLUX.2 Klein limit is configuration (decision 229, R-235): the committed profiles keep
# four, the number the BFL Klein guide documents ("up to four reference images", N018 and
# N072), and the pinned Diffusers pipeline has no count cap, only a per-image area cap
# (``pipeline_flux2_klein.py:766-782``). A value above what the model vendor documents is
# the operator's choice and is reported with its configured value, never as qualified at
# the documented one.
REFERENCE_WIRE_MAX_IMAGES = QWEN21_MAX_CONDITION_IMAGES
# Protocol-bound: per-axis bound of a reference binding, the same bound as the editor
# image descriptor (``editor_contracts.ImageDescriptor``).
REFERENCE_MAX_SIDE = 32_768
# Protocol-bound parser limits of the pixel budgets: one image, and the whole ordered list.
REFERENCE_IMAGE_PIXELS_LIMIT = 67_108_864
REFERENCE_TOTAL_PIXELS_LIMIT = REFERENCE_WIRE_MAX_IMAGES * REFERENCE_IMAGE_PIXELS_LIMIT
# Protocol-bound capability name and declared extension value of the wire contract.
REFERENCE_GENERATION_CAPABILITY = "reference_generation"
CANVAS_NONE = "none"
# Protocol-bound frame kind of the private worker wire.
REFERENCE_RUN_KIND = "run_reference_generation"
# Protocol-bound text fields of a canvas-declared form (``canvas`` itself is checked first).
_REFERENCE_TEXT_FIELDS = frozenset(
    {"prompt", "model", "n", "size", "seed", "response_format", "output_format", "stream"}
)
# Protocol-bound: the ``n`` text grammar, the same six digits as the Images Edit form
# (``ROUTE_N_PARSER_BOUND``); not a product maximum (decision 278).
_N_TEXT = re.compile(r"[1-9][0-9]{0,5}")
_FILENAME_SUFFIX = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
# Protocol-bound vocabulary of fixed error codes the canvas-declared route can add to the
# generation vocabulary; the client keeps only these codes from a server error.
REFERENCE_ERROR_CODES = frozenset(
    {
        "canvas_unsupported",
        "duplicate_field",
        "image_media_type_mismatch",
        "image_not_single_frame",
        "invalid_content_type",
        "invalid_image",
        "invalid_image_part",
        "invalid_multipart",
        "invalid_text_part",
        "mask_unsupported",
        "n_invalid",
        "part_too_large",
        "prompt_required",
        "prompt_too_large",
        "response_format_unsupported",
        "seed_invalid",
        "size_required",
        "stream_unsupported",
    }
)
REFERENCE_CLIENT_CODES = SERVER_ERROR_CODES | REFERENCE_ERROR_CODES


class ReferenceBinding(GenerationModel):
    """Hash, media type and geometry of one received reference, in wire order."""

    position: StrictInt = Field(ge=1, le=REFERENCE_WIRE_MAX_IMAGES)
    sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    width: StrictInt = Field(ge=1, le=REFERENCE_MAX_SIDE)
    height: StrictInt = Field(ge=1, le=REFERENCE_MAX_SIDE)
    byte_count: StrictInt = Field(ge=1, le=MAX_REFERENCE_IMAGE_BYTES)


class ReferenceGenerationRequest(GenerationRequest):
    """A generation request bound to its ordered reference set.

    ``digest`` covers the references, so a result is accepted only for the exact ordered
    images that were sent. It is a ``GenerationRequest`` for the shared result and image
    checks, but every text-only entry point refuses it (``extra="forbid"`` on the base
    rejects the ``references`` field when it is revalidated as a text request).
    """

    references: tuple[ReferenceBinding, ...] = Field(
        min_length=1, max_length=REFERENCE_WIRE_MAX_IMAGES
    )

    @model_validator(mode="after")
    def ordered_positions(self) -> Self:
        if [item.position for item in self.references] != list(range(1, len(self.references) + 1)):
            raise ValueError("reference positions must run consecutively from 1")
        return self

    def text_request(self) -> GenerationRequest:
        """Return the unchanged text-generation projection used for policy validation."""

        return GenerationRequest.model_validate(
            {name: getattr(self, name) for name in GenerationRequest.model_fields}
        )

    def compatibility_key(self) -> tuple[object, ...]:
        return (
            *super().compatibility_key(),
            REFERENCE_GENERATION_CAPABILITY,
            tuple(item.sha256 for item in self.references),
        )


@dataclass(frozen=True, slots=True)
class ReferenceGenerationLimits:
    """Backend-side bounds of the capability, derived from the validated listener block.

    The managed worker receives them at launch next to, not inside, the backend
    configuration, so the capability never changes an edit or text-generation evidence
    digest. A backend built without them refuses ``canvas=none`` as disabled.
    """

    max_images: int
    max_total_pixels: int

    def __post_init__(self) -> None:
        if (
            type(self.max_images) is not int
            or not 1 <= self.max_images <= REFERENCE_WIRE_MAX_IMAGES
            or type(self.max_total_pixels) is not int
            or not 1 <= self.max_total_pixels <= REFERENCE_TOTAL_PIXELS_LIMIT
        ):
            raise ValueError("reference generation limits are invalid")

    def require(self, bindings: Sequence[ReferenceBinding]) -> None:
        """Refuse, never truncate, an ordered reference list outside the limits."""

        if not 1 <= len(bindings) <= self.max_images:
            raise GenerationError("reference_limit_exceeded")
        if sum(item.width * item.height for item in bindings) > self.max_total_pixels:
            raise GenerationError("reference_pixel_budget_exceeded")

    def to_wire(self) -> dict[str, int]:
        return {"max_images": self.max_images, "max_total_pixels": self.max_total_pixels}

    @classmethod
    def from_wire(cls, value: Any) -> Self:
        if not isinstance(value, dict) or set(value) != {"max_images", "max_total_pixels"}:
            raise ValueError("reference generation limits are invalid")
        return cls(max_images=value["max_images"], max_total_pixels=value["max_total_pixels"])


def require_reference_payloads(
    request: ReferenceGenerationRequest, payloads: Sequence[ImagePayload]
) -> None:
    """Require the received image bytes to be exactly the bound, ordered references."""

    if len(payloads) != len(request.references):
        raise GenerationError("generation_binding_mismatch")
    for binding, payload in zip(request.references, payloads, strict=True):
        if not isinstance(payload, ImagePayload):
            raise GenerationError("generation_binding_mismatch")
        descriptor = payload.descriptor
        if (
            descriptor.role is not ImageRole.REFERENCE
            or descriptor.sha256 != binding.sha256
            or descriptor.media_type.value != binding.media_type
            or (descriptor.size.width, descriptor.size.height) != (binding.width, binding.height)
            or descriptor.byte_count != binding.byte_count
        ):
            raise GenerationError("generation_binding_mismatch")


@dataclass(frozen=True, slots=True)
class ReferenceGenerationWorkItem:
    """One admitted reference-conditioned request with its ordered reference bytes."""

    request: ReferenceGenerationRequest
    references: tuple[ImagePayload, ...]
    deadline_monotonic: float
    admitted_monotonic: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.request, ReferenceGenerationRequest) or not math.isfinite(
            self.deadline_monotonic
        ):
            raise GenerationError("invalid_generation_work_item")
        if self.admitted_monotonic is not None and not math.isfinite(self.admitted_monotonic):
            raise GenerationError("invalid_generation_work_item")
        require_reference_payloads(self.request, self.references)


def build_reference_generation_calls(
    upload: ImagesEditUpload,
    *,
    model_id: str,
    settings: GenerationSettings,
    config: ImagesEditEndpointConfig,
    max_reference_images: int,
    max_total_pixels: int,
    max_image_pixels: int,
    request_id: str,
) -> tuple[tuple[ReferenceGenerationRequest, ...], tuple[ImagePayload, ...]]:
    """Validate one ``canvas=none`` upload against the listener and bind its references.

    Fail-closed allowlist: only the named text fields are accepted, ``canvas`` must be
    exactly ``none``, there is no mask or ``strength``, ``size`` is required and the
    reference count and the total reference pixels are refused, never truncated, above
    the listener limits. ``n`` above the per-call ``max_n`` is split into consecutive-seed
    calls (``normalize_generation_calls``, decision 278); every call binds the same
    ordered references.
    """

    fields = upload.fields
    if fields.get(CANVAS_FIELD) != CANVAS_NONE:
        raise ImagesEditInputError("canvas_unsupported")
    if set(fields) - _REFERENCE_TEXT_FIELDS - {CANVAS_FIELD}:
        raise ImagesEditInputError("unsupported_field")
    if upload.mask is not None:
        raise ImagesEditInputError("mask_unsupported")
    prompt = fields.get("prompt")
    if prompt is None or not prompt.strip() or "\x00" in prompt:
        raise ImagesEditInputError("prompt_required")
    if fields.get("model") != model_id:
        raise ImagesEditInputError("model_mismatch")
    if fields.get("response_format", "b64_json") != "b64_json":
        raise ImagesEditInputError("response_format_unsupported")
    if fields.get("stream", "false") != "false":
        raise ImagesEditInputError("stream_unsupported")
    size = fields.get("size")
    if size is None:
        raise ImagesEditInputError("size_required")
    raw: dict[str, Any] = {"prompt": prompt, "size": size}
    if "n" in fields:
        if _N_TEXT.fullmatch(fields["n"]) is None:
            raise ImagesEditInputError("n_invalid")
        raw["n"] = int(fields["n"])
    if "seed" in fields:
        if "seed" not in config.extension_fields:
            raise ImagesEditInputError("unsupported_field")
        raw["seed"] = parse_seed_text(fields["seed"])
    if "output_format" in fields:
        raw["output_format"] = fields["output_format"]
    if not 1 <= len(upload.images) <= max_reference_images:
        raise ImagesEditInputError("reference_limit_exceeded")
    payloads = tuple(
        build_image_payload(
            data,
            media=media,
            image_id=f"reference-generation-{position}",
            role=ImageRole.REFERENCE,
            max_image_pixels=max_image_pixels,
        )
        for position, (media, data) in enumerate(upload.images, start=1)
    )
    if (
        sum(item.descriptor.size.width * item.descriptor.size.height for item in payloads)
        > max_total_pixels
    ):
        raise ImagesEditInputError("reference_pixel_budget_exceeded")
    bindings = reference_bindings(payloads)
    calls = tuple(
        ReferenceGenerationRequest(**text.model_dump(), references=bindings)
        for text in normalize_generation_calls(raw, settings, request_id=request_id)
    )
    return calls, payloads


def reference_bindings(payloads: Sequence[ImagePayload]) -> tuple[ReferenceBinding, ...]:
    return tuple(
        ReferenceBinding(
            position=position,
            sha256=payload.descriptor.sha256,
            media_type=payload.descriptor.media_type.value,
            width=payload.descriptor.size.width,
            height=payload.descriptor.size.height,
            byte_count=payload.descriptor.byte_count,
        )
        for position, payload in enumerate(payloads, start=1)
    )


def reference_generation_advertisement(
    settings: Any, generation: GenerationSettings | None
) -> dict[str, Any]:
    """Return the non-sensitive ``service-info`` description of the capability.

    The configured limits are reported as configured (never as a documented model limit),
    so a consumer sees which limit a run was admitted under.
    """

    return {
        "capability": REFERENCE_GENERATION_CAPABILITY,
        "enabled": bool(settings.enabled),
        "path": IMAGES_EDIT_PATH,
        "declared_extension": {CANVAS_FIELD: CANVAS_NONE},
        "max_reference_images": settings.max_reference_images,
        "max_total_pixels": settings.max_total_pixels,
        "generation_mode": None if generation is None else generation.mode,
    }


def build_generation_result(
    request: GenerationRequest,
    images: Sequence[Image.Image],
    *,
    policy: GenerationSettings,
    identity: dict[str, str],
    max_output_bytes: int,
    effective_seeds: bool,
) -> GenerationResult:
    """Encode one request's output images with the listener's encoder policy."""

    if policy.encoding is None:
        raise GenerationError("generation_encoder_not_configured", 503)
    if len(images) != request.n:
        raise GenerationError("invalid_output", 502)
    encoded: list[bytes] = []
    for image in images:
        buffer = io.BytesIO()
        image.save(
            buffer,
            format=OUTPUT_TYPES[request.output_format],
            **policy.encoding.parameters(request.output_format),
        )
        data = buffer.getvalue()
        if not 0 < len(data) <= max_output_bytes:
            raise GenerationError("invalid_output", 502)
        encoded.append(data)
    return GenerationResult(
        effective_seeds=tuple(request.seed + i for i in range(request.n))
        if effective_seeds
        else None,
        request_id=request.request_id,
        request_sha256=request.digest,
        identity=identity,
        images=tuple(base64.b64encode(data).decode("ascii") for data in encoded),
        image_sha256s=tuple(hashlib.sha256(data).hexdigest() for data in encoded),
        output_format=request.output_format,
        size=request.size,
    )


def reference_batch_payload(
    items: Sequence[ReferenceGenerationWorkItem], generation: int
) -> dict[str, Any]:
    """Return the private worker frame: each request with its ordered Base64 references."""

    from .editor_worker_protocol import MAX_BATCH_ITEMS, envelope

    if not 1 <= len(items) <= MAX_BATCH_ITEMS or len(
        {item.request.request_id for item in items}
    ) != len(items):
        raise GenerationError("invalid_generation_batch")
    return envelope(
        generation,
        REFERENCE_RUN_KIND,
        requests=[
            {
                "request": item.request.model_dump(mode="json"),
                "images": [
                    base64.b64encode(payload.data).decode("ascii") for payload in item.references
                ],
            }
            for item in items
        ],
    )


def parse_reference_requests(
    payload: dict[str, Any],
    generation: int,
    *,
    max_image_bytes: int,
    max_request_body_bytes: int,
) -> tuple[tuple[ReferenceGenerationRequest, tuple[ImagePayload, ...]], ...]:
    """Decode a worker frame into requests bound to their exact reference bytes.

    Fail-closed: exact keys, unique request IDs, one Base64 image per binding, every image
    within its byte bound and its hash, media type, size and byte count equal to the
    binding (``ImagePayload`` validates the bytes against the descriptor).
    """

    from .editor_worker_protocol import MAX_BATCH_ITEMS, check_envelope

    check_envelope(payload, generation, REFERENCE_RUN_KIND, {"requests"})
    rows = payload["requests"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BATCH_ITEMS:
        raise GenerationError("invalid_generation_batch")
    parsed: list[tuple[ReferenceGenerationRequest, tuple[ImagePayload, ...]]] = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"request", "images"}:
            raise GenerationError("invalid_generation_batch")
        encoded = row["images"]
        if not isinstance(encoded, list) or not all(isinstance(value, str) for value in encoded):
            raise GenerationError("invalid_generation_batch")
        try:
            request = validate_json_bounded(
                ReferenceGenerationRequest,
                json.dumps(row["request"], allow_nan=False),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            if len(encoded) != len(request.references):
                raise ValueError("reference image count differs from its bindings")
            images: list[ImagePayload] = []
            total = 0
            for binding, text in zip(request.references, encoded, strict=True):
                if len(text) > 4 * ((max_image_bytes + 2) // 3):
                    raise ValueError("reference image exceeds its bound")
                data = base64.b64decode(text, validate=True)
                total += len(data)
                if not 0 < len(data) <= max_image_bytes or total > max_request_body_bytes:
                    raise ValueError("reference image exceeds its bound")
                images.append(
                    ImagePayload(
                        descriptor=ImageDescriptor(
                            image_id=f"reference-generation-{binding.position}",
                            role=ImageRole.REFERENCE,
                            sha256=binding.sha256,
                            media_type=ImageMediaType(binding.media_type),
                            size=ImageSize(width=binding.width, height=binding.height),
                            byte_count=binding.byte_count,
                        ),
                        data=data,
                    )
                )
        except (ValidationError, ValueError, TypeError, binascii.Error):
            raise GenerationError("invalid_generation_batch") from None
        parsed.append((request, tuple(images)))
    if len({request.request_id for request, _ in parsed}) != len(parsed):
        raise GenerationError("invalid_generation_batch")
    return tuple(parsed)


class ReferenceGenerationClientSettings(GenerationModel):
    """Per-endpoint switch and recorded limits of the capability (config flag plus limit).

    ``enabled`` is the qualification flag: an external SGLang Diffusion or vLLM-Omni
    endpoint advertises the capability only after its reference limit was recorded here
    (the vLLM-Omni Klein runtime documents four input images, N078); the committed
    profiles keep it off until a live qualification. Every value is required.
    ``max_reference_images`` is the configured limit (the operator may set it above what
    a vendor documents); the result reports the configured value it was admitted under.
    """

    enabled: StrictBool
    max_reference_images: StrictInt = Field(ge=1, le=REFERENCE_WIRE_MAX_IMAGES)
    max_reference_bytes: StrictInt = Field(ge=1, le=MAX_REFERENCE_IMAGE_BYTES)
    max_reference_pixels: StrictInt = Field(ge=1, le=REFERENCE_IMAGE_PIXELS_LIMIT)
    max_total_pixels: StrictInt = Field(ge=1, le=REFERENCE_TOTAL_PIXELS_LIMIT)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: Any) -> Any:
        if isinstance(value, dict) and set(cls.model_fields).difference(value):
            raise ValueError("reference generation client settings must declare every setting")
        return value


@dataclass(frozen=True, slots=True)
class _PreparedReference:
    filename: str
    data: bytes
    media_type: str


class ReferenceGenerationClient:
    """Bounded client of the Images Edit ``reference_generation`` capability.

    Uploads the real encoded bytes of every reference in order, binds provider, runtime
    and model identity from the validated settings and, for the managed runtime, verifies
    the server receipt against the exact ordered reference set. The OpenAI SDK
    (``images.with_streaming_response.edit``, openai 3.13.0) is the only transport; tests
    inject a double at that boundary only.
    """

    def __init__(
        self,
        settings: GenerationClientSettings,
        root: Path,
        credential_provider: Any,
        *,
        transport: Any = None,
        ca_bundle: Path | None = None,
    ) -> None:
        block = settings.reference_generation
        if block is None or not block.enabled:
            raise GenerationError("reference_generation_unavailable", 503)
        if settings.request.mode == "disabled":
            raise GenerationError("generation_disabled", 503)
        self._settings = settings.model_copy(deep=True)
        settings = self._settings
        assert settings.reference_generation is not None
        self._block = settings.reference_generation
        self.root = root
        self._evidence = require_generation_evidence(
            root, settings.request, settings.identity, deployment=settings.deployment()
        )
        self._transport = transport
        self._client: Any = None
        self._condition = asyncio.Condition()
        self._closed = False
        self._active = 0
        self._idle = asyncio.Event()
        self._idle.set()
        if transport is None:
            self._client = _openai_client(settings, credential_provider, ca_bundle)

    @classmethod
    def from_resolved(
        cls, resolved: Any, *, generator_id: str | None = None
    ) -> ReferenceGenerationClient:
        """Build the reference client of one registered generator (the profile default when
        unnamed). An unknown, disabled or capability-less generator is refused; there is no
        fallback to another generator."""

        from .config import (
            ResolvedRuntimeSettings,
            outbound_ca_forbidden_secret_root,
            project_service_secret_loader,
        )
        from .generation_registry import GeneratorSettings
        from .outbound_tls import resolve_ca_bundle
        from .qwen_client import ProjectSecretCredentialProvider

        if (
            not isinstance(resolved, ResolvedRuntimeSettings)
            or resolved.settings.generation_pipeline is None
        ):
            raise GenerationError("generation_not_configured", 503)
        _, generator = resolved.settings.generation_pipeline.select_generator(generator_id)
        if not isinstance(generator, GeneratorSettings):
            raise GenerationError("generator_kind_unsupported", 503)
        settings = generator.client
        assert settings is not None  # An enabled generator always defines its client.
        loader = project_service_secret_loader(resolved)
        credential = (
            (lambda: "loopback-generation-placeholder")
            if settings.service_api_key_file is None
            else ProjectSecretCredentialProvider(loader, settings.service_api_key_file, resolved)
        )
        ca = resolve_ca_bundle(
            resolved.project_paths,
            settings.tls_ca_bundle_file,
            forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
        )
        return cls(settings, resolved.project_paths.root, credential, ca_bundle=ca)

    @property
    def capability(self) -> str:
        return REFERENCE_GENERATION_CAPABILITY

    @property
    def max_reference_images(self) -> int:
        return self._block.max_reference_images

    def _prepare(
        self, references: Sequence[bytes]
    ) -> tuple[tuple[_PreparedReference, ...], tuple[ReferenceBinding, ...]]:
        """Validate every reference before admission; over-limit is refused, never cut."""

        if not isinstance(references, Sequence) or isinstance(references, (bytes, str)):
            raise GenerationError("invalid_request")
        if not 1 <= len(references) <= self._block.max_reference_images:
            raise GenerationError("reference_limit_exceeded")
        prepared: list[_PreparedReference] = []
        bindings: list[ReferenceBinding] = []
        for position, data in enumerate(references, start=1):
            if not isinstance(data, bytes) or not 0 < len(data) <= self._block.max_reference_bytes:
                raise GenerationError("invalid_image")
            try:
                header = read_encoded_image_header(
                    data, max_image_pixels=self._block.max_reference_pixels
                )
                require_single_frame_image(data)
            except ValueError:
                raise GenerationError("invalid_image") from None
            if header.media_type not in _FILENAME_SUFFIX:
                raise GenerationError("invalid_image")
            prepared.append(
                _PreparedReference(
                    filename=f"{position:03d}-reference.{_FILENAME_SUFFIX[header.media_type]}",
                    data=data,
                    media_type=header.media_type,
                )
            )
            bindings.append(
                ReferenceBinding(
                    position=position,
                    sha256=hashlib.sha256(data).hexdigest(),
                    media_type=header.media_type,  # type: ignore[arg-type]
                    width=header.width,
                    height=header.height,
                    byte_count=len(data),
                )
            )
        if sum(item.width * item.height for item in bindings) > self._block.max_total_pixels:
            raise GenerationError("reference_pixel_budget_exceeded")
        return tuple(prepared), tuple(bindings)

    def _request(
        self, prompt: str, fields: dict[str, Any], bindings: tuple[ReferenceBinding, ...]
    ) -> ReferenceGenerationRequest:
        allowed = {"size", "n", "seed", "output_format"}
        if set(fields) - allowed:
            raise GenerationError("unsupported_field", param=sorted(set(fields) - allowed)[0])
        if "size" not in fields:
            # Both pipelines otherwise derive geometry from a reference (N078 section 2).
            raise GenerationError("size_required", param="size")
        text = normalize_generation(
            {"prompt": prompt, **fields}, self._settings.request, request_id=uuid4().hex
        )
        return ReferenceGenerationRequest(**text.model_dump(), references=bindings)

    async def generate(
        self, prompt: str, references: Sequence[bytes], **fields: Any
    ) -> dict[str, Any]:
        prepared, bindings = self._prepare(references)
        request = self._request(prompt, fields, bindings)
        deadline = asyncio.get_running_loop().time() + self._settings.request_timeout_seconds
        async with self._condition:
            if self._closed:
                raise GenerationError("client_closed", 503)
            if self._active >= self._settings.max_concurrent_requests:
                raise GenerationError("overloaded", 429)
            self._active += 1
            self._idle.clear()
        try:
            async with asyncio.timeout_at(deadline):
                return await self._generate_admitted(request, prepared, deadline=deadline)
        except TimeoutError:
            raise GenerationError("deadline_exceeded", 504) from None
        finally:
            self._active -= 1
            if self._active == 0:
                self._idle.set()

    def _extension(
        self, request: ReferenceGenerationRequest, evidence: dict[str, Any] | None
    ) -> dict[str, Any]:
        settings = self._settings
        if settings.runtime == "managed_weellm":
            # The managed listener owns steps, guidance and precision; its receipt digest
            # fails a client whose policy differs.
            if evidence is not None and "seed" not in evidence["supported_fields"]:
                raise GenerationError("runtime_field_unsupported", param="seed")
            return {"seed": request.seed, CANVAS_FIELD: CANVAS_NONE}
        # External runtimes have no source/reference split at the HTTP level (N030): all
        # ``image[]`` parts are one ordered conditioning list and no declared field is sent.
        fixed = set(settings.server_fixed_fields)
        changed_fixed = {
            key for key in fixed if getattr(request, key) != getattr(settings.request, key)
        }
        active = {key for key in EXTENSION_FIELDS if getattr(request, key) is not None}
        sent = active - fixed
        missing = changed_fixed | (sent - set(settings.extension_map))
        if evidence is not None:
            missing |= sent - set(evidence["supported_fields"])
        if missing:
            raise GenerationError("runtime_field_unsupported", param=sorted(missing)[0])
        return {settings.extension_map[key]: getattr(request, key) for key in sent}

    async def _generate_admitted(
        self,
        request: ReferenceGenerationRequest,
        prepared: tuple[_PreparedReference, ...],
        *,
        deadline: float,
    ) -> dict[str, Any]:
        settings = self._settings
        evidence = None
        try:
            async with asyncio.timeout_at(deadline):
                evidence = await asyncio.to_thread(
                    recheck_generation_evidence, self.root, settings.request, self._evidence
                )
        except TimeoutError:
            raise GenerationError("deadline_exceeded", 504) from None
        extension = self._extension(request, evidence)
        body: dict[str, Any] = {
            "image": [(item.filename, item.data, item.media_type) for item in prepared],
            "prompt": request.prompt,
            "model": settings.identity["model"],
            "size": request.size,
            "n": request.n,
            "output_format": request.output_format,
            "response_format": "b64_json",
            "stream": False,
        }
        failure: str | None = None
        failure_status = 502
        try:
            async with asyncio.timeout_at(deadline):
                if self._transport is not None:
                    response = await self._transport.edit(**body, extra_body=extension)
                    data = (
                        response
                        if isinstance(response, bytes)
                        else json.dumps(response, allow_nan=False).encode()
                    )
                else:
                    chunks = bytearray()
                    async with self._client.images.with_streaming_response.edit(
                        **body, extra_body=extension
                    ) as exchange:
                        async for chunk in exchange.iter_bytes():
                            if len(chunks) + len(chunk) > settings.max_response_bytes:
                                raise GenerationError("response_too_large", 502)
                            chunks.extend(chunk)
                    data = bytes(chunks)
                if len(data) > settings.max_response_bytes:
                    raise GenerationError("response_too_large", 502)
                decoded = strict_generation_json(data)
                if (
                    not isinstance(decoded, dict)
                    or type(decoded.get("created")) is not int
                    or decoded["created"] < 0
                    or not isinstance(decoded.get("data"), list)
                    or len(decoded["data"]) != request.n
                ):
                    raise GenerationError("invalid_output", 502)
                images = tuple(
                    decode_image(
                        row.get("b64_json"), request, max_bytes=settings.max_candidate_bytes
                    )
                    for row in decoded["data"]
                    if isinstance(row, dict) and row.get("url") is None
                )
                if len(images) != request.n:
                    raise GenerationError("invalid_output", 502)
                receipt_verified = settings.runtime == "managed_weellm"
                if receipt_verified:
                    self._verify_receipt(request, decoded)
                if asyncio.get_running_loop().time() >= deadline:
                    raise GenerationError("deadline_exceeded", 504)
                return {
                    "capability": REFERENCE_GENERATION_CAPABILITY,
                    "request": request.model_dump(mode="json"),
                    "identity": dict(settings.identity),
                    "images": images,
                    "image_sha256s": tuple(hashlib.sha256(image).hexdigest() for image in images),
                    "reference_sha256s": tuple(item.sha256 for item in request.references),
                    # The limits the run was admitted under, as configured: a count above
                    # what a vendor documents is never reported as qualified at that one.
                    "configured_max_reference_images": self._block.max_reference_images,
                    "configured_max_total_pixels": self._block.max_total_pixels,
                    "receipt_verified": receipt_verified,
                    # The generation policy evidence does not cover this capability; the
                    # capability itself has no live qualification record yet.
                    "generation_policy_qualified": evidence is not None,
                    "capability_live_qualified": False,
                    "quality_acceptance": "not_evaluated",
                }
        except GenerationError:
            raise
        except TimeoutError:
            failure, failure_status = "deadline_exceeded", 504
        except Exception as error:
            # Only fixed, known API codes survive an SDK status error.
            error_body = getattr(error, "body", None)
            status = getattr(error, "status_code", None)
            payload = error_body.get("error", error_body) if isinstance(error_body, dict) else None
            code = payload.get("code") if isinstance(payload, dict) else None
            if (
                isinstance(code, str)
                and code in REFERENCE_CLIENT_CODES
                and type(status) is int
                and 400 <= status <= 599
            ):
                failure, failure_status = code, status
            else:
                failure = "generation_transport_failed"
        raise GenerationError(failure or "generation_transport_failed", failure_status)

    def _verify_receipt(self, request: ReferenceGenerationRequest, decoded: dict[str, Any]) -> None:
        """Bind the managed receipt to the exact ordered references that were uploaded."""

        receipt = decoded.get("generation")
        if not isinstance(receipt, dict):
            raise GenerationError("generation_binding_mismatch", 502)
        try:
            # The server owns the request ID; every other field is client-bound, so the
            # digest also binds the reference hashes and their order.
            server_request = request.model_copy(update={"request_id": receipt.get("request_id")})
            result = validate_json_bounded(
                GenerationResult,
                json.dumps(
                    {**receipt, "images": [row["b64_json"] for row in decoded["data"]]},
                    allow_nan=False,
                ),
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            result.validate_for(
                server_request,
                identity=self._settings.identity,
                max_bytes=self._settings.max_candidate_bytes,
            )
            if isinstance(self._settings.request, FluxGenerationSettings) and (
                result.effective_seeds != tuple(request.seed + i for i in range(request.n))
            ):
                raise GenerationError("generation_binding_mismatch", 502)
        except (ValidationError, ValueError, TypeError, KeyError) as error:
            if isinstance(error, GenerationError):
                raise
            raise GenerationError("generation_binding_mismatch", 502) from None

    async def close(self) -> None:
        async with self._condition:
            self._closed = True
        await self._idle.wait()
        if self._client is not None:
            await self._client.close()
        elif self._transport is not None and callable(getattr(self._transport, "close", None)):
            await self._transport.close()

    async def __aenter__(self) -> ReferenceGenerationClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()


def _openai_client(
    settings: GenerationClientSettings, credential_provider: Any, ca_bundle: Path | None
) -> Any:
    """Build the OpenAI 3.13.0 client with redirects, retries and ambient config disabled."""

    import openai

    from .image_generation_client import _bounded_async_transport
    from .openai_images_editor import _load_validated_credential
    from .openai_transport_safety import reject_ambient_openai_configuration
    from .outbound_tls import client_verify

    if openai.__version__ != "3.13.0":
        raise GenerationError("unsupported_sdk", 503)
    reject_ambient_openai_configuration()
    import httpx2

    credential = _load_validated_credential(credential_provider)
    boundary = _bounded_async_transport(
        httpx2,
        httpx2.AsyncHTTPTransport(verify=client_verify(ca_bundle), trust_env=False),
        credential,
        settings.max_response_bytes,
        codes=REFERENCE_CLIENT_CODES,
    )
    return openai.AsyncOpenAI(
        api_key=credential,
        admin_api_key="",
        organization="",
        project="",
        webhook_secret="",
        base_url=settings.base_url,
        max_retries=0,
        timeout=bounded_wait(settings.request_timeout_seconds),
        default_headers={"Accept-Encoding": "identity"},
        default_query={},
        http_client=openai.DefaultAsyncHttpxClient(
            follow_redirects=False, trust_env=False, transport=boundary
        ),
    )
