"""Frozen, non-executable F4 placement data and deterministic C2 revalidation.

Decoding this module's records never grants permission. Only the execution registry
resolves an accepted, uniquely claimed proposal into in-process authority.

R3 (user decision 148, N056): a ``placement-proposal-v2`` can be accepted only with a
complete human attestation of every prompt clause and every SOURCE instance, stored as
an immutable artifact that the decision identity binds. A placement child's candidate
can be accepted only with a separate human count of the displayed final image. A
``placement-proposal-v1`` still decodes as historical data but can never be accepted.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import html
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, Protocol, Self, cast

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
from image_correction.auto_reference_evidence import AutoReferenceEvidence
from image_correction.config import PlacementPlanningSettings, PlacementSemanticGuardSettings
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    RegistryId,
    Sha256Digest,
)
from image_correction.immutables import deep_thaw
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.language_tables import language_data_bindings
from image_correction.language_tag import LanguageTag
from image_correction.observation_audit import (
    EMPTY_SEMANTIC_VETOES,
    MAX_ADDED_INSTANCES,
    MAX_EXISTING_INSTANCES,
    MAX_PLACEMENT_CALLS,
    PLACEMENT_COORDINATE_SCALE,
    PLACEMENT_REVISION,
    EditProposal,
    EditScope,
    ObservationVerdict,
    PlacementLimits,
    PlacementProposalEvidence,
    SemanticVetoTable,
    assemble_audit_plan,
    finalize_placements,
    parse_placement_reply,
    placement_proposal_groups,
    validate_placement,
)
from image_correction.placement_authority import payload_edit_facts, plan_content
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerStatus,
    RequirementLedger,
)
from image_correction.safe_artifact_io import read_at_most
from image_correction.sam3_contracts import SamProvenance
from image_correction.vlm_provider_ids import same_stored_identity
from image_correction.wait_limits import bounded_offset

if TYPE_CHECKING:
    from image_correction.audit_receipt import AuditReceiptView
    from image_correction.correction_jobs import (
        CandidateAttemptRecord,
        CorrectionArtifactRecord,
        CorrectionJobStore,
        DurableCorrectionJob,
        PlacementDecisionRecord,
        PlacementPublicationRecord,
    )


class PlacementEvidenceReader(Protocol):
    """The read-only store surface the placement evidence validators use.

    ``CorrectionJobStore`` provides it, and so does the store's transaction-bound reader
    that a durable COMPLETED transition uses to re-resolve its proof (R3 I3).
    """

    def get_job(self, job_id: str) -> DurableCorrectionJob | None: ...

    def artifacts_for_job(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]: ...

    def read_artifact(self, artifact_id: str) -> bytes: ...

    def placement_decision(self, proposal_id: str) -> PlacementDecisionRecord | None: ...

    def get_placement_publication(self, proposal_id: str) -> PlacementPublicationRecord | None: ...


# Protocol-bound discriminants, canonical domain and parser ceiling.
PLACEMENT_PROPOSAL_MEDIA_TYPE = "application/vnd.image-correction.placement-proposal+json;version=1"
PROPOSAL_MAX_BYTES = 1_048_576
_PROPOSAL_DOMAIN = b"reviewed-placement-proposal-v1\0"
# R3 protocol-bound identities. The proposal digest domain stays v1 for both proposal
# versions: the schema_version inside the canonical bytes already separates them.
PLACEMENT_PROPOSAL_V1: Final = "placement-proposal-v1"
PLACEMENT_PROPOSAL_V2: Final = "placement-proposal-v2"
# Counting policy of decision 148: only real, physically present, distinct instances.
COUNT_POLICY_ID: Final = "physical-instances-v1"
SOURCE_ATTESTATION_SCHEMA: Final = "correction-placement-source-attestation-v1"
ATTESTATION_RECORD_SCHEMA: Final = "correction-placement-attestation-record-v1"
FINAL_COUNT_SCHEMA: Final = "correction-placement-final-count-v1"
FINAL_RECORD_SCHEMA: Final = "correction-placement-final-attestation-record-v1"
PLACEMENT_ATTESTATION_MEDIA_TYPE = (
    "application/vnd.image-correction.placement-attestation+json;version=1"
)
PLACEMENT_FINAL_ATTESTATION_MEDIA_TYPE = (
    "application/vnd.image-correction.placement-final-attestation+json;version=1"
)
_ATTESTED_DECISION_DOMAIN = b"reviewed-placement-attested-decision-v1\0"
# Protocol-bound parser limits: the checklist mirrors the prompt's bounded segments,
# and a resolution scans a bounded number of stored attestations.
ATTESTATION_MAX_BYTES = 262_144
MAX_CHECKLIST_CLAUSES = 256
MAX_STORED_ATTESTATIONS = 64
MAX_FINAL_INSTANCES = 64
# Safety-bound English-first script allowlist (decision 148): printable ASCII plus the
# common typographic quotes, dashes and ellipsis. Any other character is a language or
# spelling the v1 attestation does not support, so the clause cannot be attested.
_ENGLISH_EXTRA_CHARACTERS = frozenset("\t\n\r\u2018\u2019\u201c\u201d\u2013\u2014\u2026")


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
    # Decisions 282b and D4: replies of the second and later placement calls of a
    # count-reading plan (kinds batched per call, chunks), in call order. Omitted while
    # empty, so single-call evidence keeps its exact bytes; only automatic placement reads
    # them, the human F4 path refuses them.
    additional_reply_payloads: Annotated[
        tuple[dict[str, JsonValue], ...], Field(max_length=MAX_PLACEMENT_CALLS - 1)
    ] = Field(default=(), exclude_if=lambda value: not value)

    @property
    def reply_payloads(self) -> tuple[dict[str, JsonValue], ...]:
        """Every original placement reply, in group order."""
        return (self.reply_payload, *self.additional_reply_payloads)

    @classmethod
    def from_execution(cls, evidence: PlacementProposalEvidence) -> PendingPlacementEvidence:
        replies = evidence.placement_reply_payloads
        if not 1 <= len(replies) <= MAX_PLACEMENT_CALLS:
            raise ValueError("a placement proposal requires one original reply per call")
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
            reply_payload=deep_thaw(replies[0]),
            candidate_plan_payload=deep_thaw(evidence.candidate_plan_payload),
            additional_reply_payloads=tuple(deep_thaw(item) for item in replies[1:]),
        )


class PlacementProposal(_PlacementData):
    # v1 is historical data that can never be accepted; v2 freezes the semantic guard.
    schema_version: Literal["placement-proposal-v1", "placement-proposal-v2"]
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
    # v2 only: the guard in force at publication (null keeps attested acceptance off).
    # Omitted while null, so every v1 proposal keeps its exact canonical bytes.
    semantic_guard: PlacementSemanticGuardSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 190c: metadata only; reference bytes remain owned by the parent.
    auto_references: AutoReferenceEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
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
        if self.schema_version == PLACEMENT_PROPOSAL_V1 and self.semantic_guard is not None:
            raise ValueError("a v1 placement proposal cannot carry a semantic guard")
        if self.auto_references is not None and (
            self.schema_version != PLACEMENT_PROPOSAL_V2
            or self.semantic_guard is None
            or self.auto_references.ledger_sha256 != self.ledger.sha256
            or self.auto_references.bundle_sha256 is None
            or self.auto_references.plan_synthesis is not None
        ):
            raise ValueError("automatic placement needs guarded v2 parent reference evidence")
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


def proposal_semantic_vetoes(proposal: PlacementProposal) -> SemanticVetoTable:
    """The frozen veto table of a proposal; a v1 proposal predates the table."""

    guard = proposal.semantic_guard
    if guard is None:
        return EMPTY_SEMANTIC_VETOES
    return SemanticVetoTable(
        hypernyms=tuple((item.term, item.covers) for item in guard.veto_hypernyms),
        synonyms=guard.veto_synonyms,
    )


def proposal_limits(proposal: PlacementProposal) -> PlacementLimits:
    return PlacementLimits(
        **proposal.placement_settings.model_dump(exclude={"enabled"}),
        semantic_vetoes=proposal_semantic_vetoes(proposal),
    )


def revalidate_proposal(proposal: PlacementProposal) -> PlacementPlanData:
    """Reconstruct groups and run original C2 parsing, geometry and finalization."""
    evidence = proposal.evidence
    ledger = proposal.ledger
    if evidence.additional_reply_payloads:
        # Human F4 reviews one call of one object kind; multi-call evidence is automatic
        # only (282b, D4).
        raise ValueError("placement proposal carries more than one call")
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
    limits = proposal_limits(proposal)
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
    data = PlacementPlanData.validate_payload(regenerated, context=context)
    if proposal.auto_references is not None:
        from image_correction.auto_reference_synthesis import verify_auto_plan

        owners = [
            item for item in proposal.auto_references.keywords if item.decision == "reference_edit"
        ]
        if (
            len(owners) != 1
            or owners[0].audit_verdict != "absent"
            or owners[0].decision_reason != "covered_edit"
            or owners[0].edit_ids != (data.edits[0].id,)
        ):
            raise ValueError("automatic placement requires exactly its absent reference edit")
        verify_auto_plan(proposal.auto_references, data)
    return data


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


@functools.cache
def _placement_package_entries() -> dict[str, str]:
    """Hash every source file of the installed package once per process.

    The loaded code is fixed at import, and every dispatch re-reads it otherwise (a full
    package hash per call made one pipeline run take minutes).
    """
    package = Path(__file__).resolve().parent
    return {
        path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(package.rglob("*.py"))
    }


def placement_implementation_sha256() -> str:
    """Bind the whole installed project package; changed code requires a new proposal.

    The source package is the artifact-bound scope, independent of deployment paths. The
    verified language table digests are bound too, because the readers behind the planner
    guards change behaviour with them; this needs the language data root and is read per
    call (the table digests are cached by ``language_tables``, so a new root takes effect).
    No historical proposal or qualification is rebound when this digest changes.
    """
    entries = _placement_package_entries()
    bindings = language_data_bindings(Path(name).name for name in entries)
    return hashlib.sha256(canonical_data({**entries, **bindings})).hexdigest()


def validate_placement_child_lineage(
    store: PlacementEvidenceReader, proposal: PlacementProposal
) -> None:
    """Registry rechecks durable lineage at every admission and dispatch resolution."""
    from image_correction.audit_receipt import parse_audit_receipt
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
            qwen_receipt=parse_audit_receipt(stopped["placement_receipt"]),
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


def validate_proposal_configuration(
    proposal: PlacementProposal, resolved: object, *, route_chain: Sequence[str]
) -> None:
    """Compare the proposal with the live settings; ``route_chain`` is the parent job's own.

    The proposal binds the route its parent job runs first (``job_route_head``: reordered for
    a masked job, decision 384), not the profile's configured first route.
    """

    from image_correction.audit_receipt import AuditReceiptError, configured_audit_identity
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.reviewed_authorizations import runtime_config_sha256

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise ValueError("placement requires current resolved settings")
    try:
        audit_identity = configured_audit_identity(resolved)
    except AuditReceiptError:
        raise ValueError("placement configuration or implementation changed") from None
    settings = resolved.settings
    correction = settings.correction
    if correction is None or (
        runtime_config_sha256(resolved) != proposal.config_sha256
        or settings.placement_planning != proposal.placement_settings
        or settings.placement_semantic_guard != proposal.semantic_guard
        or correction.service.max_metadata_bytes != proposal.max_metadata_bytes
        or correction.service.max_image_bytes != proposal.max_image_bytes
        or correction.service.max_image_pixels != proposal.max_image_pixels
        or correction.review.placement_editor_seed != proposal.editor_seed
        or _configured_sam_provenance(settings.segmentation) != proposal.expected_sam_provenance
        or settings.requirement_planner is None
        or not same_stored_identity(proposal.planner_provider_id, audit_identity.provider_id)
        or audit_identity.model_id != proposal.planner_model_id
        or not route_chain
        or route_chain[0] != proposal.service_id
        or proposal.implementation_sha256 != placement_implementation_sha256()
        or proposal.prompt_revision != PLACEMENT_REVISION
    ):
        raise ValueError("placement configuration or implementation changed")


def placement_replies_bound(receipt: AuditReceiptView, response_sha256s: tuple[str, ...]) -> bool:
    """Whether the receipt's replies are the proposal's stored placement replies (decision 555).

    A v1 (local) receipt binds the last reply alone. A v2 (cloud) receipt binds every call: the
    whole sequence is one its protocol produces, every call was answered by the configured model,
    and the placement-stage calls are exactly the stored placement replies, in order.
    """

    from image_correction.audit_receipt import STAGE_PLACEMENT, stage_sequence_valid

    if not response_sha256s or not receipt.artifacts:
        return False
    if receipt.protocol is None:
        return receipt.artifacts[-1][1] == response_sha256s[-1]
    if not len(receipt.artifacts) == len(receipt.stages) == len(receipt.answering_models):
        return False
    return (
        stage_sequence_valid(receipt.protocol, receipt.stages)
        and all(item == receipt.model_id for item in receipt.answering_models)
        and tuple(
            digest
            for (_, digest), stage in zip(receipt.artifacts, receipt.stages, strict=True)
            if stage == STAGE_PLACEMENT
        )
        == response_sha256s
    )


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
        or raw.get("auto_references")
        != (
            None
            if proposal.auto_references is None
            else proposal.auto_references.model_dump(mode="json")
        )
    ):
        raise ValueError("placement planning payload differs from the proposal")
    from image_correction.audit_receipt import audit_receipt_view, parse_audit_receipt

    receipt = audit_receipt_view(parse_audit_receipt(raw.get("placement_receipt")))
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
        or not same_stored_identity(receipt.provider_id, proposal.planner_provider_id)
        or not placement_replies_bound(receipt, proposal.response_sha256s)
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
    # Decision 384: the parent's digest binds its user mask, so the same input is read here.
    # A masked parent's placement child is refused by name at submission (never forked).
    parent_mask = (
        owned(CorrectionArtifactKind.USER_MASK, proposal.max_image_bytes)[0]
        if any(item.kind is CorrectionArtifactKind.USER_MASK for item in artifacts)
        else None
    )
    if source_record.media_type != proposal.source_media_type or (
        correction_request_sha256(
            request, source_bytes=source, reference_bundle=None, user_mask=parent_mask
        )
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
    from image_correction.audit_receipt import audit_receipt_view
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
    automatic = outcome.auto_reference_payload
    if automatic is None and len(outcome.placement_response_paths) != len(
        outcome.placement_response_sha256s
    ):
        raise ValueError("placement response path inventory is incomplete")
    response_ids: list[str] = []
    run_root = resolved.project_paths.resolve(
        parent_request.output_dir, approved_directories={"runs"}, require_exists=True
    )
    response_inputs: list[tuple[str | None, str, bytes | None]] = []
    if automatic is not None:
        from image_correction.auto_reference_artifacts import verify_stored_replies

        verify_stored_replies(
            runtime.store, job.job_id, {"placement": outcome.placement_response_sha256s}
        )
        responses = tuple(item for item in automatic.replies if item.stage == "placement")
        if tuple(item.sha256 for item in responses) != outcome.placement_response_sha256s:
            raise ValueError("automatic placement response inventory changed")
        response_inputs = [(None, item.sha256, item.content.encode("utf-8")) for item in responses]
    else:
        response_inputs = [
            (path, digest, None)
            for path, digest in zip(
                outcome.placement_response_paths, outcome.placement_response_sha256s, strict=True
            )
        ]
    for response_path, digest, response_bytes in response_inputs:
        if response_bytes is None:
            assert response_path is not None
            path = resolved.project_paths.resolve(
                response_path, approved_directories={"runs"}, require_exists=True
            )
            if not path.is_relative_to(run_root):
                raise ValueError("placement response belongs to another run")
            with path.open("rb") as response_file:
                response_bytes = read_at_most(
                    response_file, correction.service.max_metadata_bytes + 1
                )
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
        schema_version=PLACEMENT_PROPOSAL_V2,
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
        semantic_guard=settings.placement_semantic_guard,
        auto_references=outcome.auto_references,
        config_sha256=runtime_config_sha256(resolved),
        implementation_sha256=placement_implementation_sha256(),
        service_id=service_id,
        capability_id=capability_id,
        editor_seed=correction.review.placement_editor_seed,
        expected_sam_provenance=_configured_sam_provenance(settings.segmentation),
        planner_provider_id=audit_receipt_view(outcome.placement_receipt).provider_id,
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
            job.updated_at
            + timedelta(seconds=bounded_offset(correction.service.job_timeout_seconds)),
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
    from .resources import configured_tf32

    return SamProvenance(
        model_revision=segmentation.artifact_revision,
        transformers_version="5.17.0",
        device=segmentation.device,
        dtype=segmentation.dtype,
        tf32=configured_tf32(segmentation.allow_tf32),
    )


def placement_support_masks(proposal: PlacementProposal) -> tuple[bytes, ...]:
    """Rasterize only the original C2 protected boxes, never reviewer-uploaded masks."""
    from image_correction.masking import CandidateMaskSelection, PlacementGuide, build_edit_support
    from image_correction.sam3_contracts import NormalizedBox

    evidence = proposal.evidence
    limits = proposal_limits(proposal)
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


class ClauseAttestation(_PlacementData):
    """The reviewer's verdict on one prompt clause, bound to its exact text digest."""

    clause_id: str = Field(pattern=r"^(?:original|enhanced):(?:0|[1-9][0-9]{0,3})$")
    text_sha256: Sha256Digest
    verdict: Literal["compatible", "conflict", "unresolved"]


