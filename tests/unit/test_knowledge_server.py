"""Runtime composition tests for the configured knowledge curator service."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

import image_correction.knowledge_server as knowledge_server_module
from image_correction.config import (
    KnowledgeSettings,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.gpu_lease import LeasedBackendFactory
from image_correction.knowledge_api import GatewayAuthContext
from image_correction.knowledge_production import production_embedding_health_reason
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_server import (
    DevelopmentLoopbackAuthorizer,
    compose_curator_service,
    serve_curator_service,
)
from image_correction.managed_embeddings import ManagedEmbeddingService
from tests.support.embedding_service_profile import managed_knowledge_dev_payload


async def _never_loaded(_settings: Any, *, device_id: str) -> Any:
    """Test seam of decision 364(3): composition must not load a model."""

    raise AssertionError(f"no embedding model may load on {device_id}")


def _resolved(project_root: Path, runtime_root: Path) -> ResolvedRuntimeSettings:
    settings = RuntimeSettings.model_validate(managed_knowledge_dev_payload(project_root))
    return resolve_runtime_settings(settings, runtime_root)


def test_composition_serves_same_origin_config_without_loading_models(
    project_root: Path,
    project_tmp: Path,
) -> None:
    composition = compose_curator_service(
        _resolved(project_root, project_tmp), managed_embedding_backend_factory=_never_loaded
    )

    with TestClient(composition.app) as client:
        response = client.get("/runtime-config.json")

    assert response.status_code == 200
    body = response.json()
    assert body["apiBasePath"] == "/knowledge-v1"
    assert body["maxPayloadBytes"] == 16_777_216
    assert body["features"] == {
        "assetRegions": True,
        "conflicts": True,
        "index": True,
        "retrieval": True,
        "bundles": True,
        "auditHistory": True,
    }
    assert composition.store.database_path.is_relative_to(project_tmp)


@pytest.mark.asyncio
async def test_development_authorizer_accepts_only_numeric_loopback_clients() -> None:
    authorizer = DevelopmentLoopbackAuthorizer("local-curator")

    accepted = await authorizer.authorize(GatewayAuthContext(state={}, client_host="127.0.0.1"))
    rejected = await authorizer.authorize(
        GatewayAuthContext(state={}, client_host="curator.internal")
    )

    assert accepted is not None and accepted.actor_id == "local-curator"
    assert rejected is None


def test_trusted_gateway_profile_requires_injected_authorizer(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api["trusted_gateway_required"] = True
    api["development_actor_id"] = None
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="authorizer"):
        compose_curator_service(resolved)


def test_trusted_gateway_profile_reaches_runner_with_injected_authorizer(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api["trusted_gateway_required"] = True
    api["development_actor_id"] = None
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    calls: list[dict[str, Any]] = []

    def runner(_app: object, **kwargs: Any) -> None:
        calls.append(kwargs)

    serve_curator_service(
        resolved,
        authorizer=DevelopmentLoopbackAuthorizer("injected-curator"),
        run_server=runner,
        managed_embedding_backend_factory=_never_loaded,
    )

    assert len(calls) == 1


def test_enabled_production_features_compose_the_concrete_service(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api["enable_retrieval"] = True
    api["enable_bundles"] = True
    api["enable_index"] = True
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)

    composition = compose_curator_service(resolved, managed_embedding_backend_factory=_never_loaded)

    with TestClient(composition.app) as client:
        response = client.get("/runtime-config.json")

    assert response.status_code == 200
    assert response.json()["features"] == {
        "assetRegions": True,
        "conflicts": True,
        "index": True,
        "retrieval": True,
        "bundles": True,
        "auditHistory": True,
    }


def _composition_with_captured_lease_factory(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, list[LeasedBackendFactory]]:
    """Compose dev.yaml (managed in-process embedding, host lease) and keep its factory."""

    captured: list[LeasedBackendFactory] = []
    original = knowledge_server_module.leased_embedding_backend_factory

    def capture(resolved: Any, factory: Any) -> Any:
        wrapped = original(resolved, factory)
        assert isinstance(wrapped, LeasedBackendFactory)
        captured.append(wrapped)
        return wrapped

    monkeypatch.setattr(knowledge_server_module, "leased_embedding_backend_factory", capture)
    composition = compose_curator_service(
        _resolved(project_root, project_tmp), managed_embedding_backend_factory=_never_loaded
    )
    assert len(captured) == 1
    return composition, captured


def test_knowledge_health_fails_when_the_owned_embedding_strands_its_lease(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA round 2 item 5: knowledge /health mirrors ``embed-serve`` (QA P3-13)."""

    composition, captured = _composition_with_captured_lease_factory(
        project_root, project_tmp, monkeypatch
    )
    with TestClient(composition.app) as client:
        assert client.get("/health").json()["status"] == "alive"
        captured[0]._mark_stranded()
        health = client.get("/health")
    assert health.status_code == 503
    assert health.json() == {
        "status": "unhealthy",
        "service": "knowledge-curator",
        "protocol_version": "v1",
        "reason": "gpu_lease_stranded",
    }


