from __future__ import annotations

from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from test_flux2_editor import flux_capabilities
from test_local_editor import completed_result, make_request

import image_correction.editor_service as service_module
import image_correction.private_flux_evaluation as flux_routes
from image_correction.concurrency import ServiceBusyError, ServiceDeadlineError
from image_correction.config import (
    LocalEditorSettings,
    ResolvedRuntimeSettings,
    load_runtime_settings,
)
from image_correction.editor_contracts import EditorResult, EditRequest
from image_correction.editor_package_identity import configured_package_identity
from image_correction.editor_service import (
    editor_resource_envelope_from_settings,
    editor_service_from_settings,
)
from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy, GpuLeaseTimeoutError
from image_correction.local_editor import EditorBackendRegistry, EditorWorkItem
from image_correction.resource_envelope import (
    GIB_BYTES,
    DeviceMemory,
    HostMemory,
    ResourceAdmissionError,
    ResourceEnvelopeEvidence,
    ResourceInventory,
    ResourceProbeError,
)
from tests.support.resource_profiles import gpu_resource_overrides


def _gib(value: float) -> int:
    return int(value * GIB_BYTES)


def _resolved_flux(
    project_root: Path, resources: dict[str, object] | None = None, **overrides: object
) -> ResolvedRuntimeSettings:
    profile = load_runtime_settings(
        "configs/flux2-klein-native-mask.example.yaml",
        project_root,
    )
    configured = profile.settings.editor.local
    assert configured is not None
    payload = configured.model_dump(mode="python")
    payload.update(overrides)
    payload["resources"].update(resources or {})
    if payload["resources"]["share"] == "exclusive":
        payload["gpu_lease"]["lease_timeout_seconds"] = None
        payload["gpu_lease"]["host_service_set"] = "configs/hosts/dev-8gb.example.yaml"
    settings = LocalEditorSettings.model_validate(payload)
    editor = profile.settings.editor.model_copy(update={"local": settings, "local_services": {}})
    return replace(profile, settings=profile.settings.model_copy(update={"editor": editor}))


