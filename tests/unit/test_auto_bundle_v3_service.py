"""R3-ROUTE-A W1: the production freeze of a request-v3 ``concept_id`` keyword.

Real index, store, blobs, bundle and binding registry; the embedding backend is the labelled
double of ``test_knowledge_auto_bundle_service``. A binding is recorded either directly in the
registry (to probe each refusal) or by the real pool service (one end-to-end case).
"""

from __future__ import annotations

import asyncio
import hashlib
import unicodedata
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from image_correction.concept_pool_binding import PoolBinding, PoolBindingRegistry
from image_correction.concept_pool_contracts import ConceptPoolRequest
from image_correction.concept_pool_service import ConceptPoolService, PoolDigests
from image_correction.config import KnowledgeConceptPoolSettings
from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
    SERVICE_PRINCIPAL_ID,
    AutoBundleRequest,
)
from image_correction.knowledge_contracts import KnowledgeLifecycleState
from image_correction.knowledge_production import (
    ConcreteKnowledgeProductionService as ProductionService,
)
from image_correction.knowledge_production import ProductionEmbeddingRuntime
from image_correction.knowledge_store import KnowledgeStore
from tests.support.store_transfer import (
    LabelledStoreProductionService as ConcreteKnowledgeProductionService,
)
from tests.unit import test_knowledge_index as index_fixture
from tests.unit.test_knowledge_auto_bundle_service import (  # noqa: F401  (fixture re-export)
    NOW,
    _activate,
    _expect_error,
    _jpeg,
    _KeywordEmbedding,
    _operation_files,
    _png,
    _runtime,
    _seed,
    test_owned_windows_acl,
)

POOL = "a" * 64
OTHER_POOL = "b" * 64
QUERY = "unrelated landmark"
VECTORS = {QUERY: (0.0, 1.0, 0.0)}
PRINCIPAL = SERVICE_PRINCIPAL_ID


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def keyword(
    requirement_id: str = "req-1",
    query: str = QUERY,
    concept_id: str | None = "concept-1",
    pool: str | None = POOL,
) -> dict[str, object]:
    body: dict[str, object] = {
        "requirement_id": requirement_id,
        "requirement_kind": "entity",
        "polarity": "positive",
        "query": query,
        "facets": [],
    }
    if concept_id is not None:
        body["concept_id"] = concept_id
        body["pool_sha256"] = pool
    return body


def request(
    *keywords: dict[str, object], job_id: str = "job-1", **kwargs: str
) -> AutoBundleRequest:
    return AutoBundleRequest.model_validate(
        {
            "request_version": AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
            "job_id": job_id,
            "ledger_sha256": "b" * 64,
            "destination": kwargs.get("destination", "local"),
            "max_bundle_bytes": 16_777_216,
            "per_keyword_max_references": 3,
            "keywords": list(keywords or (keyword(),)),
        }
    )


@asynccontextmanager
async def service_with(
    project_root: Path,
    project_tmp: Path,
    *,
    embedding: _KeywordEmbedding | None = None,
    registry: PoolBindingRegistry | None = None,
    record: bool = True,
    data: bytes | None = None,
    auto: Mapping[str, object] | None = None,
    index: Mapping[str, object] | None = None,
) -> AsyncIterator[Any]:
    runtime = _runtime(project_root, project_tmp, auto=auto, index=index)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    digest = _seed(store, data or _png())
    # A registry defines ``__len__``, so an empty one is falsy: compare with None.
    bindings = (
        registry if registry is not None else PoolBindingRegistry(max_entries=8, ttl_seconds=600.0)
    )
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding or _KeywordEmbedding(VECTORS),
        now=lambda: NOW,
        pool_bindings=bindings,
    )
    try:
        revision = await _activate(service)
        if record:
            bindings.record(PRINCIPAL, POOL, binding(revision))
        yield SimpleNamespace(
            service=service,
            store=store,
            runtime=runtime,
            digest=digest,
            bindings=bindings,
            revision=revision,
        )
    finally:
        await service.close()


def binding(revision: str, **changes: Any) -> PoolBinding:
    values: dict[str, Any] = {
        "job_id": "job-1",
        "query_sha256": sha(QUERY),
        "snapshot_id": revision,
        "catalogue_sha256": "c" * 64,
        "concepts": {"concept-1": ("asset-1",)},
    }
    return PoolBinding(**{**values, **changes})


async def freeze(env: Any, *keywords: dict[str, object], **kwargs: Any) -> Any:
    principal = kwargs.pop("principal", PRINCIPAL)
    return await env.service.freeze_auto_bundle(
        request(*keywords, **kwargs), principal_id=principal
    )


