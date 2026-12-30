"""a2 CPU regressions; image judges are labelled doubles, stores are real unless stated."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_global_structure import comparison
from test_result_gate import gate, visual_report

from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.result_gate import (
    FinalResultStatus,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.structural_verification import StructuralVerdict, evaluate_global_structure
from image_correction.technical_verifier import TechnicalOutcome


@pytest.mark.parametrize("profile", ["semantic", "pixel_exact"])
@pytest.mark.parametrize("explicit", [None, "semantic", "pixel_exact"])
@pytest.mark.parametrize("schema", ["0.5", "0.6"])
@pytest.mark.asyncio
async def test_a2_preservation_admission_controls_execution_and_records_source(
    project_tmp: Path,
    profile: str,
    explicit: str | None,
    schema: str,
) -> None:
    from test_correction_runtime import composed_runtime, png_bytes, request

    from image_correction.contracts import CorrectionRequestV06
    from image_correction.correction_jobs_api import CorrectionJobReceipt

    runtime = composed_runtime(project_tmp)
    try:
        runtime._settings = replace(runtime._settings, preservation_mode=profile)
        source = png_bytes()
        from image_correction.contracts import CorrectionRequest

        incoming: CorrectionRequest | CorrectionRequestV06 = request(source)
        if explicit is not None:
            incoming = incoming.model_copy(
                update={
                    "policy": incoming.policy.model_copy(update={"preservation_mode": explicit})
                }
            )
        if schema == "0.6":
            data = incoming.model_dump(mode="python")
            from test_reference_pipeline import _request as wire_request

            evidence = cast(dict[str, Any], wire_request(schema="0.6")["prompt_evidence"])
            evidence["original"]["sha256"] = hashlib.sha256(
                incoming.original_prompt.encode()
            ).hexdigest()
            data.update(schema_version="0.6", prompt_evidence=evidence, reference_bundle=None)
            # Preserve the actual wire omission after model_dump.
            if explicit is None:
                data["policy"].pop("preservation_mode")
            incoming = CorrectionRequestV06.model_validate(data)
        submission = runtime.submit(
            incoming,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="a2-submit",
            evaluated_at=datetime.now(UTC),
        )
        effective = profile if explicit is None else explicit
        mode_source = "deployment_default" if explicit is None else "request"
        assert submission.planning_request.policy.preservation_mode == effective
        loaded = runtime.load_request_assets(
            "runtime-job", cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        assert loaded.request.policy.preservation_mode == effective
        recovered = runtime.recover_submission("runtime-job", evaluated_at=datetime.now(UTC))
        assert recovered.planning_request.policy.preservation_mode == effective
        assert recovered.job.effective_preservation_mode == effective
        assert recovered.job.preservation_mode_source == mode_source
        assert recovered.job.candidate_review_mode == runtime._candidates.review_mode.value
        records = runtime.store.artifacts_for_job("runtime-job")
        stored = next(item for item in records if item.kind is CorrectionArtifactKind.REQUEST)
        assert (
            json.loads(runtime.store.read_artifact(stored.artifact_id))["policy"][
                "preservation_mode"
            ]
            == effective
        )
        # Exercise the real mode-dependent exact-pixel gate using the admitted policy.
        decision = apply_result_gate(
            gate(visual_report(), preservation_mode=loaded.request.policy.preservation_mode)
        )
        assert decision.status is (
            FinalResultStatus.PASSED_AUTOMATED_CHECKS
            if effective == "semantic"
            else FinalResultStatus.UNSUPPORTED
        )
        # The result receipt exposes the durable mode/source rather than a source default.
        receipt = CorrectionJobReceipt(
            job_id=recovered.job.job_id,
            state=recovered.job.state.value,
            reason_code=None,
            candidate_index=0,
            cancel_requested=False,
            etag=recovered.job.etag,
            version=recovered.job.version,
            effective_preservation_mode=recovered.job.effective_preservation_mode,
            preservation_mode_source=recovered.job.preservation_mode_source,
        )
        assert receipt.effective_preservation_mode == effective
        assert receipt.preservation_mode_source == mode_source
        repeat = runtime.submit(
            incoming,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="a2-submit",
            evaluated_at=datetime.now(UTC),
        )
        assert not repeat.created and repeat.job == recovered.job
    finally:
        await runtime.close()


@pytest.mark.parametrize("bad", [None, False, "SEMANTIC", "pixel-exact"])
def test_a2_runtime_settings_refuse_invalid_preservation(bad: object) -> None:
    from test_correction_runtime import runtime_settings

    with pytest.raises(ValueError, match="preservation"):
        replace(runtime_settings(), preservation_mode=bad)


@pytest.mark.parametrize(
    "objects,reason",
    [
        ([], "global_structure_inventory_empty"),
        (
            [
                {
                    "object_id": "candidate-only",
                    "description": "No protected source entity",
                    "source_count": 0,
                    "candidate_count": 1,
                }
            ],
            "global_structure_protected_entities_missing",
        ),
    ],
)
def test_a2_vacuous_inventory_or_identity_is_unverified(
    objects: list[dict[str, Any]], reason: str
) -> None:
    evidence = comparison(objects=objects)
    verdict = evaluate_global_structure(evidence)
    assert verdict.verdict is StructuralVerdict.UNVERIFIED
    assert verdict.reason_code == reason
    report = visual_report()
    report = report.model_copy(
        update={"payload": report.payload.model_copy(update={"structural_comparison": evidence})}
    )
    decision = apply_result_gate(gate(report, require_global_structure=True))
    assert decision.status is FinalResultStatus.NEEDS_REVIEW
    assert decision.reason_codes == ("all_automated_checks_passed", reason)


def _table_input(base: str, structure: str) -> ResultGateInput:
    report = visual_report(uncertainties=("Unresolved detail",) if base == "review" else ())
    evidence = (
        comparison()
        if structure == "unchanged"
        else comparison(layout="failed")
        if structure == "changed"
        else None
    )
    report = report.model_copy(
        update={"payload": report.payload.model_copy(update={"structural_comparison": evidence})}
    )
    value = cast(ResultGateInput, gate(report, require_global_structure=True))
    if base in {"technical_review", "not_completed", "failed"}:
        assert value.technical_report is not None
        outcome = {
            "technical_review": TechnicalOutcome.NEEDS_REVIEW,
            "not_completed": TechnicalOutcome.NOT_COMPLETED,
            "failed": TechnicalOutcome.FAILED,
        }[base]
        value = value.model_copy(
            update={
                "technical_report": value.technical_report.model_copy(update={"outcome": outcome})
            }
        )
    elif base == "unsupported":
        value = value.model_copy(update={"preservation_mode": "pixel_exact"})
    return value


@pytest.mark.parametrize(
    "base", ["passed", "review", "technical_review", "not_completed", "failed", "unsupported"]
)
@pytest.mark.parametrize("structure", ["unchanged", "changed", "unverified"])
def test_a2_gate_table(base: str, structure: str) -> None:
    value = _table_input(base, structure)
    plain = apply_result_gate(value.model_copy(update={"require_global_structure": False}))
    result = apply_result_gate(value)
    statuses = {
        "passed": FinalResultStatus.PASSED_AUTOMATED_CHECKS,
        "review": FinalResultStatus.NEEDS_REVIEW,
        "technical_review": FinalResultStatus.NEEDS_REVIEW,
        "not_completed": FinalResultStatus.NOT_COMPLETED,
        "failed": FinalResultStatus.FAILED,
        "unsupported": FinalResultStatus.UNSUPPORTED,
    }
    expected = statuses[base]
    reasons = plain.reason_codes
    if base in {"passed", "review", "technical_review"} and structure != "unchanged":
        expected = (
            FinalResultStatus.NOT_COMPLETED
            if structure == "changed" and base != "technical_review"
            else FinalResultStatus.NEEDS_REVIEW
        )
        reason = (
            "global_structure_layout_changed"
            if structure == "changed"
            else "global_structure_evidence_missing"
        )
        reasons = tuple(dict.fromkeys((*reasons, reason)))
    assert result.status is expected
    assert result.reason_codes == reasons


@pytest.mark.parametrize(
    "cause,reason",
    [
        ("technical", "technical_evidence_unresolved"),
        ("missing_visual", "visual_verification_missing"),
        ("mandatory", "mandatory_requirement_unverifiable"),
        ("preservation", "mandatory_preservation_unverifiable"),
        ("optional", "optional_check_unresolved"),
        ("uncertainty", "verifier_uncertainty"),
        ("new_issue", "uncertain_new_issue"),
        ("trust", "visual_evidence_not_trusted"),
    ],
)
@pytest.mark.parametrize("structure", ["unchanged", "changed", "unverified"])
def test_a2_each_base_review_reason_survives_structure(
    cause: str, reason: str, structure: str
) -> None:
    kwargs = cast(
        dict[str, Any],
        {
            "mandatory": {"mandatory_status": "unverifiable"},
            "preservation": {"preservation_status": "unverifiable"},
            "optional": {"optional_status": "violated"},
            "uncertainty": {"uncertainties": ("Unknown detail",)},
            "new_issue": {"severity": "uncertain"},
            "trust": {"same_model": True},
        }.get(cause, {}),
    )
    report = visual_report(**kwargs)
    evidence = (
        comparison()
        if structure == "unchanged"
        else comparison(layout="failed")
        if structure == "changed"
        else None
    )
    report = report.model_copy(
        update={"payload": report.payload.model_copy(update={"structural_comparison": evidence})}
    )
    value = gate(None if cause == "missing_visual" else report, require_global_structure=True)
    if cause == "technical":
        assert value.technical_report is not None
        value = value.model_copy(
            update={
                "technical_report": value.technical_report.model_copy(
                    update={"outcome": TechnicalOutcome.NEEDS_REVIEW}
                )
            }
        )
    # The base decision: structure not required and no comparison present (a present
    # comparison that reports a change is never ignored, even unrequired).
    plain_input = value.model_copy(update={"require_global_structure": False})
    if plain_input.visual_report is not None:
        stripped = plain_input.visual_report.payload.model_copy(
            update={"structural_comparison": None}
        )
        plain_input = plain_input.model_copy(
            update={
                "visual_report": plain_input.visual_report.model_copy(update={"payload": stripped})
            }
        )
    plain = apply_result_gate(plain_input)
    assert plain.status is FinalResultStatus.NEEDS_REVIEW and reason in plain.reason_codes
    result = apply_result_gate(value)
    assert result.reason_codes[: len(plain.reason_codes)] == plain.reason_codes
    assert len(result.reason_codes) == len(set(result.reason_codes))
    assert result.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS


@given(st.sampled_from(["passed", "review", "technical_review"]))
def test_a2_gate_evidence_monotonicity(base: str) -> None:
    stronger = apply_result_gate(_table_input(base, "unchanged"))
    weaker = apply_result_gate(_table_input(base, "unverified"))
    assert weaker.status is FinalResultStatus.NEEDS_REVIEW
    assert stronger.status in {
        FinalResultStatus.NEEDS_REVIEW,
        FinalResultStatus.PASSED_AUTOMATED_CHECKS,
    }


@pytest.mark.parametrize("mode", ["automatic", "always_review"])
@pytest.mark.parametrize("structure", ["unchanged", "missing", "lost"])
@pytest.mark.parametrize(
    "base_review,technical_review", [(False, False), (True, False), (False, True)]
)
@pytest.mark.asyncio
async def test_a2_coordinator_table_both_modes(
    tmp_path: Path, mode: str, structure: str, base_review: bool, technical_review: bool
) -> None:
    from test_semantic_default import (
        test_r8_automatic_global_completes_through_durable_registry as exercise,
    )

    if technical_review:
        expected = "needs_review"
    elif structure == "lost":
        expected = "awaiting_candidate_review"
    elif structure == "missing" or base_review:
        expected = "completed_unverified" if mode == "automatic" else "needs_review"
    else:
        expected = "completed" if mode == "automatic" else "awaiting_candidate_review"
    await exercise(
        tmp_path,
        True,
        structure,
        expected,
        review_mode=mode,
        base_review=base_review,
        technical_review=technical_review,
    )


@pytest.mark.parametrize("eligible,evaluation", [(False, False), (False, True)])
@pytest.mark.asyncio
async def test_a2_unverified_route_eligibility_is_required(
    tmp_path: Path, eligible: bool, evaluation: bool
) -> None:
    from test_semantic_default import (
        test_r8_automatic_global_completes_through_durable_registry as exercise,
    )

    await exercise(
        tmp_path,
        True,
        "missing",
        "needs_review",
        production_eligible=eligible,
        evaluation_only=evaluation,
    )


@pytest.mark.parametrize(
    "unreadable",
    [
        b"{",
        b"null",
        b"{}",
        b'{"support_request":null}',
        b'{"support_request":1,"support_request":2}',
    ],
)
def test_a2_unreadable_stored_plan_requires_global_structure(
    project_tmp: Path, unreadable: bytes
) -> None:
    from test_candidate_coordinator import (
        job_store,
        passed_result,
        queue_candidate,
        route,
        settings,
    )

    from image_correction.candidate_coordinator import CandidateCoordinator

    store = job_store(project_tmp)
    queue_candidate(store, "job-1", authorization_payload=unreadable)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda ctx: passed_result(), lambda: None),),
        settings=settings("sdxl"),
    )
    assert coordinator._requires_global_structure("job-1", "sdxl") is True
    assert coordinator._requires_final_count("job-1", "sdxl") is True


@pytest.mark.parametrize("mode", ["automatic", "always_review"])
@pytest.mark.parametrize("pause", ["add", "relation"])
@pytest.mark.asyncio
async def test_a2_real_stored_mixed_global_add_and_relation_pause_first(
    project_tmp: Path, mode: str, pause: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_candidate_coordinator import job_store, queue_candidate, route, settings
    from test_composite_pipeline import _compose

    from image_correction.candidate_coordinator import (
        PLACEMENT_FINAL_COUNT_REQUIRED,
        RELATION_CANDIDATE_REVIEW_REQUIRED,
        CandidateCoordinator,
        CandidateReviewMode,
    )
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION

    store = job_store(project_tmp)
    from test_support_assembly import PROMPT, _request

    from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
    from image_correction.placement_authority import payload_edit_facts, plan_content

    global_support = _request("global")
    add_support = _request("placement")
    plan = global_support.reviewed_plan.plan.model_dump(mode="json")
    addition = add_support.reviewed_plan.plan.model_dump(mode="json")
    addition["requirements"][0]["id"] = "q-add"
    addition["edits"][0]["id"] = "ed-add"
    addition["edits"][0]["requirement_ids"] = ["q-add"]
    plan["requirements"].extend(addition["requirements"])
    plan["entities"].extend(addition["entities"])
    plan["regions"].extend(addition["regions"])
    plan["edits"].extend(addition["edits"])
    policy = add_support.policy.model_copy(update={"allow_global_edit": True})
    validated = AuditPlan.validate_payload(
        plan, context=AuditPlanValidationContext(original_prompt=PROMPT, policy=policy)
    )
    plan = validated.model_dump(mode="json")
    facts = payload_edit_facts(plan)
    assert [item.operation for item in facts] == ["global", "add"]
    assert plan_content(facts) == "introduces"
    assert (
        plan_content(payload_edit_facts(global_support.reviewed_plan.plan.model_dump(mode="json")))
        == "ordinary"
    )
    # Complete validated plan bytes in a real stored authorization envelope. Only the
    # unrelated envelope fields and the candidate judge are labelled fixture doubles.
    payload = json.dumps({"support_request": {"reviewed_plan": {"plan": plan}}}).encode()
    binding, _, visual = _compose(NATIVE_ONLY_PRESERVATION, kind="global")
    visual.structure = None
    result = binding.runner(binding.work)
    assert result.status.value == "needs_review"
    if pause == "relation":
        # Labelled relation-envelope evidence double; this test isolates pause ordering.
        result = result.model_copy(update={"relation_envelopes": (object(),)})
    job = queue_candidate(
        store, "job-1", capability_id=result.replay_key.capability_id, authorization_payload=payload
    )
    active = replace(
        route("sdxl", lambda ctx: result, lambda: None),
        capability_id=result.replay_key.capability_id,
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(active,),
        settings=replace(
            settings("sdxl", review_mode=CandidateReviewMode(mode)), allow_global_edit=True
        ),
    )
    if pause == "relation":
        # Keep typed persistence independent of the ordering probe's envelope double.
        original = coordinator._persist_candidate
        monkeypatch.setattr(
            coordinator,
            "_persist_candidate",
            lambda r, n, value: original(r, n, value.model_copy(update={"relation_envelopes": ()})),
        )
    assert coordinator._requires_final_count("job-1", "sdxl") is True
    terminal = await coordinator.run_until_pause("job-1", expected_etag=job.etag)
    assert terminal.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert terminal.reason_code == (
        PLACEMENT_FINAL_COUNT_REQUIRED if pause == "add" else RELATION_CANDIDATE_REVIEW_REQUIRED
    )


def test_a2_wp8_unverified_is_terminal_and_nonpass() -> None:
    from image_correction.wp8_contracts import (
        CANDIDATE_STABLE_STATES,
        TERMINAL_STATES,
        Outcome,
        outcome_for_state,
    )

    assert "completed_unverified" in TERMINAL_STATES & CANDIDATE_STABLE_STATES
    assert outcome_for_state("completed_unverified", None) is Outcome.REVIEW


@pytest.mark.parametrize(
    "completion", [CorrectionJobState.COMPLETED, CorrectionJobState.COMPLETED_UNVERIFIED]
)
@pytest.mark.asyncio
async def test_a2_placement_both_completions_require_final_count_proof(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    completion: CorrectionJobState,
) -> None:
    from test_reviewed_placement import integrated, packet

    from image_correction.correction_jobs import CorrectionJobConflictError
    from image_correction.correction_review_operator import (
        PlacementDecisionResult,
        fork_reviewed_child,
    )

    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:
        decision = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert isinstance(decision, PlacementDecisionResult) and decision.child_job_id is not None
        child = composition.runtime.store.get_job(decision.child_job_id)
        assert child is not None
        store = composition.runtime.store
        running = store.transition(
            child.job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=child.etag
        )
        original = store._read_artifact
        # Labelled corrupt durable proof read: all dispatch/claim checks still succeed.
        lineage = next(
            record
            for record in store.artifacts_for_job(child.job_id)
            if record.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )

        def corrupted(connection: Any, artifact_id: str, *, max_bytes: int | None = None) -> bytes:
            return (
                b"{}"
                if artifact_id == lineage.artifact_id
                else original(connection, artifact_id, max_bytes=max_bytes)
            )

        monkeypatch.setattr(store, "_read_artifact", corrupted)
        with pytest.raises(CorrectionJobConflictError, match="placement completion lacks"):
            store.transition(child.job_id, completion, expected_etag=running.etag)
        still_running = store.get_job(child.job_id)
        assert (
            still_running is not None
            and still_running.state is CorrectionJobState.CANDIDATE_RUNNING
        )
        assert not calls
    finally:
        await composition.runtime.close()


@pytest.mark.parametrize("effective", ["semantic", "pixel_exact"])
@pytest.mark.parametrize("mode_source", ["request", "deployment_default"])
@pytest.mark.asyncio
async def test_a2_result_records_durable_preservation_choice(
    project_tmp: Path, effective: str, mode_source: str
) -> None:
    from test_candidate_coordinator import (
        job_store,
        passed_result,
        queue_candidate,
        route,
        settings,
    )

    from image_correction.candidate_coordinator import CandidateCoordinator

    store = job_store(project_tmp)
    job = queue_candidate(
        store, "job-1", effective_preservation_mode=effective, preservation_mode_source=mode_source
    )
    candidate = passed_result().model_copy(
        update={
            "effective_preservation_mode": "pixel_exact" if effective == "semantic" else "semantic",
            "preservation_mode_source": "request"
            if mode_source == "deployment_default"
            else "deployment_default",
        }
    )
    coordinator = CandidateCoordinator(
        store=store,
        # A certified route, so the pixel_exact job is eligible for it and runs (a route
        # without the capability is skipped before any editor call).
        routes=(
            replace(route("sdxl", lambda ctx: candidate, lambda: None), supports_pixel_exact=True),
        ),
        settings=settings("sdxl"),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert (
        paused.effective_preservation_mode == effective
        and paused.preservation_mode_source == mode_source
    )
    record = store.candidates_for_job(job.job_id)[0]
    saved = json.loads(store.read_artifact(record.result_artifact_id))
    assert saved["effective_preservation_mode"] == effective
    assert saved["preservation_mode_source"] == mode_source


def test_a2_schema_eight_migrates_without_rebinding_historical_job(project_tmp: Path) -> None:
    import sqlite3
    from contextlib import closing

    from test_correction_jobs import create_job, store

    original = store(project_tmp, database_name="a2-migration.sqlite3")
    job = create_job(original, "legacy-job")
    with closing(sqlite3.connect(original.database_path)) as connection, connection:
        connection.execute("ALTER TABLE correction_jobs DROP COLUMN effective_preservation_mode")
        connection.execute("ALTER TABLE correction_jobs DROP COLUMN preservation_mode_source")
        connection.execute("ALTER TABLE correction_jobs DROP COLUMN candidate_review_mode")
        connection.execute("UPDATE correction_store_meta SET schema_version = 8")
    migrated = store(project_tmp, database_name="a2-migration.sqlite3")
    assert migrated.get_job("legacy-job") == job
    assert job.effective_preservation_mode is None and job.preservation_mode_source is None
    with closing(sqlite3.connect(migrated.database_path)) as connection:
        assert (
            connection.execute("SELECT schema_version FROM correction_store_meta").fetchone()[0]
            == 10
        )


@pytest.mark.parametrize(
    "effective,mode_source",
    [("SEMANTIC", "request"), ("semantic", None), (None, "request"), ("semantic", "source")],
)
def test_a2_store_refuses_invalid_or_unpaired_mode_provenance(
    project_tmp: Path, effective: str | None, mode_source: str | None
) -> None:
    from test_candidate_coordinator import job_store, queue_candidate

    with pytest.raises(ValueError, match="preservation"):
        queue_candidate(
            job_store(project_tmp),
            "job-1",
            effective_preservation_mode=effective,
            preservation_mode_source=mode_source,
        )


def test_a2_evaluation_route_cannot_claim_production() -> None:
    from test_candidate_coordinator import passed_result, route

    with pytest.raises(ValueError, match="evaluation-only"):
        replace(
            route("sdxl", lambda ctx: passed_result(), lambda: None),
            production_eligible=True,
            evaluation_only=True,
        )


@pytest.mark.parametrize(
    "recorded,current,expected",
    [
        ("automatic", "always_review", CorrectionJobState.COMPLETED),
        ("always_review", "automatic", CorrectionJobState.AWAITING_CANDIDATE_REVIEW),
    ],
)
@pytest.mark.asyncio
async def test_a2_recorded_review_mode_controls_completion(
    project_tmp: Path, recorded: str, current: str, expected: CorrectionJobState
) -> None:
    from test_candidate_coordinator import (
        job_store,
        passed_result,
        queue_candidate,
        route,
        settings,
    )

    from image_correction.candidate_coordinator import CandidateCoordinator, CandidateReviewMode

    store = job_store(project_tmp)
    job = queue_candidate(store, "job-1", candidate_review_mode=recorded)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda ctx: passed_result(), lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode(current)),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is expected and final.candidate_review_mode == recorded
    record = store.candidates_for_job(job.job_id)[0]
    saved = json.loads(store.read_artifact(record.result_artifact_id))
    assert saved["candidate_review_mode"] == recorded


def test_a2_invalid_recorded_review_mode_refused(project_tmp: Path) -> None:
    from test_candidate_coordinator import job_store, queue_candidate

    with pytest.raises(ValueError, match="review mode"):
        queue_candidate(job_store(project_tmp), "job-1", candidate_review_mode="AUTOMATIC")


@pytest.mark.parametrize("mode_source", ["request", "deployment_default"])
# An automatic parent can never be a placement parent: the placement fixture parks the parent
# in needs_review (the planner stop), and the store forbids that state for an automatic job
# (R-070; the mint refuses placement plans with G31). The inheritance contract is therefore
# pinned over the two human-review modes, and the automatic refusal has its own test below.
@pytest.mark.parametrize("recorded", ["policy_selectable", "always_review"])
@pytest.mark.asyncio
async def test_a2_placement_inherits_exact_parent_choices(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode_source: str,
    recorded: str,
) -> None:
    import test_reviewed_placement as placement

    from image_correction.correction_review_operator import (
        PlacementDecisionResult,
        fork_reviewed_child,
    )

    original = placement.persist_placement_fixture
    monkeypatch.setattr(
        placement,
        "persist_placement_fixture",
        lambda directory, fixture: original(
            directory, fixture, mode_source=mode_source, candidate_review_mode=recorded
        ),
    )
    composition, fixture, calls = placement.integrated(tmp_path, project_root, monkeypatch)
    try:
        decision = fork_reviewed_child(
            composition,
            placement.packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert isinstance(decision, PlacementDecisionResult) and decision.child_job_id is not None
        parent = composition.runtime.store.get_job(fixture.proposal.parent_job_id)
        assert isinstance(decision, PlacementDecisionResult) and decision.child_job_id is not None
        child = composition.runtime.store.get_job(decision.child_job_id)
        assert parent is not None and child is not None
        assert child.effective_preservation_mode == parent.effective_preservation_mode == "semantic"
        assert child.preservation_mode_source == parent.preservation_mode_source == mode_source
        assert child.candidate_review_mode == parent.candidate_review_mode == recorded
        paused = await composition.runtime.run_candidates(child.job_id, expected_etag=child.etag)
        assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert paused.preservation_mode_source == mode_source
        assert not calls or len(calls) == 1
    finally:
        await composition.runtime.close()


def test_a2_an_automatic_job_cannot_be_parked_as_a_placement_parent(tmp_path: Path) -> None:
    """R-070: the placement fixture's needs_review stop is refused for an automatic parent."""

    import test_reviewed_placement as placement

    from image_correction.correction_jobs import CorrectionJobConflictError

    with pytest.raises(CorrectionJobConflictError, match="cannot enter needs_review"):
        placement.persist_placement_fixture(
            tmp_path, mode_source="request", candidate_review_mode="automatic"
        )