@pytest.mark.parametrize(
    ("outcome", "error_type", "dispatch_events"),
    [
        ("releases", None, ["wait", "leased", "model", "unload"]),
        ("too_little_free", ServiceBusyError, ["wait", "leased", "unload"]),
        ("no_lease", ServiceBusyError, ["unload"]),
        ("wrong_gpu", ServiceBusyError, ["unload"]),
        ("lease_timeout", GpuLeaseTimeoutError, ["wait"]),
        ("caller_timeout", GpuLeaseTimeoutError, ["wait"]),
        ("slow_probe", ServiceDeadlineError, ["wait", "leased", "unload"]),
    ],
)
def test_time_shared_flux_starts_busy_and_admits_load_under_lease(
    project_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
    error_type: type[Exception] | None,
    dispatch_events: list[str],
) -> None:
    from image_correction import managed_service_server
    from image_correction.gpu_lease import SlotGpuLeases

    resolved = _resolved_flux(project_root, resource_probe_timeout_seconds=0.75)
    local = resolved.settings.editor.local
    assert local is not None
    api = local.service
    assert api is not None
    caps = flux_capabilities()
    monkeypatch.setattr(
        flux_routes,
        "load_flux_route_binding",
        lambda _resolved, route: SimpleNamespace(
            route_id=route,
            capabilities=caps,
            managed_service_id=api.service_id,
            base_url=local.base_url,
            base_report_sha256=api.capability_evidence_sha256,
            service_report_sha256=api.concurrency_evidence_sha256,
        ),
    )
    events: list[str] = []
    calls: list[float] = []
    readings = [100.0]
    caller_budget = 0.125 if outcome in {"caller_timeout", "slow_probe"} else 3.0
    monkeypatch.setattr(service_module, "time", SimpleNamespace(monotonic=lambda: readings[0]))
    peer = GpuLeaseManager(GpuLeasePolicy("host_lease", tmp_path, 1.0, "concept_pool"))
    held = peer.acquire((0,))

    def wait_for_peer(_seconds: float) -> None:
        events.append("wait")
        if outcome in {"lease_timeout", "caller_timeout"}:
            readings[0] += min(1.0, caller_budget)
        else:
            held.release()

    manager = GpuLeaseManager(
        GpuLeasePolicy("host_lease", tmp_path, 1.0, "editor"),
        clock=lambda: readings[0],
        sleep=wait_for_peer,
    )

    def inventory(timeout: float, include_gpus: bool) -> ResourceInventory:
        assert include_gpus
        calls.append(timeout)
        events.append("startup" if not held.released else "leased")
        if held.released:
            assert manager.snapshot()["held_gpu_ids"] == [0]
            if outcome == "slow_probe":
                readings[0] += caller_budget
        free = 8 if held.released and outcome != "too_little_free" else 3
        return ResourceInventory(
            HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(free)),)
        )

    class FluxBackendDouble:
        backend_id = caps.backend_id

        def compatibility_key(self, request: EditRequest) -> str:
            return self.backend_id

        def edit_batch(self, work_items: Sequence[EditorWorkItem]) -> tuple[EditorResult, ...]:
            events.append("model")
            return tuple(completed_result(item.request) for item in work_items)

        def unload(self) -> None:
            if events[-1] in {"model", "leased"}:
                assert manager.snapshot()["held_gpu_ids"] == [0]
            events.append("unload")

    def registry(_slot: int) -> EditorBackendRegistry:
        result = EditorBackendRegistry()
        result.register(FluxBackendDouble())
        return result

    monkeypatch.setattr(
        service_module, "_registry_factory_from_settings", lambda *_a, **_k: registry
    )
    monkeypatch.setattr(service_module, "discover_resource_inventory", inventory)
    monkeypatch.setattr(
        managed_service_server,
        "slot_gpu_leases_from_settings",
        lambda *_a, **_k: SlotGpuLeases(manager, {0: (1 if outcome == "wrong_gpu" else 0,)}),
    )
    try:
        service = flux_routes.flux_service_from_settings(
            resolved, "flux", resource_inventory_probe=inventory
        )
        try:
            assert events == ["startup"]
            envelope = service.resource_envelope
            assert envelope is not None
            assert envelope.device_budgets[0].available_bytes is None
            with pytest.raises(ValidationError):
                ResourceEnvelopeEvidence.from_envelope(envelope)
            if outcome != "no_lease":
                managed_service_server._attach_gpu_leases(resolved, local, service, label="editor")
            request = make_request(active_capabilities=caps)
            deadline = readings[0] + caller_budget
            with nullcontext() if error_type is None else pytest.raises(error_type):
                assert service._process_batch((EditorWorkItem(request, deadline),))
            assert events == ["startup", *dispatch_events]
            expected_probes = [0.75]
            if "leased" in dispatch_events:
                expected_probes.append(min(0.75, caller_budget))
            assert calls == expected_probes
            assert manager.snapshot()["held_gpu_ids"] == []
        finally:
            service.close()
    finally:
        manager.retract_protocol()
        held.release()


@pytest.mark.parametrize("share", ["time_shared", "exclusive"])
def test_listener_startup_preserves_static_vram_fit_and_dedicated_free_check(
    project_root: Path, share: str
) -> None:
    resolved = _resolved_flux(
        project_root, resources={"share": share, "gpu_reserve_bytes": _gib(3) + 1}
    )
    with pytest.raises(ResourceAdmissionError, match="below the budget plus reserve"):
        editor_resource_envelope_from_settings(
            resolved,
            defer_time_shared_vram=True,
            resource_inventory_probe=lambda _timeout, _gpus: ResourceInventory(
                HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(8)),)
            ),
        )

    resolved = _resolved_flux(project_root, resources={"share": share})
    expected = (
        pytest.raises(ResourceAdmissionError, match="Currently available GPU VRAM")
        if share == "exclusive"
        else nullcontext()
    )
    with expected:
        envelope = editor_resource_envelope_from_settings(
            resolved,
            defer_time_shared_vram=True,
            resource_inventory_probe=lambda _timeout, _gpus: ResourceInventory(
                HostMemory(_gib(32), _gib(32)), (DeviceMemory(0, _gib(8), _gib(3)),)
            ),
        )
        assert envelope.effective_device_vram_bytes == _gib(6)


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
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, object],
    inventory: ResourceInventory,
) -> None:
    resolved = _resolved_flux(project_root, resources=overrides)
    construction_calls = 0

    def forbidden_factory(*_args: object, **_kwargs: object) -> EditorBackendRegistry:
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
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved = _resolved_flux(project_root)
    construction_calls = 0

    def forbidden_factory(*_args: object, **_kwargs: object) -> EditorBackendRegistry:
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


def test_cpu_and_external_profiles_never_request_gpu_discovery(project_root: Path) -> None:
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
