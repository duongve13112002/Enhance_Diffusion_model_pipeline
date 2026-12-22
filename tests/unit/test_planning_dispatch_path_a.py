"""Decision 1048 path A (T2): the gate turns an open-question stop into one admitted dispatch.

With ``correction.planning_dispatch.after_open_questions`` true (handed to the gate in the
invocation's job facts), a REVIEW plan whose only unresolved condition is its open questions
(branch (a): observed violated rows, edit set equal to the violated set, non-empty edits) is
derived into an EDIT plan by changing only ``recommendation`` and ``open_questions``, re-validated
and recorded. Every other stop is kept, and with the key off the stored bytes are unchanged.
The planner and auditor are labelled doubles; no model, editor or network call is made.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import AuditPlan, Recommendation
from image_correction.audit_service import AuditExecution, AuditInvocation
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    CorrectionReviewBundle,
    DispatchJobFacts,
    PreEditorOutcome,
    PreEditorStatus,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.planning_dispatch import (
    PATH_OPEN_QUESTIONS,
    REFUSED_AUTO_REFERENCES,
    REFUSED_CANCELLED,
    REFUSED_FACT_MISSING,
    REFUSED_NOT_AUTOMATIC,
    REFUSED_REQUEST_UNBOUND,
    derive_open_question_plan,
)
from image_correction.requirement_reconciliation import reconcile_audit_plan
from tests.unit.test_correction_gate import ScriptedAuditor, _coordinator, _gate_invocation

REQUEST_SHA = hashlib.sha256(b"planning-dispatch-request").hexdigest()


class OpenQuestionAuditor(ScriptedAuditor):
    """Labelled double: the edit plan, re-labelled REVIEW with open questions."""

    def __init__(self, *, questions: tuple[str, ...] = ("Which shade is meant?",), **extra: Any):
        super().__init__(mode="edit")
        self.questions = questions
        self.extra = extra

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        base = super().audit(invocation)
        payload = base.plan.model_dump(mode="json")
        payload.update(
            {"recommendation": "review", "open_questions": list(self.questions), **self.extra}
        )
        plan = AuditPlan.validate_payload(payload, context=invocation.validation_context())
        self.last_plan = plan
        ledger = invocation.trusted_requirement_ledger
        assert ledger is not None
        return replace(base, plan=plan, reconciliation=reconcile_audit_plan(ledger, plan))


def _job(**changes: Any) -> DispatchJobFacts:
    values: dict[str, Any] = {
        "after_open_questions": True,
        "automatic": True,
        "request_sha256": REQUEST_SHA,
    }
    values.update(changes)
    return DispatchJobFacts(**values)


def _invocation(tmp_path: Path, job: DispatchJobFacts | None) -> CorrectionGateInvocation:
    return replace(_gate_invocation(tmp_path), dispatch_job=job)


async def _run(tmp_path: Path, auditor: ScriptedAuditor, job: DispatchJobFacts | None):
    return await _coordinator(auditor).run(_invocation(tmp_path, job))


@pytest.mark.asyncio
async def test_key_true_admits_the_open_question_stop_with_a_derived_edit_plan(
    tmp_path: Path,
) -> None:
    outcome = await _run(tmp_path, OpenQuestionAuditor(), _job())
    assert outcome.status is PreEditorStatus.AWAITING_REVIEW
    dispatch = outcome.planning_dispatch
    assert dispatch is not None and outcome.review_bundle is not None
    assert dispatch.path == PATH_OPEN_QUESTIONS
    assert dispatch.request_sha256 == REQUEST_SHA
    assert dispatch.open_question_count == 1
    assert dispatch.route_id is None and dispatch.capability_id is None
    assert dispatch.editor_logical_calls == 0
    plan = outcome.review_bundle.audit_plan
    assert plan.recommendation is Recommendation.EDIT and plan.open_questions == ()
    assert dispatch.dispatch_plan_sha256 == canonical_plan_sha256(plan)
    assert dispatch.audit_plan_sha256 != dispatch.dispatch_plan_sha256
    # The open-question text is never stored.
    assert "Which shade" not in outcome.review_bundle.model_dump_json()
    # The stored bundle passes its own integrity check (round trip).
    stored = _reload(json.loads(outcome.review_bundle.model_dump_json()), tmp_path)
    assert stored.planning_dispatch == dispatch


@pytest.mark.asyncio
async def test_key_false_keeps_the_stop_and_the_stored_bytes(tmp_path: Path) -> None:
    off = await _run(tmp_path, OpenQuestionAuditor(), _job(after_open_questions=False))
    absent = await _run(tmp_path, OpenQuestionAuditor(), None)
    assert off.status is PreEditorStatus.NEEDS_REVIEW
    assert "audit_plan_open_questions" in off.reason_codes
    assert off.planning_dispatch is None and off.dispatch_refusal is None
    assert off.model_dump_json() == absent.model_dump_json()
    assert "planning_dispatch" not in json.loads(off.model_dump_json())


@pytest.mark.asyncio
async def test_a_non_automatic_job_keeps_the_stop(tmp_path: Path) -> None:
    outcome = await _run(tmp_path, OpenQuestionAuditor(), _job(automatic=False))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.planning_dispatch is None
    assert outcome.dispatch_refusal == REFUSED_NOT_AUTOMATIC
    # The in-process refusal is never part of the stored planning evidence.
    assert "dispatch_refusal" not in json.loads(outcome.model_dump_json())


@pytest.mark.asyncio
async def test_a_cancelled_gate_admits_nothing(tmp_path: Path) -> None:
    coordinator = _coordinator(OpenQuestionAuditor())
    invocation = _invocation(tmp_path, _job())
    outcome = await coordinator._run(invocation, _trace(), cancelled=lambda: True)
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.planning_dispatch is None
    assert outcome.dispatch_refusal == REFUSED_CANCELLED


@pytest.mark.asyncio
async def test_an_expired_deadline_admits_nothing(tmp_path: Path) -> None:
    invocation = replace(_invocation(tmp_path, _job()), deadline_monotonic=0.0)
    outcome = await _coordinator(OpenQuestionAuditor()).run(invocation)
    assert outcome.planning_dispatch is None
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_automatic_references_refuse_the_dispatch(tmp_path: Path) -> None:
    coordinator = _coordinator(OpenQuestionAuditor())
    coordinator._auto_references = object()  # labelled double: any configured stage refuses
    outcome = await coordinator.run(_invocation(tmp_path, _job()))
    assert outcome.planning_dispatch is None
    assert outcome.dispatch_refusal == REFUSED_AUTO_REFERENCES


@pytest.mark.asyncio
async def test_an_unverifiable_row_keeps_the_stop(tmp_path: Path) -> None:
    """A REVIEW plan with any second unresolved condition is not branch (a)."""

    class Unverifiable(OpenQuestionAuditor):
        def audit(self, invocation: AuditInvocation) -> AuditExecution:
            execution = super().audit(invocation)
            payload = execution.plan.model_dump(mode="json")
            payload["retrieval_requests"] = []
            payload["edits"] = []
            payload["regions"] = []
            payload["entities"] = []
            plan = AuditPlan.validate_payload(payload, context=invocation.validation_context())
            ledger = invocation.trusted_requirement_ledger
            assert ledger is not None
            return replace(execution, plan=plan, reconciliation=reconcile_audit_plan(ledger, plan))

    outcome = await _run(tmp_path, Unverifiable(), _job())
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.planning_dispatch is None


def _trace():
    from image_correction.correction_gate import _MergedTrace

    return _MergedTrace()


def _reload(payload: dict[str, Any], tmp_path: Path) -> CorrectionReviewBundle:
    """Decode stored bundle bytes the way the reviewed-authorization loader does."""

    from image_correction.requirement_ledger import RequirementLedger
    from image_correction.requirement_reconciliation import ObservationReconciliation

    context = _gate_invocation(tmp_path).audit.validation_context()
    return CorrectionReviewBundle.model_validate(
        {
            **payload,
            "ledger": RequirementLedger.model_validate(payload["ledger"]),
            "audit_plan": AuditPlan.validate_payload(payload["audit_plan"], context=context),
            "reconciliation": ObservationReconciliation.model_validate(payload["reconciliation"]),
        }
    )


@pytest.mark.asyncio
async def test_a_forged_bundle_record_is_refused(tmp_path: Path) -> None:
    outcome = await _run(tmp_path, OpenQuestionAuditor(), _job())
    bundle = outcome.review_bundle
    assert bundle is not None and bundle.planning_dispatch is not None
    stored = json.loads(bundle.model_dump_json())
    for field, value in (
        ("dispatch_plan_sha256", "b" * 64),
        ("ledger_sha256", "c" * 64),
        ("source_sha256", "d" * 64),
        ("policy_sha256", "e" * 64),
        # Claiming the model plan was the derived one drops the receipt binding.
        ("audit_plan_sha256", stored["audit_plan_sha256"]),
    ):
        forged = json.loads(bundle.model_dump_json())
        forged["planning_dispatch"][field] = value
        # Refused by the bundle check or, for a self-inconsistent record, by the record itself.
        with pytest.raises(ValueError, match=r"planning dispatch|open-question dispatch"):
            _reload(forged, tmp_path)
    # A record cannot ride on a bundle whose plan is still REVIEW.
    from_review = json.loads(bundle.model_dump_json())
    from_review["audit_plan"]["recommendation"] = "review"
    from_review["audit_plan"]["open_questions"] = ["q"]
    with pytest.raises(ValueError):
        _reload(from_review, tmp_path)


# Runtime end to end (submit, plan, automatic authorization, one candidate, G40).


def _dispatch_runtime(project_tmp: Path, calls: list[str], *, key: bool, single: bool):
    from test_automatic_dispatch import automatic_runtime

    runtime = automatic_runtime(project_tmp, calls, auditor=OpenQuestionAuditor())
    candidates = runtime._candidates
    routes = tuple(replace(item, single_dispatch=single) for item in candidates._routes)
    settings = replace(candidates._settings, planning_dispatch_after_open_questions=key)
    from image_correction.candidate_coordinator import CandidateCoordinator

    runtime._candidates = CandidateCoordinator(
        store=runtime.store, routes=routes, settings=settings
    )
    return runtime


@pytest.mark.asyncio
async def test_runtime_key_true_dispatches_once_and_ends_g40_unverified(project_tmp: Path) -> None:
    from test_automatic_dispatch import run_to_end
    from test_automatic_mode import disposition

    from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState

    calls: list[str] = []
    runtime = _dispatch_runtime(project_tmp, calls, key=True, single=True)
    try:
        final = await run_to_end(runtime, project_tmp, "pd-e2e")
        assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
        assert final.reason_code == "planning_dispatch_open_questions"
        assert len(calls) == 1
        record = disposition(runtime.store, "pd-e2e")
        assert record["gate_id"] == "G40" and record["passed_automated_checks"] is False
        bundles = [
            item
            for item in runtime.store.artifacts_for_job("pd-e2e")
            if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        ]
        stored = json.loads(runtime.store.read_artifact(bundles[0].artifact_id))
        assert stored["planning_dispatch"]["path"] == "open_questions"
        job = runtime.store.get_job("pd-e2e")
        assert job is not None
        assert stored["planning_dispatch"]["request_sha256"] == job.request_sha256
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_runtime_key_false_keeps_the_g01_stop_and_sends_nothing(project_tmp: Path) -> None:
    from test_automatic_dispatch import run_to_end

    from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState

    calls: list[str] = []
    runtime = _dispatch_runtime(project_tmp, calls, key=False, single=True)
    try:
        final = await run_to_end(runtime, project_tmp, "pd-off")
        assert final.state is CorrectionJobState.FAILED
        assert calls == []
        kinds = {item.kind for item in runtime.store.artifacts_for_job("pd-off")}
        assert CorrectionArtifactKind.PLAN_REVIEW_BUNDLE not in kinds
        planning = [
            item
            for item in runtime.store.artifacts_for_job("pd-off")
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        stored = json.loads(runtime.store.read_artifact(planning[0].artifact_id))
        assert "planning_dispatch" not in stored and "dispatch_refusal" not in stored
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_runtime_refuses_a_record_bound_to_another_request(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_automatic_dispatch import run_to_end

    import image_correction.correction_runtime as runtime_module
    from image_correction.correction_jobs import CorrectionJobState

    def other_request(**fields: Any) -> DispatchJobFacts:
        # Labelled probe: the gate is handed a digest that is not the job's.
        return DispatchJobFacts(**{**fields, "request_sha256": "f" * 64})

    monkeypatch.setattr(runtime_module, "DispatchJobFacts", other_request)
    calls: list[str] = []
    runtime = _dispatch_runtime(project_tmp, calls, key=True, single=True)
    try:
        final = await run_to_end(runtime, project_tmp, "pd-unbound")
        assert final.state is CorrectionJobState.FAILED
        assert final.reason_code == REFUSED_REQUEST_UNBOUND
        assert calls == []
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_runtime_route_without_the_cap_sends_nothing(project_tmp: Path) -> None:
    from test_automatic_dispatch import run_to_end

    from image_correction.correction_jobs import CorrectionJobState

    calls: list[str] = []
    runtime = _dispatch_runtime(project_tmp, calls, key=True, single=False)
    try:
        final = await run_to_end(runtime, project_tmp, "pd-uncapped-e2e")
        assert final.state is CorrectionJobState.FAILED
        assert final.reason_code == "planning_dispatch_single_call_unsupported"
        assert calls == []
    finally:
        await runtime.close()


def test_runtime_rejects_unbound_request_code_is_a_refusal() -> None:
    from image_correction.planning_dispatch import REFUSAL_CODES

    assert REFUSED_REQUEST_UNBOUND in REFUSAL_CODES
    assert REFUSED_FACT_MISSING in REFUSAL_CODES


def test_job_facts_refuse_invalid_values() -> None:
    with pytest.raises(TypeError):
        DispatchJobFacts(
            after_open_questions=1,  # type: ignore[arg-type]
            automatic=True,
            request_sha256=REQUEST_SHA,
        )
    with pytest.raises(TypeError):
        DispatchJobFacts(after_open_questions=True, automatic=True, request_sha256="x")


def test_outcome_refuses_a_dispatch_without_awaiting_review() -> None:
    with pytest.raises(ValueError):
        PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=("x",),
            request_id="r",
            dispatch_refusal="not_a_refusal_code",
        )


@pytest.mark.asyncio
@given(
    texts=st.lists(
        st.text(st.characters(categories=("L", "N", "P")), min_size=1, max_size=30),
        min_size=1,
        max_size=4,
        unique=True,
    )
)
async def test_property_derivation_changes_only_the_two_fields(tmp_path_factory, texts) -> None:
    """Whatever the open-question text, the derived plan differs only in the two fields."""

    questions = tuple(f"OQ-{index}-{text}?" for index, text in enumerate(texts))
    tmp_path = tmp_path_factory.mktemp("prop")
    auditor = OpenQuestionAuditor(questions=questions)
    invocation = replace(_gate_invocation(tmp_path), dispatch_job=_job())
    outcome = await _coordinator(auditor).run(invocation)
    # Every branch-(a) plan is admitted, whatever its question text.
    assert outcome.planning_dispatch is not None and outcome.review_bundle is not None
    derived = outcome.review_bundle.audit_plan.model_dump(mode="json")
    model = auditor.last_plan.model_dump(mode="json")
    # Exactly the model plan with only the recommendation and the open questions changed.
    assert derived == {**model, "recommendation": "edit", "open_questions": []}
    assert outcome.planning_dispatch.open_question_count == len(questions)
    assert outcome.planning_dispatch.audit_plan_sha256 == canonical_plan_sha256(auditor.last_plan)
    # The open-question text is never stored (each question carries a marker found nowhere else).
    assert "OQ-" not in outcome.review_bundle.model_dump_json()
    assert "OQ-" not in outcome.model_dump_json()


@pytest.mark.asyncio
async def test_derive_refuses_a_validator_that_changes_any_other_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If re-validation changed anything beyond the two fields, the derivation is refused."""

    import image_correction.planning_dispatch as dispatch_module

    auditor = OpenQuestionAuditor()
    admitted = await _run(tmp_path, auditor, _job())
    assert admitted.planning_dispatch is not None
    real = AuditPlan.validate_payload

    def drifting(payload: dict[str, Any], **kwargs: Any) -> AuditPlan:
        # Labelled double: a validator that silently extends the coverage note of an EDIT plan.
        if payload["recommendation"] == "edit":
            payload = {**payload, "coverage_notes": payload["coverage_notes"] + " Extended."}
        return real(payload, **kwargs)

    monkeypatch.setattr(dispatch_module.AuditPlan, "validate_payload", staticmethod(drifting))
    outcome = await _run(tmp_path, OpenQuestionAuditor(), _job())
    assert outcome.planning_dispatch is None
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW


def test_derive_refuses_a_plan_that_is_not_review() -> None:
    assert (
        derive_open_question_plan(
            object(),  # type: ignore[arg-type]
            object(),  # type: ignore[arg-type]
            context=None,  # type: ignore[arg-type]
            reference_comparison=False,
        )
        is None
    )
