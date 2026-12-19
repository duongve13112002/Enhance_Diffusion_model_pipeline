"""Runtime composition tests without model processes, network calls, or secrets."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

import image_correction.requirement_runtime as runtime_module
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.contracts import CloudLogicalCallCapabilityError
from image_correction.gemini_call_ledger import (
    GeminiBudgetExhaustedError,
    GeminiCallLedgerError,
    GeminiCallRole,
)
from image_correction.qwen_client import AsyncQwenClient, QwenClient, QwenClientError
from image_correction.requirement_runtime import (
    gemini_call_ledger_from_runtime,
    requirement_audit_runtime_from_settings,
)
from image_correction.secrets import SecretLoader
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    verification_settings,
)
from tests.support.vlm_backend_profiles import with_gemini_planner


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
        self.stages: list[str] = []

    @property
    def pool(self) -> _FakeManagedClients:
        return self

    @property
    def maximum_stop_seconds(self) -> float:
        return 0.0

    @contextmanager
    def lease(self, *, stage: str) -> Iterator[QwenClient]:
        self.lease_calls += 1
        self.stages.append(stage)
        yield cast(QwenClient, object())

    def lease_factory(self, stage: str) -> Callable[[], Any]:
        return lambda: self.lease(stage=stage)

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
    gemini_planner_calls: int | None = None,
) -> ResolvedRuntimeSettings:
    repository_root = Path(__file__).resolve().parents[2]
    payload = load_runtime_settings("configs/dev.yaml", repository_root).settings.model_dump(
        mode="python"
    )
    if fallback:
        # Decision 1011: the Gemini planner is the one planner backend (no local member behind it).
        payload = with_gemini_planner(payload)
    if planner_response_bytes is not None:
        payload["requirement_planner"]["max_response_bytes"] = planner_response_bytes
    if gemini_image_calls is not None:
        payload["editor"]["gemini"]["max_calls_per_run"] = gemini_image_calls
    if gemini_planner_calls is not None:
        payload["requirement_planner"]["gemini_planner_logical_call_limit"] = gemini_planner_calls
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


def test_non_default_planner_attempt_cap_reaches_runtime(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    planner = resolved.settings.requirement_planner
    assert planner is not None and planner.max_attempts == 4
    changed = planner.model_copy(update={"max_attempts": 2})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(update={"requirement_planner": changed}),
    )

    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )

    assert runtime.planner.max_attempts == 2
    runtime.close()


def test_non_default_gemini_planner_output_limit_reaches_the_provider(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp, fallback=True)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    assert planner.gemini_planner is not None and planner.gemini_planner.max_output_tokens == 8_192
    gemini = planner.gemini_planner.model_copy(update={"max_output_tokens": 3_072})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"requirement_planner": planner.model_copy(update={"gemini_planner": gemini})}
        ),
    )

    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )

    # The one planner backend is the Gemini provider; no second provider is composed behind it.
    ledgered = runtime.planner._primary
    assert ledgered._provider._settings.max_output_tokens == 3_072  # type: ignore[attr-defined]
    assert not hasattr(runtime.planner, "_fallback")
    runtime.close()


@pytest.mark.parametrize("value", [False, True])
def test_the_gemini_planner_trust_env_reaches_the_provider(project_tmp: Path, value: bool) -> None:
    resolved = _resolved(project_tmp, fallback=True)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    assert planner.gemini_planner is not None and planner.gemini_planner.trust_env is False
    gemini = planner.gemini_planner.model_copy(update={"trust_env": value})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"requirement_planner": planner.model_copy(update={"gemini_planner": gemini})}
        ),
    )

    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )

    ledgered = runtime.planner._primary
    assert ledgered._provider._settings.trust_env is value  # type: ignore[attr-defined]
    runtime.close()


def test_lower_gemini_image_call_limit_reaches_shared_ledger(project_tmp: Path) -> None:
    ledger = gemini_call_ledger_from_runtime(_resolved(project_tmp, gemini_image_calls=4))

    assert ledger.limit_for(GeminiCallRole.IMAGE_EDIT) == 4
    assert ledger.limit_for(GeminiCallRole.PLANNER) == 6


@pytest.mark.asyncio
async def test_disabled_fallback_starts_with_seven_prior_calls_without_new_planner_budget(
    project_tmp: Path,
) -> None:
    extended = gemini_call_ledger_from_runtime(
        _resolved(project_tmp, fallback=True, gemini_planner_calls=9)
    )
    for index in range(7):
        await extended.reserve(GeminiCallRole.PLANNER, f"prior-planner-{index}")
    for index in range(4):
        await extended.reserve(GeminiCallRole.IMAGE_EDIT, f"prior-image-{index}")

    inactive_settings = _resolved(project_tmp, fallback=False, gemini_planner_calls=6)
    runtime = requirement_audit_runtime_from_settings(
        inactive_settings,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )
    try:
        assert runtime.gemini_call_ledger.limit_for(GeminiCallRole.PLANNER) == 6
        assert await runtime.gemini_call_ledger.used(GeminiCallRole.PLANNER) == 7
        with pytest.raises(GeminiBudgetExhaustedError):
            await runtime.gemini_call_ledger.reserve(GeminiCallRole.PLANNER, "unauthorized-8")
        assert (
            await runtime.gemini_call_ledger.reserve(GeminiCallRole.IMAGE_EDIT, "fifth-image")
        ).sequence_number == 5
    finally:
        runtime.close()

    with pytest.raises(GeminiCallLedgerError, match="planner durable usage"):
        requirement_audit_runtime_from_settings(
            _resolved(project_tmp, fallback=True, gemini_planner_calls=6),
            qwen_client_context=_unused_qwen_context,
            qwen_planner_client_context=_unused_async_qwen_context,
        )


@pytest.mark.asyncio
async def test_r1_eleven_call_profile_preserves_nine_history_and_independent_image_limit(
    project_tmp: Path,
) -> None:
    previous = gemini_call_ledger_from_runtime(
        _resolved(project_tmp, fallback=True, gemini_planner_calls=11)
    )
    for index in range(1, 10):
        await previous.reserve(GeminiCallRole.PLANNER, f"r1-existing-{index}")
    for index in range(1, 5):
        await previous.reserve(GeminiCallRole.IMAGE_EDIT, f"r1-image-{index}")

    active = gemini_call_ledger_from_runtime(
        _resolved(project_tmp, fallback=True, gemini_planner_calls=11)
    )
    assert await active.used(GeminiCallRole.PLANNER) == 9
    assert (await active.reserve(GeminiCallRole.PLANNER, "r1-new-10")).sequence_number == 10
    assert (await active.reserve(GeminiCallRole.PLANNER, "r1-new-11")).sequence_number == 11
    with pytest.raises(GeminiBudgetExhaustedError):
        await active.reserve(GeminiCallRole.PLANNER, "r1-denied-12")
    assert await active.used(GeminiCallRole.IMAGE_EDIT) == 4
    assert (await active.reserve(GeminiCallRole.IMAGE_EDIT, "r1-image-5")).sequence_number == 5
    with pytest.raises(GeminiBudgetExhaustedError):
        await active.reserve(GeminiCallRole.IMAGE_EDIT, "r1-image-6")


def test_non_default_gemini_planner_call_limit_reaches_shared_ledger(
    project_tmp: Path,
) -> None:
    ledger = gemini_call_ledger_from_runtime(_resolved(project_tmp, gemini_planner_calls=4))

    assert ledger.limit_for(GeminiCallRole.PLANNER) == 4
    assert ledger.limit_for(GeminiCallRole.IMAGE_EDIT) == 5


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


def test_gemini_planner_construction_does_not_read_the_shared_gemini_credential(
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


@pytest.mark.parametrize("response_format_mode", ["provider_json_schema", "prompt_only"])
def test_validated_gemini_response_format_mode_reaches_runtime_provider(
    project_tmp: Path,
    response_format_mode: str,
) -> None:
    resolved = _resolved(project_tmp, fallback=True)
    payload = resolved.settings.model_dump(mode="python")
    payload["requirement_planner"]["gemini_planner"]["response_format_mode"] = response_format_mode
    name = payload["vlm_role_backends"]["edit_planner"]
    payload["vlm_backends"][name]["capabilities"]["structured_output"] = (
        "json_schema" if response_format_mode == "provider_json_schema" else "prompt_only"
    )
    validated = replace(resolved, settings=RuntimeSettings.model_validate(payload))
    runtime = requirement_audit_runtime_from_settings(
        validated,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
        secret_loader=cast(SecretLoader, _NoReadSecretLoader()),
    )
    try:
        provider = runtime.planner._primary
        assert provider._provider._settings.response_format_mode == response_format_mode
    finally:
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
        make_runtime_settings(
            verification=verification_settings("model"),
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


def test_runtime_rejects_disabled_planner_and_missing_gemini_planner_credentials(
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
    with pytest.raises(ValueError, match="requires the shared Gemini credential"):
        requirement_audit_runtime_from_settings(
            no_gemini,
            qwen_client_context=_unused_qwen_context,
            qwen_planner_client_context=_unused_async_qwen_context,
        )


def test_external_qwen_context_constructs_client_only_when_entered(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = _resolved(project_tmp)
    external_vision = load_runtime_settings(
        "configs/external-qwen.example.yaml", Path(__file__).resolve().parents[2]
    ).settings.require_vision()
    assert resolved.settings.vlm is not None
    selection = resolved.settings.vlm.model_dump(mode="python")
    selection["providers"]["qwen-requirement-planner"]["endpoint_mode"] = "external"
    from image_correction.vlm_selection import VlmSelectionSettings

    external_selection = VlmSelectionSettings.model_validate(selection)
    external = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"vision": external_vision, "vlm": external_selection}
        ),
    )
    calls = 0
    client = cast(QwenClient, object())

    @contextmanager
    def fake_client_context(_resolved_settings: object, *, stage: str) -> Iterator[QwenClient]:
        nonlocal calls
        assert stage == "audit"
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
        lambda _resolved, *, stage: cast(AsyncQwenClient, Client()),
    )
    factory = runtime_module._external_async_qwen_client_context_factory(external)
    deadline = asyncio.get_running_loop().time() + 0.02

    with pytest.raises(QwenClientError) as caught:
        async with factory(deadline, deadline - 0.01):
            pass

    assert caught.value.code == "deadline_exceeded"
    assert closed.is_set()


@pytest.mark.asyncio
async def test_external_async_qwen_context_closes_even_when_the_deadline_is_spent(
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
    started = asyncio.Event()
    closed = asyncio.Event()

    class Client:
        async def close(self) -> None:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

    monkeypatch.setattr(
        runtime_module,
        "async_qwen_client_from_settings",
        lambda _resolved, *, stage: cast(AsyncQwenClient, Client()),
    )
    factory = runtime_module._external_async_qwen_client_context_factory(external)
    deadline = asyncio.get_running_loop().time() - 1.0

    async def run() -> None:
        async with factory(deadline, deadline - 0.01):
            pass

    with pytest.raises(QwenClientError) as caught:
        await asyncio.wait_for(run(), timeout=10.0)

    assert caught.value.code == "deadline_exceeded"
    assert started.is_set() and closed.is_set()


def test_non_default_language_neutral_planner_settings_reach_runtime(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    changed = planner.model_copy(
        update={
            "include_source_image": True,
            "audit_protocol": "full_audit_plan_v06",
        }
    )
    correction = resolved.settings.correction
    assert correction is not None
    # Automatic ADD needs enabled placement planning, so it goes off with the planning;
    # automatic REMOVE-k needs the observation-first audit (decision 295 F2).
    manual = correction.model_copy(
        update={
            "review": correction.review.model_copy(
                update={"automatic_add": None, "automatic_count_removal": None}
            )
        }
    )
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            # Placement planning needs the observation-first audit, so it is disabled.
            update={
                "requirement_planner": changed,
                "placement_planning": None,
                "correction": manual,
            }
        ),
    )

    runtime = requirement_audit_runtime_from_settings(
        resolved,
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )

    assert runtime.planner._include_source_image is True
    # cbebd5be removed the planner's atomic-excerpt cap; the profile key is refused at load
    # (test_config.py "obsolete planner setting" refusal), so no runtime attribute is read here.
    assert runtime.auditor.protocol == "full_audit_plan_v06"
    runtime.close()


def test_default_profile_runtime_uses_observation_first_audit(project_tmp: Path) -> None:
    runtime = requirement_audit_runtime_from_settings(
        _resolved(project_tmp),
        qwen_client_context=_unused_qwen_context,
        qwen_planner_client_context=_unused_async_qwen_context,
    )

    assert runtime.auditor.protocol == "observation_first_v1"
    assert runtime.planner._include_source_image is False
    runtime.close()


@pytest.mark.parametrize("fallback", [False, True])
def test_unsupported_planner_logical_calls_are_refused_before_any_effect(
    project_tmp: Path, fallback: bool
) -> None:
    # Decision 322: the one-shot generation-run and script entry points build the planner
    # fallback here, without the correction service settings builders.
    resolved = _resolved(project_tmp, fallback=fallback)
    correction = resolved.settings.correction
    assert correction is not None
    budget = correction.cloud_budget.model_copy(update={"max_planner_logical_calls": 2})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"correction": correction.model_copy(update={"cloud_budget": budget})}
        ),
    )
    with pytest.raises(CloudLogicalCallCapabilityError, match="fallback planner"):
        requirement_audit_runtime_from_settings(
            resolved,
            qwen_client_context=_unused_qwen_context,
            qwen_planner_client_context=_unused_async_qwen_context,
        )
    assert not (project_tmp / "gemini-call-ledger.sqlite3").exists()
