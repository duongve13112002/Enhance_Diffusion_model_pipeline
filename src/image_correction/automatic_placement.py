"""Automatic ADD placement selection (R-193, R-194, R-195).

In ``review.mode: automatic`` the VLM proposal that C2 already parsed is re-derived from
the stored planning evidence, bounded by configured limits and recorded as an
``AutomaticPlacementRecord`` whose actor is ``automatic-mode``. The record is evidence
only: it is not a ``PlacementSourceAttestation``, a final-count attestation or any other
human attestation, and nothing in this module grants authority. Only the execution
registry turns a record into the process-local ``RegistryResolvedPlacement``, after
deriving every fact again from the stored request and planning evidence.

Fail-closed allowlist: a selection is accepted only when every check in
``check_selection`` passes; any doubt raises ``AutomaticPlacementError`` with one fixed
reason code. Reason codes never contain prompt, reply or model text.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from image_correction.add_counts import COUNT_VALUE_MAX, CountForm
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    ObservationType,
    PlacementPlanData,
    RegionKind,
    RequirementKind,
    RequirementStatus,
)
from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    AuditReceiptError,
    audit_receipt_view,
    bind_audit_receipt,
    bind_user_reference_audit,
    configured_audit_identity,
    parse_audit_receipt,
    refuse_undeclared_audit_pictures,
    verify_audit_receipt,
)
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.auto_reference_artifacts import (
    StoredReplyError,
    verify_placement_pictures,
    verify_stored_replies,
)
from image_correction.auto_reference_evidence import AutoReferenceEvidence
from image_correction.auto_reference_synthesis import verify_auto_plan
from image_correction.automatic_review import AUTOMATIC_REVIEWER_ID, AutomaticRefusal
from image_correction.config import (
    AutomaticAddSettings,
    PlacementPlanningSettings,
    PlacementSemanticGuardSettings,
    ResolvedRuntimeSettings,
)
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    RegistryId,
    Sha256Digest,
)
from image_correction.correction_gate import (
    CorrectionReviewBundle,
    PreEditorOutcome,
    bind_placement_receipt,
    unchanged_placement_reference_sha256,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobStore,
    DurableCorrectionJob,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.language_fields import ledger_count_readings
from image_correction.observation_audit import (
    MAX_PLAN_KINDS,
    PLACEMENT_COORDINATE_SCALE,
    AnchorObservation,
    AuditAddedQuantity,
    EditProposal,
    ObservationVerdict,
    PlacementCode,
    PlacementDecision,
    PlacementLimits,
    PlacementSession,
    assemble_audit_plan,
    openai_added_quantities,
    placement_prompt_revision,
    placement_proposal_groups,
    verify_anchor_observation_evidence,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_reconciliation import reconcile_audit_plan
from image_correction.reviewed_placement import PendingPlacementEvidence, canonical_data
from image_correction.safe_artifact_io import read_at_most
from image_correction.sam3_contracts import NormalizedBox
from image_correction.user_supplied_references import (
    USER_REFERENCE_MODE_KEY,
    USER_REFERENCE_MODE_OPTIONAL,
    declared_user_references,
)
from image_correction.vlm_provider_ids import PROVIDER_OPENAI

if TYPE_CHECKING:
    from image_correction.reviewed_authorizations import ReviewedExecutionRegistry

# Protocol-bound: schema literal, media type and domain of the record; deliberately
# different from every F4 placement schema so no human decoder can accept these bytes.
AUTOMATIC_PLACEMENT_SCHEMA: Final = "correction-automatic-placement-v1"
AUTOMATIC_PLACEMENT_MEDIA_TYPE: Final = (
    "application/vnd.image-correction.automatic-placement+json;version=1"
)
# Protocol-bound parser ceiling derived from the record bounds (D4): at most
# MAX_PLAN_KINDS * COUNT_VALUE_MAX = 63_936 boxes of at most 22 canonical bytes
# ("[1000,1000,1000,1000],") is 1_406_592 bytes; the 63 additional kinds and the fixed
# fields add well under 64 KiB, so 2 MiB holds every valid record.
AUTOMATIC_PLACEMENT_MAX_BYTES: Final = 2_097_152
_RECORD_DOMAIN: Final = b"image-correction/automatic-placement/v1\0"

# Protocol-bound, fine-grained job reason codes (R-190 grammar ``^[a-z][a-z0-9_.:-]{0,127}$``).
REASON_PROPOSAL_INVALID: Final = "automatic_add_proposal_invalid"
REASON_COUNT_MISMATCH: Final = "automatic_add_count_mismatch"
REASON_REPLY_BOUNDS: Final = "automatic_add_reply_bounds"
REASON_COUNT_UNESTABLISHED: Final = "automatic_add_count_unestablished"
REASON_ORDINAL_COUNT_MISMATCH: Final = "automatic_add_ordinal_count_mismatch"
REASON_OUT_OF_HOST_OR_REGION: Final = "automatic_add_out_of_host_or_region"
REASON_OUT_OF_IMAGE: Final = "automatic_add_out_of_image"
REASON_AREA_OUT_OF_RANGE: Final = "automatic_add_area_out_of_range"
REASON_ASPECT_OUT_OF_RANGE: Final = "automatic_add_aspect_out_of_range"
REASON_PROTECTED_OVERLAP: Final = "automatic_add_protected_overlap"
REASON_BOXES_OVERLAP: Final = "automatic_add_boxes_overlap"
REASON_AUTO_REFERENCE_UNSUPPORTED: Final = "automatic_add_auto_reference_unsupported"
REASON_NOT_ADD: Final = "automatic_add_not_applicable"
# Decision 282e: an ordinal request whose instance is already visible adds nothing.
REASON_NOTHING_TO_ADD: Final = "automatic_add_nothing_to_add"
# Q4: the placement calls could not finish within the configured planning budget.
REASON_DEADLINE_EXCEEDED: Final = "automatic_add_deadline_exceeded"
# The selection does not fit the record's protocol bounds (AUTOMATIC_PLACEMENT_MAX_BYTES).
REASON_RECORD_BOUNDS: Final = "automatic_add_record_bounds"
# Decision 287a ``replan``: no re-planner is composed or it failed outside a named refusal.
PLACEMENT_REPLAN_UNAVAILABLE: Final = "placement_replan_unavailable"
# Route k's evidence, record or bundle does not bind route k (never another route's boxes).
PLACEMENT_ROUTE_BINDING_MISMATCH: Final = "placement_route_binding_mismatch"
AUTOMATIC_ADD_REASONS: Final = frozenset(
    {
        REASON_PROPOSAL_INVALID,
        REASON_COUNT_MISMATCH,
        REASON_REPLY_BOUNDS,
        REASON_COUNT_UNESTABLISHED,
        REASON_ORDINAL_COUNT_MISMATCH,
        REASON_OUT_OF_HOST_OR_REGION,
        REASON_OUT_OF_IMAGE,
        REASON_AREA_OUT_OF_RANGE,
        REASON_ASPECT_OUT_OF_RANGE,
        REASON_PROTECTED_OVERLAP,
        REASON_BOXES_OVERLAP,
        REASON_AUTO_REFERENCE_UNSUPPORTED,
        REASON_NOT_ADD,
        REASON_NOTHING_TO_ADD,
        REASON_DEADLINE_EXCEEDED,
        REASON_RECORD_BOUNDS,
    }
)
# Protocol-bound mapping of a C2 refusal to the fine-grained automatic reason; any code
# not listed keeps its own ``PlacementCode`` value, which already fits the grammar.
_PLACEMENT_CODE_REASONS: Final[dict[str, str]] = {
    PlacementCode.RESPONSE_INVALID.value: REASON_PROPOSAL_INVALID,
    PlacementCode.UNRESOLVED.value: REASON_PROPOSAL_INVALID,
    PlacementCode.BOX_INVALID.value: REASON_PROPOSAL_INVALID,
    PlacementCode.KEEP_EVIDENCE_MISSING.value: REASON_PROPOSAL_INVALID,
    PlacementCode.COUNT_UNESTABLISHED.value: REASON_COUNT_UNESTABLISHED,
    PlacementCode.REPLY_BOUNDS.value: REASON_REPLY_BOUNDS,
    PlacementCode.COUNT_INCONSISTENT.value: REASON_COUNT_MISMATCH,
    PlacementCode.SIZE_OUT_OF_BOUNDS.value: REASON_AREA_OUT_OF_RANGE,
    PlacementCode.TOUCHES_PROTECTED.value: REASON_PROTECTED_OVERLAP,
    PlacementCode.RELATION_UNSATISFIED.value: REASON_OUT_OF_HOST_OR_REGION,
    PlacementCode.BOXES_OVERLAP.value: REASON_BOXES_OVERLAP,
    PlacementCode.DEADLINE_EXCEEDED.value: REASON_DEADLINE_EXCEEDED,
    # A kind the session never decided: replayed evidence that stops early is not genuine.
    PlacementCode.NOT_ATTEMPTED.value: REASON_PROPOSAL_INVALID,
}

IntBox = tuple[int, int, int, int]
_Coordinate = Annotated[StrictInt, Field(ge=0, le=PLACEMENT_COORDINATE_SCALE)]
_RecordBox = tuple[_Coordinate, _Coordinate, _Coordinate, _Coordinate]


class AutomaticPlacementError(ValueError):
    """A selection failed a fail-closed check; ``reason_code`` is a fixed constant.

    ``detail`` carries the numbers behind the refusal (requested, how many fit); it is
    never user text and never part of the reason code.
    """

    def __init__(self, reason_code: str, detail: str = "") -> None:
        super().__init__(f"{reason_code}: {detail}" if detail else reason_code)
        self.reason_code = reason_code
        self.detail = detail


def reason_for_placement_code(code: str) -> str:
    """Map a C2 ``PlacementCode`` value to the automatic reason (R-190 fine-grained)."""

    mapped = _PLACEMENT_CODE_REASONS.get(code)
    if mapped is not None:
        return mapped
    return "automatic_add_" + code.removeprefix("placement_")


class _RecordData(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class AutomaticPlacementKind(_RecordData):
    """One further object kind of a multi-kind selection (decision 282b)."""

    reply_sha256: Sha256Digest
    host_region_id: RegistryId | None
    box_count: int = Field(ge=1, le=COUNT_VALUE_MAX)


class AutomaticPlacementRecord(_RecordData):
    """Automatic ADD selection bound to one job; never a human attestation."""

    schema_version: Literal["correction-automatic-placement-v1"]
    actor_id: Literal["automatic-mode"]
    job_id: RegistryId
    job_actor_id: RegistryId
    request_sha256: Sha256Digest
    planning_evidence_sha256: Sha256Digest
    stopped_plan_sha256: Sha256Digest
    plan_sha256: Sha256Digest
    reply_sha256: Sha256Digest
    source_sha256: Sha256Digest
    source_width: int = Field(ge=1)
    source_height: int = Field(ge=1)
    config_sha256: Sha256Digest
    policy_sha256: Sha256Digest
    ledger_sha256: Sha256Digest
    # Selected footprints on the 0..1000 wire grid, in plan order; the first kind's boxes
    # come first, then each entry of ``additional_kinds`` in order.
    boxes: Annotated[
        tuple[_RecordBox, ...],
        Field(min_length=1, max_length=MAX_PLAN_KINDS * COUNT_VALUE_MAX),
    ]
    # ``reply_sha256`` and ``host_region_id`` describe the first object kind.
    host_region_id: RegistryId | None
    # Omitted while empty, so a single-kind record keeps its exact v1 bytes.
    additional_kinds: Annotated[
        tuple[AutomaticPlacementKind, ...], Field(max_length=MAX_PLAN_KINDS - 1)
    ] = Field(default=(), exclude_if=lambda value: not value)
    # The route this selection binds and its frozen seed. P3-6: by default a placement job
    # has no editor fallback and runs only route 0 (ordered_service_ids[0]); under decision
    # 287a ``replan`` each fallback route k >= 1 gets its own record naming route k.
    service_id: RegistryId
    capability_id: RegistryId
    editor_seed: Annotated[int, Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)] | None
    # The frozen limits in force; the registry compares them with the live configuration.
    limits: AutomaticAddSettings
    # Decision 804: SHA-256 of canonical ``AutoReferenceEvidence`` JSON; omitted when None so
    # records without automatic references keep their exact serialized bytes.
    auto_references_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


@dataclass(frozen=True, slots=True)
class DerivedSelection:
    """Everything re-derived from stored evidence; no field is read from a record."""

    plan_payload: dict[str, Any]
    plan_sha256: str
    # One entry per object kind, in group order (decision 282b).
    reply_sha256s: tuple[str, ...]
    host_region_ids: tuple[str | None, ...]
    box_counts: tuple[int, ...]
    boxes: tuple[IntBox, ...]
    protected_boxes: tuple[tuple[float, float, float, float], ...]
    expected_count: int


def encode_record(record: AutomaticPlacementRecord) -> bytes:
    payload = canonical_data(record.model_dump(mode="json"))
    if decode_record(payload) != record:
        raise ValueError("automatic placement record does not round-trip")
    return payload


def decode_record(payload: bytes) -> AutomaticPlacementRecord:
    """Strict canonical decode: unique keys, bounded depth, exact canonical bytes."""

    if type(payload) is not bytes or not payload or len(payload) > AUTOMATIC_PLACEMENT_MAX_BYTES:
        raise ValueError("automatic placement record is empty or oversized")

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("automatic placement record has duplicate keys")
            result[key] = value
        return result

    def reject_constant(_: str) -> None:
        raise ValueError("automatic placement record has non-finite data")

    try:
        loads_bounded(
            payload,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=unique,
            parse_constant=reject_constant,
        )
        record = AutomaticPlacementRecord.model_validate_json(payload)
    except (ValidationError, UnicodeDecodeError, RecursionError, json.JSONDecodeError) as error:
        raise ValueError("automatic placement record is invalid") from error
    if canonical_data(record.model_dump(mode="json")) != payload:
        raise ValueError("automatic placement record bytes are not canonical")
    return record


def record_sha256(payload: bytes) -> str:
    return hashlib.sha256(_RECORD_DOMAIN + payload).hexdigest()


# Protocol-bound: F4 proposal ids start with ``placement-``, so this prefix identifies an
# automatic selection wherever only the authority's proposal id is at hand.
AUTOMATIC_PROPOSAL_PREFIX: Final = "automatic-"


def proposal_id_for(job_id: str, record_digest: str) -> str:
    return (
        AUTOMATIC_PROPOSAL_PREFIX
        + hashlib.sha256(f"{job_id}\0{record_digest}".encode()).hexdigest()[:32]
    )


def placement_limits(
    settings: PlacementPlanningSettings,
    guard: PlacementSemanticGuardSettings | None,
    *,
    ordinal_requests: bool = False,
    automatic: bool = False,
) -> PlacementLimits:
    return PlacementLimits(
        **settings.model_dump(exclude={"enabled"}),
        ordinal_requests=ordinal_requests,
        automatic=automatic,
    )


def _pixel_box(box: IntBox, width: int, height: int) -> tuple[int, int, int, int]:
    from image_correction.masking import normalized_box_to_pixels

    scale = float(PLACEMENT_COORDINATE_SCALE)
    pixels = normalized_box_to_pixels(
        NormalizedBox(x0=box[0] / scale, y0=box[1] / scale, x1=box[2] / scale, y1=box[3] / scale),
        width,
        height,
    )
    return pixels.x0, pixels.y0, pixels.x1, pixels.y1


def _rectangles_intersect(
    left: tuple[int, int, int, int], right: tuple[int, int, int, int]
) -> bool:
    return min(left[2], right[2]) > max(left[0], right[0]) and min(left[3], right[3]) > max(
        left[1], right[1]
    )


def _any_rectangles_intersect(rectangles: tuple[tuple[int, int, int, int], ...]) -> bool:
    """Whether any two half-open pixel rectangles share a pixel (``_rectangles_intersect``).

    D4 selections may hold tens of thousands of boxes, so pairs are not enumerated: each
    rectangle is painted on the grid of the distinct edges. Two rectangles overlap exactly
    when they share a cell of that grid. Wire boxes give at most 1001 distinct pixel edges
    per axis, so the grid and the painting stay bounded whatever the count.
    """

    import numpy as np

    xs = sorted({value for item in rectangles for value in (item[0], item[2])})
    ys = sorted({value for item in rectangles for value in (item[1], item[3])})
    column = {value: index for index, value in enumerate(xs)}
    row = {value: index for index, value in enumerate(ys)}
    painted = np.zeros((max(len(ys) - 1, 1), max(len(xs) - 1, 1)), dtype=bool)
    for x0, y0, x1, y1 in rectangles:
        cells = painted[row[y0] : row[y1], column[x0] : column[x1]]
        if cells.any():
            return True
        cells[...] = True
    return False


def _to_wire_box(box: tuple[float, float, float, float]) -> IntBox:
    scale = PLACEMENT_COORDINATE_SCALE
    result = (
        round(box[0] * scale),
        round(box[1] * scale),
        round(box[2] * scale),
        round(box[3] * scale),
    )
    if any(result[i] / scale != box[i] for i in range(4)):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    return result


def check_selection(
    boxes: tuple[IntBox, ...],
    *,
    expected_count: int,
    width: int,
    height: int,
    limits: AutomaticAddSettings,
    protected_boxes: tuple[tuple[float, float, float, float], ...],
    plan_region_boxes: tuple[IntBox, ...],
) -> None:
    """Fail-closed validation of one selection; the first failing check wins.

    Areas use the normalized fraction; aspect, disjointness and protected overlap use
    outward-rounded source pixels (the same rounding that rasterizes a mask), so each check
    equals what the editor mask would contain. ``width``/``height`` are the bound,
    EXIF-normalized source size; nothing here reads image metadata.
    """

    if type(expected_count) is not int or expected_count < 1 or len(boxes) != expected_count:
        raise AutomaticPlacementError(REASON_COUNT_MISMATCH)
    scale = PLACEMENT_COORDINATE_SCALE
    for box in boxes:
        if (
            len(box) != 4
            or any(type(item) is not int or not 0 <= item <= scale for item in box)
            or box[0] >= box[2]
            or box[1] >= box[3]
        ):
            raise AutomaticPlacementError(REASON_OUT_OF_IMAGE)
    pixels = tuple(_pixel_box(box, width, height) for box in boxes)
    areas = [((box[2] - box[0]) / scale) * ((box[3] - box[1]) / scale) for box in boxes]
    in_range = sum(limits.min_area_fraction <= area <= limits.max_area_fraction for area in areas)
    if in_range < len(boxes):
        raise AutomaticPlacementError(
            REASON_AREA_OUT_OF_RANGE,
            f"{len(boxes)} requested, {in_range} within the area bounds",
        )
    aspects = [(r[2] - r[0]) / (r[3] - r[1]) for r in pixels]
    shaped = sum(limits.min_aspect <= aspect <= limits.max_aspect for aspect in aspects)
    if shaped < len(boxes):
        raise AutomaticPlacementError(
            REASON_ASPECT_OUT_OF_RANGE,
            f"{len(boxes)} requested, {shaped} within the aspect bounds",
        )
    if _any_rectangles_intersect(pixels):
        raise AutomaticPlacementError(REASON_BOXES_OVERLAP)
    protected = tuple(_pixel_box(_to_wire_box(box), width, height) for box in protected_boxes)
    if any(_rectangles_intersect(rectangle, keep) for rectangle in pixels for keep in protected):
        raise AutomaticPlacementError(REASON_PROTECTED_OVERLAP)
    if tuple(boxes) != tuple(plan_region_boxes):
        raise AutomaticPlacementError(REASON_OUT_OF_HOST_OR_REGION)


def planning_readings(
    ledger: RequirementLedger, evidence: PendingPlacementEvidence
) -> tuple[tuple[ObservationVerdict, ...], dict[int, EditProposal]]:
    """The stored observation verdicts and edit proposals of a stopped ADD plan."""

    if len(evidence.observations) != len(ledger.requirements):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    indices = tuple(item.index for item in evidence.edits)
    if indices != tuple(sorted(set(indices))) or any(
        i >= len(ledger.requirements) for i in indices
    ):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    verdicts = tuple(
        ObservationVerdict(item.status, item.observation_type, item.evidence)
        for item in evidence.observations
    )
    edits = {
        item.index: EditProposal(
            item.scope,
            item.target,
            item.operation,
            item.instruction,
            selection=item.selection,
        )
        for item in evidence.edits
    }
    return verdicts, edits


def derive_selection(
    *,
    request: CorrectionRequest | CorrectionRequestV06,
    ledger: RequirementLedger,
    evidence: PendingPlacementEvidence,
    stopped_plan_sha256: str,
    planning: PlacementPlanningSettings,
    guard: PlacementSemanticGuardSettings | None,
    limits: AutomaticAddSettings,
    auto_references: AutoReferenceEvidence | None = None,
    anchor_replay: VerifiedAnchorReplay | None = None,
) -> DerivedSelection:
    """Re-run C2 on the stored evidence, then apply the automatic limits.

    Mirrors ``reviewed_placement.revalidate_proposal`` without any human proposal: groups,
    strict reply parse, geometry, finalization and plan regeneration must all agree with
    the stopped plan. The size, aspect, disjointness and mask checks are then added. A plan
    may hold one group per object kind (decision 282b); every kind must pass, and the checks
    run over the union of their boxes. The stored replies are replayed, in order, into the
    same ``PlacementSession`` schedule the audit used (kinds batched per call, D4 chunks); a
    missing, extra or unparsable reply is invalid.
    """

    # Bind the model reading to its complete source before using any declared field.
    # A changed prompt needs a new reading, regardless of its spelling or meaning.
    enhanced_sha256 = (
        None
        if request.enhanced_prompt is None
        else hashlib.sha256(request.enhanced_prompt.encode("utf-8")).hexdigest()
    )
    if (
        hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
        != ledger.original_prompt_sha256
        or enhanced_sha256 != ledger.enhanced_prompt_sha256
    ):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    if auto_references is not None:
        if (
            guard is None
            or auto_references.ledger_sha256 != ledger.sha256
            or auto_references.plan_synthesis is not None
        ):
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        entities = {item.id for item in ledger.requirements if item.kind is RequirementKind.ENTITY}
        recorded = {item.ledger_id for item in auto_references.keywords}
        recorded |= {item.requirement_id for item in auto_references.excluded}
        if not recorded <= entities:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    verdicts, edits = planning_readings(ledger, evidence)
    placement_limit = placement_limits(
        planning, guard, ordinal_requests=limits.ordinal_requests, automatic=True
    )
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=edits,
        policy=request.policy,
        limits=placement_limit,
    )
    if not grouped.groups or grouped.failures:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    payloads = evidence.reply_payloads
    try:
        count_verdicts = evidence.count_verdicts(request, ledger)
    except ValueError as error:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
    session = PlacementSession(
        ledger=ledger,
        plan=grouped,
        limits=placement_limit,
        original_prompt=request.original_prompt,
        count_verdicts=count_verdicts,
        added_quantities=() if anchor_replay is None else anchor_replay.added_quantities,
        anchor_observations=() if anchor_replay is None else anchor_replay.observations,
        source_sha256=request.source_sha256,
    )
    pending = list(payloads)
    revisions = None if anchor_replay is None else anchor_replay.placement_revisions
    while (call := session.next_call()) is not None:
        if not pending:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        if revisions is not None and (
            call.index >= len(revisions)
            or revisions[call.index] != placement_prompt_revision(ledger, call.groups)
        ):
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        try:
            replies = session.parse(call, pending.pop(0))
        except (ValidationError, ValueError, TypeError) as error:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
        session.record(call, replies)
    if pending:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    outcome = session.outcome()
    _raise_refusal(session, outcome.decisions)
    decisions = outcome.decisions
    if len(outcome.accepted()) != len(grouped.groups):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    expected_counts: list[int] = []
    reply_digests: list[str] = []
    for decision in decisions:
        call_index = session.first_call_index(decision.group.slot)
        if call_index is None:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        # Validation derived this from the cross-checked reading: the merged new boxes.
        expected_counts.append(len(decision.new_boxes))
        reply_digests.append(hashlib.sha256(canonical_data(payloads[call_index])).hexdigest())
    regenerated = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=edits,
        placements=outcome,
        original_prompt=request.original_prompt,
        count_verdicts=count_verdicts,
    )
    # The regenerated plan must equal the candidate plan the planner stopped with.
    plan_sha256 = hashlib.sha256(canonical_data(regenerated)).hexdigest()
    if canonical_data(regenerated) != canonical_data(evidence.candidate_plan_payload):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    from image_correction.audit_plan import AuditPlanValidationContext

    try:
        data = PlacementPlanData.validate_payload(
            regenerated,
            context=AuditPlanValidationContext(
                original_prompt=request.original_prompt, policy=request.policy
            ),
        )
    except (ValidationError, ValueError) as error:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
    if auto_references is not None:
        try:
            verify_auto_plan(auto_references, data)
        except (KeyError, TypeError, ValueError) as error:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
        has_ref_edit = any(item.decision == "reference_edit" for item in auto_references.keywords)
        proof = auto_references.model_text_reading
        if has_ref_edit:
            if (
                auto_references.bundle_sha256 is None
                or proof is None
                or not proof.roster
                or proof.roster[0] != request.source_sha256
            ):
                raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        elif proof is not None:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    placement_regions = tuple(item for item in data.regions if item.kind is RegionKind.PLACEMENT)
    if not placement_regions or len(data.edits) != len(decisions):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    by_id = {item.id: item for item in placement_regions}
    host_region_ids: list[str | None] = []
    for edit in data.edits:
        hosts = {by_id[item].parent_region_id for item in edit.region_ids if item in by_id}
        if len(hosts) != 1:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        host_region_ids.append(next(iter(hosts)))
    selected = tuple(_to_wire_box(box) for item in decisions for box in item.new_boxes)
    protected = tuple(box for item in decisions for box in item.protected)
    region_boxes: list[IntBox] = []
    for region in placement_regions:
        if region.box_xyxy_norm is None:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        corner = region.box_xyxy_norm
        region_boxes.append(_to_wire_box(corner))
    expected_count = sum(expected_counts)
    check_selection(
        selected,
        expected_count=expected_count,
        width=request.source_size.width,
        height=request.source_size.height,
        limits=limits,
        protected_boxes=protected,
        plan_region_boxes=tuple(region_boxes),
    )
    return DerivedSelection(
        plan_payload=regenerated,
        plan_sha256=plan_sha256,
        reply_sha256s=tuple(reply_digests),
        host_region_ids=tuple(host_region_ids),
        box_counts=tuple(len(item.new_boxes) for item in decisions),
        boxes=selected,
        protected_boxes=protected,
        expected_count=expected_count,
    )


def _raise_refusal(session: PlacementSession, decisions: tuple[PlacementDecision, ...]) -> None:
    """Raise the automatic reason of the first refused kind, in plan order.

    O1: an ordinal reading is accepted only with exactly n - 1 visible, and then adds exactly
    one object. A kind the session stopped before deciding is reported only when no kind was
    refused.
    """

    for decision in decisions:
        reply = session.first_reply(decision.group.slot)
        code = decision.code
        if code is None or code is PlacementCode.NOT_ATTEMPTED:
            continue
        if (
            code is PlacementCode.COUNT_INCONSISTENT
            and reply is not None
            and reply.reading.form is CountForm.ORDINAL
        ):
            raise AutomaticPlacementError(REASON_ORDINAL_COUNT_MISMATCH)
        raise AutomaticPlacementError(reason_for_placement_code(code.value), decision.detail)
    if any(item.code is not None for item in decisions):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)


def protected_mask_pngs(
    protected_boxes: tuple[tuple[float, float, float, float], ...], *, width: int, height: int
) -> tuple[bytes, ...]:
    """Rasterize the C2 protected boxes exactly as the F4 flow does, at the source size."""

    from image_correction.masking import CandidateMaskSelection, PlacementGuide, build_edit_support

    masks: list[bytes] = []
    for box in protected_boxes:
        support = build_edit_support(
            CandidateMaskSelection("review_required", None, (), "no_candidates"),
            width=width,
            height=height,
            placement=PlacementGuide(
                NormalizedBox(x0=box[0], y0=box[1], x1=box[2], y1=box[3]), True
            ),
        )
        if support.mask is None:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        masks.append(support.mask.png)
    return tuple(masks)


def build_record(
    *,
    job_id: str,
    job_actor_id: str,
    request: CorrectionRequest | CorrectionRequestV06,
    request_sha256: str,
    planning_evidence_sha256: str,
    stopped_plan_sha256: str,
    ledger: RequirementLedger,
    config_sha256: str,
    policy_sha256: str,
    limits: AutomaticAddSettings,
    derived: DerivedSelection,
    service_id: str,
    capability_id: str,
    editor_seed: int | None,
    auto_references: AutoReferenceEvidence | None = None,
) -> AutomaticPlacementRecord:
    auto_digest = (
        None
        if auto_references is None
        else hashlib.sha256(canonical_data(auto_references.model_dump(mode="json"))).hexdigest()
    )
    return AutomaticPlacementRecord(
        schema_version=AUTOMATIC_PLACEMENT_SCHEMA,
        actor_id=AUTOMATIC_REVIEWER_ID,
        job_id=job_id,
        job_actor_id=job_actor_id,
        request_sha256=request_sha256,
        planning_evidence_sha256=planning_evidence_sha256,
        stopped_plan_sha256=stopped_plan_sha256,
        plan_sha256=derived.plan_sha256,
        reply_sha256=derived.reply_sha256s[0],
        source_sha256=request.source_sha256,
        source_width=request.source_size.width,
        source_height=request.source_size.height,
        config_sha256=config_sha256,
        policy_sha256=policy_sha256,
        ledger_sha256=ledger.sha256,
        boxes=derived.boxes,
        host_region_id=derived.host_region_ids[0],
        additional_kinds=tuple(
            AutomaticPlacementKind(reply_sha256=digest, host_region_id=host, box_count=count)
            for digest, host, count in zip(
                derived.reply_sha256s[1:],
                derived.host_region_ids[1:],
                derived.box_counts[1:],
                strict=True,
            )
        ),
        service_id=service_id,
        capability_id=capability_id,
        editor_seed=editor_seed,
        limits=limits,
        auto_references_sha256=auto_digest,
    )


def _decode_planning_dict(planning_evidence: bytes) -> dict[str, Any]:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate planning key")
            result[key] = value
        return result

    try:
        raw = loads_bounded(
            planning_evidence, max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=unique
        )
    except (UnicodeDecodeError, RecursionError) as error:
        raise ValueError("planning evidence is not decodable") from error
    if not isinstance(raw, dict) or raw.get("status") != "needs_review":
        raise ValueError("planning evidence is not a stopped placement plan")
    return raw


def _planning_auto_references(raw_auto: object, ledger: RequirementLedger) -> AutoReferenceEvidence:
    auto_references = AutoReferenceEvidence.model_validate(raw_auto)
    if canonical_data(raw_auto) != canonical_data(auto_references.model_dump(mode="json")):
        raise ValueError("planning automatic reference representation changed")
    if auto_references.ledger_sha256 != ledger.sha256:
        raise ValueError("planning automatic reference ledger digest differs")
    return auto_references


def planning_inputs_with_references(
    planning_evidence: bytes,
) -> tuple[RequirementLedger, PendingPlacementEvidence, str, AutoReferenceEvidence | None]:
    """Decode the stored PLANNING_EVIDENCE of a stopped ADD plan including ``auto_references``."""

    try:
        raw = _decode_planning_dict(planning_evidence)
        ledger = RequirementLedger.model_validate(raw["ledger"])
        if canonical_data(raw["ledger"]) != canonical_data(ledger.model_dump(mode="json")):
            raise ValueError("planning ledger wire representation changed")
        if raw.get("ledger_sha256") != ledger.sha256:
            raise ValueError("planning ledger digest differs")
        raw_auto = raw.get("auto_references")
        auto_references = None if raw_auto is None else _planning_auto_references(raw_auto, ledger)
        evidence = PendingPlacementEvidence.model_validate_json(
            canonical_data(raw["placement_proposal"])
        )
        stopped = raw["audit_plan_sha256"]
        if not isinstance(stopped, str):
            raise ValueError("planning plan digest is missing")
    except (KeyError, TypeError, ValidationError, UnicodeDecodeError, RecursionError) as error:
        raise ValueError("planning evidence is not decodable") from error
    return ledger, evidence, stopped, auto_references


def planning_inputs(
    planning_evidence: bytes,
) -> tuple[RequirementLedger, PendingPlacementEvidence, str]:
    """Decode the stored PLANNING_EVIDENCE of a stopped ADD plan; any doubt raises."""

    ledger, evidence, stopped, _ = planning_inputs_with_references(planning_evidence)
    return ledger, evidence, stopped


@dataclass(frozen=True, slots=True)
class VerifiedAnchorReplay:
    """In-process observations and call order checked against the original audit artifacts."""

    observations: tuple[AnchorObservation, ...]
    # None when only quantity is bound and the audit carried no anchor evidence.
    placement_revisions: tuple[str, ...] | None
    added_quantities: tuple[AuditAddedQuantity, ...] = ()


def verify_placement_anchor_source(
    resolved: ResolvedRuntimeSettings,
    request: CorrectionRequest | CorrectionRequestV06,
    ledger: RequirementLedger,
    evidence: PendingPlacementEvidence,
    stopped_plan_sha256: str,
    planning_bytes: bytes,
) -> VerifiedAnchorReplay | None:
    """Re-establish the SOURCE and placement replies of the original audit.

    An audit that compared required user references read its SOURCE under the comparison
    contract, so the replay parses the reply the same way (decision 1170). The request declares
    the references, and the receipt must show that the audit saw exactly those images, also when
    the placement names no anchor and there is nothing more to replay (``None``).
    """
    stored = evidence.anchor_observation_evidence
    raw = _decode_planning_dict(planning_bytes)
    raw_auto = raw.get("auto_references")
    stage_binding = raw.get("unchanged_placement_reference_sha256")
    if (
        PLACEMENT_ROUTE_KEY in raw
        or request.explicit_reference_ids
        or (isinstance(request, CorrectionRequestV06) and request.reference_bundle is not None)
    ):
        return None
    if raw_auto is None and stored is not None:
        correction = resolved.settings.correction
        references = None if correction is None else correction.references
        if stage_binding is not None or (references is not None and references.mode == "auto"):
            return None
    if raw_auto is not None and stage_binding is None:
        return None
    try:
        receipt = parse_audit_receipt(raw.get("placement_receipt"))
        view = audit_receipt_view(receipt)
        bind_audit_receipt(
            view,
            request_id=request.request_id,
            source_sha256=request.source_sha256,
            original_prompt_sha256=ledger.original_prompt_sha256,
            plan_sha256=stopped_plan_sha256,
        )
        # Optional samples (generation flow) are never compared, as in ``AuditInvocation``.
        compared = (
            ()
            if request.upstream_metadata.get(USER_REFERENCE_MODE_KEY)
            == USER_REFERENCE_MODE_OPTIONAL
            else tuple(digest for digest, _ in declared_user_references(request.upstream_metadata))
        )
        if raw_auto is not None:
            if compared:
                return None
            auto_references = _planning_auto_references(raw_auto, ledger)
            expected_binding = unchanged_placement_reference_sha256(
                receipt, evidence, auto_references
            )
            if expected_binding is None or stage_binding != expected_binding:
                return None
        bind_user_reference_audit(
            receipt, source_sha256=request.source_sha256, user_reference_sha256s=compared
        )
        if not compared:
            refuse_undeclared_audit_pictures(receipt)
        quantities = (
            openai_added_quantities(ledger, request.original_prompt)
            if view.provider_id == PROVIDER_OPENAI
            else ()
        )
        if quantities is None:
            raise ValueError("OpenAI placement quantity is not bound to an added object")
    except (TypeError, ValueError) as error:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
    if stored is None and not quantities:
        return None
    from image_correction.qwen_client import QwenClientError, parse_single_json_object

    planner = resolved.settings.requirement_planner
    if planner is None:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    try:
        identity = configured_audit_identity(resolved)
        paths = resolved.project_paths
        view = verify_audit_receipt(paths, receipt, request.output_dir, expected=identity)
        if stored is None:
            return VerifiedAnchorReplay((), None, quantities)
        binding = view.anchor_observation
        if binding is None or len(binding.placement_calls) != len(evidence.reply_payloads):
            raise ValueError("anchor replay lacks the original calls")
        directory = (
            paths.resolve(request.output_dir, approved_directories={"runs"}, require_exists=True)
            / "vlm"
        )

        def read_reply(relative_path: str, expected_sha256: str) -> bytes:
            path = paths.resolve(relative_path, approved_directories={"runs"}, require_exists=True)
            if path.parent != directory:
                raise ValueError("anchor evidence is outside its audit namespace")
            with path.open("rb") as stream:
                reply = read_at_most(stream, identity.max_response_bytes + 1)
            if (
                len(reply) > identity.max_response_bytes
                or hashlib.sha256(reply).hexdigest() != expected_sha256
            ):
                raise ValueError("anchor evidence bytes changed")
            return reply

        observations = verify_anchor_observation_evidence(
            stored,
            ledger,
            view,
            read_reply(binding.response_artifact_relative_path, binding.response_sha256),
            not_applicable_kinds=planner.audit_not_applicable_kinds,
            reference_comparison=bool(compared),
            max_response_bytes=identity.max_response_bytes,
        )
        if len(evidence.observations) != len(ledger.requirements):
            raise ValueError("anchor replay observation coverage changed")
        stored_verdicts = {
            row.id: verdict
            for row, verdict in zip(ledger.requirements, evidence.observations, strict=True)
        }
        if any(
            stored_verdicts[item.requirement_id].status is not RequirementStatus.SATISFIED
            or stored_verdicts[item.requirement_id].observation_type is not ObservationType.VISIBLE
            for item in observations
            if item.role == "vacant_region"
        ):
            raise ValueError("anchor replay verdict was changed")
        for call, payload in zip(binding.placement_calls, evidence.reply_payloads, strict=True):
            reply = read_reply(call.response_artifact_relative_path, call.response_sha256)
            parsed = parse_single_json_object(reply.decode("utf-8"), identity.max_response_bytes)
            if canonical_data(parsed) != canonical_data(payload):
                raise ValueError("anchor placement reply differs from the original response")
    except (OSError, QwenClientError, TypeError, ValueError) as error:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
    return VerifiedAnchorReplay(
        observations, tuple(item.prompt_revision for item in binding.placement_calls), quantities
    )


def _verify_auto_reference_placement_binding(
    *,
    planning_bytes: bytes,
    request: CorrectionRequest | CorrectionRequestV06,
    ledger: RequirementLedger,
    stopped_plan_sha256: str,
    auto_references: AutoReferenceEvidence,
) -> tuple[QwenAuditExecutionReceipt | AuditExecutionReceiptV2, tuple[str, ...]]:
    """Bind ``auto_references`` receipt, answerers and model-text writers to planning bytes."""

    try:
        raw = _decode_planning_dict(planning_bytes)
        receipt = parse_audit_receipt(raw["placement_receipt"])
        author = audit_receipt_view(receipt)
        bind_placement_receipt(
            author,
            request_id=request.request_id,
            source_sha256=request.source_sha256,
            original_prompt_sha256=ledger.original_prompt_sha256,
            plan_sha256=stopped_plan_sha256,
        )
    except (KeyError, TypeError, ValueError, AuditReceiptError) as error:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
    is_route_zero = raw.get(PLACEMENT_ROUTE_KEY) is None
    uses_store = bool(author.artifacts) and all(
        relative.startswith("auto-reference-reply/") for relative, _ in author.artifacts
    )
    if uses_store:
        raw_digests = raw.get("placement_response_sha256s")
        if (
            not is_route_zero
            or not isinstance(raw_digests, list)
            or not raw_digests
            or any(not isinstance(item, str) for item in raw_digests)
            or tuple(raw_digests) != auto_references.placement_response_sha256s
        ):
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    raw_answerers = raw.get("placement_answerers")
    if (
        not isinstance(raw_answerers, list)
        or not raw_answerers
        or len(set(raw_answerers)) != len(raw_answerers)
        or any(
            not isinstance(item, str)
            or not 1 <= len(item) <= 256
            or any(char in item for char in "\r\n\x00")
            for item in raw_answerers
        )
        or author.model_id not in raw_answerers
    ):
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    answerers = tuple(raw_answerers)
    proof = auto_references.model_text_reading
    if proof is not None:
        if not proof.roster or proof.roster[0] != request.source_sha256 or not proof.writers:
            raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
        expected_answerers = {(author.provider_id, item) for item in answerers}
        for writer in proof.writers:
            if (writer.provider_id, writer.model_id) != (author.provider_id, author.model_id):
                raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
            present = {
                (writer.provider_id, writer.model_id),
                *((extra.provider_id, extra.model_id) for extra in writer.additional_writers),
            }
            if not expected_answerers <= present:
                raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    return receipt, answerers


# Protocol-bound: the top-level key of a re-planned route's planning evidence naming its route.
PLACEMENT_ROUTE_KEY: Final = "placement_route"


@dataclass(frozen=True, slots=True)
class PlacementRoute:
    """Fallback route k >= 1 a re-planned selection binds (decision 287a)."""

    index: int
    service_id: str
    capability_id: str

    def payload(self) -> dict[str, object]:
        return {
            "capability_id": self.capability_id,
            "index": self.index,
            "service_id": self.service_id,
        }


def active_placement_route(
    job: DurableCorrectionJob,
    kinds: frozenset[CorrectionArtifactKind],
    *,
    replan: bool,
) -> int:
    """The route whose placement artifacts bind the job now: 0 unless re-planning (287a).

    Only an automatic ADD job (one holding the route-0 record) at cursor k >= 1 under
    ``placement_fallback: replan`` reads route k's artifacts; every other job keeps route 0.
    """

    if (
        replan
        and job.candidate_review_mode == "automatic"
        and job.candidate_index >= 1
        and CorrectionArtifactKind.AUTOMATIC_PLACEMENT in kinds
    ):
        return job.candidate_index
    return 0


def planning_route(planning_evidence: bytes) -> PlacementRoute:
    """Decode the route a re-planned PLANNING evidence names; any doubt raises ValueError."""

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate planning key")
            result[key] = value
        return result

    try:
        raw = loads_bounded(
            planning_evidence, max_depth=MAX_STORED_JSON_DEPTH, object_pairs_hook=unique
        )
    except (UnicodeDecodeError, RecursionError) as error:
        raise ValueError("planning evidence is not decodable") from error
    route = raw.get(PLACEMENT_ROUTE_KEY) if isinstance(raw, dict) else None
    if not isinstance(route, dict) or set(route) != {"capability_id", "index", "service_id"}:
        raise ValueError("planning evidence names no placement route")
    index, service_id, capability_id = route["index"], route["service_id"], route["capability_id"]
    if (
        type(index) is not int
        or index < 1
        or type(service_id) is not str
        or not service_id
        or type(capability_id) is not str
        or not capability_id
    ):
        raise ValueError("planning evidence route is invalid")
    return PlacementRoute(index=index, service_id=service_id, capability_id=capability_id)


def _owned_artifact_bytes(store: CorrectionJobStore, job_id: str, item: Any) -> bytes:
    data = store.read_artifact(item.artifact_id)
    if (
        item.job_id != job_id
        or item.sha256 != hashlib.sha256(data).hexdigest()
        or item.size_bytes != len(data)
    ):
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
    return data


def replan_artifacts(
    store: CorrectionJobStore, job_id: str, *, route_index: int, service_id: str
) -> tuple[bytes, bytes]:
    """Route k's stored (planning evidence, record) bytes; never another route's (287a).

    The one re-planned record naming route k's service selects the one re-planned planning
    evidence its digest binds, and that evidence must name route k, the same service and the
    record's capability. Route-0 kinds are never read here. Any doubt raises
    ``PLACEMENT_ROUTE_BINDING_MISMATCH``.
    """

    if type(route_index) is not int or route_index < 1:
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
    artifacts = store.artifacts_for_job(job_id)
    found: list[tuple[bytes, AutomaticPlacementRecord]] = []
    for item in artifacts:
        if item.kind is not CorrectionArtifactKind.REPLAN_AUTOMATIC_PLACEMENT:
            continue
        data = _owned_artifact_bytes(store, job_id, item)
        try:
            if item.media_type != AUTOMATIC_PLACEMENT_MEDIA_TYPE:
                raise ValueError("re-planned record media type changed")
            record = decode_record(data)
        except ValueError:
            raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH) from None
        if record.service_id == service_id:
            found.append((data, record))
    if len(found) != 1:
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
    record_bytes, record = found[0]
    planning = [
        item
        for item in artifacts
        if item.kind is CorrectionArtifactKind.REPLAN_PLANNING_EVIDENCE
        and item.sha256 == record.planning_evidence_sha256
    ]
    if len(planning) != 1:
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
    planning_bytes = _owned_artifact_bytes(store, job_id, planning[0])
    try:
        route = planning_route(planning_bytes)
    except ValueError:
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH) from None
    if route != PlacementRoute(route_index, service_id, record.capability_id):
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
    return planning_bytes, record_bytes


def replan_bundle_artifact(store: CorrectionJobStore, job_id: str, *, plan_sha256: str) -> Any:
    """The one re-planned review bundle whose plan digest is route k's re-derived plan."""

    found = []
    for item in store.artifacts_for_job(job_id):
        if item.kind is not CorrectionArtifactKind.REPLAN_PLAN_REVIEW_BUNDLE:
            continue
        try:
            raw = loads_bounded(
                _owned_artifact_bytes(store, job_id, item), max_depth=MAX_STORED_JSON_DEPTH
            )
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH) from None
        if isinstance(raw, dict) and raw.get("audit_plan_sha256") == plan_sha256:
            found.append(item)
    if len(found) != 1:
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
    return found[0]


