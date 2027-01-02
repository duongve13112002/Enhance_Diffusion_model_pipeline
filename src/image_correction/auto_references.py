"""Per-route allocation and result gating of automatic references (R3-A3).

Planning side: keyword decisions, plan synthesis and system-composed instructions live
in ``auto_reference_synthesis`` (decision D13 revised in attempt 2); this module keeps
the audit items, the material integrity check (I5), allocation and finalization.

Execution side (``allocate_references``, decision D14): one frozen bundle is allocated
per chained route attempt with ``cap = min(route qualified max, total limit)``, narrowed by
the policy only when it sets ``max_reference_images`` (audit D7). Over the cap the lowest
keywords are dropped (R-225, decision 375: trimmed and recorded ``dropped_by_cap``, the
edit still runs).
Every editor-projection entry of a reference-edit keyword gets exactly one recorded
outcome; ties break by fusion score, raw cosine, record id and requirement id
(ATK-FAIL-07). ``finalize_result`` runs the identity judgement on a PASSED candidate,
stores every received judgement reply (T9), and caps the result at NEEDS_REVIEW for any
recorded gap, including a reference the judge finds inconsistent with its keyword and
stated attributes (ATK-FAIL-01/04, ATK-ID-09, T2).

A representative freeze (T22b S9) may give several requested items one picture. It takes one
editor slot and carries one binding per item, each under its own assertion; the sent transfer
permission is what every bound item allows. An item that cannot share the slot gets a named
drop and leaves the others in place.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING

from image_correction.audit_plan import AuditPlan, RequirementKind
from image_correction.auto_reference_access import (
    AutomaticReferenceEvidence,
    AutomaticReferenceImage,
    AutoReferenceBlob,
)
from image_correction.auto_reference_audit import (
    JudgeCallable,
    JudgedItem,
    JudgementRun,
    JudgeReply,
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
    AutoItemPart,
    AutoKeywordOutcome,
    AutoReferenceAllocation,
    AutoReferenceEvidence,
    AutoReferenceOverlay,
    AutoReferencePart,
    AutoReferenceRecord,
    ReferenceConsistency,
)
from image_correction.auto_reference_keywords import KeywordCandidate

# Re-exported for callers of the attempt-1 names; the decision now lives in synthesis.
from image_correction.auto_reference_synthesis import (
    ALWAYS_REFERENCE_OPERATIONS,
    PlannedKeyword,
    covering_edit_ids,
)
from image_correction.contracts import CorrectionPolicy, ImageSize
from image_correction.correction_jobs import AutoReferenceUse
from image_correction.correction_pipeline import (
    MAX_PIPELINE_REASONS,
    CorrectionPipelineResult,
    PipelineStatus,
)
from image_correction.editor_contracts import (
    MAX_REFERENCE_SUBJECT,
    EditorCapabilities,
    ImageDescriptor,
    ImageMediaType,
    ImageRole,
    ReferenceSupport,
)
from image_correction.knowledge_auto_bundles import (
    AutoBundleEntry,
    AutoBundleError,
    AutoBundleRights,
    AutoProjectionEntry,
    AutoReferenceBundle,
    bundle_lapse,
    certified_transfer_entry,
    normalize_ingress_text,
)
from image_correction.licence_provenance import LicenceEntry, licence_entry
from image_correction.qwen_client import InlineImageAttachment, QwenClientError
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN_MISMATCH,
    EditReferencePlan,
    EditReferencePlanMismatchError,
)
from image_correction.reference_prompt_compiler import plan_reference_subject
from image_correction.references import (
    BindingDecision,
    BindingStrength,
    ReferenceBinding,
    ReferenceRole,
    StoreReaderPolicy,
    StoreTransferPhraseDrop,
)
from image_correction.result_gate import FinalResultDecision, FinalResultStatus

if TYPE_CHECKING:
    # ``generation_references`` imports this module, so its S6 part rules load at the call.
    from image_correction.generation_references import GenerationReferencePart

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
    blobs: Mapping[str, AutoReferenceBlob] = field(default_factory=lambda: MappingProxyType({}))
    # The correction job whose store holds the bundle and its images. It differs from the
    # bundle's own job id only for the freeze a generation handed to its correction.
    owner_job_id: str | None = None

    @property
    def storage_job_id(self) -> str | None:
        if self.owner_job_id is not None:
            return self.owner_job_id
        return None if self.bundle is None else self.bundle.job_id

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
        if self.evidence.part_delivery is not None and bundle.picture_selection is None:
            raise AutoReferenceIntegrityError("a part delivery needs a representative freeze")
        members = bundle_blob_ids(bundle)
        if self.evidence.frozen_candidate_count is not None and (
            self.evidence.frozen_candidate_count != sum(len(row.entries) for row in bundle.keywords)
        ):
            raise AutoReferenceIntegrityError("frozen candidate count differs from the bundle")
        catalogue = self.evidence.catalogue_references
        if catalogue is not None:
            editors = {
                (keyword.requirement_id, entry.record_id): entry
                for keyword in bundle.keywords
                for entry, _ in editor_entries(bundle, keyword.requirement_id, include_reserve=True)
            }
            found = {(item.requirement_id, item.record_id) for item in catalogue}
            if found != editors.keys() or any(
                item.concept_id is None or item.concept_pool_sha256 is None
                for item in bundle.keywords
            ):
                raise AutoReferenceIntegrityError(
                    "catalogue audit differs from the bound candidates"
                )
            compatible = {
                (keyword.requirement_id, entry.record_id)
                for keyword in bundle.keywords
                for entry, allowed in catalogue_editor_entries(bundle, keyword.requirement_id)
                if allowed
            }
            if any(
                (item.requirement_id, item.record_id) not in compatible
                for item in catalogue
                if item.verified
            ):
                raise AutoReferenceIntegrityError("catalogue audit kept an incompatible record")
            members = frozenset(
                editors[(item.requirement_id, item.record_id)].blob.blob_id
                for item in catalogue
                if item.verified
            )
        if set(self.blobs) != members:
            raise AutoReferenceIntegrityError("stored blobs differ from the bundle members")
        for blob_id, data in self.blobs.items():
            if type(data) is not AutoReferenceBlob or data.sha256 != blob_id:
                raise AutoReferenceIntegrityError("stored blob digest differs")
        resolutions = {item.requirement_id: item for item in bundle.keywords}
        for outcome in self.evidence.keywords:
            if outcome.resolution == "retrieval_unavailable":
                continue
            resolution = resolutions.get(outcome.requirement_id)
            stated = tuple((item.name, item.value) for item in outcome.stated_facets)
            # The service echoes the query in its normalized wire form (casefolded NFC), as the
            # generation path compares it (``generation_references``); the evidence keeps the
            # prompt text, so a capitalized query no longer fails its own bundle.
            try:
                wire_query: str | None = normalize_ingress_text(outcome.query, field="keyword")
            except AutoBundleError:
                wire_query = None
            if (
                resolution is None
                or resolution.status != outcome.resolution
                or resolution.query_text != wire_query
                or tuple((str(name), str(value)) for name, value in resolution.stated_facets)
                != stated
            ):
                raise AutoReferenceIntegrityError("keyword outcome differs from its bundle")


def editor_reference_image_id(reference_asset_id: str) -> str:
    """A stable editor image id per asset (two assets may hold identical bytes)."""

    digest = hashlib.sha256(reference_asset_id.encode("utf-8")).hexdigest()
    return f"{AUTO_REFERENCE_IMAGE_PREFIX}{digest[:24]}"


def bundle_blob_ids(bundle: AutoReferenceBundle) -> frozenset[str]:
    return frozenset(entry.blob.blob_id for keyword in bundle.keywords for entry in keyword.entries)


def _keyword_entries(
    bundle: AutoReferenceBundle, requirement_id: str
) -> tuple[AutoBundleEntry, ...]:
    for item in bundle.keywords:
        if item.requirement_id == requirement_id:
            return tuple(sorted(item.entries, key=lambda entry: entry.rank))
    return ()


def editor_entries(
    bundle: AutoReferenceBundle,
    requirement_id: str,
    *,
    kept: frozenset[str] | None = None,
    include_reserve: bool = False,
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
        and (kept is None or entry.record_id in kept)
        and (include_reserve or not entry.reserve or kept is not None)
    )


def _in_edit_plan(entry: AutoBundleEntry, edit_plan: EditReferencePlan) -> bool:
    return any(
        row.automatic
        and row.reference_id == entry.binding.reference_asset_id
        and row.original_sha256 == entry.blob.blob_id
        for row in edit_plan.references
    )


def planned_editor_entries(
    bundle: AutoReferenceBundle,
    requirement_id: str,
    *,
    kept: frozenset[str] | None,
    edit_plan: EditReferencePlan | None,
) -> tuple[tuple[AutoBundleEntry, AutoProjectionEntry], ...]:
    """Project the verified bundle onto the edit roster before budgeting a route or pass."""
    if edit_plan is not None:
        planned_originals = {
            row.reference_id: row.original_sha256 for row in edit_plan.references if row.automatic
        }
        # Check the frozen bundle before projection can hide a conflicting original.
        if planned_originals and any(
            planned_originals.get(entry.binding.reference_asset_id, entry.blob.blob_id)
            != entry.blob.blob_id
            for keyword in bundle.keywords
            for entry in keyword.entries
        ):
            raise EditReferencePlanMismatchError(EDIT_REFERENCE_PLAN_MISMATCH)
    entries = editor_entries(bundle, requirement_id, kept=kept)
    if not entries:
        raise AutoReferenceIntegrityError("a reference edit lost its editor entries")
    if edit_plan is None:
        return entries
    return tuple(
        pair
        for pair in entries
        if pair[0].blob.blob_id != edit_plan.canvas_sha256 and _in_edit_plan(pair[0], edit_plan)
    )


def positive_verifier_entry(
    bundle: AutoReferenceBundle,
    requirement_id: str,
    *,
    kept: frozenset[str] | None = None,
    edit_plan: EditReferencePlan | None = None,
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
        if (
            edit_plan is not None
            and entry.blob.blob_id != edit_plan.canvas_sha256
            and not _in_edit_plan(entry, edit_plan)
        ):
            continue
        if (
            entry.record_id in projected
            and (kept is None or entry.record_id in kept)
            and (not entry.reserve or kept is not None)
        ):
            return entry, projected[entry.record_id]
    return None


def catalogue_editor_entries(
    bundle: AutoReferenceBundle, requirement_id: str
) -> tuple[tuple[AutoBundleEntry, bool], ...]:
    """Ranked editor candidates with the identity of the first positive reference."""

    positive = {
        item.record_id
        for item in bundle.verifier_projection
        if item.requirement_id == requirement_id
        and item.reference_role not in _NON_POSITIVE_ROLES
        and item.binding_strength in _POSITIVE_STRENGTHS
    }
    entries = editor_entries(bundle, requirement_id, include_reserve=True)
    first = next(
        (entry for entry, _ in entries if not entry.reserve and entry.record_id in positive), None
    )
    seen_assets: set[str] = set()
    seen_blobs: set[str] = set()
    results = []
    for entry, _ in entries:
        asset = entry.binding.reference_asset_id
        blob = entry.blob.blob_id
        eligible = (
            first is not None
            and entry.record_id in positive
            and entry.identity_key == first.identity_key
            and asset not in seen_assets
            and blob not in seen_blobs
        )
        results.append((entry, eligible))
        if eligible:
            seen_assets.add(asset)
            seen_blobs.add(blob)
    return tuple(results)


def inline_reference(
    entry: AutoBundleEntry, data: bytes | AutomaticReferenceImage, *, keyword_id: str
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
) -> tuple[tuple[JudgedItem, ...], frozenset[str], Mapping[str, str]]:
    """Audit items for ``(keyword, requirement_id)`` pairs; return the unjudgeable ids.

    Every distinct positive verifier image is judged, including every editor candidate.
    Same identity does not imply the same stated attributes. Returned ownership maps
    unique call item ids back to the durable keyword ids. Duplicate pixels of the same
    keyword need one judgement; another keyword needs its own stated-attribute check.
    """

    items: list[JudgedItem] = []
    missing: set[str] = set()
    owners: dict[str, str] = {}
    for candidate, requirement_id in candidates:
        projected = {
            item.record_id
            for item in bundle.verifier_projection
            if item.requirement_id == requirement_id
            and item.reference_role not in _NON_POSITIVE_ROLES
            and item.binding_strength in _POSITIVE_STRENGTHS
        }
        entries = [
            entry
            for entry in _keyword_entries(bundle, requirement_id)
            if entry.record_id in projected and not entry.reserve
        ]
        if not entries or any(
            entry.record_id not in projected for entry, _ in editor_entries(bundle, requirement_id)
        ):
            missing.add(candidate.keyword_id)
            continue
        seen: set[str] = set()
        for entry in entries:
            if entry.blob.blob_id in seen:
                continue
            seen.add(entry.blob.blob_id)
            # Protocol-bound call-local discriminator; never an editor image index.
            item_id = (
                candidate.keyword_id
                if len(seen) == 1
                else f"{candidate.keyword_id}_reference_{len(seen)}"
            )
            if item_id in owners:
                raise AutoReferenceIntegrityError("audit item identifiers collide")
            owners[item_id] = candidate.keyword_id
            items.append(
                JudgedItem(
                    keyword_id=item_id,
                    description=candidate.query,
                    reference=inline_reference(
                        entry, blobs[entry.blob.blob_id], keyword_id=item_id
                    ),
                    stated_attributes=candidate.stated_attributes,
                )
            )
    return tuple(items), frozenset(missing), MappingProxyType(owners)


def aggregate_reference_audit(
    run: JudgementRun, owners: Mapping[str, str]
) -> Mapping[str, tuple[AuditVerdict, ReferenceConsistency]]:
    """Qualify a keyword only after every participating image was actually judged.

    Budget exhaustion, omitted replies and unknown consistency cap the entire keyword.
    A source cannot be absent and present simultaneously; differing present judgements
    require correction when any reference finds a mismatch. A known contradictory
    reference drops the keyword only once all required judgements are complete.
    """

    grouped: dict[str, list[str]] = {}
    for item_id, keyword_id in owners.items():
        grouped.setdefault(keyword_id, []).append(item_id)
    result: dict[str, tuple[AuditVerdict, ReferenceConsistency]] = {}
    for keyword_id, item_ids in grouped.items():
        verdicts = {run.verdicts.get(item_id, "unsupported") for item_id in item_ids}
        agreements = {run.consistency.get(item_id, "unknown") for item_id in item_ids}
        if (
            not verdicts <= {"matches", "mismatch", "absent"}
            or not agreements
            <= {
                "consistent",
                "contradicts",
            }
            or ("absent" in verdicts and len(verdicts) != 1)
        ):
            result[keyword_id] = ("unsupported", "unknown")
        else:
            verdict: AuditVerdict = (
                "absent"
                if verdicts == {"absent"}
                else "mismatch"
                if "mismatch" in verdicts
                else "matches"
            )
            consistency: ReferenceConsistency = (
                "contradicts" if "contradicts" in agreements else "consistent"
            )
            result[keyword_id] = (verdict, consistency)
    return MappingProxyType(result)


@dataclass(frozen=True, slots=True)
class PreparedAutoReferences:
    """One route attempt's metadata and locators; never automatic-reference bytes."""

    overlay: AutoReferenceOverlay
    evidence: AutoReferenceEvidence
    bindings: tuple[ReferenceBinding, ...]
    images: Mapping[str, AutomaticReferenceEvidence]
    identity_items: tuple[DeferredIdentityItem, ...]
    # Registry-minted dispatch authority for these bytes; None only without a bundle.
    use: AutoReferenceUse | None = None
    # Separate from immutable planning evidence; None preserves the single-route contract.
    selected_edit_ids: frozenset[str] | None = None
    # R-238: the duty-carrying references this attempt sends, from the frozen bundle's rights.
    licence: tuple[LicenceEntry, ...] = ()


