"""T22b S3 pool wire compatibility and snapshot-bound representative publication."""

from __future__ import annotations

import hashlib
import json
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.concept_catalog import (
    CatalogueKey,
    ConceptCatalogue,
    ConceptCatalogueError,
    build_concept_catalogue,
)
from image_correction.concept_pool_binding import PoolBindingRegistry
from image_correction.concept_pool_client import ConceptPoolClientError, KnowledgeConceptPoolClient
from image_correction.concept_pool_contracts import (
    ConceptPoolIdentity,
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolConceptWire,
    PoolConceptWireV2,
    PoolContractMismatchError,
    PoolContractVersion,
    PoolSettingsWire,
    canonical_pool_response_bytes,
    failed_pool_response,
    ok_pool_response,
    pool_sha256,
)
from image_correction.concept_pool_service import ConceptPoolService
from image_correction.config import KnowledgeConceptPoolSettings
from image_correction.knowledge_contracts import KnowledgeLifecycleState
from image_correction.knowledge_production import ConcreteKnowledgeProductionService
from image_correction.reference_representatives import (
    ImageProjection,
    ReferenceSelectionSettings,
    RepresentativePicture,
)
from tests.unit.test_concept_catalog import (
    NOW,
    SHA,
    asset_membership,
    asset_payload,
    catalogue_of,
    simple_records,
    wrap,
)
from tests.unit.test_concept_pool_service import (
    DIGESTS,
    PLAIN_DIGESTS,
    Embedder,
    Lender,
    Restorer,
    block,
)

V1 = "concept-pool-v1"
V2 = "concept-pool-v2"
KEY = ("index-1", 0)
FIELDS = {"concept_id": "pho-bo", "name": "Phở bò", "description": "", "rank": 1, "score": 1.0}


def request(version: PoolContractVersion) -> ConceptPoolRequest:
    return ConceptPoolRequest(contract_version=version, job_id="job-1", text="phở bò")


def records_and_projection(count: int) -> tuple[list[Any], ImageProjection]:
    ids = [f"asset-{index:04}" for index in range(count)]
    records = simple_records("pho-bo", "Phở bò", asset_id=ids[0])
    records.extend(
        wrap(asset_payload(asset_id, ("as-pho-bo",)), f"{asset_id}-v1") for asset_id in ids[1:]
    )
    projection = ImageProjection(
        embedding_sha256=SHA,
        selection_sha256=SHA,
        pictures=tuple(
            RepresentativePicture(record_id=asset_id, picture_sha256=SHA, concept_ids=("pho-bo",))
            for asset_id in ids
        ),
        vectors_sha256=SHA,
        representatives={"pho-bo": tuple(reversed(ids[:2]))},
    )
    return records, projection


def catalogue(records: list[Any], projection: ImageProjection) -> ConceptCatalogue:
    return build_concept_catalogue(
        records,
        text_projection="semantic_text_v3",
        evaluated_at=NOW,
        rights_class_uses={},
        indexed_assets=asset_membership(records),
        representative_projection=projection,
        representative_snapshot_id=KEY[0],
    )


def make_service(
    projected: ConceptCatalogue,
    version: PoolContractVersion,
    *,
    restored_prompt_scoring: str | None = None,
) -> tuple[ConceptPoolService, PoolBindingRegistry, Embedder]:
    embedder = Embedder()
    bindings = PoolBindingRegistry(max_entries=8, ttl_seconds=60.0)

    async def key() -> CatalogueKey:
        return KEY

    async def load(_key: CatalogueKey) -> ConceptCatalogue:
        return projected

    restoring = restored_prompt_scoring is not None
    settings = (
        block(restored_prompt_scoring=restored_prompt_scoring)
        if restoring
        else block(restoration=False, model_pool_profile=None)
    )
    service = ConceptPoolService(
        settings=KnowledgeConceptPoolSettings.model_validate(
            {**settings, "catalogue_build_retries": 0}
        ),
        catalogue_key=key,
        load_catalogue=load,
        embedder=embedder,
        models=Lender(Restorer({"pho bo": "phở bò"})) if restoring else None,
        digests=DIGESTS if restoring else PLAIN_DIGESTS,
        bindings=bindings,
        restorer_timeout_seconds=5.0 if restoring else None,
        now=lambda: NOW,
        monotonic=lambda: 20.0,
        contract_version=version,
    )
    return service, bindings, embedder


