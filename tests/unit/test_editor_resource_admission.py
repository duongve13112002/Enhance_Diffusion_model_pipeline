from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_flux2_editor import flux_capabilities

import image_correction.editor_service as service_module
from image_correction.config import LocalEditorSettings, load_runtime_settings
from image_correction.editor_package_identity import configured_package_identity
from image_correction.editor_service import (
    editor_resource_envelope_from_settings,
    editor_service_from_settings,
)
from image_correction.resource_envelope import (
    GIB_BYTES,
    DeviceMemory,
    HostMemory,
    ResourceAdmissionError,
    ResourceInventory,
    ResourceProbeError,
)
from tests.support.resource_profiles import gpu_resource_overrides


def _gib(value: float) -> int:
    return int(value * GIB_BYTES)


def _resolved_flux(project_root, resources=None, **overrides):
    profile = load_runtime_settings(
        "configs/flux2-klein-native-mask.example.yaml",
        project_root,
    )
    configured = profile.settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    payload.update(overrides)
    payload["resources"].update(resources or {})
    settings = LocalEditorSettings.model_validate(payload)
    return SimpleNamespace(
        project_paths=profile.project_paths,
        settings=SimpleNamespace(editor=SimpleNamespace(local=settings)),
    )


@pytest.mark.parametrize(
    ("overrides", "inventory"),
    [
        (
            {},
            ResourceInventory(HostMemory(_gib(3), _gib(3)), (DeviceMemory(0, _gib(8), _gib(8)),)),
        ),
        (
            {},
            ResourceInventory(HostMemory(_gib(32), _gib(15)), (DeviceMemory(0, _gib(8), _gib(8)),)),
        ),
        ({}, ResourceInventory(HostMemory(_gib(32), _gib(32)), ())),
        (
            {},
            ResourceInventory(HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(5)),)),
        ),
        # The profile budget plus reserve (5 + 1 GiB) needs 6 GiB free; one byte less refuses.
        (
            {},
            ResourceInventory(
                HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(6) - 1),)
            ),
        ),
        (
            {"ram_budget_bytes": _gib(33)},
            ResourceInventory(HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(8)),)),
        ),
        (
            {"gpu_vram_budget_bytes": {0: _gib(8)}},
            ResourceInventory(HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(8)),)),
        ),
        (
            {"gpu_reserve_bytes": _gib(3) + 1},
            ResourceInventory(HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(8)),)),
        ),
    ],
)
def test_every_admission_failure_stops_before_registry_or_model_construction(
    project_root,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, object],
    inventory: ResourceInventory,
) -> None:
    resolved = _resolved_flux(project_root, resources=overrides)
    construction_calls = 0

    def forbidden_factory(*_args, **_kwargs):
        nonlocal construction_calls
        construction_calls += 1
        raise AssertionError("registry construction must not run")

    monkeypatch.setattr(service_module, "_registry_factory_from_settings", forbidden_factory)

    with pytest.raises(ResourceAdmissionError):
        editor_service_from_settings(
            resolved,
            capabilities=flux_capabilities(),
            package_identity=configured_package_identity(
                resolved.project_paths, resolved.settings.editor.local
            ),
            resource_inventory_probe=lambda _timeout, _include_gpus: inventory,
        )
    assert construction_calls == 0


def test_probe_failure_stops_before_registry_construction_and_redacts_detail(
    project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved_flux(project_root)
    construction_calls = 0

    def forbidden_factory(*_args, **_kwargs):
        nonlocal construction_calls
        construction_calls += 1
        raise AssertionError("registry construction must not run")

    def failed_probe(_timeout: float, _include_gpus: bool) -> ResourceInventory:
        raise ResourceProbeError("bounded probe failed") from RuntimeError("secret raw error")

    monkeypatch.setattr(service_module, "_registry_factory_from_settings", forbidden_factory)
    with pytest.raises(ResourceProbeError, match="bounded probe failed") as caught:
        editor_service_from_settings(
            resolved,
            capabilities=flux_capabilities(),
            package_identity=configured_package_identity(
                resolved.project_paths, resolved.settings.editor.local
            ),
            resource_inventory_probe=failed_probe,
        )
    assert "secret" not in str(caught.value)
    assert construction_calls == 0


def test_cpu_and_external_profiles_never_request_gpu_discovery(project_root) -> None:
    managed = load_runtime_settings("configs/dev.yaml", project_root)
    configured = managed.settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    payload.update(
        dtype="float32",
        enable_model_cpu_offload=False,
        resource_probe_timeout_seconds=0.25,
        **gpu_resource_overrides(workers_per_gpu=2, ram=4 << 30, cpu_threads=2),
    )
    cpu_settings = LocalEditorSettings.model_validate(payload)
    cpu_resolved = SimpleNamespace(
        project_paths=managed.project_paths,
        settings=SimpleNamespace(editor=SimpleNamespace(local=cpu_settings)),
    )
    observations: list[tuple[float, bool]] = []

    def cpu_probe(timeout: float, include_gpus: bool) -> ResourceInventory:
        observations.append((timeout, include_gpus))
        return ResourceInventory(HostMemory(_gib(32), _gib(32)), ())

    envelope = editor_resource_envelope_from_settings(
        cpu_resolved,
        resource_inventory_probe=cpu_probe,
    )
    assert observations == [(0.25, False)]
    assert envelope.device_budgets == ()

    external = load_runtime_settings("configs/external-editor.example.yaml", project_root)
    external_calls = 0

    def forbidden_probe(_timeout: float, _include_gpus: bool) -> ResourceInventory:
        nonlocal external_calls
        external_calls += 1
        raise AssertionError("external profiles must not probe local resources")

    with pytest.raises(ValueError, match="external editor"):
        editor_resource_envelope_from_settings(
            external,
            resource_inventory_probe=forbidden_probe,
        )
    assert external_calls == 0
