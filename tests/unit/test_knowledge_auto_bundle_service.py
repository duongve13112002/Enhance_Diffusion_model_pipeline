"""R3-A2 automatic bundle route: production service, blob route, identity and composition.

Embeddings, keys, production services and ASGI apps marked "test double" are labelled
doubles. Stores, blobs and key files are test-owned files under the per-test
project-local temporary directory; no real ``.secrets`` file, model or network is used.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import image_correction.knowledge_server as knowledge_server
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.embedding_families import EmbeddingRunIdentity, qwen3_prompt_identity
from image_correction.knowledge_api import (
    GatewayPrincipal,
    KnowledgeApiError,
    create_knowledge_app,
)
from image_correction.knowledge_auto_bundles import (
    SERVICE_PRINCIPAL_ID,
    AutoBundleBlob,
    AutoBundleError,
    AutoBundleRequest,
    AutoReferenceBundle,
)
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssetPayload,
    ConflictPayload,
    FacetState,
    FacetValue,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ReviewState,
    RightsPolicyPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
)
from image_correction.knowledge_import import (
    ValidatedAsset,
    ValidatedKnowledgeImport,
    validate_raster_image,
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    KnowledgeRuntimeSettings,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_service_identity import (
    AUTO_BUNDLE_ROUTE_PREFIX,
    SERVICE_PRINCIPAL_STATE_KEY,
    SERVICE_SCOPES_STATE_KEY,
    KnowledgeServiceIdentityMiddleware,
    required_service_scope,
)
from image_correction.knowledge_store import (
    KnowledgeBlobUnavailableError,
    KnowledgeSnapshot,
    KnowledgeStore,
)
from image_correction.openai_embeddings import EmbeddingBatchResult
from image_correction.references import (
    BindingDecision,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)
from image_correction.secrets import SecretLoader
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.partial_off import without_partial_results
from tests.support.store_transfer import (
    LabelledStoreProductionService as ConcreteKnowledgeProductionService,
)
from tests.unit import test_knowledge_api as api_fixture
from tests.unit import test_knowledge_index as index_fixture

NOW = index_fixture.NOW
ALL_SCOPES = ("auto_bundles:create", "auto_bundles:read", "auto_bundles:blobs:read")
SERVICE_KEY = "test-owned-dummy-service-key-" + "c" * 16
CURATOR_KEY = "test-owned-dummy-curator-key-" + "d" * 16
SERVICE_HEADERS = {"Authorization": f"Bearer {SERVICE_KEY}"}
CURATOR_HEADERS = {"Authorization": f"Bearer {CURATOR_KEY}"}
SERVICE_KEY_FILE = ".secrets/knowledge-service.key"
UNUSED_BUNDLE_ID = "autobundle-" + "1" * 24


@pytest.fixture(autouse=True)
def test_owned_windows_acl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never inspect a host ACL; every key file here is owned by the test."""

    if os.name == "nt":
        monkeypatch.setattr(
            SecretLoader,
            "_read_windows_security",
            staticmethod(
                lambda _path: ("O:SYG:SYD:(A;;FA;;;SY)", "S-1-5-21-1000", "S-1-5-21-1000")
            ),
        )


def _dev_payload(project_root: Path) -> dict[str, Any]:
    # The managed knowledge embedding the dev profile carried before decision 426 (an injected
    # backend factory hosts it in-process in these tests).
    payload = managed_knowledge_dev_payload(project_root)
    knowledge = payload["knowledge"]
    knowledge["embedding"]["dimensions"] = 3
    # A standalone service holds no job deadline, so the short TTL below needs no sibling section
    # (RuntimeSettings refuses a TTL at or below a local job deadline).
    payload["generation_pipeline"] = None
    payload["correction"] = None
    without_partial_results(payload)  # a partial result needs the correction runtime
    # Non-default values for every auto-bundle field, so each one is proven to flow.
    knowledge["auto_bundle"].update(
        enabled=True,
        min_dense_cosine=0.5,
        per_keyword_max_references=3,
        max_keywords=4,
        max_age_seconds=600,
        min_rights_validity_seconds=60,
        deadline_margin_seconds=5,
        principals={
            "correction_retrieval": {"api_key_file": SERVICE_KEY_FILE, "scopes": list(ALL_SCOPES)}
        },
        blobs={"max_blob_bytes": 4_096, "allowed_media_types": ["image/png"]},
    )
    return payload


def _runtime(
    project_root: Path,
    project_tmp: Path,
    *,
    auto: Mapping[str, object] | None = None,
    bundle: Mapping[str, object] | None = None,
    api: Mapping[str, object] | None = None,
    index: Mapping[str, object] | None = None,
) -> KnowledgeRuntimeSettings:
    payload = _dev_payload(project_root)
    knowledge = payload["knowledge"]
    knowledge["auto_bundle"].update(auto or {})
    knowledge["bundle"].update(bundle or {})
    knowledge["api"].update(api or {})
    knowledge["index"].update(index or {})
    settings = RuntimeSettings.model_validate(payload)
    return assemble_knowledge_runtime_settings(resolve_runtime_settings(settings, project_tmp))


def _png(size: tuple[int, int] = (4, 3), color: tuple[int, int, int] = (200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 3), (10, 20, 30)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _cloud_rights_corpus(
    records: tuple[KnowledgeRecord, ...] | list[KnowledgeRecord],
    *,
    retention: bool | None = True,
) -> list[KnowledgeRecord]:
    """Grant cloud transfer on the corpus rights record (rights-1)."""

    records = list(records)
    rights = next(record for record in records if isinstance(record.payload, RightsPolicyPayload))
    assert isinstance(rights.payload, RightsPolicyPayload)
    policy = rights.payload.rights_policy
    granted = RightsPolicyPayload(
        rights_policy=RightsPolicy.model_validate(
            {
                **policy.model_dump(mode="python"),
                "permissions": {
                    **policy.permissions,
                    RightsAction.SEND_TO_CLOUD: RightsDecision.GRANTED,
                },
                "cloud_retention_allowed": retention,
            }
        )
    )
    records[records.index(rights)] = index_fixture._record(granted, domain=rights.domain)
    return records


def _corpus_for(
    data: bytes,
    *,
    cloud_rights: bool = False,
    cloud_retention: bool | None = True,
    license_id: str | None = None,
) -> tuple[tuple[KnowledgeRecord, ...], str]:
    """The index-test corpus with its asset bound to the digest of ``data``."""

    digest = hashlib.sha256(data).hexdigest()
    records = list(index_fixture._corpus())
    if cloud_rights:
        records = _cloud_rights_corpus(records, retention=cloud_retention)
    if license_id is not None:
        rights = next(r for r in records if isinstance(r.payload, RightsPolicyPayload))
        assert isinstance(rights.payload, RightsPolicyPayload)
        classed = RightsPolicyPayload(
            rights_policy=rights.payload.rights_policy.model_copy(update={"license_id": license_id})
        )
        records[records.index(rights)] = index_fixture._record(classed, domain=rights.domain)
    asset = next(record for record in records if isinstance(record.payload, AssetPayload))
    assert isinstance(asset.payload, AssetPayload)
    payload = asset.payload.model_copy(
        update={"asset": asset.payload.asset.model_copy(update={"sha256": digest})}
    )
    records[records.index(asset)] = index_fixture._record(payload)
    return tuple(records), digest


def _seed(
    store: KnowledgeStore,
    data: bytes,
    *,
    import_blob: bool = True,
    cloud_rights: bool = False,
    cloud_retention: bool | None = True,
    license_id: str | None = None,
) -> str:
    records, digest = _corpus_for(
        data, cloud_rights=cloud_rights, cloud_retention=cloud_retention, license_id=license_id
    )
    if not import_blob:
        index_fixture._write(store, records)
        return digest
    store.import_validated(
        ValidatedKnowledgeImport(
            records=records,
            assets={
                "assets/insignia.png": ValidatedAsset(
                    bundle_path="assets/insignia.png",
                    sha256=digest,
                    content_type="image/png",
                    data=data,
                )
            },
            jsonl_sha256="0" * 64,
            archive_sha256=None,
        ),
        actor_id="curator-1",
        idempotency_key="seed-auto-bundle",
        expected_heads={record.record_id: None for record in records},
    )
    return digest


class _KeywordEmbedding(index_fixture._ProductionEmbedding):
    """Test double: documents embed to e1; each query to its configured vector.

    ``gate`` holds query embeddings until it is set, to pin request interleavings.
    """

    def __init__(
        self,
        query_vectors: Mapping[str, tuple[float, float, float]] | None = None,
        *,
        gate: asyncio.Event | None = None,
        query_delay_seconds: float = 0.0,
    ) -> None:
        super().__init__()
        self.query_vectors = dict(query_vectors or {})
        self.gate = gate
        self.query_delay_seconds = query_delay_seconds
        self.query_started = asyncio.Event()

    async def service_info(self) -> EmbeddingRunIdentity:
        # Labelled CPU double, matching the explicit dev profile and tiny vector width.
        return EmbeddingRunIdentity.model_validate(
            qwen3_prompt_identity(
                allow_tf32=False,
                instruction="Given an image-correction requirement, retrieve applicable "
                "authoritative reference evidence.",
                dtype="float16",
                max_length_tokens=8192,
                dimensions=3,
            ).as_dict()
        )

    async def embed_bound(
        self, input_texts: tuple[str, ...], *, input_kind: str
    ) -> EmbeddingBatchResult:
        identity = await self.service_info()
        return replace(
            await self.embed(input_texts, input_kind=input_kind), identity_sha256=identity.sha256()
        )

    async def embed(self, input_texts: tuple[str, ...], *, input_kind: str) -> EmbeddingBatchResult:
        if input_kind != "query":
            return await super().embed(input_texts, input_kind=input_kind)
        self.query_started.set()
        self.input_kinds.append(input_kind)
        self.batch_sizes.append(len(input_texts))
        self.inputs.append(tuple(input_texts))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.gate is not None:
                await self.gate.wait()
            if self.query_delay_seconds:
                await asyncio.sleep(self.query_delay_seconds)
        finally:
            self.active -= 1
        return EmbeddingBatchResult(
            model="Qwen/Qwen3-Embedding-0.6B",
            dimensions=3,
            vectors=tuple(self.query_vectors.get(text, (1.0, 0.0, 0.0)) for text in input_texts),
            response_sha256="e" * 64,
            prompt_tokens=len(input_texts),
        )


class _Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self):  # type: ignore[no-untyped-def]
        return self.now