@pytest.mark.parametrize("count", [1, 69, 1_000])
async def test_pool_size_and_only_representatives_are_allowed_to_freeze(count: int) -> None:
    records, projection = records_and_projection(count)
    sizes = {}
    for version, projected in (
        (V1, catalogue_of(records, indexed_assets=asset_membership(records))),
        (V2, catalogue(records, projection)),
    ):
        service, registry, _ = make_service(projected, version)
        try:
            reply = await service.pool(request(version), "principal")
        finally:
            await service.close()
        sizes[version] = len(canonical_pool_response_bytes(reply))
        if version == V1 and count > 256:
            assert reply.status == "failed" and reply.failure == "internal_error"
            assert len(registry) == 0
            continue
        assert reply.status == "ok" and reply.pool_sha256 is not None
        assert reply.identity is not None
        assert (reply.identity.snapshot_id, reply.identity.catalogue_sha256) == (
            KEY[0],
            projected.sha256,
        )
        binding = registry.lookup("principal", reply.pool_sha256)
        assert binding is not None and binding.snapshot_id == KEY[0]
        candidate = reply.pool[0]
        if version == V1:
            assert isinstance(candidate, PoolConceptWire)
            assert len(candidate.asset_ids) == count
            assert binding.catalogue_asset_ids is None
        else:
            assert isinstance(candidate, PoolConceptWireV2)
            assert candidate.asset_count == count
            assert candidate.representative_asset_ids == projection.representatives["pho-bo"]
            assert "asset_ids" not in candidate.model_dump()
            assert binding.concepts["pho-bo"] == candidate.representative_asset_ids
            assert binding.catalogue_asset_ids == {"pho-bo": projected.concepts[0].asset_ids}
        assert binding.concepts["pho-bo"] == candidate.asset_ids
    if count == 69:
        assert sizes[V2] < sizes[V1]
    print(f"pool payload, {count:,} pictures: {sizes[V1]:,} v1 bytes, {sizes[V2]:,} v2 bytes")


@pytest.mark.parametrize(
    ("scoring", "expected"), [("max_of_original_and_restored", 1), ("original_only", 0)]
)
async def test_v2_keeps_the_restored_scoring_override(scoring: str, expected: int) -> None:
    records, projection = records_and_projection(3)
    replies = []
    for version, projected in (
        (V1, catalogue_of(records)),
        (V2, catalogue(records, projection)),
    ):
        service, _, embedder = make_service(projected, version, restored_prompt_scoring=scoring)
        try:
            reply = await service.pool(request(version).model_copy(update={"text": "pho bo"}), "p")
        finally:
            await service.close()
        assert reply.status == "ok" and reply.settings is not None
        assert reply.restored_text == "phở bò" and reply.settings.restored_prompt_scoring == scoring
        assert len(reply.pool) == expected
        replies.append(
            (embedder.query_calls, [(item.concept_id, item.score) for item in reply.pool])
        )
    assert replies[0] == replies[1]


@pytest.mark.parametrize("defect", ["missing-picture", "other-concept", "stale-sha", "stale-link"])
def test_catalogue_refuses_foreign_or_stale_representatives(defect: str) -> None:
    records, projection = records_and_projection(3)
    pictures = list(projection.pictures)
    if defect == "missing-picture":
        pictures.pop(0)
    elif defect == "other-concept":
        pictures[0] = pictures[0].model_copy(update={"concept_ids": ("different-concept",)})
    elif defect == "stale-sha":
        pictures[0] = pictures[0].model_copy(update={"picture_sha256": "b" * 64})
    elif defect == "stale-link":
        records = [record for record in records if record.record_id != pictures[1].record_id]
    with pytest.raises(ConceptCatalogueError, match=r"foreign representative|stale representative"):
        catalogue(records, projection.model_copy(update={"pictures": tuple(pictures)}))


