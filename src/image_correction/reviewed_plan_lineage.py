"""Typed lineage for a reviewed plan forked from a parent durable planning job.

A reviewed fork lets one reviewed semantic plan reach another editor route, another
configuration or a reference variant through a *new* durable child job. The lineage
names the exact parent evidence (its Qwen receipt or its recorded failure), the child
request and route, the reviewer, and the actual author of the plan content. It never
copies a parent Qwen receipt onto a changed plan and never grants authority by itself:
the operator re-verifies every binding against durable artifacts before registration.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from image_correction.audit_plan import AuditPlan
from image_correction.audit_receipt import (
    AuditExecutionReceiptV2,
    audit_receipt_view,
    receipt_planner_source,
)
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.editor_contracts import MAX_BINDINGS
from image_correction.evaluation_replay import HISTORICAL_LUNA_MODEL_ID, PlannerEvidenceSource
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.requirement_ledger import PlannerAttemptEvidence
from image_correction.reviewed_ledger import ReviewedAuthority, ReviewedLedgerProposal

LINEAGE_SCHEMA_VERSION: Literal["reviewed-plan-lineage-v1"] = "reviewed-plan-lineage-v1"
# Media type of the child job's PLANNING_EVIDENCE artifact; a child's planning evidence
# is its lineage, because no planner or auditor ran for the child.
LINEAGE_MEDIA_TYPE = "application/vnd.image-correction.reviewed-plan-lineage+json;version=1"
PLACEMENT_LINEAGE_MEDIA_TYPE = (
    "application/vnd.image-correction.reviewed-plan-lineage+json;version=2"
)
LEDGER_LINEAGE_MEDIA_TYPE = "application/vnd.image-correction.reviewed-plan-lineage+json;version=3"
# Protocol-bound domain separators for the two lineage digests.
_SEMANTIC_PREFIX = b"reviewed-plan-semantic-v1\0"
MAX_LINEAGE_BYTES = 1_048_576
MAX_LINEAGE_ITEMS = 64


class ReviewedPlanSource(StrEnum):
    """Who authored the plan content the child executes."""

    # The unchanged Qwen plan of a receipt-bound parent (route or configuration fork).
    QWEN_LIVE_PARENT = "qwen_live_parent"
    # A reviewer changed the parent plan (for example added rights-reviewed references).
    REVIEWER_CORRECTED = "reviewer_corrected"
    # Qwen failed its bounded attempts; a stronger agent simulated the plan for review.
    STRONGER_MODEL_SIMULATION = "stronger_model_simulation"
    ACCEPTED_PLACEMENT_PROPOSAL = "accepted_placement_proposal"

    @property
    def evidence_source(self) -> PlannerEvidenceSource:
        return {
            ReviewedPlanSource.QWEN_LIVE_PARENT: PlannerEvidenceSource.QWEN_LIVE,
            ReviewedPlanSource.REVIEWER_CORRECTED: PlannerEvidenceSource.REVIEWER_CORRECTED,
            ReviewedPlanSource.STRONGER_MODEL_SIMULATION: PlannerEvidenceSource.AGENT_SIMULATION,
            ReviewedPlanSource.ACCEPTED_PLACEMENT_PROPOSAL: PlannerEvidenceSource.QWEN_LIVE,
        }[self]


class _LineageModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)


class LineageParent(_LineageModel):
    """Exact durable evidence of the parent planning job, never edited by the fork."""

    job_id: RegistryId
    actor_id: RegistryId
    request_sha256: Sha256Digest
    state: Literal["awaiting_plan_review", "needs_review"]
    evidence_kind: Literal["plan_review_bundle", "planning_evidence", "placement_proposal"]
    evidence_sha256: Sha256Digest
    output_dir: str = Field(min_length=1, max_length=4_096)
    ledger_id: RegistryId | None
    ledger_sha256: Sha256Digest | None
    plan_sha256: Sha256Digest | None
    semantic_content_sha256: Sha256Digest | None
    # The configured Qwen model that planned the parent: the receipt's model for a
    # reviewed parent, the operator-verified planner model for a failed one.
    qwen_model_id: RegistryId
    # Decision 555: a reviewed parent's live audit receipt, the v1 Qwen one or the Claude/Gemini
    # v2 one (the field keeps its name so stored lineage bytes stay readable).
    qwen_receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None
    failure_codes: Annotated[tuple[RegistryId, ...], Field(max_length=32)]

    @model_validator(mode="after")
    def validate_parent_shape(self) -> Self:
        if (self.ledger_id is None) != (self.ledger_sha256 is None):
            raise ValueError("parent ledger identity must be paired or explicitly absent")
        awaiting = self.state == "awaiting_plan_review"
        placement = self.evidence_kind == "placement_proposal"
        if awaiting != (self.evidence_kind == "plan_review_bundle"):
            raise ValueError("parent evidence kind does not match its state")
        if awaiting == bool(self.failure_codes):
            raise ValueError("only a parent that needs review records failure codes")
        if (awaiting or placement) != (self.qwen_receipt is not None):
            raise ValueError("only a reviewed parent carries its live Qwen receipt")
        if self.qwen_receipt is not None and self.qwen_receipt.model_id != self.qwen_model_id:
            raise ValueError("parent Qwen model differs from its receipt")
        if awaiting and (self.plan_sha256 is None or self.semantic_content_sha256 is None):
            raise ValueError("a reviewed parent bundle always has an audit plan")
        # A parent that needs review stores only its plan digest, never the plan itself,
        # so its semantic digest is unknown; a semantic digest always needs its plan.
        if self.semantic_content_sha256 is not None and self.plan_sha256 is None:
            raise ValueError("a parent semantic digest requires its plan digest")
        if not awaiting and self.semantic_content_sha256 is not None:
            raise ValueError("a parent that needs review has no stored plan content")
        if len(set(self.failure_codes)) != len(self.failure_codes):
            raise ValueError("parent failure codes must be unique")
        receipt = self.qwen_receipt
        if receipt is not None and (
            receipt.request_id != self.job_id or receipt.plan_sha256 != self.plan_sha256
        ):
            raise ValueError("parent Qwen receipt belongs to another job or plan")
        return self


class ReviewedLedgerLineage(_LineageModel):
    """Recomputable replay proposal bound to both parent proof and child ledger."""

    source: Literal["stronger_model_simulation", "reviewer_corrected"]
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    reviewer_id: RegistryId
    parent_expected_etag: Sha256Digest
    parent_attempts: Annotated[
        tuple[PlannerAttemptEvidence, ...], Field(min_length=1, max_length=2)
    ]
    proposal: ReviewedLedgerProposal
    child_ledger_id: RegistryId
    child_ledger_sha256: Sha256Digest
    # T-LANG-MODEL-FIRST (decision 588): ``fields_v1`` marks a child whose non-removal authority
    # was computed from the model's checked language fields and a recorded second reader; absent
    # is a legacy bundle, which keeps removal-only authority and is refused non-removal edits.
    # ``second_reader_affirmed`` is the fork's own judge verdict, replayed on every recompute.
    authority_basis: Literal["fields_v1"] | None = None
    second_reader_affirmed: bool = False

    @model_validator(mode="after")
    def reader_needs_basis(self) -> Self:
        if self.second_reader_affirmed and self.authority_basis is None:
            raise ValueError("a recorded second reader needs authority_basis fields_v1")
        return self


def reviewed_authority_from_lineage(
    review: ReviewedLedgerLineage | None,
) -> ReviewedAuthority | None:
    """The authority a stored reviewed child recorded; None for a legacy or absent review."""

    if review is None or review.authority_basis is None:
        return None
    return ReviewedAuthority(
        produced_by=(review.planner_provider_id, review.planner_model_id),
        human_reviewed=review.source == "reviewer_corrected",
        second_reader_affirmed=review.second_reader_affirmed,
    )


class LineageReference(_LineageModel):
    """One rights-reviewed reference admitted to the child's editor projection."""

    reference_asset_id: RegistryId
    reference_version_id: RegistryId
    reference_sha256: Sha256Digest
    # Subsets of the edit request's binding and requirement lists, so they share the request's
    # bound (``editor_contracts.MAX_BINDINGS``); a narrower cap refused admitted requests.
    binding_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]
    requirement_ids: Annotated[tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_BINDINGS)]

    @model_validator(mode="after")
    def require_sorted_unique(self) -> Self:
        for values in (self.binding_ids, self.requirement_ids):
            if tuple(sorted(set(values))) != values:
                raise ValueError("lineage reference identifiers must be sorted and unique")
        return self


