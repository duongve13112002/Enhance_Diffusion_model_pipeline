"""Service wiring: store limits from the profile, inert while disabled, routes while enabled.

The stage composition (``build_production_stages``) needs live collaborators and is replaced by
the labelled ``ScriptedStages`` double; everything else is the real wiring under a temporary
project root.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

import image_correction.correction_production as production_module
import image_correction.generation_pipeline_runtime as runtime_module
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_production import (
    CorrectionProductionError,
    _mount_generation_pipeline,
)
from image_correction.generation_jobs_api import ROUTE_PREFIX
from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_pipeline_runtime import generation_service_from_runtime
from tests.unit.generation_pipeline_doubles import ScriptedStages

ROOT = Path(__file__).resolve().parents[2]
SHA = "c" * 64


def enabled_resolved(tmp_path: Path, **store: Any) -> ResolvedRuntimeSettings:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    pipeline = payload["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    pipeline["store"].update(store)
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), tmp_path)


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> list[ScriptedStages]:
    built: list[ScriptedStages] = []

    def build(resolved: ResolvedRuntimeSettings, *, requirement_runtime: Any) -> ScriptedStages:
        assert requirement_runtime == "runtime"
        stages = ScriptedStages(resolved.settings.generation_pipeline)
        built.append(stages)
        return stages

    monkeypatch.setattr(runtime_module, "build_production_stages", build)
    return built


def test_a_disabled_pipeline_builds_nothing(scripted: list[ScriptedStages]) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    assert resolved.settings.generation_pipeline.enabled is False
    assert (
        generation_service_from_runtime(resolved, requirement_runtime="runtime", config_sha256=SHA)
        is None
    )
    assert scripted == []


def test_the_store_opens_at_the_profile_paths_with_the_profile_limits(
    tmp_path: Path, scripted: list[ScriptedStages]
) -> None:
    resolved = enabled_resolved(
        tmp_path,
        database_path="./data/gen-x/jobs.sqlite3",
        artifact_root="./runs/gen-x",
        busy_timeout_ms=1234,
        idempotency_ttl_seconds=77,
        retention_seconds=11,
        max_recovery_jobs=9,
    )
    service = generation_service_from_runtime(
        resolved, requirement_runtime="runtime", config_sha256=SHA
    )
    assert service is not None and len(scripted) == 1
    store = service._store
    assert store.database_path == (tmp_path / "data" / "gen-x" / "jobs.sqlite3").resolve()
    assert store.artifact_root == (tmp_path / "runs" / "gen-x").resolve()
    limits = store.limits
    assert (
        limits.busy_timeout_ms,
        limits.idempotency_ttl_seconds,
        limits.retention_seconds,
        limits.max_recovery_jobs,
        limits.interruption_policy,
    ) == (1234, 77, 11, 9, "fail")
    assert not any(item for item in tmp_path.parent.glob("gen-x*"))


def mounted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    resolved = kwargs.pop("resolved", None) or load_runtime_settings("configs/dev.yaml", ROOT)
    _mount_generation_pipeline(
        app,
        resolved,
        "runtime",  # type: ignore[arg-type]
        config_sha256=SHA,
        trusted_gateway_authorizer=kwargs.pop("authorizer", None),
    )
    return app


@pytest.mark.asyncio
async def test_a_disabled_pipeline_adds_no_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scripted: list[ScriptedStages]
) -> None:
    app = mounted(tmp_path, monkeypatch)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        assert (await client.post(ROUTE_PREFIX, content=b"{}")).status_code == 404
    assert scripted == []


@pytest.mark.asyncio
async def test_an_enabled_pipeline_adds_the_routes_behind_the_listener_authorizer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scripted: list[ScriptedStages]
) -> None:
    resolved = enabled_resolved(tmp_path)
    seen: list[str] = []

    def authorizer(request: Any) -> str:
        seen.append(request.url.path)
        raise PermissionError("no")

    correction = resolved.settings.correction
    assert correction is not None
    app = mounted(
        tmp_path,
        monkeypatch,
        resolved=resolved,
        authorizer=authorizer if correction.service.trusted_gateway_required else None,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.get(f"{ROUTE_PREFIX}/gen-{'0' * 24}")
    if correction.service.trusted_gateway_required:
        assert response.status_code == 401 and seen
    else:
        assert response.status_code == 404  # authenticated as the development actor
    assert len(scripted) == 1


def test_a_stage_composition_failure_is_a_production_setup_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_resolved: Any, *, requirement_runtime: Any) -> Any:
        raise StageFailureError("managed_pool_missing")

    monkeypatch.setattr(runtime_module, "build_production_stages", refuse)
    with pytest.raises(CorrectionProductionError, match="managed_pool_missing"):
        mounted(tmp_path, monkeypatch, resolved=enabled_resolved(tmp_path))


def test_the_production_module_imports_the_mount_point() -> None:
    assert production_module.mount_generation_routes is not None
