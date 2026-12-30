"""Automatic multi-keyword reference bundles for the scoped service principals (R3-A2).

A bundle is owned by exactly one principal, ``correction_retrieval`` or
``generation_retrieval`` (GEN-RETRIEVAL); a principal never reads another's bundle.

The knowledge service resolves every requested ENTITY keyword against one pinned
retrieval snapshot and freezes the result as one self-hashed bundle:

* Ingress text is normalized once (NFC; whitespace and blank-looking symbols to one
  ASCII space; ``Cc``, ``Cf`` and default-ignorable code points removed; canonical
  caseless folding) and a keyword whose letters belong to more than one Unicode script
  family is refused rather than silently queried.
* A candidate is eligible only when its raw dense cosine reaches the service-side
  ``min_dense_cosine`` and every gate passes. Ranking is fused score, then raw cosine,
  then record id. A stated facet must match; an unstated facet is recorded as
  ``facet_unconstrained``; any other unknown gate drops the candidate.
* At most ``per_keyword_max_references`` candidates are kept per keyword, and more
  than one only when they share the top candidate's identity (else top-1, recorded).
  A candidate the clamp discards is never fetched.
* Every kept entry records the payload digests of the rights and transfer-policy
  records its snapshot document was indexed with; the knowledge service serves or
  freezes it only while the current store heads still equal them (R3-A2 T1).
* Thresholds never come from the client: their canonical set, the embedding identity
  and the record text form are bound into the bundle as ``threshold_set_digest``.

This module is pure apart from the injected blob verdict callback, so the selection
invariants are property-tested without a store, a model or a network.
"""

from __future__ import annotations

import hashlib
import math
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, ClassVar, Final, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictFloat,
    StrictInt,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_serializer,
    model_validator,
)

from image_correction.config import (
    KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS,
    KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES,
)
from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.embedding_families import EmbeddingRunIdentity
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_contracts import (
    FacetState,
    FacetValue,
    RightsPolicyPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
    knowledge_payload_sha256,
)
from image_correction.knowledge_index import (
    _FACETS_BY_GATE,
    KnowledgeCandidateEvidence,
    KnowledgeIndexError,
    concept_assertion_fields,
)
from image_correction.knowledge_text_projection import (
    LexicalColumn,
    LexicalForm,
    TextProjection,
    validate_lexical_column_weights,
)
from image_correction.knowledge_unicode import has_allowed_scripts, is_default_ignorable
from image_correction.reference_image_channel import ImageChannelThresholds
from image_correction.reference_representatives import (
    PictureChoice,
    ReferenceSelectionSettings,
    choose_request_pictures,
    picture_order_key,
)
from image_correction.reference_retrieval import RetrievalRecord, ScoredRetrievalRecord
from image_correction.references import (
    EDITOR_INPUT_ROLES,
    MAX_CONCEPT_DESCRIPTION_CHARACTERS,
    MAX_CONCEPT_LABEL_CHARACTERS,
    MAX_VARIANT_TAG_CHARACTERS,
    ApplicabilityGate,
    BindingDecision,
    BindingStrength,
    ConceptKind,
    EdgeType,
    GateName,
    GateState,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceBinding,
    ReferenceBindingCandidate,
    ReferenceConcept,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    StoreReaderPolicy,
    StoreTransferBatch,
    StoreTransferProof,
    evaluate_reference_binding,
)
from image_correction.rights_classes import (
    RightsClassUse,
    RightsClassUses,
    canonical_rights_class_uses,
    license_class_permits,
    parse_rights_class_uses,
)
from image_correction.wait_limits import bounded_offset

# Protocol-bound identifiers. A change to any of them is a contract change, and the
# text-form, normalization, facet and multiplicity ids are part of the threshold digest
# so that a semantic change invalidates every calibrated threshold.
# v4 (decision 740): the plain request. It states the client's byte budget for the response
# (``max_bundle_bytes``) and per-keyword reference count (``per_keyword_max_references``), both
# required and bound into ``request_sha256``, so the service measures against the bound the
# consumer actually enforces. The retired v1 and v3 names are refused: they carry neither field.
AUTO_BUNDLE_REQUEST_VERSION: Literal["auto-bundle-request-v4"] = "auto-bundle-request-v4"
# v5 (R3-ROUTE-A W1 form, decision 740 fields): a keyword may also carry a ``concept_id`` and the
# ``pool_sha256`` of the ``concept-pool-v1`` result that offered it. The service then resolves
# that keyword over the assets it recorded for that concept and skips only the keyword's cosine
# floor; every other gate still runs. The retired v2 name key is gone: no model-authored field
# carries it, so no version names it.
AUTO_BUNDLE_REQUEST_VERSION_CONCEPT: Literal["auto-bundle-request-v5"] = "auto-bundle-request-v5"
AutoBundleRequestVersion = Literal["auto-bundle-request-v4", "auto-bundle-request-v5"]
# Protocol-bound code of the typed refusal when the frozen bundle's canonical response bytes
# exceed the request's ``max_bundle_bytes``; its error body carries two integers, no payload.
BUNDLE_EXCEEDS_CLIENT_BOUND = "bundle_exceeds_client_bound"
# Protocol-bound code of the typed refusal when the request asks for more references per keyword
# than the service profile allows (never clamped silently, decision 315).
PER_KEYWORD_LIMIT_EXCEEDED = "per_keyword_limit_exceeded"
# v3 (GEN-PIPELINE PM-1): every entry's rights block carries the licence id, the rights
# holder and the attribution duties. A v2 peer cannot parse a v3 bundle and the reverse
# (``extra="forbid"``), so the version names the schema and a mismatch is refused precisely.
# v4 (decision 740): the index-wide ``batches`` of the store transfer proof are serialized once
# per bundle in ``store_transfer_batches`` and every entry names its set by digest. A v3 bundle
# (three inline proof copies per entry) is refused by version, never parsed.
AUTO_BUNDLE_CONTRACT_VERSION: Literal["auto_reference_bundle_v4"] = "auto_reference_bundle_v4"
AUTO_BUNDLE_REPRESENTATIVE_VERSION: Literal["auto_reference_bundle_v5"] = "auto_reference_bundle_v5"
AutoBundleContractVersion = Literal["auto_reference_bundle_v4", "auto_reference_bundle_v5"]
ConceptPictureDrop = Literal["picture_limit", "no_eligible_picture", "concept_not_selected"]
# v4 (R3-KB-IMPORT): binds the lexical form, its column weights and the rights-class use map.
AUTO_THRESHOLD_SET_VERSION: Literal["auto-threshold-set-v4"] = "auto-threshold-set-v4"
# v4 (R-SIGMA): bind Unicode's default caseless form into the threshold identity.
QUERY_NORMALIZATION: Literal["nfc-blank-space-drop-ignorable-casefold-v4"] = (
    "nfc-blank-space-drop-ignorable-casefold-v4"
)
# Artifact-bound: NFC and casefolding follow the runtime's Unicode data, so its version
# is bound into the threshold set beside the normalization id.
QUERY_UNICODE_VERSION = unicodedata.unidata_version
FACET_POLICY: Literal["stated-must-match-unstated-unconstrained-v1"] = (
    "stated-must-match-unstated-unconstrained-v1"
)
# v2: the clamp is decided over the gate-accepted candidates before their extra blobs
# are fetched, so a candidate the clamp discards is never read (decision D7).
MULTIPLICITY_POLICY: Literal["same-identity-or-top1-v2"] = "same-identity-or-top1-v2"
SERVICE_PRINCIPAL_ID = "correction_retrieval"
# GEN-RETRIEVAL: the generation consumer; both ids equal ``KNOWLEDGE_SERVICE_PRINCIPAL_IDS``.
GENERATION_PRINCIPAL_ID = "generation_retrieval"
AUTO_BUNDLE_ID_PREFIX = "autobundle-"
AUTO_BUNDLE_ID_PATTERN = r"^autobundle-[0-9a-f]{24}$"
BLOB_ID_PATTERN = r"^[0-9a-f]{64}$"
# Protocol-bound: the stated-facet vocabulary is exactly the gate vocabulary of the index.
AUTO_FACET_NAMES: frozenset[str] = frozenset(
    name for names in _FACETS_BY_GATE.values() for name in names
)
# Protocol-bound request limits. The raw parser bounds equal the contract caps of the
# normalized text; the configured query bound is checked after normalization and is at
# most the contract cap whenever the route is enabled (config cross-check, R3-A2 T4).
_MAX_QUERY_INPUT_CHARACTERS = KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS
_MAX_FACET_VALUE_CHARACTERS = 1_024
_MAX_REQUEST_KEYWORDS = 256
# Protocol-bound: the concept id and digest alphabets of ``concept-pool-v1`` (exact, ASCII only).
_CONCEPT_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
_POOL_SHA256_PATTERN = r"^[0-9a-f]{64}$"
# Protocol-bound: licence attribution duties one frozen rights policy may carry.
_MAX_ATTRIBUTION_DUTIES = 32
# Safety-bound: categories a normalized key can never contain. Unassigned, private-use
# and surrogate code points have no stable folding, so they are refused, not dropped.
_REMOVED_CATEGORIES = frozenset({"Cc", "Cf"})
_REFUSED_CATEGORIES = frozenset({"Cs", "Co", "Cn"})
# Safety-bound: symbols that render as a blank but are not whitespace. They fold to a
# space, so a visually blank character never joins or splits a key. The Hangul fillers
# U+3164 and U+FFA0 are default-ignorable, but they are typed as fake spaces, so they
# fold to a space instead of disappearing.
_BLANK_SYMBOLS = frozenset({"\u2800", "\u3164", "\uffa0"})

AutoDestination = Literal["local", "cloud"]
DropReason = Literal[
    "dropped_media_type",
    "dropped_rights_expiring",
    "dropped_cloud_rights",
    "dropped_rights_class",
    "dropped_gate_failed",
    "dropped_gate_unknown",
    "dropped_blob_too_large",
    "dropped_blob_metadata_unavailable",
    "dropped_picture_unselected",
]
# A blob over a configured size bound drops only its candidate (decision D7); the
# verdict names the bound, and the drop records it as its reason code.
BlobSizeVerdict = Literal["blob_exceeds_byte_bound", "blob_exceeds_pixel_bound"]


