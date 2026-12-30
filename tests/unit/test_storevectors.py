"""R-206, R-258 and R-261 picture selection with labelled CPU embeddings."""

from __future__ import annotations

import asyncio
import hashlib
import math
import ntpath
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier, Event
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_pool_binding import PoolBindingRegistry
from image_correction.config import ConfigurationError, load_profile_yaml, load_runtime_settings
from image_correction.embedding_families import (
    QWEN3_VL_EMBEDDING_FAMILY,
    QWEN3_VL_EMBEDDING_MODEL,
    EmbeddingRunIdentity,
    qwen3_vl_image_preprocessing,
    qwen3_vl_prompt_identity,
)
from image_correction.image_vector_cache import (
    ImageVectorCache,
    ImageVectorSettings,
    resolve_cache_directory,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    KnowledgeLifecycleState,
    KnowledgePayload,
    KnowledgeRecord,
    RightsPolicyPayload,
)
from image_correction.knowledge_import import ValidatedAsset, ValidatedKnowledgeImport
from image_correction.knowledge_index import KnowledgeIndexError, concept_assertion_fields
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.reference_representatives import (
    ReferenceSelectionSettings,
    RepresentativePicture,
    select_representatives,
)
from image_correction.references import RightsAction, RightsDecision
from image_correction.rights_classes import RightsClassUse
from tests.unit import test_auto_bundle_v3_service as route
from tests.unit import test_embedding_role_header as wire
from tests.unit import test_image_channel_production as channel_fixture
from tests.unit import test_knowledge_auto_bundle_service as service
from tests.unit import test_knowledge_index as index_fixture


def _vector_settings(**overrides: object) -> ImageVectorSettings:
    return ImageVectorSettings.model_validate(
        {
            "max_new_images_per_build": 4,
            "image_max_soft_tokens": 560,
            "max_image_bytes": 4096,
            "max_image_pixels": 32,
            "allowed_media_types": ["image/png"],
            "cache_directory": "vectors",
            **overrides,
        }
    )


def _selection(count: int = 2, threshold: float = 0.95) -> ReferenceSelectionSettings:
    return ReferenceSelectionSettings(
        representatives_per_concept=count,
        near_duplicate_cosine=threshold,
        max_pictures_per_concept=count,
        order_policy=("fewest_unrequested", "most_requested", "keyword_score"),
    )


@given(
    st.lists(st.tuples(st.integers(0, 15), st.integers(0, 3)), min_size=1, max_size=28),
    st.integers(1, 9),
    st.sampled_from([0.5, 0.8, 0.95, 1.0]),
    st.data(),
)
def test_representatives_properties(
    items: list[tuple[int, int]], count: int, threshold: float, data: st.DataObject
) -> None:
    pictures = []
    vectors = {}
    groups = [("a",), ("a", "b"), ("a", "c"), ("a", "b", "c")]
    for index, (angle, group) in enumerate(items):
        sha = f"{index:064x}"
        radians = (angle + 0.1) * 0.39
        pictures.append(
            RepresentativePicture(
                record_id=f"picture-{index:02}",
                picture_sha256=sha,
                concept_ids=groups[group],
            )
        )
        vectors[sha] = (math.cos(radians), math.sin(radians))
    settings = _selection(count, threshold)
    result = select_representatives(pictures, vectors, settings)
    assert result == select_representatives(data.draw(st.permutations(pictures)), vectors, settings)
    by_id = {picture.record_id: picture for picture in pictures}
    for concept, choices in result.items():
        assert 0 < len(choices) <= count
        assert len(set(choices)) == len(choices)
        if any(picture.concept_ids == (concept,) for picture in pictures):
            assert by_id[choices[0]].concept_ids == (concept,)
        for index, left in enumerate(choices):
            for right in choices[index + 1 :]:
                u, v = vectors[by_id[left].picture_sha256], vectors[by_id[right].picture_sha256]
                assert items[int(left[-2:])][0] != items[int(right[-2:])][0]
                assert sum(x * y for x, y in zip(u, v, strict=True)) < threshold


