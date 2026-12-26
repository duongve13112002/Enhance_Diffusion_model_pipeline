"""Keyword decisions, pre-freeze plan synthesis and system-composed instructions (R3-A3).

Attempt 2 of R3-A3 replaces the attempt-1 limit L1 ("no plan synthesis"):

* **T1, present-wrong objects** (decision 156). A ``mismatch`` keyword without a planned
  REPLACE or ATTRIBUTE edit gets one synthesized edit of the configured operation
  (``correction.references.mismatch_edit_operation``) on an EXISTING region of its
  ENTITY, when ``synthesize_mismatch_edits`` is on.
* **T1, absent objects** (user decision 162b). An ``absent`` keyword without a planned
  ADD edit gets one synthesized ADD edit when ``synthesize_absent_add`` is on. The
  footprint comes only from the existing placement pipeline
  (``observation_audit.placement_proposal_groups``, ``render_placement_prompt``,
  ``parse_placement_reply``, ``validate_placement``, ``finalize_placements`` and
  ``assemble_audit_plan``) with ``review_required`` and the configured placement limits.
  It produces non-executable F4 proposal data; only attestation and registry resolution
  authorize the exact single ADD in a claimed child. A refusal of that pipeline
  caps the job at NEEDS_REVIEW with the placement code as the recorded detail.
* **T3, system-composed instructions.** A reference-carrying edit's instruction is a
  system template naming the keyword's subject (the ENTITY text; A2 has no curator
  display name). Structural subject grammar grants no semantic authority. Reader 2
  reads every model-authored plan field against the actual ordered image roster;
  missing, incomplete or unbound evidence keeps every reference out of the call
  (``prompt_names_image``). Image indices come only from the A1 compiler.

Fail-closed invariant (an allowlist): synthesis runs only for a keyword whose ENTITY and
transitive dependents are all SATISFIED, none NEGATIVE, in an EDIT or UNCHANGED plan,
and whose subject is safe. Negated, removed and count-untrusted ENTITY requirements
never become keywords (I2), so they are never synthesized. Mismatch changes are recorded in
``AutoPlanSynthesis`` and reversed when the review bundle is validated
(``verify_plan_synthesis``): the Qwen audit receipt stays bound to the audited plan,
and the reviewed plan is the final one. Absent ADD leaves that plan intact and freezes
proposal evidence for the separate F4 child.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal, Protocol, cast

from pydantic import ValidationError

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    ObservationType,
    PlacementPlanData,
    RegionKind,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from image_correction.audit_service import _PLACEMENT_REPLY_FAILURES
from image_correction.auto_reference_evidence import (
    AuditVerdict,
    AutoEditRestore,
    AutoKeywordOutcome,
    AutoPlanSynthesis,
    AutoReferenceEvidence,
    AutoRequirementRestore,
    AutoStatedFacet,
    AutoSynthesizedEdit,
    DecisionReason,
    KeywordDecision,
    ReferenceConsistency,
    canonical_sha256,
)
from image_correction.auto_reference_keywords import KeywordCandidate
from image_correction.auto_reference_safety import free_text_is_safe, subject_is_safe
from image_correction.contracts import CorrectionPolicy, CorrectionRequest
from image_correction.editor_projection import UnboundPreservationError
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.knowledge_auto_bundles import AutoReferenceBundle
from image_correction.model_text_contract import (
    FieldWriter,
    ModelTextField,
    PlanTextReading,
    WriterIdentity,
    verify_receipt,
)
from image_correction.model_text_reader import (
    MODEL_TEXT_TEMPLATE_SHA256,
    ModelTextReader,
    ModelTextReadingError,
    current_model_text_session,
)
from image_correction.named_edit_verification import bind_edit_audit_slot
from image_correction.observation_audit import (
    _DEFAULT_PRESERVE,
    EditProposal,
    ObservationVerdict,
    PlacementCode,
    PlacementLimits,
    PlacementProposalEvidence,
    PlacementReply,
    PlacementSession,
    assemble_audit_plan,
    finalize_placements,
    parse_placement_reply,
    placement_proposal_groups,
    render_placement_prompt,
    validate_placement,
)
from image_correction.polarity_authority import user_span_refusal
from image_correction.qwen_client import (
    LocalImageAttachment,
    OwnedRawResponse,
    QwenClient,
    QwenClientError,
    QwenValidatedResult,
)
from image_correction.reader_judges import ReaderIdentity
from image_correction.reference_prompt_compiler import _subject_noun, plan_reference_subject
from image_correction.requirement_ledger import CarrierRow, RequirementLedger
from image_correction.requirement_reconciliation import (
    pending_ids_from_rows,
    replaced_entity_ids,
)
from image_correction.reviewed_placement import PendingPlacementEvidence, PlacementEdit
from image_correction.vlm_prompts import RenderedVlmPrompt, VlmPromptRenderer
from image_correction.vlm_provider_ids import PROVIDER_LOCAL

# Safety-bound: the edit operations that may carry an automatic reference.
MISMATCH_OPERATIONS = frozenset({EditOperationKind.REPLACE, EditOperationKind.ATTRIBUTE})
ABSENT_OPERATIONS = frozenset({EditOperationKind.ADD})
ALWAYS_REFERENCE_OPERATIONS = MISMATCH_OPERATIONS | ABSENT_OPERATIONS
# Protocol-bound system instruction templates of a reference-carrying edit (T3). The
# subject is the only variable part, and it is checked by ``subject_is_safe``.
INSTRUCTION_TEMPLATES: Mapping[EditOperationKind, str] = {
    EditOperationKind.REPLACE: (
        "Replace the {subject} so that it meets the requirements listed for this change."
    ),
    EditOperationKind.ATTRIBUTE: (
        "Change the {subject} so that it meets the requirements listed for this change."
    ),
    EditOperationKind.ADD: (
        "Add the {subject} so that it meets the requirements listed for this change."
    ),
}
# Protocol-bound (C11 round 2, Q3): the instruction of one covering edit that carries the
# references of several affirmed sub-spans of its one ledger requirement. The subjects, in
# source order and joined by ``SUBJECT_JOINER``, are the only variable part, each checked by
# ``subject_is_safe``. Pinned beside the single-subject templates above, which are unchanged.
MULTI_INSTRUCTION_TEMPLATES: Mapping[EditOperationKind, str] = {
    EditOperationKind.REPLACE: (
        "Replace the {subjects} so that they meet the requirements listed for this change."
    ),
    EditOperationKind.ATTRIBUTE: (
        "Change the {subjects} so that they meet the requirements listed for this change."
    ),
    EditOperationKind.ADD: (
        "Add the {subjects} so that they meet the requirements listed for this change."
    ),
}
SUBJECT_JOINER = "; "
# One keyword's ownership of a reference-carrying edit: its ledger requirement and, for a
# sub-span keyword, the sub-span subject (``None``: the plan's ENTITY text).
EditOwner = tuple[str, str | None]
# Safety-bound: only an audited EDIT or no-op plan may gain or change an edit.
_SYNTHESIS_BASES = frozenset({"edit", "unchanged"})
# Protocol-bound evidence texts written into flipped requirements (never editor text).
_MISMATCH_EVIDENCE = "Automatic reference audit: the object differs from its reference."
_ABSENT_EVIDENCE = "Automatic reference audit: the object is not shown."
_DEPENDENT_EVIDENCE = "Depends on an object the automatic reference audit changes."
_COVERAGE_SUFFIX = " Automatic reference synthesis (R3-A3) added an edit."
# Protocol-bound detail codes of a refused synthesis (never exception text).
_PLACEMENT_CALL_FAILED = "placement_call_failed"
_PLACEMENT_SHAPE_UNEXPECTED = "placement_shape_unexpected"
_PLAN_INVALID = "plan_invalid"
_PLAN_NOT_EDITABLE = "plan_not_editable"
_STAGE_CANCELLED = "stage_cancelled"

SynthesisKind = Literal["mismatch", "absent"]


class PlacementTransport(Protocol):
    """One validated placement call (production: a leased Qwen client, one repair)."""

    def __call__(
        self,
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        validator: Callable[[Mapping[str, Any]], PlacementReply],
        expected_schema: Mapping[str, Any],
        extra_call_budget: int,
        timeout_seconds: float,
    ) -> QwenValidatedResult[PlacementReply]: ...


# Set by the stage around its synthesis run in the calling thread and read by the cloud placement
# transport in the same thread (never shared): the Gemini window admits a job by this digest.
PLACEMENT_ORIGINAL_PROMPT_SHA256: ContextVar[str | None] = ContextVar(
    "auto_reference_placement_original_prompt_sha256", default=None
)
# The request policy's cloud permission, set beside the digest; the default refuses (fail closed).
PLACEMENT_ALLOW_CLOUD: ContextVar[bool] = ContextVar(
    "auto_reference_placement_allow_cloud", default=False
)


def qwen_placement_transport(
    client_context: Callable[[], AbstractContextManager[QwenClient]],
    renderer: VlmPromptRenderer,
    *,
    provider_id: str = PROVIDER_LOCAL,
) -> PlacementTransport:
    """Lease one audit client per placement call, as ``QwenAuditService`` places objects.

    Decision 555: with a Claude or Gemini ``provider_id`` the leased client is that provider's
    audit adapter; it makes one counted call (no repair) and is told the call kind.
    """

    def cloud_call(
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        validator: Callable[[Mapping[str, Any]], PlacementReply],
        expected_schema: Mapping[str, Any],
        extra_call_budget: int,
        timeout_seconds: float,
    ) -> QwenValidatedResult[PlacementReply]:
        with client_context() as client:
            result: QwenValidatedResult[PlacementReply] = cast(Any, client).request_validated(
                prompt=prompt,
                images=images,
                owner_run_id=owner_run_id,
                validator=validator,
                expected_schema=dict(expected_schema),
                extra_call_budget=extra_call_budget,
                timeout_seconds=timeout_seconds,
                call_kind="placement",
                original_prompt_sha256=PLACEMENT_ORIGINAL_PROMPT_SHA256.get(),
                allow_cloud=PLACEMENT_ALLOW_CLOUD.get(),
            )
            return result

    if provider_id != PROVIDER_LOCAL:
        return cloud_call

    def call(
        *,
        prompt: RenderedVlmPrompt,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        validator: Callable[[Mapping[str, Any]], PlacementReply],
        expected_schema: Mapping[str, Any],
        extra_call_budget: int,
        timeout_seconds: float,
    ) -> QwenValidatedResult[PlacementReply]:
        with client_context() as client:
            return client.request_validated(
                prompt=prompt,
                images=images,
                owner_run_id=owner_run_id,
                validator=validator,
                repair_renderer=renderer,
                expected_schema=dict(expected_schema),
                extra_call_budget=extra_call_budget,
                timeout_seconds=timeout_seconds,
            )

    return call


@dataclass(frozen=True, slots=True)
class PlacementSupport:
    """Everything absent-object ADD synthesis needs; None keeps it unavailable."""

    limits: PlacementLimits
    transport: PlacementTransport
    source: LocalImageAttachment
    original_prompt: str
    owner_run_id: str
    max_extra_calls: int | None
    writer_provider_id: str | None = None


@dataclass(frozen=True, slots=True)
class PlannedKeyword:
    """The planning-time view of one requested keyword after retrieval and audit."""

    candidate: KeywordCandidate
    resolution: str
    audit_verdict: AuditVerdict
    consistency: ReferenceConsistency = "not_audited"
    # R3-MERGED-VLM: the decision reason the merged concept judgement gave a matched keyword
    # that must not reach the audit or an editor; None leaves the decision to the audit.
    concept_drop: DecisionReason | None = None


@dataclass(frozen=True, slots=True)
class SynthesisSettings:
    """The validated ``correction.references`` trigger and synthesis switches."""

    trigger: str
    synthesize_mismatch_edits: bool
    mismatch_edit_operation: EditOperationKind
    synthesize_absent_add: bool

    def __post_init__(self) -> None:
        if self.trigger not in {"on_vlm_mismatch", "always"}:
            raise ValueError("automatic reference trigger is unsupported")
        if self.mismatch_edit_operation not in MISMATCH_OPERATIONS:
            raise ValueError("a mismatch edit is a replace or attribute edit")
        if type(self.synthesize_mismatch_edits) is not bool or (
            type(self.synthesize_absent_add) is not bool
        ):
            raise ValueError("synthesis switches are booleans")


@dataclass(frozen=True, slots=True)
class PlannedReferences:
    """Final keyword outcomes, the plan to freeze, its change record and placement replies."""

    outcomes: tuple[AutoKeywordOutcome, ...]
    plan: AuditPlan
    synthesis: AutoPlanSynthesis | None
    placement_replies: tuple[OwnedRawResponse, ...] = ()
    placement_proposal: PlacementProposalEvidence | None = None
    placement_prompt: RenderedVlmPrompt | None = None
    model_text_reading: PlanTextReading | None = None


@dataclass(frozen=True, slots=True)
class PlannedPlacementReferences:
    """Path A keyword outcomes, optional rewritten ADD proposal and model-text proof."""

    outcomes: tuple[AutoKeywordOutcome, ...]
    proposal: PendingPlacementEvidence
    model_text_reading: PlanTextReading | None = None


@dataclass(slots=True)
class _Intent:
    keyword: PlannedKeyword
    decision: KeywordDecision
    reason: DecisionReason
    edit_ids: tuple[str, ...] = ()
    synthesize: SynthesisKind | None = None
    detail: str | None = None

    def refuse(self, reason: DecisionReason, detail: str | None = None) -> None:
        self.decision, self.reason, self.edit_ids = "text_only", reason, ()
        self.synthesize, self.detail = None, detail


def covering_edit_ids(
    plan: AuditPlan | PlacementPlanData,
    requirement_id: str,
    operations: frozenset[EditOperationKind],
) -> tuple[str, ...]:
    """Edits of an allowed operation that name the ENTITY requirement id (limit L6)."""

    return tuple(
        edit.id
        for edit in plan.edits
        if edit.operation in operations and requirement_id in edit.requirement_ids
    )


def subject_noun(subject: str) -> str:
    """Preserve the complete model subject using the compiler's NFC binding."""

    return _subject_noun(subject)


