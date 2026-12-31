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
from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from image_correction.auto_reference_judge_receipt import (
    KIND_AUDIT,
    KIND_NEGATION,
    JudgeExecutionReceipt,
)
from image_correction.concept_selection_schema import selection_outcome_available
from image_correction.config import KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.licence_provenance import LicenceEntry
from image_correction.merged_concept_evidence import (
    EDIT_MERGED_REASONS,
    MergedConceptEvidence,
    edit_reason_for,
)
from image_correction.model_text_contract import PlanTextReading
from image_correction.references import StoreTransferPhraseDrop

# Protocol-bound schema identifiers. A change is an evidence contract change.
AUTO_REFERENCE_EVIDENCE_VERSION: Literal["auto-reference-evidence-v1"] = (
    "auto-reference-evidence-v1"
)
# C11 fix round (F3): v2 is written exactly when a split repair is recorded (sub-span keywords,
# per-call split binding, re-judge request digest); every other evidence stays v1 and keeps its
# bytes. A v1 evidence with a split repair is read under the base 63789d52 rules.
AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION: Literal["auto-reference-evidence-v2"] = (
    "auto-reference-evidence-v2"
)
EvidenceVersion = Literal["auto-reference-evidence-v1", "auto-reference-evidence-v2"]
# Artifact-bound (v1 reader only): the base code that kept several affirmed sub-spans excluded.
V1_SPLIT_SEVERAL_AFFIRMED = "split_several_affirmed"
AUTO_REFERENCE_OVERLAY_VERSION: Literal["auto-reference-overlay-v1"] = "auto-reference-overlay-v1"
AUTO_REFERENCE_RECORD_VERSION: Literal["auto-reference-record-v1"] = "auto-reference-record-v1"
# Protocol-bound bound: the knowledge contract's per-request keyword cap.
MAX_AUTO_KEYWORDS = 256
_KEYWORD_ID = re.compile(r"^K[1-9][0-9]{0,3}$")

KeywordResolution = Literal["matched", "no_match_above_threshold", "retrieval_unavailable"]
AuditVerdict = Literal["matches", "mismatch", "absent", "unsupported", "not_audited"]
# Whether the reference agrees with the keyword and its stated attributes (T2). Only a
# ``consistent`` reference may reach an editor or end in ``audit_matches``.
ReferenceConsistency = Literal["consistent", "contradicts", "unknown", "not_audited"]
KeywordDecision = Literal["reference_edit", "no_reference", "text_only"]
DecisionReason = Literal[
    # no_reference: nothing to repair with a reference, nothing above threshold, or a
    # reference that contradicts the prompt (it is dropped, never sent).
    "audit_matches",
    "no_match_above_threshold",
    "reference_contradicts_prompt",
    # reference_edit: a reviewed edit names this ENTITY with an add/replace/attribute op,
    # or the stage synthesized that edit before the plan was frozen (T1).
    "covered_edit",
    "synthesized_edit",
    # text_only: each of these caps the job at NEEDS_REVIEW.
    "edit_unplanned",
    "audit_unsupported",
    "retrieval_unavailable",
    "query_unsupported",
    "keyword_limit_exceeded",
    "no_editor_reference",
    "prompt_names_image",
    "subject_unsupported",
    "synthesis_refused",
    "placement_not_permitted",
    "placement_rejected",
    "instruction_unsupported",
    # R3-MERGED-VLM: the merged step's concept judgement removed (or could not keep) the
    # reference. ``concept_not_wanted`` is a no-reference drop; the other three cap the job.
    "concept_not_wanted",
    "merged_vlm_unavailable",
    "concept_unbound",
    "concept_binding_ambiguous",
]
ExclusionReason = Literal[
    "negated", "removed", "count_zero", "count_unproven", "negation_scope_unproven"
]
FacetConstraint = Literal["facet_unconstrained", "facets_stated"]
SynthesizedOperation = Literal["replace", "attribute", "add"]
AllocationOutcome = Literal[
    "sent",
    "dropped_by_cap",
    "dropped_by_keyword_limit",
    "dropped_by_route_cap",
    "dropped_cloud_destination",
    "dropped_rights_expiring",
    "dropped_bundle_ttl_insufficient",
    "dropped_binding_conflict",
    "dropped_unsafe_transfer_text",
    # T22b S9, only from a representative freeze: the item has no usable name or description, or
    # the profile delivers its shared picture as a description (no editor slot is used).
    "dropped_subject_unresolved",
    "dropped_description_unavailable",
    "description_only",
]
# Protocol-bound: the values of ``generation_pipeline.part_instruction.delivery``. The S6 module
# owns the type and imports this package's allocation, so a test pins the two to each other.
EvidencePartDelivery = Literal["picture_and_description", "description_only", "prefer_item_alone"]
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
    "synthesis_refused": "auto_reference_synthesis_refused",
    "placement_not_permitted": "auto_reference_placement_not_permitted",
    "placement_rejected": "auto_reference_placement_rejected",
    "instruction_unsupported": "auto_reference_instruction_unsupported",
    "merged_vlm_unavailable": "auto_reference_merged_vlm_unavailable",
    "concept_unbound": "auto_reference_concept_unbound",
    "concept_binding_ambiguous": "auto_reference_concept_binding_ambiguous",
}
_NO_REFERENCE_REASONS = frozenset(
    {
        "audit_matches",
        "no_match_above_threshold",
        "reference_contradicts_prompt",
        "concept_not_wanted",
    }
)
_REFERENCE_EDIT_REASONS = frozenset({"covered_edit", "synthesized_edit"})
# Text-only reasons that may carry a fixed detail code (a placement or refusal code).
_DETAILED_REASONS = frozenset(
    {
        "prompt_names_image",
        "synthesis_refused",
        "placement_not_permitted",
        "placement_rejected",
        "instruction_unsupported",
    }
)
# A job-level failure that leaves no keyword to record (the negation scope could not be
# proven, so no keyword may be emitted at all) still caps the job, and so does one
# ENTITY whose clause is not proven negation-free (T4).
CAP_REASON_NEGATION_SCOPE = "auto_reference_negation_scope_unproven"
CAP_REASON_IDENTITY = "auto_reference_identity_unconfirmed"
# GEN-CORRECT: a frozen bundle whose rights expired before correction ran (nothing is
# re-retrieved). The failure code differs from a retrieval's own ``bundle_expired`` so the
# standalone evidence is unchanged; the cap reason is ``bundle_expired``.
FROZEN_BUNDLE_EXPIRED = "frozen_bundle_expired"
# The generation job froze no bundle: nothing to use and nothing is retrieved.
FROZEN_BUNDLE_ABSENT = "frozen_bundle_absent"
FROZEN_BUNDLE_BINDING_MISMATCH = "bundle_binding_mismatch"
FROZEN_BUNDLE_KEYWORD_MISMATCH = "bundle_keyword_mismatch"
FROZEN_BUNDLE_CLOCK_NOT_AWARE = "clock_not_aware"
_FROZEN_ADMISSION_FAILURES = frozenset(
    {
        FROZEN_BUNDLE_ABSENT,
        FROZEN_BUNDLE_EXPIRED,
        FROZEN_BUNDLE_BINDING_MISMATCH,
        FROZEN_BUNDLE_KEYWORD_MISMATCH,
        FROZEN_BUNDLE_CLOCK_NOT_AWARE,
    }
)
CAP_REASON_BUNDLE_EXPIRED = "bundle_expired"
RetrievalFailure = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
# Protocol-bound codes whose failure may carry byte integers (decision 740): the knowledge
# service's typed size refusal and the client's defence against a peer that ignored the budget.
SIZE_FAILURE_CODES = ("bundle_exceeds_client_bound", "response_too_large")
DetailCode = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
# Protocol-bound bound of recorded stated text: the A2 facet schema's value bound (facet values
# only). The count of stated items is a profile value (``requirement_planner.max_stated_items``),
# enforced by the producers and by every reader that holds the planner settings, not here.
MAX_STATED_TEXT_CHARACTERS = 1_024
# Artifact-bound (PM ruling R-W, Codex B): a stated attribute is part of its keyword's admitted
# query, so its width is the admitted query bound (the knowledge query wire bound), no new number.
MAX_STATED_ATTRIBUTE_CHARACTERS = KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS
StatedAttribute = Annotated[str, Field(min_length=1, max_length=MAX_STATED_ATTRIBUTE_CHARACTERS)]
# Protocol-bound: one placement call per job plus at most one schema repair
# (``PlacementLimits.max_schema_repairs`` is 0 or 1), with headroom for its record.
MAX_PLACEMENT_REPLIES = 4
StatedText = Annotated[str, Field(min_length=1, max_length=MAX_STATED_TEXT_CHARACTERS)]


class AutoEvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


# Protocol-bound: the keyword key of the n-th (1-based, source-order) sub-span of a repaired
# ledger requirement; the generation path uses the same shape.
_SPLIT_INFIX = ".split"
_SPLIT_SHAPE = re.compile(r"^.+\.split[1-9][0-9]*\Z")


# F4, PM ruling R-W: a sub-span subject is an exact slice of the original request prompt, so its
# width is bounded by that prompt, which the profile's ``correction.service.max_prompt_characters``
# bounds at admission (decision 731): the record carries no number of its own. The editor's
# subject limit stays at editor admission.
SubSpanSubject = Annotated[str, Field(min_length=1)]


def split_key(ledger_requirement_id: str, number: int) -> str:
    return f"{ledger_requirement_id}{_SPLIT_INFIX}{number}"


def is_split_shaped(requirement_id: str) -> bool:
    """Whether ``requirement_id`` has the split-key shape ``<id>.split<n>`` (n >= 1)."""

    return _SPLIT_SHAPE.match(requirement_id) is not None


def evidence_version(repair: AutoMixedSpanRepair | None) -> EvidenceVersion:
    """The schema version the writer records: v2 exactly when a split repair is present."""

    if repair is None:
        return AUTO_REFERENCE_EVIDENCE_VERSION
    return AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION


def split_number(requirement_id: str, ledger_requirement_id: str) -> int | None:
    """``n`` when ``requirement_id`` is exactly ``split_key(ledger_requirement_id, n)``, n >= 1."""

    prefix = ledger_requirement_id + _SPLIT_INFIX
    if not requirement_id.startswith(prefix):
        return None
    digits = requirement_id[len(prefix) :]
    if not digits.isascii() or not digits.isdigit() or digits.startswith("0"):
        return None
    return int(digits)


class AutoStatedFacet(AutoEvidenceModel):
    """One A2 facet stated by a trusted ATTRIBUTE dependent (``name: value``)."""

    name: str = Field(min_length=1, max_length=64)
    value: StatedText


class AutoKeywordOutcome(AutoEvidenceModel):
    """One ENTITY keyword: what was asked, what came back and what was decided."""

    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    requirement_id: RegistryId
    query: str = Field(min_length=1, max_length=KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS)
    # The trusted affirmative ATTRIBUTE dependents the audit and identity judgement
    # compare the reference against (T2), and the subset sent as A2 facets. Every facet
    # name not stated is unconstrained (decision 157 Q1).
    stated_attributes: tuple[StatedAttribute, ...] = ()
    stated_facets: tuple[AutoStatedFacet, ...] = ()
    facet_constraint: FacetConstraint = "facet_unconstrained"
    resolution: KeywordResolution
    audit_verdict: AuditVerdict
    reference_consistency: ReferenceConsistency = "not_audited"
    decision: KeywordDecision
    decision_reason: DecisionReason
    detail: DetailCode | None = None
    edit_ids: tuple[RegistryId, ...] = Field(default=(), max_length=512)
    # C11 round 2 (Q1, Q2): set only for a sub-span keyword of a repaired edit requirement, whose
    # ``requirement_id`` is then ``split_key(ledger_requirement_id, n)``; ``subject`` is the
    # sub-span's exact prompt text. Omitted otherwise, so every unsplit evidence digest holds.
    ledger_requirement_id: RegistryId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    subject: SubSpanSubject | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def ledger_id(self) -> str:
        """The ledger requirement this keyword stands for (its own id unless a sub-span)."""

        return self.ledger_requirement_id or self.requirement_id

    @model_validator(mode="after")
    def validate_decision(self) -> AutoKeywordOutcome:
        if (self.ledger_requirement_id is None) != (self.subject is None):
            raise ValueError("a sub-span keyword names its ledger requirement and its subject")
        if self.ledger_requirement_id is None:
            # Gemini P3: a split-shaped key is never an unsplit (ledger) keyword.
            if is_split_shaped(self.requirement_id):
                raise ValueError("an unsplit keyword never carries a split key")
        else:
            if is_split_shaped(self.ledger_requirement_id):
                raise ValueError("a sub-span keyword's ledger id is never itself a split key")
            if split_number(self.requirement_id, self.ledger_requirement_id) is None:
                raise ValueError("a sub-span keyword key is its ledger id and split number")
            if self.decision_reason == "synthesized_edit":
                raise ValueError("a sub-span keyword never synthesizes an edit")
        if len(self.edit_ids) != len(set(self.edit_ids)):
            raise ValueError("keyword edit identifiers must be unique")
        names = [item.name for item in self.stated_facets]
        if len(names) != len(set(names)) or names != sorted(names):
            raise ValueError("stated facets are unique and sorted by name")
        if (self.facet_constraint == "facets_stated") != bool(self.stated_facets):
            raise ValueError("facet constraint must say whether any facet is stated")
        if self.decision == "reference_edit":
            if (
                self.decision_reason not in _REFERENCE_EDIT_REASONS
                or self.resolution != "matched"
                or not self.edit_ids
                or self.reference_consistency != "consistent"
            ):
                raise ValueError(
                    "a reference edit needs a matched, consistent keyword and a covering edit"
                )
            if self.decision_reason == "synthesized_edit" and len(self.edit_ids) != 1:
                raise ValueError("a synthesized reference edit names exactly one edit")
        elif self.edit_ids:
            raise ValueError("only a reference edit names covering edits")
        if self.decision_reason in _REFERENCE_EDIT_REASONS and self.decision != "reference_edit":
            raise ValueError("a covering-edit reason belongs to a reference edit")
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
        if (self.audit_verdict == "not_audited") != (self.reference_consistency == "not_audited"):
            raise ValueError("an audited keyword records its reference consistency")
        if self.resolution == "retrieval_unavailable" and self.decision != "text_only":
            raise ValueError("an unretrieved keyword is always text-only")
        if self.decision_reason == "audit_matches" and (
            self.audit_verdict != "matches" or self.reference_consistency != "consistent"
        ):
            raise ValueError("audit_matches requires a consistent matches verdict")
        if (self.decision_reason == "reference_contradicts_prompt") != (
            self.reference_consistency == "contradicts"
        ):
            raise ValueError("a contradicting reference is always dropped with its reason")
        if self.detail is not None and self.decision_reason not in _DETAILED_REASONS:
            raise ValueError(
                "only a synthesis, placement or model-reading refusal carries a detail code"
            )
        return self