def test_group_order_tie_break_and_threshold() -> None:
    pictures = [
        RepresentativePicture(record_id=key, picture_sha256=f"{i:064x}", concept_ids=group)
        for i, (key, group) in enumerate(
            [
                ("solo-a", ("a",)),
                ("solo-b", ("a",)),
                ("shared-ab", ("a", "b")),
                ("shared-ac", ("a", "c")),
            ]
        )
    ]
    vectors = {
        item.picture_sha256: vector
        for item, vector in zip(
            pictures, [(1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0)], strict=True
        )
    }
    assert select_representatives(pictures, vectors, _selection(4))["a"] == (
        "solo-a",
        "shared-ab",
        "shared-ac",
        "solo-b",
    )
    assert select_representatives(pictures, vectors, _selection(2))["a"] == ("solo-a", "shared-ab")
    assert select_representatives(pictures, vectors, _selection(4, 0.0))["a"] == (
        "solo-a",
        "solo-b",
    )


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("max_new_images_per_build", 0),
        ("image_max_soft_tokens", 0),
        ("max_image_bytes", -1),
        ("max_image_pixels", True),
        ("allowed_media_types", ["image/gif"]),
        ("cache_directory", " "),
    ],
)
def test_vector_settings_require_and_validate_each_key(key: str, bad: object) -> None:
    settings = _vector_settings().model_dump()
    with pytest.raises(ValidationError):
        ImageVectorSettings.model_validate({**settings, key: bad})
    del settings[key]
    with pytest.raises(ValidationError):
        ImageVectorSettings.model_validate(settings)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("representatives_per_concept", 0),
        ("near_duplicate_cosine", float("nan")),
        ("max_pictures_per_concept", 0),
        ("max_pictures_per_concept", 3),
        ("max_pictures_per_concept", True),
        ("order_policy", []),
        ("order_policy", ["most_requested", "most_requested"]),
        ("order_policy", ["unknown"]),
    ],
)
def test_selection_settings_require_and_validate_each_key(key: str, bad: object) -> None:
    settings = _selection().model_dump()
    with pytest.raises(ValidationError):
        ReferenceSelectionSettings.model_validate({**settings, key: bad})
    del settings[key]
    with pytest.raises(ValidationError):
        ReferenceSelectionSettings.model_validate(settings)


def test_reference_selection_requires_image_vectors(project_root: Path) -> None:
    path = "configs/services/knowledge.example.yaml"
    profile = load_profile_yaml((project_root / path).read_text(encoding="utf-8"))
    section = profile["knowledge"]
    section["reference_selection"] = _selection().model_dump(mode="json")
    with pytest.raises(ConfigurationError, match="reference_selection needs image_vectors"):
        load_runtime_settings(path, project_root, encoded=yaml.safe_dump(profile).encode())
    section["image_vectors"] = _vector_settings().model_dump(mode="json")
    resolved = load_runtime_settings(path, project_root, encoded=yaml.safe_dump(profile).encode())
    assert resolved.settings.knowledge is not None
    assert resolved.settings.knowledge.image_vectors == _vector_settings()
    assert resolved.settings.knowledge.reference_selection == _selection()


def test_reference_selection_refuses_the_v3_concept_retrieval_route(project_root: Path) -> None:
    path = "configs/services/knowledge.example.yaml"
    profile = load_profile_yaml((project_root / path).read_text(encoding="utf-8"))
    overlay = load_profile_yaml(
        (project_root / "configs/overlays/concept-retrieval.example.yaml").read_text(
            encoding="utf-8"
        )
    )
    profile["knowledge"].update(
        reference_selection=_selection().model_dump(mode="json"),
        image_vectors=_vector_settings().model_dump(mode="json"),
        concept_retrieval=overlay["knowledge"]["concept_retrieval"],
    )
    with pytest.raises(ConfigurationError, match="cannot be combined with concept-retrieval-v3"):
        load_runtime_settings(path, project_root, encoded=yaml.safe_dump(profile).encode())


