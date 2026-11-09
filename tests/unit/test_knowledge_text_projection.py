"""Knowledge index text projections (N076): allowlist, versioning and restore refusal."""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

import image_correction
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.knowledge_api import BundleFreezeRequest, RetrievalRequest
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    ConceptPayload,
    FacetState,
    FacetValue,
    KnowledgeRecord,
)
from image_correction.knowledge_index import (
    _FACETS_BY_GATE,
    KnowledgeIndexError,
    _semantic_text,
    build_and_activate_knowledge_index,
    finalize_knowledge_index_build,
    prepare_knowledge_index_build,
    stamp_prepared_knowledge_index,
)
from image_correction.knowledge_production import (
    ConcreteKnowledgeProductionService,
    KnowledgeProductionPaths,
    _PersistedSnapshot,
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import KnowledgeStore
from image_correction.knowledge_text_projection import (
    MAX_PROJECTION_CHARACTERS,
    SEMANTIC_FACET_NAMES,
    SEMANTIC_PREDICATE_FRAMES,
    TEXT_PROJECTIONS,
    AssertionTextFacts,
    TextProjectionError,
    semantic_text_v2,
)
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalError,
    RetrievalSnapshot,
    build_retrieval_snapshot,
)
from image_correction.references import (
    AssertionStatus,
    BindingDecision,
    ConceptKind,
    ReferenceAssertion,
    ReferenceConcept,
)
from image_correction.rights_classes import RightsClassUse
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_knowledge_index import (
    NOW,
    ExplicitEmbedding,
    _context,
    _corpus,
    _ledger,
    _production_runtime,
    _ProductionEmbedding,
    _record,
    _settings,
    _store,
    _wait_until_ready,
    _write,
)
from tests.unit.test_model_text_reader import ScriptedReader, reader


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


def test_projection_ids_are_the_three_selectable_forms() -> None:
    assert TEXT_PROJECTIONS == ("canonical_json_v1", "semantic_text_v2", "semantic_text_v3")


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


def test_predicate_allowlist_is_exactly_the_depiction_predicate() -> None:
    assert dict(SEMANTIC_PREDICATE_FRAMES) == {"depicts": "Depicts: "}


@pytest.mark.parametrize(
    "predicate",
    [
        "primary_color",
        "color",
        "source_locator",
        "license_id",
        "sha256",
        "count",
        "Depicts",
        "DEPICTS",
        "depicts ",
        " depicts",
        "depicts\u200b",
        "depict",
    ],
)
def test_only_the_named_predicate_reaches_the_text(predicate: str) -> None:
    text = semantic_text_v2(
        (
            _facts("Insignia", predicate=predicate, value="urn:official:insignia:2026"),
            _facts(None, predicate="depicts", value="Turtle Tower"),
        ),
        (),
    )
    assert text == "Insignia\nDepicts: Turtle Tower"


def test_a_record_with_only_unnamed_predicates_and_no_label_fails_closed() -> None:
    with pytest.raises(TextProjectionError, match="no indexable text"):
        semantic_text_v2((_facts(None, predicate="color", value="blue"),), ())


def test_structured_depiction_values_are_skipped() -> None:
    text = semantic_text_v2(
        (
            _facts("Insignia", predicate="depicts", value={"nested": "x"}),
            _facts(None, predicate="depicts", value=3),
        ),
        (),
    )
    assert text == "Insignia"


def test_facet_allowlist_equals_the_applicability_gate_vocabulary() -> None:
    gate_names = {name for names in _FACETS_BY_GATE.values() for name in names}
    assert gate_names == SEMANTIC_FACET_NAMES


@pytest.mark.parametrize(
    "name",
    ["source_url", "license_id", "asset_sha256", "Season", "season ", "locale\n", "x_season"],
)
def test_facets_outside_the_gate_vocabulary_are_omitted(name: str) -> None:
    text = semantic_text_v2(
        (_facts("Insignia"),),
        ((name, "https://cdn.example.org/ref/a.png"), ("season", "winter")),
    )
    assert text == "Insignia\nseason: winter"


