"""In-process human-review bridge for a real durable correction plan."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictInt

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    KnowledgeApplicability,
    RegionKind,
    RegionSelection,
)
from image_correction.config import ResolvedRuntimeSettings
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobState,
)
from image_correction.correction_production import (
    CorrectionProductionComposition,
    _load_route_capabilities,
)
from image_correction.evaluation_replay import (
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_reconciliation import ObservationReconciliation
from image_correction.reviewed_authorizations import (
    ReviewedExecutionAuthorization,
    runtime_config_sha256,
)
from image_correction.sam3_contracts import SamProvenance
from image_correction.support_assembly import (
    CandidateApproval,
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    _preflight,
    policy_sha256,
)
from image_correction.visual_composition import ReviewedVisualContext


class OperatorReviewError(RuntimeError):
    """The proposed review does not bind to the current durable evidence."""


class _OperatorFileModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class _CandidateDecisionFile(_OperatorFileModel):
    candidate_id: str = Field(min_length=1, max_length=128)
    sam_response_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class _SupportDecisionFile(_OperatorFileModel):
    evidence_id: str = Field(min_length=1, max_length=128)
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_image_id: str = Field(min_length=1, max_length=128)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed_by: str = Field(min_length=1, max_length=128)
    reviewed: StrictBool
    frozen: StrictBool
    accepted_candidates: dict[str, _CandidateDecisionFile]
    approved_placement_region_ids: tuple[str, ...]
    approved_global_region_ids: tuple[str, ...]
    protected_masks: tuple[str, ...]
    protected_evidence_complete: StrictBool


class OperatorReviewDecisionFile(_OperatorFileModel):
    """Strict local review document; it grants no authority without durable rechecks."""

    schema_version: str = Field(pattern=r"^correction-operator-review-v1$")
    reviewed_plan_confirmed: StrictBool
    support_scope_confirmed: StrictBool
    rights_confirmed: StrictBool
    job_id: str = Field(min_length=1, max_length=128)
    actor_id: str = Field(min_length=1, max_length=128)
    reviewer_id: str = Field(min_length=1, max_length=128)
    expected_job_etag: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_bundle_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    authorization_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=128)
    service_id: str = Field(min_length=1, max_length=128)
    capability_id: str = Field(min_length=1, max_length=128)
    reviewed_at: datetime
    support_evidence: _SupportDecisionFile
    expected_sam_provenance: SamProvenance | None
    editor_seed: StrictInt | None = Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)

    def to_human_decision(self) -> HumanPlanReview:
        if not (
            self.reviewed_plan_confirmed and self.support_scope_confirmed and self.rights_confirmed
        ):
            raise OperatorReviewError("operator has not confirmed the complete review scope")
        support = self.support_evidence
        if support.protected_masks:
            raise OperatorReviewError(
                "protected masks require an independently verified operator integration"
            )
        evidence = SupportAssemblyEvidence(
            evidence_id=support.evidence_id,
            plan_sha256=support.plan_sha256,
            source_image_id=support.source_image_id,
            source_sha256=support.source_sha256,
            config_sha256=support.config_sha256,
            policy_sha256=support.policy_sha256,
            reviewed_by=support.reviewed_by,
            reviewed=support.reviewed,
            frozen=support.frozen,
            accepted_candidates={
                key: CandidateApproval(
                    candidate_id=value.candidate_id,
                    sam_response_sha256=value.sam_response_sha256,
                )
                for key, value in support.accepted_candidates.items()
            },
            approved_placement_region_ids=frozenset(support.approved_placement_region_ids),
            approved_global_region_ids=frozenset(support.approved_global_region_ids),
            protected_masks=(),
            protected_evidence_complete=support.protected_evidence_complete,
            reference_bindings=(),
            reference_images={},
        )
        return HumanPlanReview(
            job_id=self.job_id,
            actor_id=self.actor_id,
            reviewer_id=self.reviewer_id,
            expected_job_etag=self.expected_job_etag,
            expected_bundle_sha256=self.expected_bundle_sha256,
            approved_plan_sha256=self.approved_plan_sha256,
            authorization_id=self.authorization_id,
            idempotency_key=self.idempotency_key,
            service_id=self.service_id,
            capability_id=self.capability_id,
            reviewed_at=self.reviewed_at,
            support_evidence=evidence,
            expected_sam_provenance=self.expected_sam_provenance,
            editor_seed=self.editor_seed,
        )


@dataclass(frozen=True, slots=True)
class HumanPlanReview:
    """An operator's explicit decision, never reconstructed from a client request."""

    job_id: str
    actor_id: str
    reviewer_id: str
    expected_job_etag: str
    expected_bundle_sha256: str
    approved_plan_sha256: str
    authorization_id: str
    idempotency_key: str
    service_id: str
    capability_id: str
    reviewed_at: datetime
    support_evidence: SupportAssemblyEvidence
    expected_sam_provenance: SamProvenance | None
    editor_seed: int | None