class LineageChild(_LineageModel):
    """The new route- or variant-specific job that receives the reviewed plan."""

    job_id: RegistryId
    actor_id: RegistryId
    request_sha256: Sha256Digest
    policy_sha256: Sha256Digest
    config_sha256: Sha256Digest
    service_id: RegistryId
    capability_id: RegistryId
    reference_bundle_sha256: Sha256Digest | None
    expires_at: AwareDatetime | None


class ReviewedPlanLineage(_LineageModel):
    """Immutable reviewed-fork record stored as the child's planning evidence."""

    schema_version: Literal[
        "reviewed-plan-lineage-v1", "reviewed-plan-lineage-v2", "reviewed-plan-lineage-v3"
    ]
    lineage_id: RegistryId
    parent: LineageParent
    child: LineageChild
    plan_source: ReviewedPlanSource
    planner_provider_id: RegistryId
    planner_model_id: RegistryId
    reviewer_id: RegistryId
    reviewed_at: AwareDatetime
    plan_sha256: Sha256Digest
    semantic_content_sha256: Sha256Digest
    references: Annotated[tuple[LineageReference, ...], Field(max_length=MAX_LINEAGE_ITEMS)]
    placement_proposal_id: RegistryId | None = None
    placement_proposal_sha256: Sha256Digest | None = None
    placement_decision_id: RegistryId | None = None
    placement_parent_etag: Sha256Digest | None = None
    placement_deadline_at: AwareDatetime | None = None
    ledger_review: ReviewedLedgerLineage | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @property
    def evidence_source(self) -> PlannerEvidenceSource:
        """The provenance source of the plan; a placement proposal follows its audit receipt.

        Decision 555: an accepted placement proposal was planned by the configured audit model,
        so its source is the one its parent's receipt proves (Qwen, Claude, Gemini or OpenAI).
        This is a label only: the registry checks the profile's authority for it on every use.
        """

        receipt = self.parent.qwen_receipt
        if (
            self.plan_source is ReviewedPlanSource.ACCEPTED_PLACEMENT_PROPOSAL
            and receipt is not None
        ):
            return receipt_planner_source(audit_receipt_view(receipt).evidence_source)
        return self.plan_source.evidence_source

    @property
    def admitted_ledger_sha256(self) -> str | None:
        return (
            self.parent.ledger_sha256
            if self.ledger_review is None
            else self.ledger_review.child_ledger_sha256
        )

    @property
    def admitted_ledger_id(self) -> str | None:
        return (
            self.parent.ledger_id
            if self.ledger_review is None
            else self.ledger_review.child_ledger_id
        )

    @model_validator(mode="after")
    def validate_lineage_semantics(self) -> Self:
        parent = self.parent
        if (
            self.schema_version != "reviewed-plan-lineage-v3"
            and "ledger_review" in self.model_fields_set
        ):
            raise ValueError("ledger review requires lineage v3")
        if parent.job_id == self.child.job_id or parent.request_sha256 == self.child.request_sha256:
            raise ValueError("a reviewed fork requires a distinct child job and request")
        if parent.actor_id != self.child.actor_id:
            raise ValueError("a reviewed fork cannot change the job actor")
        asset_ids = [item.reference_asset_id for item in self.references]
        if asset_ids != sorted(set(asset_ids)):
            raise ValueError("lineage references must be sorted and unique by asset")
        if (not self.references) != (self.child.reference_bundle_sha256 is None):
            raise ValueError("lineage references require exactly the child reference bundle")
        receipt = parent.qwen_receipt
        replacement = self.ledger_review
        if replacement is not None:
            if (
                self.schema_version != "reviewed-plan-lineage-v3"
                or parent.state != "needs_review"
                or parent.evidence_kind != "planning_evidence"
                or self.plan_source.value != replacement.source
                or replacement.planner_provider_id != self.planner_provider_id
                or replacement.planner_model_id != self.planner_model_id
                or replacement.reviewer_id != self.reviewer_id
                or replacement.planner_model_id == parent.qwen_model_id
                or any(
                    attempt.model_id != parent.qwen_model_id
                    for attempt in replacement.parent_attempts
                )
            ):
                raise ValueError("ledger lineage requires exact replay and parent identities")
        elif self.schema_version == "reviewed-plan-lineage-v3" or parent.ledger_id is None:
            raise ValueError("only ledger replacement may name an absent parent ledger")
        placement = self.plan_source is ReviewedPlanSource.ACCEPTED_PLACEMENT_PROPOSAL
        placement_fields = (
            self.placement_proposal_id,
            self.placement_proposal_sha256,
            self.placement_decision_id,
            self.placement_parent_etag,
            self.placement_deadline_at,
        )
        if placement:
            if (
                self.schema_version != "reviewed-plan-lineage-v2"
                or any(item is None for item in placement_fields)
                or parent.evidence_kind != "placement_proposal"
                or parent.state != "needs_review"
                or receipt is None
                or self.references
                or self.planner_model_id != parent.qwen_model_id
                or self.placement_deadline_at is None
                or self.reviewed_at >= self.placement_deadline_at
            ):
                raise ValueError("placement lineage requires exact versioned proposal evidence")
        elif (
            self.schema_version
            != (
                "reviewed-plan-lineage-v3"
                if replacement is not None
                else "reviewed-plan-lineage-v1"
            )
            or any(item is not None for item in placement_fields)
            or parent.evidence_kind == "placement_proposal"
        ):
            raise ValueError("ordinary lineage cannot carry placement authority")
        if self.plan_source is ReviewedPlanSource.QWEN_LIVE_PARENT:
            if (
                receipt is None
                or type(receipt) is not QwenAuditExecutionReceipt
                or parent.state != "awaiting_plan_review"
                or self.plan_sha256 != parent.plan_sha256
                or self.references
                or self.planner_model_id != receipt.model_id
            ):
                raise ValueError("an unchanged Qwen fork requires the exact receipt-bound plan")
        elif self.plan_source is ReviewedPlanSource.REVIEWER_CORRECTED:
            # Only a reviewed parent stores the plan content a correction starts from.
            if replacement is None and (
                parent.state != "awaiting_plan_review" or self.plan_sha256 == parent.plan_sha256
            ):
                raise ValueError("a corrected fork must change a reviewed parent plan")
        elif not placement:
            if parent.state != "needs_review":
                raise ValueError("simulation is permitted only after the parent Qwen failed")
            if self.planner_model_id == parent.qwen_model_id:
                raise ValueError("a simulation must name a model other than the parent Qwen")
        if (
            self.plan_source is not ReviewedPlanSource.QWEN_LIVE_PARENT
            and self.planner_model_id == HISTORICAL_LUNA_MODEL_ID
        ):
            raise ValueError("historical Luna identity cannot be relabelled as a reviewed fork")
        return self