def test_knowledge_health_fails_when_the_owned_embedding_close_failed(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    composition, _captured = _composition_with_captured_lease_factory(
        project_root, project_tmp, monkeypatch
    )
    original = ManagedEmbeddingService.snapshot
    failed = {"value": False}

    def snapshot(self: ManagedEmbeddingService) -> Any:
        lifecycle = original(self)
        if not failed["value"]:
            return lifecycle
        return dataclasses.replace(lifecycle, cleanup_error_code="managed_embedding_cleanup_failed")

    monkeypatch.setattr(ManagedEmbeddingService, "snapshot", snapshot)
    with TestClient(composition.app) as client:
        assert client.get("/health").status_code == 200
        failed["value"] = True
        health = client.get("/health")
    assert health.status_code == 503
    assert health.json()["reason"] == "backend_cleanup_failed"


def test_external_embedding_has_no_owned_health_reason() -> None:
    assert production_embedding_health_reason(None) is None
    assert production_embedding_health_reason(object()) is None


@pytest.mark.parametrize("flag", ["enable_asset_regions", "enable_conflicts"])
def test_curation_feature_flags_can_be_disabled_at_composition(
    project_root: Path,
    project_tmp: Path,
    flag: str,
) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api[flag] = False
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)

    composition = compose_curator_service(resolved, managed_embedding_backend_factory=_never_loaded)
    with TestClient(composition.app) as client:
        feature = "assetRegions" if flag == "enable_asset_regions" else "conflicts"
        assert client.get("/runtime-config.json").json()["features"][feature] is False


def test_server_runner_receives_every_operational_value(
    project_root: Path,
    project_tmp: Path,
) -> None:
    calls: list[dict[str, Any]] = []

    def runner(_app: object, **kwargs: Any) -> None:
        calls.append(kwargs)

    serve_curator_service(
        _resolved(project_root, project_tmp),
        run_server=runner,
        managed_embedding_backend_factory=_never_loaded,
    )

    assert calls == [
        {
            "host": "127.0.0.1",
            "port": 8092,
            "workers": 1,
            "backlog": 256,
            "timeout_keep_alive": 5,
            "timeout_graceful_shutdown": 20,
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


def test_every_checked_in_knowledge_api_profile_declares_curation_limits(
    project_root: Path,
) -> None:
    profiles = [
        "dev.yaml",
        "evaluation/r3-gen-8gb-correction.example.yaml",
        "evaluation/r3-gen-8gb.example.yaml",
        "linux-h200.yaml",
        "external-knowledge.example.yaml",
        "services/knowledge.example.yaml",
        "external-sglang-qwen-image-2-1.example.yaml",
        "external-vllm-omni-flux2-klein-9b.example.yaml",
        "external-vllm-omni-flux2-klein.example.yaml",
        "r1-c06-three-route-evaluation.example.yaml",
        "r1-gemini-planner-e2e.example.yaml",
        "r1-private-flux-evaluation.example.yaml",
        "r1-white-mug-e2e.example.yaml",
    ]
    enabled = {
        "dev.yaml",
        "evaluation/r3-gen-8gb-correction.example.yaml",
        "evaluation/r3-gen-8gb.example.yaml",
        "linux-h200.yaml",
        "external-knowledge.example.yaml",
        "services/knowledge.example.yaml",
    }
    for profile in profiles:
        raw = yaml.safe_load((project_root / "configs" / profile).read_text(encoding="utf-8"))
        api = KnowledgeSettings.model_validate(raw["knowledge"]).api
        assert len(api.curation_limits.model_dump()) == 6
        assert "curator_context" in raw["knowledge"]["api"]
        assert api.curator_context is None
        assert api.enable_asset_regions is (profile in enabled)
        assert api.enable_conflicts is (profile in enabled)


def test_curation_member_limit_cannot_exceed_atomic_store_capacity(project_root: Path) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    payload["knowledge"]["api"]["curation_limits"]["max_conflict_members"] = 256
    payload["knowledge"]["store"]["max_records_per_transaction"] = 255
    payload["knowledge"]["import_limits"]["max_records"] = 255
    with pytest.raises(ValueError, match="atomic store transaction"):
        RuntimeSettings.model_validate(payload)


def test_a_stopped_curator_withdraws_the_embedding_lease_declaration(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The in-process embedding's live lease declaration is withdrawn on stop."""

    composition, captured = _composition_with_captured_lease_factory(
        project_root, project_tmp, monkeypatch
    )
    manager = captured[0].manager
    assert composition.declaration is manager
    pattern = f"protocol-v4-{manager.participant}.*"
    assert not tuple(manager.policy.directory.glob(pattern))

    def run_listener(_app: object, **_kwargs: Any) -> None:
        with TestClient(composition.app):
            (marker,) = manager.policy.directory.glob(pattern)
            assert manager.missing_protocol((manager.participant,)) == ()
        assert not marker.exists(), "knowledge lifespan left its declaration locked"

    monkeypatch.setattr(
        knowledge_server_module, "compose_curator_service", lambda *_a, **_k: composition
    )
    knowledge_server_module.serve_curator_service(
        _resolved(project_root, project_tmp),
        run_server=run_listener,
        managed_embedding_backend_factory=_never_loaded,
    )


def test_knowledge_serve_refuses_an_in_process_managed_embedding(
    project_root: Path, project_tmp: Path
) -> None:
    """Decision 364(3): the listener never hosts a model; only a test factory may inject one."""

    def runner(_app: object, **_kwargs: Any) -> None:
        raise AssertionError("the listener must not start")

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="embed-serve"):
        serve_curator_service(_resolved(project_root, project_tmp), run_server=runner)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="embed-serve"):
        compose_curator_service(_resolved(project_root, project_tmp))
