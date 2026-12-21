"""Real index/persistence lifecycle with labelled text/embedding doubles (R-261, R-255)."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.knowledge_contracts import canonical_json_bytes, knowledge_payload_sha256
from image_correction.knowledge_index import (
    prepare_knowledge_index_build,
    stamp_prepared_knowledge_index,
)
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.model_text_contract import verify_store_transfer
from image_correction.requirement_runtime import configured_store_transfer_policy
from tests.support.store_transfer import fixture_store_policy, labelled_store_reader
from tests.unit.test_claude_window_escalation import ESCALATION_LIMITS, NAMED_755_ZERO, SOURCE
from tests.unit.test_knowledge_index import (
    NOW,
    _corpus,
    _production_runtime,
    _ProductionEmbedding,
    _settings,
    _store,
    _write,
)
from tests.unit.test_store_transfer_verification_only import verification_only_payload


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


def test_migrated_649_reader_can_use_store_stamped_before_cutover(project_root, project_tmp):
    from image_correction.claude_call_ledger import ClaudeCallLedger, store_transfer_window_check
    from image_correction.config import (
        ImageReaderSettings,
        ResolvedRuntimeSettings,
        RuntimeSettings,
    )
    from image_correction.model_text_reader import ModelTextReader
    from image_correction.reader_judges import configured_reader_identity
    from image_correction.requirement_runtime import (
        configured_store_transfer_policy,
        configured_store_transfer_reader,
    )
    from tests.support.store_transfer import LabelledStoreReader
    from tests.unit.claude_fixtures import legacy_budget_sha, paths, reserve_evaluation
    from tests.unit.test_demo_overlay_655 import _composed

    project_paths = paths(project_tmp)
    raw = _composed("r3-gen-8gb")
    ledger_raw = raw["claude"]["ledger"]
    ledger_raw.pop(ESCALATION_LIMITS, None)
    ledger_raw.pop(SOURCE, None)
    # The pre-cutover profile predates the decision-687 raise: its base ceilings, no record.
    ledger_raw["role_limits"] = ledger_raw.pop("role_ceiling_raise")["base"]["role_limits"]
    old = RuntimeSettings.model_validate(raw)
    assert old.claude is not None and old.knowledge is not None
    assert old.claude.ledger.reader_window == "store-transfer-649"
    old_resolved = ResolvedRuntimeSettings(old, project_paths, {}, {}, {})
    old_ledger = ClaudeCallLedger(project_paths, old.claude.ledger)
    transfer = old.knowledge.index.transfer_reader
    reader_settings = ImageReaderSettings.model_validate(
        {**transfer.model_dump(exclude={"max_envelope_bytes"}), "max_unbound_rereads": 0}
    )
    identity = configured_reader_identity(old_resolved, reader_settings)
    labelled = LabelledStoreReader()

    def index_reader(**kwargs):
        slot = reserve_evaluation(old_ledger, "index-reader", "reader")
        old_ledger.dispatch(slot)
        old_ledger.settle(slot, "succeeded")
        return replace(
            labelled(**kwargs), model=identity.model_id, model_identity=identity.model_id
        )

    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    prepared = prepare_knowledge_index_build(
        store, _settings(project_tmp), max_records=64, evaluated_at=NOW
    )
    stamped = stamp_prepared_knowledge_index(
        prepared,
        ModelTextReader(reader_settings, identity, index_reader, transfer.max_envelope_bytes),
        allow_cloud=True,
        owner_run_id="test-649-index",
        remaining_seconds=lambda: 30.0,
        cancelled=lambda: False,
    )
    ledger_raw[ESCALATION_LIMITS] = {"merged_vlm": 6, "sam_concept": 4, **NAMED_755_ZERO}
    ledger_raw[SOURCE] = legacy_budget_sha(ledger_raw)
    consumer = RuntimeSettings.model_validate(raw)
    assert consumer.claude is not None
    resolved = ResolvedRuntimeSettings(consumer, project_paths, {}, {}, {})
    new_ledger = ClaudeCallLedger(project_paths, consumer.claude.ledger)
    configured = configured_store_transfer_reader(resolved)
    check = store_transfer_window_check(resolved)
    assert check is not None
    check()
    expected = configured_store_transfer_policy(resolved, index=False)
    assert expected is not None and expected == stamped.transfer_reader_policy
    assert configured.store_policy(allow_cloud=True) == expected
    for item in stamped.documents:
        proof = item.candidate.store_transfer_proof
        for phrase in item.candidate.transfer_policy.allowed_properties:
            assert verify_store_transfer(proof, phrase, "allowed", expected)
    slot = reserve_evaluation(new_ledger, "consumer-reader", "reader")
    new_ledger.dispatch(slot)
    new_ledger.settle(slot, "succeeded")
    assert len(labelled.calls) == 1
    assert new_ledger.counts()["successful"] == 2
    assert new_ledger.call_limits("index-reader") is not None
    assert new_ledger.call_limits("consumer-reader") is not None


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

    verification_only = resolve_runtime_settings(
        RuntimeSettings.model_validate(verification_only_payload()), project_tmp
    )
    expected = configured_store_transfer_policy(verification_only, index=True)
    restored = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=expected,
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
        )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="re-stamp"):
        ConcreteKnowledgeProductionService(
            store=store, runtime=runtime, embeddings=_ProductionEmbedding()
        )

    # Keep the snapshot-wide policy and manifest identity valid to exercise each batch's binding.
    active_pointer = json.loads(pointer)
    manifest_path = Path(active_pointer["manifest_path"])
    manifest = json.loads(manifest_path.read_bytes())
    batches = manifest["records"][0]["candidate"]["store_transfer_proof"]["batches"]
    batches[0]["policy"]["reader_model_id"] = "different-model"
    manifest_bytes = canonical_json_bytes(manifest)
    manifest_path.write_bytes(manifest_bytes)
    active_pointer["manifest_size_bytes"] = len(manifest_bytes)
    active_pointer["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    service._paths.active_manifest.write_bytes(canonical_json_bytes(active_pointer))
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="re-stamp"):
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            transfer_reader_policy=expected,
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
