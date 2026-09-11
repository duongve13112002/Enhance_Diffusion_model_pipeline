from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from image_correction.service_contracts import (
    CapabilityDecision,
    CapabilityEvidence,
    EvidenceStatus,
    ExecutionDescriptor,
    LivenessEvidence,
    ModelDescriptor,
    ReadinessEvidence,
    RuntimeDescriptor,
    ServiceError,
    ServiceErrorCode,
    ServiceInfo,
    ServiceRequestMetadata,
    ServiceStatus,
    evaluate_service_request,
    unconfigured_service_info,
)


def test_unconfigured_info_is_truthful_and_has_distinct_evidence() -> None:
    info = unconfigured_service_info()

    assert info.status is ServiceStatus.NOT_READY
    assert info.models == ()
    assert info.liveness.status is EvidenceStatus.PASSED
    assert info.readiness.status is EvidenceStatus.NOT_EVALUATED
    assert info.capabilities == ()
    assert info.quality == ()


def test_ready_service_requires_readiness_evidence() -> None:
    with pytest.raises(ValidationError, match="passed readiness"):
        ServiceInfo(
            service_type="sam",
            status=ServiceStatus.READY,
            runtime=RuntimeDescriptor(name="transformers", version="5.0", build_revision="git-123"),
            execution=ExecutionDescriptor(),
            liveness=LivenessEvidence(status=EvidenceStatus.PASSED, probe_revision="probe-v1"),
            readiness=ReadinessEvidence(
                status=EvidenceStatus.NOT_EVALUATED,
                readiness_revision="ready-v1",
            ),
        )


def test_capability_evidence_cannot_replace_readiness_evidence() -> None:
    with pytest.raises(ValidationError, match="capability evidence requires"):
        ServiceInfo(
            service_type="sam",
            status=ServiceStatus.NOT_READY,
            runtime=RuntimeDescriptor(name="transformers", version="5.0", build_revision="git-123"),
            execution=ExecutionDescriptor(),
            liveness=LivenessEvidence(status=EvidenceStatus.PASSED, probe_revision="probe-v1"),
            readiness=ReadinessEvidence(
                status=EvidenceStatus.NOT_EVALUATED,
                readiness_revision="ready-v1",
            ),
            capabilities=(
                CapabilityEvidence(
                    capability="text-segmentation",
                    status=EvidenceStatus.PASSED,
                    evidence_revision="suite-v1",
                ),
            ),
        )


def test_public_contract_rejects_paths_and_unpinned_artifacts() -> None:
    with pytest.raises(ValidationError, match="filesystem paths"):
        RuntimeDescriptor(name="C:\\models\\sam", version="5.0", build_revision="git-123")
    with pytest.raises(ValidationError, match="immutable revision"):
        RuntimeDescriptor(name="transformers", version="5.0", build_revision="latest")

    model = ModelDescriptor(
        logical_id="sam3",
        artifact_revision="commit-123",
        artifact_manifest_sha256="sha256:" + "a" * 64,
        capabilities=("text-segmentation",),
        limits={"max_images": 1},
    )
    assert model.artifact_revision == "commit-123"


def test_request_metadata_binds_model_revision_and_idempotency() -> None:
    metadata = ServiceRequestMetadata(
        request_id="request-1",
        run_id="run-1",
        stage="segmentation",
        idempotency_key="idempotency-1",
        deadline="2026-09-11T14:00:00Z",
        expected_model_id="sam3",
        expected_artifact_revision="commit-123",
        required_capabilities=("text-segmentation",),
    )

    assert metadata.expected_model_id == "sam3"
    with pytest.raises(ValidationError, match="requires an expected model"):
        ServiceRequestMetadata(
            request_id="request-2",
            run_id="run-2",
            stage="segmentation",
            idempotency_key="idempotency-2",
            deadline="2026-09-11T14:00:00Z",
            expected_artifact_revision="commit-123",
        )


def test_request_metadata_requires_timezone_aware_deadline() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        ServiceRequestMetadata(
            request_id="request-3",
            run_id="run-3",
            stage="embedding",
            idempotency_key="idempotency-3",
            deadline="2026-09-11T14:00:00",
        )


def test_public_capability_names_may_describe_tokens_without_containing_a_secret() -> None:
    info = unconfigured_service_info()
    assert (
        CapabilityEvidence(
            capability="token-embedding",
            status=EvidenceStatus.NOT_EVALUATED,
            evidence_revision="capability-v1",
        ).capability
        == "token-embedding"
    )
    assert info.models == ()


def test_unknown_completion_cannot_be_marked_safe_to_retry() -> None:
    with pytest.raises(ValidationError, match="idempotent result lookup"):
        ServiceError(
            code=ServiceErrorCode.UNKNOWN_COMPLETION,
            message="editor-result-unknown",
            retryable=True,
        )


