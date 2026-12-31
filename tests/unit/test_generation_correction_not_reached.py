"""A correction that ended before its reference stage is no binding mismatch (R-206, R-242, R-261).

Labelled doubles only: the fake store and dispatcher of the adapter tests hold synthetic
artifacts, and the real adapter, gate and record function read them. The cases whose reference
stage runs use the real gate, stage, durable runtime, dispatcher and store with a scripted
auditor. The G02 case replays the facts of one laptop job as a synthetic fixture. Nothing here
is live inference.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from image_correction import correction_gate, generation_correction
from image_correction.auto_reference_client import AutoReferenceClientError
from image_correction.auto_reference_evidence import (
    CAP_REASON_BY_DECISION,
    CAP_REASON_NEGATION_SCOPE,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.candidate_coordinator import CandidateReviewMode
from image_correction.correction_gate import (
    BundleRefusalError,
    PreEditorOutcome,
    PreEditorStatus,
    RequirementAuditCoordinator,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStoreError,
)
from image_correction.correction_jobs_api import DurableCorrectionDispatcher
from image_correction.generation_correction import (
    InProcessGenerationCorrector,
    correction_job_id,
)
from image_correction.generation_media_authority import CorrectionMediaInputs
from image_correction.generation_pipeline import (
    CorrectionHandoff,
    CorrectionOutcome,
    GenerationPipelineService,
)
from image_correction.reference_pipeline import InputRefusalCode
from tests.config_factories import queue_settings
from tests.unit.auto_reference_doubles import Ref, build_bundle
from tests.unit.test_auto_reference_stage import SOURCE_PNG
from tests.unit.test_correction_gate import ScriptedAuditor
from tests.unit.test_correction_gate_prior import generation_ledger
from tests.unit.test_correction_runtime import composed_runtime
from tests.unit.test_generation_correction_adapter import (
    GEN_JOB,
    SOURCE_SHA,
    FakeDispatcher,
    FakeStore,
    Job,
    adapter,
    disposition_document,
    end_to_end,
    frozen_service,
    handoff,
    invocation_for,
    settings,
)
from tests.unit.test_planning_gate_exception_classes import _gate

Kind = CorrectionArtifactKind
State = CorrectionJobState
JOB_ID = correction_job_id(GEN_JOB)
STOPPED = (State.NEEDS_REVIEW, State.FAILED, State.CANCELLED, State.TIMED_OUT)
# The kinds a job can hold before its reference stage; every other kind proves a later step.
EARLY_KINDS = {
    Kind.REQUEST,
    Kind.SOURCE_IMAGE,
    Kind.USER_MASK,
    Kind.USER_REFERENCE_IMAGE,
    Kind.PLANNING_EVIDENCE,
    Kind.CLARIFICATION,
    Kind.AUTOMATIC_DISPOSITION,
}
LEDGER = generation_ledger()
BUILT, BUNDLE = frozen_service(LEDGER)
RECORD = GenerationPipelineService._correction_record


def frozen_handoff(**updates: Any) -> CorrectionHandoff:
    values: dict[str, Any] = {
        "ledger": LEDGER,
        "bundle": BUNDLE,
        "service_bundle_bytes": BUILT.bundle_bytes,
        "reference_blobs": dict(BUILT.blobs),
    }
    values.update(updates)
    return handoff(**values)


def planning_evidence(*reasons: str) -> bytes:
    """The gate's own serialized stop, so the reader is tested on the real record shape."""

    return (
        PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=reasons or ("observation_unresolved",),
            request_id=JOB_ID,
            ledger_sha256=LEDGER.sha256,
            ledger=LEDGER,
        )
        .model_dump_json()
        .encode()
    )


class StoppedDispatcher(FakeDispatcher):
    """Ends the job in ``state`` holding exactly ``stored`` beside its source."""

    def __init__(
        self,
        store: FakeStore,
        state: CorrectionJobState,
        reason: str | None,
        stored: tuple[tuple[CorrectionArtifactKind, bytes], ...],
        source: bytes | None,
    ) -> None:
        super().__init__(store, final=None)
        self.ending = (state, reason, stored, source)

    async def submit_in_process(
        self, envelope: Any, source: bytes, actor: str, *, prior: Any, **rest: Any
    ) -> Any:
        state, reason, stored, kept = self.ending
        job_id = envelope.request.request_id
        self.store.jobs[job_id] = Job(state, reason_code=reason, job_id=job_id)
        if kept is not None:
            self.store.add(job_id, Kind.SOURCE_IMAGE, kept)
        for kind, data in stored:
            self.store.add(job_id, kind, data)
        return SimpleNamespace(job=SimpleNamespace(job_id=job_id))


