"""Labelled doubles for the GEN-RETRIEVAL tests (no network, model, GPU or credential).

Bundles are built by the real R3-A2 freezing code (``auto_reference_doubles.build_bundle``)
under the ``generation_retrieval`` principal, so every bundle here passes the same
self-hash and invariant checks as a served one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal

from image_correction.generation_references import (
    GenerationAllocation,
    GenerationBundleMaterial,
    GenerationKeyword,
    GenerationKeywordSource,
    GenerationReferenceRecord,
    KeywordStatus,
    allocate_generation_references,
)
from image_correction.knowledge_auto_bundles import GENERATION_PRINCIPAL_ID
from tests.unit.auto_reference_doubles import NOW, BuiltBundle, Ref, build_bundle

GENERATION = GENERATION_PRINCIPAL_ID
Spec = tuple[str, str, Sequence[Ref]]
# Sentinel: the keyword's subject is its own query text (None means "unresolved").
SUBJECT_IS_QUERY: Any = object()


def keyword(
    index: int,
    requirement_id: str,
    query: str,
    *,
    source: GenerationKeywordSource = "original",
    subject: str | None = SUBJECT_IS_QUERY,
    status: KeywordStatus = "request",
) -> GenerationKeyword:
    """One generation keyword; by default its subject is the query text itself."""

    return GenerationKeyword(
        keyword_id=f"G{index}",
        requirement_id=requirement_id,
        ledger_requirement_id=requirement_id,
        source=source,
        query=query,
        status=status,
        subject=query if subject is SUBJECT_IS_QUERY else subject,
    )


def built_bundle(
    specs: Sequence[Spec], *, principal_id: str = GENERATION, **kwargs: Any
) -> BuiltBundle:
    return build_bundle(list(specs), principal_id=principal_id, **kwargs)


def keywords_for(
    specs: Sequence[Spec], *, sources: Mapping[str, GenerationKeywordSource] | None = None
) -> tuple[GenerationKeyword, ...]:
    chosen = sources or {}
    return tuple(
        keyword(index, requirement_id, query, source=chosen.get(requirement_id, "original"))
        for index, (requirement_id, query, _) in enumerate(specs, start=1)
    )


def material_for(
    built: BuiltBundle, keywords: Sequence[GenerationKeyword]
) -> GenerationBundleMaterial:
    return GenerationBundleMaterial(
        bundle=built.bundle, blobs=built.blobs, keywords=tuple(keywords)
    )


def allocate(
    material: GenerationBundleMaterial,
    *,
    total: int = 8,
    generator: int = 8,
    per_keyword: int = 2,
    cloud: bool = False,
    receiver: Literal["generator", "editor"] = "generator",
    horizon: datetime = NOW,
) -> GenerationAllocation:
    from tests.support.store_transfer import fixture_store_policy

    return allocate_generation_references(
        material,
        total_reference_limit=total,
        generator_max_reference_images=generator,
        per_keyword_max_references=per_keyword,
        cloud_route=cloud,
        receiver=receiver,
        horizon=horizon,
        transfer_reader_policy=fixture_store_policy(),
    )


def outcomes(allocation: GenerationAllocation) -> dict[tuple[str, str], str]:
    return {(item.keyword_id, item.record_id): item.outcome for item in allocation.allocations}


def by_record(allocation: GenerationAllocation) -> dict[str, str]:
    return {item.record_id: item.outcome for item in allocation.allocations}


def reference_record(
    index: int,
    subject: str = "hat",
    *,
    license_id: str | None = None,
    attribution_duties: tuple[str, ...] = (),
) -> GenerationReferenceRecord:
    """A synthetic sent reference for roster tests (labelled double, not retrieved)."""

    return GenerationReferenceRecord(
        roster_index=index,
        reference_asset_id=f"asset-{index}",
        reference_version_id=f"asset-{index}-v1",
        blob_id=f"{index:064x}",
        media_type="image/png",
        width=4,
        height=4,
        byte_size=10,
        record_id=f"record-{index}",
        keyword_ids=("G1",),
        requirement_ids=("req-1",),
        subject=subject,
        reference_role="component_evidence",
        binding_strength="must_match",
        allowed_transfers=("geometry",),
        fusion=0.5,
        raw_cosine=0.5,
        rights_policy_id="rights-test",
        rights_version_id="rights-test-v1",
        rights_payload_sha256="c" * 64,
        license_id=license_id,
        rights_holder=None,
        attribution_duties=attribution_duties,
    )