def instruction_for(operation: EditOperationKind, subject: str) -> str:
    """The system instruction of a reference-carrying edit (T3)."""

    return INSTRUCTION_TEMPLATES[operation].format(subject=subject_noun(subject))


def keyword_subject(plan: AuditPlan | PlacementPlanData, requirement_id: str) -> str | None:
    return plan_reference_subject(plan.requirements, (requirement_id,))


def edit_subjects(
    plan: AuditPlan | PlacementPlanData,
    owners: Sequence[EditOwner],
    *,
    require_safe: bool = True,
) -> tuple[str, ...] | None:
    """The safe subjects of one reference-carrying edit, or None (refuse).

    Allowlist: every owner names one ledger requirement; a plain keyword owns the edit alone
    (its plan ENTITY text); otherwise each owner is a distinct sub-span subject of it.
    ``require_safe=False`` is the model-text field listing, which never checked subject
    safety (a placement proposal is read, not compiled).
    """

    if not owners or len({ledger_id for ledger_id, _ in owners}) != 1:
        return None
    if any(subject is None for _, subject in owners):
        if len(owners) != 1:
            return None
        found = keyword_subject(plan, owners[0][0])
        subjects: tuple[str, ...] = () if found is None else (found,)
    else:
        subjects = tuple(subject for _, subject in owners if subject is not None)
    if not subjects or len(set(map(subject_noun, subjects))) != len(subjects):
        return None
    if require_safe and not all(subject_is_safe(item) for item in subjects):
        return None
    return subjects


def edit_instruction(operation: EditOperationKind, subjects: Sequence[str]) -> str:
    """The exact system instruction for one subject or several (Q3 templates)."""

    if len(subjects) == 1:
        return instruction_for(operation, subjects[0])
    return MULTI_INSTRUCTION_TEMPLATES[operation].format(
        subjects=SUBJECT_JOINER.join(subject_noun(item) for item in subjects)
    )


def _owner(candidate: KeywordCandidate | AutoKeywordOutcome) -> EditOwner:
    return (candidate.ledger_id, candidate.subject)


def read_plan_texts(
    plan: AuditPlan | PlacementPlanData,
    owners: Mapping[str, Sequence[EditOwner]],
    *,
    model_text_reader: ModelTextReader | None,
    model_writer: ReaderIdentity | None,
    reference_roster: tuple[str, ...],
    model_contributors: Sequence[ReaderIdentity] = (),
) -> PlanTextReading:
    """Run the model-text reader over every editor-bound field of an audit or placement plan."""

    if model_text_reader is None or model_writer is None:
        raise ModelTextReadingError("model_text_reader_unavailable")
    contributors = list(dict.fromkeys(item for item in model_contributors if item != model_writer))
    fields = _plan_text_fields(plan, owners, model_writer)
    fields = tuple(
        ModelTextField(item.path, item.text, item.writer, (), tuple(contributors))
        for item in fields
    )
    receipt = model_text_reader.read(fields, reference_roster)
    session = current_model_text_session()
    session.require_active()
    return PlanTextReading(
        receipt=receipt,
        settings=model_text_reader.settings,
        plan_sha256=canonical_sha256(plan.model_dump(mode="json")),
        max_envelope_bytes=model_text_reader.max_envelope_bytes,
        roster=reference_roster,
        allow_cloud=session.allow_cloud,
        writers=tuple(
            FieldWriter(
                path=item.path,
                provider_id=item.writer.provider_id,
                model_id=item.writer.model_id,
                additional_writers=tuple(
                    WriterIdentity(provider_id=author.provider_id, model_id=author.model_id)
                    for author in item.additional_writers
                ),
            )
            for item in fields
        ),
    )