def test_typed_projection_drops_free_named_facets_and_unnamed_predicates() -> None:
    applicability, assertions, by_id = _typed_inputs("t1", "Shoulder Board", ["alias"], "a" * 64)
    leaked = {
        "source_url": "https://cdn.example.org/ref/a.png",
        "license_id": "CC-BY-4.0",
        "asset_sha256": "b" * 64,
    }
    facets = {
        **applicability.facets,
        **{name: FacetValue(state=FacetState.KNOWN, value=value) for name, value in leaked.items()},
    }
    text = _semantic_text(
        applicability.model_copy(update={"facets": facets}),
        assertions,
        by_id,
        with_description=False,
    )
    for value in leaked.values():
        assert value not in text
    assert "source_url" not in text
    assert text.splitlines()[-1] == "season: winter"


def test_alias_spelling_is_a_total_order_independent_of_input_order() -> None:
    labels = ("Mug", "mug", "MUG", "Beaker", "beaker")
    expected = "Cup\nAlso known as: Beaker; MUG"
    for order in itertools.permutations(labels):
        assert semantic_text_v2((_facts("Cup", tuple(order)),), ()) == expected


def test_alias_spelling_ties_break_on_code_points_after_normalisation() -> None:
    composed, decomposed = "Caf\u00e9", "Cafe\u0301"
    one = semantic_text_v2((_facts("Cup", (composed, decomposed.lower())),), ())
    two = semantic_text_v2((_facts("Cup", (decomposed.lower(), composed)),), ())
    assert one == two == "Cup\nAlso known as: Caf\u00e9"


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
# Names that are not in the gate vocabulary, including near misses of an admitted name.
_FREE_NAME = st.one_of(
    _SENTINEL,
    st.sampled_from(["source_url", "license_id", "asset_sha256", "Season", "season ", "x_rank"]),
)
# Predicates that are not admitted, including near misses of ``depicts``.
_FREE_PREDICATE = st.one_of(
    _SENTINEL,
    st.sampled_from(["color", "source_locator", "Depicts", "depicts ", "sha256"]),
)
_CASES = st.lists(st.sampled_from(["lower", "upper", "title"]), min_size=1, max_size=4)


def _spell(word: str, cases: list[str]) -> list[str]:
    return [getattr(word, case)() for case in cases]


def _typed_inputs(
    tag: str,
    label: str,
    aliases: list[str],
    sha: str,
    *,
    free_facets: tuple[tuple[str, str], ...] = (),
    free_predicate: str | None = None,
) -> tuple[ApplicabilityPayload, tuple[AssertionPayload, ...], dict[str, KnowledgeRecord]]:
    concept = ConceptPayload(
        concept=ReferenceConcept(
            concept_id=f"concept-{tag}",
            version_id=f"concept-version-{tag}",
            kind=ConceptKind.INSIGNIA,
            preferred_label=label,
            labels={f"key-{tag}-{index}": alias for index, alias in enumerate(aliases)},
        )
    )

    def assertion(identity: str, predicate: str, value: str) -> AssertionPayload:
        return AssertionPayload(
            assertion=ReferenceAssertion(
                assertion_id=f"assertion-{identity}",
                subject_id=f"concept-{tag}",
                predicate=predicate,
                object_or_value=value,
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
                version_id=f"assertion-version-{identity}",
                sha256=sha,
                currentness_checked_at=NOW,
            )
        )

    assertions = [assertion(tag, "depicts", label)]
    if free_predicate is not None:
        assertions.append(
            assertion(f"{tag}-extra", free_predicate, f"https://example.invalid/{tag}/locator")
        )
    facets = {
        f"unstated_{tag}": FacetValue(state=FacetState.UNKNOWN),
        "season": FacetValue(state=FacetState.KNOWN, value="winter"),
        **{name: FacetValue(state=FacetState.KNOWN, value=value) for name, value in free_facets},
    }
    applicability = ApplicabilityPayload(
        applicability_id=f"applicability-{tag}", subject_id=f"asset-{tag}", facets=facets
    )
    record = _record(concept)
    return applicability, tuple(assertions), {record.record_id: record}


