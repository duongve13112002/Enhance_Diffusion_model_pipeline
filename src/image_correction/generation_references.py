"""Generation reference allocation, roster and frozen bundle (GEN-RETRIEVAL, N078 3.2).

Fail-closed invariant (an allowlist, not a denylist): a retrieved image reaches the
generator only when every test below passes, and every other image gets exactly one
recorded outcome.

1. The bundle is owned by the ``generation_retrieval`` principal, its keyword set equals
   the requested keywords and its blobs equal its members (``GenerationBundleMaterial``).
2. The image is in the editor projection of its keyword (rights and role allow it as a
   model input), its binding is accepted for that requirement and that blob, and its
   transfer phrases are image-name-free.
3. Its keyword has a subject that resolves to exactly one safe noun (PM answer Q2,
   checked by the open-vocabulary ``generation_keyword_gate``); a subject that does not is
   refused, never guessed.
4. The route is local and the bundle outlives the job horizon (PM answer Q3: a cloud
   generator receives no references here; a rights-checked cloud mode is GEN-GEMINI).
5. The asset fits the cap of distinct assets, with tops first.

Allocation order equals the correction allocator (``auto_references.allocate_references``)
for original keywords: one top per keyword by (-fusion, -raw cosine, record id,
requirement id), then extras up to ``per_keyword_max_references`` of the same identity.
Keywords of the caller-enhanced prompt form a later tier, so they never displace an
original keyword. Over the cap the lowest tops are dropped (``dropped_by_cap``), which is
not a verification gap; losing a mandatory top for any other reason is recorded as a cap
reason. Roster indexes are 1..N in send order; the compiler here is the only source of
image-index tokens, and a prompt that already names one drops every reference.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from types import MappingProxyType
from typing import Final, Literal, Self, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

from image_correction.auto_reference_client import BundleBlobReads
from image_correction.auto_references import editor_entries
from image_correction.concept_selection_schema import OUTCOMES, PICKED, selection_outcome_available
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.generation_keyword_gate import generation_subject_is_safe
from image_correction.knowledge_auto_bundles import (
    GENERATION_PRINCIPAL_ID,
    AutoBundleEntry,
    AutoBundleError,
    AutoProjectionEntry,
    AutoReferenceBundle,
    ConceptPictureDrop,
    PictureConceptMatch,
    blob_ids_of,
    bundle_lapse,
    certified_transfer_entry,
    normalize_ingress_text,
)
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.licence_provenance import LicenceDuty
from image_correction.merged_concept_evidence import MergedConceptEvidence
from image_correction.reference_prompt_compiler import prompt_image_indexes
from image_correction.references import BindingDecision, StoreReaderPolicy, StoreTransferPhraseDrop
from image_correction.route_a_evidence import (
    RouteAConceptRow,
    picture_binding_outcome,
    route_a_reference_outcome,
)
from image_correction.variant_selection import (
    TieRule,
    VariantDecision,
    VariantReading,
    select_variant,
)

GENERATION_BUNDLE_VERSION: Final = "generation-reference-bundle-v1"

# Artifact-bound roster text. The profile pins both the identifier and the text digest.
PART_TEMPLATE_ID: Final = "generation_reference_part_v01"
_PART_TEXT: Final = "{label}: take only the requested concepts from this picture. {concepts}"
_DESCRIPTION_TEXT: Final = "Use these descriptions for the requested concepts. {concepts}"
_PART_REFERENCE_TEXT: Final = "{label}: reference for the {concepts}."
PART_TEMPLATE_SHA256: Final = hashlib.sha256(
    f"{PART_TEMPLATE_ID}\0{_PART_TEXT}\0{_DESCRIPTION_TEXT}\0{_PART_REFERENCE_TEXT}".encode()
).hexdigest()
PartDelivery = Literal["picture_and_description", "description_only", "prefer_item_alone"]
GenerationKeywordSource = Literal["original", "caller_enhanced"]
EnhancedKeywordsSource = Literal[
    "none", "caller_enhanced", "caller_enhanced_untrusted", "caller_enhanced_unavailable"
]
KeywordStatus = Literal["request", "query_unsupported", "keyword_limit_exceeded"]
Resolution = Literal[
    "matched", "no_match_above_threshold", "not_retrieved", "retrieval_unavailable"
]
AllocationOutcome = Literal[
    "sent",
    "dropped_by_cap",
    "dropped_generator_reference_limit",
    "dropped_editor_reference_limit",
    "dropped_by_keyword_limit",
    "dropped_binding_conflict",
    "dropped_unsafe_transfer_text",
    "dropped_subject_unresolved",
    "dropped_description_unavailable",
    "dropped_rights_expiring",
    # The bundle's age limit (service max_age_seconds), not an entry's rights, ends before the
    # job horizon (R3-BUNDLE-TTL).
    "dropped_bundle_ttl_insufficient",
    "dropped_cloud_destination",
    "dropped_not_editor_input",
    # R3-REF-VERIFY (R-250): the VLM judged the reference against the original request.
    "dropped_reference_conflict",
    "dropped_reference_off_concept",
    "dropped_reference_unknown",
    "dropped_reference_unverified",
    # R3-MERGED-VLM: the merged step's concept judgement removed the reference.
    "dropped_concept_excluded",
    "dropped_concept_unclear",
    "dropped_concept_unavailable",
    "dropped_concept_unbound",
    "dropped_concept_ambiguous",
    # Decision 357: another variant of the keyword was chosen (no cap), or no variant could be
    # chosen (a tie under ``drop_keyword``, an unproven negation, every variant denied; capped).
    "dropped_variant_not_selected",
    "dropped_variant_ambiguous",
]
# R3-REF-VERIFY: the verdict that removed a reference, by allocation outcome.
VERIFICATION_DROP_OUTCOMES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "drop_conflict": "dropped_reference_conflict",
        "drop_off_concept": "dropped_reference_off_concept",
        "unknown": "dropped_reference_unknown",
        "unverified": "dropped_reference_unverified",
    }
)
# Protocol-bound: a verification that could not complete sends no reference (R-250).
REFERENCE_VERIFICATION_UNAVAILABLE: Final = "reference_verification_unavailable"
# R3-MERGED-VLM: the allocation outcome each concept drop outcome records. Excluded and unclear
# concepts drop without a cap; an unavailable call, an unbound and an ambiguous reference cap.
MERGED_DROP_OUTCOMES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "excluded": "dropped_concept_excluded",
        "unclear": "dropped_concept_unclear",
        "unavailable": "dropped_concept_unavailable",
        "unbound": "dropped_concept_unbound",
        "ambiguous": "dropped_concept_ambiguous",
    }
)
MERGED_VLM_UNAVAILABLE: Final = "merged_vlm_unavailable"
CONCEPT_UNBOUND: Final = "concept_unbound"
CONCEPT_BINDING_AMBIGUOUS: Final = "concept_binding_ambiguous"
# Protocol-bound: the cap reason that a merged drop outcome other than the unavailable call adds.
_MERGED_CAP_BY_OUTCOME: Final[Mapping[str, str]] = MappingProxyType(
    {
        "dropped_concept_unbound": CONCEPT_UNBOUND,
        "dropped_concept_ambiguous": CONCEPT_BINDING_AMBIGUOUS,
    }
)
# Protocol-bound: correction gets no frozen bundle that holds a reference the VLM did not keep.
FROZEN_MEMBER_UNVERIFIED: Final = "frozen_member_unverified"
RosterStyle = Literal["qwen_angle", "picture_n", "image_n", "caption"]
ROSTER_STYLES: Final = frozenset({"qwen_angle", "picture_n", "image_n", "caption"})
# Protocol-bound: tier of a keyword source in the allocation order (original first).
_TIER: Final[Mapping[str, int]] = MappingProxyType({"original": 0, "caller_enhanced": 1})
# Protocol-bound: outcome that, for a mandatory keyword's top, becomes a recorded cap
# reason. ``dropped_by_cap`` (the configured total limit) is deliberately absent: the
# user decided that over the cap keeps at least one image per keyword by score and the
# job still passes ("Như bước sửa"); ``dropped_by_keyword_limit`` only concerns extras.
# A verification drop is absent too: removing a conflicting reference is the check
# working, not a gap (R-225); only an incomplete verification is capped.
_CAP_REASON_BY_OUTCOME: Final[Mapping[str, str]] = MappingProxyType(
    {
        "dropped_generator_reference_limit": "generator_reference_limit",
        "dropped_editor_reference_limit": "editor_reference_limit",
        "dropped_binding_conflict": "reference_binding_conflict",
        "dropped_unsafe_transfer_text": "reference_transfer_unsafe",
        "dropped_subject_unresolved": "reference_subject_unresolved",
        "dropped_description_unavailable": "reference_description_unavailable",
        "dropped_rights_expiring": "reference_rights_expiring",
        "dropped_bundle_ttl_insufficient": "bundle_ttl_insufficient",
        "dropped_cloud_destination": "cloud_references_forbidden",
        "dropped_not_editor_input": "reference_not_usable",
        "dropped_variant_ambiguous": "variant_ambiguous",
    }
)
# Protocol-bound: failure and cap reason of an original ledger that is not COMPLETE + TRUSTED.
LEDGER_UNTRUSTED: Final = "ledger_untrusted"
# Protocol-bound allowlist of every cap reason a generation bundle can carry.
CAP_REASONS: Final = frozenset(
    {
        *_CAP_REASON_BY_OUTCOME.values(),
        LEDGER_UNTRUSTED,
        REFERENCE_VERIFICATION_UNAVAILABLE,
        MERGED_VLM_UNAVAILABLE,
        CONCEPT_UNBOUND,
        CONCEPT_BINDING_AMBIGUOUS,
        "retrieval_unavailable",
        "negation_scope_unproven",
        "query_unsupported",
    }
)


class GenerationReferenceError(ValueError):
    """Generation reference material or an allocation request is inconsistent."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


