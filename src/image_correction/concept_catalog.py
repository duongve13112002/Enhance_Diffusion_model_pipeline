"""The concept catalogue of the knowledge service (C2): one retrievable text per concept.

Concept retrieval ranks concepts, not assets. The catalogue is built from the active, approved
concept records of one knowledge-store snapshot: a concept is listed only when an active asset
points at it through an assertion (a concept with nothing to send is not retrievable), its text is
the production semantic projection of the concept's labels, description and assertion facts (the
text the fit-measured stack embeds and reranks), and its asset ids are the assets those assertions
tie to it (the generation binding reads them).

The catalogue applies the production text-indexing rights gate (``knowledge_index``) to every
asset and to the source evidence of every assertion: a missing, denied or expired policy, or a
rights class that does not permit ``text_index``, keeps the asset, its facts and its id out.

The catalogue never invents a rights record: its retrieval snapshot holds deny-all records, so the
production lexical SQL and window scorer run on it unchanged while no catalogue entry can
authorise any use of an asset. A concept the contracts refuse (an id or name a ``RetrievedConcept``
cannot hold, a text the projection rejects) is skipped and counted, never repaired.

``ConceptCatalogue.sha256`` binds the whole content, so a response can name exactly the catalogue
that produced it and a stale cache can be detected by comparison.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

from image_correction.concept_window_scoring import WindowScorer
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ReviewState,
    canonical_json_bytes,
)
from image_correction.knowledge_index import (
    KnowledgeIndexError,
    resolve_rights_policy,
    source_evidence_rights,
    text_index_permitted,
)
from image_correction.knowledge_text_projection import (
    AssertionTextFacts,
    TextProjectionError,
    semantic_text_v2,
    semantic_text_v3,
)
from image_correction.merged_vlm_contract import MergedRequestError, RetrievedConcept
from image_correction.reference_representatives import ImageProjection, RepresentativePicture
from image_correction.reference_retrieval import (
    HybridRetrievalSettings,
    RetrievalRecord,
    RetrievalSnapshot,
    build_retrieval_snapshot,
)
from image_correction.references import (
    ApplicabilityGate,
    AssertionStatus,
    BindingStrength,
    GateName,
    GateState,
    LifecycleState,
    ReferenceAssertion,
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsPolicy,
)
from image_correction.rights_classes import RightsClassUses

# Protocol-bound: the semantic projections a concept text may use (the fit-measured ones).
SEMANTIC_PROJECTIONS: Final = ("semantic_text_v2", "semantic_text_v3")
# Protocol-bound: the catalogue digest schema.
_CATALOGUE_SCHEMA: Final = "concept-catalogue-v1"
_REPRESENTATIVE_CATALOGUE_SCHEMA: Final = "concept-catalogue-v2"

CatalogueKey = tuple[str, int]
IndexedAsset = tuple[str, str, str]
LinkExclusion = Literal[
    "asset_inactive",
    "assertion_inactive",
    "text_rights_unavailable",
    "asset_not_indexed",
    "asset_version_not_indexed",
    "concept_unusable",
    "representative_unavailable",
]


class ConceptCatalogueError(RuntimeError):
    """The store snapshot cannot produce a usable concept catalogue."""


@dataclass(frozen=True, slots=True)
class CatalogueConcept:
    concept_id: str
    name: str
    description: str
    text: str
    asset_ids: tuple[str, ...]
    representative_asset_ids: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class CatalogueCoverage:
    complete: int
    partial: int
    zero: int
    indexed_links: int
    excluded_links: int
    pending_index: bool
    excluded_by_reason: Mapping[LinkExclusion, int]

    def aggregate(self) -> dict[str, int]:
        return {
            "complete": self.complete,
            "partial": self.partial,
            "zero": self.zero,
            "indexed_links": self.indexed_links,
            "excluded_links": self.excluded_links,
        }


@dataclass(frozen=True)
class ConceptCatalogue:
    """The concepts of one store snapshot, sorted by id, with their digest."""

    concepts: tuple[CatalogueConcept, ...]
    text_projection: str
    skipped: int
    sha256: str
    # The first instant a rights policy that admitted an asset expires (``None``: none expires).
    # It is not part of the digest: the digest binds what the catalogue holds, not when it lapses.
    rights_horizon: datetime | None
    coverage: CatalogueCoverage | None = None
    representative_snapshot_id: str | None = None

    def by_id(self) -> Mapping[str, CatalogueConcept]:
        return {item.concept_id: item for item in self.concepts}


def _active_approved(record: KnowledgeRecord) -> bool:
    return (
        record.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        and record.review.state is ReviewState.APPROVED
    )


def _text_rights(
    by_id: Mapping[str, KnowledgeRecord],
    owner: KnowledgeRecord,
    policy_id: str,
    evaluated_at: datetime,
    rights_class_uses: RightsClassUses,
) -> RightsPolicy | None:
    """The asset's rights policy when it lets its text be indexed now; ``None`` otherwise.

    The production index applies the same three checks (``knowledge_index``): the policy must
    resolve to an active, approved record, grant ``index_text`` and not be expired, and its rights
    class must allow ``text_index``. A policy that cannot be resolved or read refuses the asset.
    """

    try:
        policy = resolve_rights_policy(by_id, policy_id, owner)
        return policy if text_index_permitted(policy, evaluated_at, rights_class_uses) else None
    except KnowledgeIndexError:
        return None


def _source_text_rights(
    by_id: Mapping[str, KnowledgeRecord],
    owner: KnowledgeRecord,
    assertion: ReferenceAssertion,
    evaluated_at: datetime,
    rights_class_uses: RightsClassUses,
) -> RightsPolicy | None:
    """``_text_rights`` for the asset that holds the assertion's source document."""

    try:
        policy = source_evidence_rights(by_id, owner, assertion)
        return policy if text_index_permitted(policy, evaluated_at, rights_class_uses) else None
    except KnowledgeIndexError:
        return None


