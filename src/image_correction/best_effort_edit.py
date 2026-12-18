"""Source-only fallback and historical refusal reasons for automatic correction jobs."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from image_correction.contracts import CorrectionPolicy
from image_correction.deliverable_label import (
    REASON_EDITOR_MASK_REQUIRED,
    REASON_PLANNER_UNTRUSTED,
    REASON_TOKEN,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

# Protocol-bound reason of jobs queued for fallback by an earlier version.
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
# Edf1008: the triggers that mean the planner's reply was not trusted (no plan to edit on). They are
# reported as ``planner_untrusted``; every other trigger keeps ``editor_mask_required`` as the
# reason the source is the answer.
PLANNER_UNTRUSTED_TRIGGERS: Final[frozenset[str]] = frozenset(
    {"planner_execution_failed", "planner_incomplete", "planner_identity_mismatch"}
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
# The redacted detail the gate adds to ``audit_execution_failed`` (``audit_error:<code>``, or
# ``audit_error_class:<class>`` for an unexpected auditor exception: the closed type label of
# ``contracts.closed_error_class``) and, in merged VLM mode, to ``planner_incomplete`` /
# ``planner_execution_failed`` (``merged_vlm_unavailable:<code>``): a failed merged call is a
# failed planning step.
_AUDIT_DETAIL = re.compile(
    r"^(?:audit_error|audit_error_class|merged_vlm_unavailable):"
    r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}$"
)

# Protocol-bound: the closed audit codes (``audit_provider_clients``) of a call that never produced
# a reply because the provider, its slot, its ledger or its budget refused or failed. A refused or
# invalid reply (``audit_reply_*``, ``response_validation_failed``) is not among them.
PROVIDER_FAILURE_AUDIT_CODES: Final[frozenset[str]] = frozenset(
    {
        "audit_provider_failure",
        "audit_slot_refused",
        "audit_ledger_refused",
        "audit_budget_exhausted",
        "audit_deadline_exceeded",
        "audit_safety_blocked",
        "audit_setup_refused",
    }
)
_AUDIT_ERROR_PREFIX: Final = "audit_error:"
# Protocol-bound: the detail prefix of a failed merged VLM call (the call itself was unavailable).
_MERGED_UNAVAILABLE_PREFIX: Final = "merged_vlm_unavailable:"

# Protocol-bound named reasons a refused best-effort run records beside the unchanged outcome.
REFUSED_REFERENCES: Final = "best_effort_references_unsupported"
REFUSED_NOT_SEMANTIC: Final = "best_effort_not_semantic"
REFUSED_NO_ROUTE: Final = "best_effort_no_route"
REFUSED_CLOUD: Final = "best_effort_cloud_not_allowed"
REFUSED_CLOUD_BUDGET: Final = "best_effort_cloud_budget_exhausted"
REFUSED_REQUEST_UNREADABLE: Final = "best_effort_request_unreadable"
REFUSED_PLACEMENT: Final = "best_effort_placement_job"
REFUSED_TRIGGER: Final = "best_effort_trigger_unproven"
REFUSED_CHANGE_SCOPE: Final = "best_effort_change_scope_unproven"


def _codes_allowed(codes: Sequence[str], allowed: frozenset[str]) -> str | None:
    """The first code when every code is allowlisted (or an audit detail), else ``None``."""

    if not codes or not all(
        isinstance(item, str) and (item in allowed or _AUDIT_DETAIL.fullmatch(item))
        for item in codes
    ):
        return None
    first = next((item for item in codes if item in allowed), None)
    return first


def provider_failure_detail(reason_codes: Sequence[str]) -> str | None:
    """The redacted detail naming a failed provider call behind a planning stop, else ``None``.

    The gate adds ``audit_error:<code>`` (a closed code of ``PROVIDER_FAILURE_AUDIT_CODES``) or
    ``merged_vlm_unavailable:<code>`` when a provider call (or its slot, ledger or budget) ended
    the step, so the missing mask is not the reason the job ended. An invalid reply, an unexpected
    auditor exception (``audit_error_class:``) and every detail-free trigger keep their reading.
    """

    for item in reason_codes:
        if not (
            isinstance(item, str) and _AUDIT_DETAIL.fullmatch(item) and REASON_TOKEN.fullmatch(item)
        ):
            continue
        if item.startswith(_MERGED_UNAVAILABLE_PREFIX) or (
            item.startswith(_AUDIT_ERROR_PREFIX)
            and item.removeprefix(_AUDIT_ERROR_PREFIX) in PROVIDER_FAILURE_AUDIT_CODES
        ):
            return item
    return None


def source_reason(trigger: str | None) -> str:
    """The reason the source is delivered without a plan-less edit: the planner's untrusted reply
    for a planner trigger, else the missing mask every eligible route needs."""

    return (
        REASON_PLANNER_UNTRUSTED
        if trigger in PLANNER_UNTRUSTED_TRIGGERS
        else (REASON_EDITOR_MASK_REQUIRED)
    )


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
    allow_cloud: bool
    semantic: bool
    has_references: bool


def request_facts(request_bytes: bytes) -> RequestFacts | None:
    """Read the stored policy and references. An unreadable request cannot return a fallback."""

    try:
        raw = loads_bounded(request_bytes, max_depth=MAX_STORED_JSON_DEPTH)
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
        validated = CorrectionPolicy.model_validate(policy)
    except ValueError:
        return None
    return RequestFacts(
        allow_cloud=validated.allow_cloud,
        semantic=policy.get("preservation_mode") == "semantic",
        has_references=bool(references) or raw.get("reference_bundle") is not None,
    )


@dataclass(frozen=True, slots=True)
class BestEffortRoute:
    """Capabilities of one route in the job's configured chain."""

    production: bool
    editor_placed_only: bool
    mask_free: bool
    cloud_boundary: bool


@dataclass(frozen=True, slots=True)
class BestEffortChoice:
    action: Literal["source", "none"]
    reason: str


def choose_route(
    routes: Sequence[BestEffortRoute],
    *,
    user_mask: bool,
    allow_cloud: bool,
    cloud_calls: int,
) -> BestEffortChoice:
    """Keep E8 when every eligible route needs a mask and the job provides none."""

    usable = [route for route in routes if route.production and not route.editor_placed_only]
    wanted = [route for route in usable if (not route.mask_free) == user_mask]
    if not wanted:
        if usable and not user_mask:
            return BestEffortChoice("source", REASON_EDITOR_MASK_REQUIRED)
        return BestEffortChoice("none", REFUSED_NO_ROUTE)
    refusal = None
    for route in wanted:
        if route.cloud_boundary and not allow_cloud:
            refusal = refusal or REFUSED_CLOUD
        elif route.cloud_boundary and cloud_calls < 1:
            refusal = refusal or REFUSED_CLOUD_BUDGET
        else:
            return BestEffortChoice("none", REFUSED_CHANGE_SCOPE)
    return BestEffortChoice("none", refusal or REFUSED_NO_ROUTE)
