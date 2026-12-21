"""The scopes each knowledge-service stack gives the principal that consumes it (decision 553).

The merged edit path calls ``concept-retrieval`` and the auto-reference stage calls the
auto-bundle routes with the same ``correction_retrieval`` key. A stack whose consuming principal
lacks a scope its routes need answers 403 at run time, so the required set is derived here from
``_SERVICE_ROUTES`` (never a copied list) and checked on every committed overlay stack. The
middleware itself is unchanged: a key without the scope still gets 403.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from starlette.testclient import TestClient
from starlette.types import Receive, Scope, Send

from image_correction.config import RuntimeSettings
from image_correction.knowledge_service_identity import (
    _SERVICE_ROUTES,
    AUTO_BUNDLE_ROUTE_PREFIX,
    CONCEPT_RETRIEVAL_ROUTE,
    KnowledgeServiceIdentityMiddleware,
    required_service_scope,
)
from tests.unit.test_concept_wiring_config import (
    KNOWLEDGE_PROFILE,
    KNOWLEDGE_PROFILES,
    ROOT,
    _merged,
    _raw,
)

OVERLAYS = "configs/overlays/"
FLOW_PROFILES = ROOT / "configs/vast/flow-profiles.json"
CLIENT_EXAMPLE = OVERLAYS + "merged-concepts.example.yaml"
CLIENT_H200 = OVERLAYS + "merged-concepts.h200.example.yaml"


def _vast_knowledge_document() -> tuple[str, list[str], dict[str, str]]:
    flows = json.loads(FLOW_PROFILES.read_text(encoding="utf-8"))
    document = flows["documents"]["knowledge-service"]
    return document["base"], list(document["overlays"]), dict(document["set"])


def _stacks() -> dict[str, tuple[str, list[str], str]]:
    vast_base, vast_overlays, _ = _vast_knowledge_document()
    return {
        "example": (
            KNOWLEDGE_PROFILE,
            [OVERLAYS + "concept-retrieval.example.yaml"],
            CLIENT_EXAMPLE,
        ),
        "h200": (
            KNOWLEDGE_PROFILE,
            [OVERLAYS + "concept-retrieval.h200.example.yaml"],
            CLIENT_H200,
        ),
        "vast": (vast_base, vast_overlays, CLIENT_H200),
    }


def _compose(base: str, overlays: list[str]) -> dict[str, Any]:
    document = _raw(base)
    for overlay in overlays:
        document = _merged(document, _raw(overlay))
    _, vast_overlays, assignments = _vast_knowledge_document()
    if overlays == vast_overlays:
        # The flow document's ``set`` values (dotted paths) complete the vast stack.
        for dotted, value in assignments.items():
            *parents, leaf = dotted.split(".")
            target = document
            for part in parents:
                target = target[part]
            target[leaf] = value
        # Decision 925: the renderer binds the local judge's reader identity from the selected
        # consumer (vast_flow_profile._bind_knowledge_reader, covered in test_vast_flow_profile).
        # The committed stack must still leave it unbound; a labelled stand-in completes it here.
        index = document["knowledge"]["index"]
        assert index["transfer_reader"]["mode"] == "judge"
        assert "verification_reader_model_id" not in index
        index["verification_reader_model_id"] = "fixture-l40s-reader"
    return document


def _bundle_scopes() -> frozenset[str]:
    prefix = re.escape(AUTO_BUNDLE_ROUTE_PREFIX)
    return frozenset(
        scope for _, pattern, scope in _SERVICE_ROUTES if pattern.pattern.startswith(prefix)
    )


def _concept_scope() -> str:
    scope = required_service_scope("POST", CONCEPT_RETRIEVAL_ROUTE)
    assert scope is not None
    return scope


def _consumer_scopes(knowledge: dict[str, Any], client_key_file: str) -> set[str]:
    holders = [
        principal
        for principal in knowledge["auto_bundle"]["principals"].values()
        if principal["api_key_file"] == client_key_file
    ]
    assert len(holders) == 1, "the client key file must name exactly one knowledge principal"
    return set(holders[0]["scopes"])


def _missing(knowledge: dict[str, Any], client: dict[str, Any]) -> set[str]:
    """Scopes the consuming principal needs for the routes its client and stage call."""

    needed = set(_bundle_scopes())
    if knowledge.get("concept_retrieval") is not None:
        needed.add(_concept_scope())
    assert "concepts" not in client["merged_vlm"]
    key = knowledge["auto_bundle"]["principals"]["correction_retrieval"]["api_key_file"]
    return needed - _consumer_scopes(knowledge, key)


@pytest.mark.parametrize("name", sorted(_stacks()))
def test_every_overlay_stack_gives_its_consumer_the_scopes_its_routes_need(name: str) -> None:
    base, overlays, client_overlay = _stacks()[name]
    composed = _compose(base, overlays)

    settings = RuntimeSettings.model_validate(composed)
    assert settings.knowledge is not None and settings.knowledge.concept_retrieval is not None
    assert _missing(composed["knowledge"], _raw(client_overlay)) == set()


@pytest.mark.parametrize("name", sorted(_stacks()))
def test_a_stack_without_the_concept_scope_is_reported_missing(name: str) -> None:
    base, overlays, client_overlay = _stacks()[name]
    composed = _compose(base, overlays)
    client = _raw(client_overlay)
    key = composed["knowledge"]["auto_bundle"]["principals"]["correction_retrieval"]["api_key_file"]
    for principal in composed["knowledge"]["auto_bundle"]["principals"].values():
        if principal["api_key_file"] == key:
            principal["scopes"] = [s for s in principal["scopes"] if s != _concept_scope()]

    assert _missing(composed["knowledge"], client) == {_concept_scope()}


def test_the_client_key_files_of_the_stacks_name_the_correction_principal() -> None:
    for _, overlays, client_overlay in _stacks().values():
        principals = _raw(overlays[-1])["knowledge"]["auto_bundle"]["principals"]
        assert "concepts" not in _raw(client_overlay)["merged_vlm"]
        assert _concept_scope() in principals["correction_retrieval"]["scopes"]


@pytest.mark.parametrize("path", KNOWLEDGE_PROFILES)
def test_every_committed_knowledge_profile_gives_the_correction_principal_the_bundle_scopes(
    path: str,
) -> None:
    principals = _raw(path)["knowledge"]["auto_bundle"]["principals"]

    assert _bundle_scopes() <= set(principals["correction_retrieval"]["scopes"])


def test_the_derived_required_scopes_cover_every_route_of_the_service() -> None:
    every = {scope for _, _, scope in _SERVICE_ROUTES}

    assert _bundle_scopes() | {_concept_scope()} <= every
    assert _concept_scope() not in _bundle_scopes()
    assert _bundle_scopes()


# The middleware is unchanged: every route still refuses a key lacking exactly its scope.

_SAMPLES = (
    AUTO_BUNDLE_ROUTE_PREFIX,
    f"{AUTO_BUNDLE_ROUTE_PREFIX}/autobundle-{'a' * 24}",
    f"{AUTO_BUNDLE_ROUTE_PREFIX}/autobundle-{'a' * 24}/blobs/{'b' * 64}",
    CONCEPT_RETRIEVAL_ROUTE,
    "/knowledge-v1/concept-pool",
)


@pytest.mark.parametrize(
    ("method", "pattern", "scope"), _SERVICE_ROUTES, ids=[item[2] for item in _SERVICE_ROUTES]
)
def test_without_its_scope_each_route_still_answers_403(
    method: str, pattern: re.Pattern[str], scope: str
) -> None:
    path = next(sample for sample in _SAMPLES if pattern.fullmatch(sample))
    reached: list[str] = []

    async def inner(scope_: Scope, receive: Receive, send: Send) -> None:
        if scope_["type"] != "http":
            return
        reached.append(scope_["path"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    all_scopes = {item for _, _, item in _SERVICE_ROUTES}
    wrapped = KnowledgeServiceIdentityMiddleware(
        service_app=inner,
        curator_app=inner,
        expected_authorization=b"Bearer test-key",
        principal_id="correction_retrieval",
        scopes=all_scopes - {scope},
    )
    # No ``with``: the stub application has no lifespan to run.
    client = TestClient(wrapped, raise_server_exceptions=False)
    response = client.request(method, path, headers={"Authorization": "Bearer test-key"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "service_identity_forbidden"
    assert reached == []
