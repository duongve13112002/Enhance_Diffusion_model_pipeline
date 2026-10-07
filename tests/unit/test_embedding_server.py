"""Contract, concurrency and lifecycle tests for the managed embedding HTTP service."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import openai
import pytest
from fastapi.testclient import TestClient
from openai.types import CreateEmbeddingResponse

from image_correction.config import (
    ManagedEmbeddingApiSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.embedding_server import (
    compose_managed_embedding_service,
    create_managed_embedding_app,
    serve_managed_embedding_service,
)
from image_correction.gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GPU_LEASE_CONFLICT_STATUS,
    GpuLease,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseStrandedError,
    LeasedBackendFactory,
)
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackend,
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingError,
    ManagedEmbeddingService,
    ManagedEmbeddingSettings,
)


class RecordingBackend:
    def __init__(
        self,
        dimensions: int,
        calls: list[int],
        instructions: list[str | None],
        closed: list[bool],
    ) -> None:
        self._dimensions = dimensions
        self._calls = calls
        self._instructions = instructions
        self._closed = closed

    async def encode(
        self, input_texts: tuple[str, ...], *, instruction: str | None
    ) -> ManagedEmbeddingBackendResult:
        self._calls.append(len(input_texts))
        self._instructions.append(instruction)
        await asyncio.sleep(0.03)
        return ManagedEmbeddingBackendResult(
            vectors=tuple((1.0,) * self._dimensions for _ in input_texts),
            token_counts=tuple(len(text.split()) + 1 for text in input_texts),
        )

    async def aclose(self) -> None:
        self._closed.append(True)


class RecordingFactory:
    def __init__(self) -> None:
        self.calls: list[int] = []
        self.instructions: list[str | None] = []
        self.closed: list[bool] = []

    async def __call__(
        self, settings: ManagedEmbeddingSettings, *, device_id: str
    ) -> ManagedEmbeddingBackend:
        assert device_id in settings.device_ids
        return RecordingBackend(
            settings.dimensions,
            self.calls,
            self.instructions,
            self.closed,
        )


def _resolved(project_root: Path, runtime_root: Path) -> ResolvedRuntimeSettings:
    settings = load_runtime_settings("configs/dev.yaml", project_root).settings
    return resolve_runtime_settings(settings, runtime_root)


def test_embedding_body_depth_is_422_before_jiter_or_backend(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction.embedding_server import EmbeddingHttpRequest

    factory = RecordingFactory()
    composition = compose_managed_embedding_service(
        _resolved(project_root, project_tmp), backend_factory=factory
    )
    payload = b'{"sentinel-r3-private":' + b"[" * 33 + b"0" + b"]" * 33 + b"}"

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("jiter parser reached")

    with TestClient(composition.app) as client, monkeypatch.context() as patch:
        patch.setattr(EmbeddingHttpRequest, "model_validate_json", forbidden)
        response = client.post(
            "/v1/embeddings", content=payload, headers={"content-type": "application/json"}
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert "sentinel-r3-private" not in response.text
    assert factory.calls == []


def test_openai_contract_is_ordered_strict_and_redacted(
    project_root: Path,
    project_tmp: Path,
) -> None:
    factory = RecordingFactory()
    composition = compose_managed_embedding_service(
        _resolved(project_root, project_tmp), backend_factory=factory
    )

    with TestClient(composition.app) as client:
        response = client.post(
            "/v1/embeddings",
            json={
                "model": "Qwen/Qwen3-Embedding-0.6B",
                "input": ["Hanoi", "Vietnamese uniform"],
                "encoding_format": "float",
                "dimensions": 1024,
            },
        )
        wrong_model = client.post(
            "/v1/embeddings", json={"model": "other", "input": "private input"}
        )
        wrong_dimensions = client.post(
            "/v1/embeddings",
            json={
                "model": "Qwen/Qwen3-Embedding-0.6B",
                "input": "private input",
                "dimensions": 768,
            },
        )
        invalid = client.post(
            "/v1/embeddings",
            json={
                "model": "Qwen/Qwen3-Embedding-0.6B",
                "input": "private input",
                "unknown": "must fail",
            },
        )
        missing = client.get("/private")

    assert response.status_code == 200
    assert openai.__version__ == "3.13.0"
    parsed = CreateEmbeddingResponse.model_validate(response.json())
    assert parsed.object == "list"
    assert parsed.usage.prompt_tokens == 5
    assert parsed.usage.total_tokens == 5
    assert [item["index"] for item in response.json()["data"]] == [0, 1]
    assert all(len(item["embedding"]) == 1024 for item in response.json()["data"])
    assert wrong_model.status_code == 400
    assert wrong_model.json()["error"]["code"] == "model_not_supported"
    assert wrong_dimensions.json()["error"]["code"] == "dimensions_not_supported"
    assert invalid.status_code == 400
    assert "private input" not in invalid.text
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert composition.service.snapshot().closed is True
    assert factory.closed == [True]


def test_versioned_input_kind_extension_preserves_query_document_semantics(
    project_root: Path,
    project_tmp: Path,
) -> None:
    factory = RecordingFactory()
    composition = compose_managed_embedding_service(
        _resolved(project_root, project_tmp), backend_factory=factory
    )
    payload = {"model": "Qwen/Qwen3-Embedding-0.6B", "input": "same input"}

    with TestClient(composition.app) as client:
        query = client.post("/v1/embeddings", json=payload)
        document = client.post(
            "/v1/embeddings",
            json=payload,
            headers={"X-Image-Correction-Input-Kind": "document-v1"},
        )
        unsupported = client.post(
            "/v1/embeddings",
            json=payload,
            headers={"X-Image-Correction-Input-Kind": "document-v2"},
        )

    assert query.status_code == document.status_code == 200
    assert query.headers["X-Image-Correction-Input-Kind"] == "query-v1"
    assert document.headers["X-Image-Correction-Input-Kind"] == "document-v1"
    assert query.json()["data"] == document.json()["data"]
    assert factory.instructions == [
        "Given an image-correction requirement, retrieve applicable authoritative "
        "reference evidence.",
        None,
    ]
    assert unsupported.status_code == 400
    assert unsupported.json()["error"]["code"] == "input_kind_not_supported"


def test_configured_document_default_and_usage_fail_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload_config = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    knowledge = payload_config["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["embedding_service"]
    assert isinstance(api, dict)
    api["default_input_kind"] = "document"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload_config), project_tmp)
    factory = RecordingFactory()
    composition = compose_managed_embedding_service(resolved, backend_factory=factory)

    with TestClient(composition.app) as client:
        response = client.post(
            "/v1/embeddings",
            json={"model": "Qwen/Qwen3-Embedding-0.6B", "input": "document"},
        )

    assert response.status_code == 200
    assert response.headers["X-Image-Correction-Input-Kind"] == "document-v1"
    assert factory.instructions == [None]

    class MissingUsageBackend:
        async def encode(
            self, input_texts: tuple[str, ...], *, instruction: str | None
        ) -> tuple[tuple[float, ...], ...]:
            return tuple((1.0,) * 1024 for _text in input_texts)

        async def aclose(self) -> None:
            return None

    async def missing_usage_factory(
        _settings: ManagedEmbeddingSettings, *, device_id: str
    ) -> ManagedEmbeddingBackend:
        assert device_id == "CUDA0"
        return MissingUsageBackend()

    missing_usage = compose_managed_embedding_service(
        _resolved(project_root, project_tmp), backend_factory=missing_usage_factory
    )
    with TestClient(missing_usage.app) as client:
        failed = client.post(
            "/v1/embeddings",
            json={"model": "Qwen/Qwen3-Embedding-0.6B", "input": "query"},
        )
    assert failed.status_code == 502
    assert failed.json()["error"]["code"] == "usage_unavailable"


def test_concurrent_requests_microbatch_without_http_serialization(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload_config = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    knowledge = payload_config["knowledge"]
    assert isinstance(knowledge, dict)
    embedding = knowledge["embedding"]
    assert isinstance(embedding, dict)
    embedding["batch_window_seconds"] = 0.2
    factory = RecordingFactory()
    composition = compose_managed_embedding_service(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload_config), project_tmp),
        backend_factory=factory,
    )

    with TestClient(composition.app) as client:
        payload = {"model": "Qwen/Qwen3-Embedding-0.6B", "input": "query"}
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = tuple(
                pool.map(lambda _: client.post("/v1/embeddings", json=payload), range(2))
            )

    assert all(response.status_code == 200 for response in responses)
    assert factory.calls == [2]
    assert composition.service.snapshot().max_observed_batch_inputs == 2
    assert composition.service.snapshot().max_observed_batch_requests == 2


def test_request_and_response_bounds_fail_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = _resolved(project_root, project_tmp)
    factory = RecordingFactory()
    composition = compose_managed_embedding_service(resolved, backend_factory=factory)
    with TestClient(composition.app) as client:
        response = client.post(
            "/v1/embeddings",
            content=b"x" * 2_097_153,
            headers={"content-type": "application/json"},
        )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert factory.calls == []

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["embedding_service"]
    assert isinstance(api, dict)
    api["max_response_bytes"] = 1_024
    bounded = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    response_factory = RecordingFactory()
    response_composition = compose_managed_embedding_service(
        bounded, backend_factory=response_factory
    )
    with TestClient(response_composition.app) as client:
        oversized = client.post(
            "/v1/embeddings",
            json={"model": "Qwen/Qwen3-Embedding-0.6B", "input": "query"},
        )
    assert oversized.status_code == 502
    assert oversized.json()["error"]["code"] == "response_too_large"


def test_server_runner_receives_all_configured_values(
    project_root: Path,
    project_tmp: Path,
) -> None:
    calls: list[dict[str, Any]] = []

    def runner(_app: object, **kwargs: Any) -> None:
        calls.append(kwargs)

    serve_managed_embedding_service(_resolved(project_root, project_tmp), run_server=runner)

    assert calls == [
        {
            "host": "127.0.0.1",
            "port": 8093,
            "workers": 1,
            "backlog": 128,
            "limit_concurrency": 5,
            "timeout_keep_alive": 5,
            "timeout_graceful_shutdown": 10,
            "access_log": True,
            "proxy_headers": False,
            "server_header": False,
            "reload": False,
            "factory": False,
            "ws": "none",
            "ssl_certfile": None,
            "ssl_keyfile": None,
        }
    ]


def test_non_default_server_values_reach_runner(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    service = knowledge["embedding_service"]
    assert isinstance(service, dict)
    service.update(
        {
            "bind_host": "::1",
            "port": 18093,
            "max_request_bytes": 3_145_728,
            "max_response_bytes": 5_242_880,
            "max_concurrent_requests": 3,
            "request_timeout_seconds": 70.0,
            "cleanup_timeout_seconds": 6.0,
            "server_backlog": 192,
            "keep_alive_timeout_seconds": 7,
            "server_graceful_shutdown_seconds": 12,
            "access_log_enabled": False,
            "server_header_enabled": True,
        }
    )
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    calls: list[dict[str, Any]] = []

    serve_managed_embedding_service(
        resolved,
        run_server=lambda _app, **kwargs: calls.append(kwargs),
    )

    assert calls[0] == {
        "host": "::1",
        "port": 18093,
        "workers": 1,
        "backlog": 192,
        "limit_concurrency": 4,
        "timeout_keep_alive": 7,
        "timeout_graceful_shutdown": 12,
        "access_log": False,
        "proxy_headers": False,
        "server_header": True,
        "reload": False,
        "factory": False,
        "ws": "none",
        "ssl_certfile": None,
        "ssl_keyfile": None,
    }


def test_external_profile_cannot_compose_managed_service(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = resolve_runtime_settings(
        load_runtime_settings("configs/external-knowledge.example.yaml", project_root).settings,
        project_tmp,
    )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="unavailable"):
        compose_managed_embedding_service(resolved, backend_factory=RecordingFactory())


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"bind_host": "0.0.0.0"}, "explicit approval"),
        ({"max_concurrent_requests": 5}, "scheduler concurrency"),
        ({"request_timeout_seconds": 59.0}, "inference deadline"),
        ({"cleanup_timeout_seconds": 65.0}, "cleanup deadline"),
        ({"server_workers": 2}, "Input should be 1"),
        ({"proxy_headers_enabled": True}, "exactly in proxy TLS mode"),
        ({"server_graceful_shutdown_seconds": 4}, "cover"),
        ({"port": 8092}, "share one bind"),
    ],
)
def test_embedding_service_configuration_rejects_unsafe_overrides(
    project_root: Path,
    override: dict[str, object],
    match: str,
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    service = knowledge["embedding_service"]
    assert isinstance(service, dict)
    service.update(override)

    with pytest.raises(ValueError, match=match):
        RuntimeSettings.model_validate(payload)


def test_disabled_embedding_service_rejects_claimed_resources() -> None:
    with pytest.raises(ValueError, match="cannot claim"):
        ManagedEmbeddingApiSettings(
            enabled=False,
            bind_host="127.0.0.1",
            port=None,
            allow_remote_bind=False,
            inbound_api_key_file=None,
            tls=None,
            default_input_kind=None,
            max_request_bytes=None,
            max_response_bytes=None,
            max_concurrent_requests=None,
            request_timeout_seconds=None,
            cleanup_timeout_seconds=None,
            server_workers=None,
            server_backlog=None,
            keep_alive_timeout_seconds=None,
            server_graceful_shutdown_seconds=None,
            access_log_enabled=None,
            proxy_headers_enabled=None,
            server_header_enabled=None,
        )


class _ClosingBackend(RecordingBackend):
    def __init__(self, dimensions: int, *, fail_close: bool) -> None:
        super().__init__(dimensions, [], [], [])
        self._fail_close = fail_close

    async def aclose(self) -> None:
        if self._fail_close:
            raise RuntimeError("synthetic unload failure")


@contextmanager
def _client_whose_shutdown_reports_cleanup_failure(app: Any) -> Iterator[TestClient]:
    """The lifespan close re-raises the recorded cleanup failure (fail closed).

    Only the shutdown is expected to raise. A failure in the test body must not be
    replaced by that shutdown error, so ``pytest.raises`` wraps ``__exit__`` alone.
    """

    client = TestClient(app)
    client.__enter__()
    try:
        yield client
    finally:
        with pytest.raises(ManagedEmbeddingError, match="cleanup failed"):
            client.__exit__(None, None, None)


def _cuda_app(
    project_root: Path, project_tmp: Path, *, fail_close: bool
) -> tuple[Any, LeasedBackendFactory, GpuLeasePolicy, list[str]]:
    """A managed embedding app on ``cuda:0`` with a dedicated lease; no GPU is touched."""

    from test_managed_embeddings import settings as embedding_settings

    loads: list[str] = []

    async def inner(settings: ManagedEmbeddingSettings, *, device_id: str) -> _ClosingBackend:
        loads.append(device_id)
        return _ClosingBackend(settings.dimensions, fail_close=fail_close)

    policy = GpuLeasePolicy("dedicated", project_tmp / "gpu-leases", None)
    factory = LeasedBackendFactory(inner, GpuLeaseManager(policy))
    settings = embedding_settings(project_tmp, device_ids=("cuda:0",))
    api = _resolved(project_root, project_tmp).settings.knowledge.embedding_service
    app = create_managed_embedding_app(
        service=ManagedEmbeddingService(settings, factory),
        api_settings=api,
        model=settings.model,
        dimensions=settings.dimensions,
        gpu_lease_snapshot=factory.manager.snapshot,
        healthy=lambda: factory.healthy,
    )
    return app, factory, policy, loads


def test_dedicated_gpu_conflict_is_a_documented_503(project_root: Path, project_tmp: Path) -> None:
    """QA P3-5: a dedicated GPU held elsewhere is 503 ``gpu_lease_conflict``, not 500."""

    app, factory, policy, loads = _cuda_app(project_root, project_tmp, fail_close=False)
    holder = GpuLeaseManager(policy).acquire((0,))
    payload = {"model": "Qwen/Qwen3-Embedding-0.6B", "input": "text"}
    try:
        with TestClient(app) as client:
            refused = client.post("/v1/embeddings", json=payload)
            assert refused.status_code == GPU_LEASE_CONFLICT_STATUS == 503
            assert refused.json()["error"]["code"] == GPU_LEASE_CONFLICT_CODE
            assert loads == []
            holder.release()
            served = client.post("/v1/embeddings", json=payload)
            assert served.status_code == 200, served.text
            assert client.get("/health").status_code == 200
    finally:
        holder.release()
    assert factory.healthy and factory.manager.snapshot()["held_gpu_ids"] == []


@pytest.fixture
def stranded_lease_owner(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Own leases deliberately retained by synthetic failed-unload tests."""

    leases: list[GpuLease] = []
    original_try = GpuLeaseManager._try

    def capture(manager: GpuLeaseManager, ordered: tuple[int, ...]) -> GpuLease | None:
        lease = original_try(manager, ordered)
        if lease is not None:
            leases.append(lease)
        return lease

    monkeypatch.setattr(GpuLeaseManager, "_try", capture)
    try:
        yield
    finally:
        # The synthetic backend owns no GPU allocation. Production must retain
        # these descriptors after a real unload failure until process exit.
        for lease in leases:
            lease.release()
            assert lease.released