@dataclass(frozen=True, slots=True)
class DeferredIdentityItem:
    keyword_id: str
    description: str
    entry: AutoBundleEntry
    image: AutomaticReferenceImage
    stated_attributes: tuple[str, ...]

    def judged_item(self, user_reference_digests: frozenset[str]) -> JudgedItem:
        """The judge's item over the carrier; the bytes are released only at the call."""
        return JudgedItem(
            keyword_id=self.keyword_id,
            description=self.description,
            reference=inline_reference(self.entry, self.image, keyword_id=self.keyword_id),
            stated_attributes=self.stated_attributes,
            store_reference=self.entry.blob.blob_id not in user_reference_digests,
        )


def _reference_image(blob: AutoReferenceBlob, image_id: str) -> AutomaticReferenceImage:
    return AutomaticReferenceImage(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=ImageRole.REFERENCE,
            sha256=blob.sha256,
            media_type=ImageMediaType(blob.media_type),
            size=ImageSize(width=blob.width, height=blob.height),
            byte_count=blob.byte_count,
        ),
        blob=blob,
    )


@dataclass(frozen=True, slots=True)
class ReceivingEditor:
    """The configured editor a fresh freeze is chosen for, and its slots already taken."""

    capabilities: EditorCapabilities
    reserved_slots: int

    def __post_init__(self) -> None:
        if type(self.reserved_slots) is not int or self.reserved_slots < 0:
            raise ValueError("the receiving editor's reserved slots are invalid")