@dataclass(frozen=True, slots=True)
class VerifiedAutomaticPlacement:
    record: AutomaticPlacementRecord
    record_sha256: str
    derived: DerivedSelection
    # The stored planning evidence the record was re-derived from (it holds the audit receipt).
    planning_evidence: bytes


def verify_stored_record(
    *,
    record_bytes: bytes,
    planning_evidence: bytes,
    request: CorrectionRequest | CorrectionRequestV06,
    job_id: str,
    job_actor_id: str,
    request_sha256: str,
    planning: PlacementPlanningSettings,
    guard: PlacementSemanticGuardSettings | None,
    limits: AutomaticAddSettings,
    config_sha256: str,
    policy_sha256: str,
    resolved: ResolvedRuntimeSettings | None = None,
) -> VerifiedAutomaticPlacement:
    """Decode a stored record and prove it equals a fresh derivation from stored evidence.

    Nothing in the record is trusted: the expected record is rebuilt from the request,
    the planning evidence and the live configuration, and the stored bytes must equal it.
    """

    try:
        record = decode_record(record_bytes)
        ledger, evidence, stopped, auto_references = planning_inputs_with_references(
            planning_evidence
        )
    except ValueError as error:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID) from error
    if auto_references is not None:
        _verify_auto_reference_placement_binding(
            planning_bytes=planning_evidence,
            request=request,
            ledger=ledger,
            stopped_plan_sha256=stopped,
            auto_references=auto_references,
        )
    derived = derive_selection(
        request=request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256=stopped,
        planning=planning,
        guard=guard,
        limits=limits,
        auto_references=auto_references,
        anchor_replay=(
            None
            if resolved is None
            else verify_placement_anchor_source(
                resolved, request, ledger, evidence, stopped, planning_evidence
            )
        ),
    )
    expected = build_record(
        job_id=job_id,
        job_actor_id=job_actor_id,
        request=request,
        request_sha256=request_sha256,
        planning_evidence_sha256=hashlib.sha256(planning_evidence).hexdigest(),
        stopped_plan_sha256=stopped,
        ledger=ledger,
        config_sha256=config_sha256,
        policy_sha256=policy_sha256,
        limits=limits,
        derived=derived,
        service_id=record.service_id,
        capability_id=record.capability_id,
        editor_seed=record.editor_seed,
        auto_references=auto_references,
    )
    if record != expected:
        raise AutomaticPlacementError(REASON_PROPOSAL_INVALID)
    return VerifiedAutomaticPlacement(
        record=record,
        record_sha256=record_sha256(record_bytes),
        derived=derived,
        planning_evidence=planning_evidence,
    )


