"""R3-CONCEPT-WIRING C2: the concept-retrieval route, its scope and its lifecycle.

The concept service and the production service are labelled doubles; the app, the identity
middleware and the strict contracts are real.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from image_correction.concept_retrieval_contracts import (
    ConceptRetrievalRequest,
    ConceptRetrievalResponse,
    canonical_response_bytes,
    failed_response,
)
from image_correction.knowledge_api import GatewayPrincipal, create_knowledge_app
from image_correction.knowledge_auto_bundles import SERVICE_PRINCIPAL_ID
from image_correction.knowledge_service_identity import (
    CONCEPT_RETRIEVAL_ROUTE,
    SCOPE_CONCEPTS_RETRIEVE,
    SERVICE_PRINCIPAL_STATE_KEY,
    SERVICE_SCOPES_STATE_KEY,
    KnowledgeServiceIdentityMiddleware,
)
from tests.unit import test_knowledge_api as api_fixture

KEY = "test-owned-dummy-concept-key-" + "e" * 16
HEADERS = {"Authorization": f"Bearer {KEY}"}
BODY = {"contract_version": "concept-retrieval-v1", "job_id": "job-1", "text": "a bowl of pho"}


class RecordingConcepts:
    """Labelled double of the concept service: records lifecycle and requests."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.requests: list[ConceptRetrievalRequest] = []

    async def start(self) -> None:
        self.events.append("concepts:start")

    async def retrieve(self, request: ConceptRetrievalRequest) -> ConceptRetrievalResponse:
        self.requests.append(request)
        return failed_response(request, "no_mentions", seconds=0.25)

    async def close(self) -> None:
        self.events.append("concepts:close")


class RecordingProduction:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def close(self) -> None:
        self.events.append("production:close")


def build(
    project_tmp: Path,
    *,
    scopes: tuple[str, ...] = (SCOPE_CONCEPTS_RETRIEVE,),
    with_concepts: bool = True,
) -> tuple[Any, Any, RecordingConcepts, list[str]]:
    events: list[str] = []
    concepts = RecordingConcepts(events)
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
        concept_retrieval_service=concepts if with_concepts else None,
    )
    wrapped = KnowledgeServiceIdentityMiddleware(
        service_app=app,
        curator_app=app,
        expected_authorization=f"Bearer {KEY}".encode("ascii"),
        principal_id=SERVICE_PRINCIPAL_ID,
        scopes=scopes,
    )
    return app, wrapped, concepts, events


def test_the_scoped_service_key_gets_the_canonical_closed_answer(project_tmp: Path) -> None:
    _, wrapped, concepts, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_RETRIEVAL_ROUTE, json=BODY, headers=HEADERS)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"
    request = ConceptRetrievalRequest.model_validate(BODY)
    assert response.content == canonical_response_bytes(
        failed_response(request, "no_mentions", seconds=0.25)
    )
    assert json.loads(response.content)["failure"] == "no_mentions"
    assert concepts.requests == [request]


def test_a_key_without_the_scope_never_reaches_the_service(project_tmp: Path) -> None:
    _, wrapped, concepts, _ = build(project_tmp, scopes=("auto_bundles:read",))
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_RETRIEVAL_ROUTE, json=BODY, headers=HEADERS)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "service_identity_forbidden"
    assert concepts.requests == []


@pytest.mark.parametrize(
    ("principal", "scopes"),
    [
        (None, None),
        ("someone-else", frozenset({SCOPE_CONCEPTS_RETRIEVE})),
        (SERVICE_PRINCIPAL_ID, {SCOPE_CONCEPTS_RETRIEVE}),
        (SERVICE_PRINCIPAL_ID, frozenset({"auto_bundles:read"})),
    ],
)
def test_the_route_itself_requires_a_marked_known_principal_holding_the_scope(
    project_tmp: Path, principal: str | None, scopes: object
) -> None:
    app, _, concepts, _ = build(project_tmp)

    async def marked(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http" and principal is not None:
            state = scope.setdefault("state", {})
            state[SERVICE_PRINCIPAL_STATE_KEY] = principal
            state[SERVICE_SCOPES_STATE_KEY] = scopes
        await app(scope, receive, send)

    with TestClient(marked, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_RETRIEVAL_ROUTE, json=BODY)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "service_identity_required"
    assert concepts.requests == []


@pytest.mark.parametrize(
    "body",
    [
        {**BODY, "contract_version": "concept-retrieval-v2"},
        {**BODY, "text": ""},
        {**BODY, "job_id": "a b"},
        {**BODY, "unexpected": 1},
        {"job_id": "job-1"},
    ],
)
def test_a_request_the_strict_contract_refuses_is_a_422_before_the_service(
    project_tmp: Path, body: dict[str, Any]
) -> None:
    _, wrapped, concepts, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(CONCEPT_RETRIEVAL_ROUTE, json=body, headers=HEADERS)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert concepts.requests == []


def test_a_body_over_the_transport_bound_is_refused_while_streaming(project_tmp: Path) -> None:
    _, wrapped, concepts, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.post(
            CONCEPT_RETRIEVAL_ROUTE, json={**BODY, "text": "x" * 6_000}, headers=HEADERS
        )
    assert response.status_code == 413
    assert concepts.requests == []


def test_the_route_is_absent_without_a_service_and_accepts_only_post(project_tmp: Path) -> None:
    plain, wrapped, _, _ = build(project_tmp, with_concepts=False)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        assert client.post(CONCEPT_RETRIEVAL_ROUTE, json=BODY, headers=HEADERS).status_code in {
            403,
            404,
        }
    paths = {getattr(route, "path", "") for route in plain.routes}
    assert CONCEPT_RETRIEVAL_ROUTE not in paths
    _, with_service, _, _ = build(project_tmp)
    with TestClient(with_service, raise_server_exceptions=False) as client:
        assert client.get(CONCEPT_RETRIEVAL_ROUTE, headers=HEADERS).status_code in {403, 404, 405}


def test_the_concept_service_starts_with_the_app_and_closes_before_production(
    project_tmp: Path,
) -> None:
    _, wrapped, _, events = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False):
        assert events == ["concepts:start"]
    assert events == ["concepts:start", "concepts:close", "production:close"]


def test_production_still_closes_when_the_concept_service_fails_to_close(
    project_tmp: Path,
) -> None:
    events: list[str] = []

    class BrokenClose(RecordingConcepts):
        async def close(self) -> None:
            events.append("concepts:close")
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
        concept_retrieval_service=BrokenClose(events),
    )
    with pytest.raises(RuntimeError, match="close failed"), TestClient(app):
        pass
    assert events == ["concepts:start", "concepts:close", "production:close"]


def test_concept_retrieval_needs_the_production_service(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="production knowledge service"):
        create_knowledge_app(
            store=api_fixture._store(project_tmp, project_tmp),
            import_limits=api_fixture._import_limits(),
            api_settings=api_fixture._api_settings(),
            public_runtime=api_fixture._public_runtime(),
            record_scan_limit=17,
            authorizer=api_fixture.FixedAuthorizer(GatewayPrincipal("curator-7")),
            concept_retrieval_service=RecordingConcepts([]),
        )


def test_the_service_principal_never_reaches_a_curator_route(project_tmp: Path) -> None:
    _, wrapped, concepts, _ = build(project_tmp)
    with TestClient(wrapped, raise_server_exceptions=False) as client:
        response = client.get("/knowledge-v1/dashboard", headers=HEADERS)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "service_identity_forbidden"
    assert concepts.requests == []