async def _activate(service: ConcreteKnowledgeProductionService, key: str = "build") -> str:
    await service.start_index_build(actor_id="curator-1", idempotency_key=key)
    ready = await index_fixture._wait_until_ready(service)
    assert ready.state == "ready", ready
    activated = await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    assert activated.active_revision is not None
    return activated.active_revision


@asynccontextmanager
async def _service(
    project_root: Path,
    project_tmp: Path,
    *,
    embedding: _KeywordEmbedding | None = None,
    data: bytes | None = None,
    import_blob: bool = True,
    activate: bool = True,
    clock: _Clock | None = None,
    auto: Mapping[str, object] | None = None,
    bundle: Mapping[str, object] | None = None,
    api: Mapping[str, object] | None = None,
    index: Mapping[str, object] | None = None,
    cloud_rights: bool = False,
    cloud_retention: bool | None = True,
    license_id: str | None = None,
):  # type: ignore[no-untyped-def]
    runtime = _runtime(project_root, project_tmp, auto=auto, bundle=bundle, api=api, index=index)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    digest = _seed(
        store,
        data or _png(),
        import_blob=import_blob,
        cloud_rights=cloud_rights,
        cloud_retention=cloud_retention,
        license_id=license_id,
    )
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding or _KeywordEmbedding(),
        now=clock or (lambda: NOW),
    )
    try:
        if activate:
            await _activate(service)
        yield SimpleNamespace(service=service, store=store, runtime=runtime, digest=digest)
    finally:
        await service.close()


def _keyword(
    requirement_id: str, query: str, facets: tuple[tuple[str, str], ...] = ()
) -> dict[str, object]:
    return {
        "requirement_id": requirement_id,
        "requirement_kind": "entity",
        "polarity": "positive",
        "query": query,
        "facets": [{"name": name, "value": value} for name, value in facets],
    }


def _request_body(
    *keywords: dict[str, object],
    job_id: str = "job-1",
    destination: str = "local",
) -> dict[str, object]:
    return {
        "request_version": "auto-bundle-request-v4",
        "job_id": job_id,
        "ledger_sha256": "b" * 64,
        "destination": destination,
        "max_bundle_bytes": 16_777_216,
        "per_keyword_max_references": 3,
        "keywords": list(keywords or (_keyword("req-insignia", "blue shoulder insignia"),)),
    }


def _request(*keywords: dict[str, object], **kwargs: str) -> AutoBundleRequest:
    return AutoBundleRequest.model_validate(_request_body(*keywords, **kwargs))


async def _expect_error(awaitable: Any, status: int, code: str) -> None:
    with pytest.raises(KnowledgeApiError) as caught:
        await awaitable
    assert (caught.value.status_code, caught.value.code) == (status, code)


def _operation_files(service: ConcreteKnowledgeProductionService) -> list[Path]:
    directory = service._paths.auto_bundle_operations
    return sorted(directory.glob("*.json")) if directory.exists() else []


# Production service: selection, binding, idempotency and snapshot (ATK-CON-01, CON-03).


