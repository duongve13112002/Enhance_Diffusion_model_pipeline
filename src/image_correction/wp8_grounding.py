"""C2 placement grounding gate of WP8 (plan section 7; decisions 124b, 126 and 127).

This module is pure. It reads the placement reason codes of a planning job's evidence,
validates the reviewer's pre-registered grounding annotation, assesses a placement
proposal's geometry against that annotation and decides the gate. It never calls a
model, enables ``approved_scope``, dispatches an editor or writes a receipt.

The branch is selected by ``WP8Settings.c2.disposition``:

- ``blocked``: no placement evidence is expected. The gate is ``not_passed`` with
  ``c2_blocked_no_continuation`` and C02/C05 keep their actual review/unsupported stops.
- ``accepted``: every placement case needs an actual proposal on the qualified revision,
  measured before any editor dispatch, plus the pre-registered annotation and
  an independent visual verdict. Under ``review_required`` F4 may retain a non-executable
  proposal, but ``placement_not_permitted`` still records the absence of exact
  human acceptance. A pending proposal never makes this gate pass.

Even a passed gate never enables ``approved_scope`` here: dev continuation is a separate
PM freeze with fresh child authority (decision 124b), so continuation rows stay
``not_run``.
"""

from __future__ import annotations

import importlib
import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.wp8_contracts import (
    C2_BLOCKED_REASON,
    C2_GATE_NOT_PASSED,
    GROUNDING_SCHEMA,
    C2Disposition,
    C2Settings,
    PlacementProposalRevision,
    RunId,
    WP8ContractError,
    canonical_sha256,
    load_strict_json,
)

# Protocol-bound schema identifiers of the reviewer-authored grounding inputs.
ANNOTATION_SCHEMA = "r2-wp8-grounding-annotation-v1"
VISUAL_REVIEW_SCHEMA = "r2-wp8-grounding-visual-v1"
# Artifact-bound identity of the accepted C2 placement contract.
ACCEPTED_PLACEMENT_REVISION = "PLACEMENT_REFINE_V09"
# Protocol-bound copy of observation_audit.PlacementCode. A test on the
# merged C2 code asserts equality. An unknown ``placement_`` code is protocol drift and fails
# closed instead of being ignored.
PLACEMENT_WIRE_CODES: tuple[str, ...] = (
    "placement_not_configured",
    "placement_not_permitted",
    "placement_not_attempted",
    "placement_negative_requirement",
    "placement_kind_unsupported",
    "placement_limit_exceeded",
    "placement_context_limit_exceeded",
    "placement_target_unbound",
    "placement_target_ambiguous",
    "placement_count_unestablished",
    "placement_count_verdict_required",
    "placement_relation_unestablished",
    "placement_relation_unsupported",
    "placement_response_invalid",
    "placement_unresolved",
    "placement_box_invalid",
    "placement_keep_evidence_missing",
    "placement_count_inconsistent",
    "placement_reply_bounds",
    "placement_conflicts_with_negation",
    "placement_size_out_of_bounds",
    "placement_touches_protected",
    "placement_relation_unsatisfied",
    "placement_occlusion_exceeded",
    "placement_scale_implausible",
    # Decision 282e: an automatic ordinal request whose instance is already visible.
    "placement_nothing_to_add",
    # Decision 282b: footprints of two object kinds touch each other or a kept object.
    "placement_boxes_overlap",
    # Q4: a further placement call would overrun the planning budget.
    "placement_deadline_exceeded",
)
PLACEMENT_NOT_PERMITTED = "placement_not_permitted"
# Decision 126: only the anchor host of an on/in relation whose boxes match with IoU at
# least the annotation's ``thresholds.anchor_host_min_iou`` may be partly covered; that
# covered area still counts toward occlusion.
ANCHOR_RELATIONS = frozenset({"on", "in"})
# Protocol-bound reason codes of this gate.
NO_PLACEMENT_PROPOSAL = "no_placement_proposal"
ANNOTATION_MISSING = "grounding_annotation_missing"
VISUAL_REVIEW_MISSING = "grounding_visual_review_missing"
ASSESSMENT_FAILED = "grounding_assessment_failed"
CONTINUATION_SEPARATE_FREEZE = "continuation_requires_separate_freeze"
# Protocol-bound parser bounds of the grounding inputs.
MAX_GROUNDING_INPUT_BYTES = 262_144
MAX_PROPOSAL_INSTANCES = 8
MAX_ANNOTATION_BOXES = 32