@pytest.mark.parametrize("withdrawn", [("asset-0001",), ("asset-0001", "asset-0002")])
def test_a_withdrawn_representative_leaves_the_other_pictures_and_concepts(
    withdrawn: tuple[str, ...],
) -> None:
    """One picture withdrawn after the build must not take the whole catalogue down."""
    records, projection = records_and_projection(3)
    records += simple_records("rice", "Rice", asset_id="asset-rice")
    rice = RepresentativePicture(record_id="asset-rice", picture_sha256=SHA, concept_ids=("rice",))
    projection = projection.model_copy(
        update={
            "pictures": (*projection.pictures, rice),
            "representatives": {
                "pho-bo": ("asset-0001", "asset-0002"),
                "rice": ("asset-rice",),
            },
        }
    )
    indexed = asset_membership(records)
    heads = [
        wrap(row.payload, row.version_id, lifecycle=KnowledgeLifecycleState.WITHDRAWN)
        if row.record_id in withdrawn
        else row
        for row in records
    ]
    projected = build_concept_catalogue(
        heads,
        text_projection="semantic_text_v3",
        evaluated_at=NOW,
        rights_class_uses={},
        indexed_assets=indexed,
        representative_projection=projection,
        representative_snapshot_id=KEY[0],
    )
    kept = {item.concept_id: item.representative_asset_ids for item in projected.concepts}
    assert projected.coverage is not None
    reasons = projected.coverage.excluded_by_reason
    if len(withdrawn) == 1:
        assert kept == {"pho-bo": ("asset-0002",), "rice": ("asset-rice",)}
        assert reasons == {"asset_inactive": 1}
    else:
        # "asset-0000" is live but was never a representative, so the concept waits for a rebuild.
        assert kept == {"rice": ("asset-rice",)}
        assert reasons == {"asset_inactive": 2, "representative_unavailable": 1}


async def test_service_refuses_a_catalogue_from_another_snapshot() -> None:
    records, projection = records_and_projection(1)
    stale = replace(catalogue(records, projection), representative_snapshot_id="index-0")
    service, registry, embedder = make_service(stale, V2)
    try:
        reply = await service.pool(request(V2), "principal")
        assert reply.failure == "catalogue_unusable"
        assert not len(registry) and not embedder.document_calls and not embedder.query_calls
    finally:
        await service.close()


def test_catalogue_v2_digest_binds_order_and_complete_membership() -> None:
    records, projection = records_and_projection(3)
    initial = catalogue(records, projection)
    legacy = catalogue_of(records, indexed_assets=asset_membership(records))
    assert legacy.sha256 != initial.sha256
    reversed_order = {"pho-bo": tuple(reversed(projection.representatives["pho-bo"]))}
    assert (
        initial.sha256
        != catalogue(
            records, projection.model_copy(update={"representatives": reversed_order})
        ).sha256
    )
    fewer = [record for record in records if record.record_id != "asset-0002"]
    assert initial.sha256 != catalogue(fewer, projection).sha256


def test_v2_catalogue_excludes_a_concept_with_no_representative() -> None:
    records, projection = records_and_projection(3)
    projected = catalogue(records, projection.model_copy(update={"representatives": {}}))
    assert projected.representative_snapshot_id == KEY[0]
    assert not projected.concepts
    assert projected.coverage is not None
    assert projected.coverage.zero == 1
    assert projected.coverage.excluded_by_reason == {"representative_unavailable": 3}