def build_concept_catalogue(
    records: Sequence[KnowledgeRecord],
    *,
    text_projection: str,
    evaluated_at: datetime,
    rights_class_uses: RightsClassUses,
    indexed_assets: Set[IndexedAsset] | None = None,
    representative_projection: ImageProjection | None = None,
    representative_snapshot_id: str | None = None,
) -> ConceptCatalogue:
    """The catalogue of ``records`` (the current heads of one snapshot) at ``evaluated_at``.

    An asset contributes its concept link, its assertion facts and its id only when its own rights
    policy and the policy of each assertion's source evidence allow text indexing at
    ``evaluated_at`` (the production index rule). ``rights_horizon`` is the first instant a
    policy that admitted something expires, after which the catalogue must be rebuilt.
    """

    if text_projection not in SEMANTIC_PROJECTIONS:
        raise ConceptCatalogueError("the concept catalogue embeds a semantic projection only")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise ConceptCatalogueError("the catalogue evaluation time needs a timezone")
    active = [record for record in records if _active_approved(record)]
    by_id = {record.record_id: record for record in active}
    heads = {record.record_id: record for record in records}
    indexed_ids = {asset_id for asset_id, _, _ in indexed_assets or ()}
    concepts: dict[str, ConceptPayload] = {
        record.record_id: record.payload
        for record in active
        if isinstance(record.payload, ConceptPayload)
        and record.payload.concept.lifecycle_state is LifecycleState.ACTIVE
    }
    assets: dict[str, set[str]] = {}
    facts: dict[str, dict[str, AssertionTextFacts]] = {}
    excluded: dict[tuple[str, str], LinkExclusion] = {}
    expiries: list[datetime] = []
    for record in records:
        payload = record.payload
        if not isinstance(payload, AssetPayload):
            continue
        asset = payload.asset
        asset_active = _active_approved(record) and asset.lifecycle_state is LifecycleState.ACTIVE
        own_rights = (
            _text_rights(by_id, record, asset.rights_policy_id, evaluated_at, rights_class_uses)
            if asset_active
            else None
        )
        for assertion_id in sorted(asset.assertion_ids):
            assertion_record = heads.get(assertion_id)
            if assertion_record is None or not isinstance(
                assertion_record.payload, AssertionPayload
            ):
                continue
            assertion = assertion_record.payload.assertion
            concept = concepts.get(assertion.subject_id)
            if concept is None:
                continue
            link = (assertion.subject_id, asset.asset_id)
            if not asset_active:
                excluded.setdefault(link, "asset_inactive")
                continue
            if (
                not _active_approved(assertion_record)
                or assertion.withdrawn
                or assertion.status is AssertionStatus.UNVERIFIED
            ):
                excluded.setdefault(link, "assertion_inactive")
                continue
            if own_rights is None:
                excluded.setdefault(link, "text_rights_unavailable")
                continue
            source_rights = _source_text_rights(
                by_id, record, assertion, evaluated_at, rights_class_uses
            )
            if source_rights is None:
                excluded.setdefault(link, "text_rights_unavailable")
                continue
            expiries.extend(
                policy.expires_at
                for policy in (own_rights, source_rights)
                if policy.expires_at is not None
            )
            if (
                indexed_assets is not None
                and (asset.asset_id, asset.version_id, asset.sha256) not in indexed_assets
            ):
                excluded[link] = (
                    "asset_version_not_indexed"
                    if asset.asset_id in indexed_ids
                    else "asset_not_indexed"
                )
                continue
            assets.setdefault(assertion.subject_id, set()).add(payload.asset.asset_id)
            fact = AssertionTextFacts(
                preferred_label=concept.concept.preferred_label,
                label_values=tuple(concept.concept.labels.values()),
                predicate=assertion.predicate,
                object_or_value=assertion.object_or_value,
                description=concept.concept.description,
            )
            value = canonical_json_bytes(assertion.object_or_value).decode()
            key = f"{assertion.predicate}={value}"
            facts.setdefault(assertion.subject_id, {})[key] = fact
    if (representative_projection is None) != (representative_snapshot_id is None):
        raise ConceptCatalogueError("representatives require their index snapshot id")
    if representative_projection is not None and indexed_assets is None:
        raise ConceptCatalogueError("representatives require the full active index membership")
    pictures = (
        {}
        if representative_projection is None
        else _representative_pictures(representative_projection)
    )
    indexed_pictures = {(asset_id, sha256) for asset_id, _, sha256 in indexed_assets or ()}
    live_hashes = (
        {}
        if representative_projection is None
        else {
            record_id: payload.asset.sha256
            for record_id, record in by_id.items()
            if isinstance(payload := record.payload, AssetPayload)
        }
    )

    listed: list[CatalogueConcept] = []
    skipped = 0
    for concept_id in sorted(assets):
        built = _entry(
            concepts[concept_id], concept_id, facts[concept_id], assets[concept_id], text_projection
        )
        if built is None:
            skipped += 1
            for asset_id in assets[concept_id]:
                excluded[concept_id, asset_id] = "concept_unusable"
            continue
        if representative_projection is not None:
            # A representative the index holds but whose link is no longer live or permitted
            # (withdrawn after the build) is left out like that link; the concept keeps the
            # others. One the index never held is broken evidence and is refused below.
            representatives = tuple(
                asset_id
                for asset_id in representative_projection.representatives.get(concept_id, ())
                if asset_id in built.asset_ids
                or (asset_id, pictures[asset_id].picture_sha256) not in indexed_pictures
            )
            if not representatives:
                skipped += 1
                for asset_id in built.asset_ids:
                    excluded[concept_id, asset_id] = "representative_unavailable"
                continue
            if not set(representatives).issubset(built.asset_ids) or any(
                pictures[asset_id].picture_sha256 != live_hashes.get(asset_id)
                for asset_id in representatives
            ):
                raise ConceptCatalogueError(f"concept {concept_id!r} has a stale representative")
            built = replace(built, representative_asset_ids=representatives)
        listed.append(built)
    if not listed and indexed_assets is None:
        raise ConceptCatalogueError("the knowledge snapshot has no retrievable concept")
    coverage = None
    if indexed_assets is not None:
        for entry in listed:
            for asset_id in entry.asset_ids:
                excluded.pop((entry.concept_id, asset_id), None)
        partial = len(
            {concept_id for concept_id, _ in excluded} & {entry.concept_id for entry in listed}
        )
        reasons = Counter(excluded.values())
        coverage = CatalogueCoverage(
            complete=len(listed) - partial,
            partial=partial,
            zero=len(concepts) - len(listed),
            indexed_links=sum(len(entry.asset_ids) for entry in listed),
            excluded_links=len(excluded),
            pending_index=bool(
                reasons["asset_not_indexed"] or reasons["asset_version_not_indexed"]
            ),
            excluded_by_reason=dict(reasons),
        )
    return ConceptCatalogue(
        concepts=tuple(listed),
        text_projection=text_projection,
        skipped=skipped,
        sha256=_digest(
            listed, text_projection, has_reference_selection=representative_projection is not None
        ),
        rights_horizon=min(expiries) if expiries else None,
        coverage=coverage,
        representative_snapshot_id=representative_snapshot_id,
    )