def register_human_reviewed_plan(
    composition: CorrectionProductionComposition,
    decision: HumanPlanReview,
    *,
    evaluated_at: datetime,
) -> tuple[str, bool]:
    """Rebuild the frozen plan from the durable job and register one exact route."""

    if not isinstance(composition, CorrectionProductionComposition):
        raise TypeError("correction composition is invalid")
    if not isinstance(decision, HumanPlanReview):
        raise TypeError("human plan decision is invalid")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise OperatorReviewError("review evaluation time must include a timezone")
    if decision.reviewed_at.tzinfo is None or decision.reviewed_at.utcoffset() is None:
        raise OperatorReviewError("human review time must include a timezone")
    if decision.reviewed_at > evaluated_at or not decision.reviewer_id:
        raise OperatorReviewError("human review identity or time is invalid")
    job = composition.runtime.store.get_job(decision.job_id)
    if (
        job is None
        or job.actor_id != decision.actor_id
        or job.etag != decision.expected_job_etag
        or job.state
        not in {
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
        }
        or job.deadline_at <= evaluated_at
    ):
        raise OperatorReviewError("job is not at the reviewed state and ETag")

    resolved = composition.resolved
    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise OperatorReviewError("resolved correction settings are invalid")
    settings = resolved.settings
    correction = settings.correction
    if settings.requirement_planner is None or not settings.requirement_planner.enabled:
        raise OperatorReviewError("current requirement planner is unavailable")
    if correction is None or (
        job.candidate_index >= settings.execution.max_edit_rounds
        or job.candidate_index >= len(correction.candidate_policy.ordered_service_ids)
        or correction.candidate_policy.ordered_service_ids[job.candidate_index]
        != decision.service_id
    ):
        raise OperatorReviewError("human-reviewed editor route is not selected")
    selected = settings.editor.services.get(decision.service_id)
    if selected is None or not selected.enabled:
        raise OperatorReviewError("human-reviewed editor route is unavailable")
    capability = _load_route_capabilities(resolved, decision.service_id)
    if (
        composition.route_capability_ids.get(decision.service_id) != decision.capability_id
        or capability.capability_id != decision.capability_id
    ):
        raise OperatorReviewError("human-reviewed editor capability changed")

    assets = composition.runtime.load_request_assets(
        decision.job_id,
        cloud_editor=settings.editor.route_uses_cloud_boundary(decision.service_id),
        evaluated_at=evaluated_at,
    )
    request = assets.references.correction_request
    if assets.references.destination_bindings or request.explicit_reference_ids:
        raise OperatorReviewError(
            "reviewed reference provenance requires a separate trusted operator integration"
        )
    context = AuditPlanValidationContext(
        original_prompt=request.original_prompt,
        policy=request.policy,
    )
    record, bundle = _durable_review_bundle(composition, decision, context)
    if decision.reviewed_at < record.created_at:
        raise OperatorReviewError("human review predates the stored plan")
    if (
        bundle.request_id != request.request_id
        or bundle.source_image_id != request.source_image_id
        or bundle.source_sha256 != request.source_sha256
        or bundle.original_prompt_sha256
        != hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
        or bundle.policy_sha256 != policy_sha256(request.policy)
    ):
        raise OperatorReviewError("review bundle differs from the durable request")
    if job.request_sha256 != _request_hash(composition, decision.job_id):
        raise OperatorReviewError("job request hash changed")
    if decision.approved_plan_sha256 != bundle.audit_plan_sha256:
        raise OperatorReviewError("reviewer did not approve the stored plan hash")
    _verify_qwen_live_receipt(resolved, bundle, request.output_dir)
    evidence = decision.support_evidence
    if not evidence.reviewed or not evidence.frozen or evidence.reviewed_by != decision.reviewer_id:
        raise OperatorReviewError("support decisions lack this human review")
    config_sha256 = runtime_config_sha256(resolved)
    if evidence.config_sha256 != config_sha256:
        raise OperatorReviewError("support evidence is stale for current configuration")
    planner_model_id = settings.require_vision().model_alias
    provenance = ReviewedPlanProvenance(
        replay_id=decision.authorization_id,
        plan_id=f"plan-{bundle.audit_plan_sha256[:24]}",
        evidence_source=PlannerEvidenceSource.QWEN_LIVE,
        planner_provider_id=settings.requirement_planner.qwen_provider,
        planner_model_id=planner_model_id,
        prompt_revision="V06",
        prompt_sha256=bundle.original_prompt_sha256,
        source_sha256=bundle.source_sha256,
        config_sha256=config_sha256,
        plan_sha256=bundle.audit_plan_sha256,
        reviewed=True,
        frozen=True,
        reviewed_by=decision.reviewer_id,
    )
    replay = ReviewedPlanReplay(plan=bundle.audit_plan, provenance=provenance)
    support_timeout = correction.service.support_timeout_seconds
    if support_timeout > 600:
        raise OperatorReviewError("support timeout exceeds the support contract limit")
    support = SupportAssemblyRequest(
        job_id=decision.job_id,
        source_image_id=request.source_image_id,
        source_bytes=assets.source_bytes,
        reviewed_plan=replay,
        capabilities=capability,
        policy=request.policy,
        evidence=evidence,
        expected_sam_provenance=decision.expected_sam_provenance,
        max_image_pixels=correction.service.max_image_pixels,
        editor_seed=decision.editor_seed,
        sam_timeout_seconds=support_timeout,
        deadline_monotonic=None,
    )
    required_candidate_regions = {
        item.id
        for item in replay.plan.regions
        if item.kind is RegionKind.EXISTING
        and item.selection in {RegionSelection.ONE, RegionSelection.ROI}
    }
    if set(evidence.accepted_candidates) != required_candidate_regions:
        raise OperatorReviewError("reviewed SAM candidate selection is incomplete")
    strategy = technical_profiles_from_runtime(resolved)[decision.service_id].preservation
    support_problem = _preflight(support, strategy)
    if support_problem is not None:
        raise OperatorReviewError(f"reviewed support is not executable: {support_problem.reason}")
    applied = {
        item.record_id: {
            "applicability": item.applicability.value,
            "reason": item.reason,
        }
        for item in replay.plan.knowledge_decisions
        if item.applicability is KnowledgeApplicability.APPLIED
    }
    authorization = ReviewedExecutionAuthorization(
        authorization_id=decision.authorization_id,
        actor_id=decision.actor_id,
        job_id=decision.job_id,
        request_sha256=job.request_sha256,
        review_bundle_sha256=record.sha256,
        config_sha256=config_sha256,
        service_id=decision.service_id,
        capability_id=decision.capability_id,
        expires_at=assets.references.expires_at,
        support_request=support,
        visual_context=ReviewedVisualContext.from_reviewed_plan(
            replay,
            authority=composition.registry.resolve_review_bundle(
                decision.job_id,
                actor_id=decision.actor_id,
                expected_bundle_sha256=record.sha256,
                audit_context=context,
            ),
            original_prompt=request.original_prompt,
            applicable_knowledge=cast(dict[str, JsonValue], applied),
        ),
        audit_context=context,
        created_at=decision.reviewed_at.astimezone(UTC),
    )
    raw_registered, created = composition.register_reviewed_authorization(
        authorization,
        idempotency_key=decision.idempotency_key,
        evaluated_at=evaluated_at,
    )
    registered = cast(CorrectionAuthorizationRecord, raw_registered)
    return registered.authorization_id, created


