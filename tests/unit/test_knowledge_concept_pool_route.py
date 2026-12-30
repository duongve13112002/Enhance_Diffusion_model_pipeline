"""R3-ROUTE-A W1: the concept-pool route, its scope and its lifecycle.

The pool service and the production service are labelled doubles; the app, the identity middleware
and the strict contracts are real.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from image_correction.concept_pool_client import ConceptPoolClientError, KnowledgeConceptPoolClient
from image_correction.concept_pool_contracts import (
    ConceptPoolRequest,
    ConceptPoolResponse,
    PoolContractMismatchError,
    PoolContractVersion,
    canonical_pool_response_bytes,
    failed_pool_response,
)
from image_correction.knowledge_api import GatewayPrincipal, create_knowledge_app
from image_correction.knowledge_auto_bundles import SERVICE_PRINCIPAL_ID
from image_correction.knowledge_service_identity import (
    CONCEPT_POOL_ROUTE,
    CONCEPT_RETRIEVAL_ROUTE,
    SCOPE_CONCEPTS_POOL,
    SCOPE_CONCEPTS_RETRIEVE,
    SERVICE_PRINCIPAL_STATE_KEY,
    SERVICE_SCOPES_STATE_KEY,
    KnowledgeServiceIdentityMiddleware,
    required_service_scope,
)
from tests.unit import test_knowledge_api as api_fixture

KEY = "test-owned-dummy-pool-key-" + "f" * 16
HEADERS = {"Authorization": f"Bearer {KEY}"}
BODY = {"contract_version": "concept-pool-v1", "job_id": "job-1", "text": "a bowl of pho"}


class RecordingPool:
    """Labelled double of the pool service: records lifecycle, requests and principals."""

    def __init__(self, events: list[str], version: PoolContractVersion = "concept-pool-v1") -> None:
        self.events = events
        self.version = version
        self.calls: list[tuple[ConceptPoolRequest, str]] = []

    async def start(self) -> None:
        self.events.append("pool:start")

    async def pool(self, request: ConceptPoolRequest, principal_id: str) -> ConceptPoolResponse:
        if request.contract_version != self.version:
            raise PoolContractMismatchError(self.version, request.contract_version)
        self.calls.append((request, principal_id))
        return failed_pool_response(request, "catalogue_unusable", seconds=0.25)

    async def close(self) -> None:
        self.events.append("pool:close")


class RecordingProduction:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def close(self) -> None:
        self.events.append("production:close")


def build(
    project_tmp: Path,
    *,
    scopes: tuple[str, ...] = (SCOPE_CONCEPTS_POOL,),
    with_pool: bool = True,
    version: PoolContractVersion = "concept-pool-v1",
) -> tuple[Any, Any, RecordingPool, list[str]]:
    events: list[str] = []
    pool = RecordingPool(events, version)
    app = create_knowledge_app(
        store=api_fixture._store(project_tmp, project_tmp),
        import_limits=api_fixture._import_limits(),
        api_settings=api_fixture._api_settings(
            enable_index=True,
            enable_retrieval=True,
            enable_bundles=True,
            max_request_bytes=4_096,
            max_response_bytes=65_536,
        ),
        public_runtime=api_fixture._public_runtime(production_enabled=True),
        record_scan_limit=17,
        authorizer=api_fixture.FixedAuthorizer(GatewayPrincipal("curator-7")),
        production_service=RecordingProduction(events),  # type: ignore[arg-type]
        concept_pool_service=pool if with_pool else None,
    )
    wrapped = KnowledgeServiceIdentityMiddleware(
        service_app=app,
        curator_app=app,
        expected_authorization=f"Bearer {KEY}".encode("ascii"),
        principal_id=SERVICE_PRINCIPAL_ID,
        scopes=scopes,
    )
    return app, wrapped, pool, events


@pytest.mark.parametrize(
    ("served", "requested"),
    [("concept-pool-v1", "concept-pool-v2"), ("concept-pool-v2", "concept-pool-v1")],
)
async def test_http_version_mismatch_names_both_versions_at_both_ends(
    project_tmp: Path, served: PoolContractVersion, requested: PoolContractVersion
) -> None:
    _, wrapped, pool, _ = build(project_tmp, version=served)
    transport = httpx.ASGITransport(app=wrapped)
    client = KnowledgeConceptPoolClient(
        base_url="http://127.0.0.1",
        authorization=HEADERS["Authorization"].encode(),
        ca_bundle=None,
        connect_timeout_seconds=2.0,
        pool_seconds=3.0,
        max_response_bytes=4096,
        transport=transport,
        contract_version=requested,
    )
    request = client.make_request(job_id="job-1", text="a bowl of pho")
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        response = await http.post(CONCEPT_POOL_ROUTE, headers=HEADERS, json=request.model_dump())
    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "contract_version_unsupported",
        "message": f"Concept pool expects {served}, received {requested}.",
    }
    with pytest.raises(ConceptPoolClientError, match=f"{served}.*{requested}"):
        await client.pool(request)
    assert not pool.calls


def test_pool_request_refuses_conflicting_version_keys(project_tmp: Path) -> None:
    _, wrapped, pool, _ = build(project_tmp)
    content = (
        b'{"contract_version":"concept-pool-v2","contract_version":"concept-pool-v1",'
        b'"job_id":"job-1","text":"a bowl of pho"}'
    )
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_POOL_ROUTE, content=content, headers=HEADERS)
    assert response.status_code == 422
    assert not pool.calls


def test_the_scoped_service_key_gets_the_canonical_closed_answer(project_tmp: Path) -> None:
    _, wrapped, pool, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_POOL_ROUTE, json=BODY, headers=HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"
    request = ConceptPoolRequest.model_validate(BODY)
    assert response.content == canonical_pool_response_bytes(
        failed_pool_response(request, "catalogue_unusable", seconds=0.25)
    )
    assert json.loads(response.content)["failure"] == "catalogue_unusable"
    # The binding is recorded under the principal the identity middleware vouched for.
    assert pool.calls == [(request, SERVICE_PRINCIPAL_ID)]


def test_a_key_without_the_scope_never_reaches_the_service(project_tmp: Path) -> None:
    for scopes in (("auto_bundles:read",), (SCOPE_CONCEPTS_RETRIEVE,)):
        _, wrapped, pool, _ = build(project_tmp, scopes=scopes)
        with TestClient(wrapped, raise_server_exceptions=False) as client:
            response = client.post(CONCEPT_POOL_ROUTE, json=BODY, headers=HEADERS)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "service_identity_forbidden"
        assert pool.calls == []


def test_the_pool_scope_does_not_open_the_retrieval_route() -> None:
    assert required_service_scope("POST", CONCEPT_POOL_ROUTE) == SCOPE_CONCEPTS_POOL
    assert required_service_scope("POST", CONCEPT_RETRIEVAL_ROUTE) == SCOPE_CONCEPTS_RETRIEVE
    assert SCOPE_CONCEPTS_POOL != SCOPE_CONCEPTS_RETRIEVE


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE", "PATCH"])
def test_the_pool_route_needs_post(method: str) -> None:
    assert required_service_scope(method, CONCEPT_POOL_ROUTE) is None


@pytest.mark.parametrize(
    ("principal", "scopes"),
    [
        (None, None),
        ("someone-else", frozenset({SCOPE_CONCEPTS_POOL})),
        (SERVICE_PRINCIPAL_ID, {SCOPE_CONCEPTS_POOL}),
        (SERVICE_PRINCIPAL_ID, frozenset({"auto_bundles:read"})),
    ],
)
def test_the_route_itself_requires_a_marked_known_principal_holding_the_scope(
    project_tmp: Path, principal: str | None, scopes: object
) -> None:
    app, _, pool, _ = build(project_tmp)

    async def marked(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and principal is not None:
            state = scope.setdefault("state", {})
            state[SERVICE_PRINCIPAL_STATE_KEY] = principal
            state[SERVICE_SCOPES_STATE_KEY] = scopes
        await app(scope, receive, send)

    with TestClient(marked, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_POOL_ROUTE, json=BODY)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "service_identity_required"
    assert pool.calls == []


@pytest.mark.parametrize(
    "body",
    [
        {**BODY, "contract_version": "concept-pool-v3"},
        {**BODY, "text": ""},
        {**BODY, "job_id": "a b"},
        {**BODY, "unexpected": 1},
        {"job_id": "job-1"},
    ],
)
def test_a_request_the_strict_contract_refuses_is_a_422_before_the_service(
    project_tmp: Path, body: dict[str, Any]
) -> None:
    _, wrapped, pool, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_POOL_ROUTE, json=body, headers=HEADERS)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert pool.calls == []


def test_a_body_over_the_transport_bound_is_refused_while_streaming(project_tmp: Path) -> None:
    _, wrapped, pool, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(
            CONCEPT_POOL_ROUTE, json={**BODY, "text": "x" * 6_000}, headers=HEADERS
        )
    assert response.status_code == 413
    assert pool.calls == []


def test_the_route_is_absent_without_a_service(project_tmp: Path) -> None:
    plain, wrapped, _, _ = build(project_tmp, with_pool=False)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        assert client.post(CONCEPT_POOL_ROUTE, json=BODY, headers=HEADERS).status_code in {
            403,
            404,
        }
    assert CONCEPT_POOL_ROUTE not in {getattr(route, "path", "") for route in plain.routes}


def test_the_pool_service_starts_with_the_app_and_closes_before_production(
    project_tmp: Path,
) -> None:
    _, wrapped, _, events = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False):
        assert events == ["pool:start"]
    assert events == ["pool:start", "pool:close", "production:close"]


def test_production_still_closes_when_the_pool_service_fails_to_close(project_tmp: Path) -> None:
    events: list[str] = []

    class BrokenClose(RecordingPool):
        async def close(self) -> None:
            events.append("pool:close")
            raise RuntimeError("close failed")

    app = create_knowledge_app(
        store=api_fixture._store(project_tmp, project_tmp),
        import_limits=api_fixture._import_limits(),
        api_settings=api_fixture._api_settings(
            enable_index=True, enable_retrieval=True, enable_bundles=True
        ),
        public_runtime=api_fixture._public_runtime(production_enabled=True),
        record_scan_limit=17,
        authorizer=api_fixture.FixedAuthorizer(GatewayPrincipal("curator-7")),
        production_service=RecordingProduction(events),  # type: ignore[arg-type]
        concept_pool_service=BrokenClose(events),
    )
    with pytest.raises(RuntimeError, match="close failed"), TestClient(app):
        pass
    assert events == ["pool:start", "pool:close", "production:close"]


def test_the_pool_closes_before_the_retrieval_service_that_may_share_its_lender(
    project_tmp: Path,
) -> None:
    events: list[str] = []

    class Retrieval:
        async def start(self) -> None:
            events.append("retrieval:start")

        async def retrieve(self, request: Any) -> Any:
            raise AssertionError("not called")

        async def close(self) -> None:
            events.append("retrieval:close")

    app = create_knowledge_app(
        store=api_fixture._store(project_tmp, project_tmp),
        import_limits=api_fixture._import_limits(),
        api_settings=api_fixture._api_settings(
            enable_index=True, enable_retrieval=True, enable_bundles=True
        ),
        public_runtime=api_fixture._public_runtime(production_enabled=True),
        record_scan_limit=17,
        authorizer=api_fixture.FixedAuthorizer(GatewayPrincipal("curator-7")),
        production_service=RecordingProduction(events),  # type: ignore[arg-type]
        concept_retrieval_service=Retrieval(),
        concept_pool_service=RecordingPool(events),
    )
    with TestClient(app):
        pass
    assert events == [
        "retrieval:start",
        "pool:start",
        "pool:close",
        "retrieval:close",
        "production:close",
    ]


def test_the_pool_needs_the_production_service(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="production knowledge service"):
        create_knowledge_app(
            store=api_fixture._store(project_tmp, project_tmp),
            import_limits=api_fixture._import_limits(),
            api_settings=api_fixture._api_settings(),
            public_runtime=api_fixture._public_runtime(),
            record_scan_limit=17,
            authorizer=api_fixture.FixedAuthorizer(GatewayPrincipal("curator-7")),
            concept_pool_service=RecordingPool([]),
        )


def test_the_service_principal_never_reaches_a_curator_route(project_tmp: Path) -> None:
    _, wrapped, pool, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.get("/knowledge-v1/dashboard", headers=HEADERS)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "service_identity_forbidden"
    assert pool.calls == []
