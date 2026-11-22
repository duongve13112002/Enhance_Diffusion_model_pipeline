"""R3-CONCEPT-WIRING C3: the knowledge listener composes the concept route from its profile block.

The model backends are labelled doubles that fail the test if a model is ever loaded (decision
364(3): composition and a closed first answer load nothing); the app, the identity middleware, the
pool profile files and the strict contracts are real.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

import image_correction.knowledge_server as knowledge_server
from image_correction.concept_pool_loaders import cuda_allocated_bytes
from image_correction.concept_retrieval_service import ConceptRetrievalService
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_server import ConceptBackendFactories
from image_correction.knowledge_service_identity import CONCEPT_RETRIEVAL_ROUTE
from image_correction.secrets import SecretLoader
from tests.support.tracked_configs import copy_tracked_tree
from tests.unit.test_knowledge_auto_bundle_service import (
    ALL_SCOPES,
    SERVICE_HEADERS,
    _composition_payload,
    _owned_root,
)

OVERLAY = "configs/overlays/concept-retrieval.example.yaml"
BODY = {
    "contract_version": "concept-retrieval-v3",
    "job_id": "job-1",
    "text": "a bowl of pho",
    "model_quotes": ["a bowl of pho"],
}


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
    """An owned root that carries the pool and member profile files the composition reads."""

    root = _owned_root(project_tmp)
    if not (root / "configs").exists():
        copy_tracked_tree(project_root, root)
    return root


def _payload(project_root: Path, root: Path, *, scope: bool = True) -> dict[str, Any]:
    payload = _composition_payload(project_root, root)
    knowledge = payload["knowledge"]
    block = yaml.safe_load((project_root / OVERLAY).read_text(encoding="utf-8"))["knowledge"][
        "concept_retrieval"
    ]
    # Below the dev API request deadline; the overlay's own value belongs to its 8 GB profile.
    knowledge["concept_retrieval"] = {**block, "retrieval_seconds": 100.0}
    if scope:
        principal = knowledge["auto_bundle"]["principals"]["correction_retrieval"]
        principal["scopes"] = [*ALL_SCOPES, "concepts:retrieve"]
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
        answered = client.post(CONCEPT_RETRIEVAL_ROUTE, json=BODY, headers=SERVICE_HEADERS)

    assert answered.status_code == 200
    body = answered.json()
    # No catalogue exists yet: the closed answer is "no concepts", never an error or a model call.
    assert body["status"] == "failed" and body["concepts"] == []
    assert body["failure"] == "catalogue_unusable"


def test_the_composed_service_is_the_concept_service_over_the_profile_block(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)
    seen: list[Any] = []
    original = knowledge_server.compose_concept_retrieval_service

    def capture(*args: Any) -> Any:
        service = original(*args)
        seen.append((args[1].concept_retrieval, service))
        return service

    monkeypatch.setattr(knowledge_server, "compose_concept_retrieval_service", capture)

    _compose(
        _payload(project_root, root),
        root,
        managed_embedding_backend_factory=_never_loaded,
        concept_backend_factories=FACTORIES,
    )

    ((block, service),) = seen
    assert isinstance(service, ConceptRetrievalService)
    assert block.sent_concepts == 5 and block.retrieval_seconds == 100.0


@pytest.mark.parametrize("injected", [False, True], ids=["real-factories", "injected-factories"])
def test_only_real_member_factories_get_the_allocator_probe(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch, injected: bool
) -> None:
    # B4: the pool proves the allocator back at zero (allocator_zero_on_drain) only for real
    # Transformers members; injected test factories load nothing, so there is nothing to probe.
    root = _owned_root_with_configs(project_root, project_tmp)
    probes: list[Any] = []
    real_pool = knowledge_server.ConceptModelPool

    def spy(*args: Any, **kwargs: Any) -> Any:
        probes.append(kwargs.get("allocator_probe"))
        return real_pool(*args, **kwargs)

    monkeypatch.setattr(knowledge_server, "ConceptModelPool", spy)
    extra: dict[str, Any] = {"concept_backend_factories": FACTORIES} if injected else {}
    _compose(
        _payload(project_root, root), root, managed_embedding_backend_factory=_never_loaded, **extra
    )

    assert probes == [None if injected else cuda_allocated_bytes]


def test_a_profile_without_the_block_serves_no_concept_route(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)
    payload = _composition_payload(project_root, root)
    composition = _compose(payload, root, managed_embedding_backend_factory=_never_loaded)

    with TestClient(composition.app, raise_server_exceptions=False) as client:
        refused = client.post(CONCEPT_RETRIEVAL_ROUTE, json=BODY, headers=SERVICE_HEADERS)

    assert refused.status_code in {403, 404}


def test_a_supplied_service_without_the_block_is_refused(
    project_root: Path, project_tmp: Path
) -> None:
    root = _owned_root_with_configs(project_root, project_tmp)

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="disabled route"):
        _compose(
            _composition_payload(project_root, root),
            root,
            managed_embedding_backend_factory=_never_loaded,
            concept_retrieval_service=object(),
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
