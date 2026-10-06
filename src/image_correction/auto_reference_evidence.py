"""Evidence records of correction-side automatic reference retrieval (R3-A3).

These are leaf models: they import no correction runtime module, so the gate, the
pipeline and the candidate summary can all carry them. Every record is frozen, forbids
extra fields and holds no bytes or wall-clock times, so its canonical JSON is stable.

Fail-closed invariants (task invariants I2 and I4):

* every requested or excluded ENTITY requirement ends in exactly one recorded outcome;
* every keyword that does not end in ``reference_edit`` or ``no_reference`` names a cap
  reason, and the recorded cap reasons are exactly the union of those reasons;
* a reference that is not sent carries a drop reason.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from image_correction.contracts import RegistryId, Sha256Digest

# Protocol-bound schema identifiers. A change is an evidence contract change.
AUTO_REFERENCE_EVIDENCE_VERSION: Literal["auto-reference-evidence-v1"] = (
    "auto-reference-evidence-v1"
)
AUTO_REFERENCE_OVERLAY_VERSION: Literal["auto-reference-overlay-v1"] = "auto-reference-overlay-v1"
AUTO_REFERENCE_RECORD_VERSION: Literal["auto-reference-record-v1"] = "auto-reference-record-v1"
# Protocol-bound bound: the knowledge contract's per-request keyword cap.
MAX_AUTO_KEYWORDS = 256
# Protocol-bound bound on recorded allocations: 256 keywords x 16 references each.
MAX_AUTO_ALLOCATIONS = 4_096
_KEYWORD_ID = re.compile(r"^K[1-9][0-9]{0,3}$")

KeywordResolution = Literal["matched", "no_match_above_threshold", "retrieval_unavailable"]
AuditVerdict = Literal["matches", "mismatch", "absent", "unsupported", "not_audited"]
KeywordDecision = Literal["reference_edit", "no_reference", "text_only"]
DecisionReason = Literal[
    # no_reference: nothing to repair with a reference, or nothing above threshold.
    "audit_matches",
    "no_match_above_threshold",
    # reference_edit: a reviewed edit names this ENTITY with an add/replace/attribute op.
    "covered_edit",
    # text_only: each of these caps the job at NEEDS_REVIEW.
    "edit_unplanned",
    "audit_unsupported",
    "retrieval_unavailable",
    "query_unsupported",
    "keyword_limit_exceeded",
    "no_editor_reference",
    "prompt_names_image",
    "subject_unsupported",
]
ExclusionReason = Literal["negated", "removed", "count_zero", "count_unproven"]
AllocationOutcome = Literal[
    "sent",
    "dropped_by_cap",
    "dropped_by_keyword_limit",
    "dropped_by_route_cap",
    "dropped_cloud_destination",
    "dropped_rights_expiring",
    "dropped_binding_conflict",
    "dropped_unsafe_transfer_text",
]
IdentityVerdict = Literal["match", "mismatch", "unknown"]

# The cap reason each text-only decision reason records (safety-bound mapping).
CAP_REASON_BY_DECISION: dict[str, str] = {
    "edit_unplanned": "auto_reference_edit_unplanned",
    "audit_unsupported": "auto_reference_audit_unsupported",
    "retrieval_unavailable": "auto_reference_retrieval_unavailable",
    "query_unsupported": "auto_reference_retrieval_unavailable",
    "keyword_limit_exceeded": "auto_reference_keyword_limit_exceeded",
    "no_editor_reference": "auto_reference_no_editor_reference",
    "prompt_names_image": "auto_reference_prompt_names_image",
    "subject_unsupported": "auto_reference_subject_unsupported",
}
_NO_REFERENCE_REASONS = frozenset({"audit_matches", "no_match_above_threshold"})
# A job-level failure that leaves no keyword to record (the negation scope could not be
# proven, so no keyword may be emitted at all) still caps the job.
CAP_REASON_NEGATION_SCOPE = "auto_reference_negation_scope_unproven"
CAP_REASON_IDENTITY = "auto_reference_identity_unconfirmed"
RetrievalFailure = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


class AutoEvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class AutoKeywordOutcome(AutoEvidenceModel):
    """One ENTITY keyword: what was asked, what came back and what was decided."""

    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    requirement_id: RegistryId
    query: str = Field(min_length=1, max_length=4_096)
    resolution: KeywordResolution
    audit_verdict: AuditVerdict
    decision: KeywordDecision
    decision_reason: DecisionReason
    edit_ids: tuple[RegistryId, ...] = Field(default=(), max_length=512)

    @model_validator(mode="after")
    def validate_decision(self) -> AutoKeywordOutcome:
        if len(self.edit_ids) != len(set(self.edit_ids)):
            raise ValueError("keyword edit identifiers must be unique")
        if self.decision == "reference_edit":
            if (
                self.decision_reason != "covered_edit"
                or self.resolution != "matched"
                or not self.edit_ids
            ):
                raise ValueError("a reference edit needs a matched keyword and a covering edit")
        elif self.edit_ids:
            raise ValueError("only a reference edit names covering edits")
        if self.decision == "no_reference" and self.decision_reason not in _NO_REFERENCE_REASONS:
            raise ValueError("a no-reference keyword needs a no-reference reason")
        if self.decision == "text_only" and self.decision_reason not in CAP_REASON_BY_DECISION:
            raise ValueError("a text-only keyword needs a cap reason")
        if (self.decision_reason == "no_match_above_threshold") != (
            self.resolution == "no_match_above_threshold"
        ):
            raise ValueError("only an unmatched keyword records no_match_above_threshold")
        if self.resolution != "matched" and self.audit_verdict != "not_audited":
            raise ValueError("only a matched keyword can be audited")
        if self.resolution == "retrieval_unavailable" and self.decision != "text_only":
            raise ValueError("an unretrieved keyword is always text-only")
        if self.decision_reason == "audit_matches" and self.audit_verdict != "matches":
            raise ValueError("audit_matches requires a matches verdict")
        return self


class AutoExcludedRequirement(AutoEvidenceModel):
    """An ENTITY requirement that may never produce a keyword (ATK-NEG-01/02/05/06)."""

    requirement_id: RegistryId
    reason: ExclusionReason


class AutoReferenceEvidence(AutoEvidenceModel):
    """Planning-time evidence carried in the review bundle (no route decision yet)."""

    schema_version: Literal["auto-reference-evidence-v1"]
    trigger: Literal["on_vlm_mismatch", "always"]
    ledger_sha256: Sha256Digest
    destination: Literal["local"]
    bundle_id: str | None = Field(default=None, pattern=r"^autobundle-[0-9a-f]{24}$")
    bundle_sha256: Sha256Digest | None = None
    threshold_set_digest: Sha256Digest | None = None
    request_sha256: Sha256Digest | None = None
    keywords: tuple[AutoKeywordOutcome, ...] = Field(max_length=4 * MAX_AUTO_KEYWORDS)
    excluded: tuple[AutoExcludedRequirement, ...] = Field(max_length=4 * MAX_AUTO_KEYWORDS)
    retrieval_failure: RetrievalFailure | None = None
    audit_template_sha256: Sha256Digest | None = None
    audit_calls: StrictInt = Field(ge=0, le=64)
    audit_response_sha256s: tuple[Sha256Digest, ...] = Field(default=(), max_length=64)
    cap_reasons: tuple[RegistryId, ...] = Field(max_length=32)

    @model_validator(mode="after")
    def validate_complete(self) -> AutoReferenceEvidence:
        expected_ids = tuple(f"K{index}" for index in range(1, len(self.keywords) + 1))
        if tuple(item.keyword_id for item in self.keywords) != expected_ids:
            raise ValueError("keyword identifiers must be K1..Kn in request order")
        requirement_ids = [item.requirement_id for item in self.keywords]
        requirement_ids += [item.requirement_id for item in self.excluded]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("each ENTITY requirement has exactly one recorded outcome")
        bundle = (
            self.bundle_id,
            self.bundle_sha256,
            self.threshold_set_digest,
            self.request_sha256,
        )
        if any(item is None for item in bundle) and any(item is not None for item in bundle):
            raise ValueError("bundle identity fields are supplied together")
        if self.bundle_sha256 is not None and self.retrieval_failure is not None:
            raise ValueError("a retrieved bundle cannot also record a retrieval failure")
        digest = self.bundle_sha256 or ""
        if self.bundle_id is not None and self.bundle_id != f"autobundle-{digest[:24]}":
            raise ValueError("bundle id does not derive from its digest")
        if self.bundle_sha256 is None and any(
            item.resolution != "retrieval_unavailable" for item in self.keywords
        ):
            raise ValueError("a keyword resolution needs a retrieved bundle")
        if self.audit_calls != len(self.audit_response_sha256s):
            raise ValueError("every audit call records one response digest")
        if (self.audit_calls > 0) != (self.audit_template_sha256 is not None):
            raise ValueError("audit calls and their template digest are supplied together")
        expected_caps = {
            CAP_REASON_BY_DECISION[item.decision_reason]
            for item in self.keywords
            if item.decision == "text_only"
        }
        if self.retrieval_failure == "negation_scope_unproven":
            expected_caps.add(CAP_REASON_NEGATION_SCOPE)
        if self.cap_reasons != tuple(sorted(expected_caps)):
            raise ValueError("cap reasons must be exactly those the keyword outcomes record")
        return self

    @property
    def sha256(self) -> str:
        return canonical_sha256(self.model_dump(mode="json"))

    def keyword(self, keyword_id: str) -> AutoKeywordOutcome:
        for item in self.keywords:
            if item.keyword_id == keyword_id:
                return item
        raise KeyError(keyword_id)


class AutoReferenceAllocation(AutoEvidenceModel):
    """One editor-projection entry of a reference-edit keyword and what happened to it."""

    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    requirement_id: RegistryId
    record_id: str = Field(min_length=1, max_length=256)
    reference_asset_id: RegistryId
    blob_id: Sha256Digest
    rank: StrictInt = Field(ge=1, le=16)
    outcome: AllocationOutcome


class AutoEditAssignment(AutoEvidenceModel):
    """The ordered references one reviewed edit receives on this route attempt."""

    edit_id: RegistryId
    reference_asset_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_unique(self) -> AutoEditAssignment:
        if len(self.reference_asset_ids) != len(set(self.reference_asset_ids)):
            raise ValueError("an edit receives each reference once")
        return self


class AutoIdentityTarget(AutoEvidenceModel):
    """The verifier-projection image an edited keyword's identity is judged against."""

    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    requirement_id: RegistryId
    blob_id: Sha256Digest
    media_type: Literal["image/jpeg", "image/png", "image/webp"]


