"""OpenAI Images Edit wire handling for a managed ``editor-serve`` (R2 WP12-A2).

The correction pipeline reaches every managed local editor (SDXL, FLUX.2 Klein and
Qwen-Image-2.1) through ``POST /v1/images/edits``, the same OpenAI-compatible protocol it
uses for external vLLM-Omni and SGLang Diffusion servers. This module owns the bounded
multipart parser, the strict mask decoding for each declared route encoding, and the
synthesis of the internal ``EditRequest``. The route handler itself lives in
``editor_service.create_editor_app`` so both endpoints share one admission gate, one
deadline and one error mapping.

The Images Edit protocol carries one prompt, ordered images and an optional mask. The
structured requirement, preservation, region and edit bindings that ``EditRequest``
requires are therefore protocol-bound placeholders; the backend uses the received prompt
verbatim through ``EditRequest.transport_prompt``.

``n`` has no product maximum (decision 278). No editor backend takes a multi-candidate
edit, so ``n > 1`` is a bounded loop of single edits with consecutive seeds from one
request (R3-FIX-282-B D3); the edit deadline bounds the work and the body is never partial.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import secrets
import time
import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from PIL import Image
from starlette.requests import Request

from .contracts import ImageSize
from .editor_contracts import (
    MAX_TRANSPORT_PROMPT,
    CanvasMode,
    CanvasRequest,
    EditBinding,
    EditorCapabilities,
    EditorReferenceBinding,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from .image_generation import limit_detail
from .image_headers import (
    ImageFrameError,
    read_encoded_image_header,
    read_png_structure,
    require_single_frame_image,
)
from .masking import MaskValidationError, validate_mask_png
from .qwen_condition_size import QwenGeometryTransport
from .references import ReferenceRole

IMAGES_EDIT_PATH = "/v1/images/edits"
ImagesEditMaskEncoding = Literal["openai_alpha", "binary", "none"]

# Protocol-bound wire constants of the OpenAI Images Edit multipart form.
_BOUNDARY = re.compile(rb"[0-9A-Za-z'()+_,./:=?-]{1,70}")
_FILENAME = re.compile(rb"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_IMAGE_FIELDS = frozenset({"image", "image[]"})
_STANDARD_TEXT_FIELDS = frozenset(
    {"prompt", "model", "n", "size", "response_format", "output_format", "stream"}
)
_EXTENSION_TEXT_FIELDS = frozenset({"seed", "strength"})
# Protocol-bound declared extension field of R3 GEN-WIRE: ``canvas=none`` selects the
# ``reference_generation`` capability (``image[]`` holds ordered references only). The
# parser always recognises it so a listener without the capability refuses it by name;
# an edit request never carries it (``build_images_edit_request`` refuses it).
CANVAS_FIELD = "canvas"
_IMAGE_MEDIA_TYPES = frozenset({"image/png", "image/jpeg", "image/webp"})
# Safety-bound: every wire mask must declare 8-bit samples; Pillow would otherwise
# narrow a 16-bit alpha silently and hide partial alpha behind the 0/255 check.
_MASK_BIT_DEPTH = 8
# Parser bounds (protocol-bound): a UTF-8 prompt is at most four bytes per character;
# every other text field is a short token.
_MAX_PROMPT_BYTES = 4 * MAX_TRANSPORT_PROMPT
_MAX_SHORT_FIELD_BYTES = 64
# Protocol-bound: the ``model`` field carries the served model id, a ``RegistryId`` of at most
# 128 characters (``contracts.RegistryId``; a test pins the two together). It is compared with
# the served id in ``build_images_edit_request``, so a longer value could never match.
_MAX_MODEL_FIELD_BYTES = 128
_MAX_HEADER_BYTES = 1_024
_SEED_TEXT = re.compile(r"[0-9]{1,19}")
# Parser bound of the ``n`` field (protocol-bound, not a product cap: decision 278).
_N_TEXT = re.compile(r"[1-9][0-9]{0,5}")
# Decimal or exponent text, as Python's ``str(float)`` writes it (``0.75``, ``1e-05``).
_STRENGTH_TEXT = re.compile(r"[0-9]{0,20}\.?[0-9]{1,20}(?:[eE][-+]?[0-9]{1,3})?")
_SIZE_TEXT = re.compile(r"([1-9][0-9]{0,4})x([1-9][0-9]{0,4})")
_MAX_SEED = 0x7FFF_FFFF_FFFF_FFFF

# Protocol-bound placeholder bindings: the Images Edit wire has no structured plan. The four
# sentences below are registered prompt values ``IMAGES_EDIT_PLACEHOLDER_VALUES_V01``
# (prompts/README.md): instruction to the editor model, bound by the request digests that carry
# them; a changed sentence is a new revision.
PLACEHOLDER_VALUES_REVISION = "IMAGES_EDIT_PLACEHOLDER_VALUES_V01"
_REQUIREMENT_ID = "images-edit-requirement"
_PRESERVATION_ID = "images-edit-preservation"
_REGION_ID = "images-edit-region"
_EDIT_ID = "images-edit-edit"
_PLAN_ID = "images-edit-plan"
_PLACEHOLDER_TEXT = "Apply the Images Edit prompt."
_PRESERVATION_TEXT = "Preserve what the Images Edit prompt does not ask to change."
_REFERENCE_DESCRIPTION = "Ordered Images Edit reference image."
_DO_NOT_TRANSFER = ("Anything the Images Edit prompt does not request.",)


class ImagesEditInputError(ValueError):
    """One client-side Images Edit rejection with a fixed, non-sensitive code."""

    def __init__(self, code: str, status: int = 400, *, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        # Numbers behind a capability refusal; fixed names and integers, never input text.
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ImagesEditEndpointConfig:
    """Validated route settings of the served endpoint."""

    mask_encoding: ImagesEditMaskEncoding
    extension_fields: frozenset[str]

    def __post_init__(self) -> None:
        if self.mask_encoding not in {"openai_alpha", "binary", "none"}:
            raise ValueError("Images Edit mask encoding is unsupported")
        if not self.extension_fields.issubset(_EXTENSION_TEXT_FIELDS):
            raise ValueError("Images Edit extension fields are unsupported")

    @classmethod
    def from_settings(cls, settings: Any) -> ImagesEditEndpointConfig:
        return cls(
            mask_encoding=settings.mask_encoding,
            extension_fields=frozenset(settings.extension_fields),
        )

    def advertisement(self, capabilities: EditorCapabilities) -> dict[str, Any]:
        """Return the non-sensitive endpoint description exposed in ``service-info``."""

        advertised = {
            "path": IMAGES_EDIT_PATH,
            "model": capabilities.model_id,
            "mask_encoding": self.mask_encoding,
            "extension_fields": sorted(self.extension_fields),
            "max_reference_images": capabilities.max_reference_images,
            "response_format": "b64_json",
            "output_format": "png",
        }
        if capabilities.flux_prompt_contract is not None:
            advertised["flux_prompt_contract"] = capabilities.flux_prompt_contract.model_dump(
                mode="json"
            )
            advertised["flux_prompt_projections"] = list(capabilities.flux_prompt_projections)
        if capabilities.qwen_prompt_contract is not None:
            advertised["qwen_prompt_contract"] = capabilities.qwen_prompt_contract.model_dump(
                mode="json"
            )
        return advertised


@dataclass(frozen=True, slots=True)
class ImagesEditUpload:
    """The bounded parts of one received Images Edit form."""

    fields: dict[str, str]
    images: tuple[tuple[str, bytes], ...]
    mask: tuple[str, bytes] | None


@dataclass(frozen=True, slots=True)
class ImagesEditLimits:
    """Byte bounds taken from the editor service configuration."""

    max_image_bytes: int
    max_request_body_bytes: int
    max_images: int


async def read_images_edit_upload(request: Request, limits: ImagesEditLimits) -> ImagesEditUpload:
    """Stream one multipart body into bounded parts, rejecting any unknown field."""

    from python_multipart.multipart import MultipartParser, MultipartState, parse_options_header

    values = request.headers.getlist("content-type")
    if len(values) != 1:
        raise ImagesEditInputError("invalid_content_type")
    content_type, options = parse_options_header(values[0])
    boundary = options.get(b"boundary")
    if (
        content_type != b"multipart/form-data"
        or set(options) != {b"boundary"}
        or boundary is None
        or not _BOUNDARY.fullmatch(boundary)
    ):
        raise ImagesEditInputError("invalid_content_type")

    fields: dict[str, bytearray] = {}
    images: list[tuple[str, bytearray]] = []
    mask: list[tuple[str, bytearray]] = []
    image_names: set[str] = set()
    header_field: list[bytes] = []
    header_value: list[bytes] = []
    headers: dict[bytes, bytes] = {}
    target: bytearray | None = None
    target_limit = 0
    ended = False

    def on_part_begin() -> None:
        nonlocal headers, target
        headers = {}
        target = None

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
            raise ImagesEditInputError("invalid_multipart")
        headers[key] = b"".join(header_value)

    def on_headers_finished() -> None:
        nonlocal target, target_limit
        disposition_header = headers.get(b"content-disposition")
        if disposition_header is None:
            raise ImagesEditInputError("invalid_multipart")
        disposition, parameters = parse_options_header(disposition_header)
        raw_name = parameters.get(b"name")
        if disposition != b"form-data" or raw_name is None:
            raise ImagesEditInputError("invalid_multipart")
        try:
            name = raw_name.decode("ascii")
        except UnicodeDecodeError:
            raise ImagesEditInputError("invalid_multipart") from None
        if name in _IMAGE_FIELDS or name == "mask":
            filename = parameters.get(b"filename")
            media = headers.get(b"content-type", b"").decode("ascii", "replace").casefold()
            if (
                set(parameters) != {b"name", b"filename"}
                or filename is None
                or not _FILENAME.fullmatch(filename)
                or media not in _IMAGE_MEDIA_TYPES
            ):
                raise ImagesEditInputError("invalid_image_part")
            buffer = bytearray()
            if name == "mask":
                if mask:
                    raise ImagesEditInputError("duplicate_field")
                mask.append((media, buffer))
            else:
                image_names.add(name)
                if len(image_names) != 1:
                    # ``image`` and ``image[]`` together would make the order ambiguous.
                    raise ImagesEditInputError("invalid_image_part")
                if len(images) >= limits.max_images:
                    raise ImagesEditInputError(
                        "reference_limit_exceeded",
                        detail=f"images: more than {limits.max_images} uploaded, upload limit "
                        f"{limits.max_images}",
                    )
                images.append((media, buffer))
            target, target_limit = buffer, limits.max_image_bytes
            return
        if name not in _STANDARD_TEXT_FIELDS | _EXTENSION_TEXT_FIELDS | {CANVAS_FIELD}:
            raise ImagesEditInputError("unsupported_field")
        if set(parameters) != {b"name"} or b"content-type" in headers:
            raise ImagesEditInputError("invalid_text_part")
        if name in fields:
            raise ImagesEditInputError("duplicate_field")
        buffer = bytearray()
        fields[name] = buffer
        target = buffer
        target_limit = (
            _MAX_PROMPT_BYTES
            if name == "prompt"
            else _MAX_MODEL_FIELD_BYTES
            if name == "model"
            else _MAX_SHORT_FIELD_BYTES
        )

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if target is None:
            raise ImagesEditInputError("invalid_multipart")
        if len(target) + end - start > target_limit:
            raise ImagesEditInputError("part_too_large", 413)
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
        max_size=limits.max_request_body_bytes,
        max_header_count=2,
        max_header_size=_MAX_HEADER_BYTES,
    )
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limits.max_request_body_bytes:
            raise ImagesEditInputError("request_too_large", 413)
        try:
            written = parser.write(chunk)
        except ImagesEditInputError:
            raise
        except Exception:
            raise ImagesEditInputError("invalid_multipart") from None
        if written != len(chunk):
            raise ImagesEditInputError("invalid_multipart")
    try:
        parser.finalize()
    except Exception:
        raise ImagesEditInputError("invalid_multipart") from None
    if not ended or parser.state != MultipartState.END or not images:
        raise ImagesEditInputError("invalid_multipart")
    try:
        decoded = {name: bytes(value).decode("utf-8") for name, value in fields.items()}
    except UnicodeDecodeError:
        raise ImagesEditInputError("invalid_text_part") from None
    return ImagesEditUpload(
        fields=decoded,
        images=tuple((media, bytes(data)) for media, data in images),
        mask=None if not mask else (mask[0][0], bytes(mask[0][1])),
    )


def build_images_edit_request(
    upload: ImagesEditUpload,
    *,
    capabilities: EditorCapabilities,
    config: ImagesEditEndpointConfig,
    max_image_pixels: int,
) -> EditRequest:
    """Validate one upload against the route and return the internal edit request."""

    fields = upload.fields
    if CANVAS_FIELD in fields:
        # Edit semantics (image 1 = SOURCE) never apply to a canvas-declared request.
        raise ImagesEditInputError("canvas_unsupported")
    if (
        capabilities.qwen_prompt_contract is not None
        and capabilities.qwen_prompt_contract.condition_size_policy == "match_condition"
    ):
        raise ImagesEditInputError("condition_output_size_mismatch")
    prompt = fields.get("prompt")
    if prompt is None or not prompt.strip() or "\x00" in prompt:
        raise ImagesEditInputError("prompt_required")
    if len(prompt) > MAX_TRANSPORT_PROMPT:
        raise ImagesEditInputError(
            "prompt_too_large",
            detail=limit_detail(
                "prompt", len(prompt), MAX_TRANSPORT_PROMPT, what="character limit"
            ),
        )
    if fields.get("model") != capabilities.model_id:
        raise ImagesEditInputError("model_mismatch")
    images_edit_count(fields)
    for name, allowed in (
        ("response_format", "b64_json"),
        ("output_format", "png"),
        ("stream", "false"),
    ):
        if name in fields and fields[name] != allowed:
            raise ImagesEditInputError(f"{name}_unsupported")
    for name in _EXTENSION_TEXT_FIELDS.intersection(fields):
        if name not in config.extension_fields:
            raise ImagesEditInputError("unsupported_field")
    seed = _parse_seed(fields.get("seed"))
    strength = _parse_strength(fields.get("strength"))

    source_media, source_bytes = upload.images[0]
    references = upload.images[1:]
    if len(references) > capabilities.max_reference_images:
        raise ImagesEditInputError(
            "reference_limit_exceeded",
            detail=limit_detail(
                "reference images",
                len(references),
                capabilities.max_reference_images,
                what="route limit",
            ),
        )
    source = _image_payload(
        source_bytes,
        media=source_media,
        image_id="images-edit-source",
        role=ImageRole.SOURCE,
        max_image_pixels=max_image_pixels,
    )
    size = source.descriptor.size
    requested_size = fields.get("size")
    if requested_size is not None:
        match = _SIZE_TEXT.fullmatch(requested_size)
        if match is None or (int(match[1]), int(match[2])) != (size.width, size.height):
            raise ImagesEditInputError("size_mismatch")

    native_mask = _native_mask(upload.mask, config=config, size=size, capabilities=capabilities)
    reference_ids = tuple(f"images-edit-reference-{index}" for index in range(len(references)))
    reference_bindings = tuple(
        EditorReferenceBinding(
            reference_id=reference_id,
            image=_image_payload(
                data,
                media=media,
                image_id=f"{reference_id}-image",
                role=ImageRole.REFERENCE,
                max_image_pixels=max_image_pixels,
            ),
            role=ReferenceRole.ILLUSTRATION,
            role_description=_REFERENCE_DESCRIPTION,
            requirement_ids=(_REQUIREMENT_ID,),
            edit_ids=(_EDIT_ID,),
            do_not_transfer=_DO_NOT_TRANSFER,
        )
        for reference_id, (media, data) in zip(reference_ids, references, strict=True)
    )
    return EditRequest(
        schema_version="0.2" if reference_bindings else "0.1",
        request_id=f"images-edit-{uuid.uuid4().hex}",
        plan_id=_PLAN_ID,
        plan_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id=_REQUIREMENT_ID,
                text=_PLACEHOLDER_TEXT,
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id=_PRESERVATION_ID, text=_PRESERVATION_TEXT, mandatory=True
            ),
        ),
        regions=(
            RegionBinding(
                region_id=_REGION_ID,
                support_kind=(
                    RegionSupportKind.GLOBAL if native_mask is None else RegionSupportKind.VISIBLE
                ),
                requirement_ids=(_REQUIREMENT_ID,),
                edit_ids=(_EDIT_ID,),
                source_sha256=source.descriptor.sha256,
                description=_PLACEHOLDER_TEXT,
            ),
        ),
        edits=(
            EditBinding(
                edit_id=_EDIT_ID,
                requirement_ids=(_REQUIREMENT_ID,),
                region_ids=(_REGION_ID,),
                reference_ids=reference_ids,
                preservation_ids=(_PRESERVATION_ID,),
                change_instruction=_PLACEHOLDER_TEXT,
            ),
        ),
        references=reference_bindings,
        selected_mask_transport=capabilities.mask_transport,
        native_mask=native_mask,
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=capabilities,
        seed=seed,
        strength=strength,
        transport_prompt=prompt,
    )


def images_edit_response(
    result: EditorResult, request: EditRequest, *, max_output_bytes: int
) -> dict[str, Any]:
    """Return the OpenAI response body for one completed source-size PNG candidate."""

    candidate = result.candidate
    if (
        result.status is not EditorResultStatus.COMPLETED
        or candidate is None
        or result.request_id != request.request_id
    ):
        raise ValueError("Images Edit result is not a completed candidate")
    descriptor = candidate.descriptor
    if (
        descriptor.media_type is not ImageMediaType.PNG
        or descriptor.size != request.source.descriptor.size
        or descriptor.byte_count > max_output_bytes
    ):
        raise ValueError("Images Edit candidate violates the served contract")
    body: dict[str, Any] = {
        "created": int(time.time()),
        "data": [{"b64_json": base64.b64encode(candidate.data).decode("ascii")}],
        "output_format": "png",
    }
    if result.provenance is not None and result.provenance.execution_precision is not None:
        body["x_torch_execution_precision"] = result.provenance.execution_precision.model_dump(
            mode="json"
        )
    contract = request.capabilities.qwen_prompt_contract
    if contract is not None and contract.condition_size_policy != "runtime_default":
        if result.provenance is None or result.provenance.qwen_geometry is None:
            raise ValueError("missing_geometry_observations")
        record = result.provenance.qwen_geometry
        if (
            record.plan.condition_size_policy != contract.condition_size_policy
            or record.plan.configured_condition_resolution != contract.condition_resolution
            or record.plan.source_size != (descriptor.size.width, descriptor.size.height)
        ):
            raise ValueError("geometry_record_digest_mismatch")
        if result.provenance.source_sha256 != request.source.descriptor.sha256:
            raise ValueError("geometry_record_digest_mismatch")
        body["x_qwen_geometry_record"] = QwenGeometryTransport(
            geometry=record,
            source_sha256=request.source.descriptor.sha256,
            reference_sha256s=tuple(ref.image.descriptor.sha256 for ref in request.references),
            raw_candidate_sha256=descriptor.sha256,
            capability_id=request.capabilities.capability_id,
            provider_id=request.capabilities.provider_id,
            model_id=request.capabilities.model_id,
            runtime_revision=request.capabilities.runtime_revision,
        ).model_dump(mode="json")
    return body


def result_failure_status(result: EditorResult) -> tuple[int, str]:
    """Map a non-completed backend result to one HTTP status and a fixed code."""

    code = result.reason_codes[0] if result.reason_codes else result.status.value
    if result.status is EditorResultStatus.TIMED_OUT:
        return 504, code
    if result.status is EditorResultStatus.UNSUPPORTED:
        return 422, code
    return 500, code


def images_edit_count(fields: Mapping[str, str]) -> int:
    """Return the requested candidate count: absent is 1, else a positive decimal integer
    within the field grammar (``n_invalid``). There is no product maximum (decision 278)."""

    value = fields.get("n")
    if value is None:
        return 1
    if not _N_TEXT.fullmatch(value):
        raise ImagesEditInputError("n_invalid")
    return int(value)


def images_edit_items(request: EditRequest, n: int) -> Iterator[EditRequest]:
    """Return the ``n`` single edits of one request, in seed order.

    ``n == 1`` yields the request unchanged (the single-image wire stays byte-identical).
    Otherwise item ``i`` is the same request (one source, mask, plan and references) with
    request id ``<id>-<i>`` and seed ``base + i``; ``base`` is the request seed, or a fresh
    random seed whose whole range fits. A range past the seed bound is ``seed_invalid``,
    refused before any compute. Items are produced lazily; ``n`` is unbounded by product.
    """

    if type(n) is not int or n < 1:
        raise ImagesEditInputError("n_invalid")
    if n == 1:
        return iter((request,))
    if request.seed is None:
        base = secrets.randbelow(_MAX_SEED - n + 2)
    elif request.seed + n - 1 > _MAX_SEED:
        raise ImagesEditInputError("seed_invalid")
    else:
        base = request.seed
    return (
        request.model_copy(
            update={"request_id": f"{request.request_id}-{index}", "seed": base + index}
        )
        for index in range(n)
    )


def images_edit_items_response(
    finished: Sequence[tuple[EditRequest, EditorResult]], *, max_output_bytes: int
) -> dict[str, Any]:
    """Return the OpenAI body for ``n > 1`` completed edits, ``data`` in seed order.

    Each item is checked by ``images_edit_response`` and carries its ``x_seed`` (the seed
    sent to the backend) and, when the contract requires one, its own geometry record.
    One execution precision must hold for every item; byte-identical candidates mean the
    seeds were not honoured. Either violation raises ``ValueError`` (``invalid_output``).
    """

    if len(finished) < 2:
        raise ValueError("Images Edit multi-item response needs at least two items")
    data: list[dict[str, Any]] = []
    # Canonical text -> the item's own precision object (compared by text, never re-parsed).
    precisions: dict[str, Any] = {}
    digests: set[str] = set()
    for request, result in finished:
        single = images_edit_response(result, request, max_output_bytes=max_output_bytes)
        item: dict[str, Any] = {**single["data"][0], "x_seed": request.seed}
        if "x_qwen_geometry_record" in single:
            item["x_qwen_geometry_record"] = single["x_qwen_geometry_record"]
        data.append(item)
        precision = single.get("x_torch_execution_precision")
        precisions[json.dumps(precision, sort_keys=True)] = precision
        if result.candidate is not None:  # always, after images_edit_response
            digests.add(result.candidate.descriptor.sha256)
    if len(precisions) != 1:
        raise ValueError("Images Edit items disagree on the execution precision")
    if len(digests) != len(finished):
        raise ValueError("Images Edit items returned identical candidates")
    first = finished[0][0].seed
    seeds = [request.seed for request, _ in finished]
    if first is None or seeds != list(range(first, first + len(finished))):
        raise ValueError("Images Edit items are not in consecutive seed order")
    body: dict[str, Any] = {"created": int(time.time()), "data": data, "output_format": "png"}
    precision = next(iter(precisions.values()))
    if precision is not None:
        body["x_torch_execution_precision"] = precision
    return body


def openai_error_body(code: str, *, status: int, detail: str = "") -> dict[str, Any]:
    """Return the OpenAI error shape; the message never echoes request content.

    ``detail`` is the numbers-only capability text of the refusal (limit and requested).
    """

    return {
        "error": {
            "message": f"Images Edit request failed: {detail}"
            if detail
            else "Images Edit request failed.",
            "type": "invalid_request_error" if 400 <= status < 500 else "server_error",
            "param": None,
            "code": code,
        }
    }


def _parse_seed(value: str | None) -> int | None:
    if value is None:
        return None
    if not _SEED_TEXT.fullmatch(value) or int(value) > _MAX_SEED:
        raise ImagesEditInputError("seed_invalid")
    return int(value)


def parse_seed_text(value: str | None) -> int | None:
    """Parse the ``seed`` extension field text with the Edit route's strict grammar."""

    return _parse_seed(value)