class SourceInstanceAttestation(_PlacementData):
    """The reviewer's verdict on one SOURCE instance that the frozen reply enumerates."""

    existing_index: int = Field(ge=0, lt=MAX_EXISTING_INSTANCES)
    verdict: Literal["real_instance", "not_instance", "unresolved"]


class PlacementSourceAttestation(_PlacementData):
    """Human SOURCE-count and clause evidence carried by a v2 F4 accept (decision 148).

    Non-executable data. Null ``required_total`` or ``unlisted_source_instances`` states
    that the reviewer could not establish the value, which refuses acceptance.
    """

    schema_version: Literal["correction-placement-source-attestation-v1"]
    proposal_id: RegistryId
    proposal_sha256: Sha256Digest
    # A language tag (the shared RFC 5646 validator, case-folded), so an unsupported language
    # refuses explicitly instead of failing to decode.
    prompt_language: LanguageTag
    count_policy: Literal["physical-instances-v1"]
    required_total: int | None = Field(ge=1, le=MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES)
    clause_verdicts: Annotated[
        tuple[ClauseAttestation, ...], Field(min_length=1, max_length=MAX_CHECKLIST_CLAUSES)
    ]
    source_instances: Annotated[
        tuple[SourceInstanceAttestation, ...], Field(max_length=MAX_EXISTING_INSTANCES)
    ]
    unlisted_source_instances: int | None = Field(ge=0)