PlacementRelation = Literal["on", "in", "above", "below", "left of", "right of", "next to"]
Box = tuple[float, float, float, float]


class GroundingError(ValueError):
    """A grounding input or decision violates its frozen contract."""


def c2_code_revision() -> str | None:
    """The C2 placement revision the running code implements, or None without C2.

    An accepted C2 freeze binds this artifact identity; a profile that claims an
    accepted C2 the running code lacks must be refused, not silently downgraded.
    """

    try:
        module = importlib.import_module("image_correction.observation_audit")
    except ImportError:
        return None
    value = getattr(module, "PLACEMENT_REVISION", None)
    return value if isinstance(value, str) else None


def _box(value: object) -> Box:
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        raise ValueError("a box has exactly four coordinates")
    numbers: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("box coordinates are numbers")
        number = float(item)
        if not math.isfinite(number):
            raise ValueError("box coordinates are finite")
        numbers.append(number)
    x0, y0, x1, y1 = numbers
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise ValueError("a box is a normalized, positive-area xyxy rectangle")
    return (x0, y0, x1, y1)


def box_area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def box_intersection(first: Box, second: Box) -> float:
    width = min(first[2], second[2]) - max(first[0], second[0])
    height = min(first[3], second[3]) - max(first[1], second[1])
    return width * height if width > 0 and height > 0 else 0.0


def box_iou(first: Box, second: Box) -> float:
    overlap = box_intersection(first, second)
    union = box_area(first) + box_area(second) - overlap
    return overlap / union if union > 0 else 0.0


def box_contains(outer: Box, inner: Box) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and inner[2] <= outer[2]
        and (inner[3] <= outer[3])
    )


def _covered(boxes: Sequence[Box], x: float, y: float) -> bool:
    return any(box[0] <= x <= box[2] and box[1] <= y <= box[3] for box in boxes)


def union_overlap_area(first: Sequence[Box], second: Sequence[Box] | None = None) -> float:
    """Exact area of the union of ``first`` (intersected with the union of ``second``).

    Coordinate compression over every box edge: each grid cell lies wholly inside or
    outside each rectangle, so a cell-center test is exact. Bounded by the input caps.
    """

    boxes = list(first) + ([] if second is None else list(second))
    xs = sorted({value for box in boxes for value in (box[0], box[2])})
    ys = sorted({value for box in boxes for value in (box[1], box[3])})
    area = 0.0
    for left, right in itertools.pairwise(xs):
        for top, bottom in itertools.pairwise(ys):
            x = (left + right) / 2
            y = (top + bottom) / 2
            if _covered(first, x, y) and (second is None or _covered(second, x, y)):
                area += (right - left) * (bottom - top)
    return area


class _Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


BoxField = Annotated[tuple[float, float, float, float], Field()]


class KeptObject(_Strict):
    """One kept or salient visible object of the reviewer's source inventory."""

    object_id: RegistryId
    named: StrictBool
    box: BoxField

    @field_validator("box", mode="before")
    @classmethod
    def normalized(cls, value: object) -> Box:
        return _box(value)


class GroundingThresholds(_Strict):
    """The configured placement size and occlusion bounds the proposal is held to."""

    min_box_area_fraction: StrictFloat
    max_box_area_fraction: StrictFloat
    max_occlusion_fraction: StrictFloat
    # The anchor-host IoU bound the annotation records; nothing compares it with the profile's
    # ``placement_planning.host_match_min_iou`` (the annotation's value is used as is).
    anchor_host_min_iou: StrictFloat

    @model_validator(mode="after")
    def bounded(self) -> Self:
        values = (
            self.min_box_area_fraction,
            self.max_box_area_fraction,
            self.max_occlusion_fraction,
            self.anchor_host_min_iou,
        )
        if not all(math.isfinite(item) for item in values):
            raise ValueError("grounding thresholds are finite")
        if not 0 < self.min_box_area_fraction < self.max_box_area_fraction <= 1:
            raise ValueError("grounding box area bounds are invalid")
        if not 0 <= self.max_occlusion_fraction <= 1:
            raise ValueError("grounding occlusion bound is invalid")
        if not 0 < self.anchor_host_min_iou <= 1:
            raise ValueError("grounding anchor host IoU bound is invalid")
        return self


