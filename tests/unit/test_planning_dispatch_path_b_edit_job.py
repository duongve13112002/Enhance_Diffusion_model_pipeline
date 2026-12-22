"""Decision 1060 path B: only a typed edit instruction is sent, and measured drift is reported.

Runs on ``path_b_rig`` (real runtime, coordinator, executor, pipeline and store; a labelled double
of the HTTP adapter). Also holds the crash windows and the several-route chain of one dispatch.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from path_b_rig import PROMPT, Rig
from test_automatic_mode import disposition

from image_correction import candidate_coordinator
from image_correction import planning_dispatch as pd
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.editor_contracts import EditorResultStatus

State = CorrectionJobState
Kind = CorrectionArtifactKind
GRANT = {"allow_global_edit": True}
PICTURE = "A cat on a red sofa."


def _report_ratio(rig: Rig, job_id: str) -> float | None:
    (item,) = rig.artifacts(job_id, Kind.FINAL_REPORT)
    report = json.loads(rig.store.read_artifact(item.artifact_id))
    ratio: float | None = report["technical_report"]["pixel_metrics"][
        "outside_support_change_ratio"
    ]
    return ratio


def _stop(rig: Rig, scope: dict[str, Any]) -> tuple[dict[str, Any], list[Kind]]:
    """Settle one untyped job at the planning stop: its disposition and its artifact kinds."""

    rig.planning("untyped", edit_job=None, original_prompt=PICTURE, **scope)
    settled = rig.settle("untyped")
    assert settled.state is State.FAILED and rig.editor.calls == []
    kinds = [item.kind for item in rig.store.artifacts_for_job("untyped")]
    return disposition(rig.store, "untyped"), kinds


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("global_edit", "scope"),
    [(False, {}), (True, {"mask": None, "policy": GRANT})],
    ids=["mask", "grant"],
)
async def test_an_untyped_job_ends_as_with_the_key_off_plus_its_own_code(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, global_edit: bool, scope: dict[str, Any]
) -> None:
    documents = []
    for key in (False, True):
        folder = project_tmp / str(key)
        folder.mkdir()
        rig = Rig(folder, monkeypatch, key=key, global_edit=global_edit)
        documents.append(_stop(rig, scope))
        await rig.runtime.close()
    (off, off_kinds), (on, on_kinds) = documents
    assert Kind.UNPLANNED_DISPATCH not in on_kinds and Kind.DELIVERABLE not in on_kinds
    assert on_kinds == off_kinds
    assert on["reason_codes"] == [*off["reason_codes"], pd.REFUSED_NOT_EDIT_JOB]
    assert {**on, "reason_codes": None} == {**off, "reason_codes": None}


@pytest.mark.asyncio
async def test_an_untyped_job_an_earlier_build_queued_is_never_sent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    # Labelled double of the admission before decision 1060, which did not ask for the type.
    monkeypatch.setattr(
        candidate_coordinator,
        "admit_unplanned",
        lambda facts: pd.admit_unplanned(replace(facts, typed_edit_instruction=True)),
    )
    rig.planning("old", edit_job=None, original_prompt=PICTURE)
    final = await rig.run(rig.settle("old"))
    assert final.state is State.FAILED and final.reason_code == pd.REFUSED_RECORD_INVALID
    assert rig.editor.calls == [] and rig.artifacts("old", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("composite", [False, True], ids=["native", "composite"])
async def test_paint_past_the_mask_is_delivered_unverified_with_its_measured_ratio(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, composite: bool
) -> None:
    rig = Rig(project_tmp, monkeypatch, composite=composite)
    # The mask is x < 32 of 64x48; the box changes 28 x 40 pixels right of it.
    rig.editor.box = (4, 4, 60, 44)
    rig.planning("drift")
    final = await rig.run(rig.settle("drift"))
    assert final.state is State.COMPLETED_UNVERIFIED
    assert final.reason_code == "planning_dispatch_unplanned_mask"
    record = disposition(rig.store, "drift")
    assert record["gate_id"] == "G40" and record["passed_automated_checks"] is False
    delivered = record["delivered_candidate"]
    # A composite serves the source outside the mask, so its own report measures no change.
    expected = 0.0 if composite else (28 * 40) / (32 * 48)
    assert delivered["outside_support_change_ratio"] == pytest.approx(expected)
    assert delivered["outside_support_change_ratio"] == _report_ratio(rig, "drift")
    # A diagnostic: it adds no defect and nothing counts as checked.
    assert record["defect_reasons"] == [] and delivered["requirements_total"] == 0
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_typed_grant_sends_its_instruction_and_reports_what_was_measured(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch, global_edit=True)
    rig.planning("grant", mask=None, policy=GRANT)
    final = await rig.run(rig.settle("grant"))
    assert final.state is State.COMPLETED_UNVERIFIED
    ((sent, _instruction),) = rig.editor.calls
    assert [item.change_instruction for item in sent.edits] == [PROMPT]
    delivered = disposition(rig.store, "grant")["delivered_candidate"]
    assert delivered["outside_support_change_ratio"] == _report_ratio(rig, "grant")
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["unreadable", "other-bytes"])
async def test_a_report_that_does_not_describe_the_served_bytes_names_no_ratio(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    from image_correction import automatic_review

    rig = Rig(project_tmp, monkeypatch)
    rig.editor.box = (4, 4, 60, 44)
    if fault == "unreadable":

        def refused(*_args: Any) -> Any:
            raise automatic_review.AutomaticReviewError("candidate report is not hash-bound")

        monkeypatch.setattr(automatic_review, "_bound_report", refused)
    else:
        monkeypatch.setattr(automatic_review, "_delivered_hash", lambda _summary: "0" * 64)
    rig.planning("unbound")
    final = await rig.run(rig.settle("unbound"))
    assert final.state is State.COMPLETED_UNVERIFIED
    delivered = disposition(rig.store, "unbound")["delivered_candidate"]
    assert delivered["outside_support_change_ratio"] is None
    await rig.runtime.close()


def _recovered(rig: Rig) -> tuple[Any, ...]:
    """Restart: a new coordinator, then the store's own recovery."""

    rig.install((rig.route,))
    settled: tuple[Any, ...] = rig.store.recover_interrupted(
        automatic_settler=rig.runtime.settle_recovered_automatic
    )
    return settled


