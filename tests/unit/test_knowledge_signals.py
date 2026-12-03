"""``service-signals/1`` wiring of the knowledge curator API (S1; requirements R-254, R-255)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.types import Message, Receive, Scope, Send
from test_knowledge_api import (
    FixedAuthorizer,
    IndexOnlyService,
    _api_settings,
    _import_limits,
    _public_runtime,
    _store,
)

from image_correction.concept_model_pool import (
    ConceptModelPool,
    ConceptModelPoolError,
    ConceptModelPoolSettings,
)
from image_correction.knowledge_api import (
    GatewayPrincipal,
    IndexStatus,
    _KnowledgeBoundaryMiddleware,
    _KnowledgeSignals,
    create_knowledge_app,
)
from image_correction.knowledge_production import _embedding_refusal
from image_correction.openai_embeddings import OpenAIEmbeddingError
from image_correction.secrets import LoadedSecret
from image_correction.service_boundary import InboundSecurity, wrap_inbound_app
from image_correction.service_drain import DrainController
from image_correction.service_signal_front import ActiveRequests, SignalContext, SignalPolicy
from image_correction.service_signals import Replication
from tests.support.drain_checks import assert_draining_refusal, drain_finished
from tests.unit.test_concept_model_pool import _cpu_block

DUMMY_KEY = "test-owned-dummy-key-" + "k" * 24
AUTH = {"Authorization": f"Bearer {DUMMY_KEY}"}
RETRY_AFTER_SECONDS = 9
STATUS_PATH = "/knowledge-v1/index/status"


class GatedService(IndexOnlyService):
    """Holds every index-status request until the gate opens."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.entered = 0

    async def get_index_status(self) -> IndexStatus:
        self.entered += 1
        await self.gate.wait()
        return await super().get_index_status()


def _context(
    *,
    ready_public: bool = False,
    drain: DrainController | None = None,
    profile_sha256: str | None = None,
) -> SignalContext:
    return SignalContext(
        SignalPolicy(RETRY_AFTER_SECONDS, False, ready_public),
        Replication(False, ("KnowledgeStore",)),
        drain,
        profile_sha256,
    )


def _app(
    project_root: Path,
    project_tmp: Path,
    *,
    service: IndexOnlyService | None = None,
    ready_public: bool = False,
    health_reason: Any = lambda: None,
    keyed: bool = True,
    drain: DrainController | None = None,
    concept_pool_service: Any = None,
    profile_sha256: str | None = None,
    **settings: object,
) -> Any:
    api_settings = _api_settings(**settings)
    context = _context(ready_public=ready_public, drain=drain, profile_sha256=profile_sha256)
    app = create_knowledge_app(
        store=_store(project_root, project_tmp),
        import_limits=_import_limits(),
        api_settings=api_settings,
        public_runtime=_public_runtime(production_enabled=service is not None),
        record_scan_limit=17,
        authorizer=FixedAuthorizer(GatewayPrincipal("curator-7")),
        production_service=service,
        health_reason=health_reason,
        concept_pool_service=concept_pool_service,
        signals=context,
    )
    if not keyed:
        return app
    security = InboundSecurity(tls_mode="none", api_key=LoadedSecret(DUMMY_KEY))
    return wrap_inbound_app(app, security, bearer=True, public_paths=context.policy.public_paths)


