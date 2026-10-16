"""Planning-gate re-plan inside the user's mask (R3-ALWAYS-IMAGE B4b, example E6).

Decisions 375-378, 384, 386: when a masked job's plan lies wholly outside the user's mask, the
planner is asked up to ``correction.region_replan_max_attempts`` times for a plan whose
targets lie inside it. The loop runs in the planning gate, before the single review bundle is
stored, so exactly one plan is ever authorized and no bundle reader changes. Every attempt is
recorded and bound into the bundle (``RegionReplanEvidence``); a re-plan changes where an edit
happens, never what is required.

Fail-closed rule: the pixel test (``edit_has_support_in_mask``) decides, never the prompt hint
or the planner's claim; a crash, a malformed reply or a SAM failure is a failed attempt, never
an accepted plan; when every attempt fails the original plan is kept and execution answers the
source (``user_mask_excludes_plan``).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from image_correction.audit_plan import AuditPlan, RegionKind, RegionSelection
from image_correction.contracts import Sha256Digest

# Protocol-bound: the wire version of the evidence bound into a review bundle.
EVIDENCE_SCHEMA_VERSION: Final = "region-replan-evidence-v1"
# Safety-bound: a re-plan plan may only name observed objects (a SAM text per region). A
# placement, an editor-placed area, a host sub-region or a global region is not a region the
# pixel test can certify, so such a plan is refused by name and the loop does not start for it.
REPLANNABLE_REGION_KINDS: Final = frozenset({RegionKind.EXISTING})
# Protocol-bound bounds of the avoid-target list in the prompt hint (a prompt-size bound).
MAX_AVOID_TARGETS: Final = 16

AttemptOutcome = Literal["in_region", "out_of_region", "crashed", "malformed"]
AttemptDetail = Literal[
    "planner_unavailable",
    "reply_invalid",
    "unsupported_region_kind",
    "requirement_set_changed",
    "reconcile_not_edit",
    "sam_preview_failed",
    "mask_unavailable",
    "mask_changed",
    "empty_sam_support",
]

# Client failures that judge the reply rather than the endpoint (audit_service
# ``_PLACEMENT_REPLY_FAILURES`` plus the observation plan refusal): a malformed reply.
MALFORMED_AUDIT_CODES: Final = frozenset(
    {
        "response_validation_failed",
        "repair_validation_failed",
        "repair_prompt_failed",
        "unrepairable_response",
        "invalid_repair_response",
        "observation-audit-plan-invalid",
    }
)


class RegionCheckError(RuntimeError):
    """The region check could not certify a plan (SAM or mask failure); never "in region"."""

    def __init__(self, detail: AttemptDetail) -> None:
        super().__init__(detail)
        self.detail: AttemptDetail = detail


class _EvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class RegionReplanAttempt(_EvidenceModel):
    """One plan the gate tried; index 0 is the planner's first plan."""

    index: StrictInt = Field(ge=0)
    plan_sha256: Sha256Digest | None
    outcome: AttemptOutcome
    detail: AttemptDetail | None = None
    support_mask_sha256: Sha256Digest | None = None
    sam_response_sha256: Sha256Digest | None = None
    plan_ms: StrictInt | None = Field(default=None, ge=0)
    preview_ms: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_shape(self) -> RegionReplanAttempt:
        if self.outcome in {"in_region", "out_of_region"} and self.plan_sha256 is None:
            raise ValueError("a checked attempt names its plan")
        if self.outcome in {"crashed", "malformed"} and self.detail is None:
            raise ValueError("a failed attempt names its detail")
        if self.outcome == "in_region" and self.detail is not None:
            raise ValueError("an in-region attempt has no failure detail")
        if self.index == 0 and (self.outcome != "out_of_region" or self.plan_sha256 is None):
            raise ValueError("attempt 0 is the first plan, found outside the region")
        return self


class RegionReplanEvidence(_EvidenceModel):
    """Every attempt of one gate re-plan loop, bound into the stored review bundle."""

    schema_version: Literal["region-replan-evidence-v1"]
    max_attempts: StrictInt = Field(ge=1)
    user_mask_sha256: Sha256Digest
    attempts: Annotated[tuple[RegionReplanAttempt, ...], Field(min_length=2)]

    @model_validator(mode="after")
    def validate_attempts(self) -> RegionReplanEvidence:
        if tuple(item.index for item in self.attempts) != tuple(range(len(self.attempts))):
            raise ValueError("region re-plan attempts must be contiguous from 0")
        if len(self.attempts) - 1 > self.max_attempts:
            raise ValueError("region re-plan attempts exceed the configured cap")
        accepted = [item for item in self.attempts if item.outcome == "in_region"]
        if len(accepted) > 1 or (accepted and accepted[0] is not self.attempts[-1]):
            raise ValueError("only the last region re-plan attempt may be accepted")
        return self

    def accepted_attempt(self) -> int | None:
        """The index of the accepted re-plan (always the last attempt), or ``None``.

        The Qwen receipt of a bundle carrying this evidence names that attempt's reply, so the
        receipt check reads the index here and nowhere else.
        """

        last = self.attempts[-1]
        return last.index if last.outcome == "in_region" else None

    def final_plan_sha256(self) -> str:
        """The plan the bundle carries: the accepted re-plan, else the original plan."""

        last = self.attempts[-1]
        digest = last.plan_sha256 if last.outcome == "in_region" else self.attempts[0].plan_sha256
        assert digest is not None
        return digest


