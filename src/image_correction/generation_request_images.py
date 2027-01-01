"""The images a generation request carries (R3 batch E1; decisions 346, 351, 352, 384).

``user_references`` are conditioning images of a self-hosted generator: each becomes a
synthetic :class:`GenerationReferenceRecord` (role ``user_reference``, no requirement, no rights
policy of the knowledge base) so the code-owned roster, the send plan and the output size treat
it like any sent reference, while acceptance never judges it (it is no requirement's evidence).
``input_image`` is the edit source: its bytes (optionally brought to a chosen long side) are the
candidate the correction stage edits; an optional mask is a role-typed field of its own and is
never a reference (decision 384).

Everything here is a pure function of bytes and validated settings. A refusal is a
:class:`RequestImageError` with a closed code; nothing is dropped silently.
"""

from __future__ import annotations

import hashlib
import io
import math
import unicodedata
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Final, Protocol

from PIL import Image

from image_correction.config import (
    GenerationPlaceIdentitySettings,
    GenerationReferenceSendSettings,
    GenerationRequestImagesSettings,
)
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.editor_source_media import EditSourceOrientation, orient_edit_source
from image_correction.generation_keyword_gate import generation_subject_is_safe
from image_correction.generation_references import GenerationReferenceRecord
from image_correction.image_headers import (
    EncodedImageHeader,
    ImageFrameError,
    displayed_image,
    read_encoded_image_header,
    read_png_structure,
    require_single_frame_image,
)
from image_correction.reference_prompt_compiler import prompt_image_indexes

if TYPE_CHECKING:
    from image_correction.merged_vlm_contract import IdentityReading

# Protocol-bound wire tokens of the synthetic user-reference record and the job-record documents.
USER_REFERENCE_ROLE: Final = "user_reference"
USER_REFERENCE_BINDING: Final = "user_supplied"
USER_REFERENCE_KEYWORD: Final = "user-reference"
USER_SUPPLIED: Final = "user-supplied"
EDIT_SOURCE_SCHEMA: Final = "generation-edit-source-v1"
CANVAS_SCHEMA: Final = "generation-canvas-v1"
PLACE_IDENTITY_SCHEMA: Final = "generation-place-identity-v1"
LABEL_REFERENCE_USED_AS_CANVAS: Final = "reference_used_as_canvas"
LABEL_PLACE_IDENTITY_UNVERIFIED: Final = "place_identity_unverified"
PLACE_CONSISTENT_WITH: Final = "consistent_with"
# Protocol-bound refusal codes.
USER_REFERENCE_INVALID: Final = "user_references_invalid"
USER_REFERENCE_MEDIA_MISMATCH: Final = "user_reference_media_type_mismatch"
INPUT_IMAGE_INVALID: Final = "input_image_invalid"
INPUT_IMAGE_MEDIA_MISMATCH: Final = "input_image_media_type_mismatch"
EDIT_SOURCE_TOO_LARGE: Final = "edit_source_too_large"
EDIT_SOURCE_NOT_FITTABLE: Final = "edit_source_not_fittable"
EDIT_SOURCE_ALPHA: Final = "edit_source_alpha_unsupported"
EDIT_SOURCE_PIXEL_FORMAT: Final = "edit_source_pixel_format_unsupported"
# Artifact-bound: the neutral roster noun of a user reference that carries no usable label.
NEUTRAL_SUBJECT: Final = "reference provided with the request"
# Safety-bound: the roster noun is at most as long as a record's ``subject`` field.
_SUBJECT_LIMIT: Final = 256
# Protocol-bound lossless PNG container setting (fixed so the sent digest is reproducible).
_PNG_COMPRESS_LEVEL: Final = 6