class AutoReferenceOverlay(AutoEvidenceModel):
    """Per-route allocation of one frozen bundle (decision D2, computed at execution)."""

    schema_version: Literal["auto-reference-overlay-v1"]
    evidence_sha256: Sha256Digest
    bundle_sha256: Sha256Digest | None
    service_id: RegistryId
    capability_id: RegistryId
    cloud_route: bool
    route_max_reference_images: StrictInt = Field(ge=0, le=64)
    cap: StrictInt = Field(ge=0, le=64)
    assignments: tuple[AutoEditAssignment, ...] = Field(max_length=512)
    allocations: tuple[AutoReferenceAllocation, ...] = Field(max_length=MAX_AUTO_ALLOCATIONS)
    identity_targets: tuple[AutoIdentityTarget, ...] = Field(max_length=MAX_AUTO_KEYWORDS)

    @model_validator(mode="after")
    def validate_overlay(self) -> AutoReferenceOverlay:
        sent_assets = {
            item.reference_asset_id for item in self.allocations if item.outcome == "sent"
        }
        assigned = {asset for item in self.assignments for asset in item.reference_asset_ids}
        if assigned != sent_assets:
            raise ValueError("every sent reference is assigned and only sent ones are")
        if len(sent_assets) > self.cap:
            raise ValueError("an overlay cannot send more references than its cap")
        edit_ids = [item.edit_id for item in self.assignments]
        if len(edit_ids) != len(set(edit_ids)):
            raise ValueError("an edit has one assignment")
        keys = [(item.keyword_id, item.record_id) for item in self.allocations]
        if len(keys) != len(set(keys)):
            raise ValueError("each keyword entry is allocated once")
        if (self.bundle_sha256 is None) and (self.allocations or self.identity_targets):
            raise ValueError("an overlay without a bundle cannot allocate references")
        return self


