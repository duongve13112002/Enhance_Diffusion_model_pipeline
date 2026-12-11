"""Corfix2 (R-261, R-260): a planning-gate exception settles with a closed class label.

Fail-closed invariant under test: any exception that escapes the planning gate settles the job
as a stop (never an edit, never a hidden pass) and carries only a closed class label in its
reason codes, never exception text. A review bundle the validators refuse never reaches the
editor: the gate settles ``review_bundle_invalid`` with the check that refused it. The first
live generate-then-correct job (r29) ended ``planning_outcome_ambiguous`` because the bundle
took the correction job's prompt ids while the prior ledger carries the generation job's.

Labelled doubles only: scripted local transport, a knowledge-service double and a judge double;
the audit service, the gate, the stage and every validator are the real code.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
from image_correction.contracts import closed_error_class
from image_correction.correction_gate import (
    REVIEW_BUNDLE_INVALID,
    BundleRefusalError,
    CorrectionGateInvocation,
    PreEditorOutcome,
    PreEditorStatus,
    PriorGenerationMaterial,
    RequirementAuditCoordinator,
    bundle_refusal_code,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_planner import PlannerImage, RequirementPlanningInvocation
from tests.integration.test_qwen_audit_service import PNG, request_and_source
from tests.support.model_text import reading_job
from tests.unit.test_attested_violations import (
    _removal_reply,
    _verdict_reply,
    fact,
    hat_ledger,
)
from tests.unit.test_auto_reference_stage import _gate_stage
from tests.unit.test_correction_gate import ScriptedAuditor
from tests.unit.test_correction_gate_prior import FailingPlanner, coordinator, frozen_for
from tests.unit.test_observation_audit import ScriptedTransport, _service, policy

# The disposition store's reason grammar (automatic_review._REASON).
REASON_GRAMMAR = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
SECRET = "SECRET-TEXT /private/path http://internal.example:8080 sk-test-0000"


def r29_invocation(
    root: Path, prompt: str, ledger: Any, negative: str, harness: Any
) -> CorrectionGateInvocation:
    """The generate-then-correct shape: prior ledger + frozen bundle + attested removal."""

    request, image = request_and_source(root, "gate-job")
    request = request.model_copy(
        update={
            "original_prompt": prompt,
            "enhanced_prompt": None,
            "policy": policy(max_extra_vlm_calls=3),
        }
    )
    original = build_prompt_envelope(
        # The correction job's own envelope id; the prior ledger carries the generation job's.
        prompt_id="gen-0123456789abcdef01234567-correction-original",
        role=PromptRole.ORIGINAL,
        raw_content=prompt,
        declared_format=PromptFormat.TAGS,
    )
    planning = RequirementPlanningInvocation(
        edit_instruction=False,
        request_id=request.request_id,
        allow_cloud=request.policy.allow_cloud,
        original_prompt=original,
        source_image=PlannerImage(
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            media_type="image/png",
            width=64,
            height=64,
            data=PNG,
        ),
    )
    invocation = CorrectionGateInvocation(
        request=request,
        planning=planning,
        audit=AuditInvocation(
            request=request, source_image=image, change_kind_ceiling=UNGATED_CHANGE_KINDS
        ),
    )
    return replace(
        invocation,
        prior=PriorGenerationMaterial(
            ledger=ledger,
            ledger_sha256=ledger.sha256,
            frozen_bundle=frozen_for(harness),
            attested_violations=(fact(negative),),
            attested_removal="sam_mask",
        ),
    )


class _BoundGate(RequirementAuditCoordinator):
    async def run(self, invocation: Any, **kwargs: Any) -> PreEditorOutcome:
        with reading_job(invocation.request.original_prompt, allow_cloud=False):
            return await super().run(invocation, **kwargs)


def _gate(project_tmp: Path) -> tuple[Any, Any, Any, str, Any]:
    prompt, ledger, negative, carrier = hat_ledger()
    harness = _gate_stage(project_tmp, trigger="always", ledger=ledger)
    transport = ScriptedTransport([_verdict_reply(ledger), _removal_reply(carrier)])
    service = _service(project_tmp, transport, "observation_first_v1")
    invocation = r29_invocation(project_tmp, prompt, ledger, negative, harness)
    base = coordinator(ScriptedAuditor(), harness.stage)
    gate = _BoundGate(planner=base._planner, auditor=service, auto_references=harness.stage)
    return gate, service, invocation, negative, ledger


@pytest.fixture(autouse=True)
def reset_planner_calls() -> None:
    FailingPlanner.calls = 0


@pytest.mark.asyncio
async def test_r29_shape_reaches_the_editor_ready_bundle(project_tmp: Path) -> None:
    """Prior + EDIT + references + attested removal: the bundle takes the ledger's prompt ids."""

    gate, _, invocation, negative, ledger = _gate(project_tmp)
    assert ledger.original_prompt_id != invocation.planning.original_prompt.prompt_id
    outcome = await gate.run(invocation)
    assert FailingPlanner.calls == 0
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    assert outcome.reason_codes == ("reviewed_replay_required",)
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.auto_references is not None
    assert bundle.original_prompt_id == ledger.original_prompt_id
    assert bundle.enhanced_prompt_id is None and ledger.enhanced_prompt_id is None
    (edit,) = bundle.audit_plan.edits
    assert edit.operation.value == "remove" and tuple(edit.requirement_ids) == (negative,)