class RequestImageError(ValueError):
    """A request image cannot be used as declared; ``code`` is the closed refusal code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class EditSourceEnvelope:
    """The validated receiving route's geometry and aspect bounds."""

    route_id: str
    geometry: SourceGeometryBounds
    max_aspect_error: float
    edit_source_orientation: EditSourceOrientation
    reference_family: str | None = None
    reference_settings: GenerationReferenceSendSettings | None = None
    max_reference_images: int = 0
    max_total_reference_pixels: int = 0
    # The correction host bounds the original upload; the editor bounds what it receives.
    # Optional only for injected stages without a production listener.
    host_max_image_pixels: int | None = None
    host_max_image_bytes: int | None = None
    host_max_request_bytes: int | None = None
    editor_max_input_image_bytes: int | None = None
    editor_max_total_input_bytes: int | None = None
    corrected_max_image_pixels: int | None = None
    # The route's own size rule, where a range and a grid cannot say it (one exact canvas, a
    # least area or a ratio bound). ``None`` leaves the geometry alone to decide.
    admits_size: Callable[[int, int], bool] | None = None
    # Whether the route may send retrieved store references beside the user's own.
    automatic_references: bool = True

    def admits(self, width: int, height: int) -> bool:
        return self.geometry.admits(width, height) and (
            self.admits_size is None or self.admits_size(width, height)
        )

    def __post_init__(self) -> None:
        bounds = (
            self.host_max_image_pixels,
            self.host_max_image_bytes,
            self.host_max_request_bytes,
            self.editor_max_input_image_bytes,
            self.editor_max_total_input_bytes,
            self.corrected_max_image_pixels,
        )
        if any(value is not None and (type(value) is not int or value < 1) for value in bounds):
            raise ValueError("edit receiving image bounds must be positive integers")

    def fit(self, width: int, height: int, long_side: int, max_pixels: int) -> tuple[int, int]:
        """Find the largest admissible long edge and the closest short edge on its grid."""
        bounds = self.geometry
        grid = bounds.size_multiple
        landscape = width >= height
        original_long, original_short = (width, height) if landscape else (height, width)
        ratio = original_short / original_long
        pixel_bound = min(max_pixels, bounds.max_pixels)
        largest = min(long_side, bounds.max_side, pixel_bound // bounds.min_side)
        for long in range(largest // grid * grid, bounds.min_side - 1, -grid):
            exact = long * ratio / grid
            upper = min(long, pixel_bound // long) // grid
            edges = {min(upper, math.floor(exact)), min(upper, math.ceil(exact))}
            targets = [
                (long, short * grid) if landscape else (short * grid, long)
                for short in edges
                if short * grid >= bounds.min_side
            ]
            if self.admits_size is not None:
                targets = [size for size in targets if self.admits_size(*size)]
            if not targets:
                continue
            target = min(
                targets, key=lambda size: (abs(size[0] * height / (size[1] * width) - 1), size)
            )
            if abs(target[0] * height / (target[1] * width) - 1) <= self.max_aspect_error:
                return target
        raise RequestImageError(EDIT_SOURCE_NOT_FITTABLE)


class DeclaredImage(Protocol):
    """What the request declares about an image (``generation_pipeline.RequestImage``)."""

    @property
    def sha256(self) -> str: ...

    @property
    def media_type(self) -> str: ...

    @property
    def label(self) -> str | None: ...


def user_reference_subject(label: str | None) -> tuple[str, bool]:
    """The roster noun of a user reference and whether its label was usable.

    A label is used only when it passes the same open-vocabulary subject gate as a retrieved
    reference's subject and names no image index; otherwise the neutral noun stands (never an
    invented description)."""

    if label is None:
        return NEUTRAL_SUBJECT, False
    collapsed = unicodedata.normalize("NFC", label)
    if (
        collapsed.strip()
        and len(collapsed) <= _SUBJECT_LIMIT
        and not prompt_image_indexes(collapsed)
        and generation_subject_is_safe(collapsed)
    ):
        return collapsed, True
    return NEUTRAL_SUBJECT, False


def user_reference_records(
    declared: Sequence[DeclaredImage],
    payloads: Sequence[bytes],
    *,
    first_source_index: int,
    max_decode_pixels: int,
) -> tuple[GenerationReferenceRecord, ...]:
    """Synthetic records of ``declared`` user references, in request order.

    ``first_source_index`` numbers them after the retrieved references so every
    ``source_roster_index`` of the job's send plan is unique. A reference that cannot be decoded
    as one still image of its declared type refuses the request (it is never skipped)."""

    if len(declared) != len(payloads):
        raise RequestImageError(USER_REFERENCE_INVALID)
    records: list[GenerationReferenceRecord] = []
    for offset, (item, data) in enumerate(zip(declared, payloads, strict=True)):
        digest = hashlib.sha256(data).hexdigest()
        if digest != item.sha256:
            raise RequestImageError(USER_REFERENCE_INVALID)
        header = _header(data, max_decode_pixels, USER_REFERENCE_INVALID)
        if header.media_type != item.media_type:
            raise RequestImageError(USER_REFERENCE_MEDIA_MISMATCH)
        subject, _used = user_reference_subject(item.label)
        index = first_source_index + offset
        records.append(
            GenerationReferenceRecord(
                roster_index=index,
                reference_asset_id=f"user-ref-{digest[:16]}",
                reference_version_id=USER_SUPPLIED,
                blob_id=digest,
                media_type=header.media_type,  # type: ignore[arg-type]
                width=header.width,
                height=header.height,
                byte_size=len(data),
                record_id=f"user-reference-{offset + 1}",
                keyword_ids=(USER_REFERENCE_KEYWORD,),
                requirement_ids=(USER_REFERENCE_KEYWORD,),
                subject=subject,
                reference_role=USER_REFERENCE_ROLE,
                binding_strength=USER_REFERENCE_BINDING,
                allowed_transfers=(),
                fusion=0.0,
                raw_cosine=0.0,
                rights_policy_id=USER_SUPPLIED,
                rights_version_id=USER_SUPPLIED,
                rights_payload_sha256=digest,
                license_id=None,
                rights_holder=None,
                attribution_duties=(),
            )
        )
    return tuple(records)


def is_user_reference(record: GenerationReferenceRecord) -> bool:
    return record.reference_role == USER_REFERENCE_ROLE


def user_reference_document(
    declared: Sequence[DeclaredImage], records: Sequence[GenerationReferenceRecord]
) -> list[dict[str, Any]]:
    """The job-record rows of the user references: digest, size and whether the label was used
    (the label text itself is never kept in the record)."""

    return [
        {
            "ordinal": ordinal,
            "reference_asset_id": record.reference_asset_id,
            "class": USER_REFERENCE_BINDING,
            "sha256": record.blob_id,
            "media_type": record.media_type,
            "width": record.width,
            "height": record.height,
            "label_used": user_reference_subject(item.label)[1],
        }
        for ordinal, (item, record) in enumerate(zip(declared, records, strict=True), start=1)
    ]


@dataclass(frozen=True, slots=True)
class EditSource:
    """The edit source after the profile's long-side step, with its recorded transform."""

    data: bytes
    sha256: str
    document: dict[str, Any]


def prepare_edit_source(
    data: bytes,
    declared: DeclaredImage,
    settings: GenerationRequestImagesSettings | None,
    *,
    max_decode_pixels: int,
    max_pixels: int,
    envelope: EditSourceEnvelope | None = None,
) -> EditSource:
    """The bytes the correction stage edits (decision 346).

    No long side chosen (``None`` or an absent block): only the route's orientation policy
    can change the bytes and a source above ``max_pixels`` is refused, never shrunk on its
    own. A long side chosen: the oriented source is resized so its longest side has exactly that
    many pixels (down or up, ratio kept, Lanczos) and re-encoded as a lossless PNG; the record
    keeps both digests and sizes. A source with transparency is refused when it would be
    re-encoded (an alpha channel carries no defined edit meaning here)."""

    digest = hashlib.sha256(data).hexdigest()
    if digest != declared.sha256:
        raise RequestImageError(INPUT_IMAGE_INVALID)
    header = _header(data, max_decode_pixels, INPUT_IMAGE_INVALID)
    if header.media_type != declared.media_type:
        raise RequestImageError(INPUT_IMAGE_MEDIA_MISMATCH)
    long_side = None if settings is None else settings.edit_source_long_side
    width, height = header.width, header.height
    base = {
        "schema": EDIT_SOURCE_SCHEMA,
        "original_sha256": digest,
        "original_width": width,
        "original_height": height,
        "original_byte_count": len(data),
        "long_side": long_side,
    }
    oriented_sha = digest
    if envelope is not None:
        base["editor_route_id"] = envelope.route_id
        try:
            oriented = orient_edit_source(
                data, envelope.edit_source_orientation, max_image_pixels=max_decode_pixels
            )
        except ValueError:
            raise RequestImageError(INPUT_IMAGE_INVALID) from None
        data = oriented.data
        base["orientation"] = asdict(oriented.record)
        oriented_sha = oriented.record.sent_sha256
    if long_side is None or max(width, height) == long_side:
        if width * height > max_pixels:
            raise RequestImageError(EDIT_SOURCE_TOO_LARGE)
        if envelope is not None and not envelope.admits(width, height):
            raise RequestImageError(EDIT_SOURCE_NOT_FITTABLE)
        document = {
            **base,
            "transform": "none",
            "sent_sha256": oriented_sha,
            "sent_width": width,
            "sent_height": height,
            "sent_byte_count": len(data),
        }
        return EditSource(data, oriented_sha, document)
    scale = long_side / max(width, height)
    target = (
        (max(1, round(width * scale)), max(1, round(height * scale)))
        if envelope is None
        else envelope.fit(width, height, long_side, max_pixels)
    )
    if target[0] * target[1] > max_pixels:
        raise RequestImageError(EDIT_SOURCE_TOO_LARGE)
    resized = _resize_png(data, target, max_decode_pixels)
    sent = hashlib.sha256(resized).hexdigest()
    document = {
        **base,
        "transform": "resize_lanczos_png",
        "sent_sha256": sent,
        "sent_width": target[0],
        "sent_height": target[1],
        "sent_byte_count": len(resized),
    }
    return EditSource(resized, sent, document)


def _header(data: bytes, max_decode_pixels: int, code: str) -> EncodedImageHeader:
    try:
        require_single_frame_image(data)
        return read_encoded_image_header(data, max_image_pixels=max_decode_pixels)
    except (ImageFrameError, ValueError):
        raise RequestImageError(code) from None


def _resize_png(data: bytes, target: tuple[int, int], max_decode_pixels: int) -> bytes:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as opened:
                profile = opened.info.get("icc_profile")
                if opened.width * opened.height > max_decode_pixels:
                    raise RequestImageError(INPUT_IMAGE_INVALID)
                with displayed_image(data, opened) as oriented:
                    if oriented.has_transparency_data:
                        raise RequestImageError(EDIT_SOURCE_ALPHA)
                    # Resizing encodes RGB. Refuse sample narrowing and profiles for other modes.
                    if (opened.format == "PNG" and read_png_structure(data).bit_depth > 8) or (
                        profile is not None and oriented.mode not in {"RGB", "P"}
                    ):
                        raise RequestImageError(EDIT_SOURCE_PIXEL_FORMAT)
                    rgb = oriented.convert("RGB")
    except RequestImageError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, ValueError):
        raise RequestImageError(INPUT_IMAGE_INVALID) from None
    resized = rgb.resize(target, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    extra: dict[str, Any] = {} if not isinstance(profile, bytes) else {"icc_profile": profile}
    resized.save(buffer, format="PNG", compress_level=_PNG_COMPRESS_LEVEL, **extra)
    return buffer.getvalue()


def select_canvas(
    records: Sequence[GenerationReferenceRecord],
    settings: GenerationRequestImagesSettings | None,
) -> GenerationReferenceRecord | None:
    """The retrieved reference that stands in as the edit source (decision 352), else ``None``.

    Only with ``reference_as_canvas: on``: the first sent reference (send order) whose frozen
    role is in ``canvas_roles``. A user reference is never a canvas."""

    if settings is None or settings.reference_as_canvas != "on":
        return None
    roles = {role.value for role in settings.canvas_roles}
    for record in records:
        if not is_user_reference(record) and record.reference_role in roles:
            return record
    return None


def canvas_document(record: GenerationReferenceRecord, original: bytes) -> dict[str, Any]:
    """The job-record row that names the reference used as the canvas (visible, not hidden)."""

    return {
        "schema": CANVAS_SCHEMA,
        "label": LABEL_REFERENCE_USED_AS_CANVAS,
        "reference_asset_id": record.reference_asset_id,
        "reference_role": record.reference_role,
        "source_sha256": record.blob_id,
        "source_byte_count": len(original),
        "width": record.width,
        "height": record.height,
    }


def place_label_document(
    prompt: str,
    records: Sequence[GenerationReferenceRecord],
    settings: GenerationPlaceIdentitySettings | None,
    readings: Mapping[str, IdentityReading] | None = None,
    *,
    reading_complete: bool = False,
) -> dict[str, Any] | None:
    """The place-identity annotation of a job (decision 351), else ``None``.

    Configured roles and concept kinds identify references requiring an annotation. Only
    complete, bound model statements that affirm a named place suppress its unverified label.
    Reference metadata never supplies the user's identity reading. Missing statements remain
    unverified; the generation pipeline propagates that state to review.
    """

    if settings is None or settings.mode != "label":
        return None
    roles = {role.value for role in settings.reference_roles}
    landmark_kinds = {kind.value for kind in settings.landmark_kinds}
    place_kinds = {kind.value for kind in settings.place_kinds} | landmark_kinds
    places = [
        item
        for item in records
        if not is_user_reference(item)
        and (item.reference_role in roles or item.concept_kind in place_kinds)
    ]
    if not places:
        return None
    frame = unicodedata.normalize("NFC", prompt)
    bound = readings or {}
    statements = [[bound[key] for key in item.requirement_ids if key in bound] for item in places]
    complete = reading_complete and all(
        len(group) == len(item.requirement_ids) and bool(group)
        for item, group in zip(places, statements, strict=True)
    )
    named = [
        bool(group)
        and all(
            reading.kind == "place"
            and reading.named
            and reading.polarity == "affirmed"
            and bool(reading.quote)
            and unicodedata.normalize("NFC", reading.quote) in frame
            for reading in group
        )
        for group in statements
    ]
    return {
        "schema": PLACE_IDENTITY_SCHEMA,
        "status": PLACE_CONSISTENT_WITH,
        "label": None if complete and all(named) else LABEL_PLACE_IDENTITY_UNVERIFIED,
        "landmarks_named": sum(named),
        "landmarks_denied": sum(
            any(reading.polarity == "negated" for reading in group) for group in statements
        ),
        "named_by": "model" if complete and all(named) else None,
        "reading_status": "read" if complete else "unverified",
        "reference_asset_ids": [item.reference_asset_id for item in places],
    }


__all__ = [
    "CANVAS_SCHEMA",
    "EDIT_SOURCE_SCHEMA",
    "EDIT_SOURCE_TOO_LARGE",
    "LABEL_PLACE_IDENTITY_UNVERIFIED",
    "LABEL_REFERENCE_USED_AS_CANVAS",
    "PLACE_CONSISTENT_WITH",
    "USER_REFERENCE_ROLE",
    "EditSource",
    "RequestImageError",
    "canvas_document",
    "is_user_reference",
    "place_label_document",
    "prepare_edit_source",
    "select_canvas",
    "user_reference_document",
    "user_reference_records",
    "user_reference_subject",
]