@dataclass(frozen=True, slots=True)
class GenerationKeyword:
    """One affirmative ENTITY keyword of a generation job, in rank order.

    ``requirement_id`` is the id sent to the knowledge service (unique across both
    ledgers); ``ledger_requirement_id`` is the id inside the ledger that owns it.
    ``subject`` is the truthful noun for the roster (None when it cannot be resolved).
    """

    keyword_id: str
    requirement_id: str
    ledger_requirement_id: str
    source: GenerationKeywordSource
    query: str
    status: KeywordStatus
    subject: str | None
    stated_attributes: tuple[str, ...] = ()
    facets: tuple[tuple[str, str], ...] = ()
    # Decision 446: the ENTITY requirement's source offsets into the prompt the keyword came from
    # (the original or the caller-enhanced text, per ``source``); route A cuts the keyword's
    # sentence from them. Never part of a bundle record or digest.
    source_span: tuple[int, int] | None = None
    refusal_code: str | None = None
    entity_span_query: str | None = None
    entity_span: tuple[int, int] | None = None
    # Bound entity excerpt, which may be shorter than the composed query. Request-local only.
    source_span_text: str | None = field(default=None, repr=False)

    @property
    def can_judge(self) -> bool:
        return self.status == "request" or (
            self.status == "query_unsupported" and self.entity_span_query is not None
        )

    @property
    def mandatory(self) -> bool:
        return self.source == "original"


class GenerationKeywordRecord(_Model):
    keyword_id: str = Field(min_length=1, max_length=64)
    requirement_id: RegistryId
    ledger_requirement_id: RegistryId
    source: GenerationKeywordSource
    mandatory: StrictBool
    query: str = Field(min_length=1, max_length=4_096)
    status: KeywordStatus
    resolution: Resolution
    subject: str | None
    stated_attributes: tuple[str, ...]
    facets: tuple[tuple[str, str], ...]
    picture_drop_reason: ConceptPictureDrop | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class GenerationExcludedRecord(_Model):
    source: GenerationKeywordSource
    ledger_requirement_id: RegistryId
    reason: str = Field(min_length=1, max_length=64)


class GenerationReferencePart(_Model):
    keyword_id: str
    record_id: str
    subject: str = Field(min_length=1, max_length=256)
    match: PictureConceptMatch
    allowed_transfers: tuple[str, ...]
    prohibited_transfers: tuple[str, ...]

    @model_validator(mode="after")
    def validate_prompt_data(self) -> Self:
        texts = (
            self.subject,
            self.match.matched.name,
            *(item.name for item in self.match.other_shown),
        )
        if any(
            not generation_subject_is_safe(text) or prompt_image_indexes(text) for text in texts
        ):
            raise ValueError("reference part has an unsafe name")
        description = self.match.description
        if description is not None and not _safe_description(description):
            raise ValueError("reference part has unsafe description text")
        return self


def _safe_description(text: str) -> bool:
    return not prompt_image_indexes(text) and all(
        char == "\n" or unicodedata.category(char) not in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        for char in text
    )


