"""CPU-only hostile authority tests; token construction is a labeled fixture."""

from __future__ import annotations

import asyncio
import hashlib
import json
import pickle
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MethodType
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import placement_authority as placement_authority_module
from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext, PlacementPlanData
from image_correction.correction_composition import (
    CorrectionEditorRoute,
    ReviewedCorrectionComposer,
    TechnicalVerificationProfile,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionJobState,
    PlacementDecisionRecord,
)
from image_correction.correction_pipeline import CorrectionPipeline
from image_correction.correction_review_operator import fork_reviewed_child
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.edit_compiler import CompiledEditorInstruction, compile_edit_instruction
from image_correction.editor_contracts import (
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImagePayload,
)
from image_correction.evaluation_replay import PlannerEvidenceSource
from image_correction.placement_authority import (
    _PLACEMENT_RESOLUTION_KEY,
    RegistryResolvedPlacement,
)
from image_correction.reviewed_authorizations import (
    ReviewedAuthorizationError,
    ReviewedExecutionRegistry,
)
from image_correction.reviewed_plan_lineage import (
    decode_lineage,
    semantic_content_sha256,
    semantic_payload_sha256,
)
from image_correction.support_assembly import (
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
    policy_sha256,
)
from image_correction.technical_verifier import TechnicalVerificationReport
from tests.support.module_view import ModuleView
from tests.unit.audit_provider_rig import show_source
from tests.unit.reviewed_placement_fixtures import persist_placement_fixture
from tests.unit.test_audit_plan import valid_plan, validation_context
from tests.unit.test_deterministic_composite import _strategy
from tests.unit.test_support_assembly import _mask, _request


def placement_payload() -> dict[str, Any]:
    payload = cast(dict[str, Any], valid_plan())
    payload["requirements"][0].update(status="violated", observation_type="not_observed")
    payload["requirements"][1].update(status="unverifiable", observation_type="not_observed")
    payload["entities"][0].update(visibility="not_observed", box_xyxy_norm=None)
    payload["regions"][0].update(
        kind="placement",
        sam_text=None,
        selection=None,
        selector_box_xyxy_norm=None,
        box_xyxy_norm=[0.2, 0.1, 0.8, 0.9],
    )
    payload["edits"][0].update(requirement_ids=["q1", "q2"], operation="add")
    return payload


def fixture_authority(
    payload: dict[str, Any], *, context: AuditPlanValidationContext | None = None, **overrides: Any
) -> RegistryResolvedPlacement:
    """Labeled capability fixture; integration tests resolve through the real registry."""
    context = context or validation_context()
    data = PlacementPlanData.validate_payload(payload, context=context)
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "job_id": "child-1",
        "actor_id": "actor-1",
        "proposal_id": "proposal-1",
        "proposal_sha256": "a" * 64,
        "config_sha256": "b" * 64,
        "policy_sha256": policy_sha256(context.policy),
        "plan_sha256": hashlib.sha256(
            json.dumps(
                data.model_dump(mode="json"),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode()
        ).hexdigest(),
        "edit_ids": frozenset({"ed1"}),
        "region_ids": frozenset({"r1"}),
        "deadline_at": now + timedelta(minutes=1),
        "evaluated_at": now,
        "service_id": "editor-1",
        "capability_id": "cap-1",
        "editor_seed": None,
        "_key": _PLACEMENT_RESOLUTION_KEY,
    }
    values.update(overrides)
    return RegistryResolvedPlacement(**values)


def test_candidate_roundtrip_never_grants_executable_authority() -> None:
    payload = placement_payload()
    data = PlacementPlanData.validate_payload(payload, context=validation_context())
    assert not isinstance(data, AuditPlan)
    assert validation_context().policy.placement_approval == "review_required"
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(json.loads(data.model_dump_json()), context=validation_context())
    with pytest.raises(ValidationError):
        AuditPlan.validate_payload(data, context=validation_context())


