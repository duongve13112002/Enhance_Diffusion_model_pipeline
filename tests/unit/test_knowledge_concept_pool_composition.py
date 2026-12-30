"""R3-ROUTE-A W1: the knowledge listener composes the concept-pool route from its profile block.

The model backends are labelled doubles that fail the test if a model is ever loaded; the app,
the identity middleware, the pool profile files and the strict contracts are real.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

import image_correction.knowledge_server as knowledge_server
from image_correction.concept_pool_binding import PoolBindingRegistry
from image_correction.concept_pool_service import ConceptPoolService
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_server import ConceptBackendFactories
from image_correction.knowledge_service_identity import CONCEPT_POOL_ROUTE
from image_correction.secrets import SecretLoader
from tests.support.tracked_configs import copy_tracked_tree
from tests.unit.test_knowledge_auto_bundle_service import (
    ALL_SCOPES,
    SERVICE_HEADERS,
    _composition_payload,
    _owned_root,
)

POOL_OVERLAY = "configs/overlays/concept-pool-route-a.example.yaml"
RETRIEVAL_OVERLAY = "configs/overlays/concept-retrieval.example.yaml"
BODY = {"contract_version": "concept-pool-v1", "job_id": "job-1", "text": "a bowl of pho"}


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


async def _never_loaded(_settings: Any, *, device_id: str) -> Any:
    raise AssertionError(f"no model may load on {device_id}")


def _concept_backend(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("no concept model may load during composition or a closed answer")


FACTORIES = ConceptBackendFactories(restorer=_concept_backend, reranker=_concept_backend)


def _owned_root_with_configs(project_root: Path, project_tmp: Path) -> Path:
    root = _owned_root(project_tmp)
    if not (root / "configs").exists():
        copy_tracked_tree(project_root, root)
    return root


def _block(project_root: Path, **changes: Any) -> dict[str, Any]:
    loaded = yaml.safe_load((project_root / POOL_OVERLAY).read_text(encoding="utf-8"))
    return {**loaded["knowledge"]["concept_pool"], **changes}


def _payload(
    project_root: Path, root: Path, *, retrieval: bool = False, **changes: Any
) -> dict[str, Any]:
    payload = _composition_payload(project_root, root)
    knowledge = payload["knowledge"]
    knowledge["concept_pool"] = _block(project_root, **changes)
    scopes = [*ALL_SCOPES, "concepts:pool"]
    if retrieval:
        block = yaml.safe_load((project_root / RETRIEVAL_OVERLAY).read_text(encoding="utf-8"))
        knowledge["concept_retrieval"] = {
            **block["knowledge"]["concept_retrieval"],
            "retrieval_seconds": 100.0,
        }
        scopes.append("concepts:retrieve")
    knowledge["auto_bundle"]["principals"]["correction_retrieval"]["scopes"] = scopes
    return payload


def _compose(payload: dict[str, Any], root: Path, **kwargs: Any) -> Any:
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)
    return knowledge_server.compose_curator_service(resolved, **kwargs)


def test_the_profile_block_composes_a_served_route_and_loads_no_model(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)
    composition = _compose(
        _payload(project_root, root),
        root,
        managed_embedding_backend_factory=_never_loaded,
        concept_backend_factories=FACTORIES,
    )

    with TestClient(composition.app, raise_server_exceptions=False) as client:
        answered = client.post(CONCEPT_POOL_ROUTE, json=BODY, headers=SERVICE_HEADERS)

    assert answered.status_code == 200
    body = answered.json()
    # No catalogue exists yet: the closed answer is an empty failed pool, never a model call.
    assert body["status"] == "failed" and body["pool"] == []
    assert body["failure"] == "catalogue_unusable"


def test_the_composed_service_is_the_pool_service_over_the_block_and_shares_the_registry(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)
    seen: list[Any] = []
    original = knowledge_server.compose_concept_pool_service

    def capture(*args: Any) -> Any:
        service = original(*args)
        seen.append((args[1].concept_pool, args[2], args[4], service))
        return service

    monkeypatch.setattr(knowledge_server, "compose_concept_pool_service", capture)

    _compose(
        _payload(project_root, root, k=3, t=0.5),
        root,
        managed_embedding_backend_factory=_never_loaded,
        concept_backend_factories=FACTORIES,
    )

    ((block, production, bindings, service),) = seen
    assert isinstance(service, ConceptPoolService)
    assert (block.k, block.t, block.restoration) == (3, 0.5, True)
    assert isinstance(bindings, PoolBindingRegistry)
    # The registry the pool records into is the one the production freeze checks.
    assert production._pool_bindings is bindings
    assert bindings._max_entries == block.binding_max_entries
    assert bindings._ttl == block.binding_ttl_seconds


def test_both_routes_share_one_model_pool_when_the_pool_restores(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)
    built: list[Any] = []
    original_pool = knowledge_server.compose_model_pool

    def count_pools(*args: Any, **kwargs: Any) -> Any:
        built.append(original_pool(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr(knowledge_server, "compose_model_pool", count_pools)
    handed: dict[str, Any] = {}
    retrieval = knowledge_server.compose_concept_retrieval_service
    pool = knowledge_server.compose_concept_pool_service

    def capture_retrieval(*args: Any) -> Any:
        handed["retrieval"] = args[5]
        return retrieval(*args)

    def capture_pool(*args: Any) -> Any:
        handed["pool"] = args[6]
        return pool(*args)

    monkeypatch.setattr(knowledge_server, "compose_concept_retrieval_service", capture_retrieval)
    monkeypatch.setattr(knowledge_server, "compose_concept_pool_service", capture_pool)

    _compose(
        _payload(project_root, root, retrieval=True),
        root,
        managed_embedding_backend_factory=_never_loaded,
        concept_backend_factories=FACTORIES,
    )

    assert len(built) == 1
    assert handed["retrieval"] is handed["pool"] is built[0]


def test_a_pool_without_restoration_composes_no_model_pool(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a pool that does not restore needs no model pool")

    monkeypatch.setattr(knowledge_server, "compose_model_pool", refuse)

    composition = _compose(
        _payload(
            project_root,
            root,
            restoration=False,
            model_pool_profile=None,
            restored_prompt_scoring=None,
        ),
        root,
        managed_embedding_backend_factory=_never_loaded,
    )

    with TestClient(composition.app, raise_server_exceptions=False) as client:
        answered = client.post(CONCEPT_POOL_ROUTE, json=BODY, headers=SERVICE_HEADERS)
    assert answered.status_code == 200 and answered.json()["failure"] == "catalogue_unusable"


def test_a_profile_without_the_block_serves_no_pool_route_and_no_registry(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)
    seen: list[Any] = []
    real = knowledge_server.ConcreteKnowledgeProductionService

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs.get("pool_bindings", "absent"))
        return real(*args, **kwargs)

    monkeypatch.setattr(knowledge_server, "ConcreteKnowledgeProductionService", spy)
    composition = _compose(
        _composition_payload(project_root, root),
        root,
        managed_embedding_backend_factory=_never_loaded,
    )

    with TestClient(composition.app, raise_server_exceptions=False) as client:
        refused = client.post(CONCEPT_POOL_ROUTE, json=BODY, headers=SERVICE_HEADERS)

    assert refused.status_code in {403, 404}
    assert seen == [None]


def test_a_supplied_service_without_the_block_is_refused(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="disabled route"):
        _compose(
            _composition_payload(project_root, root),
            root,
            managed_embedding_backend_factory=_never_loaded,
            concept_pool_service=object(),
        )


def test_the_block_needs_the_owned_production_embedding_runtime(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)

    class _Production:
        async def close(self) -> None:
            return None

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="owned production embedding"):
        _compose(
            _payload(project_root, root),
            root,
            production_service=_Production(),
            auto_bundle_service=_Production(),
        )