class GenerationAllocationRecord(_Model):
    keyword_id: str
    requirement_id: RegistryId
    record_id: str = Field(min_length=1, max_length=256)
    reference_asset_id: RegistryId
    blob_id: Sha256Digest
    rank: StrictInt = Field(ge=1)
    fusion: StrictFloat = Field(ge=0.0, le=1.0)
    raw_cosine: StrictFloat = Field(ge=-1.0, le=1.0)
    outcome: AllocationOutcome
    transfer_phrase_drops: tuple[StoreTransferPhraseDrop, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    part: GenerationReferencePart | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class GenerationReferenceRecord(_Model):
    """One image sent to the generator; ``roster_index`` is its 1-based position."""

    roster_index: StrictInt = Field(ge=1)
    reference_asset_id: RegistryId
    reference_version_id: RegistryId
    blob_id: Sha256Digest
    media_type: Literal["image/jpeg", "image/png", "image/webp"]
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    byte_size: StrictInt = Field(ge=1)
    record_id: str = Field(min_length=1, max_length=256)
    keyword_ids: tuple[str, ...] = Field(min_length=1)
    requirement_ids: tuple[RegistryId, ...] = Field(min_length=1)
    subject: str = Field(min_length=1, max_length=256)
    reference_role: str
    binding_strength: str
    allowed_transfers: tuple[str, ...]
    fusion: StrictFloat = Field(ge=0.0, le=1.0)
    raw_cosine: StrictFloat = Field(ge=-1.0, le=1.0)
    # GEN-PIPELINE PM-1: the frozen rights policy and its licence terms. The digest binds
    # them, so a duty recorded for a result is the one the policy had when it was retrieved.
    rights_policy_id: RegistryId
    rights_version_id: RegistryId
    rights_payload_sha256: Sha256Digest
    # Protocol-bound: these copies feed ``LicenceEntry`` (``licence_provenance``: 512, 1,024, 32
    # duties of 1,024 characters each, a hash-bound durable record), so the record keeps the same
    # widths; a wider copy would be admitted here and refused when the result records its licence.
    # The duty item width is the licence record's own type, not a second literal.
    license_id: str | None = Field(max_length=512)
    rights_holder: str | None = Field(max_length=1_024)
    attribution_duties: tuple[LicenceDuty, ...] = Field(max_length=32)
    # Batch E1b (decision 351): the depicted concept's kind when the asset carries one. Absent
    # from the serialized form (and so from every digest) while None.
    concept_kind: str | None = Field(default=None, exclude_if=lambda value: value is None)
    parts: tuple[GenerationReferencePart, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    part_delivery: PartDelivery | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_parts(self) -> Self:
        if bool(self.parts) != (self.part_delivery is not None):
            raise ValueError("a picture's parts and delivery policy are bound together")
        if self.parts and (
            tuple(part.keyword_id for part in self.parts) != self.keyword_ids
            or self.parts[0].record_id != self.record_id
            or self.parts[0].subject != self.subject
            or self.allowed_transfers != _part_transfers(self.parts)
        ):
            raise ValueError("the picture roster does not match its approved bindings")
        return self

    @property
    def description_only(self) -> bool:
        return self.part_delivery == "description_only" and bool(self.parts[0].match.other_shown)


def _part_transfers(parts: Sequence[GenerationReferencePart]) -> tuple[str, ...]:
    allowed = set(parts[0].allowed_transfers)
    for part in parts:
        allowed.intersection_update(part.allowed_transfers)
        allowed.difference_update(part.prohibited_transfers)
    return tuple(sorted(allowed))


def retained_picture_parts(
    reference: GenerationReferenceRecord, allocations: Sequence[GenerationAllocationRecord]
) -> GenerationReferenceRecord | None:
    """Rebase the physical picture onto its independently surviving bindings."""

    sent = {
        item.keyword_id: item
        for item in allocations
        if item.outcome == "sent"
        and (item.reference_asset_id, item.blob_id)
        == (reference.reference_asset_id, reference.blob_id)
    }
    parts = tuple(part for part in reference.parts if part.keyword_id in sent)
    if not parts:
        return None
    first = sent[parts[0].keyword_id]
    return reference.model_copy(
        update={
            "parts": parts,
            "keyword_ids": tuple(part.keyword_id for part in parts),
            "requirement_ids": tuple(sent[part.keyword_id].requirement_id for part in parts),
            "record_id": first.record_id,
            "subject": parts[0].subject,
            "allowed_transfers": _part_transfers(parts),
            "fusion": first.fusion,
            "raw_cosine": first.raw_cosine,
        }
    )


def frozen_picture_evidence_matches(
    bundle: GenerationReferenceBundle, service: AutoReferenceBundle
) -> bool:
    """Rebind durable part evidence to its source reply before a job resumes or replays."""

    if not any(row.part is not None for row in bundle.allocations):
        return True
    if service.picture_selection is None:
        return False
    entries = {
        (word.requirement_id, item.record_id): item
        for word in service.keywords
        for item in word.entries
    }
    for row in bundle.allocations:
        if row.part is None:
            if row.outcome == "sent":
                return False
            continue
        entry = entries.get((row.requirement_id, row.record_id))
        if entry is None or (
            entry.binding.reference_asset_id,
            entry.blob.blob_id,
            entry.concept_match,
        ) != (row.reference_asset_id, row.blob_id, row.part.match):
            return False
        policy = service.transfer_reader_policy
        certified = certified_transfer_entry(entry, policy, policy)
        if certified is None or (
            set(row.part.allowed_transfers) != certified.binding.allowed_transfers
            or set(row.part.prohibited_transfers) != certified.binding.prohibited_transfers
        ):
            return False
    return True


# Safety-bound: the longest verdict reason kept as evidence (a short sentence).
MAX_VERDICT_REASON_CHARACTERS: Final = 512


def reference_record_ids(
    allocations: Sequence[GenerationAllocationRecord], reference: GenerationReferenceRecord
) -> frozenset[str]:
    """The records that govern one reference: its own and those of every keyword merged into it.

    The allocator merges a second keyword into an existing reference by asset and blob, so a
    shared reference is governed by every sent (or already dropped) allocation of that image.
    """

    if reference.parts:
        return frozenset(part.record_id for part in reference.parts)
    live = {"sent", *MERGED_DROP_OUTCOMES.values(), *VERIFICATION_DROP_OUTCOMES.values()}
    return frozenset(
        {reference.record_id}
        | {
            item.record_id
            for item in allocations
            if item.outcome in live
            and (item.reference_asset_id, item.blob_id)
            == (reference.reference_asset_id, reference.blob_id)
        }
    )


class GenerationReferenceVerdictRecord(_Model):
    """One retrieved reference and the VLM verdict on it (R3-REF-VERIFY).

    ``reference_id`` is the wire id the VLM saw (``R`` + the retrieved roster index);
    the verdict is bound to the reference by its asset id and blob digest, never by name.
    ``unknown`` is the VLM's own answer (decision 286c: it drops only this reference);
    ``unverified`` means no valid verdict exists. Neither is ever a keep.
    """

    reference_id: str = Field(pattern=r"^R[1-9][0-9]{0,2}(?:K[1-9][0-9]{0,2})?$")
    reference_asset_id: RegistryId
    blob_id: Sha256Digest
    verdict: Literal["keep", "drop_conflict", "drop_off_concept", "unknown", "unverified"]
    reason: str | None = Field(min_length=1, max_length=MAX_VERDICT_REASON_CHARACTERS)
    keyword_id: str | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_reason(self) -> Self:
        if (self.verdict == "unverified") != (self.reason is None):
            raise ValueError("a verdict needs its reason and an unverified reference has none")
        return self


RefillStatus = Literal["verified", "unavailable", "none_available"]
# Protocol-bound: the drop reason of a refill candidate whose verification call failed (decision
# 477: the candidate is never sent and the first-round verdicts stand).
REFILL_VERIFICATION_UNAVAILABLE: Final = "refill_verification_unavailable"
# Protocol-bound: the reason a dropped reference got no refill because its keyword had no approved
# candidate left (decision 477).
REFILL_NONE_AVAILABLE: Final = "refill_none_available"
_REFILL_CODE: Final = r"^[a-z][a-z0-9_]{0,63}$"


class GenerationReferenceRefillRecord(_Model):
    """One refill of a verifier-dropped reference by the next approved extra of its keyword.

    ``replaces_*`` names the dropped reference (possibly itself an earlier refill) and
    ``candidate_*`` the extra that took its place. ``verified`` rows hold the candidate's own
    verdict, which is also a row of the verification's ``verdicts`` (``reference_id``);
    ``unavailable`` rows name a candidate whose call failed (``failure`` is the closed code of
    the call; the candidate is never sent and keeps its ``dropped_by_keyword_limit`` outcome);
    ``none_available`` rows name a drop that had no approved candidate. ``call`` is the ordinal
    of the verification call that carried the candidate and ``call_id`` the provider's own id of
    that call when it has one (the ledger id of a Claude call).
    """

    keyword_id: str = Field(min_length=1, max_length=64)
    replaces_record_id: str = Field(min_length=1, max_length=256)
    replaces_asset_id: RegistryId
    replaces_blob_id: Sha256Digest
    status: RefillStatus
    candidate_record_id: str | None = Field(min_length=1, max_length=256)
    candidate_asset_id: RegistryId | None
    candidate_blob_id: Sha256Digest | None
    reference_id: str | None = Field(pattern=r"^R[1-9][0-9]{0,2}$")
    verdict: Literal["keep", "drop_conflict", "drop_off_concept", "unknown"] | None
    call: StrictInt | None = Field(ge=1)
    call_id: str | None = Field(min_length=1, max_length=128)
    failure: str | None = Field(pattern=_REFILL_CODE)
    # The closed reason a dropped reference got no replacement from this step (never sent):
    # ``refill_verification_unavailable`` (the candidate's call failed; ``failure`` is the call's
    # code) or ``refill_none_available`` (no approved candidate was left).
    drop_reason: str | None = Field(pattern=_REFILL_CODE)

    @model_validator(mode="after")
    def validate_row(self) -> Self:
        expected_reason = {
            "verified": None,
            "unavailable": REFILL_VERIFICATION_UNAVAILABLE,
            "none_available": REFILL_NONE_AVAILABLE,
        }[self.status]
        if self.drop_reason != expected_reason:
            raise ValueError("a refill row records the reason its step sent nothing")
        candidate = (self.candidate_record_id, self.candidate_asset_id, self.candidate_blob_id)
        if (self.status == "none_available") != all(item is None for item in candidate):
            raise ValueError("a refill row names a candidate exactly when one was tried")
        if any(item is None for item in candidate) and any(item is not None for item in candidate):
            raise ValueError("a candidate is named by record, asset and blob")
        verified = self.status == "verified"
        if verified != (self.verdict is not None):
            raise ValueError("only a verified refill carries a verdict")
        if (self.status == "unavailable") != (self.failure is not None):
            raise ValueError("only an unavailable refill carries its failure")
        if (self.status == "none_available") != (self.reference_id is None):
            raise ValueError("a tried candidate has its wire id, an absent one has none")
        # An unavailable row may name no call: the stop (cancel, deadline) came before it was made.
        if (self.status == "verified") and self.call is None:
            raise ValueError("a verified refill names the call that carried it")
        if self.status == "none_available" and (self.call is not None or self.call_id is not None):
            raise ValueError("a refill without a candidate made no call")
        if (self.candidate_asset_id, self.candidate_blob_id) == (
            self.replaces_asset_id,
            self.replaces_blob_id,
        ):
            raise ValueError("a reference cannot replace itself")
        return self


class GenerationReferenceVerificationRecord(_Model):
    """The VLM verification of a bundle's retrieved references (R-250).

    It binds the original request digest, the ledger digest, the code-owned template,
    the VLM stage and the model the endpoint reported, every reply digest and one verdict
    per retrieved reference. ``retrieved_bundle_sha256`` is the bundle before the drops.

    Decision 477 (refill) and R3-REFVERIFY-B add three optional fields, each outside the digest
    at its default so a bundle without them keeps its bytes and digest: ``provider_id`` (the
    verifier provider when it is not the local one), ``max_refills`` (the profile's refills per
    keyword when above zero) and ``refills`` (one row per refill step, in order).
    """

    status: Literal["verified", "unavailable"]
    failure: str | None = Field(min_length=1, max_length=64)
    template_id: str = Field(min_length=1, max_length=64)
    template_sha256: Sha256Digest
    request_sha256: Sha256Digest
    ledger_sha256: Sha256Digest
    retrieved_bundle_sha256: Sha256Digest
    vlm_stage: Literal["verification", "audit"]
    vlm_model: str | None = Field(min_length=1, max_length=256)
    calls: StrictInt = Field(ge=0)
    reply_sha256s: tuple[Sha256Digest, ...]
    verdicts: tuple[GenerationReferenceVerdictRecord, ...] = Field(min_length=1)
    provider_id: RegistryId | None = Field(default=None, exclude_if=lambda value: value is None)
    max_refills: StrictInt = Field(default=0, ge=0, exclude_if=lambda value: value == 0)
    refills: tuple[GenerationReferenceRefillRecord, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def validate_record(self) -> Self:
        if (self.status == "verified") == (self.failure is not None):
            raise ValueError("a verified record has no failure and an unavailable one has one")
        ids = [item.reference_id for item in self.verdicts]
        keys = [(item.reference_asset_id, item.blob_id, item.keyword_id) for item in self.verdicts]
        if len(set(ids)) != len(ids) or len(set(keys)) != len(keys):
            raise ValueError("each retrieved reference has exactly one verdict")
        unverified = {item.verdict == "unverified" for item in self.verdicts}
        if unverified != {self.status == "unavailable"}:
            raise ValueError("an unavailable verification verifies nothing; a verified one all")
        refill_failures = sum(1 for item in self.refills if item.status == "unavailable")
        if self.status == "verified" and (
            self.vlm_model is None
            or not self.reply_sha256s
            # A refill call that failed may have produced no reply; every other call has one.
            or not self.calls - refill_failures <= len(self.reply_sha256s) <= self.calls
        ):
            raise ValueError("a verified record binds every reply and the reporting model")
        if len(self.reply_sha256s) > self.calls:
            raise ValueError("more reply digests than calls")
        self._validate_refills()
        return self

    def _validate_refills(self) -> None:
        if not self.refills:
            return
        if self.status != "verified" or self.max_refills < 1:
            raise ValueError("a refill needs a verified record and a positive refill limit")
        verdict_of = {item.reference_id: item for item in self.verdicts}
        tried = [item for item in self.refills if item.status != "none_available"]
        if len({item.candidate_record_id for item in tried}) != len(tried) or len(
            {item.reference_id for item in tried}
        ) != len(tried):
            raise ValueError("a candidate is tried once")
        if len({(item.keyword_id, item.replaces_record_id) for item in self.refills}) != len(
            self.refills
        ):
            raise ValueError("a dropped reference is replaced once")
        for keyword_id in {item.keyword_id for item in tried}:
            if sum(1 for item in tried if item.keyword_id == keyword_id) > self.max_refills:
                raise ValueError("more refills than the stored limit per keyword")
        for item in self.refills:
            if item.status == "verified":
                answer = verdict_of.get(item.reference_id or "")
                if (
                    answer is None
                    or answer.verdict != item.verdict
                    or (answer.reference_asset_id, answer.blob_id)
                    != (item.candidate_asset_id, item.candidate_blob_id)
                ):
                    raise ValueError("a verified refill needs its own verdict row")


# Protocol-bound codes whose failure may carry byte integers (the typed size refusal of the
# knowledge service and the client's defence against a peer that ignored the budget).
SIZE_FAILURE_CODES: Final = ("bundle_exceeds_client_bound", "response_too_large")


class RetrievalFailureDetail(_Model):
    """The strict byte integers of a size failure: the client bound and, when exact, the size.

    ``measured_bytes`` is the knowledge service's exact measurement of the refused response;
    it is absent when only the client's own bound is known (a peer that ignored the budget).
    """

    bound_bytes: StrictInt = Field(ge=1)
    measured_bytes: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )


class GenerationReferenceBundleBody(_Model):
    """Every bound field of a generation bundle; the digest covers exactly this content.

    The destination is always ``local``: no field here authorizes a cloud transfer.
    """

    schema_version: Literal["generation-reference-bundle-v1"]
    status: Literal["references", "text_only"]
    job_id: RegistryId
    principal_id: Literal["generation_retrieval"]
    destination: Literal["local"]
    keyword_source: Literal["original", "original_plus_caller_enhanced"]
    enhanced_keywords_source: EnhancedKeywordsSource
    enhanced_planner_calls: StrictInt = Field(ge=0)
    pre_check: Literal["off", "reference_audit_text"]
    original_prompt_sha256: Sha256Digest
    enhanced_prompt_sha256: Sha256Digest | None
    ledger_sha256: Sha256Digest
    service_bundle_id: str | None
    service_bundle_sha256: Sha256Digest | None
    request_sha256: Sha256Digest | None
    threshold_set_digest: Sha256Digest | None
    expires_at: datetime | None
    retrieval_failure: str | None
    cap: StrictInt | None = Field(ge=0)
    keywords: tuple[GenerationKeywordRecord, ...]
    excluded: tuple[GenerationExcludedRecord, ...]
    references: tuple[GenerationReferenceRecord, ...]
    allocations: tuple[GenerationAllocationRecord, ...]
    cap_reasons: tuple[str, ...]
    # R3-REF-VERIFY: absent (and outside the digest) when no verification ran, so a bundle
    # frozen before this field, or with verification off, keeps its digest.
    reference_verification: GenerationReferenceVerificationRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3-MERGED-VLM: absent (and outside the digest) when the merged step did not run. It is
    # applied before the image verification, so the verification sees only the kept references.
    merged_concepts: MergedConceptEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3-ROUTE-A-W2: the explicit bindings of the experimental route-A picks to the records they
    # govern. Empty (and outside the digest) unless route A picked a concept that left a sent
    # reference, so a bundle without route A keeps its bytes and digest.
    route_a: tuple[RouteAConceptRow, ...] = Field(default=(), exclude_if=lambda value: not value)
    # The catalogue and image verifier can bind a freeze without the merged planner.
    catalogue_binding: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    catalogue_selection: tuple[tuple[RegistryId, RegistryId], ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # Decision 740: the byte integers of a size failure. Absent (and outside the digest) when
    # None, so every record without it keeps its bytes and digest.
    retrieval_failure_detail: RetrievalFailureDetail | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_body(self) -> Self:
        if (self.status == "references") != bool(self.references):
            raise ValueError("bundle status and references disagree")
        if tuple(item.roster_index for item in self.references) != tuple(
            range(1, len(self.references) + 1)
        ):
            raise ValueError("roster indexes must be 1..N in send order")
        if self.cap_reasons != tuple(sorted(set(self.cap_reasons))) or not set(
            self.cap_reasons
        ) <= set(CAP_REASONS):
            raise ValueError("cap reasons must be sorted, unique and known")
        keyword_ids = [item.keyword_id for item in self.keywords]
        requirement_ids = [item.requirement_id for item in self.keywords]
        if len(set(keyword_ids)) != len(keyword_ids) or len(set(requirement_ids)) != len(
            requirement_ids
        ):
            raise ValueError("keyword and requirement ids must be unique")
        if self.catalogue_selection:
            selected = dict(self.catalogue_selection)
            if (
                len(selected) != len(self.catalogue_selection)
                or selected.keys()
                != {item.requirement_id for item in self.keywords if item.status == "request"}
                or any(outcome not in OUTCOMES for outcome in selected.values())
            ):
                raise ValueError(
                    "catalogue selection must cover exactly the requested requirements"
                )
            if any(not selection_outcome_available(code) for code in selected.values()) and (
                "retrieval_unavailable" not in self.cap_reasons
            ):
                raise ValueError("failed catalogue selection must carry its retrieval cap")
            if any(
                selected.get(key) != PICKED
                for reference in self.references
                for key in reference.requirement_ids
            ):
                raise ValueError("a reference must belong to a selected catalogue requirement")
        known = set(keyword_ids)
        if any(not set(item.keyword_ids) <= known for item in self.references) or any(
            item.keyword_id not in known for item in self.allocations
        ):
            raise ValueError("reference or allocation names an unknown keyword")
        self._validate_bindings()
        if self.enhanced_keywords_source != "none" and (
            self.keyword_source != "original_plus_caller_enhanced"
        ):
            raise ValueError("enhanced keyword lineage needs the caller-enhanced option")
        if (
            self.enhanced_keywords_source == "caller_enhanced"
            and self.enhanced_prompt_sha256 is None
        ):
            raise ValueError("enhanced keywords need the caller prompt digest")
        if self.enhanced_keywords_source == "none" and self.enhanced_prompt_sha256 is not None:
            raise ValueError("a caller prompt digest needs enhanced keyword lineage")
        if self.keyword_source == "original" and (
            self.enhanced_keywords_source != "none" or self.enhanced_planner_calls != 0
        ):
            raise ValueError("keyword_source original cannot carry enhanced keyword lineage")
        if (
            any(item.source == "caller_enhanced" for item in self.keywords)
            and self.enhanced_keywords_source != "caller_enhanced"
        ):
            raise ValueError("an enhanced keyword needs enhanced keyword lineage")
        return self

    def _validate_bindings(self) -> None:
        """Keyword-to-requirement binding and failure-to-cap rules (F3, R-229).

        A stored or replayed bundle is untrusted input: its references and allocations
        must name the requirement of their keyword, every sent reference needs a ``sent``
        allocation for each of its keywords, and an unavailable retrieval carries its cap.
        """

        requirement_of = {item.keyword_id: item.requirement_id for item in self.keywords}
        resolution_of = {item.keyword_id: item.resolution for item in self.keywords}
        subjects = {item.keyword_id: item.subject for item in self.keywords}
        for allocation in self.allocations:
            if allocation.requirement_id != requirement_of[allocation.keyword_id]:
                raise ValueError("allocation requirement differs from its keyword")
            if allocation.part is not None and (
                allocation.part.keyword_id != allocation.keyword_id
                or allocation.part.record_id != allocation.record_id
                or allocation.part.subject
                != unicodedata.normalize("NFC", subjects[allocation.keyword_id] or "")
            ):
                raise ValueError("allocation part differs from its keyword or record")
        sent = {
            (item.keyword_id, item.reference_asset_id, item.blob_id)
            for item in self.allocations
            if item.outcome == "sent"
        }
        carried: set[tuple[str, str, str]] = set()
        sent_parts = {
            (item.keyword_id, item.reference_asset_id, item.blob_id): item.part
            for item in self.allocations
            if item.outcome == "sent"
        }
        for reference in self.references:
            if reference.requirement_ids != tuple(
                requirement_of[keyword_id] for keyword_id in reference.keyword_ids
            ):
                raise ValueError("reference requirements differ from its keywords")
            if len(set(reference.keyword_ids)) != len(reference.keyword_ids):
                raise ValueError("reference names a keyword twice")
            for keyword_id in reference.keyword_ids:
                if resolution_of[keyword_id] != "matched":
                    raise ValueError("reference names a keyword that did not match")
                key = (keyword_id, reference.reference_asset_id, reference.blob_id)
                if key not in sent:
                    raise ValueError("reference has no sent allocation")
                carried.add(key)
            if (
                tuple(
                    part
                    for keyword_id in reference.keyword_ids
                    if (
                        part := sent_parts[
                            keyword_id, reference.reference_asset_id, reference.blob_id
                        ]
                    )
                    is not None
                )
                != reference.parts
            ):
                raise ValueError("reference parts differ from the sent allocations")
        if sent != carried:
            raise ValueError("sent allocation has no reference")
        if self.retrieval_failure is not None and (
            self.status != "text_only" or "retrieval_unavailable" not in self.cap_reasons
        ):
            raise ValueError("an unavailable retrieval must be text-only and capped")
        self._validate_failure_detail()
        self._validate_merged()
        self._validate_verification()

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

    def _validate_merged(self) -> None:
        """Every sent reference needs exactly one kept concept; every drop needs its verdict.

        The expected outcome of each allocation is re-derived from the stored rows with the
        survival rule (``target_outcome``), so a forged row, outcome or cap cannot keep a
        reference or hide a drop. Verification drops belong to kept concepts only.
        """

        record = self.merged_concepts
        merged_outcomes = frozenset(MERGED_DROP_OUTCOMES.values())
        verification_outcomes = frozenset(VERIFICATION_DROP_OUTCOMES.values())
        dropped = [item for item in self.allocations if item.outcome in merged_outcomes]
        if record is None:
            if (
                dropped
                or (self.route_a and not self.catalogue_binding)
                or {
                    MERGED_VLM_UNAVAILABLE,
                    CONCEPT_UNBOUND,
                    CONCEPT_BINDING_AMBIGUOUS,
                }
                & set(self.cap_reasons)
            ):
                raise ValueError("a concept drop or a route-A binding needs the merged record")
            if self.catalogue_binding:
                self._validate_route_a()
                governed = {
                    (row.keyword_id, record_id) for row in self.route_a for record_id in row.bound
                }
                record_ids = {record_id for _, record_id in governed}
                if not governed or any(
                    item.outcome == "sent"
                    and (
                        (item.keyword_id, item.record_id) not in governed
                        if item.part is not None
                        else item.record_id not in record_ids
                    )
                    for item in self.allocations
                ):
                    raise ValueError("a catalogue reference requires its own bound record")
            return
        if self.catalogue_binding:
            raise ValueError("a standalone catalogue binding cannot replace a merged verdict")
        self._validate_route_a()
        if (
            record.request_sha256 != self.original_prompt_sha256
            or record.ledger_sha256 != self.ledger_sha256
        ):
            raise ValueError("the merged concept record is bound to another request or ledger")
        if record.retrieved_bundle_sha256 is None:
            raise ValueError("a generation record names the bundle before the drops")
        live = {"sent", *merged_outcomes, *verification_outcomes}
        for item in self.allocations:
            if item.outcome not in live:
                continue
            # A shared reference takes one outcome from every record that governs it (F1).
            governing = {
                other.record_id
                for other in self.allocations
                if other.outcome in live
                and (other.reference_asset_id, other.blob_id)
                == (item.reference_asset_id, item.blob_id)
            }
            outcome = (
                picture_binding_outcome(item.keyword_id, item.record_id, record, self.route_a)
                if item.part is not None
                else route_a_reference_outcome(governing, record, self.route_a)
            )
            if outcome == "keep":
                if item.outcome in merged_outcomes:
                    raise ValueError("a kept concept cannot drop its reference")
            elif item.outcome != MERGED_DROP_OUTCOMES[outcome]:
                raise ValueError("an allocation differs from its concept verdict")
        if any(
            not item.parts
            and route_a_reference_outcome(
                reference_record_ids(self.allocations, item), record, self.route_a
            )
            != "keep"
            for item in self.references
        ):
            raise ValueError("a sent reference needs exactly one kept concept")
        caps = set(self.cap_reasons)
        if (MERGED_VLM_UNAVAILABLE in caps) != (record.status == "unavailable"):
            raise ValueError("only an unavailable merged call carries its cap")
        for outcome_name, cap in _MERGED_CAP_BY_OUTCOME.items():
            if (cap in caps) != any(item.outcome == outcome_name for item in dropped):
                raise ValueError("a merged drop and its cap reason disagree")

    def _validate_route_a(self) -> None:
        """A route-A row names a keyword of this bundle and only that keyword's records.

        Each bound record is an allocation of the row's keyword whose asset is one of the pick's
        pool assets, and no record is governed by two rows or two concepts of one keyword.
        """

        if not self.route_a:
            return
        keyword_of = {item.keyword_id: item.requirement_id for item in self.keywords}
        claimed: set[str] = set()
        independently_bound = {
            (item.keyword_id, item.record_id): item.part.match.matched.concept_id
            for item in self.allocations
            if item.part is not None
        }
        seen_keywords: set[str] = set()
        for row in self.route_a:
            if keyword_of.get(row.keyword_id) != row.requirement_id:
                raise ValueError("a route-A row names a keyword this bundle does not hold")
            if row.keyword_id in seen_keywords:
                raise ValueError("a keyword has one route-A pick")
            seen_keywords.add(row.keyword_id)
            assets = set(row.asset_ids)
            owned = {
                item.record_id
                for item in self.allocations
                if item.keyword_id == row.keyword_id and item.reference_asset_id in assets
            }
            legacy = {
                target
                for target in row.bound
                if (row.keyword_id, target) not in independently_bound
            }
            if (
                not set(row.bound) <= owned
                or claimed & legacy
                or any(
                    independently_bound[row.keyword_id, target] != row.concept_id
                    for target in set(row.bound) - legacy
                )
            ):
                raise ValueError("a route-A row governs a record outside its keyword and pool")
            claimed |= legacy

    def _validate_verification(self) -> None:
        """A verification drop needs its verdict, a sent reference needs ``keep`` and an
        unavailable verification sends nothing and carries its cap (R3-REF-VERIFY)."""

        record = self.reference_verification
        dropped = {
            (item.reference_asset_id, item.blob_id, item.outcome)
            for item in self.allocations
            if item.outcome in VERIFICATION_DROP_OUTCOMES.values()
        }
        capped = REFERENCE_VERIFICATION_UNAVAILABLE in self.cap_reasons
        if record is None:
            if dropped or capped:
                raise ValueError("a verification outcome needs its verification record")
            return
        if (
            record.request_sha256 != self.original_prompt_sha256
            or record.ledger_sha256 != self.ledger_sha256
        ):
            raise ValueError("the verification is bound to another request or ledger")
        if capped != (record.status == "unavailable"):
            raise ValueError("only an unavailable verification carries its cap")
        binding_verdicts = any(item.keyword_id is not None for item in record.verdicts)
        scoped_allocations = tuple(
            item
            for item in self.allocations
            if item.part is not None
            and (item.outcome == "sent" or item.outcome in VERIFICATION_DROP_OUTCOMES.values())
        )
        if binding_verdicts != bool(scoped_allocations):
            raise ValueError("picture binding verdicts must preserve keyword scope")
        if binding_verdicts:
            outcomes = {
                (item.reference_asset_id, item.blob_id, item.keyword_id): item.outcome
                for item in scoped_allocations
            }
            expected_outcomes = {
                (item.reference_asset_id, item.blob_id, item.keyword_id): (
                    "sent" if item.verdict == "keep" else VERIFICATION_DROP_OUTCOMES[item.verdict]
                )
                for item in record.verdicts
            }
            if outcomes != expected_outcomes:
                raise ValueError("picture binding verdicts differ from their allocations")
            self._validate_refill_rows(record)
            return
        verdict_of = {(item.reference_asset_id, item.blob_id): item for item in record.verdicts}
        if any(
            verdict_of.get((item.reference_asset_id, item.blob_id)) is None
            or verdict_of[(item.reference_asset_id, item.blob_id)].verdict != "keep"
            for item in self.references
        ):
            raise ValueError("a sent reference needs a keep verdict")
        expected = {
            (asset_id, blob_id, VERIFICATION_DROP_OUTCOMES[item.verdict])
            for (asset_id, blob_id), item in verdict_of.items()
            if item.verdict != "keep"
        }
        if not dropped <= expected or {key[:2] for key in expected} - {key[:2] for key in dropped}:
            raise ValueError("verification drops and verdicts disagree")
        kept = {key for key, item in verdict_of.items() if item.verdict == "keep"}
        if kept != {(item.reference_asset_id, item.blob_id) for item in self.references}:
            raise ValueError("a keep verdict names a reference that is not sent")
        self._validate_refill_rows(record)

    def _validate_refill_rows(self, record: GenerationReferenceVerificationRecord) -> None:
        """Each refill row names a verifier-dropped reference of its own keyword, and a candidate
        that is that keyword's allocation with the outcome its row implies (decision 477)."""

        if not record.refills:
            return
        if self.cap is not None and len(self.references) > self.cap:
            raise ValueError("a refill never exceeds the total reference limit")
        allocation_of = {(item.keyword_id, item.record_id): item for item in self.allocations}
        drops = set(VERIFICATION_DROP_OUTCOMES.values())
        for row in record.refills:
            replaced = allocation_of.get((row.keyword_id, row.replaces_record_id))
            if (
                replaced is None
                or replaced.outcome not in drops
                or (replaced.reference_asset_id, replaced.blob_id)
                != (row.replaces_asset_id, row.replaces_blob_id)
            ):
                raise ValueError("a refill replaces a verifier-dropped reference of its keyword")
            if row.status == "none_available":
                continue
            candidate = allocation_of.get((row.keyword_id, row.candidate_record_id or ""))
            if candidate is None or (candidate.reference_asset_id, candidate.blob_id) != (
                row.candidate_asset_id,
                row.candidate_blob_id,
            ):
                raise ValueError("a refill candidate is an allocation of its keyword")
            expected = (
                "dropped_by_keyword_limit"
                if row.status == "unavailable"
                else "sent"
                if row.verdict == "keep"
                else VERIFICATION_DROP_OUTCOMES[row.verdict or ""]
            )
            if candidate.outcome != expected:
                raise ValueError("a refill candidate's outcome differs from its row")


class GenerationReferenceBundle(GenerationReferenceBundleBody):
    """The frozen result of generation retrieval, reused by generation and correction.

    Correction consumes this object and never retrieves again (design 3.7).
    """

    sha256: Sha256Digest

    @model_validator(mode="after")
    def validate_digest(self) -> Self:
        body = self.model_dump(mode="json", exclude={"sha256"})
        if self.sha256 != _body_sha256(body):
            raise ValueError("generation bundle digest does not match its content")
        return self


def _body_sha256(body: Mapping[str, object]) -> str:
    return hashlib.sha256(canonical_json_bytes(dict(body))).hexdigest()


@dataclass(frozen=True, slots=True)
class GenerationBundleMaterial:
    """A retrieved service bundle, its blobs and the keywords that were requested."""

    bundle: AutoReferenceBundle
    blobs: Mapping[str, bytes]
    keywords: tuple[GenerationKeyword, ...]

    def __post_init__(self) -> None:
        bundle = self.bundle
        if bundle.owner_principal != GENERATION_PRINCIPAL_ID:
            raise GenerationReferenceError("bundle is not owned by the generation principal")
        if bundle.destination != "local":
            raise GenerationReferenceError("generation retrieval only accepts a local bundle")
        requested = [item.requirement_id for item in self.keywords]
        if any(item.status != "request" for item in self.keywords) or len(set(requested)) != len(
            requested
        ):
            raise GenerationReferenceError("only distinct request-status keywords are retrieved")
        if sorted(requested) != sorted(item.requirement_id for item in bundle.keywords):
            raise GenerationReferenceError("bundle keywords differ from the requested keywords")
        for item in bundle.keywords:
            keyword = next(k for k in self.keywords if k.requirement_id == item.requirement_id)
            # Compare the service's wire identity while retaining the verbatim model keyword.
            try:
                wire_query = normalize_ingress_text(keyword.query, field="keyword")
            except AutoBundleError as error:
                raise GenerationReferenceError(
                    "requested keyword is invalid on the knowledge wire"
                ) from error
            if item.query_text != wire_query:
                raise GenerationReferenceError("bundle keyword text differs from the request")
        members = blob_ids_of(bundle)
        if set(self.blobs) != members:
            raise GenerationReferenceError("stored blobs differ from the bundle members")
        if isinstance(self.blobs, BundleBlobReads):
            # The scoped client validates each member while reading it.
            return
        sizes = {
            entry.blob.blob_id: entry.blob.byte_size
            for keyword in bundle.keywords
            for entry in keyword.entries
        }
        for blob_id, data in self.blobs.items():
            if (
                type(data) is not bytes
                or hashlib.sha256(data).hexdigest() != blob_id
                or len(data) != sizes[blob_id]
            ):
                raise GenerationReferenceError("stored blob digest differs")


def frozen_bundle_withheld(
    bundle: GenerationReferenceBundle,
    members: frozenset[tuple[str, str, str, str]],
    *,
    verification_on: bool,
) -> str | None:
    """Why correction may not reuse the frozen service bundle, or None (R3-REF-VERIFY).

    Correction reuses every member of the knowledge-service bundle, so after a verification
    it may do so only when each member is a reference the VLM kept for this request (an
    allowlist). Without a record and with verification off the bundle is reused as before;
    with verification on, a bundle without a record is reused only when it has no member.
    """

    record = bundle.reference_verification
    merged = bundle.merged_concepts
    if merged is not None and merged.status != "applied":
        # R3-MERGED-VLM: no concept verdict exists, so no member of the service bundle is kept.
        return MERGED_VLM_UNAVAILABLE
    if any(item.part is not None for item in bundle.allocations):
        if record is not None and record.status != "verified":
            return REFERENCE_VERIFICATION_UNAVAILABLE
        if record is None and verification_on:
            return FROZEN_MEMBER_UNVERIFIED
        # Withheld per item: ``frozen_kept_bindings`` names what correction may take.
        kept_parts = frozen_kept_bindings(bundle, members)
        return FROZEN_MEMBER_UNVERIFIED if kept_parts is not None and not kept_parts else None
    if record is None and merged is None and not verification_on:
        return None
    if record is not None and record.status != "verified":
        return REFERENCE_VERIFICATION_UNAVAILABLE
    kept = (
        {
            (requirement_id, item.record_id, item.reference_asset_id, item.blob_id)
            for item in bundle.references
            for requirement_id in item.requirement_ids
        }
        if record is not None or merged is not None
        else set()
    )
    return None if members <= kept else FROZEN_MEMBER_UNVERIFIED


def frozen_kept_bindings(
    bundle: GenerationReferenceBundle, members: frozenset[tuple[str, str, str, str]]
) -> frozenset[tuple[str, str, str, str]] | None:
    """The members generation kept, one identity per item; None when none is held back.

    One stored picture can show a kept item and a refused one, so the answer is per item and
    never per picture. An item delivered as text only was kept too. Only a bundle with picture
    parts is split; any other one stays under the whole-bundle rule of ``frozen_bundle_withheld``.
    """

    if not any(item.part is not None for item in bundle.allocations):
        return None
    kept = members & {
        (requirement_id, part.record_id, item.reference_asset_id, item.blob_id)
        for item in bundle.references
        if item.parts
        for requirement_id, part in zip(item.requirement_ids, item.parts, strict=True)
    }
    return None if kept == members else kept


def frozen_member_bindings(service: AutoReferenceBundle) -> frozenset[tuple[str, str, str, str]]:
    """Use the same binding identity wherever a frozen service response crosses stages.

    Reserve entries are not members: they are replacements that are sent only when a refill
    keeps one (then it is in the kept set), and the editor never takes an unkept one, so an
    unused reserve entry must not make the whole bundle unverified (refon2, decision 942).
    """
    return frozenset(
        (
            keyword.requirement_id,
            entry.record_id,
            entry.binding.reference_asset_id,
            entry.blob.blob_id,
        )
        for keyword in service.keywords
        for entry in keyword.entries
        if not entry.reserve
    )


@dataclass(frozen=True, slots=True)
class GenerationRefillCandidate:
    """An approved same-keyword extra that the keyword limit left out (decision 477).

    It passed every approval test a sent reference passes (binding, transfer text, subject gate,
    rights horizon) and has the identity of its keyword's top, so a verifier drop may be refilled
    with it. The record's ``roster_index`` is a placeholder: the refill gives the final one. The
    candidate is in-memory only; nothing of it is stored until it is sent.
    """

    keyword_id: str
    requirement_id: str
    reference: GenerationReferenceRecord
    data: bytes | Callable[[], bytes] = field(repr=False)

    def read(self) -> bytes:
        return self.data() if callable(self.data) else self.data

    @property
    def record_id(self) -> str:
        return self.reference.record_id


@dataclass(frozen=True, slots=True)
class GenerationAllocation:
    references: tuple[GenerationReferenceRecord, ...]
    allocations: tuple[GenerationAllocationRecord, ...]
    cap: int
    cap_reasons: tuple[str, ...]
    resolutions: Mapping[str, Resolution]
    # Per keyword, in the allocator's rank order: the approved ``dropped_by_keyword_limit`` extras.
    reserve: tuple[GenerationRefillCandidate, ...] = ()
    # Decision 357: per keyword id, the variant choice (only keywords that had variants).
    variants: Mapping[str, VariantDecision] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class VariantRequest:
    """Original quote frame, model readings keyed by entity ID, and allocation policy."""

    prompt: str
    readings: Mapping[str, VariantReading]
    tie_rule: TieRule


@dataclass(slots=True)
class _Sent:
    entry: AutoBundleEntry
    projection: AutoProjectionEntry
    identity: tuple[object, ...]
    subject: str
    display: str
    keyword_ids: list[str]
    requirement_ids: list[str]
    parts: list[GenerationReferencePart] = field(default_factory=list)


def allocate_generation_references(
    material: GenerationBundleMaterial,
    *,
    total_reference_limit: int,
    generator_max_reference_images: int,
    per_keyword_max_references: int,
    cloud_route: bool,
    horizon: datetime,
    receiver: Literal["generator", "editor"] = "generator",
    variants: VariantRequest | None = None,
    transfer_reader_policy: StoreReaderPolicy | None = None,
    refill_reserve_per_keyword: int = 0,
    part_delivery: PartDelivery | None = None,
) -> GenerationAllocation:
    """Allocate the frozen bundle to its receiving generator or editor.

    ``generator_max_reference_images`` is the historical name of the receiving-route cap;
    ``receiver`` identifies which capacity constrained this allocation.
    ``variants`` (decision 357) narrows each keyword's editor-usable entries to one variant
    before the tests below; ``None`` keeps the rank order untouched."""

    for name, value, minimum in (
        ("total_reference_limit", total_reference_limit, 1),
        ("generator_max_reference_images", generator_max_reference_images, 0),
        ("per_keyword_max_references", per_keyword_max_references, 1),
    ):
        if type(value) is not int or value < minimum:
            raise ValueError(f"{name} must be an integer of at least {minimum}")
    if type(cloud_route) is not bool:
        raise TypeError("cloud_route must be a boolean")
    if receiver not in ("generator", "editor") or (receiver == "editor" and cloud_route):
        raise ValueError("invalid reference receiver or generator cloud destination")
    if type(refill_reserve_per_keyword) is not int or refill_reserve_per_keyword < 0:
        raise ValueError("refill reserve limit must be a nonnegative integer")
    if horizon.tzinfo is None or horizon.utcoffset() is None:
        raise ValueError("horizon must be timezone-aware")
    bundle = material.bundle
    selection = bundle.picture_selection if part_delivery is not None else None
    if part_delivery is not None and selection is None:
        raise GenerationReferenceError("part instruction requires a representative freeze")
    picture_order = (
        {}
        if selection is None
        else {asset: index for index, asset in enumerate(selection.picture_order)}
    )
    cap = min(total_reference_limit, generator_max_reference_images)
    # The binding limit names the reason: a receiver limit below the configured total
    # is a capability shortfall (capped), the configured total is a policy choice (not).
    limit_reason: AllocationOutcome = "dropped_by_cap"
    if generator_max_reference_images < total_reference_limit:
        limit_reason = (
            "dropped_editor_reference_limit"
            if receiver == "editor"
            else "dropped_generator_reference_limit"
        )
    resolutions: dict[str, Resolution] = {}
    by_requirement = {item.requirement_id: item for item in bundle.keywords}
    matched: list[GenerationKeyword] = []
    for keyword in material.keywords:
        resolution = by_requirement[keyword.requirement_id]
        if resolution.status == "matched":
            matched.append(keyword)
            resolutions[keyword.keyword_id] = "matched"
        else:
            resolutions[keyword.keyword_id] = "no_match_above_threshold"

    whole_set_drop: AllocationOutcome | None = None
    if cloud_route:
        # D4/Q3: no blob of a local bundle reaches a cloud generator.
        whole_set_drop = "dropped_cloud_destination"
    elif (lapse := bundle_lapse(bundle, horizon)) is not None:
        whole_set_drop = (
            "dropped_bundle_ttl_insufficient" if lapse == "ttl" else "dropped_rights_expiring"
        )
    elif cap == 0:
        whole_set_drop = limit_reason

    records: dict[tuple[str, str], GenerationAllocationRecord] = {}
    sent: dict[str, _Sent] = {}
    keyword_usable: dict[str, tuple[tuple[AutoBundleEntry, AutoProjectionEntry], ...]] = {}
    top_outcome: dict[str, AllocationOutcome] = {}
    chosen_variants: dict[str, VariantDecision] = {}

    def order(item: tuple[GenerationKeyword, AutoBundleEntry]) -> tuple[object, ...]:
        keyword, entry = item
        return (
            picture_order.get(entry.binding.reference_asset_id, 0),
            _TIER[keyword.source],
            -entry.scores.fusion,
            -entry.scores.raw_cosine,
            entry.record_id,
            keyword.requirement_id,
        )

    certified_entries: dict[tuple[str, str], AutoBundleEntry] = {}
    phrase_drops: dict[tuple[str, str], tuple[StoreTransferPhraseDrop, ...]] = {}
    parts: dict[tuple[str, str], GenerationReferencePart] = {}

    def record(
        keyword: GenerationKeyword, entry: AutoBundleEntry, result: AllocationOutcome
    ) -> None:
        records[(keyword.keyword_id, entry.record_id)] = GenerationAllocationRecord(
            keyword_id=keyword.keyword_id,
            requirement_id=keyword.requirement_id,
            record_id=entry.record_id,
            reference_asset_id=entry.binding.reference_asset_id,
            blob_id=entry.blob.blob_id,
            rank=entry.rank,
            fusion=entry.scores.fusion,
            raw_cosine=entry.scores.raw_cosine,
            outcome=result,
            transfer_phrase_drops=phrase_drops.get((keyword.keyword_id, entry.record_id), ()),
            part=parts.get((keyword.keyword_id, entry.record_id)),
        )

    def screen(
        keyword: GenerationKeyword, entry: AutoBundleEntry
    ) -> tuple[AllocationOutcome | None, tuple[object, ...], str, str]:
        """Approve a send/refill and retain its certified prompt view and phrase-drop evidence:
        the refusal (None when approved), the binding identity, the subject key and its text."""

        if whole_set_drop is not None:
            return whole_set_drop, (), "", ""
        rights_expiry = entry.rights.expires_at
        # Check the member's own rights at the generator's send horizon.
        if rights_expiry is not None and rights_expiry <= horizon:
            return "dropped_rights_expiring", (), "", ""
        binding = entry.binding
        if (
            binding.decision is not BindingDecision.ACCEPTED
            or binding.requirement_id != keyword.requirement_id
            or binding.reference_sha256 != entry.blob.blob_id
        ):
            return "dropped_binding_conflict", (), "", ""
        # Structural field integrity precedes receipt admission, like rights and TTL.
        if (
            keyword.subject is None
            or not generation_subject_is_safe(keyword.subject)
            # Reserve only exact compiler-emitted transport tags (decision 631).
            or prompt_image_indexes(keyword.subject)
        ):
            return "dropped_subject_unresolved", (), "", ""
        certified = certified_transfer_entry(
            entry, bundle.transfer_reader_policy, transfer_reader_policy
        )
        if certified is None:
            return "dropped_unsafe_transfer_text", (), "", ""
        key = (keyword.keyword_id, entry.record_id)
        certified_entries[key] = certified
        phrase_drops[key] = tuple(
            StoreTransferPhraseDrop(
                phrase_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                transfer_role="allowed",
                outcome="dropped_unsafe_transfer_text",
            )
            for text in sorted(binding.allowed_transfers - certified.binding.allowed_transfers)
        )
        binding = certified.binding
        display = unicodedata.normalize("NFC", keyword.subject)
        subject = display
        if part_delivery is not None:
            match = entry.concept_match
            if (
                match is None
                or match.assertion_sha256 is None
                or match.assertion_id != entry.candidate.source_assertion_id
            ):
                return "dropped_binding_conflict", (), "", ""
            description = match.description
            if description is not None and not _safe_description(description):
                return "dropped_unsafe_transfer_text", (), "", ""
            if part_delivery == "description_only" and match.other_shown and description is None:
                return "dropped_description_unavailable", (), "", ""
            try:
                parts[key] = GenerationReferencePart(
                    keyword_id=keyword.keyword_id,
                    record_id=entry.record_id,
                    subject=subject,
                    match=match,
                    allowed_transfers=tuple(sorted(binding.allowed_transfers)),
                    prohibited_transfers=tuple(sorted(binding.prohibited_transfers)),
                )
            except ValueError:
                return "dropped_subject_unresolved", (), "", ""
        identity: tuple[object, ...] = (
            binding.reference_version_id,
            binding.reference_sha256,
            binding.reference_role,
            binding.binding_strength,
            binding.allowed_transfers,
            binding.prohibited_transfers,
        )
        if part_delivery is not None:
            identity = (*identity[:4], entry.rights, entry.blob)
        return None, identity, subject, display

    def try_send(
        keyword: GenerationKeyword, entry: AutoBundleEntry, projection: AutoProjectionEntry
    ) -> AllocationOutcome:
        refused, identity, subject, display = screen(keyword, entry)
        if refused is not None:
            return refused
        key = (keyword.keyword_id, entry.record_id)
        entry = certified_entries[key]
        binding = entry.binding
        prior = sent.get(binding.reference_asset_id)
        if prior is not None:
            if prior.identity != identity or (part_delivery is None and prior.subject != subject):
                return "dropped_binding_conflict"
            if keyword.keyword_id not in prior.keyword_ids:
                prior.keyword_ids.append(keyword.keyword_id)
                prior.requirement_ids.append(keyword.requirement_id)
                if key in parts:
                    prior.parts.append(parts[key])
            return "sent"
        if len(sent) >= cap:
            return limit_reason
        sent[binding.reference_asset_id] = _Sent(
            entry=entry,
            projection=projection,
            identity=identity,
            subject=subject,
            display=display,
            keyword_ids=[keyword.keyword_id],
            requirement_ids=[keyword.requirement_id],
            parts=[parts[key]] if key in parts else [],
        )
        return "sent"

    for keyword in matched:
        resolution = by_requirement[keyword.requirement_id]
        usable = editor_entries(bundle, keyword.requirement_id, include_reserve=True)
        keyword_usable[keyword.keyword_id] = usable
        projected = {entry.record_id for entry, _ in usable}
        for entry in resolution.entries:
            if entry.record_id not in projected:
                record(keyword, entry, "dropped_not_editor_input")
        if not usable:
            top_outcome[keyword.keyword_id] = "dropped_not_editor_input"
        elif variants is not None:
            decision = select_variant(
                [(entry.record_id, entry.variant_tag) for entry, _ in usable],
                prompt=variants.prompt,
                reading=variants.readings.get(keyword.ledger_requirement_id),
                tie_rule=variants.tie_rule,
            )
            chosen_variants[keyword.keyword_id] = decision
            if decision.reason != "no_variants":
                dropped: AllocationOutcome = (
                    "dropped_variant_ambiguous"
                    if decision.ambiguous
                    else "dropped_variant_not_selected"
                )
                for entry, _ in usable:
                    if entry.record_id not in decision.keep:
                        record(keyword, entry, dropped)
                usable = tuple(item for item in usable if item[0].record_id in decision.keep)
                keyword_usable[keyword.keyword_id] = usable
                if not usable:
                    top_outcome[keyword.keyword_id] = "dropped_variant_ambiguous"

    primary_entries = {
        keyword_id: tuple(item for item in usable if not item[0].reserve)
        for keyword_id, usable in keyword_usable.items()
    }
    with_entries = [keyword for keyword in matched if primary_entries[keyword.keyword_id]]
    for keyword in matched:
        if primary_entries[keyword.keyword_id]:
            continue
        for entry, _ in keyword_usable[keyword.keyword_id]:
            record(keyword, entry, "dropped_not_editor_input")
            top_outcome[keyword.keyword_id] = "dropped_not_editor_input"
    tops = sorted(
        ((keyword, primary_entries[keyword.keyword_id][0][0]) for keyword in with_entries),
        key=order,
    )
    for keyword, entry in tops:
        projection = primary_entries[keyword.keyword_id][0][1]
        result = try_send(keyword, entry, projection)
        top_outcome[keyword.keyword_id] = result
        record(keyword, entry, result)
    top_entries = {
        keyword.keyword_id: primary_entries[keyword.keyword_id][0][0] for keyword in with_entries
    }
    extras = sorted(
        (
            (keyword, entry)
            for keyword in with_entries
            for entry, _ in keyword_usable[keyword.keyword_id]
            if entry.record_id != top_entries[keyword.keyword_id].record_id
        ),
        key=order,
    )
    projections = {
        (keyword.keyword_id, entry.record_id): projection
        for keyword in with_entries
        for entry, projection in keyword_usable[keyword.keyword_id]
    }
    extra_counts: dict[str, int] = {}
    limited: list[tuple[GenerationKeyword, AutoBundleEntry]] = []
    for keyword, entry in extras:
        keyword_id = keyword.keyword_id
        if top_outcome[keyword_id] != "sent":
            # An extra is never sent without its keyword's top; it carries the top's reason.
            record(keyword, entry, top_outcome[keyword_id])
            continue
        if entry.reserve or extra_counts.get(keyword_id, 0) + 1 >= per_keyword_max_references:
            record(keyword, entry, "dropped_by_keyword_limit")
            if entry.reserve is not False:
                limited.append((keyword, entry))
            continue
        if entry.identity_key != top_entries[keyword_id].identity_key:
            # ATK-NEG-04: more than one image per keyword only for the same identity.
            record(keyword, entry, "dropped_binding_conflict")
            continue
        result = try_send(keyword, entry, projections[(keyword_id, entry.record_id)])
        if result == "sent":
            extra_counts[keyword_id] = extra_counts.get(keyword_id, 0) + 1
        record(keyword, entry, result)

    cap_reasons: set[str] = set()
    if any(phrase_drops.values()):
        cap_reasons.add("reference_transfer_unsafe")
    for keyword in matched:
        outcome = top_outcome.get(keyword.keyword_id)
        reason = _CAP_REASON_BY_OUTCOME.get(outcome or "")
        if keyword.mandatory and reason is not None:
            cap_reasons.add(reason)
    references = tuple(
        _reference_record(index, asset_id, item, part_delivery=part_delivery)
        for index, (asset_id, item) in enumerate(
            sorted(sent.items(), key=lambda pair: picture_order[pair[0]])
            if picture_order
            else sent.items(),
            start=1,
        )
    )
    # Decision 477: the extras the keyword limit left out are the refill candidates of their
    # keyword, in rank order, when they pass the approval tests of a sent reference, have the
    # identity of the keyword's top (the check the keyword-limit drop skipped) and are not an
    # image that is already sent.
    reserve: list[GenerationRefillCandidate] = []
    reserve_counts: dict[str, int] = {}
    tried: set[tuple[str, str]] = set()
    for keyword, entry in limited:
        if reserve_counts.get(keyword.keyword_id, 0) >= refill_reserve_per_keyword:
            continue
        asset_id = entry.binding.reference_asset_id
        refused, identity, subject, display = screen(keyword, entry)
        if (
            refused is not None
            or entry.identity_key != top_entries[keyword.keyword_id].identity_key
            or asset_id in sent
            or (keyword.keyword_id, asset_id) in tried
        ):
            continue
        tried.add((keyword.keyword_id, asset_id))
        reserve_counts[keyword.keyword_id] = reserve_counts.get(keyword.keyword_id, 0) + 1
        key = (keyword.keyword_id, entry.record_id)
        item = _Sent(
            entry=certified_entries[key],
            projection=projections[(keyword.keyword_id, entry.record_id)],
            identity=identity,
            subject=subject,
            display=display,
            keyword_ids=[keyword.keyword_id],
            requirement_ids=[keyword.requirement_id],
            parts=[parts[key]] if key in parts else [],
        )
        reserve.append(
            GenerationRefillCandidate(
                keyword_id=keyword.keyword_id,
                requirement_id=keyword.requirement_id,
                reference=_reference_record(1, asset_id, item, part_delivery=part_delivery),
                data=partial(material.blobs.__getitem__, entry.blob.blob_id),
            )
        )
    return GenerationAllocation(
        references=references,
        allocations=tuple(records.values()),
        cap=cap,
        cap_reasons=tuple(sorted(cap_reasons)),
        resolutions=MappingProxyType(resolutions),
        reserve=tuple(reserve),
        variants=MappingProxyType(chosen_variants),
    )


def _reference_record(
    index: int, asset_id: str, item: _Sent, *, part_delivery: PartDelivery | None
) -> GenerationReferenceRecord:
    entry = item.entry
    binding = entry.binding
    return GenerationReferenceRecord(
        roster_index=index,
        reference_asset_id=asset_id,
        reference_version_id=binding.reference_version_id,
        blob_id=entry.blob.blob_id,
        media_type=entry.blob.media_type,
        width=entry.blob.width,
        height=entry.blob.height,
        byte_size=entry.blob.byte_size,
        record_id=entry.record_id,
        keyword_ids=tuple(item.keyword_ids),
        requirement_ids=tuple(item.requirement_ids),
        subject=item.display,
        reference_role=binding.reference_role.value,
        binding_strength=binding.binding_strength.value,
        allowed_transfers=(
            _part_transfers(item.parts) if item.parts else tuple(sorted(binding.allowed_transfers))
        ),
        fusion=entry.scores.fusion,
        raw_cosine=entry.scores.raw_cosine,
        rights_policy_id=entry.rights.policy_id,
        rights_version_id=entry.rights.version_id,
        rights_payload_sha256=entry.rights.payload_sha256,
        license_id=entry.rights.license_id,
        rights_holder=entry.rights.rights_holder,
        attribution_duties=entry.rights.attribution_duties,
        concept_kind=None if entry.concept_kind is None else entry.concept_kind.value,
        parts=tuple(item.parts),
        part_delivery=part_delivery,
    )


def build_generation_bundle(body: Mapping[str, object]) -> GenerationReferenceBundle:
    """Validate ``body`` and stamp its digest (the only way a bundle gets its sha256)."""

    validated = GenerationReferenceBundleBody.model_validate(dict(body))
    digest = _body_sha256(validated.model_dump(mode="json"))
    return GenerationReferenceBundle.model_validate(
        {**validated.model_dump(mode="python"), "sha256": digest}
    )


def generation_bundle_sha256(bundle: GenerationReferenceBundle) -> str:
    """Recompute the digest of every bound field (all but ``sha256`` itself)."""

    return _body_sha256(bundle.model_dump(mode="json", exclude={"sha256"}))


_ALLOCATION_OUTCOMES: Final = frozenset(get_args(AllocationOutcome))
_TRIM_KEYS: Final = frozenset({"bundle_sha256", "limit", "sent", "dropped", "sha256"})
_TRIM_DROP_KEYS: Final = frozenset({"keyword_id", "reference_asset_id", "outcome"})


def reference_trim_record(
    *,
    bundle_sha256: str,
    limit: int | None,
    sent: Sequence[str],
    allocations: Sequence[GenerationAllocationRecord],
) -> dict[str, object]:
    """What was sent, what was dropped and why (R-225 trim record, R3-ALWAYS-IMAGE E12).

    ``sent`` lists the asset ids in roster order; ``dropped`` lists every allocation whose
    outcome is not ``sent``, in bundle order, with its outcome token. ``dropped_by_cap`` is a
    plain trim (not a cap, not a label input). The ``sha256`` binds the four other fields,
    including the bundle digest, so a record that is edited after the write no longer matches.
    """

    body: dict[str, object] = {
        "bundle_sha256": bundle_sha256,
        "limit": limit,
        "sent": list(sent),
        "dropped": [
            {
                "keyword_id": item.keyword_id,
                "reference_asset_id": item.reference_asset_id,
                "outcome": item.outcome,
            }
            for item in allocations
            if item.outcome != "sent"
        ],
    }
    return {**body, "sha256": _body_sha256(body)}


def reference_trim_of(bundle: GenerationReferenceBundle) -> dict[str, object]:
    """The trim record the frozen bundle states (the only writer of a job's record field)."""

    return reference_trim_record(
        bundle_sha256=bundle.sha256,
        limit=bundle.cap,
        sent=[item.reference_asset_id for item in bundle.references],
        allocations=bundle.allocations,
    )


def reference_trim_problem(retrieval: object) -> str | None:
    """Why a job record's ``retrieval.reference_trim`` cannot be trusted, else ``None``.

    Checked from the record alone (a reader without the bundle): present, exactly the known
    fields and types, every dropped outcome a known non-``sent`` token, and the digest equal
    to the recomputed one and bound to the record's own ``bundle_sha256``. A record with no
    stored bundle has no trim to check."""

    if not isinstance(retrieval, Mapping) or "bundle_sha256" not in retrieval:
        return None
    value = retrieval.get("reference_trim")
    if value is None:
        return "reference_trim_missing"
    if not isinstance(value, Mapping) or set(value) != _TRIM_KEYS:
        return "reference_trim_malformed"
    sent, dropped, limit = value["sent"], value["dropped"], value["limit"]
    if (
        not isinstance(sent, list)
        or not all(isinstance(item, str) for item in sent)
        or not isinstance(dropped, list)
        or not (limit is None or (type(limit) is int and limit >= 0))
        or not isinstance(value["sha256"], str)
    ):
        return "reference_trim_malformed"
    for item in dropped:
        if (
            not isinstance(item, Mapping)
            or set(item) != _TRIM_DROP_KEYS
            or not all(isinstance(entry, str) for entry in item.values())
            or item["outcome"] == "sent"
            or item["outcome"] not in _ALLOCATION_OUTCOMES
        ):
            return "reference_trim_malformed"
    if value["bundle_sha256"] != retrieval["bundle_sha256"]:
        return "reference_trim_bundle_mismatch"
    body = {key: value[key] for key in _TRIM_KEYS - {"sha256"}}
    if _body_sha256(body) != value["sha256"]:
        return "reference_trim_digest_mismatch"
    if DROP_CODES_KEY in retrieval and retrieval[DROP_CODES_KEY] != reference_drop_codes(value):
        # The visible list is derived, never trusted: it must be the trim's own.
        return "reference_drop_codes_mismatch"
    return None


# Protocol-bound: the retrieval-record field that lists the drop codes of a job.
DROP_CODES_KEY: Final = "reference_drop_codes"
_DROP_CODE_PREFIX: Final = "reference_"


def reference_drop_code(outcome: str) -> str:
    """The visible reason code of one dropped allocation outcome (``dropped_*`` only).

    A code is informational: it never changes a verdict, a cap or a label (a drop that must cap
    already has its cap reason, ``_CAP_REASON_BY_OUTCOME``). It makes a reference that a
    requirement lost readable in the result without reading the whole trim (audit row 27)."""

    if outcome not in _ALLOCATION_OUTCOMES or outcome == "sent":
        raise ValueError("a drop code names a known dropped allocation outcome")
    return f"{_DROP_CODE_PREFIX}{outcome}"


def reference_drop_codes(trim: object) -> list[str]:
    """Sorted distinct drop codes of a trim record's ``dropped`` list (empty: nothing dropped).

    Reads only the trim, so a stored record, an old record and a fresh bundle all give the same
    answer; a malformed trim (see ``reference_trim_problem``) yields no code rather than a guess."""

    if not isinstance(trim, Mapping):
        return []
    dropped = trim.get("dropped")
    if not isinstance(dropped, list):
        return []
    outcomes: set[str] = set()
    for item in dropped:
        outcome = item.get("outcome") if isinstance(item, Mapping) else None
        if isinstance(outcome, str) and outcome in _ALLOCATION_OUTCOMES and outcome != "sent":
            outcomes.add(outcome)
    return sorted(reference_drop_code(outcome) for outcome in outcomes)


@dataclass(frozen=True, slots=True)
class GenerationRoster:
    """The compiled roster text and the image indexes it names."""

    text: str
    indexes: tuple[int, ...]


def prompt_conflicts_with_roster(prompt: str) -> bool:
    """True when ``prompt`` already names an image index (``prompt_image_index_conflict``)."""

    return bool(prompt_image_indexes(prompt))


def compile_generation_roster(
    references: Sequence[GenerationReferenceRecord], *, style: RosterStyle
) -> GenerationRoster:
    """Name each sent image by its position (1..N, no canvas offset), one line each.

    Qwen: ``<imageN>`` or ``Picture N`` (N058); FLUX.2: ``image N``; ``caption``:
    ``IMAGE N OF T`` for a captioned multi-image prompt. The compiler never invents a
    noun: each line names the subject the ledger bound, and a subject that is not a safe
    noun was refused at allocation. The indexes the text names must equal 1..N.
    """

    if style not in ROSTER_STYLES:
        raise ValueError("unknown roster style")
    total = len(references)
    if tuple(item.roster_index for item in references) != tuple(range(1, total + 1)):
        raise GenerationReferenceError("roster indexes must be 1..N in send order")
    lines: list[str] = []
    for item in references:
        if item.parts:
            if item.description_only:
                raise GenerationReferenceError("a text-only reference has no image roster index")
            label = (
                f"IMAGE {item.roster_index} OF {total}"
                if style == "caption"
                else _tag(style, item.roster_index)
            )
            if picture_needs_part_text(
                {part.match.matched.concept_id for part in item.parts},
                {shown.concept_id for part in item.parts for shown in part.match.other_shown},
                alone_unproven=item.part_delivery == "prefer_item_alone"
                and not item.parts[0].match.item_alone,
            ):
                lines.append(picture_part_text(label, _part_rows(item.parts)))
            else:
                names = ", ".join(dict.fromkeys(part.subject for part in item.parts))
                lines.append(_PART_REFERENCE_TEXT.format(label=label, concepts=names))
            continue
        name = _subject_noun(item.subject)
        if style == "caption":
            lines.append(f"IMAGE {item.roster_index} OF {total}: reference for the {name}.")
        else:
            lines.append(f"{_tag(style, item.roster_index)} shows the {name}.")
    text = "\n".join(lines)
    indexes = tuple(sorted(set(_roster_indexes(text))))
    if indexes != tuple(range(1, total + 1)):
        raise GenerationReferenceError("compiled roster names indexes outside 1..N")
    return GenerationRoster(text=text, indexes=indexes)


# One item as the prompt states it: requested name, stored concept name, stored description.
PartRow = tuple[str, str, str | None]


def picture_needs_part_text(
    wanted: Collection[str], shown: Collection[str], *, alone_unproven: bool
) -> bool:
    """Whether a picture's items need their part wording: it shows more than was asked for.

    Generation and correction share this rule and the two texts below, so one stored picture is
    described the same way to both models.
    """

    return alone_unproven or any(concept_id not in wanted for concept_id in shown)


def picture_part_text(label: str, rows: Sequence[PartRow]) -> str:
    return _PART_TEXT.format(label=label, concepts=_part_prompt_data(rows))


def item_description_text(rows: Sequence[PartRow]) -> str:
    return _DESCRIPTION_TEXT.format(concepts=_part_prompt_data(rows))


def _part_rows(parts: Sequence[GenerationReferencePart]) -> tuple[PartRow, ...]:
    return tuple((part.subject, part.match.matched.name, part.match.description) for part in parts)


def _part_prompt_data(rows: Sequence[PartRow]) -> str:
    descriptions = [
        {"requested": requested, "concept": concept, "description": description}
        for requested, concept, description in rows
    ]
    return json.dumps(descriptions, ensure_ascii=False, separators=(",", ":"))


def compile_reference_descriptions(references: Sequence[GenerationReferenceRecord]) -> str:
    """The text for pictures deliberately withheld from the generator."""

    if not references:
        return ""
    if any(not item.description_only for item in references):
        raise GenerationReferenceError("reference description lacks a text-only binding")
    parts = tuple(part for item in references for part in item.parts)
    if any(part.match.description is None for part in parts):
        raise GenerationReferenceError("reference description is unavailable")
    return item_description_text(_part_rows(parts))


def _roster_indexes(text: str) -> tuple[int, ...]:
    # Every index the compiler emits lies within one line, so each line is scanned alone.
    return tuple(index for line in text.split("\n") for index in prompt_image_indexes(line))


def _tag(style: str, index: int) -> str:
    if style == "qwen_angle":
        return f"<image{index}>"
    if style == "picture_n":
        return f"Picture {index}"
    return f"Image {index}"


def _subject_noun(subject: str) -> str:
    """Keep the complete model subject with exact NFC normalization only."""

    return unicodedata.normalize("NFC", subject)


__all__ = [
    "CAP_REASONS",
    "DROP_CODES_KEY",
    "FROZEN_MEMBER_UNVERIFIED",
    "GENERATION_BUNDLE_VERSION",
    "MAX_VERDICT_REASON_CHARACTERS",
    "REFERENCE_VERIFICATION_UNAVAILABLE",
    "REFILL_NONE_AVAILABLE",
    "REFILL_VERIFICATION_UNAVAILABLE",
    "ROSTER_STYLES",
    "SIZE_FAILURE_CODES",
    "VERIFICATION_DROP_OUTCOMES",
    "AllocationOutcome",
    "EnhancedKeywordsSource",
    "GenerationAllocation",
    "GenerationAllocationRecord",
    "GenerationBundleMaterial",
    "GenerationExcludedRecord",
    "GenerationKeyword",
    "GenerationKeywordRecord",
    "GenerationKeywordSource",
    "GenerationReferenceBundle",
    "GenerationReferenceBundleBody",
    "GenerationReferenceError",
    "GenerationReferenceRecord",
    "GenerationReferenceRefillRecord",
    "GenerationReferenceVerdictRecord",
    "GenerationReferenceVerificationRecord",
    "GenerationRefillCandidate",
    "GenerationRoster",
    "KeywordStatus",
    "RefillStatus",
    "Resolution",
    "RetrievalFailureDetail",
    "RosterStyle",
    "VariantRequest",
    "allocate_generation_references",
    "build_generation_bundle",
    "compile_generation_roster",
    "frozen_bundle_withheld",
    "frozen_kept_bindings",
    "generation_bundle_sha256",
    "prompt_conflicts_with_roster",
    "reference_drop_code",
    "reference_drop_codes",
    "reference_record_ids",
    "reference_trim_of",
    "reference_trim_problem",
    "reference_trim_record",
]
