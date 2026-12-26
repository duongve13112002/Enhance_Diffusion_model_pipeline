"""Warm-pool state machine of the managed local-editor service (R3 POLICY (b), decision 320).

The backends are labelled doubles that expose the same warm capabilities as
``EditorProcessAdapter`` (a residency report and process-exit release); the real child
process is covered in ``test_editor_process.py`` and ``test_editor_worker.py``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_local_editor import capabilities, completed_result, make_request

from image_correction.editor_contracts import EditorResult, EditRequest
from image_correction.editor_service import (
    EditorManagedService,
    EditorWarmPolicy,
    _WarmSlot,
    editor_service_config_from_settings,
)
from image_correction.gpu_lease import (
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
    SlotGpuLeases,
)
from image_correction.local_editor import EditorBackendRegistry, EditorWorkItem, LocalEditorError
from image_correction.owned_service_events import record_sink
from image_correction.sam3_worker_protocol import WorkerResidencyReport
from tests.config_factories import make_editor_service_config

GRACE = 0.4
MIB = 1024 * 1024


class WarmBackend:
    """Process-backed double: warm-capable, reports a configurable residency."""

    backend_id = "sdxl_inpaint"
    releases_memory_by_process_exit = True

    def __init__(self, report: WorkerResidencyReport | None) -> None:
        self.report = report
        self.events: list[str] = []
        self.on_unload: Callable[[], None] | None = None
        self.fail_batch: int | None = None

    def residency_report(self) -> WorkerResidencyReport | None:
        return self.report

    def compatibility_key(self, request: EditRequest) -> tuple[str, str]:
        return self.backend_id, request.capabilities.capability_id

    def edit_batch(self, work_items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
        self.events.append("batch")
        if self.fail_batch == self.events.count("batch"):
            raise LocalEditorError("runtime_failed", "synthetic failure")
        return tuple(completed_result(item.request) for item in work_items)

    def unload(self) -> None:
        if self.on_unload is not None:
            self.on_unload()
        self.events.append("unload")


class InProcessBackend(WarmBackend):
    """No process exit to prove a release: never warm."""

    releases_memory_by_process_exit = False


def policy(**overrides: Any) -> EditorWarmPolicy:
    values: dict[str, Any] = {
        "idle_grace_seconds": GRACE,
        "max_resident_workers": 1,
        "ram_budget_bytes": 512 * MIB,
        "vram_budget_bytes": None,
        "cpu_threads_budget": 2,
        "worker_cpu_threads": 1,
        "shared_gpu_residency": "refuse",
        "contention_poll_seconds": None,
        "approval_decision": "320",
        "profile_label": "editor-test",
        "peer_labels": (),
    }
    values.update(overrides)
    return EditorWarmPolicy(**values)


def report(rss: int = 100 * MIB, reserved: int | None = None) -> WorkerResidencyReport:
    cuda = (None, None, None) if reserved is None else (reserved, 1, 2)
    return WorkerResidencyReport(rss, *cuda)


def warm_service(
    backend: WarmBackend, warm: EditorWarmPolicy | None, workers: int = 1
) -> EditorManagedService:
    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(backend)
        return registry

    return EditorManagedService(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=1_000_000,
            max_queue_size=16,
            max_batch_size=1,
            max_concurrent_requests=2,
            batch_window_seconds=0.01,
            request_deadline_seconds=5,
            worker_startup_timeout_seconds=2.0,
            worker_count=workers,
            warm=warm,
        ),
        capabilities(max_concurrent_requests=2),
        factory,
    )


def edit(service: EditorManagedService, name: str) -> EditorResult:
    return service.edit(make_request(f"request-{name}", active_capabilities=service.capabilities))


def wait_for(predicate: Callable[[], bool], seconds: float = 8.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached")


def residency(service: EditorManagedService) -> dict[str, Any]:
    return service._residency_snapshot()


def test_a_drained_child_stays_resident_is_reused_and_unloads_after_the_grace() -> None:
    backend = WarmBackend(report())
    service = warm_service(backend, policy())
    try:
        edit(service, "complete-1")
        assert backend.events == ["batch"] and residency(service)["warm_slots"] == [0]
        edit(service, "complete-2")
        assert backend.events == ["batch", "batch"]
        wait_for(lambda: backend.events.count("unload") == 1)
        assert residency(service)["evictions"] == {"idle": 1}
        assert residency(service)["warm_slots"] == []
        edit(service, "complete-3")
        assert backend.events.count("batch") == 3
    finally:
        service.close()


def test_the_unload_is_the_default_choice_and_reports_its_residency() -> None:
    backend = WarmBackend(report())
    service = warm_service(backend, None)
    try:
        edit(service, "complete-1")
        assert backend.events == ["batch", "unload"]
        assert residency(service) == {
            "mode": "unload_when_idle",
            "approval": None,
            "warm_slots": [],
            "refusals": {},
            "evictions": {},
        }
        assert service.lifecycle_snapshot()["residency"]["mode"] == "unload_when_idle"
    finally:
        service.close()


def test_a_stale_idle_deadline_never_unloads_a_child_that_took_a_new_batch() -> None:
    backend = WarmBackend(report())
    service = warm_service(backend, policy(idle_grace_seconds=0.6))
    try:
        edit(service, "complete-1")
        time.sleep(0.4)
        edit(service, "complete-2")
        time.sleep(0.4)
        assert backend.events == ["batch", "batch"]
        wait_for(lambda: backend.events.count("unload") == 1)
    finally:
        service.close()


def test_close_stops_the_monitor_and_unloads_a_warm_child() -> None:
    backend = WarmBackend(report())
    service = warm_service(backend, policy(idle_grace_seconds=60.0))
    edit(service, "complete-1")
    assert residency(service)["warm_slots"] == [0]
    service.close()
    assert backend.events == ["batch", "unload"]
    assert residency(service)["warm_slots"] == []
    assert service._monitor is None or not service._monitor.is_alive()


def test_a_failed_batch_unloads_immediately_even_on_a_warm_child() -> None:
    backend = WarmBackend(report())
    backend.fail_batch = 2
    service = warm_service(backend, policy(idle_grace_seconds=60.0))
    try:
        edit(service, "complete-1")
        assert residency(service)["warm_slots"] == [0]
        with pytest.raises(LocalEditorError):
            edit(service, "complete-2")
        assert backend.events == ["batch", "batch", "unload"]
        assert residency(service)["warm_slots"] == []
    finally:
        service.close()


@pytest.mark.parametrize(
    ("child_report", "overrides"),
    [
        (None, {}),
        (report(rss=600 * MIB), {}),
        (report(), {"ram_budget_bytes": 50 * MIB}),
        (report(reserved=1), {}),
        (report(), {"vram_budget_bytes": 1}),
        (report(reserved=2 * MIB), {"vram_budget_bytes": MIB}),
    ],
)
def test_a_report_that_is_over_budget_or_missing_is_refused_and_unloaded(
    child_report: WorkerResidencyReport | None, overrides: dict[str, Any]
) -> None:
    backend = WarmBackend(child_report)
    service = warm_service(backend, policy(**overrides))
    try:
        edit(service, "complete-1")
        assert backend.events == ["batch", "unload"]
        assert residency(service)["refusals"] == {"warm_refused_budget": 1}
    finally:
        service.close()


def test_a_vram_budget_admits_a_gpu_report_inside_it() -> None:
    backend = WarmBackend(report(reserved=MIB))
    service = warm_service(backend, policy(vram_budget_bytes=2 * MIB))
    try:
        edit(service, "complete-1")
        assert residency(service)["warm_slots"] == [0]
    finally:
        service.close()


def test_an_in_process_backend_cannot_prove_a_release_and_is_never_warm() -> None:
    backend = InProcessBackend(report())
    service = warm_service(backend, policy())
    try:
        edit(service, "complete-1")
        assert backend.events == ["batch", "unload"]
        assert residency(service)["refusals"] == {"warm_refused_release_proof": 1}
    finally:
        service.close()


def test_a_failing_monitor_makes_the_service_unhealthy_and_unloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = WarmBackend(report())
    service = warm_service(backend, policy(idle_grace_seconds=60.0))

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic monitor failure")

    monkeypatch.setattr(service, "_evict", broken)
    try:
        edit(service, "complete-1")
        service._warm[0].deadline = 0.0
        service._monitor_wake.set()
        wait_for(lambda: service._unhealthy)
        wait_for(lambda: backend.events.count("unload") == 1)
        assert residency(service)["warm_slots"] == []
    finally:
        service.close()


class _Leases:
    def __init__(self, directory: Path, gpu: int = 6) -> None:
        self.directory = directory
        self.service = GpuLeaseManager(GpuLeasePolicy("host_lease", directory, 5.0, label="editor"))
        self.peer = GpuLeaseManager(GpuLeasePolicy("host_lease", directory, 5.0, label="sam3"))
        self.slots = SlotGpuLeases(self.service, {0: (gpu,)})
        self.gpu = gpu


def shared_service(backend: WarmBackend, leases: _Leases, **overrides: Any) -> EditorManagedService:
    values: dict[str, Any] = {
        "shared_gpu_residency": "allow",
        "contention_poll_seconds": 0.05,
        "peer_labels": ("sam3",),
        "idle_grace_seconds": 60.0,
    }
    values.update(overrides)
    service = warm_service(backend, policy(**values))
    service.attach_gpu_leases(leases.slots)
    return service


@pytest.fixture
def declared_peer(project_tmp: Path, request: pytest.FixtureRequest) -> _Leases:
    leases = _Leases(project_tmp)
    request.addfinalizer(leases.peer.retract_protocol)
    leases.peer.publish_protocol()
    return leases


def start_peer(leases: _Leases) -> tuple[threading.Thread, list[float], list[BaseException]]:
    acquired: list[float] = []
    errors: list[BaseException] = []

    def wait_for_gpu() -> None:
        try:
            lease = leases.peer.acquire((leases.gpu,))
            acquired.append(time.monotonic())
            lease.release()
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=wait_for_gpu)
    thread.start()
    return thread, acquired, errors


def test_an_idle_warm_child_yields_the_gpu_to_a_waiting_peer(declared_peer: _Leases) -> None:
    leases = declared_peer
    backend = WarmBackend(report())
    held_at_unload: list[list[int]] = []
    backend.on_unload = lambda: held_at_unload.append(leases.service.snapshot()["held_gpu_ids"])
    service = shared_service(backend, leases)
    try:
        edit(service, "complete-1")
        assert residency(service)["warm_slots"] == [0]
        assert leases.service.snapshot()["held_gpu_ids"] == [6]
        thread, acquired, errors = start_peer(leases)
        thread.join(timeout=10)
        assert acquired and not errors
        # The child exited (unload) while the lease was still held, then it was released.
        assert held_at_unload == [[6]]
        assert residency(service)["evictions"] == {"contention": 1}
        assert leases.service.snapshot()["held_gpu_ids"] == []
        edit(service, "complete-2")
        assert backend.events.count("batch") == 2
    finally:
        service.close()


def test_a_protocol_peer_that_does_not_wait_is_not_contention(declared_peer: _Leases) -> None:
    leases = declared_peer
    backend = WarmBackend(report())
    service = shared_service(backend, leases)
    try:
        edit(service, "complete-1")
        time.sleep(0.3)
        assert residency(service)["warm_slots"] == [0]
        assert residency(service)["evictions"] == {}
    finally:
        service.close()


def test_a_peer_without_the_lease_protocol_keeps_the_gpu_cold(project_tmp: Path) -> None:
    leases = _Leases(project_tmp)
    backend = WarmBackend(report())
    service = shared_service(backend, leases)
    try:
        edit(service, "complete-1")
        assert backend.events == ["batch", "unload"]
        assert residency(service)["refusals"] == {"warm_refused_peer_protocol": 1}
        assert leases.service.snapshot()["held_gpu_ids"] == []
    finally:
        service.close()


def test_an_unknown_peer_set_keeps_a_shared_gpu_cold(project_tmp: Path) -> None:
    leases = _Leases(project_tmp)
    backend = WarmBackend(report())
    service = shared_service(backend, leases, peer_labels=None)
    try:
        edit(service, "complete-1")
        assert residency(service)["refusals"] == {"warm_refused_peer_protocol": 1}
    finally:
        service.close()


def test_refuse_with_a_shared_lease_is_never_warm(declared_peer: _Leases) -> None:
    leases = declared_peer
    backend = WarmBackend(report())
    service = shared_service(
        backend, leases, shared_gpu_residency="refuse", contention_poll_seconds=None
    )
    try:
        edit(service, "complete-1")
        assert backend.events == ["batch", "unload"]
        assert residency(service)["refusals"] == {"warm_refused_shared_gpu": 1}
        assert leases.service.snapshot()["held_gpu_ids"] == []
    finally:
        service.close()


def test_allow_without_an_attached_lease_is_never_warm() -> None:
    backend = WarmBackend(report())
    service = warm_service(
        backend, policy(shared_gpu_residency="allow", contention_poll_seconds=0.05)
    )
    try:
        edit(service, "complete-1")
        assert backend.events == ["batch", "unload"]
        assert residency(service)["refusals"] == {"warm_refused_peer_protocol": 1}
    finally:
        service.close()


def test_close_with_a_waiting_peer_releases_the_lease_after_the_unload(
    declared_peer: _Leases,
) -> None:
    leases = declared_peer
    backend = WarmBackend(report())
    service = shared_service(backend, leases)
    edit(service, "complete-1")
    service.close()
    assert backend.events == ["batch", "unload"]
    assert leases.service.snapshot()["held_gpu_ids"] == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"idle_grace_seconds": 0.0},
        {"idle_grace_seconds": float("inf")},
        {"idle_grace_seconds": 1},
        {"max_resident_workers": 0},
        {"ram_budget_bytes": 0},
        {"vram_budget_bytes": 0},
        {"cpu_threads_budget": 0},
        {"worker_cpu_threads": 0},
        {"cpu_threads_budget": 1, "worker_cpu_threads": 2},
        {"shared_gpu_residency": "maybe"},
        {"shared_gpu_residency": "allow"},
        {"contention_poll_seconds": 0.1},
        {"shared_gpu_residency": "allow", "contention_poll_seconds": 0.0},
    ],
)
def test_the_service_warm_policy_validates_every_value(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        policy(**overrides)


def test_a_pool_larger_than_the_workers_is_refused() -> None:
    with pytest.raises(ValueError, match="exceeds the configured workers"):
        warm_service(WarmBackend(report()), policy(max_resident_workers=2), workers=1)


def test_the_pool_budget_sums_the_reports_of_every_resident_child() -> None:
    backend = WarmBackend(report(rss=300 * MIB))
    service = warm_service(backend, policy(max_resident_workers=2, cpu_threads_budget=2), workers=2)
    try:
        service._warm[1] = _WarmSlot(1, time.monotonic() + 60, report(rss=300 * MIB))
        assert service._warm_refusal(0, report(rss=300 * MIB), release_proof=True) == (
            "warm_refused_budget"
        )
        assert service._warm_refusal(0, report(rss=200 * MIB), release_proof=True) is None
    finally:
        service._warm.clear()
        service.close()


def test_the_profile_values_reach_the_service_policy(project_root: Path) -> None:
    from image_correction.config import load_runtime_settings

    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    assert editor_service_config_from_settings(resolved).warm is None


def _resolved_editor(project_root: Path, **overrides: Any) -> Any:
    from image_correction.config import (
        RuntimeSettings,
        load_runtime_settings,
        resolve_runtime_settings,
    )
    from tests.unit.test_editor_warm_config import _warm

    if not overrides:
        return load_runtime_settings("configs/dev.yaml", project_root)
    data = _warm(**overrides)
    return resolve_runtime_settings(RuntimeSettings.model_validate(data), project_root)


def _grace(seconds: float) -> dict[str, Any]:
    """B3: the warm idle grace is ``resources.lifecycle.idle_timeout_seconds``."""
    from tests.unit.test_editor_warm_config import _WARM_LIFECYCLE

    return {"resources": {"lifecycle": {**_WARM_LIFECYCLE, "idle_timeout_seconds": seconds}}}


def test_the_committed_choice_has_no_editor_warm_policy(project_root: Path) -> None:
    resolved = load_runtime_settings_for_test(project_root)
    assert editor_service_config_from_settings(resolved).warm is None


def load_runtime_settings_for_test(project_root: Path) -> Any:
    from image_correction.config import load_runtime_settings

    return load_runtime_settings("configs/dev.yaml", project_root)


def test_the_profile_values_reach_the_editor_service_policy(project_root: Path) -> None:
    resolved = _resolved_editor(project_root, **_grace(45.0))
    warm = editor_service_config_from_settings(resolved).warm
    assert warm is not None
    assert warm.idle_grace_seconds == 45.0
    assert warm.ram_budget_bytes == 8_589_934_592
    assert warm.vram_budget_bytes == 6_442_450_944
    assert warm.worker_cpu_threads == resolved.settings.editor.local.worker_cpu_threads
    assert warm.shared_gpu_residency == "allow" and warm.contention_poll_seconds == 1.0
    # dev.yaml declares no host service set: peers are unknown, so a shared GPU is never warm.
    assert warm.peer_labels is None


def test_the_qualification_service_never_gets_a_warm_policy(project_root: Path) -> None:
    resolved = _resolved_editor(project_root)
    assert editor_service_config_from_settings(resolved, qualification=True).warm is None
    warm_resolved = _resolved_editor(project_root, **_grace(45.0))
    assert editor_service_config_from_settings(warm_resolved, qualification=True).warm is None


def test_the_capacity_one_service_shrinks_the_pool_with_its_worker(project_root: Path) -> None:
    from test_editor_service import _capacity_one

    resolved = _resolved_editor(project_root, **_grace(45.0))
    config = editor_service_config_from_settings(resolved, capabilities=_capacity_one())
    assert config.worker_count == 1
    assert config.warm is not None and config.warm.max_resident_workers == 1


def test_the_editor_peer_labels_come_from_the_other_members_of_the_host_service_set(
    project_root: Path,
) -> None:
    from image_correction.host_service_set import peer_lease_labels

    sharing = _resolved_editor(project_root).settings.editor.local.gpu_sharing
    assert sharing is not None
    labels = peer_lease_labels(
        project_root,
        sharing.model_copy(update={"host_service_set": "configs/hosts/gpu-host.example.yaml"}),
        own_label="editor",
    )
    assert labels is not None and "editor" not in labels and labels


def test_the_factory_runs_a_persistent_child_only_for_a_warm_profile(
    project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_editor_service_failure_contracts import _ample_resource_probe

    import image_correction.editor_service as service_module

    seen: list[bool] = []

    class Capture:
        backend_id = "sdxl_inpaint"

        def __init__(self, process_config: Any) -> None:
            seen.append(process_config.persistent)

    monkeypatch.setattr(service_module, "EditorProcessAdapter", Capture)
    # The snapshot directory and the process config are not under test: only the flag is.
    monkeypatch.setattr(service_module, "SdxlBackendConfig", lambda **kwargs: SimpleNamespace())
    monkeypatch.setattr(
        service_module, "EditorProcessConfig", lambda **kwargs: SimpleNamespace(**kwargs)
    )
    monkeypatch.setattr(
        service_module,
        "verify_sdxl_inpaint_snapshot",
        lambda *_args, **_kwargs: project_root / "models" / "sdxl",
    )
    for resolved, qualification_only in (
        (_resolved_editor(project_root), False),
        (_resolved_editor(project_root, **_grace(45.0)), False),
        (_resolved_editor(project_root, **_grace(45.0)), True),
    ):
        envelope = service_module.editor_resource_envelope_from_settings(
            resolved, resource_inventory_probe=_ample_resource_probe
        )
        service_module._registry_factory_from_settings(
            resolved, qualification_only=qualification_only, resource_envelope=envelope
        )(0)
    assert seen == [False, True, False]


def test_a_warm_child_keeps_its_lease_and_serves_the_next_batch_without_reacquiring(
    declared_peer: _Leases,
) -> None:
    leases = declared_peer
    backend = WarmBackend(report())
    service = shared_service(backend, leases)
    try:
        edit(service, "complete-1")
        assert leases.service.snapshot()["held_gpu_ids"] == [6]
        edit(service, "complete-2")
        assert backend.events == ["batch", "batch"]
        assert leases.service.snapshot()["held_gpu_ids"] == [6]
        assert residency(service)["warm_slots"] == [0]
    finally:
        service.close()
    assert leases.service.snapshot()["held_gpu_ids"] == []


def test_the_timeline_records_the_lease_wait_and_marks_a_kept_lease(
    declared_peer: _Leases,
) -> None:
    service = shared_service(WarmBackend(report()), declared_peer)
    records: list[str] = []
    try:
        with record_sink(lambda _kind, body: records.append(body)):
            edit(service, "complete-1")
            edit(service, "complete-2")
    finally:
        service.close()

    steps = [dict(item.split("=", 1) for item in body.split(" ")) for body in records]
    assert [(item["event"], item.get("new_lease")) for item in steps] == [
        ("lease_wait_started", None),
        ("lease_acquired", "1"),
        ("lease_wait_started", None),
        ("lease_acquired", "0"),
    ]
    assert {item["slot"] for item in steps} == {"0"}


def test_the_timeline_records_a_refused_lease(
    declared_peer: _Leases, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise GpuLeaseTimeoutError("labelled lease timeout double")

    monkeypatch.setattr(declared_peer.slots, "acquire", refuse)
    service = shared_service(WarmBackend(report()), declared_peer)
    records: list[str] = []
    try:
        with (
            record_sink(lambda _kind, body: records.append(body)),
            pytest.raises(GpuLeaseTimeoutError),
        ):
            edit(service, "complete-1")
    finally:
        service.close()

    assert [body.split(" ")[0] for body in records] == [
        "event=lease_wait_started",
        "event=lease_failed",
    ]


def test_dispatch_yields_to_a_peer_seen_before_the_idle_monitor(
    declared_peer: _Leases, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.concurrency import ServiceBusyError

    backend = WarmBackend(report())
    service = shared_service(backend, declared_peer)
    held_at_unload: list[list[int]] = []
    backend.on_unload = lambda: held_at_unload.append(
        declared_peer.service.snapshot()["held_gpu_ids"]
    )
    try:
        edit(service, "complete-1")
        assert residency(service)["warm_slots"] == [0]
        dispatch_thread = threading.get_ident()
        monkeypatch.setattr(
            declared_peer.slots,
            "waiting_peers",
            lambda _slot: ("sam3",) if threading.get_ident() == dispatch_thread else (),
        )
        request = make_request("request-peer-race", active_capabilities=service.capabilities)
        with pytest.raises(ServiceBusyError, match="yielded"):
            service._process_batch((EditorWorkItem(request),))
        assert backend.events == ["batch", "unload"]
        assert held_at_unload == [[declared_peer.gpu]]
        assert declared_peer.service.snapshot()["held_gpu_ids"] == []
        assert residency(service)["warm_slots"] == []
        assert residency(service)["refusals"] == {"warm_refused_contention": 1}
    finally:
        service.close()


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("idle", "idle"),
        ("ram", "warm_refused_budget"),
        ("vram", "warm_refused_budget"),
        ("vram_unreported", "warm_refused_budget"),
        ("resident_workers", "warm_refused_budget"),
        ("cpu_threads", "warm_refused_budget"),
        ("shared_refused", "warm_refused_shared_gpu"),
        ("detached_lease", "warm_refused_peer_protocol"),
        ("missing_peer", "warm_refused_peer_protocol"),
        ("legacy_peer", "warm_refused_legacy_declaration"),
    ],
)
def test_dispatch_rechecks_the_claimed_warm_slot(
    declared_peer: _Leases, change: str, reason: str
) -> None:
    from image_correction.concurrency import ServiceBusyError

    leases = declared_peer
    backend = WarmBackend(report(reserved=MIB))
    service = shared_service(backend, leases, vram_budget_bytes=8 * MIB)
    held_at_unload = []
    try:
        edit(service, "first")
        with service._lock:
            service._available_slots.remove(0)
            claimed = service._warm.pop(0)
        warm = service._warm_policy
        assert warm is not None
        match change:
            case "idle":
                claimed.deadline = 0.0
            case "ram":
                claimed.report = report(rss=warm.ram_budget_bytes + 1, reserved=MIB)
            case "vram":
                claimed.report = report(reserved=8 * MIB + 1)
            case "vram_unreported":
                claimed.report = report()
            case "resident_workers" | "cpu_threads":
                # A different slot is still exiting and counts against every budget.
                service._evicting[1] = claimed.report
                if change == "cpu_threads":
                    service._warm_policy = replace(
                        warm, max_resident_workers=2, cpu_threads_budget=1
                    )
            case "shared_refused":
                service._warm_policy = replace(
                    warm, shared_gpu_residency="refuse", contention_poll_seconds=None
                )
            case "detached_lease":
                service._gpu_leases = None
            case "missing_peer":
                leases.peer.retract_protocol()
            case "legacy_peer":
                (leases.directory / "protocol-sam3").touch()
        backend.on_unload = lambda: held_at_unload.append(leases.service.snapshot()["held_gpu_ids"])

        service._check_warm_dispatch(0, service._registries[0], claimed)

        assert backend.events == ["batch", "unload"]
        assert held_at_unload == [[leases.gpu]]
        assert leases.service.snapshot()["held_gpu_ids"] == []
        counter = "evictions" if reason == "idle" else "refusals"
        assert residency(service)[counter] == {reason: 1}
        with pytest.raises(ServiceBusyError, match="no available"):
            edit(service, "still-claimed")
    finally:
        service._evicting.clear()
        service.close()


def test_dispatch_keeps_the_lease_when_warm_teardown_fails(declared_peer: _Leases) -> None:
    from image_correction.concurrency import ServiceBusyError

    leases = declared_peer
    backend = WarmBackend(report())
    service = shared_service(backend, leases)

    def fail_unload() -> None:
        raise LocalEditorError("cleanup_failed", "synthetic teardown failure")

    try:
        edit(service, "first")
        with service._lock:
            service._available_slots.remove(0)
            claimed = service._warm.pop(0)
        claimed.deadline = 0.0
        backend.on_unload = fail_unload
        with pytest.raises(LocalEditorError, match=r"Local editor cleanup failed\.") as caught:
            service._check_warm_dispatch(0, service._registries[0], claimed)
        assert isinstance(caught.value.__cause__, LocalEditorError)
        assert str(caught.value.__cause__) == "synthetic teardown failure"
        assert service._unhealthy
        assert leases.service.snapshot()["held_gpu_ids"] == [leases.gpu]
        with pytest.raises(ServiceBusyError):
            edit(service, "unhealthy")
    finally:
        backend.on_unload = None
        service.close()
    assert leases.service.snapshot()["held_gpu_ids"] == []


def test_a_busy_child_never_yields_mid_batch_and_does_not_stay_warm_after(
    declared_peer: _Leases,
) -> None:
    leases = declared_peer
    backend = WarmBackend(report())
    entered, release = threading.Event(), threading.Event()
    original = backend.edit_batch

    def held(items: tuple[EditorWorkItem, ...]) -> tuple[EditorResult, ...]:
        entered.set()
        assert release.wait(timeout=10)
        return original(items)

    backend.edit_batch = held  # type: ignore[method-assign]
    service = shared_service(backend, leases)
    outcome: list[EditorResult] = []
    worker = threading.Thread(target=lambda: outcome.append(edit(service, "complete-1")))
    try:
        worker.start()
        assert entered.wait(timeout=10)
        thread, acquired, errors = start_peer(leases)
        time.sleep(0.3)
        # The peer waits while the batch runs: nothing is evicted and the lease is held.
        assert not acquired and leases.service.snapshot()["held_gpu_ids"] == [6]
        release.set()
        worker.join(timeout=10)
        thread.join(timeout=10)
        assert outcome and acquired and not errors
        assert backend.events == ["batch", "unload"]
        assert residency(service)["warm_slots"] == []
        assert residency(service)["refusals"] == {"warm_refused_contention": 1}
    finally:
        release.set()
        service.close()


def test_the_service_info_capacity_wire_omits_the_warm_policy(project_root: Path) -> None:
    from image_correction.config import RuntimeSettings, resolve_runtime_settings
    from image_correction.editor_service import editor_capacity_wire
    from tests.unit.test_editor_warm_config import _pool, _warm

    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(
            _warm(
                **_grace(45.0),
                warm_pool=_pool(approval_decision="320b", profile_label="ops.warm-2"),
            )
        ),
        project_root,
    )
    config = editor_service_config_from_settings(resolved)
    assert config.warm is not None
    wire = editor_capacity_wire(config)
    assert "warm" not in wire and wire["worker_count"] == config.worker_count
    # The approval the profile names is what the residency status reports (decision 369).
    service = warm_service(WarmBackend(report()), config.warm)
    try:
        assert residency(service)["approval"] == {
            "decision": "320b",
            "profile_label": "ops.warm-2",
        }
    finally:
        service.close()


@pytest.mark.parametrize("field", ["approval_decision", "profile_label"])
@pytest.mark.parametrize("value", ["", None])
def test_a_warm_policy_without_its_approval_is_refused(field: str, value: object) -> None:
    with pytest.raises(ValueError, match="approval"):
        policy(**{field: value})


_RESIDENCY_OK: dict[str, Any] = {
    "mode": "warm_pool",
    "approval": {"decision": "275", "profile_label": "h200-warm"},
    "warm_slots": [],
    "refusals": {},
    "evictions": {},
}


@pytest.mark.parametrize(
    "residency_block",
    [
        {**_RESIDENCY_OK, "mode": "always"},
        {**_RESIDENCY_OK, "warm_slots": [True]},
        {**_RESIDENCY_OK, "refusals": {"x": "1"}},
        {key: item for key, item in _RESIDENCY_OK.items() if key != "evictions"},
        {key: item for key, item in _RESIDENCY_OK.items() if key != "approval"},
        {**_RESIDENCY_OK, "approval": None},
        {**_RESIDENCY_OK, "approval": {"decision": "275"}},
        {**_RESIDENCY_OK, "approval": {"decision": "275", "profile_label": "h200-warm", "x": "1"}},
        {**_RESIDENCY_OK, "approval": {"decision": "27", "profile_label": "h200-warm"}},
        {**_RESIDENCY_OK, "approval": {"decision": "275\n", "profile_label": "h200-warm"}},
        {**_RESIDENCY_OK, "approval": {"decision": "275", "profile_label": "H200"}},
        {**_RESIDENCY_OK, "approval": {"decision": 275, "profile_label": "h200-warm"}},
        {**_RESIDENCY_OK, "mode": "unload_when_idle"},
        None,
    ],
)
def test_the_qualifier_refuses_a_malformed_lifecycle_residency(
    residency_block: object,
) -> None:
    from image_correction.images_edit_qualification import (
        ServiceInfoRefusedError,
        _check_residency,
    )

    with pytest.raises(ServiceInfoRefusedError):
        _check_residency(residency_block)


def test_the_qualifier_accepts_the_served_lifecycle_residency() -> None:
    from image_correction.images_edit_qualification import _check_residency

    _check_residency(
        {
            **_RESIDENCY_OK,
            "warm_slots": [0],
            "refusals": {"warm_refused_contention": 1},
            "evictions": {"idle": 2},
        }
    )
    _check_residency({**_RESIDENCY_OK, "mode": "unload_when_idle", "approval": None})


def test_an_eviction_waits_while_a_finishing_batch_still_owns_the_slot() -> None:
    """Review F4/M3: the arm-to-return window must neither unload nor corrupt the slot list."""

    backend = WarmBackend(report())
    service = warm_service(backend, policy(idle_grace_seconds=30.0))
    try:
        edit(service, "a")
        entry = service._warm[0]
        with service._lock:
            service._available_slots.remove(0)
        assert service._evict(0, entry, "idle") is False
        assert backend.events.count("unload") == 0 and service._warm[0] is entry
        with service._lock:
            service._available_slots.append(0)
        assert service._evict(0, entry, "idle") is True
        assert backend.events.count("unload") == 1 and 0 not in service._warm
        assert service._available_slots == [0]
    finally:
        service.close()


def test_a_stranded_warm_slot_is_unloaded_once_the_service_is_unhealthy() -> None:
    """Review F4: an unhealthy service never re-offers the slot; the child must still go."""

    backend = WarmBackend(report())
    service = warm_service(backend, policy(idle_grace_seconds=30.0))
    try:
        edit(service, "a")
        entry = service._warm[0]
        with service._lock:
            service._available_slots.remove(0)
            service._unhealthy = True
        assert service._evict(0, entry, "idle") is True
        assert backend.events.count("unload") == 1 and 0 not in service._warm
        assert service._available_slots == []
        assert residency(service)["evictions"] == {"stranded": 1}
    finally:
        service.close()


def test_the_monitor_backs_off_instead_of_spinning_on_a_deferred_eviction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review F4: a due entry whose slot is not back must not make the monitor busy-loop."""

    backend = WarmBackend(report())
    service = warm_service(backend, policy(idle_grace_seconds=0.1))
    attempts: list[bool] = []
    real_evict = service._evict

    def counting(slot: int, entry: Any, reason: str) -> bool:
        outcome = real_evict(slot, entry, reason)
        attempts.append(outcome)
        return outcome

    monkeypatch.setattr(service, "_evict", counting)
    try:
        with service._lock:
            service._available_slots.remove(0)
            service._warm[0] = _WarmSlot(1, time.monotonic() + 0.05, report())
            service._ensure_monitor()
        service._monitor_wake.set()
        time.sleep(0.5)
        assert attempts and not any(attempts)
        # Bounded retries (about one per back-off), never a spin.
        assert len(attempts) <= 20
        assert backend.events.count("unload") == 0
        with service._lock:
            service._available_slots.append(0)
        wait_for(lambda: backend.events.count("unload") == 1)
    finally:
        monkeypatch.undo()
        service.close()


def test_the_warm_monitor_is_a_daemon_thread() -> None:
    backend = WarmBackend(report())
    service = warm_service(backend, policy(idle_grace_seconds=30.0))
    try:
        edit(service, "a")
        assert service._monitor is not None and service._monitor.daemon
    finally:
        service.close()
