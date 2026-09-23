"""Runtime composition tests for the configured knowledge curator service."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.knowledge_api import GatewayAuthContext
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.knowledge_server import (
    DevelopmentLoopbackAuthorizer,
    compose_curator_service,
    serve_curator_service,
)


def _resolved(project_root: Path, runtime_root: Path) -> ResolvedRuntimeSettings:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    settings = RuntimeSettings.model_validate(payload)
    return resolve_runtime_settings(settings, runtime_root)


def test_composition_serves_same_origin_config_without_loading_models(
    project_root: Path,
    project_tmp: Path,
) -> None:
    composition = compose_curator_service(_resolved(project_root, project_tmp))

    with TestClient(composition.app) as client:
        response = client.get("/runtime-config.json")

    assert response.status_code == 200
    body = response.json()
    assert body["apiBasePath"] == "/knowledge-v1"
    assert body["maxPayloadBytes"] == 16_777_216
    assert body["features"] == {
        "assetRegions": False,
        "conflicts": False,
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
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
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
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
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
    )

    assert len(calls) == 1


def test_enabled_production_features_compose_the_concrete_service(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api["enable_retrieval"] = True
    api["enable_bundles"] = True
    api["enable_index"] = True
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)

    composition = compose_curator_service(resolved)

    with TestClient(composition.app) as client:
        response = client.get("/runtime-config.json")

    assert response.status_code == 200
    assert response.json()["features"] == {
        "assetRegions": False,
        "conflicts": False,
        "index": True,
        "retrieval": True,
        "bundles": True,
        "auditHistory": True,
    }


@pytest.mark.parametrize("flag", ["enable_asset_regions", "enable_conflicts"])
def test_unsupported_curator_mutations_fail_at_composition(
    project_root: Path,
    project_tmp: Path,
    flag: str,
) -> None:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    api = knowledge["api"]
    assert isinstance(api, dict)
    api[flag] = True
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)

    with pytest.raises(ValueError, match="unavailable durable curator features"):
        compose_curator_service(resolved)


def test_server_runner_receives_every_operational_value(
    project_root: Path,
    project_tmp: Path,
) -> None:
    calls: list[dict[str, Any]] = []

    def runner(_app: object, **kwargs: Any) -> None:
        calls.append(kwargs)

    serve_curator_service(_resolved(project_root, project_tmp), run_server=runner)

    assert calls == [
        {
            "host": "127.0.0.1",
            "port": 8092,
            "workers": 1,
            "backlog": 256,
            "limit_concurrency": 17,
            "timeout_keep_alive": 5,
            "timeout_graceful_shutdown": 20,
            "access_log": True,
            "proxy_headers": False,
            "server_header": False,
            "reload": False,
            "factory": False,
            "ws": "none",
        }
    ]