def _reference_owners(intents: Sequence[_Intent]) -> dict[str, list[EditOwner]]:
    owners: dict[str, list[EditOwner]] = {}
    for item in intents:
        if item.decision == "reference_edit":
            for edit_id in item.edit_ids:
                owners.setdefault(edit_id, []).append(_owner(item.keyword.candidate))
    return owners


def plan_placement_references(
    keywords: Sequence[PlannedKeyword],
    *,
    proposal: PendingPlacementEvidence,
    ledger: RequirementLedger,
    request: CorrectionRequest,
    bundle: AutoReferenceBundle | None,
    settings: SynthesisSettings,
    context: AuditPlanValidationContext,
    has_editor_entries: Callable[[str], bool],
    placement_limits: PlacementLimits | None,
    cancelled: Callable[[], bool] = lambda: False,
    model_text_reader: ModelTextReader | None = None,
    model_writer: ReaderIdentity | None = None,
    reference_roster: tuple[str, ...] = (),
    model_contributors: Sequence[ReaderIdentity] = (),
) -> PlannedPlacementReferences:
    """Bind automatic references to an auditor-planned Path A placement proposal."""

    base_data = PlacementPlanData.validate_payload(proposal.candidate_plan_payload, context=context)
    intents = [
        _intent(
            item,
            plan=base_data,
            ledger=ledger,
            settings=settings,
            bundle=bundle,
            has_entries=has_editor_entries,
            allow_synthesis=False,
        )
        for item in keywords
    ]
    updated_proposal = proposal
    reading_data = base_data
    rewritten_instructions = _resolve_covering_instructions(intents, base_data)
    if rewritten_instructions and cancelled():
        for item in intents:
            if item.reason == "covered_edit" and item.edit_ids:
                item.refuse("instruction_unsupported", _STAGE_CANCELLED)
        rewritten_instructions = {}
    if rewritten_instructions:
        plan_edits = {edit.id: edit for edit in base_data.edits}
        instruction_by_req = {
            requirement_id: instruction
            for edit_id, instruction in rewritten_instructions.items()
            for requirement_id in plan_edits[edit_id].requirement_ids
        }
        updated_edits = tuple(
            entry.model_copy(
                update={"instruction": instruction_by_req[ledger.requirements[entry.index].id]}
            )
            if ledger.requirements[entry.index].id in instruction_by_req
            else entry
            for entry in proposal.edits
        )
        candidate = _reassemble_pending_placement(
            proposal=proposal,
            updated_edits=updated_edits,
            ledger=ledger,
            request=request,
            limits=placement_limits,
            rewritten_instructions=rewritten_instructions,
        )
        if candidate is None:
            for item in intents:
                if item.reason == "covered_edit" and item.edit_ids:
                    item.refuse("instruction_unsupported", _PLAN_INVALID)
        else:
            rewritten_data = PlacementPlanData.validate_payload(candidate, context=context)
            if not _prompt_texts_safe(rewritten_data, intents):
                for item in intents:
                    if item.decision == "reference_edit":
                        item.refuse("prompt_names_image")
            else:
                updated_proposal = proposal.model_copy(
                    update={"edits": updated_edits, "candidate_plan_payload": candidate}
                )
                reading_data = rewritten_data
    reading: PlanTextReading | None = None
    if any(item.decision == "reference_edit" for item in intents):
        owners = _reference_owners(intents)
        try:
            reading = read_plan_texts(
                reading_data,
                owners,
                model_text_reader=model_text_reader,
                model_writer=model_writer,
                reference_roster=reference_roster,
                model_contributors=model_contributors,
            )
        except (ModelTextReadingError, ValueError) as error:
            for item in intents:
                if item.decision == "reference_edit":
                    item.refuse(
                        "prompt_names_image",
                        error.code
                        if isinstance(error, ModelTextReadingError)
                        else "model_text_reading_invalid",
                    )
            updated_proposal = proposal
            reading = None
    return PlannedPlacementReferences(
        outcomes=tuple(_outcome(item) for item in intents),
        proposal=updated_proposal,
        model_text_reading=reading,
    )


def _reassemble_pending_placement(
    *,
    proposal: PendingPlacementEvidence,
    updated_edits: tuple[PlacementEdit, ...],
    ledger: RequirementLedger,
    request: CorrectionRequest,
    limits: PlacementLimits | None,
    rewritten_instructions: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    if len(proposal.observations) != len(ledger.requirements):
        return None
    if limits is None:
        if not rewritten_instructions:
            return dict(proposal.candidate_plan_payload)
        raw_edits = proposal.candidate_plan_payload.get("edits")
        if not isinstance(raw_edits, list):
            return None
        payload = dict(proposal.candidate_plan_payload)
        new_edits: list[Any] = []
        for edit in raw_edits:
            if (
                isinstance(edit, Mapping)
                and isinstance(edit_id := edit.get("id"), str)
                and edit_id in rewritten_instructions
            ):
                new_edits.append({**edit, "change_instruction": rewritten_instructions[edit_id]})
            else:
                new_edits.append(edit)
        payload["edits"] = new_edits
        return payload
    verdicts = tuple(
        ObservationVerdict(item.status, item.observation_type, item.evidence)
        for item in proposal.observations
    )
    proposals_map = {
        item.index: EditProposal(
            item.scope,
            item.target,
            item.operation,
            item.instruction,
            selection=item.selection,
        )
        for item in updated_edits
    }
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals_map,
        policy=request.policy,
        limits=limits,
    )
    if not grouped.groups or grouped.failures:
        return None
    try:
        count_verdicts = proposal.count_verdicts(request, ledger)
    except ValueError:
        return None
    session = PlacementSession(
        ledger=ledger,
        plan=grouped,
        limits=limits,
        original_prompt=request.original_prompt,
        count_verdicts=count_verdicts,
    )
    pending = list(proposal.reply_payloads)
    while (call := session.next_call()) is not None:
        if not pending:
            return None
        try:
            parsed = session.parse(call, pending.pop(0))
        except (ValidationError, ValueError, TypeError):
            return None
        session.record(call, parsed)
    if pending:
        return None
    outcome = session.outcome()
    if outcome.failures or len(outcome.accepted()) != len(grouped.groups):
        return None
    return assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals_map,
        placements=outcome,
        original_prompt=request.original_prompt,
        count_verdicts=count_verdicts,
    )


def plan_reference_edits(
    keywords: Sequence[PlannedKeyword],
    *,
    plan: AuditPlan,
    ledger: RequirementLedger,
    bundle: AutoReferenceBundle | None,
    settings: SynthesisSettings,
    context: AuditPlanValidationContext,
    policy: CorrectionPolicy,
    has_editor_entries: Callable[[str], bool],
    placement: PlacementSupport | None,
    cancelled: Callable[[], bool] = lambda: False,
    model_text_reader: ModelTextReader | None = None,
    model_writer: ReaderIdentity | None = None,
    reference_roster: tuple[str, ...] = (),
    model_contributors: tuple[ReaderIdentity, ...] = (),
) -> PlannedReferences:
    """Decide every keyword (D13 revised), synthesize edits and compose instructions."""

    intents = [
        _intent(
            item,
            plan=plan,
            ledger=ledger,
            settings=settings,
            bundle=bundle,
            has_entries=has_editor_entries,
        )
        for item in keywords
    ]
    changes = _Changes(plan.model_dump(mode="json"))
    replies: list[OwnedRawResponse] = []
    proposal: PlacementProposalEvidence | None = None
    placement_prompt: RenderedVlmPrompt | None = None
    if any(item.decision == "reference_edit" for item in intents):
        blocked = (
            _PLAN_NOT_EDITABLE
            if plan.recommendation.value not in _SYNTHESIS_BASES
            else _STAGE_CANCELLED
            if cancelled()
            else None
        )
        if blocked is not None:
            for item in intents:
                if item.reason == "covered_edit":
                    item.refuse("instruction_unsupported", blocked)
                elif item.reason == "synthesized_edit":
                    item.refuse("synthesis_refused", blocked)
        else:
            _rewrite_covering(intents, plan, changes)
            for item in intents:
                if item.synthesize == "mismatch":
                    _synthesize_mismatch(item, plan, changes, settings.mismatch_edit_operation)
            absent = [item for item in intents if item.synthesize == "absent"]
            if len(absent) > 1:
                # Safety-bound I1 of placement: one audit places one object.
                for item in absent:
                    item.refuse("placement_rejected", PlacementCode.TARGET_AMBIGUOUS.value)
            elif absent:
                received, proposal, placement_prompt = _synthesize_absent(
                    absent[0], plan, ledger, changes, policy, placement, cancelled
                )
                replies.extend(received)
    final_plan: AuditPlan = plan
    record: AutoPlanSynthesis | None = None
    if changes.changed:
        try:
            changes.finish()
        except UnboundPreservationError:
            candidate = None
        else:
            candidate = _validated(changes.payload, context)
        if candidate is not None:
            record = changes.record(plan, candidate)
            if record is not None:
                final_plan = candidate
    if final_plan is plan:
        _refuse_changed(intents, changes.rewritten, _PLAN_INVALID)
        record = None
    if (
        proposal is None
        and any(item.decision == "reference_edit" for item in intents)
        and not _prompt_texts_safe(final_plan, intents)
    ):
        # T3: any doubt keeps every automatic reference out of the call.
        for item in intents:
            if item.decision == "reference_edit":
                item.refuse("prompt_names_image")
        final_plan, record = plan, None
    reading: PlanTextReading | None = None
    if any(item.decision == "reference_edit" for item in intents):
        reading_plan = (
            final_plan
            if proposal is None
            else PlacementPlanData.validate_payload(
                proposal.candidate_plan_payload, context=context
            )
        )
        owners = _reference_owners(intents)
        try:
            contributors = list(model_contributors)
            if replies:
                if placement is None or not placement.writer_provider_id:
                    raise ModelTextReadingError("model_text_writer_unverified")
                for reply in replies:
                    if not reply.model_identity:
                        raise ModelTextReadingError("model_text_writer_unverified")
                    contributors.append(
                        ReaderIdentity(placement.writer_provider_id, reply.model_identity)
                    )
            reading = read_plan_texts(
                reading_plan,
                owners,
                model_text_reader=model_text_reader,
                model_writer=model_writer,
                reference_roster=reference_roster,
                model_contributors=contributors,
            )
        except (ModelTextReadingError, ValueError) as error:
            for item in intents:
                if item.decision == "reference_edit":
                    item.refuse(
                        "prompt_names_image",
                        error.code
                        if isinstance(error, ModelTextReadingError)
                        else "model_text_reading_invalid",
                    )
            final_plan, record, proposal = plan, None, None
    return PlannedReferences(
        outcomes=tuple(_outcome(item) for item in intents),
        plan=final_plan,
        synthesis=record,
        placement_replies=tuple(replies),
        placement_proposal=proposal,
        placement_prompt=placement_prompt,
        model_text_reading=reading,
    )