def _route_reference_limit(capabilities: EditorCapabilities) -> int:
    if capabilities.reference_support is ReferenceSupport.NONE:
        return 0
    return capabilities.max_reference_images


def automatic_reference_slots(
    capabilities: EditorCapabilities,
    policy: CorrectionPolicy,
    *,
    total_reference_limit: int,
    reserved_slots: int,
) -> int:
    """How many automatic pictures this editor may receive for this request.

    The freeze request and the route allocation share this rule, so a choice made for the
    configured editor is never larger than what its own route sends.
    """

    budget = policy.reference_budget(_route_reference_limit(capabilities))
    return max(0, min(budget, total_reference_limit) - reserved_slots)


@dataclass(slots=True)
class _Sent:
    binding_identity: tuple[object, ...]
    subject: str
    # The sub-span subject sent to the editor (None: support assembly reads the plan text).
    display: str | None
    bindings: list[ReferenceBinding]
    blob_id: str
    rights: AutoBundleRights
    parts: list[GenerationReferencePart] = field(default_factory=list)


def _joined_subject(parts: Sequence[GenerationReferencePart]) -> str:
    """The items of one picture, named as the S6 roster names them."""

    return ", ".join(dict.fromkeys(part.subject for part in parts))


def _picture_part(
    outcome: AutoKeywordOutcome,
    entry: AutoBundleEntry,
    binding: ReferenceBinding,
    named: str | None,
) -> GenerationReferencePart | str:
    """One item's own evidence on its frozen picture, or the reason it cannot be bound."""

    from image_correction.generation_references import GenerationReferencePart, _safe_description

    match = entry.concept_match
    if (
        match is None
        or match.assertion_sha256 is None
        or match.assertion_id != entry.candidate.source_assertion_id
    ):
        return "dropped_binding_conflict"
    if match.description is not None and not _safe_description(match.description):
        return "dropped_unsafe_transfer_text"
    subject = unicodedata.normalize("NFC", named or "")
    if not subject or len(subject) > MAX_REFERENCE_SUBJECT:
        return "dropped_subject_unresolved"
    try:
        return GenerationReferencePart(
            keyword_id=outcome.keyword_id,
            record_id=entry.record_id,
            subject=subject,
            match=match,
            allowed_transfers=tuple(sorted(binding.allowed_transfers)),
            prohibited_transfers=tuple(sorted(binding.prohibited_transfers)),
        )
    except ValueError:
        return "dropped_subject_unresolved"


