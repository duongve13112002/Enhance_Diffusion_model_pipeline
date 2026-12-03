"""Warm-pool state machine of the managed SAM 3 service (R3 POLICY (b), decision 320).

The adapters are labelled doubles that expose the same warm capabilities as
``Sam3ProcessAdapter`` (a residency report and process-exit release); the real child
process is covered in ``test_sam3_process.py``.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_sam3_service import FakeAdapter, config, response, work_item

import image_correction.sam3_service as service_module
from image_correction.concurrency import ServiceBusyError
from image_correction.config import resolve_runtime_settings
from image_correction.gpu_lease import (
    WARM_REFUSED_LEGACY_DECLARATION,
    GpuLeaseManager,
    GpuLeasePolicy,
    SlotGpuLeases,
)
from image_correction.sam3_contracts import SamResponse, SamWorkItem
from image_correction.sam3_service import (
    Sam3ManagedService,
    Sam3WarmPolicy,
    _WarmSlot,
    sam3_service_config_from_settings,
)
from image_correction.sam3_worker_protocol import WorkerResidencyReport
from tests.config_factories import (
    make_runtime_settings,
    managed_segmentation_settings,
    verification_settings,
)
from tests.unit.test_warm_pool_config import _pool

GRACE = 0.4
MIB = 1024 * 1024


class WarmAdapter(FakeAdapter):
    """Process-backed double: warm-capable, reports a configurable residency."""

    releases_memory_by_process_exit = True

    def __init__(self, *, report: WorkerResidencyReport | None, fail_on: int | None = None) -> None:
        super().__init__()
        self.report = report
        self.fail_on = fail_on
        self.events: list[str] = []
        self.on_unload: Callable[[], None] | None = None
        self.hold: threading.Event | None = None
        self.entered = threading.Event()

    def residency_report(self) -> WorkerResidencyReport | None:
        return self.report

    def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
        self.events.append("batch")
        self.entered.set()
        if self.hold is not None:
            assert self.hold.wait(timeout=10)
        if self.fail_on is not None and len(self.events) == self.fail_on:
            raise RuntimeError("synthetic failure")
        self.loaded = True
        return tuple(response(item) for item in items)

    def unload(self) -> None:
        if self.on_unload is not None:
            self.on_unload()
        self.events.append("unload")
        super().unload()


def policy(**overrides: Any) -> Sam3WarmPolicy:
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
        "profile_label": "sam3-test",
        "peer_labels": (),
    }
    values.update(overrides)
    return Sam3WarmPolicy(**values)


def report(rss: int = 100 * MIB, reserved: int | None = None) -> WorkerResidencyReport:
    cuda = (None, None, None) if reserved is None else (reserved, 1, 2)
    return WorkerResidencyReport(rss, *cuda)


def warm_service(
    adapter: FakeAdapter, warm: Sam3WarmPolicy, workers: int = 1
) -> Sam3ManagedService:
    return Sam3ManagedService(
        replace(config(), warm=warm, worker_count=workers), lambda _slot: adapter
    )


def wait_for(predicate: Callable[[], bool], seconds: float = 8.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached")


def residency(service: Sam3ManagedService) -> dict[str, Any]:
    return service._residency_snapshot()


def test_a_drained_worker_stays_resident_is_reused_and_unloads_after_the_grace() -> None:
    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy())
    try:
        service.segment(work_item(1))
        assert adapter.unloads == 0 and residency(service)["warm_slots"] == [0]
        service.segment(work_item(2))
        assert adapter.unloads == 0 and adapter.events == ["batch", "batch"]
        wait_for(lambda: adapter.unloads == 1)
        assert residency(service)["evictions"] == {"idle": 1}
        assert residency(service)["warm_slots"] == []
        service.segment(work_item(3))
        assert adapter.events.count("batch") == 3
    finally:
        service.close()
    assert adapter.unloads == 2


def test_the_grace_restarts_with_every_batch() -> None:
    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy(idle_grace_seconds=1.0))
    try:
        started = time.monotonic()
        service.segment(work_item(1))
        time.sleep(0.6)
        service.segment(work_item(2))
        wait_for(lambda: adapter.unloads == 1)
        # Unloaded one grace after the *second* batch, not the first.
        assert time.monotonic() - started >= 1.55
    finally:
        service.close()


def test_a_stale_idle_deadline_never_unloads_a_worker_that_took_a_new_batch() -> None:
    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy(idle_grace_seconds=30.0))
    try:
        service.segment(work_item(1))
        stale = service._warm[0]
        adapter.hold = threading.Event()
        adapter.entered.clear()
        caller = threading.Thread(target=lambda: service.segment(work_item(2)))
        caller.start()
        assert adapter.entered.wait(timeout=5)
        # BUSY: the idle monitor's decision made on the old entry must be a no-op.
        service._evict(0, stale, "idle")
        assert adapter.unloads == 0
        adapter.hold.set()
        caller.join(timeout=10)
        service._evict(0, stale, "idle")
        assert adapter.unloads == 0 and service._warm[0] is not stale
    finally:
        service.close()


def test_close_stops_the_monitor_and_unloads_a_warm_worker() -> None:
    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy(idle_grace_seconds=300.0))
    service.segment(work_item(1))
    monitor = service._monitor
    assert monitor is not None and monitor.is_alive()
    service.close()
    assert not monitor.is_alive()
    assert adapter.unloads == 1 and service._warm == {}
    assert not any(t.name == "sam3-warm-monitor" for t in threading.enumerate())


@pytest.mark.parametrize("failing_batch", [1, 2])
def test_a_failed_batch_unloads_immediately_even_on_a_warm_worker(failing_batch: int) -> None:
    adapter = WarmAdapter(report=report(), fail_on=failing_batch)
    service = warm_service(adapter, policy(idle_grace_seconds=300.0))
    try:
        if failing_batch == 2:
            service.segment(work_item(1))
            assert residency(service)["warm_slots"] == [0]
        with pytest.raises(RuntimeError, match="synthetic"):
            service.segment(work_item(2))
        assert adapter.unloads == 1 and residency(service)["warm_slots"] == []
    finally:
        service.close()


@pytest.mark.parametrize(
    ("rss_report", "overrides"),
    [
        (report(rss=600 * MIB), {}),
        (None, {}),
        (report(reserved=10), {}),
        (report(reserved=None), {"vram_budget_bytes": 1024}),
        (report(reserved=2048), {"vram_budget_bytes": 1024}),
    ],
)
def test_a_report_that_is_over_budget_or_missing_is_refused_and_unloaded(
    rss_report: WorkerResidencyReport | None, overrides: dict[str, Any]
) -> None:
    adapter = WarmAdapter(report=rss_report)
    service = warm_service(adapter, policy(**overrides))
    try:
        service.segment(work_item(1))
        assert adapter.unloads == 1 and residency(service)["warm_slots"] == []
        assert residency(service)["refusals"] == {"warm_refused_budget": 1}
    finally:
        service.close()


def test_an_in_process_adapter_cannot_prove_a_release_and_is_never_warm() -> None:
    adapter = FakeAdapter()
    service = Sam3ManagedService(replace(config(), warm=policy()), lambda _slot: adapter)
    try:
        service.segment(work_item(1))
        assert adapter.unloads == 1
        assert residency(service)["refusals"] == {"warm_refused_release_proof": 1}
    finally:
        service.close()


def test_the_pool_budget_sums_the_reports_of_every_resident_worker() -> None:
    service = warm_service(
        WarmAdapter(report=report()),
        policy(max_resident_workers=2, ram_budget_bytes=250 * MIB, cpu_threads_budget=2),
        workers=2,
    )
    try:
        service._warm[1] = _WarmSlot(1, time.monotonic() + 60, report(rss=100 * MIB))
        assert service._warm_refusal(0, report(rss=100 * MIB), release_proof=True) is None
        assert (
            service._warm_refusal(0, report(rss=200 * MIB), release_proof=True)
            == "warm_refused_budget"
        )
        # A third resident worker exceeds the pool size and the CPU-thread budget.
        service._warm[2] = _WarmSlot(2, time.monotonic() + 60, report(rss=1))
        assert service._warm_refusal(0, report(rss=1), release_proof=True) == "warm_refused_budget"
    finally:
        service._warm.clear()
        service.close()


def test_a_failing_monitor_makes_the_service_unhealthy_and_unloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy())

    def broken(*_: object) -> None:
        raise RuntimeError("monitor defect")

    monkeypatch.setattr(service, "_evict", broken)
    try:
        service.segment(work_item(1))
        wait_for(lambda: adapter.unloads == 1)
        assert service.lifecycle_snapshot()["healthy"] is False
        with pytest.raises(ServiceBusyError):
            service.segment(work_item(2))
    finally:
        monkeypatch.undo()
        service.close()


class _Leases:
    def __init__(self, directory: Path, gpu: int = 6) -> None:
        self.directory = directory
        self.service = GpuLeaseManager(GpuLeasePolicy("host_lease", directory, 5.0, label="sam3"))
        self.peer = GpuLeaseManager(GpuLeasePolicy("host_lease", directory, 5.0, label="editor"))
        self.slots = SlotGpuLeases(self.service, {0: (gpu,)})
        self.gpu = gpu


def shared_service(adapter: WarmAdapter, leases: _Leases, **overrides: Any) -> Sam3ManagedService:
    values: dict[str, Any] = {
        "shared_gpu_residency": "allow",
        "contention_poll_seconds": 0.05,
        "peer_labels": ("editor",),
        "idle_grace_seconds": 60.0,
    }
    values.update(overrides)
    service = warm_service(adapter, policy(**values))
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


def test_an_idle_warm_worker_yields_the_gpu_to_a_waiting_peer(declared_peer: _Leases) -> None:
    leases = declared_peer
    adapter = WarmAdapter(report=report())
    held_at_unload: list[list[int]] = []
    adapter.on_unload = lambda: held_at_unload.append(leases.service.snapshot()["held_gpu_ids"])
    service = shared_service(adapter, leases)
    try:
        service.segment(work_item(1))
        assert residency(service)["warm_slots"] == [0]
        assert leases.service.snapshot()["held_gpu_ids"] == [6]
        thread, acquired, errors = start_peer(leases)
        thread.join(timeout=10)
        assert acquired and not errors
        # The worker process exited (unload) while the lease was still held, then released.
        assert held_at_unload == [[6]]
        assert residency(service)["evictions"] == {"contention": 1}
        assert leases.service.snapshot()["held_gpu_ids"] == []
        service.segment(work_item(2))
        assert adapter.events.count("batch") == 2
    finally:
        service.close()


def test_a_busy_worker_never_yields_mid_batch_and_does_not_stay_warm_after(
    declared_peer: _Leases,
) -> None:
    leases = declared_peer
    adapter = WarmAdapter(report=report())
    adapter.hold = threading.Event()
    service = shared_service(adapter, leases)
    try:
        caller = threading.Thread(target=lambda: service.segment(work_item(1)))
        caller.start()
        assert adapter.entered.wait(timeout=5)
        thread, acquired, _ = start_peer(leases)
        time.sleep(0.4)
        assert adapter.unloads == 0 and not acquired
        adapter.hold.set()
        caller.join(timeout=10)
        thread.join(timeout=10)
        assert acquired
        assert residency(service)["refusals"] == {"warm_refused_contention": 1}
        assert adapter.unloads == 1
    finally:
        service.close()


def test_a_dead_waiters_marker_is_not_contention(project_tmp: Path, declared_peer: _Leases) -> None:
    leases = declared_peer
    GpuLeaseManager(GpuLeasePolicy("host_lease", project_tmp, 1.0, label="editor"))._marker_path(
        6
    ).touch()
    adapter = WarmAdapter(report=report())
    service = shared_service(adapter, leases)
    try:
        service.segment(work_item(1))
        time.sleep(0.3)
        assert residency(service)["warm_slots"] == [0] and adapter.unloads == 0
    finally:
        service.close()
    assert adapter.unloads == 1


def test_a_peer_without_the_lease_protocol_keeps_the_gpu_cold(project_tmp: Path) -> None:
    leases = _Leases(project_tmp)
    legacy = project_tmp / "protocol-editor"
    legacy.write_bytes(b"gpu-lease/1\n")
    adapter = WarmAdapter(report=report())
    service = shared_service(adapter, leases)
    try:
        service.segment(work_item(1))
        assert adapter.unloads == 1
        assert residency(service)["refusals"] == {WARM_REFUSED_LEGACY_DECLARATION: 1}
        assert legacy.read_bytes() == b"gpu-lease/1\n"
        assert leases.service.snapshot()["held_gpu_ids"] == []
    finally:
        service.close()


@pytest.mark.parametrize("peer_labels", [None])
def test_an_unknown_peer_set_keeps_a_shared_gpu_cold(
    project_tmp: Path, peer_labels: tuple[str, ...] | None
) -> None:
    leases = _Leases(project_tmp)
    adapter = WarmAdapter(report=report())
    service = shared_service(adapter, leases, peer_labels=peer_labels)
    try:
        service.segment(work_item(1))
        assert residency(service)["refusals"] == {"warm_refused_peer_protocol": 1}
    finally:
        service.close()


def test_allow_without_an_attached_lease_is_never_warm() -> None:
    adapter = WarmAdapter(report=report())
    service = warm_service(
        adapter, policy(shared_gpu_residency="allow", contention_poll_seconds=0.05)
    )
    try:
        service.segment(work_item(1))
        assert residency(service)["refusals"] == {"warm_refused_peer_protocol": 1}
    finally:
        service.close()


def test_refuse_with_a_shared_lease_is_never_warm(project_tmp: Path) -> None:
    leases = _Leases(project_tmp)
    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy())
    service.attach_gpu_leases(leases.slots)
    try:
        service.segment(work_item(1))
        assert residency(service)["refusals"] == {"warm_refused_shared_gpu": 1}
        assert leases.service.snapshot()["held_gpu_ids"] == []
    finally:
        service.close()


def test_close_with_a_waiting_peer_releases_the_lease_after_the_unload(
    declared_peer: _Leases,
) -> None:
    leases = declared_peer
    adapter = WarmAdapter(report=report())
    service = shared_service(adapter, leases, contention_poll_seconds=30.0)
    service.segment(work_item(1))
    thread, acquired, _ = start_peer(leases)
    service.close()
    thread.join(timeout=10)
    assert acquired and adapter.unloads == 1


def test_the_unload_is_the_default_choice_and_reports_its_residency() -> None:
    adapter = FakeAdapter()
    service = Sam3ManagedService(config(), lambda _slot: adapter)
    try:
        service.segment(work_item(1))
        assert adapter.unloads == 1
        assert service.lifecycle_snapshot()["residency"] == {
            "mode": "unload_when_idle",
            "approval": None,
            "warm_slots": [],
            "refusals": {},
            "evictions": {},
        }
    finally:
        service.close()


@pytest.mark.parametrize(
    "overrides",
    [
        {"idle_grace_seconds": 0.0},
        {"idle_grace_seconds": float("nan")},
        {"idle_grace_seconds": 5},
        {"max_resident_workers": 0},
        {"ram_budget_bytes": True},
        {"vram_budget_bytes": 0},
        {"cpu_threads_budget": 0},
        {"shared_gpu_residency": "maybe"},
        {"shared_gpu_residency": "allow"},
        {"contention_poll_seconds": 1.0},
        {"worker_cpu_threads": 3},
    ],
)
def test_the_service_warm_policy_validates_every_value(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        policy(**overrides)


def test_a_pool_larger_than_the_workers_is_refused() -> None:
    with pytest.raises(ValueError, match="exceeds the configured workers"):
        replace(config(), warm=policy(max_resident_workers=2))


@given(
    rss=st.integers(min_value=1, max_value=4 * 1024 * MIB),
    budget=st.integers(min_value=1, max_value=4 * 1024 * MIB),
    peers=st.lists(st.integers(min_value=1, max_value=MIB), max_size=1),
)
def test_a_worker_is_warm_exactly_when_its_pool_fits_the_ram_budget(
    rss: int, budget: int, peers: list[int]
) -> None:
    """Invariant: warm iff the summed resident reports fit every configured budget."""

    service = warm_service(
        WarmAdapter(report=None),
        policy(max_resident_workers=2, ram_budget_bytes=budget, cpu_threads_budget=2),
        workers=2,
    )
    try:
        for value in peers:
            service._warm[1] = _WarmSlot(1, time.monotonic() + 60, report(rss=value))
        refusal = service._warm_refusal(0, report(rss=rss), release_proof=True)
        assert (refusal is None) == (rss + sum(peers) <= budget)
    finally:
        service._warm.clear()
        service.close()


def _warm_settings(**overrides: Any) -> Any:
    payload = managed_segmentation_settings().model_dump(mode="python")

    # B3: residency is ``resources.lifecycle`` (warm plus its idle timeout).
    payload["resources"]["lifecycle"] = {
        "unload": "warm",
        "idle_timeout_seconds": 600.0,
        "release_proof": "process_exit",
    }
    payload["warm_pool"] = _pool()
    payload.update(overrides)
    return type(managed_segmentation_settings())(**payload)


def _resolved(project_tmp: Path, segmentation: Any) -> Any:
    root = project_tmp / "warm-root"
    root.mkdir(exist_ok=True)
    return resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="warm-sam3",
            segmentation=segmentation,
        ),
        root,
    )


def test_the_profile_values_reach_the_service_policy(project_tmp: Path) -> None:

    pool = _pool(approval_decision="320b", profile_label="ops.warm-2")
    resolved = _resolved(project_tmp, _warm_settings(warm_pool=pool))
    warm = sam3_service_config_from_settings(resolved).warm
    assert warm is not None
    assert warm.idle_grace_seconds == 600.0
    assert warm.ram_budget_bytes == 8_589_934_592
    assert warm.vram_budget_bytes == 6_442_450_944
    assert warm.shared_gpu_residency == "allow" and warm.contention_poll_seconds == 1.0
    # No declared host service set: the peers are unknown, so a shared GPU is never warm.
    assert warm.peer_labels is None
    # The approval the profile names is what the residency status reports (decision 369).
    service = Sam3ManagedService(replace(config(), warm=warm), lambda _slot: FakeAdapter())
    try:
        assert service.lifecycle_snapshot()["residency"]["approval"] == {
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


def test_the_committed_choice_has_no_warm_policy(project_tmp: Path) -> None:
    resolved = _resolved(project_tmp, managed_segmentation_settings())
    assert sam3_service_config_from_settings(resolved).warm is None


def test_peer_labels_come_from_the_other_members_of_the_host_service_set(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from image_correction import host_service_set

    root = project_tmp / "warm-root"
    hosts = root / "configs" / "hosts"
    hosts.mkdir(parents=True)
    (hosts / "h.yaml").write_text(
        "schema_version: host-resources/1\nlease_directory: ./.tmp/gpu-leases\n"
        "gpus:\n- {id: 0, vram_total_bytes: 8589934592}\nmembers:\n"
        "- {profile: ./configs/a.yaml, kind: sam3, service_id: null}\n"
        "- {profile: ./configs/b.yaml, kind: editor, service_id: sdxl}\n"
        "- {profile: ./configs/c.yaml, kind: vlm, service_id: null}\n",
        encoding="utf-8",
    )
    lease = managed_segmentation_settings().gpu_lease
    assert lease is not None
    settings = _warm_settings(
        gpu_lease={
            **lease.model_dump(mode="python"),
            "host_service_set": "configs/hosts/h.yaml",
        }
    )
    resolved = replace(_resolved(project_tmp, settings), config_path=root / "configs/a.yaml")
    sharing = settings.gpu_sharing
    assert sharing is not None
    monkeypatch.setattr(
        host_service_set,
        "_load_member_claim",
        lambda _root, _member: (sharing, frozenset({0}), None),
    )
    warm = sam3_service_config_from_settings(resolved).warm
    editor = host_service_set.lease_participant_label(
        root, root / "configs/b.yaml", "editor", "sdxl"
    )
    vlm = host_service_set.lease_participant_label(root, root / "configs/c.yaml", "vlm")
    assert warm is not None and warm.peer_labels == tuple(sorted((editor, vlm)))


def test_the_factory_runs_a_persistent_worker_only_for_a_warm_profile(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []

    class Capture:
        def __init__(self, process_config: Any) -> None:
            seen.append(process_config.persistent)

        def unload(self) -> None:
            return None

    monkeypatch.setattr(service_module, "Sam3ProcessAdapter", Capture)
    monkeypatch.setattr(
        service_module,
        "verify_sam3_snapshot",
        lambda _: project_tmp / "warm-root" / "models" / "sam3",
    )
    for segmentation in (managed_segmentation_settings(), _warm_settings()):
        service = service_module.sam3_service_from_settings(_resolved(project_tmp, segmentation))
        service._adapter_factory(0)
        service.close()
    assert seen == [False, True]


def test_the_marker_directory_is_empty_after_a_warm_service_closes(
    project_tmp: Path, declared_peer: _Leases
) -> None:
    leases = declared_peer
    adapter = WarmAdapter(report=report())
    service = shared_service(adapter, leases)
    service.segment(work_item(1))
    service.close()
    assert not [
        name for name in os.listdir(project_tmp) if ".want-" in name or name.endswith(".tmp")
    ]


def test_an_eviction_waits_while_a_finishing_batch_still_owns_the_slot() -> None:
    """Review F4/M3: the arm-to-return window must neither unload nor corrupt the slot list."""

    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy(idle_grace_seconds=30.0))
    try:
        service.segment(work_item(1))
        entry = service._warm[0]
        with service._lifecycle_lock:
            service._available_slots.remove(0)
        assert service._evict(0, entry, "idle") is False
        assert adapter.unloads == 0 and service._warm[0] is entry
        with service._lifecycle_lock:
            service._available_slots.append(0)
        assert service._evict(0, entry, "idle") is True
        assert adapter.unloads == 1 and 0 not in service._warm
        assert service._available_slots == [0]
    finally:
        service.close()


def test_a_stranded_warm_slot_is_unloaded_once_the_service_is_unhealthy() -> None:
    """Review F4: an unhealthy service never re-offers the slot; the worker must still go."""

    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy(idle_grace_seconds=30.0))
    try:
        service.segment(work_item(1))
        entry = service._warm[0]
        with service._lifecycle_lock:
            service._available_slots.remove(0)
            service._unhealthy = True
        assert service._evict(0, entry, "idle") is True
        assert adapter.unloads == 1 and 0 not in service._warm
        assert service._available_slots == []
        assert residency(service)["evictions"] == {"stranded": 1}
    finally:
        service.close()


def test_the_monitor_backs_off_instead_of_spinning_on_a_deferred_eviction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review F4: a due entry whose slot is not back must not make the monitor busy-loop."""

    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy(idle_grace_seconds=0.1))
    attempts: list[bool] = []
    real_evict = service._evict

    def counting(slot: int, entry: Any, reason: str) -> bool:
        outcome = real_evict(slot, entry, reason)
        attempts.append(outcome)
        return outcome

    monkeypatch.setattr(service, "_evict", counting)
    try:
        with service._lifecycle_lock:
            service._available_slots.remove(0)
            service._warm[0] = _WarmSlot(1, time.monotonic() + 0.05, report())
            service._ensure_monitor()
        service._monitor_wake.set()
        time.sleep(0.5)
        assert attempts and not any(attempts)
        # Bounded retries (about one per back-off), never a spin.
        assert len(attempts) <= 20
        assert adapter.unloads == 0
        with service._lifecycle_lock:
            service._available_slots.append(0)
        wait_for(lambda: adapter.unloads == 1 or 0 not in service._warm)
    finally:
        monkeypatch.undo()
        service.close()


def test_the_warm_monitor_is_a_daemon_thread() -> None:
    adapter = WarmAdapter(report=report())
    service = warm_service(adapter, policy(idle_grace_seconds=30.0))
    try:
        service.segment(work_item(1))
        assert service._monitor is not None and service._monitor.daemon
    finally:
        service.close()