class PlacementAttestationRecord(_PlacementData):
    """The stored SOURCE attestation with the authenticated reviewer and decision time."""

    schema_version: Literal["correction-placement-attestation-record-v1"]
    reviewer_id: RegistryId
    attested_at: AwareDatetime
    attestation: PlacementSourceAttestation


class FinalInstance(_PlacementData):
    """One distinct real instance in the displayed final image, in 0-1000 coordinates."""

    box: tuple[int, int, int, int]

    @field_validator("box")
    @classmethod
    def box_is_ordered(cls, value: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = value
        if not (
            0 <= x0 < x1 <= PLACEMENT_COORDINATE_SCALE
            and 0 <= y0 < y1 <= PLACEMENT_COORDINATE_SCALE
        ):
            raise ValueError("final instance box is invalid")
        return value


class PlacementFinalCountAttestation(_PlacementData):
    """Human count of the displayed final candidate image of one placement child.

    It certifies count truth for that exact displayed artifact only and grants no
    execution authority (N056 invariant 3).
    """

    schema_version: Literal["correction-placement-final-count-v1"]
    child_job_id: RegistryId
    proposal_id: RegistryId
    proposal_sha256: Sha256Digest
    candidate_ordinal: int = Field(ge=0, le=63)
    candidate_result_sha256: Sha256Digest
    displayed_artifact_id: RegistryId
    displayed_sha256: Sha256Digest
    count_policy: Literal["physical-instances-v1"]
    final_instances: Annotated[tuple[FinalInstance, ...], Field(max_length=MAX_FINAL_INSTANCES)]
    unresolved: bool

    @model_validator(mode="after")
    def instances_are_distinct(self) -> Self:
        boxes = [item.box for item in self.final_instances]
        if len(set(boxes)) != len(boxes):
            raise ValueError("final instances must be distinct")
        return self


class PlacementFinalAttestationRecord(_PlacementData):
    """The stored final-count attestation with the authenticated reviewer and time."""

    schema_version: Literal["correction-placement-final-attestation-record-v1"]
    reviewer_id: RegistryId
    attested_at: AwareDatetime
    attestation: PlacementFinalCountAttestation


AttestationRecord = PlacementAttestationRecord | PlacementFinalAttestationRecord


def encode_attestation_record(record: AttestationRecord) -> bytes:
    if not isinstance(record, (PlacementAttestationRecord, PlacementFinalAttestationRecord)):
        raise TypeError("placement attestation record is invalid")
    return canonical_data(record.model_dump(mode="json"))


def decode_attestation_record(kind: str, media_type: str, payload: bytes) -> AttestationRecord:
    """Strict, bounded and canonical decoding; it checks no binding and grants nothing."""

    model: type[PlacementAttestationRecord] | type[PlacementFinalAttestationRecord]
    if kind == "placement_attestation":
        model, expected_media_type = PlacementAttestationRecord, PLACEMENT_ATTESTATION_MEDIA_TYPE
    elif kind == "placement_final_attestation":
        model, expected_media_type = (
            PlacementFinalAttestationRecord,
            PLACEMENT_FINAL_ATTESTATION_MEDIA_TYPE,
        )
    else:
        raise ValueError("placement attestation kind is unknown")
    if media_type != expected_media_type:
        raise ValueError("placement attestation media type differs")
    raw = strict_placement_json(payload, max_bytes=ATTESTATION_MAX_BYTES)
    try:
        canonical = canonical_data(raw)
    except RecursionError as error:
        raise ValueError("placement attestation nesting is too deep") from error
    record = validate_json_bounded(model, canonical, strict=True, max_depth=MAX_STORED_JSON_DEPTH)
    if encode_attestation_record(record) != payload:
        raise ValueError("placement attestation bytes are not canonical")
    return record


def parse_source_attestation(raw: object) -> PlacementSourceAttestation:
    """Decode an operator-supplied attestation object strictly (no coercion)."""

    try:
        canonical = canonical_data(raw)
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("placement attestation is not canonical JSON data") from error
    return validate_json_bounded(
        PlacementSourceAttestation, canonical, strict=True, max_depth=MAX_STORED_JSON_DEPTH
    )


def parse_final_count_attestation(
    payload: bytes, *, max_bytes: int
) -> PlacementFinalCountAttestation:
    raw = strict_placement_json(payload, max_bytes=min(max_bytes, ATTESTATION_MAX_BYTES))
    try:
        canonical = canonical_data(raw)
    except RecursionError as error:
        raise ValueError("placement final count nesting is too deep") from error
    return validate_json_bounded(
        PlacementFinalCountAttestation, canonical, strict=True, max_depth=MAX_STORED_JSON_DEPTH
    )


@dataclass(frozen=True, slots=True)
class PlacementClause:
    """One source-bound prompt clause that the reviewer must judge against the target."""

    clause_id: str
    prompt_role: Literal["original", "enhanced"]
    locator: str
    start: int
    end: int
    text: str
    text_sha256: str
    requirement_ids: tuple[str, ...]
    supported_script: bool
    # Review-only context: the structural kind the prompt declares for this clause (a
    # JSON ``kind`` member, an XML ``kind`` attribute or a declared key) and the fully
    # decoded recognition view of ``text``. Neither grants anything.
    declared_kind: str | None = None
    recognition_text: str = ""


def _english_script(text: str) -> bool:
    return all(
        " " <= character <= "~" or character in _ENGLISH_EXTRA_CHARACTERS for character in text
    )


# Protocol-bound decoders of the recognition view (R3 S2, invariant I2). A consumer of
# the prompt may read numeric character references (with or without the closing
# semicolon), HTML named references (including the legacy names HTML accepts without a
# semicolon), JSON or Python escapes and percent-encoding, so the recognition view is
# their bounded fixed point and the English-first allowlist applies to every view.
# Numeric references decode strictly to their exact code point before the HTML decoder
# runs, so a C0 or C1 control stays visible instead of HTML's windows-1252 remapping
# or silent drop; an invalid code point or a surrogate decodes to U+FFFD. Any
# ``&name`` or ``&#`` form left in the settled view is a reference no supported
# decoder certifies, so it refuses. Nothing is normalized into a safe form.
_NUMERIC_REFERENCE = re.compile(r"&#(?:([0-9]+)|[xX]([0-9a-fA-F]+));?")
_UNCERTIFIED_REFERENCE = re.compile(r"&[0-9A-Za-z#]")
_ESCAPE_SEQUENCE = re.compile(
    r"\\(?:u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8})|x([0-9a-fA-F]{2})|([0-7]{1,3})|([abfnrtv])"
    r"|N\{[^}]*\})"
)
# JSON and C short escapes; each decodes to a control character or allowed whitespace.
_SHORT_ESCAPES: Mapping[str, str] = {
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
}
# Protocol-bound decoding ceiling: a view that still changes after this many rounds of
# every decoder is nested encoding the review cannot certify, so it refuses.
_MAX_DECODE_ROUNDS = 4
_REPLACEMENT = "\ufffd"


def _code_point(digits: str, base: int) -> str:
    if len(digits) > 8:
        return _REPLACEMENT
    value = int(digits, base)
    if value == 0 or value > 0x10FFFF or 0xD800 <= value <= 0xDFFF:
        return _REPLACEMENT
    return chr(value)


def _decode_numeric_reference(match: re.Match[str]) -> str:
    decimal, hexadecimal = match.groups()
    if decimal is not None:
        return _code_point(decimal, 10)
    return _code_point(hexadecimal, 16)


def _decode_escape(match: re.Match[str]) -> str:
    short_u, long_u, byte, octal, short = match.groups()
    hexadecimal = short_u or long_u or byte
    if hexadecimal is not None:
        return _code_point(hexadecimal, 16)
    if octal is not None:
        return _code_point(octal, 8)
    if short is not None:
        return _SHORT_ESCAPES[short]
    # A named escape (\N{...}) names a character the review cannot see.
    return _REPLACEMENT


def recognition_views(text: str) -> tuple[str, ...] | None:
    """Every decoded view of ``text``, or ``None`` when decoding does not settle.

    The last view is the fixed point of every supported decoder (I2). Each round applies
    every decoder, so mixed or layered encodings (``&#92;u732b``, ``%26eacute``,
    ``&amp;nbsp``) are reached. Decoders only replace ASCII escape sequences, so a
    character outside the allowlist, once produced, stays in every later view.
    """

    from urllib.parse import unquote

    views = [text]
    current = text
    for _ in range(_MAX_DECODE_ROUNDS):
        decoded = _NUMERIC_REFERENCE.sub(_decode_numeric_reference, current)
        decoded = html.unescape(decoded)
        decoded = _ESCAPE_SEQUENCE.sub(_decode_escape, decoded)
        decoded = unquote(decoded, errors="replace")
        if decoded == current:
            return tuple(views)
        views.append(decoded)
        current = decoded
    return None


def _recognition_problem(text: str) -> str | None:
    """Why ``text`` cannot be certified (I2), or ``None`` when every view passes."""

    views = recognition_views(text)
    if views is None or not all(_english_script(view) for view in views):
        return "prompt_script_unsupported"
    if _UNCERTIFIED_REFERENCE.search(views[-1]) is not None:
        return "prompt_reference_uncertified"
    return None


def recognition_supported(text: str) -> bool:
    """English-first allowlist over the raw text and every decoded view (decision 148)."""

    return _recognition_problem(text) is None


def _recognition_text(text: str) -> str:
    views = recognition_views(text)
    return _REPLACEMENT if views is None else views[-1]


def prompt_recognition_problems(envelope: Any) -> tuple[str, ...]:
    """Reasons why a prompt's review context cannot be certified complete (R3 S2).

    Fail-closed invariant: every meaningful part of the prompt is either a reviewed
    clause or structure that the checklist renders beside one (a JSON key or XML element
    or attribute name in the clause locator, or a declared kind). The whole raw prompt
    and every decoded view must pass the English-first allowlist, and the settled view
    may hold no reference that no supported decoder certifies. XML comments,
    processing instructions other than a leading XML declaration and document type
    declarations are never rendered, so they refuse; so does an XML ``kind`` attribute
    that declares no known kind, a JSON null or empty container, and any non-whitespace
    text the segmenter drops.
    """

    from image_correction.prompt_segments import segment_prompt
    from image_correction.prompts import ParseStatus, PromptFormat

    raw = envelope.raw_content
    problems: list[str] = []
    recognition = _recognition_problem(raw)
    if recognition is not None:
        problems.append(recognition)
    segments = segment_prompt(envelope)
    covered = bytearray(len(raw))
    for segment in segments:
        covered[segment.start : segment.end] = b"\x01" * (segment.end - segment.start)
    locators = {segment.locator for segment in segments}
    parsed = envelope.parse_status is ParseStatus.PARSED
    structural = bytearray(len(raw))
    if parsed and envelope.declared_format is PromptFormat.JSON:
        problems.extend(_json_structure_problems(raw, locators, structural))
    elif (
        parsed
        and envelope.declared_format is PromptFormat.XML
        and not all(locator.startswith("sentence[") for locator in locators)
    ):
        problems.extend(_xml_structure_problems(raw, locators, structural))
    elif parsed and envelope.declared_format is PromptFormat.TAGS:
        _tag_structure(envelope, segments, structural)
    if any(
        not covered[index] and not structural[index] and not character.isspace()
        for index, character in enumerate(raw)
    ):
        problems.append("prompt_text_dropped")
    return tuple(dict.fromkeys(problems))


class _JsonMembers(tuple[tuple[str, Any], ...]):
    """Ordered JSON object members, duplicates kept, distinct from a JSON array."""

    __slots__ = ()


def _mark(structural: bytearray, start: int, end: int) -> None:
    structural[start:end] = b"\x01" * (end - start)


def _json_structure_problems(raw: str, locators: set[str], structural: bytearray) -> list[str]:
    """Every terminal JSON node must be a clause, except a declared ``kind`` member.

    Keys reach the reviewer through the clause locators, so a key survives review only
    when a terminal node below it is a clause. Syntax and keys are structural; the
    terminal check below decides whether anything they carry was dropped.
    """

    from image_correction.audit_plan import RequirementKind

    def child(pointer: str, token: str) -> str:
        escaped = token.replace("~", "~0").replace("/", "~1")
        return f"/{escaped}" if pointer == "/" else f"{pointer}/{escaped}"

    def declared_kind_member(members: _JsonMembers) -> bool:
        # Mirrors the segmenter: ``{"kind": <known kind>, "text": <scalar>}`` folds the
        # kind into the text clause, where the checklist renders it.
        declared = dict(members)
        kind, text = declared.get("kind"), declared.get("text")
        if len(declared) != len(members) or not isinstance(kind, str):
            return False
        if text is None or not isinstance(text, (str, int, float)):
            return False
        try:
            RequirementKind(kind)
        except ValueError:
            return False
        return True

    problems: list[str] = []
    try:
        from image_correction.prompt_segments import MAX_SEGMENT_JSON_DEPTH

        value = loads_bounded(raw, object_pairs_hook=_JsonMembers, max_depth=MAX_SEGMENT_JSON_DEPTH)
    except (ValueError, RecursionError):
        return ["json_structure_uncertified"]
    pending: list[tuple[str, Any]] = [("/", value)]
    while pending:
        pointer, node = pending.pop()
        if node is None:
            problems.append("json_null")
        elif isinstance(node, (_JsonMembers, list)) and not node:
            problems.append("json_empty_container")
        elif isinstance(node, _JsonMembers):
            exempt = declared_kind_member(node)
            pending.extend(
                (child(pointer, name), item)
                for name, item in node
                if not (exempt and name == "kind")
            )
        elif isinstance(node, list):
            pending.extend((child(pointer, str(index)), item) for index, item in enumerate(node))
        elif pointer not in locators:
            problems.append("json_value_dropped")
    # JSON syntax, keys and the declared kind members are structure; the terminal check
    # above already refused any value that is not a reviewed clause.
    _mark(structural, 0, len(raw))
    return problems


def _xml_structure_problems(raw: str, locators: set[str], structural: bytearray) -> list[str]:
    from image_correction.audit_plan import RequirementKind
    from image_correction.prompt_segments import _XML_ATTRIBUTE, _XML_TOKEN

    problems: list[str] = []
    stack: list[tuple[str, dict[str, int]]] = []
    for token in _XML_TOKEN.finditer(raw):
        text = token.group(0)
        _mark(structural, token.start(), token.end())
        if text.startswith("<!--"):
            problems.append("xml_comment")
        elif text.startswith("<?"):
            if token.start() != 0 or _XML_DECLARATION.fullmatch(text) is None:
                problems.append("xml_processing_instruction")
        elif text.startswith("<!DOCTYPE"):
            problems.append("xml_doctype")
        elif token.group("cdata") is not None:
            # CDATA content is text that the segmenter reviews; only its markers are
            # structural.
            structural[token.start("cdata") : token.end("cdata")] = bytes(
                token.end("cdata") - token.start("cdata")
            )
        elif token.group("close") is not None:
            if stack:
                stack.pop()
        elif token.group("open") is not None:
            tag = token.group("open")
            if stack:
                siblings = stack[-1][1]
                siblings[tag] = siblings.get(tag, 0) + 1
                xpath = f"{stack[-1][0]}/{tag}[{siblings[tag]}]"
            else:
                xpath = f"/{tag}[1]"
            for attribute in _XML_ATTRIBUTE.finditer(token.group("attrs")):
                name = attribute.group(1)
                value = attribute.group(2) if attribute.group(2) is not None else attribute.group(3)
                if name == "kind":
                    try:
                        RequirementKind(value)
                    except ValueError:
                        problems.append("xml_kind_invalid")
                    # The segmenter applies a kind only to the element's own text, so a
                    # kind on an element without a text clause would never be rendered.
                    if not any(locator.startswith(xpath + "/text()") for locator in locators):
                        problems.append("xml_kind_unbound")
                elif f"{xpath}/@{name}" not in locators:
                    problems.append("xml_attribute_dropped")
            if not any(locator == xpath or locator.startswith(xpath + "/") for locator in locators):
                problems.append("xml_element_dropped")
            if not token.group("selfclose"):
                stack.append((xpath, {}))
    return problems


# Protocol-bound: the only processing instruction a certified XML prompt may carry.
_XML_DECLARATION = re.compile(
    r"<\?xml(?:\s+(?:version|encoding|standalone)\s*=\s*(?:\"[^\"]*\"|'[^']*'))*\s*\?>"
)


def _tag_structure(envelope: Any, segments: Any, structural: bytearray) -> None:
    """Tag delimiters and a declared ``key:`` prefix before a clause are structure."""

    from image_correction.prompts import TAG_DELIMITER_PATTERN, TagToken

    raw = envelope.raw_content
    for delimiter in TAG_DELIMITER_PATTERN.finditer(raw):
        _mark(structural, delimiter.start(), delimiter.end())
    tokens = envelope.parsed_content
    if not isinstance(tokens, (tuple, list)):
        return
    for token in tokens:
        if not isinstance(token, TagToken):
            continue
        for segment in segments:
            if (
                segment.declared_kind is not None
                and token.start <= segment.start
                and segment.end <= token.end
            ):
                _mark(structural, token.start, segment.start)


def placement_clause_checklist(proposal: PlacementProposal) -> tuple[PlacementClause, ...]:
    """Derive the complete clause checklist from the frozen request and ledger.

    Every segment of the original and enhanced prompt is one clause, so text the ledger
    did not extract is still judged. Every ledger requirement must lie inside exactly
    one clause of its own prompt; otherwise the checklist cannot be complete and the
    attestation is refused.
    """

    from image_correction.prompt_segments import segment_prompt
    from image_correction.reviewed_ledger import request_prompt_envelopes

    ledger = proposal.ledger
    original, enhanced = request_prompt_envelopes(proposal.parent_request)
    if (enhanced is None) != (ledger.enhanced_prompt_id is None):
        raise ValueError("placement prompt roles differ from the ledger")
    roles: list[tuple[Literal["original", "enhanced"], Any, str, str | None]] = [
        ("original", original, ledger.original_prompt_id, ledger.original_prompt_sha256)
    ]
    if enhanced is not None:
        assert ledger.enhanced_prompt_id is not None
        roles.append(
            ("enhanced", enhanced, ledger.enhanced_prompt_id, ledger.enhanced_prompt_sha256)
        )
    clauses: list[PlacementClause] = []
    placed: dict[str, int] = {}
    for role, envelope, prompt_id, prompt_sha in roles:
        # Content binding: the ledger's prompt identifiers are its own, its digests are not.
        if envelope.sha256 != prompt_sha:
            raise ValueError("placement prompt evidence differs from the ledger")
        for segment in segment_prompt(envelope):
            members = tuple(
                item.id
                for item in ledger.requirements
                if item.source.prompt_id == prompt_id
                and item.source.start is not None
                and item.source.end is not None
                and segment.start <= item.source.start
                and item.source.end <= segment.end
            )
            for member in members:
                placed[member] = placed.get(member, 0) + 1
            clauses.append(
                PlacementClause(
                    clause_id=f"{role}:{segment.index}",
                    prompt_role=role,
                    locator=segment.locator,
                    start=segment.start,
                    end=segment.end,
                    text=segment.text,
                    text_sha256=hashlib.sha256(segment.text.encode("utf-8")).hexdigest(),
                    requirement_ids=members,
                    supported_script=recognition_supported(segment.text),
                    declared_kind=(
                        None if segment.declared_kind is None else segment.declared_kind.value
                    ),
                    recognition_text=_recognition_text(segment.text),
                )
            )
    if not clauses or len(clauses) > MAX_CHECKLIST_CLAUSES:
        raise ValueError("placement clause checklist is empty or exceeds its bound")
    if any(placed.get(item.id) != 1 for item in ledger.requirements):
        raise ValueError("a requirement span is not inside exactly one prompt clause")
    return tuple(clauses)


def placement_prompt_problems(proposal: PlacementProposal) -> tuple[str, ...]:
    """Certification problems of every prompt the checklist covers, with its role."""

    from image_correction.reviewed_ledger import request_prompt_envelopes

    original, enhanced = request_prompt_envelopes(proposal.parent_request)
    problems = [f"original:{code}" for code in prompt_recognition_problems(original)]
    if enhanced is not None:
        problems.extend(f"enhanced:{code}" for code in prompt_recognition_problems(enhanced))
    return tuple(problems)


def _reply_counts(proposal: PlacementProposal) -> tuple[int, int, int]:
    """``(required_total, visible_count, additions)`` of the frozen, revalidated reply."""

    reply = proposal.evidence.reply_payload
    total, visible, new_boxes, existing = (
        reply.get("required_total"),
        reply.get("visible_count"),
        reply.get("new_boxes"),
        reply.get("existing_boxes"),
    )
    if (
        type(total) is not int
        or type(visible) is not int
        or not isinstance(new_boxes, list)
        or not isinstance(existing, list)
        or len(existing) != visible
    ):
        raise ValueError("placement reply counts are invalid")
    return total, visible, len(new_boxes)


def validate_source_attestation(
    proposal: PlacementProposal, attestation: PlacementSourceAttestation
) -> None:
    """Fail-closed allowlist: only a complete, consistent human attestation passes.

    Every clause is present once, in checklist order, with its exact text digest and a
    ``compatible`` verdict; every enumerated SOURCE instance is a real instance; no
    unlisted instance exists; the attested total equals the bound total; and the
    additions equal their difference (at least one). The frozen veto table and every C2
    check run again. Anything else, including a disabled guard or an unsupported
    language or script, refuses: an unresolved attestation stays non-executable.
    """

    if not isinstance(attestation, PlacementSourceAttestation):
        raise TypeError("placement attestation is invalid")
    if proposal.schema_version != PLACEMENT_PROPOSAL_V2:
        raise ValueError("a legacy placement proposal cannot be attested")
    if (
        attestation.proposal_id != proposal.proposal_id
        or attestation.proposal_sha256 != proposal_sha256(proposal)
    ):
        raise ValueError("placement attestation binds another proposal")
    guard = proposal.semantic_guard
    if guard is None:
        raise ValueError("attested placement is not configured")
    if attestation.prompt_language not in guard.supported_languages:
        raise ValueError("placement attestation language is unsupported")
    if attestation.count_policy != COUNT_POLICY_ID:
        raise ValueError("placement count policy is unsupported")
    checklist = placement_clause_checklist(proposal)
    if not all(clause.supported_script for clause in checklist):
        raise ValueError("placement prompt script is unsupported")
    if placement_prompt_problems(proposal):
        raise ValueError("placement prompt context cannot be certified for review")
    if tuple((item.clause_id, item.text_sha256) for item in attestation.clause_verdicts) != tuple(
        (clause.clause_id, clause.text_sha256) for clause in checklist
    ):
        raise ValueError("placement clause attestation is incomplete or reordered")
    if any(item.verdict != "compatible" for item in attestation.clause_verdicts):
        raise ValueError("a placement clause conflicts or is unresolved")
    total, visible, additions = _reply_counts(proposal)
    if tuple(item.existing_index for item in attestation.source_instances) != tuple(range(visible)):
        raise ValueError("placement SOURCE instance attestation is incomplete")
    if any(item.verdict != "real_instance" for item in attestation.source_instances):
        raise ValueError("a placement SOURCE instance is not a real instance or unresolved")
    if attestation.unlisted_source_instances != 0:
        raise ValueError("placement SOURCE count differs from the proposal")
    if attestation.required_total is None or attestation.required_total != total:
        raise ValueError("placement required total is unresolved or differs")
    if additions < 1 or attestation.required_total - visible != additions:
        raise ValueError("placement additions do not equal the attested difference")
    revalidate_proposal(proposal)


def attested_decision_id(proposal_digest: str, record_sha256: str) -> str:
    """The decision identity that binds one exact stored attestation artifact."""

    return (
        "decision-"
        + hashlib.sha256(
            _ATTESTED_DECISION_DOMAIN
            + proposal_digest.encode("ascii")
            + b"\0"
            + record_sha256.encode("ascii")
        ).hexdigest()[:32]
    )


def resolve_attested_decision(
    store: PlacementEvidenceReader,
    proposal: PlacementProposal,
    decision: PlacementDecisionRecord,
) -> PlacementAttestationRecord:
    """Find and revalidate the one attestation an accept decision binds.

    The decision identity is derived from the stored artifact digest, so an orphaned
    or later-added attestation cannot substitute for it.
    """

    from image_correction.correction_jobs import CorrectionArtifactKind

    if decision.decision != "accept" or decision.proposal_id != proposal.proposal_id:
        raise ValueError("placement decision is not an acceptance of this proposal")
    if proposal.schema_version != PLACEMENT_PROPOSAL_V2:
        raise ValueError("a legacy placement proposal cannot be executed")
    records = [
        item
        for item in store.artifacts_for_job(proposal.parent_job_id)
        if item.kind is CorrectionArtifactKind.PLACEMENT_ATTESTATION
    ]
    if len(records) > MAX_STORED_ATTESTATIONS:
        raise ValueError("placement attestations exceed their bound")
    matching = [
        item
        for item in records
        if attested_decision_id(decision.proposal_sha256, item.sha256) == decision.decision_id
    ]
    if len(matching) != 1 or matching[0].size_bytes > ATTESTATION_MAX_BYTES:
        raise ValueError("placement acceptance has no unique bound attestation")
    payload = store.read_artifact(matching[0].artifact_id)
    if hashlib.sha256(payload).hexdigest() != matching[0].sha256:
        raise ValueError("placement attestation bytes changed")
    record = decode_attestation_record(
        CorrectionArtifactKind.PLACEMENT_ATTESTATION.value, matching[0].media_type, payload
    )
    if not isinstance(record, PlacementAttestationRecord) or (
        record.reviewer_id != decision.reviewer_id
        or record.attested_at != decision.decided_at
        or record.attestation.proposal_sha256 != decision.proposal_sha256
    ):
        raise ValueError("placement attestation differs from the decision")
    validate_source_attestation(proposal, record.attestation)
    return record


def published_placement_proposal(
    store: CorrectionJobStore, child_job_id: str
) -> tuple[PlacementProposal, str]:
    """The immutable proposal and digest a placement child was forked from."""

    publication = store.placement_for_child(child_job_id)
    if publication is None:
        raise ValueError("job is not a placement child")
    payload = store.read_artifact(publication.proposal_artifact_id)
    proposal = decode_proposal(payload, max_bytes=PROPOSAL_MAX_BYTES)
    digest = proposal_sha256(proposal)
    if (
        payload != encode_proposal(proposal)
        or digest != publication.proposal_sha256
        or proposal.child_request.request_id != child_job_id
    ):
        raise ValueError("placement child proposal changed")
    decision = store.placement_decision(publication.proposal_id)
    claim = store.placement_claim(publication.proposal_id)
    if (
        decision is None
        or claim is None
        or decision.decision != "accept"
        or claim.child_job_id != child_job_id
        or claim.decision_id != decision.decision_id
    ):
        raise ValueError("placement child has no matching acceptance")
    # R3 S3: the final count and the final ACCEPT rest on the SOURCE attestation the
    # accept decision binds, so both re-resolve it and the child lineage read-only on
    # every use instead of trusting the earlier fork.
    validate_placement_child_lineage(store, proposal)
    resolve_attested_decision(store, proposal, decision)
    return proposal, digest


def stored_plan_has_uncounted_removal(plan: Any) -> bool:
    """Whether a stored plan removes a counted subset its own COUNT item does not verify.

    Decision 295 F2: a T2 removal ("remove one of the cups") names how many go, never the
    total that must remain, so it needs the final count unless F4 attests its typed M - k
    reading (decision 302c); a T1 removal names a COUNT requirement F1 verifies. Raises on
    structural doubt.
    """

    counted = {item["id"] for item in plan["regions"] if item.get("selection") == "count"}
    if not counted:
        return False
    requirements = {item["id"]: item["kind"] for item in plan["requirements"]}
    return any(
        counted.intersection(edit["region_ids"])
        and not any(requirements[item] == "count" for item in edit["requirement_ids"])
        for edit in plan["edits"]
    )


def authorization_requires_final_count(payload: bytes) -> bool:
    """Whether a candidate of stored authorization bytes needs the final count.

    R3 invariant I1 (decision 148): the same shared predicate the support and registry
    gates use. Any plan that introduces content (a declared ADD, or an edit touching an
    entity SOURCE does not show) or that the gates would forbid needs the human final
    count before ACCEPT. Decision 295 F2: so does a T2 counted removal
    (``stored_plan_has_uncounted_removal``); only F4's typed M - k reading (decision 302c)
    attests it automatically. Read-only
    and fail-closed: unreadable bytes, duplicate keys, an empty edit list or any
    structural doubt answer ``True``.
    """

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate authorization key")
            result[key] = value
        return result

    try:
        raw = loads_bounded(payload, object_pairs_hook=unique, max_depth=MAX_STORED_JSON_DEPTH)
        plan = raw["support_request"]["reviewed_plan"]["plan"]
        facts = payload_edit_facts(plan)
        if not facts or stored_plan_has_uncounted_removal(plan):
            return True
        return plan_content(facts) != "ordinary"
    except (KeyError, TypeError, ValueError, RecursionError, AttributeError):
        return True


def displayed_candidate_artifact(
    store: CorrectionJobStore, candidate: CandidateAttemptRecord
) -> tuple[str, str]:
    """The artifact a reviewer sees: the composite final if one exists, else the raw one."""

    from image_correction.correction_jobs import CorrectionArtifactKind

    report = store.read_artifact(candidate.result_artifact_id)
    if hashlib.sha256(report).hexdigest() != candidate.result_sha256:
        raise ValueError("candidate report changed")
    summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
    if not isinstance(summary, dict) or summary.get("job_id") != candidate.job_id:
        raise ValueError("candidate report identity differs")
    composite = summary.get("composite")
    if composite is not None:
        if not isinstance(composite, dict) or not isinstance(composite.get("artifact_id"), str):
            raise ValueError("candidate composite reference is invalid")
        artifact_id, kind = composite["artifact_id"], CorrectionArtifactKind.COMPOSITE_CANDIDATE
    else:
        if candidate.raw_candidate_artifact_id is None:
            raise ValueError("candidate has no displayable image")
        artifact_id, kind = (
            candidate.raw_candidate_artifact_id,
            CorrectionArtifactKind.RAW_CANDIDATE,
        )
    matching = [
        item
        for item in store.artifacts_for_job(candidate.job_id)
        if item.artifact_id == artifact_id and item.kind is kind
    ]
    if len(matching) != 1:
        raise ValueError("candidate displayed image is missing")
    data = store.read_artifact(artifact_id)
    if hashlib.sha256(data).hexdigest() != matching[0].sha256:
        raise ValueError("candidate displayed image changed")
    return artifact_id, matching[0].sha256


def validate_final_count_attestation(
    store: CorrectionJobStore,
    candidate: CandidateAttemptRecord,
    attestation: PlacementFinalCountAttestation,
) -> None:
    """Allowlist for count truth of one displayed placement candidate (decision 148)."""

    if not isinstance(attestation, PlacementFinalCountAttestation):
        raise TypeError("placement final count is invalid")
    proposal, digest = published_placement_proposal(store, candidate.job_id)
    total, _, _ = _reply_counts(proposal)
    displayed_id, displayed_sha = displayed_candidate_artifact(store, candidate)
    if (
        attestation.child_job_id != candidate.job_id
        or attestation.proposal_id != proposal.proposal_id
        or attestation.proposal_sha256 != digest
        or attestation.candidate_ordinal != candidate.ordinal
        or attestation.candidate_result_sha256 != candidate.result_sha256
        or attestation.displayed_artifact_id != displayed_id
        or attestation.displayed_sha256 != displayed_sha
        or attestation.count_policy != COUNT_POLICY_ID
    ):
        raise ValueError("placement final count binds another candidate or image")
    if attestation.unresolved or len(attestation.final_instances) != total:
        raise ValueError("placement final count is unresolved or differs from the total")


def require_placement_final_count(
    store: CorrectionJobStore, candidate: CandidateAttemptRecord
) -> PlacementFinalAttestationRecord:
    """The one stored final count that certifies this exact displayed candidate."""

    from image_correction.correction_jobs import CorrectionArtifactKind

    records = [
        item
        for item in store.artifacts_for_job(candidate.job_id)
        if item.kind is CorrectionArtifactKind.PLACEMENT_FINAL_ATTESTATION
    ]
    if len(records) > MAX_STORED_ATTESTATIONS:
        raise ValueError("placement final counts exceed their bound")
    bound: list[PlacementFinalAttestationRecord] = []
    for item in records:
        if item.size_bytes > ATTESTATION_MAX_BYTES:
            raise ValueError("placement final count exceeds its bound")
        record = decode_attestation_record(
            item.kind.value, item.media_type, store.read_artifact(item.artifact_id)
        )
        if not isinstance(record, PlacementFinalAttestationRecord):
            raise ValueError("placement final count record is invalid")
        if (
            record.attestation.candidate_ordinal == candidate.ordinal
            and record.attestation.candidate_result_sha256 == candidate.result_sha256
        ):
            bound.append(record)
    if len(bound) != 1:
        raise ValueError("placement candidate needs exactly one final count attestation")
    validate_final_count_attestation(store, candidate, bound[0].attestation)
    return bound[0]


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
    for position, box in enumerate(reply["existing_boxes"]):
        left, top, right, bottom = (
            box[0] * scale_x,
            box[1] * scale_y,
            box[2] * scale_x,
            box[3] * scale_y,
        )
        rectangles.append(
            f'<rect x="{left}" y="{top}" width="{right - left}" '
            f'height="{bottom - top}" fill="none" stroke="green" stroke-width="2"/>'
            f'<text x="{left}" y="{top}" fill="green">{position}</text>'
        )
    negatives = [
        item.text for item in proposal.ledger.requirements if item.kind is RequirementKind.NEGATIVE
    ]
    negative_html = "".join(f"<li>{escaped(text)}</li>" for text in negatives) or "<li>None</li>"
    identity = proposal_sha256(proposal)
    attestation_html = _attestation_review_html(proposal, reply, identity)
    source_uri = (
        "data:"
        + proposal.source_media_type
        + ";base64,"
        + base64.b64encode(source_bytes).decode("ascii")
    )
    content = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Exact placement review</title>'
        "<h1>Exact placement proposal</h1><p>Accept or reject this exact proposal. "
        "Changes require a new planning request. Acceptance requires a complete human "
        "attestation of every prompt clause and every SOURCE instance.</p>"
        f"<p>Target: {escaped(str(reply['object']))}; total {reply['required_total']}; "
        f"visible {reply['visible_count']}; additions {len(reply['new_boxes'])}</p>"
        f"<p>Host: {escaped(str(reply.get('anchor', 'none')))}</p>"
        f"<h2>Negative requirements</h2><ul>{negative_html}</ul>"
        "<p>Lexical checks and the configured veto table do not decide every semantic "
        "conflict, such as 'no mammals' versus 'kitten'. Judge every clause below "
        "against the proposed target.</p>"
        "<p>Red: proposed footprints. Green: numbered SOURCE instances the planner "
        "counted. Blue: observed kept boxes; a verified host remains a location "
        "constraint, never extra edit support.</p>"
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size.width} {size.height}" '
        'width="100%" role="img" '
        'aria-label="Source image with proposed, counted and kept footprints">'
        f'<image href="{source_uri}" width="{size.width}" height="{size.height}"/>'
        + "".join(rectangles)
        + "</svg>"
        + attestation_html
        + f"<p>Source SHA-256: {proposal.child_request.source_sha256}</p>"
        f"<p>Plan SHA-256: {proposal.plan_sha256}</p><p>Proposal SHA-256: {identity}</p>"
        f"<p>Route: {escaped(proposal.service_id)} / {escaped(proposal.capability_id)}</p>"
        f"<p>Deadline: {escaped(proposal.deadline_at.isoformat())}</p>"
        "<h2>Frozen plan</h2><pre>"
        + escaped(canonical_data(proposal.plan_payload).decode())
        + "</pre></html>"
    )
    return content.encode("utf-8")


