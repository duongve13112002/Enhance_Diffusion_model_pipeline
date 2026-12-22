"""Decision 180a/190c: real F4/store/registry with labelled Qwen and editor doubles."""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from hypothesis import given
from hypothesis import strategies as st

import image_correction.correction_review_operator as operator
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, PlacementPlanData
from image_correction.auto_reference_access import ReferenceWireValue, release_to_transport
from image_correction.auto_reference_artifacts import sweep_auto_reference_retention
from image_correction.auto_reference_execution import prepare_auto_reference_support
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.candidate_coordinator import CandidateCoordinator, CandidateRoute
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.correction_gate import PreEditorStatus
from image_correction.correction_jobs import (
    AutoReferencePurgeError,
    AutoReferenceRevokedError,
    CorrectionArtifactKind,
    CorrectionJobState,
    CorrectionStoreLimits,
)
from image_correction.correction_production import CorrectionProductionComposition
from image_correction.correction_review_operator import (
    PlacementAcceptancePacket,
    fork_reviewed_child,
)
from image_correction.deterministic_composite import (
    NATIVE_ONLY_PRESERVATION,
    PreservationStrategyName,
)
from image_correction.editor_contracts import ReferenceSupport
from image_correction.observation_audit import assemble_audit_plan
from image_correction.placement_authority import placement_authorizes_plan
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_runtime import placement_limits_from_settings
from image_correction.reviewed_authorizations import (
    ReviewedExecutionRegistry,
    runtime_config_sha256,
)
from image_correction.reviewed_placement import (
    data_plan_sha256,
    proposal_sha256,
    publish_pending_placement,
)
from image_correction.support_assembly import assemble_correction_pipeline_input
from image_correction.vlm_prompts import ImageManifestEntry
from image_correction.vlm_selection import configured_planner_identity
from tests.support.generation_polarity import (
    required_planner,
    stated_ledger,
    with_edit_judge,
    with_test_authority,
)
from tests.support.model_text import (
    FIXTURE_WRITER,
    configured_clear_reader,
    enable_fixture_reader,
    reading_job,
)
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.auto_reference_doubles import Ref, ScriptedJudge, ScriptedPlacement, build_bundle
from tests.unit.reviewed_placement_fixtures import placement_fixture, valid_attestation
from tests.unit.test_auto_reference_client import Service
from tests.unit.test_auto_reference_client import _client as knowledge_client
from tests.unit.test_auto_reference_stage import _references
from tests.unit.test_auto_reference_synthesis import CONTEXT, _absent, _placement
from tests.unit.test_candidate_coordinator import passed_result
from tests.unit.test_candidate_coordinator import settings as candidate_settings
from tests.unit.test_correction_review_operator import _resolved
from tests.unit.test_correction_runtime import composed_runtime
from tests.unit.test_missing_object_placement import SAT, verdicts
from tests.unit.test_reviewed_placement_authority import fixture_authority
from tests.unit.test_support_assembly import _capabilities


