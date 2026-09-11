"""Provider-neutral, evidence-bearing service contracts.

These schemas deliberately describe a service without exposing filesystem
locations, credentials, or mutable deployment labels.  A transport response is
not capability or quality evidence.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.immutables import deep_freeze, deep_thaw

PublicText = Annotated[str, Field(min_length=1, max_length=256)]
Revision = Annotated[str, Field(min_length=1, max_length=256)]
_SECRET_VALUE_PATTERN = re.compile(
    r"(?:hf_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{20,}|"
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
)
FrozenIntMapping = Annotated[
    Mapping[str, StrictInt],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, int]),
]


class EvidenceStatus(StrEnum):
    """Outcome for one independently versioned evidence record."""

    NOT_EVALUATED = "not_evaluated"
    PASSED = "passed"
    FAILED = "failed"


class ServiceStatus(StrEnum):
    """Current service readiness without inferring capability or quality."""

    NOT_READY = "not_ready"
    READY = "ready"
    FAILED = "failed"


class ServiceErrorCode(StrEnum):
    """Provider-neutral failures that callers can handle without vendor parsing."""

    INVALID_REQUEST = "invalid_request"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    OVERLOADED = "overloaded"
    UNAVAILABLE = "unavailable"
    OUT_OF_MEMORY = "out_of_memory"
    CANCELLED = "cancelled"
    UNKNOWN_COMPLETION = "unknown_completion"
    DEPENDENCY_FAILED = "dependency_failed"


class CapabilityDecision(StrEnum):
    """Bounded orchestration decision derived from current service evidence."""

    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    NEEDS_REVIEW = "needs_review"
    DEADLINE_EXCEEDED = "deadline_exceeded"


class ImmutablePublicModel(BaseModel):
    """Reject unknown fields and values that could disclose sensitive locations."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def reject_secret_or_path_text(cls, value: object) -> object:
        if not isinstance(value, str):
            return value

        if _SECRET_VALUE_PATTERN.search(value):
            raise ValueError("public service contracts must not contain credentials")
        if "\\" in value or "/" in value or "://" in value:
            raise ValueError("public service contracts must not contain filesystem paths or URLs")
        return value

    @model_validator(mode="after")
    def reject_nested_secret_or_path_text(self) -> ImmutablePublicModel:
        """Apply the public-data rule to collection elements as well as fields."""

        def validate(value: object) -> None:
            if isinstance(value, str):
                self.reject_secret_or_path_text(value)
            elif isinstance(value, Mapping):
                for key, item in value.items():
                    validate(key)
                    validate(item)
            elif isinstance(value, (tuple, list, set, frozenset)):
                for item in value:
                    validate(item)

        for field_value in self.__dict__.values():
            validate(field_value)
        return self


class RuntimeDescriptor(ImmutablePublicModel):
    """Pinned runtime identity used to interpret a service response."""

    name: PublicText
    version: PublicText
    build_revision: Revision

    @field_validator("build_revision")
    @classmethod
    def require_immutable_revision(cls, value: str) -> str:
        if value.casefold() in {"latest", "main", "master", "default", "stable"}:
            raise ValueError("build_revision must identify an immutable revision")
        return value


class ModelDescriptor(ImmutablePublicModel):
    """One loaded, immutable model artifact and its advertised interface."""

    logical_id: PublicText
    artifact_revision: Revision
    artifact_manifest_sha256: Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")]
    capabilities: tuple[PublicText, ...] = ()
    limits: FrozenIntMapping = Field(default_factory=dict)

    @field_validator("artifact_revision")
    @classmethod
    def require_immutable_revision(cls, value: str) -> str:
        if value.casefold() in {"latest", "main", "master", "default", "stable"}:
            raise ValueError("artifact_revision must identify an immutable revision")
        return value

    @field_validator("limits")
    @classmethod
    def require_non_negative_limits(cls, value: Mapping[str, int]) -> Mapping[str, int]:
        if any(limit < 0 for limit in value.values()):
            raise ValueError("model limits must be non-negative")
        return value