def _client(app: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://knowledge")


@pytest.mark.asyncio
async def test_signals_stay_outside_the_cap_and_busy_refusals_carry_retry_after(
    project_root: Path, project_tmp: Path
) -> None:
    service = GatedService()
    app = _app(project_root, project_tmp, service=service, max_concurrent_requests=2)
    posts: list[asyncio.Task[httpx.Response]] = []
    try:
        async with _client(app) as client:
            idle = (await client.get("/ready", headers=AUTH)).json()
            assert idle["ready"] is True and idle["saturated"] is False
            assert idle["requests_limit"] == 2 and idle["unit"] == "requests"
            posts = [asyncio.create_task(client.get(STATUS_PATH, headers=AUTH)) for _ in range(2)]
            for _ in range(250):
                if service.entered == 2:
                    break
                await asyncio.sleep(0.02)
            assert service.entered == 2
            refused = await client.get(STATUS_PATH, headers=AUTH)
            assert refused.status_code == 503
            assert refused.json()["error"]["code"] == "service_busy"
            assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
            for _ in range(5):
                full = await client.get("/ready", headers=AUTH)
                body = full.json()
                assert full.status_code == 200 and body["ready"] is True
                assert body["saturated"] is True and body["requests_active"] == 2
                assert body["requests_free"] == 0 and body["queue_limit"] == 0
                assert (await client.get("/health")).status_code == 200
            service.gate.set()
            results = await asyncio.gather(*posts)
            after = (await client.get("/ready", headers=AUTH)).json()
    finally:
        service.gate.set()
        if posts:
            await asyncio.gather(*posts, return_exceptions=True)
    assert [item.status_code for item in results] == [200, 200]
    assert after["saturated"] is False and after["requests_active"] == 0


@pytest.mark.asyncio
async def test_a_knowledge_drain_serves_reads_refuses_writes_and_closes_proven(
    project_root: Path, project_tmp: Path
) -> None:
    """S2 Q2: record reads stay served while the held request drains; writes are refused."""
    service = GatedService()
    drain = DrainController(deadline_seconds=30)
    app = _app(project_root, project_tmp, service=service, drain=drain)
    try:
        async with _client(app) as client:
            held = asyncio.create_task(client.get(STATUS_PATH, headers=AUTH))
            for _ in range(250):
                if service.entered == 1:
                    break
                await asyncio.sleep(0.02)
            assert service.entered == 1
            assert (await client.post("/v1/drain", headers=AUTH)).status_code == 202
            assert (await client.get("/knowledge-v1/records", headers=AUTH)).status_code == 200
            write = await client.post("/knowledge-v1/imports/validate", headers=AUTH, content=b"{}")
            assert_draining_refusal(write, RETRY_AFTER_SECONDS)
            # PM decision on S2 fix round 1: retrieval runs the embedding model, so it is
            # refused too; the correction client treats this 503 as transient (it retries).
            retrieval = await client.post("/knowledge-v1/retrieval", headers=AUTH, content=b"{}")
            assert_draining_refusal(retrieval, RETRY_AFTER_SECONDS)
            assert drain.state == "draining"
            service.gate.set()
            assert (await held).status_code == 200
            await drain_finished(drain)
    finally:
        service.gate.set()
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_ready_is_keyed_and_health_stays_public(
    project_root: Path, project_tmp: Path
) -> None:
    async with _client(_app(project_root, project_tmp)) as client:
        assert (await client.get("/health")).status_code == 200
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            assert (await client.get("/ready", headers=headers)).status_code == 401
        keyed = await client.get("/ready", headers=AUTH)
        assert keyed.status_code == 200 and keyed.json()["ready"] is True


@pytest.mark.asyncio
async def test_public_ready_answers_only_the_boolean(project_root: Path, project_tmp: Path) -> None:
    reasons: list[str | None] = [None]
    app = _app(project_root, project_tmp, ready_public=True, health_reason=lambda: reasons[0])
    async with _client(app) as client:
        ready = await client.get("/ready")
        assert ready.status_code == 200 and ready.json() == {"ready": True}
        reasons[0] = "backend_cleanup_failed"
        failed = await client.get("/ready")
        assert failed.status_code == 503 and failed.json() == {"ready": False}


@pytest.mark.asyncio
async def test_an_owned_resource_fault_fails_health_and_readiness(
    project_root: Path, project_tmp: Path
) -> None:
    reasons: list[str | None] = [None]
    app = _app(project_root, project_tmp, health_reason=lambda: reasons[0])
    async with _client(app) as client:
        assert (await client.get("/ready", headers=AUTH)).status_code == 200
        reasons[0] = "gpu_lease_stranded"
        ready = await client.get("/ready", headers=AUTH)
        assert ready.status_code == 503
        assert ready.json()["ready"] is False and ready.json()["reason"] == "service_failed"
        health = await client.get("/health")
        assert health.status_code == 503 and health.json()["reason"] == "gpu_lease_stranded"


class _ConceptPort:
    """Labelled route double with a real model pool and an injectable close boundary."""

    def __init__(self, pool: ConceptModelPool, *, release: bool) -> None:
        self.model_pool = pool
        self.release = release

    async def close(self) -> None:
        if self.release:
            await self.model_pool.aclose()


@pytest.mark.asyncio
async def test_concept_stop_failure_fails_knowledge_signals(
    project_root: Path, project_tmp: Path
) -> None:
    fail_close = True

    class Backend:
        async def aclose(self) -> None:
            if fail_close:
                raise RuntimeError("private backend failure")

    async def load() -> Backend:
        return Backend()

    pool = ConceptModelPool(
        ConceptModelPoolSettings.model_validate(_cpu_block()), None, {"reranker": load}
    )
    try:
        with pytest.raises(ConceptModelPoolError, match="did not close"):
            async with pool.use("reranker"):
                pass
        assert (await pool.snapshot())["reranker"] == "stop_failed"
        app = _app(
            project_root,
            project_tmp,
            service=IndexOnlyService(),
            concept_pool_service=_ConceptPort(pool, release=True),
        )
        async with _client(app) as client:
            health = await client.get("/health")
            ready = await client.get("/ready", headers=AUTH)
            assert (health.status_code, ready.status_code) == (503, 503), (
                "failed concept cleanup was reported healthy and ready"
            )
            assert health.json()["reason"] == "backend_cleanup_failed"
            assert ready.json()["loaded"] is True
            fail_close = False
            await pool.aclose()
            after = await client.get("/ready", headers=AUTH)
            assert after.status_code == 200 and after.json()["loaded"] is False
    finally:
        fail_close = False
        await pool.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("release", [False, True])
async def test_knowledge_drain_requires_concept_release_with_no_http_work(
    project_root: Path, project_tmp: Path, release: bool
) -> None:
    class Backend:
        async def aclose(self) -> None:
            pass

    async def load() -> Backend:
        return Backend()

    pool = ConceptModelPool(
        ConceptModelPoolSettings.model_validate(_cpu_block()), None, {"reranker": load}
    )
    drain = DrainController(deadline_seconds=5)
    app = _app(
        project_root,
        project_tmp,
        service=IndexOnlyService(),
        drain=drain,
        concept_pool_service=_ConceptPort(pool, release=release),
    )
    borrower = pool.use("reranker")
    await borrower.__aenter__()
    try:
        async with _client(app) as client:
            assert (await client.get("/ready", headers=AUTH)).json()["requests_active"] == 0
            assert (await client.post("/v1/drain", headers=AUTH)).status_code == 202
            await drain_finished(drain)
            assert drain.state == "failed", "knowledge drain claimed release with a live borrower"
    finally:
        try:
            if release:
                with pytest.raises(ConceptModelPoolError, match="closed while it was in use"):
                    await borrower.__aexit__(None, None, None)
            else:
                await borrower.__aexit__(None, None, None)
        finally:
            await pool.aclose()
    assert pool.lifecycle().released


@pytest.mark.asyncio
async def test_knowledge_counts_owned_model_loads_and_proves_a_completed_close(
    project_root: Path, project_tmp: Path
) -> None:
    class Backend:
        async def aclose(self) -> None:
            pass

    async def load() -> Backend:
        return Backend()

    pool = ConceptModelPool(
        ConceptModelPoolSettings.model_validate(_cpu_block()), None, {"reranker": load}
    )
    source = _KnowledgeSignals(ActiveRequests(), _api_settings(), lambda: None, (pool,))
    before = source.counters()
    assert not before.loaded and before.load is not None
    assert before.load.loads_total == 0 and before.load.seconds_last is None
    async with pool.use("reranker"):
        reading = source.counters()
        assert reading.loaded and reading.load is not None
        assert reading.load.loads_total == 1 and reading.load.seconds_last is not None
        assert not source.released()
    await pool.aclose()
    after = source.counters()
    assert not after.loaded and after.load == reading.load and source.released()

    cold_pool = ConceptModelPool(
        ConceptModelPoolSettings.model_validate(_cpu_block()), None, {"reranker": load}
    )

    class UsesModel(IndexOnlyService):
        async def get_index_status(self) -> IndexStatus:
            async with cold_pool.use("reranker"):
                return await super().get_index_status()

    app = _app(
        project_root,
        project_tmp,
        service=UsesModel(),
        concept_pool_service=_ConceptPort(cold_pool, release=True),
        profile_sha256="a" * 64,
    )
    try:
        async with _client(app) as client:
            before = (await client.get("/ready", headers=AUTH)).json()
            assert before["cold_start_seconds_last"] is None
            assert (await client.get(STATUS_PATH, headers=AUTH)).status_code == 200
            after_wire = (await client.get("/ready", headers=AUTH)).json()
            assert isinstance(after_wire["cold_start_seconds_last"], float)
            assert after_wire["cold_start_seconds_last"] >= 0
    finally:
        await cold_pool.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "status", "remote", "result", "retry"),
    [
        ("embedding_overloaded", None, None, (503, "embedding_overloaded"), "9"),
        ("embedding_timeout", None, None, (504, "embedding_timeout"), None),
        ("embedding_request_failed", 503, None, (503, "embedding_unavailable"), "9"),
        (
            "embedding_request_failed",
            502,
            "backend_identity_mismatch",
            (503, "backend_identity_mismatch"),
            None,
        ),
    ],
)
async def test_knowledge_exposes_only_fixed_dependency_codes_and_scoped_retry_advice(
    project_root: Path,
    project_tmp: Path,
    code: str,
    status: int | None,
    remote: str | None,
    result: tuple[int, str],
    retry: str | None,
) -> None:
    class Refuses(IndexOnlyService):
        async def get_index_status(self) -> IndexStatus:
            error = _embedding_refusal(
                OpenAIEmbeddingError(
                    code, "private dependency details", status_code=status, remote_code=remote
                )
            )
            assert error is not None
            raise error

    async with _client(_app(project_root, project_tmp, service=Refuses())) as client:
        response = await client.get(STATUS_PATH, headers=AUTH)
    assert (response.status_code, response.json()["error"]["code"]) == result
    assert "private dependency details" not in response.text
    assert response.headers.get("retry-after") == retry


