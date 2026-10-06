"""Decisions, per-route allocation and result gating of automatic references (R3-A3).

Planning side (``decide_keywords``): every keyword ends in exactly one recorded outcome
(invariant I4). The trigger rules are decision D13:

* ``on_vlm_mismatch``: every matched keyword is audited. ``matches`` gives no reference;
  ``mismatch`` with a covering REPLACE or ATTRIBUTE edit, or ``absent`` with a covering
  ADD edit, gives a reference edit; ``mismatch`` or ``absent`` without such an edit is
  text-only and caps the job (``edit_unplanned``; no plan synthesis, named limit L1);
  ``unsupported`` caps the job (``audit_unsupported``).
* ``always``: a matched keyword with a covering ADD, REPLACE or ATTRIBUTE edit gets the
  reference without an audit; an uncovered one is audited, and only ``matches`` avoids
  the cap.

A covering edit names the ENTITY requirement id itself (named limit L6: support assembly
binds a reference only to an edit naming one of the binding's requirement ids, and the
bundle binds the ENTITY id). ``no_match_above_threshold`` gives no reference and is
never mentioned in a prompt (decision 156). A would-be reference edit is still refused
(text-only, capped) when the keyword has no editor-projection entry, when its subject is
not a plain noun phrase, or when any plan text that reaches the editor prompt names an
image (invariant I3).

Execution side (``allocate_references``, decision D14): one frozen bundle is allocated
per ordered route attempt with ``cap = min(policy, route qualified max, total limit)``.
Every editor-projection entry of a reference-edit keyword gets exactly one recorded
outcome; ties break by fusion score, raw cosine, record id and requirement id
(ATK-FAIL-07). ``finalize_result`` runs the identity judgement on a PASSED candidate and
caps the result at NEEDS_REVIEW for any recorded gap (ATK-FAIL-01/04, ATK-ID-09).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType

from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    RequirementKind,
)
from image_correction.auto_reference_audit import (
    JudgeCallable,
    JudgedItem,
    run_identity_judgement,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_OVERLAY_VERSION,
    AUTO_REFERENCE_RECORD_VERSION,
    CAP_REASON_IDENTITY,
    AuditVerdict,
    AutoEditAssignment,
    AutoIdentityJudgement,
    AutoIdentityTarget,
    AutoKeywordOutcome,
    AutoReferenceAllocation,
    AutoReferenceEvidence,
    AutoReferenceOverlay,
    AutoReferenceRecord,
    DecisionReason,
    KeywordDecision,
)
from image_correction.auto_reference_keywords import KeywordCandidate
from image_correction.auto_reference_safety import (
    any_text_names_image,
    subject_is_safe,
    transfer_text_is_safe,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_pipeline import (
    MAX_PIPELINE_REASONS,
    CorrectionPipelineResult,
    PipelineStatus,
)
from image_correction.editor_contracts import EditorCapabilities, ReferenceSupport
from image_correction.knowledge_auto_bundles import (
    AutoBundleEntry,
    AutoProjectionEntry,
    AutoReferenceBundle,
)
from image_correction.qwen_client import InlineImageAttachment, QwenClientError
from image_correction.reference_prompt_compiler import reference_subject
from image_correction.references import (
    BindingDecision,
    BindingStrength,
    ReferenceBinding,
    ReferenceRole,
)
from image_correction.result_gate import FinalResultDecision, FinalResultStatus
from image_correction.support_assembly import ReferenceImageEvidence

# Safety-bound: the edit operations that may carry an automatic reference.
_MISMATCH_OPERATIONS = frozenset({EditOperationKind.REPLACE, EditOperationKind.ATTRIBUTE})
_ABSENT_OPERATIONS = frozenset({EditOperationKind.ADD})
ALWAYS_REFERENCE_OPERATIONS = _MISMATCH_OPERATIONS | _ABSENT_OPERATIONS
# Safety-bound: a verifier-projection entry shows the wanted identity only with one of
# these strengths, and never as a negative example or context.
_POSITIVE_STRENGTHS = frozenset(
    {BindingStrength.MUST_MATCH, BindingStrength.SHOULD_GUIDE, BindingStrength.VERIFY_ONLY}
)
_NON_POSITIVE_ROLES = frozenset({ReferenceRole.NEGATIVE_EXAMPLE, ReferenceRole.CONTEXT_REFERENCE})
# Protocol-bound: the image-id prefix of an automatic reference sent to an editor.
AUTO_REFERENCE_IMAGE_PREFIX = "autoref-"


class AutoReferenceIntegrityError(ValueError):
    """Stored or allocated automatic-reference evidence is inconsistent."""


@dataclass(frozen=True, slots=True)
class AutoReferenceMaterial:
    """The verified evidence, bundle and member blobs of one job."""

    evidence: AutoReferenceEvidence
    bundle: AutoReferenceBundle | None
    blobs: Mapping[str, bytes] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        bundle = self.bundle
        if (bundle is None) != (self.evidence.bundle_sha256 is None):
            raise AutoReferenceIntegrityError("evidence and bundle presence differ")
        if bundle is None:
            if self.blobs:
                raise AutoReferenceIntegrityError("blobs without a bundle")
            return
        if (
            bundle.bundle_sha256 != self.evidence.bundle_sha256
            or bundle.bundle_id != self.evidence.bundle_id
            or bundle.threshold_set_digest != self.evidence.threshold_set_digest
            or bundle.request_sha256 != self.evidence.request_sha256
            or bundle.ledger_sha256 != self.evidence.ledger_sha256
            or bundle.destination != self.evidence.destination
        ):
            raise AutoReferenceIntegrityError("bundle identity differs from its evidence")
        members = bundle_blob_ids(bundle)
        if set(self.blobs) != members:
            raise AutoReferenceIntegrityError("stored blobs differ from the bundle members")
        for blob_id, data in self.blobs.items():
            if type(data) is not bytes or hashlib.sha256(data).hexdigest() != blob_id:
                raise AutoReferenceIntegrityError("stored blob digest differs")
        resolutions = {item.requirement_id: item for item in bundle.keywords}
        for outcome in self.evidence.keywords:
            if outcome.resolution == "retrieval_unavailable":
                continue
            resolution = resolutions.get(outcome.requirement_id)
            if (
                resolution is None
                or resolution.status != outcome.resolution
                or resolution.query_text != outcome.query
            ):
                raise AutoReferenceIntegrityError("keyword outcome differs from its bundle")


def editor_reference_image_id(reference_asset_id: str) -> str:
    """A stable editor image id per asset (two assets may hold identical bytes)."""

    digest = hashlib.sha256(reference_asset_id.encode("utf-8")).hexdigest()
    return f"{AUTO_REFERENCE_IMAGE_PREFIX}{digest[:24]}"


def bundle_blob_ids(bundle: AutoReferenceBundle) -> frozenset[str]:
    return frozenset(entry.blob.blob_id for keyword in bundle.keywords for entry in keyword.entries)


def covering_edit_ids(
    plan: AuditPlan, requirement_id: str, operations: frozenset[EditOperationKind]
) -> tuple[str, ...]:
    """Edits of an allowed operation that name the ENTITY requirement id (limit L6)."""

    return tuple(
        edit.id
        for edit in plan.edits
        if edit.operation in operations and requirement_id in edit.requirement_ids
    )


def plan_prompt_texts(plan: AuditPlan) -> tuple[str, ...]:
    """Every plan text an editor prompt may contain."""

    texts = [item.text for item in plan.requirements]
    for edit in plan.edits:
        texts.append(edit.change_instruction)
        texts.extend(edit.preserve_content)
    texts.extend(region.purpose for region in plan.regions)
    return tuple(texts)


def _keyword_entries(
    bundle: AutoReferenceBundle, requirement_id: str
) -> tuple[AutoBundleEntry, ...]:
    for item in bundle.keywords:
        if item.requirement_id == requirement_id:
            return tuple(sorted(item.entries, key=lambda entry: entry.rank))
    return ()


def editor_entries(
    bundle: AutoReferenceBundle, requirement_id: str
) -> tuple[tuple[AutoBundleEntry, AutoProjectionEntry], ...]:
    """Editor-projection entries of one keyword in rank order."""

    projected = {
        item.record_id: item
        for item in bundle.editor_projection
        if item.requirement_id == requirement_id
    }
    return tuple(
        (entry, projected[entry.record_id])
        for entry in _keyword_entries(bundle, requirement_id)
        if entry.record_id in projected
    )


def positive_verifier_entry(
    bundle: AutoReferenceBundle, requirement_id: str
) -> tuple[AutoBundleEntry, AutoProjectionEntry] | None:
    """The best-ranked verifier-projection entry that shows the wanted identity."""

    projected = {
        item.record_id: item
        for item in bundle.verifier_projection
        if item.requirement_id == requirement_id
        and item.reference_role not in _NON_POSITIVE_ROLES
        and item.binding_strength in _POSITIVE_STRENGTHS
    }
    for entry in _keyword_entries(bundle, requirement_id):
        if entry.record_id in projected:
            return entry, projected[entry.record_id]
    return None


def inline_reference(
    entry: AutoBundleEntry, data: bytes, *, keyword_id: str
) -> InlineImageAttachment:
    """One judged reference; the image id names the keyword, so ids never repeat in a call."""

    blob = entry.blob
    return InlineImageAttachment(
        label=f"REFERENCE {keyword_id}",
        image_id=f"{AUTO_REFERENCE_IMAGE_PREFIX}{keyword_id.lower()}-{blob.blob_id[:24]}",
        sha256=blob.blob_id,
        media_type=blob.media_type,
        width=blob.width,
        height=blob.height,
        data=data,
    )


def audit_items(
    bundle: AutoReferenceBundle,
    blobs: Mapping[str, bytes],
    candidates: Sequence[tuple[KeywordCandidate, str]],
) -> tuple[tuple[JudgedItem, ...], frozenset[str]]:
    """Audit items for ``(keyword, requirement_id)`` pairs; return the unjudgeable ids."""

    items: list[JudgedItem] = []
    missing: set[str] = set()
    for candidate, requirement_id in candidates:
        found = positive_verifier_entry(bundle, requirement_id)
        if found is None:
            missing.add(candidate.keyword_id)
            continue
        entry, _ = found
        items.append(
            JudgedItem(
                keyword_id=candidate.keyword_id,
                description=candidate.query,
                reference=inline_reference(
                    entry, blobs[entry.blob.blob_id], keyword_id=candidate.keyword_id
                ),
            )
        )
    return tuple(items), frozenset(missing)


@dataclass(frozen=True, slots=True)
class PlannedKeyword:
    """The planning-time view of one requested keyword after retrieval."""

    candidate: KeywordCandidate
    resolution: str
    audit_verdict: AuditVerdict


def decide_keywords(
    keywords: Sequence[PlannedKeyword],
    *,
    plan: AuditPlan,
    trigger: str,
    bundle: AutoReferenceBundle | None,
) -> tuple[AutoKeywordOutcome, ...]:
    """Apply decision D13 and the prompt-safety refusals; one outcome per keyword."""

    plan_names_image = any_text_names_image(plan_prompt_texts(plan))
    outcomes: list[AutoKeywordOutcome] = []
    for item in keywords:
        candidate = item.candidate
        requirement_id = candidate.requirement_id
        decision: KeywordDecision
        reason: DecisionReason
        edit_ids: tuple[str, ...] = ()
        if candidate.status == "query_unsupported":
            decision, reason = "text_only", "query_unsupported"
        elif candidate.status == "keyword_limit_exceeded":
            decision, reason = "text_only", "keyword_limit_exceeded"
        elif item.resolution == "retrieval_unavailable":
            decision, reason = "text_only", "retrieval_unavailable"
        elif item.resolution == "no_match_above_threshold":
            decision, reason = "no_reference", "no_match_above_threshold"
        else:
            verdict = item.audit_verdict
            if trigger == "always":
                edit_ids = covering_edit_ids(plan, requirement_id, ALWAYS_REFERENCE_OPERATIONS)
                if edit_ids:
                    decision, reason = "reference_edit", "covered_edit"
                elif verdict == "matches":
                    decision, reason = "no_reference", "audit_matches"
                elif verdict in {"mismatch", "absent"}:
                    decision, reason = "text_only", "edit_unplanned"
                else:
                    decision, reason = "text_only", "audit_unsupported"
            elif verdict == "matches":
                decision, reason = "no_reference", "audit_matches"
            elif verdict in {"mismatch", "absent"}:
                operations = _MISMATCH_OPERATIONS if verdict == "mismatch" else _ABSENT_OPERATIONS
                edit_ids = covering_edit_ids(plan, requirement_id, operations)
                if edit_ids:
                    decision, reason = "reference_edit", "covered_edit"
                else:
                    decision, reason = "text_only", "edit_unplanned"
            else:
                decision, reason = "text_only", "audit_unsupported"
            if decision == "reference_edit":
                refusal = _reference_refusal(
                    plan, requirement_id, bundle, plan_names_image=plan_names_image
                )
                if refusal is not None:
                    decision, reason, edit_ids = "text_only", refusal, ()
        outcomes.append(
            AutoKeywordOutcome(
                keyword_id=candidate.keyword_id,
                requirement_id=requirement_id,
                query=candidate.query,
                resolution=item.resolution,  # type: ignore[arg-type]
                audit_verdict=item.audit_verdict,
                decision=decision,
                decision_reason=reason,
                edit_ids=edit_ids if decision == "reference_edit" else (),
            )
        )
    return tuple(outcomes)


def _reference_refusal(
    plan: AuditPlan,
    requirement_id: str,
    bundle: AutoReferenceBundle | None,
    *,
    plan_names_image: bool,
) -> DecisionReason | None:
    if bundle is None or not editor_entries(bundle, requirement_id):
        return "no_editor_reference"
    if plan_names_image:
        return "prompt_names_image"
    if not subject_is_safe(reference_subject(plan.requirements, (requirement_id,))):
        return "subject_unsupported"
    return None


@dataclass(frozen=True, slots=True)
class PreparedAutoReferences:
    """One route attempt's allocation, its bindings and bytes, and identity items."""

    overlay: AutoReferenceOverlay
    evidence: AutoReferenceEvidence
    bindings: tuple[ReferenceBinding, ...]
    images: Mapping[str, ReferenceImageEvidence]
    identity_items: tuple[JudgedItem, ...]