def _intent(
    item: PlannedKeyword,
    *,
    plan: AuditPlan | PlacementPlanData,
    ledger: RequirementLedger,
    settings: SynthesisSettings,
    bundle: AutoReferenceBundle | None,
    has_entries: Callable[[str], bool],
    allow_synthesis: bool = True,
) -> _Intent:
    candidate = item.candidate
    # Covering edits name the ledger requirement; bundle entries use the keyword key (C11 r2).
    requirement_id = candidate.ledger_id
    if candidate.status == "query_unsupported":
        return _Intent(item, "text_only", "query_unsupported")
    if candidate.status == "keyword_limit_exceeded":
        return _Intent(item, "text_only", "keyword_limit_exceeded")
    if item.resolution == "retrieval_unavailable":
        return _Intent(item, "text_only", "retrieval_unavailable")
    if item.resolution == "no_match_above_threshold":
        return _Intent(item, "no_reference", "no_match_above_threshold")
    if item.concept_drop is not None:
        # The merged step dropped this reference (not wanted, unavailable, unbound or ambiguous).
        return _Intent(
            item,
            "no_reference" if item.concept_drop == "concept_not_wanted" else "text_only",
            item.concept_drop,
        )
    if item.consistency == "contradicts":
        # T2: a reference that contradicts the keyword or a stated attribute is dropped.
        return _Intent(item, "no_reference", "reference_contradicts_prompt")
    verdict = item.audit_verdict
    if item.consistency != "consistent" or verdict not in {"matches", "mismatch", "absent"}:
        return _Intent(item, "text_only", "audit_unsupported")
    intent: _Intent
    covered = covering_edit_ids(plan, requirement_id, ALWAYS_REFERENCE_OPERATIONS)
    if settings.trigger == "always" and covered:
        intent = _Intent(item, "reference_edit", "covered_edit", covered)
    elif verdict == "matches":
        return _Intent(item, "no_reference", "audit_matches")
    else:
        operations = MISMATCH_OPERATIONS if verdict == "mismatch" else ABSENT_OPERATIONS
        edit_ids = covering_edit_ids(plan, requirement_id, operations)
        enabled = (
            settings.synthesize_mismatch_edits
            if verdict == "mismatch"
            else settings.synthesize_absent_add
        )
        if edit_ids:
            intent = _Intent(item, "reference_edit", "covered_edit", edit_ids)
        elif allow_synthesis and enabled and candidate.subject is None:
            kind: SynthesisKind = "mismatch" if verdict == "mismatch" else "absent"
            intent = _Intent(item, "reference_edit", "synthesized_edit", (), kind)
        else:
            # A sub-span has no plan requirement of its own to scope a synthesized edit (Q3).
            return _Intent(item, "text_only", "edit_unplanned")
    if bundle is None or not has_entries(candidate.requirement_id):
        intent.refuse("no_editor_reference")
    elif candidate.subject is not None:
        # Q2: the sub-span's own prompt text; its proof is the recorded split and re-judge
        # ``affirmed``, which the evidence validator binds (the parent span is mixed).
        if not subject_is_safe(candidate.subject):
            intent.refuse("subject_unsupported")
    elif not subject_is_safe(keyword_subject(plan, requirement_id)) or _user_span_unproven(
        ledger, requirement_id
    ):
        intent.refuse("subject_unsupported")
    return intent


def _user_span_unproven(ledger: RequirementLedger, requirement_id: str) -> bool:
    """True unless a planner item spans the ENTITY's text as a plain noun phrase (G4a, 589)."""

    entity = next((item for item in ledger.requirements if item.id == requirement_id), None)
    return entity is None or user_span_refusal(ledger, entity) is not None


def _refuse_changed(intents: Sequence[_Intent], rewritten: set[str], detail: str) -> None:
    for item in intents:
        if item.reason == "synthesized_edit":
            item.refuse("synthesis_refused", detail)
        elif item.reason == "covered_edit" and set(item.edit_ids) & rewritten:
            item.refuse("instruction_unsupported", detail)


def _preserve_list(payload: Mapping[str, Any]) -> dict[str, list[str]]:
    """Satisfied non-NEGATIVE requirement texts, as ``preservation_goals`` derives them.

    The same rule as plan assembly: omit pending rows, edit-bound negative targets and the
    source entities explicitly bound to admitted replacements.
    """

    rows = payload["requirements"]
    statuses = {item["id"]: RequirementStatus(item["status"]) for item in rows}
    pending = pending_ids_from_rows(
        ((item["id"], RequirementKind(item["kind"]), tuple(item["depends_on"])) for item in rows),
        statuses,
        {key for key, status in statuses.items() if status is RequirementStatus.VIOLATED},
    )
    replaced = replaced_entity_ids(
        (
            (
                CarrierRow(
                    item["id"],
                    RequirementKind(item["kind"]),
                    item["source"].get("start"),
                    item["source"].get("end"),
                    tuple(item["depends_on"]),
                    item.get("requested_edit", False),
                    item.get("negative_target"),
                ),
                statuses[item["id"]],
            )
            for item in rows
        ),
        {key for edit in payload["edits"] for key in edit["requirement_ids"]},
        edit_job=payload.get("edit_job") == "edit-v1",
    ) | {
        source
        for edit in payload["edits"]
        if (source := edit.get("replacement_source_id")) is not None
    }
    goals: dict[str, list[str]] = {}
    for item in rows:
        if (
            statuses[item["id"]] is RequirementStatus.SATISFIED
            and item["kind"] != RequirementKind.NEGATIVE.value
            and item["id"] not in pending
            and item["id"] not in replaced
        ):
            goals.setdefault(item["text"], []).append(item["id"])
    return goals or {_DEFAULT_PRESERVE: []}


def _preservation_fields(edit: Mapping[str, Any]) -> dict[str, Any]:
    return {
        field: edit[field]
        for field in ("preserve_content", "preserve_requirement_ids")
        if field in edit
    }


def _bound_fields(goals: dict[str, list[str]]) -> dict[str, Any]:
    return {"preserve_content": list(goals), "preserve_requirement_ids": list(goals.values())}


def _filtered_preserve(edit: Mapping[str, Any], changed: set[str]) -> dict[str, Any]:
    """A planner edit never keeps unchanged what a synthesized edit now changes."""
    if not changed:
        return _preservation_fields(edit)
    if (groups := edit.get("preserve_requirement_ids")) is None:
        raise UnboundPreservationError("synthesis preservation provenance is unbound")
    kept = {}
    for text, ids in zip(edit["preserve_content"], groups, strict=True):
        remaining = [identifier for identifier in ids if identifier not in changed]
        if not ids or remaining:
            kept[text] = remaining
    return _bound_fields(kept or {_DEFAULT_PRESERVE: []})


def _with_suffix(notes: str) -> str:
    return notes if notes.endswith(_COVERAGE_SUFFIX) else notes + _COVERAGE_SUFFIX