def semantic_content_sha256(plan: AuditPlan) -> str:
    """Hash the reviewed semantic content without per-variant reference assignments.

    N and W variants of one case share requirements, entities, regions and edits; only
    the edits' reference identifiers differ. Equal digests prove that shared content.
    """

    if not isinstance(plan, AuditPlan):
        raise TypeError("plan must be an AuditPlan")
    return semantic_payload_sha256(plan.model_dump(mode="json"))


def semantic_payload_sha256(payload: Mapping[str, Any]) -> str:
    """Hash plan data with the W2 recipe without creating execution authority.

    This helper grants no structural validation or permission. Its canonical copy
    keeps removing variant reference assignments from mutating frozen proposal data.
    """
    data = loads_bounded(_canonical(dict(payload)), max_depth=MAX_STORED_JSON_DEPTH)
    edits = data.get("edits")
    if not isinstance(edits, list) or any(not isinstance(edit, dict) for edit in edits):
        raise ValueError("semantic plan data requires an edit array")
    for edit in edits:
        edit["reference_ids"] = []
    return hashlib.sha256(_SEMANTIC_PREFIX + _canonical(data)).hexdigest()


def encode_lineage(lineage: ReviewedPlanLineage) -> bytes:
    """Encode canonical bytes and prove the strict codec reads them back unchanged."""

    if not isinstance(lineage, ReviewedPlanLineage):
        raise TypeError("lineage is invalid")
    encoded = _canonical(_lineage_payload(lineage))
    if len(encoded) > MAX_LINEAGE_BYTES or decode_lineage(encoded) != lineage:
        raise ValueError("lineage does not round-trip within its byte bound")
    return encoded