def test_failed_unload_strands_the_lease_and_marks_the_service_unhealthy(
    project_root: Path, project_tmp: Path, stranded_lease_owner: None
) -> None:
    """QA P3-13: after a failed close the process reports unhealthy and never self-waits."""

    app, factory, _policy, loads = _cuda_app(project_root, project_tmp, fail_close=True)
    payload = {"model": "Qwen/Qwen3-Embedding-0.6B", "input": "text"}
    with _client_whose_shutdown_reports_cleanup_failure(app) as client:
        assert client.post("/v1/embeddings", json=payload).status_code == 200
        deadline = time.monotonic() + 5
        while factory.healthy and time.monotonic() < deadline:
            time.sleep(0.01)  # the idle unload runs on the service loop
        assert not factory.healthy
        # Fail closed: the GPU may still hold the model, so the lease stays held.
        assert factory.manager.snapshot()["held_gpu_ids"] == [0]
        health = client.get("/health")
        assert health.status_code == 503
        assert health.json()["reason"] == "gpu_lease_stranded"
        started = time.monotonic()
        refused = client.post("/v1/embeddings", json=payload)
        assert time.monotonic() - started < 2, "a new load waited on its own stranded lease"
        assert refused.status_code == 503
    assert loads == ["cuda:0"]


@pytest.mark.asyncio
async def test_stranded_factory_refuses_a_cuda_load_at_once(
    project_tmp: Path, stranded_lease_owner: None
) -> None:
    loads: list[str] = []

    async def inner(_settings: object, *, device_id: str) -> _ClosingBackend:
        loads.append(device_id)
        return _ClosingBackend(3, fail_close=True)

    manager = GpuLeaseManager(GpuLeasePolicy("host_lease", project_tmp / "leases", 5.0))
    factory = LeasedBackendFactory(inner, manager)
    backend = await factory(object(), device_id="cuda:1")
    with pytest.raises(RuntimeError, match="synthetic unload failure"):
        await backend.aclose()
    assert not factory.healthy
    with pytest.raises(GpuLeaseStrandedError):
        await factory(object(), device_id="cuda:1")
    # CPU work takes no lease, so it is unaffected by the stranded GPU lease.
    assert isinstance(await factory(object(), device_id="cpu"), _ClosingBackend)
    assert loads == ["cuda:1", "cpu"] and manager.snapshot()["held_gpu_ids"] == [1]