def placement_attestation_template(proposal: PlacementProposal) -> dict[str, Any]:
    """A fail-closed starting attestation: every verdict is unresolved until edited.

    Submitting it unchanged is refused, so a careless copy cannot authorize anything.
    """

    _, visible, _ = _reply_counts(proposal)
    return {
        "schema_version": SOURCE_ATTESTATION_SCHEMA,
        "proposal_id": proposal.proposal_id,
        "proposal_sha256": proposal_sha256(proposal),
        "prompt_language": "unresolved",
        "count_policy": COUNT_POLICY_ID,
        "required_total": None,
        "clause_verdicts": [
            {
                "clause_id": clause.clause_id,
                "text_sha256": clause.text_sha256,
                "verdict": "unresolved",
            }
            for clause in placement_clause_checklist(proposal)
        ],
        "source_instances": [
            {"existing_index": index, "verdict": "unresolved"} for index in range(visible)
        ],
        "unlisted_source_instances": None,
    }


def _attestation_review_html(
    proposal: PlacementProposal, reply: Mapping[str, Any], identity: str
) -> str:
    escaped = html.escape
    guard = proposal.semantic_guard
    if proposal.schema_version != PLACEMENT_PROPOSAL_V2 or guard is None:
        return (
            "<h2>Attestation</h2><p>Attested acceptance is unavailable for this proposal "
            "(legacy proposal or no configured semantic guard). Reject it or plan again.</p>"
        )
    try:
        checklist = placement_clause_checklist(proposal)
        template = placement_attestation_template(proposal)
        problems = placement_prompt_problems(proposal)
    except ValueError:
        return (
            "<h2>Attestation</h2><p>The clause checklist cannot be completed for this "
            "prompt, so acceptance is refused. Reject it or plan again.</p>"
        )
    rows = "".join(_clause_row(clause) for clause in checklist)
    problem_html = (
        "<p>Every part of the prompt is shown below as a clause or as its structural location.</p>"
        if not problems
        else "<p>Acceptance refused: part of the prompt cannot be shown for review ("
        + escaped(", ".join(problems))
        + "). Reject it or plan again.</p>"
    )
    related = sorted(proposal_semantic_vetoes(proposal).related_terms(str(reply["object"])))
    return (
        "<h2>Attestation checklist</h2>"
        + problem_html
        + _COUNT_SCOPE_HTML
        + f"<p>Supported languages: {escaped(', '.join(guard.supported_languages))}. "
        f"Veto table: {len(guard.veto_synonyms)} synonym groups, "
        f"{len(guard.veto_hypernyms)} hypernym relations. Counting "
        f"policy {COUNT_POLICY_ID}: count only real, physically present, distinct "
        "instances; depictions, reflections and toys are excluded unless the prompt names "
        "them; an occluded instance counts only if it is distinct, otherwise mark it "
        "unresolved.</p>"
        "<p>Mark each clause compatible only when it cannot conflict with adding the "
        "target (negation, pronoun, generic noun, count or identity); otherwise mark it "
        "conflict or unresolved, which refuses acceptance.</p>"
        "<table><tr><th>Clause</th><th>Location</th><th>Declared kind</th><th>Text</th>"
        "<th>Decoded text</th><th>Requirements</th>"
        f"<th>Supported script</th></tr>{rows}</table>"
        f"<p>Configured veto terms related to the target: "
        f"{escaped(', '.join(related) or 'none')}</p>"
        f"<p>Confirm the required total ({reply['required_total']}), that each numbered "
        "green instance is a real instance, and that no real instance is unlisted. "
        f"Proposal SHA-256 to bind: {identity}</p>"
        "<h3>Attestation template (every verdict starts unresolved)</h3><pre>"
        + escaped(json.dumps(template, indent=2, sort_keys=True))
        + "</pre>"
    )