def _durable_review_bundle(
    composition: CorrectionProductionComposition,
    decision: HumanPlanReview,
    context: AuditPlanValidationContext,
) -> tuple[Any, CorrectionReviewBundle]:
    records = tuple(
        item
        for item in composition.runtime.store.artifacts_for_job(decision.job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    if len(records) != 1 or records[0].sha256 != decision.expected_bundle_sha256:
        raise OperatorReviewError("human-reviewed bundle is missing or changed")
    raw = _strict_json(composition.runtime.store.read_artifact(records[0].artifact_id))
    if not isinstance(raw, dict):
        raise OperatorReviewError("stored review bundle is invalid")
    try:
        typed = dict(raw)
        typed["ledger"] = RequirementLedger.model_validate(raw["ledger"])
        typed["audit_plan"] = AuditPlan.validate_payload(raw["audit_plan"], context=context)
        typed["reconciliation"] = ObservationReconciliation.model_validate(raw["reconciliation"])
        bundle = CorrectionReviewBundle.model_validate(typed)
    except (KeyError, TypeError, ValueError) as error:
        raise OperatorReviewError("stored review bundle cannot be revalidated") from error
    return records[0], bundle


def _verify_qwen_live_receipt(
    resolved: ResolvedRuntimeSettings,
    bundle: CorrectionReviewBundle,
    output_dir: str,
) -> None:
    receipt = bundle.qwen_live_receipt
    vision = resolved.settings.require_vision()
    if receipt is None or receipt.model_id != vision.model_alias:
        raise OperatorReviewError("a validated live Qwen audit receipt is unavailable")
    try:
        run_path = resolved.project_paths.resolve(
            output_dir,
            approved_directories={"runs"},
            require_exists=True,
        )
        artifact_path = resolved.project_paths.resolve(
            receipt.response_artifact_relative_path,
            approved_directories={"runs"},
            require_exists=True,
        )
        if artifact_path.parent != run_path / "vlm":
            raise OperatorReviewError("Qwen audit artifact is outside the reviewed run")
        with artifact_path.open("rb") as stream:
            raw = stream.read(vision.max_response_bytes + 1)
    except (OSError, ValueError) as error:
        raise OperatorReviewError("Qwen audit artifact is unavailable") from error
    if (
        not raw
        or len(raw) > vision.max_response_bytes
        or hashlib.sha256(raw).hexdigest() != receipt.response_sha256
    ):
        raise OperatorReviewError("Qwen audit artifact hash or size changed")


def _strict_json(payload: bytes) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise OperatorReviewError("stored review bundle has duplicate keys")
            result[key] = value
        return result

    try:
        return json.loads(
            payload,
            object_pairs_hook=unique,
            parse_constant=lambda _: (_ for _ in ()).throw(
                OperatorReviewError("stored review bundle has non-finite data")
            ),
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise OperatorReviewError("stored review bundle is invalid JSON") from error


def parse_operator_review_decision(payload: bytes, *, max_bytes: int) -> HumanPlanReview:
    """Decode a bounded project-local human decision without trusting its claims."""

    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("operator decision byte limit is invalid")
    if type(payload) is not bytes or not payload or len(payload) > max_bytes:
        raise OperatorReviewError("operator decision is empty or exceeds the configured bound")
    try:
        decision = OperatorReviewDecisionFile.model_validate(_strict_json(payload))
        return decision.to_human_decision()
    except (TypeError, ValueError) as error:
        raise OperatorReviewError("operator decision is invalid") from error


def _request_hash(composition: CorrectionProductionComposition, job_id: str) -> str:
    records = composition.runtime.store.artifacts_for_job(job_id)
    sources = [item for item in records if item.kind is CorrectionArtifactKind.SOURCE_IMAGE]
    requests = [item for item in records if item.kind is CorrectionArtifactKind.REQUEST]
    references = [item for item in records if item.kind is CorrectionArtifactKind.REFERENCE_BUNDLE]
    if len(sources) != 1 or len(requests) != 1 or len(references) > 1:
        raise OperatorReviewError("durable request evidence is ambiguous")
    store = composition.runtime.store
    request_bytes = store.read_artifact(requests[0].artifact_id)
    source_bytes = store.read_artifact(sources[0].artifact_id)
    bundle_bytes = b"" if not references else store.read_artifact(references[0].artifact_id)
    return hashlib.sha256(
        b"correction-request-v1\0"
        + request_bytes
        + b"\0"
        + hashlib.sha256(source_bytes).digest()
        + b"\0"
        + hashlib.sha256(bundle_bytes).digest()
    ).hexdigest()


__all__ = [
    "HumanPlanReview",
    "OperatorReviewDecisionFile",
    "OperatorReviewError",
    "parse_operator_review_decision",
    "register_human_reviewed_plan",
]