@dataclass(slots=True)
class _Sent:
    binding_identity: tuple[object, ...]
    subject: str
    bindings: list[ReferenceBinding]
    blob_id: str


def allocate_references(
    material: AutoReferenceMaterial,
    plan: AuditPlan,
    *,
    service_id: str,
    capabilities: EditorCapabilities,
    policy: CorrectionPolicy,
    total_reference_limit: int,
    per_keyword_max_references: int,
    cloud_route: bool,
    horizon: datetime,
) -> PreparedAutoReferences:
    """Allocate the frozen bundle to one route attempt (decision D14)."""

    evidence = material.evidence
    bundle = material.bundle
    route_max = (
        0
        if capabilities.reference_support is ReferenceSupport.NONE
        else capabilities.max_reference_images
    )
    cap = min(policy.max_reference_images, route_max, total_reference_limit)
    edited = [item for item in evidence.keywords if item.decision == "reference_edit"]
    allocations: dict[tuple[str, str], AutoReferenceAllocation] = {}
    sent: dict[str, _Sent] = {}
    keyword_assets: dict[str, list[str]] = {item.keyword_id: [] for item in edited}
    identity_targets: list[AutoIdentityTarget] = []
    identity_items: list[JudgedItem] = []
    if edited and bundle is None:
        raise AutoReferenceIntegrityError("a reference edit needs its bundle")
    whole_set_drop: str | None = None
    if cloud_route:
        # D4: correction requests only local bundles, so no blob reaches a cloud editor.
        whole_set_drop = "dropped_cloud_destination"
    elif bundle is not None and bundle.expires_at <= horizon:
        whole_set_drop = "dropped_rights_expiring"
    elif cap == 0:
        whole_set_drop = "dropped_by_route_cap"

    entries_by_keyword: dict[str, tuple[tuple[AutoBundleEntry, AutoProjectionEntry], ...]] = {}
    for outcome in edited:
        assert bundle is not None
        entries = editor_entries(bundle, outcome.requirement_id)
        if not entries:
            raise AutoReferenceIntegrityError("a reference edit lost its editor entries")
        entries_by_keyword[outcome.keyword_id] = entries
        target = positive_verifier_entry(bundle, outcome.requirement_id)
        if target is not None:
            entry, projection = target
            identity_targets.append(
                AutoIdentityTarget(
                    keyword_id=outcome.keyword_id,
                    requirement_id=outcome.requirement_id,
                    blob_id=entry.blob.blob_id,
                    media_type=projection.media_type,
                )
            )
            identity_items.append(
                JudgedItem(
                    keyword_id=outcome.keyword_id,
                    description=outcome.query,
                    reference=inline_reference(
                        entry, material.blobs[entry.blob.blob_id], keyword_id=outcome.keyword_id
                    ),
                )
            )

    def order(item: tuple[AutoKeywordOutcome, AutoBundleEntry]) -> tuple[object, ...]:
        outcome, entry = item
        return (
            -entry.scores.fusion,
            -entry.scores.raw_cosine,
            entry.record_id,
            outcome.requirement_id,
        )

    def record(outcome: AutoKeywordOutcome, entry: AutoBundleEntry, result: str) -> None:
        allocations[(outcome.keyword_id, entry.record_id)] = AutoReferenceAllocation(
            keyword_id=outcome.keyword_id,
            requirement_id=outcome.requirement_id,
            record_id=entry.record_id,
            reference_asset_id=entry.binding.reference_asset_id,
            blob_id=entry.blob.blob_id,
            rank=entry.rank,
            outcome=result,  # type: ignore[arg-type]
        )

    def try_send(outcome: AutoKeywordOutcome, entry: AutoBundleEntry) -> str:
        if whole_set_drop is not None:
            return whole_set_drop
        rights_expiry = entry.rights.expires_at
        # Fail-closed guard: a validated A2 bundle never outlives an entry's rights
        # (knowledge_auto_bundles bundle validator), so the whole-set check
        # above already covers this; it stays in case that invariant ever changes.
        if rights_expiry is not None and rights_expiry <= horizon:
            return "dropped_rights_expiring"
        binding = entry.binding
        if (
            binding.decision is not BindingDecision.ACCEPTED
            or binding.requirement_id != outcome.requirement_id
            or binding.reference_sha256 != entry.blob.blob_id
        ):
            return "dropped_binding_conflict"
        if not all(transfer_text_is_safe(text) for text in binding.allowed_transfers):
            return "dropped_unsafe_transfer_text"
        subject = " ".join(
            (reference_subject(plan.requirements, (outcome.requirement_id,)) or "").split()
        ).casefold()
        identity = (
            binding.reference_version_id,
            binding.reference_sha256,
            binding.reference_role,
            binding.binding_strength,
            binding.allowed_transfers,
            binding.prohibited_transfers,
        )
        asset_id = binding.reference_asset_id
        prior = sent.get(asset_id)
        if prior is not None:
            if prior.binding_identity != identity or prior.subject != subject:
                return "dropped_binding_conflict"
            if all(item.requirement_id != binding.requirement_id for item in prior.bindings):
                prior.bindings.append(binding)
            keyword_assets[outcome.keyword_id].append(asset_id)
            return "sent"
        if len(sent) >= cap:
            return "dropped_by_cap"
        sent[asset_id] = _Sent(
            binding_identity=identity,
            subject=subject,
            bindings=[binding],
            blob_id=entry.blob.blob_id,
        )
        keyword_assets[outcome.keyword_id].append(asset_id)
        return "sent"

    tops = sorted(
        ((outcome, entries_by_keyword[outcome.keyword_id][0][0]) for outcome in edited), key=order
    )
    top_outcome: dict[str, str] = {}
    for outcome, entry in tops:
        result = try_send(outcome, entry)
        top_outcome[outcome.keyword_id] = result
        record(outcome, entry, result)
    extras = sorted(
        (
            (outcome, entry)
            for outcome in edited
            for entry, _ in entries_by_keyword[outcome.keyword_id][1:]
        ),
        key=order,
    )
    extra_counts: dict[str, int] = {}
    top_entries = {
        outcome.keyword_id: entries_by_keyword[outcome.keyword_id][0][0] for outcome in edited
    }
    for outcome, entry in extras:
        keyword_id = outcome.keyword_id
        if top_outcome[keyword_id] != "sent":
            # An extra is never sent without its keyword's top; it carries the top's reason.
            record(outcome, entry, top_outcome[keyword_id])
            continue
        if extra_counts.get(keyword_id, 0) + 1 >= per_keyword_max_references:
            record(outcome, entry, "dropped_by_keyword_limit")
            continue
        if entry.identity_key != top_entries[keyword_id].identity_key:
            # ATK-NEG-04: more than one reference per keyword only for the same identity.
            # The A2 bundle validator enforces this too; the check keeps A3 fail-closed.
            record(outcome, entry, "dropped_binding_conflict")
            continue
        result = try_send(outcome, entry)
        if result == "sent":
            extra_counts[keyword_id] = extra_counts.get(keyword_id, 0) + 1
        record(outcome, entry, result)

    order_of_assets = list(sent)
    assignment_assets: dict[str, list[str]] = {}
    for outcome in edited:
        assets = keyword_assets[outcome.keyword_id]
        for edit_id in outcome.edit_ids:
            target_list = assignment_assets.setdefault(edit_id, [])
            for asset in assets:
                if asset not in target_list:
                    target_list.append(asset)
    assignments = tuple(
        AutoEditAssignment(
            edit_id=edit.id,
            reference_asset_ids=tuple(
                sorted(assignment_assets[edit.id], key=order_of_assets.index)
            ),
        )
        for edit in plan.edits
        if assignment_assets.get(edit.id)
    )
    overlay = AutoReferenceOverlay(
        schema_version=AUTO_REFERENCE_OVERLAY_VERSION,
        evidence_sha256=evidence.sha256,
        bundle_sha256=evidence.bundle_sha256,
        service_id=service_id,
        capability_id=capabilities.capability_id,
        cloud_route=cloud_route,
        route_max_reference_images=route_max,
        cap=cap,
        assignments=assignments,
        allocations=tuple(allocations.values()),
        identity_targets=tuple(identity_targets),
    )
    bindings = tuple(binding for item in sent.values() for binding in item.bindings)
    images = MappingProxyType(
        {
            asset_id: ReferenceImageEvidence(
                reference_asset_id=asset_id,
                image_id=editor_reference_image_id(asset_id),
                data=material.blobs[item.blob_id],
            )
            for asset_id, item in sent.items()
        }
    )
    return PreparedAutoReferences(
        overlay=overlay,
        evidence=evidence,
        bindings=bindings,
        images=images,
        identity_items=tuple(identity_items),
    )