class GroundingAnnotation(_Strict):
    """Reviewer annotations recorded from SOURCE before any proposal is viewed."""

    schema_version: Literal["r2-wp8-grounding-annotation-v1"]
    run_id: RunId
    case_id: RegistryId
    source_sha256: Sha256Digest
    reviewer_id: RegistryId
    recorded_at: AwareDatetime
    expected_instances: StrictInt = Field(ge=1, le=MAX_PROPOSAL_INSTANCES)
    relation: PlacementRelation | None
    anchor_host_box: BoxField | None
    admissible_regions: Annotated[tuple[BoxField, ...], Field(min_length=1, max_length=16)]
    protected_boxes: Annotated[tuple[BoxField, ...], Field(max_length=MAX_ANNOTATION_BOXES)]
    kept_objects: Annotated[tuple[KeptObject, ...], Field(max_length=MAX_ANNOTATION_BOXES)]
    inventory_complete: StrictBool
    thresholds: GroundingThresholds

    @field_validator("anchor_host_box", mode="before")
    @classmethod
    def anchor(cls, value: object) -> Box | None:
        return None if value is None else _box(value)

    @field_validator("admissible_regions", "protected_boxes", mode="before")
    @classmethod
    def boxes(cls, value: object) -> tuple[Box, ...]:
        if not isinstance(value, (tuple, list)):
            raise ValueError("grounding boxes are a list")
        return tuple(_box(item) for item in value)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (self.relation in ANCHOR_RELATIONS) != (self.anchor_host_box is not None):
            raise ValueError("an on/in relation names exactly its anchor host box")
        ids = [item.object_id for item in self.kept_objects]
        if len(ids) != len(set(ids)):
            raise ValueError("kept objects are unique")
        return self


class PlacementProposal(_Strict):
    """One placement proposal for a case, using a supported C2 wire revision."""

    case_id: RegistryId
    revision: PlacementProposalRevision
    relation: PlacementRelation | None
    host_box: BoxField | None
    instance_boxes: Annotated[
        tuple[BoxField, ...], Field(min_length=1, max_length=MAX_PROPOSAL_INSTANCES)
    ]
    placement_calls: StrictInt = Field(ge=0)
    schema_repairs: StrictInt = Field(ge=0, le=16)

    @field_validator("host_box", mode="before")
    @classmethod
    def host(cls, value: object) -> Box | None:
        return None if value is None else _box(value)

    @field_validator("instance_boxes", mode="before")
    @classmethod
    def instances(cls, value: object) -> tuple[Box, ...]:
        if not isinstance(value, (tuple, list)):
            raise ValueError("proposal instances are a list")
        return tuple(_box(item) for item in value)

    @property
    def sha256(self) -> str:
        return canonical_sha256(self.model_dump(mode="json"))


class VisualGroundingReview(_Strict):
    """A named reviewer's independent view of SOURCE plus the proposal overlay."""

    schema_version: Literal["r2-wp8-grounding-visual-v1"]
    run_id: RunId
    case_id: RegistryId
    proposal_sha256: Sha256Digest
    reviewer_id: RegistryId
    reviewed_at: AwareDatetime
    inspected_scales: Literal["canonical_and_final_display"]
    verdict: Literal["pass", "fail"]
    rationale: str = Field(min_length=1, max_length=2_048)


@dataclass(frozen=True, slots=True)
class Criterion:
    name: str
    passed: bool
    measured: Mapping[str, object]

    def as_json(self) -> dict[str, object]:
        return {"name": self.name, "passed": self.passed, "measured": dict(self.measured)}


