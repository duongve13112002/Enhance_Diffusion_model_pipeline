"""R-260 / R-070: the planner's question through the gate, the runtime and the job receipt.

Real durable store, coordinator, runtime, dispatcher and HTTP app drive every case. The only
doubles are labelled: the scripted VLM planner that returns a chosen ``clarification`` (the
model's reply is the one thing a test must choose), the scripted auditor and the reviewed
route recorder of ``test_best_effort_flow``. Fail-closed invariants: automatic mode never
waits for a person; the question is shown only for a ``none`` job failed as
``request_ambiguous`` and for a ``usable`` job delivered unverified; a question never turns a
result into a pass; an ignored question (switch off, too long, untrusted ledger) changes
nothing.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from test_automatic_mode import disposition, visited_states
from test_best_effort_flow import (
    SOURCE,
    assert_no_image,
    effort_runtime,
    run_dispatched,
)
from test_candidate_coordinator import (
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
    technical_failure,
)
from test_correction_gate import ScriptedAuditor, UnusedQwenProvider, _gate_invocation
from test_correction_gate_prior import generation_ledger, with_prior
from test_correction_jobs_api import api_limits, authorize, multipart, wait_for_state
from test_correction_runtime import gate_invocation
from test_out_of_region_labels import dropped

from image_correction.automatic_review import (
    AUTOMATIC_GATES,
    GateOutcome,
    read_clarification,
    settle_automatic_exit,
    write_clarification,
)
from image_correction.candidate_coordinator import CandidateCoordinator, CandidateReviewMode
from image_correction.correction_gate import PreEditorStatus, RequirementAuditCoordinator
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_jobs_api import (
    CorrectionClarificationDocument,
    CorrectionJobReceipt,
    _clarification_document,
    create_correction_jobs_app,
)
from image_correction.deliverable_label import (
    LABEL_NOT_EDITED,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    REASON_INTERPRETATION_UNCONFIRMED,
    REASON_REQUEST_AMBIGUOUS,
)
from image_correction.requirement_ledger import (
    CLARIFICATION_CLEAR,
    CoverageVerdict,
    ExtractionMethod,
    PlannerClarification,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    question_text_is_safe,
)
from image_correction.requirement_planner import (
    PlannerServiceDecision,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)
from tests.config_factories import make_requirement_planner_service
from tests.support.model_ledger_fixtures import annotated_model_ledger

State = CorrectionJobState
QUESTION = "Where should it go?"
NICER = "Lighting, colour or style?"
NONE = PlannerClarification(interpretation="none", question=QUESTION)
USABLE = PlannerClarification(interpretation="usable", question=NICER)
HUMAN_STATES = {
    "needs_review",
    "awaiting_plan_review",
    "awaiting_route_authorization",
    "awaiting_candidate_review",
}


class ClarifyingPlanner(RequirementPlannerService):
    """Labelled double: the VLM planner's reply is a structured ledger plus a chosen question."""

    clarification: ClassVar[PlannerClarification | None] = None
    untrusted: ClassVar[bool] = False

    async def plan(self, invocation: RequirementPlanningInvocation) -> RequirementPlanningResult:
        ledger = annotated_model_ledger(invocation.original_prompt)
        update: dict[str, Any] = {"clarification": type(self).clarification}
        if type(self).untrusted:
            update["coverage_verdict"] = CoverageVerdict.NEEDS_REVIEW
        return RequirementPlanningResult(
            ledger=ledger.model_copy(update=update),
            decision=PlannerServiceDecision.COMPLETE,
            fallback_used=False,
        )