# R3 S7 (PM decision pending user review): a count covers what its clause names, inside
# the clause's region or relation, never the whole image unless the clause says so.
_COUNT_SCOPE_HTML = (
    "<p>Count scope: a count covers only what its clause names, inside the region or "
    "relation the clause states (for example, 'two cats on the sofa' counts cats on the "
    "sofa). It covers the whole image only when the clause says so. When the scope is "
    "unclear, mark the count unresolved.</p>"
)


def _clause_row(clause: PlacementClause) -> str:
    escaped = html.escape
    decoded = "same as text" if clause.recognition_text == clause.text else clause.recognition_text
    return (
        f"<tr><td>{escaped(clause.clause_id)}</td><td>{escaped(clause.locator)}</td>"
        f"<td>{escaped(clause.declared_kind or 'none')}</td><td>{escaped(clause.text)}</td>"
        f"<td>{escaped(decoded)}</td>"
        f"<td>{escaped(', '.join(clause.requirement_ids) or 'none')}</td>"
        f"<td>{'yes' if clause.supported_script else 'no: acceptance refused'}</td></tr>"
    )


def _displayed_image(
    store: CorrectionJobStore, candidate: CandidateAttemptRecord
) -> tuple[str, str, str, bytes]:
    """``(artifact_id, sha256, media_type, bytes)`` of the image the reviewer counts."""

    artifact_id, digest = displayed_candidate_artifact(store, candidate)
    records = [
        item
        for item in store.artifacts_for_job(candidate.job_id)
        if item.artifact_id == artifact_id
    ]
    data = store.read_artifact(artifact_id)
    if len(records) != 1 or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("candidate displayed image changed")
    return artifact_id, digest, records[0].media_type, data