async def ended(
    state: CorrectionJobState,
    *stored: tuple[CorrectionArtifactKind, bytes],
    reason: str | None = None,
    source: bytes | None = SOURCE_PNG,
) -> CorrectionOutcome:
    store = FakeStore()
    dispatcher = StoppedDispatcher(store, state, reason, stored, source)
    return await asyncio.wait_for(adapter(dispatcher, store).correct(frozen_handoff()), 10)


def stopped(**updates: Any) -> CorrectionOutcome:
    """The outcome of a job proven to have ended before its reference stage."""

    values: dict[str, Any] = {
        "correction_job_id": JOB_ID,
        "state": "failed",
        "reason_code": "planning_requires_review",
        "source_sha256": SOURCE_SHA,
        "ledger_sha256": LEDGER.sha256,
        "bundle_id": None,
        "bundle_sha256": None,
        "result_sha256": None,
        "cap_reasons": (),
        "passed": False,
        "bundle_not_reached": True,
    }
    values.update(updates)
    return CorrectionOutcome(**values)


def assert_mismatch(outcome: CorrectionOutcome, job: CorrectionHandoff | None = None) -> None:
    assert RECORD(job or frozen_handoff(), outcome) == {
        "status": "binding_mismatch",
        "reason": "correction_binding_mismatch",
        "correction_job_id": JOB_ID,
    }


# --- the job that ended before the stage -------------------------------------------------------


@pytest.mark.asyncio
async def test_g02_a_planning_stop_is_not_corrected_with_its_own_state_and_reason() -> None:
    """G02: a frozen bundle was handed over, the audit answer stopped planning, none stored."""

    outcome = await ended(
        State.FAILED,
        (Kind.REQUEST, b"{}"),
        (
            Kind.PLANNING_EVIDENCE,
            planning_evidence("observation_dependency_conflict", "observation_unresolved"),
        ),
        (
            Kind.AUTOMATIC_DISPOSITION,
            disposition_document(
                JOB_ID,
                SOURCE_SHA,
                gate_id="G01",
                outcome="failed",
                terminal_state="failed",
                passed_automated_checks=False,
                delivered_candidate=None,
                reason_codes=["planning_requires_review", "planning_dispatch_trigger_not_allowed"],
            ),
        ),
        reason="planning_requires_review",
    )
    job = frozen_handoff()
    assert None not in job.frozen_service_ids
    assert (outcome.bundle_id, outcome.bundle_sha256) == (None, None)
    record = RECORD(job, outcome)
    assert record == {
        "status": "not_corrected",
        "reason": "planning_requires_review",
        "bundle_not_reached": True,
        "correction_job_id": JOB_ID,
        "state": "failed",
        "result_sha256": None,
        "cap_reasons": [],
        "passed": False,
    }
    assert GenerationPipelineService._correction_claim(outcome, record) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("state", STOPPED)
@pytest.mark.parametrize("evidence", [False, True], ids=["no-evidence", "evidence"])
async def test_every_stop_before_the_stage_keeps_its_own_state_and_reason(
    state: CorrectionJobState, evidence: bool
) -> None:
    """Its planning evidence proves the stop; without any, the store cannot say (F2)."""

    stored = ((Kind.PLANNING_EVIDENCE, planning_evidence()),) if evidence else ()
    reason = f"own_{state.value}_reason"
    outcome = await ended(state, *stored, reason=reason)
    if not evidence:
        assert outcome.bundle_not_reached is False
        assert_mismatch(outcome)
        return
    record = RECORD(frozen_handoff(), outcome)
    assert (record["status"], record["state"], record["reason"]) == (
        "not_corrected",
        state.value,
        reason,
    )
    assert record["bundle_not_reached"] is True and record["passed"] is False


def test_the_marker_is_recorded_only_where_a_bundle_was_expected() -> None:
    record = RECORD(frozen_handoff(bundle=None), stopped())
    assert record["status"] == "not_corrected" and "bundle_not_reached" not in record


# --- what the stored record must prove ---------------------------------------------------------