class AutoExcludedRequirement(AutoEvidenceModel):
    """An ENTITY requirement that may never produce a keyword (ATK-NEG-01/02/05/06)."""

    requirement_id: RegistryId
    reason: ExclusionReason

    @model_validator(mode="after")
    def validate_ledger_id(self) -> AutoExcludedRequirement:
        if is_split_shaped(self.requirement_id):
            raise ValueError("an excluded requirement is a ledger id, never a split key")
        return self


class AutoRequirementRestore(AutoEvidenceModel):
    """The base observation of a requirement the stage flipped to violated (T1)."""

    requirement_id: RegistryId
    status: Literal["satisfied"]
    observation_type: str = Field(min_length=1, max_length=64)
    evidence: str = Field(min_length=1, max_length=2_048)


class AutoEditRestore(AutoEvidenceModel):
    """The base text of a planner edit the stage rewrote (T1 preservation, T3 instruction)."""

    edit_id: RegistryId
    change_instruction: str | None = Field(default=None, min_length=1, max_length=4_096)
    preserve_content: tuple[str, ...] | None = Field(default=None, min_length=1, max_length=512)
    preserve_requirement_ids: tuple[tuple[RegistryId, ...], ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_restore(self) -> AutoEditRestore:
        if self.change_instruction is None and self.preserve_content is None:
            raise ValueError("an edit restore names at least one rewritten field")
        if self.preserve_requirement_ids is not None and (
            self.preserve_content is None
            or len(self.preserve_requirement_ids) != len(self.preserve_content)
        ):
            raise ValueError("an edit restore must bind each preserved item")
        return self


class AutoSynthesizedEdit(AutoEvidenceModel):
    """One edit the stage added to the plan before freeze, and everything it added."""

    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    requirement_id: RegistryId
    edit_id: RegistryId
    operation: SynthesizedOperation
    requirement_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=512)
    entity_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=8)
    region_ids: tuple[RegistryId, ...] = Field(min_length=1, max_length=16)
    placement_reply_sha256: Sha256Digest | None = None

    @model_validator(mode="after")
    def validate_shape(self) -> AutoSynthesizedEdit:
        if self.requirement_id not in self.requirement_ids:
            raise ValueError("a synthesized edit names its keyword's ENTITY requirement")
        if len(set(self.requirement_ids)) != len(self.requirement_ids):
            raise ValueError("a synthesized edit names each requirement once")
        if (self.operation == "add") != (self.placement_reply_sha256 is not None):
            raise ValueError("only an added object records its placement reply")
        return self


class AutoPlanSynthesis(AutoEvidenceModel):
    """How the frozen plan differs from the audited plan (T1, T3), so it can be reversed.

    The Qwen audit receipt stays bound to ``base_plan_sha256``; the reviewed plan is the
    final one. Reversing every recorded change of the final plan must reproduce the base
    plan's exact canonical digest, and every changed instruction must equal its system
    template, or the review bundle is refused.
    """

    base_plan_sha256: Sha256Digest
    final_plan_sha256: Sha256Digest
    base_recommendation: Literal["edit", "unchanged"]
    base_coverage_notes: str = Field(min_length=1, max_length=4_096)
    requirement_restores: tuple[AutoRequirementRestore, ...] = Field(max_length=512)
    edit_restores: tuple[AutoEditRestore, ...] = Field(max_length=512)
    rewritten_edit_ids: tuple[RegistryId, ...] = Field(max_length=512)
    synthesized_edits: tuple[AutoSynthesizedEdit, ...] = Field(max_length=MAX_AUTO_KEYWORDS)

    @model_validator(mode="after")
    def validate_synthesis(self) -> AutoPlanSynthesis:
        if self.base_plan_sha256 == self.final_plan_sha256:
            raise ValueError("a plan synthesis record needs a changed plan")
        flipped = [item.requirement_id for item in self.requirement_restores]
        restored = [item.edit_id for item in self.edit_restores]
        added = [item.edit_id for item in self.synthesized_edits]
        if len(flipped) != len(set(flipped)) or len(restored) != len(set(restored)):
            raise ValueError("each requirement and edit is restored once")
        if len(added) != len(set(added)) or set(added) & set(restored):
            raise ValueError("a synthesized edit is new, never a restored one")
        if len(set(self.rewritten_edit_ids)) != len(self.rewritten_edit_ids):
            raise ValueError("rewritten edit identifiers are unique")
        rewritten = set(self.rewritten_edit_ids)
        instruction_restores = {
            item.edit_id for item in self.edit_restores if item.change_instruction is not None
        }
        if instruction_restores != rewritten:
            raise ValueError("every rewritten instruction records its base text")
        entities = [entity for item in self.synthesized_edits for entity in item.entity_ids]
        regions = [region for item in self.synthesized_edits for region in item.region_ids]
        if len(entities) != len(set(entities)) or len(regions) != len(set(regions)):
            raise ValueError("synthesized entity and region identifiers are unique")
        if self.base_recommendation == "unchanged" and not self.synthesized_edits:
            raise ValueError("an unchanged base plan changes only by a synthesized edit")
        return self


class AutoNegationVerdict(AutoEvidenceModel):
    """The VLM verdict of one pending keyword's requirement (option 4)."""

    requirement_id: RegistryId
    verdict: Literal["affirmed", "negated", "unknown"]


class AutoNegationReader(AutoEvidenceModel):
    """The configured second reader of an edit job (decision 712): who read, and how it relates.

    The provider id says where the request text went (a ``claude`` reader sent it to the cloud
    while ``destination`` still names the audit judge's), the relation says whether the reader is
    independent of the planner chain (``same_model`` is always visible).
    """

    provider_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    model_id: str = Field(min_length=1, max_length=256)
    relation: Literal["same_model", "same_provider_different_model", "different_provider"]
    same_model: StrictBool
    require_different_model: StrictBool

    @model_validator(mode="after")
    def validate_relation(self) -> AutoNegationReader:
        if self.same_model != (self.relation == "same_model"):
            raise ValueError("a reader record states its relation consistently")
        return self


class AutoNegationJudgement(AutoEvidenceModel):
    """The VLM negation judgement of one job (R3-ADD-OPTIONS option 4, N086 proposal 4).

    Present exactly when ``negation_judgement.mode`` is ``vlm`` or ``second_reader``. At most one
    call; a failure records no verdict and refuses every keyword (``negation_scope_unproven``).
    Every received reply digest names a stored ``negation_judgement`` reply artifact. Mode
    ``second_reader`` (decision 712) is a second proof beside the planner's checked item, never a
    replacement of it, and carries the reader's identity record; mode ``vlm`` carries none.
    """

    mode: Literal["vlm", "second_reader"]
    # Omitted in mode ``vlm``, so every existing evidence digest holds.
    reader: AutoNegationReader | None = Field(default=None, exclude_if=lambda value: value is None)
    template_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    template_sha256: Sha256Digest
    request_sha256: Sha256Digest
    calls: StrictInt = Field(ge=0, le=1)
    reply_sha256s: tuple[Sha256Digest, ...] = Field(default=(), max_length=1)
    model: str | None = Field(default=None, min_length=1, max_length=256)
    failure: DetailCode | None = None
    verdicts: tuple[AutoNegationVerdict, ...] = Field(default=(), max_length=4 * MAX_AUTO_KEYWORDS)

    @model_validator(mode="after")
    def validate_judgement(self) -> AutoNegationJudgement:
        if (self.mode == "second_reader") != (self.reader is not None):
            raise ValueError("only a second_reader judgement records its reader identity")
        names = [item.requirement_id for item in self.verdicts]
        if len(names) != len(set(names)):
            raise ValueError("each judged requirement has one verdict")
        if len(self.reply_sha256s) > self.calls:
            raise ValueError("a negation judgement binds at most one reply per call")
        if self.failure is not None and self.verdicts:
            raise ValueError("a failed negation judgement records no verdict")
        if self.failure is None and (self.calls == 1) != bool(self.verdicts):
            raise ValueError("a completed negation call records its verdicts")
        if (
            self.failure is None
            and self.calls == 1
            and (len(self.reply_sha256s) != 1 or self.model is None)
        ):
            raise ValueError("verdicts need their bound reply and model")
        if (
            self.reader is not None
            and self.failure is None
            and self.calls == 1
            and self.model != self.reader.model_id
        ):
            # The stage fails closed on any other reply model; a stored record must say the same.
            raise ValueError("a completed second_reader judgement was read by its configured model")
        return self


