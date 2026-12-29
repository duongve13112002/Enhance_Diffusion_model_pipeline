"""Reviewed planner replay import with exact evidence and configuration binding."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Any, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, SkipValidation, StrictBool, model_validator

from image_correction.audit_plan import AuditPlan, AuditPlanValidationContext
from image_correction.contracts import RegistryId, Sha256Digest


class ReplayModel(BaseModel):
    """Immutable replay record that rejects undocumented fields."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class PlannerEvidenceSource(StrEnum):
    QWEN_LIVE = "qwen_live"
    # Decision 555: a plan audited live by the configured Claude or Gemini model. Like
    # ``QWEN_LIVE`` it is registered only with a verified live audit receipt of that provider.
    CLAUDE_LIVE = "claude_live"
    GEMINI_LIVE = "gemini_live"
    # The same for OpenAI, and only while ``verification.attesting_providers`` lists ``openai``.
    OPENAI_LIVE = "openai_live"
    # Historical v1 simulation label; it stays bound to the exact GPT-5.6 Luna identity.
    LUNA_AGENT_SIMULATION = "luna_agent_simulation"
    # Reviewed-fork plans (WP8 W2). Each names the actual author of the plan content and is
    # registered only with a durable reviewed-plan lineage, never with a Qwen receipt.
    REVIEWER_CORRECTED = "reviewer_corrected"
    AGENT_SIMULATION = "agent_simulation"


# Protocol-bound: the sources whose provenance must name a verified cloud audit receipt.
CLOUD_LIVE_SOURCES: Final = frozenset(
    {
        PlannerEvidenceSource.CLAUDE_LIVE,
        PlannerEvidenceSource.GEMINI_LIVE,
        PlannerEvidenceSource.OPENAI_LIVE,
    }
)

# The model identity recorded by historical v1 Luna simulation artifacts. A new simulation
# must name its own model and may never reuse this identity under another label.
HISTORICAL_LUNA_PROVIDER_ID = "codex"
HISTORICAL_LUNA_MODEL_ID = "gpt-5.6-luna"


class ReplayExpectations(ReplayModel):
    """Trusted identities whose exact equality determines replay freshness."""

    evidence_source: PlannerEvidenceSource
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    reviewed_by: RegistryId
    prompt_revision: Literal["V06"]
    prompt_sha256: Sha256Digest
    source_sha256: Sha256Digest
    config_sha256: Sha256Digest


class ReviewedPlanProvenance(ReplayModel):
    """Application-reviewed plan identity; never a deployable Luna capability."""

    replay_id: RegistryId
    plan_id: RegistryId
    evidence_source: PlannerEvidenceSource
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    prompt_revision: Literal["V06"]
    prompt_sha256: Sha256Digest
    source_sha256: Sha256Digest
    config_sha256: Sha256Digest
    plan_sha256: Sha256Digest
    reviewed: StrictBool
    frozen: StrictBool
    reviewed_by: RegistryId

    @model_validator(mode="after")
    def require_explicit_review_and_simulation_identity(self) -> Self:
        if not self.reviewed or not self.frozen:
            raise ValueError("planner replay must be explicitly reviewed and frozen")
        if self.evidence_source is PlannerEvidenceSource.LUNA_AGENT_SIMULATION and (
            self.planner_provider_id != HISTORICAL_LUNA_PROVIDER_ID
            or self.planner_model_id != HISTORICAL_LUNA_MODEL_ID
        ):
            raise ValueError("Luna simulation provenance requires the exact Codex Luna identity")
        if (
            self.evidence_source
            in {PlannerEvidenceSource.AGENT_SIMULATION, PlannerEvidenceSource.REVIEWER_CORRECTED}
            and self.planner_model_id == HISTORICAL_LUNA_MODEL_ID
        ):
            raise ValueError("historical Luna identity cannot be relabelled as a reviewed fork")
        return self


class ReviewedPlanReplay(ReplayModel):
    """Validated AuditPlan paired with separately trusted reviewed provenance."""

    plan: SkipValidation[AuditPlan]
    provenance: ReviewedPlanProvenance

    @model_validator(mode="after")
    def require_validated_plan_and_hash(self) -> Self:
        if not isinstance(self.plan, AuditPlan):
            raise ValueError("replay plan must already be context-validated")
        if canonical_plan_sha256(self.plan) != self.provenance.plan_sha256:
            raise ValueError("replay plan hash does not match its provenance")
        return self


def canonical_plan_sha256(plan: AuditPlan) -> str:
    """Hash the validated wire plan without paths or runtime-specific state."""

    if not isinstance(plan, AuditPlan):
        raise TypeError("plan must be an AuditPlan")
    encoded = json.dumps(
        plan.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def import_reviewed_plan_replay(
    payload: object,
    *,
    context: AuditPlanValidationContext,
    expected: ReplayExpectations,
) -> ReviewedPlanReplay:
    """Validate an evaluation artifact and reject every stale trusted binding."""

    if not isinstance(payload, Mapping):
        raise ValueError("reviewed replay must be an object")
    if set(payload) != {"plan", "provenance"}:
        raise ValueError("reviewed replay has unknown or missing root fields")
    if not isinstance(context, AuditPlanValidationContext):
        raise TypeError("context must be an AuditPlanValidationContext")
    if not isinstance(expected, ReplayExpectations):
        raise TypeError("expected must be ReplayExpectations")
    actual_prompt_sha256 = hashlib.sha256(context.original_prompt.encode("utf-8")).hexdigest()
    if actual_prompt_sha256 != expected.prompt_sha256:
        raise ValueError("trusted prompt text does not match the expected prompt hash")

    provenance = ReviewedPlanProvenance.model_validate(payload["provenance"])
    expected_values = (
        expected.evidence_source,
        expected.planner_provider_id,
        expected.planner_model_id,
        expected.reviewed_by,
        expected.prompt_revision,
        expected.prompt_sha256,
        expected.source_sha256,
        expected.config_sha256,
    )
    actual_values = (
        provenance.evidence_source,
        provenance.planner_provider_id,
        provenance.planner_model_id,
        provenance.reviewed_by,
        provenance.prompt_revision,
        provenance.prompt_sha256,
        provenance.source_sha256,
        provenance.config_sha256,
    )
    if actual_values != expected_values:
        raise ValueError(
            "reviewed replay is stale for the expected authority, prompt, image, or config"
        )

    plan_payload: Any = payload["plan"]
    plan = AuditPlan.validate_payload(plan_payload, context=context)
    return ReviewedPlanReplay(plan=plan, provenance=provenance)