@pytest.mark.parametrize("state", list(State))
def test_only_a_terminal_uncompleted_state_can_be_not_reached(state: CorrectionJobState) -> None:
    store = FakeStore()
    store.add(JOB_ID, Kind.SOURCE_IMAGE, SOURCE_PNG)
    store.add(JOB_ID, Kind.PLANNING_EVIDENCE, planning_evidence())
    corrector = adapter(FakeDispatcher(store, final=None), store)
    job = frozen_handoff()
    _envelope, prior = corrector._build(job, JOB_ID)
    row: Any = Job(state, job_id=JOB_ID)
    outcome = corrector._outcome(job, JOB_ID, row, prior)
    assert outcome.bundle_not_reached is (state in STOPPED)
    if state not in STOPPED:
        assert_mismatch(outcome)
        # The record function does not rely on the corrector for this.
        assert_mismatch(replace(outcome, bundle_not_reached=True))


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [k for k in Kind if k is not Kind.AUTO_REFERENCE_BUNDLE])
async def test_any_artifact_of_a_later_step_keeps_the_mismatch(
    kind: CorrectionArtifactKind,
) -> None:
    data = planning_evidence() if kind is Kind.PLANNING_EVIDENCE else b"{}"
    if kind is Kind.SOURCE_IMAGE:
        data = SOURCE_PNG
    outcome = await ended(State.FAILED, (Kind.PLANNING_EVIDENCE, planning_evidence()), (kind, data))
    assert outcome.bundle_not_reached is (kind in EARLY_KINDS)
    if kind not in EARLY_KINDS:
        assert_mismatch(outcome)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "evidence",
    [
        b"{not json",
        b"[]",
        b"{}",
        b'{"reason_codes": "auto"}',
        b'{"reason_codes": []}',
        b'{"reason_codes": ["observation_unresolved", {"code": "x"}]}',
        b'{"reason_codes": ["observation_unresolved"], "auto_references": {"cap_reasons": []}}',
        b'{"reason_codes": ["observation_unresolved"], "auto_references": "damaged"}',
    ],
    ids=[
        "unreadable",
        "list",
        "empty",
        "reasons",
        "no-reasons",
        "reason-object",
        "stage-ran",
        "stage-damaged",
    ],
)
async def test_evidence_that_does_not_prove_the_early_stop_keeps_the_mismatch(
    evidence: bytes,
) -> None:
    readable = (Kind.PLANNING_EVIDENCE, planning_evidence())
    for stored in (
        ((Kind.PLANNING_EVIDENCE, evidence),),
        ((Kind.PLANNING_EVIDENCE, evidence), readable),
    ):
        outcome = await ended(State.FAILED, *stored)
        assert outcome.bundle_not_reached is False
        assert_mismatch(outcome)


@pytest.mark.asyncio
async def test_a_reference_stage_that_raises_in_the_real_gate_is_not_an_early_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise ValueError("test-owned stage failure")

    corrector, runtime, _service, _calls, ledger, built, bundle = end_to_end(tmp_path)
    monkeypatch.setattr(AutoReferenceStage, "run", broken)
    job = handoff(
        ledger=ledger,
        bundle=bundle,
        service_bundle_bytes=built.bundle_bytes,
        reference_blobs=dict(built.blobs),
    )
    await asyncio.wait_for(corrector.correct(job), timeout=30)
    gate = runtime.outcomes[0]
    assert gate.auto_references is None and gate.status is PreEditorStatus.NEEDS_REVIEW
    outcome = await ended(State.FAILED, (Kind.PLANNING_EVIDENCE, gate.model_dump_json().encode()))
    assert outcome.bundle_not_reached is False
    assert_mismatch(outcome)


def early_codes() -> frozenset[str]:
    """Every lead reason the gate gives only before the reference stage, spelled out here."""

    return frozenset(
        {
            "planner_execution_failed",
            "planner_incomplete",
            "planner_identity_mismatch",
            "audit_execution_failed",
            "audit_execution_invalid",
            "audit_plan_invalid",
            "reconciliation_missing",
            "reconciliation_mismatch",
            "audit_comparison_binding_mismatch",
            "verifier_violation_unplanned",
            "planner_edit_count_verdict_required",
            "trusted_ledger_incomplete",
            "audit_replacement_binding_changed",
            "audit_attribute_binding_changed",
            "audit_requirement_semantics_changed",
            "observation_schema_invalid",
            "observation_ledger_mismatch",
            "observation_requirement_duplicate",
            "observation_requirement_missing",
            "observation_requirement_invented",
            "edit_requirement_invented",
            "observation_semantic_conflict",
            "observation_unresolved",
            "predicate_participant_missing",
            "observation_dependency_conflict",
            "observation_edit_coverage_incomplete",
            "audit_plan_open_questions",
            "audit_plan_retrieval_requested",
            "observation_violation_recommends_no_edit",
            "observation_edit_without_violation",
            "observation_recommendation_conflict",
        }
    )


