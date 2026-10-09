"""R3-AUTO-MODE P3: deadline settlement, reference refusals, recovery and reserved identities.

Requirements: R-190 (a gate before any candidate ends terminal with its own reason, never
waiting), R-205 (at the job deadline a deliverable candidate ends completed_unverified and a
hard refusal ends failed), R-070 (no automatic job rests behind another mode's bound).
Bug classes: N1 silent conflict skip, N2 reserved-identity spellings (Unicode format
characters, dashes, confusables), N3 recovery aborted before the automatic jobs settle, N5
deadline exits that bypass the settler, N6 store refusals that skip the terminal fallback,
N7 an automatic-only field in other modes' results. Rows are mapped in
tasks/R3_AUTO_MODE_P3_TASK.md.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import sys
import time
import unicodedata
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_automatic_coordinator import (
    automatic_settings,
    behaviour,
    build,
    not_completed,
)
from test_automatic_dispatch import automatic_runtime
from test_automatic_mode import add_candidate, automatic_running_job, disposition, visited_states
from test_automatic_recovery_and_stops import (
    _ambiguous,
    refusing_authorizer,
    resting_job,
)
from test_candidate_coordinator import (
    cancelled_result,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
)
from test_correction_jobs_api import reviewed_dispatcher

import image_correction.support_assembly as support_assembly_module
from image_correction.automatic_review import (
    _CONFUSABLE_LETTERS,
    AUTOMATIC_GATES,
    AUTOMATIC_REVIEWER_ID,
    GateOutcome,
    is_reserved_reviewer_id,
    settle_automatic_exit,
)
from image_correction.candidate_coordinator import CandidateCoordinator, CandidateReviewMode
from image_correction.correction_jobs import (
    CorrectionJobConflictError,
    CorrectionJobIntegrityError,
    CorrectionJobLimitError,
    CorrectionJobState,
    DurableCorrectionJob,
)
from image_correction.correction_pipeline import PipelineStage, PipelineStatus
from image_correction.correction_review_operator import OperatorSupportRefusal, _automatic_refusal
from image_correction.support_assembly import SupportStatus

LATER_HUMAN = {"needs_review", "awaiting_route_authorization", "awaiting_candidate_review"}


def expire_after_first_run(coordinator: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test-only: the job deadline passes once the first route has finished its run."""

    expired: list[int] = []
    first = coordinator._routes[0]
    inner = first.execute

    def execute(context: Any) -> Any:
        result = inner(context)
        expired.append(1)
        return result

    coordinator._routes = (replace(first, execute=execute), *coordinator._routes[1:])
    monkeypatch.setattr(
        DurableCorrectionJob, "deadline_expired", property(lambda _self: bool(expired))
    )


def hanging(calls: list[str]) -> Any:
    """A route that runs until the coordinator's deadline watchdog asks it to stop."""

    def execute(context: Any) -> Any:
        calls.append(context.service_id)
        while not context.cancel_requested():
            time.sleep(0.002)
        return cancelled_result(context.job_id)

    return execute


# --- N5 / R-205: deadline exits go through the settler -----------------------------------


@pytest.mark.asyncio
async def test_loop_top_deadline_returns_the_earlier_candidate_unverified(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "p3-top-kept", ("not_completed", "passed"))
    expire_after_first_run(coordinator, monkeypatch)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "job_deadline_exceeded"
    assert final.candidate_index == 0
    assert calls == ["route0"], "the second route is never dispatched past the deadline"
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G37", "completed_unverified")
    assert record["passed_automated_checks"] is False
    assert record["delivered_candidate"]["service_id"] == "route0"
    assert not LATER_HUMAN & set(visited_states(store, job.job_id))


@pytest.mark.asyncio
async def test_loop_top_deadline_without_a_candidate_times_out(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "p3-top-bare", ("passed",))
    monkeypatch.setattr(DurableCorrectionJob, "deadline_expired", property(lambda _self: True))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.TIMED_OUT
    assert final.reason_code == "job_deadline_exceeded"
    assert calls == []
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G37", "timed_out")
    assert record["delivered_candidate"] is None and record["passed_automated_checks"] is False