async def test_a_recorded_concept_freezes_a_bundle_the_cosine_route_would_not(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _KeywordEmbedding(VECTORS)
    async with service_with(project_root, project_tmp, embedding=embedding) as env:
        concept = await freeze(env)
        plain_body = request(keyword(concept_id=None))
        plain = await env.service.freeze_auto_bundle(
            AutoBundleRequest.model_validate(
                {**plain_body.model_dump(mode="json"), "job_id": "job-plain"}
            ),
            principal_id=PRINCIPAL,
        )
    (matched,) = concept.keywords
    assert matched.status == "matched"
    assert (matched.concept_id, matched.concept_pool_sha256) == ("concept-1", POOL)
    # The query vector is orthogonal to the document: the raw cosine is far below the profile
    # floor (0.5), which only the concept path skips.
    assert matched.entries[0].scores.raw_cosine == pytest.approx(0.0)
    assert [item.blob_id for item in concept.editor_projection] == [env.digest]
    (unmatched,) = plain.keywords
    assert unmatched.status == "no_match_above_threshold"
    assert unmatched.concept_id is None


@pytest.mark.parametrize(
    ("scenario", "code", "status"),
    [
        ("unknown_digest", "concept_binding_unknown", 409),
        ("other_principal", "concept_binding_unknown", 409),
        ("other_job", "concept_binding_mismatch", 409),
        ("other_text", "concept_binding_mismatch", 409),
        ("stale_revision", "concept_binding_stale", 409),
        ("concept_not_in_pool", "concept_not_in_pool", 409),
        ("case_variant", "concept_not_in_pool", 409),
        ("unknown_concept", "concept_not_in_pool", 409),
    ],
)
async def test_binding_refusals_are_whole_request_failures_before_any_embedding(
    project_root: Path, project_tmp: Path, scenario: str, code: str, status: int
) -> None:
    embedding = _KeywordEmbedding(VECTORS)
    async with service_with(project_root, project_tmp, embedding=embedding, record=False) as env:
        rev = env.revision
        env.bindings.record(PRINCIPAL, POOL, binding(rev))
        keywords = {
            "unknown_digest": keyword(pool=OTHER_POOL),
            "other_principal": keyword(),
            "other_job": keyword(),
            "other_text": keyword(query="a different keyword"),
            "stale_revision": keyword(),
            "concept_not_in_pool": keyword(concept_id="concept-2"),
            "case_variant": keyword(concept_id="Concept-1"),
            "unknown_concept": keyword(concept_id="no-such-concept"),
        }[scenario]
        principal = "someone-else" if scenario == "other_principal" else PRINCIPAL
        job = "job-9" if scenario == "other_job" else "job-1"
        if scenario == "stale_revision":
            env.bindings.record(PRINCIPAL, POOL, binding("older-revision"))
        queries_before = embedding.input_kinds.count("query")
        await _expect_error(
            env.service.freeze_auto_bundle(request(keywords, job_id=job), principal_id=principal),
            status,
            code,
        )
        assert embedding.input_kinds.count("query") == queries_before
        assert _operation_files(env.service) == []


async def test_a_concept_keyword_without_a_registry_is_refused_as_disabled(
    project_root: Path, project_tmp: Path
) -> None:
    async with service_with(project_root, project_tmp) as env:
        env.service._pool_bindings = None
        await _expect_error(freeze(env), 503, "concept_pool_disabled")
        # A request without a concept keyword is untouched by the missing registry.
        plain = await freeze(env, keyword(concept_id=None), job_id="job-plain")
    assert plain.keywords[0].concept_id is None


async def test_an_expired_binding_is_refused_but_a_frozen_replay_never_reads_the_registry(
    project_root: Path, project_tmp: Path
) -> None:
    now = [0.0]
    registry = PoolBindingRegistry(max_entries=4, ttl_seconds=10.0, monotonic=lambda: now[0])
    async with service_with(project_root, project_tmp, registry=registry) as env:
        first = await freeze(env)
        now[0] = 11.0
        assert len(registry) == 0
        replayed = await freeze(env)
        await _expect_error(freeze(env, job_id="job-2"), 409, "concept_binding_unknown")
    assert replayed == first


async def test_v3_idempotency_conflicts_on_another_concept_or_pool_digest(
    project_root: Path, project_tmp: Path
) -> None:
    async with service_with(project_root, project_tmp) as env:
        first = await freeze(env)
        env.bindings.record(PRINCIPAL, OTHER_POOL, binding(env.revision))
        await _expect_error(freeze(env, keyword(pool=OTHER_POOL)), 409, "idempotency_conflict")
        # The same request is still the same operation: one record, one bundle.
        assert await freeze(env) == first
        assert len(_operation_files(env.service)) == 1


async def test_v3_digest_separates_the_request_from_the_same_keywords_without_a_concept(
    project_root: Path, project_tmp: Path
) -> None:
    async with service_with(project_root, project_tmp) as env:
        concept = await freeze(env)
        plain = await freeze(env, keyword(concept_id=None), job_id="job-plain")
    assert concept.request_sha256 != plain.request_sha256
    assert concept.bundle_id != plain.bundle_id


async def test_v3_concurrent_identical_freezes(project_root: Path, project_tmp: Path) -> None:
    embedding = _KeywordEmbedding(VECTORS, query_delay_seconds=0.05)
    async with service_with(project_root, project_tmp, embedding=embedding) as env:
        bundles = await asyncio.gather(*(freeze(env) for _ in range(3)))
        assert all(bundle == bundles[0] for bundle in bundles)
        assert embedding.input_kinds.count("query") == 1
        assert env.service._auto_bundle_locks == {}


async def test_the_bundle_is_replayable_after_a_round_trip_through_its_own_validator(
    project_root: Path, project_tmp: Path
) -> None:
    async with service_with(project_root, project_tmp) as env:
        bundle = await freeze(env)
        stored = await env.service.get_auto_bundle(bundle.bundle_id, principal_id=PRINCIPAL)
    assert stored == bundle
    assert stored.keywords[0].concept_pool_sha256 == POOL


async def test_a_cloud_concept_keyword_is_gated_by_rights_not_skipped(
    project_root: Path, project_tmp: Path
) -> None:
    async with service_with(project_root, project_tmp) as env:
        bundle = await freeze(env, destination="cloud")
    (resolved,) = bundle.keywords
    assert resolved.status == "no_match_above_threshold"
    assert [drop.reason for drop in resolved.drops] == ["dropped_cloud_rights"]
    assert resolved.concept_id == "concept-1"
    assert bundle.editor_projection == ()


async def test_an_oversized_concept_blob_is_dropped_not_served(
    project_root: Path, project_tmp: Path
) -> None:
    data = _png()
    auto = {"blobs": {"max_blob_bytes": len(data) - 1, "allowed_media_types": ["image/png"]}}
    async with service_with(project_root, project_tmp, data=data, auto=auto) as env:
        bundle = await freeze(env)
    (resolved,) = bundle.keywords
    assert resolved.status == "no_match_above_threshold"
    assert [(drop.reason, drop.reason_codes) for drop in resolved.drops] == [
        ("dropped_blob_too_large", ("blob_exceeds_byte_bound",))
    ]


@pytest.mark.parametrize("case", ["jpeg_as_png", "missing"])
async def test_concept_path_blob_integrity_fails_closed(
    project_root: Path, project_tmp: Path, case: str
) -> None:

    runtime = _runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _seed(store, _jpeg() if case == "jpeg_as_png" else _png(), import_blob=case != "missing")
    registry = PoolBindingRegistry(max_entries=2, ttl_seconds=60.0)
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_KeywordEmbedding(VECTORS),
        now=lambda: NOW,
        pool_bindings=registry,
    )
    try:
        revision = await _activate(service)
        registry.record(PRINCIPAL, POOL, binding(revision))
        await _expect_error(
            service.freeze_auto_bundle(request(), principal_id=PRINCIPAL),
            409,
            "blob_integrity_failed",
        )
        assert _operation_files(service) == []
    finally:
        await service.close()