@pytest.mark.asyncio
async def test_a_bundle_the_validators_refuse_settles_with_the_named_check(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Part (c): the refused bundle never reaches the editor and names its check."""

    gate, service, invocation, _, _ = _gate(project_tmp)
    audit = service.audit

    def tampered(bound: Any) -> Any:
        execution = audit(bound)
        receipt = execution.qwen_live_receipt
        assert receipt is not None
        # A receipt for another plan: ``bind_audit_receipt`` refuses it. Labelled tamper double.
        return replace(
            execution, qwen_live_receipt=receipt.model_copy(update={"plan_sha256": "0" * 64})
        )

    monkeypatch.setattr(service, "audit", tampered)
    outcome = await gate.run(invocation)
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (REVIEW_BUNDLE_INVALID, f"{REVIEW_BUNDLE_INVALID}:audit_receipt")
    assert outcome.review_bundle is None
    assert all(REASON_GRAMMAR.fullmatch(code) for code in outcome.reason_codes)


@pytest.mark.asyncio
async def test_a_prompt_provenance_refusal_names_its_check(project_tmp: Path) -> None:
    """Sibling form of the r29 defect: a bundle that disagrees with its ledger on the prompt id."""

    gate, _, invocation, _, ledger = _gate(project_tmp)
    outcome = await gate.run(invocation)
    bundle = outcome.review_bundle
    assert bundle is not None
    with pytest.raises(ValueError, match="prompt provenance") as refused:
        type(bundle)(
            **{
                **{name: getattr(bundle, name) for name in type(bundle).model_fields},
                "original_prompt_id": invocation.planning.original_prompt.prompt_id,
            }
        )
    assert bundle_refusal_code(refused.value) == "prompt_provenance"
    assert ledger.original_prompt_id != invocation.planning.original_prompt.prompt_id


def test_bundle_refusal_codes_are_labels_and_text_never_leaks() -> None:
    assert bundle_refusal_code(ValueError(SECRET)) == "other"
    assert bundle_refusal_code(BundleRefusalError("audit_plan", SECRET)) == "audit_plan"
    for bad in ("", "Audit-Plan", "x" * 40, SECRET):
        with pytest.raises(ValueError, match="snake_case"):
            BundleRefusalError(bad, "message")


class _BoomError(Exception):
    pass


@pytest.mark.parametrize(
    ("error", "label"),
    [
        (TimeoutError(SECRET), "timeout"),
        (ValueError(SECRET), "value_error"),
        (TypeError(SECRET), "type_error"),
        (KeyError(SECRET), "lookup_error"),
        (IndexError(SECRET), "lookup_error"),
        (FileNotFoundError(SECRET), "os_error"),
        (RuntimeError(SECRET), "runtime_error"),
        (_BoomError(SECRET), "other"),
        (KeyboardInterrupt(SECRET), "other"),
    ],
)
def test_the_class_label_is_closed_and_never_carries_text(error: BaseException, label: str) -> None:
    assert closed_error_class(error) == label


@given(
    message=st.text(max_size=80),
    kind=st.sampled_from(
        [
            ValueError,
            TypeError,
            KeyError,
            OSError,
            TimeoutError,
            RuntimeError,
            _BoomError,
            ArithmeticError,
        ]
    ),
)
def test_property_the_class_label_never_depends_on_the_message(
    message: str, kind: type[BaseException]
) -> None:
    label = closed_error_class(kind(message))
    assert label == closed_error_class(kind("other text"))
    assert REASON_GRAMMAR.fullmatch(f"planning_gate_exception:{label}")
    assert label in {
        "timeout",
        "value_error",
        "type_error",
        "lookup_error",
        "os_error",
        "runtime_error",
        "other",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "label"),
    [
        (ValueError(SECRET), "value_error"),
        (TypeError(SECRET), "type_error"),
        (KeyError(SECRET), "lookup_error"),
        (OSError(SECRET), "os_error"),
        (RuntimeError(SECRET), "runtime_error"),
        (_BoomError(SECRET), "other"),
    ],
)
async def test_a_planning_gate_exception_settles_g04_with_its_closed_class(
    project_tmp: Path, error: Exception, label: str
) -> None:
    """Part (a): the main reason and the fail-closed outcome stay; the class is added, no text."""

    from test_automatic_mode import disposition, visited_states
    from test_best_effort_flow import assert_no_image, effort_runtime, run_dispatched
    from test_clarification_flow import HUMAN_STATES, swap_gate

    from image_correction.correction_jobs import CorrectionJobState as State

    class RaisingGate(RequirementAuditCoordinator):
        async def run(self, invocation: Any, **kwargs: Any) -> PreEditorOutcome:
            raise error

    auditor = ScriptedAuditor(mode="edit")
    runtime, _ = effort_runtime(project_tmp, auditor=auditor)
    base = runtime._requirements.coordinator
    swap_gate(runtime, RaisingGate(planner=base._planner, auditor=auditor))
    job_id = f"gate-exception-{label}"
    final = await run_dispatched(runtime, project_tmp, job_id)
    assert (final.state, final.reason_code) == (State.FAILED, "planning_outcome_ambiguous")
    record = disposition(runtime.store, job_id)
    assert record["gate_id"] == "G04"
    assert record["reason_codes"] == [
        "planning_outcome_ambiguous",
        f"planning_gate_exception:{label}",
    ]
    assert "SECRET" not in str(record) and "sk-test" not in str(record)
    assert_no_image(runtime.store, job_id)
    assert not HUMAN_STATES & set(visited_states(runtime.store, job_id))
    await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("label", ["gate_timeout", "gate_cancelled"])
async def test_a_timeout_or_cancel_settlement_carries_its_class(
    project_tmp: Path, label: str
) -> None:
    from test_automatic_mode import disposition
    from test_automatic_recovery_and_stops import automatic_runtime, resting_job

    from image_correction.correction_jobs import CorrectionJobState

    runtime = automatic_runtime(project_tmp, [])
    job = resting_job(runtime.store, f"planning-{label}", state=CorrectionJobState.PLANNING)
    settled = runtime._settle_interrupted_planning(job.job_id, label)
    assert settled.state is CorrectionJobState.FAILED
    assert disposition(runtime.store, job.job_id)["reason_codes"] == [
        "planning_outcome_ambiguous",
        f"planning_gate_exception:{label}",
    ]
    await runtime.close()


CLOSED_CLASSES = (
    "timeout",
    "value_error",
    "type_error",
    "lookup_error",
    "os_error",
    "runtime_error",
    "other",
)


class _CrashingAuditor(ScriptedAuditor):
    """Labelled double: an auditor that raises an unexpected (non-``AuditExecutionError``) error."""

    def audit(self, invocation: AuditInvocation) -> Any:
        self.calls += 1
        raise RuntimeError(SECRET)


@pytest.mark.parametrize("label", CLOSED_CLASSES)
def test_the_closed_audit_class_keeps_the_best_effort_trigger(label: str) -> None:
    """F1: ``audit_error_class:<c>`` is an audit detail, so the planning trigger survives it."""

    from image_correction import best_effort_edit as effort

    codes = ("audit_execution_failed", f"audit_error_class:{label}")
    assert effort.planning_trigger(codes) == "audit_execution_failed"
    assert effort.planning_trigger(("audit_execution_failed",)) == "audit_execution_failed"


@pytest.mark.parametrize(
    "extra",
    [
        "audit_error_class:",
        "audit_error_class:Bad Label",
        f"audit_error_class:{'x' * 120}",
        "review_bundle_invalid",
        "review_bundle_invalid:audit_plan",
        "planning_gate_exception:value_error",
        "gate_timeout",
        "gate_cancelled",
        "auto_reference_stage_failed",
        "rewrite_check_failed:value_error",
    ],
)
def test_no_other_new_closed_label_widens_the_best_effort_trigger(extra: str) -> None:
    """Class sweep: only the audit detail is admitted beside a trigger; each other label refuses."""

    from image_correction import best_effort_edit as effort

    assert effort.planning_trigger(("audit_execution_failed", extra)) is None
    assert effort.planning_trigger((extra,)) is None


@pytest.mark.asyncio
async def test_an_unexpected_auditor_exception_still_gets_the_best_effort_source(
    project_tmp: Path,
) -> None:
    """F1 end to end: real gate -> real runtime -> ``settle_without_plan`` delivers the source."""

    from test_automatic_mode import disposition
    from test_best_effort_flow import SOURCE, assert_no_image, effort_runtime, run_dispatched

    from image_correction.correction_jobs import CorrectionJobState as State
    from image_correction.deliverable_label import REASON_EDITOR_MASK_REQUIRED

    runtime, planned = effort_runtime(project_tmp, auditor=_CrashingAuditor(), mask_free=False)
    seen: list[tuple[str, ...]] = []
    settle = runtime._candidates.settle_without_plan

    def spy(job_id: str, reason_codes: tuple[str, ...]) -> Any:
        seen.append(tuple(reason_codes))
        return settle(job_id, reason_codes)

    runtime._candidates.settle_without_plan = spy  # type: ignore[method-assign]
    final = await run_dispatched(runtime, project_tmp, "auditor-crash")
    assert seen == [("audit_execution_failed", "audit_error_class:runtime_error")]
    assert final.state is State.COMPLETED_UNVERIFIED and planned.calls == 0
    record = disposition(runtime.store, "auditor-crash")
    assert record["gate_id"] == "G39"
    assert record["reason_codes"] == [REASON_EDITOR_MASK_REQUIRED, "audit_execution_failed"]
    served = runtime.store.read_deliverable("auditor-crash")
    assert served is not None and served[1] == SOURCE
    assert "SECRET" not in str(record) and "sk-test" not in str(record)
    # With the setting off the same stop keeps the unchanged G01 refusal and serves no image.
    off, _ = effort_runtime(project_tmp, enabled=False, auditor=_CrashingAuditor(), mask_free=False)
    refused = await run_dispatched(off, project_tmp, "auditor-crash-off")
    assert refused.state is State.FAILED and refused.reason_code == "planning_requires_review"
    assert disposition(off.store, "auditor-crash-off")["gate_id"] == "G01"
    assert_no_image(off.store, "auditor-crash-off")
    await runtime.close()
    await off.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["timeout", "cancel"])
async def test_the_planning_runtime_binds_the_timeout_and_cancel_labels(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """F2: a deadline settles as ``gate_timeout``, a cancelled gate as ``gate_cancelled``."""

    from datetime import UTC, datetime

    from test_correction_runtime import composed_runtime, gate_invocation, png_bytes, request

    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=f"label-binding-{path}",
        evaluated_at=datetime.now(UTC),
    )
    started = asyncio.Event()

    async def wait_forever(_invocation: object) -> object:
        started.set()
        await asyncio.Future()
        raise AssertionError("unreachable")

    runtime._requirements.coordinator.run = wait_forever  # type: ignore[method-assign]
    classes: list[str | None] = []
    settle = runtime._settle_interrupted_planning

    def recording(job_id: str, error_class: str | None = None) -> Any:
        classes.append(error_class)
        return settle(job_id, error_class)

    monkeypatch.setattr(runtime, "_settle_interrupted_planning", recording)
    if path == "timeout":
        # Test-only: shorten the configured deadline of the frozen settings object.
        object.__setattr__(runtime._settings, "planning_timeout_seconds", 0.05)
    task = asyncio.create_task(
        runtime.execute_planning(
            submission, gate_invocation(project_tmp, correction_request, source)
        )
    )
    if path == "timeout":
        _settled, outcome = await task
        assert outcome is None
    else:
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert classes == ["gate_timeout" if path == "timeout" else "gate_cancelled"]
    await runtime.close()