@pytest.fixture
async def inherited(tmp_path, project_root, monkeypatch, request):
    """Synthesize, publish, attest and claim using production APIs; never copy refs."""
    decision_kind = getattr(request, "param", "accept")
    fixture = placement_fixture("A3")
    request = fixture.proposal.parent_request.model_copy(
        update={
            "policy": fixture.proposal.parent_request.policy.model_copy(
                update={"allow_global_edit": False}
            )
        }
    )
    # The served planner states a checked item per requirement; a reviewed ledger alone is
    # caller-typed and earns no automatic reference authority (decisions 576, 589).
    ledger = stated_ledger(fixture.proposal.ledger)
    now = datetime.now(UTC)
    built = build_bundle(
        [
            (
                "q1",
                "a hat",
                [
                    Ref("hat-1", expires_at=now + timedelta(seconds=240)),
                    Ref("hat-2", expires_at=now + timedelta(seconds=240)),
                ],
            )
        ],
        job_id=request.request_id,
        ledger_sha256=ledger.sha256,
        frozen_at=now,
        request_k=2,  # the stage states k = 2 (decision 740)
    )
    references = _references(synthesize_absent_add=True)
    data = _resolved(project_root).settings.model_dump(mode="python")
    data["correction"]["references"] = references.model_dump(mode="python")
    # The CPU double below serves only SDXL, and a placement proposal binds the first
    # ordered route; dev has led with Qwen since R3-QPREF (c44532d).
    data["correction"]["candidate_policy"]["ordered_service_ids"] = ["sdxl-images-edit"]
    data["placement_planning"] = fixture.proposal.placement_settings.model_dump()
    data["placement_semantic_guard"] = fixture.proposal.semantic_guard.model_dump()
    resolved = resolve_runtime_settings(
        # Test-only LMF-1 authority stand-in: ``auto`` references must be able to admit (C11 e1).
        # Decision 706: no authority under ``ledger``, so the ``vlm`` judge decides (dev keeps
        # merged_vlm off, so this composition admits for real).
        RuntimeSettings.model_validate(
            bind_used_roles(with_test_authority(with_edit_judge(enable_fixture_reader(data))))
        ),
        project_root,
    )
    local_root = tmp_path / "project"
    local_root.mkdir()
    resolved = replace(resolved, project_paths=type(resolved.project_paths)(local_root))
    source_path = local_root / request.output_dir / "source.png"
    source_path.parent.mkdir(parents=True)
    source_path.write_bytes(fixture.source_bytes)
    source = LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id=request.source_image_id,
            sha256=request.source_sha256,
            width=8,
            height=8,
        ),
        source_path,
    )
    base = AuditPlan.validate_payload(
        assemble_audit_plan(ledger=ledger, verdicts=verdicts(SAT)),
        context=AuditPlanValidationContext(
            original_prompt=request.original_prompt, policy=request.policy
        ),
    )
    service = Service(built)
    # Acceptance compares the recorded planner model with the configured descriptor
    # identity (6dfcecb), so the double reports that canonical identity.
    transport = ScriptedPlacement(
        # Labelled reply for the synthesized model subject, preserved in full.
        reply={**fixture.proposal.evidence.reply_payload, "object": "a hat"},
        model=configured_planner_identity(resolved)[1],
    )
    stage = AutoReferenceStage(
        settings=references,
        planner_settings=required_planner(resolved.settings.requirement_planner),
        client_factory=lambda: knowledge_client(service),
        judge=ScriptedJudge(default="absent"),
        project_root=local_root,
        max_source_bytes=resolved.settings.require_vision().max_image_bytes,
        placement_limits=placement_limits_from_settings(
            resolved.settings.placement_planning, resolved.settings.placement_semantic_guard
        ),
        placement_transport=transport,
        clock=lambda: now,
        model_text_reader=configured_clear_reader(resolved),
        placement_writer_provider_id="local",
    )
    with reading_job(request.original_prompt, allow_cloud=request.policy.allow_cloud):
        automatic = stage.run(
            request=request,
            model_writer=FIXTURE_WRITER,
            original=build_prompt_envelope(
                prompt_id=ledger.original_prompt_id,
                role=PromptRole.ORIGINAL,
                raw_content=request.original_prompt,
                declared_format=PromptFormat.NATURAL_LANGUAGE,
            ),
            source=source,
            explicit_references=False,
            ledger=ledger,
            plan=base,
            context=AuditPlanValidationContext(
                original_prompt=request.original_prompt, policy=request.policy
            ),
        )
    assert automatic.plan is base and automatic.placement_proposal is not None, (
        automatic.evidence.keywords
    )
    assert len(transport.calls) == 1
    runtime_root = tmp_path / "runtime" / ".tmp" / "tests" / "fixture"
    runtime_root.mkdir(parents=True)
    runtime = composed_runtime(runtime_root)
    runtime.store._limits = CorrectionStoreLimits.model_validate(
        {**runtime.store._limits.model_dump(), "max_transaction_records": 3}
    )
    runtime._settings = replace(
        runtime._settings, config_sha256=runtime_config_sha256(resolved), job_timeout_seconds=300.0
    )
    caps = _capabilities(references=ReferenceSupport.MULTIPLE)
    registry = ReviewedExecutionRegistry(
        runtime.store, config_sha256=runtime_config_sha256(resolved), resolved=resolved
    )
    editor_calls = []

    def cpu_candidate(context):
        auth = registry.for_job_route(context.job_id, "sdxl-images-edit")
        support, prepared = prepare_auto_reference_support(
            registry=registry,
            authorization=auth,
            support=auth.support_request,
            resolved=resolved,
            service_id="sdxl-images-edit",
            capabilities=caps,
            deadline_monotonic=context.deadline_monotonic,
        )
        work = assemble_correction_pipeline_input(
            support,
            preservation_strategy=NATIVE_ONLY_PRESERVATION,
            placement_authority=registry.resolve_placement(context.job_id, actor_id=auth.actor_id),
            host_contact_base_fraction=1.0,
        )
        assert work.edit_request is not None, work.support_reason_code
        wire = [ReferenceWireValue(item.image, "bytes") for item in work.edit_request.references]
        prepared.use.dispatch(
            lambda: release_to_transport(
                wire,
                lambda data: editor_calls.append(
                    tuple(hashlib.sha256(image).hexdigest() for image in data)
                ),
            )
        )
        return passed_result(context.job_id)

    runtime._candidates = CandidateCoordinator(
        store=runtime.store,
        routes=(
            CandidateRoute(
                service_id="sdxl-images-edit",
                capability_id=caps.capability_id,
                production_eligible=True,
                evaluation_only=False,
                resource_domain="cpu-double",
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
                supports=lambda _: True,
                execute=cpu_candidate,
                cancel_and_cleanup=lambda _: None,
            ),
        ),
        settings=candidate_settings(
            "sdxl-images-edit", support_timeout_seconds=60.0, candidate_timeout_seconds=120.0
        ),
    )
    composition = CorrectionProductionComposition(
        FastAPI(), runtime, registry, resolved, {"sdxl-images-edit": caps.capability_id}
    )
    monkeypatch.setattr(operator, "_load_route_capabilities", lambda *_: caps)
    outcome = runtime._requirements.coordinator._automatic_placement_review(
        SimpleNamespace(request=request),
        ledger,
        SimpleNamespace(plan=base),
        automatic,
    )
    assert outcome.status is PreEditorStatus.NEEDS_REVIEW and outcome.review_bundle is None
    submitted = runtime.submit(
        request,
        actor_id="actor-1",
        source_bytes=fixture.source_bytes,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="parent",
        evaluated_at=now,
    )
    parent = runtime.store.get_job(request.request_id)
    assert submitted is not None and parent is not None
    assert parent.state is CorrectionJobState.QUEUED
    parent = runtime.store.transition(
        parent.job_id, CorrectionJobState.PLANNING, expected_etag=parent.etag
    )
    runtime._placement_publisher = lambda job, result: publish_pending_placement(
        resolved,
        runtime,
        job,
        result,
        service_id="sdxl-images-edit",
        capability_id=caps.capability_id,
    )
    try:
        parent = runtime._persist_planning_outcome(parent.job_id, outcome, generation_leg=False)
        assert runtime.store.auto_reference_purge_state(parent.job_id) == "none"
        publication = runtime.store.placement_for_parent(parent.job_id)
        from image_correction.reviewed_placement import validate_stored_proposal

        proposal = validate_stored_proposal(
            runtime.store,
            publication.proposal_id,
            config_sha256=runtime_config_sha256(resolved),
            evaluated_at=now,
        )
        assert sweep_auto_reference_retention(runtime.store, now=now) == ()
        decision = fork_reviewed_child(
            composition,
            PlacementAcceptancePacket(
                schema_version="correction-placement-decision-v2",
                proposal_id=proposal.proposal_id,
                proposal_sha256=proposal_sha256(proposal),
                decision=decision_kind,
                attestation=valid_attestation(proposal) if decision_kind == "accept" else None,
            ),
            reviewer_id="reviewer-1",
            evaluated_at=datetime.now(UTC),
        )
        authorization = (
            registry.resolve(decision.authorization_id, actor_id="actor-1")
            if decision_kind == "accept"
            else None
        )
        assert (authorization is not None) == (decision_kind == "accept")
        yield SimpleNamespace(
            composition=composition,
            proposal=proposal,
            authorization=authorization,
            built=built,
            capabilities=caps,
            parent=parent,
            now=now,
            transport=transport,
            editor_calls=editor_calls,
        )
    finally:
        await runtime.close()


