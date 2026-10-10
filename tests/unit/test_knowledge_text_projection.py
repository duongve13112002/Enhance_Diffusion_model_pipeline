"""Knowledge index text projections (N076): allowlist, versioning and restore refusal."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    ConceptPayload,
    FacetState,
    FacetValue,
    KnowledgeRecord,
)
from image_correction.knowledge_index import (
    KnowledgeIndexError,
    _semantic_text,
    build_and_activate_knowledge_index,
)
from image_correction.knowledge_production import (
    ConcreteKnowledgeProductionService,
    _PersistedSnapshot,
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore
from image_correction.knowledge_text_projection import (
    MAX_PROJECTION_CHARACTERS,
    TEXT_PROJECTIONS,
    AssertionTextFacts,
    TextProjectionError,
    semantic_text_v2,
)
from image_correction.references import (
    AssertionStatus,
    ConceptKind,
    ReferenceAssertion,
    ReferenceConcept,
)
from tests.unit.test_knowledge_index import (
    NOW,
    ExplicitEmbedding,
    _corpus,
    _production_runtime,
    _ProductionEmbedding,
    _record,
    _settings,
    _store,
    _wait_until_ready,
    _write,
)


def _facts(
    label: str | None,
    labels: tuple[str, ...] = (),
    predicate: str = "depicts",
    value: object = None,
) -> AssertionTextFacts:
    return AssertionTextFacts(
        preferred_label=label,
        label_values=labels,
        predicate=predicate,
        object_or_value=value,
    )


def test_projection_ids_are_the_two_selectable_forms() -> None:
    assert TEXT_PROJECTIONS == ("canonical_json_v1", "semantic_text_v2")


def test_semantic_text_golden_order_dedupe_and_frames() -> None:
    text = semantic_text_v2(
        (
            _facts(
                "Basenji dog",
                ("basenji  DOG", "Congo dog", "Barkless dog"),
                value="Basenji dog",
            ),
        ),
        (("season", "winter"), ("jurisdiction", "VN")),
    )
    assert text == (
        "Basenji dog\nAlso known as: Barkless dog; Congo dog\njurisdiction: VN\nseason: winter"
    )


def test_depicts_line_appears_only_when_it_adds_words() -> None:
    new_words = semantic_text_v2((_facts("Hoan Kiem", value="Turtle Tower"),), ())
    assert new_words == "Hoan Kiem\nDepicts: Turtle Tower"
    assert semantic_text_v2((_facts("Hoan Kiem", value="hoan  KIEM"),), ()) == "Hoan Kiem"


def test_other_predicates_render_strings_only_and_structured_values_are_skipped() -> None:
    text = semantic_text_v2(
        (
            _facts("Insignia", predicate="primary_color", value="blue"),
            _facts(None, predicate="count", value=3),
            _facts(None, predicate="shape", value={"nested": "x"}),
        ),
        (),
    )
    assert text == "Insignia\nprimary color: blue"


def test_whitespace_and_newlines_inside_values_cannot_forge_lines() -> None:
    text = semantic_text_v2((_facts("A\nsha256: deadbeef", value=None),), ())
    assert text == "A sha256: deadbeef"
    assert "\n" not in text


def test_empty_projection_fails_closed() -> None:
    with pytest.raises(TextProjectionError, match="no indexable text"):
        semantic_text_v2((_facts(None, value=5),), ())


def test_over_bound_projection_fails_and_is_never_truncated() -> None:
    at_bound = "x" * MAX_PROJECTION_CHARACTERS
    assert semantic_text_v2((_facts(at_bound),), ()) == at_bound
    with pytest.raises(TextProjectionError, match="character bound"):
        semantic_text_v2((_facts(at_bound + "y"),), ())


_SENTINEL = st.text(alphabet="0123456789abcdef", min_size=16, max_size=24).map(lambda v: f"sx{v}")
_WORD = st.text(alphabet="abcdefghij", min_size=3, max_size=8)


def _typed_inputs(
    tag: str,
    label: str,
    alias: str,
    sha: str,
) -> tuple[ApplicabilityPayload, tuple[AssertionPayload, ...], dict[str, KnowledgeRecord]]:
    concept = ConceptPayload(
        concept=ReferenceConcept(
            concept_id=f"concept-{tag}",
            version_id=f"concept-version-{tag}",
            kind=ConceptKind.INSIGNIA,
            preferred_label=label,
            labels={f"key-{tag}": alias},
        )
    )
    assertion = AssertionPayload(
        assertion=ReferenceAssertion(
            assertion_id=f"assertion-{tag}",
            subject_id=f"concept-{tag}",
            predicate="depicts",
            object_or_value=label,
            qualifiers={f"qualifier-{tag}": f"https://example.invalid/{tag}"},
            source_document_id=f"source-{tag}",
            selector=f"selector-{tag}",
            publisher_id=f"publisher-{tag}",
            authority_tier="official",
            extraction_activity_id=f"activity-{tag}",
            asserted_by=f"curator-{tag}",
            reviewed_by=f"reviewer-{tag}",
            reviewed_at=NOW,
            status=AssertionStatus.OFFICIAL,
            version_id=f"assertion-version-{tag}",
            sha256=sha,
            currentness_checked_at=NOW,
        )
    )
    applicability = ApplicabilityPayload(
        applicability_id=f"applicability-{tag}",
        subject_id=f"asset-{tag}",
        facets={
            f"unstated_{tag}": FacetValue(state=FacetState.UNKNOWN),
            "season": FacetValue(state=FacetState.KNOWN, value="winter"),
        },
    )
    record = _record(concept)
    return applicability, (assertion,), {record.record_id: record}


@settings(max_examples=40)
@given(
    first=_SENTINEL,
    second=_SENTINEL,
    label=_WORD,
    alias=_WORD,
    sha_seed=st.text(alphabet="0123456789abcdef", min_size=1, max_size=8),
)
def test_ids_hashes_urls_and_label_keys_never_reach_the_semantic_text(
    first: str, second: str, label: str, alias: str, sha_seed: str
) -> None:
    """Property: the text is a function of labels, depiction value and known facets only."""

    texts = []
    for tag in (first, second):
        sha = (sha_seed * 64)[:64]
        applicability, assertions, by_id = _typed_inputs(tag, label, alias, sha)
        text = _semantic_text(applicability, assertions, by_id)
        for forbidden in (tag, sha, "https://", "selector", "official", "curator", "reviewer"):
            assert forbidden not in text
        texts.append(text)
    assert texts[0] == texts[1]
    assert texts[0].splitlines()[0] == label
    assert texts[0].splitlines()[-1] == "season: winter"


def test_real_corpus_text_excludes_rights_source_asset_and_provenance_fields(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    texts: dict[str, str] = {}
    for form in TEXT_PROJECTIONS:
        embedding = ExplicitEmbedding()
        settings_ = _settings(project_tmp).model_copy(update={"text_projection": form})
        build_and_activate_knowledge_index(
            store,
            settings_,
            embedding,
            max_records=32,
            evaluated_at=NOW,
            requirement_context_resolver=None,
        )
        assert len(embedding.requests[0].texts) == 1
        texts[form] = embedding.requests[0].texts[0]
    legacy, semantic = texts["canonical_json_v1"], texts["semantic_text_v2"]
    assert semantic == (
        "blue shoulder insignia\ncolor: blue\njurisdiction: VN\nrank: major\n"
        "season: winter\nversion: 2026"
    )
    for leaked in (
        "asset-1",
        "assets/insignia.png",
        "urn:official:insignia:2026",
        "Official insignia standard",
        "Official publisher",
        "rights-1",
        "curator-1",
        "reviewer-1",
        "manual source review",
        "a" * 64,
        "geometry",
        "active",
    ):
        assert leaked not in semantic
    for carried in (
        "asset-1",
        "urn:official:insignia:2026",
        "Official insignia standard",
        "a" * 64,
    ):
        assert carried in legacy
    assert legacy.startswith("{")
    assert len(semantic) * 10 < len(legacy)


def test_semantic_form_with_no_indexable_text_refuses_with_an_index_error() -> None:
    records = {item.record_id: item for item in _corpus()}
    assertion = cast(AssertionPayload, records["assertion-1"].payload).assertion
    structured = AssertionPayload(
        assertion=assertion.model_copy(update={"subject_id": "asset-1", "object_or_value": 7})
    )
    applicability = cast(ApplicabilityPayload, records["applicability-1"].payload)
    applicability = applicability.model_copy(
        update={"facets": {"season": FacetValue(state=FacetState.UNKNOWN)}}
    )
    with pytest.raises(KnowledgeIndexError, match="no indexable text"):
        _semantic_text(applicability, (structured,), records)


def _runtime_with(project_root: Path, project_tmp: Path, form: str):
    base = _production_runtime(project_root, project_tmp)
    return replace(base, retrieval=base.retrieval.model_copy(update={"text_projection": form}))


@pytest.mark.asyncio
@pytest.mark.parametrize("form", TEXT_PROJECTIONS)
async def test_production_build_embeds_the_configured_form_and_restart_restores_it(
    project_root: Path, project_tmp: Path, form: str
) -> None:
    runtime = _runtime_with(project_root, project_tmp, form)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=embedding, now=lambda: NOW
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="build-form")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    document = embedding.inputs[0][0]
    assert document.startswith("{") == (form == "canonical_json_v1")
    assert service._active is not None
    assert service._active.snapshot.descriptor.text_projection == form
    await service.close()
    restored = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    assert restored._active is not None
    assert restored._active.snapshot.descriptor.text_projection == form
    await restored.close()


@pytest.mark.asyncio
async def test_build_refuses_an_evidence_document_over_the_embedding_input_bound(
    project_root: Path, project_tmp: Path
) -> None:
    runtime = _runtime_with(project_root, project_tmp, "semantic_text_v2")
    assert runtime.managed_embedding is not None
    runtime = replace(
        runtime,
        managed_embedding=runtime.managed_embedding.model_copy(
            update={"max_input_characters": 600}
        ),
    )
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=embedding, now=lambda: NOW
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="build-oversize")
    status = await _wait_until_ready(service)
    await service.close()
    assert status.state == "failed"
    assert embedding.inputs == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("built", "configured"),
    [
        ("canonical_json_v1", "semantic_text_v2"),
        ("semantic_text_v2", "canonical_json_v1"),
    ],
)
async def test_restart_refuses_an_index_built_under_another_projection(
    project_root: Path, project_tmp: Path, built: str, configured: str
) -> None:
    runtime = _runtime_with(project_root, project_tmp, built)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="build-mismatch")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    await service.close()
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="could not be restored"):
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=_runtime_with(project_root, project_tmp, configured),
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
        )


@pytest.mark.asyncio
async def test_a_v1_persisted_manifest_is_refused_not_migrated(
    project_root: Path, project_tmp: Path
) -> None:
    runtime = _runtime_with(project_root, project_tmp, "canonical_json_v1")
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="build-v1")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    assert service._active is not None
    persisted = _PersistedSnapshot(
        descriptor=service._active.snapshot.descriptor,
        records=service._active.snapshot.records,
        evidence={},
        embedding_identity=None,
    )
    await service.close()
    document = json.loads(persisted.model_dump_json())
    assert document["contract_version"] == "knowledge-production-snapshot-v2"
    assert document["descriptor"]["text_projection"] == "canonical_json_v1"
    _PersistedSnapshot.model_validate(document)
    legacy_version = {**document, "contract_version": "knowledge-production-snapshot-v1"}
    with pytest.raises(ValueError):
        _PersistedSnapshot.model_validate(legacy_version)
    legacy_descriptor = {
        **document,
        "descriptor": {k: v for k, v in document["descriptor"].items() if k != "text_projection"},
    }
    with pytest.raises(ValueError):
        _PersistedSnapshot.model_validate(legacy_descriptor)


def _dev_payload(project_root: Path) -> dict[str, object]:
    return load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )


def test_committed_dev_profile_names_the_current_form(project_root: Path) -> None:
    knowledge = cast(dict[str, object], _dev_payload(project_root)["knowledge"])
    index = cast(dict[str, object], knowledge["index"])
    assert index["text_projection"] == "canonical_json_v1"


def test_config_override_reaches_the_retrieval_settings(
    project_root: Path, project_tmp: Path
) -> None:
    payload = _dev_payload(project_root)
    cast(dict[str, dict[str, object]], payload["knowledge"])["index"]["text_projection"] = (
        "semantic_text_v2"
    )
    runtime = assemble_knowledge_runtime_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    )
    assert runtime.retrieval.text_projection == "semantic_text_v2"


@pytest.mark.parametrize("value", ["markdown_v1", "", None, "Semantic_Text_V2"])
def test_config_refuses_an_unknown_projection(project_root: Path, value: object) -> None:
    payload = _dev_payload(project_root)
    cast(dict[str, dict[str, object]], payload["knowledge"])["index"]["text_projection"] = value
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_config_refuses_a_missing_projection_instead_of_defaulting(project_root: Path) -> None:
    payload = _dev_payload(project_root)
    del cast(dict[str, dict[str, object]], payload["knowledge"])["index"]["text_projection"]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_every_committed_profile_with_a_knowledge_index_names_the_projection() -> None:
    root = Path(__file__).resolve().parents[2]
    import yaml

    checked = 0
    for path in sorted((root / "configs").rglob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        knowledge = raw.get("knowledge") if isinstance(raw, dict) else None
        index = knowledge.get("index") if isinstance(knowledge, dict) else None
        if isinstance(index, dict) and "lexical_backend" in index:
            assert index["text_projection"] == "canonical_json_v1", path.name
            checked += 1
    assert checked >= 16
