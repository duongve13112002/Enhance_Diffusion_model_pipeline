"""Runtime composition tests without model processes, network calls, or secrets."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

import image_correction.requirement_runtime as runtime_module
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.gemini_call_ledger import GeminiCallRole
from image_correction.qwen_client import AsyncQwenClient, QwenClient, QwenClientError
from image_correction.requirement_runtime import (
    gemini_call_ledger_from_runtime,
    requirement_audit_runtime_from_settings,
)
from image_correction.secrets import SecretLoader
from tests.config_factories import managed_segmentation_settings


@contextmanager
def _unused_qwen_context() -> Iterator[QwenClient]:
    """Construction must not issue a Qwen request or require a live client."""

    yield cast(QwenClient, object())


@asynccontextmanager
async def _unused_async_qwen_context(
    _deadline: float,
    _work_deadline: float,
) -> AsyncIterator[AsyncQwenClient]:
    """Construction must not issue an async planner request."""

    yield cast(AsyncQwenClient, object())


class _FakeManagedClients:
    def __init__(self, *, fail_first_stop: bool = False) -> None:
        self.lease_calls = 0
        self.stop_calls = 0
        self.fail_first_stop = fail_first_stop

    @property
    def pool(self) -> _FakeManagedClients:
        return self

    @property
    def maximum_stop_seconds(self) -> float:
        return 0.0

    @contextmanager
    def lease(self) -> Iterator[QwenClient]:
        self.lease_calls += 1
        yield cast(QwenClient, object())

    def stop(self) -> None:
        self.stop_calls += 1
        if self.fail_first_stop and self.stop_calls == 1:
            raise RuntimeError("active lease remains")


class _NoReadSecretLoader:
    def __init__(self) -> None:
        self.calls = 0

    def load(self, _path: str) -> object:
        self.calls += 1
        raise AssertionError("factory construction must not read a credential")


def _resolved(
    project_tmp: Path,
    *,
    fallback: bool = False,
    planner_response_bytes: int | None = None,
    gemini_image_calls: int | None = None,
) -> ResolvedRuntimeSettings:
    repository_root = Path(__file__).resolve().parents[2]
    payload = load_runtime_settings("configs/dev.yaml", repository_root).settings.model_dump(
        mode="python"
    )
    payload["requirement_planner"]["gemini_fallback"]["enabled"] = fallback
    if planner_response_bytes is not None:
        payload["requirement_planner"]["max_response_bytes"] = planner_response_bytes
    if gemini_image_calls is not None:
        payload["editor"]["gemini"]["max_calls_per_run"] = gemini_image_calls
    if fallback:
        payload["policy"]["allow_cloud"] = True
    payload["requirement_planner"]["gemini_call_ledger_path"] = (
        f"./{project_tmp.relative_to(repository_root).as_posix()}/gemini-call-ledger.sqlite3"
    )
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), repository_root)


def test_non_default_planner_response_limit_reaches_runtime(project_tmp: Path) -> None:
    runtime = requirement_audit_runtime_from_settings(
        _resolved(project_tmp, planner_response_bytes=257),
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )

    assert runtime.planner.max_response_bytes == 257
    runtime.close()


def test_non_default_planner_cleanup_timeout_reaches_runtime(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    changed = planner.model_copy(update={"cleanup_timeout_seconds": 30.0})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(update={"requirement_planner": changed}),
    )

    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )

    assert runtime.planner.cleanup_timeout_seconds == 30.0
    runtime.close()


def test_lower_gemini_image_call_limit_reaches_shared_ledger(project_tmp: Path) -> None:
    ledger = gemini_call_ledger_from_runtime(_resolved(project_tmp, gemini_image_calls=4))

    assert ledger.limit_for(GeminiCallRole.IMAGE_EDIT) == 4
    assert ledger.limit_for(GeminiCallRole.PLANNER) == 3


@pytest.mark.asyncio
async def test_shared_runtime_ledger_uses_one_configured_database_for_both_roles(
    project_tmp: Path,
) -> None:
    resolved = _resolved(project_tmp)

    planner_ledger = gemini_call_ledger_from_runtime(resolved)
    editor_ledger = gemini_call_ledger_from_runtime(resolved)
    await planner_ledger.reserve(GeminiCallRole.PLANNER, "planner-logical-call")
    await editor_ledger.reserve(GeminiCallRole.IMAGE_EDIT, "editor-logical-call")

    assert planner_ledger.path == editor_ledger.path
    assert planner_ledger.path == resolved.component_paths["gemini_call_ledger"]
    assert await planner_ledger.used(GeminiCallRole.PLANNER) == 1
    assert await editor_ledger.used(GeminiCallRole.IMAGE_EDIT) == 1


def test_managed_runtime_construction_is_inert_and_close_stops_owned_pool(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved(project_tmp)
    managed_clients = _FakeManagedClients()
    monkeypatch.setattr(
        runtime_module,
        "managed_qwen_client_pool_from_settings",
        lambda *_args, **_kwargs: managed_clients,
    )

    runtime = requirement_audit_runtime_from_settings(resolved)

    assert managed_clients.lease_calls == 0
    assert managed_clients.stop_calls == 0
    runtime.close()
    runtime.close()
    assert managed_clients.stop_calls == 1


def test_managed_runtime_close_retries_after_a_failed_cleanup(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved(project_tmp)
    managed_clients = _FakeManagedClients(fail_first_stop=True)
    monkeypatch.setattr(
        runtime_module,
        "managed_qwen_client_pool_from_settings",
        lambda *_args, **_kwargs: managed_clients,
    )
    runtime = requirement_audit_runtime_from_settings(resolved)

    with pytest.raises(RuntimeError, match="active lease"):
        runtime.close()
    runtime.close()

    assert managed_clients.stop_calls == 2


def test_fallback_construction_does_not_read_the_shared_gemini_credential(
    project_tmp: Path,
) -> None:
    loader = _NoReadSecretLoader()

    runtime = requirement_audit_runtime_from_settings(
        _resolved(project_tmp, fallback=True),
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        secret_loader=cast(SecretLoader, loader),
    )

    assert loader.calls == 0
    runtime.close()


def test_external_qwen_runtime_accepts_a_non_starting_injected_context(project_tmp: Path) -> None:
    repository_root = Path(__file__).resolve().parents[2]
    payload = load_runtime_settings(
        "configs/external-qwen.example.yaml", repository_root
    ).settings.model_dump(mode="python")
    planner = payload["requirement_planner"]
    assert isinstance(planner, dict)
    planner["gemini_call_ledger_path"] = (
        f"./{project_tmp.relative_to(repository_root).as_posix()}/external-ledger.sqlite3"
    )

    runtime = requirement_audit_runtime_from_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), repository_root),
        qwen_client_context=_unused_qwen_context,
    )

    runtime.close()


def test_runtime_preserves_explicit_async_planner_context_seam(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @asynccontextmanager
    async def planner_context(
        _deadline: float,
        _work_deadline: float,
    ) -> AsyncIterator[AsyncQwenClient]:
        yield cast(AsyncQwenClient, object())

    monkeypatch.setattr(
        runtime_module,
        "managed_qwen_client_pool_from_settings",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("injected contexts must not construct a managed pool")
        ),
    )

    runtime = requirement_audit_runtime_from_settings(
        _resolved(project_tmp),
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=planner_context,
    )

    assert runtime._managed_clients is None
    assert runtime._async_managed_clients is None
    runtime.close()


def test_runtime_context_manager_closes_owned_pool(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    managed_clients = _FakeManagedClients()
    monkeypatch.setattr(
        runtime_module,
        "managed_qwen_client_pool_from_settings",
        lambda *_args, **_kwargs: managed_clients,
    )

    with requirement_audit_runtime_from_settings(_resolved(project_tmp)) as runtime:
        assert runtime.coordinator is not None
        assert managed_clients.stop_calls == 0

    assert managed_clients.stop_calls == 1


def test_runtime_factories_reject_invalid_resolved_settings() -> None:
    with pytest.raises(TypeError, match="resolved settings are invalid"):
        gemini_call_ledger_from_runtime(cast(object, None))  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="resolved settings are invalid"):
        requirement_audit_runtime_from_settings(cast(object, None))  # type: ignore[arg-type]


def test_runtime_factories_reject_an_unconfigured_planner(project_tmp: Path) -> None:
    resolved = resolve_runtime_settings(
        RuntimeSettings(
            profile="no-planner",
            segmentation=managed_segmentation_settings(),
        ),
        project_tmp,
    )

    with pytest.raises(ValueError, match="planning is not configured"):
        gemini_call_ledger_from_runtime(resolved)
    with pytest.raises(ValueError, match="planning is not configured"):
        requirement_audit_runtime_from_settings(
            resolved,
            qwen_client_context=_unused_qwen_context,
        )


def test_runtime_rejects_disabled_planner_and_missing_fallback_credentials(
    project_tmp: Path,
) -> None:
    resolved = _resolved(project_tmp)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    disabled_planner = planner.model_copy(update={"enabled": False})
    disabled = replace(
        resolved,
        settings=resolved.settings.model_copy(update={"requirement_planner": disabled_planner}),
    )
    with pytest.raises(ValueError, match="planning is disabled"):
        requirement_audit_runtime_from_settings(disabled, qwen_client_context=_unused_qwen_context)

    fallback = _resolved(project_tmp, fallback=True)
    no_gemini = replace(
        fallback,
        settings=fallback.settings.model_copy(
            update={"editor": fallback.settings.editor.model_copy(update={"gemini": None})}
        ),
    )
    with pytest.raises(ValueError, match="requires configured editor credentials"):
        requirement_audit_runtime_from_settings(
            no_gemini,
            qwen_client_context=_unused_qwen_context,
            qwen_planner_client_context=_unused_async_qwen_context,
        )


def test_external_qwen_context_constructs_client_only_when_entered(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _resolved(project_tmp)
    external_vision = resolved.settings.vision.model_copy(
        update={
            "deployment_mode": "external",
            "base_url": "https://qwen.internal.example:8443/v1",
        }
    )
    external = replace(
        resolved,
        settings=resolved.settings.model_copy(update={"vision": external_vision}),
    )
    calls = 0
    client = cast(QwenClient, object())

    @contextmanager
    def fake_client_context(_resolved_settings: object) -> Iterator[QwenClient]:
        nonlocal calls
        calls += 1
        yield client

    monkeypatch.setattr(runtime_module, "qwen_client_from_settings", fake_client_context)
    runtime = requirement_audit_runtime_from_settings(external)
    assert calls == 0
    runtime.close()

    factory = runtime_module._external_qwen_client_context_factory(external)
    assert calls == 0

    with factory() as selected:
        assert selected is client

    assert calls == 1


@pytest.mark.asyncio
async def test_external_async_qwen_context_closes_within_absolute_deadline(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved(project_tmp)
    external = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "vision": resolved.settings.vision.model_copy(
                    update={
                        "deployment_mode": "external",
                        "base_url": "https://qwen.internal.example:8443/v1",
                    }
                )
            }
        ),
    )
    closed = asyncio.Event()

    class Client:
        async def close(self) -> None:
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

    monkeypatch.setattr(
        runtime_module,
        "async_qwen_client_from_settings",
        lambda _resolved: cast(AsyncQwenClient, Client()),
    )
    factory = runtime_module._external_async_qwen_client_context_factory(external)
    deadline = asyncio.get_running_loop().time() + 0.02

    with pytest.raises(QwenClientError) as caught:
        async with factory(deadline, deadline - 0.01):
            pass

    assert caught.value.code == "deadline_exceeded"
    assert closed.is_set()
