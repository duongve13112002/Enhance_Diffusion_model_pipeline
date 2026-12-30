"""Labelled test doubles for the R3-A3 automatic reference tests.

Bundles are built with the real R3-A2 selection and freezing code over in-memory
records, so every bundle here passes the same self-hash and invariant checks as a
served one. Images are tiny real PNG files. Plans and editor capabilities used by the
pure allocation functions are structural doubles holding only the fields those
functions read; synthesis tests use real ``AuditPlan`` payloads. The judge and the
placement transport are scripted doubles. Nothing here touches a network, a model, a
store or a credential.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, Literal, cast

from PIL import Image

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.editor_contracts import EditorCapabilities, ReferenceSupport
from image_correction.embedding_families import EmbeddingRunIdentity, qwen3_prompt_identity
from image_correction.knowledge_auto_bundles import (
    AUTO_THRESHOLD_SET_VERSION,
    FACET_POLICY,
    MULTIPLICITY_POLICY,
    QUERY_NORMALIZATION,
    QUERY_UNICODE_VERSION,
    SERVICE_PRINCIPAL_ID,
    AutoBundleBlob,
    AutoReferenceBundle,
    AutoSelectionPolicy,
    AutoThresholdSet,
    NormalizedKeyword,
    build_auto_reference_bundle,
    resolve_keyword,
)
from image_correction.knowledge_contracts import (
    KnowledgeDomain,
    RightsPolicyPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
)
from image_correction.knowledge_index import KnowledgeCandidateEvidence
from image_correction.qwen_client import (
    InlineImageAttachment,
    LocalImageAttachment,
    OwnedRawResponse,
    QwenClientError,
    QwenValidatedResult,
)
from image_correction.reference_retrieval import RetrievalRecord, ScoredRetrievalRecord
from image_correction.references import (
    ApplicabilityGate,
    AssertionStatus,
    BindingStrength,
    ConceptKind,
    EdgeType,
    GateName,
    GateState,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)
from image_correction.rights_classes import RightsClassUses, canonical_rights_class_uses
from image_correction.vlm_prompts import ImageManifestEntry

NOW = datetime(2026, 10, 7, 12, tzinfo=UTC)
JOB_ID = "auto-job"
LEDGER_SHA = "b" * 64
ALL_MEDIA = frozenset({"image/jpeg", "image/png", "image/webp"})
_LEXICAL_WEIGHT = 0.25
_DENSE_WEIGHT = 0.75


def png(seed: int, width: int = 4, height: int = 4) -> bytes:
    """A tiny real PNG whose bytes differ per seed."""

    color = (seed * 37 % 256, seed * 91 % 256, seed * 13 % 256)
    with io.BytesIO() as output:
        Image.new("RGB", (width, height), color).save(output, format="PNG")
        return output.getvalue()


def inline_png(label: str, image_id: str, seed: int) -> InlineImageAttachment:
    data = png(seed)
    return InlineImageAttachment(
        label=label,
        image_id=image_id,
        sha256=hashlib.sha256(data).hexdigest(),
        media_type="image/png",
        width=4,
        height=4,
        data=data,
    )


@dataclass(frozen=True)
class Ref:
    """One knowledge record a keyword may select (labelled double)."""

    record_id: str
    raw: float = 0.9
    lexical: float = 0.0
    seed: int | None = None
    role: ReferenceRole = ReferenceRole.COMPONENT_EVIDENCE
    strength: BindingStrength = BindingStrength.MUST_MATCH
    subjects: tuple[str, ...] = ("entity-a",)
    editor: RightsDecision = RightsDecision.GRANTED
    # R3 GEN-GEMINI wiring: the cloud-transfer grant and the retention grant of the policy.
    cloud: RightsDecision = RightsDecision.DENIED
    cloud_retention: bool | None = None
    expires_at: datetime | None = None
    transfers: frozenset[str] = frozenset({"geometry"})
    width: int = 4
    height: int = 4
    # Served bytes may deliberately differ from the declared geometry (integrity tests).
    data: bytes | None = None
    # GEN-PIPELINE: licence terms the frozen rights policy carries (PM-1).
    license_id: str | None = None
    attribution_duties: tuple[str, ...] = ()
    # P3: a concept the record's evidence joins (preferred label first, then aliases) and
    # its lifecycle state; empty means no concept, as before.
    concept_labels: tuple[str, ...] = ()
    concept_state: str = "active"
    # Decision 357: the asset's curator-confirmed variant tag (None: the asset has none).
    variant_tag: str | None = None
    # Batch E1b: the kind stamped on the asset (None: the asset has none).
    concept_kind: str | None = None


def _concept_evidence(ref: Ref) -> list[dict[str, object]]:
    if not ref.concept_labels:
        return []
    preferred, *aliases = ref.concept_labels
    concept = {
        "concept_id": f"concept-{ref.record_id}",
        "version_id": f"concept-{ref.record_id}-v1",
        "kind": "landmark",
        "preferred_label": preferred,
        "labels": {f"alias-{index}": alias for index, alias in enumerate(aliases)},
        "lifecycle_state": ref.concept_state,
    }
    return [{"subject": concept}]


def _record(
    ref: Ref, concept_id: str | None = None
) -> tuple[RetrievalRecord, bytes, KnowledgeCandidateEvidence]:
    seed = ref.seed
    if seed is None:
        seed = int(hashlib.sha256(ref.record_id.encode()).hexdigest()[:6], 16)
    data = png(seed, ref.width, ref.height) if ref.data is None else ref.data
    sha = hashlib.sha256(data).hexdigest()
    policy = RightsPolicy(
        policy_id=f"rights-{ref.record_id}",
        version_id=f"rights-{ref.record_id}-v1",
        permissions={
            RightsAction.INDEX_TEXT: RightsDecision.GRANTED,
            RightsAction.USE_AS_EDITOR_INPUT: ref.editor,
            RightsAction.SEND_TO_CLOUD: ref.cloud,
        },
        cloud_retention_allowed=ref.cloud_retention,
        expires_at=ref.expires_at,
        license_id=ref.license_id,
        attribution_duties=ref.attribution_duties,
    )
    asset = ReferenceAsset(
        asset_id=f"asset-{ref.record_id}",
        version_id=f"asset-{ref.record_id}-v1",
        sha256=sha,
        content_type="image/png",
        roles=(ref.role,),
        rights_policy_id=policy.policy_id,
        variant_tag=ref.variant_tag,
        concept_kind=None if ref.concept_kind is None else ConceptKind(ref.concept_kind),
    )
    candidate = ReferenceBindingCandidate(
        binding_id=f"binding-{ref.record_id}",
        requirement_id="placeholder",
        target_entity_id="target-1",
        reference_asset_id=asset.asset_id,
        reference_version_id=asset.version_id,
        reference_sha256=sha,
        rights_policy_id=policy.policy_id,
        reference_role=ref.role,
        binding_strength=ref.strength,
        source_assertion_id=f"assertion-{ref.record_id}",
        applicability_gates=tuple(
            ApplicabilityGate(name=name, state=GateState.PASS) for name in GateName
        ),
        required_rights_actions=frozenset({RightsAction.INDEX_TEXT}),
        transfer_policy=TransferPolicy(allowed_properties=ref.transfers),
    )
    transfer = TransferPolicyPayload(
        transfer_policy_id=f"transfer-{ref.record_id}",
        subject_id=asset.asset_id,
        transfer_policy=TransferPolicy(allowed_properties=ref.transfers),
    )
    evidence_rows = _concept_evidence(ref)
    if concept_id is not None:
        assertion = ReferenceAssertion(
            assertion_id=candidate.source_assertion_id,
            subject_id=concept_id,
            predicate=EdgeType.DEPICTS,
            object_or_value=asset.asset_id,
            source_document_id=f"document-{ref.record_id}",
            selector="whole image",
            publisher_id="fixture-publisher",
            authority_tier="test",
            extraction_activity_id="fixture-import",
            asserted_by="fixture-curator",
            status=AssertionStatus.EXPERT_CURATED,
            version_id=f"assertion-{ref.record_id}-v1",
            sha256=sha,
        )
        evidence_rows.append({"assertion": assertion.model_dump(mode="json")})
    document = {
        "asset": asset.model_dump(mode="json"),
        "rights": json.loads(
            canonical_json_bytes(
                RightsPolicyPayload(rights_policy=policy).model_dump(mode="python")
            )
        ),
        "transfer": json.loads(canonical_json_bytes(transfer.model_dump(mode="python"))),
        "evidence": evidence_rows,
    }
    record = RetrievalRecord(
        record_id=ref.record_id,
        searchable_text=json.dumps(document),
        evidence_document=json.dumps(document),
        vector=(1.0, 0.0, 0.0),
        candidate=candidate,
        rights_policy=policy,
    )
    evidence = KnowledgeCandidateEvidence(
        domain=KnowledgeDomain.OTHER,
        asset_id=asset.asset_id,
        subject_ids=frozenset({asset.asset_id, *ref.subjects}),
        facets=(),
        assertion_facts=frozenset(),
    )
    return record, data, evidence


def _scored(record: RetrievalRecord, ref: Ref) -> ScoredRetrievalRecord:
    dense = (ref.raw + 1.0) / 2.0
    fusion = (_LEXICAL_WEIGHT * ref.lexical + _DENSE_WEIGHT * dense) / (
        _LEXICAL_WEIGHT + _DENSE_WEIGHT
    )
    return ScoredRetrievalRecord(
        record=record,
        lexical_score=ref.lexical,
        raw_cosine=ref.raw,
        dense_score=dense,
        fusion_score=fusion,
    )


def threshold_set(per_keyword: int, min_cosine: float) -> AutoThresholdSet:
    identity = EmbeddingRunIdentity.model_validate(
        qwen3_prompt_identity(
            instruction="test-owned instruction",
            dtype="float32",
            allow_tf32=False,
            max_length_tokens=512,
            dimensions=3,
        ).as_dict()
    )
    return AutoThresholdSet(
        version=AUTO_THRESHOLD_SET_VERSION,
        min_dense_cosine=min_cosine,
        per_keyword_max_references=per_keyword,
        candidate_window=16,
        min_rights_validity_seconds=0,
        max_blob_bytes=1_000_000,
        allowed_media_types=tuple(sorted(ALL_MEDIA)),
        cloud_retention_required=False,
        fusion_algorithm="weighted_sum_v1",
        lexical_weight=_LEXICAL_WEIGHT,
        dense_weight=_DENSE_WEIGHT,
        embedding_model="Qwen/Qwen3-Embedding-0.6B",
        embedding_revision=identity.revision,
        dimensions=3,
        embedding_identity=identity,
        record_text_form="canonical_json_v1",
        lexical_form="unicode61_v1",
        lexical_column_weights={"exact": 1.0},
        rights_class_uses={},
        query_normalization=QUERY_NORMALIZATION,
        unicode_version=QUERY_UNICODE_VERSION,
        facet_policy=FACET_POLICY,
        multiplicity_policy=MULTIPLICITY_POLICY,
    )


def request_sha256(
    keywords: Sequence[tuple[str, str]],
    *,
    job_id: str = JOB_ID,
    ledger_sha256: str = LEDGER_SHA,
    facets: Mapping[str, Sequence[tuple[str, str]]] | None = None,
    principal_id: str = SERVICE_PRINCIPAL_ID,
    destination: str = "local",
    max_bundle_bytes: int = 1_048_576,
    per_keyword_max_references: int = 1,
) -> str:
    """The v4 request digest the knowledge service binds (R3-A2 contract, recomputed)."""

    stated = facets or {}
    items: list[dict[str, object]] = []
    for requirement_id, query in keywords:
        item: dict[str, object] = {
            "requirement_id": requirement_id,
            "query_text": query,
            "facets": [list(facet) for facet in sorted(stated.get(requirement_id, ()))],
        }
        items.append(item)
    return hashlib.sha256(
        canonical_json_bytes(
            {
                "principal_id": principal_id,
                "request_version": "auto-bundle-request-v4",
                "job_id": job_id,
                "ledger_sha256": ledger_sha256,
                "destination": destination,
                "max_bundle_bytes": max_bundle_bytes,
                "per_keyword_max_references": per_keyword_max_references,
                "keywords": items,
            }
        )
    ).hexdigest()


@dataclass(frozen=True)
class BuiltBundle:
    bundle: AutoReferenceBundle
    blobs: Mapping[str, bytes]

    @property
    def bundle_bytes(self) -> bytes:
        return self.bundle.model_dump_json().encode("utf-8")


def build_bundle(
    keywords: Sequence[tuple[str, str, Sequence[Ref]]],
    *,
    job_id: str = JOB_ID,
    ledger_sha256: str = LEDGER_SHA,
    per_keyword: int = 2,
    reserve_per_keyword: int = 0,
    request_k: int = 1,
    min_cosine: float = 0.5,
    frozen_at: datetime = NOW,
    max_age_seconds: int = 3600,
    request_digest: str | None = None,
    facets: Mapping[str, Sequence[tuple[str, str]]] | None = None,
    principal_id: str = SERVICE_PRINCIPAL_ID,
    destination: Literal["local", "cloud"] = "local",
    refused_transfers: Sequence[str] = (),
    concepts: Mapping[str, tuple[str, str]] | None = None,
    rights_class_uses: RightsClassUses | None = None,
) -> BuiltBundle:
    """Freeze a real bundle from ``(requirement_id, query, refs)`` keyword doubles.

    ``facets`` maps a requirement id to the facets its keyword states (T2); the bundle
    echoes them per keyword and the request digest binds them.
    """

    stated = facets or {}

    policy = AutoSelectionPolicy(
        min_dense_cosine=min_cosine,
        per_keyword_max_references=per_keyword,
        reserve_per_keyword=reserve_per_keyword,
        candidate_window=16,
        min_rights_validity_seconds=0,
        destination=destination,
        require_cloud_retention=False,
        allowed_media_types=ALL_MEDIA,
        rights_class_uses={} if rights_class_uses is None else rights_class_uses,
    )
    blobs: dict[str, bytes] = {}
    resolutions = []
    for requirement_id, query, refs in keywords:
        concept, pool = (concepts or {}).get(requirement_id, (None, None))
        built = [_record(ref, concept) for ref in refs]
        data_by_record = {record.record_id: data for record, data, _ in built}
        sizes_by_record = {ref.record_id: (ref.width, ref.height) for ref in refs}

        def verdict(
            record: RetrievalRecord,
            asset: ReferenceAsset,
            data_by_record: Mapping[str, bytes] = data_by_record,
            sizes_by_record: Mapping[str, tuple[int, int]] = sizes_by_record,
        ) -> AutoBundleBlob:
            data = data_by_record[record.record_id]
            return AutoBundleBlob(
                blob_id=record.candidate.reference_sha256,
                media_type="image/png",
                width=sizes_by_record[record.record_id][0],
                height=sizes_by_record[record.record_id][1],
                byte_size=len(data),
            )

        resolution = resolve_keyword(
            NormalizedKeyword(
                requirement_id=requirement_id,
                query_text=query,
                facets=tuple(sorted(stated.get(requirement_id, ()))),
                concept_id=concept,
                pool_sha256=pool,
            ),
            [_scored(record, ref) for (record, _, _), ref in zip(built, refs, strict=True)],
            evidence={record.record_id: evidence for record, _, evidence in built},
            policy=policy,
            evaluated_at=frozen_at,
            blob_verdict=verdict,
            reserve_verdict=verdict,
            allowed_assets=(
                frozenset(record.candidate.reference_asset_id for record, _, _ in built)
                if concept is not None
                else None
            ),
        )
        for entry in resolution.entries:
            blobs[entry.blob.blob_id] = data_by_record[entry.record_id]
        resolutions.append(resolution)
    bundle = build_auto_reference_bundle(
        owner_principal=principal_id,
        job_id=job_id,
        ledger_sha256=ledger_sha256,
        request_sha256=request_digest
        or request_sha256(
            [(item[0], item[1]) for item in keywords],
            job_id=job_id,
            ledger_sha256=ledger_sha256,
            facets=stated,
            principal_id=principal_id,
            destination=destination,
            per_keyword_max_references=request_k,
        ),
        destination=destination,
        snapshot_id="snapshot-test",
        threshold_set=threshold_set(per_keyword, min_cosine).model_copy(
            update={
                "reserve_per_keyword": reserve_per_keyword,
                "rights_class_uses": {
                    name: tuple(uses)
                    for name, uses in canonical_rights_class_uses(rights_class_uses or {}).items()
                },
            }
        ),
        frozen_at=frozen_at,
        max_age_seconds=max_age_seconds,
        keywords=resolutions,
    )
    from tests.support.store_transfer import stamp_fixture_bundle

    return BuiltBundle(bundle=stamp_fixture_bundle(bundle, refused=refused_transfers), blobs=blobs)


# Structural plan doubles: only the fields the pure R3-A3 functions read.


@dataclass(frozen=True)
class PlanRequirementDouble:
    id: str
    kind: RequirementKind
    text: str
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlanEditDouble:
    id: str
    operation: EditOperationKind
    requirement_ids: tuple[str, ...]
    change_instruction: str = "Correct the audited object."
    preserve_content: tuple[str, ...] = ("Everything outside the selected support.",)
    reference_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlanDouble:
    requirements: tuple[PlanRequirementDouble, ...]
    edits: tuple[PlanEditDouble, ...] = ()
    regions: tuple[Any, ...] = field(default_factory=tuple)


def plan_double(
    entities: Mapping[str, str],
    edits: Sequence[tuple[str, EditOperationKind, Sequence[str]]] = (),
    *,
    instruction: str = "Correct the audited object.",
    region_purpose: str | None = None,
) -> AuditPlan:
    """A structural plan: ENTITY requirements by id and edits naming them."""

    regions = () if region_purpose is None else (SimpleNamespace(purpose=region_purpose),)
    return cast(
        AuditPlan,
        PlanDouble(
            requirements=tuple(
                PlanRequirementDouble(id=key, kind=RequirementKind.ENTITY, text=text)
                for key, text in entities.items()
            ),
            edits=tuple(
                PlanEditDouble(
                    id=edit_id,
                    operation=operation,
                    requirement_ids=tuple(ids),
                    change_instruction=instruction,
                )
                for edit_id, operation, ids in edits
            ),
            regions=regions,
        ),
    )


def capabilities_double(
    max_references: int, capability_id: str = "cap-local"
) -> EditorCapabilities:
    support = (
        ReferenceSupport.NONE
        if max_references == 0
        else ReferenceSupport.SINGLE
        if max_references == 1
        else ReferenceSupport.MULTIPLE
    )
    return cast(
        EditorCapabilities,
        SimpleNamespace(
            capability_id=capability_id,
            reference_support=support,
            max_reference_images=max_references,
        ),
    )


def placement_source(width: int = 64, height: int = 64) -> LocalImageAttachment:
    """A source attachment for placement prompts; the placement double never reads it."""

    data = png(7, width, height)
    return LocalImageAttachment(
        manifest=ImageManifestEntry(
            label="SOURCE",
            image_id="source-1",
            sha256=hashlib.sha256(data).hexdigest(),
            width=width,
            height=height,
        ),
        path="runs/auto-reference-test/source.png",
    )


@dataclass
class ScriptedPlacement:
    """A labelled placement-transport double (no Qwen call).

    It validates the scripted reply with the real validator the synthesis passes, as
    ``QwenClient.request_validated`` does, and returns the reply as an owned raw response.
    A reply the validator refuses becomes the client's ``response_validation_failed``
    error carrying that raw response; ``error`` raises instead of answering.
    """

    reply: Mapping[str, Any] | None = None
    error: Exception | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)
    # The model a real client reports; the receipt records it as the planner identity.
    model: str = "test-placement-double"

    def __call__(
        self,
        *,
        prompt: Any,
        images: Sequence[LocalImageAttachment],
        owner_run_id: str,
        validator: Callable[[Mapping[str, Any]], Any],
        expected_schema: Mapping[str, Any],
        extra_call_budget: int,
        timeout_seconds: float,
    ) -> QwenValidatedResult[Any]:
        self.calls.append(
            {
                "prompt": prompt,
                "images": tuple(images),
                "owner_run_id": owner_run_id,
                "schema": expected_schema,
                "extra_call_budget": extra_call_budget,
                "timeout_seconds": timeout_seconds,
            }
        )
        if self.error is not None:
            raise self.error
        assert self.reply is not None
        content = json.dumps(self.reply, sort_keys=True)
        raw = OwnedRawResponse(
            owner_run_id=owner_run_id,
            stage="placement",
            content=content,
            sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
            utf8_bytes=len(content.encode("utf-8")),
            response_id=None,
            model=self.model,
            model_identity=self.model,
            finish_reason="stop",
        )
        try:
            value = validator(self.reply)
        except Exception as error:
            raise QwenClientError(
                "response_validation_failed",
                "Qwen response validation failed.",
                raw_responses=(raw,),
            ) from error
        return QwenValidatedResult(value=value, raw_responses=(raw,), repaired=False)


@dataclass
class ScriptedJudge:
    """A labelled judge double: answers every listed keyword with a scripted verdict.

    Each answer also carries the reference consistency (T2): ``consistency`` per keyword,
    else ``default_consistency``. ``reply_error`` makes the call fail after "receiving"
    its reply text, as a client schema failure does (T9).
    """

    verdicts: Mapping[str, str] = field(default_factory=dict)
    default: str | None = None
    fail: bool = False
    raw: str | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)
    hook: Callable[[], None] | None = None
    consistency: Mapping[str, str] = field(default_factory=dict)
    default_consistency: str = "consistent"
    reply_error: bool = False

    def __call__(
        self,
        *,
        system_text: str,
        user_text: str,
        images: Sequence[InlineImageAttachment],
        owner_run_id: str,
        response_schema: Mapping[str, Any],
    ) -> tuple[str, str]:
        self.calls.append(
            {
                "system_text": system_text,
                "payload": json.loads(user_text),
                "images": tuple(images),
                "owner_run_id": owner_run_id,
                "schema": response_schema,
            }
        )
        if self.hook is not None:
            self.hook()
        if self.fail:
            raise RuntimeError("test-owned judge failure")
        if self.raw is not None:
            content = self.raw
        else:
            listed = [item["keyword_id"] for item in json.loads(user_text)["keywords"]]
            content = json.dumps(
                {
                    "verdicts": [
                        {
                            "keyword_id": key,
                            "reference_consistency": self.consistency.get(
                                key, self.default_consistency
                            ),
                            "verdict": self.verdicts.get(key, self.default),
                        }
                        for key in listed
                        if self.verdicts.get(key, self.default) is not None
                    ]
                }
            )
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if self.reply_error:
            from image_correction.auto_reference_audit import JudgeReply, JudgeReplyError

            raise JudgeReplyError(
                "response_validation_failed", (JudgeReply(sha256=digest, content=content),)
            )
        return content, digest


def blob_references(built: BuiltBundle):
    """Test-only locators for pure allocation tests; these confer no store authority."""
    from image_correction.auto_reference_access import AutoReferenceBlob

    return {
        entry.blob.blob_id: AutoReferenceBlob(
            built.bundle.job_id,
            built.bundle.bundle_id,
            "test-artifact-" + entry.blob.blob_id,
            entry.blob.blob_id,
            entry.blob.media_type,
            entry.blob.width,
            entry.blob.height,
            len(built.blobs[entry.blob.blob_id]),
            "test-authorization",
            "route-local",
        )
        for keyword in built.bundle.keywords
        for entry in keyword.entries
    }