def voiding_codes() -> frozenset[str]:
    """The codes that void the proof wherever they stand among the reasons."""

    return frozenset(
        {
            "auto_reference_stage_failed",
            "review_bundle_invalid",
            "edit_reference_plan_mismatch",
            "placement_not_permitted",
        }
    )


def other_codes() -> frozenset[str]:
    """Codes of a stop at or after the stage, or on both sides of it, and unknown ones."""

    return frozenset(
        {
            "review_bundle_invalid:audit_receipt",
            "placement_attestation_required",
            "auto_reference_synthesis_invalid",
            "auto_reference_audit_unsupported",
            "bundle_expired",
            "reviewed_replay_required",
            "all_mandatory_requirements_satisfied",
            "prompt_tokens_exceeded",
            "prompt_budget_unsupported",
            "cloud_editor_disallowed",
            "OBSERVATION_UNRESOLVED",
            "observation_unresolved ",
            "",
        }
    )


def test_the_reason_lists_are_exactly_the_reviewed_ones() -> None:
    early = generation_correction._STOPS_BEFORE_REFERENCE_STAGE
    assert early == early_codes()
    voiding = generation_correction._REFERENCE_STAGE_POSSIBLE
    assert voiding == voiding_codes()
    # The stage's own cap reasons and the prompt check's input refusals (both sides of the stage).
    late = {*CAP_REASON_BY_DECISION.values(), *(item.value for item in InputRefusalCode)}
    assert early.isdisjoint(voiding | other_codes() | late)


@dataclass
class StageForm:
    """One way a job ends although its reference stage ran."""

    state: CorrectionJobState
    reason: str
    evidence: bool


def stage_forms() -> dict[str, StageForm]:
    refused = {
        f"refused-{code}": StageForm(State.FAILED, "planning_requires_review", True)
        for code in ("audit_plan", "audit_receipt", "reconciliation", "prompt_provenance")
    }
    ambiguous = "planning_outcome_ambiguous"
    return {
        **refused,
        "roster": StageForm(State.FAILED, "planning_requires_review", True),
        "stage-raises": StageForm(State.FAILED, "planning_requires_review", True),
        "escaped": StageForm(State.FAILED, ambiguous, False),
        "timeout": StageForm(State.FAILED, ambiguous, False),
        "cancelled": StageForm(State.CANCELLED, "cancellation_acknowledged", False),
        "store": StageForm(State.FAILED, "background_outcome_ambiguous", False),
        "restart": StageForm(State.FAILED, "restart_after_ambiguous_work", False),
    }


STAGE_FORMS = stage_forms()