def build_image_payload(
    data: bytes, *, media: str, image_id: str, role: ImageRole, max_image_pixels: int
) -> ImagePayload:
    """Validate one uploaded image part (header, media type, single frame) into a payload."""

    return _image_payload(
        data, media=media, image_id=image_id, role=role, max_image_pixels=max_image_pixels
    )


def _parse_strength(value: str | None) -> float | None:
    if value is None:
        return None
    if not _STRENGTH_TEXT.fullmatch(value):
        raise ImagesEditInputError("strength_invalid")
    parsed = float(value)
    if not math.isfinite(parsed) or not 0 < parsed < 1:
        raise ImagesEditInputError("strength_invalid")
    return parsed


def _image_payload(
    data: bytes, *, media: str, image_id: str, role: ImageRole, max_image_pixels: int
) -> ImagePayload:
    try:
        header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    except ImageFrameError:
        raise ImagesEditInputError("image_not_single_frame") from None
    except ValueError:
        raise ImagesEditInputError("invalid_image") from None
    if header.media_type != media:
        raise ImagesEditInputError("image_media_type_mismatch")
    try:
        # An animated or multi-frame source or reference is never read as frame 0.
        require_single_frame_image(data)
    except ValueError:
        raise ImagesEditInputError("image_not_single_frame") from None
    try:
        return ImagePayload(
            descriptor=ImageDescriptor(
                image_id=image_id,
                role=role,
                sha256=hashlib.sha256(data).hexdigest(),
                media_type=ImageMediaType(media),
                size=ImageSize(width=header.width, height=header.height),
                byte_count=len(data),
            ),
            data=data,
        )
    except ValueError:
        raise ImagesEditInputError("invalid_image") from None