def automatic_reason_for_codes(
    reason_codes: tuple[str, ...], ledger: RequirementLedger | None = None
) -> str | None:
    """First C2 ``PlacementCode`` among the reasons of a stopped outcome, as automatic reason.

    ``ledger`` lets a count mismatch report the ordinal reason when the planner's carried
    count fields read an ordinal; no text is parsed.
    """

    known = {item.value for item in PlacementCode}
    # ``not_attempted`` only marks a sibling that a failed binding left unplaced; it is listed by
    # requirement order and can precede the failure that caused it, so a cause is preferred.
    causes = [code for code in reason_codes if code in known]
    root = [code for code in causes if code != PlacementCode.NOT_ATTEMPTED.value]
    for code in root or causes:
        if code in known:
            reason = reason_for_placement_code(code)
            if (
                reason == REASON_COUNT_MISMATCH
                and ledger is not None
                and any(
                    reading.basis == "ordinal" for reading in ledger_count_readings(ledger).values()
                )
            ):
                return REASON_ORDINAL_COUNT_MISMATCH
            return reason
    return None


def accept_automatic_placement(
    *,
    store: CorrectionJobStore,
    registry: ReviewedExecutionRegistry,
    request: CorrectionRequest | CorrectionRequestV06,
    job: DurableCorrectionJob,
    outcome: PreEditorOutcome,
    planning: PlacementPlanningSettings,
    guard: PlacementSemanticGuardSettings | None,
    limits: AutomaticAddSettings,
    config_sha256: str,
    service_id: str,
    capability_id: str,
    editor_seed: int | None,
    resolved: ResolvedRuntimeSettings | None = None,
) -> CorrectionReviewBundle:
    """Record the automatic selection of a stopped ADD plan and return its review bundle.

    The stopped planner outcome (already persisted as PLANNING_EVIDENCE) is re-derived,
    bounded by the configured limits and stored as one AUTOMATIC_PLACEMENT artifact. Any
    doubt raises ``AutomaticRefusal`` (gate G02), so the job ends terminal before a
    candidate exists (R-190). Nothing here is a human attestation.
    """

    if outcome.placement_proposal is None or outcome.ledger is None:
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID)
    evidence_records = [
        item
        for item in store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    if len(evidence_records) != 1:
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID)
    planning_bytes = store.read_artifact(evidence_records[0].artifact_id)
    try:
        raw = _decode_planning_dict(planning_bytes)
        _, _, _, stored_auto = planning_inputs_with_references(planning_bytes)
    except ValueError:
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID) from None
    if stored_auto != outcome.auto_references or (
        raw.get("unchanged_placement_reference_sha256")
        != outcome.unchanged_placement_reference_sha256
    ):
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID)
    if outcome.auto_references is not None:
        try:
            stored_receipt = parse_audit_receipt(raw["placement_receipt"])
        except (KeyError, TypeError, ValueError):
            raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID) from None
        if (
            stored_receipt != outcome.placement_receipt
            or tuple(raw.get("placement_answerers") or ()) != outcome.placement_answerers
            or (
                bool(outcome.placement_response_sha256s)
                and tuple(raw.get("placement_response_sha256s") or ())
                != outcome.placement_response_sha256s
            )
        ):
            raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID)
    return _record_selection(
        store=store,
        registry=registry,
        request=request,
        job=job,
        planning_bytes=planning_bytes,
        planning=planning,
        guard=guard,
        limits=limits,
        config_sha256=config_sha256,
        service_id=service_id,
        capability_id=capability_id,
        editor_seed=editor_seed,
        record_kind=CorrectionArtifactKind.AUTOMATIC_PLACEMENT,
        resolved=resolved,
    )