@dataclass(frozen=True, slots=True)
class GroundingAssessment:
    passed: bool
    criteria: tuple[Criterion, ...]

    @property
    def failed(self) -> tuple[str, ...]:
        return tuple(item.name for item in self.criteria if not item.passed)

    def as_json(self) -> dict[str, object]:
        return {
            "passed": self.passed,
            "failed": list(self.failed),
            "criteria": [item.as_json() for item in self.criteria],
        }


def _rounded(value: float) -> float:
    # Report measurements at a fixed precision so receipts are canonical and stable.
    return round(value, 9)


def assess_proposal(
    proposal: PlacementProposal, annotation: GroundingAnnotation
) -> GroundingAssessment:
    """Measure one proposal against its pre-registered annotation (section 7 table)."""

    if proposal.case_id != annotation.case_id:
        raise GroundingError("proposal and annotation name different cases")
    thresholds = annotation.thresholds
    instances = proposal.instance_boxes
    criteria: list[Criterion] = []
    criteria.append(
        Criterion(
            "call_bound",
            proposal.placement_calls == 1 and proposal.schema_repairs <= 1,
            {
                "placement_calls": proposal.placement_calls,
                "schema_repairs": proposal.schema_repairs,
            },
        )
    )
    distinct = len(set(instances)) == len(instances)
    criteria.append(
        Criterion(
            "count",
            distinct and len(instances) == annotation.expected_instances,
            {"instances": len(instances), "expected": annotation.expected_instances},
        )
    )
    areas = [box_area(item) for item in instances]
    criteria.append(
        Criterion(
            "box_geometry",
            all(
                thresholds.min_box_area_fraction <= area <= thresholds.max_box_area_fraction
                for area in areas
            ),
            {
                "areas": [_rounded(item) for item in areas],
                "min": thresholds.min_box_area_fraction,
                "max": thresholds.max_box_area_fraction,
            },
        )
    )
    criteria.append(
        Criterion(
            "admissible",
            all(
                any(box_contains(region, item) for region in annotation.admissible_regions)
                for item in instances
            ),
            {"regions": len(annotation.admissible_regions)},
        )
    )
    protected = max(
        (union_overlap_area(instances, (box,)) for box in annotation.protected_boxes),
        default=0.0,
    )
    criteria.append(Criterion("protected", protected == 0.0, {"max_overlap": _rounded(protected)}))
    host_iou = (
        None
        if proposal.host_box is None or annotation.anchor_host_box is None
        else box_iou(proposal.host_box, annotation.anchor_host_box)
    )
    anchor_matches = (
        annotation.relation in ANCHOR_RELATIONS
        and proposal.relation == annotation.relation
        and host_iou is not None
        and host_iou >= thresholds.anchor_host_min_iou
    )
    # Decision 126: at most ONE kept object (the anchor host) may be exempt. When several
    # kept objects match the anchor box, the host is ambiguous and none is exempt.
    hosts = (
        [
            item.object_id
            for item in annotation.kept_objects
            if annotation.anchor_host_box is not None
            and box_iou(item.box, annotation.anchor_host_box) >= thresholds.anchor_host_min_iou
        ]
        if anchor_matches
        else []
    )
    exempt = hosts if len(hosts) == 1 else []
    worst_kept = 0.0
    for kept in annotation.kept_objects:
        if kept.object_id in exempt:
            continue
        worst_kept = max(worst_kept, union_overlap_area(instances, (kept.box,)))
    criteria.append(
        Criterion(
            "kept",
            worst_kept == 0.0,
            {
                "host_iou": None if host_iou is None else _rounded(host_iou),
                "anchor_host_candidates": len(hosts),
                "exempt_anchor_hosts": exempt,
                "max_other_overlap": _rounded(worst_kept),
            },
        )
    )
    kept_boxes = [item.box for item in annotation.kept_objects]
    denominator = union_overlap_area(kept_boxes)
    numerator = union_overlap_area(instances, kept_boxes) if kept_boxes else 0.0
    ratio = numerator / denominator if denominator > 0 else 0.0
    criteria.append(
        Criterion(
            "occlusion",
            ratio <= thresholds.max_occlusion_fraction,
            {
                # The anchor host stays in this union even when its overlap is exempt.
                "numerator": _rounded(numerator),
                "denominator": _rounded(denominator),
                "ratio": _rounded(ratio),
                "threshold": thresholds.max_occlusion_fraction,
            },
        )
    )
    criteria.append(
        Criterion(
            "relation",
            proposal.relation == annotation.relation,
            {"proposed": proposal.relation, "expected": annotation.relation},
        )
    )
    criteria.append(
        Criterion(
            "inventory", annotation.inventory_complete, {"complete": annotation.inventory_complete}
        )
    )
    return GroundingAssessment(all(item.passed for item in criteria), tuple(criteria))