class _Changes:
    """Edits to the plan payload, recorded so the bundle validator can reverse them."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.flipped: dict[str, dict[str, Any]] = {}
        self.instructions: dict[str, str] = {}
        self.preserves: dict[str, dict[str, Any]] = {}
        self.rewritten: set[str] = set()
        self.synthesized: list[AutoSynthesizedEdit] = []

    @property
    def changed(self) -> bool:
        return bool(self.flipped or self.instructions or self.synthesized)

    def requirement(self, requirement_id: str) -> dict[str, Any]:
        for item in self.payload["requirements"]:
            if item["id"] == requirement_id:
                return item  # type: ignore[no-any-return]
        raise KeyError(requirement_id)

    def edit(self, edit_id: str) -> dict[str, Any]:
        for item in self.payload["edits"]:
            if item["id"] == edit_id:
                return item  # type: ignore[no-any-return]
        raise KeyError(edit_id)

    def ids(self) -> set[str]:
        return {
            item["id"]
            for key in ("requirements", "entities", "regions", "edits")
            for item in self.payload[key]
        }

    def rewrite_instruction(self, edit_id: str, text: str) -> None:
        edit = self.edit(edit_id)
        if edit["change_instruction"] == text:
            return
        self.instructions.setdefault(edit_id, edit["change_instruction"])
        self.rewritten.add(edit_id)
        edit["change_instruction"] = text

    def flip(self, requirement_id: str, observation: ObservationType, evidence: str) -> None:
        item = self.requirement(requirement_id)
        if item["status"] != RequirementStatus.SATISFIED.value:
            raise ValueError("only a satisfied requirement is flipped")
        self.flipped[requirement_id] = {
            "observation_type": item["observation_type"],
            "evidence": item["evidence"],
        }
        item["status"] = RequirementStatus.VIOLATED.value
        item["observation_type"] = observation.value
        item["evidence"] = evidence

    def finish(self) -> None:
        """Settle preservation once every edit exists (deterministic, see verification)."""

        changed = set(self.flipped)
        synthesized = {item.edit_id for item in self.synthesized}
        preserve = _bound_fields(_preserve_list(self.payload))
        for edit in self.payload["edits"]:
            if edit["id"] in synthesized:
                edit.update(preserve)
                continue
            before = _preservation_fields(edit)
            kept = _filtered_preserve(edit, changed)
            if kept != before:
                self.preserves[edit["id"]] = before
                edit.update(kept)
        if self.synthesized:
            self.payload["recommendation"] = "edit"
            self.payload["coverage_notes"] = _with_suffix(self.payload["coverage_notes"])

    def record(self, base: AuditPlan, final: AuditPlan) -> AutoPlanSynthesis | None:
        restored = dict.fromkeys((*self.instructions, *self.preserves))
        try:
            return AutoPlanSynthesis(
                base_plan_sha256=canonical_plan_sha256(base),
                final_plan_sha256=canonical_plan_sha256(final),
                base_recommendation=base.recommendation.value,  # type: ignore[arg-type]
                base_coverage_notes=base.coverage_notes,
                requirement_restores=tuple(
                    AutoRequirementRestore(
                        requirement_id=requirement_id,
                        status="satisfied",
                        observation_type=values["observation_type"],
                        evidence=values["evidence"],
                    )
                    for requirement_id, values in self.flipped.items()
                ),
                edit_restores=tuple(
                    AutoEditRestore(
                        edit_id=edit_id,
                        change_instruction=self.instructions.get(edit_id),
                        **self.preserves.get(edit_id, {}),
                    )
                    for edit_id in restored
                ),
                rewritten_edit_ids=tuple(sorted(self.rewritten)),
                synthesized_edits=tuple(self.synthesized),
            )
        except ValidationError:
            return None


def _resolve_covering_instructions(
    intents: Sequence[_Intent], plan: AuditPlan | PlacementPlanData
) -> dict[str, str]:
    """Resolve T3 template instructions for covered edits, refusing invalid scope/subject."""

    owners: dict[str, list[_Intent]] = {}
    for item in intents:
        if item.reason == "covered_edit":
            for edit_id in item.edit_ids:
                owners.setdefault(edit_id, []).append(item)
    edits = {edit.id: edit for edit in plan.edits}
    refused: list[_Intent] = []
    for edit_id, items in owners.items():
        requirement_id = items[0].keyword.candidate.ledger_id
        scope = _closure(plan, requirement_id) | {requirement_id}
        if (
            len(items) != 1
            and edit_subjects(plan, [_owner(item.keyword.candidate) for item in items]) is None
        ) or not set(edits[edit_id].requirement_ids) <= scope:
            # One edit, one ledger requirement: an edit that also changes another object or
            # an unrelated requirement has no single truthful system instruction. Several
            # owners are only the distinct sub-spans of that one requirement (C11 round 2).
            refused.extend(items)
    for item in refused:
        item.refuse("instruction_unsupported", "edit_scope_wider_than_keyword")
    composed: dict[str, list[_Intent]] = {}
    for item in intents:
        if item.reason == "covered_edit":
            for edit_id in item.edit_ids:
                composed.setdefault(edit_id, []).append(item)
    instructions: dict[str, str] = {}
    for edit_id, items in composed.items():
        subjects = edit_subjects(plan, [_owner(item.keyword.candidate) for item in items])
        if subjects is None:
            for item in items:
                item.refuse("subject_unsupported")
            continue
        instructions[edit_id] = edit_instruction(edits[edit_id].operation, subjects)
    return instructions


def _rewrite_covering(intents: Sequence[_Intent], plan: AuditPlan, changes: _Changes) -> None:
    """Compose the instruction of every covering edit that will carry a reference (T3)."""

    for edit_id, instruction in _resolve_covering_instructions(intents, plan).items():
        changes.rewrite_instruction(edit_id, instruction)


def _closure(plan: AuditPlan | PlacementPlanData, requirement_id: str) -> set[str]:
    """Every requirement that depends on ``requirement_id``, transitively."""

    closure: set[str] = set()
    frontier = {requirement_id}
    while frontier:
        found = {
            item.id
            for item in plan.requirements
            if frontier.intersection(item.depends_on) and item.id not in closure
        }
        closure |= found
        frontier = found
    closure.discard(requirement_id)
    return closure


def _eligible(item: _Intent, plan: AuditPlan, changes: _Changes) -> tuple[str, ...] | str:
    """The requirement ids to flip (ENTITY first), or a refusal detail code.

    A dependent may also depend on another object (a relation such as "on the table"):
    that object stays satisfied and unedited, and the placement or edit keeps it.
    """

    requirement_id = item.keyword.candidate.requirement_id
    by_id = {entry.id: entry for entry in plan.requirements}
    entity = by_id.get(requirement_id)
    if entity is None or entity.kind is not RequirementKind.ENTITY:
        return "entity_not_in_plan"
    members = {requirement_id, *_closure(plan, requirement_id)}
    if any(by_id[member].status is not RequirementStatus.SATISFIED for member in members):
        return "requirement_not_satisfied"
    if any(by_id[member].kind is RequirementKind.NEGATIVE for member in members):
        return "negative_dependent"
    if any(members.intersection(edit.requirement_ids) for edit in plan.edits):
        return "requirement_already_edited"
    if any(member in changes.flipped for member in members):
        return "requirement_already_synthesized"
    order = [
        entry.id
        for entry in plan.requirements
        if entry.id in members and entry.id != requirement_id
    ]
    return (requirement_id, *order)


def _synthesize_mismatch(
    item: _Intent, plan: AuditPlan, changes: _Changes, operation: EditOperationKind
) -> None:
    eligible = _eligible(item, plan, changes)
    if isinstance(eligible, str):
        item.refuse("synthesis_refused", eligible)
        return
    keyword_id = item.keyword.candidate.keyword_id.lower()
    entity_id = f"entity_autoref_{keyword_id}"
    region_id = f"region_autoref_{keyword_id}"
    edit_id = f"edit_autoref_{keyword_id}"
    if {entity_id, region_id, edit_id} & changes.ids():
        item.refuse("synthesis_refused", "identifier_taken")
        return
    subject = keyword_subject(plan, eligible[0])
    if subject is None:
        item.refuse("subject_unsupported")
        return
    for position, requirement_id in enumerate(eligible):
        changes.flip(
            requirement_id,
            ObservationType.VISIBLE,
            _MISMATCH_EVIDENCE if position == 0 else _DEPENDENT_EVIDENCE,
        )
    payload = changes.payload
    payload["entities"].append(_mismatch_entity(entity_id, subject))
    payload["regions"].append(_mismatch_region(region_id, entity_id, subject))
    payload["edits"].append(
        {
            "id": edit_id,
            "requirement_ids": list(eligible),
            "operation": operation.value,
            "target_entity_ids": [entity_id],
            "region_ids": [region_id],
            "reference_ids": [],
            "change_instruction": instruction_for(operation, subject),
            # Settled by ``_Changes.finish`` once every edit exists.
            "preserve_content": [_DEFAULT_PRESERVE],
        }
    )
    changes.synthesized.append(
        AutoSynthesizedEdit(
            keyword_id=item.keyword.candidate.keyword_id,
            requirement_id=eligible[0],
            edit_id=edit_id,
            operation=operation.value,  # type: ignore[arg-type]
            requirement_ids=eligible,
            entity_ids=(entity_id,),
            region_ids=(region_id,),
        )
    )
    item.edit_ids, item.synthesize = (edit_id,), None


def _mismatch_entity(entity_id: str, subject: str) -> dict[str, Any]:
    return {
        "id": entity_id,
        "description": subject_noun(subject),
        "visibility": "visible",
        "box_xyxy_norm": None,
    }


def _mismatch_region(region_id: str, entity_id: str, subject: str) -> dict[str, Any]:
    noun = subject_noun(subject)
    return {
        "id": region_id,
        "kind": RegionKind.EXISTING.value,
        "target_entity_ids": [entity_id],
        "sam_text": noun,
        "selection": "all",
        "selector_box_xyxy_norm": None,
        "parent_region_id": None,
        "box_xyxy_norm": None,
        "purpose": f"Visible {noun} selected for the edit.",
    }


def _synthesize_absent(
    item: _Intent,
    plan: AuditPlan,
    ledger: RequirementLedger,
    changes: _Changes,
    policy: CorrectionPolicy,
    placement: PlacementSupport | None,
    cancelled: Callable[[], bool],
) -> tuple[
    tuple[OwnedRawResponse, ...], PlacementProposalEvidence | None, RenderedVlmPrompt | None
]:
    """Publishable data only: one ADD, no autonomous permission or plan mutation."""

    if policy.placement_approval != "review_required":
        # Decision 148/180a: approved_scope spends no placement call.
        item.refuse("placement_not_permitted", PlacementCode.NOT_PERMITTED.value)
        return (), None, None
    if placement is None:
        item.refuse("placement_not_permitted", PlacementCode.NOT_CONFIGURED.value)
        return (), None, None
    if plan.edits or changes.changed:
        # F4 authority can authorize exactly one ADD, never a mixed edit plan.
        item.refuse("placement_rejected", PlacementCode.LIMIT_EXCEEDED.value)
        return (), None, None
    eligible = _eligible(item, plan, changes)
    if isinstance(eligible, str):
        item.refuse("synthesis_refused", eligible)
        return (), None, None
    keyword_id = item.keyword.candidate.keyword_id.lower()
    prefixes = (
        f"edit_autoref_{keyword_id}",
        f"entity_autoref_{keyword_id}",
        f"entity_autoref_host_{keyword_id}",
        f"region_autoref_{keyword_id}",
        f"region_autoref_host_{keyword_id}",
        f"region_autoref_place_{keyword_id}_",
    )
    if any(identifier.startswith(prefixes) for identifier in changes.ids()):
        item.refuse("synthesis_refused", "identifier_taken")
        return (), None, None
    subject = keyword_subject(plan, eligible[0])
    if subject is None:
        item.refuse("subject_unsupported")
        return (), None, None
    if [entry.id for entry in ledger.requirements] != [
        entry["id"] for entry in changes.payload["requirements"]
    ]:
        item.refuse("synthesis_refused", "plan_ledger_mismatch")
        return (), None, None
    # Work on a copy; the parent plan stays intact even when F4 accepts the child.
    trial = _Changes(json.loads(json.dumps(changes.payload)))
    trial.flipped = dict(changes.flipped)
    for position, requirement_id in enumerate(eligible):
        trial.flip(
            requirement_id,
            ObservationType.NOT_OBSERVED,
            _ABSENT_EVIDENCE if position == 0 else _DEPENDENT_EVIDENCE,
        )
    verdicts = tuple(
        ObservationVerdict(
            RequirementStatus(entry["status"]),
            ObservationType(entry["observation_type"]),
            entry["evidence"],
        )
        for entry in trial.payload["requirements"]
    )
    proposals = _placement_proposals(ledger, trial.payload, set(eligible), subject)
    if proposals is None:
        item.refuse("synthesis_refused", "violated_requirement_unplanned")
        return (), None, None
    limits = placement.limits
    grouped = placement_proposal_groups(
        ledger=ledger, verdicts=verdicts, proposals=proposals, policy=policy, limits=limits
    )
    flipped_indices = {
        index for index, entry in enumerate(ledger.requirements) if entry.id in eligible
    }
    if len(grouped.groups) != 1 or set(grouped.groups[0].indices) != flipped_indices:
        code = next(
            (
                grouped.failures[index]
                for index in sorted(flipped_indices)
                if index in grouped.failures
            ),
            PlacementCode.NOT_ATTEMPTED,
        )
        item.refuse("placement_rejected", code.value)
        return (), None, None
    group = grouped.groups[0]
    if cancelled():
        item.refuse("placement_rejected", PlacementCode.NOT_ATTEMPTED.value)
        return (), None, None
    prompt, schema = render_placement_prompt(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        group=group,
        limits=limits,
        original_prompt=placement.original_prompt,
        source=placement.source.manifest,
    )
    captured: Mapping[str, Any] | None = None

    def capture(payload: Mapping[str, Any]) -> PlacementReply:
        nonlocal captured
        reply = parse_placement_reply(ledger, group, limits, payload)
        captured = json.loads(json.dumps(payload))
        return reply

    try:
        with bind_edit_audit_slot(2):
            placed = placement.transport(
                prompt=prompt,
                images=(placement.source,),
                owner_run_id=placement.owner_run_id,
                validator=capture,
                expected_schema=schema,
                # The request policy may lower, never raise, the configured repairs;
                # None is no limit.
                extra_call_budget=(
                    limits.max_schema_repairs
                    if placement.max_extra_calls is None
                    else min(limits.max_schema_repairs, placement.max_extra_calls)
                ),
                timeout_seconds=limits.request_timeout_seconds,
            )
    except QwenClientError as error:
        # The audit service routes a refused reply to review; so does this stage, and
        # every reply the client received stays evidence (T9).
        received = tuple(
            entry for entry in error.raw_responses if isinstance(entry, OwnedRawResponse)
        )
        detail = (
            PlacementCode.RESPONSE_INVALID.value
            if error.code in _PLACEMENT_REPLY_FAILURES
            else _PLACEMENT_CALL_FAILED
        )
        item.refuse("placement_rejected", detail)
        return received, None, None
    except Exception:
        # A lease or transport failure: the keyword is capped, never silently dropped.
        item.refuse("placement_rejected", _PLACEMENT_CALL_FAILED)
        return (), None, None
    received = tuple(entry for entry in placed.raw_responses if isinstance(entry, OwnedRawResponse))
    if cancelled():
        item.refuse("placement_rejected", PlacementCode.NOT_ATTEMPTED.value)
        return received, None, None
    decision = validate_placement(
        ledger, group, placed.value, limits, original_prompt=placement.original_prompt
    )
    outcome = finalize_placements(
        grouped, (decision,), limits, original_prompt=placement.original_prompt
    )
    accepted = outcome.accepted()
    if len(accepted) != 1 or not received:
        item.refuse(
            "placement_rejected",
            (decision.code or PlacementCode.RESPONSE_INVALID).value,
        )
        return received, None, None
    candidate = assemble_audit_plan(
        ledger=ledger,
        verdicts=verdicts,
        proposals=proposals,
        placements=outcome,
    )
    try:
        data = PlacementPlanData.validate_payload(
            candidate,
            context=AuditPlanValidationContext(
                original_prompt=placement.original_prompt, policy=policy
            ),
        )
    except ValueError:
        item.refuse("placement_rejected", _PLACEMENT_SHAPE_UNEXPECTED)
        return received, None, None
    item.edit_ids, item.synthesize, item.reason = (data.edits[0].id,), None, "covered_edit"
    if captured is None or not _prompt_texts_safe(data, (item,)):
        item.refuse("prompt_names_image")
        return received, None, None
    return (
        received,
        PlacementProposalEvidence(verdicts, proposals, (captured,), candidate),
        prompt,
    )


def _placement_proposals(
    ledger: RequirementLedger,
    payload: Mapping[str, Any],
    added: set[str],
    subject: str,
) -> dict[int, EditProposal] | None:
    """Proposals for every violated requirement: the added object, and planned edits."""

    template = instruction_for(EditOperationKind.ADD, subject)
    edits = list(payload["edits"])
    entities = {entity["id"]: entity for entity in payload["entities"]}
    regions = {region["id"]: region for region in payload["regions"]}
    statuses = {entry["id"]: entry["status"] for entry in payload["requirements"]}
    proposals: dict[int, EditProposal] = {}
    for index, requirement in enumerate(ledger.requirements):
        if statuses[requirement.id] != RequirementStatus.VIOLATED.value:
            continue
        if requirement.id in added:
            proposals[index] = EditProposal(
                scope="add_missing_object",
                target=subject_noun(subject),
                operation=EditOperationKind.ADD,
                instruction=template,
            )
            continue
        edit = next((entry for entry in edits if requirement.id in entry["requirement_ids"]), None)
        if edit is None:
            return None
        operation = EditOperationKind(edit["operation"])
        if operation is EditOperationKind.GLOBAL:
            proposals[index] = EditProposal(
                scope="whole_image",
                target="",
                operation=operation,
                instruction=edit["change_instruction"],
            )
            continue
        targets = [entities[entity_id]["description"] for entity_id in edit["target_entity_ids"]]
        region = regions.get(edit["region_ids"][0]) if edit["region_ids"] else None
        raw_selection = None if region is None else region.get("selection")
        selection = (
            RegionSelection(raw_selection)
            if raw_selection in {RegionSelection.ONE.value, RegionSelection.ALL.value}
            else None
        )
        proposals[index] = EditProposal(
            scope="existing_object",
            target=targets[0] if targets else subject_noun(subject),
            operation=operation,
            instruction=edit["change_instruction"],
            selection=selection,
        )
    return proposals


def _validated(payload: Mapping[str, Any], context: AuditPlanValidationContext) -> AuditPlan | None:
    try:
        return AuditPlan.validate_payload(payload, context=context)
    except (ValidationError, ValueError):
        return None


def _prompt_texts_safe(plan: AuditPlan | PlacementPlanData, intents: Sequence[_Intent]) -> bool:
    """T3: every editor-bound plan text other than a system template is checked."""

    owners: dict[str, list[EditOwner]] = {}
    for item in intents:
        if item.decision == "reference_edit":
            for edit_id in item.edit_ids:
                owners.setdefault(edit_id, []).append(_owner(item.keyword.candidate))
    return _plan_texts_safe(plan, owners)


def _plan_texts_safe(
    plan: AuditPlan | PlacementPlanData, owners: Mapping[str, Sequence[EditOwner]]
) -> bool:
    """Each owned edit has one safe subject and its exact template; all else is checked.

    ``owners`` maps a reference-carrying edit id to the keywords that own it; anything but
    one plain owner or the distinct sub-spans of one ledger requirement fails.
    """

    subjects: dict[str, tuple[str, ...]] = {}
    for edit_id, owned in owners.items():
        found = edit_subjects(plan, owned)
        if found is None:
            return False
        subjects[edit_id] = found
    texts: list[str] = [item.text for item in plan.requirements]
    for edit in plan.edits:
        if edit.id in subjects:
            if edit.change_instruction != edit_instruction(edit.operation, subjects[edit.id]):
                return False
        else:
            texts.append(edit.change_instruction)
        texts.extend(text for text in edit.preserve_content if text != _DEFAULT_PRESERVE)
    if set(subjects) - {edit.id for edit in plan.edits}:
        return False
    for region in plan.regions:
        texts.append(region.purpose)
    return all(free_text_is_safe(text) for text in texts)


def _plan_text_fields(
    plan: AuditPlan | PlacementPlanData,
    owners: Mapping[str, Sequence[EditOwner]],
    writer: ReaderIdentity,
) -> tuple[ModelTextField, ...]:
    """Give the model every editor-bound text without parsing prose templates."""
    texts: list[tuple[str, str]] = []
    for index, item in enumerate(plan.requirements):
        texts.extend(
            (
                (f"requirements[{index}].text", item.text),
                (f"requirements[{index}].evidence", item.evidence),
            )
        )
    for index, entity in enumerate(plan.entities):
        texts.append((f"entities[{index}].description", entity.description))
    for index, decision in enumerate(plan.knowledge_decisions):
        texts.append((f"knowledge_decisions[{index}].reason", decision.reason))
    for index, edit in enumerate(plan.edits):
        if edit.id in owners:
            subjects = edit_subjects(plan, owners[edit.id], require_safe=False)
            if (
                subjects is None
                or edit.operation not in INSTRUCTION_TEMPLATES
                or edit.change_instruction != edit_instruction(edit.operation, subjects)
            ):
                raise ValueError("reference instruction is not its exact system template")
            if len(subjects) == 1:
                # The single-subject path is unchanged, so its reading digests hold.
                texts.append((f"edits[{index}].subject", subjects[0]))
            else:
                texts.extend(
                    (f"edits[{index}].subjects[{j}]", subject) for j, subject in enumerate(subjects)
                )
        else:
            texts.append((f"edits[{index}].change_instruction", edit.change_instruction))
        texts.extend(
            (f"edits[{index}].preserve_content[{j}]", text)
            for j, text in enumerate(edit.preserve_content)
            if text != _DEFAULT_PRESERVE
        )
    for index, region in enumerate(plan.regions):
        texts.append((f"regions[{index}].purpose", region.purpose))
        if region.sam_text is not None:
            texts.append((f"regions[{index}].sam_text", region.sam_text))
        texts.extend(
            (f"regions[{index}].target_quotes[{j}]", text)
            for j, text in enumerate(region.target_quotes or ())
        )
    for index, retrieval in enumerate(plan.retrieval_requests):
        texts.extend(
            (
                (f"retrieval_requests[{index}].query", retrieval.query),
                (f"retrieval_requests[{index}].reason", retrieval.reason),
            )
        )
    texts.extend(
        (f"open_questions[{index}]", text) for index, text in enumerate(plan.open_questions)
    )
    texts.append(("coverage_notes", plan.coverage_notes))
    return tuple(ModelTextField(path, text, writer, ()) for path, text in texts)


def _verify_plan_reading(
    proof: PlanTextReading | None,
    plan: AuditPlan | PlacementPlanData,
    owners: Mapping[str, Sequence[EditOwner]],
) -> bool:
    """Integrity replay within the caller's already profile-bound evidence; zero model calls."""
    if (
        proof is None
        or not proof.writers
        or proof.plan_sha256 != canonical_sha256(plan.model_dump(mode="json"))
    ):
        return False
    writers = {item.path: ReaderIdentity(item.provider_id, item.model_id) for item in proof.writers}
    fields = _plan_text_fields(plan, owners, next(iter(writers.values())))
    if tuple(writers) != tuple(item.path for item in fields) or len(writers) != len(proof.writers):
        return False
    fields = tuple(
        ModelTextField(
            item.path,
            item.text,
            writers[item.path],
            (),
            tuple(
                ReaderIdentity(author.provider_id, author.model_id)
                for author in record.additional_writers
            ),
        )
        for item, record in zip(fields, proof.writers, strict=True)
    )
    return verify_receipt(
        proof.receipt,
        fields=fields,
        roster=proof.roster,
        settings=proof.settings,
        reader=ReaderIdentity(proof.receipt.reader_provider_id, proof.receipt.reader_model_id),
        request_sha256=proof.receipt.request_sha256,
        template_sha256=MODEL_TEXT_TEMPLATE_SHA256,
        allow_cloud=proof.allow_cloud,
        max_envelope_bytes=proof.max_envelope_bytes,
    )