class RealStop:
    """The real gate, stage, durable runtime, dispatcher and store behind the real corrector."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, auditor: str = "edit") -> None:
        _corrector, stub, _service, _calls, ledger, built, bundle = end_to_end(root)
        self.built = built
        self.job = handoff(
            ledger=ledger,
            bundle=bundle,
            service_bundle_bytes=built.bundle_bytes,
            reference_blobs=dict(built.blobs),
        )
        scripted = ScriptedAuditor(mode=auditor)
        config = settings()
        self.runtime: Any = composed_runtime(
            root, auditor=scripted, change_kind_ceiling=config.permissions.change_kind_ceiling
        )
        self.runtime._candidates._settings = replace(
            self.runtime._candidates._settings, review_mode=CandidateReviewMode.AUTOMATIC
        )
        self.gate: Any = stub.coordinator
        self.gate._auditor = scripted
        self.runtime._requirements.coordinator = self.gate
        self.dispatcher = DurableCorrectionDispatcher(
            runtime=self.runtime,
            planning_factory=partial(invocation_for, root),
            max_concurrent_jobs=2,
            queue=queue_settings(),
            shutdown_timeout_seconds=5.0,
        )
        self.corrector = InProcessGenerationCorrector(
            dispatcher=self.dispatcher,
            store=self.runtime.store,
            settings=config,
            output_root="runs/generation",
            poll_seconds=0.01,
        )
        # What the real stage returned, and when it had returned.
        self.results: list[Any] = []
        self.ran = threading.Event()
        self.after: Callable[[Callable[[], bool]], None] = lambda _cancelled: None
        real_run = AutoReferenceStage.run

        def spied(stage: AutoReferenceStage, **kwargs: Any) -> Any:
            result = real_run(stage, **kwargs)
            self.results.append(result)
            self.ran.set()
            self.after(kwargs["cancelled"])
            return result

        monkeypatch.setattr(AutoReferenceStage, "run", spied)

    async def correct(self) -> CorrectionOutcome:
        return await asyncio.wait_for(self.corrector.correct(self.job), timeout=30)

    def kinds(self) -> set[CorrectionArtifactKind]:
        return {item.kind for item in self.runtime.store.artifacts_for_job(JOB_ID)}

    def reasons(self) -> list[Any]:
        store = self.runtime.store
        return [
            json.loads(store.read_artifact(item.artifact_id))["reason_codes"]
            for item in store.artifacts_for_job(JOB_ID)
            if item.kind is Kind.PLANNING_EVIDENCE
        ]

    async def close(self) -> None:
        await self.corrector.aclose()
        await self.dispatcher.close()


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 15.0
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)


def arrange(form: str, stop: RealStop, monkeypatch: pytest.MonkeyPatch) -> None:
    """Break the job after its real reference stage returned (labelled fault injection)."""

    if form.startswith("refused-"):
        code = form.removeprefix("refused-")

        def refuse(_bundle: Any) -> None:
            raise BundleRefusalError(code, "test-owned refusal")

        monkeypatch.setattr(correction_gate, "_validate_bundle_integrity", refuse)
    elif form == "roster":
        real = RequirementAuditCoordinator._run

        async def placed(gate: Any, invocation: Any, trace: Any, **rest: Any) -> Any:
            # A placement stop of a job with a frozen roster: the gate then rebuilds the outcome
            # as ``edit_reference_plan_mismatch`` and drops the stage's evidence.
            outcome = await real(gate, invocation, trace, **rest)
            object.__setattr__(invocation.prior, "edit_reference_plan", object())
            return outcome.model_copy(update={"placement_proposal": object()})

        monkeypatch.setattr(RequirementAuditCoordinator, "_run", placed)
    elif form == "stage-raises":

        def broken(_cancelled: Callable[[], bool]) -> None:
            raise ValueError("test-owned stage failure")

        stop.after = broken
    elif form == "escaped":

        def escape(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("test-owned gate failure")

        monkeypatch.setattr(RequirementAuditCoordinator, "_review_outcome", escape)
    elif form == "store":
        add = stop.runtime.store.add_artifact

        def failing(job_id: str, kind: CorrectionArtifactKind, *rest: Any, **named: Any) -> Any:
            if kind is Kind.AUTO_REFERENCE_BUNDLE:
                raise CorrectionJobStoreError("test-owned store failure")
            return add(job_id, kind, *rest, **named)

        monkeypatch.setattr(stop.runtime.store, "add_artifact", failing)
    elif form == "restart":

        def restarted(cancelled: Callable[[], bool]) -> None:
            stop.runtime.store.recover_interrupted(
                automatic_settler=stop.runtime.settle_recovered_automatic
            )
            wait_until(cancelled)

        stop.after = restarted
    else:
        stop.after = wait_until
        if form == "timeout":
            stop.runtime._settings = replace(
                stop.runtime._settings,
                planning_timeout_seconds=2.0,
                reference_timeout_seconds=1.0,
                shutdown_timeout_seconds=1.0,
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("form", sorted(STAGE_FORMS))
async def test_a_job_whose_real_reference_stage_ran_is_never_not_reached(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """F1 (evidence dropped after the stage) and F2 (no evidence at all), with their siblings."""

    expected = STAGE_FORMS[form]
    stop = RealStop(project_tmp, monkeypatch)
    arrange(form, stop, monkeypatch)
    try:
        running = asyncio.ensure_future(stop.correct())
        if form == "cancelled":
            assert await asyncio.to_thread(stop.ran.wait, 15.0)
            await stop.corrector.release(GEN_JOB)
        outcome = await running
        assert len(stop.results) == 1, (outcome.reason_code, stop.reasons())
        result = stop.results[0]
        assert result.evidence.bundle_sha256 == stop.built.bundle.bundle_sha256
        assert (outcome.state, outcome.reason_code) == (expected.state.value, expected.reason)
        kinds = stop.kinds()
        assert Kind.AUTO_REFERENCE_BUNDLE not in kinds
        assert (Kind.PLANNING_EVIDENCE in kinds) is expected.evidence
        assert outcome.bundle_not_reached is False
        assert_mismatch(outcome, stop.job)
    finally:
        await stop.close()


@pytest.mark.asyncio
async def test_f1_a_bundle_the_real_validator_refuses_after_the_stage_is_a_mismatch(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No patched check: the real audit receipt check refuses a receipt of another plan."""

    gate, service, invocation, _negative, _ledger = _gate(project_tmp)
    audit, run, ran = service.audit, AutoReferenceStage.run, []

    def tampered(bound: Any) -> Any:
        execution = audit(bound)
        receipt = execution.qwen_live_receipt.model_copy(update={"plan_sha256": "0" * 64})
        return replace(execution, qwen_live_receipt=receipt)

    def spied(stage: AutoReferenceStage, **kwargs: Any) -> Any:
        ran.append(run(stage, **kwargs))
        return ran[-1]

    monkeypatch.setattr(service, "audit", tampered)
    monkeypatch.setattr(AutoReferenceStage, "run", spied)
    stop = await gate.run(invocation)
    assert len(ran) == 1 and stop.auto_references is None
    assert stop.reason_codes == ("review_bundle_invalid", "review_bundle_invalid:audit_receipt")
    outcome = await ended(State.FAILED, (Kind.PLANNING_EVIDENCE, stop.model_dump_json().encode()))
    assert outcome.bundle_not_reached is False
    assert_mismatch(outcome)