def ready_service_info() -> ServiceInfo:
    return ServiceInfo(
        service_type="segmentation",
        status=ServiceStatus.READY,
        runtime=RuntimeDescriptor(name="transformers", version="5.0", build_revision="git-123"),
        models=(
            ModelDescriptor(
                logical_id="sam3",
                artifact_revision="commit-123",
                artifact_manifest_sha256="sha256:" + "a" * 64,
                capabilities=("text-segmentation",),
                limits={"max-images": 1},
            ),
        ),
        execution=ExecutionDescriptor(concurrency_limit=1),
        liveness=LivenessEvidence(status=EvidenceStatus.PASSED, probe_revision="probe-v1"),
        readiness=ReadinessEvidence(
            status=EvidenceStatus.PASSED,
            readiness_revision="ready-v1",
            loaded_components=("sam3",),
        ),
        capabilities=(
            CapabilityEvidence(
                capability="text-segmentation",
                status=EvidenceStatus.PASSED,
                evidence_revision="capability-v1",
            ),
        ),
    )


def test_capability_gate_binds_deadline_model_revision_and_evidence() -> None:
    now = datetime(2026, 9, 11, tzinfo=UTC)
    request = ServiceRequestMetadata(
        request_id="request-1",
        run_id="run-1",
        stage="segmentation",
        idempotency_key="idempotency-1",
        deadline=now + timedelta(minutes=1),
        expected_model_id="sam3",
        expected_artifact_revision="commit-123",
        required_capabilities=("text-segmentation",),
    )

    assert (
        evaluate_service_request(request, ready_service_info(), observed_at=now).decision
        is CapabilityDecision.SUPPORTED
    )
    assert (
        evaluate_service_request(
            request.model_copy(update={"deadline": now}),
            ready_service_info(),
            observed_at=now,
        ).decision
        is CapabilityDecision.DEADLINE_EXCEEDED
    )
    assert (
        evaluate_service_request(
            request.model_copy(update={"required_capabilities": ("box-segmentation",)}),
            ready_service_info(),
            observed_at=now,
        ).decision
        is CapabilityDecision.UNSUPPORTED
    )


def test_capability_gate_rejects_ambiguous_evidence_and_naive_clock() -> None:
    info = ready_service_info()
    with pytest.raises(ValidationError, match="unique"):
        ServiceInfo.model_validate(
            {
                **info.model_dump(mode="json"),
                "capabilities": [
                    info.capabilities[0].model_dump(mode="json"),
                    info.capabilities[0].model_dump(mode="json"),
                ],
            }
        )
    request = ServiceRequestMetadata(
        request_id="request-1",
        run_id="run-1",
        stage="segmentation",
        idempotency_key="idempotency-1",
        deadline="2026-09-11T14:00:00Z",
    )
    with pytest.raises(ValueError, match="timezone"):
        evaluate_service_request(request, ready_service_info(), observed_at=datetime(2026, 9, 11))


def test_capability_gate_requires_a_listed_model_to_advertise_capability() -> None:
    now = datetime(2026, 9, 11, tzinfo=UTC)
    info = ready_service_info()
    altered = ServiceInfo.model_validate(
        {
            **info.model_dump(mode="json"),
            "models": [
                {
                    **info.models[0].model_dump(mode="json"),
                    "capabilities": [],
                }
            ],
        }
    )
    request = ServiceRequestMetadata(
        request_id="request-1",
        run_id="run-1",
        stage="segmentation",
        idempotency_key="idempotency-1",
        deadline=now + timedelta(minutes=1),
        required_capabilities=("text-segmentation",),
    )

    assert (
        evaluate_service_request(request, altered, observed_at=now).decision
        is CapabilityDecision.UNSUPPORTED
    )


def test_public_contracts_reject_prefixed_secrets_and_type_coercion() -> None:
    dummy = "prefix-hf_" + "x" * 24
    with pytest.raises(ValidationError, match="credentials"):
        ModelDescriptor(
            logical_id="sam3",
            artifact_revision="commit-123",
            artifact_manifest_sha256="sha256:" + "a" * 64,
            limits={dummy: 1},
        )
    with pytest.raises(ValidationError):
        ExecutionDescriptor(concurrency_limit=True)
    with pytest.raises(ValidationError):
        ServiceError(code=ServiceErrorCode.UNAVAILABLE, message="busy", retryable=1)


def test_public_model_collections_are_deeply_immutable() -> None:
    model = ready_service_info().models[0]
    with pytest.raises(TypeError):
        model.limits["new"] = 2  # type: ignore[index]
