"""Decision 1050 path B: safety stops, shape binding, lifecycle and wiring (rig: ``path_b_rig``).

Companion of ``test_planning_dispatch_path_b_refusals``: the stops a provider's safety filter made,
the gate and dispatcher wiring, the pipeline input validator, and the races of a running attempt.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from path_b_rig import MASK, SOURCE, STOP, Rig, mask_png
from pydantic import ValidationError
from test_automatic_mode import disposition

from image_correction import planning_dispatch as pd
from image_correction.contracts import ImageSize
from image_correction.correction_api import _validate_reviewed_binding
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.correction_jobs_api import DurableCorrectionDispatcher
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineInput,
    FrozenRequirement,
)
from image_correction.deliverable_label import (
    LABEL_PASSED,
    REASON_COMPLETED_WITH_DEFECTS,
    UNPLANNED_DISPATCH_TOKENS,
    edit_label_for,
)
from image_correction.prompt_budget import PromptCounterSetupError
from image_correction.support_assembly import SupportStatus
from tests.config_factories import queue_settings
from tests.unit.test_planning_dispatch_path_a import OpenQuestionAuditor, _job, _run

State = CorrectionJobState
Kind = CorrectionArtifactKind


def _stopped(rig: Rig, job_id: str) -> list[str]:
    """The reasons of a job path B left at today's stop: nothing recorded, sent or delivered."""

    job = rig.store.get_job(job_id)
    assert job is not None and job.state is State.FAILED
    assert rig.editor.calls == []
    assert rig.artifacts(job_id, Kind.UNPLANNED_DISPATCH) == []
    assert rig.artifacts(job_id, Kind.DELIVERABLE) == []
    return disposition(rig.store, job_id)["reason_codes"]


# A provider's safety filter.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "codes",
    [
        ("audit_execution_failed", "audit_error:audit_safety_blocked"),
        ("planner_incomplete", "merged_vlm_unavailable:claude_safety_blocked"),
    ],
    ids=["audit", "merged-call"],
)
async def test_a_stop_a_safety_filter_made_is_dispatched_once_and_never_passes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, codes: tuple[str, ...]
) -> None:
    """Decision 1058: such a stop is a provider failure like any other."""

    rig = Rig(project_tmp, monkeypatch)
    rig.planning("blocked")
    final = await rig.run(rig.settle("blocked", *codes))
    assert final.state is State.COMPLETED_UNVERIFIED
    assert len(rig.editor.calls) == 1
    record = disposition(rig.store, "blocked")
    assert record["gate_id"] == "G40" and record["passed_automated_checks"] is False
    assert set(codes) <= set(record["reason_codes"])
    await rig.runtime.close()


# Admission: an input or a check path B cannot carry.


