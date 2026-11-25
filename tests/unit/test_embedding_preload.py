"""R3-EMBED-PRELOAD (R-261): embed-serve imports the model libraries before it binds."""

from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pydantic
import pytest

from image_correction import embedding_server
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.embedding_server import serve_managed_embedding_service
from image_correction.gpu_lease import GpuLeaseError, LeasedBackendFactory
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from tests.support.embedding_service_profile import (
    embedding_service_payload,
    embedding_service_resolved,
)

COMMITTED_EMBEDDING_PROFILES = (
    "configs/services/embedding.example.yaml",
    "configs/services/embedding-b3.example.yaml",
    "configs/services/embedding-b3-single-gpu.example.yaml",
    "configs/services/embedding-gemma2.example.yaml",
    "configs/services/embedding-qwen3-vl.example.yaml",
)


def _factory_class(events: list[str], *, fail: Exception | None = None) -> type:
    """A labelled test double standing in for the qwen3_embedding family factory."""

    class _Factory:
        def preload_libraries(self) -> None:
            events.append("preload")
            if fail is not None:
                raise fail

    return _Factory


def _serve(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    factory_class: type,
    *,
    preload: bool,
    events: list[str],
) -> None:
    monkeypatch.setattr(embedding_server, "TransformersQwenEmbeddingBackendFactory", factory_class)

    def runner(app: Any, **_kwargs: Any) -> None:
        events.append("listener")

    resolved = embedding_service_resolved(project_root, project_tmp, preload=preload)
    serve_managed_embedding_service(resolved, run_server=runner)