@pytest.mark.parametrize("review_mode", ["automatic", "always_review"])
@pytest.mark.asyncio
async def test_a_candidate_window_shorter_than_the_cleanup_budget_times_out(
    project_tmp: Path, review_mode: str
) -> None:
    """Same terminal state and reason in every mode when no candidate exists (R-205)."""

    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(
        store,
        f"p3-window-{review_mode}",
        "route0",
        candidate_review_mode=review_mode,
        deadline_seconds=1.5,
    )
    mode = CandidateReviewMode(review_mode)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", behaviour("passed", calls), lambda: None),),
        settings=settings("route0", review_mode=mode, shutdown_timeout_seconds=2.0),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.TIMED_OUT
    assert final.reason_code == "candidate_deadline_unavailable"
    assert calls == []
    if review_mode == "automatic":
        assert disposition(store, job.job_id)["gate_id"] == "G37"


def timeout_settings(*service_ids: str, review_mode: CandidateReviewMode) -> Any:
    return settings(
        *service_ids,
        review_mode=review_mode,
        support_timeout_seconds=0.02,
        candidate_timeout_seconds=0.15,
        shutdown_timeout_seconds=0.03,
    )


@pytest.mark.asyncio
async def test_in_run_deadline_returns_the_earlier_candidate_unverified(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(
        store, "p3-run-kept", "route0", "route1", candidate_review_mode="automatic"
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("route0", behaviour("not_completed", calls), lambda: None),
            route("route1", hanging(calls), lambda: None),
        ),
        settings=timeout_settings("route0", "route1", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    final = await asyncio.wait_for(
        coordinator.run_until_pause(job.job_id, expected_etag=job.etag), timeout=2.0
    )
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "candidate_deadline_exceeded"
    assert final.candidate_index == 0
    assert calls == ["route0", "route1"]
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G37", "completed_unverified")
    assert record["passed_automated_checks"] is False


@pytest.mark.parametrize("review_mode", ["automatic", "always_review"])
@pytest.mark.asyncio
async def test_in_run_deadline_without_a_candidate_times_out_in_every_mode(
    project_tmp: Path, review_mode: str
) -> None:
    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(
        store, f"p3-run-bare-{review_mode}", "route0", candidate_review_mode=review_mode
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", hanging(calls), lambda: None),),
        settings=timeout_settings("route0", review_mode=CandidateReviewMode(review_mode)),
    )
    final = await asyncio.wait_for(
        coordinator.run_until_pause(job.job_id, expected_etag=job.etag), timeout=2.0
    )
    assert final.state is CorrectionJobState.TIMED_OUT
    assert final.reason_code == "candidate_deadline_exceeded"
    if review_mode == "automatic":
        record = disposition(store, job.job_id)
        assert (record["gate_id"], record["outcome"]) == ("G37", "timed_out")


# --- R-190 / R-205 and objective 5: refusals never rest or time out a refused job ---------

UNSUPPORTED_REFERENCE_CODES = (
    "references_unsupported",
    "reference_limit_exceeded",
    "reference_rights_rejected",
    "reference_role_unsupported",
)
REVIEW_REFERENCE_CODES = (
    "reference_evidence_scope_mismatch",
    "reference_binding_ambiguous",
    "reference_rights_review",
    "reference_binding_conflict",
    "reference_bytes_missing",
    "reference_hash_mismatch",
    "reference_assignment_mismatch",
    "reference_image_invalid",
    "unreferenced_reference_evidence",
)


def support_refusal(job_id: str, status: PipelineStatus, code: str) -> Any:
    """A support-stage result with no editor call (a labelled double of the pipeline's)."""

    return passed_result(job_id).model_copy(
        update={
            "status": status,
            "terminal_stage": PipelineStage.SUPPORT,
            "reason_codes": (code,),
            "editor_result": None,
            "technical_report": None,
            "visual_report": None,
            "final_decision": None,
            "composite": None,
        }
    )


def test_the_reference_refusal_codes_are_the_ones_support_assembly_emits() -> None:
    source = Path(support_assembly_module.__file__).read_text(encoding="utf-8")
    for code in (*UNSUPPORTED_REFERENCE_CODES, *REVIEW_REFERENCE_CODES):
        assert f'"{code}"' in source, code


@pytest.mark.parametrize("code", UNSUPPORTED_REFERENCE_CODES)
@pytest.mark.parametrize("expired", [False, True])
@pytest.mark.asyncio
async def test_a_reference_permission_refusal_ends_failed_even_at_the_deadline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, code: str, expired: bool
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(
        store, f"p3-ref-hard-{code}-{expired}", "route0", candidate_review_mode="automatic"
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "route0",
                lambda ctx: support_refusal(ctx.job_id, PipelineStatus.UNSUPPORTED, code),
                lambda: None,
            ),
        ),
        settings=automatic_settings("route0"),
    )
    if expired:
        expire_after_first_run(coordinator, monkeypatch)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED, "a hard refusal is never TIMED_OUT"
    assert final.reason_code == code
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G34", "hard_refusal")
    assert code in record["reason_codes"] and record["passed_automated_checks"] is False
    assert not LATER_HUMAN & set(visited_states(store, job.job_id))