def prepare(value, *, capabilities=None):
    composition = value.composition
    return prepare_auto_reference_support(
        registry=composition.registry,
        authorization=value.authorization,
        support=value.authorization.support_request,
        resolved=composition.resolved,
        service_id="sdxl-images-edit",
        capabilities=capabilities or value.capabilities,
        deadline_monotonic=time.monotonic() + 10,
    )


def wire_call(prepared, calls, *, encoding="bytes"):
    image = next(iter(prepared.images.values())).image

    def consumer():
        return release_to_transport(
            ReferenceWireValue(image, encoding), lambda data: calls.append(data)
        )

    return prepared.use.dispatch(consumer)


async def test_synthesized_proposal_attests_exact_plan_and_inherits_parent_locators(inherited):
    value = inherited
    registry = value.composition.registry
    authority = registry.resolve_placement(value.authorization.job_id, actor_id="actor-1")
    plan = value.authorization.support_request.reviewed_plan.plan
    assert placement_authorizes_plan(authority, plan, value.proposal.child_request.policy)
    assert data_plan_sha256(plan.model_dump(mode="json")) == value.proposal.plan_sha256
    assert len(plan.edits) == 1
    _, prepared = prepare(value)
    assert prepared is not None and len(prepared.images) == 2
    assert prepared.use.job_id == value.authorization.job_id
    assert all(item.image.blob.job_id == value.parent.job_id for item in prepared.images.values())
    assert not any(
        item.kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
        for item in registry.store.artifacts_for_job(value.authorization.job_id)
    )
    calls = []
    wire_call(prepared, calls)
    assert len(calls) == 1 and hashlib.sha256(calls[0]).hexdigest() in value.built.blobs
    child = registry.store.get_job(value.authorization.job_id)
    result = await value.composition.runtime.run_candidates(child.job_id, expected_etag=child.etag)
    assert result.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW, result.reason_code
    assert len(value.editor_calls) == 1 and set(value.editor_calls[0]) == set(value.built.blobs)


