from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from image_correction.config import load_runtime_settings
from image_correction.contracts import CorrectionRequest
from image_correction.orchestration import (
    ArtifactKind,
    ArtifactRecord,
    ArtifactRegistry,
    CorrectionResult,
    InMemoryJobQueue,
    JobState,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.references import (
    ApplicabilityGate,
    BindingDecision,
    BindingStrength,
    GateName,
    GateState,
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
    evaluate_reference_binding,
)
from image_correction.resources import ResourceManager, ResourceState
from image_correction.service_contracts import (
    CapabilityDecision,
    ServiceRequestMetadata,
    ServiceStatus,
    evaluate_service_request,
    unconfigured_service_info,
)


def test_foundation_flow_is_traceable_and_truthfully_stops_before_models(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    request = CorrectionRequest(
        request_id="request-1",
        original_prompt='{"object":"tower","location":"lake"}',
        enhanced_prompt="detailed evening scene",
        source_image_id="generated-1",
        source_sha256="a" * 64,
        source_size={"width": 512, "height": 512},
        user_selections={},
        explicit_reference_ids=["reference-1"],
        policy={"preservation_mode": "pixel_exact"},
        provider_profile_id=resolved.settings.profile,
        output_dir="runs/request-1",
        upstream_metadata={"generator": "fixture"},
    )
    original = build_prompt_envelope(
        prompt_id="prompt-original",
        role=PromptRole.ORIGINAL,
        raw_content=request.original_prompt,
        declared_format=PromptFormat.JSON,
    )
    enhanced = build_prompt_envelope(
        prompt_id="prompt-enhanced",
        role=PromptRole.ENHANCED,
        raw_content=request.enhanced_prompt or "unavailable",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )

    candidate = ReferenceBindingCandidate(
        binding_id="binding-1",
        requirement_id="requirement-1",
        target_entity_id="entity-1",
        reference_asset_id="reference-1",
        reference_version_id="reference-version-1",
        reference_sha256="b" * 64,
        rights_policy_id="rights-1",
        reference_role=ReferenceRole.COMPONENT_EVIDENCE,
        binding_strength=BindingStrength.MUST_MATCH,
        applicability_gates=tuple(
            ApplicabilityGate(name=name, state=GateState.PASS) for name in GateName
        ),
        required_rights_actions={RightsAction.USE_AS_EDITOR_INPUT},
        requested_transfers={"geometry"},
        transfer_policy=TransferPolicy(allowed_properties={"geometry"}),
    )
    binding = evaluate_reference_binding(
        candidate,
        RightsPolicy(
            policy_id="rights-1",
            version_id="rights-version-1",
            permissions={RightsAction.USE_AS_EDITOR_INPUT: RightsDecision.GRANTED},
        ),
    )

    events: list[str] = []
    resources = ResourceManager()
    resources.register(
        "foundation-worker",
        start=lambda: events.append("start"),
        stop=lambda: events.append("stop"),
    )
    queue = InMemoryJobQueue(max_pending=1)
    queue.submit(request.request_id)
    running = queue.acquire_next()
    with resources.use("foundation-worker"):
        service_info = unconfigured_service_info()
        capability_gate = evaluate_service_request(
            ServiceRequestMetadata(
                request_id=request.request_id,
                run_id="run-1",
                stage="segmentation",
                idempotency_key="foundation-fixture-1",
                deadline=datetime(2026, 9, 11, tzinfo=UTC) + timedelta(minutes=1),
                expected_model_id="sam3",
                required_capabilities=("text-segmentation",),
            ),
            service_info,
            observed_at=datetime(2026, 9, 11, tzinfo=UTC),
        )
        assert running is not None and running.state is JobState.RUNNING
        assert binding.decision is BindingDecision.ACCEPTED
        assert service_info.status is ServiceStatus.NOT_READY
        assert capability_gate.decision is CapabilityDecision.UNSUPPORTED
        queue.complete(
            request.request_id,
            JobState.UNSUPPORTED,
            reason="required-capability-unavailable",
        )

    assert original.authoritative is True
    assert enhanced.authoritative is False
    assert queue.records[request.request_id].state is JobState.UNSUPPORTED
    assert resources.snapshot()["foundation-worker"] == (ResourceState.STOPPED, 0)
    assert events == ["start", "stop"]


def test_request_queue_and_artifact_ownership_share_logical_ids() -> None:
    request = CorrectionRequest(
        request_id="request:one",
        original_prompt="lake",
        source_image_id="generated-1",
        source_sha256="a" * 64,
        source_size={"width": 64, "height": 64},
        user_selections={},
        explicit_reference_ids=[],
        policy={},
        provider_profile_id="dev",
        output_dir="runs/custom-run",
        upstream_metadata={"generator": "fixture"},
    )
    queue = InMemoryJobQueue(max_pending=1)
    queue.submit(request.request_id)
    queue.acquire_next()
    completed = queue.complete(request.request_id, JobState.COMPLETED)
    artifact = ArtifactRecord(
        artifact_id="corrected-1",
        owner_job_id=request.request_id,
        kind=ArtifactKind.CORRECTED_IMAGE,
        run_directory=request.output_dir,
        relative_path=f"{request.output_dir}/corrected.png",
        sha256="b" * 64,
    )
    registry = ArtifactRegistry()
    registry.register(artifact)
    result = CorrectionResult(
        job_id=request.request_id,
        state=completed.state,
        artifacts=registry.for_job(request.request_id),
    )

    assert result.artifacts == (artifact,)