def test_backend_cleanup_failure_without_a_lease_is_unhealthy_and_503(
    project_root: Path, project_tmp: Path
) -> None:
    from test_managed_embeddings import settings as embedding_settings

    async def inner(settings: ManagedEmbeddingSettings, *, device_id: str) -> _ClosingBackend:
        return _ClosingBackend(settings.dimensions, fail_close=True)

    settings = embedding_settings(project_tmp)
    service = ManagedEmbeddingService(settings, inner)
    app = create_managed_embedding_app(
        service=service,
        api_settings=_resolved(project_root, project_tmp).settings.knowledge.embedding_service,
        model=settings.model,
        dimensions=settings.dimensions,
    )
    payload = {"model": "Qwen/Qwen3-Embedding-0.6B", "input": "text"}
    with _client_whose_shutdown_reports_cleanup_failure(app) as client:
        assert client.post("/v1/embeddings", json=payload).status_code == 200
        deadline = time.monotonic() + 5
        while service.snapshot().cleanup_error_code is None and time.monotonic() < deadline:
            time.sleep(0.01)
        health = client.get("/health")
        assert health.status_code == 503
        assert health.json()["reason"] == "backend_cleanup_failed"
        refused = client.post("/v1/embeddings", json=payload)
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "managed_embedding_cleanup_failed"