class LivenessEvidence(ImmutablePublicModel):
    """Evidence that a process answered a liveness probe at one point in time."""

    status: EvidenceStatus
    probe_revision: Revision
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReadinessEvidence(ImmutablePublicModel):
    """Evidence that all named runtime components loaded together."""

    status: EvidenceStatus
    readiness_revision: Revision
    loaded_components: tuple[PublicText, ...] = ()
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def passed_readiness_requires_components(self) -> ReadinessEvidence:
        if self.status is EvidenceStatus.PASSED and not self.loaded_components:
            raise ValueError("passed readiness requires loaded component evidence")
        return self


class CapabilityEvidence(ImmutablePublicModel):
    """A versioned proof for one requested behavior, not a transport assertion."""

    capability: PublicText
    status: EvidenceStatus
    evidence_revision: Revision
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    detail: PublicText | None = None


class QualityEvidence(ImmutablePublicModel):
    """A versioned labelled-evaluation outcome for one quality suite."""

    suite_id: PublicText
    status: EvidenceStatus
    evidence_revision: Revision
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    detail: PublicText | None = None


class ExecutionDescriptor(ImmutablePublicModel):
    """Current resource ownership facts without machine paths or environment dumps."""

    device_ids: tuple[StrictInt, ...] = ()
    concurrency_limit: Annotated[StrictInt, Field(ge=0)] = 0
    queue_depth: Annotated[StrictInt, Field(ge=0)] = 0
    artifact_ownership: PublicText = "project_managed"