def test_same_bytes_process_authority_is_exact_and_not_serializable() -> None:
    payload = placement_payload()
    token = fixture_authority(payload)
    result = AuditPlan.validate_payload(
        payload,
        context=validation_context(),
        placement_authority=token,
    )
    assert result.edits[0].id == "ed1"
    with pytest.raises(AttributeError, match="immutable"):
        token.job_id = "other"
    with pytest.raises(TypeError, match="not serializable"):
        pickle.dumps(token)
    with pytest.raises(TypeError, match="registry resolution"):
        fixture_authority(payload, _key=object())


@pytest.mark.parametrize(
    "field,value",
    [
        ("plan_sha256", "c" * 64),
        ("policy_sha256", "c" * 64),
        ("edit_ids", frozenset({"invented"})),
        ("region_ids", frozenset({"invented"})),
    ],
)
def test_changed_authority_binding_refuses(field: str, value: object) -> None:
    payload = placement_payload()
    token = fixture_authority(payload, **{field: value})
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(
            payload,
            context=validation_context(),
            placement_authority=token,
        )


def test_plan_geometry_and_instruction_substitution_refuses() -> None:
    payload = placement_payload()
    token = fixture_authority(payload)
    changed = deepcopy(payload)
    changed["regions"][0]["box_xyxy_norm"][0] = 0.21
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(
            changed,
            context=validation_context(),
            placement_authority=token,
        )
    changed = deepcopy(payload)
    changed["edits"][0]["change_instruction"] += " plus another object"
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(changed, context=validation_context(), placement_authority=token)


def test_expiry_is_rechecked_at_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = placement_payload()
    token = fixture_authority(payload)
    monkeypatch.setattr(
        placement_authority_module,
        "time",
        ModuleView(placement_authority_module.time, monotonic=lambda: float("inf")),
    )
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(payload, context=validation_context(), placement_authority=token)


@given(
    st.one_of(
        st.none(), st.booleans(), st.integers(), st.text(), st.dictionaries(st.text(), st.text())
    )
)
def test_decoded_authority_values_never_cross_execution_boundary(value: object) -> None:
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(
            placement_payload(),
            context=validation_context(),
            placement_authority=value,
        )


def test_uninitialized_token_and_context_field_injection_refuse() -> None:
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(
            placement_payload(),
            context=validation_context(),
            placement_authority=object.__new__(RegistryResolvedPlacement),
        )
    context = validation_context().model_dump(mode="json")
    context["placement_authority"] = {"reviewed": True}
    with pytest.raises(ValidationError, match="Extra inputs"):
        AuditPlanValidationContext.model_validate(context)


def test_candidate_type_cannot_relax_other_permissions_or_single_group() -> None:
    payload = placement_payload()
    payload["edits"][0]["operation"] = "reshape_pose"
    with pytest.raises(ValidationError, match="pose-change"):
        PlacementPlanData.validate_payload(payload, context=validation_context())
    payload = placement_payload()
    payload["edits"].append({**payload["edits"][0], "id": "ed2"})
    with pytest.raises(ValidationError, match="ADD groups only"):
        PlacementPlanData.validate_payload(payload, context=validation_context())


def support_fixture(**overrides: Any) -> tuple[SupportAssemblyRequest, RegistryResolvedPlacement]:
    """Labeled assembly fixture preserving the production deterministic mask builder."""
    request = _request("placement", editor_seed=37)
    assert request.evidence is not None
    policy = request.policy.model_copy(update={"placement_approval": "review_required"})
    request = replace(
        request,
        policy=policy,
        evidence=replace(request.evidence, policy_sha256=policy_sha256(policy)),
    )
    assert request.evidence is not None and request.capabilities is not None
    token = fixture_authority(
        placement_payload(),
        job_id=request.job_id,
        config_sha256=request.reviewed_plan.provenance.config_sha256,
        policy_sha256=policy_sha256(policy),
        plan_sha256=request.reviewed_plan.provenance.plan_sha256,
        edit_ids=frozenset(edit.id for edit in request.reviewed_plan.plan.edits),
        region_ids=request.evidence.approved_placement_region_ids,
        capability_id=request.capabilities.capability_id,
        editor_seed=37,
    )
    if overrides:
        values = {
            key: getattr(token, key) for key in token.__slots__ if key != "_expires_monotonic"
        }
        values.update(overrides, evaluated_at=datetime.now(UTC))
        token = RegistryResolvedPlacement(**values)
    return request, token


