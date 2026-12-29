"""Strict visual-verification and application-owned provenance contracts."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SkipValidation,
    StrictBool,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_validator,
)

from image_correction.audit_plan import RequirementStatus
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.count_observation import (
    COMPARABLE_BOUNDS,
    CountBound,
    CountDirection,
    CountObservation,
)
from image_correction.vlm_provider_ids import PROVIDER_OPENAI

MAX_VERIFICATION_ITEMS = 512
MAX_EVIDENCE_TEXT = 4_096
MAX_UNCERTAINTY_TEXT = 2_048
_VERIFICATION_CONTEXT_KEY = "verification_validation_context"


class VerificationModel(BaseModel):
    """Base for immutable records that reject undocumented fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


BoundedEvidence = Annotated[str, Field(min_length=1, max_length=MAX_EVIDENCE_TEXT)]
BoundedUncertainty = Annotated[str, Field(min_length=1, max_length=MAX_UNCERTAINTY_TEXT)]
# Protocol-bound: the wire value of the `prompts/` template set revision (vlm_prompts
# PROMPT_REVISION) that stored provenance carries; older than, and unrelated to, the
# OBSERVATION_VERIFY_V10 call protocol.
LegacyVisualRevision = Literal["V06"]
LEGACY_VISUAL_REVISION: Final[LegacyVisualRevision] = "V06"


def _require_nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("text must contain at least one non-whitespace character")
    return value