@pytest.mark.parametrize(
    "attack",
    ["revoked", "purged", "parent_expired", "rights_expired", "swapped_hash", "stale_rights"],
)
async def test_parent_bound_dispatch_rechecks_every_parent_state(inherited, attack):
    value = inherited
    registry = value.composition.registry
    _, prepared = prepare(value)
    calls = []
    if attack == "revoked":
        registry.store.record_auto_reference_revocation(value.parent.job_id)
    elif attack == "purged":
        registry.store.purge_auto_reference_images(value.parent.job_id, reason="rights_revoked")
    elif attack == "parent_expired":
        registry._now = lambda: value.proposal.deadline_at
    elif attack == "rights_expired":
        registry._now = lambda: value.built.bundle.expires_at
    else:
        kind = (
            CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
            if attack == "swapped_hash"
            else CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
        )
        # The parent holds several reference images; mutate the one this call dispatches,
        # not whichever was stored first (creation order is not dispatch order).
        dispatched = next(iter(prepared.images.values())).image.blob.artifact_id
        record = next(
            item
            for item in registry.store.artifacts_for_job(value.parent.job_id)
            if item.kind is kind and (attack != "swapped_hash" or item.artifact_id == dispatched)
        )
        path = registry.store._artifact_root / record.relative_path
        assert path.resolve().is_relative_to(registry.store._artifact_root.resolve())
        path.write_bytes(b"test-owned substituted reference or rights bytes")
    with pytest.raises(AutoReferenceRevokedError):
        wire_call(prepared, calls)
    assert calls == []


async def test_parent_revocation_after_encoding_refuses_final_synchronous_admission(
    inherited, monkeypatch
):
    import image_correction.auto_reference_access as access

    value = inherited
    _, prepared = prepare(value)
    original = access.base64.b64encode

    def revoke(data):
        encoded = original(data)
        value.composition.registry.store.record_auto_reference_revocation(value.parent.job_id)
        return encoded

    monkeypatch.setattr(access.base64, "b64encode", revoke)
    calls = []
    with pytest.raises(AutoReferenceRevokedError):
        wire_call(prepared, calls, encoding="base64")
    assert calls == []
    value.composition.registry.store.purge_auto_reference_images(
        value.parent.job_id, reason="rights_revoked"
    )


async def test_parent_reference_count_above_route_limit_refuses_without_text_only_fallback(
    inherited,
):
    caps = inherited.capabilities.model_copy(update={"max_reference_images": 1})
    with pytest.raises(AutoReferenceRevokedError, match="allocation refused"):
        prepare(inherited, capabilities=caps)


async def test_child_end_releases_parent_retention(inherited):
    value = inherited
    store = value.composition.registry.store
    child = store.get_job(value.authorization.job_id)
    store.transition(child.job_id, CorrectionJobState.CANCELLED, expected_etag=child.etag)
    sweep_auto_reference_retention(store, now=datetime.now(UTC))
    assert store.auto_reference_purge_state(value.parent.job_id) == "completed"