def _join_refusal(parts: Sequence[GenerationReferencePart]) -> str | None:
    """Why one more item cannot share the picture's slot, or None."""

    from image_correction.generation_references import _part_transfers

    if not _part_transfers(parts) and any(part.allowed_transfers for part in parts):
        # Sharing would take away the permission another item was approved with.
        return "dropped_binding_conflict"
    if len(_joined_subject(parts)) > MAX_REFERENCE_SUBJECT:
        return "dropped_subject_unresolved"
    return None


def _item_part(
    outcome: AutoKeywordOutcome,
    part: GenerationReferencePart,
    asset_id: str | None,
    delivery: str | None,
) -> AutoItemPart:
    match = part.match
    return AutoItemPart(
        keyword_id=outcome.keyword_id,
        edit_ids=outcome.edit_ids,
        reference_asset_id=asset_id,
        subject=part.subject,
        concept_id=match.matched.concept_id,
        concept_name=match.matched.name,
        description=match.description,
        other_concept_ids=tuple(item.concept_id for item in match.other_shown),
        alone_unproven=delivery == "prefer_item_alone" and not match.item_alone,
    )


def _covering_pictures(
    entries_by_keyword: Mapping[str, Sequence[tuple[AutoBundleEntry, AutoProjectionEntry]]],
    picture_order: Mapping[str, int],
    *,
    cap: int,
    as_text: bool,
) -> frozenset[str]:
    """The pictures that cover the most items within ``cap``; empty when every picture fits.

    Repeatedly takes the picture that shows the most items still without one, ties by the frozen
    order. ``as_text``: an item of a picture that shows more is described and needs no slot.
    """

    shows: dict[str, set[str]] = {}
    for keyword_id, entries in entries_by_keyword.items():
        for entry, _ in entries:
            match = entry.concept_match
            if not (as_text and match is not None and match.other_shown):
                shows.setdefault(entry.binding.reference_asset_id, set()).add(keyword_id)
    if len(shows) <= cap:
        return frozenset()
    chosen: set[str] = set()
    covered: set[str] = set()
    while len(chosen) < cap:
        best = min(
            shows.keys() - chosen,
            key=lambda asset: (-len(shows[asset] - covered), picture_order.get(asset, 0), asset),
        )
        if shows[best] <= covered:
            break
        chosen.add(best)
        covered |= shows[best]
    return frozenset(chosen)


