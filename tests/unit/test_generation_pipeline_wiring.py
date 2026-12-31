"""Service wiring: store limits from the profile, inert while disabled, routes while enabled.

The stage composition (``build_production_stages``) needs live collaborators and is replaced by
the labelled ``ScriptedStages`` double; everything else is the real wiring under a temporary
project root.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

import image_correction.correction_production as production_module
import image_correction.generation_entry as generation_entry
import image_correction.generation_pipeline_runtime as runtime_module
from image_correction.audit_receipt import GeneratedSourceProof
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.correction_production import (
    CorrectionProductionError,
    ProductionAppContext,
    apply_production_app_extensions,
)
from image_correction.generation_entry import install
from image_correction.generation_jobs_api import ROUTE_PREFIX
from image_correction.generation_pipeline import GenerationPipelineService, StageFailureError
from image_correction.generation_pipeline_runtime import generation_service_from_runtime
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit.generation_pipeline_doubles import ScriptedStages
from tests.unit.test_generation_correction_stage import StubCorrector

ROOT = Path(__file__).resolve().parents[2]
SHA = "c" * 64


def enabled_resolved(tmp_path: Path, **store: Any) -> ResolvedRuntimeSettings:
    payload = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")
    pipeline = payload["generation_pipeline"]
    pipeline["enabled"] = True
    pipeline["generators"]["flux2-klein"]["client"]["request"]["mode"] = "qualification"
    pipeline["store"].update(store)
    validated = RuntimeSettings.model_validate(bind_used_roles(payload))
    return resolve_runtime_settings(validated, tmp_path)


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
    assert service._leak_readers is None
    assert service._cloud_authorized is False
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
        limits.max_resumes_per_job,
        limits.max_resumes_bound,
    ) == (1234, 77, 11, 9, "fail", 2, 10)
    assert not any(item for item in tmp_path.parent.glob("gen-x*"))


@pytest.mark.parametrize("override", ["allow", "refuse"])
def test_the_generation_service_learns_whether_a_route_refuses_the_restore_choice(
    tmp_path: Path, scripted: list[ScriptedStages], override: str
) -> None:
    resolved = enabled_resolved(tmp_path)
    correction = resolved.settings.correction
    assert correction is not None
    route = correction.candidate_policy.route_chain[0]
    keep = correction.preservation[route].keep_unchanged.model_copy(
        update={"request_override": override}
    )
    preservation = {
        **correction.preservation,
        route: correction.preservation[route].model_copy(update={"keep_unchanged": keep}),
    }
    settings = resolved.settings.model_copy(
        update={"correction": correction.model_copy(update={"preservation": preservation})}
    )
    service = generation_service_from_runtime(
        replace(resolved, settings=settings), requirement_runtime="runtime", config_sha256=SHA
    )
    assert service is not None
    assert service._restore_override_refused is (override == "refuse")


@pytest.mark.parametrize("strategy", ["deterministic_composite", "native_only"])
def test_the_generation_service_learns_whether_every_route_composites_a_local_edit(
    tmp_path: Path, scripted: list[ScriptedStages], strategy: str
) -> None:
    resolved = enabled_resolved(tmp_path)
    correction = resolved.settings.correction
    assert correction is not None
    preservation = {
        route: item.model_copy(update={"strategy": strategy})
        for route, item in correction.preservation.items()
    }
    settings = resolved.settings.model_copy(
        update={"correction": correction.model_copy(update={"preservation": preservation})}
    )
    service = generation_service_from_runtime(
        replace(resolved, settings=settings), requirement_runtime="runtime", config_sha256=SHA
    )
    assert service is not None
    assert service._composites_every_local_edit is (strategy == "deterministic_composite")


def test_generation_service_from_runtime_forwards_leak_readers_and_cloud_authorized(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = enabled_resolved(tmp_path)

    def sentinel_readers() -> tuple[()]:
        return ()

    def build_with_attrs(
        res: ResolvedRuntimeSettings, *, requirement_runtime: Any
    ) -> ScriptedStages:
        del requirement_runtime
        stages = ScriptedStages(res.settings.generation_pipeline)
        stages.leak_readers = sentinel_readers  # type: ignore[attr-defined]
        stages.cloud_authorized = True  # type: ignore[attr-defined]
        return stages

    monkeypatch.setattr(runtime_module, "build_production_stages", build_with_attrs)
    service = generation_service_from_runtime(
        resolved, requirement_runtime="runtime", config_sha256=SHA
    )
    assert service is not None
    assert service._leak_readers is sentinel_readers
    assert service._cloud_authorized is True


def mounted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    resolved = kwargs.pop("resolved", None) or load_runtime_settings("configs/dev.yaml", ROOT)
    install()
    apply_production_app_extensions(
        ProductionAppContext(
            app=app,
            resolved=resolved,
            requirement_runtime="runtime",  # type: ignore[arg-type]
            config_sha256=SHA,
            trusted_gateway_authorizer=kwargs.pop("authorizer", None),
        )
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


@pytest.mark.parametrize("corrects", [True, False])
def test_the_mount_gives_the_correction_runtime_the_store_check_of_a_generated_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scripted: list[ScriptedStages],
    corrects: bool,
) -> None:
    runtime = SimpleNamespace(generated_source_check=None, generated_source_guard=None)

    def corrector(context: ProductionAppContext) -> Any:
        context.app.state.correction_runtime = runtime
        return StubCorrector() if corrects else None

    monkeypatch.setattr(generation_entry, "_corrector", corrector)
    mounted(tmp_path, monkeypatch, resolved=enabled_resolved(tmp_path))
    assert len(scripted) == 1
    if not corrects:
        assert runtime.generated_source_check is None
        assert runtime.generated_source_guard is None
        return
    service = runtime.generated_source_check.__self__
    assert isinstance(service, GenerationPipelineService)
    assert runtime.generated_source_guard.__self__ is service
    proof = GeneratedSourceProof(f"gen-{'0' * 24}-correction", SHA, f"gen-{'1' * 24}", SHA)
    # The mounted service's own empty store knows no such picture.
    assert runtime.generated_source_check(proof) is False


def test_a_stage_composition_failure_is_a_production_setup_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_resolved: Any, *, requirement_runtime: Any) -> Any:
        raise StageFailureError("managed_pool_missing")

    monkeypatch.setattr(runtime_module, "build_production_stages", refuse)
    with pytest.raises(CorrectionProductionError, match="managed_pool_missing"):
        mounted(tmp_path, monkeypatch, resolved=enabled_resolved(tmp_path))


def test_an_enabled_pipeline_without_the_installed_entry_is_a_setup_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The qualified evidence scopes cannot import the pipeline, so the mount is an installed
    # extension; its absence must fail closed instead of dropping the routes.
    monkeypatch.setattr(production_module, "_APP_EXTENSIONS", {})
    context = ProductionAppContext(
        app=FastAPI(),
        resolved=enabled_resolved(tmp_path),
        requirement_runtime="runtime",  # type: ignore[arg-type]
        config_sha256=SHA,
        trusted_gateway_authorizer=None,
    )
    with pytest.raises(CorrectionProductionError, match="generation_entry_not_loaded"):
        apply_production_app_extensions(context)
    disabled = ProductionAppContext(
        app=FastAPI(),
        resolved=load_runtime_settings("configs/dev.yaml", ROOT),
        requirement_runtime="runtime",  # type: ignore[arg-type]
        config_sha256=SHA,
        trusted_gateway_authorizer=None,
    )
    apply_production_app_extensions(disabled)  # A disabled pipeline needs no extension.


def test_the_production_and_cli_modules_do_not_import_the_pipeline() -> None:
    import ast

    source = Path(production_module.__file__).parent
    for name in ("correction_production.py", "cli.py"):
        tree = ast.parse((source / name).read_text(encoding="utf-8"))
        imported = {
            (node.module or "") if isinstance(node, ast.ImportFrom) else alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in (node.names if isinstance(node, ast.Import) else [None])
        }
        assert not [
            item
            for item in imported
            if "generation_pipeline" in item
            or "generation_run" in item
            or "generation_jobs" in item
        ], name