def _representative_pictures(projection: ImageProjection) -> dict[str, RepresentativePicture]:
    pictures = {picture.record_id: picture for picture in projection.pictures}
    if len(pictures) != len(projection.pictures) or projection.selection_sha256 is None:
        raise ConceptCatalogueError("the snapshot has invalid representative evidence")
    for concept_id, representatives in projection.representatives.items():
        if not representatives or len(set(representatives)) != len(representatives):
            raise ConceptCatalogueError(f"concept {concept_id!r} has invalid representatives")
        for asset_id in representatives:
            picture = pictures.get(asset_id)
            if picture is None or concept_id not in picture.concept_ids:
                raise ConceptCatalogueError(f"concept {concept_id!r} has a foreign representative")
    return pictures


def _entry(
    payload: ConceptPayload,
    concept_id: str,
    facts: Mapping[str, AssertionTextFacts],
    asset_ids: set[str],
    text_projection: str,
) -> CatalogueConcept | None:
    concept = payload.concept
    name = unicodedata.normalize("NFC", concept.preferred_label).strip()
    description = concept.description or ""
    ordered = tuple(facts[key] for key in sorted(facts))
    project = semantic_text_v3 if text_projection == "semantic_text_v3" else semantic_text_v2
    try:
        text = project(ordered, ())
        # The contract the merged step enforces on every concept it shows.
        RetrievedConcept(concept_id, name, description)
    except (TextProjectionError, ValueError, MergedRequestError):
        return None
    return CatalogueConcept(
        concept_id=concept_id,
        name=name,
        description=description,
        text=text,
        asset_ids=tuple(sorted(asset_ids)),
    )