def replan_evidence_bytes(outcome: PreEditorOutcome, route: PlacementRoute) -> bytes:
    """Route k's stopped planning outcome plus the route it binds, as stored bytes (287a)."""

    payload = outcome.model_dump(mode="json")
    if PLACEMENT_ROUTE_KEY in payload:
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID)
    payload[PLACEMENT_ROUTE_KEY] = route.payload()
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def stored_replan_evidence(
    store: CorrectionJobStore, job_id: str, route: PlacementRoute
) -> bytes | None:
    """The one re-planned evidence already naming ``route`` (a resumed re-plan), or None.

    A re-plan interrupted after its evidence write resumes from those bytes, so a second
    VLM reading never yields a second record for the same route. More than one, or any
    undecodable re-planned evidence, raises ``PLACEMENT_ROUTE_BINDING_MISMATCH``.
    """

    found: list[bytes] = []
    for item in store.artifacts_for_job(job_id):
        if item.kind is not CorrectionArtifactKind.REPLAN_PLANNING_EVIDENCE:
            continue
        data = _owned_artifact_bytes(store, job_id, item)
        try:
            named = planning_route(data)
        except ValueError:
            raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH) from None
        if named.index == route.index or named.service_id == route.service_id:
            if named != route:
                raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
            found.append(data)
    if len(found) > 1:
        raise AutomaticPlacementError(PLACEMENT_ROUTE_BINDING_MISMATCH)
    return found[0] if found else None