def placement_final_count_template(
    store: CorrectionJobStore, candidate: CandidateAttemptRecord
) -> dict[str, Any]:
    """A fail-closed final count with every binding filled and the count unresolved."""

    proposal, digest = published_placement_proposal(store, candidate.job_id)
    artifact_id, displayed_sha, _, _ = _displayed_image(store, candidate)
    return {
        "schema_version": FINAL_COUNT_SCHEMA,
        "child_job_id": candidate.job_id,
        "proposal_id": proposal.proposal_id,
        "proposal_sha256": digest,
        "candidate_ordinal": candidate.ordinal,
        "candidate_result_sha256": candidate.result_sha256,
        "displayed_artifact_id": artifact_id,
        "displayed_sha256": displayed_sha,
        "count_policy": COUNT_POLICY_ID,
        "final_instances": [],
        "unresolved": True,
    }


def placement_final_count_review_html(
    store: CorrectionJobStore, candidate: CandidateAttemptRecord
) -> bytes:
    """Offline final-count display for one placement candidate (R3 S6 and S7).

    It shows the exact displayed image, every identity the final count must bind, the
    clauses that name the counted target beside the count fields, the count scope rule
    and a fail-closed template. It grants nothing and never edits pixels; all visible
    text is escaped, and there are no scripts or external resources.
    """

    escaped = html.escape
    proposal, _ = published_placement_proposal(store, candidate.job_id)
    total, _, _ = _reply_counts(proposal)
    reply = cast(dict[str, Any], proposal.evidence.reply_payload)
    _, _, media_type, data = _displayed_image(store, candidate)
    template = placement_final_count_template(store, candidate)
    checklist = placement_clause_checklist(proposal)
    edits = proposal.plan_payload.get("edits")
    targets: set[str] = set()
    if isinstance(edits, list):
        for edit in edits:
            requirement_ids = edit.get("requirement_ids") if isinstance(edit, dict) else None
            if isinstance(requirement_ids, list):
                targets.update(str(item) for item in requirement_ids)
    named = [clause for clause in checklist if targets & set(clause.requirement_ids)]
    if named:
        clause_note = "Clauses that name the counted target:"
    else:
        named = list(checklist)
        clause_note = (
            "The counted target could not be isolated to one clause; every clause is "
            "shown, so judge the count scope from all of them:"
        )
    rows = "".join(_clause_row(clause) for clause in named)
    identity_rows = "".join(
        f"<tr><td>{escaped(key)}</td><td>{escaped(str(template[key]))}</td></tr>"
        for key in (
            "child_job_id",
            "proposal_id",
            "proposal_sha256",
            "candidate_ordinal",
            "candidate_result_sha256",
            "displayed_artifact_id",
            "displayed_sha256",
            "count_policy",
        )
    )
    image_uri = f"data:{media_type};base64," + base64.b64encode(data).decode("ascii")
    content = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        "<title>Placement final count</title><h1>Placement final count</h1>"
        "<p>Count the real, physically present, distinct instances of the target in "
        "this exact displayed image. Accepting the candidate requires this count; it "
        "grants no other permission.</p>"
        f"<p>Target: {escaped(str(reply['object']))}; required total {total}. The final "
        f"count passes only when it lists exactly {total} distinct instances and is "
        "not unresolved.</p>" + _COUNT_SCOPE_HTML + f"<p>{escaped(clause_note)}</p>"
        "<table><tr><th>Clause</th><th>Location</th><th>Declared kind</th><th>Text</th>"
        "<th>Decoded text</th><th>Requirements</th><th>Supported script</th></tr>"
        + rows
        + "</table>"
        "<h2>Count fields</h2><p><code>final_instances</code>: one entry per counted "
        'instance, each <code>{"box": [x0, y0, x1, y1]}</code> in integer coordinates '
        f"from 0 to {PLACEMENT_COORDINATE_SCALE} of the displayed image width (x) and "
        "height (y), origin at the top-left corner, with x0 &lt; x1 and y0 &lt; y1; boxes "
        "must be distinct. <code>unresolved</code>: true unless every instance is "
        "certain.</p>"
        f'<img src="{image_uri}" alt="Displayed placement candidate" style="max-width:100%">'
        "<h2>Identities to bind</h2><table>" + identity_rows + "</table>"
        "<h2>Final count template (unresolved until edited)</h2><pre>"
        + escaped(json.dumps(template, indent=2, sort_keys=True))
        + "</pre></html>"
    )
    return content.encode("utf-8")
