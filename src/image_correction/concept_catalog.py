"""The concept catalogue of the knowledge service (C2): one retrievable text per concept.

Concept retrieval ranks concepts, not assets. The catalogue is built from the active, approved
concept records of one knowledge-store snapshot: a concept is listed only when an active asset
points at it through an assertion (a concept with nothing to send is not retrievable), its text is
the production semantic projection of the concept's labels, description and assertion facts (the
text the fit-measured stack embeds and reranks), and its asset ids are the assets those assertions
tie to it (the generation binding reads them).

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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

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
from image_correction.knowledge_text_projection import (
    AssertionTextFacts,
    TextProjectionError,
    semantic_text_v2,
    semantic_text_v3,
)
from image_correction.merged_vlm_contract import MergedRequestError, RetrievedConcept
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
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsPolicy,
)

# Protocol-bound: the semantic projections a concept text may use (the fit-measured ones).
SEMANTIC_PROJECTIONS: Final = ("semantic_text_v2", "semantic_text_v3")
# Protocol-bound: the catalogue digest schema.
_CATALOGUE_SCHEMA: Final = "concept-catalogue-v1"


class ConceptCatalogueError(RuntimeError):
    """The store snapshot cannot produce a usable concept catalogue."""


@dataclass(frozen=True, slots=True)
class CatalogueConcept:
    concept_id: str
    name: str
    description: str
    text: str
    asset_ids: tuple[str, ...]


@dataclass(frozen=True)
class ConceptCatalogue:
    """The concepts of one store snapshot, sorted by id, with their digest."""

    concepts: tuple[CatalogueConcept, ...]
    text_projection: str
    skipped: int
    sha256: str

    def by_id(self) -> Mapping[str, CatalogueConcept]:
        return {item.concept_id: item for item in self.concepts}


def _active_approved(record: KnowledgeRecord) -> bool:
    return (
        record.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        and record.review.state is ReviewState.APPROVED
    )


def build_concept_catalogue(
    records: Sequence[KnowledgeRecord], *, text_projection: str
) -> ConceptCatalogue:
    """The catalogue of ``records`` (the current heads of one snapshot)."""

    if text_projection not in SEMANTIC_PROJECTIONS:
        raise ConceptCatalogueError("the concept catalogue embeds a semantic projection only")
    active = [record for record in records if _active_approved(record)]
    by_id = {record.record_id: record for record in active}
    concepts: dict[str, ConceptPayload] = {
        record.record_id: record.payload
        for record in active
        if isinstance(record.payload, ConceptPayload)
        and record.payload.concept.lifecycle_state is LifecycleState.ACTIVE
    }
    assets: dict[str, set[str]] = {}
    facts: dict[str, dict[str, AssertionTextFacts]] = {}
    for record in active:
        payload = record.payload
        if not isinstance(payload, AssetPayload) or (
            payload.asset.lifecycle_state is not LifecycleState.ACTIVE
        ):
            continue
        for assertion_id in payload.asset.assertion_ids:
            assertion_record = by_id.get(assertion_id)
            if assertion_record is None or not isinstance(
                assertion_record.payload, AssertionPayload
            ):
                continue
            assertion = assertion_record.payload.assertion
            if assertion.withdrawn or assertion.status is AssertionStatus.UNVERIFIED:
                continue
            concept = concepts.get(assertion.subject_id)
            if concept is None:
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
    listed: list[CatalogueConcept] = []
    skipped = 0
    for concept_id in sorted(assets):
        built = _entry(
            concepts[concept_id], concept_id, facts[concept_id], assets[concept_id], text_projection
        )
        if built is None:
            skipped += 1
        else:
            listed.append(built)
    if not listed:
        raise ConceptCatalogueError("the knowledge snapshot has no retrievable concept")
    return ConceptCatalogue(
        concepts=tuple(listed),
        text_projection=text_projection,
        skipped=skipped,
        sha256=_digest(listed, text_projection),
    )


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


def _digest(concepts: Sequence[CatalogueConcept], text_projection: str) -> str:
    body = {
        "schema": _CATALOGUE_SCHEMA,
        "text_projection": text_projection,
        "concepts": [
            {
                "concept_id": item.concept_id,
                "name": item.name,
                "description": item.description,
                "text": item.text,
                "asset_ids": list(item.asset_ids),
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