def _slot_bindings(item: _Sent) -> tuple[ReferenceBinding, ...]:
    """The slot's bindings; shared ones carry what every item allows and what any prohibits."""

    if len(item.parts) < 2:
        return tuple(item.bindings)
    from image_correction.generation_references import _part_transfers

    scope = {
        "allowed_transfers": frozenset(_part_transfers(item.parts)),
        "prohibited_transfers": frozenset(
            text for part in item.parts for text in part.prohibited_transfers
        ),
    }
    return tuple(binding.model_copy(update=scope) for binding in item.bindings)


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
    selected_edit_ids: frozenset[str] | None = None,
    selected_reference_ids: frozenset[str] | None = None,
    edit_plan: EditReferencePlan | None = None,
    reserved_slots: int = 0,
    transfer_reader_policy: StoreReaderPolicy | None = None,
) -> PreparedAutoReferences:
    """Allocate the frozen bundle to one route attempt (decision D14).

    ``reserved_slots`` are the route's reference slots already taken by the job's user-supplied
    references (E1c): they go first, so the automatic allocation gets what is left."""

    evidence = material.evidence
    bundle = material.bundle
    route_max = _route_reference_limit(capabilities)
    cap = automatic_reference_slots(
        capabilities,
        policy,
        total_reference_limit=total_reference_limit,
        reserved_slots=reserved_slots,
    )
    # Only a representative freeze names the assertion of each item, so only it may share a slot.
    selection = None if bundle is None else bundle.picture_selection
    picture_order = (
        {}
        if selection is None
        else {asset: index for index, asset in enumerate(selection.picture_order)}
    )
    edited = [
        item
        for item in evidence.keywords
        if item.decision == "reference_edit"
        and (selected_edit_ids is None or set(item.edit_ids) & selected_edit_ids)
    ]
    allocations: dict[tuple[str, str], AutoReferenceAllocation] = {}
    sent: dict[str, _Sent] = {}
    keyword_assets: dict[str, list[str]] = {item.keyword_id: [] for item in edited}
    identity_targets: list[AutoIdentityTarget] = []
    identity_items: list[DeferredIdentityItem] = []
    if edited and bundle is None:
        raise AutoReferenceIntegrityError("a reference edit needs its bundle")
    whole_set_drop: str | None = None
    if cloud_route:
        # D4: correction requests only local bundles, so no blob reaches a cloud editor.
        whole_set_drop = "dropped_cloud_destination"
    elif bundle is not None and (lapse := bundle_lapse(bundle, horizon)) is not None:
        whole_set_drop = (
            "dropped_bundle_ttl_insufficient" if lapse == "ttl" else "dropped_rights_expiring"
        )
    elif cap == 0:
        whole_set_drop = "dropped_by_route_cap"

    entries_by_keyword: dict[str, tuple[tuple[AutoBundleEntry, AutoProjectionEntry], ...]] = {}
    for outcome in edited:
        assert bundle is not None
        kept = material.evidence.catalogue_kept(outcome.requirement_id)
        entries = planned_editor_entries(
            bundle, outcome.requirement_id, kept=kept, edit_plan=edit_plan
        )
        # A planned exclusion is distinct from losing an eligible entry in pass selection.
        if selected_reference_ids is not None and entries:
            entries = tuple(
                (entry, projection)
                for entry, projection in entries
                if entry.binding.reference_asset_id in selected_reference_ids
            )
            if not entries:
                raise AutoReferenceIntegrityError("a reference edit lost its editor entries")
        entries_by_keyword[outcome.keyword_id] = entries
        target = positive_verifier_entry(
            bundle, outcome.requirement_id, kept=kept, edit_plan=edit_plan
        )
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
                DeferredIdentityItem(
                    keyword_id=outcome.keyword_id,
                    description=outcome.query,
                    entry=entry,
                    image=_reference_image(
                        material.blobs[entry.blob.blob_id],
                        editor_reference_image_id(entry.binding.reference_asset_id),
                    ),
                    stated_attributes=outcome.stated_attributes,
                )
            )

    covering: frozenset[str] = frozenset()
    if selection is not None:
        covering = _covering_pictures(
            entries_by_keyword,
            picture_order,
            cap=cap,
            as_text=evidence.part_delivery == "description_only",
        )
        if covering:
            # The freeze assumed more slots than this editor has: a picture that covers the
            # items leads each keyword, and every picture left out is recorded below.
            entries_by_keyword = {
                keyword_id: tuple(
                    sorted(
                        entries,
                        key=lambda pair: pair[0].binding.reference_asset_id not in covering,
                    )
                )
                for keyword_id, entries in entries_by_keyword.items()
            }

    def order(item: tuple[AutoKeywordOutcome, AutoBundleEntry]) -> tuple[object, ...]:
        outcome, entry = item
        return (
            bool(covering) and entry.binding.reference_asset_id not in covering,
            picture_order.get(entry.binding.reference_asset_id, 0),
            -entry.scores.fusion,
            -entry.scores.raw_cosine,
            entry.record_id,
            outcome.requirement_id,
        )

    phrase_drops: dict[tuple[str, str], tuple[StoreTransferPhraseDrop, ...]] = {}
    parts: dict[tuple[str, str], AutoReferencePart] = {}
    described: dict[tuple[str, str], AutoItemPart] = {}

    def record(outcome: AutoKeywordOutcome, entry: AutoBundleEntry, result: str) -> None:
        allocations[(outcome.keyword_id, entry.record_id)] = AutoReferenceAllocation(
            keyword_id=outcome.keyword_id,
            requirement_id=outcome.requirement_id,
            record_id=entry.record_id,
            reference_asset_id=entry.binding.reference_asset_id,
            blob_id=entry.blob.blob_id,
            rank=entry.rank,
            outcome=result,  # type: ignore[arg-type]
            transfer_phrase_drops=phrase_drops.get((outcome.keyword_id, entry.record_id), ()),
            part=parts.get((outcome.keyword_id, entry.record_id)),
        )

    def try_send(outcome: AutoKeywordOutcome, entry: AutoBundleEntry) -> str:
        if whole_set_drop is not None:
            return whole_set_drop
        rights_expiry = entry.rights.expires_at
        # Check the member's own rights at the editor's send horizon.
        if rights_expiry is not None and rights_expiry <= horizon:
            return "dropped_rights_expiring"
        binding = entry.binding
        if (
            binding.decision is not BindingDecision.ACCEPTED
            or binding.requirement_id != outcome.requirement_id
            or binding.reference_sha256 != entry.blob.blob_id
        ):
            return "dropped_binding_conflict"
        assert bundle is not None
        certified = certified_transfer_entry(
            entry, bundle.transfer_reader_policy, transfer_reader_policy
        )
        if certified is None:
            return "dropped_unsafe_transfer_text"
        phrase_drops[(outcome.keyword_id, entry.record_id)] = tuple(
            StoreTransferPhraseDrop(
                phrase_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                transfer_role="allowed",
                outcome="dropped_unsafe_transfer_text",
            )
            for text in sorted(binding.allowed_transfers - certified.binding.allowed_transfers)
        )
        binding = certified.binding
        # A sub-span keyword names its own subject (C11 round 2, Q2); the parent's text is mixed.
        named = (
            outcome.subject
            if outcome.subject is not None
            else plan_reference_subject(plan.requirements, (outcome.requirement_id,))
        )
        subject = " ".join((named or "").split()).casefold()
        own: list[GenerationReferencePart] = []
        if selection is not None:
            part = _picture_part(outcome, entry, binding, named)
            if isinstance(part, str):
                return part
            assert part.match.assertion_sha256 is not None  # checked by ``_picture_part``
            parts[(outcome.keyword_id, entry.record_id)] = AutoReferencePart(
                subject=part.subject,
                concept_id=part.match.matched.concept_id,
                assertion_id=part.match.assertion_id,
                assertion_sha256=part.match.assertion_sha256,
                allowed_transfers=part.allowed_transfers,
                prohibited_transfers=part.prohibited_transfers,
            )
            if evidence.part_delivery == "description_only" and part.match.other_shown:
                if part.match.description is None:
                    return "dropped_description_unavailable"
                described.setdefault(
                    (outcome.keyword_id, part.match.assertion_id),
                    _item_part(outcome, part, None, evidence.part_delivery),
                )
                return "description_only"
            own.append(part)
        if outcome.ledger_requirement_id is not None:
            # The knowledge service keyed the binding by the keyword key; the editor binds it to
            # the ledger requirement its covering edits name. Only an outcome the evidence proves
            # a recorded sub-span (``_validate_sub_span_keywords``) gets here; any other key stays
            # unbound and support assembly refuses it (fail closed).
            binding = binding.model_copy(update={"requirement_id": outcome.ledger_requirement_id})
        identity: tuple[object, ...] = (
            binding.reference_version_id,
            binding.reference_sha256,
            binding.reference_role,
            binding.binding_strength,
            # Each item of a shared picture keeps its own permission; the slot itself must be
            # the same picture under the same rights and the same certified transfer policy.
            *(
                (binding.allowed_transfers, binding.prohibited_transfers)
                if selection is None
                else (entry.rights, entry.blob, binding.store_transfer_proof)
            ),
        )
        asset_id = binding.reference_asset_id
        prior = sent.get(asset_id)
        if prior is not None:
            if prior.binding_identity != identity or (
                selection is None and prior.subject != subject
            ):
                return "dropped_binding_conflict"
            held = {part.keyword_id for part in prior.parts}
            added = [part for part in own if part.keyword_id not in held]
            if added and (refused := _join_refusal([*prior.parts, *added])) is not None:
                return refused
            prior.parts.extend(added)
            if all(item.requirement_id != binding.requirement_id for item in prior.bindings):
                prior.bindings.append(binding)
            keyword_assets[outcome.keyword_id].append(asset_id)
            return "sent"
        if len(sent) >= cap:
            return "dropped_by_cap"
        sent[asset_id] = _Sent(
            binding_identity=identity,
            subject=subject,
            display=outcome.subject,
            bindings=[binding],
            blob_id=entry.blob.blob_id,
            rights=entry.rights,
            parts=own,
        )
        keyword_assets[outcome.keyword_id].append(asset_id)
        return "sent"

    tops = sorted(
        (
            (outcome, entries[0][0])
            for outcome in edited
            if (entries := entries_by_keyword[outcome.keyword_id])
        ),
        key=order,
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
    top_entries = {outcome.keyword_id: entry for outcome, entry in tops}
    for outcome, entry in extras:
        keyword_id = outcome.keyword_id
        if top_outcome[keyword_id] not in {"sent", "description_only"}:
            # An extra is never sent without its keyword's top; it carries the top's reason. A
            # top delivered as its description was accepted, so a picture may still follow it.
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
    by_keyword = {item.keyword_id: item for item in edited}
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
        item_parts=(
            *(
                _item_part(by_keyword[part.keyword_id], part, asset_id, evidence.part_delivery)
                for asset_id, slot in sent.items()
                for part in slot.parts
            ),
            *described.values(),
        ),
    )
    bindings = tuple(binding for item in sent.values() for binding in _slot_bindings(item))
    images = MappingProxyType(
        {
            asset_id: AutomaticReferenceEvidence(
                reference_asset_id=asset_id,
                image_id=editor_reference_image_id(asset_id),
                image=_reference_image(
                    material.blobs[item.blob_id], editor_reference_image_id(asset_id)
                ),
                subject=item.display if len(item.parts) < 2 else _joined_subject(item.parts),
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
        selected_edit_ids=selected_edit_ids,
        licence=_sent_licence(sent),
    )


def _sent_licence(sent: Mapping[str, _Sent]) -> tuple[LicenceEntry, ...]:
    """Prepare duty records for allocated assets; finalization checks actual dispatch."""

    entries = (
        licence_entry(
            reference_asset_id=asset_id,
            use="editor",
            license_id=item.rights.license_id,
            rights_holder=item.rights.rights_holder,
            attribution_duties=item.rights.attribution_duties,
            rights_policy_id=item.rights.policy_id,
            rights_version_id=item.rights.version_id,
            rights_payload_sha256=item.rights.payload_sha256,
        )
        for asset_id, item in sent.items()
    )
    return tuple(LicenceEntry.model_validate(item) for item in entries if item is not None)


def _dispatched_allocations(
    evidence: AutoReferenceEvidence,
    allocations: Iterable[AutoReferenceAllocation],
    dispatched: Collection[str],
    sent_bindings: Collection[tuple[str, str, str, str]] | None,
) -> tuple[AutoReferenceAllocation, ...]:
    image_ids = set(dispatched)
    ledger_ids = {item.requirement_id: item.ledger_id for item in evidence.keywords}
    return tuple(
        item
        for item in allocations
        if item.outcome == "sent"
        and (image_id := editor_reference_image_id(item.reference_asset_id)) in image_ids
        and (
            sent_bindings is None
            or (
                image_id,
                ledger_ids.get(item.requirement_id, item.requirement_id),
                item.record_id,
                item.blob_id,
            )
            in sent_bindings
        )
    )


def _candidate_licence(
    result: CorrectionPipelineResult, prepared: PreparedAutoReferences
) -> tuple[LicenceEntry, ...]:
    # A verifier-only result or an attempt that returned no candidate adds no editor duties.
    if (
        not prepared.licence
        or not result.dispatched_reference_ids
        or result.final_candidate is None
    ):
        return ()
    receipts = result.editor_receipts
    bindings = (
        {
            (item.image_id, requirement_id, item.store_record_id, item.blob_sha256)
            for receipt in receipts
            for item in receipt.automatic
            if item.store_record_id is not None
            for requirement_id in item.requirement_ids
        }
        if receipts
        else None
    )
    assets = {
        item.reference_asset_id
        for item in _dispatched_allocations(
            prepared.evidence,
            prepared.overlay.allocations,
            result.dispatched_reference_ids,
            bindings,
        )
    }
    return tuple(entry for entry in prepared.licence if entry.reference_asset_id in assets)


def edit_reference_payload(
    record: AutoReferenceRecord | None,
    dispatched: Collection[str],
    dispatched_users: Collection[str] = (),
    dispatches: int = 0,
    *,
    sent_bindings: Collection[tuple[str, str, str, str]] | None = None,
) -> dict[str, object]:
    """Reconcile the edit roster with calls that crossed the editor dispatch boundary."""

    sent_ids = set(dispatched)
    user_ids = set(dispatched_users)
    counts = {
        "sent": len(sent_ids),
        "user_sent": len(user_ids),
        "wire_sent": len(sent_ids) + len(user_ids),
        "dispatches": dispatches,
    }
    if record is None:
        return {
            **counts,
            "found": 0,
            "dropped": {},
            "abstained": {},
            "reserve_used": 0,
            "genuine_no_match": 0,
        }
    evidence = record.evidence
    allocations = record.overlay.allocations
    sent = {
        (item.requirement_id, item.record_id): item
        for item in _dispatched_allocations(evidence, allocations, sent_ids, sent_bindings)
    }
    catalogue = evidence.catalogue_references
    drops: Counter[str] = Counter(row.disposition for row in catalogue or () if not row.verified)
    for item in allocations:
        if item.outcome != "sent":
            drops[item.outcome] += 1
        elif (item.requirement_id, item.record_id) not in sent:
            drops["editor_not_dispatched"] += 1
    allocated = {(item.requirement_id, item.record_id) for item in allocations}
    if catalogue is not None:
        drops["not_assigned_to_edit"] += sum(
            row.verified and (row.requirement_id, row.record_id) not in allocated
            for row in catalogue
        )
        if evidence.frozen_candidate_count is not None:
            drops["not_editor_input"] += evidence.frozen_candidate_count - len(catalogue)
    selection = evidence.catalogue_selection or {}
    abstained = Counter(
        reason
        for reason in selection.values()
        if reason not in {"picked", "frozen_catalogue_bound"}
    )
    abstained.update(item.reason for item in evidence.excluded)
    if evidence.retrieval_failure:
        abstained[evidence.retrieval_failure] += 1
    no_match = {key for key, reason in selection.items() if reason == "pool_empty"}
    no_match.update(evidence.empty_pool_requirement_ids)
    return {
        **counts,
        "found": (
            len(allocations)
            if evidence.frozen_candidate_count is None
            else evidence.frozen_candidate_count
        ),
        "dropped": {reason: count for reason, count in sorted(drops.items()) if count},
        "abstained": dict(sorted(abstained.items())),
        "reserve_used": sum(
            row.disposition == "verified_reserve" and (row.requirement_id, row.record_id) in sent
            for row in catalogue or ()
        ),
        "genuine_no_match": len(no_match),
    }


def finalize_result(
    result: CorrectionPipelineResult,
    prepared: PreparedAutoReferences,
    *,
    judge: JudgeCallable | None,
    max_identity_reference_images: int,
    max_extra_calls: int | None,
    owner_run_id: str,
    remaining_seconds: Callable[[], float],
    record_replies: Callable[[tuple[JudgeReply, ...]], None],
    verification_only: bool = False,
    user_reference_digests: frozenset[str] = frozenset(),
) -> CorrectionPipelineResult:
    """Attach the route record; judge identity on a PASSED candidate; cap gaps.

    ``record_replies`` stores every received identity reply as a job artifact before
    the record names its digest (T9); a storage failure propagates and fails the
    attempt rather than leave a digest without its reply.
    """

    identity: tuple[AutoIdentityJudgement, ...] = ()
    template: str | None = None
    digests: tuple[str, ...] = ()
    caps = set(prepared.evidence.cap_reasons)
    edited = [
        item
        for item in prepared.evidence.keywords
        if item.decision == "reference_edit"
        and (prepared.selected_edit_ids is None or set(item.edit_ids) & prepared.selected_edit_ids)
    ]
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
                items=tuple(
                    item.judged_item(user_reference_digests) for item in prepared.identity_items
                ),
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
                    reference_consistency=run.consistency.get(  # type: ignore[arg-type]
                        keyword_id, "unknown"
                    ),
                )
                for keyword_id, verdict in run.verdicts.items()
            )
            if run.calls:
                record_replies(run.replies)
                template = run.template_sha256
                digests = run.response_sha256s
            # T2: a match against a reference that contradicts the keyword or a stated
            # attribute, or whose consistency is unknown, is not a confirmed identity.
            if any(not item.confirmed for item in identity):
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
        licence=() if verification_only else _candidate_licence(result, prepared),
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
                trusted_visual_evidence=decision.trusted_visual_evidence,
            )
    # Construction re-runs every result validator.
    return CorrectionPipelineResult(**fields)


def _delivered_attachment(result: CorrectionPipelineResult) -> InlineImageAttachment | None:
    image = result.final_candidate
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
    "ReceivingEditor",
    "aggregate_reference_audit",
    "allocate_references",
    "audit_items",
    "automatic_reference_slots",
    "bundle_blob_ids",
    "covering_edit_ids",
    "editor_entries",
    "editor_reference_image_id",
    "entity_requirement_ids",
    "finalize_result",
    "inline_reference",
    "positive_verifier_entry",
]