def _digest(
    concepts: Sequence[CatalogueConcept], text_projection: str, *, has_reference_selection: bool
) -> str:
    body = {
        "schema": _REPRESENTATIVE_CATALOGUE_SCHEMA
        if has_reference_selection
        else _CATALOGUE_SCHEMA,
        "text_projection": text_projection,
        "concepts": [
            {
                "concept_id": item.concept_id,
                "name": item.name,
                "description": item.description,
                "text": item.text,
                "asset_ids": list(item.asset_ids),
                **(
                    {
                        "representative_asset_ids": item.representative_asset_ids,
                        "asset_count": len(item.asset_ids),
                    }
                    if has_reference_selection
                    else {}
                ),
            }
            for item in concepts
        ],
    }
    data = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _deny_all_record(item: CatalogueConcept, vector: tuple[float, ...]) -> RetrievalRecord:
    """A deny-all record: the catalogue grants no rights and gates nothing."""

    document = json.dumps(
        {"concept_id": item.concept_id, "catalogue": _CATALOGUE_SCHEMA},
        sort_keys=True,
        separators=(",", ":"),
    )
    policy = RightsPolicy(
        policy_id=f"catalogue-deny-{item.concept_id}",
        version_id=f"catalogue-deny-{item.concept_id}-v1",
        permissions={},
    )
    candidate = ReferenceBindingCandidate(
        binding_id=f"catalogue-{item.concept_id}",
        requirement_id="catalogue-query",
        target_entity_id="catalogue-target",
        reference_asset_id=f"catalogue-{item.concept_id}",
        reference_version_id=f"catalogue-{item.concept_id}-v1",
        reference_sha256=hashlib.sha256(item.text.encode("utf-8")).hexdigest(),
        rights_policy_id=policy.policy_id,
        reference_role=ReferenceRole.COMPONENT_EVIDENCE,
        binding_strength=BindingStrength.VERIFY_ONLY,
        applicability_gates=tuple(
            ApplicabilityGate(name=name, state=GateState.UNKNOWN) for name in GateName
        ),
        required_rights_actions=frozenset({RightsAction.INDEX_TEXT}),
    )
    return RetrievalRecord(
        record_id=item.concept_id,
        searchable_text=item.text,
        evidence_document=document,
        vector=vector,
        candidate=candidate,
        rights_policy=policy,
    )


