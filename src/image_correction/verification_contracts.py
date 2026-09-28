"""Strict visual-verification and application-owned provenance contracts."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SkipValidation,
    StrictBool,
    ValidationInfo,
    field_validator,
    model_validator,
)

from image_correction.audit_plan import RequirementStatus
from image_correction.contracts import RegistryId, Sha256Digest

MAX_VERIFICATION_ITEMS = 512
MAX_EVIDENCE_TEXT = 4_096
MAX_UNCERTAINTY_TEXT = 2_048
_VERIFICATION_CONTEXT_KEY = "verification_validation_context"


class VerificationModel(BaseModel):
    """Base for immutable records that reject undocumented fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


BoundedEvidence = Annotated[str, Field(min_length=1, max_length=MAX_EVIDENCE_TEXT)]
BoundedUncertainty = Annotated[str, Field(min_length=1, max_length=MAX_UNCERTAINTY_TEXT)]


def _require_nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("text must contain at least one non-whitespace character")
    return value


class FrozenRequirement(VerificationModel):
    """Trusted applicability and importance for one frozen ledger requirement."""

    requirement_id: RegistryId
    mandatory: StrictBool
    applicable: StrictBool = True


class FrozenPreservationGoal(VerificationModel):
    """Trusted applicability and importance for one application preservation goal."""

    preservation_id: RegistryId
    mandatory: StrictBool


class RequirementCheck(VerificationModel):
    """Visual evidence for exactly one frozen requirement."""

    requirement_id: RegistryId
    status: RequirementStatus
    evidence: BoundedEvidence

    @field_validator("evidence")
    @classmethod
    def require_evidence(cls, value: str) -> str:
        return _require_nonblank(value)


class PreservationStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    UNVERIFIABLE = "unverifiable"


class PreservationCheck(VerificationModel):
    """Visual evidence for exactly one frozen preservation goal."""

    preservation_id: RegistryId
    status: PreservationStatus
    evidence: BoundedEvidence

    @field_validator("evidence")
    @classmethod
    def require_evidence(cls, value: str) -> str:
        return _require_nonblank(value)


class NewIssueSeverity(StrEnum):
    BLOCKING = "blocking"
    NONBLOCKING = "nonblocking"
    UNCERTAIN = "uncertain"


class NewIssue(VerificationModel):
    """A candidate defect that was not an original repair requirement."""

    description: BoundedEvidence
    affected_requirement_ids: Annotated[
        tuple[RegistryId, ...], Field(max_length=MAX_VERIFICATION_ITEMS)
    ]
    severity: NewIssueSeverity

    @field_validator("description")
    @classmethod
    def require_description(cls, value: str) -> str:
        return _require_nonblank(value)

    @field_validator("affected_requirement_ids")
    @classmethod
    def require_unique_requirement_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("affected requirement IDs must be unique")
        return value


class VerificationRecommendation(StrEnum):
    ACCEPT = "accept"
    REVIEW = "review"
    REJECT = "reject"


class VerificationValidationContext(VerificationModel):
    """Application-owned registries used to validate untrusted verifier JSON."""

    requirements: Annotated[
        tuple[FrozenRequirement, ...], Field(min_length=1, max_length=MAX_VERIFICATION_ITEMS)
    ]
    preservation_goals: Annotated[
        tuple[FrozenPreservationGoal, ...], Field(max_length=MAX_VERIFICATION_ITEMS)
    ] = ()

    @model_validator(mode="after")
    def require_unique_frozen_ids(self) -> Self:
        requirement_ids = [item.requirement_id for item in self.requirements]
        preservation_ids = [item.preservation_id for item in self.preservation_goals]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("frozen requirement IDs must be unique")
        if len(preservation_ids) != len(set(preservation_ids)):
            raise ValueError("frozen preservation IDs must be unique")
        return self