def _outcome(item: _Intent) -> AutoKeywordOutcome:
    candidate = item.keyword.candidate
    return AutoKeywordOutcome(
        keyword_id=candidate.keyword_id,
        requirement_id=candidate.requirement_id,
        query=candidate.query,
        stated_attributes=candidate.stated_attributes,
        stated_facets=tuple(
            AutoStatedFacet(name=name, value=value) for name, value in candidate.facets
        ),
        facet_constraint="facets_stated" if candidate.facets else "facet_unconstrained",
        resolution=item.keyword.resolution,  # type: ignore[arg-type]
        audit_verdict=item.keyword.audit_verdict,
        reference_consistency=item.keyword.consistency,
        decision=item.decision,
        decision_reason=item.reason,
        detail=item.detail if item.decision == "text_only" else None,
        edit_ids=item.edit_ids if item.decision == "reference_edit" else (),
        ledger_requirement_id=candidate.ledger_requirement_id,
        subject=candidate.subject,
    )


def reverse_plan_payload(evidence: AutoReferenceEvidence, plan: AuditPlan) -> dict[str, Any]:
    """Undo every recorded change of the final plan; the caller hashes the result."""

    record = evidence.plan_synthesis
    if record is None:
        raise ValueError("no plan synthesis is recorded")
    payload = plan.model_dump(mode="json")
    added = {
        "entities": {entity for item in record.synthesized_edits for entity in item.entity_ids},
        "regions": {region for item in record.synthesized_edits for region in item.region_ids},
        "edits": {item.edit_id for item in record.synthesized_edits},
    }
    for key, identifiers in added.items():
        present = {item["id"] for item in payload[key]}
        if not identifiers <= present:
            raise ValueError("a synthesized plan item is missing")
        payload[key] = [item for item in payload[key] if item["id"] not in identifiers]
    requirements = {item["id"]: item for item in payload["requirements"]}
    for restore in record.requirement_restores:
        requirement = requirements.get(restore.requirement_id)
        if requirement is None or requirement["status"] != RequirementStatus.VIOLATED.value:
            raise ValueError("a flipped requirement is not violated in the final plan")
        requirement["status"] = restore.status
        requirement["observation_type"] = restore.observation_type
        requirement["evidence"] = restore.evidence
    edits = {item["id"]: item for item in payload["edits"]}
    for edit_restore in record.edit_restores:
        edit = edits.get(edit_restore.edit_id)
        if edit is None:
            raise ValueError("a restored edit is missing")
        if edit_restore.change_instruction is not None:
            edit["change_instruction"] = edit_restore.change_instruction
        if edit_restore.preserve_content is not None:
            edit["preserve_content"] = list(edit_restore.preserve_content)
            if edit_restore.preserve_requirement_ids is None:
                edit.pop("preserve_requirement_ids", None)
            else:
                edit["preserve_requirement_ids"] = [
                    list(ids) for ids in edit_restore.preserve_requirement_ids
                ]
    payload["recommendation"] = record.base_recommendation
    payload["coverage_notes"] = record.base_coverage_notes
    return payload