def test_support_requires_authority_and_preserves_exact_box_mask() -> None:
    request, token = support_fixture()
    refused = assemble_correction_pipeline_input(
        request,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert refused.edit_request is None
    result = assemble_correction_pipeline_input(
        request,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=token,
        host_contact_base_fraction=1.0,
    )
    # R3: approved_scope is no longer an authority-free baseline, so the exact box mask
    # is compared with the independently rasterized fixture box (0.25-0.75 of 8 px).
    baseline = assemble_correction_pipeline_input(
        _request("placement", editor_seed=37),
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        host_contact_base_fraction=1.0,
    )
    assert baseline.edit_request is None
    assert baseline.support_reason_code == "placement_not_permitted"
    assert result.edit_request is not None
    assert result.diagnostic_support_mask_png == _mask((2, 2, 6, 6))


@pytest.mark.parametrize(
    "field,value",
    [
        ("job_id", "other-child"),
        ("config_sha256", "e" * 64),
        ("capability_id", "other-capability"),
        ("editor_seed", 38),
        ("region_ids", frozenset({"injected-region"})),
    ],
)
def test_support_refuses_cross_child_config_route_seed_and_region(
    field: str, value: object
) -> None:
    request, token = support_fixture(**{field: value})
    result = assemble_correction_pipeline_input(
        request,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=token,
        host_contact_base_fraction=1.0,
    )
    assert result.edit_request is None


def test_f4_dilation_refuses_before_any_editor_call() -> None:
    request, token = support_fixture()
    result = assemble_correction_pipeline_input(
        request,
        preservation_strategy=replace(_strategy(), mask_dilation_px=1),
        placement_authority=token,
        host_contact_base_fraction=1.0,
    )
    assert result.edit_request is None
    assert result.support_reason_code == "placement_support_dilation_forbidden"


def test_composer_compares_exact_request_after_transform_boundary() -> None:
    request, token = support_fixture()
    calls: list[EditRequest] = []

    def editor(request: EditRequest, instruction: CompiledEditorInstruction) -> EditorResult:
        """Labeled editor double; no provider execution."""
        calls.append(request)
        return EditorResult(
            request_id=request.request_id,
            capability_id=request.capabilities.capability_id,
            status=EditorResultStatus.UNSUPPORTED,
            reason_codes=("test_only",),
        )

    def visual_verifier(
        request: EditRequest,
        result: EditorResult,
        technical: TechnicalVerificationReport,
        *,
        final_candidate: ImagePayload | None = None,
    ) -> None:
        raise AssertionError("visual verification is outside this dispatch-boundary unit test")

    assert request.capabilities is not None
    route = CorrectionEditorRoute(
        capabilities=request.capabilities,
        editor=editor,
        technical_profile=TechnicalVerificationProfile(
            outside_support_mode="gate",
            max_candidate_bytes=1_048_576,
            max_image_pixels=64,
            max_outside_support_change_ratio=0.0,
            max_protected_change_ratio=0.0,
            pixel_change_threshold=0,
            fixed_canvas_width=None,
            fixed_canvas_height=None,
            preservation_metric=None,
            preservation=NATIVE_ONLY_PRESERVATION,
        ),
        visual_verifier=visual_verifier,
        verify_with_diagnostic_support=False,
        cancel_and_cleanup=lambda: None,
    )
    binding = ReviewedCorrectionComposer(
        route_resolver=lambda _caps: route, host_contact_base_fraction=None
    ).compose(
        "execution-test",
        request,
        placement_authority=token,
    )
    original = binding.work.edit_request
    assert original is not None
    # Invoke the real composed dispatch callable at its post-transform boundary.
    assert isinstance(binding.runner, MethodType)
    dispatch = cast(CorrectionPipeline, binding.runner.__self__)._editor
    assert dispatch(original, compile_edit_instruction(original)).reason_codes == ("test_only",)
    changed = original.model_copy(update={"request_id": "changed-after-transform"})
    assert dispatch(changed, compile_edit_instruction(changed)).reason_codes == (
        "placement_support_transform_unqualified",
    )
    assert original.native_mask is not None
    widened_bytes = _mask((0, 0, 8, 8))
    widened_image = original.native_mask.image.model_copy(
        update={
            "data": widened_bytes,
            "descriptor": original.native_mask.image.descriptor.model_copy(
                update={
                    "sha256": hashlib.sha256(widened_bytes).hexdigest(),
                    "byte_count": len(widened_bytes),
                }
            ),
        }
    )
    widened = original.model_copy(
        update={
            "native_mask": original.native_mask.model_copy(update={"image": widened_image}),
        }
    )
    assert dispatch(widened, compile_edit_instruction(widened)).reason_codes == (
        "placement_support_transform_unqualified",
    )
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["missing_configuration", "actor", "terminal"])
def test_real_registry_refuses_missing_config_cross_actor_and_terminal_child(
    tmp_path: Path,
    failure: str,
) -> None:
    store, fixture = persist_placement_fixture(tmp_path)
    proposal = fixture.proposal
    publication = store.get_placement_publication(proposal.proposal_id)
    assert publication is not None
    now = datetime.now(UTC)
    store.record_placement_decision(
        PlacementDecisionRecord(
            proposal.proposal_id,
            publication.proposal_sha256,
            "decision-1",
            "reviewer-1",
            "accept",
            now,
        ),
        expected_parent_etag=publication.parent_etag,
        evaluated_at=now,
    )
    child, _ = store.claim_reviewed_placement_fork(
        proposal.proposal_id,
        proposal_sha256=publication.proposal_sha256,
        config_sha256=proposal.config_sha256,
        child_idempotency_key="child-claim",
        evaluated_at=datetime.now(UTC),
    )
    if failure == "terminal":
        store.transition(child.job_id, CorrectionJobState.CANCELLED, expected_etag=child.etag)
    # An opaque object isolates the earlier actor/state gate; it cannot satisfy
    # actual resolved-configuration validation or produce a successful token.
    registry = ReviewedExecutionRegistry(
        store,
        config_sha256=proposal.config_sha256,
        resolved=None if failure == "missing_configuration" else object(),
    )
    with pytest.raises(ReviewedAuthorizationError):
        registry.resolve_placement(
            child.job_id,
            actor_id="other-actor" if failure == "actor" else proposal.parent_actor_id,
        )