@dataclass(frozen=True, slots=True)
class RegionVerdict:
    """What the SAM preview says about one plan against the user's mask."""

    in_region: bool
    user_mask_sha256: str
    support_mask_sha256: str | None
    sam_response_sha256: str | None
    # The user mask's bounding box in integer percents (outward rounded), for the prompt hint.
    box_percent_xyxy: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class RegionHint:
    """Prompt-only text: where the user allows an edit and which targets already failed.

    It never enforces anything; the pixel test after SAM does.
    """

    box_percent_xyxy: tuple[int, int, int, int]
    avoid_targets: tuple[str, ...]

    def __post_init__(self) -> None:
        x0, y0, x1, y1 = self.box_percent_xyxy
        if not (0 <= x0 < x1 <= 100 and 0 <= y0 < y1 <= 100):
            raise ValueError("region hint box is outside the image")
        if len(self.avoid_targets) > MAX_AVOID_TARGETS:
            raise ValueError("region hint lists too many targets")


class RegionCheck(Protocol):
    """Production-composed seam: SAM-preview one in-memory plan against the job's mask.

    Returns ``None`` when the job has no user mask; raises ``RegionCheckError`` when the plan
    cannot be certified. ``deadline_monotonic`` bounds the SAM run.
    """

    def __call__(
        self, plan: AuditPlan, job_id: str, deadline_monotonic: float | None
    ) -> RegionVerdict | None: ...


@dataclass(frozen=True, slots=True)
class RegionReplanHook:
    """The profile's cap and the check; ``max_attempts == 0`` means no check and no call."""

    max_attempts: int
    check: RegionCheck
    clock: Callable[[], float] = time.monotonic

    def __post_init__(self) -> None:
        if type(self.max_attempts) is not int or self.max_attempts < 0:
            raise ValueError("region re-plan attempts must be a non-negative integer")


def hint_box_percent(
    box: tuple[int, int, int, int], *, width: int, height: int
) -> tuple[int, int, int, int]:
    """The mask's pixel box as integer percents, rounded outward so it never shrinks."""

    x0, y0, x1, y1 = box
    if width < 1 or height < 1 or not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("mask box is outside the source canvas")
    return (
        (x0 * 100) // width,
        (y0 * 100) // height,
        -((-x1 * 100) // width),
        -((-y1 * 100) // height),
    )


def avoid_targets(plans: tuple[AuditPlan, ...]) -> tuple[str, ...]:
    """SAM texts of the plans already found outside the region, first seen first, bounded."""

    seen: dict[str, None] = {}
    for plan in plans:
        for region in plan.regions:
            if region.sam_text is not None:
                seen.setdefault(region.sam_text, None)
    return tuple(seen)[:MAX_AVOID_TARGETS]


def plan_is_replannable(plan: AuditPlan) -> bool:
    """Whether the loop may start for this first plan (and accept a re-plan like it)."""

    return (
        bool(plan.edits)
        and bool(plan.regions)
        and all(region.kind in REPLANNABLE_REGION_KINDS for region in plan.regions)
        and all(region.selection is not RegionSelection.COUNT for region in plan.regions)
    )


def same_requirement_state(first: AuditPlan, other: AuditPlan) -> bool:
    """A re-plan changes where, never what: statuses and edited requirements stay equal."""

    def state(plan: AuditPlan) -> tuple[tuple[str, str, str], ...]:
        return tuple(
            (item.id, item.status.value, item.observation_type.value) for item in plan.requirements
        )

    def edited(plan: AuditPlan) -> frozenset[str]:
        return frozenset(rid for edit in plan.edits for rid in edit.requirement_ids)

    return state(first) == state(other) and edited(first) == edited(other)


def remaining_seconds(deadline_monotonic: float | None, now: float) -> float | None:
    """Seconds left before the planning deadline; ``None`` when no deadline is set."""

    if deadline_monotonic is None:
        return None
    if not math.isfinite(deadline_monotonic):
        raise ValueError("planning deadline must be finite")
    return deadline_monotonic - now