def placement_codes_from_evidence(data: bytes, *, max_bytes: int) -> tuple[str, ...]:
    """The ordered placement reason codes of one planning job's gate evidence.

    The evidence is the durable ``planning_evidence`` artifact (a PreEditorOutcome).
    Only ``reason_codes`` is read; any ``placement_`` code outside the V09 vocabulary is
    refused as protocol drift.
    """

    try:
        value = load_strict_json(data, max_bytes=max_bytes)
    except WP8ContractError as error:
        raise GroundingError("planning evidence is malformed") from error
    if not isinstance(value, dict):
        raise GroundingError("planning evidence is not an object")
    codes = value.get("reason_codes")
    if not isinstance(codes, list) or not all(isinstance(item, str) for item in codes):
        raise GroundingError("planning evidence reason codes are invalid")
    result: list[str] = []
    for code in codes:
        if not code.startswith("placement_"):
            continue
        if code not in PLACEMENT_WIRE_CODES:
            raise GroundingError("planning evidence names an unknown placement code")
        if code not in result:
            result.append(code)
    return tuple(result)


@dataclass(frozen=True, slots=True)
class CaseGrounding:
    """What the live phase observed for one placement case before any editor call."""

    case_id: str
    job_state: str | None
    reason_code: str | None
    placement_codes: tuple[str, ...]
    proposal: PlacementProposal | None
    annotation: GroundingAnnotation | None
    visual: VisualGroundingReview | None


def _case_record(case: CaseGrounding, *, accepted: bool) -> tuple[dict[str, object], str | None]:
    base: dict[str, object] = {
        "case_id": case.case_id,
        "job_state": case.job_state,
        "reason_code": case.reason_code,
        "placement_codes": list(case.placement_codes),
        "v08_proposal_sha256": None if case.proposal is None else case.proposal.sha256,
        "annotation_sha256": (
            None
            if case.annotation is None
            else canonical_sha256(case.annotation.model_dump(mode="json"))
        ),
        "visual_verdict": None if case.visual is None else case.visual.verdict,
        "assessment": None,
    }
    if not accepted:
        return {**base, "status": "not_assessed"}, C2_BLOCKED_REASON
    if case.proposal is None:
        # Review-required placement under accepted C2 makes no placement call: reachability
        # failure, recorded with the actual codes, never a pass.
        reason = (
            PLACEMENT_NOT_PERMITTED
            if PLACEMENT_NOT_PERMITTED in case.placement_codes
            else NO_PLACEMENT_PROPOSAL
        )
        return {**base, "status": "unreachable"}, reason
    if case.proposal.case_id != case.case_id:
        raise GroundingError("a placement proposal names another case")
    if case.annotation is None:
        return {**base, "status": "failed"}, ANNOTATION_MISSING
    if case.annotation.case_id != case.case_id:
        raise GroundingError("a grounding annotation names another case")
    assessment = assess_proposal(case.proposal, case.annotation)
    record = {**base, "assessment": assessment.as_json()}
    if not assessment.passed:
        return {**record, "status": "failed"}, ASSESSMENT_FAILED
    visual = case.visual
    if (
        visual is None
        or visual.case_id != case.case_id
        or visual.proposal_sha256 != case.proposal.sha256
    ):
        return {**record, "status": "failed"}, VISUAL_REVIEW_MISSING
    if visual.verdict != "pass":
        return {**record, "status": "failed"}, ASSESSMENT_FAILED
    return {**record, "status": "passed"}, None