class AutoBundleError(RuntimeError):
    """A safe, structured automatic-bundle failure with an HTTP status and code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: Mapping[str, int] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        # Integer diagnostics only (for example measured and bound byte counts); never text.
        self.details = None if details is None else dict(details)


class _AutoModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class AutoBundleFacet(_AutoModel):
    """One facet value the prompt states for a keyword."""

    # Membership in the gate vocabulary is checked after parsing, with a precise code.
    name: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=_MAX_FACET_VALUE_CHARACTERS)


class AutoBundleKeyword(_AutoModel):
    """One positive ENTITY requirement of the job ledger, as the client states it."""

    requirement_id: RegistryId
    requirement_kind: Literal["entity"]
    polarity: Literal["positive"]
    query: str = Field(min_length=1, max_length=_MAX_QUERY_INPUT_CHARACTERS)
    facets: tuple[AutoBundleFacet, ...] = Field(max_length=len(AUTO_FACET_NAMES))
    # v3 only: the concept the pool route offered for this keyword and the digest of that pool
    # result. Both or neither; absent from the serialized form when None.
    concept_id: str | None = Field(
        default=None, pattern=_CONCEPT_ID_PATTERN, exclude_if=lambda value: value is None
    )
    pool_sha256: str | None = Field(
        default=None, pattern=_POOL_SHA256_PATTERN, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_concept_binding(self) -> AutoBundleKeyword:
        if (self.concept_id is None) != (self.pool_sha256 is None):
            raise ValueError("a concept id and the digest of its pool result travel together")
        return self


class AutoBundleRequest(_AutoModel):
    """Retrieve-and-freeze request; it has no threshold or score field.

    It states two consumer limits, both required strict positive integers (no default, no
    coercion): the byte budget the client enforces on the response body and the number of
    references per keyword it will use. The optional reserve count is included in that
    total. All three values are covered by ``request_sha256``.
    """

    request_version: AutoBundleRequestVersion
    job_id: RegistryId
    ledger_sha256: Sha256Digest
    destination: AutoDestination
    max_bundle_bytes: StrictInt = Field(ge=1)
    per_keyword_max_references: StrictInt = Field(ge=1)
    reserve_per_keyword: StrictInt = Field(default=0, ge=0, exclude_if=lambda value: value == 0)
    total_reference_limit: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )
    prefer_item_alone: StrictBool = Field(default=False, exclude_if=lambda value: not value)
    keywords: tuple[AutoBundleKeyword, ...] = Field(min_length=1, max_length=_MAX_REQUEST_KEYWORDS)

    @model_validator(mode="after")
    def validate_version(self) -> AutoBundleRequest:
        if self.reserve_per_keyword >= self.per_keyword_max_references:
            raise ValueError("a reserve must leave primary reference capacity")
        if self.request_version != AUTO_BUNDLE_REQUEST_VERSION_CONCEPT and any(
            keyword.concept_id is not None for keyword in self.keywords
        ):
            raise ValueError("a concept id needs auto-bundle-request-v5")
        if self.total_reference_limit is not None and (
            self.request_version != AUTO_BUNDLE_REQUEST_VERSION_CONCEPT
            or not any(keyword.concept_id is not None for keyword in self.keywords)
        ):
            raise ValueError("total_reference_limit needs a bound concept request")
        if self.prefer_item_alone and self.total_reference_limit is None:
            raise ValueError("an item-only preference needs a bound picture limit")
        return self


@dataclass(frozen=True, slots=True)
class NormalizedKeyword:
    """A keyword after ingress normalization; facets are sorted by name."""

    requirement_id: str
    query_text: str
    facets: tuple[tuple[str, str], ...]
    # The pool-offered concept and the digest of the pool result that offered it (v3 only).
    concept_id: str | None = None
    pool_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class AutoSelectionPolicy:
    """Service-side selection values, taken only from the validated profile."""

    min_dense_cosine: float
    per_keyword_max_references: int
    candidate_window: int
    min_rights_validity_seconds: int
    destination: AutoDestination
    require_cloud_retention: bool
    allowed_media_types: frozenset[str]
    # The profile's ``knowledge.index.rights_class_uses`` (validated there).
    rights_class_uses: RightsClassUses
    reserve_per_keyword: int = 0

    def __post_init__(self) -> None:
        if not math.isfinite(self.min_dense_cosine) or not -1.0 <= self.min_dense_cosine <= 1.0:
            raise ValueError("min_dense_cosine must be a finite raw cosine")
        if self.per_keyword_max_references < 1 or self.candidate_window < 1:
            raise ValueError("selection limits must be positive")
        if not 0 <= self.reserve_per_keyword < self.per_keyword_max_references:
            raise ValueError("a reserve must leave primary reference capacity")
        if self.min_rights_validity_seconds < 0:
            raise ValueError("rights validity horizon cannot be negative")
        if not self.allowed_media_types or not self.allowed_media_types.issubset(
            KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES
        ):
            raise ValueError("allowed media types must be a non-empty raster subset")


class AutoThresholdSet(_AutoModel):
    """Every value that changes which candidates a keyword selects."""

    version: Literal["auto-threshold-set-v4"]
    min_dense_cosine: StrictFloat = Field(ge=-1.0, le=1.0)
    per_keyword_max_references: StrictInt = Field(ge=1)
    reserve_per_keyword: StrictInt = Field(default=0, ge=0, exclude_if=lambda value: value == 0)
    candidate_window: StrictInt = Field(ge=1)
    min_rights_validity_seconds: StrictInt = Field(ge=0)
    max_blob_bytes: StrictInt = Field(ge=1)
    allowed_media_types: tuple[str, ...] = Field(min_length=1)
    cloud_retention_required: StrictBool
    fusion_algorithm: str = Field(min_length=1, max_length=64)
    # Copies of the index profile weights, which are relative (the fusion divides by their sum):
    # no value above one is out of domain, so no source ceiling repeats the profile (decision 315).
    lexical_weight: StrictFloat = Field(ge=0.0)
    dense_weight: StrictFloat = Field(ge=0.0)
    # Artifact-bound: both must equal the approved run identity (``validate_finite``), so the
    # approved artifact is the only width and no source ceiling repeats it.
    embedding_model: str = Field(min_length=1)
    embedding_revision: str = Field(min_length=1)
    dimensions: StrictInt = Field(ge=1)
    embedding_identity: EmbeddingRunIdentity
    record_text_form: TextProjection
    lexical_form: LexicalForm
    lexical_column_weights: dict[LexicalColumn, StrictFloat]
    # Canonical form: class names sorted, each use list sorted and unique.
    rights_class_uses: dict[str, tuple[str, ...]]
    query_normalization: Literal["nfc-blank-space-drop-ignorable-casefold-v4"]
    unicode_version: str = Field(pattern=r"^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$")
    facet_policy: Literal["stated-must-match-unstated-unconstrained-v1"]
    multiplicity_policy: Literal["same-identity-or-top1-v2"]
    # Decision 558: the prompt-text to reference-image channel. Absent, and outside the digest,
    # when the channel is off, so a bundle frozen without it keeps its threshold-set digest.
    image_channel: ImageChannelThresholds | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("rights_class_uses", mode="before")
    @classmethod
    def canonical_class_uses(cls, value: object) -> object:
        return canonical_rights_class_uses(parse_rights_class_uses(value))

    def class_uses(self) -> RightsClassUses:
        return parse_rights_class_uses(self.rights_class_uses)

    @field_validator("allowed_media_types")
    @classmethod
    def validate_media_types(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(value))) != value or not set(value).issubset(
            KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES
        ):
            raise ValueError("threshold media types must be a sorted unique raster subset")
        return value

    @model_validator(mode="after")
    def validate_finite(self) -> AutoThresholdSet:
        identity = EmbeddingRunIdentity.model_validate(
            self.embedding_identity.model_dump(mode="python")
        )
        if (self.embedding_model, self.embedding_revision, self.dimensions) != (
            identity.model,
            identity.revision,
            identity.dimensions,
        ):
            raise ValueError("threshold and embedding run identities disagree")
        validate_lexical_column_weights(self.lexical_form, self.lexical_column_weights)
        if not all(
            math.isfinite(item)
            for item in (self.min_dense_cosine, self.lexical_weight, self.dense_weight)
        ):
            raise ValueError("threshold values must be finite")
        return self


def threshold_set_digest(threshold_set: AutoThresholdSet) -> str:
    """Hash a revalidated v2 set including every explicit embedding-run identity field."""

    validated = AutoThresholdSet.model_validate(threshold_set.model_dump(mode="python"))
    return hashlib.sha256(canonical_json_bytes(validated.model_dump(mode="python"))).hexdigest()


def query_instruction_sha256(instruction: str) -> str:
    """Hash the configured query instruction exactly as the embedding runtime uses it."""

    return hashlib.sha256(instruction.encode("utf-8")).hexdigest()


class AutoBundleBlob(_AutoModel):
    """Validated, content-addressed reference bytes; never a filesystem path."""

    blob_id: Sha256Digest
    media_type: Literal["image/jpeg", "image/png", "image/webp"]
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    byte_size: StrictInt = Field(ge=1)


class AutoBundleRights(_AutoModel):
    """The rights an entry was frozen with; ``payload_sha256`` binds the store record."""

    policy_id: RegistryId
    version_id: RegistryId
    payload_sha256: Sha256Digest
    expires_at: datetime | None
    granted_actions: frozenset[RightsAction]
    cloud_retention_allowed: bool | None
    # GEN-PIPELINE PM-1: the licence terms the policy was frozen with, so a generation job can
    # record the duties of the references it used from this frozen bundle and never from a
    # later registry read. Required (no default): a bundle without them fails to parse.
    license_id: str | None = Field(max_length=512)
    rights_holder: str | None = Field(max_length=1_024)
    attribution_duties: tuple[Annotated[str, StringConstraints(max_length=1_024)], ...] = Field(
        max_length=_MAX_ATTRIBUTION_DUTIES
    )

    @field_validator("expires_at")
    @classmethod
    def validate_expiry(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _utc(value, "rights expiry")


class AutoBundleTransfer(_AutoModel):
    """The transfer-policy record an entry was frozen with, bound by payload digest."""

    policy_id: RegistryId
    payload_sha256: Sha256Digest
    proof: StoreTransferProof | None = Field(default=None, exclude_if=lambda value: value is None)


@dataclass(frozen=True, slots=True)
class SnapshotAuthorization:
    """The rights and transfer-policy payloads one snapshot document was indexed with.

    The digests are ``knowledge_payload_sha256`` of the joined store payloads, so they
    compare directly with the current store heads (R3-A2 T1).
    """

    rights_policy_id: str
    rights_payload_sha256: str
    transfer_policy_id: str
    transfer_payload_sha256: str


class AutoCandidateScores(_AutoModel):
    """Raw cosine in [-1, 1] beside the [0, 1] scores the fusion uses."""

    raw_cosine: StrictFloat = Field(ge=-1.0, le=1.0)
    dense: StrictFloat = Field(ge=0.0, le=1.0)
    lexical: StrictFloat = Field(ge=0.0, le=1.0)
    fusion: StrictFloat = Field(ge=0.0, le=1.0)
    pool_rank: StrictInt = Field(ge=1)
    # Decision 558: the query-to-image cosine and rank, and whether that hit alone cleared the
    # channel floor. Absent (and outside the digest) when the image channel is off.
    image_cosine: StrictFloat | None = Field(
        default=None, ge=-1.0, le=1.0, exclude_if=lambda value: value is None
    )
    image_rank: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    image_eligible: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)


class ShownConcept(_AutoModel):
    concept_id: RegistryId
    name: str = Field(min_length=1, max_length=MAX_CONCEPT_LABEL_CHARACTERS)


class PictureConceptMatch(_AutoModel):
    matched: ShownConcept
    assertion_id: RegistryId
    other_shown: tuple[ShownConcept, ...]
    assertion_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    description: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS,
        exclude_if=lambda value: value is None,
    )
    item_alone: StrictBool = Field(default=False, exclude_if=lambda value: not value)


class AutoBundleEntry(_AutoModel):
    record_id: str = Field(min_length=1, max_length=256)
    rank: StrictInt = Field(ge=1)
    scores: AutoCandidateScores
    identity_key: tuple[str, ...] = Field(min_length=1)
    annotations: tuple[str, ...]
    candidate: ReferenceBindingCandidate
    binding: ReferenceBinding
    rights: AutoBundleRights
    transfer: AutoBundleTransfer
    blob: AutoBundleBlob
    # Reserve-enabled freezes record the slot before any raster inspection can drop a primary.
    reserve: StrictBool | None = Field(default=None, exclude_if=lambda value: value is None)
    # Decision 357: the asset's curator-confirmed variant tag. Absent (and outside the digest)
    # when the asset has none, so a bundle of untagged assets keeps its digest.
    variant_tag: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_VARIANT_TAG_CHARACTERS,
        exclude_if=lambda value: value is None,
    )
    # Batch E1b: the asset's concept kind, copied from the stored asset. Absent (and outside the
    # digest) when the asset has none, so a bundle of unstamped assets keeps its digest.
    concept_kind: ConceptKind | None = Field(default=None, exclude_if=lambda value: value is None)
    concept_match: PictureConceptMatch | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class AutoBundleDrop(_AutoModel):
    record_id: str = Field(min_length=1, max_length=256)
    reason: DropReason
    raw_cosine: StrictFloat = Field(ge=-1.0, le=1.0)
    fusion_score: StrictFloat = Field(ge=0.0, le=1.0)
    # Every code the gates produced is kept; the producer no longer truncates it.
    reason_codes: tuple[str, ...]


class AutoKeywordResolution(_AutoModel):
    requirement_id: RegistryId
    query_text: str = Field(min_length=1, max_length=_MAX_QUERY_INPUT_CHARACTERS)
    stated_facets: tuple[tuple[str, str], ...]
    status: Literal["matched", "no_match_above_threshold"]
    entries: tuple[AutoBundleEntry, ...]
    drops: tuple[AutoBundleDrop, ...]
    multiplicity_clamped: StrictBool
    clamped_record_ids: tuple[str, ...]
    above_threshold_count: StrictInt = Field(ge=0)
    evaluated_count: StrictInt = Field(ge=0)
    # The concept this keyword was resolved over (request v3) and the pool result that offered
    # it, echoed. Absent (and outside the digest) when None, so a v1 bundle keeps its
    # digest. For such a keyword ``above_threshold_count`` counts the concept's candidates.
    concept_id: str | None = Field(
        default=None, pattern=_CONCEPT_ID_PATTERN, exclude_if=lambda value: value is None
    )
    concept_pool_sha256: str | None = Field(
        default=None, pattern=_POOL_SHA256_PATTERN, exclude_if=lambda value: value is None
    )
    concept_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CONCEPT_LABEL_CHARACTERS,
        exclude_if=lambda value: value is None,
    )
    concept_drop_reason: ConceptPictureDrop | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class AutoProjectionEntry(_AutoModel):
    requirement_id: RegistryId
    record_id: str = Field(min_length=1, max_length=256)
    reference_asset_id: RegistryId
    reference_version_id: RegistryId
    reference_role: ReferenceRole
    binding_strength: BindingStrength
    allowed_transfers: frozenset[str]
    blob_id: Sha256Digest
    media_type: Literal["image/jpeg", "image/png", "image/webp"]


class FrozenPictureSelection(_AutoModel):
    settings: ReferenceSelectionSettings
    total_reference_limit: StrictInt = Field(ge=1)
    picture_order: tuple[RegistryId, ...]


class AutoReferenceBundleBody(_AutoModel):
    """Every bound field of a bundle; the digest covers exactly this content."""

    contract_version: AutoBundleContractVersion
    owner_principal: RegistryId
    job_id: RegistryId
    ledger_sha256: Sha256Digest
    request_sha256: Sha256Digest
    destination: AutoDestination
    snapshot_id: str = Field(min_length=1, max_length=128)
    threshold_set: AutoThresholdSet
    threshold_set_digest: Sha256Digest
    status: Literal["ready"]
    frozen_at: datetime
    expires_at: datetime
    keywords: tuple[AutoKeywordResolution, ...] = Field(
        min_length=1, max_length=_MAX_REQUEST_KEYWORDS
    )
    editor_projection: tuple[AutoProjectionEntry, ...]
    verifier_projection: tuple[AutoProjectionEntry, ...]
    transfer_reader_policy: StoreReaderPolicy | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    picture_selection: FrozenPictureSelection | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("frozen_at", "expires_at")
    @classmethod
    def validate_times(cls, value: datetime) -> datetime:
        return _utc(value, "bundle time")

    @model_validator(mode="before")
    @classmethod
    def hydrate_store_proofs(cls, value: object, info: ValidationInfo) -> object:
        """Wire form in, in-memory form out; the in-memory entries carry their full proof."""

        if not isinstance(value, Mapping):
            return value
        if _WIRE_TABLE_KEY not in value:
            if info.mode == "json":
                # Stored and served bytes are always the wire form: a v4 body without its table
                # is never read as inline proofs.
                raise ValueError("a v4 bundle needs its store transfer batch table")
            return value
        try:
            return _hydrate_wire(value)
        except (KeyError, TypeError, AttributeError):
            raise ValueError("malformed v4 bundle store transfer table") from None

    @model_serializer(mode="wrap")
    def serialize_wire(
        self, handler: SerializerFunctionWrapHandler, info: SerializationInfo
    ) -> dict[str, Any]:
        """The only serialized form: every distinct ``batches`` set once, entries by digest.

        Every ``model_dump`` (bundle identity, HTTP body, stored file) goes through here, so a
        hydrated in-memory bundle can never reach the digest or the wire with inline proofs.
        The inline proofs are never dumped per entry (that would copy the index-sized set once
        per consumer): the stripped bundle is dumped and each distinct set is dumped once.
        """

        return _dedupe_wire(handler(_without_proofs(self)), self, info.mode)


class AutoReferenceBundle(AutoReferenceBundleBody):
    """A frozen, self-hashed automatic bundle; every invariant is rechecked on load."""

    bundle_id: str = Field(pattern=AUTO_BUNDLE_ID_PATTERN)
    bundle_sha256: Sha256Digest
    wire_version: ClassVar[AutoBundleContractVersion] = AUTO_BUNDLE_CONTRACT_VERSION

    @classmethod
    def from_wire(cls, payload: object) -> AutoReferenceBundle:
        """Validate parsed wire JSON; the v4 batch table is required, never defaulted."""

        if not isinstance(payload, Mapping) or _WIRE_TABLE_KEY not in payload:
            raise ValueError("a v4 bundle needs its store transfer batch table")
        return cls.model_validate(payload)

    @model_validator(mode="after")
    def validate_bundle(self) -> AutoReferenceBundle:
        if self.contract_version != self.wire_version:
            raise ValueError("automatic bundle contract version does not match its reader")
        _validate_picture_selection(self)
        digest = _bundle_body_sha256(
            self.model_dump(mode="python", exclude={"bundle_id", "bundle_sha256"})
        )
        if digest != self.bundle_sha256 or self.bundle_id != _bundle_id(digest):
            raise ValueError("automatic bundle identity does not match its content")
        if self.threshold_set_digest != threshold_set_digest(self.threshold_set):
            raise ValueError("automatic bundle threshold digest does not match its set")
        if self.expires_at <= self.frozen_at:
            raise ValueError("automatic bundle must expire after it was frozen")
        requirement_ids = [item.requirement_id for item in self.keywords]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("automatic bundle resolves a requirement more than once")
        for keyword in self.keywords:
            _validate_resolution(self, keyword)
        editor, verifier = derive_auto_projections(self.keywords)
        if self.editor_projection != editor or self.verifier_projection != verifier:
            raise ValueError("automatic bundle projections do not match its entries")
        return self


class AutoReferenceBundleV5(AutoReferenceBundle):
    """The reader for representative picture choices and per-concept evidence."""

    wire_version: ClassVar[AutoBundleContractVersion] = AUTO_BUNDLE_REPRESENTATIVE_VERSION


def normalize_ingress_text(value: str, *, field: Literal["keyword", "facet"]) -> str:
    """Normalize one client text value at the knowledge API boundary.

    NFC first. Then, per code point: every ``str.isspace`` character and every
    blank-looking symbol becomes one ASCII space (so a newline or a braille blank never
    joins words); unassigned, private-use and surrogate code points are refused;
    ``Cc``, ``Cf`` and Default_Ignorable_Code_Point characters (zero-width characters,
    the combining grapheme joiner, variation selectors) are removed. Then canonical
    caseless folding (NFD, casefold, NFC) and whitespace collapse. Casefolding is
    locale-independent; it keeps the Greek final sigma where Unicode's Final_Sigma context
    holds (``str.lower`` decides it), because the folded query is also the embedded text.
    Every sigma form still folds to one spelling per position, so matching stays caseless.
    The whole pass is applied again and must be a fixpoint.
    """

    normalized = _normalize_once(value, field)
    if not normalized:
        raise AutoBundleError(
            422,
            f"{field}_empty_after_normalization",
            f"The {field} is empty after normalization.",
        )
    if _normalize_once(normalized, field) != normalized:
        raise AutoBundleError(
            422,
            f"{field}_normalization_unstable",
            f"The {field} has no stable normalized form.",
        )
    return normalized


def normalize_auto_bundle_request(
    request: AutoBundleRequest,
    *,
    max_keywords: int,
    max_query_characters: int,
) -> tuple[NormalizedKeyword, ...]:
    """Validate and normalize every keyword before any embedding or store work."""

    if len(request.keywords) > max_keywords:
        raise AutoBundleError(
            422, "keyword_limit_exceeded", "The request exceeds the configured keyword limit."
        )
    seen: set[str] = set()
    normalized: list[NormalizedKeyword] = []
    for keyword in request.keywords:
        if keyword.requirement_id in seen:
            raise AutoBundleError(
                422,
                "keyword_requirement_duplicate",
                "Each requirement may appear in one keyword only.",
            )
        seen.add(keyword.requirement_id)
        query = normalize_ingress_text(keyword.query, field="keyword")
        # Casefolding can lengthen text ("ß" -> "ss"), so the bound applies to the
        # normalized form, before any embedding work; it never exceeds the contract cap.
        if len(query) > min(max_query_characters, _MAX_QUERY_INPUT_CHARACTERS):
            raise AutoBundleError(
                422,
                "keyword_too_long",
                f"Keyword {keyword.requirement_id} exceeds the configured query length.",
            )
        if not has_allowed_scripts(query):
            raise AutoBundleError(
                422,
                "keyword_mixed_script",
                f"Keyword {keyword.requirement_id} has an incompatible script combination.",
            )
        facets: dict[str, str] = {}
        for facet in keyword.facets:
            if facet.name not in AUTO_FACET_NAMES:
                raise AutoBundleError(
                    422,
                    "facet_name_unsupported",
                    f"Keyword {keyword.requirement_id} states an unsupported facet name.",
                )
            if facet.name in facets:
                raise AutoBundleError(
                    422,
                    "facet_name_duplicate",
                    f"Keyword {keyword.requirement_id} states a facet more than once.",
                )
            value = normalize_ingress_text(facet.value, field="facet")
            if len(value) > _MAX_FACET_VALUE_CHARACTERS:
                raise AutoBundleError(
                    422,
                    "facet_value_too_long",
                    f"Keyword {keyword.requirement_id} has a facet value that is too long.",
                )
            if not has_allowed_scripts(value):
                raise AutoBundleError(
                    422,
                    "facet_mixed_script",
                    f"Keyword {keyword.requirement_id} has a facet with incompatible scripts.",
                )
            facets[facet.name] = value
        normalized.append(
            NormalizedKeyword(
                requirement_id=keyword.requirement_id,
                query_text=query,
                facets=tuple(sorted(facets.items())),
                concept_id=keyword.concept_id,
                pool_sha256=keyword.pool_sha256,
            )
        )
    return tuple(normalized)


def auto_bundle_request_sha256(
    principal_id: str, request: AutoBundleRequest, keywords: Sequence[NormalizedKeyword]
) -> str:
    """The request digest the service stores and the client recomputes (ATK-ID-01).

    Both versions hash the client byte budget and per-keyword reference count (so a changed
    limit is a changed request, an idempotency conflict and a different bundle); the concept
    version also hashes each keyword's concept id and pool digest.
    """

    items: list[dict[str, object]] = []
    for keyword in keywords:
        item: dict[str, object] = {
            "requirement_id": keyword.requirement_id,
            "query_text": keyword.query_text,
            "facets": [list(facet) for facet in keyword.facets],
        }
        if request.request_version == AUTO_BUNDLE_REQUEST_VERSION_CONCEPT:
            item["concept_id"] = keyword.concept_id
            item["pool_sha256"] = keyword.pool_sha256
        items.append(item)
    return hashlib.sha256(
        canonical_json_bytes(
            {
                "principal_id": principal_id,
                "request_version": request.request_version,
                "job_id": request.job_id,
                "ledger_sha256": request.ledger_sha256,
                "destination": request.destination,
                "max_bundle_bytes": request.max_bundle_bytes,
                "per_keyword_max_references": request.per_keyword_max_references,
                **(
                    {"reserve_per_keyword": request.reserve_per_keyword}
                    if request.reserve_per_keyword
                    else {}
                ),
                **(
                    {"total_reference_limit": request.total_reference_limit}
                    if request.total_reference_limit is not None
                    else {}
                ),
                **({"prefer_item_alone": True} if request.prefer_item_alone else {}),
                "keywords": items,
            }
        )
    ).hexdigest()


def canonical_bundle_response_bytes(bundle: AutoReferenceBundle) -> bytes:
    """The single canonical byte form of a bundle response body (what the HTTP route serves).

    The canonical encoding (the one ``bundle_sha256`` is computed with) sorts keys and set
    members, so the measured size, the served bytes and a later reread are identical. The
    client byte budget is compared with ``len`` of exactly these bytes (headers excluded).
    """

    return canonical_json_bytes(bundle.model_dump(mode="python"))


BlobVerdict = AutoBundleBlob | BlobSizeVerdict | Literal["blob_metadata_unavailable"]
BlobVerifier = Callable[[RetrievalRecord, ReferenceAsset], BlobVerdict]
_BLOB_SIZE_VERDICTS: frozenset[str] = frozenset(get_args(BlobSizeVerdict))


@dataclass(frozen=True, slots=True)
class _Accepted:
    record: RetrievalRecord
    asset: ReferenceAsset
    scored: ScoredRetrievalRecord
    pool_rank: int
    identity_key: tuple[str, ...]
    annotations: tuple[str, ...]
    candidate: ReferenceBindingCandidate
    binding: ReferenceBinding


def rank_scored_records(
    scored: Sequence[ScoredRetrievalRecord],
) -> tuple[ScoredRetrievalRecord, ...]:
    """Total order: fused score, then raw cosine, both descending, then record id."""

    return tuple(
        sorted(
            scored,
            key=lambda item: (-item.fusion_score, -item.raw_cosine, item.record.record_id),
        )
    )


def concept_candidates(
    ranked: Sequence[ScoredRetrievalRecord], allowed_assets: frozenset[str]
) -> tuple[ScoredRetrievalRecord, ...]:
    """The ranked records of the bound concept's assets (the request-v3 candidate pool).

    Allowlist invariant (R3-ROUTE-A W1): a record enters the concept path only when its asset id
    is one the knowledge service itself recorded for an ok pool result of this principal, job and
    keyword. The cosine floor is the only rule skipped; every record returned here still passes
    every gate of ``_gate_candidate`` and the blob checks, and nothing outside the allowlist can
    be added by a score.
    """

    return tuple(
        item for item in ranked if item.record.candidate.reference_asset_id in allowed_assets
    )


def resolve_keyword(
    keyword: NormalizedKeyword,
    scored: Sequence[ScoredRetrievalRecord],
    *,
    evidence: Mapping[str, KnowledgeCandidateEvidence],
    policy: AutoSelectionPolicy,
    evaluated_at: datetime,
    blob_verdict: BlobVerifier,
    allowed_assets: frozenset[str] | None = None,
    reserve_verdict: BlobVerifier | None = None,
) -> AutoKeywordResolution:
    """Select at most k gated, above-threshold candidates for one keyword.

    The pool is every record whose raw cosine reaches the threshold, in rank order, and
    at most its first ``candidate_window`` entries are evaluated. A request-v3 keyword with a
    ``concept_id`` instead takes every record of the bound concept's ``allowed_assets`` in the
    same rank order, with no cosine floor; a concept with no record in the snapshot is refused
    (``concept_assets_not_indexed``) and one whose records all fail a gate ends
    ``no_match_above_threshold`` with each drop recorded, never a cosine fallback. The top entry
    is the first gate-accepted candidate whose blob is within the configured size bounds. The
    next k-1 gate-accepted candidates are its extras: if any has another identity, every
    extra is clamped (recorded, never fetched); otherwise primary bytes are checked,
    and an extra over a size bound is dropped and not replaced (decision D7). Every
    evaluated candidate ends kept, dropped or clamped, and is recorded as such.
    """

    evaluated_at = _utc(evaluated_at, "evaluation time")
    ranked = rank_scored_records(scored)
    if keyword.concept_id is None:
        if allowed_assets is not None:
            raise AutoBundleError(
                500, "auto_bundle_concept_unexpected", "A keyword without a concept has assets."
            )
        # An image-channel hit enters on its own floor (``image_eligible``); the text floor
        # still decides every other record. Both leave through the same gates below.
        pool = tuple(
            item
            for item in ranked
            if item.raw_cosine >= policy.min_dense_cosine or item.image_eligible
        )
    else:
        if allowed_assets is None:
            raise AutoBundleError(
                500, "auto_bundle_concept_unbound", "A concept keyword has no recorded assets."
            )
        pool = concept_candidates(ranked, allowed_assets)
        if not pool:
            raise AutoBundleError(
                409,
                "concept_assets_not_indexed",
                f"Keyword {keyword.requirement_id} names a concept with no record in the snapshot.",
            )
    window = pool[: policy.candidate_window]
    stated = dict(keyword.facets)
    horizon = evaluated_at + timedelta(seconds=bounded_offset(policy.min_rights_validity_seconds))
    drops: list[tuple[int, AutoBundleDrop]] = []
    top: tuple[_Accepted, AutoBundleBlob] | None = None
    extras: list[_Accepted] = []
    primary_count = policy.per_keyword_max_references - policy.reserve_per_keyword
    primary_slots = 0
    evaluated = 0
    position = 0

    def next_accepted() -> _Accepted | None:
        """The next gate-accepted window candidate; every candidate passed is recorded."""

        nonlocal position, evaluated
        while position < len(window):
            pool_rank, item = position + 1, window[position]
            position += 1
            evaluated += 1
            accepted = _gate_candidate(
                keyword,
                item,
                pool_rank,
                evidence=evidence,
                policy=policy,
                stated=stated,
                evaluated_at=evaluated_at,
                horizon=horizon,
                drops=drops,
            )
            if accepted is not None:
                return accepted
        return None

    while top is None:
        if policy.reserve_per_keyword and primary_slots >= primary_count:
            break
        accepted = next_accepted()
        if accepted is None:
            break
        if policy.reserve_per_keyword:
            primary_slots += 1
        blob = _fetch_blob(accepted, blob_verdict, drops)
        if blob is not None:
            top = (accepted, blob)
            if not policy.reserve_per_keyword:
                primary_slots = 1
    while top is not None and primary_slots + len(extras) < policy.per_keyword_max_references:
        extra = next_accepted()
        if extra is None:
            break
        extras.append(extra)

    kept: list[tuple[_Accepted, AutoBundleBlob, bool]] = []
    clamped: tuple[str, ...] = ()
    if top is not None:
        kept.append((*top, False))
        if any(extra.identity_key != top[0].identity_key for extra in extras):
            clamped = tuple(extra.record.record_id for extra in extras)
        else:
            # A reserve candidate whose blob cannot be verified frees its slot and the next
            # gate-accepted pool candidate takes it (refon): the reserve is the refill source, so
            # an unusable first reserve member must not leave a concept's other approved assets
            # untried. Primary slots keep decision D7 (dropped, not replaced). Every drawn
            # candidate is bounded by ``candidate_window``; a replacement of another identity
            # clamps every extra exactly as an initial one does.
            seen = list(extras)
            pending = list(extras)
            slot = primary_slots
            extra_kept: list[tuple[_Accepted, AutoBundleBlob, bool]] = []
            while pending:
                extra = pending.pop(0)
                is_reserve = slot >= primary_count
                slot += 1
                if not is_reserve:
                    verifier = blob_verdict
                elif reserve_verdict is not None:
                    verifier = reserve_verdict
                else:
                    raise AutoBundleError(
                        500, "auto_bundle_blob_verdict_invalid", "Missing reserve metadata reader."
                    )
                blob = _fetch_blob(extra, verifier, drops)
                if blob is not None:
                    extra_kept.append((extra, blob, is_reserve))
                    continue
                if not is_reserve:
                    continue
                replacement = next_accepted()
                if replacement is None:
                    continue
                seen.append(replacement)
                if replacement.identity_key != top[0].identity_key:
                    clamped = tuple(item.record.record_id for item in seen)
                    extra_kept = []
                    break
                pending.append(replacement)
            kept.extend(extra_kept)
    entries = tuple(
        _entry(accepted, blob, rank, reserve=is_reserve if policy.reserve_per_keyword else None)
        for rank, (accepted, blob, is_reserve) in enumerate(kept, start=1)
    )
    return AutoKeywordResolution(
        requirement_id=keyword.requirement_id,
        query_text=keyword.query_text,
        stated_facets=keyword.facets,
        concept_id=keyword.concept_id,
        concept_pool_sha256=keyword.pool_sha256,
        status="matched" if entries else "no_match_above_threshold",
        entries=entries,
        drops=tuple(drop for _, drop in sorted(drops, key=lambda item: item[0])),
        multiplicity_clamped=bool(clamped),
        clamped_record_ids=clamped,
        above_threshold_count=len(pool),
        evaluated_count=evaluated,
    )


def picture_concept_matches(record: RetrievalRecord) -> dict[str, PictureConceptMatch]:
    """Read depicted concept labels and assertions from the pinned record evidence."""
    try:
        document = loads_bounded(record.evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        asset = ReferenceAsset.model_validate(document["asset"])
        by_concept: dict[str, tuple[ShownConcept, ReferenceAssertion, str | None]] = {}
        for joined in document["evidence"]:
            assertion = ReferenceAssertion.model_validate(joined["assertion"])
            subject_data = joined["subject"]
            if assertion.predicate != EdgeType.DEPICTS.value or "asset_id" in subject_data:
                continue
            subject = ReferenceConcept.model_validate(subject_data)
            if (
                subject.concept_id != assertion.subject_id
                or assertion.assertion_id not in asset.assertion_ids
                or assertion.withdrawn
            ):
                raise ValueError("depicts assertion is not bound to its picture and concept")
            shown = ShownConcept(concept_id=subject.concept_id, name=subject.preferred_label)
            previous = by_concept.get(shown.concept_id)
            if previous is None or assertion.assertion_id < previous[1].assertion_id:
                by_concept[shown.concept_id] = (shown, assertion, subject.description)
        return {
            key: PictureConceptMatch(
                matched=shown,
                assertion_id=assertion.assertion_id,
                assertion_sha256=picture_assertion_sha256(assertion),
                other_shown=tuple(
                    row[0] for other_id, row in sorted(by_concept.items()) if other_id != key
                ),
                description=description,
                item_alone=asset.item_alone_concept_id == key and len(by_concept) == 1,
            )
            for key, (shown, assertion, description) in by_concept.items()
        }
    except (KeyError, TypeError, ValueError) as error:
        raise AutoBundleError(
            409, "concept_binding_stale", "The picture has invalid depicted-concept evidence."
        ) from error


def picture_assertion_sha256(assertion: ReferenceAssertion) -> str:
    return hashlib.sha256(canonical_json_bytes(assertion.model_dump(mode="python"))).hexdigest()


@dataclass(frozen=True, slots=True)
class ScoredRepresentative:
    scored: ScoredRetrievalRecord
    match: PictureConceptMatch
    rank: int

    def choice(self, keyword: NormalizedKeyword) -> PictureChoice:
        record = self.scored.record
        return PictureChoice(
            requirement_id=keyword.requirement_id,
            concept_id=self.match.matched.concept_id,
            asset_id=record.candidate.reference_asset_id,
            record_id=record.record_id,
            shown=frozenset(
                item.concept_id for item in (self.match.matched, *self.match.other_shown)
            ),
            keyword_score=self.scored.fusion_score,
            representative_rank=self.rank,
            item_alone=self.match.item_alone,
        )


def resolve_representative_keywords(
    keywords: Sequence[NormalizedKeyword],
    scored: Mapping[str, Sequence[ScoredRepresentative]],
    *,
    concept_names: Mapping[str, str],
    evidence: Mapping[str, KnowledgeCandidateEvidence],
    policy: AutoSelectionPolicy,
    settings: ReferenceSelectionSettings,
    total_limit: int,
    evaluated_at: datetime,
    verifier: BlobVerifier,
    reserve_verifier: BlobVerifier,
    prefer_item_alone: bool = False,
) -> tuple[list[AutoKeywordResolution], FrozenPictureSelection]:
    """Gate bounded candidates, choose physical pictures and retain each keyword's evidence."""
    wanted = frozenset(keyword.concept_id for keyword in keywords if keyword.concept_id is not None)
    horizon = evaluated_at + timedelta(seconds=bounded_offset(policy.min_rights_validity_seconds))
    accepted: dict[PictureChoice, tuple[_Accepted, PictureConceptMatch]] = {}
    drops: dict[str, list[tuple[int, AutoBundleDrop]]] = defaultdict(list)
    entries: dict[str, list[AutoBundleEntry]] = defaultdict(list)
    evaluated: dict[str, int] = {}
    primary_limit = policy.per_keyword_max_references - policy.reserve_per_keyword
    for keyword in keywords:
        requirement_id = keyword.requirement_id
        candidates = sorted(
            scored.get(requirement_id, ()),
            key=lambda item: picture_order_key(
                item.choice(keyword),
                wanted,
                settings.order_policy,
                prefer_item_alone=prefer_item_alone,
            ),
        )[: policy.candidate_window]
        evaluated[requirement_id] = len(candidates)
        for rank, item in enumerate(candidates, start=1):
            candidate = _gate_candidate(
                keyword,
                item.scored,
                rank,
                evidence=evidence,
                policy=policy,
                stated=dict(keyword.facets),
                evaluated_at=evaluated_at,
                horizon=horizon,
                drops=drops[requirement_id],
            )
            if candidate is None:
                continue
            if (
                item.match.matched.concept_id != keyword.concept_id
                or candidate.candidate.source_assertion_id != item.match.assertion_id
            ):
                raise AutoBundleError(
                    409, "concept_binding_stale", "The selected assertion is for another concept."
                )
            accepted[item.choice(keyword)] = (
                replace(candidate, identity_key=(item.match.matched.concept_id,)),
                item.match,
            )

    blobs: dict[tuple[str, bool], BlobVerdict] = {}

    def admit(rows: tuple[PictureChoice, ...]) -> bool:
        primary = any(len(entries[row.requirement_id]) < primary_limit for row in rows)
        asset_id = rows[0].asset_id
        key = (asset_id, primary or (asset_id, True) in blobs)
        if key not in blobs:
            candidate, _ = accepted[rows[0]]
            reader = verifier if primary else reserve_verifier
            blobs[key] = reader(candidate.record, candidate.asset)
        verdict = blobs[key]
        for row in rows:
            candidate, match = accepted[row]
            blob = _fetch_blob(
                candidate, lambda _record, _asset: verdict, drops[row.requirement_id]
            )
            if blob is not None:
                bundle_entries = entries[row.requirement_id]
                reserve = (
                    len(bundle_entries) >= primary_limit if policy.reserve_per_keyword else None
                )
                bundle_entries.append(
                    _entry(candidate, blob, len(bundle_entries) + 1, reserve=reserve, match=match)
                )
        return isinstance(verdict, AutoBundleBlob)

    selection = choose_request_pictures(
        tuple(accepted),
        wanted=wanted,
        settings=settings,
        per_keyword_limit=policy.per_keyword_max_references,
        total_limit=total_limit,
        admit=admit,
        prefer_item_alone=prefer_item_alone,
    )
    resolutions = []
    for keyword in keywords:
        requirement_id = keyword.requirement_id
        kept = entries[requirement_id]
        reported = list(drops[requirement_id])
        accounted = {item.record_id for item in kept} | {item.record_id for _, item in reported}
        for choice, (candidate, _) in accepted.items():
            if choice.requirement_id == requirement_id and choice.record_id not in accounted:
                reported.append(
                    (
                        candidate.pool_rank,
                        _drop(
                            candidate.scored,
                            "dropped_picture_unselected",
                            ("picture_not_selected",),
                        ),
                    )
                )
        reason: ConceptPictureDrop = (
            "concept_not_selected"
            if keyword.concept_id is None
            else "picture_limit"
            if requirement_id in selection.capped_requirements
            else "no_eligible_picture"
        )
        resolutions.append(
            AutoKeywordResolution(
                requirement_id=requirement_id,
                query_text=keyword.query_text,
                stated_facets=keyword.facets,
                concept_id=keyword.concept_id,
                concept_pool_sha256=keyword.pool_sha256,
                concept_name=concept_names[keyword.concept_id] if keyword.concept_id else None,
                concept_drop_reason=None if kept else reason,
                status="matched" if kept else "no_match_above_threshold",
                entries=tuple(kept),
                drops=tuple(drop for _, drop in sorted(reported, key=lambda item: item[0])),
                multiplicity_clamped=False,
                clamped_record_ids=(),
                above_threshold_count=len(scored.get(requirement_id, ())),
                evaluated_count=evaluated[requirement_id],
            )
        )
    return resolutions, FrozenPictureSelection(
        settings=settings,
        total_reference_limit=total_limit,
        picture_order=selection.pictures,
    )


