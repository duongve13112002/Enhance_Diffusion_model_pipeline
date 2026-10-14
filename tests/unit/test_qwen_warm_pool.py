"""Execution warm pool over managed Qwen replicas (R3 POLICY 320(2), review F2).

The profile's ``execution`` residency block must change what the managed VLM does after its
last lease: stop at once (unload_when_idle) or stay loaded for the idle grace within the
approved budgets (warm_pool).
"""

from __future__ import annotations

import threading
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
from tests.config_factories import (
    make_execution_settings,
    managed_segmentation_settings,
    managed_vision_payload,
    verification_settings,
)
from tests.unit.test_qwen_service import vlm_selection_payload

GIB = 1 << 30
HOST_SET = (
    "schema_version: '0.1'\nhost_id: h\nlease_directory: ./.tmp/leases\nmembers:\n"
    "- {profile: ./configs/a.yaml, kind: sam3, service_id: null}\n"
)
SHARING = {
    "mode": "host_lease",
    "lease_directory": "./.tmp/leases",
    "lease_timeout_seconds": 5.0,
    "host_service_set": "configs/hosts/h.yaml",
}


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
        "placement": "cpu",
        "server_gpu_layers": 0,
        "server_device": None,
        "server_gpu_devices": (),
        "mmproj_offload": False,
        "gpu_sharing": None,
        "warm_footprint": _footprint(),
    }
    return execution, vision


def _shared(**pool: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two CUDA replicas under a warm pool that shares the host lease with a SAM 3 peer."""

    execution = {
        "gpu_ids": (0, 1),
        "gpu_count": 2,
        "max_gpu_workers": 2,
        "resource_residency": "warm_pool",
        "idle_grace_seconds": 30,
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
        "server_gpu_devices": ("CUDA0", "CUDA1"),
        "gpu_sharing": SHARING,
        "warm_footprint": _footprint(vram_bytes=3 * GIB),
    }
    return execution, vision


def _payload(execution: dict[str, Any], vision: dict[str, Any]) -> dict[str, Any]:
    return {
        "verification": verification_settings("model"),
        "profile": "qwen-warm-test",
        "segmentation": managed_segmentation_settings().model_dump(mode="python"),
        "vlm": vlm_selection_payload(),
        "vision": managed_vision_payload() | vision,
        "execution": make_execution_settings(**execution).model_dump(mode="python"),
    }


def _pool(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    host: _Host,
    execution: dict[str, Any],
    vision: dict[str, Any],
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
        readiness_probe=lambda _url, _alias, _timeout: True,
    )


def _off() -> tuple[dict[str, Any], dict[str, Any]]:
    _, vision = _cpu()
    return {}, {key: vision[key] for key in vision if key != "warm_footprint"}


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


def _shared_pool(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, host: _Host, **pool: Any
) -> QwenSupervisorPool:
    root = project_tmp / "root"
    (root / "configs" / "hosts").mkdir(parents=True, exist_ok=True)
    (root / "configs" / "hosts" / "h.yaml").write_text(HOST_SET, encoding="utf-8")
    peer = GpuLeaseManager(
        GpuLeasePolicy("host_lease", root / ".tmp" / "leases", 5.0, label="sam3")
    )
    peer.publish_protocol()
    return _pool(project_tmp, monkeypatch, host, *_shared(**pool))


def test_the_resident_cap_keeps_only_the_approved_number_of_replicas(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = _Host()
    pool = _shared_pool(project_tmp, monkeypatch, host, max_resident_workers=1)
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
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = _Host()
    # Two replicas of 3 GiB VRAM do not fit a 4 GiB budget together: only one may stay warm.
    pool = _shared_pool(project_tmp, monkeypatch, host, vram_budget_bytes=4 * GIB)
    try:
        assert pool._residency is not None
        with pool._residency.use("qwen-replica-0"), pool._residency.use("qwen-replica-1"):
            pass
        assert [item.running for item in pool.supervisors].count(True) == 1
    finally:
        pool.stop()


def test_a_shared_pool_owns_the_host_lease_and_publishes_its_own_label(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = _Host()
    pool = _shared_pool(project_tmp, monkeypatch, host)
    root = project_tmp / "root"
    try:
        # The replicas take no lease of their own; the pool's ``execution`` label is published.
        assert all(item.gpu_lease_snapshot() is None for item in pool.supervisors)
        assert (root / ".tmp" / "leases" / "protocol-execution").exists()
        assert not (root / ".tmp" / "leases" / "protocol-vlm").exists()
    finally:
        pool.stop()


@pytest.mark.parametrize(
    ("execution", "vision", "message"),
    [
        (_cpu()[0], _off()[1], "requires vision.warm_footprint"),
        (
            {},
            _off()[1] | {"warm_footprint": _footprint()},
            "requires execution.allow_warm_pool",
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
            _shared()[1] | {"gpu_sharing": SHARING | {"lease_timeout_seconds": 9.0}},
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
    """Review P3: without a pool the VLM label writes ``protocol-vlm``; stop retracts it."""

    host = _Host()
    execution, vision = _shared()
    execution = {
        "gpu_ids": execution["gpu_ids"],
        "gpu_count": 2,
        "max_gpu_workers": 2,
    }
    vision = {**vision, "warm_footprint": None}
    pool = _pool(project_tmp, monkeypatch, host, execution, vision)
    marker = project_tmp / "root" / ".tmp" / "leases" / "protocol-vlm"
    assert marker.exists()
    pool.stop()
    assert not marker.exists()


def test_the_pool_cpu_budget_decides_whether_a_drained_replica_stays(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = _Host()
    # Two replicas of 2 threads do not fit a 3-thread budget together: only one stays warm.
    pool = _shared_pool(project_tmp, monkeypatch, host, cpu_threads_budget=3)
    try:
        assert pool._residency is not None
        with pool._residency.use("qwen-replica-0"), pool._residency.use("qwen-replica-1"):
            pass
        assert [item.running for item in pool.supervisors].count(True) == 1
    finally:
        pool.stop()