class ServiceRequestMetadata(ImmutablePublicModel):
    """Replay-safe request metadata without payloads, paths, or credential fields."""

    request_id: PublicText
    run_id: PublicText
    stage: PublicText
    idempotency_key: PublicText
    deadline: datetime
    expected_model_id: PublicText | None = None
    expected_artifact_revision: Revision | None = None
    required_capabilities: tuple[PublicText, ...] = ()

    @field_validator("deadline")
    @classmethod
    def require_timezone_aware_deadline(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("deadline must include a timezone")
        return value

    @model_validator(mode="after")
    def revision_requires_expected_model(self) -> ServiceRequestMetadata:
        if self.expected_artifact_revision and not self.expected_model_id:
            raise ValueError("expected artifact revision requires an expected model identifier")
        if len(self.required_capabilities) != len(set(self.required_capabilities)):
            raise ValueError("required capabilities must be unique")
        return self


class ServiceError(ImmutablePublicModel):
    """A redacted, structured service failure with bounded retry guidance."""

    code: ServiceErrorCode
    message: PublicText
    retryable: StrictBool
    retry_after_seconds: Annotated[StrictInt, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def prevent_unsafe_unknown_completion_retry(self) -> ServiceError:
        if self.code is ServiceErrorCode.UNKNOWN_COMPLETION and self.retryable:
            raise ValueError("unknown completion requires idempotent result lookup before retry")
        return self


class ServiceInfo(ImmutablePublicModel):
    """Provider-neutral discovery response with separated evidence categories."""

    contract_version: str = "1"
    service_type: PublicText
    status: ServiceStatus
    runtime: RuntimeDescriptor
    models: tuple[ModelDescriptor, ...] = ()
    execution: ExecutionDescriptor
    liveness: LivenessEvidence
    readiness: ReadinessEvidence
    capabilities: tuple[CapabilityEvidence, ...] = ()
    quality: tuple[QualityEvidence, ...] = ()

    @field_validator("contract_version")
    @classmethod
    def require_supported_contract_version(cls, value: str) -> str:
        if value != "1":
            raise ValueError("unsupported service contract version")
        return value

    @model_validator(mode="after")
    def require_evidence_consistency(self) -> ServiceInfo:
        model_ids = [model.logical_id for model in self.models]
        capability_ids = [item.capability for item in self.capabilities]
        if len(model_ids) != len(set(model_ids)):
            raise ValueError("model logical identifiers must be unique")
        if len(capability_ids) != len(set(capability_ids)):
            raise ValueError("capability evidence identifiers must be unique")
        if (
            self.status is ServiceStatus.READY
            and self.readiness.status is not EvidenceStatus.PASSED
        ):
            raise ValueError("ready service status requires passed readiness evidence")
        if self.models and self.readiness.status is not EvidenceStatus.PASSED:
            raise ValueError("listed models require passed readiness evidence")
        if (
            any(item.status is EvidenceStatus.PASSED for item in self.capabilities)
            and self.readiness.status is not EvidenceStatus.PASSED
        ):
            raise ValueError("passed capability evidence requires passed readiness evidence")
        return self


class CapabilityGateResult(ImmutablePublicModel):
    """Redacted reason codes from evaluating one service request."""

    decision: CapabilityDecision
    reason_codes: tuple[PublicText, ...]
    matched_capabilities: tuple[PublicText, ...] = ()


def evaluate_service_request(
    request: ServiceRequestMetadata,
    service: ServiceInfo,
    *,
    observed_at: datetime | None = None,
) -> CapabilityGateResult:
    """Bind requested model/capabilities to current evidence without inference."""

    now = observed_at or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("capability evaluation time must include a timezone")
    if now >= request.deadline:
        return CapabilityGateResult(
            decision=CapabilityDecision.DEADLINE_EXCEEDED,
            reason_codes=("request-deadline-exceeded",),
        )

    review_reasons: list[str] = []
    unsupported_reasons: list[str] = []
    if service.status is not ServiceStatus.READY:
        review_reasons.append("service-not-ready")
    if service.readiness.status is not EvidenceStatus.PASSED:
        review_reasons.append("readiness-not-passed")

    selected_model: ModelDescriptor | None = None
    if request.expected_model_id is not None:
        selected_model = next(
            (model for model in service.models if model.logical_id == request.expected_model_id),
            None,
        )
        if selected_model is None:
            unsupported_reasons.append("expected-model-missing")
        elif (
            request.expected_artifact_revision is not None
            and selected_model.artifact_revision != request.expected_artifact_revision
        ):
            unsupported_reasons.append("artifact-revision-mismatch")

    evidence_by_capability = {item.capability: item for item in service.capabilities}
    matched: list[str] = []
    for capability in request.required_capabilities:
        evidence = evidence_by_capability.get(capability)
        if selected_model is not None:
            model_advertises = capability in selected_model.capabilities
        else:
            model_advertises = not service.models or any(
                capability in model.capabilities for model in service.models
            )
        if evidence is None or evidence.status is EvidenceStatus.FAILED or not model_advertises:
            unsupported_reasons.append("required-capability-unavailable")
        elif evidence.status is EvidenceStatus.NOT_EVALUATED:
            review_reasons.append("required-capability-not-evaluated")
        else:
            matched.append(capability)

    if unsupported_reasons:
        decision = CapabilityDecision.UNSUPPORTED
        reasons = tuple(dict.fromkeys(unsupported_reasons + review_reasons))
    elif review_reasons:
        decision = CapabilityDecision.NEEDS_REVIEW
        reasons = tuple(dict.fromkeys(review_reasons))
    else:
        decision = CapabilityDecision.SUPPORTED
        reasons = ("all-required-capabilities-passed",)
    return CapabilityGateResult(
        decision=decision,
        reason_codes=reasons,
        matched_capabilities=tuple(matched),
    )


def unconfigured_service_info() -> ServiceInfo:
    """Return the truthful discovery record used before a model is configured."""

    return ServiceInfo(
        service_type="correction-orchestrator",
        status=ServiceStatus.NOT_READY,
        runtime=RuntimeDescriptor(
            name="image-correction",
            version="foundation",
            build_revision="service-contract-v1",
        ),
        execution=ExecutionDescriptor(),
        liveness=LivenessEvidence(
            status=EvidenceStatus.PASSED,
            probe_revision="service-contract-v1",
        ),
        readiness=ReadinessEvidence(
            status=EvidenceStatus.NOT_EVALUATED,
            readiness_revision="service-contract-v1",
        ),
    )