class FrozenRequirement(VerificationModel):
    """Trusted applicability and importance for one frozen ledger requirement."""

    requirement_id: RegistryId
    mandatory: StrictBool
    applicable: StrictBool = True
    # Decision 502 (T-PLACE-NA): the reviewed plan's placing model wrote ``not_applicable`` but
    # the row stays open for the independent verifier, which may judge it ``not_applicable``
    # itself. Only an automatic boxes placement freezes it (``CorrectionPipelineInput``); the
    # result gate alone never turns it into a pass. Off the wire when False.
    placer_not_applicable: StrictBool = Field(default=False, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def open_row_is_applicable(self) -> Self:
        if self.placer_not_applicable and not self.applicable:
            raise ValueError("a placer-not-applicable row stays open, so it is applicable")
        return self


class FrozenPreservationGoal(VerificationModel):
    """Trusted applicability and importance for one application preservation goal."""

    preservation_id: RegistryId
    mandatory: StrictBool


class RequirementCheck(VerificationModel):
    """Visual evidence for exactly one frozen requirement."""

    requirement_id: RegistryId
    status: RequirementStatus
    evidence: BoundedEvidence
    # Decision 295 F1: the count reading of a COUNT check; absent everywhere else, so a
    # check without one serializes exactly as before.
    count: CountObservation | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("evidence")
    @classmethod
    def require_evidence(cls, value: str) -> str:
        return _require_nonblank(value)

    @model_validator(mode="after")
    def require_consistent_count(self) -> Self:
        # A satisfied count needs an observed integer and, for a comparable bound, a match
        # (a comparable bound with no number compares as unknown and is never satisfied); a
        # relative one needs a typed match against SOURCE plus the change (decision 302c).
        count = self.count
        if (
            count is not None
            and self.status is RequirementStatus.SATISFIED
            and (
                count.observed is None
                or (count.form in COMPARABLE_BOUNDS and count.direction is not CountDirection.MATCH)
                or (
                    count.form is CountBound.RELATIVE
                    and (not count.typed or count.direction is not CountDirection.MATCH)
                )
            )
        ):
            raise ValueError("a satisfied count check must have a matching observed count")
        return self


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


class StructuralObjectCount(VerificationModel):
    """One source/candidate object identity or category compared without merging counts."""

    object_id: RegistryId
    description: BoundedEvidence
    source_count: StrictInt = Field(ge=0)
    candidate_count: StrictInt = Field(ge=0)

    @field_validator("description")
    @classmethod
    def require_description(cls, value: str) -> str:
        return _require_nonblank(value)

    @model_validator(mode="after")
    def require_observed_object(self) -> Self:
        if self.source_count == 0 and self.candidate_count == 0:
            raise ValueError("an inventory row must describe an object in at least one image")
        return self


class StructuralComparison(VerificationModel):
    """Explicit pairwise scene comparison; completeness is a verifier observation."""

    schema_version: Literal["global-structure-v1"]
    source_inventory_complete: StrictBool
    candidate_inventory_complete: StrictBool
    objects: Annotated[tuple[StructuralObjectCount, ...], Field(max_length=MAX_VERIFICATION_ITEMS)]
    protected_identity: PreservationStatus
    layout: PreservationStatus
    inventory_evidence: BoundedEvidence
    identity_evidence: BoundedEvidence
    layout_evidence: BoundedEvidence

    @field_validator("inventory_evidence", "identity_evidence", "layout_evidence")
    @classmethod
    def require_comparison_evidence(cls, value: str) -> str:
        return _require_nonblank(value)

    @model_validator(mode="after")
    def unique_objects(self) -> Self:
        ids = [item.object_id for item in self.objects]
        if len(ids) != len(set(ids)):
            raise ValueError("structural inventory object IDs must be unique")
        return self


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
    structural_comparison: StructuralComparison | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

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
            if (
                expected.applicable
                and not expected.placer_not_applicable
                and check.status is RequirementStatus.NOT_APPLICABLE
            ):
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


# Protocol-bound lineage allowlist. Transport/configuration names are not providers.
# Unknown IDs refuse; no model-name inference participates in independence.
# Decision 456: ``local`` / ``claude`` / ``gemini`` are the registry ids; the retired spellings
# (``qwen``, ``qwen-requirement-planner``, ``claude-api``) stay as keys so a stored record still
# reads, and a stored ``qwen`` and a current ``local`` are the same lineage.
_PROVIDER_LINEAGES = {
    "local": "local",
    "qwen": "local",
    "qwen-requirement-planner": "local",
    "anthropic": "claude",
    "codex": "codex",
    "codex-replay": "codex",
    "human-review": "human",
    "gemini": "gemini",
    "gemini-flash-lite-planner": "gemini",
    "gemini-diagnostic": "gemini",
    "gemini-developer-api": "gemini",
    "gemini_developer_api": "gemini",
    "gemini-fallback": "gemini",
    "claude-api": "claude",
    "claude-api-planner": "claude",
    "claude": "claude",
}


def provider_lineage_identity(provider_id: str) -> str:
    if provider_id == PROVIDER_OPENAI:
        return provider_id
    try:
        return _PROVIDER_LINEAGES[provider_id]
    except KeyError:
        raise ValueError("verification provider identity is not allowlisted") from None


VerificationIndependenceScope = Literal["trust_all", "model", "provider"]
VerificationRelation = Literal["same_model", "same_provider_different_model", "different_provider"]


def verification_relation(
    planner_provider: str, planner_model: str, verifier_provider: str, verifier_model: str
) -> VerificationRelation:
    # Lineage compares identities. Attestation authority is checked separately.
    planner = provider_lineage_identity(planner_provider)
    if planner != provider_lineage_identity(verifier_provider):
        return "different_provider"
    return "same_model" if planner_model == verifier_model else "same_provider_different_model"


def verification_trust(
    relation: VerificationRelation, scope: VerificationIndependenceScope
) -> bool:
    """One policy derivation shared by provenance and acceptance consumers."""
    if relation not in {"same_model", "same_provider_different_model", "different_provider"}:
        raise ValueError("verification relation is invalid")
    if scope == "trust_all":
        return True
    if scope == "model":
        return relation != "same_model"
    if scope == "provider":
        return relation == "different_provider"
    raise ValueError("verification independence scope is invalid")


VerificationCheckKind = Literal["requirement", "preservation", "global_structure"]
# Protocol-bound id of the single structural-comparison check in a merge record.
GLOBAL_STRUCTURE_CHECK_ID = "global_structure"


def unverified_check_uncertainty(
    kind: Literal["requirement", "preservation"], check_id: str
) -> str:
    """The application's own uncertainty sentence for one check left unverifiable."""

    label = "Requirement" if kind == "requirement" else "Preservation"
    return f"{label} {check_id} could not be verified."


class VerificationCheckRef(VerificationModel):
    """One merged check named by kind and frozen registry id."""

    kind: VerificationCheckKind
    check_id: RegistryId

    @model_validator(mode="after")
    def structural_id(self) -> Self:
        if (self.kind == "global_structure") != (self.check_id == GLOBAL_STRUCTURE_CHECK_ID):
            raise ValueError("the structural comparison is the one global_structure check")
        return self


class VerificationEscalation(VerificationModel):
    """Decision 236 label on a Claude verification, with the decision 242 merge record.

    The local raw evidence stays in the evidence store under ``local_evidence_request_id``
    (absent when the window routed the job before any local call) and Claude's under
    ``claude_evidence_request_id``. Without a usable local report (``not_run``, ``error``)
    the report is Claude's alone. With one (``unverifiable``) the report is the per-check
    merge: ``claude_filled`` lists checks only Claude judged, ``disagreements`` the checks
    where one verifier passed and the other failed (merged as failed), and
    ``local_provenance`` keeps the local verifier's identity so trust needs both.
    """

    trigger: Literal["per_request", "failure_rate_window"]
    local_outcome: Literal["error", "unverifiable", "not_run"]
    local_error_code: RegistryId | None = None
    local_evidence_request_id: RegistryId | None = None
    claude_evidence_request_id: RegistryId
    local_provenance: VerificationProvenance | None = None
    claude_filled: Annotated[
        tuple[VerificationCheckRef, ...], Field(max_length=2 * MAX_VERIFICATION_ITEMS + 1)
    ] = ()
    disagreements: Annotated[
        tuple[VerificationCheckRef, ...], Field(max_length=2 * MAX_VERIFICATION_ITEMS + 1)
    ] = ()

    @model_validator(mode="after")
    def validate_local_record(self) -> Self:
        if (self.local_outcome == "not_run") != (self.trigger == "failure_rate_window"):
            raise ValueError("only a window-routed escalation skips the local verifier")
        if (self.local_error_code is not None) != (self.local_outcome == "error"):
            raise ValueError("a local error code belongs exactly to a local error")
        if (self.local_evidence_request_id is None) != (self.local_outcome == "not_run"):
            raise ValueError("a local attempt names its evidence request")
        if self.claude_evidence_request_id == self.local_evidence_request_id:
            raise ValueError("local and Claude evidence keep separate request ids")
        merged = self.local_outcome == "unverifiable"
        if (self.local_provenance is not None) != merged:
            raise ValueError("exactly a merged report keeps the local verifier provenance")
        if not merged and (self.claude_filled or self.disagreements):
            raise ValueError("only a merged report records filled or disagreeing checks")
        refs = [*self.claude_filled, *self.disagreements]
        if len(refs) != len(set(refs)):
            raise ValueError("a merged check is either filled by Claude or disagreeing, once")
        local = self.local_provenance
        if local is not None and (
            local.escalation is not None
            or provider_lineage_identity(local.verifier_provider_id) == "claude"
        ):
            raise ValueError("the merged local provenance must be the local verifier's own")
        return self


class VerificationProvenance(VerificationModel):
    """Trusted application metadata kept outside model-produced verifier JSON."""

    independence_scope: VerificationIndependenceScope
    relation: VerificationRelation
    verifier_provider_id: RegistryId
    verifier_model_id: RegistryId
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    evidence_source: VerificationEvidenceSource
    verifier_runtime_revision: RegistryId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # V04/V05 (decision 295 F1): V02/V03 with count fields on COUNT items; V06/V07 (decision
    # 302c): V04/V05 with the SOURCE count on the rows whose change the application reads.
    prompt_revision: Literal[
        LegacyVisualRevision,
        "OBSERVATION_VERIFY_V01",
        "OBSERVATION_VERIFY_V02",
        "OBSERVATION_VERIFY_V03",
        "OBSERVATION_VERIFY_V08",
        "OBSERVATION_VERIFY_V09",
        "OBSERVATION_VERIFY_V10",
        "OBSERVATION_VERIFY_V11",
        # Decision 940: the blind count protocol (V08-V11 stay readable as retired evidence).
        "OBSERVATION_VERIFY_V12",
        "OBSERVATION_VERIFY_V13",
        "OBSERVATION_VERIFY_V14",
        "OBSERVATION_VERIFY_V15",
        "OBSERVATION_VERIFY_V16",
        "OBSERVATION_VERIFY_V17",
        "OBSERVATION_VERIFY_V18",
        "OBSERVATION_VERIFY_V19",
        "OBSERVATION_VERIFY_V20",
        "OBSERVATION_VERIFY_V21",
    ]
    prompt_sha256: Sha256Digest
    source_sha256: Sha256Digest
    candidate_sha256: Sha256Digest
    replay_reviewed: StrictBool = False
    # Omitted unless escalated, so existing provenance serializes unchanged.
    escalation: VerificationEscalation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def derive_relation(cls, value: object) -> object:
        if isinstance(value, Mapping):
            fields = (
                "planner_provider_id",
                "planner_model_id",
                "verifier_provider_id",
                "verifier_model_id",
            )
            identities = [value.get(field) for field in fields]
            if all(isinstance(identity, str) for identity in identities):
                result = dict(value)
                expected = verification_relation(*(str(identity) for identity in identities))
                if "relation" in result and result["relation"] != expected:
                    raise ValueError("verification relation must match explicit identities")
                result["relation"] = expected
                return result
        return value

    @model_validator(mode="after")
    def validate_replay_boundary(self) -> Self:
        if (
            provider_lineage_identity(self.verifier_provider_id) == "claude"
            and self.verifier_runtime_revision != "anthropic-1.12.1"
        ):
            raise ValueError("Claude verification must bind the pinned SDK revision")
        is_replay = self.evidence_source in {
            VerificationEvidenceSource.REVIEWED_REPLAY,
            VerificationEvidenceSource.LUNA_AGENT_SIMULATION,
        }
        if is_replay != self.replay_reviewed:
            raise ValueError("replay evidence must have an explicit reviewed state")
        if self.escalation is not None and (
            provider_lineage_identity(self.verifier_provider_id) != "claude"
            or self.evidence_source is not VerificationEvidenceSource.LIVE_SERVICE
        ):
            raise ValueError("only live Claude verification can carry an escalation label")
        local = None if self.escalation is None else self.escalation.local_provenance
        if local is not None and (
            local.source_sha256 != self.source_sha256
            or local.candidate_sha256 != self.candidate_sha256
            or local.planner_provider_id != self.planner_provider_id
            or local.planner_model_id != self.planner_model_id
            or local.independence_scope != self.independence_scope
        ):
            raise ValueError("a merged verification binds both verifiers to the same inputs")
        return self

    @property
    def is_independent_from_planner(self) -> bool:
        """Derive independence from identities; never accept a self-claimed flag."""

        if self.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION:
            return False
        local = None if self.escalation is None else self.escalation.local_provenance
        # A merged report holds local verdicts too, so both verifiers must qualify.
        if local is not None and not local.is_independent_from_planner:
            return False
        return self.relation != "same_model" and verification_trust(
            self.relation, self.independence_scope
        )

    @property
    def is_trusted_verifier(self) -> bool:
        """Apply configured trust without mislabelling same-model evidence as independent."""
        if self.evidence_source is VerificationEvidenceSource.LUNA_AGENT_SIMULATION:
            return False
        local = None if self.escalation is None else self.escalation.local_provenance
        if local is not None and not local.is_trusted_verifier:
            return False
        return verification_trust(self.relation, self.independence_scope)


VerificationEscalation.model_rebuild()


class OpenAIEditCountEvidence(VerificationModel):
    """Metered reply and exact ordered transfers for the dedicated edit COUNT role."""

    request_id: RegistryId
    claim_sha256: Sha256Digest
    original_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    trial_registration_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    request_sha256: Sha256Digest
    response_sha256: Sha256Digest
    reservation_sha256: Sha256Digest
    variant_sha256: Sha256Digest
    source_receipt: Sha256Digest
    candidate_receipt: Sha256Digest

    @model_validator(mode="after")
    def require_one_grant_purpose(self) -> Self:
        if (self.original_sha256 is None) == (self.trial_registration_sha256 is None):
            raise ValueError("OpenAI COUNT evidence requires one production job or trial")
        return self


class VerificationReport(VerificationModel):
    """Validated model evidence paired with separately trusted provenance."""

    payload: SkipValidation[VerificationPayload]
    provenance: VerificationProvenance
    openai_count: OpenAIEditCountEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def require_candidate_binding(self) -> Self:
        if not isinstance(self.payload, VerificationPayload):
            raise ValueError("payload must already be validated against frozen registries")
        if self.provenance.candidate_sha256 == self.provenance.source_sha256:
            raise ValueError("visual verification provenance must bind a distinct candidate")
        return self