def _native_mask(
    part: tuple[str, bytes] | None,
    *,
    config: ImagesEditEndpointConfig,
    size: ImageSize,
    capabilities: EditorCapabilities,
) -> NativeMaskBinding | None:
    """Decode the declared mask encoding into the project's binary mask (255 editable)."""

    if config.mask_encoding == "none" or capabilities.mask_transport is MaskTransport.NONE:
        if part is not None:
            raise ImagesEditInputError("mask_unsupported")
        if config.mask_encoding != "none" or capabilities.mask_transport is not MaskTransport.NONE:
            raise ImagesEditInputError("mask_encoding_mismatch", 500)
        return None
    if part is None:
        # OpenAI treats a missing mask as "edit everything"; this route never widens
        # the edit permission implicitly.
        raise ImagesEditInputError("mask_required")
    media, data = part
    if media != "image/png":
        raise ImagesEditInputError("mask_invalid")
    editable = decode_route_mask(
        data, encoding=config.mask_encoding, width=size.width, height=size.height
    )
    try:
        payload = ImagePayload(
            descriptor=ImageDescriptor(
                image_id="images-edit-mask",
                role=ImageRole.NATIVE_MASK,
                sha256=hashlib.sha256(editable).hexdigest(),
                media_type=ImageMediaType.PNG,
                size=size,
                byte_count=len(editable),
            ),
            data=editable,
        )
    except ValueError:
        raise ImagesEditInputError("mask_invalid") from None
    return NativeMaskBinding(image=payload, region_ids=(_REGION_ID,), edit_ids=(_EDIT_ID,))