@pytest.mark.parametrize("code", REVIEW_REFERENCE_CODES)
@pytest.mark.asyncio
async def test_a_reference_review_refusal_ends_terminal_with_its_precise_reason(
    project_tmp: Path, code: str
) -> None:
    """Formerly a reviewer's call: an automatic job ends failed and keeps the stage reason."""

    store = job_store(project_tmp)
    job = queue_candidate(
        store, f"p3-ref-review-{code}", "route0", candidate_review_mode="automatic"
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "route0",
                lambda ctx: support_refusal(ctx.job_id, PipelineStatus.NEEDS_REVIEW, code),
                lambda: None,
            ),
        ),
        settings=automatic_settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_outcome_not_retry_safe"
    record = disposition(store, job.job_id)
    assert (record["gate_id"], record["outcome"]) == ("G23", "terminal")
    assert code in record["reason_codes"], "the precise stage reason is kept"
    assert record["delivered_candidate"] is None and record["passed_automated_checks"] is False
    assert not LATER_HUMAN & set(visited_states(store, job.job_id))


@pytest.mark.parametrize("code", UNSUPPORTED_REFERENCE_CODES)
def test_the_mint_maps_a_reference_permission_refusal_to_the_hard_refusal_gate(code: str) -> None:
    refusal = _automatic_refusal(OperatorSupportRefusal(SupportStatus.UNSUPPORTED, code))
    assert (refusal.gate_id, refusal.reason_code) == ("G34", code)
    assert AUTOMATIC_GATES[refusal.gate_id].outcome is GateOutcome.HARD_REFUSAL


@pytest.mark.parametrize("code", REVIEW_REFERENCE_CODES)
def test_the_mint_maps_a_reference_review_refusal_to_a_terminal_gate(code: str) -> None:
    refusal = _automatic_refusal(OperatorSupportRefusal(SupportStatus.NEEDS_REVIEW, code))
    assert (refusal.gate_id, refusal.reason_code) == ("G36", f"automatic_{code}")
    assert AUTOMATIC_GATES[refusal.gate_id].outcome is GateOutcome.TERMINAL


# --- N1: a conflicted recovery settlement is logged, never skipped silently ----------------


@pytest.mark.parametrize(
    "state", [CorrectionJobState.PLANNING, CorrectionJobState.CANDIDATE_RUNNING]
)
def test_a_conflicted_recovery_settlement_is_logged_and_the_job_stays_recoverable(
    project_tmp: Path, caplog: pytest.LogCaptureFixture, state: CorrectionJobState
) -> None:
    store = job_store(project_tmp)
    name = f"p3-n1-{state.value}"
    _ambiguous(store, name, state)

    def conflicting(_job: DurableCorrectionJob) -> DurableCorrectionJob:
        raise CorrectionJobConflictError("labelled concurrent writer")

    with caplog.at_level(logging.ERROR, logger="image_correction.correction_jobs"):
        recovered = store.recover_interrupted(automatic_settler=conflicting)
    assert recovered == ()
    events = [
        record
        for record in caplog.records
        if record.getMessage() == "automatic_recovery_conflict_unsettled"
    ]
    assert events and {record.job_id for record in events} == {name}  # type: ignore[attr-defined]
    stored = store.get_job(name)
    assert stored is not None and stored.state is state, "still recoverable on the next pass"


# --- N2: reserved reviewer identities, as a class -----------------------------------------

RESERVED_BASES = (AUTOMATIC_REVIEWER_ID, "auto-", "auto-3f9a", "Automatic-Mode", "AUTO-x")
FORMAT_CHARACTERS = tuple(
    chr(code) for code in range(sys.maxunicode + 1) if unicodedata.category(chr(code)) == "Cf"
)
DASHES = (
    *(chr(code) for code in range(sys.maxunicode + 1) if unicodedata.category(chr(code)) == "Pd"),
    chr(0x2212),
)
# Code points, not literals: the rows are invisible or visually identical to ASCII.
ZWSP, SOFT_HYPHEN, WORD_JOINER = chr(0x200B), chr(0x00AD), chr(0x2060)
NB_HYPHEN, MINUS_SIGN, ACUTE = chr(0x2011), chr(0x2212), chr(0x0301)
CYRILLIC_A, CYRILLIC_ES, GREEK_UPSILON = chr(0x0430), chr(0x0441), chr(0x03C5)
CYRILLIC_WORD = "".join(chr(code) for code in (0x0430, 0x0432, 0x0442, 0x043E, 0x0440))