def test_live_projection_requires_the_active_index_and_settings_seals() -> None:
    records, projection = records_and_projection(3)
    selection = ReferenceSelectionSettings(
        representatives_per_concept=2,
        near_duplicate_cosine=0.95,
        max_pictures_per_concept=1,
        order_policy=("representative_rank",),
    )
    projection = projection.model_copy(update={"selection_sha256": selection.sha256()})
    # Labelled store and index boundaries. The live catalogue projection is the production call.
    live = SimpleNamespace(
        commit_generation=lambda: KEY[1], list_current=lambda *_a, **_kw: records
    )
    runtime = SimpleNamespace(
        reference_selection=selection,
        api=SimpleNamespace(record_scan_limit=10),
        retrieval=SimpleNamespace(text_projection="semantic_text_v3", rights_class_uses={}),
    )
    owner: Any = SimpleNamespace(
        _runtime=runtime,
        _store=SimpleNamespace(read_snapshot=lambda: nullcontext(live)),
        _now=lambda: NOW,
    )
    rows = [
        SimpleNamespace(
            candidate=SimpleNamespace(
                reference_asset_id=asset_id, reference_version_id=version, reference_sha256=sha
            )
        )
        for asset_id, version, sha in asset_membership(records)
    ]
    descriptor = SimpleNamespace(snapshot_id=KEY[0], image_projection_sha256=projection.sha256())
    active: Any = SimpleNamespace(
        image_projection=projection, snapshot=SimpleNamespace(descriptor=descriptor, records=rows)
    )
    project = ConcreteKnowledgeProductionService._project_live_catalogue
    published = project(owner, active, KEY[1])
    assert published.representative_snapshot_id == KEY[0]
    assert published.by_id()["pho-bo"].representative_asset_ids == ("asset-0001", "asset-0000")
    active.image_projection = projection.model_copy(update={"representatives": {}})
    with pytest.raises(ConceptCatalogueError, match="does not bind"):
        project(owner, active, KEY[1])
    active.image_projection = projection
    runtime.reference_selection = selection.model_copy(update={"representatives_per_concept": 1})
    with pytest.raises(ConceptCatalogueError, match="does not bind"):
        project(owner, active, KEY[1])


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def test_stored_v1_pool_and_catalogue_keep_the_legacy_canonical_bytes() -> None:
    records, _ = records_and_projection(1)
    projected = catalogue_of(records, indexed_assets=asset_membership(records))
    entry = projected.concepts[0]
    assert projected.sha256 == digest(
        {
            "schema": "concept-catalogue-v1",
            "text_projection": "semantic_text_v3",
            "concepts": [
                {
                    "concept_id": entry.concept_id,
                    "name": entry.name,
                    "description": entry.description,
                    "text": entry.text,
                    "asset_ids": ["asset-0000"],
                }
            ],
        }
    )
    body = {
        "contract_version": V1,
        "job_id": "job-1",
        "request_sha256": digest({"contract_version": V1, "job_id": "job-1", "text": "phở bò"}),
        "query_sha256": hashlib.sha256("phở bò".encode()).hexdigest(),
        "identity": {
            "snapshot_id": KEY[0],
            "catalogue_sha256": projected.sha256,
            "embedder_identity_sha256": SHA,
            "restorer_identity_sha256": None,
            "profile_sha256": SHA,
        },
        "settings": {"k": 1, "t": 0.0, "restoration": False, "description_max_characters": 100},
        "restoration": "off",
        "restored_text": None,
        "pool": [{**FIELDS, "asset_ids": ["asset-0000"]}],
    }
    stored = canonical(
        {**body, "status": "ok", "failure": None, "pool_sha256": digest(body), "seconds": 0.0}
    )
    loaded = ConceptPoolResponse.model_validate_json(stored)
    generated = ok_pool_response(
        request(V1),
        query="phở bò",
        identity=ConceptPoolIdentity.model_validate(body["identity"]),
        settings=PoolSettingsWire.model_validate(body["settings"]),
        restoration="off",
        restored_text=None,
        pool=(PoolConceptWire.model_validate(body["pool"][0]),),
        seconds=0.0,
    )
    assert (
        canonical_pool_response_bytes(loaded) == canonical_pool_response_bytes(generated) == stored
    )


