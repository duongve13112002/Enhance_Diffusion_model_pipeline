"""Execution warm pool over managed Qwen replicas (R3 POLICY 320(2), review F2).

The profile's ``execution`` residency block must change what the managed VLM does after its
last lease: stop at once (unload_when_idle) or stay loaded for the idle grace within the
approved budgets (warm_pool).
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import image_correction.qwen_service as service_module
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy
from image_correction.qwen_service import (
    QwenServerSupervisor,
    QwenSupervisorPool,
    managed_qwen_supervisor_pool,
)
from image_correction.resource_envelope import DeviceMemory, HostMemory, ResourceInventory
from image_correction.resources import ResourceState
from tests.config_factories import (
    make_execution_settings,
    managed_segmentation_settings,
    managed_vision_payload,
    verification_settings,
)
from tests.support.resource_profiles import resource_block
from tests.support.runtime_settings_dicts import required_service_keys
from tests.unit.test_qwen_service import vlm_selection_payload

GIB = 1 << 30
HOST_SET = (
    "schema_version: host-resources/1\nlease_directory: ./.tmp/leases\n"
    "gpus:\n- {id: 0, vram_total_bytes: 8589934592}\nmembers:\n"
    "- {profile: ./configs/a.yaml, kind: sam3, service_id: null}\n"
)
SHARING = {
    "mode": "host_lease",
    "lease_directory": "./.tmp/leases",
    "lease_timeout_seconds": 5.0,
    "host_service_set": "configs/hosts/h.yaml",
}
# B3: the VLM declares the same lease as ``gpu_lease`` (its ``share: time_shared`` is the mode).
LEASE = {key: value for key, value in SHARING.items() if key != "mode"}


def _vlm_resources(gpu_ids: tuple[int, ...], grace: float | None) -> dict[str, Any]:
    """``vision.resources``: ``unload: warm`` with the pool's idle grace, else on_drain."""

    return resource_block(
        gpu_ids,
        vram=3 * GIB,
        reserve=GIB,
        ram=4 * GIB,
        cpu_threads=2,
        cap="none",
        unload="on_drain" if grace is None else "warm",
        idle_timeout_seconds=None if grace is None else float(grace),
        release_proof="process_exit",
    )


def _ample_inventory(_timeout: float, include_gpus: bool) -> ResourceInventory:
    """Test double: room for every replica, so the ``cap: none`` sizing check admits it."""

    devices = tuple(DeviceMemory(gpu, 80 * GIB, 80 * GIB) for gpu in (0, 1))
    return ResourceInventory(HostMemory(64 * GIB, 64 * GIB), devices if include_gpus else ())


class _Process:
    """Owned-process double: ``terminate`` is the observable unload."""

    def __init__(self, stopped: threading.Event) -> None:
        self.return_code: int | None = None
        self._stopped = stopped
        self.pid = 4242

    def poll(self) -> int | None:
        return self.return_code

    def terminate(self) -> None:
        self.return_code = 0
        self._stopped.set()

    def wait(self, timeout: float) -> int:
        return 0

    def kill(self) -> None:
        self.return_code = -9


class _Host:
    def __init__(self) -> None:
        self.launches = 0
        self.stopped = threading.Event()
        self.peer: GpuLeaseManager | None = None

    def factory(self, command: tuple[str, ...], **_: object) -> _Process:
        self.launches += 1
        self.stopped = threading.Event()
        return _Process(self.stopped)


def _pool_block(**overrides: Any) -> dict[str, Any]:
    return {
        "approval_decision": "320",
        "profile_label": "qwen-warm-test",
        "max_resident_workers": 2,
        "ram_budget_bytes": 8 * GIB,
        "vram_budget_bytes": None,
        "cpu_threads_budget": 8,
        "shared_gpu_residency": "refuse",
        "contention_poll_seconds": None,
    } | overrides


def _footprint(**overrides: Any) -> dict[str, Any]:
    return {"ram_bytes": 2 * GIB, "vram_bytes": None, "cpu_threads": 2} | overrides