async def test_nfd_and_nfc_keywords_share_one_binding(
    project_root: Path, project_tmp: Path
) -> None:
    text = "Phở Bò"
    normalized = unicodedata.normalize("NFC", text).lower()
    async with service_with(project_root, project_tmp, record=False) as env:
        env.bindings.record(PRINCIPAL, POOL, binding(env.revision, query_sha256=sha(normalized)))
        nfd = await freeze(env, keyword(query=unicodedata.normalize("NFD", text)))
        nfc = await freeze(env, keyword(query=unicodedata.normalize("NFC", text)))
    assert nfd == nfc and nfd.keywords[0].status == "matched"


async def test_promotion_during_concept_freeze_refuses_before_writing(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with service_with(project_root, project_tmp) as env:
        original = env.service._freeze_auto_bundle_active

        async def promote_after_scoring(*args: Any, **kwargs: Any) -> Any:
            bundle = await original(*args, **kwargs)
            # Model a promotion with the same index bytes at the publication boundary.
            env.service._active = replace(env.service._active)
            return bundle

        monkeypatch.setattr(env.service, "_freeze_auto_bundle_active", promote_after_scoring)
        await _expect_error(freeze(env), 409, "concept_binding_stale")
        assert _operation_files(env.service) == []


async def test_a_pool_result_of_the_real_pool_service_freezes_a_bundle(
    project_root: Path, project_tmp: Path
) -> None:
    """End to end: the pool service records what the production freeze later checks."""

    registry = PoolBindingRegistry(max_entries=8, ttl_seconds=600.0)
    runtime = _runtime(project_root, project_tmp, index={"text_projection": "semantic_text_v3"})
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _seed(store, _png())
    embedding = _KeywordEmbedding(VECTORS)
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=embedding, now=lambda: NOW, pool_bindings=registry
    )

    class Embedder:
        async def identity(self) -> Any:
            return SimpleNamespace(sha256=lambda: "e" * 64)

        def document_batches(self, texts: Any) -> list[Any]:
            return [texts] if texts else []

        async def embed_documents(self, texts: Any) -> list[tuple[float, ...]]:
            return [(1.0, 0.0, 0.0) for _ in texts]

        async def embed_queries(self, texts: Any) -> list[tuple[float, ...]]:
            return [(1.0, 0.0, 0.0) for _ in texts]

    pool = ConceptPoolService(
        settings=KnowledgeConceptPoolSettings.model_validate(
            {
                "k": 1,
                "t": -1.0,
                "restoration": False,
                "description_max_characters": 300,
                "model_pool_profile": None,
                "max_prompt_characters": 400,
                "pool_seconds": 5.0,
                "catalogue_build_seconds": 10.0,
                "catalogue_build_retries": 0,
                "catalogue_build_retry_delay_seconds": 1.0,
                "max_concurrent_requests": 1,
                "max_queue_requests": 1,
                "binding_ttl_seconds": 600.0,
                "binding_max_entries": 8,
                "restorer_priming_timeout_seconds": None,
            }
        ),
        catalogue_key=service.catalogue_key,
        load_catalogue=service.load_concept_catalogue,
        embedder=Embedder(),
        models=None,
        digests=PoolDigests(restorer_identity_sha256=None, profile_sha256="d" * 64),
        bindings=registry,
        restorer_timeout_seconds=None,
        now=lambda: NOW,
    )
    try:
        await _activate(service)
        await pool.start()
        build = pool._build
        assert build is not None
        await asyncio.wait({build})
        coverage = (await service.get_index_status()).catalogue_coverage
        assert coverage is not None and coverage.complete == 1 and not coverage.pending_index
        assert await service.catalogue_coverage() == coverage
        answer = await pool.pool(
            ConceptPoolRequest(contract_version="concept-pool-v1", job_id="job-1", text=QUERY),
            PRINCIPAL,
        )
        assert answer.status == "ok", answer.failure
        (offered,) = answer.pool
        bundle = await service.freeze_auto_bundle(
            request(keyword(concept_id=offered.concept_id, pool=answer.pool_sha256)),
            principal_id=PRINCIPAL,
        )
        stranger = request(
            keyword(concept_id=offered.concept_id, pool=answer.pool_sha256), job_id="job-2"
        )
        await _expect_error(
            service.freeze_auto_bundle(stranger, principal_id="someone-else"),
            409,
            "concept_binding_unknown",
        )
        key_before = await service.catalogue_key()
        head = store.get_current(offered.asset_ids[0])
        assert head is not None
        store.create_version(
            index_fixture._record(
                head.payload,
                version_id=f"{head.record_id}-withdrawn",
                revision_number=head.revision_number + 1,
                revision_of=head.version_id,
                lifecycle=KnowledgeLifecycleState.WITHDRAWN,
            ),
            actor_id="curator-1",
            idempotency_key="withdraw-offered-asset",
            expected_version_id=head.version_id,
        )
        key_after = await service.catalogue_key()
        assert key_before is not None and key_after is not None
        assert key_after[0] == key_before[0] and key_after[1] > key_before[1]
        assert await service.catalogue_coverage() is None
        refused = await pool.pool(
            ConceptPoolRequest(contract_version="concept-pool-v1", job_id="job-2", text=QUERY),
            PRINCIPAL,
        )
        assert refused.failure == "catalogue_unusable"
        rebuild = pool._build
        assert rebuild is not None
        await rebuild
        coverage_after = (await service.get_index_status()).catalogue_coverage
        assert coverage_after is not None and coverage_after.zero == 1
        assert coverage_after.excluded_by_reason == {"asset_inactive": 1}
    finally:
        await pool.close()
        await service.close()
    reopened = ProductionService(
        store=store,
        runtime=runtime,
        embeddings=cast(ProductionEmbeddingRuntime, embedding),
        now=lambda: NOW,
        transfer_reader_policy=service._transfer_reader_policy,
        transfer_reader_factory=service._transfer_reader_factory,
    )
    try:
        assert await reopened.catalogue_key() == key_after
        assert (await reopened.get_index_status()).catalogue_coverage == coverage_after
    finally:
        await reopened.close()
    (resolved,) = bundle.keywords
    assert resolved.status == "matched" and resolved.concept_id == offered.concept_id
    assert resolved.concept_pool_sha256 == answer.pool_sha256
    assert {entry.candidate.reference_asset_id for entry in resolved.entries} <= set(
        offered.asset_ids
    )
