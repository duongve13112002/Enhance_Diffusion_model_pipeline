"""In-place Reader 2 policy migration with labelled reader and embedding doubles."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import Never, cast

import pytest
from httpx import ASGITransport, AsyncClient

from image_correction import knowledge_production
from image_correction.knowledge_api import (
    GatewayPrincipal,
    KnowledgeApiError,
    ReaderBudgetTransition,
    create_knowledge_app,
)
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_service_identity import (
    AUTO_BUNDLE_ROUTE_PREFIX,
    CONCEPT_POOL_ROUTE,
    CONCEPT_RETRIEVAL_ROUTE,
)
from image_correction.knowledge_store import KnowledgeStore
from image_correction.model_text_reader import ModelTextReader, ModelTextReadingError
from image_correction.openai_embeddings import EmbeddingBatchResult, OpenAIEmbeddingError
from image_correction.references import StoreTransferBatch, StoreTransferSource
from tests.support.store_transfer import labelled_store_reader
from tests.unit.test_knowledge_api import (
    FixedAuthorizer,
    _api_settings,
    _import_limits,
    _public_runtime,
)
from tests.unit.test_knowledge_index import (
    NOW,
    _corpus,
    _production_runtime,
    _ProductionEmbedding,
    _wait_until_ready,
    _write,
)


class EmbeddingDouble(_ProductionEmbedding):
    refuse = False
    entered: asyncio.Event | None = None

    async def embed(self, input_texts: Sequence[str], *, input_kind: str) -> EmbeddingBatchResult:
        if self.refuse:
            raise OpenAIEmbeddingError(
                "embedding_request_failed",
                "owned dummy backend message",
                status_code=503,
                cause="embedding_overloaded",
            )
        if self.entered is not None:
            self.entered.set()
            await asyncio.Future[None]()
        return await super().embed(tuple(input_texts), input_kind=input_kind)


def test_store_rebuild_requires_exact_packed_call_count() -> None:
    fixture = cast(Callable[[], ModelTextReader], labelled_store_reader)()
    reader = replace(fixture, max_envelope_bytes=2900)
    payload = tuple(
        (
            StoreTransferSource(
                record_id=f"transfer-{text}-{index}",
                payload_sha256="a" * 64,
                transfer_role="allowed",
                phrase_sha256=sha256(text.encode()).hexdigest(),
            ),
            text,
        )
        for text in ("matte", "square")
        for index in range(4)
    )

    def stamp(configured: ModelTextReader) -> tuple[StoreTransferBatch, ...]:
        return configured.stamp_store(
            payload,
            allow_cloud=False,
            owner_run_id="labelled-store-test",
            remaining_seconds=lambda: 5,
            cancelled=lambda: False,
        )

    def no_provider_call(**_: object) -> Never:
        pytest.fail("Reader 2 called before packed call-cap refusal")

    with pytest.raises(ModelTextReadingError, match="store_transfer_max_calls_exhausted"):
        stamp(replace(reader, judge=no_provider_call))
    accepted = stamp(replace(reader, settings=reader.settings.model_copy(update={"max_calls": 2})))
    assert len(accepted) == 2
    assert {source for batch in accepted for source in batch.sources} == {
        source for source, _ in payload
    }


@pytest.mark.asyncio
async def test_transition_holds_the_old_proof_until_complete_new_activation(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())

    def reader(cap: int) -> ModelTextReader:
        fixture = cast(Callable[[], ModelTextReader], labelled_store_reader)()
        return replace(fixture, settings=fixture.settings.model_copy(update={"max_calls": cap}))

    def open_service(
        cap: int,
        embedding: EmbeddingDouble,
        pin: ReaderBudgetTransition | None = None,
        *,
        envelope: int | None = None,
    ) -> ConcreteKnowledgeProductionService:
        def factory() -> ModelTextReader:
            configured = reader(cap)
            return (
                configured if envelope is None else replace(configured, max_envelope_bytes=envelope)
            )

        return ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=embedding,
            now=lambda: NOW,
            transfer_reader_policy=factory().store_policy(allow_cloud=False),
            transfer_reader_factory=factory,
            reader_budget_transition=pin,
        )

    old = open_service(1, EmbeddingDouble())
    try:
        await old.start_index_build(actor_id="curator-1", idempotency_key="original")
        ready = await _wait_until_ready(old)
        assert ready.state == "ready" and ready.build_id is not None
        active = await old.activate_index(
            build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
        )
        assert active.active_revision is not None
        pointer = old._paths.active_manifest
        old_pointer = pointer.read_bytes()
    finally:
        await old.close()

    pin = ReaderBudgetTransition.parse(f"{active.active_revision}:1")
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="policy_stale"):
        open_service(2, EmbeddingDouble())
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="policy_stale"):
        open_service(2, EmbeddingDouble(), pin, envelope=2**21)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="source_mismatch"):
        open_service(2, EmbeddingDouble(), replace(pin, snapshot_id="snapshot-" + "f" * 24))
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="source_mismatch"):
        open_service(1, EmbeddingDouble(), pin)

    embedding = EmbeddingDouble()
    embedding.refuse = True
    service = open_service(2, embedding, pin)
    app = create_knowledge_app(
        store=store,
        import_limits=_import_limits(),
        api_settings=_api_settings(enable_index=True, enable_retrieval=True, enable_bundles=True),
        public_runtime=_public_runtime(production_enabled=True),
        record_scan_limit=17,
        authorizer=FixedAuthorizer(GatewayPrincipal("curator-1")),
        production_service=service,
        index_maintenance=service.index_maintenance,
    )
    try:
        assert service.index_maintenance() and await service.catalogue_key() is None
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://fixture"
        ) as client:
            status = await client.get("/knowledge-v1/index/status")
            assert (
                status.status_code == 200
                and status.json()["activeRevision"] == active.active_revision
            )
            for method, path in (
                ("POST", "/knowledge-v1/retrieval"),
                ("GET", "/knowledge-v1/bundles/fixture"),
                ("GET", f"{AUTO_BUNDLE_ROUTE_PREFIX}/fixture/blobs/fixture"),
                ("POST", CONCEPT_POOL_ROUTE),
                ("POST", CONCEPT_RETRIEVAL_ROUTE),
            ):
                refused = await client.request(method, path)
                assert (
                    refused.status_code == 503
                    and refused.json()["error"]["code"] == "index_maintenance"
                )

        await service.start_index_build(actor_id="curator-1", idempotency_key="refused")
        failed = await _wait_until_ready(service)
        assert failed.state == "failed" and failed.failure_code == "embedding_overloaded"
        assert pointer.read_bytes() == old_pointer and service.index_maintenance()
        with pytest.raises(KnowledgeApiError, match="maintenance"):
            await service.get_bundle("bundle-" + "0" * 24)

        embedding.refuse = False
        embedding.entered = asyncio.Event()
        await service.start_index_build(actor_id="curator-1", idempotency_key="cancelled")
        async with asyncio.timeout(5):
            await embedding.entered.wait()
        assert service._build_task is not None
        service._build_task.cancel()
        await service._build_task
        cancelled = await service.get_index_status()
        assert cancelled.state == "failed" and cancelled.failure_code == "index_build_cancelled"
        assert pointer.read_bytes() == old_pointer and service.index_maintenance()
        embedding.entered = None

        pointer.write_bytes(
            old_pointer.replace(pin.snapshot_id.encode(), b"snapshot-" + b"f" * 24, 1)
        )
        try:
            with pytest.raises(KnowledgeApiError) as changed:
                await service.start_index_build(actor_id="curator-1", idempotency_key="changed")
            assert changed.value.code == "index_transition_pointer_changed"
        finally:
            pointer.write_bytes(old_pointer)

        await service.start_index_build(actor_id="curator-1", idempotency_key="transition")
        target = await _wait_until_ready(service)
        assert target.state == "ready" and target.build_id is not None
        assert pointer.read_bytes() == old_pointer and service.index_maintenance()

        def invalid_reply(batch: StoreTransferBatch) -> None:
            assert batch.policy.max_calls == 2
            raise ValueError("labelled corrupted proof")

        with monkeypatch.context() as patch:
            patch.setattr(knowledge_production, "store_batch_answers", invalid_reply)
            with pytest.raises(KnowledgeApiError) as invalid:
                await service.activate_index(
                    build_id=target.build_id, actor_id="curator-1", expected_etag=target.etag
                )
            assert invalid.value.code == "index_candidate_invalid"
        assert pointer.read_bytes() == old_pointer and service.index_maintenance()
        published = await service.activate_index(
            build_id=target.build_id, actor_id="curator-1", expected_etag=target.etag
        )
        assert published.active_revision != active.active_revision
        assert pointer.read_bytes() != old_pointer and not service.index_maintenance()
    finally:
        await service.close()

    restarted = open_service(2, EmbeddingDouble())
    try:
        assert (await restarted.get_index_status()).active_revision == published.active_revision
        assert await restarted.catalogue_key() is not None
    finally:
        await restarted.close()
