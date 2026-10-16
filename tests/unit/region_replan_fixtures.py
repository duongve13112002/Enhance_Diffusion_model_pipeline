"""Labelled doubles for the B4b planning-gate region re-plan tests (decisions 375-378, 384).

``ReplanAuditor`` is a scripted ``audit``/``replan_region`` pair (no model call);
``FakeRegionCheck`` decides "in region" from the plans' SAM texts (no SAM run). Neither is live
evidence: the real pixel test is covered in ``test_region_replan_check.py``.
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from image_correction.audit_plan import AuditPlan
from image_correction.audit_service import AuditExecution, AuditInvocation
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PreEditorOutcome,
    RequirementAuditCoordinator,
)
from image_correction.region_replan import RegionHint, RegionReplanHook, RegionVerdict
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_correction_gate import ScriptedAuditor, UnusedQwenProvider, _gate_invocation

MASK_SHA = hashlib.sha256(b"user-mask").hexdigest()
BOX = (10, 10, 60, 60)

Step = str | BaseException | None | Callable[[AuditInvocation], Any]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def plan_with_text(plan: AuditPlan, invocation: AuditInvocation, sam_text: str) -> AuditPlan:
    payload = plan.model_dump(mode="json")
    payload["regions"][0]["sam_text"] = sam_text
    return AuditPlan.validate_payload(payload, context=invocation.validation_context())


class ReplanAuditor(ScriptedAuditor):
    """First plan targets ``cat``; each re-plan consumes the next scripted step.

    A string step is the SAM text of the re-plan; an exception step is raised; ``None`` returns
    a non-execution; a callable is called with the invocation. Past the script, ``cat`` again.
    """

    def __init__(self, script: tuple[Step, ...] = (), *, default: Step = "cat") -> None:
        super().__init__(mode="edit")
        self.script = script
        self.default = default
        self.replan_calls = 0
        self.hints: list[RegionHint] = []
        self.attempts: list[int] = []
        self.timeouts: list[float | None] = []
        self.invocations: list[AuditInvocation] = []
        self._lock = threading.Lock()

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        return replace(super().audit(invocation), observation=())

    def replan_region(
        self,
        invocation: AuditInvocation,
        *,
        verdicts: tuple[object, ...],
        hint: RegionHint,
        attempt: int,
        timeout_seconds: float | None,
    ) -> AuditExecution:
        assert verdicts == ()
        with self._lock:
            index = self.replan_calls
            self.replan_calls += 1
            self.hints.append(hint)
            self.attempts.append(attempt)
            self.timeouts.append(timeout_seconds)
            self.invocations.append(invocation)
        step = self.script[index] if index < len(self.script) else self.default
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            return step(invocation)  # type: ignore[no-any-return]
        if step is None:
            return None  # type: ignore[return-value]
        first = ScriptedAuditor.audit(ReplanAuditor(), invocation)
        plan = plan_with_text(first.plan, invocation, step)
        from image_correction.requirement_reconciliation import reconcile_audit_plan

        ledger = invocation.trusted_requirement_ledger
        assert ledger is not None
        return replace(
            first, plan=plan, reconciliation=reconcile_audit_plan(ledger, plan), observation=()
        )


class FakeRegionCheck:
    """A plan is in the region when every region's SAM text is in ``allowed``."""

    def __init__(
        self,
        allowed: frozenset[str] = frozenset({"dog"}),
        *,
        mask_sha256: str = MASK_SHA,
        errors: dict[int, BaseException] | None = None,
        masks: dict[int, str] | None = None,
        empty: frozenset[str] = frozenset(),
        no_mask: bool = False,
    ) -> None:
        self.allowed = allowed
        self.mask_sha256 = mask_sha256
        self.errors = errors or {}
        self.masks = masks or {}
        self.empty = empty
        self.no_mask = no_mask
        self.calls: list[tuple[str, float | None, tuple[str, ...]]] = []
        self._lock = threading.Lock()

    def __call__(
        self, plan: AuditPlan, job_id: str, deadline_monotonic: float | None
    ) -> RegionVerdict | None:
        texts = tuple(str(region.sam_text) for region in plan.regions)
        with self._lock:
            index = len(self.calls)
            self.calls.append((job_id, deadline_monotonic, texts))
        if index in self.errors:
            raise self.errors[index]
        if self.no_mask:
            return None
        inside = set(texts) <= self.allowed
        support = None if set(texts) & self.empty else digest("support:" + "|".join(texts))
        return RegionVerdict(
            in_region=inside,
            user_mask_sha256=self.masks.get(index, self.mask_sha256),
            support_mask_sha256=support,
            sam_response_sha256=digest("sam:" + "|".join(texts)),
            box_percent_xyxy=BOX,
        )


def coordinator(
    auditor: ScriptedAuditor,
    hook: RegionReplanHook | None,
    pre_review_check: Callable[[AuditPlan, CorrectionGateInvocation], bool | str] | None = None,
) -> RequirementAuditCoordinator:
    return RequirementAuditCoordinator(
        planner=make_requirement_planner_service(
            min_blocking_uncovered_run_units=1,
            max_uncovered_unit_fraction=0.34,
            include_source_image=False,
            max_atomic_excerpt_units=4,
            qwen=UnusedQwenProvider(),
            primary_repair_attempts=0,
            max_attempts=4,
        ),
        auditor=auditor,
        region_replan=hook,
        pre_review_check=pre_review_check,
    )


def invocation(tmp_path: Path, *, deadline: float | None = None) -> CorrectionGateInvocation:
    return replace(_gate_invocation(tmp_path), deadline_monotonic=deadline)


async def run_gate(
    tmp_path: Path,
    auditor: ScriptedAuditor,
    check: FakeRegionCheck,
    max_attempts: int,
    *,
    deadline: float | None = None,
    clock: Callable[[], float] | None = None,
    pre_review_check: Callable[[AuditPlan, CorrectionGateInvocation], bool | str] | None = None,
) -> PreEditorOutcome:
    hook = (
        RegionReplanHook(max_attempts=max_attempts, check=check)
        if clock is None
        else RegionReplanHook(max_attempts=max_attempts, check=check, clock=clock)
    )
    return await coordinator(auditor, hook, pre_review_check).run(
        invocation(tmp_path, deadline=deadline)
    )
