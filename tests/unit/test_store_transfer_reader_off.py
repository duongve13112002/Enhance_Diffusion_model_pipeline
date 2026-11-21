"""Store transfer receipts with the reader ``off`` (every committed profile; R-261, R-255).

With no configured reader there is no expected policy, so no receipt can be current. A
phrase-bearing entry becomes the named drop ``dropped_unsafe_transfer_text`` (shown in the run
record and the S25 preflight) instead of an error. Every validated entry is phrase-bearing:
``TransferPolicy`` refuses to remove the standard prohibited set. All reader answers here are
labelled doubles, never live evidence.
"""

from dataclasses import replace

import pytest

from image_correction.generation_references import allocate_generation_references
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.references import STANDARD_PROHIBITED_TRANSFERS, TransferPolicy
from tests.unit.auto_reference_doubles import Ref, build_bundle, plan_double
from tests.unit.generation_retrieval_doubles import (
    built_bundle,
    by_record,
    keywords_for,
    material_for,
)
from tests.unit.test_auto_references import (
    ATTRIBUTE,
    ENTITIES,
    _allocate,
    _covered,
    _evidence,
    _material,
    _outcomes,
)
from tests.unit.test_knowledge_index import (
    NOW,
    _corpus,
    _production_runtime,
    _ProductionEmbedding,
    _store,
    _write,
)


def _generation(**kwargs):
    specs = [("q1", "hat", [Ref("a")])]
    return allocate_generation_references(
        material_for(built_bundle(specs), keywords_for(specs)),
        total_reference_limit=8,
        generator_max_reference_images=8,
        per_keyword_max_references=2,
        cloud_route=False,
        horizon=NOW,
        **kwargs,
    )


def test_every_validated_transfer_policy_carries_phrases():
    # Premise of the named drop: no entry is "phrase-free", so a reader-off profile cannot
    # certify any store entry and must record the drop rather than keep or raise.
    assert STANDARD_PROHIBITED_TRANSFERS
    with pytest.raises(ValueError, match="standard prohibited transfer groups"):
        TransferPolicy(prohibited_properties=frozenset())


def test_edit_reader_off_records_the_named_drop_instead_of_raising():
    built = build_bundle([("req-hat", "hat", [Ref("hat")])])
    edits = [("edit-hat", ATTRIBUTE, ["req-hat"])]
    material = _material(_evidence(_covered(edits, ["req-hat"], built), built=built), built)
    result = _allocate(material, plan_double(ENTITIES, edits), transfer_reader_policy=None)
    assert _outcomes(result) == {"hat": "dropped_unsafe_transfer_text"}
    assert result.bindings == ()


def test_generation_reader_off_records_the_named_drop_instead_of_raising():
    result = _generation(transfer_reader_policy=None)
    assert result.references == ()
    assert set(by_record(result).values()) == {"dropped_unsafe_transfer_text"}
    assert "reference_transfer_unsafe" in result.cap_reasons


def test_a_configured_policy_still_certifies_by_the_exact_receipt_rule():
    from tests.support.store_transfer import fixture_store_policy

    result = _generation(transfer_reader_policy=fixture_store_policy())
    assert set(by_record(result).values()) == {"sent"} and result.references


def test_a_stale_policy_is_still_a_setup_error_not_a_drop():
    from image_correction.model_text_contract import StoreTransferSetupError
    from tests.support.store_transfer import fixture_store_policy

    stale = fixture_store_policy().model_copy(update={"reader_model_id": "another-model"})
    with pytest.raises(StoreTransferSetupError, match="re-stamp"):
        _generation(transfer_reader_policy=stale)


def test_preflight_refuses_a_run_whose_reader_off_profile_dropped_references(project_tmp):
    from tests.unit.test_r3_e2e_preflight import (
        ASSET_A,
        ASSET_B,
        AUTO_PROFILE,
        codes,
        make_tree,
        run,
        trimmed,
    )

    job, terminal = trimmed([ASSET_A], [(ASSET_B, "dropped_unsafe_transfer_text")])
    job_dir = make_tree(project_tmp, job, terminal)
    off = replace(AUTO_PROFILE, transfer_reader_mode="off")
    judge = replace(AUTO_PROFILE, transfer_reader_mode="judge")
    assert ("references", "references_transfer_reader_off") in codes(run(job_dir, profile=off))
    # A judged reader dropping one entry is a per-phrase receipt result, not this refusal.
    assert ("references", "references_transfer_reader_off") not in codes(
        run(job_dir, profile=judge)
    )


@pytest.mark.asyncio
async def test_service_build_without_a_reader_is_refused_with_its_named_code(
    project_root, project_tmp
):
    from image_correction.knowledge_api import KnowledgeApiError

    runtime = _production_runtime(project_root, project_tmp, max_read_records=64)
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        with pytest.raises(KnowledgeApiError) as refused:
            await service.start_index_build(actor_id="curator-1", idempotency_key="reader-off")
        assert refused.value.code == "store_transfer_reader_off_or_missing"
    finally:
        await service.close()
