"""R3-AUTO-MODE: the candidate coordinator never rests in or ends in a human state.

Requirements: R-070, R-072 (unverified is returned, never passed), R-074 (every former
human gate has an automatic outcome), R-163 (ADD ends unverified), R-028/R-186 (a global
edit auto-passes only with verified structure). Premortem rows are mapped in
tasks/archive/closed-20261231/R3_AUTO_MODE_TASK.md.
"""

from __future__ import annotations

import asyncio
import itertools
import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from test_automatic_mode import disposition, visited_states
from test_candidate_coordinator import (
    _authorization_payload,
    _with_job,
    composite_result,
    composite_route,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
    technical_failure,
)

from image_correction.audit_plan import RequirementStatus
from image_correction.candidate_coordinator import (
    PLACEMENT_FINAL_COUNT_REQUIRED,
    CandidateCoordinator,
    CandidateExecutionContext,
    CandidateReviewDecision,
    CandidateReviewMode,
    CandidateRouteRefusalError,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobLimitError,
    CorrectionJobState,
)
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.deterministic_composite import (
    CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY,
    VERIFIER_SLOT_UNAVAILABLE,
)
from image_correction.gemini_correction_route import (
    VerifierSlotRefusalError as GeminiVerifierSlotRefusalError,
)
from image_correction.openai_images_correction_route import (
    CapacityOneRouteRefusalError,
)
from image_correction.openai_images_correction_route import (
    VerifierSlotRefusalError as OpenAIVerifierSlotRefusalError,
)
from image_correction.result_gate import FinalResultStatus

HUMAN_STATES = frozenset(
    {
        CorrectionJobState.NEEDS_REVIEW,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
    }
)
AUTOMATIC_ENDS = frozenset(
    {
        CorrectionJobState.COMPLETED,
        CorrectionJobState.COMPLETED_UNVERIFIED,
        CorrectionJobState.FAILED,
    }
)


def automatic_settings(*service_ids: str, **changes: Any):
    if changes.get("automatic_count_pass") == "count_verified":
        # R-073: count_verified requires a verified qualification; a labelled double of the
        # suite's verifier route unless the test passes its own.
        from count_qualification_doubles import suite_route

        changes.setdefault("count_qualification", suite_route())
        changes.setdefault("count_route", "vlm")
    return replace(settings(*service_ids, review_mode=CandidateReviewMode.AUTOMATIC), **changes)


def not_completed(job_id: str, *, violated: bool = False) -> CorrectionPipelineResult:
    """A reviewable retained quality failure; optionally with a violated mandatory check."""

    base = passed_result(job_id)
    decision = base.final_decision
    assert decision is not None
    reasons = ("mandatory_visual_failure", "mandatory_requirement_failed")
    update: dict[str, Any] = {
        "status": PipelineStatus.NOT_COMPLETED,
        "reason_codes": reasons,
        "final_decision": decision.model_copy(
            update={"status": FinalResultStatus.NOT_COMPLETED, "reason_codes": reasons}
        ),
    }
    if violated:
        visual = base.visual_report
        assert visual is not None
        payload = visual.payload
        checks = tuple(
            item.model_copy(update={"status": RequirementStatus.VIOLATED})
            for item in payload.checks
        )
        update["visual_report"] = visual.model_copy(
            update={"payload": payload.model_copy(update={"checks": checks})}
        )
    return base.model_copy(update=update)


def behaviour(kind: str, calls: list[str]) -> Callable[[CandidateExecutionContext], Any]:
    def execute(context: CandidateExecutionContext) -> Any:
        calls.append(context.service_id)
        if kind == "passed":
            return passed_result(context.job_id)
        if kind == "not_completed":
            return not_completed(context.job_id)
        if kind == "violated":
            return not_completed(context.job_id, violated=True)
        if kind == "technical_failure":
            return technical_failure(context.job_id, context.capability_id)
        raise RuntimeError("labelled injected editor crash")

    return execute


def build(store, job_id: str, kinds: tuple[str, ...], **changes: Any):
    """An automatic job over one route per behaviour kind; returns job, coordinator, calls."""

    names = tuple(f"route{index}" for index in range(len(kinds)))
    calls: list[str] = []
    job = queue_candidate(store, job_id, *names, candidate_review_mode="automatic")
    routes = []
    for name, kind in zip(names, kinds, strict=True):
        item = route(name, behaviour(kind, calls), lambda: None)
        if kind == "unsupported":
            item = replace(item, supports=lambda _job_id: False)
        routes.append(item)
    coordinator = CandidateCoordinator(
        store=store, routes=tuple(routes), settings=automatic_settings(*names, **changes)
    )
    return job, coordinator, calls