async def test_import_replay_backfills_reserve_metadata_without_changing_heads(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _png()
    async with _service(project_root, project_tmp, data=data, activate=False) as env:
        store = env.store
        records, digest = _corpus_for(data)
        assert store.blob_raster_metadata(digest) is None
        path = "assets/insignia.png"
        batch = ValidatedKnowledgeImport(
            records=records,
            assets={
                path: ValidatedAsset(
                    bundle_path=path,
                    sha256=digest,
                    content_type="image/png",
                    data=data,
                    raster=validate_raster_image(data, max_image_pixels=12),
                )
            },
            jsonl_sha256="0" * 64,
            archive_sha256=None,
        )
        replay = store.import_validated(
            batch,
            actor_id="curator-1",
            idempotency_key="seed-auto-bundle",
            expected_heads={record.record_id: None for record in records},
        )
        assert replay.created is False
        assert replay.records == records
        monkeypatch.setattr(store, "read_blob", lambda *_args, **_kw: pytest.fail("raster opened"))
        assert store.blob_raster_metadata(digest) == ("image/png", 4, 3, len(data))


def _reserve_probe(env: SimpleNamespace) -> tuple[Any, Any]:
    """A record and asset stand-in carrying only what the reserve view reads."""

    record = SimpleNamespace(candidate=SimpleNamespace(reference_sha256=env.digest))
    return record, SimpleNamespace(content_type="image/png")


async def test_reserve_view_verifies_a_legacy_blob_without_a_raster_row_once(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """refon: a blob imported before the raster row existed still fills the reserve."""

    data = _png()
    async with _service(project_root, project_tmp, data=data, activate=False) as env:
        assert env.store.blob_raster_metadata(env.digest) is None
        record, asset = _reserve_probe(env)
        reads: list[str] = []
        original = env.store.read_blob

        def counted(sha256: str, **limits: int) -> bytes:
            reads.append(sha256)
            return original(sha256, **limits)

        monkeypatch.setattr(env.store, "read_blob", counted)
        reserve = env.service._auto_reserve_verifier(
            env.service._auto_blob_verifier(time.monotonic() + 60)
        )
        expected = AutoBundleBlob(
            blob_id=env.digest, media_type="image/png", width=4, height=3, byte_size=len(data)
        )
        assert reserve(record, asset) == expected
        assert reserve(record, asset) == expected
        assert reads == [env.digest]


async def test_reserve_view_with_a_raster_row_never_opens_the_blob(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _png()
    async with _service(project_root, project_tmp, data=data, activate=False) as env:
        record, asset = _reserve_probe(env)
        row = ("image/png", 4, 3, len(data))
        monkeypatch.setattr(env.store, "blob_raster_metadata", lambda _sha: row)
        monkeypatch.setattr(env.store, "read_blob", lambda *_a, **_k: pytest.fail("blob opened"))
        reserve = env.service._auto_reserve_verifier(
            env.service._auto_blob_verifier(time.monotonic() + 60)
        )
        assert reserve(record, asset) == AutoBundleBlob(
            blob_id=env.digest, media_type="image/png", width=4, height=3, byte_size=len(data)
        )
        # A row of another media type is still dropped, never re-verified from the bytes.
        monkeypatch.setattr(
            env.store, "blob_raster_metadata", lambda _sha: ("image/jpeg", 4, 3, len(data))
        )
        assert reserve(record, asset) == "blob_metadata_unavailable"


@pytest.mark.parametrize("damage", ["missing", "other_media", "not_a_raster"])
async def test_reserve_view_drops_an_unverifiable_legacy_blob_without_failing_the_request(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    data = _png()
    async with _service(project_root, project_tmp, data=data, activate=False) as env:
        record, asset = _reserve_probe(env)
        if damage == "missing":

            def unavailable(*_a: Any, **_k: Any) -> bytes:
                raise KnowledgeBlobUnavailableError("blob is gone")

            monkeypatch.setattr(env.store, "read_blob", unavailable)
        elif damage == "other_media":
            asset = SimpleNamespace(content_type="image/jpeg")
        else:
            monkeypatch.setattr(env.store, "read_blob", lambda *_a, **_k: b"not an image")
        reserve = env.service._auto_reserve_verifier(
            env.service._auto_blob_verifier(time.monotonic() + 60)
        )
        assert reserve(record, asset) == "blob_metadata_unavailable"


async def test_reserve_view_lets_the_request_deadline_through(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp, activate=False) as env:
        record, asset = _reserve_probe(env)
        reserve = env.service._auto_reserve_verifier(env.service._auto_blob_verifier(0.0))
        with pytest.raises(AutoBundleError) as caught:
            reserve(record, asset)
        assert (caught.value.status_code, caught.value.code) == (504, "retrieval_timeout")


async def test_auto_freeze_resolves_every_keyword_against_one_snapshot(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _KeywordEmbedding({"unrelated landmark": (0.0, 1.0, 0.0)})
    async with _service(project_root, project_tmp, embedding=embedding) as env:
        status = await env.service.get_index_status()
        request = _request(
            _keyword("req-insignia", "Blue  Shoulder\u00a0Insignia", (("rank", "MAJOR"),)),
            _keyword("req-landmark", "unrelated landmark"),
        )
        bundle = await env.service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
    assert bundle.snapshot_id == status.active_revision
    assert bundle.owner_principal == SERVICE_PRINCIPAL_ID and bundle.status == "ready"
    assert [item.status for item in bundle.keywords] == ["matched", "no_match_above_threshold"]
    matched = bundle.keywords[0]
    assert matched.query_text == "blue shoulder insignia"
    assert matched.stated_facets == (("rank", "major"),)
    (entry,) = matched.entries
    assert entry.binding.decision is BindingDecision.ACCEPTED
    assert "facet:rank=major" in entry.binding.matched_facts
    assert "facet_unconstrained:season" in entry.annotations
    assert entry.blob.blob_id == env.digest
    assert (entry.blob.media_type, entry.blob.width, entry.blob.height) == ("image/png", 4, 3)
    assert entry.scores.raw_cosine == pytest.approx(1.0)
    assert [item.blob_id for item in bundle.editor_projection] == [env.digest]
    assert bundle.editor_projection[0].allowed_transfers == {"geometry"}
    # One embedding call carries every normalized keyword of the request.
    assert embedding.input_kinds.count("query") == 1
    assert embedding.inputs[-1] == ("blue shoulder insignia", "unrelated landmark")
    # The threshold set binds the profile values, never client values.
    threshold = bundle.threshold_set
    assert (
        threshold.min_dense_cosine,
        threshold.per_keyword_max_references,
        threshold.candidate_window,
        threshold.min_rights_validity_seconds,
        threshold.max_blob_bytes,
        threshold.allowed_media_types,
        threshold.cloud_retention_required,
    ) == (0.5, 3, 20, 60, 4_096, ("image/png",), True)
    assert (threshold.embedding_model, threshold.dimensions) == ("Qwen/Qwen3-Embedding-0.6B", 3)
    assert threshold.embedding_revision == env.runtime.retrieval.embedding_revision
    assert threshold.embedding_identity == await embedding.service_info()
    assert bundle.expires_at == NOW + timedelta(seconds=600)


@pytest.mark.parametrize("form", ["canonical_json_v1", "semantic_text_v2", "semantic_text_v3"])
async def test_bundle_threshold_set_binds_the_configured_text_projection(
    project_root: Path, project_tmp: Path, form: str
) -> None:
    async with _service(project_root, project_tmp, index={"text_projection": form}) as env:
        request = _request(_keyword("req-insignia", "blue shoulder insignia"))
        bundle = await env.service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
        active = env.service._active
        assert active is not None
        assert active.snapshot.descriptor.text_projection == form
    assert bundle.keywords[0].status == "matched"
    assert bundle.threshold_set.record_text_form == form
    assert bundle.threshold_set.version == "auto-threshold-set-v4"


async def test_auto_freeze_is_idempotent_per_principal_job_and_ledger_con_03(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _KeywordEmbedding()
    async with _service(project_root, project_tmp, embedding=embedding) as env:
        service = env.service
        composed = unicodedata.normalize("NFC", "Hòa Bình insignia")
        first = await service.freeze_auto_bundle(
            _request(_keyword("req-1", composed)), principal_id=SERVICE_PRINCIPAL_ID
        )
        # An equivalent spelling (NFD, other whitespace) is the same normalized request.
        decomposed = unicodedata.normalize("NFD", composed).replace(" ", "\u3000")
        replayed = await service.freeze_auto_bundle(
            _request(_keyword("req-1", decomposed)), principal_id=SERVICE_PRINCIPAL_ID
        )
        assert replayed == first
        # Invisible default-ignorable characters (VS16, CGJ) and a braille blank are the
        # same normalized request too (R3-A2 T3), so a retry never hits a conflict.
        invisible = composed.replace("a", "a\u034f", 1).replace(" ", "\u2800") + "\ufe0f"
        assert (
            await service.freeze_auto_bundle(
                _request(_keyword("req-1", invisible)), principal_id=SERVICE_PRINCIPAL_ID
            )
            == first
        )
        assert embedding.input_kinds.count("query") == 1
        await _expect_error(
            service.freeze_auto_bundle(
                _request(_keyword("req-1", "another keyword")), principal_id=SERVICE_PRINCIPAL_ID
            ),
            409,
            "idempotency_conflict",
        )
        # Decision D2: the destination is part of the idempotency key, so the same job
        # and ledger for the cloud is its own operation, never a conflict with the local one.
        cloud = await service.freeze_auto_bundle(
            _request(_keyword("req-1", composed), destination="cloud"),
            principal_id=SERVICE_PRINCIPAL_ID,
        )
        assert cloud.destination == "cloud" and cloud.bundle_id != first.bundle_id
        assert (
            await service.freeze_auto_bundle(
                _request(_keyword("req-1", composed), destination="cloud"),
                principal_id=SERVICE_PRINCIPAL_ID,
            )
            == cloud
        )
        # Another principal never sees or replays this principal's bundle (ATK-ID-04).
        foreign = await service.freeze_auto_bundle(
            _request(_keyword("req-1", composed)), principal_id="other-principal"
        )
        assert foreign.bundle_id != first.bundle_id
        assert (
            await service.get_auto_bundle(foreign.bundle_id, principal_id=SERVICE_PRINCIPAL_ID)
            is None
        )
        assert (
            await service.get_auto_bundle(first.bundle_id, principal_id="other-principal") is None
        )
        assert (
            await service.get_auto_bundle(first.bundle_id, principal_id=SERVICE_PRINCIPAL_ID)
            == first
        )
        assert (
            await service.get_auto_bundle(
                "../" + first.bundle_id, principal_id=SERVICE_PRINCIPAL_ID
            )
            is None
        )
        # Local, cloud and the other principal's operation: one record each.
        assert len(_operation_files(service)) == 3


async def test_concurrent_identical_freezes_share_one_bundle_and_jobs_overlap(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _KeywordEmbedding(query_delay_seconds=0.05)
    async with _service(project_root, project_tmp, embedding=embedding) as env:
        service = env.service
        request = _request(_keyword("req-1", "blue shoulder insignia"))
        bundles = await asyncio.gather(
            *(
                service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
                for _ in range(3)
            )
        )
        assert all(bundle == bundles[0] for bundle in bundles)
        assert embedding.input_kinds.count("query") == 1
        # Independent jobs are admitted together, not serialized behind one lock.
        embedding.max_active = 0
        independent = await asyncio.gather(
            *(
                service.freeze_auto_bundle(
                    _request(_keyword("req-1", "blue shoulder insignia"), job_id=f"job-{index}"),
                    principal_id=SERVICE_PRINCIPAL_ID,
                )
                for index in range(2, 4)
            )
        )
        assert embedding.max_active == 2
        assert len({bundle.bundle_id for bundle in independent}) == 2
        assert service._auto_bundle_locks == {} and service._auto_bundle_lock_users == {}


async def test_auto_freeze_keeps_the_snapshot_captured_at_admission_con_01(
    project_root: Path, project_tmp: Path
) -> None:
    gate = asyncio.Event()
    embedding = _KeywordEmbedding(gate=gate)
    async with _service(project_root, project_tmp, embedding=embedding) as env:
        service, store = env.service, env.store
        first = (await service.get_index_status()).active_revision
        task = asyncio.create_task(
            service.freeze_auto_bundle(
                _request(_keyword("req-1", "blue shoulder insignia")),
                principal_id=SERVICE_PRINCIPAL_ID,
            )
        )
        await asyncio.wait_for(embedding.query_started.wait(), timeout=5)
        head = store.get_current("applicability-1")
        assert head is not None and isinstance(head.payload, ApplicabilityPayload)
        revised = ApplicabilityPayload(
            applicability_id="applicability-1",
            subject_id="asset-1",
            facets={
                **head.payload.facets,
                "locale": FacetValue(state=FacetState.KNOWN, value="vi-VN"),
            },
        )
        store.create_version(
            index_fixture._record(
                revised,
                version_id="applicability-1-v2",
                revision_number=2,
                revision_of=head.version_id,
            ),
            actor_id="curator-1",
            idempotency_key="revise-applicability",
            expected_version_id=head.version_id,
        )
        second = await _activate(service, key="rebuild")
        assert second != first
        gate.set()
        bundle = await asyncio.wait_for(task, timeout=10)
    assert bundle.snapshot_id == first
    assert bundle.keywords[0].status == "matched"


# Production service: failure paths (ATK-ID-02, ID-06, ID-07, PRO-03, PRO-04).


@pytest.mark.parametrize("drift", ["withdrawn", "open_conflict"])
async def test_auto_freeze_refuses_evidence_that_is_no_longer_current_id_06(
    project_root: Path, project_tmp: Path, drift: str
) -> None:
    async with _service(project_root, project_tmp) as env:
        store = env.store
        head = store.get_current("asset-1")
        concept = store.get_current("concept-1")
        assert head is not None and concept is not None
        if drift == "withdrawn":
            store.create_version(
                index_fixture._record(
                    head.payload,
                    version_id="asset-1-v2",
                    revision_number=2,
                    revision_of=head.version_id,
                    lifecycle=KnowledgeLifecycleState.WITHDRAWN,
                ),
                actor_id="curator-1",
                idempotency_key="withdraw-asset",
                expected_version_id=head.version_id,
            )
            expected = "evidence_not_current"
        else:
            conflict = index_fixture._record(
                ConflictPayload(
                    conflict_id="conflict-auto",
                    conflict_type="identity",
                    summary="Disputed asset",
                    member_record_ids=(head.record_id, concept.record_id),
                    member_version_ids={
                        head.record_id: head.version_id,
                        concept.record_id: concept.version_id,
                    },
                ),
                lifecycle=KnowledgeLifecycleState.DRAFT,
                review=ReviewState.DRAFT,
            )
            index_fixture._write(store, (conflict,))
            expected = "open_conflict"
        await _expect_error(
            env.service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            409,
            expected,
        )
        assert _operation_files(env.service) == []


async def test_auto_route_is_disabled_by_default_and_keeps_the_layout(
    project_root: Path, project_tmp: Path
) -> None:
    disabled = {
        "enabled": False,
        "principals": {"correction_retrieval": {"api_key_file": None, "scopes": list(ALL_SCOPES)}},
    }
    async with _service(project_root, project_tmp, auto=disabled, activate=False) as env:
        service = env.service
        assert not service._paths.auto_bundles.exists()
        assert not service._paths.auto_bundle_operations.exists()
        await _expect_error(
            service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            503,
            "auto_bundles_disabled",
        )
        await _expect_error(
            service.get_auto_bundle(UNUSED_BUNDLE_ID, principal_id=SERVICE_PRINCIPAL_ID),
            503,
            "auto_bundles_disabled",
        )
        await _expect_error(
            service.read_auto_bundle_blob(
                UNUSED_BUNDLE_ID, "a" * 64, principal_id=SERVICE_PRINCIPAL_ID
            ),
            503,
            "auto_bundles_disabled",
        )


async def test_configured_keyword_limit_is_enforced_before_embedding(
    project_root: Path, project_tmp: Path
) -> None:
    # The test profile sets max_keywords=4 (the dev profile ships 8): five keywords are
    # refused before any query embedding or operation record, four are accepted.
    embedding = _KeywordEmbedding({})
    async with _service(project_root, project_tmp, embedding=embedding) as env:
        assert env.runtime.auto_bundle.max_keywords == 4
        five = [_keyword(f"req-{index}", f"keyword {index}") for index in range(5)]
        await _expect_error(
            env.service.freeze_auto_bundle(_request(*five), principal_id=SERVICE_PRINCIPAL_ID),
            422,
            "keyword_limit_exceeded",
        )
        assert not embedding.query_started.is_set()
        assert _operation_files(env.service) == []
        bundle = await env.service.freeze_auto_bundle(
            _request(*five[:4]), principal_id=SERVICE_PRINCIPAL_ID
        )
        assert len(bundle.keywords) == 4


async def test_auto_freeze_requires_an_active_index(project_root: Path, project_tmp: Path) -> None:
    async with _service(project_root, project_tmp, activate=False) as env:
        assert env.service._paths.auto_bundles.is_dir()
        await _expect_error(
            env.service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            409,
            "index_not_active",
        )
        assert _operation_files(env.service) == []


async def test_auto_freeze_refuses_another_embedding_identity_id_02(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        runtime = env.runtime
        # The active snapshot was built with the profile revision; a query embedded by
        # another revision is not comparable with it.
        service._runtime = replace(
            runtime,
            retrieval=runtime.retrieval.model_copy(update={"embedding_revision": "other-revision"}),
        )
        await _expect_error(
            service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            409,
            "embedding_identity_mismatch",
        )


async def test_cloud_destination_is_gated_by_profile_and_rights_id_07(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        bundle = await env.service.freeze_auto_bundle(
            _request(destination="cloud"), principal_id=SERVICE_PRINCIPAL_ID
        )
    (keyword,) = bundle.keywords
    assert keyword.status == "no_match_above_threshold"
    assert [drop.reason for drop in keyword.drops] == ["dropped_cloud_rights"]
    assert bundle.editor_projection == () and bundle.destination == "cloud"
    (project_tmp / "disabled").mkdir()
    async with _service(
        project_root, project_tmp / "disabled", bundle={"cloud_projection_enabled": False}
    ) as env:
        await _expect_error(
            env.service.freeze_auto_bundle(
                _request(destination="cloud"), principal_id=SERVICE_PRINCIPAL_ID
            ),
            422,
            "cloud_projection_disabled",
        )


async def test_auto_freeze_deadline_is_the_public_request_timeout(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _KeywordEmbedding(gate=asyncio.Event())
    async with _service(
        project_root, project_tmp, embedding=embedding, api={"public_request_timeout_ms": 100}
    ) as env:
        await _expect_error(
            env.service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            504,
            "retrieval_timeout",
        )
        assert _operation_files(env.service) == []
        assert env.service._auto_bundle_locks == {}


async def test_oversized_blob_is_dropped_at_freeze_pro_03(
    project_root: Path, project_tmp: Path
) -> None:
    data = _png()
    auto = {"blobs": {"max_blob_bytes": len(data) - 1, "allowed_media_types": ["image/png"]}}
    async with _service(project_root, project_tmp, data=data, auto=auto) as env:
        bundle = await env.service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
    (keyword,) = bundle.keywords
    assert keyword.status == "no_match_above_threshold"
    assert [(drop.reason, drop.reason_codes) for drop in keyword.drops] == [
        ("dropped_blob_too_large", ("blob_exceeds_byte_bound",))
    ]


async def test_pixel_bound_drops_only_that_candidate_at_freeze_d7(
    project_root: Path, project_tmp: Path
) -> None:
    # Decision D7: the configured pixel bound is a size bound like the byte bound; the
    # 4x3 blob is over a non-default 11-pixel bound, so it is dropped, not a 409.
    async with _service(project_root, project_tmp) as env:
        service, runtime = env.service, env.runtime
        service._runtime = replace(
            runtime,
            import_limits=runtime.import_limits.model_copy(update={"max_image_pixels": 11}),
        )
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        (keyword,) = bundle.keywords
        assert keyword.status == "no_match_above_threshold"
        assert [(drop.reason, drop.reason_codes) for drop in keyword.drops] == [
            ("dropped_blob_too_large", ("blob_exceeds_pixel_bound",))
        ]
        # The same bound at serving time: a bundle frozen under the 12-pixel bound is
        # refused with 409 blob_unavailable once the profile bound drops below it.
        service._runtime = runtime
        served = await service.freeze_auto_bundle(
            _request(job_id="job-pixels"), principal_id=SERVICE_PRINCIPAL_ID
        )
        service._runtime = replace(
            runtime,
            import_limits=runtime.import_limits.model_copy(update={"max_image_pixels": 11}),
        )
        await _expect_error(
            service.read_auto_bundle_blob(
                served.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
            ),
            409,
            "blob_unavailable",
        )


@pytest.mark.parametrize("case", ["svg", "jpeg_as_png", "missing", "gif"])
async def test_selected_blob_that_is_not_its_raster_fails_closed_pro_04(
    project_root: Path, project_tmp: Path, case: str
) -> None:
    # The asset declares image/png in every case; the stored bytes disagree or are absent.
    data = {
        "svg": b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3"></svg>',
        "jpeg_as_png": _jpeg(),
        "missing": _png(),
        "gif": b"GIF89a" + b"\x00" * 32,
    }[case]
    async with _service(project_root, project_tmp, data=data, import_blob=case != "missing") as env:
        await _expect_error(
            env.service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            409,
            "blob_integrity_failed",
        )
        assert _operation_files(env.service) == []


async def test_stored_bundle_tampering_and_lost_bundle_fail_closed(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        request = _request()
        bundle = await service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
        path = service._paths.auto_bundles / f"{bundle.bundle_id}.json"
        stored = json.loads(path.read_text(encoding="utf-8"))
        stored["threshold_set"]["min_dense_cosine"] = -1.0
        path.write_text(json.dumps(stored), encoding="utf-8")
        await _expect_error(
            service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID),
            500,
            "auto_bundle_invalid",
        )
        path.unlink()
        await _expect_error(
            service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID),
            500,
            "auto_bundle_ledger_inconsistent",
        )


async def test_existing_v3_operation_gets_the_typed_refusal_and_is_never_refrozen(
    project_root: Path, project_tmp: Path
) -> None:
    """Decision 740, pre-mortem item 8: a stored v3 operation is neither parsed nor rebuilt."""
    import hashlib

    embedding = _KeywordEmbedding()
    async with _service(project_root, project_tmp, embedding=embedding) as env:
        service = env.service
        request = _request()
        bundle = await service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
        directory = service._paths.auto_bundles
        path = directory / f"{bundle.bundle_id}.json"
        file_path = directory / f"{bundle.bundle_id}.file.json"
        stored = json.loads(path.read_text(encoding="utf-8"))
        stored["contract_version"] = "auto_reference_bundle_v3"
        data = json.dumps(stored).encode("utf-8")
        path.write_bytes(data)
        record = json.loads(file_path.read_text(encoding="utf-8"))
        record.update(byte_size=len(data), sha256=hashlib.sha256(data).hexdigest())
        file_path.write_text(json.dumps(record), encoding="utf-8")

        def snapshot() -> dict[str, bytes]:
            return {
                str(item): item.read_bytes()
                for folder in (directory, service._paths.auto_bundle_operations)
                for item in sorted(folder.glob("*.json"))
            }

        before = snapshot()
        embedding.query_started.clear()
        for body in (request, _request(_keyword("req-other", "another query"))):
            expected = (
                (409, "bundle_contract_version_unsupported")
                if body is request
                else (409, "idempotency_conflict")
            )
            await _expect_error(
                service.freeze_auto_bundle(body, principal_id=SERVICE_PRINCIPAL_ID), *expected
            )
        await _expect_error(
            service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID),
            409,
            "bundle_contract_version_unsupported",
        )
        assert snapshot() == before  # files untouched, nothing re-frozen under the same key
        assert not embedding.query_started.is_set()  # no retrieval work was started


# Blob route through the real identity middleware (ATK-ID-04, PRO-02..06).


def _auto_app(
    service: object,
    *,
    store: KnowledgeStore,
    scopes: tuple[str, ...] = ALL_SCOPES,
    enable_curation: bool = False,
) -> tuple[Any, Any]:
    """Return (plain app, app behind the real identity middleware).

    ``service`` serves as both the production and the auto-bundle service. The curator
    authorizer is a test double that mints a curator for every request, the worst case
    (like the development loopback authorizer).
    """

    settings = api_fixture._api_settings(
        enable_index=True,
        enable_retrieval=True,
        enable_bundles=True,
        enable_asset_regions=enable_curation,
        enable_conflicts=enable_curation,
        max_request_bytes=1_048_576,
        max_response_bytes=1_048_576,
    )
    app = create_knowledge_app(
        store=store,
        import_limits=api_fixture._import_limits(),
        api_settings=settings,
        public_runtime=api_fixture._public_runtime(
            production_enabled=True,
            asset_regions=enable_curation,
            conflicts=enable_curation,
        ),
        record_scan_limit=17,
        authorizer=api_fixture.FixedAuthorizer(GatewayPrincipal("curator-7")),
        production_service=service,  # type: ignore[arg-type]
        auto_bundle_service=service,  # type: ignore[arg-type]
    )
    wrapped = KnowledgeServiceIdentityMiddleware(
        service_app=app,
        curator_app=app,
        expected_authorization=f"Bearer {SERVICE_KEY}".encode("ascii"),
        principal_id=SERVICE_PRINCIPAL_ID,
        scopes=scopes,
    )
    return app, wrapped


def _async_client(app: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1")


_SET_VALUED_FIELDS = frozenset(
    {
        "granted_actions",
        "allowed_transfers",
        "prohibited_transfers",
        "requested_transfers",
        "required_rights_actions",
    }
)


def _set_valued_lists(document: object) -> Iterator[list[str]]:
    """Yield every wire list that carries a frozenset field of the bundle models."""

    if isinstance(document, dict):
        for key, value in document.items():
            if key in _SET_VALUED_FIELDS:
                assert isinstance(value, list)
                yield value
            else:
                yield from _set_valued_lists(value)
    elif isinstance(document, list):
        for item in document:
            yield from _set_valued_lists(item)


async def test_blob_route_serves_member_blobs_with_bound_headers(
    project_root: Path, project_tmp: Path
) -> None:
    data = _png()
    async with _service(project_root, project_tmp, data=data) as env:
        _, app = _auto_app(env.service, store=env.store)
        async with _async_client(app) as client:
            created = await client.post(
                AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=SERVICE_HEADERS
            )
            assert created.status_code == 200, created.text
            bundle = AutoReferenceBundle.model_validate(created.json())
            read = await client.get(
                f"{AUTO_BUNDLE_ROUTE_PREFIX}/{bundle.bundle_id}", headers=SERVICE_HEADERS
            )
            # One bundle has one byte form: the read returns the creation bytes, and those
            # are the canonical encoding (sorted keys and set members), independent of the
            # process hash seed that orders frozenset iteration.
            assert read.status_code == 200 and read.content == created.content
            assert created.headers["content-type"] == "application/json"
            assert created.content == canonical_json_bytes(bundle.model_dump(mode="python"))
            set_lists = list(_set_valued_lists(created.json()))
            assert any(len(values) > 1 for values in set_lists)
            assert all(values == sorted(values) for values in set_lists)
            blob = await client.get(
                f"{AUTO_BUNDLE_ROUTE_PREFIX}/{bundle.bundle_id}/blobs/{env.digest}",
                headers=SERVICE_HEADERS,
            )
    assert blob.status_code == 200 and blob.content == data
    assert blob.headers["content-type"] == "image/png"
    assert blob.headers["x-content-sha256"] == hashlib.sha256(blob.content).hexdigest()
    assert blob.headers["cache-control"] == "no-store"
    assert blob.headers["x-content-type-options"] == "nosniff"
    # ATK-PRO-06: no filesystem location reaches the bundle.
    text = created.text
    for location in (env.runtime.blob_root, env.runtime.database_path, project_tmp):
        assert str(location) not in text
        assert json.dumps(str(location))[1:-1] not in text
    assert "blob_root" not in text and "bundle_path" not in text


async def test_blob_route_refuses_foreign_unlisted_and_malformed_ids_pro_02_id_04(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        foreign = await service.freeze_auto_bundle(_request(), principal_id="other-principal")
        await _expect_error(
            service.read_auto_bundle_blob(
                foreign.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
            ),
            404,
            "bundle_not_found",
        )
        await _expect_error(
            service.read_auto_bundle_blob(
                bundle.bundle_id, "f" * 64, principal_id=SERVICE_PRINCIPAL_ID
            ),
            404,
            "blob_not_found",
        )
        for malformed in ("../" + env.digest, env.digest.upper(), env.digest + "/x", ""):
            await _expect_error(
                service.read_auto_bundle_blob(
                    bundle.bundle_id, malformed, principal_id=SERVICE_PRINCIPAL_ID
                ),
                404,
                "blob_not_found",
            )
        _, app = _auto_app(service, store=env.store)
        async with _async_client(app) as client:
            prefix = f"{AUTO_BUNDLE_ROUTE_PREFIX}/{bundle.bundle_id}/blobs"
            for path in (
                f"{prefix}/..%2F..%2F{env.digest}",
                f"{prefix}/{env.digest.upper()}",
                f"{prefix}/{env.digest}/",
                f"{AUTO_BUNDLE_ROUTE_PREFIX}/{bundle.bundle_id}/../{env.digest}",
            ):
                refused = await client.get(path, headers=SERVICE_HEADERS)
                assert refused.status_code in {403, 404}, (path, refused.text)
                assert refused.content != _png()
            missing = await client.get(
                f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}", headers=SERVICE_HEADERS
            )
            assert missing.status_code == 404
            assert missing.json()["error"]["code"] == "bundle_not_found"


@pytest.mark.parametrize("separator", ["\\", "/"])
async def test_separator_identifiers_are_refused_pro_05(
    project_root: Path, project_tmp: Path, separator: str
) -> None:
    # Identifiers are allowlisted strings, never paths: a Windows or POSIX separator in a
    # job, requirement, bundle or blob id is refused on every surface that takes one.
    for field in ("job_id", "requirement_id"):
        body = _request_body()
        target = body if field == "job_id" else body["keywords"][0]  # type: ignore[index]
        target[field] = f"uniforms{separator}vietnam{separator}asset-01"  # type: ignore[index]
        with pytest.raises(ValueError, match=field):
            AutoBundleRequest.model_validate(body)
    async with _service(project_root, project_tmp) as env:
        service = env.service
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        assert separator not in bundle.bundle_id
        for bundle_id in (
            f"{bundle.bundle_id}{separator}..",
            f"..{separator}{bundle.bundle_id}",
            bundle.bundle_id.replace("-", separator, 1),
        ):
            assert (
                await service.get_auto_bundle(bundle_id, principal_id=SERVICE_PRINCIPAL_ID) is None
            )
        for blob_id in (
            f"..{separator}{env.digest[3:]}",
            f"{env.digest[:32]}{separator}{env.digest[33:]}",
        ):
            await _expect_error(
                service.read_auto_bundle_blob(
                    bundle.bundle_id, blob_id, principal_id=SERVICE_PRINCIPAL_ID
                ),
                404,
                "blob_not_found",
            )
        encoded = "%5C" if separator == "\\" else "%2F"
        _, app = _auto_app(service, store=env.store)
        async with _async_client(app) as client:
            prefix = f"{AUTO_BUNDLE_ROUTE_PREFIX}/{bundle.bundle_id}"
            paths = [
                f"{prefix}/blobs/..{encoded}..{encoded}{env.digest}",
                f"{AUTO_BUNDLE_ROUTE_PREFIX}/{bundle.bundle_id}{encoded}..",
            ]
            if separator == "\\":
                # A decoded %2F is a real "/" and names the genuine route, so only the
                # backslash form is a foreign separator here.
                paths.append(f"{prefix}{encoded}blobs{encoded}{env.digest}")
            for path in paths:
                refused = await client.get(path, headers=SERVICE_HEADERS)
                assert refused.status_code in {403, 404}, (path, refused.text)
                assert refused.content != _png()
                assert refused.headers.get("x-content-sha256") is None
            posted = await client.post(
                AUTO_BUNDLE_ROUTE_PREFIX,
                json=_request_body(job_id=f"job{separator}1"),
                headers=SERVICE_HEADERS,
            )
            assert posted.status_code == 422, posted.text


async def test_blob_route_rechecks_expiry_bounds_integrity_and_currentness(
    project_root: Path, project_tmp: Path
) -> None:
    clock = _Clock()
    async with _service(project_root, project_tmp, clock=clock) as env:
        service, runtime, digest = env.service, env.runtime, env.digest
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)

        async def read() -> object:
            return await service.read_auto_bundle_blob(
                bundle.bundle_id, digest, principal_id=SERVICE_PRINCIPAL_ID
            )

        data, blob = await read()  # type: ignore[misc]
        assert hashlib.sha256(data).hexdigest() == blob.blob_id == digest
        # Serving bounds are the current profile, not the bounds at freeze time.
        for blobs in (
            {"max_blob_bytes": blob.byte_size - 1, "allowed_media_types": ("image/png",)},
            {"max_blob_bytes": 4_096, "allowed_media_types": ("image/jpeg",)},
        ):
            service._runtime = replace(
                runtime,
                auto_bundle=runtime.auto_bundle.model_copy(
                    update={"blobs": runtime.auto_bundle.blobs.model_copy(update=blobs)}
                ),
            )
            await _expect_error(read(), 409, "blob_unavailable")
        service._runtime = runtime
        blob_path = next(runtime.blob_root.rglob(digest))
        original = blob_path.read_bytes()
        blob_path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        await _expect_error(read(), 409, "blob_unavailable")
        blob_path.write_bytes(original)
        assert (await read())[0] == original  # type: ignore[index]
        head = env.store.get_current("asset-1")
        assert head is not None
        env.store.create_version(
            index_fixture._record(
                head.payload,
                version_id="asset-1-v2",
                revision_number=2,
                revision_of=head.version_id,
                lifecycle=KnowledgeLifecycleState.WITHDRAWN,
            ),
            actor_id="curator-1",
            idempotency_key="withdraw-after-freeze",
            expected_version_id=head.version_id,
        )
        await _expect_error(read(), 409, "evidence_not_current")
        clock.now = bundle.expires_at
        await _expect_error(read(), 410, "bundle_expired")


# Current authorization heads (R3-A2 T1): one table over every serving surface.

_T1_DRIFTS = (
    "editor_right_revoked",
    "rights_withdrawn",
    "cloud_right_revoked",
    "rights_expire_inside_horizon",
    "transfer_narrowed",
    "rights_reapproved_unchanged",
)


def _apply_authorization_drift(store: KnowledgeStore, drift: str) -> None:
    """Revise rights-1 or transfer-1 in the store after the snapshot was built.

    Every drift except ``rights_reapproved_unchanged`` changes what the snapshot copy
    authorized; that one re-approves the identical payload as a new version.
    """

    rights = store.get_current("rights-1")
    transfer = store.get_current("transfer-1")
    assert rights is not None and isinstance(rights.payload, RightsPolicyPayload)
    assert transfer is not None
    policy = rights.payload.rights_policy
    head: KnowledgeRecord = rights
    payload: RightsPolicyPayload | TransferPolicyPayload = rights.payload
    lifecycle = KnowledgeLifecycleState.ACTIVE
    changes: dict[str, object] = {}
    if drift == "editor_right_revoked":
        changes["permissions"] = {
            **policy.permissions,
            RightsAction.USE_AS_EDITOR_INPUT: RightsDecision.DENIED,
        }
    elif drift == "cloud_right_revoked":
        changes["permissions"] = {
            **policy.permissions,
            RightsAction.SEND_TO_CLOUD: RightsDecision.DENIED,
        }
    elif drift == "rights_expire_inside_horizon":
        # Inside the 60 s freeze horizon of the test profile.
        changes["expires_at"] = NOW + timedelta(seconds=10)
    elif drift == "rights_withdrawn":
        lifecycle = KnowledgeLifecycleState.WITHDRAWN
    elif drift == "transfer_narrowed":
        head = transfer
        payload = TransferPolicyPayload(
            transfer_policy_id="transfer-1",
            subject_id="asset-1",
            transfer_policy=TransferPolicy(allowed_properties=frozenset({"color"})),
        )
    else:
        assert drift == "rights_reapproved_unchanged"
    if changes:
        # The store requires a new nested version identity for changed rights content.
        changes["version_id"] = "rights-reference-v2"
        payload = RightsPolicyPayload(
            rights_policy=RightsPolicy.model_validate(
                {**policy.model_dump(mode="python"), **changes}
            )
        )
    store.create_version(
        index_fixture._record(
            payload,
            domain=head.domain,
            version_id=f"{head.record_id}-v2",
            revision_number=2,
            revision_of=head.version_id,
            lifecycle=lifecycle,
        ),
        actor_id="curator-1",
        idempotency_key=f"drift-{drift}",
        expected_version_id=head.version_id,
    )


@pytest.mark.parametrize("drift", _T1_DRIFTS)
@pytest.mark.parametrize("surface", ["auto_freeze", "blob_route", "curator_freeze"])
async def test_current_rights_and_transfer_heads_gate_every_surface_t1(
    project_root: Path, project_tmp: Path, surface: str, drift: str
) -> None:
    # Invariant: a selected candidate is served or frozen only while its current rights
    # and transfer-policy heads are ACTIVE, APPROVED and equal to the snapshot copy.
    refused = drift != "rights_reapproved_unchanged"
    destination = "cloud" if drift == "cloud_right_revoked" else "local"
    if surface == "curator_freeze":
        runtime = index_fixture._production_runtime(project_root, project_tmp)
        store = KnowledgeStore(
            project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
        )
        index_fixture._write(store, tuple(_cloud_rights_corpus(index_fixture._corpus())))
        service = ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=index_fixture._ProductionEmbedding(),
            now=lambda: NOW,
        )
        try:
            request = await index_fixture._d7a_selected_freeze(service)
            _apply_authorization_drift(store, drift)
            freeze = service.freeze_bundle(request, actor_id="curator-1", idempotency_key="t1")
            if refused:
                await _expect_error(freeze, 409, "evidence_not_current")
                assert not service._bundle_operation_path("t1").exists()
            else:
                assert (await freeze).status.value == "ready"
        finally:
            await service.close()
        return
    async with _service(project_root, project_tmp, cloud_rights=True) as env:
        service = env.service
        if surface == "blob_route":
            bundle = await service.freeze_auto_bundle(
                _request(destination=destination), principal_id=SERVICE_PRINCIPAL_ID
            )
            assert bundle.keywords[0].entries, bundle.keywords[0].drops
            _apply_authorization_drift(env.store, drift)
            read = service.read_auto_bundle_blob(
                bundle.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
            )
            if refused:
                await _expect_error(read, 409, "evidence_not_current")
            else:
                data, _ = await read
                assert hashlib.sha256(data).hexdigest() == env.digest
            return
        _apply_authorization_drift(env.store, drift)
        freeze = service.freeze_auto_bundle(
            _request(destination=destination), principal_id=SERVICE_PRINCIPAL_ID
        )
        if refused:
            await _expect_error(freeze, 409, "evidence_not_current")
            assert _operation_files(service) == []
        else:
            bundle = await freeze
            (entry,) = bundle.keywords[0].entries
            assert entry.rights.policy_id == "rights-1"
            assert entry.transfer.policy_id == "transfer-1"


async def test_cloud_blob_route_follows_the_current_cloud_profile_t1(
    project_root: Path, project_tmp: Path
) -> None:
    # Sibling of T1: the cloud check on the blob route uses the current profile too. A
    # cloud bundle frozen while retention was not required stops serving once it is, and
    # every cloud bundle stops serving when cloud projection is switched off.
    async with _service(
        project_root,
        project_tmp,
        cloud_rights=True,
        cloud_retention=None,
        bundle={"require_cloud_retention_permission": False},
    ) as env:
        service, runtime = env.service, env.runtime
        bundle = await service.freeze_auto_bundle(
            _request(destination="cloud"), principal_id=SERVICE_PRINCIPAL_ID
        )
        assert bundle.keywords[0].entries and not bundle.threshold_set.cloud_retention_required

        async def read() -> object:
            return await service.read_auto_bundle_blob(
                bundle.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
            )

        assert (await read())[1].blob_id == env.digest  # type: ignore[index]
        service._runtime = replace(
            runtime,
            bundle=runtime.bundle.model_copy(update={"require_cloud_retention_permission": True}),
        )
        await _expect_error(read(), 409, "evidence_not_current")
        service._runtime = replace(
            runtime, bundle=runtime.bundle.model_copy(update={"cloud_projection_enabled": False})
        )
        await _expect_error(read(), 409, "blob_unavailable")


# Idempotency and expiry (decision D2), lifecycle, deadline and frozen read bound (T7).


async def test_expired_bundle_replay_is_410_and_never_refrozen_d2(
    project_root: Path, project_tmp: Path
) -> None:
    clock = _Clock()
    embedding = _KeywordEmbedding()
    async with _service(project_root, project_tmp, clock=clock, embedding=embedding) as env:
        service = env.service
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        operations = _operation_files(service)
        stored = sorted(service._paths.auto_bundles.glob("*.json"))
        clock.now = bundle.expires_at - timedelta(microseconds=1)
        assert (
            await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
            == bundle
        )
        clock.now = bundle.expires_at
        await _expect_error(
            service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            410,
            "bundle_expired",
        )
        await _expect_error(
            service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID),
            410,
            "bundle_expired",
        )
        # Other content under the same key is still a conflict, not a refreeze.
        await _expect_error(
            service.freeze_auto_bundle(
                _request(_keyword("req-1", "another keyword")), principal_id=SERVICE_PRINCIPAL_ID
            ),
            409,
            "idempotency_conflict",
        )
        assert _operation_files(service) == operations
        assert sorted(service._paths.auto_bundles.glob("*.json")) == stored
        assert embedding.input_kinds.count("query") == 1


async def test_closed_service_refuses_every_auto_read_t7(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        await service.close()
        for call in (
            service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID),
            service.read_auto_bundle_blob(
                bundle.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
            ),
            service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
        ):
            await _expect_error(call, 503, "production_service_closed")


async def test_freeze_deadline_covers_the_currentness_recheck_t7(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _service(project_root, project_tmp) as env:
        service, runtime = env.service, env.runtime
        get_current = KnowledgeSnapshot.get_current

        def slow_get_current(snapshot: KnowledgeSnapshot, record_id: str) -> Any:
            if record_id == "asset-1":
                time.sleep(1.5)
            return get_current(snapshot, record_id)

        monkeypatch.setattr(KnowledgeSnapshot, "get_current", slow_get_current)
        service._runtime = replace(
            runtime, api=runtime.api.model_copy(update={"public_request_timeout_ms": 500})
        )
        started = time.monotonic()
        await _expect_error(
            service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID),
            504,
            "retrieval_timeout",
        )
        # The owned worker thread is drained before the error returns.
        assert time.monotonic() - started >= 1.5
        assert _operation_files(service) == []
        assert service._auto_bundle_locks == {}


@pytest.mark.parametrize("slow", ["heads", "blob"])
async def test_blob_route_deadline_covers_heads_and_decoding_t7(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, slow: str
) -> None:
    async with _service(project_root, project_tmp) as env:
        service, runtime, store = env.service, env.runtime, env.store
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        if slow == "heads":
            read_snapshot = store.read_snapshot

            @contextmanager
            def slow_snapshot(*args: Any, **kwargs: Any) -> Iterator[Any]:
                time.sleep(1.0)
                with read_snapshot(*args, **kwargs) as snapshot:
                    yield snapshot

            monkeypatch.setattr(store, "read_snapshot", slow_snapshot)
        else:
            read_blob = store.read_blob

            def slow_blob(*args: Any, **kwargs: Any) -> bytes:
                time.sleep(1.0)
                return read_blob(*args, **kwargs)

            monkeypatch.setattr(store, "read_blob", slow_blob)
        service._runtime = replace(
            runtime, api=runtime.api.model_copy(update={"public_request_timeout_ms": 300})
        )
        await _expect_error(
            service.read_auto_bundle_blob(
                bundle.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
            ),
            504,
            "blob_read_timeout",
        )


async def test_stored_bundle_is_read_with_its_frozen_bound_t7(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _service(project_root, project_tmp) as env:
        service, runtime = env.service, env.runtime
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        # A later, smaller derived storage bound (fewer keywords or references) must not
        # make an already frozen, unexpired bundle unreadable.
        monkeypatch.setattr(service, "_auto_bundle_file_max_bytes", lambda: 64)
        service._runtime = replace(
            runtime,
            auto_bundle=runtime.auto_bundle.model_copy(
                update={"max_keywords": 1, "per_keyword_max_references": 1}
            ),
        )
        assert (
            await service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID)
            == bundle
        )
        assert (
            await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
            == bundle
        )
        # The sidecar binds the exact stored bytes: a same-length edit is refused.
        path = service._paths.auto_bundles / f"{bundle.bundle_id}.json"
        original = path.read_bytes()
        path.write_bytes(original.replace(b'"ready"', b'"READY"', 1))
        await _expect_error(
            service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID),
            500,
            "auto_bundle_invalid",
        )
        path.write_bytes(original)
        # A bundle above the current response bound can never be served.
        service._runtime = replace(
            runtime, api=runtime.api.model_copy(update={"max_response_bytes": len(original) - 1})
        )
        await _expect_error(
            service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID),
            500,
            "auto_bundle_invalid",
        )


# Query length (T4): the index query bound and the contract cap agree.


def test_index_query_bound_above_the_contract_cap_is_refused_t4(project_root: Path) -> None:
    payload = _dev_payload(project_root)
    payload["knowledge"]["index"]["max_query_characters"] = 4_097
    with pytest.raises(ValueError, match="auto-bundle contract cap"):
        RuntimeSettings.model_validate(payload)
    payload["knowledge"]["auto_bundle"]["enabled"] = False
    payload["knowledge"]["auto_bundle"]["principals"]["correction_retrieval"]["api_key_file"] = None
    # A disabled route keeps the wider index bound valid for curator retrieval.
    assert RuntimeSettings.model_validate(payload).knowledge.index.max_query_characters == 4_097


async def test_configured_query_bound_applies_after_casefold_before_embedding_t4(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _KeywordEmbedding()
    async with _service(
        project_root, project_tmp, embedding=embedding, index={"max_query_characters": 2_048}
    ) as env:
        assert env.runtime.retrieval.max_query_characters == 2_048
        # 1500 input characters fold to 3000 ("ß" -> "ss"), over the 2048 bound.
        await _expect_error(
            env.service.freeze_auto_bundle(
                _request(_keyword("req-1", "ß" * 1_500)), principal_id=SERVICE_PRINCIPAL_ID
            ),
            422,
            "keyword_too_long",
        )
        assert not embedding.query_started.is_set()
        assert _operation_files(env.service) == []


# Identity: every curator route refuses the service principal (ATK-ID-08).


class _RecordingAutoService:
    """Test double for the auto-bundle service: records each call's principal."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.data = _png()

    async def freeze_auto_bundle(self, request: AutoBundleRequest, *, principal_id: str) -> Any:
        self.calls.append(("freeze", principal_id))
        return SimpleNamespace(model_dump=lambda mode: {"double": "freeze", "job": request.job_id})

    async def get_auto_bundle(self, bundle_id: str, *, principal_id: str) -> Any:
        self.calls.append(("get", principal_id))
        return SimpleNamespace(model_dump=lambda mode: {"double": "get", "bundle": bundle_id})

    async def read_auto_bundle_blob(
        self, bundle_id: str, blob_id: str, *, principal_id: str
    ) -> tuple[bytes, AutoBundleBlob]:
        self.calls.append(("blob", principal_id))
        return self.data, AutoBundleBlob(
            blob_id=hashlib.sha256(self.data).hexdigest(),
            media_type="image/png",
            width=4,
            height=3,
            byte_size=len(self.data),
        )

    async def close(self) -> None:
        return None


_PATH_PARAMETER = re.compile(r"\{([^}:]+)(?::[^}]+)?\}")


def _walk_routes(routes: Any, prefix: str = "") -> Iterator[tuple[str, frozenset[str]]]:
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path, frozenset(route.methods)
            continue
        # FastAPI 0.141 keeps an included router as one lazy branch whose context
        # carries the include prefix; walk it so nested routers are covered too.
        original = getattr(route, "original_router", None)
        context = getattr(route, "include_context", None)
        if original is not None and context is not None:
            yield from _walk_routes(original.routes, prefix + context.prefix)


def _route_requests(app: Any) -> list[tuple[str, str]]:
    walked = list(_walk_routes(app.routes))
    # Cross-check the walk against FastAPI's public schema generator.
    assert set(app.openapi()["paths"]) <= {path for path, _ in walked}
    requests: list[tuple[str, str]] = []
    for template, methods in walked:
        path = _PATH_PARAMETER.sub(
            lambda match: {
                "bundle_id": UNUSED_BUNDLE_ID,
                "blob_id": "2" * 64,
            }.get(match.group(1), "x"),
            template,
        )
        requests.extend((method, path) for method in sorted(methods))
    return requests


def _is_auto_route(path: str) -> bool:
    return path == AUTO_BUNDLE_ROUTE_PREFIX or path.startswith(AUTO_BUNDLE_ROUTE_PREFIX + "/")


def _marked(app: Any, *, principal: str = SERVICE_PRINCIPAL_ID, scopes: object = None) -> Any:
    """Test double of the identity middleware: injects the marker without a key."""

    async def marked(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            state = scope.setdefault("state", {})
            state[SERVICE_PRINCIPAL_STATE_KEY] = principal
            state[SERVICE_SCOPES_STATE_KEY] = frozenset(ALL_SCOPES) if scopes is None else scopes
        await app(scope, receive, send)

    return marked


def test_every_curator_route_refuses_the_service_identity_id_08(project_tmp: Path) -> None:
    store = api_fixture._store(project_tmp, project_tmp)
    auto = _RecordingAutoService()
    plain, wrapped = _auto_app(auto, store=store, enable_curation=True)
    requests = _route_requests(plain)
    curator = [(method, path) for method, path in requests if not _is_auto_route(path)]
    assert len(curator) > 20 and any(_is_auto_route(path) for _, path in requests)
    unauthenticated: set[str] = set()
    with (
        TestClient(wrapped, raise_server_exceptions=False) as client,
        TestClient(_marked(plain), raise_server_exceptions=False) as marked,
    ):
        for method, path in curator:
            # Layer 1: the identity middleware stops the service key before the app.
            response = client.request(method, path, headers=SERVICE_HEADERS)
            if path == "/health":
                assert response.status_code == 200
            else:
                assert response.status_code == 403, (method, path, response.text)
                assert response.json()["error"]["code"] == "service_identity_forbidden"
            # Layer 2: a marked request never reaches a curator identity in the app.
            response = marked.request(method, path)
            if response.status_code == 403 and (
                response.json()["error"]["code"] == "service_identity_forbidden"
            ):
                continue
            unauthenticated.add(path)
        assert auto.calls == []
        for method, path in requests:
            if _is_auto_route(path):
                response = client.request(
                    method, path, headers=SERVICE_HEADERS, json=_request_body()
                )
                assert response.status_code == 200, (method, path, response.text)
    # Only the public liveness and runtime-config routes carry no curator dependency.
    assert unauthenticated == {"/health", "/runtime-config.json"}
    assert [principal for _, principal in auto.calls] == [SERVICE_PRINCIPAL_ID] * 3


@pytest.mark.parametrize(
    ("principal", "scopes"),
    [
        (None, None),
        ("someone-else", frozenset(ALL_SCOPES)),
        (SERVICE_PRINCIPAL_ID, set(ALL_SCOPES)),
        (SERVICE_PRINCIPAL_ID, frozenset({"auto_bundles:read"})),
    ],
)
def test_auto_routes_require_the_marked_principal_and_scope(
    project_tmp: Path, principal: str | None, scopes: object
) -> None:
    auto = _RecordingAutoService()
    plain, _ = _auto_app(auto, store=api_fixture._store(project_tmp, project_tmp))
    app = plain if principal is None else _marked(plain, principal=principal, scopes=scopes)
    with TestClient(app, raise_server_exceptions=False) as client:
        created = client.post(AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body())
        blob = client.get(f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}/blobs/{'2' * 64}")
    for response in (created, blob):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "service_identity_required"
    assert auto.calls == []


class _RaisingAutoService(_RecordingAutoService):
    """Auto-bundle double whose freeze raises the given error (a labelled test double)."""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    async def freeze_auto_bundle(self, request: AutoBundleRequest, *, principal_id: str) -> Any:
        raise self.error


_DETAILS = {"measured_bytes": 9, "bound_bytes": 5}


@pytest.mark.parametrize(
    ("error", "details"),
    [
        (
            KnowledgeApiError(422, "bundle_exceeds_client_bound", "m", details=_DETAILS),
            _DETAILS,
        ),
        (AutoBundleError(422, "bundle_exceeds_client_bound", "m", details=_DETAILS), _DETAILS),
        (KnowledgeApiError(422, "per_keyword_limit_exceeded", "m"), None),
        (AutoBundleError(422, "per_keyword_limit_exceeded", "m"), None),
    ],
)
def test_error_details_reach_the_http_body_through_the_real_app_handlers(
    project_tmp: Path, error: Exception, details: dict[str, int] | None
) -> None:
    """Review gap 14: only the FastAPI handlers put ``details`` into the 422 body."""
    _, app = _auto_app(
        _RaisingAutoService(error), store=api_fixture._store(project_tmp, project_tmp)
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=SERVICE_HEADERS
        )
    assert response.status_code == 422, response.text
    body = response.json()["error"]
    assert body["code"] == error.code  # type: ignore[attr-defined]
    if details is None:
        assert "details" not in body
    else:
        assert body["details"] == details


def test_service_scopes_limit_routes_and_shape_is_validated_neg_01_id_03(
    project_tmp: Path,
) -> None:
    auto = _RecordingAutoService()
    store = api_fixture._store(project_tmp, project_tmp)
    _, read_only = _auto_app(auto, store=store, scopes=("auto_bundles:read",))
    with TestClient(read_only, raise_server_exceptions=False) as client:
        refused = client.post(
            AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=SERVICE_HEADERS
        )
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "service_identity_forbidden"
        read = client.get(f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}", headers=SERVICE_HEADERS)
        assert read.status_code == 200
    _, app = _auto_app(auto, store=store)
    bad_kind = _keyword("req-1", "insignia") | {"requirement_kind": "attribute"}
    negated = _keyword("req-1", "insignia") | {"polarity": "negative"}
    with TestClient(app, raise_server_exceptions=False) as client:
        for body in (
            _request_body() | {"min_dense_cosine": 0.0},
            _request_body() | {"candidate_window": 16},
            _request_body(bad_kind),
            _request_body(negated),
            _request_body(_keyword("req-1", "insignia") | {"min_dense_cosine": -1.0}),
        ):
            response = client.post(AUTO_BUNDLE_ROUTE_PREFIX, json=body, headers=SERVICE_HEADERS)
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == "invalid_request"
    assert ("freeze", SERVICE_PRINCIPAL_ID) not in auto.calls


# The identity middleware itself.


def _recording_app(name: str, seen: list[tuple[str, dict[str, Any]]]) -> Any:
    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen.append((name, dict(scope.get("state", {}))))
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 299, "headers": []})
            await send({"type": "http.response.body", "body": name.encode()})

    return app


def _middleware(
    seen: list[tuple[str, dict[str, Any]]], **kwargs: Any
) -> KnowledgeServiceIdentityMiddleware:
    values: dict[str, Any] = {
        "service_app": _recording_app("service", seen),
        "curator_app": _recording_app("curator", seen),
        "expected_authorization": f"Bearer {SERVICE_KEY}".encode("ascii"),
        "principal_id": SERVICE_PRINCIPAL_ID,
        "scopes": ALL_SCOPES,
    }
    values.update(kwargs)
    return KnowledgeServiceIdentityMiddleware(**values)


async def _call(app: Any, scope: dict[str, Any]) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(scope, receive, send)
    return sent


def _scope(
    path: str,
    *,
    method: str = "GET",
    headers: list[tuple[bytes, bytes]] | None = None,
    **state: Any,
) -> dict[str, Any]:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": headers or [],
        "state": dict(state),
    }


SERVICE_HEADER = (b"authorization", f"Bearer {SERVICE_KEY}".encode("ascii"))
BLOB_PATH = f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}/blobs/{'2' * 64}"


async def test_identity_middleware_routes_only_the_exact_service_key() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    middleware = _middleware(seen)
    forged = {
        SERVICE_PRINCIPAL_STATE_KEY: SERVICE_PRINCIPAL_ID,
        SERVICE_SCOPES_STATE_KEY: frozenset(ALL_SCOPES),
    }
    # No key, a wrong key, a raw key and two headers take the curator path, and a
    # forged marker is stripped before the curator app sees the request.
    for headers in (
        [],
        [(b"authorization", b"Bearer " + b"x" * 45)],
        [(b"authorization", SERVICE_KEY.encode("ascii"))],
        [SERVICE_HEADER, SERVICE_HEADER],
    ):
        await _call(middleware, _scope(BLOB_PATH, headers=headers, **forged))
        name, state = seen.pop()
        assert name == "curator"
        assert SERVICE_PRINCIPAL_STATE_KEY not in state and SERVICE_SCOPES_STATE_KEY not in state
    await _call(
        middleware, _scope(BLOB_PATH, headers=[SERVICE_HEADER], gateway_actor_id="curator-7")
    )
    name, state = seen.pop()
    assert name == "service" and "gateway_actor_id" not in state
    assert state[SERVICE_PRINCIPAL_STATE_KEY] == SERVICE_PRINCIPAL_ID
    assert state[SERVICE_SCOPES_STATE_KEY] == frozenset(ALL_SCOPES)
    assert isinstance(state[SERVICE_SCOPES_STATE_KEY], frozenset)
    for method in ("GET", "HEAD"):
        await _call(middleware, _scope("/health", method=method, headers=[SERVICE_HEADER]))
        assert seen.pop()[0] == "curator"
    for method, path in (
        ("GET", "/knowledge-v1/dashboard"),
        ("HEAD", BLOB_PATH),
        ("POST", BLOB_PATH),
        ("GET", AUTO_BUNDLE_ROUTE_PREFIX),
        ("GET", "/runtime-config.json"),
    ):
        sent = await _call(middleware, _scope(path, method=method, headers=[SERVICE_HEADER]))
        assert sent[0]["status"] == 403
        assert json.loads(sent[1]["body"])["error"]["code"] == "service_identity_forbidden"
    assert seen == []
    closed = await _call(
        middleware, {"type": "websocket", "path": BLOB_PATH, "headers": [SERVICE_HEADER]}
    )
    assert closed == [{"type": "websocket.close", "code": 1008}]
    await _call(middleware, {"type": "lifespan"})
    assert seen.pop()[0] == "curator"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"expected_authorization": b""},
        {"principal_id": ""},
        {"scopes": ()},
        {"scopes": ("auto_bundles:create", "curator:write")},
    ],
)
def test_identity_middleware_refuses_an_unsafe_configuration(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        _middleware([], **kwargs)


@pytest.mark.parametrize(
    ("method", "path", "scope"),
    [
        ("POST", AUTO_BUNDLE_ROUTE_PREFIX, "auto_bundles:create"),
        ("GET", f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}", "auto_bundles:read"),
        ("GET", BLOB_PATH, "auto_bundles:blobs:read"),
        ("POST", AUTO_BUNDLE_ROUTE_PREFIX + "/", None),
        ("GET", f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}/", None),
        ("GET", f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID.upper()}", None),
        ("GET", BLOB_PATH + "/x", None),
        ("GET", f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}/blobs/{'2' * 63}", None),
        ("PUT", AUTO_BUNDLE_ROUTE_PREFIX, None),
        ("GET", "/knowledge-v1/records", None),
        (b"GET", BLOB_PATH, None),
    ],
)
def test_required_service_scope_is_an_exact_allowlist(
    method: object, path: str, scope: str | None
) -> None:
    assert required_service_scope(method, path) == scope


_ALLOWED_PATH = re.compile(
    re.escape(AUTO_BUNDLE_ROUTE_PREFIX) + r"(?:/autobundle-[0-9a-f]{24}(?:/blobs/[0-9a-f]{64})?)?"
)


@given(
    st.sampled_from(["GET", "POST", "HEAD", "PUT", "DELETE"]),
    st.one_of(
        st.text(max_size=160),
        st.builds(
            lambda tail: AUTO_BUNDLE_ROUTE_PREFIX + tail,
            st.text(alphabet="abcdef0123456789-/.%\\autoblsAB", max_size=120),
        ),
    ),
)
def test_service_routes_admit_no_traversal_property(method: str, path: str) -> None:
    scope = required_service_scope(method, path)
    if scope is None:
        return
    assert _ALLOWED_PATH.fullmatch(path) is not None
    assert ".." not in path and "%" not in path and "\\" not in path and "//" not in path


# Composition with test-owned dummy keys (ATK-ID-08, PRO-01).


def _owned_root(project_tmp: Path) -> Path:
    root = project_tmp / "owned-root"
    (root / ".secrets").mkdir(parents=True, exist_ok=True)
    return root


def _write_key(root: Path, name: str, value: str) -> str:
    path = root / ".secrets" / name
    path.write_bytes(value.encode("ascii"))
    if os.name == "posix":
        path.chmod(0o600)
    return f".secrets/{name}"


class _ProductionDouble:
    """Test double for the curator production service; only closing is exercised."""

    async def close(self) -> None:
        return None


def _composition_payload(
    project_root: Path,
    root: Path,
    *,
    auto_enabled: bool = True,
    service_key: str | None = SERVICE_KEY,
    curator_key: str | None = CURATOR_KEY,
) -> dict[str, Any]:
    payload = _dev_payload(project_root)
    knowledge = payload["knowledge"]
    if curator_key is not None:
        knowledge["api"].update(
            inbound_api_key_file=_write_key(root, "knowledge-curator.key", curator_key),
            trusted_gateway_required=True,
            development_actor_id=None,
            gateway_actor_id="knowledge-gateway",
        )
    if not auto_enabled:
        knowledge["auto_bundle"].update(
            enabled=False,
            principals={"correction_retrieval": {"api_key_file": None, "scopes": list(ALL_SCOPES)}},
        )
    elif service_key is not None:
        _write_key(root, "knowledge-service.key", service_key)
    return payload


def _compose(payload: dict[str, Any], root: Path, **kwargs: Any) -> Any:
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)
    return knowledge_server.compose_curator_service(resolved, **kwargs)


def test_composed_listener_separates_service_and_curator_keys(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    auto = _RecordingAutoService()
    composition = _compose(
        _composition_payload(project_root, root),
        root,
        production_service=_ProductionDouble(),
        auto_bundle_service=auto,
    )
    with TestClient(composition.app, raise_server_exceptions=False) as client:
        created = client.post(
            AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=SERVICE_HEADERS
        )
        assert created.status_code == 200 and created.json()["double"] == "freeze"
        assert (
            client.get(
                f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}", headers=SERVICE_HEADERS
            ).status_code
            == 200
        )
        blob = client.get(BLOB_PATH, headers=SERVICE_HEADERS)
        assert blob.status_code == 200 and blob.content == auto.data
        for path in ("/knowledge-v1/dashboard", "/knowledge-v1/records", "/runtime-config.json"):
            refused = client.get(path, headers=SERVICE_HEADERS)
            assert refused.status_code == 403
            assert refused.json()["error"]["code"] == "service_identity_forbidden"
        assert client.get("/health", headers=SERVICE_HEADERS).status_code == 200
        # The curator key reaches curator routes, and never the service routes.
        assert client.get("/knowledge-v1/records", headers=CURATOR_HEADERS).status_code == 200
        for path in (AUTO_BUNDLE_ROUTE_PREFIX, BLOB_PATH):
            method = "POST" if path == AUTO_BUNDLE_ROUTE_PREFIX else "GET"
            refused = client.request(method, path, headers=CURATOR_HEADERS, json=_request_body())
            assert refused.status_code == 403
            assert refused.json()["error"]["code"] == "service_identity_required"
            assert client.request(method, path, json=_request_body()).status_code == 401
        both = client.get(
            BLOB_PATH,
            headers=[
                ("Authorization", f"Bearer {SERVICE_KEY}"),
                ("Authorization", f"Bearer {CURATOR_KEY}"),
            ],
        )
        assert both.status_code == 401
    assert [principal for _, principal in auto.calls] == [SERVICE_PRINCIPAL_ID] * 3


def test_composition_refuses_a_shared_missing_or_unused_service_key(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    shared = _composition_payload(project_root, root, service_key=CURATOR_KEY)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="must differ"):
        _compose(shared, root, production_service=_ProductionDouble())
    missing_root = _owned_root(project_tmp / "missing")
    missing = _composition_payload(project_root, missing_root, service_key=None)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="key is unavailable"):
        _compose(missing, missing_root, production_service=_ProductionDouble())
    disabled_root = _owned_root(project_tmp / "disabled")
    disabled = _composition_payload(project_root, disabled_root, auto_enabled=False)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="disabled route"):
        _compose(
            disabled,
            disabled_root,
            production_service=_ProductionDouble(),
            auto_bundle_service=_RecordingAutoService(),
        )


def test_disabled_route_leaves_the_listener_unchanged(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    composition = _compose(
        _composition_payload(project_root, root, auto_enabled=False),
        root,
        production_service=_ProductionDouble(),
    )
    assert not isinstance(composition.app, KnowledgeServiceIdentityMiddleware)
    with TestClient(composition.app, raise_server_exceptions=False) as client:
        absent = client.post(
            AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=CURATOR_HEADERS
        )
        assert absent.status_code == 404
        assert client.get(BLOB_PATH, headers=SERVICE_HEADERS).status_code == 401


def test_concrete_service_is_the_default_auto_bundle_service(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root(project_tmp)
    payload = _composition_payload(project_root, root, curator_key=None)
    # The concrete service composes the profile's managed embedding; only an injected factory
    # may host it in-process (decision 364(3)), and it must never load here.
    payload["knowledge"]["embedding"]["dimensions"] = 1024

    async def never_loaded(_settings: Any, *, device_id: str) -> Any:
        raise AssertionError("the managed embedding must not load in this test")

    composition = _compose(payload, root, managed_embedding_backend_factory=never_loaded)
    with TestClient(composition.app, raise_server_exceptions=False) as client:
        missing = client.get(
            f"{AUTO_BUNDLE_ROUTE_PREFIX}/{UNUSED_BUNDLE_ID}", headers=SERVICE_HEADERS
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "bundle_not_found"
        created = client.post(
            AUTO_BUNDLE_ROUTE_PREFIX, json=_request_body(), headers=SERVICE_HEADERS
        )
        assert created.status_code == 409
        assert created.json()["error"]["code"] == "index_not_active"


# R1-1 (T-CFG review 1): the live class map is checked again when a frozen bundle serves a blob.

CLASS_MARKER = "rights-class:rnd_noncommercial"
ALL_CLASS_USES = [
    "text_index",
    "editor_reference",
    "local_vlm",
    "cloud_vlm",
    "cloud_editor_reference",
    "publish",
    "training",
]


def _with_class_map(
    runtime: KnowledgeRuntimeSettings, uses: Mapping[str, list[str]]
) -> KnowledgeRuntimeSettings:
    parsed = {name: frozenset(items) for name, items in uses.items()}
    return replace(
        runtime, retrieval=runtime.retrieval.model_copy(update={"rights_class_uses": parsed})
    )


@pytest.mark.parametrize(
    ("destination", "removed"),
    [
        ("local", "local_vlm"),
        ("cloud", "cloud_vlm"),
        ("local", "editor_reference"),
        ("cloud", "editor_reference"),
        ("cloud", "cloud_editor_reference"),
    ],
)
async def test_r1_1_a_frozen_bundle_stops_serving_once_the_class_map_narrows(
    project_root: Path, project_tmp: Path, destination: str, removed: str
) -> None:
    wide = {"rnd_noncommercial": ALL_CLASS_USES}
    async with _service(
        project_root,
        project_tmp,
        cloud_rights=destination == "cloud",
        license_id=CLASS_MARKER,
        index={"rights_class_uses": wide},
    ) as env:
        service, runtime = env.service, env.runtime
        bundle = await service.freeze_auto_bundle(
            _request(destination=destination), principal_id=SERVICE_PRINCIPAL_ID
        )
        entry = bundle.keywords[0].entries[0]
        if removed.endswith("editor_reference"):
            # The editor check applies to an entry that asks for the editor input.
            assert RightsAction.USE_AS_EDITOR_INPUT in entry.candidate.required_rights_actions

        async def read() -> object:
            return await service.read_auto_bundle_blob(
                bundle.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
            )

        # Same map: served (widening-direction control, the bytes are the entry's own).
        assert (await read())[1].blob_id == env.digest  # type: ignore[index]
        evenwider = {**wide, "other_class": ALL_CLASS_USES}
        service._runtime = _with_class_map(runtime, evenwider)
        assert (await read())[1].blob_id == env.digest  # type: ignore[index]
        narrowed = {"rnd_noncommercial": [use for use in ALL_CLASS_USES if use != removed]}
        service._runtime = _with_class_map(runtime, narrowed)
        await _expect_error(read(), 409, "evidence_not_current")
        # Widening again serves again: the refusal follows the live map, nothing is stored.
        service._runtime = _with_class_map(runtime, wide)
        assert (await read())[1].blob_id == env.digest  # type: ignore[index]
        # A class removed from the map permits nothing.
        service._runtime = _with_class_map(runtime, {})
        await _expect_error(read(), 409, "evidence_not_current")


async def test_r1_1_an_ordinary_licence_is_not_narrowed_by_the_class_map(
    project_root: Path, project_tmp: Path
) -> None:
    async with _service(project_root, project_tmp) as env:
        service, runtime = env.service, env.runtime
        bundle = await service.freeze_auto_bundle(_request(), principal_id=SERVICE_PRINCIPAL_ID)
        service._runtime = _with_class_map(runtime, {"rnd_noncommercial": []})
        data, blob = await service.read_auto_bundle_blob(
            bundle.bundle_id, env.digest, principal_id=SERVICE_PRINCIPAL_ID
        )
        assert blob.blob_id == env.digest and data