@pytest.mark.parametrize("inherited", ["reject"], indirect=True)
async def test_rejecting_proposal_ends_parent_image_retention(inherited):
    value = inherited
    store = value.composition.registry.store
    assert value.authorization is None
    assert store.placement_decision(value.proposal.proposal_id).decision == "reject"
    assert not store.retain_placement_parent_references(value.parent.job_id, now=value.now)
    sweep_auto_reference_retention(store, now=datetime.now(UTC))
    assert store.auto_reference_purge_state(value.parent.job_id) == "completed"
    assert not any(
        (store._artifact_root / artifact.relative_path).exists()
        for artifact in store.artifacts_for_job(value.parent.job_id)
        if artifact.kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
    )


@pytest.mark.parametrize("child_event", ["cancel_requested", "completed", "editor_only"])
async def test_child_own_editor_failure_never_revokes_parent(inherited, child_event):
    """Real authority/store, labelled failing editor; cancellation belongs to consumer."""
    value = inherited
    store = value.composition.registry.store
    _, prepared = prepare(value)
    parent_before = store.get_job(value.parent.job_id)
    child_before = store.get_job(value.authorization.job_id)
    failure = RuntimeError("labelled editor double failed")
    consumer_state = []

    def consumer():
        if child_event == "cancel_requested":
            store.request_cancel(child_before.job_id, expected_etag=child_before.etag)
        elif child_event == "completed":
            store.transition(
                child_before.job_id, CorrectionJobState.CANCELLED, expected_etag=child_before.etag
            )
        consumer_state.append(store.get_job(child_before.job_id))
        raise failure

    expected = RuntimeError if child_event == "editor_only" else AutoReferenceRevokedError
    with pytest.raises(expected) as caught:
        prepared.use.dispatch(consumer)
    assert (caught.value if child_event == "editor_only" else caught.value.__cause__) is failure
    parent_after = store.get_job(value.parent.job_id)
    assert parent_after.reason_code == parent_before.reason_code
    assert parent_after.etag == parent_before.etag
    assert not store.placement_parent_reference_revoked(child_before.job_id)
    assert store.auto_reference_purge_state(parent_before.job_id) == "none"
    child_after = store.get_job(child_before.job_id)
    assert child_after.reason_code != "auto_reference_authority_revoked"
    assert child_after == consumer_state[0]
    if child_event == "completed":
        assert child_after.state is CorrectionJobState.CANCELLED
    if child_event == "cancel_requested":
        assert child_after.cancel_requested


@pytest.mark.parametrize("editor_fails", [False, True])
async def test_user_cancel_during_child_editor_call_is_acknowledged(
    inherited, monkeypatch, editor_fails
):
    value = inherited
    runtime = value.composition.runtime
    store = runtime.store
    parent_before = store.get_job(value.parent.job_id)
    child = store.get_job(value.authorization.job_id)

    def cancelled_transport(*_):
        runtime.request_cancel(child.job_id, expected_etag=store.get_job(child.job_id).etag)
        if editor_fails:
            raise RuntimeError("labelled editor failed after user cancellation")

    monkeypatch.setattr(f"{__name__}.release_to_transport", cancelled_transport)
    result = await runtime.run_candidates(child.job_id, expected_etag=child.etag)
    assert result.state is CorrectionJobState.CANCELLED
    assert result.reason_code == "cancellation_acknowledged"
    assert store.get_job(parent_before.job_id) == parent_before
    assert not store.placement_parent_reference_revoked(child.job_id)


async def test_child_use_holds_parent_lease_against_job_ended_drain(inherited):
    value = inherited
    store = value.composition.registry.store
    _, prepared = prepare(value)
    parent = value.parent.job_id
    child = value.authorization.job_id
    assert parent != child

    def consumer():
        # job_ended avoids the rights-revocation child-first cascade. The physical
        # owner lease must exclude both an independent owner use and its drain.
        with (
            pytest.raises(AutoReferencePurgeError, match="still active"),
            store._auto_reference_lease(parent),
        ):
            pass
        with pytest.raises(AutoReferencePurgeError):
            store.purge_auto_reference_images(parent, reason="job_ended")
        assert store.auto_reference_purge_state(parent) == "started"
        assert store.auto_reference_purge_state(child) == "none"

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consumer)
    store.purge_auto_reference_images(parent, reason="job_ended")
    assert store.auto_reference_purge_state(parent) == "completed"


