"""Digest-v2 evidence tests. All service, HTTP and embedding inputs are CPU doubles."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.embedding_families import (
    EMBEDDINGGEMMA2_MODEL,
    EMBEDDINGGEMMA2_REVISION,
    MISTRAL_EMBEDDING_FAMILY,
    MISTRAL_EMBEDDING_MODEL,
    MISTRAL_EMBEDDING_REVISION,
    MISTRAL_PROJECTION_DIMENSIONS,
    MISTRAL_PROMPT_TEMPLATE_ID,
    EmbeddingRunIdentity,
    embeddinggemma2_prompt_identity,
    prompt_sha256,
    qwen3_prompt_identity,
)
from image_correction.knowledge_api import KnowledgeApiError
from image_correction.knowledge_auto_bundles import (
    SERVICE_PRINCIPAL_ID,
    AutoReferenceBundle,
    AutoThresholdSet,
    threshold_set_digest,
)
from image_correction.knowledge_contracts import canonical_json_bytes
from image_correction.knowledge_production import _ExternalEmbeddingRuntime
from image_correction.openai_embeddings import (
    EMBEDDING_INPUT_KIND_HEADER,
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    OpenAIEmbeddingError,
    _OfficialAsyncEmbeddingTransport,
)
from tests.unit import test_embedding_role_header as wire
from tests.unit import test_embedding_server_gemma2 as server
from tests.unit import test_knowledge_auto_bundle_service as service
from tests.unit import test_knowledge_auto_bundles as pure

FIELDS = tuple(EmbeddingRunIdentity.model_fields)
test_owned_windows_acl = service.test_owned_windows_acl


def _identity(**overrides: Any) -> EmbeddingRunIdentity:
    payload = qwen3_prompt_identity(
        allow_tf32=False,
        instruction="test-owned instruction",
        dtype="float32",
        max_length_tokens=512,
        dimensions=3,
    ).as_dict()
    payload.update(overrides)
    return EmbeddingRunIdentity.model_validate(payload)


def _gemma(**overrides: Any) -> EmbeddingRunIdentity:
    payload = embeddinggemma2_prompt_identity(
        allow_tf32=False,
        query_prompt="task: search result | query: ",
        document_prompt="title: none | text: ",
        dtype="bfloat16",
        max_length_tokens=8192,
        dimensions=128,
        modalities=("text", "image"),
    ).as_dict()
    payload.update(overrides)
    return EmbeddingRunIdentity.model_validate(payload)


def _mistral(**overrides: Any) -> EmbeddingRunIdentity:
    payload: dict[str, Any] = {
        "family": MISTRAL_EMBEDDING_FAMILY,
        "model": MISTRAL_EMBEDDING_MODEL,
        "revision": MISTRAL_EMBEDDING_REVISION,
        "allow_tf32": False,
        "dtype": "bfloat16",
        "max_length_tokens": 512,
        "dimensions": MISTRAL_PROJECTION_DIMENSIONS,
        "modalities": ("text", "image"),
        "prompt_template_id": MISTRAL_PROMPT_TEMPLATE_ID,
        "query_prompt_sha256": prompt_sha256(""),
        "document_prompt_sha256": prompt_sha256(""),
        "mistral_image": {
            "transform": "keep_ratio",
            "size": 448,
            "use_cv2_resize": False,
            "opencv_version": None,
        },
        "mistral_implementation_sha256": "a" * 64,
    }
    return EmbeddingRunIdentity.model_validate(payload | overrides)


def _identity_for_field(field: str) -> EmbeddingRunIdentity:
    legacy = _identity()
    return legacy if field in legacy.model_dump() else _mistral()


def _threshold(identity: EmbeddingRunIdentity | None = None) -> AutoThresholdSet:
    identity = identity or _identity()
    payload = pure._threshold_set(pure._selection()).model_dump(mode="python")
    payload.update(
        embedding_identity=identity.model_dump(mode="python"),
        embedding_model=identity.model,
        embedding_revision=identity.revision,
        dimensions=identity.dimensions,
    )
    return AutoThresholdSet.model_validate(payload)


def _info(identity: EmbeddingRunIdentity | None = None) -> dict[str, Any]:
    identity = identity or _identity()
    info = {
        "schema_version": "0.2",
        "identity": identity.model_dump(mode="json"),
        "family": identity.family,
        "model": identity.model,
        "dimensions": identity.dimensions,
        "modalities": list(identity.modalities),
    }
    if identity.mistral_image is not None:
        info["image_preprocessing"] = identity.mistral_image.evidence()
    return info


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("mode", ["missing", "null"])
def test_every_identity_field_is_required(field: str, mode: str) -> None:
    payload = _threshold(_identity_for_field(field)).model_dump(mode="python")
    if mode == "missing":
        del payload["embedding_identity"][field]
    else:
        payload["embedding_identity"][field] = None
    with pytest.raises(ValidationError):
        AutoThresholdSet.model_validate(payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("dtype", "BFloat16"),
        ("dtype", "BF16"),
        ("dtype", "bfloat16\u200b"),
        ("family", "embedding_gemma2"),
        ("family", "qwen-3-embedding"),
        ("model", "../../models/fake"),
        ("revision", "unknown"),
        ("prompt_template_id", "qwen3\u2010instruct\u0435nvelope-v1"),
        ("prompt_template_id", "qwen3-instruct-envelope-v1\r\nInjected"),
        ("modalities", ("Text",)),
        ("modalities", ("text ",)),
        ("modalities", ("\uff54\uff45\uff58\uff54",)),
        ("modalities", ("image", "text")),
        ("modalities", ("text", "text")),
        ("modalities", {"text"}),
        ("modalities", ("audio",)),
        ("query_prompt_sha256", "unknown"),
        ("query_prompt_sha256", "A" * 64),
        ("document_prompt_sha256", "a" * 64),
        ("max_length_tokens", True),
        ("max_length_tokens", 1.0),
        ("max_length_tokens", 0),
        ("dimensions", True),
        ("dimensions", 0),
        ("dimensions", None),
    ],
)
def test_unknown_identity_domains_fail_closed(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        _identity(**{field: value})


@pytest.mark.parametrize("dimensions", [1025, 65_537, 10**9])
def test_embedding_dimensions_have_no_source_ceiling(dimensions: int) -> None:
    # Decision 315: the width of a deployed embedder is the profile's, not a source constant;
    # the identity still names the model and revision, which are refused when unknown.
    assert _identity(dimensions=dimensions).dimensions == dimensions


@pytest.mark.parametrize(
    "field,value",
    [
        ("dtype", "float16"),
        ("dimensions", 3),
        ("max_length_tokens", 16384),
        ("document_prompt_sha256", prompt_sha256("")),
        ("prompt_template_id", "qwen3-instruct-envelope-v1"),
    ],
)
def test_gemma_family_limits_fail_closed(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        _gemma(**{field: value})


def test_qwen_prompt_roles_and_exact_unicode_bytes() -> None:
    identity = _identity()
    with pytest.raises(ValidationError):
        _identity(
            query_prompt_sha256=identity.document_prompt_sha256,
            document_prompt_sha256=identity.query_prompt_sha256,
        )
    # E2 hashes raw prefixes; a blanket NFC requirement is not decision 162c.
    assert prompt_sha256("e\u0301") != prompt_sha256("é")
    assert threshold_set_digest(
        _threshold(_identity(query_prompt_sha256=prompt_sha256("e\u0301")))
    ) != (threshold_set_digest(_threshold(_identity(query_prompt_sha256=prompt_sha256("é")))))


@given(
    field=st.sampled_from(FIELDS),
    value=st.one_of(
        st.none(),
        st.text(max_size=80),
        st.integers(),
        st.floats(),
        st.lists(st.text(max_size=8), max_size=3),
        st.booleans(),
    ),
)
def test_identity_binding_property(field: str, value: object) -> None:
    threshold = _threshold(_identity_for_field(field))
    payload = threshold.model_dump(mode="python")
    original = payload["embedding_identity"][field]
    payload["embedding_identity"][field] = value
    try:
        changed = AutoThresholdSet.model_validate(payload)
    except ValidationError:
        return
    assert changed.embedding_identity.model_dump(mode="python")[field] == original or (
        threshold_set_digest(changed) != threshold_set_digest(threshold)
    )


@given(field=st.sampled_from(FIELDS))
def test_missing_identity_property(field: str) -> None:
    identity = _identity_for_field(field)
    payload = _info(identity)
    assert EmbeddingRunIdentity.from_service_info(payload) == identity
    del payload["identity"][field]
    with pytest.raises(ValidationError):
        EmbeddingRunIdentity.from_service_info(payload)


@given(
    tokens=st.integers(min_value=1, max_value=8192),
    dimension=st.sampled_from([128, 256, 512, 768]),
    dtype=st.sampled_from(["float32", "bfloat16"]),
    query=st.text(min_size=1, max_size=100),
)
def test_valid_gemma_binding_roundtrip_property(
    tokens: int, dimension: int, dtype: str, query: str
) -> None:
    identity = _gemma(
        max_length_tokens=tokens,
        dimensions=dimension,
        dtype=dtype,
        query_prompt_sha256=prompt_sha256(query),
    )
    threshold = _threshold(identity)
    assert threshold == AutoThresholdSet.model_validate_json(threshold.model_dump_json())
    assert (
        threshold_set_digest(threshold)
        == hashlib.sha256(canonical_json_bytes(threshold.model_dump(mode="python"))).hexdigest()
    )
    assert threshold_set_digest(threshold) != threshold_set_digest(_threshold())


@pytest.mark.parametrize("field", ["min_dense_cosine", "lexical_weight", "dense_weight"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_thresholds_fail_closed(field: str, value: float) -> None:
    with pytest.raises(ValidationError):
        threshold_set_digest(_threshold().model_copy(update={field: value}))


def test_v1_and_constructed_invalid_thresholds_are_rejected() -> None:
    threshold = _threshold()
    with pytest.raises(ValidationError):
        threshold_set_digest(threshold.model_copy(update={"version": "auto-threshold-set-v1"}))
    with pytest.raises(ValidationError):
        threshold_set_digest(
            threshold.model_copy(
                update={
                    "embedding_identity": threshold.embedding_identity.model_copy(
                        update={"revision": "unknown"}
                    )
                }
            )
        )


def test_bundle_version_and_stale_identity_digest_are_rejected() -> None:
    bundle = pure._bundle([pure._resolve([], {})], pure._selection())
    for field in ("version", "contract_version", "stale_digest"):
        payload = bundle.model_dump(mode="json")
        if field == "version":
            payload["threshold_set"]["version"] = "auto-threshold-set-v1"
        elif field == "contract_version":
            payload["contract_version"] = "auto_reference_bundle_v1"
        else:
            payload["threshold_set"]["embedding_identity"]["dtype"] = "bfloat16"
        body = {k: v for k, v in payload.items() if k not in {"bundle_sha256", "bundle_id"}}
        digest = hashlib.sha256(canonical_json_bytes(body)).hexdigest()
        payload.update(bundle_sha256=digest, bundle_id="autobundle-" + digest[:24])
        with pytest.raises(ValidationError):
            AutoReferenceBundle.model_validate(payload)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": "0.1"},
        {"schema_version": None},
        {"identity": None},
        {"family": "embeddinggemma2"},
        {"model": "unknown"},
        {"dimensions": True},
        {"modalities": ["image", "text"]},
    ],
)
def test_service_info_schema_and_echoes_fail_closed(change: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        EmbeddingRunIdentity.from_service_info(_info() | change)


class _IdentityTransport(wire.RecordingTransport):
    """Labelled HTTP double, returning explicit schema-0.2 evidence."""

    payload: object = None
    gate: asyncio.Event | None = None

    async def get_service_info(self) -> object:
        if self.gate is not None:
            await self.gate.wait()
        return self.payload


async def test_service_info_client_closes_and_sanitizes_failures() -> None:
    transport = _IdentityTransport()
    transport.payload = _info()
    client = AsyncOpenAIEmbeddingClient(wire._config(), lambda: wire.SECRET, transport=transport)
    assert await client.service_info() == _identity()
    transport.payload = {"schema_version": "0.1", "private": "do not echo this"}
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await client.service_info()
    assert caught.value.code == "embedding_identity_unavailable"
    assert "private" not in str(caught.value)
    await client.close()
    assert transport.closed == 1
    with pytest.raises(OpenAIEmbeddingError, match="closed"):
        await client.service_info()


@pytest.mark.parametrize(
    "body", [b'{"schema_version":"0.2","schema_version":"0.1"}', b"not-json", b"{}" * 3000]
)
async def test_service_info_http_rejects_duplicates_malformed_and_oversize(body: bytes) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/service-info"
        assert request.headers["authorization"] == "Bearer " + wire.SECRET
        return httpx.Response(200, content=body)

    transport = _OfficialAsyncEmbeddingTransport(wire._config(), lambda: wire.SECRET)
    await transport._http_client.aclose()
    transport._http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ValueError):
            await transport.get_service_info()
    finally:
        await transport._http_client.aclose()
        await transport.close()


async def test_service_info_http_valid_and_redirect_refused() -> None:
    status = 200

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=_info(), headers={"location": "https://other.invalid"})

    transport = _OfficialAsyncEmbeddingTransport(wire._config(), lambda: wire.SECRET)
    await transport._http_client.aclose()
    transport._http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        assert (
            EmbeddingRunIdentity.from_service_info(await transport.get_service_info())
            == _identity()
        )
        status = 302
        with pytest.raises(httpx.HTTPStatusError):
            await transport.get_service_info()
    finally:
        await transport._http_client.aclose()
        await transport.close()


def _unexpected_client() -> AsyncOpenAIEmbeddingClient:
    raise AssertionError("a refused client must never be created")


async def test_external_identity_requires_server_owned_prompts() -> None:
    runtime = _ExternalEmbeddingRuntime(
        wire._external(), wire.INSTRUCTION, _unexpected_client, supports_bounded_cancellation=True
    )
    with pytest.raises(ValueError, match="server-owned"):
        await runtime.service_info()
    await runtime.close()


class _DriftingEmbedding(service._KeywordEmbedding):
    """Labelled embedding double; mutable observations emulate a remote deploy change."""

    changed: dict[str, Any] | None = None
    change_during_query = False

    async def service_info(self) -> EmbeddingRunIdentity:
        original = await super().service_info()
        return EmbeddingRunIdentity.model_validate(
            original.model_dump(mode="python") | (self.changed or {})
        )

    async def embed(self, input_texts: tuple[str, ...], *, input_kind: str) -> EmbeddingBatchResult:
        result = await super().embed(input_texts, input_kind=input_kind)
        if input_kind == "query" and self.change_during_query:
            self.changed = {"dtype": "bfloat16"}
        return result


@pytest.mark.parametrize(
    "change", [{"dtype": "bfloat16"}, {"max_length_tokens": 256}, {"query_prompt_sha256": "a" * 64}]
)
async def test_snapshot_identity_drift_refused_before_scoring(
    project_root: Path, project_tmp: Path, change: dict[str, Any]
) -> None:
    embedding = _DriftingEmbedding()
    async with service._service(project_root, project_tmp, embedding=embedding) as env:
        embedding.changed = change
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(
                service._request(), principal_id=SERVICE_PRINCIPAL_ID
            )
        assert caught.value.code == "embedding_identity_mismatch"
        assert "query" not in embedding.input_kinds
        assert service._operation_files(env.service) == []


async def test_identity_drift_during_query_fails_before_freeze(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _DriftingEmbedding()
    async with service._service(project_root, project_tmp, embedding=embedding) as env:
        embedding.change_during_query = True
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(
                service._request(), principal_id=SERVICE_PRINCIPAL_ID
            )
        assert caught.value.code == "embedding_identity_mismatch"
        assert service._operation_files(env.service) == []
        assert list(env.service._paths.auto_bundles.glob("*.json")) == []


async def test_unbound_snapshot_and_unavailable_identity_fail_closed(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _DriftingEmbedding()
    async with service._service(project_root, project_tmp, embedding=embedding) as env:
        env.service._active = replace(env.service._active, embedding_identity=None)
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(
                service._request(), principal_id=SERVICE_PRINCIPAL_ID
            )
        assert caught.value.code == "embedding_identity_mismatch"
        embedding.changed = {"query_prompt_sha256": None}
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(
                service._request(), principal_id=SERVICE_PRINCIPAL_ID
            )
        assert caught.value.code == "embedding_identity_unavailable"
        assert service._operation_files(env.service) == []


async def test_stored_v1_bundle_is_refused_on_read_and_idempotent_replay(
    project_root: Path, project_tmp: Path
) -> None:
    async with service._service(project_root, project_tmp) as env:
        request = service._request()
        bundle = await env.service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
        payload = bundle.model_dump(mode="json")
        payload["threshold_set"]["version"] = "auto-threshold-set-v1"
        path = env.service._auto_bundle_path(bundle.bundle_id)
        encoded = canonical_json_bytes(payload)
        path.write_bytes(encoded)
        sidecar = env.service._auto_bundle_file_path(bundle.bundle_id)
        record = json.loads(sidecar.read_bytes())
        record.update(byte_size=len(encoded), sha256=hashlib.sha256(encoded).hexdigest())
        sidecar.write_bytes(canonical_json_bytes(record))
        for operation in (
            env.service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID),
            env.service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID),
        ):
            with pytest.raises(KnowledgeApiError) as caught:
                await operation
            assert caught.value.code == "auto_bundle_invalid"


class _GemmaEmbedding(service._KeywordEmbedding):
    """Labelled CPU vectors, no Gemma model loading or inference."""

    async def service_info(self) -> EmbeddingRunIdentity:
        return _gemma()

    async def embed(self, input_texts: tuple[str, ...], *, input_kind: str) -> EmbeddingBatchResult:
        result = await super().embed(input_texts, input_kind=input_kind)
        return replace(
            result,
            model=EMBEDDINGGEMMA2_MODEL,
            dimensions=128,
            vectors=tuple(vector + (0.0,) * 125 for vector in result.vectors),
        )


async def test_gemma_auto_bundle_binds_observed_identity_and_persisted_index(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _GemmaEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        runtime = env.runtime
        external = wire._server_owned(
            config=wire._header_config(model=EMBEDDINGGEMMA2_MODEL, dimensions=128),
            backend_revision="test-runtime-v1",
        )
        env.service._runtime = replace(
            runtime,
            managed_embedding=None,
            external_embedding=external,
            retrieval=runtime.retrieval.model_copy(
                update={
                    "embedding_model": EMBEDDINGGEMMA2_MODEL,
                    "embedding_revision": "test-runtime-v1",
                    "dimensions": 128,
                }
            ),
        )
        await service._activate(env.service)
        bundle = await env.service.freeze_auto_bundle(
            service._request(), principal_id=SERVICE_PRINCIPAL_ID
        )
        assert bundle.threshold_set.embedding_identity == _gemma()
        assert bundle.threshold_set.embedding_revision == EMBEDDINGGEMMA2_REVISION
        assert env.service._active.embedding_identity == _gemma()
        assert env.service._load_active_snapshot().embedding_identity == _gemma()
        assert bundle.threshold_set_digest == threshold_set_digest(bundle.threshold_set)


async def test_service_info_timeout_cancellation_and_capacity_release() -> None:
    transport = _IdentityTransport()
    transport.payload = _info()
    transport.gate = asyncio.Event()
    config = wire._config(max_concurrent_requests=2, request_timeout_seconds=0.02)
    client = AsyncOpenAIEmbeddingClient(config, lambda: wire.SECRET, transport=transport)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await client.service_info()
    assert caught.value.code == "embedding_identity_unavailable"
    assert client._active_requests == 0
    task = asyncio.create_task(client.service_info())
    second = asyncio.create_task(client.service_info())
    await asyncio.sleep(0)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        await client.service_info()
    assert caught.value.code == "embedding_overloaded"
    task.cancel()
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(asyncio.CancelledError):
        await second
    assert client._active_requests == 0
    transport.gate.set()
    assert await client.service_info() == _identity()
    await client.close()


@pytest.mark.parametrize("header", [None, "a" * 64])
async def test_per_batch_identity_is_required_even_when_service_info_is_stable(
    project_root: Path, project_tmp: Path, header: str | None
) -> None:
    class WrongBatch(service._KeywordEmbedding):
        async def embed_bound(
            self, input_texts: tuple[str, ...], *, input_kind: str
        ) -> EmbeddingBatchResult:
            result = await super().embed_bound(input_texts, input_kind=input_kind)
            return replace(
                result, identity_sha256=header if input_kind == "query" else result.identity_sha256
            )

    embedding = WrongBatch()
    async with service._service(project_root, project_tmp, embedding=embedding) as env:
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(
                service._request(), principal_id=SERVICE_PRINCIPAL_ID
            )
        assert caught.value.code == "embedding_identity_mismatch"
        assert service._operation_files(env.service) == []
        assert list(env.service._paths.auto_bundles.glob("*.json")) == []


def test_server_binds_opted_in_batches_without_changing_legacy_wire(
    project_root: Path, project_tmp: Path
) -> None:
    from fastapi.testclient import TestClient

    from image_correction.embedding_families import (
        EMBEDDING_IDENTITY_REQUEST_HEADER,
        EMBEDDING_IDENTITY_RESPONSE_HEADER,
    )

    composition, _factory = server._compose(project_root, project_tmp)
    with TestClient(composition.app) as client:
        identity = EmbeddingRunIdentity.from_service_info(client.get("/v1/service-info").json())
        body = {"model": identity.model, "input": ["test-owned document"]}
        legacy = client.post("/v1/embeddings", json=body)
        bound = client.post(
            "/v1/embeddings", json=body, headers={EMBEDDING_IDENTITY_REQUEST_HEADER: "0.2"}
        )
        assert legacy.status_code == bound.status_code == 200
        assert legacy.content == bound.content
        assert EMBEDDING_IDENTITY_RESPONSE_HEADER not in legacy.headers
        assert bound.headers[EMBEDDING_IDENTITY_RESPONSE_HEADER] == identity.sha256()
        refused = client.post(
            "/v1/embeddings", json=body, headers={EMBEDDING_IDENTITY_REQUEST_HEADER: "0.1"}
        )
        assert refused.status_code == 400


async def test_official_sdk_transports_the_per_batch_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import openai

    from image_correction.embedding_families import (
        EMBEDDING_IDENTITY_REQUEST_HEADER,
        EMBEDDING_IDENTITY_RESPONSE_HEADER,
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers[EMBEDDING_IDENTITY_REQUEST_HEADER] == "0.2"
        assert request.headers[EMBEDDING_INPUT_KIND_HEADER] == "query-v1"
        return httpx.Response(
            200,
            json=wire._response(1),
            headers={
                EMBEDDING_IDENTITY_RESPONSE_HEADER: _identity().sha256(),
                EMBEDDING_INPUT_KIND_HEADER: "query-v1",
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(openai, "DefaultAsyncHttpxClient", lambda **_kwargs: http_client)
    async with AsyncOpenAIEmbeddingClient(
        wire._header_config(request_timeout_seconds=30.0), lambda: wire.SECRET
    ) as client:
        result = await client.embed(("raw query",), input_kind="query", bind_identity=True)
        assert result.identity_sha256 == _identity().sha256()
        assert result.vectors == ((1.0, 0.0, 0.0),)
    assert http_client.is_closed


@pytest.mark.parametrize(
    "field,value",
    [
        ("dtype", "float32"),
        ("max_length_tokens", 512),
        ("dimensions", 256),
        ("modalities", ("text",)),
        ("query_prompt_sha256", prompt_sha256("other query")),
        ("document_prompt_sha256", prompt_sha256("other document")),
    ],
)
def test_each_variable_embedding_field_changes_digest(field: str, value: object) -> None:
    assert threshold_set_digest(_threshold(_gemma(**{field: value}))) != threshold_set_digest(
        _threshold(_gemma())
    )


@pytest.mark.parametrize("field", ["mistral_image", "mistral_implementation_sha256"])
def test_each_mistral_extension_field_changes_threshold_digest(field: str) -> None:
    original = _mistral()
    image = original.mistral_image
    assert image is not None
    alternatives = {
        "mistral_image": {**image.model_dump(), "size": 420},
        "mistral_implementation_sha256": "b" * 64,
    }
    changed = _mistral(**{field: alternatives[field]})
    assert EmbeddingRunIdentity.from_service_info(_info(changed)) == changed
    assert threshold_set_digest(_threshold(changed)) != threshold_set_digest(_threshold(original))


async def test_wrong_document_batch_identity_cannot_publish_an_index(
    project_root: Path, project_tmp: Path
) -> None:
    class WrongDocument(service._KeywordEmbedding):
        async def embed_bound(
            self, input_texts: tuple[str, ...], *, input_kind: str
        ) -> EmbeddingBatchResult:
            result = await super().embed_bound(input_texts, input_kind=input_kind)
            return replace(result, identity_sha256="a" * 64)

    async with service._service(
        project_root, project_tmp, embedding=WrongDocument(), activate=False
    ) as env:
        await env.service.start_index_build(actor_id="curator-1", idempotency_key="wrong-document")
        # This is a hang guard, not a latency claim.
        await asyncio.wait_for(asyncio.shield(env.service._build_task), 30.0)
        assert (await env.service.get_index_status()).state == "failed"
        assert env.service._active is None
        assert list(env.runtime.retrieval.snapshot_path.parent.glob("*.candidate.*")) == []


async def test_close_drains_inflight_bound_freeze_without_artifacts(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = service._KeywordEmbedding(gate=asyncio.Event())
    async with service._service(project_root, project_tmp, embedding=embedding) as env:
        task = asyncio.create_task(
            env.service.freeze_auto_bundle(service._request(), principal_id=SERVICE_PRINCIPAL_ID)
        )
        # Hang guard only: the event proves inference was admitted before close.
        await asyncio.wait_for(embedding.query_started.wait(), 30.0)
        await env.service.close()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert embedding.closed and embedding.active == 0
        assert service._operation_files(env.service) == []
        assert list(env.service._paths.auto_bundles.glob("*.json")) == []


async def test_embedding_error_never_falls_back_to_lexical_freeze(
    project_root: Path, project_tmp: Path
) -> None:
    class FailedQuery(service._KeywordEmbedding):
        async def embed_bound(
            self, input_texts: tuple[str, ...], *, input_kind: str
        ) -> EmbeddingBatchResult:
            if input_kind == "query":
                raise KnowledgeApiError(503, "embedding_service_unavailable", "Test-owned failure.")
            return await super().embed_bound(input_texts, input_kind=input_kind)

    async with service._service(project_root, project_tmp, embedding=FailedQuery()) as env:
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(
                service._request(), principal_id=SERVICE_PRINCIPAL_ID
            )
        assert (caught.value.status_code, caught.value.code) == (
            503,
            "embedding_service_unavailable",
        )
        assert service._operation_files(env.service) == []
        assert list(env.service._paths.auto_bundles.glob("*.json")) == []


async def test_missing_sidecar_never_serves_a_bundle_or_refreezes_its_operation(
    project_root: Path, project_tmp: Path
) -> None:
    async with service._service(project_root, project_tmp) as env:
        request = service._request()
        bundle = await env.service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
        env.service._auto_bundle_file_path(bundle.bundle_id).unlink()
        assert (
            await env.service.get_auto_bundle(bundle.bundle_id, principal_id=SERVICE_PRINCIPAL_ID)
            is None
        )
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(request, principal_id=SERVICE_PRINCIPAL_ID)
        assert caught.value.code == "auto_bundle_ledger_inconsistent"
