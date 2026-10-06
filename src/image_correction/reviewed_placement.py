"""Frozen, non-executable F4 placement data and deterministic C2 revalidation.

Decoding this module's records never grants permission. Only the execution registry
resolves an accepted, uniquely claimed proposal into in-process authority.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self, cast

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from image_correction.audit_plan import (
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    PlacementPlanData,
    RequirementStatus,
)
from image_correction.config import PlacementPlanningSettings
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    RegistryId,
    Sha256Digest,
)
from image_correction.immutables import deep_thaw
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.observation_audit import (
    PLACEMENT_COORDINATE_SCALE,
    PLACEMENT_REVISION,
    EditProposal,
    EditScope,
    ObservationVerdict,
    PlacementLimits,
    PlacementProposalEvidence,
    assemble_audit_plan,
    finalize_placements,
    parse_placement_reply,
    placement_proposal_groups,
    validate_placement,
)
from image_correction.requirement_ledger import CoverageVerdict, LedgerStatus, RequirementLedger
from image_correction.sam3_contracts import SamProvenance

if TYPE_CHECKING:
    from image_correction.correction_jobs import CorrectionJobStore

# Protocol-bound discriminants, canonical domain and parser ceiling.
PLACEMENT_PROPOSAL_MEDIA_TYPE = "application/vnd.image-correction.placement-proposal+json;version=1"
PROPOSAL_MAX_BYTES = 1_048_576
_PROPOSAL_DOMAIN = b"reviewed-placement-proposal-v1\0"


class _PlacementData(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class PlacementObservation(_PlacementData):
    status: RequirementStatus
    observation_type: ObservationType
    evidence: str = Field(min_length=1, max_length=65_536)


class PlacementEdit(_PlacementData):
    index: int = Field(ge=0, le=63)
    scope: EditScope
    target: str = Field(min_length=1, max_length=4_096)
    operation: EditOperationKind | None
    instruction: str = Field(min_length=1, max_length=65_536)


class PendingPlacementEvidence(_PlacementData):
    """Original observation/reply inputs, with no permission or accepted decision."""

    observations: Annotated[tuple[PlacementObservation, ...], Field(min_length=1, max_length=64)]
    edits: Annotated[tuple[PlacementEdit, ...], Field(min_length=1, max_length=64)]
    reply_payload: dict[str, JsonValue]
    candidate_plan_payload: dict[str, JsonValue]

    @classmethod
    def from_execution(cls, evidence: PlacementProposalEvidence) -> PendingPlacementEvidence:
        if len(evidence.placement_reply_payloads) != 1:
            raise ValueError("a placement proposal requires exactly one original reply")
        return cls(
            observations=tuple(
                PlacementObservation(
                    status=item.status,
                    observation_type=item.observation_type,
                    evidence=item.evidence,
                )
                for item in evidence.verdicts
            ),
            edits=tuple(
                PlacementEdit(
                    index=index,
                    scope=item.scope,
                    target=item.target,
                    operation=item.operation,
                    instruction=item.instruction,
                )
                for index, item in sorted(evidence.proposals.items())
            ),
            reply_payload=deep_thaw(evidence.placement_reply_payloads[0]),
            candidate_plan_payload=deep_thaw(evidence.candidate_plan_payload),
        )


class PlacementProposal(_PlacementData):
    schema_version: Literal["placement-proposal-v1"]
    proposal_id: RegistryId
    parent_job_id: RegistryId
    parent_actor_id: RegistryId
    parent_request_sha256: Sha256Digest
    planning_evidence_sha256: Sha256Digest
    stopped_plan_sha256: Sha256Digest
    parent_request: CorrectionRequest | CorrectionRequestV06
    child_request: CorrectionRequest | CorrectionRequestV06
    child_request_sha256: Sha256Digest
    ledger: RequirementLedger
    evidence: PendingPlacementEvidence
    plan_payload: dict[str, JsonValue]
    plan_sha256: Sha256Digest
    placement_settings: PlacementPlanningSettings
    config_sha256: Sha256Digest
    implementation_sha256: Sha256Digest
    service_id: RegistryId
    capability_id: RegistryId
    editor_seed: int | None = Field(ge=0, le=0x7FFF_FFFF_FFFF_FFFF)
    expected_sam_provenance: SamProvenance | None
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    prompt_revision: RegistryId
    prompt_sha256: Sha256Digest
    response_sha256s: Annotated[tuple[Sha256Digest, ...], Field(min_length=1, max_length=64)]
    response_artifact_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=64)]
    source_media_type: Literal["image/png", "image/jpeg", "image/webp"]
    max_metadata_bytes: int = Field(ge=1)
    max_image_bytes: int = Field(ge=1)
    max_image_pixels: int = Field(ge=1)
    created_at: AwareDatetime
    deadline_at: AwareDatetime

    @field_validator("ledger", mode="before")
    @classmethod
    def decode_ledger_without_coercion(cls, value: Any) -> RequirementLedger:
        if isinstance(value, RequirementLedger):
            return value
        ledger = RequirementLedger.model_validate(value)
        if canonical_data(value) != canonical_data(ledger.model_dump(mode="json")):
            raise ValueError("placement ledger wire representation changed during decoding")
        return ledger

    @model_validator(mode="after")
    def validate_binding(self) -> Self:
        if self.created_at >= self.deadline_at:
            raise ValueError("placement proposal has expired")
        if len(self.response_artifact_ids) != len(self.response_sha256s):
            raise ValueError("placement response inventory is incomplete")
        if self.parent_request.request_id != self.parent_job_id:
            raise ValueError("placement parent request identity changed")
        if self.child_request.request_id == self.parent_job_id:
            raise ValueError("placement requires a distinct child")
        parent = self.parent_request.model_dump(mode="json")
        child = self.child_request.model_dump(mode="json")
        for key in ("request_id", "output_dir"):
            parent.pop(key)
            child.pop(key)
        if parent != child or self.parent_request.output_dir == self.child_request.output_dir:
            raise ValueError("placement child must preserve the exact parent intent")
        if self.parent_request.policy.placement_approval != "review_required":
            raise ValueError("F4 never changes initial placement policy")
        # Reference bytes and rights must have their own implemented publication path.
        if self.child_request.explicit_reference_ids or (
            isinstance(self.child_request, CorrectionRequestV06)
            and self.child_request.reference_bundle is not None
        ):
            raise ValueError("reviewed placement references are unsupported")
        if not self.placement_settings.enabled:
            raise ValueError("placement planning is disabled")
        if (
            self.ledger.status is not LedgerStatus.COMPLETE
            or self.ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            or self.ledger.upgraded_from_version is not None
            or self.ledger.original_prompt_sha256
            != hashlib.sha256(self.parent_request.original_prompt.encode("utf-8")).hexdigest()
        ):
            raise ValueError("placement ledger is not complete trusted prompt evidence")
        if self.plan_payload != self.evidence.candidate_plan_payload:
            raise ValueError("placement candidate plan differs from original evidence")
        if data_plan_sha256(self.plan_payload) != self.plan_sha256:
            raise ValueError("placement exact plan hash changed")
        revalidate_proposal(self)
        return self


def canonical_data(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def data_plan_sha256(payload: object) -> str:
    """Same canonical recipe as evaluation_replay.canonical_plan_sha256, for data."""
    return hashlib.sha256(canonical_data(payload)).hexdigest()


def revalidate_proposal(proposal: PlacementProposal) -> PlacementPlanData:
    """Reconstruct groups and run original C2 parsing, geometry and finalization."""
    evidence = proposal.evidence
    ledger = proposal.ledger
    if len(evidence.observations) != len(ledger.requirements):
        raise ValueError("placement observation coverage changed")
    indices = tuple(item.index for item in evidence.edits)
    if indices != tuple(sorted(set(indices))) or any(
        i >= len(ledger.requirements) for i in indices
    ):
        raise ValueError("placement edit indices are invalid")
    verdicts = tuple(
        ObservationVerdict(item.status, item.observation_type, item.evidence)
        for item in evidence.observations
    )
    edits = {
        item.index: EditProposal(item.scope, item.target, item.operation, item.instruction)
        for item in evidence.edits
    }
    limits = PlacementLimits(**proposal.placement_settings.model_dump(exclude={"enabled"}))
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=edits,
        policy=proposal.parent_request.policy,
        limits=limits,
    )
    if len(grouped.groups) != 1 or grouped.failures:
        raise ValueError("placement group no longer validates")
    group = grouped.groups[0]
    reply = parse_placement_reply(ledger, group, limits, evidence.reply_payload)
    decision = validate_placement(ledger, group, reply, limits)
    outcome = finalize_placements(grouped, (decision,), limits)
    if decision.code is not None or not outcome.accepted_by_index():
        raise ValueError("placement geometry or binding no longer validates")
    regenerated = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts, proposals=edits, placements=outcome
    )
    if regenerated != proposal.plan_payload:
        raise ValueError("placement regenerated plan differs from the accepted plan")
    context = AuditPlanValidationContext(
        original_prompt=proposal.parent_request.original_prompt,
        policy=proposal.parent_request.policy,
    )
    return PlacementPlanData.validate_payload(regenerated, context=context)


def strict_placement_json(payload: bytes, *, max_bytes: int) -> Any:
    if (
        type(payload) is not bytes
        or not payload
        or len(payload) > min(max_bytes, PROPOSAL_MAX_BYTES)
    ):
        raise ValueError("placement payload exceeds its byte bound")

    from .prompts import require_stored_json_depth

    require_stored_json_depth(payload)

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate placement key")
            result[key] = value
        return result

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite placement value")

    try:
        return loads_bounded(
            payload,
            object_pairs_hook=unique,
            parse_constant=reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except RecursionError as error:
        # Excessive nesting is refused as invalid input instead of crashing the caller.
        raise ValueError("placement payload nesting is too deep") from error


def decode_proposal(payload: bytes, *, max_bytes: int) -> PlacementProposal:
    raw = strict_placement_json(payload, max_bytes=max_bytes)
    try:
        canonical = canonical_data(raw)
    except RecursionError as error:
        raise ValueError("placement payload nesting is too deep") from error
    return validate_json_bounded(
        PlacementProposal, canonical, strict=True, max_depth=MAX_STORED_JSON_DEPTH
    )


def encode_proposal(proposal: PlacementProposal) -> bytes:
    payload = canonical_data(proposal.model_dump(mode="json"))
    if decode_proposal(payload, max_bytes=proposal.max_metadata_bytes) != proposal:
        raise ValueError("placement proposal does not round-trip")
    return payload


def proposal_sha256(proposal: PlacementProposal) -> str:
    return hashlib.sha256(_PROPOSAL_DOMAIN + encode_proposal(proposal)).hexdigest()


def placement_implementation_sha256() -> str:
    """Bind the whole installed project package; changed code requires a new proposal.

    The source package is the artifact-bound scope, independent of deployment paths.
    No historical proposal or qualification is rebound when this digest changes.
    """
    package = Path(__file__).resolve().parent
    entries = {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(package.rglob("*.py"))
    }
    return hashlib.sha256(canonical_data(entries)).hexdigest()


def validate_placement_child_lineage(
    store: CorrectionJobStore, proposal: PlacementProposal
) -> None:
    """Registry rechecks durable lineage at every admission and dispatch resolution."""
    from image_correction.audit_service import QwenAuditExecutionReceipt
    from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
    from image_correction.reviewed_plan_lineage import (
        PLACEMENT_LINEAGE_MEDIA_TYPE,
        LineageChild,
        LineageParent,
        ReviewedPlanLineage,
        ReviewedPlanSource,
        decode_lineage,
        encode_lineage,
        semantic_payload_sha256,
    )
    from image_correction.support_assembly import policy_sha256

    child = store.get_job(proposal.child_request.request_id)
    if child is None:
        raise ValueError("placement child is unavailable")
    records = [
        item
        for item in store.artifacts_for_job(child.job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    if not records and child.state in {
        CorrectionJobState.SUBMITTED,
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
    }:
        return
    if len(records) != 1 or records[0].media_type != PLACEMENT_LINEAGE_MEDIA_TYPE:
        raise ValueError("placement child lineage is missing or ambiguous")
    if records[0].size_bytes > proposal.max_metadata_bytes:
        raise ValueError("placement child lineage exceeds the byte bound")
    payload = store.read_artifact(records[0].artifact_id)
    if (
        len(payload) != records[0].size_bytes
        or hashlib.sha256(payload).hexdigest() != records[0].sha256
    ):
        raise ValueError("placement child lineage artifact integrity changed")
    lineage = decode_lineage(payload)
    decision = store.placement_decision(proposal.proposal_id)
    publication = store.get_placement_publication(proposal.proposal_id)
    if (
        decision is None
        or publication is None
        or decision.decision != "accept"
        or decision.proposal_sha256 != publication.proposal_sha256
        or publication.proposal_sha256 != proposal_sha256(proposal)
        or child.actor_id != proposal.parent_actor_id
        or child.request_sha256 != proposal.child_request_sha256
        or payload != encode_lineage(lineage)
    ):
        raise ValueError("placement child lineage differs from immutable proposal")
    parent_records = [
        item
        for item in store.artifacts_for_job(proposal.parent_job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    if len(parent_records) != 1 or parent_records[0].size_bytes > proposal.max_metadata_bytes:
        raise ValueError("placement stopped parent evidence is missing or oversized")
    stopped_bytes = store.read_artifact(parent_records[0].artifact_id)
    if (
        len(stopped_bytes) != parent_records[0].size_bytes
        or hashlib.sha256(stopped_bytes).hexdigest() != proposal.planning_evidence_sha256
        or parent_records[0].sha256 != proposal.planning_evidence_sha256
    ):
        raise ValueError("placement stopped parent evidence changed")
    stopped = strict_placement_json(stopped_bytes, max_bytes=proposal.max_metadata_bytes)
    # Full typed equality inventories every counterpart, including all receipt
    # fields and semantic identity; a new required field cannot be silently omitted.
    expected = ReviewedPlanLineage(
        schema_version="reviewed-plan-lineage-v2",
        lineage_id="lineage-" + publication.proposal_sha256[:32],
        parent=LineageParent(
            job_id=proposal.parent_job_id,
            actor_id=proposal.parent_actor_id,
            request_sha256=proposal.parent_request_sha256,
            state="needs_review",
            evidence_kind="placement_proposal",
            evidence_sha256=publication.proposal_sha256,
            output_dir=proposal.parent_request.output_dir,
            ledger_id=proposal.ledger.ledger_id,
            ledger_sha256=proposal.ledger.sha256,
            plan_sha256=proposal.stopped_plan_sha256,
            semantic_content_sha256=None,
            qwen_model_id=proposal.planner_model_id,
            qwen_receipt=QwenAuditExecutionReceipt.model_validate(stopped["placement_receipt"]),
            failure_codes=tuple(stopped["reason_codes"]),
        ),
        child=LineageChild(
            job_id=proposal.child_request.request_id,
            actor_id=proposal.parent_actor_id,
            request_sha256=proposal.child_request_sha256,
            policy_sha256=policy_sha256(proposal.child_request.policy),
            config_sha256=proposal.config_sha256,
            service_id=proposal.service_id,
            capability_id=proposal.capability_id,
            reference_bundle_sha256=None,
            expires_at=None,
        ),
        plan_source=ReviewedPlanSource.ACCEPTED_PLACEMENT_PROPOSAL,
        planner_provider_id=proposal.planner_provider_id,
        planner_model_id=proposal.planner_model_id,
        reviewer_id=decision.reviewer_id,
        reviewed_at=decision.decided_at,
        plan_sha256=proposal.plan_sha256,
        semantic_content_sha256=semantic_payload_sha256(proposal.plan_payload),
        references=(),
        placement_proposal_id=proposal.proposal_id,
        placement_proposal_sha256=publication.proposal_sha256,
        placement_decision_id=decision.decision_id,
        placement_parent_etag=publication.parent_etag,
        placement_deadline_at=proposal.deadline_at,
    )
    if lineage != expected:
        raise ValueError("placement child lineage differs from immutable proposal")


def validate_proposal_configuration(proposal: PlacementProposal, resolved: object) -> None:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.reviewed_authorizations import runtime_config_sha256

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise ValueError("placement requires current resolved settings")
    settings = resolved.settings
    correction = settings.correction
    if correction is None or (
        runtime_config_sha256(resolved) != proposal.config_sha256
        or settings.placement_planning != proposal.placement_settings
        or correction.service.max_metadata_bytes != proposal.max_metadata_bytes
        or correction.service.max_image_bytes != proposal.max_image_bytes
        or correction.service.max_image_pixels != proposal.max_image_pixels
        or correction.review.placement_editor_seed != proposal.editor_seed
        or _configured_sam_provenance(settings.segmentation) != proposal.expected_sam_provenance
        or settings.requirement_planner is None
        or settings.requirement_planner.qwen_provider != proposal.planner_provider_id
        or settings.require_vision().model_alias != proposal.planner_model_id
        or correction.candidate_policy.ordered_service_ids[0] != proposal.service_id
        or proposal.implementation_sha256 != placement_implementation_sha256()
        or proposal.prompt_revision != PLACEMENT_REVISION
    ):
        raise ValueError("placement configuration or implementation changed")


def validate_stored_proposal(
    store: CorrectionJobStore,
    proposal_id: str,
    *,
    config_sha256: str,
    evaluated_at: datetime,
    max_metadata_bytes: int = PROPOSAL_MAX_BYTES,
) -> PlacementProposal:
    """Read owned bytes and independently compare every publication counterpart."""
    from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
    from image_correction.correction_runtime import correction_request_sha256
    from image_correction.image_headers import validate_encoded_image_header

    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise ValueError("placement evaluation requires an aware clock")
    if type(max_metadata_bytes) is not int or max_metadata_bytes < 1:
        raise ValueError("placement metadata byte bound is invalid")
    publication = store.get_placement_publication(proposal_id)
    if publication is None:
        raise ValueError("placement publication is unavailable")
    parent = store.get_job(publication.parent_job_id)
    if parent is None or (
        parent.actor_id != publication.parent_actor_id
        or parent.etag != publication.parent_etag
        or parent.state is not CorrectionJobState.NEEDS_REVIEW
        or parent.cancel_requested
        or evaluated_at >= min(parent.deadline_at, publication.deadline_at)
    ):
        raise ValueError("placement parent state, identity or deadline changed")
    artifacts = store.artifacts_for_job(parent.job_id)

    def owned(kind: CorrectionArtifactKind, limit: int) -> tuple[bytes, Any]:
        records = [item for item in artifacts if item.kind is kind]
        if len(records) != 1 or records[0].size_bytes > limit:
            raise ValueError("placement evidence is missing, ambiguous or oversized")
        record = records[0]
        payload = store.read_artifact(record.artifact_id)
        if (
            len(payload) != record.size_bytes
            or hashlib.sha256(payload).hexdigest() != record.sha256
        ):
            raise ValueError("placement artifact bytes changed")
        return payload, record

    payload, record = owned(
        CorrectionArtifactKind.PLACEMENT_PROPOSAL, min(max_metadata_bytes, PROPOSAL_MAX_BYTES)
    )
    if (
        record.artifact_id != publication.proposal_artifact_id
        or record.media_type != PLACEMENT_PROPOSAL_MEDIA_TYPE
    ):
        raise ValueError("placement artifact kind or media type changed")
    proposal = decode_proposal(payload, max_bytes=max_metadata_bytes)
    if payload != encode_proposal(proposal):
        raise ValueError("placement proposal bytes are not canonical")
    if (
        proposal.proposal_id != publication.proposal_id
        or proposal_sha256(proposal) != publication.proposal_sha256
        or proposal.parent_job_id != parent.job_id
        or proposal.parent_actor_id != parent.actor_id
        or proposal.parent_request_sha256 != parent.request_sha256
        or proposal.child_request.request_id != publication.child_job_id
        or proposal.child_request_sha256 != publication.child_request_sha256
        or proposal.config_sha256 != publication.config_sha256
        or proposal.config_sha256 != config_sha256
        or proposal.deadline_at != publication.deadline_at
        or proposal.created_at != publication.created_at
        or proposal.planning_evidence_sha256 != publication.planning_evidence_sha256
        or proposal.deadline_at > parent.deadline_at
        or proposal.implementation_sha256 != placement_implementation_sha256()
    ):
        raise ValueError("placement publication binding changed")
    request_bytes, _ = owned(CorrectionArtifactKind.REQUEST, proposal.max_metadata_bytes)
    if request_bytes != proposal.parent_request.model_dump_json().encode("utf-8"):
        raise ValueError("placement original request changed")
    stopped, _ = owned(CorrectionArtifactKind.PLANNING_EVIDENCE, proposal.max_metadata_bytes)
    if hashlib.sha256(stopped).hexdigest() != proposal.planning_evidence_sha256:
        raise ValueError("placement stopped planning evidence changed")
    raw = strict_placement_json(stopped, max_bytes=proposal.max_metadata_bytes)
    if (
        raw.get("audit_plan_sha256") != proposal.stopped_plan_sha256
        or raw.get("ledger") != proposal.ledger.model_dump(mode="json")
        or raw.get("placement_proposal") != proposal.evidence.model_dump(mode="json")
    ):
        raise ValueError("placement planning payload differs from the proposal")
    from image_correction.audit_service import QwenAuditExecutionReceipt

    receipt = QwenAuditExecutionReceipt.model_validate(raw.get("placement_receipt"))
    if (
        raw.get("status") != "needs_review"
        or raw.get("request_id") != parent.job_id
        or raw.get("placement_prompt_sha256") != proposal.prompt_sha256
        or raw.get("placement_response_sha256s") != list(proposal.response_sha256s)
        or receipt.request_id != parent.job_id
        or receipt.source_sha256 != proposal.parent_request.source_sha256
        or receipt.original_prompt_sha256 != proposal.ledger.original_prompt_sha256
        or receipt.plan_sha256 != proposal.stopped_plan_sha256
        or receipt.model_id != proposal.planner_model_id
        or receipt.response_sha256 != proposal.response_sha256s[-1]
    ):
        raise ValueError("placement model provenance changed")
    for artifact_id, digest in zip(
        proposal.response_artifact_ids, proposal.response_sha256s, strict=True
    ):
        matching = [item for item in artifacts if item.artifact_id == artifact_id]
        if len(matching) != 1 or (
            matching[0].kind is not CorrectionArtifactKind.PLACEMENT_RESPONSE
            or matching[0].media_type != "text/plain;charset=utf-8"
            or matching[0].sha256 != digest
            or matching[0].size_bytes > proposal.max_metadata_bytes
            or hashlib.sha256(store.read_artifact(artifact_id)).hexdigest() != digest
        ):
            raise ValueError("placement original response bytes changed")
    source, source_record = owned(CorrectionArtifactKind.SOURCE_IMAGE, proposal.max_image_bytes)
    request = proposal.parent_request
    validate_encoded_image_header(
        source,
        expected_sha256=request.source_sha256,
        expected_width=request.source_size.width,
        expected_height=request.source_size.height,
        expected_media_type=proposal.source_media_type,
        max_image_pixels=proposal.max_image_pixels,
    )
    if source_record.media_type != proposal.source_media_type or (
        correction_request_sha256(request, source_bytes=source, reference_bundle=None)
        != proposal.parent_request_sha256
        or correction_request_sha256(
            proposal.child_request, source_bytes=source, reference_bundle=None
        )
        != proposal.child_request_sha256
    ):
        raise ValueError("placement request or source digest changed")
    revalidate_proposal(proposal)
    return proposal


def publish_pending_placement(
    resolved: Any,
    runtime: Any,
    job: Any,
    outcome: Any,
    *,
    service_id: str,
    capability_id: str,
) -> PlacementProposal:
    """Freeze one deterministic destination after the parent has stopped for review."""
    from image_correction.correction_jobs import CorrectionArtifactKind, PlacementPublicationRecord
    from image_correction.correction_runtime import correction_request_sha256
    from image_correction.reviewed_authorizations import runtime_config_sha256

    settings = resolved.settings
    correction = settings.correction
    planning = settings.placement_planning
    if (
        correction is None
        or planning is None
        or not planning.enabled
        or outcome.placement_proposal is None
        or outcome.placement_receipt is None
        or outcome.ledger is None
        or settings.requirement_planner is None
    ):
        raise ValueError("placement publication lacks complete planning evidence")
    assets = runtime.load_request_assets(
        job.job_id, cloud_editor=False, evaluated_at=job.updated_at
    )
    parent_request = assets.request
    plan_digest = data_plan_sha256(outcome.placement_proposal.candidate_plan_payload)
    # Artifact-bound child identity; a changed nonce cannot reissue a parent's proposal.
    proposal_id = (
        "placement-" + hashlib.sha256((job.job_id + "\0" + plan_digest).encode()).hexdigest()[:32]
    )
    child_payload = parent_request.model_dump(mode="python")
    child_payload.update(
        request_id=proposal_id, output_dir=parent_request.output_dir + "/" + proposal_id
    )
    child_request = type(parent_request).model_validate(child_payload)
    evidence_records = [
        item
        for item in runtime.store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
    ]
    if len(evidence_records) != 1:
        raise ValueError("placement parent planning evidence is ambiguous")
    if len(outcome.placement_response_paths) != len(outcome.placement_response_sha256s):
        raise ValueError("placement response path inventory is incomplete")
    response_ids: list[str] = []
    run_root = resolved.project_paths.resolve(
        parent_request.output_dir, approved_directories={"runs"}, require_exists=True
    )
    for response_path, digest in zip(
        outcome.placement_response_paths, outcome.placement_response_sha256s, strict=True
    ):
        path = resolved.project_paths.resolve(
            response_path, approved_directories={"runs"}, require_exists=True
        )
        if not path.is_relative_to(run_root):
            raise ValueError("placement response belongs to another run")
        with path.open("rb") as response_file:
            response_bytes = response_file.read(correction.service.max_metadata_bytes + 1)
        if (
            len(response_bytes) > correction.service.max_metadata_bytes
            or hashlib.sha256(response_bytes).hexdigest() != digest
        ):
            raise ValueError("placement response bytes are oversized or changed")
        response_record, _ = runtime.store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.PLACEMENT_RESPONSE,
            "text/plain;charset=utf-8",
            response_bytes,
        )
        response_ids.append(response_record.artifact_id)
    proposal = PlacementProposal(
        schema_version="placement-proposal-v1",
        proposal_id=proposal_id,
        parent_job_id=job.job_id,
        parent_actor_id=job.actor_id,
        parent_request_sha256=job.request_sha256,
        planning_evidence_sha256=evidence_records[0].sha256,
        stopped_plan_sha256=outcome.audit_plan_sha256,
        parent_request=parent_request,
        child_request=child_request,
        child_request_sha256=correction_request_sha256(
            child_request, source_bytes=assets.source_bytes, reference_bundle=None
        ),
        ledger=outcome.ledger,
        evidence=outcome.placement_proposal,
        plan_payload=outcome.placement_proposal.candidate_plan_payload,
        plan_sha256=plan_digest,
        placement_settings=planning,
        config_sha256=runtime_config_sha256(resolved),
        implementation_sha256=placement_implementation_sha256(),
        service_id=service_id,
        capability_id=capability_id,
        editor_seed=correction.review.placement_editor_seed,
        expected_sam_provenance=_configured_sam_provenance(settings.segmentation),
        planner_provider_id=settings.requirement_planner.qwen_provider,
        planner_model_id=outcome.placement_receipt.model_id,
        prompt_revision=PLACEMENT_REVISION,
        prompt_sha256=outcome.placement_prompt_sha256,
        response_sha256s=outcome.placement_response_sha256s,
        response_artifact_ids=tuple(response_ids),
        source_media_type=assets.source_record.media_type,
        max_metadata_bytes=correction.service.max_metadata_bytes,
        max_image_bytes=correction.service.max_image_bytes,
        max_image_pixels=correction.service.max_image_pixels,
        created_at=job.updated_at,
        deadline_at=min(
            job.deadline_at,
            job.updated_at + timedelta(seconds=correction.service.job_timeout_seconds),
        ),
    )
    artifact, _ = runtime.store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.PLACEMENT_PROPOSAL,
        PLACEMENT_PROPOSAL_MEDIA_TYPE,
        encode_proposal(proposal),
    )
    runtime.store.publish_placement_proposal(
        PlacementPublicationRecord(
            proposal_id=proposal_id,
            parent_job_id=job.job_id,
            parent_actor_id=job.actor_id,
            parent_etag=job.etag,
            proposal_artifact_id=artifact.artifact_id,
            proposal_sha256=proposal_sha256(proposal),
            planning_evidence_sha256=evidence_records[0].sha256,
            child_job_id=child_request.request_id,
            child_request_sha256=proposal.child_request_sha256,
            config_sha256=proposal.config_sha256,
            deadline_at=proposal.deadline_at,
            created_at=proposal.created_at,
        )
    )
    return proposal


def _configured_sam_provenance(segmentation: Any) -> SamProvenance | None:
    if (
        segmentation is None
        or segmentation.artifact_revision is None
        or segmentation.device is None
        or segmentation.dtype is None
    ):
        return None
    # Artifact-bound: same pinned SAM contract identity used by sam3_service.
    return SamProvenance(
        model_revision=segmentation.artifact_revision,
        transformers_version="5.17.0",
        device=segmentation.device,
        dtype=segmentation.dtype,
    )


def placement_support_masks(proposal: PlacementProposal) -> tuple[bytes, ...]:
    """Rasterize only the original C2 protected boxes, never reviewer-uploaded masks."""
    from image_correction.masking import CandidateMaskSelection, PlacementGuide, build_edit_support
    from image_correction.sam3_contracts import NormalizedBox

    evidence = proposal.evidence
    limits = PlacementLimits(**proposal.placement_settings.model_dump(exclude={"enabled"}))
    grouped = placement_proposal_groups(
        ledger=proposal.ledger,
        verdicts=tuple(
            ObservationVerdict(i.status, i.observation_type, i.evidence)
            for i in evidence.observations
        ),
        proposals={
            i.index: EditProposal(i.scope, i.target, i.operation, i.instruction)
            for i in evidence.edits
        },
        policy=proposal.parent_request.policy,
        limits=limits,
    )
    if len(grouped.groups) != 1:
        raise ValueError("placement protected evidence is invalid")
    group = grouped.groups[0]
    reply = parse_placement_reply(proposal.ledger, group, limits, evidence.reply_payload)
    decision = validate_placement(proposal.ledger, group, reply, limits)
    if decision.code is not None:
        raise ValueError("placement protected evidence no longer validates")
    size = proposal.child_request.source_size
    masks: list[bytes] = []
    for box in decision.protected:
        support = build_edit_support(
            CandidateMaskSelection("review_required", None, (), "no_candidates"),
            width=size.width,
            height=size.height,
            placement=PlacementGuide(
                NormalizedBox(x0=box[0], y0=box[1], x1=box[2], y1=box[3]), True
            ),
        )
        if support.mask is None:
            raise ValueError("placement protected support cannot be rasterized")
        masks.append(support.mask.png)
    return tuple(masks)


def placement_review_html(proposal: PlacementProposal, source_bytes: bytes) -> bytes:
    """Offline review display, including explicit negative requirements and box overlay.

    This presentation grants no permission and never edits source or candidate pixels.
    All visible text is escaped; there are no scripts or external resources.
    """
    from image_correction.audit_plan import RequirementKind

    if hashlib.sha256(source_bytes).hexdigest() != proposal.child_request.source_sha256:
        raise ValueError("placement review source differs from proposal")
    revalidate_proposal(proposal)
    escaped = html.escape
    reply = cast(dict[str, Any], proposal.evidence.reply_payload)
    size = proposal.child_request.source_size
    scale_x = size.width / PLACEMENT_COORDINATE_SCALE
    scale_y = size.height / PLACEMENT_COORDINATE_SCALE
    rectangles: list[str] = []
    for box in reply["new_boxes"]:
        left, top, right, bottom = (
            box[0] * scale_x,
            box[1] * scale_y,
            box[2] * scale_x,
            box[3] * scale_y,
        )
        rectangles.append(
            f'<rect x="{left}" y="{top}" width="{right - left}" '
            f'height="{bottom - top}" fill="none" stroke="red" stroke-width="3"/>'
        )
    keep = reply.get("keep", {})
    for item in keep.values():
        for box in item["boxes"]:
            left, top, right, bottom = (
                box[0] * scale_x,
                box[1] * scale_y,
                box[2] * scale_x,
                box[3] * scale_y,
            )
            rectangles.append(
                f'<rect x="{left}" y="{top}" width="{right - left}" '
                f'height="{bottom - top}" fill="none" stroke="blue" stroke-width="2"/>'
            )
    negatives = [
        item.text for item in proposal.ledger.requirements if item.kind is RequirementKind.NEGATIVE
    ]
    negative_html = "".join(f"<li>{escaped(text)}</li>" for text in negatives) or "<li>None</li>"
    identity = proposal_sha256(proposal)
    source_uri = (
        "data:"
        + proposal.source_media_type
        + ";base64,"
        + base64.b64encode(source_bytes).decode("ascii")
    )
    content = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Exact placement review</title>'
        "<h1>Exact placement proposal</h1><p>Accept or reject this exact proposal. "
        "Changes require a new planning request.</p>"
        f"<p>Target: {escaped(str(reply['object']))}; total {reply['required_total']}; "
        f"visible {reply['visible_count']}; additions {len(reply['new_boxes'])}</p>"
        f"<p>Host: {escaped(str(reply.get('anchor', 'none')))}</p>"
        f"<h2>Negative requirements</h2><ul>{negative_html}</ul>"
        "<p>Lexical checks do not decide semantic conflicts such as “no animals” versus "
        "“kitten”. Review these requirements alongside the proposed target.</p>"
        "<p>Red: proposed footprints. Blue: observed kept boxes; a verified host remains "
        "a location constraint, never extra edit support.</p>"
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size.width} {size.height}" '
        'width="100%" role="img" '
        'aria-label="Source image with proposed and kept footprints">'
        f'<image href="{source_uri}" width="{size.width}" height="{size.height}"/>'
        + "".join(rectangles)
        + "</svg>"
        f"<p>Source SHA-256: {proposal.child_request.source_sha256}</p>"
        f"<p>Plan SHA-256: {proposal.plan_sha256}</p><p>Proposal SHA-256: {identity}</p>"
        f"<p>Route: {escaped(proposal.service_id)} / {escaped(proposal.capability_id)}</p>"
        f"<p>Deadline: {escaped(proposal.deadline_at.isoformat())}</p>"
        "<h2>Frozen plan</h2><pre>"
        + escaped(canonical_data(proposal.plan_payload).decode())
        + "</pre></html>"
    )
    return content.encode("utf-8")