def reports_of(store, job_id: str) -> list[CorrectionArtifactKind]:
    return [item.kind for item in store.artifacts_for_job(job_id)]


@pytest.mark.asyncio
async def test_passed_candidate_completes_and_records_the_false_pass_fields(project_tmp) -> None:
    """R-070/R-075: an automated pass is recorded with its ranking inputs and relation."""

    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-pass", ("passed",))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED
    assert final.reason_code == "candidate_accepted_automatically"
    assert calls == ["route0"]
    record = disposition(store, job.job_id)
    assert record["passed_automated_checks"] is True
    assert record["outcome"] == "passed_automated_checks"
    assert record["verifier_relation"]["relation"] in {
        "same_model",
        "same_provider_different_model",
        "different_provider",
    }
    assert record["delivered_candidate"]["requirements_violated"] == 0


@pytest.mark.asyncio
async def test_violated_candidate_on_the_last_route_is_returned_unverified(project_tmp) -> None:
    """A2/A4/R-072: a violated mandatory requirement is never a pass and never waits."""

    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-violated", ("violated",))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "candidate_routes_exhausted"
    assert final.candidate_index == 0
    record = disposition(store, job.job_id)
    assert record["passed_automated_checks"] is False
    assert "mandatory_requirement_violated" in record["reason_codes"]
    assert record["delivered_candidate"]["violated_requirement_ids"]
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_rejected_candidates_advance_automatically_and_the_best_is_returned(
    project_tmp,
) -> None:
    """Rank 1: the candidate with the most satisfied mandatory checks wins, not the last."""

    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-rank", ("violated", "not_completed"))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert calls == ["route0", "route1"]
    assert final.candidate_index == 1
    record = disposition(store, job.job_id)
    assert [item["service_id"] for item in record["ranking"]] == ["route1", "route0"]
    assert record["delivered_candidate"]["service_id"] == "route1"
    assert record["defect_reasons"] == []


@pytest.mark.asyncio
async def test_earlier_candidate_is_returned_when_a_later_one_is_worse(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, _ = build(store, "auto-earlier", ("not_completed", "violated"))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.candidate_index == 0


@pytest.mark.asyncio
async def test_ambiguous_run_is_never_retried_and_keeps_the_prior_candidate(project_tmp) -> None:
    """Rule 6: an ambiguous outcome never re-dispatches; a retained candidate is returned."""

    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-ambiguous", ("not_completed", "raises"))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "candidate_outcome_ambiguous"
    assert final.candidate_index == 0
    assert calls == ["route0", "route1"]
    assert disposition(store, job.job_id)["gate_id"] == "G14"


@pytest.mark.asyncio
async def test_ambiguous_run_without_a_candidate_fails_with_the_precise_reason(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-ambiguous-first", ("raises", "passed"))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_outcome_ambiguous"
    assert calls == ["route0"]


class _ForgedRouteRefusalError(CandidateRouteRefusalError):
    """A route refusal whose code is not an allowlisted route-eligibility refusal."""

    code = "candidate_accepted_automatically"


def _refusing(error: Exception, calls: list[str]) -> Callable[[CandidateExecutionContext], Any]:
    def execute(context: CandidateExecutionContext) -> Any:
        calls.append(context.service_id)
        raise error

    return execute


@pytest.mark.asyncio
async def test_a_route_refusal_raised_by_execute_is_named_not_ambiguous(project_tmp) -> None:
    """MASKFREE N2: a capacity-one plan refusal settles under its name at G34, not G14."""

    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(store, "auto-route-refusal", "route0", candidate_review_mode="automatic")
    refusal = CapacityOneRouteRefusalError("route0", "labelled test plan")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", _refusing(refusal, calls), lambda: None),),
        settings=automatic_settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY
    assert disposition(store, job.job_id)["gate_id"] == "G34"
    assert calls == ["route0"]

    human = queue_candidate(store, "human-route-refusal", "route0")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", _refusing(refusal, []), lambda: None),),
        settings=settings("route0"),
    )
    settled = await coordinator.run_until_pause(human.job_id, expected_etag=human.etag)
    assert settled.state is CorrectionJobState.NEEDS_REVIEW
    assert settled.reason_code == CAPACITY_ONE_ROUTE_EDITOR_PLACED_ONLY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_type", [OpenAIVerifierSlotRefusalError, GeminiVerifierSlotRefusalError]
)
async def test_a_verifier_slot_refusal_settles_as_a_known_route_refusal(
    project_tmp, error_type: type[CandidateRouteRefusalError]
) -> None:
    """Edf1008b F1: a pre-edit slot refusal sent nothing, so it is never an ambiguous outcome."""

    store = job_store(project_tmp)
    calls: list[str] = []
    refusal = error_type(f"{VERIFIER_SLOT_UNAVAILABLE}:window_exhausted")
    job = queue_candidate(store, "auto-slot-refusal", "route0", candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", _refusing(refusal, calls), lambda: None),),
        settings=automatic_settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == VERIFIER_SLOT_UNAVAILABLE
    assert final.reason_code != "candidate_outcome_ambiguous"
    assert disposition(store, job.job_id)["gate_id"] == "G34"
    assert calls == ["route0"]

    human = queue_candidate(store, "human-slot-refusal", "route0")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", _refusing(refusal, []), lambda: None),),
        settings=settings("route0"),
    )
    settled = await coordinator.run_until_pause(human.job_id, expected_etag=human.etag)
    assert settled.state is CorrectionJobState.NEEDS_REVIEW
    assert settled.reason_code == VERIFIER_SLOT_UNAVAILABLE