@pytest.mark.parametrize(
    "value",
    [
        ZWSP + "automatic-mode",
        "auto" + SOFT_HYPHEN + "-1",
        "auto" + ZWSP + "-" + ZWSP + "1",
        "automatic" + NB_HYPHEN + "mode",
        WORD_JOINER + "AUTO-7",
        "au" + ACUTE + "to-1",
        CYRILLIC_A + "uto-1",
        "auto-" + CYRILLIC_ES,
        "automatic" + MINUS_SIGN + "mode",
        CYRILLIC_A + GREEK_UPSILON + "to-1",
    ],
)
def test_format_character_dash_and_confusable_spellings_are_reserved(value: str) -> None:
    assert is_reserved_reviewer_id(value)


@given(
    base=st.sampled_from(RESERVED_BASES),
    mark=st.sampled_from(FORMAT_CHARACTERS),
    position=st.integers(min_value=0, max_value=32),
)
def test_property_a_format_character_never_unreserves_a_reserved_spelling(
    base: str, mark: str, position: int
) -> None:
    index = position % (len(base) + 1)
    assert is_reserved_reviewer_id(base[:index] + mark + base[index:])


@given(
    base=st.sampled_from(RESERVED_BASES),
    dash=st.sampled_from(DASHES),
)
def test_property_every_dash_spelling_of_a_reserved_id_is_reserved(base: str, dash: str) -> None:
    assert is_reserved_reviewer_id(base.replace("-", dash))


@given(data=st.data())
def test_property_a_table_confusable_letter_never_unreserves_a_reserved_spelling(
    data: st.DataObject,
) -> None:
    base = data.draw(st.sampled_from(RESERVED_BASES))
    spelled = list(base)
    for index, char in enumerate(spelled):
        lookalikes = [key for key, value in _CONFUSABLE_LETTERS.items() if value == char.lower()]
        if lookalikes and data.draw(st.booleans()):
            spelled[index] = data.draw(st.sampled_from(lookalikes))
    assert is_reserved_reviewer_id("".join(spelled))


@given(
    value=st.sampled_from(
        [
            "reviewer-1",
            "operator",
            "autonomy-team",
            "automatic",
            "mode-auto",
            "a-auto-1",
            CYRILLIC_WORD,
        ]
    ),
    mark=st.sampled_from(FORMAT_CHARACTERS),
)
def test_property_ordinary_identities_stay_unreserved_with_or_without_format_characters(
    value: str, mark: str
) -> None:
    assert not is_reserved_reviewer_id(value)
    assert not is_reserved_reviewer_id(mark + value)


# --- N3: the human recovery bound never strands a resting automatic job --------------------


def interrupted_human_jobs(store: Any, count: int) -> None:
    for index in range(count):
        job = store.create_job(
            f"p3-n3-human-{index}",
            actor_id="actor-1",
            idempotency_key=f"submit-p3-n3-human-{index}",
            request_sha256=hashlib.sha256(f"n3-{index}".encode()).hexdigest(),
            deadline_at=datetime.now(UTC) + timedelta(hours=1),
        )[0]
        for step in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
            job = store.transition(job.job_id, step, expected_etag=job.etag)