def finalize_result(
    result: CorrectionPipelineResult,
    prepared: PreparedAutoReferences,
    *,
    judge: JudgeCallable | None,
    max_identity_reference_images: int,
    max_extra_calls: int,
    owner_run_id: str,
    remaining_seconds: Callable[[], float],
) -> CorrectionPipelineResult:
    """Attach the route record; judge identity on a PASSED candidate; cap gaps."""

    identity: tuple[AutoIdentityJudgement, ...] = ()
    template: str | None = None
    digests: tuple[str, ...] = ()
    caps = set(prepared.evidence.cap_reasons)
    edited = [item for item in prepared.evidence.keywords if item.decision == "reference_edit"]
    if result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS and edited:
        delivered = _delivered_attachment(result)
        targets = {item.keyword_id: item for item in prepared.overlay.identity_targets}
        sent_keywords = {
            item.keyword_id for item in prepared.overlay.allocations if item.outcome == "sent"
        }
        # A reference edit whose reference this route did not send, or whose identity
        # cannot be judged, never passes on the editor's word alone (ATK-ID-09).
        if (
            delivered is None
            or judge is None
            or len(targets) != len(edited)
            or any(item.keyword_id not in sent_keywords for item in edited)
        ):
            caps.add(CAP_REASON_IDENTITY)
        if delivered is not None and judge is not None and prepared.identity_items:
            run = run_identity_judgement(
                judge,
                candidate=delivered,
                items=prepared.identity_items,
                max_references_per_call=max_identity_reference_images,
                max_extra_calls=max_extra_calls,
                owner_run_id=owner_run_id,
                remaining_seconds=remaining_seconds,
            )
            identity = tuple(
                AutoIdentityJudgement(
                    keyword_id=keyword_id,
                    blob_id=targets[keyword_id].blob_id,
                    verdict=verdict,  # type: ignore[arg-type]
                )
                for keyword_id, verdict in run.verdicts.items()
            )
            if run.calls:
                template = run.template_sha256
                digests = run.response_sha256s
            if any(item.verdict != "match" for item in identity):
                caps.add(CAP_REASON_IDENTITY)
    record = AutoReferenceRecord(
        schema_version=AUTO_REFERENCE_RECORD_VERSION,
        evidence=prepared.evidence,
        overlay=prepared.overlay,
        identity_template_sha256=template,
        identity_calls=len(digests),
        identity_response_sha256s=digests,
        identity=identity,
        cap_reasons=tuple(sorted(caps)),
    )
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    fields["auto_references"] = record
    if record.cap_reasons and result.status in {
        PipelineStatus.PASSED_AUTOMATED_CHECKS,
        PipelineStatus.NEEDS_REVIEW,
    }:
        codes = tuple(dict.fromkeys((*record.cap_reasons, *result.reason_codes)))
        codes = codes[:MAX_PIPELINE_REASONS]
        fields["status"] = PipelineStatus.NEEDS_REVIEW
        fields["reason_codes"] = codes
        decision = result.final_decision
        if decision is not None:
            fields["final_decision"] = FinalResultDecision(
                status=FinalResultStatus.NEEDS_REVIEW,
                reason_codes=codes,
                candidate_retained_sha256=decision.candidate_retained_sha256,
                independent_visual_evidence=decision.independent_visual_evidence,
            )
    # Construction re-runs every result validator.
    return CorrectionPipelineResult(**fields)


