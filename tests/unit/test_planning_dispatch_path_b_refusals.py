"""Decision 1050 path B: every way to not call the editor (rig: ``path_b_rig``).

Invariant under test: the editor is called only if ``admit_unplanned`` admitted fully typed facts,
the stored record re-verifies against the stored inputs, and no call was made before.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from path_b_rig import SOURCE, STOP, WHOLE_IMAGE, Rig, mask_png, png
from PIL import Image
from test_automatic_mode import disposition

from image_correction import planning_dispatch as pd
from image_correction.automatic_review import AutomaticReviewError, settle_automatic_exit
from image_correction.candidate_text import TEXT_SCOPE_PLAN_SHA256
from image_correction.correction_jobs import (
    UNPLANNED_DISPATCH_QUEUED,
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionJobStoreError,
    DurableCorrectionJob,
)
from image_correction.correction_pipeline import PipelineStatus
from image_correction.deliverable_label import (
    REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
    REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
)
from image_correction.deterministic_composite import PreservationStrategyName

State = CorrectionJobState
Kind = CorrectionArtifactKind
GRANT = {"allow_global_edit": True}


def _nothing_sent(rig: Rig, job_id: str, code: str) -> dict[str, Any]:
    """The job failed under ``code`` with no image and no request to the editor."""

    job = rig.store.get_job(job_id)
    assert job is not None and job.state is State.FAILED
    record = disposition(rig.store, job_id)
    assert code in record["reason_codes"]
    assert record["passed_automated_checks"] is False
    assert rig.editor.calls == []
    assert rig.artifacts(job_id, Kind.DELIVERABLE) == []
    return record


# Admission: each condition removed alone.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rig_options", "job_options", "code"),
    [
        ({}, {"mask": None}, pd.REFUSED_SCOPE_MISSING),
        ({"global_edit": True}, {"policy": GRANT}, pd.REFUSED_SCOPE_AMBIGUOUS),
        ({}, {"mask": mask_png((0, 0, 64, 48))}, pd.REFUSED_MASK_INVALID),
        (
            {"global_edit": True, "settings": {"allow_global_edit": False}},
            {"mask": None, "policy": GRANT},
            pd.REFUSED_GLOBAL_NOT_PERMITTED,
        ),
        ({}, {"user_selections": {"style": "option-1"}}, pd.REFUSED_REFERENCES_NEED_PLAN),
        (
            {},
            {"upstream_metadata": {TEXT_SCOPE_PLAN_SHA256: "a" * 64}},
            pd.REFUSED_TEXT_EXPECTATION,
        ),
        ({"mask_encoding": "none"}, {}, pd.REFUSED_MASK_UNSUPPORTED),
        (
            {"route": {"production_eligible": False, "evaluation_only": True}},
            {},
            pd.REFUSED_NO_ROUTE,
        ),
        (
            {"global_edit": True, "composite": True, "mask_encoding": "none"},
            {"mask": None, "policy": GRANT},
            pd.REFUSED_GLOBAL_UNSUPPORTED,
        ),
        ({"route": {"single_dispatch": False}}, {}, pd.REFUSED_SINGLE_DISPATCH_UNSUPPORTED),
        ({"route": {"cloud_boundary": True}}, {}, pd.REFUSED_CLOUD_NOT_ALLOWED),
        ({"route": {"unplanned_prompt_fits": None}}, {}, pd.REFUSED_PROMPT_UNFIT),
        # The executor's own budget check, reached with zero calls.
        ({"max_prompt_characters": 20}, {}, pd.REFUSED_PROMPT_UNFIT),
    ],
    ids=[
        "no-scope",
        "two-scopes",
        "full-canvas-mask",
        "deployment-forbids-global",
        "user-selections",
        "text-expectation",
        "mask-free-route",
        "evaluation-route",
        "composite-global",
        "uncapped-route",
        "cloud-not-allowed",
        "no-fit-check",
        "prompt-budget",
    ],
)
async def test_one_missing_condition_keeps_the_stop(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    rig_options: dict[str, Any],
    job_options: dict[str, Any],
    code: str,
) -> None:
    rig = Rig(project_tmp, monkeypatch, **rig_options)
    rig.planning("refused", **job_options)
    rig.settle("refused")
    record = _nothing_sent(rig, "refused", code)
    assert record["gate_id"] == "G01"
    assert record["reason_codes"][0] == "planning_requires_review"
    assert rig.artifacts("refused", Kind.UNPLANNED_DISPATCH) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_grant_without_a_whole_image_ceiling_entry_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, global_edit=True)
    rig.planning("ceiling", mask=None, policy=GRANT)
    assert rig.runtime._settings.change_kind_ceiling == (WHOLE_IMAGE,)
    rig.runtime._settings = replace(rig.runtime._settings, change_kind_ceiling=())
    rig.settle("ceiling")
    _nothing_sent(rig, "ceiling", pd.REFUSED_GLOBAL_NOT_PERMITTED)
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_reference_in_the_inputs_is_refused_and_never_dropped(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    real = rig.runtime._load_unplanned_inputs
    monkeypatch.setattr(
        rig.runtime,
        "_load_unplanned_inputs",
        lambda job_id: replace(real(job_id), carries_user_references=True),
    )
    rig.planning("reference")
    rig.settle("reference")
    _nothing_sent(rig, "reference", pd.REFUSED_REFERENCES_NEED_PLAN)
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stop",
    [
        ("request_ambiguous",),
        ("planner_identity_mismatch",),
        ("reconciliation_missing",),
        ("audit_execution_failed", "audit_error_class:ValueError"),
        ("planner_execution_failed", "an_unknown_code"),
        ("audit_plan_requires_review",),
    ],
    ids=lambda codes: codes[-1].replace(":", "-"),
)
async def test_a_kept_stop_never_loads_the_inputs(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, stop: tuple[str, ...]
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("kept")
    loads: list[str] = []
    monkeypatch.setattr(
        rig.runtime, "_load_unplanned_inputs", lambda job_id: loads.append(job_id) or None
    )
    rig.settle("kept", *stop)
    assert loads == [] and rig.editor.calls == []
    assert rig.artifacts("kept", Kind.UNPLANNED_DISPATCH) == []
    job = rig.store.get_job("kept")
    assert job is not None and job.state is State.FAILED
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_an_expired_deadline_is_refused_at_admission_and_at_the_queue(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("late-queue")
    queued = rig.settle("late-queue")
    assert queued.state is State.CANDIDATE_QUEUED
    rig.planning("late-stop")
    monkeypatch.setattr(DurableCorrectionJob, "deadline_expired", property(lambda _self: True))
    stopped = rig.settle("late-stop")
    assert stopped.state is State.TIMED_OUT
    assert rig.artifacts("late-stop", Kind.UNPLANNED_DISPATCH) == []
    final = await rig.run(queued)
    assert final.state is State.TIMED_OUT
    assert rig.artifacts("late-queue", Kind.DELIVERABLE) == []
    assert rig.editor.calls == []
    await rig.runtime.close()


# Between the queue and the send.


def _record(rig: Rig) -> None:
    rig.replace_bytes("tampered", Kind.UNPLANNED_DISPATCH, b"{}")


def _record_instruction(rig: Rig) -> None:
    (item,) = rig.artifacts("tampered", Kind.UNPLANNED_DISPATCH)
    raw = json.loads(rig.store.read_artifact(item.artifact_id))
    raw["descriptor"]["instruction"] = "Another instruction."
    rig.replace_bytes("tampered", Kind.UNPLANNED_DISPATCH, json.dumps(raw).encode())


def _mask(rig: Rig) -> None:
    rig.replace_bytes("tampered", Kind.USER_MASK, mask_png((0, 0, 60, 48)))


def _source(rig: Rig) -> None:
    rig.replace_bytes("tampered", Kind.SOURCE_IMAGE, png(Image.new("RGB", (64, 48), (1, 2, 3))))


def _request(rig: Rig) -> None:
    (item,) = rig.artifacts("tampered", Kind.REQUEST)
    raw = json.loads(rig.store.read_artifact(item.artifact_id))
    raw["policy"]["allow_layout_change"] = True
    rig.replace_bytes("tampered", Kind.REQUEST, json.dumps(raw).encode())


def _second_record(rig: Rig) -> None:
    rig.store.add_artifact("tampered", Kind.UNPLANNED_DISPATCH, "application/json", b"{}")


TAMPERS = [_record, _record_instruction, _mask, _source, _request, _second_record]


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", TAMPERS)
async def test_a_change_in_the_queue_ends_failed_with_no_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, tamper: Callable[[Rig], None]
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("tampered")
    queued = rig.settle("tampered")
    assert queued.state is State.CANDIDATE_QUEUED
    tamper(rig)
    await rig.run(queued)
    record = _nothing_sent(rig, "tampered", pd.REFUSED_RECORD_INVALID)
    assert record["gate_id"] == "G40"
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", TAMPERS)
async def test_a_change_right_before_the_send_ends_failed_with_no_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, tamper: Callable[[Rig], None]
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    real = type(rig.executor)._send

    def late(self, attempt, request, instruction):
        tamper(rig)
        return real(self, attempt, request, instruction)

    monkeypatch.setattr(type(rig.executor), "_send", late)
    rig.planning("tampered")
    await rig.run(rig.settle("tampered"))
    job = rig.store.get_job("tampered")
    assert job is not None and job.state is State.FAILED
    assert rig.editor.calls == []
    assert rig.artifacts("tampered", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_request_that_differs_from_the_record_is_not_sent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    real = type(rig.executor)._send

    def other(self, attempt, request, instruction):
        edit = request.edits[0].model_copy(update={"change_instruction": "Something else."})
        return real(self, attempt, request.model_copy(update={"edits": (edit,)}), instruction)

    monkeypatch.setattr(type(rig.executor), "_send", other)
    rig.planning("rewritten")
    final = await rig.run(rig.settle("rewritten"))
    assert final.state is State.FAILED and rig.editor.calls == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_restart_with_the_key_off_or_another_route_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("key-off")
    rig.planning("other-route")
    key_off, other = rig.settle("key-off"), rig.settle("other-route")
    rig.install((replace(rig.route, capability_id="another-capability"),))
    await rig.run(other)
    _nothing_sent(rig, "other-route", pd.REFUSED_RECORD_INVALID)
    rig.settings = replace(rig.settings, planning_dispatch_unplanned_with_user_scope=False)
    rig.install((rig.route,))
    await rig.run(key_off)
    _nothing_sent(rig, "key-off", pd.REFUSED_RECORD_INVALID)
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_restart_with_the_global_permission_off_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, global_edit=True)
    rig.planning("no-global", mask=None, policy=GRANT)
    queued = rig.settle("no-global")
    rig.settings = replace(rig.settings, allow_global_edit=False)
    rig.install((rig.route,))
    await rig.run(queued)
    _nothing_sent(rig, "no-global", pd.REFUSED_RECORD_INVALID)
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_queued_job_runs_once_after_a_restart_and_never_again(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("restarted")
    queued = rig.settle("restarted")
    rig.install((rig.route,))
    final = await rig.run(queued)
    assert final.state is State.COMPLETED_UNVERIFIED
    with pytest.raises(Exception, match="not queued"):
        await rig.runtime._candidates.run_until_pause("restarted", expected_etag=final.etag)
    assert len(rig.editor.calls) == 1
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_cancel_stops_the_queued_job_and_withholds_a_running_one(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("cancel-queued")
    queued = rig.settle("cancel-queued")
    cancelled = rig.store.request_cancel("cancel-queued", expected_etag=queued.etag)
    if not cancelled.state.is_terminal:
        cancelled = await rig.runtime.run_candidates("cancel-queued", expected_etag=cancelled.etag)
    assert cancelled.state is State.CANCELLED
    assert rig.editor.calls == []

    def cancel_now() -> None:
        running = rig.store.get_job("cancel-running")
        assert running is not None and running.state is State.CANDIDATE_RUNNING
        rig.store.request_cancel("cancel-running", expected_etag=running.etag)

    rig.editor.during = cancel_now
    rig.planning("cancel-running")
    final = await rig.run(rig.settle("cancel-running"))
    assert final.state is State.CANCELLED
    assert len(rig.editor.calls) == 1
    assert rig.artifacts("cancel-running", Kind.DELIVERABLE) == []
    await rig.runtime.close()


# The end of an attempt.


@pytest.mark.asyncio
async def test_a_result_that_claims_a_pass_is_still_unverified(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    seen: list[Any] = []

    def claims_a_pass(context: Any) -> Any:
        # Labelled double: the real attempt, relabelled as passed.
        result = rig.executor.execute(context)
        seen.append(result.model_copy(update={"status": PipelineStatus.PASSED_AUTOMATED_CHECKS}))
        return seen[-1]

    rig.install((replace(rig.route, execute=claims_a_pass),))
    rig.planning("claims")
    final = await rig.run(rig.settle("claims"))
    assert final.state is not State.COMPLETED
    assert disposition(rig.store, "claims")["passed_automated_checks"] is False
    assert rig.runtime._candidates._never_passes(rig.route, "claims", seen[0]) is True
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_g40_delivers_nothing_when_the_candidate_lacks_the_token(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    monkeypatch.setattr(rig.runtime._candidates, "_unplanned_tokens", lambda _job_id: ())
    rig.planning("no-token")
    final = await rig.run(rig.settle("no-token"))
    assert len(rig.editor.calls) == 1
    assert final.state is State.FAILED
    assert rig.artifacts("no-token", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_failed_composite_never_delivers_the_raw_candidate(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, composite=True)

    def without_composite(context: Any) -> Any:
        # Labelled double: the real attempt with its composite evidence removed.
        result = rig.executor.execute(context)
        assert result.composite is not None
        return result.model_copy(
            update={
                "composite": None,
                "status": PipelineStatus.FAILED,
                "reason_codes": ("composite_failed",),
            }
        )

    assert rig.route.preservation_strategy is PreservationStrategyName.DETERMINISTIC_COMPOSITE
    rig.install((replace(rig.route, execute=without_composite),))
    rig.planning("raw")
    final = await rig.run(rig.settle("raw"))
    assert final.state is State.FAILED
    assert rig.artifacts("raw", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_only_g40_with_a_path_b_reason_and_an_integrity_check_names_the_attempt(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("settle")
    allowed = {
        "gate_id": "G40",
        "reason_code": REASON_PLANNING_DISPATCH_UNPLANNED_MASK,
        "integrity_check": lambda _record: True,
        "unplanned_ordinal": 0,
    }
    for change in (
        {"gate_id": "G39"},
        {"reason_code": REASON_PLANNING_DISPATCH_OPEN_QUESTIONS},
        {"integrity_check": None},
    ):
        with pytest.raises(AutomaticReviewError, match="plan-less candidate"):
            settle_automatic_exit(rig.store, "settle", **{**allowed, **change})
    await rig.runtime.close()


# The store's own queue rule.


@pytest.mark.asyncio
async def test_the_store_pairs_the_queue_reason_with_exactly_one_record(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    bare = rig.planning("pair")

    def queue(job: DurableCorrectionJob, reason: str | None) -> DurableCorrectionJob:
        return rig.store.transition(
            "pair", State.CANDIDATE_QUEUED, expected_etag=job.etag, reason_code=reason
        )

    with pytest.raises(CorrectionJobStoreError):
        queue(bare, UNPLANNED_DISPATCH_QUEUED)
    rig.store.add_artifact("pair", Kind.UNPLANNED_DISPATCH, "application/json", b"{}")
    held = rig.store.get_job("pair")
    assert held is not None
    for reason in (None, "best_effort_queued", STOP):
        with pytest.raises(CorrectionJobStoreError):
            queue(held, reason)
    assert queue(held, UNPLANNED_DISPATCH_QUEUED).state is State.CANDIDATE_QUEUED
    assert rig.editor.calls == [] and SOURCE
    await rig.runtime.close()