def _cpu(grace: float = 0.2, **pool: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """A CPU-only VLM under a warm pool: no GPU, so no host lease."""

    execution = {
        "resource_residency": "warm_pool",
        "idle_grace_seconds": grace,
        "allow_warm_pool": True,
        "warm_pool": _pool_block(**pool),
    }
    vision = {
        "server_gpu_layers": 0,
        "mmproj_offload": False,
        "resources": _vlm_resources((), grace),
        "gpu_lease": None,
        "warm_footprint": _footprint(),
    }
    return execution, vision


def _shared(grace: float = 30, **pool: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two CUDA replicas under a warm pool that shares the host lease with a SAM 3 peer."""

    execution = {
        "gpu_ids": (0, 1),
        "max_gpu_workers": 2,
        "resource_residency": "warm_pool",
        "idle_grace_seconds": grace,
        "allow_warm_pool": True,
        "warm_pool": _pool_block(
            **{
                "vram_budget_bytes": 8 * GIB,
                "shared_gpu_residency": "allow",
                "contention_poll_seconds": 0.02,
            }
            | pool
        ),
        "gpu_sharing": SHARING,
    }
    vision = {
        "resources": _vlm_resources((0, 1), grace),
        "gpu_lease": LEASE,
        "warm_footprint": _footprint(vram_bytes=3 * GIB),
    }
    return execution, vision


def _payload(execution: dict[str, Any], vision: dict[str, Any]) -> dict[str, Any]:
    return {
        "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
        "policy": {
            "allow_cloud": False,
            "allow_pose_change": False,
            "allow_layout_change": False,
            "allow_global_edit": False,
            "allow_partial_result": False,
            "change_kind_ceiling": (),
            "placement_approval": "review_required",
            "preservation_mode": "semantic",
            "require_same_size": True,
            "reference_asset_paste": False,
            "generated_region_reinsert": False,
        },
        "verification": verification_settings("model"),
        "profile": "qwen-warm-test",
        "segmentation": managed_segmentation_settings().model_dump(mode="python"),
        "vlm": vlm_selection_payload(),
        "vision": managed_vision_payload() | vision,
        "execution": make_execution_settings(**execution).model_dump(mode="python"),
    } | required_service_keys()


def _pool(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    host: _Host,
    execution: dict[str, Any],
    vision: dict[str, Any],
    readiness_probe: Any = None,
) -> QwenSupervisorPool:
    root = project_tmp / "root"
    (root / "configs" / "hosts").mkdir(parents=True, exist_ok=True)
    (root / "configs" / "hosts" / "h.yaml").write_text(HOST_SET, encoding="utf-8")
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_payload(execution, vision)), root
    )
    for component in ("vision_runtime_executable", "vision_gguf", "vision_mmproj"):
        path = resolved.component_paths[component]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    monkeypatch.setattr(service_module.platform, "system", lambda: "Windows")
    monkeypatch.setattr(QwenServerSupervisor, "_require_available_port", lambda self: None)
    return managed_qwen_supervisor_pool(
        resolved,
        process_factory=host.factory,  # type: ignore[arg-type]
        readiness_probe=readiness_probe or (lambda _url, _alias, _timeout: True),
        inventory_probe=_ample_inventory,
    )


def _off() -> tuple[dict[str, Any], dict[str, Any]]:
    _, vision = _cpu()
    vision = {key: vision[key] for key in vision if key != "warm_footprint"}
    return {}, vision | {"resources": _vlm_resources((), None)}


def test_a_warm_execution_profile_keeps_the_vlm_loaded_for_the_idle_grace(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = _Host()
    pool = _pool(project_tmp, monkeypatch, host, *_cpu())
    try:
        with pool.lease() as supervisor:
            assert supervisor.running
        # Non-default: the drained server is still loaded and a second lease reuses it.
        assert supervisor.running and not host.stopped.is_set()
        with pool.lease():
            pass
        assert host.launches == 1
        # The idle timer unloads it after the configured grace.
        assert host.stopped.wait(timeout=5)
        assert not supervisor.running
    finally:
        pool.stop()


def test_an_unload_profile_stops_the_vlm_at_the_last_lease(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = _Host()
    pool = _pool(project_tmp, monkeypatch, host, *_off())
    with pool.lease() as supervisor:
        assert supervisor.running
    assert not supervisor.running and host.stopped.is_set()
    pool.stop()


def test_closing_the_pool_stops_a_warm_replica_and_cancels_the_timer(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = _Host()
    pool = _pool(project_tmp, monkeypatch, host, *_cpu(grace=600))
    with pool.lease() as supervisor:
        pass
    assert supervisor.running
    pool.stop()
    assert host.stopped.is_set() and not supervisor.running
    pool.stop()


@pytest.fixture
def shared_pool(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> Callable[..., QwenSupervisorPool]:
    from image_correction import host_service_set
    from image_correction.config import GpuSharingSettings

    root = project_tmp / "root"
    (root / "configs" / "hosts").mkdir(parents=True, exist_ok=True)
    (root / "configs" / "hosts" / "h.yaml").write_text(HOST_SET, encoding="utf-8")
    monkeypatch.setattr(
        host_service_set,
        "_load_member_claim",
        lambda root, member: (GpuSharingSettings(**SHARING), frozenset({0}), None),
    )

    def create(
        host: _Host, grace: float = 30, readiness_probe: Any = None, **options: Any
    ) -> QwenSupervisorPool:
        host.peer = GpuLeaseManager(
            GpuLeasePolicy("host_lease", root / ".tmp" / "leases", 5.0, label="sam3"),
            participant=host_service_set.lease_participant_label(
                root, root / "configs/a.yaml", "sam3"
            ),
        )
        request.addfinalizer(host.peer.retract_protocol)
        host.peer.publish_protocol()
        pool = _pool(project_tmp, monkeypatch, host, *_shared(grace, **options), readiness_probe)
        request.addfinalizer(pool.stop)
        return pool

    return create


def test_the_resident_cap_keeps_only_the_approved_number_of_replicas(
    shared_pool: Callable[..., QwenSupervisorPool],
) -> None:
    host = _Host()
    pool = shared_pool(host, max_resident_workers=1)
    first, second = pool.supervisors
    try:
        assert pool._residency is not None
        with pool._residency.use("qwen-replica-0"), pool._residency.use("qwen-replica-1"):
            assert first.running and second.running
        # One replica stays warm; the other no longer fits the pool and stopped at once.
        assert [first.running, second.running].count(True) == 1
    finally:
        pool.stop()
    assert not first.running and not second.running


def test_the_pool_vram_budget_decides_whether_a_drained_replica_stays(
    shared_pool: Callable[..., QwenSupervisorPool],
) -> None:
    host = _Host()
    # Two replicas of 3 GiB VRAM do not fit a 4 GiB budget together: only one may stay warm.
    pool = shared_pool(host, vram_budget_bytes=4 * GIB)
    try:
        assert pool._residency is not None
        with pool._residency.use("qwen-replica-0"), pool._residency.use("qwen-replica-1"):
            pass
        assert [item.running for item in pool.supervisors].count(True) == 1
    finally:
        pool.stop()


def test_a_shared_pool_owns_the_host_lease_and_publishes_its_own_label(
    project_tmp: Path, shared_pool: Callable[..., QwenSupervisorPool]
) -> None:
    host = _Host()
    pool = shared_pool(host)
    directory = project_tmp / "root" / ".tmp" / "leases"
    try:
        assert host.peer is not None
        (peer_marker,) = directory.glob(f"protocol-v4-{host.peer.participant}.*")
        assert set(directory.glob("protocol-v4-*")) == {peer_marker}
        pool.start()
        # The pool publishes its own declaration while the replicas take no leases.
        assert all(item.gpu_lease_snapshot() is None for item in pool.supervisors)
        (pool_marker,) = directory.glob("protocol-v4-execution.*")
        assert set(directory.glob("protocol-v4-*")) == {peer_marker, pool_marker}
    finally:
        pool.stop()
    assert set(directory.glob("protocol-v4-*")) == {peer_marker}


@pytest.mark.parametrize(
    ("execution", "vision", "message"),
    [
        (
            _cpu()[0],
            {key: value for key, value in _cpu()[1].items() if key != "warm_footprint"},
            "requires vision.warm_footprint",
        ),
        (
            {},
            _off()[1] | {"warm_footprint": _footprint()},
            "requires execution.allow_warm_pool",
        ),
        # B3 (Q5): the VLM lifecycle and the execution pool describe one residency.
        (_cpu()[0], _off()[1], "unload is warm exactly when execution.allow_warm_pool"),
        ({}, _off()[1] | {"resources": _vlm_resources((), 0.2)}, "unload is warm exactly"),
        (
            _cpu(grace=0.2)[0],
            _cpu(grace=0.3)[1],
            "idle_timeout_seconds must equal execution.idle_grace_seconds",
        ),
        (
            _cpu()[0],
            _cpu()[1] | {"warm_footprint": _footprint(ram_bytes=9 * GIB)},
            "exceeds the execution warm pool budgets",
        ),
        (
            _cpu()[0],
            _cpu()[1] | {"warm_footprint": _footprint(vram_bytes=GIB)},
            "both set or both null",
        ),
        (
            _shared()[0],
            _shared()[1] | {"gpu_lease": LEASE | {"lease_timeout_seconds": 9.0}},
            "execution.gpu_sharing must equal vision.gpu_sharing",
        ),
    ],
)
def test_an_unusable_execution_warm_pool_is_refused_at_load(
    execution: dict[str, Any], vision: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError) as error:
        RuntimeSettings.model_validate(_payload(execution, vision))
    assert message in str(error.value)


def test_a_warm_pool_without_a_managed_vlm_is_refused_at_load() -> None:
    import yaml

    root = Path(__file__).resolve().parents[2]
    profile = yaml.safe_load((root / "configs/external-qwen.example.yaml").read_text("utf-8"))
    assert profile["vision"]["deployment_mode"] == "external"
    profile["execution"] |= _cpu()[0]
    with pytest.raises(ValidationError) as error:
        RuntimeSettings.model_validate(profile)
    assert "needs a managed_local vision profile" in str(error.value)


def test_a_stopped_unpooled_vlm_withdraws_its_lease_protocol_declaration(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unpooled VLM withdraws its listener declaration on stop."""

    host = _Host()
    execution, vision = _shared()
    execution = {
        "gpu_ids": execution["gpu_ids"],
        "max_gpu_workers": 2,
    }
    vision = {**vision, "resources": _vlm_resources((0, 1), None), "warm_footprint": None}
    pool = _pool(project_tmp, monkeypatch, host, execution, vision)
    directory = project_tmp / "root" / ".tmp" / "leases"
    try:
        assert not tuple(directory.glob("protocol-v4-vlm.*"))
        pool.start()
        (marker,) = directory.glob("protocol-v4-vlm.*")
    finally:
        pool.stop()
    assert not marker.exists()


def test_the_pool_cpu_budget_decides_whether_a_drained_replica_stays(
    shared_pool: Callable[..., QwenSupervisorPool],
) -> None:
    host = _Host()
    # Two replicas of 2 threads do not fit a 3-thread budget together: only one stays warm.
    pool = shared_pool(host, cpu_threads_budget=3)
    try:
        assert pool._residency is not None
        with pool._residency.use("qwen-replica-0"), pool._residency.use("qwen-replica-1"):
            pass
        assert [item.running for item in pool.supervisors].count(True) == 1
    finally:
        pool.stop()


class _LateReapProcess:
    """Popen double (review N1): ignores ``terminate``; ``kill`` is asynchronous and only a
    ``wait`` reaps the child, so a zero stop budget leaves it unreaped."""

    def __init__(self, stopped: threading.Event) -> None:
        self.return_code: int | None = None
        self.killed = False
        self.pid = 4243
        self._stopped = stopped

    def poll(self) -> int | None:
        return self.return_code

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float) -> int:
        if not self.killed:
            raise subprocess.TimeoutExpired("double", timeout)
        self.return_code = -9
        self._stopped.set()
        return -9


class _LateHost(_Host):
    def factory(  # type: ignore[override]
        self, command: tuple[str, ...], **_: object
    ) -> _LateReapProcess:
        self.launches += 1
        self.stopped = threading.Event()
        return _LateReapProcess(self.stopped)


def _in_thread(function: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    outcome: dict[str, Any] = {}

    def run() -> None:
        try:
            outcome["value"] = function()
        except BaseException as error:
            outcome["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, outcome


def _wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    limit = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < limit, "condition not reached"
        time.sleep(0.005)


def _peer(project_tmp: Path) -> GpuLeaseManager:
    leases = project_tmp / "root" / ".tmp" / "leases"
    return GpuLeaseManager(GpuLeasePolicy("host_lease", leases, 5.0, label="sam3"))


def _replica_state(pool: QwenSupervisorPool, index: int = 0) -> ResourceState:
    assert pool._residency is not None
    return pool._residency.snapshot()[f"qwen-replica-{index}"][0]


def _lease(supervisor: QwenServerSupervisor, cancel: threading.Event | None = None) -> None:
    with supervisor.lease(deadline=time.monotonic() + 30, cancel_event=cancel):
        pass


def test_an_idle_stop_after_the_request_deadline_uses_the_configured_budget(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review N1: the idle stop runs after the request's shutdown deadline has passed."""

    host = _LateHost()
    pool = _pool(project_tmp, monkeypatch, host, *_cpu(grace=0.2))
    supervisor = pool.supervisors[0]
    try:
        now = time.monotonic()
        with pool.lease(deadline=now + 5, shutdown_deadline=now + 0.05):
            pass
        assert supervisor.running
        assert host.stopped.wait(5)
        _wait_for(lambda: _replica_state(pool) is ResourceState.STOPPED)
        assert not supervisor.running
        with pool.lease():
            pass
        assert host.launches == 2
    finally:
        pool.stop()


def test_a_shared_idle_stop_after_the_request_deadline_releases_the_host_lease(
    project_tmp: Path, shared_pool: Callable[..., QwenSupervisorPool]
) -> None:
    host = _LateHost()
    pool = shared_pool(host, grace=0.2)
    try:
        now = time.monotonic()
        with pool.lease(deadline=now + 5, shutdown_deadline=now + 0.05):
            pass
        assert host.stopped.wait(5)
        _wait_for(lambda: _replica_state(pool) is ResourceState.STOPPED)
        # A SAM 3 peer gets the GPUs at once: the pool no longer holds the host lease.
        _peer(project_tmp).acquire((0, 1), deadline=time.monotonic() + 0.5).release()
    finally:
        pool.stop()


def test_stopping_a_shared_pool_releases_its_host_lease_and_withdraws_its_label(
    project_tmp: Path, shared_pool: Callable[..., QwenSupervisorPool]
) -> None:
    """Review test gap (mutant MA): ``stop`` must close the manager, not only the replicas."""

    pool = shared_pool(_Host())
    residency = pool._residency
    assert residency is not None
    directory = project_tmp / "root" / ".tmp" / "leases"
    try:
        assert not tuple(directory.glob("protocol-v4-execution.*"))
        with pool.lease() as supervisor:
            (marker,) = directory.glob("protocol-v4-execution.*")
        assert supervisor.running and residency._gpu_lease is not None and marker.exists()
    finally:
        pool.stop()
    assert residency._gpu_lease is None and not marker.exists() and not supervisor.running
    _peer(project_tmp).acquire((0, 1), deadline=time.monotonic() + 0.5).release()


def test_a_waiting_lease_is_bounded_by_its_own_cancel_signal_not_the_starters(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review N2: two cold leases of one replica never share start arguments."""

    ready = threading.Event()
    host = _Host()
    pool = _pool(project_tmp, monkeypatch, host, *_cpu(grace=600), lambda *_: ready.is_set())
    supervisor = pool.supervisors[0]
    first_cancel, second_cancel = threading.Event(), threading.Event()
    try:
        first, first_out = _in_thread(lambda: _lease(supervisor, first_cancel))
        _wait_for(lambda: host.launches == 1)
        second, second_out = _in_thread(lambda: _lease(supervisor, second_cancel))
        time.sleep(0.05)
        second_cancel.set()
        second.join(2)
        assert not second.is_alive()
        assert "startup was cancelled" in str(second_out["error"])
        # The starter keeps its own cancel signal and finishes once the server is ready.
        assert first.is_alive()
        ready.set()
        first.join(5)
        assert "error" not in first_out and host.launches == 1 and supervisor.running
    finally:
        ready.set()
        pool.stop()


def test_a_waiting_lease_starts_with_its_own_arguments_after_the_starter_is_cancelled(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = threading.Event()
    host = _Host()
    pool = _pool(project_tmp, monkeypatch, host, *_cpu(grace=600), lambda *_: ready.is_set())
    supervisor = pool.supervisors[0]
    first_cancel = threading.Event()
    try:
        first, first_out = _in_thread(lambda: _lease(supervisor, first_cancel))
        _wait_for(lambda: host.launches == 1)
        second, second_out = _in_thread(lambda: _lease(supervisor, threading.Event()))
        time.sleep(0.05)
        first_cancel.set()
        first.join(5)
        assert "startup was cancelled" in str(first_out["error"])
        ready.set()
        second.join(5)
        assert "error" not in second_out and host.launches == 2 and supervisor.running
    finally:
        ready.set()
        pool.stop()


def test_a_warm_replica_serves_while_another_replica_starts(
    shared_pool: Callable[..., QwenSupervisorPool],
) -> None:
    """Review N2: a replica start no longer holds the manager lock."""

    gates: dict[str, threading.Event] = {}
    host = _Host()
    pool = shared_pool(
        host,
        readiness_probe=lambda url, _alias, _timeout: gates[url].is_set(),
    )
    first, second = pool.supervisors
    gates[first.base_url] = threading.Event()
    gates[second.base_url] = threading.Event()
    gates[first.base_url].set()
    try:
        _lease(first)
        assert first.running
        starting, started = _in_thread(lambda: _lease(second))
        _wait_for(lambda: host.launches == 2)
        serving, served = _in_thread(lambda: _lease(first))
        serving.join(2)
        assert not serving.is_alive() and "error" not in served
        assert starting.is_alive() and _replica_state(pool, 1) is ResourceState.STARTING
        gates[second.base_url].set()
        starting.join(5)
        assert "error" not in started
    finally:
        for gate in gates.values():
            gate.set()
        pool.stop()


def test_a_warm_pool_needs_an_explicit_shutdown_budget() -> None:
    """The pooled stop budget is a profile value: the vision block refuses an implicit key."""

    payload = _payload(*_cpu())
    del payload["vision"]["shutdown_timeout_seconds"]
    with pytest.raises(ValidationError) as error:
        RuntimeSettings.model_validate(payload)
    assert "vision profile must declare every setting explicitly" in str(error.value)


def test_a_non_default_shutdown_budget_bounds_every_pooled_stop(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    execution, vision = _cpu()
    pool = _pool(
        project_tmp, monkeypatch, _Host(), execution, vision | {"shutdown_timeout_seconds": 3.0}
    )
    try:
        assert pool.maximum_stop_seconds == 6.0
    finally:
        pool.stop()