def accept_replanned_placement(
    *,
    store: CorrectionJobStore,
    registry: ReviewedExecutionRegistry,
    request: CorrectionRequest | CorrectionRequestV06,
    job: DurableCorrectionJob,
    route: PlacementRoute,
    planning_bytes: bytes,
    planning: PlacementPlanningSettings,
    guard: PlacementSemanticGuardSettings | None,
    limits: AutomaticAddSettings,
    config_sha256: str,
    editor_seed: int | None,
) -> CorrectionReviewBundle:
    """Store route k's re-planned evidence, record and review bundle (decision 287a).

    The same derivation and limits as route 0 apply; only the route identity differs, and
    every artifact uses the route-k kinds so route 0's evidence is never replaced. The job
    must rest at route k, so the registry re-derives exactly these bytes. Idempotent: equal
    bytes deduplicate in the store.
    """

    if job.candidate_index != route.index:
        raise AutomaticRefusal("G25", PLACEMENT_ROUTE_BINDING_MISMATCH)
    try:
        if planning_route(planning_bytes) != route:
            raise ValueError("re-planned evidence names another route")
    except ValueError:
        raise AutomaticRefusal("G25", PLACEMENT_ROUTE_BINDING_MISMATCH) from None
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REPLAN_PLANNING_EVIDENCE,
        "application/json",
        planning_bytes,
    )
    bundle = _record_selection(
        store=store,
        registry=registry,
        request=request,
        job=job,
        planning_bytes=planning_bytes,
        planning=planning,
        guard=guard,
        limits=limits,
        config_sha256=config_sha256,
        service_id=route.service_id,
        capability_id=route.capability_id,
        editor_seed=editor_seed,
        record_kind=CorrectionArtifactKind.REPLAN_AUTOMATIC_PLACEMENT,
    )
    store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REPLAN_PLAN_REVIEW_BUNDLE,
        "application/json",
        bundle.model_dump_json().encode("utf-8"),
    )
    return bundle