@pytest.mark.parametrize(("expected", "offered"), [(V1, V2), (V2, V1)])
async def test_service_and_client_refuse_both_version_mismatches(
    expected: PoolContractVersion, offered: PoolContractVersion
) -> None:
    records, projection = records_and_projection(1)
    service, _, embedder = make_service(
        catalogue(records, projection) if expected == V2 else catalogue_of(records), expected
    )
    try:
        with pytest.raises(PoolContractMismatchError, match=f"{expected}.*{offered}"):
            await service.pool(request(offered), "principal")
        assert not embedder.document_calls and not embedder.query_calls
    finally:
        await service.close()

    async def reply(message: httpx.Request) -> httpx.Response:
        received = ConceptPoolRequest.model_validate_json(message.content)
        assert received.contract_version == expected
        wrong = failed_pool_response(request(offered), "catalogue_unusable", seconds=0.0)
        return httpx.Response(200, json=wrong.model_dump(mode="json"))

    client = KnowledgeConceptPoolClient(
        base_url="http://127.0.0.1",
        authorization=b"Bearer owned-test-dummy",
        ca_bundle=None,
        connect_timeout_seconds=2.0,
        pool_seconds=3.0,
        max_response_bytes=4096,
        transport=httpx.MockTransport(reply),
        contract_version=expected,
    )
    for sent in (request(offered), client.make_request(job_id="job-1", text="phở bò")):
        with pytest.raises(ConceptPoolClientError, match=f"{expected}.*{offered}") as error:
            await client.pool(sent)
        assert error.value.code == "contract_version_unsupported"


@pytest.mark.parametrize(
    ("version", "candidate"),
    [
        (V1, PoolConceptWireV2(**FIELDS, representative_asset_ids=("asset-a",), asset_count=1)),
        (V2, PoolConceptWire(**FIELDS, asset_ids=("asset-a",))),
    ],
)
def test_pool_refuses_candidates_of_another_version_with_a_valid_digest(
    version: PoolContractVersion, candidate: PoolConceptWire | PoolConceptWireV2
) -> None:
    with pytest.raises(ValidationError, match="match the response contract version"):
        ok_pool_response(
            request(version),
            query="phở bò",
            identity=ConceptPoolIdentity(
                snapshot_id=KEY[0],
                catalogue_sha256=SHA,
                embedder_identity_sha256=SHA,
                restorer_identity_sha256=None,
                profile_sha256=SHA,
            ),
            settings=PoolSettingsWire(
                k=1, t=0.0, restoration=False, description_max_characters=100
            ),
            restoration="off",
            restored_text=None,
            pool=(candidate,),
            seconds=0.0,
        )


@given(
    st.lists(st.integers(0, 6).map(lambda n: f"asset-{n}"), min_size=1, max_size=7),
    st.integers(1, 10),
)
def test_wire_v2_requires_unique_representatives_within_the_reported_count(
    candidates: list[str], count: int
) -> None:
    payload = {**FIELDS, "representative_asset_ids": candidates, "asset_count": count}
    if len(set(candidates)) != len(candidates) or len(candidates) > count:
        with pytest.raises(ValidationError):
            PoolConceptWireV2.model_validate(payload)
    else:
        assert PoolConceptWireV2.model_validate(payload).representative_asset_ids == tuple(
            candidates
        )


async def test_v2_response_hash_binds_the_count_and_representative_order() -> None:
    records, projection = records_and_projection(3)
    service, _, _ = make_service(catalogue(records, projection), V2)
    try:
        reply = await service.pool(request(V2), "principal")
    finally:
        await service.close()
    assert reply.pool_sha256 == pool_sha256(reply)
    for field, value in (
        ("asset_count", 4),
        ("representative_asset_ids", ["asset-0000", "asset-0001"]),
    ):
        body = reply.model_dump(mode="json")
        body["pool"][0][field] = value
        with pytest.raises(ValidationError, match="digest does not match"):
            ConceptPoolResponse.model_validate(body)