class ActiveCatalogue:
    """A catalogue with its retrieval snapshot and window scorer; close it with the service.

    The scorer holds one read-only connection to the snapshot file and is used from one event
    loop, so a call never overlaps another on it.
    """

    def __init__(
        self,
        catalogue: ConceptCatalogue,
        snapshot: RetrievalSnapshot,
        scorer: WindowScorer,
    ) -> None:
        self.catalogue = catalogue
        self.snapshot = snapshot
        self.scorer = scorer
        self.by_id = catalogue.by_id()
        self.column = {record_id: index for index, record_id in enumerate(scorer.record_ids)}

    def close(self) -> None:
        self.scorer.__exit__(None, None, None)


def stage_catalogue_snapshot(
    catalogue: ConceptCatalogue,
    vectors: Sequence[Sequence[float]],
    settings: HybridRetrievalSettings,
    *,
    snapshot_path: Path,
) -> tuple[RetrievalSnapshot, HybridRetrievalSettings]:
    """Write the catalogue's retrieval snapshot at ``snapshot_path`` (safe in a worker thread).

    ``vectors`` are the document vectors of ``catalogue.concepts`` in order. The snapshot uses the
    knowledge profile's retrieval settings, so the lexical SQL, forms and weights are production's.
    """

    if len(vectors) != len(catalogue.concepts):
        raise ConceptCatalogueError("one document vector per catalogue concept is required")
    if settings.text_projection != catalogue.text_projection:
        raise ConceptCatalogueError("the retrieval settings use another text projection")
    records = tuple(
        _deny_all_record(item, tuple(float(value) for value in vector))
        for item, vector in zip(catalogue.concepts, vectors, strict=True)
    )
    staged: dict[str, Any] = {**settings.model_dump(mode="python"), "snapshot_path": snapshot_path}
    retrieval = HybridRetrievalSettings.model_validate(staged)
    return build_retrieval_snapshot(retrieval, records), retrieval


def activate_catalogue(
    catalogue: ConceptCatalogue,
    vectors: Sequence[Sequence[float]],
    settings: HybridRetrievalSettings,
    *,
    snapshot_path: Path,
) -> ActiveCatalogue:
    """Stage the snapshot and open its scorer on the calling thread (a SQLite connection is
    bound to the thread that opens it, so the thread that scores must be the one that calls
    this)."""

    snapshot, retrieval = stage_catalogue_snapshot(
        catalogue, vectors, settings, snapshot_path=snapshot_path
    )
    return ActiveCatalogue(catalogue, snapshot, WindowScorer(snapshot, retrieval))


__all__ = [
    "SEMANTIC_PROJECTIONS",
    "ActiveCatalogue",
    "CatalogueConcept",
    "ConceptCatalogue",
    "ConceptCatalogueError",
    "activate_catalogue",
    "build_concept_catalogue",
    "stage_catalogue_snapshot",
]