@given(
    first=_SENTINEL,
    second=_SENTINEL,
    label=_WORD,
    alias=_WORD,
    cases=_CASES,
    sha_seed=st.text(alphabet="0123456789abcdef", min_size=1, max_size=8),
    free_names=st.lists(_FREE_NAME, min_size=1, max_size=3, unique=True),
    free_predicate=_FREE_PREDICATE,
)
def test_ids_hashes_urls_and_label_keys_never_reach_the_semantic_text(
    first: str,
    second: str,
    label: str,
    alias: str,
    cases: list[str],
    sha_seed: str,
    free_names: list[str],
    free_predicate: str,
) -> None:
    """Property: the text is a function of labels, depiction value and gate facets only."""

    assume(alias != label)
    spellings = _spell(alias, cases)
    sha = (sha_seed * 64)[:64]
    texts = []
    for tag in (first, second):
        free_facets = tuple((name, f"https://example.invalid/{tag}/{name}") for name in free_names)
        applicability, assertions, by_id = _typed_inputs(
            tag, label, spellings, sha, free_facets=free_facets, free_predicate=free_predicate
        )
        # v3 without a concept description must equal v2 (R3-KB-IMPORT).
        text = _semantic_text(applicability, assertions, by_id, with_description=True)
        for forbidden in (tag, sha, "https://", "selector", "official", "curator", "reviewer"):
            assert forbidden not in text
        plain = _typed_inputs(tag, label, spellings[::-1], sha)
        assert text == _semantic_text(*plain, with_description=False)
        texts.append(text)
    assert texts[0] == texts[1]
    lines = texts[0].splitlines()
    assert lines[0] == label
    assert lines[1] == f"Also known as: {min(spellings)}"
    assert lines[-1] == "season: winter"
    assert len(lines) == 3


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
            transfer_reader=reader(ScriptedReader()),
            transfer_allow_cloud=False,
        )
        assert len(embedding.requests[0].texts) == 1
        texts[form] = embedding.requests[0].texts[0]
    legacy, semantic = texts["canonical_json_v1"], texts["semantic_text_v2"]
    # The fixture's `color` predicate is not an admitted predicate, so `color: blue` is absent.
    assert semantic == (
        "blue shoulder insignia\njurisdiction: VN\nrank: major\nseason: winter\nversion: 2026"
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
        _semantic_text(applicability, (structured,), records, with_description=False)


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
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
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
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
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
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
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
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="build-mismatch")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    await service.close()
    with pytest.raises(KnowledgeRuntimeConfigurationError) as refusal:
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=_runtime_with(project_root, project_tmp, configured),
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
            transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
            transfer_reader_factory=lambda: reader(ScriptedReader()),
        )
    message = str(refusal.value)
    assert f"built as {built}" in message
    assert f"text_projection is {configured}" in message
    assert "knowledge.index.snapshot_path" in message
    assert "POST /index/builds" in message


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
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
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
        skipped_rights_class=service._active.skipped_rights_class,
    )
    await service.close()
    document = json.loads(persisted.model_dump_json())
    assert document["contract_version"] == "knowledge-production-snapshot-v3"
    assert document["descriptor"]["text_projection"] == "canonical_json_v1"
    assert document["descriptor"]["lexical_form"] == "unicode61_v1"
    _PersistedSnapshot.model_validate(document)
    # The skip count is required (fail closed), never defaulted to zero.
    for invalid in ({}, {"skipped_rights_class": -1}):
        without = {k: v for k, v in document.items() if k != "skipped_rights_class"}
        with pytest.raises(ValueError):
            _PersistedSnapshot.model_validate(without | invalid)
    for older in ("knowledge-production-snapshot-v1", "knowledge-production-snapshot-v2"):
        with pytest.raises(ValueError):
            _PersistedSnapshot.model_validate({**document, "contract_version": older})
    for bound in ("text_projection", "lexical_form", "rights_class_uses_sha256"):
        legacy_descriptor = {
            **document,
            "descriptor": {k: v for k, v in document["descriptor"].items() if k != bound},
        }
        with pytest.raises(ValueError):
            _PersistedSnapshot.model_validate(legacy_descriptor)


async def _persist_active_snapshot(
    project_root: Path, project_tmp: Path, form: str
) -> tuple[KnowledgeStore, KnowledgeRuntimeSettings, Path]:
    runtime = _runtime_with(project_root, project_tmp, form)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key=f"persist-{form}")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    await service.close()
    pointer = KnowledgeProductionPaths.from_snapshot_path(
        runtime.retrieval.snapshot_path
    ).active_manifest
    return store, runtime, pointer


