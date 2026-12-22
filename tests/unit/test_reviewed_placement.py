"""F4 CPU integration: real store/registry/W2/support, labelled editor-result double."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, NoReturn

import pytest
from fastapi import FastAPI

import image_correction.correction_review_operator as operator
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateExecutionContext,
    CandidateRoute,
)
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.correction_production import CorrectionProductionComposition
from image_correction.correction_review_operator import (
    OperatorReviewError,
    PlacementAcceptancePacket,
    PlacementDecisionResult,
    fork_reviewed_child,
    parse_reviewed_fork_packet,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategyName,
)
from image_correction.editor_contracts import EditRequest
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_placement import (
    PlacementProposal,
    _configured_sam_provenance,
    canonical_data,
    data_plan_sha256,
    decode_proposal,
    placement_review_html,
    proposal_sha256,
    publish_pending_placement,
    revalidate_proposal,
    validate_stored_proposal,
)
from image_correction.reviewed_plan_lineage import decode_lineage
from image_correction.support_assembly import assemble_correction_pipeline_input
from tests.unit.reviewed_placement_fixtures import (
    PlacementFixture,
    persist_placement_fixture,
    placement_fixture,
    valid_attestation,
)
from tests.unit.test_candidate_coordinator import passed_result
from tests.unit.test_candidate_coordinator import settings as candidate_settings
from tests.unit.test_correction_review_operator import _resolved
from tests.unit.test_correction_runtime import composed_runtime
from tests.unit.test_support_assembly import _capabilities


def integrated(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: Literal["C02", "C05"] = "C02",
    seed: int | None = None,
) -> tuple[CorrectionProductionComposition, PlacementFixture, list[EditRequest]]:
    fixture = placement_fixture(case)
    resolved = _resolved(project_root)
    data = resolved.settings.model_dump(mode="python")
    data["placement_planning"] = fixture.proposal.placement_settings.model_dump()
    guard = fixture.proposal.semantic_guard
    data["placement_semantic_guard"] = None if guard is None else guard.model_dump()
    data["vision"]["model_alias"] = fixture.proposal.planner_model_id
    data["correction"]["review"]["placement_editor_seed"] = seed
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(data), project_root)
    assert resolved.settings.correction is not None
    assert resolved.settings.requirement_planner is not None
    config = runtime_config_sha256(resolved)
    capability = _capabilities()
    fixture = replace(
        fixture,
        proposal=fixture.proposal.model_copy(
            update={
                "config_sha256": config,
                "service_id": "sdxl-images-edit",
                "capability_id": capability.capability_id,
                "expected_sam_provenance": _configured_sam_provenance(
                    resolved.settings.segmentation
                ),
                "max_image_bytes": resolved.settings.correction.service.max_image_bytes,
                "max_metadata_bytes": resolved.settings.correction.service.max_metadata_bytes,
                "max_image_pixels": resolved.settings.correction.service.max_image_pixels,
                "planner_provider_id": "qwen-requirement-planner",
                "planner_model_id": resolved.settings.require_vision().model_alias,
                "editor_seed": seed,
            }
        ),
    )
    store, fixture = persist_placement_fixture(tmp_path, fixture)
    registry = ReviewedExecutionRegistry(store, config_sha256=config, resolved=resolved)
    runtime_root = tmp_path / "runtime" / ".tmp" / "tests" / "fixture"
    runtime_root.mkdir(parents=True)
    runtime = composed_runtime(runtime_root)
    runtime._store = store
    runtime._settings = replace(runtime._settings, config_sha256=config)
    editor_calls: list[EditRequest] = []

    def cpu_candidate(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        """Actual normal support admission, then a labelled synthetic candidate result."""
        auth = registry.for_job_route(context.job_id, "sdxl-images-edit")
        assert auth is not None
        assets = runtime.load_request_assets(
            context.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
        registry.validate_destination_now(auth, destination_references=assets.references)
        work = assemble_correction_pipeline_input(
            auth.support_request,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            placement_authority=registry.resolve_placement(context.job_id, actor_id=auth.actor_id),
            min_host_contact_fraction=fixture.proposal.placement_settings.min_host_contact_fraction,
            host_contact_base_fraction=1.0,
        )
        assert work.edit_request is not None, work.support_reason_code
        editor_calls.append(work.edit_request)
        return passed_result(context.job_id)

    runtime._candidates = CandidateCoordinator(
        store=store,
        routes=(
            CandidateRoute(
                service_id="sdxl-images-edit",
                capability_id=capability.capability_id,
                production_eligible=True,
                evaluation_only=False,
                resource_domain="cpu-double",
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
                supports=lambda _: True,
                execute=cpu_candidate,
                cancel_and_cleanup=lambda _: None,
            ),
        ),
        # Test-only bounds for a CPU double: the shared 1 s/5 s defaults expired on a loaded
        # Windows CI runner (run 37479964155, TIMED_OUT). These tests do not test timeouts.
        settings=candidate_settings(
            "sdxl-images-edit", support_timeout_seconds=60.0, candidate_timeout_seconds=120.0
        ),
    )
    composition = CorrectionProductionComposition(
        FastAPI(), runtime, registry, resolved, {"sdxl-images-edit": capability.capability_id}
    )
    monkeypatch.setattr(operator, "_load_route_capabilities", lambda *_: capability)
    return composition, fixture, editor_calls


def test_publication_uses_configured_seed_and_original_response_bytes(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.correction_gate import PreEditorOutcome
    from image_correction.correction_jobs import (
        CorrectionArtifactKind,
        CorrectionJobStore,
        CorrectionStoreLimits,
    )
    from tests.unit.reviewed_placement_fixtures import CPU_RESPONSE

    composition, fixture, _ = integrated(tmp_path / "initial", project_root, monkeypatch)
    assert isinstance(composition.resolved, ResolvedRuntimeSettings)
    data = composition.resolved.settings.model_dump(mode="python")
    data["correction"]["review"]["placement_editor_seed"] = 37
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(data), project_root)
    # Use an isolated project for raw-response publication; no private or model data.
    source_root = tmp_path / "publisher-project"
    source_root.mkdir()
    resolved = replace(resolved, project_paths=type(resolved.project_paths)(source_root))
    proposal = fixture.proposal
    store = CorrectionJobStore(
        project_root,
        tmp_path / "publication.sqlite3",
        tmp_path / "publication-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=0,
        ),
    )
    runtime = composition.runtime
    runtime._store = store
    runtime._settings = replace(runtime._settings, config_sha256=runtime_config_sha256(resolved))
    parent, _ = store.create_job(
        proposal.parent_job_id,
        actor_id=proposal.parent_actor_id,
        idempotency_key="publisher-parent",
        request_sha256=proposal.parent_request_sha256,
        deadline_at=proposal.deadline_at,
    )
    store.add_artifact(
        parent.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        proposal.parent_request.model_dump_json().encode(),
    )
    store.add_artifact(
        parent.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", fixture.source_bytes
    )
    response_path = proposal.parent_request.output_dir + "/cpu-response.txt"
    path = source_root / response_path
    path.parent.mkdir(parents=True)
    path.write_bytes(CPU_RESPONSE)
    raw = json.loads(fixture.stopped_evidence_bytes)
    raw["ledger"] = proposal.ledger
    raw["placement_proposal"] = proposal.evidence
    raw["placement_response_paths"] = (response_path,)
    outcome = PreEditorOutcome.model_validate(raw)
    for state in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
        parent = store.transition(parent.job_id, state, expected_etag=parent.etag)
    runtime._placement_publisher = lambda job, result: publish_pending_placement(
        resolved,
        runtime,
        job,
        result,
        service_id=proposal.service_id,
        capability_id=proposal.capability_id,
    )
    parent = runtime._persist_planning_outcome(parent.job_id, outcome, generation_leg=False)
    publication = store.placement_for_parent(parent.job_id)
    assert publication is not None
    frozen = validate_stored_proposal(
        store,
        publication.proposal_id,
        config_sha256=runtime_config_sha256(resolved),
        evaluated_at=datetime.now(UTC),
    )
    assert frozen.planner_provider_id == "local"
    assert frozen.editor_seed == 37
    assert frozen.plan_sha256 == proposal.plan_sha256
    assert frozen.plan_sha256 != frozen.response_sha256s[-1]
    assert len(frozen.response_artifact_ids) == 1
    asyncio.run(runtime.close())


def test_review_display_shows_source_overlay_and_negation_residual() -> None:
    fixture = placement_fixture()
    display = placement_review_html(fixture.proposal, fixture.source_bytes).decode()
    assert "data:image/png;base64," in display
    assert "<rect " in display
    assert "Negative requirements" in display
    assert "no mammals" in display and "kitten" in display
    # R3: the attestation checklist and a fail-closed template are displayed.
    assert "Attestation checklist" in display and "unresolved" in display
    assert proposal_sha256(fixture.proposal) in display
    assert fixture.proposal.plan_sha256 in display
    assert "<script" not in display


def test_review_display_cli_is_create_only_and_uses_owned_bytes(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from argparse import Namespace

    import image_correction.cli as cli
    import image_correction.correction_runtime as runtime_module

    composition, fixture, calls = integrated(tmp_path / "fixture", project_root, monkeypatch)
    assert isinstance(composition.resolved, ResolvedRuntimeSettings)
    isolated = tmp_path / "display-project"
    isolated.mkdir()
    resolved = replace(
        composition.resolved, project_paths=type(composition.resolved.project_paths)(isolated)
    )
    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_: resolved)
    monkeypatch.setattr(cli, "_require_project_environment", lambda _: None)
    monkeypatch.setattr(
        runtime_module, "correction_store_from_runtime", lambda _: composition.runtime.store
    )
    arguments = Namespace(
        project_root=isolated,
        config="cpu-config",
        proposal_id=fixture.proposal.proposal_id,
        output="runs/review.html",
    )
    try:
        assert cli._correction_placement_show(arguments) == 0
        display = (isolated / arguments.output).read_bytes()
        assert fixture.proposal.plan_sha256.encode() in display
        assert cli._correction_placement_show(arguments) == 2
        assert (isolated / arguments.output).read_bytes() == display
        assert not calls
    finally:
        asyncio.run(composition.runtime.close())


def test_retention_never_separates_placement_parent_and_child_evidence(tmp_path: Path) -> None:
    from image_correction.correction_jobs import CorrectionJobStore, CorrectionStoreLimits

    store, fixture = persist_placement_fixture(tmp_path)
    store = CorrectionJobStore(
        tmp_path.parents[3],
        store.database_path,
        store.artifact_root,
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
            max_recovery_jobs=10,
            retention_seconds=1,
        ),
    )
    assert fixture.proposal.parent_job_id not in store.retention_candidates(
        now=fixture.proposal.deadline_at + timedelta(days=1)
    )


@pytest.mark.parametrize("seed", [True, -1, "37", float("inf")])
def test_seed_setting_rejects_invalid_values(seed: Any) -> None:
    from image_correction.config import CorrectionReviewSettings

    with pytest.raises(ValueError):
        CorrectionReviewSettings(
            mode="always_review",
            placement_editor_seed=seed,
            relative_count_method="sam_cross_check",
        )


def test_t13_proposal_metadata_limit_refuses_before_reading_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, fixture = persist_placement_fixture(tmp_path)

    def forbidden_read(_artifact_id: str) -> NoReturn:
        raise AssertionError("oversized metadata must not be read")

    monkeypatch.setattr(store, "read_artifact", forbidden_read)
    with pytest.raises(ValueError, match="oversized"):
        validate_stored_proposal(
            store,
            fixture.proposal.proposal_id,
            config_sha256=fixture.proposal.config_sha256,
            evaluated_at=datetime.now(UTC),
            max_metadata_bytes=1,
        )


@pytest.mark.parametrize("field", ["max_image_bytes", "max_image_pixels"])
def test_t13_image_bounds_refuse_before_support_allocation(tmp_path: Path, field: str) -> None:
    value = placement_fixture()
    value = replace(value, proposal=value.proposal.model_copy(update={field: 1}))
    store, value = persist_placement_fixture(tmp_path, value)
    with pytest.raises(ValueError):
        validate_stored_proposal(
            store,
            value.proposal.proposal_id,
            config_sha256=value.proposal.config_sha256,
            evaluated_at=datetime.now(UTC),
        )


def test_t11_configured_metadata_bound_reaches_pending_write(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.correction_gate import PreEditorOutcome
    from image_correction.correction_runtime import CorrectionRuntimeError

    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:
        raw = json.loads(fixture.stopped_evidence_bytes)
        raw.update(ledger=fixture.proposal.ledger, placement_proposal=fixture.proposal.evidence)
        outcome = PreEditorOutcome.model_validate(raw)
        composition.runtime._settings = replace(composition.runtime._settings, max_metadata_bytes=1)
        before = composition.runtime.store.artifacts_for_job(fixture.proposal.parent_job_id)
        with pytest.raises(CorrectionRuntimeError, match="metadata"):
            composition.runtime._persist_planning_outcome(
                fixture.proposal.parent_job_id, outcome, generation_leg=False
            )
        assert composition.runtime.store.artifacts_for_job(fixture.proposal.parent_job_id) == before
        assert not calls
    finally:
        asyncio.run(composition.runtime.close())


def test_rehashed_candidate_payload_cannot_replace_original_c2_generation() -> None:
    raw = placement_fixture().proposal.model_dump(mode="json")
    raw["plan_payload"]["edits"][0]["change_instruction"] = "Add another unrelated item."
    raw["evidence"]["candidate_plan_payload"] = raw["plan_payload"]
    raw["plan_sha256"] = data_plan_sha256(raw["plan_payload"])
    with pytest.raises(ValueError, match="regenerated"):
        decode_proposal(canonical_data(raw), max_bytes=1_048_576)


def test_c2_geometry_is_reentered_even_for_caller_constructed_typed_proposal() -> None:
    fixture = placement_fixture()
    reply = dict(fixture.proposal.evidence.reply_payload)
    reply["new_boxes"] = [[100, 100, 100, 200]]
    evidence = fixture.proposal.evidence.model_copy(update={"reply_payload": reply})
    changed = fixture.proposal.model_copy(update={"evidence": evidence})
    with pytest.raises(ValueError, match="geometry"):
        revalidate_proposal(changed)


def packet(
    fixture: PlacementFixture,
    decision: Literal["accept", "reject"] = "accept",
    **attestation_changes: object,
) -> PlacementAcceptancePacket:
    # R3: an accept carries the complete (test-owned) human attestation in a v2 packet.
    return PlacementAcceptancePacket(
        schema_version="correction-placement-decision-v2",
        proposal_id=fixture.proposal.proposal_id,
        proposal_sha256=proposal_sha256(fixture.proposal),
        decision=decision,
        attestation=(
            valid_attestation(fixture.proposal, **attestation_changes)
            if decision == "accept"
            else None
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("case,footprints", [("C02", 1), ("C05", 3)])
async def test_t01_t05_accept_exact_proposal_executes_once(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: Literal["C02", "C05"],
    footprints: int,
) -> None:
    composition, fixture, calls = integrated(
        tmp_path, project_root, monkeypatch, case, seed=37 if case == "C02" else None
    )
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert isinstance(result, PlacementDecisionResult)
        store = composition.runtime.store
        assert result.child_job_id is not None
        assert result.authorization_id is not None
        child = store.get_job(result.child_job_id)
        assert child is not None
        assert child.state is CorrectionJobState.CANDIDATE_QUEUED
        assert child.deadline_at == fixture.proposal.deadline_at
        auth = composition.registry.resolve(result.authorization_id, actor_id=child.actor_id)
        assert auth is not None
        assert auth.support_request.evidence is not None
        assert len(auth.support_request.evidence.approved_placement_region_ids) == footprints
        assert auth.support_request.policy.placement_approval == "review_required"
        completed = await composition.runtime.run_candidates(child.job_id, expected_etag=child.etag)
        assert completed.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert len(calls) == 1
        assert calls[0].seed == fixture.proposal.editor_seed
        with pytest.raises(OperatorReviewError):
            fork_reviewed_child(
                composition,
                packet(fixture),
                evaluated_at=datetime.now(UTC),
                reviewer_id="human-operator",
            )
        assert len(calls) == 1
        assert store.placement_dispatch(fixture.proposal.proposal_id) is not None
        parent = store.get_job(fixture.proposal.parent_job_id)
        assert parent is not None
        assert parent.state is CorrectionJobState.NEEDS_REVIEW
    finally:
        await composition.runtime.close()


@pytest.mark.asyncio
async def test_reject_is_terminal_and_has_no_child(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture, "reject"),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        assert result.child_job_id is None
        with pytest.raises(OperatorReviewError):
            fork_reviewed_child(
                composition,
                packet(fixture),
                evaluated_at=datetime.now(UTC),
                reviewer_id="human-operator",
            )
        assert not calls
        assert composition.runtime.store.get_job(fixture.proposal.child_request.request_id) is None
    finally:
        await composition.runtime.close()


@pytest.mark.parametrize(
    "field",
    [
        "reviewed_plan",
        "approved_placement_region_ids",
        "support_evidence",
        "policy",
        "editor_seed",
        "child_job_id",
        "deadline_at",
    ],
)
def test_t10_packet_rejects_every_operator_edit(field: str) -> None:
    raw = packet(placement_fixture()).model_dump(mode="json")
    raw[field] = {}
    with pytest.raises(OperatorReviewError):
        parse_reviewed_fork_packet(canonical_data(raw), max_bytes=1_048_576)


@pytest.mark.parametrize("offset", [0, 1])
def test_t09_expiry_boundary_refuses(tmp_path: Path, offset: int) -> None:
    store, fixture = persist_placement_fixture(tmp_path)
    with pytest.raises(ValueError, match="deadline"):
        validate_stored_proposal(
            store,
            fixture.proposal.proposal_id,
            config_sha256=fixture.proposal.config_sha256,
            evaluated_at=fixture.proposal.deadline_at + timedelta(microseconds=offset),
        )


def test_t12_v1_cannot_carry_placement_lineage() -> None:
    from tests.unit.test_reviewed_plan_lineage import _lineage

    raw = _lineage().model_dump(mode="json")
    raw["placement_proposal_id"] = "forged"
    with pytest.raises(ValueError):
        decode_lineage(canonical_data(raw))


@pytest.mark.asyncio
async def test_t02_every_rehashed_field_change_refuses_original_acceptance(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:
        original = fixture.proposal.model_dump(mode="json")
        for field in PlacementProposal.model_fields:
            changed = dict(original)
            # Optional parent metadata is omitted while null, but an attempted value
            # still changes the exact acceptance identity.
            changed[field] = ["attacker-rehashed", original.get(field)]
            forged_hash = hashlib.sha256(
                b"reviewed-placement-proposal-v1\0" + canonical_data(changed)
            ).hexdigest()
            changed_packet = packet(fixture).model_copy(update={"proposal_sha256": forged_hash})
            with pytest.raises(OperatorReviewError) as refused:
                fork_reviewed_child(
                    composition,
                    changed_packet,
                    evaluated_at=datetime.now(UTC),
                    reviewer_id="human-operator",
                )
            assert isinstance(refused.value.__cause__, ValueError)
            assert "operator hash differs" in str(refused.value.__cause__)
        assert not calls
        assert composition.runtime.store.placement_decision(fixture.proposal.proposal_id) is None
        assert composition.runtime.store.placement_claim(fixture.proposal.proposal_id) is None
    finally:
        await composition.runtime.close()


@pytest.mark.asyncio
async def test_t06_original_response_bytes_and_lineage_are_revalidated(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="human-operator",
        )
        store = composition.runtime.store
        assert isinstance(result, PlacementDecisionResult)
        assert result.authorization_id is not None
        response = store.artifact_path(fixture.proposal.response_artifact_ids[0])
        response.write_bytes(b"test-owned corrupted reply")
        with pytest.raises(Exception, match=r"artifact|placement"):
            composition.registry.resolve(
                result.authorization_id, actor_id=fixture.proposal.parent_actor_id
            )
        assert not calls
    finally:
        await composition.runtime.close()


@pytest.mark.asyncio
async def test_t08_failed_fork_spends_claim_and_settles_child(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:

        def failed_import(*_args: object, **_kwargs: object) -> NoReturn:
            raise ValueError("labelled CPU crash before lineage write")

        monkeypatch.setattr(composition.runtime, "submit_reviewed_fork", failed_import)
        with pytest.raises(OperatorReviewError):
            fork_reviewed_child(
                composition,
                packet(fixture),
                evaluated_at=datetime.now(UTC),
                reviewer_id="human-operator",
            )
        store = composition.runtime.store
        child = store.get_job(fixture.proposal.child_request.request_id)
        assert child is not None
        assert child.state is CorrectionJobState.FAILED
        assert store.placement_claim(fixture.proposal.proposal_id) is not None
        with pytest.raises(OperatorReviewError):
            fork_reviewed_child(
                composition,
                packet(fixture),
                evaluated_at=datetime.now(UTC),
                reviewer_id="human-operator",
            )
        assert not calls
    finally:
        await composition.runtime.close()


@pytest.mark.asyncio
async def test_t08_ordinary_submission_and_recovery_refuse_reserved_child(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.correction_runtime import CorrectionRuntimeError

    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:
        with pytest.raises(CorrectionRuntimeError, match="reviewed fork"):
            composition.runtime.submit(
                fixture.proposal.child_request,
                actor_id=fixture.proposal.parent_actor_id,
                source_bytes=fixture.source_bytes,
                source_media_type="image/png",
                reference_bundle=None,
                idempotency_key="other",
                evaluated_at=datetime.now(UTC),
            )
        with pytest.raises(CorrectionRuntimeError, match="ordinary planning"):
            composition.runtime.recover_submission(
                fixture.proposal.child_request.request_id, evaluated_at=datetime.now(UTC)
            )
        assert not calls
    finally:
        await composition.runtime.close()