class AutoIdentityJudgement(AutoEvidenceModel):
    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    blob_id: Sha256Digest
    verdict: IdentityVerdict


class AutoReferenceRecord(AutoEvidenceModel):
    """What one route attempt did with the evidence; bound into the candidate summary."""

    schema_version: Literal["auto-reference-record-v1"]
    evidence: AutoReferenceEvidence
    overlay: AutoReferenceOverlay
    identity_template_sha256: Sha256Digest | None = None
    identity_calls: StrictInt = Field(ge=0, le=64)
    identity_response_sha256s: tuple[Sha256Digest, ...] = Field(default=(), max_length=64)
    identity: tuple[AutoIdentityJudgement, ...] = Field(max_length=MAX_AUTO_KEYWORDS)
    cap_reasons: tuple[RegistryId, ...] = Field(max_length=32)

    @model_validator(mode="after")
    def validate_record(self) -> AutoReferenceRecord:
        if self.overlay.evidence_sha256 != self.evidence.sha256:
            raise ValueError("the overlay belongs to another evidence record")
        if self.overlay.bundle_sha256 != self.evidence.bundle_sha256:
            raise ValueError("the overlay belongs to another bundle")
        if self.identity_calls != len(self.identity_response_sha256s):
            raise ValueError("every identity call records one response digest")
        if (self.identity_calls > 0) != (self.identity_template_sha256 is not None):
            raise ValueError("identity calls and their template digest are supplied together")
        targets = {(item.keyword_id, item.blob_id) for item in self.overlay.identity_targets}
        judged = [(item.keyword_id, item.blob_id) for item in self.identity]
        if len(judged) != len(set(judged)) or not set(judged).issubset(targets):
            raise ValueError("identity judgements must name the overlay's targets once")
        caps = set(self.evidence.cap_reasons)
        if self.identity and any(item.verdict != "match" for item in self.identity):
            caps.add(CAP_REASON_IDENTITY)
        if self.identity and set(judged) != targets:
            caps.add(CAP_REASON_IDENTITY)
        if not set(self.cap_reasons).issuperset(caps) or (
            set(self.cap_reasons) - caps - {CAP_REASON_IDENTITY}
        ):
            raise ValueError("record cap reasons must cover the evidence and identity gaps")
        if tuple(sorted(self.cap_reasons)) != self.cap_reasons:
            raise ValueError("record cap reasons are sorted")
        return self