def test_cache_concurrent_first_creation(project_tmp: Path) -> None:
    directory = project_tmp / "nested" / "vectors"
    barrier = Barrier(8, timeout=10)

    def write(index: int) -> tuple[float, ...] | None:
        cache = ImageVectorCache(
            directory, project_root=project_tmp, binding_sha256="a" * 64, dimensions=2
        )
        digest = f"{index:064x}"
        barrier.wait()
        cache.write(digest, (float(index), 1.0))
        return cache.read(digest)

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(write, range(8))) == [(float(index), 1.0) for index in range(8)]
    assert len(list(directory.iterdir())) == 8


@pytest.mark.skipif(os.name != "nt", reason="exercises CPython's Windows realpath fallback")
def test_cache_first_path_probe_can_overlap_another_writer(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = project_tmp / "nested" / "vectors"
    cache = ImageVectorCache(
        directory, project_root=project_tmp, binding_sha256="a" * 64, dimensions=2
    )
    first = "b" * 64
    second = "c" * 64
    target = directory / cache._key(first).hex()
    lookup_failed = Event()
    second_finished = Event()
    original = ntpath._getfinalpathname

    def lookup(path: str) -> str:
        try:
            return original(path)
        except OSError:
            if Path(path) == target and not lookup_failed.is_set():
                lookup_failed.set()
                assert second_finished.wait(timeout=10)
            raise

    monkeypatch.setattr(ntpath, "_getfinalpathname", lookup)
    with ThreadPoolExecutor(max_workers=1) as pool:
        writing = pool.submit(cache.write, first, (1.0, 0.0))
        try:
            assert lookup_failed.wait(timeout=10)
            cache.write(second, (0.0, 1.0))
        finally:
            second_finished.set()
        writing.result(timeout=10)
    assert cache.read(first) == (1.0, 0.0)
    assert cache.read(second) == (0.0, 1.0)


def test_cache_refuses_foreign_replayed_and_damaged_frames(project_tmp: Path) -> None:
    directory = resolve_cache_directory(project_tmp, "another-cache")
    assert directory == project_tmp / "another-cache"
    with pytest.raises(ValueError, match="escaped"):
        resolve_cache_directory(project_tmp, "../outside")
    with pytest.raises(ValueError, match="dedicated project directory"):
        resolve_cache_directory(project_tmp, ".secrets/vectors")
    cache = ImageVectorCache(
        directory, project_root=project_tmp, binding_sha256="a" * 64, dimensions=2
    )
    other = ImageVectorCache(
        directory, project_root=project_tmp, binding_sha256="b" * 64, dimensions=2
    )
    first, second = "1" * 64, "2" * 64
    cache.write(first, (1.0, 2.0))
    (original,) = directory.iterdir()
    assert cache.read(first) == (1.0, 2.0)
    assert other.read(first) is None
    cache.write(second, (2.0, 1.0))
    (second_entry,) = set(directory.iterdir()) - {original}
    second_entry.write_bytes(original.read_bytes())
    assert cache.read(second) is None
    original.write_bytes(original.read_bytes()[:-1] + b"\xff")
    assert cache.read(first) is None
    with pytest.raises(ValueError, match="non-finite or zero"):
        cache.write(first, (0.0, 0.0))


class _VisualEmbedding(channel_fixture._ImageEmbedding):
    """Labelled CPU double with distinct deterministic vectors and cancellable admission."""

    def __init__(self, *, gate: asyncio.Event | None = None, wrong_identity: bool = False) -> None:
        super().__init__(wrong_identity=wrong_identity)
        self.gate = gate
        self.entered = asyncio.Event()
        self.in_flight = 0
        self.closed = False
        self.soft_tokens = 560

    async def service_info(self) -> EmbeddingRunIdentity:
        return EmbeddingRunIdentity.model_validate(
            qwen3_vl_prompt_identity(
                instruction="Retrieve pictures relevant to the query.",
                dtype="bfloat16",
                max_length_tokens=8192,
                dimensions=128,
                modalities=("text", "image"),
                allow_tf32=False,
            ).as_dict()
        )

    async def image_preprocessing(self) -> dict[str, object]:
        return qwen3_vl_image_preprocessing(self.soft_tokens)

    async def embed(self, input_texts: tuple[str, ...], *, input_kind: str) -> Any:
        return replace(
            await super().embed(input_texts, input_kind=input_kind),
            model=QWEN3_VL_EMBEDDING_MODEL,
        )

    async def embed_images(self, images: Any, **options: Any) -> Any:
        self.in_flight += 1
        self.entered.set()
        try:
            if self.gate is not None:
                await self.gate.wait()
            result = await super().embed_images(images, **options)
            vectors = []
            for _, pixels in images:
                angle = hashlib.sha256(pixels).digest()[0] / 41
                vectors.append((math.cos(angle), math.sin(angle)) + (0.0,) * 126)
            return replace(result, model=QWEN3_VL_EMBEDDING_MODEL, vectors=tuple(vectors))
        finally:
            self.in_flight -= 1

    async def close(self) -> None:
        assert self.in_flight == 0
        self.closed = True
        await super().close()


def _revise(record: KnowledgeRecord, payload: KnowledgePayload, **options: Any) -> KnowledgeRecord:
    return index_fixture._record(
        payload,
        revision_number=record.revision_number + 1,
        revision_of=record.version_id,
        domain=record.domain,
        **options,
    )


def _write(env: Any, *records: KnowledgeRecord, image: ValidatedAsset | None = None) -> None:
    heads = {record.record_id: env.store.get_current(record.record_id) for record in records}
    env.store.import_validated(
        ValidatedKnowledgeImport(
            records=records,
            assets={} if image is None else {image.bundle_path: image},
            jsonl_sha256="0" * 64,
            archive_sha256=None,
        ),
        actor_id="curator-1",
        idempotency_key=f"fixture-{len(env.store.list_audit_events(64))}",
        expected_heads={
            key: None if value is None else value.version_id for key, value in heads.items()
        },
    )


def _add_shared_links(env: Any) -> None:
    assertion = env.store.get_current("assertion-1")
    asset = env.store.get_current("asset-1")
    concept = env.store.get_current("concept-1")
    rights = env.store.get_current("rights-1")
    assert isinstance(assertion.payload, AssertionPayload)
    assert isinstance(asset.payload, AssetPayload)
    assert isinstance(concept.payload, ConceptPayload)
    assert isinstance(rights.payload, RightsPolicyPayload)
    policy = rights.payload.rights_policy
    membership = dict(policy.permissions) | {RightsAction.INDEX_IMAGE: RightsDecision.GRANTED}
    first = assertion.payload.assertion.model_copy(
        update={
            "predicate": "depicts",
            "selector": "picture=shared&concept=first",
            "version_id": "assertion-reference-a2",
        }
    )
    second = first.model_copy(
        update={
            "assertion_id": "assertion-2",
            "version_id": "assertion-reference-b",
            "subject_id": "concept-2",
            "selector": "picture=shared&concept=second",
        }
    )
    _write(
        env,
        _revise(
            rights,
            RightsPolicyPayload(
                rights_policy=policy.model_copy(
                    update={"permissions": membership, "version_id": "rights-reference-v2"}
                )
            ),
        ),
        _revise(assertion, AssertionPayload(assertion=first)),
        index_fixture._record(
            ConceptPayload(
                concept=concept.payload.concept.model_copy(
                    update={
                        "concept_id": "concept-2",
                        "preferred_label": "Second concept",
                    }
                )
            )
        ),
        index_fixture._record(AssertionPayload(assertion=second)),
        _revise(
            asset,
            asset.payload.model_copy(
                update={
                    "asset": asset.payload.asset.model_copy(
                        update={
                            "assertion_ids": ("assertion-1", "assertion-2"),
                            "version_id": "asset-reference-v2",
                        }
                    ),
                }
            ),
        ),
    )


def _add_solo(env: Any, name: str, concept: int, color: tuple[int, int, int]) -> None:
    template = env.store.get_current("asset-1")
    assert isinstance(template.payload, AssetPayload)
    applicability = env.store.get_current(template.payload.applicability_id).payload
    transfer = env.store.get_current(template.payload.transfer_policy_id).payload
    pixels = service._png(color=color)
    packed = ValidatedAsset(
        bundle_path=f"assets/{name}.png",
        content_type="image/png",
        sha256=hashlib.sha256(pixels).hexdigest(),
        data=pixels,
    )
    asset = template.payload.asset.model_copy(
        update={
            "asset_id": name,
            "version_id": f"{name}-reference",
            "sha256": packed.sha256,
            "assertion_ids": (f"assertion-{concept}",),
        }
    )
    _write(
        env,
        index_fixture._record(
            template.payload.model_copy(
                update={
                    "asset": asset,
                    "applicability_id": f"applicability-{name}",
                    "transfer_policy_id": f"transfer-{name}",
                }
            )
        ),
        index_fixture._record(
            applicability.model_copy(
                update={"subject_id": name, "applicability_id": f"applicability-{name}"}
            )
        ),
        index_fixture._record(
            transfer.model_copy(
                update={"subject_id": name, "transfer_policy_id": f"transfer-{name}"}
            )
        ),
        image=packed,
    )


def _enable(env: Any, selection: ReferenceSelectionSettings | None = None, **options: Any) -> None:
    channel_fixture._external_runtime(env, None)
    runtime = env.service._runtime
    env.service._runtime = replace(
        runtime,
        external_embedding=wire._server_owned(
            family=QWEN3_VL_EMBEDDING_FAMILY,
            config=wire._header_config(model=QWEN3_VL_EMBEDDING_MODEL, dimensions=128),
            backend_revision="test-runtime-v1",
        ),
        retrieval=runtime.retrieval.model_copy(
            update={"embedding_model": QWEN3_VL_EMBEDDING_MODEL}
        ),
        image_vectors=_vector_settings(**options),
        reference_selection=selection,
    )


def _enable_catalogue(env: Any, **retrieval: Any) -> None:
    """Index semantic text, which the catalogue needs, with room for whole evidence documents."""
    runtime = env.service._runtime
    external = runtime.external_embedding
    config = external.config.model_copy(update={"max_input_characters": 100_000})
    env.service._runtime = replace(
        runtime,
        external_embedding=replace(external, config=config),
        retrieval=runtime.retrieval.model_copy(
            update={"text_projection": "semantic_text_v3", **retrieval}
        ),
    )


async def test_fixture_representatives_reuse_vectors_and_bind_the_picked_concept(
    project_root: Path,
    project_tmp: Path,
) -> None:
    embedding = _VisualEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _add_shared_links(env)
        _add_solo(env, "solo-1", 1, (250, 251, 100))
        _enable(
            env, _selection(threshold=1.0), cache_directory="alternate-cache", max_image_bytes=128
        )
        first = await service._activate(env.service, "first")
        assert len(embedding.image_calls) == 2
        assert all(call[1] == 128 for call in embedding.image_calls)
        assert len(tuple((project_tmp / "alternate-cache").iterdir())) == 2
        _add_solo(env, "solo-2", 2, (33, 114, 255))
        second = await service._activate(env.service, "second")
        assert second != first and len(embedding.image_calls) == 3
        projection = env.service._active.image_projection
        assert projection.representatives == {
            "concept-1": ("solo-1", "asset-1"),
            "concept-2": ("solo-2", "asset-1"),
        }
        assert env.service._load_active_snapshot().image_projection == projection
        registry = PoolBindingRegistry(max_entries=8, ttl_seconds=60.0)
        env.service._pool_bindings = registry
        registry.record(
            route.PRINCIPAL,
            route.POOL,
            route.binding(
                second,
                concepts={"concept-2": ("asset-1",)},
            ),
        )
        bundle = await route.freeze(env, route.keyword(concept_id="concept-2"))
        candidate = bundle.keywords[0].entries[0].candidate
        assert (candidate.source_assertion_id, candidate.selector) == (
            "assertion-2",
            "picture=shared&concept=second",
        )
        document = env.service._active.retriever.record_by_id(
            bundle.keywords[0].entries[0].record_id
        )
        with pytest.raises(KnowledgeIndexError, match="no assertion"):
            concept_assertion_fields(document, "concept-missing")
        env.service._runtime = replace(env.service._runtime, reference_selection=_selection(1))
        with pytest.raises(KnowledgeRuntimeConfigurationError, match="Rebuild"):
            env.service._load_active_snapshot()
        third = await service._activate(env.service, "new-selection")
        assert third != second and len(embedding.image_calls) == 3
        assert env.service._active.image_projection.representatives["concept-2"] == ("solo-2",)
        _enable(env, _selection(1), image_max_soft_tokens=768, cache_directory="alternate-cache")
        mismatch = await channel_fixture._build_status(env, "mismatched-tokens")
        assert mismatch.state == "failed" and len(embedding.image_calls) == 3
        embedding.soft_tokens = 768
        fourth = await service._activate(env.service, "matched-new-tokens")
        assert fourth != third and len(embedding.image_calls) == 6


@pytest.mark.parametrize("change", ["withdrawn", "revoked"])
async def test_withdrawal_or_lost_image_right_removes_pictures(
    project_root: Path,
    project_tmp: Path,
    change: str,
) -> None:
    embedding = _VisualEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _add_shared_links(env)
        _add_solo(env, "solo-2", 2, (33, 114, 255))
        _enable(env, _selection(threshold=1.0))
        await service._activate(env.service, "original")
        assert env.service._active.image_projection.representatives["concept-2"][0] == "solo-2"
        if change == "withdrawn":
            asset = env.store.get_current("solo-2")
            applicability = env.store.get_current(asset.payload.applicability_id)
            transfer = env.store.get_current(asset.payload.transfer_policy_id)
            _write(
                env,
                *(
                    _revise(record, record.payload, lifecycle=KnowledgeLifecycleState.WITHDRAWN)
                    for record in (asset, applicability, transfer)
                ),
            )
        else:
            rights = env.store.get_current("rights-1")
            policy = rights.payload.rights_policy
            denied = dict(policy.permissions) | {RightsAction.INDEX_IMAGE: RightsDecision.DENIED}
            _write(
                env,
                _revise(
                    rights,
                    RightsPolicyPayload(
                        rights_policy=policy.model_copy(
                            update={"permissions": denied, "version_id": "rights-reference-v3"}
                        ),
                    ),
                ),
            )
        await service._activate(env.service, "updated")
        representatives = env.service._active.image_projection.representatives
        assert representatives == (
            {"concept-1": ("asset-1",), "concept-2": ("asset-1",)} if change == "withdrawn" else {}
        )
        assert len(embedding.image_calls) == 2


@pytest.mark.parametrize("denied_by", ["right", "class", None])
async def test_an_image_right_without_a_text_right_is_never_a_representative(
    project_root: Path,
    project_tmp: Path,
    denied_by: str | None,
) -> None:
    """Review finding F1: such a picture entered the representatives and the catalogue refused."""
    embedding = _VisualEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _add_shared_links(env)
        _add_solo(env, "solo-2", 2, (33, 114, 255))
        shared = env.store.get_current("rights-1").payload.rights_policy
        permissions = dict(shared.permissions)
        if denied_by == "right":
            permissions[RightsAction.INDEX_TEXT] = RightsDecision.DENIED
        own = shared.model_copy(
            update={
                "policy_id": "rights-solo",
                "version_id": "rights-solo-reference",
                "permissions": permissions,
                "license_id": "rights-class:image_only" if denied_by == "class" else None,
            }
        )
        solo = env.store.get_current("solo-2")
        _write(
            env,
            index_fixture._record(RightsPolicyPayload(rights_policy=own)),
            _revise(
                solo,
                solo.payload.model_copy(
                    update={
                        "asset": solo.payload.asset.model_copy(
                            update={
                                "rights_policy_id": "rights-solo",
                                "version_id": "solo-2-reference-v2",
                            }
                        )
                    }
                ),
            ),
        )
        _enable(env, _selection(threshold=1.0))
        uses = {"image_only": frozenset({RightsClassUse.IMAGE_INDEX})}
        _enable_catalogue(env, rights_class_uses=uses)
        await service._activate(env.service, "first")

        projection = env.service._active.image_projection
        expected = ("asset-1",) if denied_by else ("solo-2", "asset-1")
        assert projection.representatives == {"concept-1": ("asset-1",), "concept-2": expected}
        assert ("solo-2" in {item.record_id for item in projection.pictures}) is not bool(denied_by)
        assert len(embedding.image_calls) == (1 if denied_by else 2)
        catalogue = await env.service.load_concept_catalogue(await env.service.catalogue_key())
        assert {
            item.concept_id: item.representative_asset_ids for item in catalogue.concepts
        } == projection.representatives


async def test_a_picture_withdrawn_after_the_build_keeps_the_catalogue(
    project_root: Path,
    project_tmp: Path,
) -> None:
    """Review note N1 on the live projection: no rebuild is needed to keep the other concepts."""
    async with service._service(
        project_root, project_tmp, embedding=_VisualEmbedding(), activate=False
    ) as env:
        _add_shared_links(env)
        _add_solo(env, "solo-2", 2, (33, 114, 255))
        _enable(env, _selection(threshold=1.0))
        _enable_catalogue(env)
        await service._activate(env.service, "original")
        asset = env.store.get_current("solo-2")
        related = (asset.payload.applicability_id, asset.payload.transfer_policy_id)
        _write(
            env,
            *(
                _revise(record, record.payload, lifecycle=KnowledgeLifecycleState.WITHDRAWN)
                for record in (asset, *(env.store.get_current(item) for item in related))
            ),
        )
        assert "solo-2" in env.service._active.image_projection.representatives["concept-2"]
        catalogue = await env.service.load_concept_catalogue(await env.service.catalogue_key())
        assert {item.concept_id: item.representative_asset_ids for item in catalogue.concepts} == {
            "concept-1": ("asset-1",),
            "concept-2": ("asset-1",),
        }


@pytest.mark.parametrize(
    "override",
    [
        {"max_new_images_per_build": 1},
        {"max_image_bytes": 8},
        {"max_image_pixels": 1},
        {"allowed_media_types": ["image/webp"]},
    ],
)
async def test_image_admission_refuses_build_instead_of_cutting(
    project_root: Path,
    project_tmp: Path,
    override: dict[str, Any],
) -> None:
    embedding = _VisualEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _add_shared_links(env)
        _add_solo(env, "solo-2", 2, (33, 114, 255))
        _enable(env, _selection(), **override)
        assert (await channel_fixture._build_status(env)).state == "failed"
        assert embedding.image_calls == []
        assert env.service._active is None
    assert embedding.closed


async def test_a_family_without_attested_preprocessing_never_fills_the_vector_cache(
    project_root: Path,
    project_tmp: Path,
) -> None:
    """The image channel serves EmbeddingGemma 2; the vector cache still refuses it."""
    embedding = channel_fixture._ImageEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        channel_fixture._external_runtime(env, None)
        env.service._runtime = replace(env.service._runtime, image_vectors=_vector_settings())
        assert (await channel_fixture._build_status(env)).state == "failed"
        assert embedding.image_calls == []
        assert env.service._active is None


@pytest.mark.parametrize("outcome", ["wrong_identity", "cancel"])
async def test_failed_or_cancelled_build_drains_the_embedding_request(
    project_root: Path,
    project_tmp: Path,
    outcome: str,
) -> None:
    gate = asyncio.Event() if outcome == "cancel" else None
    embedding = _VisualEmbedding(gate=gate, wrong_identity=outcome == "wrong_identity")
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _add_shared_links(env)
        _enable(env, _selection())
        if outcome == "cancel":
            await env.service.start_index_build(actor_id="curator-1", idempotency_key="cancel")
            await asyncio.wait_for(embedding.entered.wait(), timeout=30)
            await env.service.close()
        else:
            assert (await channel_fixture._build_status(env)).state == "failed"
        assert env.service._active is None
        assert not (project_tmp / "vectors").exists()
        assert embedding.in_flight == 0
    assert embedding.closed
