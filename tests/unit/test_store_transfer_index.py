"""Real index/persistence lifecycle with labelled text/embedding doubles (R-261, R-255)."""

import json

import pytest

from image_correction.knowledge_contracts import canonical_json_bytes, knowledge_payload_sha256
from image_correction.knowledge_index import (
    prepare_knowledge_index_build,
    stamp_prepared_knowledge_index,
)
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.model_text_contract import verify_store_transfer
from tests.support.store_transfer import fixture_store_policy, labelled_store_reader
from tests.unit.test_knowledge_index import (
    NOW,
    _corpus,
    _production_runtime,
    _ProductionEmbedding,
    _settings,
    _store,
    _write,
)


def test_index_stamps_exact_source_record_without_changing_payload(project_root, project_tmp):
    store = _store(project_root, project_tmp)
    corpus = _corpus()
    _write(store, corpus)
    prepared = prepare_knowledge_index_build(
        store, _settings(project_tmp), max_records=64, evaluated_at=NOW
    )
    configured = labelled_store_reader()
    stamped = stamp_prepared_knowledge_index(
        prepared,
        configured,
        allow_cloud=False,
        owner_run_id="test-prepare",
        remaining_seconds=lambda: 30.0,
        cancelled=lambda: False,
    )
    assert stamped.transfer_reader_policy == fixture_store_policy()
    for raw, document in zip(prepared.documents, stamped.documents, strict=True):
        assert document.evidence_document == raw.evidence_document
        payload = json.loads(document.evidence_document)["transfer"]
        proof = document.candidate.store_transfer_proof
        assert proof.record_id == payload["transfer_policy_id"]
        assert proof.record_id != document.record_id
        for text in document.candidate.transfer_policy.allowed_properties:
            assert verify_store_transfer(proof, text, "allowed", stamped.transfer_reader_policy)
    assert all(
        record.payload_sha256 == knowledge_payload_sha256(record.payload) for record in corpus
    )
    assert len(configured.judge.calls) == 1


@pytest.mark.asyncio
async def test_interrupted_stamp_keeps_previous_active_store_and_reload_is_offline(
    project_root, project_tmp
):
    runtime = _production_runtime(project_root, project_tmp, max_read_records=64)
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=fixture_store_policy(),
        transfer_reader_factory=labelled_store_reader,
    )
    try:
        await service.start_index_build(actor_id="curator-1", idempotency_key="first")
        await service._build_task
        ready = await service.get_index_status()
        assert ready.state == "ready", ready.failure_code
        await service.activate_index(
            build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
        )
        prior = service._active.snapshot.descriptor.snapshot_id
        pointer = service._paths.active_manifest.read_bytes()

        class InterruptedReader:
            def stamp_store(self, *args, **kwargs):
                raise OSError("labelled interrupted stamp")

        service._transfer_reader_factory = InterruptedReader
        await service.start_index_build(actor_id="curator-1", idempotency_key="second")
        await service._build_task
        assert (await service.get_index_status()).state == "failed"
        assert service._active.snapshot.descriptor.snapshot_id == prior
        assert service._paths.active_manifest.read_bytes() == pointer
    finally:
        await service.close()

    # Loading uses policy identities/hashes only: this factory must never run.
    def no_reader():
        raise AssertionError("runtime/load model call")

    restored = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=fixture_store_policy(),
        transfer_reader_factory=no_reader,
    )
    assert restored._active.snapshot.descriptor.snapshot_id == prior
    await restored.close()
    changed = type(fixture_store_policy()).model_validate(
        {
            **fixture_store_policy().model_dump(),
            "reader_model_id": "different-model",
        }
    )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="re-stamp"):
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            transfer_reader_policy=changed,
            transfer_reader_factory=no_reader,
        )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="re-stamp"):
        ConcreteKnowledgeProductionService(
            store=store, runtime=runtime, embeddings=_ProductionEmbedding()
        )


def test_payload_digest_is_invariant_to_platform_json_order_and_set_order():
    from image_correction.knowledge_contracts import TransferPolicyPayload

    payload = next(
        record.payload for record in _corpus() if isinstance(record.payload, TransferPolicyPayload)
    )
    json_value = json.loads(canonical_json_bytes(payload.model_dump(mode="python")))
    reordered = dict(reversed(list(json_value.items())))
    assert knowledge_payload_sha256(
        TransferPolicyPayload.model_validate(reordered)
    ) == knowledge_payload_sha256(payload)
    assert canonical_json_bytes(json_value) == canonical_json_bytes(reordered)