def canonical_sha256(value: object) -> str:
    """sha256 over sorted-key compact JSON (the evidence binding encoding)."""

    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def cap_reasons_for(
    keywords: tuple[AutoKeywordOutcome, ...], *, retrieval_failure: str | None
) -> tuple[str, ...]:
    """Return the sorted cap reasons the given keyword outcomes record."""

    caps = {
        CAP_REASON_BY_DECISION[item.decision_reason]
        for item in keywords
        if item.decision == "text_only"
    }
    if retrieval_failure == "negation_scope_unproven":
        caps.add(CAP_REASON_NEGATION_SCOPE)
    return tuple(sorted(caps))


__all__ = [
    "AUTO_REFERENCE_EVIDENCE_VERSION",
    "AUTO_REFERENCE_OVERLAY_VERSION",
    "AUTO_REFERENCE_RECORD_VERSION",
    "CAP_REASON_BY_DECISION",
    "CAP_REASON_IDENTITY",
    "CAP_REASON_NEGATION_SCOPE",
    "AutoEditAssignment",
    "AutoExcludedRequirement",
    "AutoIdentityJudgement",
    "AutoIdentityTarget",
    "AutoKeywordOutcome",
    "AutoReferenceAllocation",
    "AutoReferenceEvidence",
    "AutoReferenceOverlay",
    "AutoReferenceRecord",
    "canonical_sha256",
    "cap_reasons_for",
]