def verify_plan_synthesis(evidence: AutoReferenceEvidence, plan: AuditPlan) -> str:
    """Return the audited (base) plan digest of a synthesized plan, or raise ValueError.

    Reversing the record must reproduce the base digest exactly, and every forward
    change must be the one ``plan_reference_edits`` makes: flipped requirements belong to
    synthesized edits, planner preservation lists lose exactly the flipped identities,
    synthesized items have their system shape, and every composed instruction equals its
    system template for the keyword's subject.
    """

    record = evidence.plan_synthesis
    if record is None:
        raise ValueError("no plan synthesis is recorded")
    if canonical_plan_sha256(plan) != record.final_plan_sha256:
        raise ValueError("synthesized plan digest differs from its record")
    base = reverse_plan_payload(evidence, plan)
    if canonical_sha256(base) != record.base_plan_sha256:
        raise ValueError("synthesized plan does not reverse to the audited plan")
    final = plan.model_dump(mode="json")
    synthesized_ids = {item.edit_id for item in record.synthesized_edits}
    if record.synthesized_edits:
        if final["recommendation"] != "edit" or final["coverage_notes"] != _with_suffix(
            record.base_coverage_notes
        ):
            raise ValueError("a synthesized plan records its edit recommendation")
    elif (
        final["recommendation"] != record.base_recommendation
        or final["coverage_notes"] != record.base_coverage_notes
    ):
        raise ValueError("a rewritten plan keeps its recommendation")
    flipped = {item.requirement_id for item in record.requirement_restores}
    if flipped != {
        requirement for item in record.synthesized_edits for requirement in item.requirement_ids
    }:
        raise ValueError("flipped requirements differ from the synthesized edits")
    preserve = _bound_fields(_preserve_list(final))
    final_edits = {item["id"]: item for item in final["edits"]}
    for base_edit in base["edits"]:
        if _preservation_fields(final_edits[base_edit["id"]]) != _filtered_preserve(
            base_edit, flipped
        ):
            raise ValueError("a planner preservation list differs from its synthesis rule")
    for item in record.synthesized_edits:
        _verify_synthesized(item, plan, final, preserve, evidence)
    owners: dict[str, list[AutoKeywordOutcome]] = {}
    for keyword in evidence.keywords:
        for edit_id in keyword.edit_ids:
            owners.setdefault(edit_id, []).append(keyword)
    edits = {edit.id: edit for edit in plan.edits}
    for edit_id in set(record.rewritten_edit_ids) | synthesized_ids:
        edit = edits.get(edit_id)
        keywords = owners.get(edit_id, [])
        subjects = edit_subjects(plan, [_owner(item) for item in keywords])
        if edit is None or subjects is None:
            raise ValueError("a composed instruction has no single keyword")
        if edit.change_instruction != edit_instruction(edit.operation, subjects):
            raise ValueError("a composed instruction differs from its system template")
    return record.base_plan_sha256