def _rewrite_manifest(pointer_path: Path, edit: Callable[[dict[str, Any]], None]) -> None:
    """Edit the persisted manifest and re-pin it, as an older writer would have left it."""

    pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    manifest_path = Path(pointer["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    edit(manifest)
    encoded = json.dumps(manifest).encode("utf-8")
    manifest_path.write_bytes(encoded)
    pointer["manifest_size_bytes"] = len(encoded)
    pointer["manifest_sha256"] = hashlib.sha256(encoded).hexdigest()
    pointer_path.write_text(json.dumps(pointer), encoding="utf-8")


@pytest.mark.asyncio
async def test_an_unrecognised_persisted_projection_is_reported_as_invalid_not_version_1(
    project_root: Path, project_tmp: Path
) -> None:
    store, runtime, pointer_path = await _persist_active_snapshot(
        project_root, project_tmp, "canonical_json_v1"
    )

    def corrupt(manifest: dict[str, Any]) -> None:
        manifest["descriptor"]["text_projection"] = "semantic_text_v9"

    _rewrite_manifest(pointer_path, corrupt)
    with pytest.raises(KnowledgeRuntimeConfigurationError) as refusal:
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
            transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
            transfer_reader_factory=lambda: reader(ScriptedReader()),
        )
    message = str(refusal.value)
    assert "unrecognised text_projection value" in message
    assert "older manifest version" not in message
    assert "POST /index/builds" in message


@pytest.mark.asyncio
async def test_a_persisted_v1_manifest_stops_startup_with_the_rebuild_step(
    project_root: Path, project_tmp: Path
) -> None:
    store, runtime, pointer_path = await _persist_active_snapshot(
        project_root, project_tmp, "canonical_json_v1"
    )

    def downgrade(manifest: dict[str, Any]) -> None:
        manifest["contract_version"] = "knowledge-production-snapshot-v1"
        del manifest["descriptor"]["text_projection"]

    _rewrite_manifest(pointer_path, downgrade)
    with pytest.raises(KnowledgeRuntimeConfigurationError) as refusal:
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
            transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
            transfer_reader_factory=lambda: reader(ScriptedReader()),
        )
    message = str(refusal.value)
    assert "an older manifest version" in message
    assert "knowledge.index.snapshot_path" in message
    assert "POST /index/builds" in message


@pytest.mark.asyncio
async def test_a_persisted_v2_manifest_stops_startup_with_the_rebuild_step(
    project_root: Path, project_tmp: Path
) -> None:
    # R3-KB-IMPORT: a v2 manifest has no lexical form or rights-class digest.
    store, runtime, pointer_path = await _persist_active_snapshot(
        project_root, project_tmp, "canonical_json_v1"
    )

    def downgrade(manifest: dict[str, Any]) -> None:
        manifest["contract_version"] = "knowledge-production-snapshot-v2"
        del manifest["descriptor"]["lexical_form"]
        del manifest["descriptor"]["rights_class_uses_sha256"]

    _rewrite_manifest(pointer_path, downgrade)
    with pytest.raises(KnowledgeRuntimeConfigurationError) as refusal:
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
            transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
            transfer_reader_factory=lambda: reader(ScriptedReader()),
        )
    message = str(refusal.value)
    assert "an older manifest version" in message
    assert "knowledge-production-snapshot-v3" in message
    assert "POST /index/builds" in message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("update", "expected"),
    [
        (
            {
                "lexical_form": "exact_folded_unicode_v2",
                "lexical_column_weights": {"exact": 2.0, "folded": 1.0},
            },
            "knowledge.index.lexical_form is exact_folded_unicode_v2",
        ),
        (
            {"rights_class_uses": {"rnd_noncommercial": frozenset()}},
            "knowledge.index.rights_class_uses differs",
        ),
    ],
)
async def test_a_changed_lexical_form_or_class_map_refuses_the_persisted_index(
    project_root: Path, project_tmp: Path, update: dict[str, object], expected: str
) -> None:
    store, runtime, _ = await _persist_active_snapshot(
        project_root, project_tmp, "canonical_json_v1"
    )
    changed = replace(runtime, retrieval=runtime.retrieval.model_copy(update=update))
    with pytest.raises(KnowledgeRuntimeConfigurationError) as refusal:
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=changed,
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
            transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
            transfer_reader_factory=lambda: reader(ScriptedReader()),
        )
    message = str(refusal.value)
    assert expected in message
    assert "POST /index/builds" in message