@pytest.mark.asyncio
async def test_an_enhanced_prompt_is_refused_and_never_dropped(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("enhanced", enhanced_prompt="A shirt in deep red.")
    rig.settle("enhanced")
    assert pd.REFUSED_REFERENCES_NEED_PLAN in _stopped(rig, "enhanced")
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_prompt_counter_that_cannot_start_proves_no_fit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise PromptCounterSetupError("tokenizer_missing")

    rig.executor._prompt_token_counter = SimpleNamespace(check_sent=broken)
    rig.planning("no-counter")
    rig.settle("no-counter")
    assert pd.REFUSED_PROMPT_UNFIT in _stopped(rig, "no-counter")
    await rig.runtime.close()


# The gate and the dispatcher.


@pytest.mark.asyncio
async def test_with_path_a_off_an_open_question_stop_without_edits_reaches_path_b(
    tmp_path: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(after_open_questions=False, unplanned_with_user_scope=True)
    # A plan may hold no region that no edit uses, so both are empty.
    empty = await _run(tmp_path, OpenQuestionAuditor(edits=[], regions=[]), job)
    assert empty.reason_codes == (pd.PLAN_OPEN_QUESTIONS_REASON,)
    assert empty.dispatch_refusal == pd.REFUSED_PLAN_WITHOUT_EDITS
    # The two keys stay independent: both on names the same stop, path A alone keeps its own code.
    both = _job(after_open_questions=True, unplanned_with_user_scope=True)
    shared = await _run(tmp_path, OpenQuestionAuditor(edits=[], regions=[]), both)
    assert shared.dispatch_refusal == pd.REFUSED_PLAN_WITHOUT_EDITS
    alone = await _run(tmp_path, OpenQuestionAuditor(edits=[], regions=[]), _job())
    assert alone.dispatch_refusal == pd.REFUSED_EDIT_SET_MISMATCH
    # A plan that has edits is path A's; with path A off the gate names nothing.
    with_edits = await _run(tmp_path, OpenQuestionAuditor(), job)
    assert with_edits.dispatch_refusal is None and with_edits.planning_dispatch is None

    rig = Rig(project_tmp, monkeypatch)
    rig.planning("open-questions")
    queued = rig.runtime._persist_planning_outcome(
        "open-questions",
        empty.model_copy(update={"request_id": "open-questions"}),
        generation_leg=False,
    )
    final = await rig.run(queued)
    assert final.state is State.COMPLETED_UNVERIFIED and len(rig.editor.calls) == 1
    rig.planning("other-questions")
    rig.runtime._persist_planning_outcome(
        "other-questions",
        with_edits.model_copy(update={"request_id": "other-questions"}),
        generation_leg=False,
    )
    job_after = rig.store.get_job("other-questions")
    assert job_after is not None and job_after.state is State.FAILED
    assert len(rig.editor.calls) == 1
    await rig.runtime.close()


def test_job_facts_refuse_a_path_b_key_that_is_not_a_boolean() -> None:
    with pytest.raises(TypeError):
        _job(unplanned_with_user_scope=1)


@pytest.mark.asyncio
async def test_the_dispatcher_runs_a_job_path_b_queued(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    submitted = rig.planning("dispatched")

    async def planned(*_args: Any) -> Any:
        # Labelled double of the gate: it stops the job the way a failed planner does.
        return rig.settle("dispatched"), None

    monkeypatch.setattr(rig.runtime, "execute_planning", planned)
    dispatcher = DurableCorrectionDispatcher(
        runtime=rig.runtime,
        planning_factory=lambda *_args: pytest.fail("the invocation is given"),
        max_concurrent_jobs=1,
        queue=queue_settings(),
        shutdown_timeout_seconds=5.0,
    )
    submission: Any = SimpleNamespace(job=submitted)
    invocation: Any = object()
    await dispatcher._plan_then_authorize(submission, invocation)
    final = rig.store.get_job("dispatched")
    assert final is not None and final.state is State.COMPLETED_UNVERIFIED
    assert len(rig.editor.calls) == 1
    await rig.runtime.close()


def test_the_reviewed_execution_api_refuses_work_without_a_reviewed_plan() -> None:
    binding: Any = SimpleNamespace(execution_id="run-1", work=SimpleNamespace(reviewed_plan=None))
    envelope: Any = SimpleNamespace(execution_id="run-1")
    with pytest.raises(ValueError, match="no reviewed plan"):
        _validate_reviewed_binding(envelope, binding, {})


# The pipeline input holds the dispatch and nothing else.


@pytest.mark.asyncio
async def test_a_plan_less_pipeline_input_refuses_every_other_shape(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    seen: list[CorrectionPipelineInput] = []
    real = CorrectionPipeline.run

    def capture(self: Any, work: CorrectionPipelineInput, *args: Any, **kwargs: Any) -> Any:
        seen.append(work)
        return real(self, work, *args, **kwargs)

    monkeypatch.setattr(CorrectionPipeline, "run", capture)
    rig.planning("shape")
    await rig.run(rig.settle("shape"))
    (work,) = seen
    fields = {name: getattr(work, name) for name in type(work).model_fields}

    def build(**changes: Any) -> CorrectionPipelineInput:
        return CorrectionPipelineInput(**{**fields, **changes})

    assert build().unplanned_dispatch == work.unplanned_dispatch
    assert work.user_mask_png == MASK
    other_mask = mask_png((0, 0, 60, 48))
    extra = FrozenRequirement(requirement_id="unsent", mandatory=True)
    optional = work.requirements[0].model_copy(update={"mandatory": False})
    for changes in (
        {"unplanned_dispatch": None},
        {"unplanned_dispatch": object()},
        {"reviewed_plan": object()},
        {"edit_request": None},
        {"diagnostic_support_mask_png": None},
        {"support_status": SupportStatus.NEEDS_REVIEW, "support_reason_code": "any_reason"},
        {"requested_preservation_mode": "pixel_exact"},
        # The scope is exactly the user's mask: never absent, never another, never wider.
        {"user_mask_png": None},
        {"user_mask_png": other_mask},
        {"user_mask_png": other_mask, "diagnostic_support_mask_png": other_mask},
        {"diagnostic_support_mask_png": other_mask},
        # Every obligation that is sent is frozen, and none that is not.
        {"requirements": (*work.requirements, extra)},
        {"requirements": (optional,)},
        {"preservation_goals": ()},
        # Evidence only a plan can produce.
        {"support_preview_sha256": "a" * 64},
        {"user_reference_ids": ("reference-1",)},
        {"dropped_edit_ids": ("edit-1",)},
        {"dropped_requirement_ids": ("requirement-1",)},
        {"automatic_placement": True},
    ):
        with pytest.raises(ValidationError):
            build(**changes)
    await rig.runtime.close()


# Races and the end of a running attempt.


@pytest.mark.asyncio
async def test_a_cancel_between_the_read_and_the_queue_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    real = rig.runtime._load_unplanned_inputs

    def cancel_first(job_id: str) -> Any:
        current = rig.store.get_job(job_id)
        assert current is not None
        rig.store.request_cancel(job_id, expected_etag=current.etag)
        return real(job_id)

    monkeypatch.setattr(rig.runtime, "_load_unplanned_inputs", cancel_first)
    rig.planning("raced")
    settled = rig.settle("raced")
    assert settled.state is State.CANCELLED
    assert rig.editor.calls == []
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("sent", [False, True], ids=["before-the-send", "after-the-send"])
async def test_a_restart_in_candidate_running_never_sends_again(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, sent: bool
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("crashed")
    queued = rig.settle("crashed")
    if sent:
        # Labelled double: the process dies right after the provider call, so nothing is settled.
        def crash(*_args: Any, **_kwargs: Any) -> Any:
            raise KeyboardInterrupt

        monkeypatch.setattr(rig.runtime._candidates, "_persist_candidate", crash)
        with pytest.raises(KeyboardInterrupt):
            await rig.runtime._candidates.run_until_pause("crashed", expected_etag=queued.etag)
    else:
        rig.store.transition("crashed", State.CANDIDATE_RUNNING, expected_etag=queued.etag)
    running = rig.store.get_job("crashed")
    assert running is not None and running.state is State.CANDIDATE_RUNNING
    calls = len(rig.editor.calls)
    assert calls == int(sent)

    rig.install((rig.route,))
    (recovered,) = rig.store.recover_interrupted(
        automatic_settler=rig.runtime.settle_recovered_automatic
    )
    assert recovered.state is State.FAILED
    assert recovered.reason_code == "restart_after_ambiguous_work"
    assert (
        rig.store.recover_interrupted(automatic_settler=rig.runtime.settle_recovered_automatic)
        == ()
    )
    assert len(rig.editor.calls) == calls
    assert rig.artifacts("crashed", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_deadline_that_expires_during_the_call_delivers_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(
        project_tmp,
        monkeypatch,
        settings={"support_timeout_seconds": 5.0, "candidate_timeout_seconds": 15.0},
    )
    deadlines: list[float] = []

    def execute(context: Any) -> Any:
        deadlines.append(context.deadline_monotonic)
        return rig.executor.execute(context)

    rig.install((replace(rig.route, execute=execute),))
    # The provider answers half a second after the attempt's own deadline (the send came before it).
    rig.editor.during = lambda: time.sleep(deadlines[0] + 0.5 - time.monotonic())
    rig.planning("late")
    final = await rig.run(rig.settle("late"))
    assert final.state in {State.TIMED_OUT, State.FAILED}
    assert "candidate_deadline_exceeded" in disposition(rig.store, "late")["reason_codes"]
    assert len(rig.editor.calls) == 1
    assert rig.artifacts("late", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_request_over_the_reference_budget_is_refused_before_the_send(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plan-less request has no reference; the shared budget check still guards the send."""

    rig = Rig(project_tmp, monkeypatch)
    real = type(rig.executor)._send
    results: list[Any] = []
    huge = SimpleNamespace(
        image=SimpleNamespace(
            descriptor=SimpleNamespace(size=ImageSize(width=65_536, height=65_536))
        )
    )

    def with_reference(self: Any, attempt: Any, request: Any, instruction: Any) -> Any:
        # Labelled probe: a request that gained a reference after its admission.
        changed = request.model_copy(update={"references": (huge,)})
        results.append(real(self, attempt, changed, instruction))
        return results[-1]

    monkeypatch.setattr(type(rig.executor), "_send", with_reference)
    rig.planning("budget")
    final = await rig.run(rig.settle("budget"))
    assert [item.reason_codes for item in results] == [("reference_pixel_budget_exceeded",)]
    assert final.state is State.FAILED and rig.editor.calls == []
    assert rig.artifacts("budget", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.parametrize("token", sorted(UNPLANNED_DISPATCH_TOKENS))
def test_a_path_b_token_is_never_a_pass_wherever_it_appears(token: str) -> None:
    for kwargs in ({"reason_code": token}, {"reason_code": None, "defect_reasons": (token,)}):
        label = edit_label_for("completed", **kwargs)  # type: ignore[arg-type]
        assert label.label != LABEL_PASSED and not label.is_pass
        assert token in label.reason_codes and REASON_COMPLETED_WITH_DEFECTS in label.reason_codes


def test_the_rig_constants_are_what_the_stops_use() -> None:
    assert STOP in pd.UNPLANNED_TRIGGERS and SOURCE != MASK