def _scope(path: str, method: str = "GET") -> Scope:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
        "state": {},
    }


async def _call(middleware: Any, path: str, method: str = "GET") -> list[Message]:
    messages: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        messages.append(message)

    await middleware(_scope(path, method), receive, send)
    return messages


@pytest.mark.asyncio
async def test_a_shutting_down_boundary_refuses_work_but_answers_signals() -> None:
    async def inner(scope: Scope, receive: Receive, send: Send) -> None:
        _ = (scope, receive)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    load = ActiveRequests()
    middleware = _KnowledgeBoundaryMiddleware(inner, settings=_api_settings(), load=load)
    assert (await _call(middleware, "/work"))[0]["status"] == 200
    assert load.count == 0 and not load.closing
    await middleware._shutdown_owned_requests()
    assert load.closing
    assert (await _call(middleware, "/work"))[0]["status"] == 503
    # Signal reads are answered, not refused, and never counted.
    for path in ("/ready", "/health"):
        assert (await _call(middleware, path))[0]["status"] == 200
    # A signal path with another method is ordinary work.
    assert (await _call(middleware, "/ready", "POST"))[0]["status"] == 503
    assert load.count == 0


def test_a_closing_boundary_is_reported_as_draining() -> None:
    load = ActiveRequests()
    source = _KnowledgeSignals(load, _api_settings(), lambda: None)
    front = _context().front("knowledge-curator", source)
    assert front.ready_response()[0] == 200
    load.closing = True
    status, body = front.ready_response()
    assert status == 503 and body["reason"] == "service_draining"
    # Draining is not a liveness failure: a restart would not help.
    assert front.health_failure() is None


@pytest.mark.asyncio
async def test_the_service_is_not_replicable_and_exposes_no_service_info(
    project_root: Path, project_tmp: Path
) -> None:
    app = _app(project_root, project_tmp)
    async with _client(app) as client:
        assert (await client.get("/v1/service-info", headers=AUTH)).status_code == 404
    source = _KnowledgeSignals(ActiveRequests(), _api_settings(), lambda: None)
    block = _context().front("knowledge-curator", source).info_block()
    assert block["replicable"] is False and block["local_stores"] == ["KnowledgeStore"]
    assert block["protocol"] == "service-signals/1"
    assert block["capacity"]["requests_limit"] == 3