@pytest.mark.asyncio
async def test_a_crash_after_the_candidate_is_stored_delivers_nothing_and_never_resends(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("stored")
    queued = rig.settle("stored")

    def crash(*_args: Any, **_kwargs: Any) -> Any:
        # Labelled double: the process dies between the stored candidate and its settlement.
        raise KeyboardInterrupt

    monkeypatch.setattr(rig.runtime._candidates, "_unplanned_exit", crash)
    with pytest.raises(KeyboardInterrupt):
        await rig.runtime._candidates.run_until_pause("stored", expected_etag=queued.etag)
    assert len(rig.store.candidates_for_job("stored")) == 1
    (job,) = _recovered(rig)
    assert job.state is State.FAILED
    assert _recovered(rig) == ()
    assert len(rig.editor.calls) == 1
    assert rig.artifacts("stored", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
async def test_a_crash_between_the_record_and_the_queue_sends_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(project_tmp, monkeypatch)
    rig.planning("recorded")
    real = rig.store.transition

    def crash(job_id: str, state: State, **kwargs: Any) -> Any:
        # Labelled double: the process dies right before the job is queued.
        if state is State.CANDIDATE_QUEUED:
            raise KeyboardInterrupt
        return real(job_id, state, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(rig.store, "transition", crash)
        with pytest.raises(KeyboardInterrupt):
            rig.settle("recorded")
    assert len(rig.artifacts("recorded", Kind.UNPLANNED_DISPATCH)) == 1
    (job,) = _recovered(rig)
    assert job.state is State.FAILED
    assert _recovered(rig) == ()
    assert rig.editor.calls == [] and rig.artifacts("recorded", Kind.DELIVERABLE) == []
    await rig.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True], ids=["delivered", "failed"])
async def test_only_the_first_eligible_of_several_routes_is_ever_called(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    rig = Rig(
        project_tmp,
        monkeypatch,
        settings={"policy_mode": candidate_coordinator.CandidatePolicyMode.ORDERED},
    )
    reached: list[str] = []

    def other(service_id: str, **changes: Any) -> candidate_coordinator.CandidateRoute:
        def execute(*_args: Any) -> Any:
            reached.append(service_id)
            raise AssertionError("only the admitted route may run")

        return replace(rig.route, service_id=service_id, execute=execute, **changes)

    # The first route takes editor-placed jobs only; the spare could run, but is never reached.
    rig.install((other("placed-route", editor_placed_only=True), rig.route, other("spare-route")))
    if fails:
        rig.editor.status = EditorResultStatus.FAILED
    rig.planning("chain")
    final = await rig.run(rig.settle("chain"))
    assert final.state is (State.FAILED if fails else State.COMPLETED_UNVERIFIED)
    assert len(rig.editor.calls) == 1 and reached == []
    # The skipped route leaves its own named attempt; the spare leaves nothing.
    attempts = [item.service_id for item in rig.store.candidates_for_job("chain")]
    assert attempts == ["placed-route", rig.route.service_id]
    await rig.runtime.close()