@pytest.mark.asyncio
async def test_a_route_refusal_with_an_unlisted_code_stays_ambiguous(project_tmp) -> None:
    """Fail closed: only an allowlisted route-eligibility code is recorded as a refusal."""

    store = job_store(project_tmp)
    job = queue_candidate(store, "auto-forged-refusal", "route0", candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", _refusing(_ForgedRouteRefusalError(), []), lambda: None),),
        settings=automatic_settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_outcome_ambiguous"
    assert disposition(store, job.job_id)["gate_id"] == "G14"


@pytest.mark.asyncio
async def test_missing_route_authorization_fails_instead_of_waiting(project_tmp) -> None:
    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(store, "auto-unauthorized", "other", candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("flux", behaviour("passed", calls), lambda: None),),
        settings=automatic_settings("flux"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_route_authorization_required"
    assert calls == []


@pytest.mark.asyncio
async def test_probe_and_unsupported_gates_end_failed_with_their_codes(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-unsupported", ("unsupported",))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_routes_exhausted"
    assert calls == []

    probing = queue_candidate(store, "auto-probe", "route0", candidate_review_mode="automatic")

    def broken(_job_id: str) -> bool:
        raise RuntimeError("labelled injected probe failure")

    coordinator = CandidateCoordinator(
        store=store,
        routes=(replace(route("route0", behaviour("passed", []), lambda: None), supports=broken),),
        settings=automatic_settings("route0"),
    )
    probed = await coordinator.run_until_pause(probing.job_id, expected_etag=probing.etag)
    assert probed.state is CorrectionJobState.FAILED
    assert probed.reason_code == "candidate_support_probe_failed"


@pytest.mark.asyncio
async def test_failed_cleanup_never_returns_the_candidate_as_a_pass(project_tmp) -> None:
    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(store, "auto-cleanup", "route0", candidate_review_mode="automatic")

    def broken_cleanup() -> None:
        raise RuntimeError("labelled injected cleanup failure")

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", behaviour("passed", calls), broken_cleanup),),
        settings=automatic_settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_cleanup_failed"
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_technical_rejection_advances_then_a_later_route_may_pass(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-technical", ("technical_failure", "passed"))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED
    assert calls == ["route0", "route1"]


@pytest.mark.asyncio
async def test_only_technical_failures_end_failed_without_a_candidate(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, _ = build(store, "auto-technical-only", ("technical_failure",))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_routes_exhausted"
    assert disposition(store, job.job_id)["delivered_candidate"] is None


@pytest.mark.asyncio
async def test_add_plan_candidate_ends_unverified_never_passed(project_tmp) -> None:
    """R-163 (202d): an ADD candidate without a human final count is unverified."""

    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(
        store,
        "auto-add",
        "route0",
        authorization_payload=_authorization_payload("route0", "add"),
        candidate_review_mode="automatic",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", behaviour("passed", calls), lambda: None),),
        settings=automatic_settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    assert disposition(store, job.job_id)["passed_automated_checks"] is False


@pytest.mark.parametrize(
    ("automatic_global_pass", "bound_evidence", "state", "reason"),
    [
        (None, False, CorrectionJobState.FAILED, "global_structure_evidence_unbound"),
        (
            "completed_unverified_only",
            True,
            CorrectionJobState.COMPLETED_UNVERIFIED,
            "global_structure_check_unqualified",
        ),
        (None, True, CorrectionJobState.COMPLETED_UNVERIFIED, "global_structure_check_unqualified"),
        (
            "structure_verified",
            True,
            CorrectionJobState.COMPLETED,
            "candidate_accepted_automatically",
        ),
        (
            "structure_verified",
            False,
            CorrectionJobState.FAILED,
            "global_structure_evidence_unbound",
        ),
    ],
)
@pytest.mark.asyncio
async def test_global_edit_passes_only_with_bound_structure_and_a_qualified_check(
    project_tmp, monkeypatch, automatic_global_pass, bound_evidence, state, reason
) -> None:
    """A5/R-028/R-186 (PM rule 5): no calibrated metric set means unverified, not passed."""

    monkeypatch.setattr(
        CandidateCoordinator,
        "_has_automatic_global_evidence",
        lambda *_args, **_kwargs: bound_evidence,
    )
    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(
        store,
        "auto-global",
        "route0",
        authorization_payload=_authorization_payload("route0", "global", region_kind="global"),
        candidate_review_mode="automatic",
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", behaviour("passed", calls), lambda: None),),
        settings=automatic_settings("route0", automatic_global_pass=automatic_global_pass),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is state
    assert final.reason_code == reason
    if state is CorrectionJobState.COMPLETED:
        assert disposition(store, job.job_id)["passed_automated_checks"] is True
    elif state is CorrectionJobState.COMPLETED_UNVERIFIED:
        recorded = disposition(store, job.job_id)
        assert recorded["passed_automated_checks"] is False
        # G20: an unqualified global structure check is never recorded as a pass.
        assert recorded["gate_id"] == "G20"
        assert recorded["outcome"] != "passed_automated_checks"


@pytest.mark.asyncio
async def test_relation_candidate_is_delivered_unverified_never_passed(project_tmp) -> None:
    """G16: no relation attestation is minted, so a relation candidate is unverified."""

    from test_relation_envelope import assemble, base_case

    store = job_store(project_tmp)
    job = queue_candidate(store, "auto-relation", "route0", candidate_review_mode="automatic")
    (evidence,) = assemble(base_case().request).relation_envelopes

    def execute(context: CandidateExecutionContext) -> Any:
        base = passed_result(context.job_id)
        return base.model_copy(update={"relation_envelopes": (evidence,)})

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", execute, lambda: None),),
        settings=automatic_settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "relation_candidate_review_required"
    assert disposition(store, job.job_id)["gate_id"] == "G16"
    assert disposition(store, job.job_id)["passed_automated_checks"] is False


@pytest.mark.asyncio
async def test_empty_mask_no_op_fails_closed_without_a_candidate(project_tmp) -> None:
    """G24: a verified empty reviewed mask is a no-op, never delivered as an edit."""

    from test_composite_pipeline import _direct, _instruction_only_work, _mask, _strategy

    work = _instruction_only_work().model_copy(
        update={"diagnostic_support_mask_png": _mask((0, 0, 0, 0))}
    )
    no_op, editor = _direct(_strategy(), work)
    result = _with_job(no_op, "auto-empty-composite")
    store = job_store(project_tmp)
    selected = replace(composite_route(lambda _ctx: result), capability_id="sdxl-capability")
    job = queue_candidate(store, result.job_id, candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store, routes=(selected,), settings=automatic_settings("sdxl")
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_support_mask_empty"
    assert editor.calls == 0
    assert disposition(store, job.job_id)["gate_id"] == "G24"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["record", "composite_artifact"])
async def test_composite_evidence_unbound_is_a_hard_refusal(
    project_tmp, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """G15/G21 (pixel integrity): unbound composite evidence never returns a candidate."""

    from test_support_assembly import SOURCE

    result = composite_result("auto-store-failure")
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(
        store,
        result.job_id,
        capability_id=selected.capability_id,
        candidate_review_mode="automatic",
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    if failure == "record":

        def record_failure(_record: Any) -> None:
            raise CorrectionJobLimitError("test-owned store failure")

        monkeypatch.setattr(store, "record_candidate", record_failure)
    else:
        original_add = store.add_artifact

        def artifact_failure(job_id: str, kind: Any, media_type: str, data: bytes, **kw: Any):
            if kind is CorrectionArtifactKind.COMPOSITE_CANDIDATE:
                raise OSError("test-owned store failure")
            return original_add(job_id, kind, media_type, data, **kw)

        monkeypatch.setattr(store, "add_artifact", artifact_failure)
    coordinator = CandidateCoordinator(
        store=store, routes=(selected,), settings=automatic_settings("sdxl")
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "composite_evidence_unbound"
    assert store.candidates_for_job(job.job_id) == ()
    # G15 is durable: the refusal is recorded as a non-pass disposition with no delivery.
    recorded = disposition(store, job.job_id)
    assert recorded["gate_id"] == "G15"
    assert recorded["passed_automated_checks"] is False
    assert recorded["delivered_candidate"] is None


@pytest.mark.asyncio
async def test_unprovable_composite_evidence_is_a_durable_g21_hard_refusal(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G21: a composite whose evidence cannot be proven is never delivered; the raw candidate is."""

    from test_support_assembly import SOURCE

    result = composite_result("auto-g21")
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(
        store,
        result.job_id,
        capability_id=selected.capability_id,
        candidate_review_mode="automatic",
    )
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    for name in ("_has_automatic_composite_evidence", "_has_automatic_global_evidence"):
        monkeypatch.setattr(CandidateCoordinator, name, lambda *_a, **_k: False)
    coordinator = CandidateCoordinator(
        store=store, routes=(selected,), settings=automatic_settings("sdxl")
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "composite_evidence_unbound"
    recorded = disposition(store, job.job_id)
    assert recorded["gate_id"] == "G21" and recorded["passed_automated_checks"] is False
    assert recorded["delivered_candidate"] is not None
    assert not {"needs_review", "awaiting_candidate_review"} & set(
        visited_states(store, job.job_id)
    )


@pytest.mark.asyncio
async def test_global_candidate_that_needs_review_is_never_a_pass_gate_g18(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G18: a global candidate that did not pass its structure check ends unverified or failed."""

    monkeypatch.setattr(
        CandidateCoordinator, "_has_automatic_global_evidence", lambda *_a, **_k: True
    )
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        "auto-g18",
        "route0",
        authorization_payload=_authorization_payload("route0", "global", region_kind="global"),
        candidate_review_mode="automatic",
    )

    def execute(context: CandidateExecutionContext) -> Any:
        base = passed_result(context.job_id)
        reasons = ("global_structure_not_passed",)
        return base.model_copy(
            update={"status": PipelineStatus.NEEDS_REVIEW, "reason_codes": reasons}
        )

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", execute, lambda: None),),
        settings=automatic_settings("route0", automatic_global_pass="structure_verified"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state in {CorrectionJobState.COMPLETED_UNVERIFIED, CorrectionJobState.FAILED}
    recorded = disposition(store, job.job_id)
    assert recorded["gate_id"] == "G18" and recorded["passed_automated_checks"] is False
    assert not {"needs_review", "awaiting_candidate_review"} & set(
        visited_states(store, job.job_id)
    )


@pytest.mark.asyncio
async def test_routes_exhausted_before_any_attempt_fail_with_gate_g10(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G10: no eligible route at start is a terminal failure, never a wait for a person."""

    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-no-routes", ("passed",))
    monkeypatch.setattr(coordinator, "_eligible_routes", lambda _job_id: ())
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_routes_exhausted"
    assert calls == []
    recorded = disposition(store, job.job_id)
    assert recorded["gate_id"] == "G10" and recorded["delivered_candidate"] is None
    assert not {"needs_review", "awaiting_candidate_review"} & set(
        visited_states(store, job.job_id)
    )


def test_invalid_global_pass_setting_is_refused() -> None:
    with pytest.raises(ValueError, match="automatic global pass"):
        automatic_settings("route0", automatic_global_pass="always")


@pytest.mark.asyncio
async def test_cancellation_and_deadline_keep_their_terminal_states(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "auto-cancel", ("passed",))
    cancelling = store.request_cancel(job.job_id, expected_etag=job.etag)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=cancelling.etag)
    assert final.state is CorrectionJobState.CANCELLED
    assert calls == []


@pytest.mark.parametrize("mode", [None, "always_review", "policy_selectable"])
@pytest.mark.asyncio
async def test_other_modes_still_pause_for_a_human(project_tmp, mode) -> None:
    """Regression: always_review, policy_selectable and legacy rows are unchanged."""

    store = job_store(project_tmp)
    calls: list[str] = []
    job = queue_candidate(store, "human-mode", "route0", candidate_review_mode=mode)
    review_mode = CandidateReviewMode.AUTOMATIC if mode is None else CandidateReviewMode(mode)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("route0", behaviour("not_completed", calls), lambda: None),),
        settings=settings("route0", review_mode=review_mode),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert paused.reason_code == "candidate_review_required"
    assert not [
        kind
        for kind in reports_of(store, job.job_id)
        if kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
    ]
    decided = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    assert decided.state is not CorrectionJobState.COMPLETED_UNVERIFIED


KINDS = ("passed", "not_completed", "violated", "technical_failure", "raises", "unsupported")
_COUNTER = itertools.count()


@hypothesis_settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(kinds=st.lists(st.sampled_from(KINDS), min_size=1, max_size=3))
def test_property_no_automatic_run_needs_a_human_or_carries_a_false_pass(
    project_tmp, kinds
) -> None:
    """No terminal or resting state needs a human; unverified never carries a pass."""

    store = job_store(project_tmp)
    job_id = f"auto-prop-{next(_COUNTER)}"
    job, coordinator, calls = build(store, job_id, tuple(kinds))
    final = asyncio.run(coordinator.run_until_pause(job.job_id, expected_etag=job.etag))
    assert final.state in AUTOMATIC_ENDS and final.state not in HUMAN_STATES
    # Plan review is the fixture's own setup step; every later human state is forbidden.
    later_human = {state.value for state in HUMAN_STATES} - {"awaiting_plan_review"}
    assert not later_human & set(visited_states(store, job_id))
    assert len(calls) == len(set(calls)), "a route was dispatched twice"
    records = store.candidates_for_job(job_id)
    dispositions = [
        json.loads(store.read_artifact(item.artifact_id))
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
    ]
    if final.state is CorrectionJobState.COMPLETED:
        assert kinds[final.candidate_index] == "passed"
        assert [item["passed_automated_checks"] for item in dispositions] == [True]
    else:
        assert all(item["passed_automated_checks"] is False for item in dispositions)
    if final.state is CorrectionJobState.COMPLETED_UNVERIFIED:
        (record,) = dispositions
        delivered = next(item for item in records if item.ordinal == final.candidate_index)
        assert delivered.reviewable and delivered.production_eligible
        assert record["delivered_candidate"]["ordinal"] == final.candidate_index
        assert record["terminal_state"] == "completed_unverified"


@hypothesis_settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(authorized=st.lists(st.booleans(), min_size=1, max_size=3))
def test_property_only_authorized_routes_are_ever_dispatched(project_tmp, authorized) -> None:
    """Authorization scope: a route outside the registered set never runs (R-074, D-A1)."""

    store = job_store(project_tmp)
    job_id = f"auto-scope-{next(_COUNTER)}"
    names = tuple(f"route{index}" for index in range(len(authorized)))
    granted = tuple(name for name, flag in zip(names, authorized, strict=True) if flag)
    calls: list[str] = []
    job = queue_candidate(
        store, job_id, *(granted or ("unrelated",)), candidate_review_mode="automatic"
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=tuple(
            route(name, behaviour("not_completed", calls), lambda: None) for name in names
        ),
        settings=automatic_settings(*names),
    )
    final = asyncio.run(coordinator.run_until_pause(job.job_id, expected_etag=job.etag))
    assert set(calls) <= set(granted)
    # The run stops at the first route without an authorization: dispatch is a prefix.
    first_missing = next((index for index, flag in enumerate(authorized) if not flag), None)
    expected = names if first_missing is None else names[:first_missing]
    assert tuple(calls) == expected
    assert final.state in AUTOMATIC_ENDS
    if first_missing is not None:
        assert final.state in {CorrectionJobState.FAILED, CorrectionJobState.COMPLETED_UNVERIFIED}
        assert final.reason_code == "candidate_route_authorization_required"