@pytest.mark.parametrize("parent_event", ["revoked", "purged", "rights_expired"])
async def test_parent_authority_loss_during_failing_child_call_still_refuses(
    inherited, monkeypatch, parent_event
):
    value = inherited
    runtime = value.composition.runtime
    registry = value.composition.registry
    store = runtime.store
    child = store.get_job(value.authorization.job_id)

    def revoked_transport(*_):
        if parent_event == "revoked":
            store.record_auto_reference_revocation(value.parent.job_id)
        elif parent_event == "purged":
            with pytest.raises(AutoReferencePurgeError):
                store.purge_auto_reference_images(value.parent.job_id, reason="rights_revoked")
        else:
            monkeypatch.setattr(registry, "_now", lambda: value.built.bundle.expires_at)
        raise RuntimeError("labelled editor failure after real parent authority loss")

    monkeypatch.setattr(f"{__name__}.release_to_transport", revoked_transport)
    result = await runtime.run_candidates(child.job_id, expected_etag=child.etag)
    assert result.state is CorrectionJobState.FAILED
    assert result.reason_code == "auto_reference_authority_revoked"
    assert not result.cancel_requested


async def test_parent_refusal_before_preparation_reports_authority_refusal(inherited):
    value = inherited
    store = value.composition.registry.store
    store.record_auto_reference_revocation(value.parent.job_id)
    child = store.get_job(value.authorization.job_id)
    result = await value.composition.runtime.run_candidates(child.job_id, expected_etag=child.etag)
    assert result.state is CorrectionJobState.FAILED
    assert result.reason_code == "auto_reference_authority_revoked"
    assert value.editor_calls == []


async def test_parent_rights_revocation_invalidates_and_purges_child_candidate(inherited):
    """The existing T11 derived-output rule follows the parent-bound reference owner."""
    value = inherited
    store = value.composition.registry.store
    child = store.get_job(value.authorization.job_id)
    result = await value.composition.runtime.run_candidates(child.job_id, expected_etag=child.etag)
    assert result.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    raw = next(
        item
        for item in store.artifacts_for_job(child.job_id)
        if item.kind is CorrectionArtifactKind.RAW_CANDIDATE
    )
    path = store.artifact_path(raw.artifact_id)
    assert store.read_artifact(raw.artifact_id)
    store.record_auto_reference_revocation(value.parent.job_id)
    with pytest.raises(AutoReferenceRevokedError):
        store.read_artifact(raw.artifact_id)
    store.purge_auto_reference_images(value.parent.job_id, reason="rights_revoked")
    assert store.auto_reference_purge_state(child.job_id) == "completed"
    assert not path.exists()


async def test_synthesized_proposal_cannot_drop_or_reassign_its_reference_edit(inherited):
    from image_correction.reviewed_placement import revalidate_proposal

    proposal = inherited.proposal
    evidence = proposal.auto_references
    owner = evidence.keywords[0]
    with pytest.raises(AutoReferenceRevokedError, match="placement binding changed"):
        inherited.composition.registry._auto_reference_owner(inherited.authorization, None)
    for change in (
        {"decision": "no_reference", "decision_reason": "audit_matches", "edit_ids": ()},
        {"audit_verdict": "mismatch"},
        {"edit_ids": ("other-edit",)},
    ):
        forged = proposal.model_copy(
            update={
                "auto_references": evidence.model_copy(
                    update={"keywords": (owner.model_copy(update=change),)}
                )
            }
        )
        with pytest.raises(ValueError, match="exactly its absent reference edit"):
            revalidate_proposal(forged)


@given(
    st.text(min_size=1, max_size=80).filter(
        lambda value: (
            value != "Add the cat so that it meets the requirements listed for this change."
        )
    )
)
def test_any_instruction_change_is_outside_the_attested_exact_plan(instruction):
    result = _absent(placement=_placement())
    plan = PlacementPlanData.validate_payload(
        result.placement_proposal.candidate_plan_payload, context=CONTEXT
    )
    authority = fixture_authority(
        plan.model_dump(mode="json"),
        context=CONTEXT,
        edit_ids=frozenset(item.id for item in plan.edits),
        region_ids=frozenset(item.id for item in plan.regions if item.kind.value == "placement"),
    )
    assert placement_authorizes_plan(authority, plan, CONTEXT.policy)
    changed = plan.model_copy(
        update={"edits": (plan.edits[0].model_copy(update={"change_instruction": instruction}),)}
    )
    assert not placement_authorizes_plan(authority, changed, CONTEXT.policy)