def _gate_candidate(
    keyword: NormalizedKeyword,
    item: ScoredRetrievalRecord,
    pool_rank: int,
    *,
    evidence: Mapping[str, KnowledgeCandidateEvidence],
    policy: AutoSelectionPolicy,
    stated: Mapping[str, str],
    evaluated_at: datetime,
    horizon: datetime,
    drops: list[tuple[int, AutoBundleDrop]],
) -> _Accepted | None:
    """Apply every gate that needs no blob; record a drop and return None on failure."""

    record = item.record
    record_evidence = evidence.get(record.record_id)
    if record_evidence is None:
        raise AutoBundleError(
            500, "auto_bundle_snapshot_invalid", "A snapshot record has no frozen evidence."
        )
    asset = snapshot_asset(record)
    if asset.content_type not in policy.allowed_media_types:
        drops.append((pool_rank, _drop(item, "dropped_media_type", ("media_type_not_allowed",))))
        return None
    if not rights_valid_after(record.rights_policy, horizon):
        drops.append(
            (pool_rank, _drop(item, "dropped_rights_expiring", ("rights_validity_horizon",)))
        )
        return None
    if policy.destination == "cloud" and not may_send_to_cloud(
        record.rights_policy, require_retention=policy.require_cloud_retention
    ):
        drops.append(
            (pool_rank, _drop(item, "dropped_cloud_rights", ("cloud_rights_not_granted",)))
        )
        return None
    # Every kept entry reaches the destination's verifier, so its rights class must permit
    # that VLM use; a class absent from the profile map permits nothing.
    vlm_use = destination_vlm_use(policy.destination)
    if not license_class_permits(
        record.rights_policy.license_id, vlm_use, policy.rights_class_uses
    ):
        drops.append(
            (
                pool_rank,
                _drop(item, "dropped_rights_class", (f"rights_class_use_not_granted:{vlm_use}",)),
            )
        )
        return None
    accepted = _evaluate_candidate(
        keyword,
        item,
        asset,
        record_evidence,
        stated,
        evaluated_at,
        pool_rank,
        editor_class_permitted=editor_class_permits(
            record.rights_policy.license_id, policy.destination, policy.rights_class_uses
        ),
    )
    if accepted.binding.decision is BindingDecision.REJECTED:
        drops.append((pool_rank, _drop(item, "dropped_gate_failed", accepted.binding.reason_codes)))
        return None
    if accepted.binding.decision is not BindingDecision.ACCEPTED:
        drops.append(
            (pool_rank, _drop(item, "dropped_gate_unknown", accepted.binding.reason_codes))
        )
        return None
    return accepted