class AutoMixedSpanSubSpan(AutoEvidenceModel):
    """One affirmative ENTITY sub-span a split proposed and the re-judge's verdict on it."""

    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=1)
    verdict: Literal["affirmed", "negated", "unknown", "not_asked"]


class AutoUnsupportedSubSpan(AutoEvidenceModel):
    """An affirmative ENTITY sub-span the split proposed that cannot become a keyword (v2).

    Its query is over the admitted query bound, holds a control character, states more than
    the profile's ``max_stated_items`` attributes, or its split key exceeds the registry id
    bound; it is recorded (never silently dropped), never asked and never queried.
    """

    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=1)


class AutoMixedSpanOutcome(AutoEvidenceModel):
    """C11 e3 on the edit path: the repair outcome of one disputed requirement.

    Allowlist invariant: sub-spans are non-empty, in source order, pairwise disjoint and inside
    the parent's ledger span (``parent_start``..``parent_end``, ``None`` only for an unbound
    parent, which has no sub-span), and come from the recorded split reply
    ``split_reply_sha256``. A repaired requirement (``code`` ``None``) has an affirmed sub-span;
    how many, and whether a coded outcome may carry one, is the evidence version's rule (v1: a
    repair is exactly one affirmed sub-span; v2: every affirmed sub-span is one keyword and no
    coded outcome carries one). ``split_call`` (v2 only) is the index of the split call that
    answered this requirement: identity is the call, never the reply bytes (F2).
    """

    requirement_id: RegistryId
    code: RegistryId | None
    parent_start: StrictInt | None = Field(ge=0)
    parent_end: StrictInt | None = Field(ge=1)
    split_reply_sha256: Sha256Digest | None
    sub_spans: tuple[AutoMixedSpanSubSpan, ...] = Field(default=(), max_length=MAX_AUTO_KEYWORDS)
    split_call: StrictInt | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    # v2 only (Q5): the proposed sub-spans that cannot become keywords, in source order.
    unsupported_sub_spans: tuple[AutoUnsupportedSubSpan, ...] = Field(
        default=(), max_length=MAX_AUTO_KEYWORDS, exclude_if=lambda value: not value
    )

    @property
    def affirmed(self) -> int:
        return sum(item.verdict == "affirmed" for item in self.sub_spans)

    @model_validator(mode="after")
    def validate_outcome(self) -> AutoMixedSpanOutcome:
        if is_split_shaped(self.requirement_id):
            raise ValueError("a disputed requirement is a ledger id, never a split key")
        if self.code is None and self.affirmed < 1:
            raise ValueError("a repaired requirement has an affirmed sub-span")
        if (
            self.code is not None
            and self.affirmed
            and not (self.code == V1_SPLIT_SEVERAL_AFFIRMED and self.affirmed >= 2)
        ):
            raise ValueError("a coded outcome carries no affirmed sub-span (v1: several, coded)")
        if (self.parent_start is None) != (self.parent_end is None):
            raise ValueError("a parent span names both ends")
        proposed = (*self.sub_spans, *self.unsupported_sub_spans)
        if proposed and (self.split_reply_sha256 is None or self.parent_start is None):
            raise ValueError("a sub-span needs its split reply and its bound parent span")
        if self.parent_start is not None and self.parent_end is not None:
            if self.parent_end <= self.parent_start:
                raise ValueError("a parent span must be non-empty")
            for spans in (self.sub_spans, self.unsupported_sub_spans):
                cursor = self.parent_start
                for item in spans:
                    if item.start < cursor or item.end <= item.start or item.end > self.parent_end:
                        raise ValueError(
                            "sub-spans are non-empty, ordered, disjoint and inside the parent span"
                        )
                    cursor = item.end
        return self


class AutoMixedSpanRepair(AutoEvidenceModel):
    """C11 e3 split-and-re-judge evidence of one job; each reply digest names a stored artifact."""

    template_id: RegistryId
    template_sha256: Sha256Digest
    split_calls: StrictInt = Field(ge=0)
    split_request_sha256s: tuple[Sha256Digest, ...] = Field(max_length=MAX_AUTO_KEYWORDS)
    # v1: the received replies in call order; v2 (per call): one entry per split call, ``None``
    # for a call that received no reply, so equal reply bytes of two calls stay two calls.
    split_reply_sha256s: tuple[Sha256Digest | None, ...] = Field(max_length=MAX_AUTO_KEYWORDS)
    rejudge_calls: StrictInt = Field(ge=0)
    rejudge_reply_sha256s: tuple[Sha256Digest, ...] = Field(max_length=MAX_AUTO_KEYWORDS)
    outcomes: tuple[AutoMixedSpanOutcome, ...] = Field(min_length=1, max_length=MAX_AUTO_KEYWORDS)
    # v2: the digest of the re-judge request text that was sent (replayed from stored bytes).
    rejudge_request_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # C11 round 4 (F1, F2): ``call_records_digest`` of every stored call record of the repair
    # (a ``call-v1`` job requires it; absent in older evidence, so its bytes are unchanged).
    call_records_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @property
    def per_call(self) -> bool:
        """Whether outcomes name their split call (the v2 shape)."""

        return any(item.split_call is not None for item in self.outcomes)

    @model_validator(mode="after")
    def validate_counts(self) -> AutoMixedSpanRepair:
        if len(self.split_request_sha256s) != self.split_calls:
            raise ValueError("every split call names its request digest")
        if len(self.split_reply_sha256s) > self.split_calls:
            raise ValueError("more split replies than split calls")
        if len(self.rejudge_reply_sha256s) > self.rejudge_calls:
            raise ValueError("more re-judge replies than re-judge calls")
        if self.rejudge_request_sha256 is not None and self.rejudge_calls != 1:
            raise ValueError("a re-judge request digest names the one re-judge call")
        if len({item.requirement_id for item in self.outcomes}) != len(self.outcomes):
            raise ValueError("one outcome per disputed requirement")
        # C11 fix B (allowlist): a sub-span exists only from a recorded split reply, and a
        # re-judge call exists exactly when a sub-span was asked; a repaired outcome therefore
        # stands on at least one split call and reply and one answered re-judge reply.
        replies = {item for item in self.split_reply_sha256s if item is not None}
        if any(
            item.split_reply_sha256 is not None and item.split_reply_sha256 not in replies
            for item in self.outcomes
        ):
            raise ValueError("a split outcome names a recorded split reply")
        if self.per_call:
            self._validate_calls()
        elif None in self.split_reply_sha256s:
            raise ValueError("only a per-call split record holds an unanswered call")
        asked = any(
            span.verdict != "not_asked" for item in self.outcomes for span in item.sub_spans
        )
        if asked != (self.rejudge_calls > 0):
            raise ValueError("a re-judge call exists exactly when a sub-span was asked")
        if any(item.code is None for item in self.outcomes) and (
            self.split_calls < 1
            or not replies
            or self.rejudge_calls < 1
            or not self.rejudge_reply_sha256s
        ):
            raise ValueError(
                "a repaired outcome needs recorded split and re-judge calls and replies"
            )
        return self

    def _validate_calls(self) -> None:
        """F2 allowlist (v2): every split call answers exactly one disputed requirement.

        The request text holds the prompt and the parent's text, and the reply echoes the prompt
        digest, so two parents with equal text legitimately get equal bytes; uniqueness is
        therefore bound to the call index, and each outcome's reply is its own call's reply.
        """

        if len(self.split_reply_sha256s) != self.split_calls:
            raise ValueError("a per-call split record has one reply entry per call")
        named = [item.split_call for item in self.outcomes if item.split_call is not None]
        if sorted(named) != list(range(self.split_calls)):
            raise ValueError("each split call belongs to exactly one disputed requirement")
        for item in self.outcomes:
            if item.split_call is None:
                if item.split_reply_sha256 is not None or item.sub_spans:
                    raise ValueError("a split reply or sub-span needs its split call")
            elif item.split_reply_sha256 != self.split_reply_sha256s[item.split_call]:
                raise ValueError("a split outcome names its own call's reply")