def _record_selection(
    *,
    store: CorrectionJobStore,
    registry: ReviewedExecutionRegistry,
    request: CorrectionRequest | CorrectionRequestV06,
    job: DurableCorrectionJob,
    planning_bytes: bytes,
    planning: PlacementPlanningSettings,
    guard: PlacementSemanticGuardSettings | None,
    limits: AutomaticAddSettings,
    config_sha256: str,
    service_id: str,
    capability_id: str,
    editor_seed: int | None,
    record_kind: CorrectionArtifactKind,
    resolved: ResolvedRuntimeSettings | None = None,
) -> CorrectionReviewBundle:
    from image_correction.support_assembly import policy_sha256 as policy_digest

    try:
        ledger, evidence, stopped, auto_references = planning_inputs_with_references(planning_bytes)
        placement_receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None = None
        if auto_references is not None:
            placement_receipt, _ = _verify_auto_reference_placement_binding(
                planning_bytes=planning_bytes,
                request=request,
                ledger=ledger,
                stopped_plan_sha256=stopped,
                auto_references=auto_references,
            )
            if auto_references.placement_response_sha256s:
                verify_stored_replies(
                    store,
                    job.job_id,
                    {"placement": auto_references.placement_response_sha256s},
                )
            verify_placement_pictures(store, job.job_id, audit_receipt_view(placement_receipt))
        derived = derive_selection(
            request=request,
            ledger=ledger,
            evidence=evidence,
            stopped_plan_sha256=stopped,
            planning=planning,
            guard=guard,
            limits=limits,
            auto_references=auto_references,
            anchor_replay=(
                None
                if resolved is None
                else verify_placement_anchor_source(
                    resolved, request, ledger, evidence, stopped, planning_bytes
                )
            ),
        )
    except AutomaticPlacementError as error:
        raise AutomaticRefusal("G02", error.reason_code, error.detail) from None
    except (StoredReplyError, ValueError):
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID) from None
    record = build_record(
        job_id=job.job_id,
        job_actor_id=job.actor_id,
        request=request,
        request_sha256=job.request_sha256,
        planning_evidence_sha256=hashlib.sha256(planning_bytes).hexdigest(),
        stopped_plan_sha256=stopped,
        ledger=ledger,
        config_sha256=config_sha256,
        policy_sha256=policy_digest(request.policy),
        limits=limits,
        derived=derived,
        service_id=service_id,
        capability_id=capability_id,
        editor_seed=editor_seed,
        auto_references=auto_references,
    )
    try:
        record_bytes = encode_record(record)
    except ValueError:
        # Fail closed by name: a selection the record bounds cannot hold is never stored.
        raise AutomaticRefusal("G02", REASON_RECORD_BOUNDS) from None
    store.add_artifact(job.job_id, record_kind, AUTOMATIC_PLACEMENT_MEDIA_TYPE, record_bytes)
    from image_correction.reviewed_authorizations import ReviewedAuthorizationError

    try:
        authority = registry.resolve_placement(job.job_id, actor_id=job.actor_id)
    except ReviewedAuthorizationError:
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID) from None
    if authority is None:
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID)
    context = AuditPlanValidationContext(
        original_prompt=request.original_prompt, policy=request.policy
    )
    try:
        plan = AuditPlan.validate_payload(
            derived.plan_payload, context=context, placement_authority=authority
        )
    except (ValidationError, ValueError):
        raise AutomaticRefusal("G02", REASON_PROPOSAL_INVALID) from None
    if evidence.prompt_counts is not None:
        plan._prompt_count_authority = evidence.prompt_counts.audit_authority(
            request.request_id, derived.plan_sha256
        )
    return CorrectionReviewBundle(
        request_id=request.request_id,
        original_prompt_id=ledger.original_prompt_id,
        original_prompt_sha256=ledger.original_prompt_sha256,
        enhanced_prompt_id=ledger.enhanced_prompt_id,
        enhanced_prompt_sha256=ledger.enhanced_prompt_sha256,
        source_image_id=request.source_image_id,
        source_sha256=request.source_sha256,
        policy_sha256=policy_digest(request.policy),
        ledger_sha256=ledger.sha256,
        ledger=ledger,
        audit_plan_sha256=derived.plan_sha256,
        audit_plan=plan,
        reconciliation=reconcile_audit_plan(ledger, plan),
        prompt_count_authority=plan._prompt_count_authority,
        # The placement receipt binds the stopped plan and stays in PLANNING_EVIDENCE;
        # as in the human child bundle, the bundle's own receipt slot stays empty.
        qwen_live_receipt=None,
        auto_references=auto_references,
        placement_receipt=placement_receipt,
    )