@pytest.mark.asyncio
async def test_a_real_audit_failure_before_the_stage_is_not_reached(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control of the cases above: same path, but the stage never starts."""

    stop = RealStop(project_tmp, monkeypatch, auditor="fail")
    try:
        outcome = await stop.correct()
        assert stop.results == [] and outcome.bundle_not_reached is True
        record = RECORD(stop.job, outcome)
        assert (record["status"], record["state"]) == ("not_corrected", "failed")
        assert record["bundle_not_reached"] is True and record["passed"] is False
    finally:
        await stop.close()


def evidence(*reasons: Any, stage: Any = None, **extra: Any) -> bytes:
    """One stored planning record holding only the fields the reader decides on."""

    stop = {} if stage is None else {"first_stop": {"stage": stage}}
    return json.dumps({"reason_codes": list(reasons), **stop, **extra}).encode()


def marked(
    *records: bytes,
    state: CorrectionJobState = State.FAILED,
    kinds: tuple[CorrectionArtifactKind, ...] = (),
) -> bool:
    store: Any = FakeStore()
    for kind in kinds:
        store.add(JOB_ID, kind, b"{}")
    for item in records:
        store.add(JOB_ID, Kind.PLANNING_EVIDENCE, item)
    row: Any = Job(state, job_id=JOB_ID)
    return generation_correction._ended_before_reference_stage(
        store, row, store.artifacts_for_job(JOB_ID)
    )


def test_each_reason_code_proves_the_early_stop_only_where_the_gate_gives_it_there() -> None:
    for code in sorted(early_codes()):
        assert marked(evidence(code)) and marked(evidence(code, "a_detail", stage="audit_stage"))
        assert not marked(evidence("unknown_code", code)), "only the lead reason counts"
    for code in sorted(other_codes() | {"unknown_code"}):
        for stage in (None, "audit_stage", "PLANNER_STAGE"):
            assert not marked(evidence(code, "observation_unresolved", stage=stage)), code
        # Before the audit call every reason is one the gate gave before the stage.
        assert marked(evidence(code, stage="planner_stage")), code
    for code in sorted(voiding_codes()):
        for stage in (None, "audit_stage", "planner_stage"):
            assert not marked(evidence(code, stage=stage)), code
            assert not marked(evidence("observation_unresolved", code, stage=stage)), code


def stored_records() -> st.SearchStrategy[bytes]:
    """Planning records: proofs, proofs with one fact that breaks them, and junk."""

    early = st.sampled_from(sorted(early_codes()))
    late = st.one_of(st.sampled_from(sorted(other_codes())), st.text(max_size=8))
    voiding = st.sampled_from(sorted(voiding_codes()))
    details = st.lists(late, max_size=2)
    stage = st.sampled_from([None, "audit_stage", "PLANNER_STAGE"])
    any_stage = st.sampled_from([None, "audit_stage", "planner_stage"])
    reference = st.sampled_from([{}, {"cap_reasons": []}, "damaged", False])
    return st.one_of(
        st.builds(lambda a, b, s: evidence(a, *b, stage=s), early, details, stage),
        st.builds(lambda a, b: evidence(a, *b, stage="planner_stage"), late, details),
        st.builds(lambda a, b, s: evidence(a, *b, stage=s), late, details, stage),
        st.builds(lambda a, b, s: evidence(a, b, stage=s), early, voiding, any_stage),
        st.builds(lambda a, b, s: evidence(a, *b, stage=s), voiding, details, any_stage),
        st.builds(lambda a, r, s: evidence(a, stage=s, auto_references=r), early, reference, stage),
        st.builds(lambda a, r: evidence(a, r), early, st.sampled_from([1, None, {}, []])),
        st.sampled_from([b"{not json", b"[]", b"{}", b"null", b'{"reason_codes": "x"}']),
    )


def proves_early_stop(stored: bytes) -> bool:
    """The invariant, stated apart from the code under test."""

    try:
        record = json.loads(stored)
    except ValueError:
        return False
    if not isinstance(record, dict) or record.get("auto_references") is not None:
        return False
    reasons = record.get("reason_codes")
    if not isinstance(reasons, list) or not reasons:
        return False
    if any(not isinstance(item, str) or item in voiding_codes() for item in reasons):
        return False
    return record.get("first_stop") == {"stage": "planner_stage"} or reasons[0] in early_codes()


@given(
    state=st.one_of(st.sampled_from(STOPPED), st.sampled_from(list(State))),
    kinds=st.one_of(
        st.just([]),
        st.lists(st.sampled_from(sorted(EARLY_KINDS - {Kind.PLANNING_EVIDENCE})), max_size=3),
        st.lists(st.sampled_from([k for k in Kind if k is not Kind.PLANNING_EVIDENCE]), max_size=3),
    ),
    records=st.one_of(
        stored_records().map(lambda item: [item]), st.lists(stored_records(), max_size=3)
    ),
)
@example(state=State.FAILED, kinds=[], records=[])
@example(state=State.FAILED, kinds=[], records=[evidence("observation_unresolved")])
@example(
    state=State.FAILED,
    kinds=[],
    records=[evidence("review_bundle_invalid", "review_bundle_invalid:audit_receipt")],
)
def test_property_the_store_reader_marks_only_an_evidenced_early_stop(
    state: CorrectionJobState, kinds: list[CorrectionArtifactKind], records: list[bytes]
) -> None:
    assert marked(*records, state=state, kinds=tuple(kinds)) is (
        state in STOPPED
        and set(kinds) <= EARLY_KINDS
        and bool(records)
        and all(proves_early_stop(item) for item in records)
    )


@pytest.mark.asyncio
async def test_a_job_that_ended_before_it_stored_its_source_stays_a_mismatch() -> None:
    outcome = await ended(State.FAILED, (Kind.PLANNING_EVIDENCE, planning_evidence()), source=None)
    assert outcome.bundle_not_reached is True
    assert outcome.source_sha256 == ""
    assert_mismatch(outcome)


@pytest.mark.asyncio
async def test_a_stored_bundle_is_compared_and_never_not_reached() -> None:
    same = await ended(State.FAILED, (Kind.AUTO_REFERENCE_BUNDLE, BUILT.bundle_bytes))
    assert same.bundle_not_reached is False
    record = RECORD(frozen_handoff(), same)
    assert record["status"] == "not_corrected" and "bundle_not_reached" not in record

    other = build_bundle(
        [(LEDGER.requirements[0].id, "cat", [Ref("cat-2", raw=0.8)])],
        job_id=GEN_JOB,
        ledger_sha256=LEDGER.sha256,
    )
    # Two stored bundles: the last one is compared, as before.
    assert_mismatch(
        await ended(
            State.FAILED,
            (Kind.AUTO_REFERENCE_BUNDLE, BUILT.bundle_bytes),
            (Kind.AUTO_REFERENCE_BUNDLE, other.bundle_bytes),
        )
    )
    # An unreadable stored bundle raises; the pipeline records the correction as failed.
    with pytest.raises(AutoReferenceClientError):
        await ended(State.FAILED, (Kind.AUTO_REFERENCE_BUNDLE, b"{not json"))


# --- what the record function accepts ----------------------------------------------------------


def breaks() -> dict[str, dict[str, Any]]:
    """Each change alone must keep the mismatch, although the marker is true."""

    media = CorrectionMediaInputs(JOB_ID, SOURCE_SHA, frozenset({"e" * 64}), (), (), frozenset())
    return {
        "marker_false": {"bundle_not_reached": False},
        "marker_not_boolean": {"bundle_not_reached": 1},
        "one_side_id": {"bundle_id": BUNDLE.service_bundle_id},
        "one_side_digest": {"bundle_sha256": BUNDLE.service_bundle_sha256},
        "other_bundle": {"bundle_id": "autobundle-other", "bundle_sha256": "0" * 64},
        "bundle_id_case": {
            "bundle_id": BUNDLE.service_bundle_id.upper(),
            "bundle_sha256": BUNDLE.service_bundle_sha256,
        },
        "bundle_id_space": {
            "bundle_id": BUNDLE.service_bundle_id + " ",
            "bundle_sha256": BUNDLE.service_bundle_sha256,
        },
        "empty_bundle": {"bundle_id": "", "bundle_sha256": ""},
        "source": {"source_sha256": "0" * 64},
        "source_empty": {"source_sha256": ""},
        "source_case": {"source_sha256": SOURCE_SHA.upper()},
        "source_space": {"source_sha256": SOURCE_SHA + " "},
        "ledger": {"ledger_sha256": "0" * 64},
        "ledger_case": {"ledger_sha256": LEDGER.sha256.upper()},
        "running": {"state": "planning"},
        "completed": {"state": "completed"},
        "completed_unverified": {"state": "completed_unverified"},
        "state_case": {"state": "FAILED"},
        "passed": {"passed": True},
        "result": {"result_sha256": "e" * 64},
        "partial": {"partial_result": {"passed": False}},
        "delivered": {"delivered_sha256": "e" * 64},
        "delivered_label": {"delivered_label": {"label": "unverified"}},
        "media": {"media_inputs": media},
        "payload": {"reference_payload": {"dispatches": 0}},
        "text_scope": {"text_scope": SimpleNamespace()},
        "cap_unreadable": {"cap_reasons": ("cap_record_unreadable",)},
        "candidate_codes": {"candidate_reason_codes": ("editor_failed",)},
        "licence": {"licence": ({"rights_version_id": "v"},)},
        "licence_unreadable": {"licence_unreadable": True},
        "frozen_reuse": {"frozen_reused_under_unproven_negation": True},
        "frozen_reuse_capped": {
            "frozen_reused_under_unproven_negation": True,
            "cap_reasons": (CAP_REASON_NEGATION_SCOPE,),
        },
    }


BREAKS = breaks()


@pytest.mark.parametrize("case", sorted(BREAKS))
def test_a_marker_beside_any_other_fact_keeps_the_mismatch(case: str) -> None:
    assert RECORD(frozen_handoff(), stopped())["status"] == "not_corrected"
    assert_mismatch(stopped(**BREAKS[case]))


def test_an_outcome_without_the_field_is_a_mismatch() -> None:
    known = {
        item.name: getattr(stopped(), item.name)
        for item in fields(CorrectionOutcome)
        if item.name != "bundle_not_reached"
    }
    assert_mismatch(CorrectionOutcome(**known))


@given(
    names=st.lists(st.sampled_from(sorted(BREAKS)), unique=True, max_size=4),
    state=st.sampled_from([item.value for item in STOPPED]),
    reason=st.one_of(st.none(), st.text(min_size=1, max_size=12)),
)
def test_property_only_the_proven_early_stop_leaves_the_mismatch_and_it_never_passes(
    names: list[str], state: str, reason: str | None
) -> None:
    changes: dict[str, Any] = {"state": state, "reason_code": reason}
    for name in names:
        changes.update(BREAKS[name])
    record = RECORD(frozen_handoff(), stopped(**changes))
    echoed = (
        changes.get("source_sha256", SOURCE_SHA),
        changes.get("ledger_sha256", LEDGER.sha256),
        changes.get("bundle_id"),
        changes.get("bundle_sha256"),
    )
    job = frozen_handoff()
    bound = echoed == (job.candidate_sha256, job.ledger.sha256, *job.frozen_service_ids)
    if not names:
        assert (record["status"], record["state"]) == ("not_corrected", state)
        assert record["reason"] == (reason or state) and record["passed"] is False
        assert record["bundle_not_reached"] is True
    elif not bound:
        assert record["status"] == "binding_mismatch"
        assert set(record) == {"status", "reason", "correction_job_id"}
    assert "bundle_not_reached" not in record or not names


def test_the_fixture_source_digest_is_the_handoff_digest() -> None:
    assert hashlib.sha256(SOURCE_PNG).hexdigest() == frozen_handoff().candidate_sha256