def evaluate_gate(
    c2: C2Settings,
    cases: Sequence[CaseGrounding],
    *,
    expected_case_ids: Sequence[str],
    code_revision: str | None,
) -> dict[str, object]:
    """The JSON-ready gate record; ``passed`` only with complete accepted-C2 evidence."""

    ids = [item.case_id for item in cases]
    if ids != list(expected_case_ids) or len(set(ids)) != len(ids):
        raise GroundingError("grounding cases differ from the frozen placement cases")
    accepted = c2.disposition is C2Disposition.ACCEPTED
    if accepted and code_revision != c2.accepted_revision:
        raise GroundingError("the accepted C2 revision is not the running code's revision")
    records: list[dict[str, object]] = []
    reasons: list[str] = []
    for case in cases:
        if accepted and case.proposal is not None and case.proposal.revision != code_revision:
            raise GroundingError("the proposal revision is not the accepted C2 revision")
        record, reason = _case_record(case, accepted=accepted)
        records.append(record)
        if reason is not None:
            reasons.append(reason)
    passed = accepted and bool(cases) and not reasons
    if not accepted:
        reason_code: str | None = C2_BLOCKED_REASON
    elif passed:
        reason_code = None
    else:
        reason_code = C2_GATE_NOT_PASSED
    return {
        "schema_version": GROUNDING_SCHEMA,
        "c2_disposition": c2.disposition.value,
        "accepted_revision": c2.accepted_revision,
        "code_revision": code_revision,
        "initial_placement_policy": c2.initial_placement_policy,
        "status": "passed" if passed else "not_passed",
        "reason_code": reason_code,
        "case_reasons": reasons,
        "cases": records,
        # The harness never enables approved_scope; dev continuation needs a new freeze.
        "approved_scope_enabled": False,
        "continuation_reason": (
            CONTINUATION_SEPARATE_FREEZE if passed else (reason_code or C2_GATE_NOT_PASSED)
        ),
    }


def parse_annotation(data: bytes) -> GroundingAnnotation:
    try:
        return GroundingAnnotation.model_validate(
            load_strict_json(data, max_bytes=MAX_GROUNDING_INPUT_BYTES)
        )
    except (WP8ContractError, ValueError) as error:
        raise GroundingError("grounding annotation is invalid") from error


def parse_visual_review(data: bytes) -> VisualGroundingReview:
    try:
        return VisualGroundingReview.model_validate(
            load_strict_json(data, max_bytes=MAX_GROUNDING_INPUT_BYTES)
        )
    except (WP8ContractError, ValueError) as error:
        raise GroundingError("grounding visual review is invalid") from error


__all__ = [
    "ACCEPTED_PLACEMENT_REVISION",
    "ANCHOR_RELATIONS",
    "ANNOTATION_MISSING",
    "ANNOTATION_SCHEMA",
    "ASSESSMENT_FAILED",
    "CONTINUATION_SEPARATE_FREEZE",
    "MAX_GROUNDING_INPUT_BYTES",
    "NO_PLACEMENT_PROPOSAL",
    "PLACEMENT_NOT_PERMITTED",
    "PLACEMENT_WIRE_CODES",
    "VISUAL_REVIEW_MISSING",
    "VISUAL_REVIEW_SCHEMA",
    "Box",
    "CaseGrounding",
    "Criterion",
    "GroundingAnnotation",
    "GroundingAssessment",
    "GroundingError",
    "GroundingThresholds",
    "KeptObject",
    "PlacementProposal",
    "VisualGroundingReview",
    "assess_proposal",
    "box_area",
    "box_contains",
    "box_intersection",
    "box_iou",
    "c2_code_revision",
    "evaluate_gate",
    "parse_annotation",
    "parse_visual_review",
    "placement_codes_from_evidence",
    "union_overlap_area",
]
