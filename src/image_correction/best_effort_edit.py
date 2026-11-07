"""Plan-less best-effort edit (R3-ALWAYS-IMAGE E5, E7, E8; decisions 375, 376, 378, 384).

When the planner, the audit or SAM is down, an automatic edit job still delivers an image: one
editor call without a trusted plan, labelled ``unverified`` and never ``passed``. Nothing here
decides a deployment choice: the trigger allowlists and the tokens are protocol-bound
vocabulary, the route is chosen from the qualified route capabilities, and the whole path is
gated by ``correction.best_effort_edit.enabled``.

Fail-closed rules this module owns:

- only an allowlisted planner, audit or SAM failure triggers it; a permission, capability,
  placement, rights or budget refusal never does;
- a masked job never runs a mask-free route, and a job without a mask never runs a mask-bound
  one (the source is then returned ``not_edited`` instead, E8);
- a route that crosses a cloud boundary needs the request's ``allow_cloud``;
- the request must be semantic and carry no reference (a plan-less edit cannot bind one).
"""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from PIL import Image

from image_correction.contracts import CorrectionPolicy, ImageSize
from image_correction.deliverable_label import (
    REASON_EDITOR_MASK_REQUIRED,
    REASON_MASK_FREE_BEST_EFFORT,
    REASON_USER_MASK_BEST_EFFORT,
)
from image_correction.editor_contracts import (
    KEEP_LAYOUT_TEXT,
    KEEP_POSE_TEXT,
    CanvasMode,
    CanvasRequest,
    EditBinding,
    EditorCapabilities,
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
    RegionGuideBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from image_correction.image_headers import read_encoded_image_header, require_single_frame_image
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

# Protocol-bound job reason of an automatic job queued for the plan-less edit.
BEST_EFFORT_QUEUED: Final = "best_effort_edit_queued"
# Protocol-bound gate of the delivery or refusal record (``automatic_review.AUTOMATIC_GATES``).
BEST_EFFORT_GATE: Final = "G39"

# Planner or audit failures the plan-less edit may answer (the reasons ``correction_gate``
# gives a run that produced no trusted plan). Anything else stays a refusal.
PLANNING_TRIGGERS: Final[frozenset[str]] = frozenset(
    {
        "planner_execution_failed",
        "planner_incomplete",
        "planner_identity_mismatch",
        "audit_execution_failed",
        "audit_execution_invalid",
        "audit_plan_invalid",
        "reconciliation_missing",
        "reconciliation_mismatch",
    }
)
# SAM failures at the support stage of a planned run (``support_assembly`` reasons).
SUPPORT_TRIGGERS: Final[frozenset[str]] = frozenset(
    {
        "sam_executor_unavailable",
        "sam_execution_failed",
        "sam_startup_timed_out",
        "sam_resource_limited",
        "sam_response_invalid",
        "sam_provenance_unavailable",
    }
)
# The redacted detail the gate adds to ``audit_execution_failed`` (``audit_error:<code>``) and,
# in merged VLM mode, to ``planner_incomplete`` / ``planner_execution_failed``
# (``merged_vlm_unavailable:<code>``): a failed merged call is a failed planning step.
_AUDIT_DETAIL = re.compile(
    r"^(?:audit_error|merged_vlm_unavailable):[A-Za-z0-9][A-Za-z0-9._-]{0,100}$"
)

# Protocol-bound named reasons a refused best-effort run records beside the unchanged outcome.
REFUSED_REFERENCES: Final = "best_effort_references_unsupported"
REFUSED_NOT_SEMANTIC: Final = "best_effort_not_semantic"
REFUSED_NO_ROUTE: Final = "best_effort_no_route"
REFUSED_CLOUD: Final = "best_effort_cloud_not_allowed"
REFUSED_CLOUD_BUDGET: Final = "best_effort_cloud_budget_exhausted"
REFUSED_REQUEST_UNREADABLE: Final = "best_effort_request_unreadable"
REFUSED_PLACEMENT: Final = "best_effort_placement_job"
REFUSED_TRIGGER: Final = "best_effort_trigger_unproven"
FAILED_EDITOR: Final = "best_effort_editor_failed"
FAILED_PROMPT_TOO_LONG: Final = "best_effort_prompt_too_long"
FAILED_MASK: Final = "best_effort_mask_unavailable"
FAILED_CANDIDATE: Final = "best_effort_candidate_invalid"

# Protocol-bound schema placeholders: the editor contract needs non-blank bindings, and the
# plan-less request has the user's prompt as its only requirement (as the served Images Edit
# endpoint binds its own placeholders).
_PLAN_ID: Final = "best-effort-plan"
_REQUIREMENT_ID: Final = "best-effort-requirement"
_PRESERVATION_ID: Final = "best-effort-preservation"
_REGION_ID: Final = "best-effort-region"
_EDIT_ID: Final = "best-effort-edit"
# Registered prompt values ``BEST_EFFORT_EDIT_VALUES_V01`` (prompts/README.md): the five texts
# below and the two keep lines of ``editor_contracts`` are instruction to the editor model, bound
# by the request digests that carry them; a changed sentence is a new revision.
BEST_EFFORT_VALUES_REVISION: Final = "BEST_EFFORT_EDIT_VALUES_V01"
_PRESERVATION_TEXT: Final = "Preserve what the request does not ask to change."
# Decision 409: prompt-template values for the request's pose and layout permissions. A
# permission that is false adds its text as one more mandatory preservation binding, so the
# route's own projection puts it into the instruction (the same way as the text above).
_KEEP_POSE_ID: Final = "best-effort-keep-pose"
_KEEP_POSE_TEXT: Final = KEEP_POSE_TEXT
_KEEP_LAYOUT_ID: Final = "best-effort-keep-layout"
_KEEP_LAYOUT_TEXT: Final = KEEP_LAYOUT_TEXT
_GLOBAL_REGION_TEXT: Final = "The whole image."
_MASK_REGION_TEXT: Final = "The editable region the user selected."
_MAX_PROMPT_CHARACTERS: Final = 4_096  # editor_contracts.MAX_TEXT: one binding text


class BestEffortError(Exception):
    """A plan-less edit could not be built or run; ``code`` is a protocol-bound token."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _codes_allowed(codes: Sequence[str], allowed: frozenset[str]) -> str | None:
    """The first code when every code is allowlisted (or an audit detail), else ``None``."""

    if not codes or not all(
        isinstance(item, str) and (item in allowed or _AUDIT_DETAIL.fullmatch(item))
        for item in codes
    ):
        return None
    first = next((item for item in codes if item in allowed), None)
    return first


def planning_trigger(reason_codes: Sequence[str]) -> str | None:
    """The allowlisted planning reason that triggers best-effort, else ``None`` (fail closed)."""

    return _codes_allowed(tuple(reason_codes), PLANNING_TRIGGERS)


def support_trigger(reason_codes: Sequence[str]) -> str | None:
    """The allowlisted SAM reason that triggers best-effort, else ``None`` (fail closed)."""

    return _codes_allowed(tuple(reason_codes), SUPPORT_TRIGGERS)


def planning_evidence_trigger(evidence: bytes) -> str | None:
    """Re-read the trigger from the stored planning evidence (the queued job's own record)."""

    try:
        raw = loads_bounded(evidence, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        return None
    codes = raw.get("reason_codes") if isinstance(raw, dict) else None
    if not isinstance(codes, list) or raw.get("status") != "needs_review":
        return None
    if raw.get("placement_proposal") is not None:
        return None
    return planning_trigger(list(codes))


@dataclass(frozen=True, slots=True)
class RequestFacts:
    """The stored request facts best-effort depends on (read, never inferred)."""

    allow_cloud: bool
    semantic: bool
    has_references: bool
    allow_pose_change: bool
    allow_layout_change: bool


def _policy_flag(policy: Mapping[str, Any], key: str) -> bool | None:
    """A stored boolean permission; an absent key is the request model's own default (decision
    409: ``CorrectionPolicy`` defaults both pose and layout to ``False``, i.e. keep them), a
    non-boolean value is unreadable (``None``)."""

    if key not in policy:
        default = CorrectionPolicy.model_fields[key].default
        return default if type(default) is bool else None
    value = policy[key]
    return value if type(value) is bool else None


def request_facts(request_bytes: bytes) -> RequestFacts | None:
    """The permission facts of the stored request, or ``None`` when unreadable (fail closed)."""

    try:
        raw = loads_bounded(request_bytes, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    policy = raw.get("policy")
    references = raw.get("explicit_reference_ids")
    if (
        not isinstance(policy, dict)
        or type(policy.get("allow_cloud")) is not bool
        or not isinstance(references, list)
    ):
        return None
    pose = _policy_flag(policy, "allow_pose_change")
    layout = _policy_flag(policy, "allow_layout_change")
    if pose is None or layout is None:
        return None
    return RequestFacts(
        allow_cloud=policy["allow_cloud"],
        semantic=policy.get("preservation_mode") == "semantic",
        has_references=bool(references) or raw.get("reference_bundle") is not None,
        allow_pose_change=pose,
        allow_layout_change=layout,
    )


@dataclass(frozen=True, slots=True)
class BestEffortRoute:
    """What the route choice reads from one configured route (qualified capabilities)."""

    production: bool
    editor_placed_only: bool
    has_hook: bool
    mask_free: bool
    soft_mask: bool
    cloud_boundary: bool


@dataclass(frozen=True, slots=True)
class BestEffortChoice:
    """``run`` the route at ``index``; return the ``source``; or ``none`` (the old terminal)."""

    action: str
    index: int | None = None
    reason: str | None = None


def choose_route(
    routes: Sequence[BestEffortRoute],
    *,
    user_mask: bool,
    allow_cloud: bool,
    cloud_calls: int,
) -> BestEffortChoice:
    """Pick the best-effort route from the job's ordered chain (the shared mask order).

    A masked job takes the first runnable mask-bound route (hard before soft, as ordered) and
    never a mask-free one. A job without a mask takes the first runnable mask-free route; when
    the chain has production routes and every one needs a mask, the source is returned (E8).
    A route over a cloud boundary is runnable only with the request's ``allow_cloud`` and a
    configured call budget (``cloud_calls`` >= 1); otherwise it is skipped by name.
    """

    usable = [
        (index, route)
        for index, route in enumerate(routes)
        if route.production and not route.editor_placed_only
    ]
    # A masked job may only use a route that carries its mask; a job without one, a route
    # that sends none (a hard-mask route cannot run without its mask).
    wanted = [(index, route) for index, route in usable if (not route.mask_free) == user_mask]
    skipped: str | None = None
    for index, route in wanted:
        if not route.has_hook:
            continue
        if route.cloud_boundary and not allow_cloud:
            skipped = skipped or REFUSED_CLOUD
            continue
        if route.cloud_boundary and cloud_calls < 1:
            skipped = skipped or REFUSED_CLOUD_BUDGET
            continue
        return BestEffortChoice("run", index)
    if wanted:
        return BestEffortChoice("none", reason=skipped or REFUSED_NO_ROUTE)
    if usable and not user_mask:
        # Every production route needs a mask and the request has none (E8).
        return BestEffortChoice("source", reason=REASON_EDITOR_MASK_REQUIRED)
    return BestEffortChoice("none", reason=REFUSED_NO_ROUTE)


def delivery_reasons(*, user_mask: bool) -> tuple[str, ...]:
    """The label reason of a delivered best-effort candidate (the one token it carries)."""

    return (REASON_USER_MASK_BEST_EFFORT if user_mask else REASON_MASK_FREE_BEST_EFFORT,)


@dataclass(frozen=True, slots=True)
class BestEffortContext:
    """Per-attempt controls of one plan-less route call; no provider choice is in it."""

    job_id: str
    ordinal: int
    service_id: str
    capability_id: str
    deadline_monotonic: float
    max_logical_calls: int
    max_safe_transport_attempts: int
    retry_ambiguous_outcomes: bool
    gpu_ids: tuple[int, ...]
    max_gpu_workers: int
    cancel_requested: Callable[[], bool]
    dispatch_cancel_requested: Callable[[], bool] | None = None


@dataclass(frozen=True, slots=True)
class BestEffortOutput:
    """The editor result and the facts it was requested with (checked by the coordinator)."""

    result: EditorResult
    source_sha256: str
    source_size: ImageSize
    user_mask_sha256: str | None
    instruction_sha256: str | None
    # The permissions the instruction was built with (decision 409); the coordinator proves
    # them against the stored request and records them in the candidate summary.
    allow_pose_change: bool
    allow_layout_change: bool


BestEffortExecutor = Callable[[BestEffortContext], BestEffortOutput]


def image_payload(
    data: bytes, *, image_id: str, role: ImageRole, max_image_pixels: int
) -> ImagePayload:
    """A bounded, single-frame image as an editor payload (header read, no full decode)."""

    try:
        header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
        require_single_frame_image(data)
        return ImagePayload(
            descriptor=ImageDescriptor(
                image_id=image_id,
                role=role,
                sha256=hashlib.sha256(data).hexdigest(),
                media_type=ImageMediaType(header.media_type),
                size=ImageSize(width=header.width, height=header.height),
                byte_count=len(data),
            ),
            data=data,
        )
    except (ValueError, OSError) as error:
        raise BestEffortError(FAILED_CANDIDATE) from error


def build_edit_request(
    *,
    job_id: str,
    prompt: str,
    source: ImagePayload,
    capabilities: EditorCapabilities,
    user_mask: bytes | None,
    max_image_pixels: int,
    allow_pose_change: bool,
    allow_layout_change: bool,
) -> EditRequest:
    """The plan-less editor request: the user's prompt is its one mandatory repair requirement.

    The route's own projection compiles the instruction from these bindings, so no text is
    forwarded as a transport prompt. A mask-free capability gets no mask and a global region;
    a mask-bound one gets exactly the request mask (hard: ``native_mask``; soft: the guide).
    A request that does not allow a pose or layout change adds a mandatory preservation
    binding asking to keep it (decision 409); the result is still unchecked and never passes.
    """

    if not prompt.strip() or len(prompt) > _MAX_PROMPT_CHARACTERS:
        raise BestEffortError(FAILED_PROMPT_TOO_LONG)
    transport = capabilities.mask_transport
    if (transport is MaskTransport.NONE) != (user_mask is None):
        raise BestEffortError(FAILED_MASK)
    size = source.descriptor.size
    native_mask = region_guide = None
    if user_mask is not None:
        role = (
            ImageRole.NATIVE_MASK
            if transport is MaskTransport.NATIVE_MASK
            else ImageRole.REGION_GUIDE
        )
        payload = image_payload(
            user_mask, image_id="best-effort-mask", role=role, max_image_pixels=max_image_pixels
        )
        if payload.descriptor.size != size:
            raise BestEffortError(FAILED_MASK)
        if role is ImageRole.NATIVE_MASK:
            native_mask = NativeMaskBinding(
                image=payload, region_ids=(_REGION_ID,), edit_ids=(_EDIT_ID,)
            )
        else:
            region_guide = RegionGuideBinding(
                image=payload, region_ids=(_REGION_ID,), edit_ids=(_EDIT_ID,)
            )
    preservation = [
        PreservationBinding(
            preservation_id=_PRESERVATION_ID, text=_PRESERVATION_TEXT, mandatory=True
        )
    ]
    if not allow_pose_change:
        preservation.append(
            PreservationBinding(preservation_id=_KEEP_POSE_ID, text=_KEEP_POSE_TEXT, mandatory=True)
        )
    if not allow_layout_change:
        preservation.append(
            PreservationBinding(
                preservation_id=_KEEP_LAYOUT_ID, text=_KEEP_LAYOUT_TEXT, mandatory=True
            )
        )
    try:
        return EditRequest(
            schema_version="0.1",
            request_id=f"best-effort-{job_id}",
            plan_id=_PLAN_ID,
            plan_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            source=source,
            requirements=(
                RequirementBinding(
                    requirement_id=_REQUIREMENT_ID,
                    text=prompt,
                    disposition=RequirementDisposition.REPAIR,
                    mandatory=True,
                ),
            ),
            preservation=tuple(preservation),
            regions=(
                RegionBinding(
                    region_id=_REGION_ID,
                    support_kind=(
                        RegionSupportKind.GLOBAL if user_mask is None else RegionSupportKind.VISIBLE
                    ),
                    requirement_ids=(_REQUIREMENT_ID,),
                    edit_ids=(_EDIT_ID,),
                    source_sha256=source.descriptor.sha256,
                    description=_GLOBAL_REGION_TEXT if user_mask is None else _MASK_REGION_TEXT,
                ),
            ),
            edits=(
                EditBinding(
                    edit_id=_EDIT_ID,
                    requirement_ids=(_REQUIREMENT_ID,),
                    region_ids=(_REGION_ID,),
                    preservation_ids=tuple(item.preservation_id for item in preservation),
                    change_instruction=prompt,
                ),
            ),
            selected_mask_transport=transport,
            region_guide=region_guide,
            native_mask=native_mask,
            preservation_mode=PreservationMode.SEMANTIC,
            canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
            capabilities=capabilities,
        )
    except ValueError as error:
        raise BestEffortError(FAILED_CANDIDATE) from error


def check_candidate(output: BestEffortOutput) -> str | None:
    """Technical check of the editor result (decode, source size, digest), or a refusal token.

    This is all the verification a plan-less edit gets: it proves the bytes are a sound image
    of the source's canvas, nothing about the request, so the result can never pass.
    """

    result = output.result
    candidate = result.candidate
    if result.status is not EditorResultStatus.COMPLETED or candidate is None:
        return FAILED_EDITOR
    descriptor = candidate.descriptor
    if (
        descriptor.size != output.source_size
        or hashlib.sha256(candidate.data).hexdigest() != descriptor.sha256
    ):
        return FAILED_CANDIDATE
    try:
        with Image.open(io.BytesIO(candidate.data)) as decoded:
            decoded.load()
            if (decoded.width, decoded.height) != (
                output.source_size.width,
                output.source_size.height,
            ):
                return FAILED_CANDIDATE
    except (OSError, ValueError, Image.DecompressionBombError):
        return FAILED_CANDIDATE
    return None


def candidate_summary(
    output: BestEffortOutput,
    *,
    job_id: str,
    service_id: str,
    capability_id: str,
    trigger: str,
    reasons: tuple[str, ...],
) -> dict[str, Any]:
    """The hash-bound report stored beside a best-effort candidate (a minimal technical report)."""

    candidate = output.result.candidate
    assert candidate is not None
    digest = candidate.descriptor.sha256
    return {
        "job_id": job_id,
        "service_id": service_id,
        "capability_id": capability_id,
        "status": "needs_review",
        "reason_codes": list(reasons),
        "best_effort": {
            "trigger": trigger,
            "reasons": list(reasons),
            "user_mask_sha256": output.user_mask_sha256,
            "instruction_sha256": output.instruction_sha256,
            # Decision 409: the pose and layout permissions the instruction was built with.
            "allow_pose_change": output.allow_pose_change,
            "allow_layout_change": output.allow_layout_change,
        },
        "candidate": {
            "sha256": digest,
            "media_type": candidate.descriptor.media_type.value,
            "width": candidate.descriptor.size.width,
            "height": candidate.descriptor.size.height,
        },
        "technical_report": {
            # Structural soundness only; ``needs_review`` so no reader mistakes it for a pass.
            "outcome": "needs_review",
            "candidate_sha256": digest,
            "source_sha256": output.source_sha256,
            "checks": ["decoded", "source_size", "sha256"],
        },
    }