class VerificationPayload(VerificationModel):
    """Wire-schema V06 verifier output before trusted provenance is attached."""

    schema_version: Literal["0.5"]
    stage: Literal["verify"]
    checks: Annotated[
        tuple[RequirementCheck, ...], Field(min_length=1, max_length=MAX_VERIFICATION_ITEMS)
    ]
    preservation_checks: Annotated[
        tuple[PreservationCheck, ...], Field(max_length=MAX_VERIFICATION_ITEMS)
    ]
    new_issues: Annotated[tuple[NewIssue, ...], Field(max_length=MAX_VERIFICATION_ITEMS)]
    uncertainties: Annotated[
        tuple[BoundedUncertainty, ...], Field(max_length=MAX_VERIFICATION_ITEMS)
    ]
    recommendation: VerificationRecommendation

    @field_validator("uncertainties")
    @classmethod
    def require_unique_uncertainties(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("uncertainties must be unique")
        for item in value:
            _require_nonblank(item)
        return value

    @classmethod
    def validate_payload(
        cls,
        payload: object,
        *,
        context: VerificationValidationContext,
    ) -> Self:
        """Validate untrusted verifier JSON against complete frozen registries."""

        return cls.model_validate(payload, context={_VERIFICATION_CONTEXT_KEY: context})

    @model_validator(mode="after")
    def validate_complete_coverage(self, info: ValidationInfo) -> Self:
        if isinstance(info.context, VerificationValidationContext):
            context_value: object | None = info.context
        elif isinstance(info.context, Mapping):
            context_value = info.context.get(_VERIFICATION_CONTEXT_KEY)
        else:
            context_value = None
        if not isinstance(context_value, VerificationValidationContext):
            raise ValueError("verification validation requires trusted application context")
        context = context_value

        expected_requirements = {item.requirement_id: item for item in context.requirements}
        expected_preservations = {item.preservation_id: item for item in context.preservation_goals}
        check_ids = [item.requirement_id for item in self.checks]
        preservation_ids = [item.preservation_id for item in self.preservation_checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("verification requirement IDs must be unique")
        if len(preservation_ids) != len(set(preservation_ids)):
            raise ValueError("verification preservation IDs must be unique")
        if set(check_ids) != set(expected_requirements):
            raise ValueError("verification must cover every frozen requirement ID exactly once")
        if set(preservation_ids) != set(expected_preservations):
            raise ValueError("verification must cover every frozen preservation ID exactly once")

        for check in self.checks:
            expected = expected_requirements[check.requirement_id]
            if expected.applicable and check.status is RequirementStatus.NOT_APPLICABLE:
                raise ValueError("an applicable requirement cannot be marked not_applicable")
            if not expected.applicable and check.status is not RequirementStatus.NOT_APPLICABLE:
                raise ValueError("an inapplicable requirement must be marked not_applicable")
        affected_ids = {
            requirement_id
            for issue in self.new_issues
            for requirement_id in issue.affected_requirement_ids
        }
        if not affected_ids.issubset(expected_requirements):
            raise ValueError("new issues may reference only frozen requirement IDs")
        return self


class VerificationEvidenceSource(StrEnum):
    LIVE_SERVICE = "live_service"
    REVIEWED_REPLAY = "reviewed_replay"
    LUNA_AGENT_SIMULATION = "luna_agent_simulation"


class VerificationProvenance(VerificationModel):
    """Trusted application metadata kept outside model-produced verifier JSON."""

    verifier_provider_id: RegistryId
    verifier_model_id: RegistryId
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    evidence_source: VerificationEvidenceSource
    prompt_revision: Literal["V06", "OBSERVATION_VERIFY_V01", "OBSERVATION_VERIFY_V02"]
    prompt_sha256: Sha256Digest
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    replay_reviewed: StrictBool = False

    @model_validator(mode="after")
    def validate_replay_boundary(self) -> Self:
        is_replay = self.evidence_source in {
            VerificationEvidenceSource.REVIEWED_REPLAY,
            VerificationEvidenceSource.LUNA_AGENT_SIMULATION,
        }
        if is_replay != self.replay_reviewed:
            raise ValueError("replay evidence must have an explicit reviewed state")
        return self

    @property
    def is_independent_from_planner(self) -> bool:
        """Derive independence from identities; never accept a self-claimed flag."""

        if self.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION:
            return False
        return (
            self.verifier_provider_id,
            self.verifier_model_id,
        ) != (
            self.planner_provider_id,
            self.planner_model_id,
        )


class VerificationReport(VerificationModel):
    """Validated model evidence paired with separately trusted provenance."""

    payload: SkipValidation[VerificationPayload]
    provenance: VerificationProvenance

    @model_validator(mode="after")
    def require_candidate_binding(self) -> Self:
        if not isinstance(self.payload, VerificationPayload):
            raise ValueError("payload must already be validated against frozen registries")
        if self.provenance.candidate_sha256 == self.provenance.source_sha256:
            raise ValueError("visual verification provenance must bind a distinct candidate")
        return self