class AutoRetrievalFailureDetail(AutoEvidenceModel):
    """The strict byte integers of a size failure: the client bound and, when exact, the size."""

    bound_bytes: StrictInt = Field(ge=1)
    measured_bytes: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )


class AutoCatalogueReference(AutoEvidenceModel):
    """The per-keyword audit disposition of one frozen editor candidate."""

    requirement_id: RegistryId
    record_id: str = Field(min_length=1, max_length=256)
    disposition: Literal[
        "verified_primary",
        "verified_reserve",
        "audit_conflict",
        "audit_unavailable",
        "blob_unavailable",
        "identity_conflict",
        "not_audited",
        "reserve_unused",
        # T22b S9: the generation job refused this item of the frozen picture.
        "generation_refused",
    ]

    @property
    def verified(self) -> bool:
        return self.disposition in {"verified_primary", "verified_reserve"}


class AutoReferenceEvidence(AutoEvidenceModel):
    """Planning-time evidence carried in the review bundle (no route decision yet)."""

    schema_version: EvidenceVersion
    trigger: Literal["on_vlm_mismatch", "always"]
    ledger_sha256: Sha256Digest
    # Decision 555 (1A): ``cloud`` exactly when a Claude or Gemini judge looked at the references,
    # so the bundle was cleared for a third party; it then carries ``judge_receipt``.
    destination: Literal["local", "cloud"]
    bundle_id: str | None = Field(default=None, pattern=r"^autobundle-[0-9a-f]{24}$")
    bundle_sha256: Sha256Digest | None = None
    threshold_set_digest: Sha256Digest | None = None
    request_sha256: Sha256Digest | None = None
    keywords: tuple[AutoKeywordOutcome, ...] = Field(max_length=4 * MAX_AUTO_KEYWORDS)
    excluded: tuple[AutoExcludedRequirement, ...] = Field(max_length=4 * MAX_AUTO_KEYWORDS)
    retrieval_failure: RetrievalFailure | None = None
    # Decision 740: the byte integers of a size failure; absent (and outside the digest) when
    # None, so every record without it keeps its bytes and digest.
    retrieval_failure_detail: AutoRetrievalFailureDetail | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    audit_template_sha256: Sha256Digest | None = None
    # Every received audit reply, including one carried by a failed call (T9); each
    # digest names a stored ``auto_reference_reply`` job artifact.
    audit_calls: StrictInt = Field(ge=0)
    # No source ceiling (decisions 315, 889): one reply per judged group, and the groups follow
    # the profile's references per audit call and extra-call limit.
    audit_response_sha256s: tuple[Sha256Digest, ...] = ()
    # Enabled multi-pass binds the planning debit; legacy/off evidence omits this field.
    execution_extra_vlm_calls_remaining: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    # Enabled multi-pass under an unlimited deployment cap (decision 457): there is no remainder
    # to bind, so this marker stands in for it; omitted otherwise, so existing digests hold.
    execution_extra_vlm_calls_unlimited: bool = Field(
        default=False, strict=True, exclude_if=lambda value: not value
    )
    # Every received placement reply of absent-object ADD synthesis (T1, decision 162b),
    # accepted or refused, in call order; each also names a stored reply artifact.
    placement_response_sha256s: tuple[Sha256Digest, ...] = Field(
        default=(), max_length=MAX_PLACEMENT_REPLIES
    )
    plan_synthesis: AutoPlanSynthesis | None = None
    model_text_reading: PlanTextReading | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    cap_reasons: tuple[RegistryId, ...] = Field(max_length=32)
    # Option 4: omitted in the default word-list mode, so its evidence bytes are unchanged.
    negation_judgement: AutoNegationJudgement | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    frozen_reused_under_unproven_negation: bool = Field(
        default=False, strict=True, exclude_if=lambda value: not value
    )
    # A failed opt-in admission has a frozen failure code and no bundle.
    frozen_reuse_refused_under_unproven_negation: bool = Field(
        default=False, strict=True, exclude_if=lambda value: not value
    )
    frozen_unproven_requirement_ids: tuple[RegistryId, ...] = Field(
        default=(), max_length=MAX_AUTO_KEYWORDS, exclude_if=lambda value: not value
    )
    # R3-MERGED-VLM: omitted when the merged step did not run, so every unmerged evidence digest
    # is unchanged; when present it is part of the evidence digest the overlay binds.
    merged_concepts: MergedConceptEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 555 (1A): the planning receipt of a cloud judge (negation and audit calls). Omitted
    # for a local judge, so every local evidence digest is unchanged; required for ``cloud``.
    judge_receipt: JudgeExecutionReceipt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # C11 e3 (Q1): omitted when no requirement was disputed, so every earlier digest holds.
    mixed_span_repair: AutoMixedSpanRepair | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    catalogue_selection: dict[RegistryId, RegistryId] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Bounded by the allocations, which have no source ceiling (see ``AutoReferenceOverlay``).
    catalogue_references: tuple[AutoCatalogueReference, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    frozen_candidate_count: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    empty_pool_requirement_ids: tuple[RegistryId, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # T22b S9: how the profile delivers a shared picture. Omitted while ``part_instruction`` is
    # null, so every earlier evidence digest holds.
    part_delivery: EvidencePartDelivery | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def catalogue_kept(self, requirement_id: str) -> frozenset[str] | None:
        if self.catalogue_references is None:
            return None
        return frozenset(
            item.record_id
            for item in self.catalogue_references
            if item.requirement_id == requirement_id and item.verified
        )

    def _validate_failure_detail(self) -> None:
        """A failure detail belongs to a size failure and agrees with its code."""

        detail = self.retrieval_failure_detail
        if detail is None:
            return
        if self.retrieval_failure not in SIZE_FAILURE_CODES:
            raise ValueError("a failure detail needs a size failure")
        if self.retrieval_failure == "bundle_exceeds_client_bound":
            if detail.measured_bytes is None or detail.measured_bytes <= detail.bound_bytes:
                raise ValueError("a client-bound refusal needs a measured size above its bound")
        elif detail.measured_bytes is not None:
            raise ValueError("an unmeasured size failure carries no measured size")

    @model_validator(mode="after")
    def validate_complete(self) -> AutoReferenceEvidence:
        if self.frozen_reuse_refused_under_unproven_negation and (
            self.retrieval_failure not in _FROZEN_ADMISSION_FAILURES
            or not any(item.reason == "negation_scope_unproven" for item in self.excluded)
        ):
            raise ValueError(
                "a refused frozen reuse needs an unproven exclusion and frozen failure"
            )
        self._validate_failure_detail()
        self._validate_negation_judgement()
        self._validate_merged_concepts()
        self._validate_judge_receipt()
        if self.execution_extra_vlm_calls_unlimited and (
            self.execution_extra_vlm_calls_remaining is not None
        ):
            raise ValueError("an unlimited VLM call allowance has no remainder")
        expected_ids = tuple(f"K{index}" for index in range(1, len(self.keywords) + 1))
        if tuple(item.keyword_id for item in self.keywords) != expected_ids:
            raise ValueError("keyword identifiers must be K1..Kn in request order")
        requirement_ids = [item.requirement_id for item in self.keywords]
        requirement_ids += [item.requirement_id for item in self.excluded]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("each ENTITY requirement has exactly one recorded outcome")
        self._validate_version()
        self._validate_sub_span_keywords()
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
        unproven = set(self.frozen_unproven_requirement_ids)
        matched = {item.requirement_id for item in self.keywords if item.resolution == "matched"}
        if self.catalogue_selection is not None and not self.catalogue_selection.keys() <= {
            item.requirement_id for item in self.keywords
        }:
            raise ValueError("catalogue selection must name an evaluated keyword")
        if (
            self.catalogue_selection is not None
            and self.bundle_sha256 is not None
            and self.catalogue_references is None
        ):
            raise ValueError("a catalogue freeze requires its candidate audit dispositions")
        if self.catalogue_references is not None:
            keys = {(item.requirement_id, item.record_id) for item in self.catalogue_references}
            kept = {item.requirement_id for item in self.catalogue_references if item.verified}
            consistent = {
                item.requirement_id
                for item in self.keywords
                if item.reference_consistency == "consistent"
                and item.audit_verdict in {"matches", "mismatch", "absent"}
            }
            if (
                self.bundle_sha256 is None
                or self.catalogue_selection is None
                or len(keys) != len(self.catalogue_references)
                or not {keyword for keyword, _ in keys} <= matched
                or kept != consistent
                or (kept and self.audit_calls == 0)
            ):
                raise ValueError("catalogue decisions must bind the verified keyword roster")
        if (
            self.frozen_reused_under_unproven_negation != bool(unproven)
            or len(unproven) != len(self.frozen_unproven_requirement_ids)
            or (unproven and (self.bundle_sha256 is None or not unproven <= matched))
        ):
            raise ValueError("unproven frozen reuse must name matched keywords in a bound bundle")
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
        synthesized = {
            item.keyword_id: item
            for item in self.keywords
            if item.decision_reason == "synthesized_edit"
        }
        records = () if self.plan_synthesis is None else self.plan_synthesis.synthesized_edits
        if {item.keyword_id for item in records} != set(synthesized) or len(records) != len(
            synthesized
        ):
            raise ValueError("every synthesized edit belongs to one synthesized keyword")
        for record in records:
            keyword = synthesized[record.keyword_id]
            if keyword.requirement_id != record.requirement_id or keyword.edit_ids != (
                record.edit_id,
            ):
                raise ValueError("a synthesized edit differs from its keyword outcome")
            if (
                record.placement_reply_sha256 is not None
                and record.placement_reply_sha256 not in self.placement_response_sha256s
            ):
                raise ValueError("an added object names a recorded placement reply")
        if self.cap_reasons != cap_reasons_for(
            self.keywords,
            retrieval_failure=self.retrieval_failure,
            excluded=self.excluded,
            frozen_reused_under_unproven_negation=self.frozen_reused_under_unproven_negation,
            catalogue_selection=self.catalogue_selection,
        ):
            raise ValueError("cap reasons must be exactly those the keyword outcomes record")
        return self

    def _validate_version(self) -> None:
        """F3: v2 exactly carries a split repair in the per-call shape; v1 keeps base rules.

        The v1 reader is the base 63789d52 contract: a repaired requirement has exactly one
        affirmed sub-span and stays its own (parent-keyed) keyword, several affirmed sub-spans
        stay excluded under a code (``split_several_affirmed``), and no per-call field or
        sub-span keyword exists.
        """

        repair = self.mixed_span_repair
        if self.schema_version == AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION:
            if repair is None:
                raise ValueError("a v2 evidence carries its split repair")
            if repair.split_calls and not repair.per_call:
                raise ValueError("a v2 split repair names the call of every split")
            if any(item.code is not None and item.affirmed for item in repair.outcomes):
                raise ValueError("a coded v2 outcome carries no affirmed sub-span")
            if repair.rejudge_reply_sha256s and repair.rejudge_request_sha256 is None:
                raise ValueError("a v2 re-judge reply names its request digest")
            return
        if any(item.ledger_requirement_id is not None for item in self.keywords):
            raise ValueError("a v1 evidence has no sub-span keyword")
        if repair is None:
            return
        if (
            repair.per_call
            or repair.rejudge_request_sha256 is not None
            or repair.call_records_sha256 is not None
            or any(item.unsupported_sub_spans for item in repair.outcomes)
        ):
            raise ValueError("a v1 split repair has no per-call binding")
        if any((item.code is None) != (item.affirmed == 1) for item in repair.outcomes):
            raise ValueError("a v1 repaired requirement has exactly one affirmed sub-span")

    def _validate_sub_span_keywords(self) -> None:
        """C11 round 2 allowlist: a sub-span keyword stands only on its recorded repair.

        Its ledger requirement has a repaired outcome, its split number names an affirmed
        sub-span whose length its subject has, every affirmed sub-span of a repaired outcome
        is exactly one keyword, and its ledger id is neither excluded nor an unsplit keyword.
        Frozen reuse never carries a sub-span keyword (Q5).
        """

        if self.schema_version != AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION:
            return  # v1: no sub-span keyword exists (``_validate_version``); base rules only.
        split = [item for item in self.keywords if item.ledger_requirement_id is not None]
        repair = self.mixed_span_repair
        if repair is None:
            if split:
                raise ValueError("a sub-span keyword needs its recorded split repair")
            return
        if split and (
            self.frozen_reused_under_unproven_negation
            or self.frozen_reuse_refused_under_unproven_negation
        ):
            raise ValueError("frozen reuse never carries a sub-span keyword")
        outcomes = {item.requirement_id: item for item in repair.outcomes if item.code is None}
        plain = {item.requirement_id for item in self.excluded}
        plain |= {
            item.requirement_id for item in self.keywords if item.ledger_requirement_id is None
        }
        numbers: dict[str, set[int]] = {}
        for keyword in split:
            ledger_id = keyword.ledger_id
            outcome = outcomes.get(ledger_id)
            number = split_number(keyword.requirement_id, ledger_id)
            if outcome is None or number is None or ledger_id in plain:
                raise ValueError("a sub-span keyword names a repaired requirement")
            if number > len(outcome.sub_spans):
                raise ValueError("a sub-span keyword names a recorded sub-span")
            span = outcome.sub_spans[number - 1]
            if span.verdict != "affirmed" or len(keyword.subject or "") != span.end - span.start:
                raise ValueError("a sub-span keyword is an affirmed sub-span and its own text")
            numbers.setdefault(ledger_id, set()).add(number)
        for ledger_id, outcome in outcomes.items():
            affirmed = {
                index
                for index, span in enumerate(outcome.sub_spans, start=1)
                if span.verdict == "affirmed"
            }
            if numbers.get(ledger_id, set()) != affirmed:
                raise ValueError("every affirmed sub-span of a repaired requirement is a keyword")

    def _validate_negation_judgement(self) -> None:
        """Bind every VLM verdict to the outcome it produced (allowlist, option 4)."""

        judgement = self.negation_judgement
        if judgement is None:
            return
        excluded = {item.requirement_id: item.reason for item in self.excluded}
        # Verdicts name ledger requirements; a sub-span keyword stands for its ledger parent.
        requested = {item.ledger_id for item in self.keywords}
        unproven = set(self.frozen_unproven_requirement_ids)
        refusal = (
            self.retrieval_failure == "negation_scope_unproven"
            or self.frozen_reuse_refused_under_unproven_negation
        )
        if judgement.failure is not None and (requested - unproven or not (unproven or refusal)):
            raise ValueError("a failed negation judgement refuses every non-frozen keyword")
        expected = {"negated": "negated", "unknown": "negation_scope_unproven"}
        # C11 e3: a disputed parent the split repair admitted is requested through its affirmed
        # sub-spans instead of being excluded; only an outcome with no code earns this (its own
        # validator requires an affirmed sub-span); everything else keeps the exclusion rule.
        repair = self.mixed_span_repair
        repaired = (
            set()
            if repair is None
            else {outcome.requirement_id for outcome in repair.outcomes if outcome.code is None}
        )
        for item in judgement.verdicts:
            if item.verdict == "affirmed":
                if item.requirement_id not in requested or item.requirement_id in unproven:
                    raise ValueError("an affirmed requirement becomes a keyword")
            elif item.verdict == "unknown" and item.requirement_id in unproven:
                continue
            elif item.requirement_id in repaired:
                if item.requirement_id not in requested or item.requirement_id in excluded:
                    raise ValueError("a repaired requirement becomes a keyword, never excluded")
            elif excluded.get(item.requirement_id) != expected[item.verdict]:
                raise ValueError("a negated or unknown verdict excludes its requirement")

    def _validate_judge_receipt(self) -> None:
        """The destination decides whether a receipt exists; the receipt binds every judge reply.

        Allowlist: a local evidence has no receipt and a cloud one has exactly the planning
        receipt whose reply digests equal this evidence's audit and negation lists (so a stripped,
        added, reordered or foreign receipt is refused), and no verdict stands without an answered
        call of its kind.
        """

        receipt = self.judge_receipt
        if (self.destination == "cloud") != (receipt is not None):
            raise ValueError("a cloud destination carries a judge receipt and a local one has none")
        if receipt is None:
            return
        negation = self.negation_judgement
        negation_calls = sum(1 for item in receipt.calls if item.kind == KIND_NEGATION)
        # C11 fix A: the edit split re-judge is a second negation call of the same judge, so the
        # receipt's negation calls are the judgement's, then the repair's re-judge, in order.
        repair = self.mixed_span_repair
        rejudge_calls = 0 if repair is None else repair.rejudge_calls
        rejudge_replies = () if repair is None else repair.rejudge_reply_sha256s
        if (
            receipt.ledger_sha256 != self.ledger_sha256
            or receipt.replies(KIND_AUDIT) != self.audit_response_sha256s
            or receipt.replies(KIND_NEGATION)
            != (*(() if negation is None else negation.reply_sha256s), *rejudge_replies)
            # A call refused before it reached the provider's ledger leaves no receipt entry, so
            # the receipt never has more negation calls than the judgement and re-judge recorded.
            or negation_calls > (0 if negation is None else negation.calls) + rejudge_calls
            or sum(1 for item in receipt.calls if item.kind == KIND_AUDIT) < self.audit_calls
        ):
            raise ValueError("the judge receipt differs from the recorded judge replies")
        repaired = repair is not None and any(item.code is None for item in repair.outcomes)
        if repaired and receipt.answered(KIND_NEGATION) < 2:
            raise ValueError("a repaired requirement needs an answered re-judge call")
        if any(
            item.audit_verdict in {"matches", "mismatch", "absent"} for item in self.keywords
        ) and not receipt.answered(KIND_AUDIT):
            raise ValueError("an audit verdict needs an answered audit call")
        if negation is not None and negation.verdicts and not receipt.answered(KIND_NEGATION):
            raise ValueError("a negation verdict needs an answered negation call")
        if (
            negation is not None
            and negation.model is not None
            and (negation.model != receipt.model_id)
        ):
            raise ValueError("the negation judgement model differs from the receipt model")

    def _validate_merged_concepts(self) -> None:
        """Bind every keyword outcome to the concept verdicts that produced it (allowlist).

        A matched keyword ends in the outcome its requirement id earns under the survival rule
        (``target_outcome``); no other keyword may carry a merged reason, and the merged step
        and the keyword negation judge never both decide.
        """

        record = self.merged_concepts
        if record is None:
            if any(item.decision_reason in EDIT_MERGED_REASONS for item in self.keywords):
                raise ValueError("a merged concept reason needs the merged concept record")
            return
        if self.negation_judgement is not None:
            raise ValueError("the merged step and the negation judge never both decide")
        if record.ledger_sha256 != self.ledger_sha256:
            raise ValueError("the merged concept record belongs to another ledger")
        if record.retrieved_bundle_sha256 is not None:
            raise ValueError("an edit record has no retrieved generation bundle")
        for item in self.keywords:
            if item.resolution != "matched":
                if item.decision_reason in EDIT_MERGED_REASONS:
                    raise ValueError("only a matched keyword is judged by the merged step")
                continue
            expected = edit_reason_for(item.requirement_id, record)
            if expected is None:
                if item.decision_reason in EDIT_MERGED_REASONS:
                    raise ValueError("a kept concept cannot drop its reference")
            elif item.decision_reason != expected:
                raise ValueError("a keyword outcome differs from its concept verdict")

    @property
    def sha256(self) -> str:
        return canonical_sha256(self.model_dump(mode="json"))

    def keyword(self, keyword_id: str) -> AutoKeywordOutcome:
        for item in self.keywords:
            if item.keyword_id == keyword_id:
                return item
        raise KeyError(keyword_id)


class AutoReferencePart(AutoEvidenceModel):
    """What one requested item may take from its picture, under its own assertion.

    The stored description stays in the digest-bound bundle; this record names its evidence.
    """

    # The allocation admits only a name the editor contract can carry.
    subject: str = Field(min_length=1)
    concept_id: RegistryId
    assertion_id: RegistryId
    assertion_sha256: Sha256Digest
    allowed_transfers: tuple[str, ...]
    prohibited_transfers: tuple[str, ...]


class AutoReferenceAllocation(AutoEvidenceModel):
    """One editor-projection entry of a reference-edit keyword and what happened to it."""

    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    requirement_id: RegistryId
    record_id: str = Field(min_length=1, max_length=256)
    reference_asset_id: RegistryId
    blob_id: Sha256Digest
    rank: StrictInt = Field(ge=1)
    outcome: AllocationOutcome
    transfer_phrase_drops: tuple[StoreTransferPhraseDrop, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    part: AutoReferencePart | None = Field(default=None, exclude_if=lambda value: value is None)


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


class AutoItemPart(AutoEvidenceModel):
    """What the editor is told about one item of a frozen picture (T22b S9).

    ``reference_asset_id`` is the sent picture, or None for an item delivered as its stored
    description. ``other_concept_ids`` lets the prompt decide, once the edits of the request are
    final, whether the picture still shows something nobody asked for.
    """

    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    edit_ids: tuple[RegistryId, ...] = Field(min_length=1)
    reference_asset_id: RegistryId | None
    subject: str = Field(min_length=1)
    concept_id: RegistryId
    concept_name: str = Field(min_length=1)
    description: str | None
    other_concept_ids: tuple[RegistryId, ...]
    # The profile prefers a picture of the item alone and this one is not proven to be.
    alone_unproven: StrictBool

    @model_validator(mode="after")
    def validate_delivery(self) -> AutoItemPart:
        if self.reference_asset_id is None and self.description is None:
            raise ValueError("an item without a picture needs its description")
        return self


class AutoReferenceOverlay(AutoEvidenceModel):
    """Per-route allocation of one frozen bundle (decision D2, computed at execution)."""

    schema_version: Literal["auto-reference-overlay-v1"]
    evidence_sha256: Sha256Digest
    bundle_sha256: Sha256Digest | None
    service_id: RegistryId
    capability_id: RegistryId
    cloud_route: bool
    route_max_reference_images: StrictInt = Field(ge=0)
    cap: StrictInt = Field(ge=0)
    assignments: tuple[AutoEditAssignment, ...] = Field(max_length=512)
    # No source ceiling (decisions 315, 889): the keywords times the profile's
    # ``per_keyword_max_references``, both limited first by ``cap`` and the route budget.
    allocations: tuple[AutoReferenceAllocation, ...]
    identity_targets: tuple[AutoIdentityTarget, ...] = Field(max_length=MAX_AUTO_KEYWORDS)
    # Carried to the prompt of this attempt and never written: the record names each item's
    # assertion in ``allocations`` and the description stays in the digest-bound bundle.
    item_parts: tuple[AutoItemPart, ...] = Field(default=(), exclude=True, repr=False)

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
        parts = [item for item in self.allocations if item.part is not None]
        if parts and any(item.outcome == "sent" and item.part is None for item in self.allocations):
            raise ValueError("every item of a shared-picture allocation names its own evidence")
        if any(
            item.outcome == "description_only" and item.part is None for item in self.allocations
        ):
            raise ValueError("a description-only item names its own evidence")
        delivered = {
            (
                item.keyword_id,
                item.reference_asset_id if item.outcome == "sent" else None,
                item.part.concept_id,
            )
            for item in parts
            if item.part is not None and item.outcome in {"sent", "description_only"}
        }
        if any(
            (item.keyword_id, item.reference_asset_id, item.concept_id) not in delivered
            for item in self.item_parts
        ):
            raise ValueError("an item part names an item this route does not deliver")
        return self


class AutoIdentityJudgement(AutoEvidenceModel):
    keyword_id: str = Field(pattern=_KEYWORD_ID.pattern)
    blob_id: Sha256Digest
    verdict: IdentityVerdict
    # The judge also compares the reference with the keyword and its stated attributes
    # (T2); anything but ``consistent`` is an unconfirmed identity.
    reference_consistency: Literal["consistent", "contradicts", "unknown"] = "unknown"

    @property
    def confirmed(self) -> bool:
        return self.verdict == "match" and self.reference_consistency == "consistent"


class AutoReferenceRecord(AutoEvidenceModel):
    """What one route attempt did with the evidence; bound into the candidate summary."""

    schema_version: Literal["auto-reference-record-v1"]
    evidence: AutoReferenceEvidence
    overlay: AutoReferenceOverlay
    identity_template_sha256: Sha256Digest | None = None
    identity_calls: StrictInt = Field(ge=0)
    # No source ceiling (decisions 315, 889): as ``audit_response_sha256s``, with the profile's
    # references per identity call.
    identity_response_sha256s: tuple[Sha256Digest, ...] = ()
    identity: tuple[AutoIdentityJudgement, ...] = Field(max_length=MAX_AUTO_KEYWORDS)
    cap_reasons: tuple[RegistryId, ...] = Field(max_length=32)
    # R-238: the duty-carrying references this attempt sent to the editor, from the frozen
    # bundle's rights. Absent while empty, so an attempt without one keeps its record bytes.
    # Bounded by the sent references, so by the allocations (no source ceiling, decision 889).
    licence: tuple[LicenceEntry, ...] = Field(default=(), exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def validate_record(self) -> AutoReferenceRecord:
        sent_assets = {
            item.reference_asset_id for item in self.overlay.allocations if item.outcome == "sent"
        }
        if any(
            item.uses != ("editor",) or item.reference_asset_id not in sent_assets
            for item in self.licence
        ):
            raise ValueError("a licence entry must name a reference sent to the editor")
        if self.overlay.evidence_sha256 != self.evidence.sha256:
            raise ValueError("the overlay belongs to another evidence record")
        if self.overlay.bundle_sha256 != self.evidence.bundle_sha256:
            raise ValueError("the overlay belongs to another bundle")
        if self.evidence.part_delivery != "description_only" and any(
            item.outcome == "description_only" for item in self.overlay.allocations
        ):
            raise ValueError("only the description-only delivery withholds a picture")
        if self.identity_calls != len(self.identity_response_sha256s):
            raise ValueError("every identity call records one response digest")
        if (self.identity_calls > 0) != (self.identity_template_sha256 is not None):
            raise ValueError("identity calls and their template digest are supplied together")
        targets = {(item.keyword_id, item.blob_id) for item in self.overlay.identity_targets}
        judged = [(item.keyword_id, item.blob_id) for item in self.identity]
        if len(judged) != len(set(judged)) or not set(judged).issubset(targets):
            raise ValueError("identity judgements must name the overlay's targets once")
        caps = set(self.evidence.cap_reasons)
        if self.identity and any(not item.confirmed for item in self.identity):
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
    keywords: tuple[AutoKeywordOutcome, ...],
    *,
    retrieval_failure: str | None,
    excluded: tuple[AutoExcludedRequirement, ...] = (),
    frozen_reused_under_unproven_negation: bool = False,
    catalogue_selection: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """Return the sorted cap reasons the given keyword outcomes and exclusions record."""

    caps = {
        CAP_REASON_BY_DECISION[item.decision_reason]
        for item in keywords
        if item.decision == "text_only"
    }
    if (
        frozen_reused_under_unproven_negation
        or retrieval_failure == "negation_scope_unproven"
        or any(item.reason == "negation_scope_unproven" for item in excluded)
    ):
        caps.add(CAP_REASON_NEGATION_SCOPE)
    if retrieval_failure == FROZEN_BUNDLE_EXPIRED:
        caps.add(CAP_REASON_BUNDLE_EXPIRED)
    if catalogue_selection and any(
        not selection_outcome_available(code)
        and code not in {"frozen_catalogue_bound", "frozen_catalogue_unselected"}
        for code in catalogue_selection.values()
    ):
        caps.add(CAP_REASON_BY_DECISION["retrieval_unavailable"])
    return tuple(sorted(caps))


__all__ = [
    "AUTO_REFERENCE_EVIDENCE_SPLIT_VERSION",
    "AUTO_REFERENCE_EVIDENCE_VERSION",
    "AUTO_REFERENCE_OVERLAY_VERSION",
    "AUTO_REFERENCE_RECORD_VERSION",
    "CAP_REASON_BUNDLE_EXPIRED",
    "CAP_REASON_BY_DECISION",
    "CAP_REASON_IDENTITY",
    "CAP_REASON_NEGATION_SCOPE",
    "FROZEN_BUNDLE_ABSENT",
    "FROZEN_BUNDLE_EXPIRED",
    "MAX_PLACEMENT_REPLIES",
    "MAX_STATED_ATTRIBUTE_CHARACTERS",
    "MAX_STATED_TEXT_CHARACTERS",
    "V1_SPLIT_SEVERAL_AFFIRMED",
    "AutoEditAssignment",
    "AutoEditRestore",
    "AutoExcludedRequirement",
    "AutoIdentityJudgement",
    "AutoIdentityTarget",
    "AutoKeywordOutcome",
    "AutoNegationJudgement",
    "AutoNegationReader",
    "AutoNegationVerdict",
    "AutoPlanSynthesis",
    "AutoReferenceAllocation",
    "AutoReferenceEvidence",
    "AutoReferenceOverlay",
    "AutoReferencePart",
    "AutoReferenceRecord",
    "AutoRequirementRestore",
    "AutoStatedFacet",
    "AutoSynthesizedEdit",
    "EvidencePartDelivery",
    "EvidenceVersion",
    "canonical_sha256",
    "cap_reasons_for",
    "evidence_version",
    "is_split_shaped",
]
