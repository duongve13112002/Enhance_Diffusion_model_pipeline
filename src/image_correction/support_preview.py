"""Versioned frozen SAM evidence and deterministic, bounded envelope geometry."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from PIL import Image, ImageChops, ImageDraw, ImageFilter
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .audit_plan import PLURAL_SELECTIONS, EditOperationKind, RegionKind, RegionSelection
from .config import SupportPreviewSettings
from .contracts import RegistryId, Sha256Digest
from .masking import (
    ValidatedMask,
    combine_masks,
    encode_binary_mask,
    intersect_masks,
    validate_mask_png,
)
from .sam3_contracts import SamRequest, SamResponse

if TYPE_CHECKING:
    from .correction_jobs import CorrectionJobStore
    from .support_assembly import SamSupportExecutor, SupportAssemblyRequest

# Safety-bound allowlist of contract operations that move existing support/layout.
LAYOUT_CHANGING_OPERATIONS = frozenset(
    {EditOperationKind.INTERACTION, EditOperationKind.RESHAPE_POSE, EditOperationKind.RELATION}
)
PREVIEW_MEDIA_TYPE = "application/vnd.image-correction.support-preview+json;version=1"
SUPPORT_PREVIEW_REASON_CODES = frozenset(
    {
        "sam_frozen_preview_missing",
        "sam_frozen_preview_mismatch",
        "envelope_dilation_invalid",
        "envelope_fraction_invalid",
        "envelope_area_fraction_exceeded",
        "support_preview_unconfigured",
        "support_deadline_expired",
        "sam_startup_timed_out",
        "sam_execution_failed",
        "sam_response_invalid",
        "sam_provenance_mismatch",
        "sam_provenance_unavailable",
        "support_preview_size_exceeded",
        "sam_candidate_invalid",
        "support_preview_noncanonical",
        "support_preview_binding_mismatch",
        "support_preview_regions_mismatch",
        "support_preview_artifact_mismatch",
        "support_preview_invalid",
        "support_preview_conflict",
        "relation_envelope_mode_disabled",
        "relation_envelope_binding_invalid",
        "relation_envelope_exclusion_overlap",
        "relation_envelope_negative_scope",
        "relation_envelope_unavailable",
    }
)
# Protocol-bound domain separators for the reviewed relation digests (N055).
_RELATION_EXCLUSION_DOMAIN = b"correction-relation-exclusions-v1\0"


def load_stored_preview(store: CorrectionJobStore, request: SupportAssemblyRequest) -> bytes:
    """Resolve a single immutable job-owned bundle; caller bytes are never authority."""
    from .correction_jobs import CorrectionArtifactKind

    evidence = request.evidence
    if evidence is None or evidence.preview_artifact_id is None:
        raise SupportPreviewError("sam_frozen_preview_missing")
    records = [
        r
        for r in store.artifacts_for_job(request.job_id)
        if r.kind is CorrectionArtifactKind.SUPPORT_PREVIEW
    ]
    if len(records) != 1:
        raise SupportPreviewError("sam_frozen_preview_missing")
    record = records[0]
    if (
        record.artifact_id != evidence.preview_artifact_id
        or record.sha256 != evidence.preview_sha256
        or record.media_type != PREVIEW_MEDIA_TYPE
    ):
        raise SupportPreviewError("sam_frozen_preview_mismatch")
    payload = store.read_artifact(record.artifact_id)
    if len(payload) != record.size_bytes or hashlib.sha256(payload).hexdigest() != record.sha256:
        raise SupportPreviewError("sam_frozen_preview_mismatch")
    validate_frozen_preview(payload, request, max_bytes=record.size_bytes)
    return payload


def canonical_json(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def sam_segmentation_identity(request: SamRequest | None) -> str:
    """Bind segmentation semantics; enforce transient budgets outside this digest."""
    return hashlib.sha256(
        canonical_json(
            None
            if request is None
            else request.model_dump(mode="json", exclude={"timeout_seconds"})
        )
    ).hexdigest()


class PreviewModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class CountSelectionApproval(PreviewModel):
    """F2 (decision 295): the k instances an automatic counted removal may remove.

    Minted only by the automatic authorization of a ``count`` region; support assembly
    re-derives every field from the plan and the frozen SAM preview (``count_removal``).
    """

    requirement_id: RegistryId
    selection_count: int = Field(ge=1, le=128)
    # Sorted; the masks are listed in the same order.
    selected_candidate_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=128)
    selected_mask_sha256s: tuple[Sha256Digest, ...] = Field(min_length=1, max_length=128)
    union_mask_sha256: Sha256Digest
    request_sha256: Sha256Digest
    selection_evidence_sha256: Sha256Digest

    @model_validator(mode="after")
    def bound_selection(self) -> CountSelectionApproval:
        ids = self.selected_candidate_ids
        if (
            len(ids) != self.selection_count
            or len(self.selected_mask_sha256s) != len(ids)
            or tuple(sorted(set(ids))) != ids
        ):
            raise ValueError("count selection must list k sorted unique candidates")
        return self


class PluralCandidateApproval(PreviewModel):
    region_id: RegistryId
    candidate_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=128)
    sam_response_sha256: Sha256Digest
    approve_envelope: StrictBool
    envelope_sha256: Sha256Digest | None = None
    # F2: present exactly for a ``count`` region; left out of dumps when None so every
    # existing approval keeps its canonical bytes and digest.
    count_selection: CountSelectionApproval | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def unique_ids(self) -> PluralCandidateApproval:
        if len(self.candidate_ids) != len(set(self.candidate_ids)):
            raise ValueError("plural candidate IDs must be unique")
        if self.count_selection is not None and (
            self.approve_envelope
            or self.envelope_sha256 is not None
            or not set(self.count_selection.selected_candidate_ids) < set(self.candidate_ids)
        ):
            # A counted removal keeps at least one instance and never carries an envelope.
            raise ValueError("count selection must be a proper subset without an envelope")
        return self


class PreviewRegion(PreviewModel):
    region_id: RegistryId
    candidate_ids: tuple[RegistryId, ...]
    overlay_png_base64: str
    overlay_sha256: Sha256Digest
    reason_code: str | None
    envelope_png_base64: str | None = None
    envelope_sha256: Sha256Digest | None = None
    envelope_area_pixels: int | None = None
    envelope_box_xyxy: tuple[int, int, int, int] | None = None


class EnvelopeSupportEvidence(PreviewModel):
    region_id: RegistryId
    envelope_sha256: Sha256Digest
    area_pixels: int = Field(gt=0)
    box_xyxy: tuple[int, int, int, int]


class RelationRoleBinding(PreviewModel):
    """One participant dependency of a reviewed relation, bound to a directed role."""

    requirement_id: RegistryId
    role: Literal["holder", "held_object"]


class RelationEnvelopeSelection(PreviewModel):
    """An operator-chosen relation group (N055); data only, never authority.

    Safety-bound v1 scope (user decision 148): one person manually holding one
    existing object, a hull proposal, and an optional future footprint that only
    ``relocate`` may name. Protocol tokens are exact closed enums; nothing here is
    normalized or inferred from text.
    """

    group_id: RegistryId
    relation_type: Literal["manual_hold"]
    method: Literal["hull"]
    edit_id: RegistryId
    holder_region_id: RegistryId
    holder_entity_id: RegistryId
    holder_candidate_id: RegistryId
    held_object_region_id: RegistryId
    held_object_entity_id: RegistryId
    held_object_candidate_id: RegistryId
    relation_requirement_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=64)
    role_requirement_bindings: tuple[RelationRoleBinding, ...] = Field(min_length=2, max_length=64)
    held_object_motion: Literal["fixed_footprint", "relocate"]
    future_footprint_region_id: RegistryId | None
    sam_response_sha256: Sha256Digest

    @model_validator(mode="after")
    def distinct_roles(self) -> RelationEnvelopeSelection:
        bound = tuple(item.requirement_id for item in self.role_requirement_bindings)
        if (
            len(self.relation_requirement_ids) != len(set(self.relation_requirement_ids))
            or len(bound) != len(set(bound))
            or set(bound) & set(self.relation_requirement_ids)
            or {item.role for item in self.role_requirement_bindings} != {"holder", "held_object"}
        ):
            raise ValueError("relation requirement bindings are ambiguous")
        # Candidate IDs are query-scoped, so two distinct regions may each accept a
        # candidate with the same ID; distinct regions and entities suffice here.
        if (
            self.holder_region_id == self.held_object_region_id
            or self.holder_entity_id == self.held_object_entity_id
        ):
            raise ValueError("relation participants must be distinct")
        if (self.held_object_motion == "relocate") != (self.future_footprint_region_id is not None):
            raise ValueError("only a relocation names a future footprint")
        if self.future_footprint_region_id in {self.holder_region_id, self.held_object_region_id}:
            raise ValueError("a future footprint cannot be a participant region")
        return self

    def group_requirement_ids(self) -> tuple[str, ...]:
        """Relation obligations plus every bound participant dependency."""
        return (
            *self.relation_requirement_ids,
            *(item.requirement_id for item in self.role_requirement_bindings),
        )


class RelationEnvelopeApproval(RelationEnvelopeSelection):
    """The named operator's v4 certificate for one finalized relation proposal.

    The certificate supplies the reviewed ``manual_hold`` meaning and role bindings;
    the application still checks every identity, ledger kind, negative scope,
    exclusion and placement gate mechanically, and recomputes the geometry digests.
    """

    envelope_sha256: Sha256Digest
    envelope_area_pixels: int = Field(gt=0)
    added_area_pixels: int = Field(ge=0)
    exclusion_set_sha256: Sha256Digest
    decision: Literal["approve", "decline"]
    certifier_id: RegistryId
    native_resolution_reviewed: StrictBool
    unqueried_objects_absent_confirmed: StrictBool
    # T-LANG-MODEL-FIRST: the digest of the ledger the configured second reader affirmed when the
    # application registered this approval. Written only by the application (a person's file
    # cannot carry it); absent means no second reader answered, so a planner-made ledger earns no
    # non-removal authority for this group.
    second_reader_ledger_sha256: Sha256Digest | None = None

    @model_validator(mode="after")
    def require_native_review(self) -> RelationEnvelopeApproval:
        # Thumbnail approval is insufficient; omission or false never means approval.
        if not (self.native_resolution_reviewed and self.unqueried_objects_absent_confirmed):
            raise ValueError("relation approval requires native-resolution review")
        return self


class RelationEnvelopeEvidence(PreviewModel):
    """Versioned result metadata for one executed reviewed relation envelope."""

    schema_version: Literal["correction-relation-envelope-evidence-v1"]
    group_id: RegistryId
    relation_type: Literal["manual_hold"]
    method: Literal["hull"]
    edit_id: RegistryId
    holder_region_id: RegistryId
    holder_candidate_id: RegistryId
    held_object_region_id: RegistryId
    held_object_candidate_id: RegistryId
    relation_requirement_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=64)
    held_object_motion: Literal["fixed_footprint", "relocate"]
    future_footprint_region_id: RegistryId | None
    envelope_sha256: Sha256Digest
    area_pixels: int = Field(gt=0)
    added_area_pixels: int = Field(ge=0)
    box_xyxy: tuple[int, int, int, int]
    exclusion_set_sha256: Sha256Digest
    certifier_id: RegistryId


class FrozenSupportPreview(PreviewModel):
    schema_version: Literal["correction-support-preview-v1"]
    job_id: RegistryId
    source_sha256: Sha256Digest
    plan_sha256: Sha256Digest
    config_sha256: Sha256Digest
    policy_sha256: Sha256Digest
    sam_request_sha256: Sha256Digest
    sam_response_sha256: Sha256Digest
    response: SamResponse | None
    regions: tuple[PreviewRegion, ...]


_CLOSED_ERROR_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
logger = logging.getLogger(__name__)


def _closed_identifier(value: object) -> str | None:
    if type(value) is str and _CLOSED_ERROR_CODE.fullmatch(value) is not None:
        return value
    return None


class SupportPreviewError(ValueError):
    """Fixed-code refusal; no provider exception or private payload is exposed."""

    def __init__(self, code: str, *, detail_code: str | None = None) -> None:
        self.code = code if code in SUPPORT_PREVIEW_REASON_CODES else "support_preview_invalid"
        self.detail_code = _closed_identifier(detail_code)
        super().__init__(self.code)


def interaction_envelope(
    mask: ValidatedMask, *, dilation_px: int, max_fraction: float
) -> ValidatedMask:
    """Raster convex hull of selected pixel centres, then square binary dilation.

    Row endpoints suffice for the convex hull. Point/line degeneracies retain the
    selected pixels; drawing never removes the original union. All geometry is
    clipped by the original canvas, including dilation at its edges.
    """
    # The profile value ``envelope_dilation_px`` has no source ceiling (decision 315).
    if type(dilation_px) is not int or dilation_px < 0:
        raise SupportPreviewError("envelope_dilation_invalid")
    if type(max_fraction) is not float or not 0.0 < max_fraction <= 1.0:
        raise SupportPreviewError("envelope_fraction_invalid")
    with Image.open(io.BytesIO(mask.png)) as decoded:
        binary = decoded.convert("L")
    points: list[tuple[int, int]] = []
    for y in range(mask.height):
        box = binary.crop((0, y, mask.width, y + 1)).getbbox()
        if box is not None:
            points.extend(((box[0], y), (box[2] - 1, y)))
    ordered = sorted(set(points))

    def cross(o: tuple[int, int], a: tuple[int, int], b: tuple[int, int]) -> int:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[int, int]] = []
    upper: list[tuple[int, int]] = []
    for point in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    for point in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    hull = lower[:-1] + upper[:-1]
    envelope = Image.new("L", binary.size, 0)
    draw = ImageDraw.Draw(envelope)
    if len(hull) >= 3:
        draw.polygon(hull, fill=255)
    elif len(hull) == 2:
        draw.line(hull, fill=255, width=1)
    envelope = ImageChops.lighter(envelope, binary)
    if dilation_px:
        envelope = envelope.filter(ImageFilter.MaxFilter(2 * dilation_px + 1))
    validated = validate_mask_png(
        encode_binary_mask(envelope), width=mask.width, height=mask.height
    )
    if validated.area_pixels > max_fraction * mask.width * mask.height:
        raise SupportPreviewError("envelope_area_fraction_exceeded")
    return validated


@dataclass(frozen=True, slots=True)
class RelationExclusion:
    """One mask the relation envelope must not touch, with its measured overlap."""

    exclusion_id: str
    mask_sha256: str
    area_pixels: int
    overlap_pixels: int


@dataclass(frozen=True, slots=True)
class RelationEnvelopeGeometry:
    """Deterministic, non-authoritative relation geometry on the native canvas."""

    union: ValidatedMask
    envelope: ValidatedMask
    exclusions: tuple[RelationExclusion, ...]
    exclusion_set_sha256: str
    added_area_pixels: int

    @property
    def overlapping(self) -> tuple[RelationExclusion, ...]:
        return tuple(item for item in self.exclusions if item.overlap_pixels)


def relation_exclusion_set_sha256(items: tuple[tuple[str, str], ...]) -> str:
    """Digest of the complete ``(exclusion_id, mask_sha256)`` inventory, order-free."""
    return hashlib.sha256(
        _RELATION_EXCLUSION_DOMAIN
        + canonical_json([{"exclusion_id": key, "mask_sha256": value} for key, value in items])
    ).hexdigest()


def relation_envelope_geometry(
    holder: ValidatedMask,
    held_object: ValidatedMask,
    exclusions: tuple[tuple[str, bytes], ...],
    *,
    dilation_px: int,
    max_fraction: float,
) -> RelationEnvelopeGeometry:
    """Hull of both participant masks plus dilation, measured against every exclusion.

    ``exclusions`` is the complete inventory of masks outside the group: every
    unselected frozen candidate and every out-of-group support. Overlaps are counted,
    never subtracted; the caller refuses on any nonzero count.
    """
    width, height = holder.width, holder.height
    if (held_object.width, held_object.height) != (width, height):
        raise SupportPreviewError("relation_envelope_binding_invalid")
    keys = tuple(key for key, _ in exclusions)
    if len(keys) != len(set(keys)):
        raise SupportPreviewError("relation_envelope_binding_invalid")
    union = combine_masks((holder.png, held_object.png), width=width, height=height)
    envelope = interaction_envelope(union, dilation_px=dilation_px, max_fraction=max_fraction)
    inside = intersect_masks((union.png, envelope.png), width=width, height=height)
    if inside is None or inside.area_pixels != union.area_pixels:
        # U must lie inside E; the hull construction guarantees it, so this is a guard.
        raise SupportPreviewError("relation_envelope_binding_invalid")
    measured: list[RelationExclusion] = []
    for key, data in sorted(exclusions):
        mask = validate_mask_png(data, width=width, height=height)
        overlap = intersect_masks((envelope.png, mask.png), width=width, height=height)
        measured.append(
            RelationExclusion(
                exclusion_id=key,
                mask_sha256=mask.sha256,
                area_pixels=mask.area_pixels,
                overlap_pixels=0 if overlap is None else overlap.area_pixels,
            )
        )
    return RelationEnvelopeGeometry(
        union=union,
        envelope=envelope,
        exclusions=tuple(measured),
        exclusion_set_sha256=relation_exclusion_set_sha256(
            tuple((item.exclusion_id, item.mask_sha256) for item in measured)
        ),
        added_area_pixels=envelope.area_pixels - union.area_pixels,
    )


def relation_review_overlay(
    source_bytes: bytes, geometry: RelationEnvelopeGeometry, exclusion_masks: tuple[bytes, ...]
) -> bytes:
    """Native-resolution review image: envelope tinted green, then exclusions red.

    Protocol-bound colours at half opacity, lossless PNG and never thumbnailed, so the
    reviewer can inspect unqueried objects inside the envelope (N055 gate 6). Exact
    membership comes from the separate native mask files, not from this picture.
    """
    with Image.open(io.BytesIO(source_bytes)) as decoded:
        canvas = decoded.convert("RGB")
    if canvas.size != (geometry.envelope.width, geometry.envelope.height):
        raise SupportPreviewError("relation_envelope_binding_invalid")
    layers = [(geometry.envelope.png, (0, 200, 0))]
    layers.extend((item, (255, 0, 0)) for item in exclusion_masks)
    for mask_png, colour in layers:
        with Image.open(io.BytesIO(mask_png)) as decoded_mask:
            alpha = decoded_mask.convert("L").point(lambda pixel: pixel // 2)
        if alpha.size != canvas.size:
            raise SupportPreviewError("relation_envelope_binding_invalid")
        canvas.paste(Image.new("RGB", canvas.size, colour), (0, 0), alpha)
    with io.BytesIO() as output:
        canvas.save(output, format="PNG", optimize=False, compress_level=9)
        return output.getvalue()


def _region_overlay(source_bytes: bytes, masks: tuple[bytes, ...], max_side: int) -> bytes:
    with Image.open(io.BytesIO(source_bytes)) as decoded:
        source = decoded.convert("RGB")
    # Protocol-bound red overlay, half opacity, lossless PNG; labels are region-scoped
    # in the manifest. Pixel membership comes only from validated SAM masks.
    for mask in masks:
        with Image.open(io.BytesIO(mask)) as decoded_mask:
            alpha = decoded_mask.convert("L").point(lambda pixel: pixel // 2)
        source.paste(Image.new("RGB", source.size, (255, 0, 0)), (0, 0), alpha)
    source.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    with io.BytesIO() as output:
        source.save(output, format="PNG", optimize=False, compress_level=9)
        return output.getvalue()


def create_support_preview(
    request: SupportAssemblyRequest,
    executor: SamSupportExecutor,
    *,
    max_bytes: int,
    monotonic: Callable[[], float] = time.monotonic,
    cancel_requested: Callable[[], bool] = lambda: False,
) -> bytes:
    """Run one bounded batched SAM request; publish nothing until it is complete."""
    from .support_assembly import (
        _sam_response_sha256,
        _sam_work_item,
        _source_payload,
        _validate_sam_response,
        policy_sha256,
    )

    settings = request.support_preview_settings
    if settings is None:
        raise SupportPreviewError("support_preview_unconfigured")
    existing = tuple(r for r in request.reviewed_plan.plan.regions if r.kind is RegionKind.EXISTING)
    response: SamResponse | None = None
    work_item = None
    deadline = min(
        float("inf") if request.deadline_monotonic is None else request.deadline_monotonic,
        monotonic() + request.sam_timeout_seconds,
    )
    if existing:
        if request.expected_sam_provenance is None:
            raise SupportPreviewError("sam_provenance_unavailable")
        work_item = _sam_work_item(request, _source_payload(request), existing)
        remaining = min(request.sam_timeout_seconds, deadline - monotonic())
        if remaining <= 0 or cancel_requested():
            raise SupportPreviewError("support_deadline_expired")
        try:
            response = executor.segment(work_item, timeout_seconds=float(remaining))
        except Exception as error:
            detail_code = _closed_identifier(getattr(error, "code", None))
            error_class = _closed_identifier(type(error).__name__) or "Exception"
            code = (
                "sam_startup_timed_out"
                if detail_code == "startup_timed_out"
                else "sam_execution_failed"
            )
            logger.warning(
                "%s error_class=%s error_code=%s",
                code,
                error_class,
                detail_code or "none",
                extra={
                    "reason_code": code,
                    "error_class": error_class,
                    "error_code": detail_code,
                },
            )
            raise SupportPreviewError(code, detail_code=detail_code) from None
        if _validate_sam_response(work_item, response) is not None:
            raise SupportPreviewError("sam_response_invalid")
        if response.provenance != request.expected_sam_provenance:
            raise SupportPreviewError("sam_provenance_mismatch")
    regions: list[PreviewRegion] = []
    if response is not None:
        for region, result in zip(existing, response.results, strict=True):
            if monotonic() >= deadline or cancel_requested():
                raise SupportPreviewError("support_deadline_expired")
            masks = _validated_candidate_masks(response, region.id, request)
            ids = tuple(c.candidate_id for c in result.candidates)
            reason = None
            if not ids:
                reason = "sam_no_candidates"
            elif result.status != "detected":
                reason = "sam_" + result.status
            elif (
                region.selection in PLURAL_SELECTIONS and len(ids) > settings.max_plural_candidates
            ):
                reason = "plural_candidate_limit_exceeded"
            envelope = None
            operations = {
                e.operation for e in request.reviewed_plan.plan.edits if region.id in e.region_ids
            }
            if (
                region.selection is RegionSelection.ALL
                and len(ids) > 1
                and operations
                and operations.issubset(LAYOUT_CHANGING_OPERATIONS)
                and reason is None
            ):
                if not request.policy.allow_layout_change:
                    reason = "layout_change_not_permitted"
                else:
                    size = _size(request)
                    try:
                        envelope = interaction_envelope(
                            combine_masks(masks, width=size[0], height=size[1]),
                            dilation_px=settings.envelope_dilation_px,
                            max_fraction=settings.max_envelope_fraction,
                        )
                    except SupportPreviewError as error:
                        reason = str(error)
            overlay = _region_overlay(
                request.source_bytes,
                masks if envelope is None else (envelope.png,),
                settings.preview_max_side,
            )
            regions.append(
                PreviewRegion(
                    region_id=region.id,
                    candidate_ids=ids,
                    overlay_png_base64=base64.b64encode(overlay).decode("ascii"),
                    overlay_sha256=hashlib.sha256(overlay).hexdigest(),
                    reason_code=reason,
                    envelope_png_base64=None
                    if envelope is None
                    else base64.b64encode(envelope.png).decode("ascii"),
                    envelope_sha256=None if envelope is None else envelope.sha256,
                    envelope_area_pixels=None if envelope is None else envelope.area_pixels,
                    envelope_box_xyxy=None
                    if envelope is None
                    else (envelope.box.x0, envelope.box.y0, envelope.box.x1, envelope.box.y1),
                )
            )
    provenance = request.reviewed_plan.provenance
    preview = FrozenSupportPreview(
        schema_version="correction-support-preview-v1",
        job_id=request.job_id,
        source_sha256=provenance.source_sha256,
        plan_sha256=provenance.plan_sha256,
        config_sha256=provenance.config_sha256,
        policy_sha256=policy_sha256(request.policy),
        sam_request_sha256=sam_segmentation_identity(
            None if work_item is None else work_item.request
        ),
        sam_response_sha256=(
            hashlib.sha256(b"null").hexdigest()
            if response is None
            else _sam_response_sha256(response)
        ),
        response=response,
        regions=tuple(regions),
    )
    payload = canonical_json(preview.model_dump(mode="json"))
    if len(payload) > max_bytes:
        raise SupportPreviewError("support_preview_size_exceeded")
    if monotonic() >= deadline or cancel_requested():
        raise SupportPreviewError("support_deadline_expired")
    return payload


def _validated_candidate_masks(
    response: SamResponse, region_id: str, request: SupportAssemblyRequest
) -> tuple[bytes, ...]:
    result = next(r for r in response.results if r.query_id == region_id)
    ids = [c.candidate_id for c in result.candidates]
    if len(ids) != len(set(ids)):
        raise SupportPreviewError("sam_candidate_invalid")
    size = _size(request)
    masks = []
    for candidate in result.candidates:
        data = base64.b64decode(candidate.mask_png_base64, validate=True)
        mask = validate_mask_png(data, width=size[0], height=size[1])
        if mask.sha256 != candidate.mask_sha256 or mask.area_pixels != candidate.area_pixels:
            raise SupportPreviewError("sam_candidate_invalid")
        masks.append(data)
    return tuple(masks)


def _size(request: SupportAssemblyRequest) -> tuple[int, int]:
    from .support_assembly import _source_payload

    size = _source_payload(request).descriptor.size
    return size.width, size.height


def validate_frozen_preview(
    payload: bytes, request: SupportAssemblyRequest, *, max_bytes: int
) -> FrozenSupportPreview:
    """Recheck exact canonical bytes, all bindings and all mask/overlay artifacts."""
    from .support_assembly import (
        _sam_response_sha256,
        _sam_work_item,
        _source_payload,
        _validate_sam_response,
        policy_sha256,
    )

    if not payload or len(payload) > max_bytes:
        raise SupportPreviewError("support_preview_size_exceeded")
    try:
        preview = validate_json_bounded(
            FrozenSupportPreview, payload, strict=True, max_depth=MAX_STORED_JSON_DEPTH
        )
    except ValueError:
        raise SupportPreviewError("support_preview_invalid") from None
    if canonical_json(preview.model_dump(mode="json")) != payload:
        raise SupportPreviewError("support_preview_noncanonical")
    provenance = request.reviewed_plan.provenance
    if (
        preview.job_id != request.job_id
        or preview.source_sha256 != provenance.source_sha256
        or preview.plan_sha256 != provenance.plan_sha256
        or preview.config_sha256 != provenance.config_sha256
        or preview.policy_sha256 != policy_sha256(request.policy)
        or hashlib.sha256(request.source_bytes).hexdigest() != preview.source_sha256
    ):
        raise SupportPreviewError("support_preview_binding_mismatch")
    existing = tuple(r for r in request.reviewed_plan.plan.regions if r.kind is RegionKind.EXISTING)
    if tuple(r.region_id for r in preview.regions) != tuple(r.id for r in existing):
        raise SupportPreviewError("support_preview_regions_mismatch")
    if existing:
        response = preview.response
        work = _sam_work_item(request, _source_payload(request), existing)
        if (
            response is None
            or _validate_sam_response(work, response) is not None
            or response.provenance != request.expected_sam_provenance
            or _sam_response_sha256(response) != preview.sam_response_sha256
            or sam_segmentation_identity(work.request) != preview.sam_request_sha256
        ):
            raise SupportPreviewError("sam_frozen_preview_mismatch")
        settings = request.support_preview_settings
        if not isinstance(settings, SupportPreviewSettings):
            raise SupportPreviewError("support_preview_unconfigured")
        for region, result in zip(preview.regions, response.results, strict=True):
            _validated_candidate_masks(response, region.region_id, request)
            overlay = base64.b64decode(region.overlay_png_base64, validate=True)
            if (
                region.candidate_ids != tuple(c.candidate_id for c in result.candidates)
                or hashlib.sha256(overlay).hexdigest() != region.overlay_sha256
            ):
                raise SupportPreviewError("support_preview_artifact_mismatch")

        # Rebuild without inference to verify all deterministic geometry, reasons and
        # overlays. This also rejects forged envelope metadata, not only mask bytes.
        class FrozenExecutor:
            def segment(self, work_item: object, *, timeout_seconds: float) -> SamResponse:
                assert response is not None
                return response

        from dataclasses import replace

        rebuilt = create_support_preview(
            replace(request, deadline_monotonic=None), FrozenExecutor(), max_bytes=max_bytes
        )
        if rebuilt != payload:
            raise SupportPreviewError("support_preview_artifact_mismatch")
    elif (
        preview.response is not None
        or preview.sam_response_sha256 != hashlib.sha256(b"null").hexdigest()
        or preview.sam_request_sha256 != hashlib.sha256(b"null").hexdigest()
    ):
        raise SupportPreviewError("sam_frozen_preview_mismatch")
    return preview