def gate(
    clarification: PlannerClarification | None,
    *,
    limit: int | None = 200,
    auditor: ScriptedAuditor | None = None,
    untrusted: bool = False,
) -> tuple[RequirementAuditCoordinator, ScriptedAuditor]:
    active = auditor or ScriptedAuditor(mode="edit")
    planner_class = type(
        "ScriptedClarifyingPlanner",
        (ClarifyingPlanner,),
        {"clarification": clarification, "untrusted": untrusted},
    )
    planner = make_requirement_planner_service(
        planner_class,
        qwen=UnusedQwenProvider(),
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    return (
        RequirementAuditCoordinator(
            planner=planner, auditor=active, clarification_max_characters=limit
        ),
        active,
    )


@pytest.mark.asyncio
async def test_none_ends_planning_before_the_audit_call_and_carries_the_question(
    tmp_path: Path,
) -> None:
    coordinator, auditor = gate(NONE)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert outcome.reason_codes == (REASON_REQUEST_AMBIGUOUS,)
    assert outcome.clarification == NONE
    assert auditor.calls == 0 and outcome.review_bundle is None


@pytest.mark.asyncio
async def test_usable_keeps_planning_and_carries_the_question(tmp_path: Path) -> None:
    coordinator, auditor = gate(USABLE)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.clarification == USABLE
    assert REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
    assert auditor.calls == 1 and outcome.review_bundle is not None


@pytest.mark.asyncio
async def test_a_clear_prompt_has_no_question(tmp_path: Path) -> None:
    coordinator, auditor = gate(None)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.clarification is None and auditor.calls == 1


@pytest.mark.asyncio
async def test_none_over_a_generation_ledger_reaches_the_audit_call(tmp_path: Path) -> None:
    # The generation job already carried out this ledger's reading (five bound rows), so the
    # planner's ``none`` is not a usable verdict on it (canary gen-cnt-02-r23).
    ledger = generation_ledger().model_copy(update={"clarification": NONE})
    assert ledger.requirements
    coordinator, auditor = gate(NONE, auditor=ScriptedAuditor(mode="no_op"))
    outcome = await coordinator.run(with_prior(_gate_invocation(tmp_path), ledger=ledger))
    assert REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
    assert outcome.status is PreEditorStatus.NO_OP and outcome.clarification is None
    assert outcome.ledger_sha256 == ledger.sha256 and auditor.calls == 1


@pytest.mark.asyncio
async def test_a_usable_question_over_a_generation_ledger_is_still_carried(tmp_path: Path) -> None:
    ledger = generation_ledger().model_copy(update={"clarification": USABLE})
    coordinator, auditor = gate(USABLE, auditor=ScriptedAuditor(mode="no_op"))
    outcome = await coordinator.run(with_prior(_gate_invocation(tmp_path), ledger=ledger))
    assert outcome.clarification == USABLE and auditor.calls == 1


@pytest.mark.asyncio
async def test_the_same_none_on_a_fresh_edit_ledger_still_ends_as_request_ambiguous(
    tmp_path: Path,
) -> None:
    # Limit (no structural signal tells an unclear edit from a spurious ``none``): the edit path
    # keeps R-260; only a ledger whose reading was already carried out ignores it.
    coordinator, auditor = gate(NONE)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.reason_codes == (REASON_REQUEST_AMBIGUOUS,) and auditor.calls == 0


# The shapes of gen-cnt-01..04 of configs/evaluation/r3-vast-generation-count-n-plan.json as
# tagged prompts (the ledger fixture takes explicit kinds; the case wording is not interpreted).
COUNT_SHAPES = {
    "gen-cnt-01": "entity:cones, count:four orange traffic cones",
    "gen-cnt-02": "entity:eggs, entity:basket, count:five eggs, negative:more or fewer",
    "gen-cnt-03": "entity:children, entity:dog, count:three children, count:one dog, "
    "negative:anybody else",
    "gen-cnt-04": "entity:cups, entity:cake, count:two cups, count:one slice",
}


@pytest.mark.parametrize("case", sorted(COUNT_SHAPES))
def test_a_none_is_ignored_for_every_count_case_ledger_that_was_carried_out(case: str) -> None:
    coordinator, _ = gate(NONE)
    ledger = generation_ledger(COUNT_SHAPES[case]).model_copy(update={"clarification": NONE})
    assert ledger.requirements
    assert coordinator._honoured_clarification(ledger, carried_out=True) is None
    assert coordinator._honoured_clarification(ledger, carried_out=False) == NONE
    usable = ledger.model_copy(update={"clarification": USABLE})
    assert coordinator._honoured_clarification(usable, carried_out=True) == USABLE


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", [NONE, USABLE], ids=["none", "usable"])
async def test_a_switched_off_gate_ignores_the_question(tmp_path: Path, asked: Any) -> None:
    coordinator, auditor = gate(asked, limit=None)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.clarification is None
    assert REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
    assert auditor.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", [NONE, USABLE], ids=["none", "usable"])
async def test_a_question_over_the_limit_is_ignored_and_one_at_the_limit_is_kept(
    tmp_path: Path, asked: Any
) -> None:
    size = len(asked.question)
    ignored, auditor = gate(asked, limit=size - 1)
    outcome = await ignored.run(_gate_invocation(tmp_path))
    assert outcome.clarification is None and REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
    assert auditor.calls == 1
    kept, _ = gate(asked, limit=size)
    assert (await kept.run(_gate_invocation(tmp_path))).clarification == asked


@pytest.mark.asyncio
@pytest.mark.parametrize("asked", [NONE, USABLE], ids=["none", "usable"])
async def test_an_untrusted_ledger_never_ends_a_job_on_a_model_question(
    tmp_path: Path, asked: Any
) -> None:
    coordinator, auditor = gate(asked, untrusted=True)
    outcome = await coordinator.run(_gate_invocation(tmp_path))
    assert outcome.clarification is None
    assert REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
    assert outcome.reason_codes == ("planner_incomplete",) and auditor.calls == 0


def test_the_gate_refuses_an_invalid_limit() -> None:
    for bad in (0, -1, True, 1.5, "200"):
        with pytest.raises(ValueError, match="clarification limit"):
            RequirementAuditCoordinator(
                planner=gate(None)[0]._planner,
                auditor=ScriptedAuditor(),
                clarification_max_characters=bad,  # type: ignore[arg-type]
            )


def test_no_new_gate_and_no_waiting_state_was_added() -> None:
    """R-070: the question reuses G04 (terminal) and G22 (delivered unverified)."""

    # G40 is decision 1048's planning dispatch, not a clarification gate.
    assert sorted(AUTOMATIC_GATES) == [f"G{number:02d}" for number in range(1, 41)]
    assert AUTOMATIC_GATES["G04"].outcome is GateOutcome.TERMINAL
    assert AUTOMATIC_GATES["G22"].outcome is GateOutcome.UNVERIFIED_ELSE_TERMINAL
    assert not [state for state in CorrectionJobState if "clarif" in state.value]


def swap_gate(runtime: Any, coordinator: RequirementAuditCoordinator) -> None:
    runtime._requirements.coordinator = coordinator


@pytest.mark.asyncio
async def test_none_fails_the_job_with_the_question_as_the_result_and_no_person(
    project_tmp: Path,
) -> None:
    auditor = ScriptedAuditor(mode="edit")
    runtime, planned = effort_runtime(project_tmp, auditor=auditor)
    swap_gate(runtime, gate(NONE, auditor=auditor)[0])
    final = await run_dispatched(runtime, project_tmp, "ambiguous-none")
    assert (final.state, final.reason_code) == (State.FAILED, REASON_REQUEST_AMBIGUOUS)
    record = disposition(runtime.store, "ambiguous-none")
    assert (record["gate_id"], record["outcome"]) == ("G04", "terminal")
    assert record["reason_codes"] == [REASON_REQUEST_AMBIGUOUS]
    assert planned.calls == 0 and auditor.calls == 0
    assert_no_image(runtime.store, "ambiguous-none")
    assert not HUMAN_STATES & set(visited_states(runtime.store, "ambiguous-none"))
    stored = read_clarification(runtime.store, "ambiguous-none")
    assert stored is not None and stored["question"] == QUESTION
    shown = _clarification_document(runtime.store, final)
    assert shown == CorrectionClarificationDocument(
        schema_version="1", interpretation="none", question=QUESTION
    )
    await runtime.close()


@pytest.mark.asyncio
async def test_usable_continues_on_the_best_reading_and_delivers_it_unverified_with_the_question(
    project_tmp: Path,
) -> None:
    auditor = ScriptedAuditor(mode="fail")
    runtime, planned = effort_runtime(project_tmp, auditor=auditor, mask_free=False)
    swap_gate(runtime, gate(USABLE, auditor=auditor)[0])
    final = await run_dispatched(runtime, project_tmp, "ambiguous-usable")
    assert final.state is State.COMPLETED_UNVERIFIED
    record, data = runtime.store.read_deliverable("ambiguous-usable")
    assert record.label.label == LABEL_NOT_EDITED and data == SOURCE
    assert planned.calls == 0
    assert not HUMAN_STATES & set(visited_states(runtime.store, "ambiguous-usable"))
    assert _clarification_document(runtime.store, final) == CorrectionClarificationDocument(
        schema_version="1", interpretation="usable", question=NICER
    )
    await runtime.close()


@pytest.mark.asyncio
async def test_a_switched_off_gate_changes_nothing_for_the_job(project_tmp: Path) -> None:
    auditor = ScriptedAuditor(mode="fail")
    runtime, planned = effort_runtime(project_tmp, auditor=auditor, mask_free=False)
    swap_gate(runtime, gate(NONE, limit=None, auditor=auditor)[0])
    final = await run_dispatched(runtime, project_tmp, "ambiguous-off")
    assert final.state is State.COMPLETED_UNVERIFIED and planned.calls == 0
    assert read_clarification(runtime.store, "ambiguous-off") is None
    assert _clarification_document(runtime.store, final) is None
    record, data = runtime.store.read_deliverable("ambiguous-off")
    assert record.label.label == LABEL_NOT_EDITED and data == SOURCE
    await runtime.close()


@pytest.mark.asyncio
async def test_a_clear_prompt_never_writes_a_question(project_tmp: Path) -> None:
    auditor = ScriptedAuditor(mode="fail")
    runtime, _planned = effort_runtime(project_tmp, auditor=auditor)
    swap_gate(runtime, gate(None, auditor=auditor)[0])
    final = await run_dispatched(runtime, project_tmp, "clear-prompt")
    assert read_clarification(runtime.store, "clear-prompt") is None
    assert _clarification_document(runtime.store, final) is None
    await runtime.close()


async def status_over_http(
    runtime: Any, project_tmp: Path, job_id: str, states: set[str]
) -> dict[str, Any]:
    app = create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=lambda submission, source_bytes: gate_invocation(
            project_tmp, submission.planning_request, source_bytes
        ),
        review_resolver=lambda _authorization_id, _actor_id: None,
        review_importer=lambda *_args: ("authorization-1", True),
        authorize_request=authorize,
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        accepted = await client.post(
            "/v1/correction/jobs", files=multipart(SOURCE, job_id), headers={"x-actor": "actor-1"}
        )
        assert accepted.status_code == 202
        return await wait_for_state(client, job_id, states)


@pytest.mark.asyncio
async def test_the_receipt_carries_the_question_of_a_failed_ambiguous_job(
    project_tmp: Path,
) -> None:
    auditor = ScriptedAuditor(mode="edit")
    runtime, _planned = effort_runtime(project_tmp, auditor=auditor)
    swap_gate(runtime, gate(NONE, auditor=auditor)[0])
    receipt = await status_over_http(runtime, project_tmp, "http-none", {"failed"})
    assert receipt["reason_code"] == REASON_REQUEST_AMBIGUOUS
    assert receipt["clarification"] == {
        "schema_version": "1",
        "interpretation": "none",
        "question": QUESTION,
    }
    assert "deliverable" not in receipt
    await runtime.close()


@pytest.mark.asyncio
async def test_the_receipt_carries_the_question_next_to_the_source_only_image(
    project_tmp: Path,
) -> None:
    auditor = ScriptedAuditor(mode="fail")
    runtime, _planned = effort_runtime(project_tmp, auditor=auditor, mask_free=False)
    swap_gate(runtime, gate(USABLE, auditor=auditor)[0])
    receipt = await status_over_http(runtime, project_tmp, "http-usable", {"completed_unverified"})
    assert receipt["clarification"] == {
        "schema_version": "1",
        "interpretation": "usable",
        "question": NICER,
    }
    assert receipt["deliverable"]["label"] == LABEL_NOT_EDITED
    await runtime.close()


@pytest.mark.asyncio
async def test_a_receipt_without_a_question_keeps_its_bytes(project_tmp: Path) -> None:
    auditor = ScriptedAuditor(mode="fail")
    runtime, _planned = effort_runtime(project_tmp, auditor=auditor, mask_free=False)
    swap_gate(runtime, gate(None, auditor=auditor)[0])
    receipt = await status_over_http(runtime, project_tmp, "http-clear", {"completed_unverified"})
    assert "clarification" not in receipt
    await runtime.close()


def test_the_receipt_model_omits_an_absent_question_and_refuses_a_malformed_one() -> None:
    base = {
        "job_id": "job-1",
        "state": "failed",
        "reason_code": None,
        "candidate_index": 0,
        "cancel_requested": False,
        "etag": "0" * 64,
        "version": 1,
    }
    assert "clarification" not in CorrectionJobReceipt(**base).model_dump(mode="json")
    for bad in (
        {"schema_version": "2", "interpretation": "none", "question": "q"},
        {"schema_version": "1", "interpretation": "maybe", "question": "q"},
        {"schema_version": "1", "interpretation": "none", "question": ""},
        {"schema_version": "1", "interpretation": "none", "question": "q", "extra": 1},
    ):
        with pytest.raises(ValueError):
            CorrectionJobReceipt(**base, clarification=bad)  # type: ignore[arg-type]


async def settle_through_coordinator(
    project_tmp: Path,
    job_id: str,
    stored: str | None,
    execute: Callable[[Any], Any] = lambda ctx: passed_result(ctx.job_id),
    *,
    mode: str | None = "automatic",
) -> tuple[Any, Any]:
    store = job_store(project_tmp)
    job = queue_candidate(store, job_id, "sdxl", candidate_review_mode=mode)
    if stored is not None:
        text = {"usable": NICER, "none": QUESTION}[stored]
        write_clarification(store, job_id, interpretation=stored, question=text)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", execute, lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, outcome


@pytest.mark.asyncio
async def test_a_usable_reading_is_delivered_unverified_never_passed(project_tmp: Path) -> None:
    store, outcome = await settle_through_coordinator(project_tmp, "g22-usable", "usable")
    assert (outcome.state, outcome.reason_code) == (
        State.COMPLETED_UNVERIFIED,
        REASON_INTERPRETATION_UNCONFIRMED,
    )
    record = disposition(store, "g22-usable")
    assert record["gate_id"] == "G22" and record["passed_automated_checks"] is False
    delivered = store.read_deliverable("g22-usable")
    assert delivered is not None
    assert delivered[0].label.label == LABEL_UNVERIFIED and not delivered[0].label.is_pass
    assert REASON_INTERPRETATION_UNCONFIRMED in delivered[0].label.reason_codes
    assert _clarification_document(store, outcome) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, "none"])