def verify_auto_plan(evidence: AutoReferenceEvidence, plan: AuditPlan | PlacementPlanData) -> str:
    """Check a frozen plan against its automatic evidence; return the audited plan digest.

    Without a synthesis record the frozen plan is the audited plan. Either way, every
    reference-carrying edit must be bound to exactly one keyword, have an operation the
    keyword's decision allows, cover only that keyword's object and its dependents, carry
    its exact system instruction (T3), and every other editor-bound text must pass the
    image-naming check. Raises ValueError otherwise.
    """

    if isinstance(plan, PlacementPlanData):
        if evidence.plan_synthesis is not None:
            raise ValueError("placement proposal cannot carry executable synthesis")
        base = canonical_sha256(plan.model_dump(mode="json"))
    else:
        base = (
            canonical_plan_sha256(plan)
            if evidence.plan_synthesis is None
            else verify_plan_synthesis(evidence, plan)
        )
    edits = {edit.id: edit for edit in plan.edits}
    owners: dict[str, list[EditOwner]] = {}
    synthesized = (
        {}
        if evidence.plan_synthesis is None
        else {item.edit_id: item for item in evidence.plan_synthesis.synthesized_edits}
    )
    for keyword in evidence.keywords:
        if keyword.decision != "reference_edit":
            continue
        ledger_id = keyword.ledger_id
        scope = _closure(plan, ledger_id) | {ledger_id}
        for edit_id in keyword.edit_ids:
            edit = edits.get(edit_id)
            if edit is None or ledger_id not in edit.requirement_ids:
                raise ValueError("a reference edit names no edit of its keyword")
            if not set(edit.requirement_ids) <= scope:
                raise ValueError("a reference edit changes more than its keyword's object")
            if keyword.decision_reason == "synthesized_edit":
                record = synthesized.get(edit_id)
                allowed = (
                    frozenset()
                    if record is None
                    else frozenset({EditOperationKind(record.operation)})
                )
            elif evidence.trigger == "always":
                allowed = ALWAYS_REFERENCE_OPERATIONS
            elif keyword.audit_verdict == "mismatch":
                allowed = MISMATCH_OPERATIONS
            elif keyword.audit_verdict == "absent":
                allowed = ABSENT_OPERATIONS
            else:
                allowed = frozenset()
            if edit.operation not in allowed:
                raise ValueError("a reference edit has an operation its decision forbids")
            owners.setdefault(edit_id, []).append(_owner(keyword))
    if owners and not _plan_texts_safe(plan, owners):
        raise ValueError("a reference edit instruction or plan text is not system-safe")
    if owners and not _verify_plan_reading(evidence.model_text_reading, plan, owners):
        raise ValueError("reference plan has no complete model-text reading")
    return base


def _verify_synthesized(
    item: AutoSynthesizedEdit,
    plan: AuditPlan,
    final: Mapping[str, Any],
    preserve: dict[str, Any],
    evidence: AutoReferenceEvidence,
) -> None:
    edit = next(entry for entry in final["edits"] if entry["id"] == item.edit_id)
    entities = {entry["id"]: entry for entry in final["entities"]}
    regions = {entry["id"]: entry for entry in final["regions"]}
    subject = keyword_subject(plan, item.requirement_id)
    noun = None if subject is None else subject_noun(subject)
    keyword_id = item.keyword_id.lower()
    if (
        subject is None
        or noun is None
        or edit["operation"] != item.operation
        or tuple(edit["requirement_ids"]) != item.requirement_ids
        or tuple(edit["region_ids"]) != item.region_ids
        or edit["reference_ids"]
        or _preservation_fields(edit) != preserve
        or edit["id"] != f"edit_autoref_{keyword_id}"
    ):
        raise ValueError("a synthesized edit differs from its record")
    if item.operation != "add":
        entity_id = f"entity_autoref_{keyword_id}"
        region_id = f"region_autoref_{keyword_id}"
        if (
            item.entity_ids != (entity_id,)
            or item.region_ids != (region_id,)
            or edit["target_entity_ids"] != [entity_id]
            or entities[entity_id] != _mismatch_entity(entity_id, subject)
            or regions[region_id] != _mismatch_region(region_id, entity_id, subject)
        ):
            raise ValueError("a synthesized replace or attribute edit lost its system shape")
        return
    # Current ADDs are reviewable PlacementProposalEvidence, never executable
    # synthesized edits. Legacy records have only prose purposes, not the bound
    # structured placement reply needed to reconstruct their authorized shape.
    raise ValueError("legacy synthesized ADD requires structured placement requalification")


__all__ = [
    "ABSENT_OPERATIONS",
    "ALWAYS_REFERENCE_OPERATIONS",
    "INSTRUCTION_TEMPLATES",
    "MISMATCH_OPERATIONS",
    "PLACEMENT_ALLOW_CLOUD",
    "PLACEMENT_ORIGINAL_PROMPT_SHA256",
    "PlacementSupport",
    "PlacementTransport",
    "PlannedKeyword",
    "PlannedPlacementReferences",
    "PlannedReferences",
    "SynthesisSettings",
    "covering_edit_ids",
    "instruction_for",
    "keyword_subject",
    "plan_placement_references",
    "plan_reference_edits",
    "qwen_placement_transport",
    "read_plan_texts",
    "reverse_plan_payload",
    "subject_noun",
    "verify_auto_plan",
    "verify_plan_synthesis",
]