@pytest.mark.asyncio
async def test_a_corrupt_manifest_keeps_the_generic_restore_error(
    project_root: Path, project_tmp: Path
) -> None:
    store, runtime, pointer_path = await _persist_active_snapshot(
        project_root, project_tmp, "canonical_json_v1"
    )

    def corrupt(manifest: dict[str, Any]) -> None:
        manifest["descriptor"]["record_count"] = "many"

    _rewrite_manifest(pointer_path, corrupt)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="could not be restored"):
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
            transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
            transfer_reader_factory=lambda: reader(ScriptedReader()),
        )


@pytest.mark.asyncio
async def test_documented_rebuild_under_a_new_snapshot_path_starts_and_activates(
    project_root: Path, project_tmp: Path
) -> None:
    store, old_runtime, _ = await _persist_active_snapshot(
        project_root, project_tmp, "canonical_json_v1"
    )
    new_runtime = _runtime_with(project_root, project_tmp, "semantic_text_v2")
    new_path = old_runtime.retrieval.snapshot_path.with_name("semantic.sqlite3")
    new_runtime = replace(
        new_runtime,
        retrieval=new_runtime.retrieval.model_copy(update={"snapshot_path": new_path}),
    )
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=new_runtime,
        embeddings=embedding,
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
    )
    assert service._active is None
    await service.start_index_build(actor_id="curator-1", idempotency_key="rebuild-semantic")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    assert service._active is not None
    assert service._active.snapshot.descriptor.text_projection == "semantic_text_v2"
    assert not embedding.inputs[0][0].startswith("{")
    await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("form", TEXT_PROJECTIONS)
async def test_curator_bundle_freezes_under_both_text_forms(
    project_root: Path, project_tmp: Path, form: str
) -> None:
    runtime = _runtime_with(project_root, project_tmp, form)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
        transfer_reader_policy=reader(ScriptedReader()).store_policy(allow_cloud=False),
        transfer_reader_factory=lambda: reader(ScriptedReader()),
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key=f"build-{form}")
    ready = await _wait_until_ready(service)
    activated = await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    ledger = _ledger()
    requirement = ledger.requirements[0]
    request = RetrievalRequest(
        requirementId=requirement.id,
        query=requirement.text,
        language="en",
        domain="vietnamese_uniform",
        limit=2,
        ledger=ledger,
        applicabilityContext=_context(),
    )
    result = await service.retrieve(request)
    assert result.candidates[0].binding.decision is BindingDecision.ACCEPTED
    freeze = BundleFreezeRequest(
        mapping_version="curator-mapping-v1",
        retrieval_result=result,
        selected_record_ids=(result.candidates[0].record_id,),
        retrieval_request=request,
        ledger=ledger,
    )
    bundle = await service.freeze_bundle(freeze, actor_id="curator-1", idempotency_key="freeze")
    bundle.assert_integrity()
    assert bundle.status.value == "ready"
    assert bundle.snapshot_id == activated.active_revision
    await service.close()


def _aliased_corpus() -> tuple[KnowledgeRecord, ...]:
    labels = {
        "q1": "Shoulder Board",
        "q2": "shoulder board",
        "q3": "SHOULDER BOARD",
        "q4": "Epaulette",
        "q5": "epaulette",
    }
    records: list[KnowledgeRecord] = []
    for item in _corpus():
        if isinstance(item.payload, ConceptPayload):
            concept = item.payload.concept.model_copy(update={"labels": labels})
            item = _record(ConceptPayload(concept=concept))
        records.append(item)
    return tuple(records)


def _hash_seed_probe(project_root: str, work: str) -> None:
    """Child process: build the aliased corpus under semantic_text_v2 and print its identity."""

    directory = Path(work)
    store = _store(Path(project_root), directory)
    _write(store, _aliased_corpus())
    embedding = ExplicitEmbedding()
    built = build_and_activate_knowledge_index(
        store,
        _settings(directory).model_copy(update={"text_projection": "semantic_text_v2"}),
        embedding,
        max_records=32,
        evaluated_at=NOW,
        requirement_context_resolver=None,
        transfer_reader=reader(ScriptedReader()),
        transfer_allow_cloud=False,
    )
    descriptor = built.snapshot.descriptor
    print(
        json.dumps(
            {
                "origin": str(Path(image_correction.__file__).resolve()),
                "text": embedding.requests[0].texts[0],
                "snapshot_id": descriptor.snapshot_id,
                "records_sha256": descriptor.records_sha256,
                "database_sha256": descriptor.database_sha256,
            }
        )
    )