def test_true_preloads_once_before_the_listener_binds(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    _serve(
        project_root,
        project_tmp,
        monkeypatch,
        _factory_class(events),
        preload=True,
        events=events,
    )
    assert events == ["preload", "listener"]


def test_false_keeps_the_lazy_import(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    _serve(
        project_root,
        project_tmp,
        monkeypatch,
        _factory_class(events),
        preload=False,
        events=events,
    )
    assert events == ["listener"]


def test_preload_failure_exits_before_the_listener_binds_and_has_no_lazy_fallback(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    failure = RuntimeError("import exploded")
    failure.code = "managed_embedding_runtime_unavailable"  # type: ignore[attr-defined]
    with pytest.raises(KnowledgeRuntimeConfigurationError) as raised:
        _serve(
            project_root,
            project_tmp,
            monkeypatch,
            _factory_class(events, fail=failure),
            preload=True,
            events=events,
        )
    assert events == ["preload"]
    assert "managed_embedding_runtime_unavailable" in str(raised.value)
    assert "no lazy fallback" in str(raised.value)
    assert raised.value.__cause__ is failure


def test_true_is_refused_for_a_family_factory_without_preload(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []

    class _NoPreload:
        pass

    # The dev profile takes a GPU lease, so the family factory sits behind the leased wrapper,
    # which refuses an inner factory without preload (its error names the missing method).
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="no lazy fallback") as raised:
        _serve(project_root, project_tmp, monkeypatch, _NoPreload, preload=True, events=events)
    assert events == []
    assert "no preload_libraries" in str(raised.value.__cause__)


def test_a_composition_without_preload_is_refused_before_the_listener() -> None:
    composition = SimpleNamespace(preload_libraries=None)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="has no preload_libraries"):
        embedding_server._preload_embedding_libraries(composition)  # type: ignore[arg-type]


@pytest.mark.parametrize("family", ["qwen", "qwen3_vl", "gemma2"])
def test_every_managed_family_factory_implements_preload(family: str) -> None:
    module_name, class_name = {
        "qwen": ("qwen_embedding_backend", "TransformersQwenEmbeddingBackendFactory"),
        "qwen3_vl": ("qwen3_vl_embedding_backend", "TransformersQwen3VLEmbeddingBackendFactory"),
        "gemma2": ("embedding_gemma2_backend", "TransformersEmbeddingGemma2BackendFactory"),
    }[family]
    factory_type: Any = getattr(
        importlib.import_module(f"image_correction.{module_name}"), class_name
    )
    imports: list[int] = []
    sentinel = object()

    def loader() -> object:
        imports.append(1)
        return sentinel

    factory = factory_type(library_loader=loader)
    factory.preload_libraries()
    assert imports == [1]
    assert factory._preloaded is sentinel


@pytest.mark.asyncio
async def test_qwen3_vl_reuses_preloaded_libraries_and_checks_the_baseline_per_load(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The load is stopped at the version check, right after the reuse and baseline lines."""

    from image_correction import qwen3_vl_embedding_backend as vl
    from image_correction.config import resolve_runtime_settings
    from image_correction.knowledge_runtime import assemble_embedding_service_settings

    profile = load_runtime_settings(
        "configs/services/embedding-qwen3-vl.example.yaml", project_root
    )
    settings, _api = assemble_embedding_service_settings(
        resolve_runtime_settings(profile.settings, project_tmp)
    )
    imports: list[int] = []
    baseline_checks: list[object] = []
    monkeypatch.setattr(vl, "require_owned_torch_precision", baseline_checks.append)
    monkeypatch.setattr(vl, "_validate_snapshot_contract", lambda _contract: None)
    monkeypatch.setattr(vl, "_admit_resources", lambda *_args, **_kwargs: None)

    def loader() -> vl.Qwen3VLEmbeddingLibraries:
        imports.append(1)
        fake: Any = object()
        return vl.Qwen3VLEmbeddingLibraries(
            torch=fake,
            auto_config=fake,
            auto_model=fake,
            auto_processor=fake,
            transformers_version="0.0.0-incompatible",
            torch_version="0.0.0-incompatible",
        )

    factory = vl.TransformersQwen3VLEmbeddingBackendFactory(
        artifact_verifier=lambda _settings: settings.snapshot_path,
        contract_loader=lambda _snapshot: None,  # type: ignore[arg-type,return-value]
        library_loader=loader,
        resource_probe=lambda _timeout, _gpus: None,  # type: ignore[arg-type,return-value]
        cuda_environment_validator=lambda: None,
        host_memory_releaser=lambda: None,
    )
    factory.preload_libraries()
    assert imports == [1]
    assert baseline_checks == []
    for expected_checks in (1, 2):
        with pytest.raises(vl.Qwen3VLEmbeddingBackendError, match="versions are incompatible"):
            await factory(settings, device_id=settings.device_ids[0])
        assert imports == [1]
        assert len(baseline_checks) == expected_checks


def test_leased_wrapper_forwards_preload_without_taking_a_lease() -> None:
    calls: list[str] = []

    class _Inner:
        def preload_libraries(self) -> None:
            calls.append("preload")

    class _ExplodingManager:
        def __getattr__(self, name: str) -> object:
            raise AssertionError(f"lease manager touched: {name}")

    LeasedBackendFactory(_Inner(), _ExplodingManager()).preload_libraries()  # type: ignore[arg-type]
    assert calls == ["preload"]
    with pytest.raises(GpuLeaseError, match="no preload_libraries"):
        LeasedBackendFactory(object(), _ExplodingManager()).preload_libraries()  # type: ignore[arg-type]


def test_preload_key_is_required_and_strict(project_root: Path) -> None:
    payload = embedding_service_payload(project_root)
    assert payload["embedding"]["preload_libraries_at_startup"] is False
    del payload["embedding"]["preload_libraries_at_startup"]
    with pytest.raises(pydantic.ValidationError, match="preload_libraries_at_startup"):
        RuntimeSettings.model_validate(payload)
    for bad in ("true", 1, None):
        payload["embedding"]["preload_libraries_at_startup"] = bad
        with pytest.raises(pydantic.ValidationError, match="preload_libraries_at_startup"):
            RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("profile", COMMITTED_EMBEDDING_PROFILES)
def test_every_committed_embedding_profile_sets_the_key(project_root: Path, profile: str) -> None:
    settings = load_runtime_settings(profile, project_root).settings
    assert settings.embedding is not None
    assert settings.embedding.preload_libraries_at_startup is True