async def test_without_a_usable_question_a_clean_result_still_passes(
    project_tmp: Path, stored: str | None
) -> None:
    store, outcome = await settle_through_coordinator(project_tmp, f"g22-{stored}", stored)
    assert (outcome.state, outcome.reason_code) == (
        State.COMPLETED,
        "candidate_accepted_automatically",
    )
    delivered = store.read_deliverable(f"g22-{stored}")
    assert delivered is not None and delivered[0].label.label == LABEL_PASSED


@pytest.mark.asyncio
async def test_a_usable_question_does_not_hide_a_failure(project_tmp: Path) -> None:
    _store, outcome = await settle_through_coordinator(
        project_tmp, "g22-failure", "usable", lambda ctx: technical_failure(ctx.job_id)
    )
    assert outcome.reason_code != REASON_INTERPRETATION_UNCONFIRMED


@pytest.mark.asyncio
async def test_an_unfrozen_job_is_not_demoted_by_the_question(project_tmp: Path) -> None:
    """Only an automatic job has the exits; any other job keeps its own review path."""

    _store, outcome = await settle_through_coordinator(
        project_tmp, "g22-unfrozen", "usable", mode=None
    )
    assert outcome.reason_code != REASON_INTERPRETATION_UNCONFIRMED


@pytest.mark.asyncio
async def test_the_question_is_shown_only_in_the_two_cases(project_tmp: Path) -> None:
    """A stored question on any other job state or reason reads as absent on the receipt."""

    # A pass with a stored `none` question (cannot happen by construction; defence in depth).
    store, passed = await settle_through_coordinator(project_tmp, "only-passed", "none")
    assert passed.state is State.COMPLETED and _clarification_document(store, passed) is None

    # Unverified with a stored `none` question: the interpretation does not match the state.
    store, unverified = await settle_through_coordinator(
        project_tmp, "only-unverified-none", "none", dropped
    )
    assert unverified.state is State.COMPLETED_UNVERIFIED
    assert _clarification_document(store, unverified) is None

    # Failed for another reason with either stored question.
    for stored in ("usable", "none"):
        store = job_store(project_tmp)
        job = queue_candidate(
            store, f"only-failed-{stored}", "sdxl", candidate_review_mode="automatic"
        )
        write_clarification(
            store,
            job.job_id,
            interpretation=stored,
            question={"usable": NICER, "none": QUESTION}[stored],
        )
        failed = settle_automatic_exit(
            store, job.job_id, gate_id="G01", reason_code="planning_requires_review"
        )
        assert failed.state is State.FAILED
        assert _clarification_document(store, failed) is None

    # Failed as `request_ambiguous` but holding a `usable` record: mismatch, not shown.
    store = job_store(project_tmp)
    job = queue_candidate(store, "only-ambiguous-usable", "sdxl", candidate_review_mode="automatic")
    write_clarification(store, job.job_id, interpretation="usable", question=NICER)
    failed = settle_automatic_exit(
        store, job.job_id, gate_id="G04", reason_code=REASON_REQUEST_AMBIGUOUS
    )
    assert failed.reason_code == REASON_REQUEST_AMBIGUOUS
    assert _clarification_document(store, failed) is None

    # Failed as `request_ambiguous` with no stored record: nothing to show.
    store = job_store(project_tmp)
    job = queue_candidate(store, "only-ambiguous-bare", "sdxl", candidate_review_mode="automatic")
    failed = settle_automatic_exit(
        store, job.job_id, gate_id="G04", reason_code=REASON_REQUEST_AMBIGUOUS
    )
    assert _clarification_document(store, failed) is None
    assert not [
        item
        for item in store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.CLARIFICATION
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("case_key", ["obj01_r16", "obj02_r4"])
async def test_recorded_r16_and_obj02_r4_ledgers_block_with_none_and_proceed_with_clear(
    tmp_path: Path, case_key: str
) -> None:
    """Replay recorded lr779 edit-obj-01 r16 and edit-obj-02 r4 evidence under none/clear/usable."""
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    document = json.loads((fixtures / "clearstate_recorded_clarification.json").read_text("utf-8"))
    case = document[case_key]
    recorded_ledger = RequirementLedger.model_validate(case["ledger"])
    assert recorded_ledger.status.value == "complete"
    assert recorded_ledger.coverage_verdict is CoverageVerdict.TRUSTED
    assert recorded_ledger.clarification is not None
    assert recorded_ledger.clarification.interpretation == "none"

    # Use direct await inside async test with fresh coordinator helper.
    async def run_gate(ledger_obj: RequirementLedger, subdir: str) -> tuple[Any, ScriptedAuditor]:
        work_dir = tmp_path / subdir
        work_dir.mkdir(parents=True, exist_ok=True)

        class RecordedPlanner(RequirementPlannerService):
            async def plan(
                self, invocation: RequirementPlanningInvocation
            ) -> RequirementPlanningResult:
                return RequirementPlanningResult(
                    ledger=ledger_obj,
                    decision=PlannerServiceDecision.COMPLETE,
                    fallback_used=False,
                )

        auditor = ScriptedAuditor(mode="edit")
        planner = make_requirement_planner_service(
            RecordedPlanner,
            qwen=UnusedQwenProvider(),
            include_source_image=False,
            primary_repair_attempts=0,
            max_attempts=4,
        )
        coordinator = RequirementAuditCoordinator(
            planner=planner, auditor=auditor, clarification_max_characters=200
        )
        base_inv = _gate_invocation(work_dir)
        from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

        envelope = build_prompt_envelope(
            prompt_id=recorded_ledger.original_prompt_id,
            role=PromptRole.ORIGINAL,
            raw_content=case["prompt"],
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
        new_request = base_inv.request.model_copy(update={"original_prompt": case["prompt"]})
        inv = replace(
            base_inv,
            request=new_request,
            planning=base_inv.planning.model_copy(
                update={"original_prompt": envelope, "enhanced_prompt": None}
            ),
            audit=replace(base_inv.audit, request=new_request),
        )
        return await coordinator.run(inv), auditor

    if case_key == "obj02_r4":
        # obj02_r4 predates removefix (f8855f9a) and put "leaning against the wall" in
        # requirements instead of source_selectors; upgrade to a conforming v16 removal ledger
        # (keeping the exact recorded clarification) so the gate reaches clarification.
        raw_obj = copy.deepcopy(case["ledger"])
        target_req = raw_obj["requirements"][0]
        wall_req = raw_obj["requirements"][2]
        raw_obj["requirements"] = [
            target_req,
            wall_req,
            {
                "model_atomic": True,
                "id": "req_obj02_remove_carrier",
                "kind": "negative",
                "text": "Remove the bicycle",
                "mandatory": True,
                "source": {
                    **target_req["source"],
                    "locator": "sentence[1][0:18]",
                    "start": 0,
                    "end": 18,
                    "excerpt": "Remove the bicycle",
                    "excerpt_sha256": hashlib.sha256(b"Remove the bicycle").hexdigest(),
                },
                "depends_on": [target_req["id"]],
                "binding_evidence": "explicit_no_inference",
                "change_kind": "object_remove",
                "requested_edit": True,
                "negative_target": target_req["id"],
            },
        ]
        raw_obj["folded_fragments"][0]["model_carriers"] = ["req_obj02_remove_carrier"]
        recorded_ledger = RequirementLedger.model_validate(raw_obj)
    else:
        raw_obj = copy.deepcopy(case["ledger"])

    # 1. Recorded "none" still blocks as request_ambiguous before audit.
    none_outcome, none_auditor = await run_gate(recorded_ledger, f"{case_key}-none")
    assert none_outcome.status is PreEditorStatus.NEEDS_REVIEW
    assert none_outcome.reason_codes == (REASON_REQUEST_AMBIGUOUS,)
    assert none_auditor.calls == 0

    # 2. Explicit "clear" (both via model_validate and model_copy) proceeds past the gate.
    clear_dict = copy.deepcopy(raw_obj)
    clear_dict["clarification"]["interpretation"] = CLARIFICATION_CLEAR
    validated_clear = RequirementLedger.model_validate(clear_dict)
    assert validated_clear.clarification is None
    copied_clear = recorded_ledger.model_copy(
        update={
            "clarification": PlannerClarification(
                interpretation=CLARIFICATION_CLEAR,
                question=recorded_ledger.clarification.question,
            )
        }
    )
    for tag, clear_ledger in (("validated", validated_clear), ("copied", copied_clear)):
        outcome, auditor = await run_gate(clear_ledger, f"{case_key}-{tag}")
        assert REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
        assert outcome.clarification is None
        assert auditor.calls == 1

    # 3. Recorded reply with "usable" keeps its behaviour (proceeds with clarification attached).
    usable_ledger = recorded_ledger.model_copy(
        update={
            "clarification": PlannerClarification(
                interpretation="usable",
                question=recorded_ledger.clarification.question,
            )
        }
    )
    usable_outcome, usable_auditor = await run_gate(usable_ledger, f"{case_key}-usable")
    assert REASON_REQUEST_AMBIGUOUS not in usable_outcome.reason_codes
    assert usable_outcome.clarification == usable_ledger.clarification
    assert usable_auditor.calls == 1


def test_recorded_cnt02_and_vn03_replies_normalise_clear_clarification() -> None:
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope

    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    document = json.loads((fixtures / "clearstate_recorded_clarification.json").read_text("utf-8"))

    cnt02_reply = copy.deepcopy(document["cnt02_reply"])
    cnt02_reply["clarification"]["interpretation"] = CLARIFICATION_CLEAR
    cnt02_payload = RequirementPlannerPayload.model_validate(cnt02_reply)
    assert cnt02_payload.clarification is None

    vn03_prompt = "Put Landmark 81 in the background behind her."
    vn03_reply = copy.deepcopy(document["vn03_reply"])
    vn03_reply["stage"] = "requirement_planning"
    for row in vn03_reply["non_visual"]:
        row.pop("left_context_note", None)
        row.pop("right_context_note", None)
    vn03_reply["clarification"]["interpretation"] = CLARIFICATION_CLEAR
    vn03_payload = RequirementPlannerPayload.model_validate(vn03_reply)
    assert vn03_payload.clarification is None
    vn03_ledger = ledger_from_planner_payload(
        original=build_prompt_envelope(
            prompt_id="vn03-original",
            role=PromptRole.ORIGINAL,
            raw_content=vn03_prompt,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        ),
        enhanced=None,
        payload=vn03_payload,
        extraction_method=ExtractionMethod.CLAUDE,
        provider_id="claude",
        attempts=(),
        edit_instruction=True,
        order_verdicts=None,
    )
    assert vn03_ledger.clarification is None


@given(
    question=st.text(min_size=1, max_size=250).filter(question_text_is_safe),
    limit=st.one_of(st.none(), st.integers(min_value=1, max_value=4096)),
    carried_out=st.booleans(),
)
@hypothesis_settings(max_examples=40, deadline=None)
def test_property_clear_clarification_never_yields_request_ambiguous(
    tmp_path_factory: pytest.TempPathFactory,
    question: str,
    limit: int | None,
    carried_out: bool,
) -> None:
    """No ledger whose clarification is ``clear`` ever yields ``request_ambiguous``."""
    work_dir = tmp_path_factory.mktemp("clear-prop")
    base_inv = _gate_invocation(work_dir)
    clear_item = PlannerClarification(interpretation=CLARIFICATION_CLEAR, question=question)
    base_ledger = annotated_model_ledger(base_inv.planning.original_prompt)
    clear_ledger = base_ledger.model_copy(update={"clarification": clear_item})
    coordinator, auditor = gate(clear_item, limit=limit)
    assert coordinator._honoured_clarification(clear_ledger, carried_out=carried_out) is None
    outcome = asyncio.run(coordinator.run(base_inv))
    assert REASON_REQUEST_AMBIGUOUS not in outcome.reason_codes
    assert outcome.clarification is None
    assert auditor.calls == 1