def test_same_store_gives_the_same_text_and_snapshot_under_every_hash_seed(
    project_root: Path, project_tmp: Path
) -> None:
    outputs: dict[str, dict[str, str]] = {}
    source_path = os.pathsep.join([(project_root / "src").as_posix(), project_root.as_posix()])
    for seed in ("0", "1", "2", "3", "4", "5"):
        work = project_tmp / f"seed-{seed}"
        work.mkdir()
        env = {
            **os.environ,
            "PYTHONHASHSEED": seed,
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": source_path,
        }
        done = subprocess.run(
            [
                sys.executable,
                "-X",
                "faulthandler",
                "-c",
                "import sys; from tests.unit.test_knowledge_text_projection import "
                "_hash_seed_probe; _hash_seed_probe(*sys.argv[1:])",
                project_root.as_posix(),
                work.as_posix(),
            ],
            cwd=project_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        assert done.returncode == 0, done.stderr[-2000:]
        outputs[seed] = json.loads(done.stdout.strip().splitlines()[-1])
    first = outputs["0"]
    # The child must import the worktree source, not another install of the package.
    assert Path(first.pop("origin")).is_relative_to((project_root / "src").resolve())
    for output in list(outputs.values())[1:]:
        output.pop("origin")
    assert first["text"].splitlines()[1] == "Also known as: Epaulette; SHOULDER BOARD"
    assert all(output == first for output in outputs.values())


def test_records_sha256_and_snapshot_id_bind_the_evidence_document(
    project_root: Path, project_tmp: Path
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    settings_ = _settings(project_tmp).model_copy(update={"text_projection": "semantic_text_v2"})
    built = build_and_activate_knowledge_index(
        store,
        settings_,
        ExplicitEmbedding(),
        max_records=32,
        evaluated_at=NOW,
        requirement_context_resolver=None,
        transfer_reader=reader(ScriptedReader()),
        transfer_allow_cloud=False,
    )
    original = built.snapshot
    record = original.records[0]
    changed = record.model_copy(update={"evidence_document": record.evidence_document + " "})
    assert changed.searchable_text == record.searchable_text
    assert changed.vector == record.vector
    rebuilt = build_retrieval_snapshot(settings_, (changed, *original.records[1:]))
    assert rebuilt.descriptor.records_sha256 != original.descriptor.records_sha256
    assert rebuilt.descriptor.snapshot_id != original.descriptor.snapshot_id
    forged = RetrievalSnapshot(
        descriptor=original.descriptor,
        records=(changed, *original.records[1:]),
        database_bytes=original.database_bytes,
    )
    with pytest.raises(HybridRetrievalError, match="record manifest"):
        HybridReferenceRetriever(settings_).activate(forged)


@pytest.mark.parametrize(
    ("prepared_as", "finalized_as"),
    [
        ("semantic_text_v2", "canonical_json_v1"),
        ("canonical_json_v1", "semantic_text_v2"),
    ],
)
def test_finalize_refuses_settings_of_another_projection_than_the_prepared_index(
    project_root: Path, project_tmp: Path, prepared_as: str, finalized_as: str
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    base = _settings(project_tmp)
    prepared = prepare_knowledge_index_build(
        store,
        base.model_copy(update={"text_projection": prepared_as}),
        max_records=32,
        evaluated_at=NOW,
    )
    prepared = stamp_prepared_knowledge_index(
        prepared,
        reader(ScriptedReader()),
        allow_cloud=False,
        owner_run_id="projection-fixture",
        remaining_seconds=lambda: 10.0,
        cancelled=lambda: False,
    )
    assert prepared.text_projection == prepared_as
    vectors = tuple((1.0, 0.0, 0.0) for _ in prepared.documents)
    with pytest.raises(KnowledgeIndexError, match="text projection does not match"):
        finalize_knowledge_index_build(
            prepared,
            base.model_copy(update={"text_projection": finalized_as}),
            vectors,
            requirement_context_resolver=None,
        )
    finalize_knowledge_index_build(
        prepared,
        base.model_copy(update={"text_projection": prepared_as}),
        vectors,
        requirement_context_resolver=None,
    )


def _dev_payload(project_root: Path) -> dict[str, object]:
    # These tests assemble the in-process knowledge runtime, which needs the managed embedding.
    return managed_knowledge_dev_payload(project_root)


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

    checked: dict[str, int] = {"canonical_json_v1": 0, "semantic_text_v3": 0}
    for path in sorted(tracked_configs(root, "*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        knowledge = raw.get("knowledge") if isinstance(raw, dict) else None
        index = knowledge.get("index") if isinstance(knowledge, dict) else None
        if isinstance(index, dict) and "lexical_backend" in index:
            # Decision 498 makes the permissive default (every use granted to one class) a
            # declaration only: it does not mark a profile that serves imported curator
            # knowledge, so it keeps v1. A restrictive grant is the 8 GB experiment profiles,
            # which serve imported knowledge whose description only semantic_text_v3 indexes.
            grants = index.get("rights_class_uses") or {}
            # T-VL-EMBED (PM ruling Q1): the committed permissive class lists every use except
            # ``image_index``, which only the image-channel overlay grants.
            permissive_uses = {
                member.value
                for member in RightsClassUse
                if member is not RightsClassUse.IMAGE_INDEX
            }
            permissive = bool(grants) and all(
                set(uses) == permissive_uses for uses in grants.values()
            )
            expected = "semantic_text_v3" if grants and not permissive else "canonical_json_v1"
            assert index["text_projection"] == expected, path.name
            checked[expected] += 1
    # The standalone embedding profiles (decision 364) carry no knowledge section, so they no
    # longer count; the floor is the number of full profiles that do.
    assert checked["canonical_json_v1"] >= 11
    assert checked["semantic_text_v3"] >= 2


# R3-KB-IMPORT: lexical form, column weights and the rights-class use map are profile values.


def _index_payload(payload: dict[str, object]) -> dict[str, object]:
    return cast(dict[str, dict[str, dict[str, object]]], payload["knowledge"])["index"]


def test_lexical_and_rights_class_overrides_reach_the_retrieval_settings(
    project_root: Path, project_tmp: Path
) -> None:
    payload = _dev_payload(project_root)
    _index_payload(payload).update(
        lexical_form="exact_folded_unicode_v2",
        lexical_column_weights={"exact": 3.0, "folded": 0.5},
        rights_class_uses={"lab_only": ["text_index", "local_vlm"], "rnd_noncommercial": []},
    )
    runtime = assemble_knowledge_runtime_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    )
    assert runtime.retrieval.lexical_form == "exact_folded_unicode_v2"
    assert runtime.retrieval.lexical_column_weights == {"exact": 3.0, "folded": 0.5}
    assert runtime.retrieval.rights_class_uses == {
        "lab_only": frozenset({RightsClassUse.TEXT_INDEX, RightsClassUse.LOCAL_VLM}),
        "rnd_noncommercial": frozenset(),
    }


@pytest.mark.parametrize("field", ["lexical_form", "lexical_column_weights", "rights_class_uses"])
def test_config_refuses_a_missing_lexical_or_rights_class_field(
    project_root: Path, field: str
) -> None:
    payload = _dev_payload(project_root)
    del _index_payload(payload)[field]
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "update",
    [
        {"lexical_form": "unicode61_v2"},
        {"lexical_form": None},
        {"lexical_column_weights": {"exact": 1.0, "folded": 1.0}},  # dev keeps unicode61_v1
        {"lexical_column_weights": {"exact": 0.0}},
        {"lexical_column_weights": {"exact": float("inf")}},
        {"lexical_column_weights": {}},
        {"lexical_form": "exact_folded_unicode_v2", "lexical_column_weights": {"exact": 1.0}},
        {"rights_class_uses": None},
        {"rights_class_uses": {"rnd_noncommercial": ["gemini"]}},
        {"rights_class_uses": {"rnd_noncommercial": ["publish", "publish"]}},
        {"rights_class_uses": {"Rnd Noncommercial": []}},
        {"rights_class_uses": {"rnd_noncommercial": "text_index"}},
    ],
)
def test_config_refuses_invalid_lexical_or_rights_class_values(
    project_root: Path, update: dict[str, object]
) -> None:
    payload = _dev_payload(project_root)
    _index_payload(payload).update(update)
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)