@pytest.mark.asyncio
async def test_the_human_bound_refusal_still_settles_the_resting_automatic_jobs(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[str] = []
    runtime = automatic_runtime(project_tmp, [], authorizer=refusing_authorizer(attempts))
    resting_job(runtime.store, "p3-n3-rest")
    monkeypatch.setattr(
        runtime.store, "_limits", runtime.store._limits.model_copy(update={"max_recovery_jobs": 2})
    )
    interrupted_human_jobs(runtime.store, 3)
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    try:
        with pytest.raises(CorrectionJobLimitError):
            await dispatcher.recover()
    finally:
        await dispatcher.close()
    settled = runtime.store.get_job("p3-n3-rest")
    assert settled is not None and settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "automatic_authorization_refused"
    assert attempts == ["p3-n3-rest"]
    # The human jobs are untouched: their bound still refuses startup.
    human = runtime.store.get_job("p3-n3-human-0")
    assert human is not None and human.state is CorrectionJobState.PLANNING
    await runtime.close()


@pytest.mark.parametrize("bound_exceeded", [True, False])
@pytest.mark.asyncio
async def test_a_refused_startup_starts_no_candidate_work_but_a_normal_one_does(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, bound_exceeded: bool
) -> None:
    runtime = automatic_runtime(project_tmp, [], authorizer=refusing_authorizer([]))
    resting_job(runtime.store, "p3-n3-queued")
    if bound_exceeded:
        monkeypatch.setattr(
            runtime.store,
            "_limits",
            runtime.store._limits.model_copy(update={"max_recovery_jobs": 2}),
        )
        interrupted_human_jobs(runtime.store, 3)
    monkeypatch.setattr(
        runtime,
        "settle_resting_automatic",
        lambda job: replace(job, state=CorrectionJobState.CANDIDATE_QUEUED),
    )
    started: list[str] = []
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    monkeypatch.setattr(
        dispatcher, "_start_candidates_locked", lambda job: started.append(job.job_id)
    )
    try:
        if bound_exceeded:
            with pytest.raises(CorrectionJobLimitError):
                await dispatcher.recover()
        else:
            await dispatcher.recover()
    finally:
        await dispatcher.close()
    assert started == ([] if bound_exceeded else ["p3-n3-queued"])
    await runtime.close()


# --- N6: any store refusal of the unverified delivery ends the job terminally ---------------


@pytest.mark.parametrize("error", [CorrectionJobIntegrityError, CorrectionJobConflictError])
def test_a_store_refusal_of_the_delivery_falls_back_to_failed_never_rests(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, f"p3-n6-{error.__name__}")
    add_candidate(store, job.job_id, 0)
    original = store.transition

    def refusing(job_id: str, to_state: CorrectionJobState, **kwargs: Any) -> Any:
        if to_state is CorrectionJobState.COMPLETED_UNVERIFIED:
            raise error("labelled store refusal of the delivery")
        return original(job_id, to_state, **kwargs)

    monkeypatch.setattr(store, "transition", refusing)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G05", reason_code="background_task_failed"
    )
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "background_task_failed"
    record = disposition(store, job.job_id)
    assert record["outcome"] == "terminal" and record["delivered_candidate"] is None
    assert "candidate_not_deliverable" in record["reason_codes"]


def test_a_stale_etag_during_delivery_is_not_mistaken_for_a_store_refusal(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fallback applies only when the row is unchanged; a concurrent write re-reads."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "p3-n6-stale")
    add_candidate(store, job.job_id, 0)
    original = store.transition
    state = {"raced": False}

    def racing(job_id: str, to_state: CorrectionJobState, **kwargs: Any) -> Any:
        if to_state is CorrectionJobState.COMPLETED_UNVERIFIED and not state["raced"]:
            state["raced"] = True
            store.request_cancel(job_id, expected_etag=kwargs["expected_etag"])
            raise CorrectionJobConflictError("correction job ETag is stale")
        return original(job_id, to_state, **kwargs)

    monkeypatch.setattr(store, "transition", racing)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G05", reason_code="background_task_failed"
    )
    assert settled.state is CorrectionJobState.CANCELLED, "the re-read decided on the cancel"


# --- N7: the frozen registries are automatic-mode ranking input only -----------------------


@pytest.mark.parametrize("mode", [None, "always_review", "policy_selectable", "automatic"])
@pytest.mark.asyncio
async def test_frozen_registries_reach_only_an_automatic_result(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, mode: str | None
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, f"p3-n7-{mode}", "route0", candidate_review_mode=mode)
    review_mode = (
        CandidateReviewMode.AUTOMATIC if mode == "automatic" else CandidateReviewMode.ALWAYS_REVIEW
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", behaviour("not_completed", []), lambda: None),),
        settings=settings("route0", review_mode=review_mode),
    )
    seen: list[Any] = []
    original = coordinator._persist_candidate

    def spy(route_: Any, ordinal: int, result: Any) -> Any:
        seen.append(result.frozen_registries)
        return original(route_, ordinal, result)

    monkeypatch.setattr(coordinator, "_persist_candidate", spy)
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert len(seen) == 1
    assert (seen[0] is not None) is (mode == "automatic")
    assert not_completed(job.job_id).frozen_registries is not None, "the pipeline always builds it"