def test_data_only_semantic_hash_matches_w2_without_mutating_input() -> None:
    data = valid_plan()
    saved = deepcopy(data)
    plan = AuditPlan.validate_payload(data, context=validation_context())
    assert semantic_payload_sha256(data) == semantic_content_sha256(plan)
    assert data == saved
    candidate = placement_payload()
    candidate_saved = deepcopy(candidate)
    assert len(semantic_payload_sha256(candidate)) == 64
    assert candidate == candidate_saved
    with pytest.raises(ValidationError, match="placement approval"):
        AuditPlan.validate_payload(candidate, context=validation_context())


@pytest.mark.asyncio
async def test_registry_compares_every_lineage_leaf_to_frozen_counterpart(
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.unit.test_reviewed_placement import integrated, packet

    composition, fixture, calls = integrated(tmp_path, project_root, monkeypatch)
    try:
        result = fork_reviewed_child(
            composition,
            packet(fixture),
            evaluated_at=datetime.now(UTC),
            reviewer_id="reviewer-1",
        )
        store = composition.runtime.store
        child_id = result.child_job_id
        assert child_id is not None
        actor_id = fixture.proposal.parent_actor_id
        assert composition.registry.resolve_placement(child_id, actor_id=actor_id) is not None
        original_records = store.artifacts_for_job(child_id)
        record = next(
            item
            for item in original_records
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        original_bytes = store.read_artifact(record.artifact_id)
        original = decode_lineage(original_bytes).model_dump(mode="json")
        read_artifact = store.read_artifact
        artifacts_for_job = store.artifacts_for_job

        def leaves(
            value: dict[str, Any],
            prefix: tuple[str, ...] = (),
        ) -> Iterator[tuple[tuple[str, ...], Any]]:
            for key, item in value.items():
                path = (*prefix, key)
                if isinstance(item, dict):
                    yield from leaves(item, path)
                else:
                    yield path, item

        # These formerly omitted values can change while the lineage remains
        # fully schema-valid. The resolver must compare their durable counterparts.
        formerly_omitted = {
            ("lineage_id",),
            ("semantic_content_sha256",),
            ("parent", "output_dir"),
            ("parent", "failure_codes"),
            ("parent", "qwen_receipt", "source_sha256"),
            ("parent", "qwen_receipt", "original_prompt_sha256"),
            ("parent", "qwen_receipt", "response_stage"),
            ("parent", "qwen_receipt", "response_sha256"),
            ("parent", "qwen_receipt", "response_artifact_relative_path"),
        }
        seen: set[tuple[str, ...]] = set()
        for path, value in leaves(original):
            changed = deepcopy(original)
            target = changed
            for part in path[:-1]:
                target = target[part]
            replacement: object
            if path[-1] == "response_stage":
                replacement = "schema_repair" if value == "audit_plan" else "audit_plan"
            elif isinstance(value, str) and len(value) == 64:
                replacement = "e" * 64 if value != "e" * 64 else "f" * 64
            elif isinstance(value, list):
                replacement = ["changed"]
            else:
                replacement = "changed"
            assert replacement != value
            target[path[-1]] = replacement
            payload = json.dumps(
                changed, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode()
            if path in formerly_omitted:
                decode_lineage(payload)
                seen.add(path)
            # Labeled corrupted-store read double updates integrity metadata too,
            # so rejection must come from strict data/authority binding, not stale SHA.
            forged_record = replace(
                record, sha256=hashlib.sha256(payload).hexdigest(), size_bytes=len(payload)
            )
            with monkeypatch.context() as patch:
                patch.setattr(
                    store,
                    "read_artifact",
                    lambda artifact_id, data=payload: (
                        data if artifact_id == record.artifact_id else read_artifact(artifact_id)
                    ),
                )
                patch.setattr(
                    store,
                    "artifacts_for_job",
                    lambda job_id, forged=forged_record: (
                        tuple(
                            forged if item.artifact_id == record.artifact_id else item
                            for item in original_records
                        )
                        if job_id == child_id
                        else artifacts_for_job(job_id)
                    ),
                )
                with pytest.raises(ReviewedAuthorizationError, match="placement"):
                    composition.registry.resolve_placement(child_id, actor_id=actor_id)
        assert seen == formerly_omitted
        assert composition.registry.resolve_placement(child_id, actor_id=actor_id) is not None
        assert not calls
    finally:
        await composition.runtime.close()


CLOUD_MODEL = "cloud-audit-model"


def cloud_receipt_payload(provider: str, model: str = CLOUD_MODEL) -> dict[str, Any]:
    """A v2 receipt as stored data only; no provider or response path is opened."""

    return {
        "schema_version": "audit-execution-v2",
        "provider_id": provider,
        "evidence_source": f"{provider}_live",
        "request_id": "job-1",
        "source_sha256": "1" * 64,
        "original_prompt_sha256": "2" * 64,
        "plan_sha256": "3" * 64,
        "model_id": model,
        "protocol": "observation_first_v1",
        "calls": [
            {
                "stage": "observations",
                "prompt_revision": "test-only",
                "call_id_sha256": "a" * 64,
                "request_sha256": "b" * 64,
                "response_sha256": "e" * 64,
                "response_artifact_relative_path": "test-only/audit.txt",
                "answering_model_id": model,
                "identity_verified": True,
            }
        ],
    }


# (stored provider, provenance provider, provenance model, provenance source, accepted)
CLOUD_PROVENANCE_CASES = [
    ("claude", "claude", CLOUD_MODEL, PlannerEvidenceSource.CLAUDE_LIVE, True),
    ("gemini", "gemini", CLOUD_MODEL, PlannerEvidenceSource.GEMINI_LIVE, True),
    ("claude", "gemini", CLOUD_MODEL, PlannerEvidenceSource.GEMINI_LIVE, False),
    ("claude", "claude", CLOUD_MODEL, PlannerEvidenceSource.GEMINI_LIVE, False),
    ("claude", "claude", "another-model", PlannerEvidenceSource.CLAUDE_LIVE, False),
    ("claude", "local", CLOUD_MODEL, PlannerEvidenceSource.CLAUDE_LIVE, False),
]


@pytest.mark.parametrize("path", ["human", "automatic"])
@pytest.mark.parametrize(
    ("stored_provider", "provider", "model", "source", "accepted"),
    CLOUD_PROVENANCE_CASES,
    ids=[
        "claude-ok",
        "gemini-ok",
        "provider-mismatch",
        "source-mismatch",
        "model-mismatch",
        "local-provenance",
    ],
)
def test_cloud_provenance_under_a_placement_authority_is_the_authoritys_own_receipt(
    path: str,
    stored_provider: str,
    provider: str,
    model: str,
    source: PlannerEvidenceSource,
    accepted: bool,
    tmp_path: Path,
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decision 555: Claude/Gemini provenance must name the receipt that placed this authority.

    The stored side is a cloud audit of ``stored_provider`` (model ``cloud-audit-model``).
    Labelled doubles replace only the reads of that stored receipt; the comparison itself is the
    registry's.
    """

    from types import SimpleNamespace

    import image_correction.reviewed_placement as placement_module
    from tests.unit.test_reviewed_placement import integrated

    composition, _fixture, _ = integrated(tmp_path, project_root, monkeypatch)
    registry = composition.registry
    authorization = SimpleNamespace(job_id="child-1", actor_id="actor-1")
    provenance = SimpleNamespace(
        planner_provider_id=provider, planner_model_id=model, evidence_source=source
    )
    authority = fixture_authority(
        placement_payload(),
        proposal_id="automatic-proposal-1" if path == "automatic" else "proposal-1",
    )
    receipt = show_source(cloud_receipt_payload(stored_provider))
    if path == "human":
        stored = SimpleNamespace(planner_provider_id=stored_provider, planner_model_id=CLOUD_MODEL)
        monkeypatch.setattr(placement_module, "validate_stored_proposal", lambda *_a, **_k: stored)
    else:
        evidence = json.dumps({"placement_receipt": receipt}).encode()
        monkeypatch.setattr(
            registry,
            "_verified_automatic",
            lambda *_a, **_k: (SimpleNamespace(planning_evidence=evidence), None),
        )
    bind = cast(Any, registry)._bind_cloud_provenance
    try:
        if accepted:
            bind(authorization, provenance, authority)
        else:
            with pytest.raises(ReviewedAuthorizationError, match="audit receipt binding changed"):
                bind(authorization, provenance, authority)
    finally:
        asyncio.run(composition.runtime.close())


@pytest.mark.parametrize("path", ["human", "automatic"])
def test_cloud_provenance_is_refused_when_the_authoritys_receipt_cannot_be_read(
    path: str, tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from tests.unit.test_reviewed_placement import integrated

    composition, _fixture, _ = integrated(tmp_path, project_root, monkeypatch)
    registry = composition.registry
    authority = fixture_authority(
        placement_payload(),
        proposal_id="automatic-proposal-1" if path == "automatic" else "no-such-proposal",
    )
    provenance = SimpleNamespace(
        planner_provider_id="claude",
        planner_model_id=CLOUD_MODEL,
        evidence_source=PlannerEvidenceSource.CLAUDE_LIVE,
    )
    try:
        with pytest.raises(ReviewedAuthorizationError, match="audit receipt binding changed"):
            cast(Any, registry)._bind_cloud_provenance(
                SimpleNamespace(job_id="child-1", actor_id="actor-1"), provenance, authority
            )
    finally:
        asyncio.run(composition.runtime.close())