def _delivered_attachment(result: CorrectionPipelineResult) -> InlineImageAttachment | None:
    editor = result.editor_result
    image = (
        result.composite.final
        if result.composite is not None
        else (None if editor is None else editor.candidate)
    )
    if image is None:
        return None
    descriptor = image.descriptor
    try:
        return InlineImageAttachment(
            label="CANDIDATE",
            image_id=descriptor.image_id,
            sha256=descriptor.sha256,
            media_type=descriptor.media_type.value,
            width=descriptor.size.width,
            height=descriptor.size.height,
            data=image.data,
        )
    except (ValueError, QwenClientError):
        # The attachment check raises QwenClientError for an unknown image signature.
        return None


def entity_requirement_ids(plan: AuditPlan) -> frozenset[str]:
    return frozenset(item.id for item in plan.requirements if item.kind is RequirementKind.ENTITY)


__all__ = [
    "ALWAYS_REFERENCE_OPERATIONS",
    "AUTO_REFERENCE_IMAGE_PREFIX",
    "AutoReferenceIntegrityError",
    "AutoReferenceMaterial",
    "PlannedKeyword",
    "PreparedAutoReferences",
    "allocate_references",
    "audit_items",
    "bundle_blob_ids",
    "covering_edit_ids",
    "decide_keywords",
    "editor_entries",
    "editor_reference_image_id",
    "entity_requirement_ids",
    "finalize_result",
    "inline_reference",
    "plan_prompt_texts",
    "positive_verifier_entry",
]