def _lineage_payload(lineage: ReviewedPlanLineage) -> dict[str, Any]:
    payload = lineage.model_dump(mode="json")
    review = lineage.ledger_review
    if review is not None and review.authority_basis is None:
        # A legacy review keeps its stored bytes: the fields it never had stay omitted.
        for name in ("authority_basis", "second_reader_affirmed"):
            payload["ledger_review"].pop(name)
    if lineage.schema_version in {"reviewed-plan-lineage-v1", "reviewed-plan-lineage-v3"}:
        for name in tuple(payload):
            if name.startswith("placement_"):
                payload.pop(name)
    return payload


def decode_lineage(payload: bytes) -> ReviewedPlanLineage:
    """Decode untrusted durable bytes; duplicate keys and non-finite values refuse."""

    if type(payload) is not bytes or not payload or len(payload) > MAX_LINEAGE_BYTES:
        raise ValueError("lineage payload is empty or exceeds its byte bound")
    from .prompts import require_stored_json_depth

    require_stored_json_depth(payload)

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("lineage payload has duplicate keys")
            result[key] = value
        return result

    def reject_constant(_: str) -> None:
        raise ValueError("lineage payload has non-finite data")

    try:
        raw = loads_bounded(
            payload,
            object_pairs_hook=unique,
            parse_constant=reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        canonical = _canonical(raw)
    except RecursionError as error:
        # Excessive nesting is refused as invalid input instead of crashing the caller.
        raise ValueError("lineage payload nesting is too deep") from error
    if (
        isinstance(raw, dict)
        and raw.get("schema_version") != "reviewed-plan-lineage-v3"
        and "ledger_review" in raw
    ):
        raise ValueError("ledger review requires lineage v3")
    return validate_json_bounded(
        ReviewedPlanLineage, canonical, strict=True, max_depth=MAX_STORED_JSON_DEPTH
    )


def lineage_sha256(lineage: ReviewedPlanLineage) -> str:
    return hashlib.sha256(encode_lineage(lineage)).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def require_aware(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone")
    return value


__all__ = [
    "LINEAGE_MEDIA_TYPE",
    "LINEAGE_SCHEMA_VERSION",
    "LineageChild",
    "LineageParent",
    "LineageReference",
    "ReviewedPlanLineage",
    "ReviewedPlanSource",
    "decode_lineage",
    "encode_lineage",
    "lineage_sha256",
    "require_aware",
    "semantic_content_sha256",
    "semantic_payload_sha256",
]