def decode_route_mask(data: bytes, *, encoding: str, width: int, height: int) -> bytes:
    """Return a single-channel PNG (255 editable, 0 preserved) from one wire mask.

    ``openai_alpha`` accepts an 8-bit RGBA or LA PNG whose alpha is exactly 0 (editable)
    or 255 (preserved). ``binary`` accepts an 8-bit L PNG whose values are exactly 0 or
    255, with 255 editable. Both must be a single frame (no APNG chunks), match the
    source canvas and select at least one pixel.
    """

    try:
        with Image.open(io.BytesIO(data)) as decoded:
            # Geometry and format are checked from the header before any pixel decode;
            # the source size was already bounded by the service pixel limit.
            if (decoded.width, decoded.height) != (width, height):
                raise ImagesEditInputError("mask_geometry_mismatch")
            if decoded.format != "PNG":
                raise ImagesEditInputError("mask_invalid")
            structure = read_png_structure(data)
            if (
                structure.bit_depth != _MASK_BIT_DEPTH
                or structure.animated
                or getattr(decoded, "n_frames", 1) != 1
            ):
                raise ImagesEditInputError("mask_invalid")
            decoded.load()
            mode = decoded.mode
            if encoding == "openai_alpha":
                if mode not in {"RGBA", "LA"}:
                    raise ImagesEditInputError("mask_invalid")
                alpha = decoded.getchannel("A")
                colors = alpha.getcolors(maxcolors=2)
                if colors is None or any(value not in {0, 255} for _, value in colors):
                    raise ImagesEditInputError("mask_invalid")
                editable = alpha.point(lambda value: 255 if value == 0 else 0)
            elif encoding == "binary":
                if mode != "L":
                    raise ImagesEditInputError("mask_invalid")
                editable = decoded.convert("L")
            else:
                raise ImagesEditInputError("mask_encoding_mismatch", 500)
    except ImagesEditInputError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ImagesEditInputError("mask_invalid") from None
    buffer = io.BytesIO()
    editable.save(buffer, format="PNG")
    encoded = buffer.getvalue()
    try:
        validate_mask_png(encoded, width=width, height=height)
    except MaskValidationError:
        raise ImagesEditInputError("mask_invalid") from None
    return encoded