def _fetch_blob(
    accepted: _Accepted,
    blob_verdict: BlobVerifier,
    drops: list[tuple[int, AutoBundleDrop]],
) -> AutoBundleBlob | None:
    """Fetch one kept candidate's blob: a size-bound verdict drops only this candidate."""

    record, asset = accepted.record, accepted.asset
    verdict = blob_verdict(record, asset)
    if not isinstance(verdict, AutoBundleBlob):
        if verdict == "blob_metadata_unavailable":
            drops.append(
                (
                    accepted.pool_rank,
                    _drop(accepted.scored, "dropped_blob_metadata_unavailable", (verdict,)),
                )
            )
            return None
        if verdict not in _BLOB_SIZE_VERDICTS:
            raise AutoBundleError(
                500, "auto_bundle_blob_verdict_invalid", "A blob verdict is not recognized."
            )
        drops.append(
            (accepted.pool_rank, _drop(accepted.scored, "dropped_blob_too_large", (verdict,)))
        )
        return None
    if verdict.blob_id != record.candidate.reference_sha256 or (
        verdict.media_type != asset.content_type
    ):
        raise AutoBundleError(
            409, "blob_integrity_failed", "A reference blob does not match its record."
        )
    return verdict


def snapshot_asset(record: RetrievalRecord) -> ReferenceAsset:
    """Read the asset the immutable snapshot document joined for this record."""

    try:
        document = loads_bounded(record.evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        asset = ReferenceAsset.model_validate(document["asset"])
    except (KeyError, ValueError, TypeError):
        raise AutoBundleError(
            409, "evidence_not_current", "Selected evidence is not current."
        ) from None
    if (
        asset.asset_id != record.candidate.reference_asset_id
        or asset.version_id != record.candidate.reference_version_id
        or asset.sha256 != record.candidate.reference_sha256
    ):
        raise AutoBundleError(409, "evidence_not_current", "Selected evidence is not current.")
    return asset


def snapshot_authorization(record: RetrievalRecord) -> SnapshotAuthorization:
    """Return the rights and transfer-policy payload digests the snapshot joined.

    The immutable snapshot document carries the joined rights and transfer payloads.
    They must agree with the typed rights policy and transfer policy of the record and
    with the asset's rights link; any disagreement or missing part fails closed.
    """

    failure = AutoBundleError(409, "evidence_not_current", "Selected evidence is not current.")
    asset = snapshot_asset(record)
    try:
        document = loads_bounded(record.evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        rights_document = document["rights"]
        transfer_document = document["transfer"]
        typed_rights = RightsPolicyPayload(rights_policy=record.rights_policy)
        typed_transfer = TransferPolicyPayload(
            transfer_policy_id=transfer_document["transfer_policy_id"],
            subject_id=transfer_document["subject_id"],
            transfer_policy=record.candidate.transfer_policy,
        )
        # The document holds the canonical JSON form of each payload, and the canonical
        # encoder is idempotent on JSON values, so these are the store payload digests.
        rights_sha256 = hashlib.sha256(canonical_json_bytes(rights_document)).hexdigest()
        transfer_sha256 = hashlib.sha256(canonical_json_bytes(transfer_document)).hexdigest()
    except (KeyError, ValueError, TypeError):
        raise failure from None
    if (
        rights_sha256 != knowledge_payload_sha256(typed_rights)
        or transfer_sha256 != knowledge_payload_sha256(typed_transfer)
        or asset.rights_policy_id != record.rights_policy.policy_id
    ):
        raise failure
    return SnapshotAuthorization(
        rights_policy_id=record.rights_policy.policy_id,
        rights_payload_sha256=rights_sha256,
        transfer_policy_id=typed_transfer.transfer_policy_id,
        transfer_payload_sha256=transfer_sha256,
    )


def rights_valid_after(policy: RightsPolicy, instant: datetime) -> bool:
    """Whether ``policy`` is still unexpired at ``instant`` (expiry is exclusive).

    Matches the binding gate, which treats ``evaluated_at >= expires_at`` as expired; a
    naive expiry fails closed.
    """

    expires_at = policy.expires_at
    if expires_at is None:
        return True
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        return False
    return expires_at > instant


def destination_vlm_use(destination: AutoDestination) -> RightsClassUse:
    """The rights-class use of the verifier a bundle of ``destination`` is sent to."""

    return RightsClassUse.CLOUD_VLM if destination == "cloud" else RightsClassUse.LOCAL_VLM


def editor_class_permits(
    license_id: str | None, destination: AutoDestination, uses: RightsClassUses
) -> bool:
    """Whether the rights class lets an entry reach the editor of ``destination``.

    A cloud editor (for example Gemini) needs ``cloud_editor_reference`` besides
    ``editor_reference``, so permitting the cloud verifier never grants the cloud editor.
    """

    needed = [RightsClassUse.EDITOR_REFERENCE]
    if destination == "cloud":
        needed.append(RightsClassUse.CLOUD_EDITOR_REFERENCE)
    return all(license_class_permits(license_id, use, uses) for use in needed)


def may_send_to_cloud(policy: RightsPolicy, *, require_retention: bool) -> bool:
    """Whether ``policy`` grants cloud transfer, with retention when the profile needs it."""

    if policy.decision_for(RightsAction.SEND_TO_CLOUD) is not RightsDecision.GRANTED:
        return False
    return not require_retention or policy.cloud_retention_allowed is True


def cloud_rights_withhold_reason(
    rights: AutoBundleRights, *, require_retention: bool, horizon: datetime
) -> str | None:
    """Why a knowledge asset with these frozen rights may not leave for a cloud destination, or
    ``None``. The one decision for every cloud use of an asset's bytes: a retrieved reference
    and a ``reference_as_canvas`` source (decision 352) alike. It lives here, not in the Gemini
    transport module, so provider-neutral callers never import the Gemini SDK."""

    # Rebuild the frozen policy from the bundle's grants so the one shared decision
    # function (``may_send_to_cloud``) judges it; an omitted grant stays denied.
    policy = RightsPolicy(
        policy_id=rights.policy_id,
        version_id=rights.version_id,
        permissions=dict.fromkeys(rights.granted_actions, RightsDecision.GRANTED),
        expires_at=rights.expires_at,
        cloud_retention_allowed=rights.cloud_retention_allowed,
    )
    if RightsAction.SEND_TO_CLOUD not in rights.granted_actions:
        return "cloud_rights_not_granted"
    # Transfer alone is not model-input use: the same right local generation requires.
    # ``CREATE_DERIVATIVE`` is not part of the approved set (decision 240a).
    if RightsAction.USE_AS_EDITOR_INPUT not in rights.granted_actions:
        return "model_input_rights_not_granted"
    if not may_send_to_cloud(policy, require_retention=require_retention):
        return "cloud_retention_not_granted"
    # ``AutoBundleRights`` only holds timezone-aware expiries (it refuses a naive one).
    if rights.expires_at is not None and rights.expires_at <= horizon:
        return "rights_expiring"
    return None


def derive_auto_projections(
    keywords: Sequence[AutoKeywordResolution],
) -> tuple[tuple[AutoProjectionEntry, ...], tuple[AutoProjectionEntry, ...]]:
    """Editor: editor-input roles with editor rights, one per blob per keyword.

    An entry reaches the editor only if its candidate requested the editor right, which
    selection does only when the entry's rights class permits the destination's editor.
    Verifier: every kept entry, including negative and verification-only roles.
    """

    editor: list[AutoProjectionEntry] = []
    verifier: list[AutoProjectionEntry] = []
    for keyword in keywords:
        editor_blobs: set[str] = set()
        for entry in keyword.entries:
            projected = AutoProjectionEntry(
                requirement_id=keyword.requirement_id,
                record_id=entry.record_id,
                reference_asset_id=entry.binding.reference_asset_id,
                reference_version_id=entry.binding.reference_version_id,
                reference_role=entry.binding.reference_role,
                binding_strength=entry.binding.binding_strength,
                allowed_transfers=entry.binding.allowed_transfers,
                blob_id=entry.blob.blob_id,
                media_type=entry.blob.media_type,
            )
            verifier.append(projected)
            if (
                entry.binding.reference_role in EDITOR_INPUT_ROLES
                and RightsAction.USE_AS_EDITOR_INPUT in entry.rights.granted_actions
                and RightsAction.USE_AS_EDITOR_INPUT in entry.candidate.required_rights_actions
                and entry.blob.blob_id not in editor_blobs
            ):
                editor_blobs.add(entry.blob.blob_id)
                editor.append(projected)
    return tuple(editor), tuple(verifier)


def build_auto_reference_bundle(
    *,
    owner_principal: str,
    job_id: str,
    ledger_sha256: str,
    request_sha256: str,
    destination: AutoDestination,
    snapshot_id: str,
    threshold_set: AutoThresholdSet,
    frozen_at: datetime,
    max_age_seconds: int,
    keywords: Sequence[AutoKeywordResolution],
    transfer_reader_policy: StoreReaderPolicy | None = None,
    picture_selection: FrozenPictureSelection | None = None,
) -> AutoReferenceBundle:
    """Freeze one READY bundle; it expires at the earliest rights expiry or max age."""

    frozen_at = _utc(frozen_at, "bundle time")
    expiries = [
        entry.rights.expires_at
        for keyword in keywords
        for entry in keyword.entries
        if entry.rights.expires_at is not None
    ]
    editor, verifier = derive_auto_projections(keywords)
    body = AutoReferenceBundleBody(
        contract_version=(
            AUTO_BUNDLE_CONTRACT_VERSION
            if picture_selection is None
            else AUTO_BUNDLE_REPRESENTATIVE_VERSION
        ),
        owner_principal=owner_principal,
        job_id=job_id,
        ledger_sha256=ledger_sha256,
        request_sha256=request_sha256,
        destination=destination,
        snapshot_id=snapshot_id,
        threshold_set=threshold_set,
        threshold_set_digest=threshold_set_digest(threshold_set),
        status="ready",
        frozen_at=frozen_at,
        expires_at=min([frozen_at + timedelta(seconds=bounded_offset(max_age_seconds)), *expiries]),
        keywords=tuple(keywords),
        editor_projection=editor,
        verifier_projection=verifier,
        transfer_reader_policy=transfer_reader_policy,
        picture_selection=picture_selection,
    )
    digest = _bundle_body_sha256(body.model_dump(mode="python"))
    payload = {**dict(body), "bundle_id": _bundle_id(digest), "bundle_sha256": digest}
    if picture_selection is None:
        return AutoReferenceBundle.model_validate(payload)
    return AutoReferenceBundleV5.model_validate(payload)


def blob_ids_of(bundle: AutoReferenceBundle) -> frozenset[str]:
    """Every blob a bundle owner may read: all kept entries of every keyword."""

    return frozenset(entry.blob.blob_id for keyword in bundle.keywords for entry in keyword.entries)


def certified_transfer_entry(
    entry: AutoBundleEntry,
    actual_policy: StoreReaderPolicy | None,
    expected_policy: StoreReaderPolicy | None,
) -> AutoBundleEntry | None:
    """Offline prompt projection; callers apply rights, TTL and binding structure first."""
    from image_correction.auto_reference_safety import transfer_text_is_safe
    from image_correction.model_text_contract import (
        certified_store_binding,
        require_store_reader_policy,
    )

    if any(not transfer_text_is_safe(text) for text in entry.binding.prohibited_transfers):
        return None
    if expected_policy is None:
        # No reader is configured (mode off), so no receipt can be current: the entry is a
        # named drop, never an error. Every validated entry carries the standard prohibited
        # phrases, so there is no phrase-free entry that could pass without a reader.
        return None
    require_store_reader_policy(
        actual_policy,
        expected_policy,
        has_phrases=bool(entry.binding.allowed_transfers or entry.binding.prohibited_transfers),
    )
    proof = entry.transfer.proof
    if (
        proof is None
        or proof.record_id != entry.transfer.policy_id
        or proof.payload_sha256 != entry.transfer.payload_sha256
        or proof != entry.binding.store_transfer_proof
    ):
        return None
    binding = certified_store_binding(entry.binding, expected_policy)
    if binding is None:
        return None
    return AutoBundleEntry.model_validate({**entry.model_dump(mode="python"), "binding": binding})


def bundle_lapse(bundle: AutoReferenceBundle, horizon: datetime) -> Literal["rights", "ttl"] | None:
    """Why ``bundle`` does not outlive ``horizon``, or ``None`` when it does.

    ``expires_at`` is the earlier of the age limit and the entries' rights expiry, so a lapse
    is ``rights`` when some entry's own rights end at or before the horizon and ``ttl`` when
    every entry outlives it and only the age limit (``max_age_seconds``) ends the bundle.
    """

    if bundle.expires_at > horizon:
        return None
    for keyword in bundle.keywords:
        for entry in keyword.entries:
            expiry = entry.rights.expires_at
            if expiry is not None and expiry <= horizon:
                return "rights"
    return "ttl"


def _evaluate_candidate(
    keyword: NormalizedKeyword,
    item: ScoredRetrievalRecord,
    asset: ReferenceAsset,
    evidence: KnowledgeCandidateEvidence,
    stated: Mapping[str, str],
    evaluated_at: datetime,
    pool_rank: int,
    *,
    editor_class_permitted: bool,
) -> _Accepted:
    record = item.record
    matched: list[str] = []
    conflicting: list[str] = []
    unknown: list[str] = []
    annotations: list[str] = []
    states: dict[GateName, GateState] = {GateName.APPROVED_SOURCE: GateState.PASS}

    policy = record.rights_policy
    index_decision = policy.decision_for(RightsAction.INDEX_TEXT)
    if policy.expires_at is not None and evaluated_at >= policy.expires_at:
        states[GateName.RIGHTS_OK] = GateState.FAIL
        conflicting.append("rights:expired")
    elif index_decision is RightsDecision.DENIED:
        states[GateName.RIGHTS_OK] = GateState.FAIL
        conflicting.append("rights:denied")
    elif index_decision is RightsDecision.UNKNOWN:
        states[GateName.RIGHTS_OK] = GateState.UNKNOWN
        unknown.append("rights:unknown")
    else:
        states[GateName.RIGHTS_OK] = GateState.PASS
        matched.append("rights:granted")

    # The request names no target entity or domain (decision 157 Q1, extended): the
    # automatic route records them as unconstrained, and the VLM identity judgement on
    # the correction side remains the identity gate.
    states[GateName.TARGET_IDENTITY_MATCH] = GateState.PASS
    annotations.extend(("target_identity_unconstrained", "domain_unconstrained"))

    evidence_facets = dict(evidence.facets)
    for gate_name, names in _FACETS_BY_GATE.items():
        state = _auto_facet_gate(
            names, evidence_facets, stated, matched, conflicting, unknown, annotations
        )
        states[gate_name] = state

    # Only positive ENTITY keywords reach this route, so no negated fact is stated.
    states[GateName.NO_NEGATED_CONSTRAINT_CONFLICT] = GateState.PASS

    gates = tuple(
        ApplicabilityGate(name=name, state=states[name], reason_code=f"auto_{states[name].value}")
        for name in GateName
    )
    # An entry that can reach the editor requests exactly the transfers its own policy
    # allows (never more), plus the editor right it already holds; any other entry
    # requests no transfer and needs only the index right (decision D9). A rights class that
    # does not permit the destination's editor keeps the entry verifier-only.
    transfer_policy = record.candidate.transfer_policy
    editor_capable = (
        editor_class_permitted
        and record.candidate.reference_role in EDITOR_INPUT_ROLES
        and policy.decision_for(RightsAction.USE_AS_EDITOR_INPUT) is RightsDecision.GRANTED
    )
    requested_transfers = (
        frozenset(
            name for name in transfer_policy.allowed_properties if transfer_policy.allows(name)
        )
        if editor_capable
        else frozenset()
    )
    required_rights = (
        frozenset({RightsAction.INDEX_TEXT, RightsAction.USE_AS_EDITOR_INPUT})
        if editor_capable
        else frozenset({RightsAction.INDEX_TEXT})
    )
    payload = record.candidate.model_dump(mode="python")
    if keyword.concept_id is not None:
        try:
            payload.update(concept_assertion_fields(record, keyword.concept_id))
        except KnowledgeIndexError as error:
            raise AutoBundleError(
                409,
                "concept_binding_stale",
                "The picture has no trusted assertion for the concept.",
            ) from error
    payload.update(
        requirement_id=keyword.requirement_id,
        applicability_gates=gates,
        required_rights_actions=required_rights,
        requested_transfers=requested_transfers,
        matched_facts=tuple(dict.fromkeys(matched)),
        conflicting_facts=tuple(dict.fromkeys(conflicting)),
        unknown_facts=tuple(dict.fromkeys(unknown)),
        retrieval_scores={
            "lexical": item.lexical_score,
            "dense": item.dense_score,
            "fusion": item.fusion_score,
        },
    )
    candidate = ReferenceBindingCandidate.model_validate(payload)
    binding = evaluate_reference_binding(candidate, policy, evaluated_at=evaluated_at)
    return _Accepted(
        record=record,
        asset=asset,
        scored=item,
        pool_rank=pool_rank,
        identity_key=_identity_key(evidence),
        annotations=tuple(dict.fromkeys(annotations)),
        candidate=candidate,
        binding=binding,
    )


def _auto_facet_gate(
    names: tuple[str, ...],
    evidence: Mapping[str, FacetValue],
    stated: Mapping[str, str],
    matched: list[str],
    conflicting: list[str],
    unknown: list[str],
    annotations: list[str],
) -> GateState:
    gate_conflicting = False
    gate_unknown = False
    for name in names:
        facet = evidence.get(name)
        if name not in stated:
            if facet is not None:
                annotations.append(f"facet_unconstrained:{name}")
            continue
        if facet is None or facet.state is not FacetState.KNOWN or facet.value is None:
            unknown.append(f"facet:{name}")
            gate_unknown = True
            continue
        record_value = _comparable_value(facet.value)
        if record_value is None:
            unknown.append(f"facet:{name}")
            gate_unknown = True
        elif record_value != stated[name]:
            conflicting.append(f"facet:{name}")
            gate_conflicting = True
        else:
            matched.append(f"facet:{name}={facet.value}")
    if gate_conflicting:
        return GateState.FAIL
    if gate_unknown:
        return GateState.UNKNOWN
    return GateState.PASS


def _comparable_value(value: str) -> str | None:
    try:
        return normalize_ingress_text(value, field="facet")
    except AutoBundleError:
        return None


def _identity_key(evidence: KnowledgeCandidateEvidence) -> tuple[str, ...]:
    subjects = sorted(evidence.subject_ids - {evidence.asset_id})
    return tuple(subjects) if subjects else (evidence.asset_id,)


def _drop(
    item: ScoredRetrievalRecord,
    reason: DropReason,
    reason_codes: Sequence[str],
) -> AutoBundleDrop:
    return AutoBundleDrop(
        record_id=item.record.record_id,
        reason=reason,
        raw_cosine=item.raw_cosine,
        fusion_score=item.fusion_score,
        reason_codes=tuple(reason_codes),
    )


def _entry(
    accepted: _Accepted,
    blob: AutoBundleBlob,
    rank: int,
    *,
    reserve: bool | None,
    match: PictureConceptMatch | None = None,
) -> AutoBundleEntry:
    policy = accepted.record.rights_policy
    authorization = snapshot_authorization(accepted.record)
    return AutoBundleEntry(
        record_id=accepted.record.record_id,
        rank=rank,
        scores=AutoCandidateScores(
            raw_cosine=accepted.scored.raw_cosine,
            dense=accepted.scored.dense_score,
            lexical=accepted.scored.lexical_score,
            fusion=accepted.scored.fusion_score,
            pool_rank=accepted.pool_rank,
            image_cosine=accepted.scored.image_cosine,
            image_rank=accepted.scored.image_rank,
            # Recorded only for a record the channel scored, so a channel-off bundle is unchanged.
            image_eligible=(
                accepted.scored.image_eligible if accepted.scored.image_cosine is not None else None
            ),
        ),
        identity_key=accepted.identity_key,
        annotations=accepted.annotations,
        candidate=accepted.candidate,
        binding=accepted.binding,
        rights=AutoBundleRights(
            policy_id=policy.policy_id,
            version_id=policy.version_id,
            payload_sha256=authorization.rights_payload_sha256,
            expires_at=policy.expires_at,
            granted_actions=frozenset(
                action
                for action in RightsAction
                if policy.decision_for(action) is RightsDecision.GRANTED
            ),
            cloud_retention_allowed=policy.cloud_retention_allowed,
            license_id=policy.license_id,
            rights_holder=policy.rights_holder,
            attribution_duties=policy.attribution_duties,
        ),
        transfer=AutoBundleTransfer(
            policy_id=authorization.transfer_policy_id,
            payload_sha256=authorization.transfer_payload_sha256,
            proof=accepted.record.candidate.store_transfer_proof,
        ),
        blob=blob,
        reserve=reserve,
        variant_tag=accepted.asset.variant_tag,
        concept_kind=accepted.asset.concept_kind,
        concept_match=match,
    )


def _validate_picture_selection(bundle: AutoReferenceBundle) -> None:
    selection = bundle.picture_selection
    if bundle.contract_version == AUTO_BUNDLE_CONTRACT_VERSION:
        if selection is not None or any(
            keyword.concept_name is not None
            or keyword.concept_drop_reason is not None
            or any(entry.concept_match is not None for entry in keyword.entries)
            or any(drop.reason == "dropped_picture_unselected" for drop in keyword.drops)
            for keyword in bundle.keywords
        ):
            raise ValueError("representative evidence needs an automatic bundle v5")
        return
    if selection is None:
        raise ValueError("an automatic bundle v5 needs its picture selection")
    names: dict[str, str] = {}
    assertions: dict[str, str] = {}
    depicted: dict[str, frozenset[str]] = {}
    per_concept: dict[str, set[str]] = defaultdict(set)
    order = {asset: position for position, asset in enumerate(selection.picture_order)}
    if len(order) != len(selection.picture_order) or len(order) > selection.total_reference_limit:
        raise ValueError("picture selection exceeds its slots or contains a duplicate")
    for keyword in bundle.keywords:
        if keyword.concept_id is None:
            if (
                keyword.entries
                or keyword.concept_name is not None
                or keyword.concept_drop_reason != "concept_not_selected"
            ):
                raise ValueError("an unbound requirement cannot keep representative evidence")
            continue
        concept_id = keyword.concept_id
        if (
            keyword.concept_name is None
            or names.setdefault(concept_id, keyword.concept_name) != keyword.concept_name
        ):
            raise ValueError("representative evidence needs a consistent concept name")
        if keyword.entries:
            if keyword.concept_drop_reason is not None:
                raise ValueError("a selected concept cannot have a picture drop reason")
        elif keyword.concept_drop_reason not in {"picture_limit", "no_eligible_picture"}:
            raise ValueError("an uncovered concept needs a picture drop reason")
        keyword_assets: set[str] = set()
        for entry in keyword.entries:
            asset_id = entry.candidate.reference_asset_id
            match = entry.concept_match
            if (
                match is None
                or match.matched.concept_id != concept_id
                or match.matched.name != keyword.concept_name
                or match.assertion_id != entry.candidate.source_assertion_id
                or (match.item_alone and match.other_shown)
                or entry.identity_key != (concept_id,)
                or assertions.setdefault(match.assertion_id, concept_id) != concept_id
            ):
                raise ValueError("representative entry assertion is not bound to its concept")
            others = tuple(item.concept_id for item in match.other_shown)
            if others != tuple(sorted(set(others))) or concept_id in others:
                raise ValueError("other depicted concepts must be distinct and sorted")
            shown = frozenset((concept_id, *others))
            if depicted.setdefault(asset_id, shown) != shown or any(
                names.setdefault(other.concept_id, other.name) != other.name
                for other in match.other_shown
            ):
                raise ValueError(
                    "representative entries disagree about a picture's depicted concepts"
                )
            if asset_id in keyword_assets or asset_id not in order:
                raise ValueError("representative entry is missing a unique picture slot")
            keyword_assets.add(asset_id)
            per_concept[concept_id].add(asset_id)
    if set(order) != set(depicted) or any(
        len(assets) > selection.settings.max_pictures_per_concept for assets in per_concept.values()
    ):
        raise ValueError("representative entries disagree with the frozen picture limits")


def _validate_resolution(bundle: AutoReferenceBundle, keyword: AutoKeywordResolution) -> None:
    threshold = bundle.threshold_set
    class_uses = threshold.class_uses()
    vlm_use = destination_vlm_use(bundle.destination)
    if (keyword.status == "matched") != bool(keyword.entries):
        raise ValueError("keyword status does not match its entries")
    if (keyword.concept_id is None) != (keyword.concept_pool_sha256 is None):
        raise ValueError("a concept keyword records its concept and its pool digest together")
    if len(keyword.entries) > threshold.per_keyword_max_references:
        raise ValueError("keyword keeps more references than its configured k")
    slots = tuple(entry.reserve for entry in keyword.entries)
    if any(slot is not None for slot in slots):
        primary = slots.count(False)
        reserve = slots.count(True)
        if (
            not threshold.reserve_per_keyword
            or not 1
            <= primary
            <= threshold.per_keyword_max_references - threshold.reserve_per_keyword
            or reserve > threshold.reserve_per_keyword
            or slots != (False,) * primary + (True,) * reserve
        ):
            raise ValueError("keyword entries disagree with the frozen primary and reserve bounds")
    if tuple(entry.rank for entry in keyword.entries) != tuple(range(1, len(keyword.entries) + 1)):
        raise ValueError("keyword entry ranks are not consecutive")
    if len(keyword.entries) > 1 and len({entry.identity_key for entry in keyword.entries}) != 1:
        raise ValueError("several references of one keyword must share one identity")
    # Completeness: every evaluated candidate is kept, dropped or clamped, exactly once.
    outcome_ids = [
        *(entry.record_id for entry in keyword.entries),
        *(drop.record_id for drop in keyword.drops),
        *keyword.clamped_record_ids,
    ]
    if len(outcome_ids) != keyword.evaluated_count or len(set(outcome_ids)) != len(outcome_ids):
        raise ValueError("keyword outcomes do not account for every evaluated candidate")
    if keyword.evaluated_count > min(keyword.above_threshold_count, threshold.candidate_window):
        raise ValueError("keyword evaluated more candidates than its window holds")
    if keyword.multiplicity_clamped != bool(keyword.clamped_record_ids) or (
        keyword.multiplicity_clamped and len(keyword.entries) != 1
    ):
        raise ValueError("keyword multiplicity clamp is inconsistent")
    for entry in keyword.entries:
        binding = entry.binding
        if binding.decision is not BindingDecision.ACCEPTED:
            raise ValueError("a bundle entry did not pass every gate")
        if (
            binding.requirement_id != keyword.requirement_id
            or entry.candidate.requirement_id != keyword.requirement_id
        ):
            raise ValueError("a bundle entry is bound to another requirement")
        # The cosine floor is the one rule a concept keyword skips (its candidates come from the
        # bound concept, not from the score); every other check below applies to it unchanged.
        if keyword.concept_id is None and entry.scores.raw_cosine < threshold.min_dense_cosine:
            # Only an image-channel hit that cleared the frozen channel floor may sit below it.
            channel = threshold.image_channel
            scores = entry.scores
            if not (
                channel is not None
                and scores.image_eligible is True
                and scores.image_cosine is not None
                and scores.image_cosine >= channel.min_cosine
            ):
                raise ValueError("a bundle entry is below the raw-cosine threshold")
        if entry.scores.image_cosine is not None and threshold.image_channel is None:
            raise ValueError(
                "a bundle entry has an image score but its threshold set has no channel"
            )
        if not (entry.blob.blob_id == binding.reference_sha256 == entry.candidate.reference_sha256):
            raise ValueError("a bundle entry blob is not its reference digest")
        if entry.rights.policy_id != entry.candidate.rights_policy_id:
            raise ValueError("a bundle entry rights record is not its candidate's policy")
        if entry.blob.media_type not in threshold.allowed_media_types:
            raise ValueError("a bundle entry has a media type outside the threshold set")
        if entry.blob.byte_size > threshold.max_blob_bytes:
            raise ValueError("a bundle entry exceeds the blob byte bound")
        if entry.rights.expires_at is not None and entry.rights.expires_at < bundle.expires_at:
            raise ValueError("a bundle outlives the rights of one of its entries")
        if bundle.destination == "cloud" and not (
            RightsAction.SEND_TO_CLOUD in entry.rights.granted_actions
            and (
                not threshold.cloud_retention_required
                or entry.rights.cloud_retention_allowed is True
            )
        ):
            raise ValueError("a cloud bundle entry lacks cloud transfer rights")
        if not license_class_permits(entry.rights.license_id, vlm_use, class_uses):
            raise ValueError("a bundle entry's rights class does not permit its verifier")
        if RightsAction.USE_AS_EDITOR_INPUT in entry.candidate.required_rights_actions and (
            not editor_class_permits(entry.rights.license_id, bundle.destination, class_uses)
        ):
            raise ValueError("a bundle entry's rights class does not permit its editor")


def _normalize_once(value: str, field: Literal["keyword", "facet"]) -> str:
    characters: list[str] = []
    for character in unicodedata.normalize("NFC", value):
        if character.isspace() or character in _BLANK_SYMBOLS:
            characters.append(" ")
            continue
        category = unicodedata.category(character)
        if category in _REFUSED_CATEGORIES:
            raise AutoBundleError(
                422,
                f"{field}_character_unsupported",
                f"The {field} contains an unassigned, private-use or surrogate character.",
            )
        if category in _REMOVED_CATEGORIES or is_default_ignorable(character):
            continue
        characters.append(character)
    folded = unicodedata.normalize("NFD", "".join(characters)).casefold()
    return _collapse_spaces(unicodedata.normalize("NFC", folded))


def _collapse_spaces(text: str) -> str:
    return " ".join(part for part in text.split(" ") if part)


def _utc(value: datetime, label: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone")
    return value.astimezone(UTC)


# Protocol-bound wire names of the v4 bundle (a change is a new contract version).
_WIRE_TABLE_KEY: Final = "store_transfer_batches"
_WIRE_ROW_KEYS: Final = frozenset({"batches_sha256", "batches"})
_WIRE_TRANSFER_KEYS: Final = frozenset({"policy_id", "payload_sha256", "batches_sha256"})
_INLINE_PROOF_KEY: Final = "store_transfer_proof"
_BATCHES_ADAPTER: Final = TypeAdapter(tuple[StoreTransferBatch, ...])


def _batches_digest(batches: object) -> str:
    return hashlib.sha256(canonical_json_bytes(batches)).hexdigest()


def store_batches_sha256(batches: Sequence[StoreTransferBatch]) -> str:
    """Identity of one deduplicated set: the canonical list of its batches, in order."""

    return _batches_digest([item.model_dump(mode="python") for item in batches])


def _without_proofs[B: AutoReferenceBundleBody](bundle: B) -> B:
    """A shallow copy whose entries carry no inline proof (no validation, no deep copy)."""

    keywords = tuple(
        keyword.model_copy(
            update={
                "entries": tuple(
                    entry.model_copy(
                        update={
                            "candidate": entry.candidate.model_copy(
                                update={_INLINE_PROOF_KEY: None}
                            ),
                            "binding": entry.binding.model_copy(update={_INLINE_PROOF_KEY: None}),
                            "transfer": entry.transfer.model_copy(update={"proof": None}),
                        }
                    )
                    for entry in keyword.entries
                )
            }
        )
        for keyword in bundle.keywords
    )
    return bundle.model_copy(update={"keywords": keywords})


def _dedupe_wire(
    data: dict[str, Any], source: AutoReferenceBundleBody, mode: str
) -> dict[str, Any]:
    """Name each entry's set by digest and add the table of distinct sets, each dumped once.

    ``data`` is the dump of the proof-free copy; ``source`` still holds the in-memory proofs.
    """

    rows: dict[str, Any] = {}
    seen: dict[tuple[int, ...], str] = {}
    for dumped, keyword in zip(data.get("keywords", ()), source.keywords, strict=True):
        for wire, entry in zip(dumped["entries"], keyword.entries, strict=True):
            proof = entry.transfer.proof
            if (
                entry.candidate.store_transfer_proof != proof
                or entry.binding.store_transfer_proof != proof
            ):
                raise ValueError("an entry carries different store transfer proofs")
            if proof is None:
                continue
            if (
                proof.record_id != entry.transfer.policy_id
                or proof.payload_sha256 != entry.transfer.payload_sha256
            ):
                raise ValueError("an entry proof belongs to another transfer policy")
            # Entries of one hydrated bundle share their batch instances: dump each set once.
            identity = tuple(id(batch) for batch in proof.batches)
            digest = seen.get(identity)
            if digest is None:
                batches = [batch.model_dump(mode=mode) for batch in proof.batches]
                digest = seen[identity] = _batches_digest(batches)
                rows.setdefault(digest, batches)
            wire["transfer"]["batches_sha256"] = digest
    data[_WIRE_TABLE_KEY] = [
        {"batches_sha256": digest, "batches": rows[digest]} for digest in sorted(rows)
    ]
    return data


def _hydrate_wire(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the table and give every entry back ITS proof around the shared batches."""

    table = value[_WIRE_TABLE_KEY]
    if not isinstance(table, (list, tuple)):
        raise ValueError("the store transfer batch table must be a list")
    rows: dict[str, Any] = {}
    previous = ""
    for row in table:
        if not isinstance(row, Mapping) or set(row) != _WIRE_ROW_KEYS:
            raise ValueError("a store transfer batch row has the wrong shape")
        digest = row["batches_sha256"]
        if not isinstance(digest, str) or digest <= previous:
            raise ValueError("store transfer batch rows must be sorted and unique")
        if _batches_digest(row["batches"]) != digest:
            raise ValueError("a store transfer batch row does not match its digest")
        # Validated exactly once: every entry (and each of its three proof consumers) wraps
        # this one immutable instance, so memory follows the table, not the entry count.
        try:
            rows[digest] = _BATCHES_ADAPTER.validate_python(row["batches"])
        except ValidationError:
            raise ValueError("a store transfer batch row is not a valid reading") from None
        previous = digest
    referenced: set[str] = set()
    keywords = []
    for keyword in value["keywords"]:
        entries = []
        for entry in keyword["entries"]:
            transfer = entry["transfer"]
            if not isinstance(transfer, Mapping) or not set(transfer) <= _WIRE_TRANSFER_KEYS:
                raise ValueError("a v4 entry transfer has the wrong shape")
            if _INLINE_PROOF_KEY in entry["candidate"] or _INLINE_PROOF_KEY in entry["binding"]:
                raise ValueError("a v4 entry must not carry an inline store transfer proof")
            if "batches_sha256" not in transfer:
                entries.append(entry)
                continue
            digest = transfer["batches_sha256"]
            if not isinstance(digest, str) or digest not in rows:
                raise ValueError("an entry names a store transfer set that is not in the table")
            referenced.add(digest)
            # One proof object per entry, shared by its candidate, binding and transfer.
            proof = StoreTransferProof(
                record_id=transfer["policy_id"],
                payload_sha256=transfer["payload_sha256"],
                batches=rows[digest],
            )
            entries.append(
                {
                    **entry,
                    "candidate": {**entry["candidate"], _INLINE_PROOF_KEY: proof},
                    "binding": {**entry["binding"], _INLINE_PROOF_KEY: proof},
                    "transfer": {
                        "policy_id": transfer["policy_id"],
                        "payload_sha256": transfer["payload_sha256"],
                        "proof": proof,
                    },
                }
            )
        keywords.append({**keyword, "entries": entries})
    if referenced != set(rows):
        raise ValueError("the store transfer table holds a set no entry names")
    rest = {key: item for key, item in value.items() if key != _WIRE_TABLE_KEY}
    return {**rest, "keywords": keywords}


def _bundle_body_sha256(payload: Mapping[str, object]) -> str:
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def _bundle_id(digest: str) -> str:
    return f"{AUTO_BUNDLE_ID_PREFIX}{digest[:24]}"


__all__ = [
    "AUTO_BUNDLE_CONTRACT_VERSION",
    "AUTO_BUNDLE_ID_PATTERN",
    "AUTO_BUNDLE_REQUEST_VERSION",
    "AUTO_BUNDLE_REQUEST_VERSION_CONCEPT",
    "AUTO_FACET_NAMES",
    "AUTO_THRESHOLD_SET_VERSION",
    "BLOB_ID_PATTERN",
    "BUNDLE_EXCEEDS_CLIENT_BOUND",
    "FACET_POLICY",
    "GENERATION_PRINCIPAL_ID",
    "MULTIPLICITY_POLICY",
    "PER_KEYWORD_LIMIT_EXCEEDED",
    "QUERY_NORMALIZATION",
    "QUERY_UNICODE_VERSION",
    "SERVICE_PRINCIPAL_ID",
    "AutoBundleBlob",
    "AutoBundleDrop",
    "AutoBundleEntry",
    "AutoBundleError",
    "AutoBundleFacet",
    "AutoBundleKeyword",
    "AutoBundleRequest",
    "AutoBundleRights",
    "AutoBundleTransfer",
    "AutoCandidateScores",
    "AutoKeywordResolution",
    "AutoProjectionEntry",
    "AutoReferenceBundle",
    "AutoReferenceBundleBody",
    "AutoSelectionPolicy",
    "AutoThresholdSet",
    "BlobSizeVerdict",
    "BlobVerdict",
    "BlobVerifier",
    "NormalizedKeyword",
    "SnapshotAuthorization",
    "blob_ids_of",
    "build_auto_reference_bundle",
    "bundle_lapse",
    "canonical_bundle_response_bytes",
    "concept_candidates",
    "derive_auto_projections",
    "destination_vlm_use",
    "editor_class_permits",
    "may_send_to_cloud",
    "normalize_auto_bundle_request",
    "normalize_ingress_text",
    "query_instruction_sha256",
    "rank_scored_records",
    "resolve_keyword",
    "rights_valid_after",
    "snapshot_asset",
    "snapshot_authorization",
    "store_batches_sha256",
    "threshold_set_digest",
]
