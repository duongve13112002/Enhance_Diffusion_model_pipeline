"""CPU-only process-double tests for the owned Qwen server supervisor."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Barrier, Event, Lock, Thread
from types import SimpleNamespace
from typing import Any, cast

import pytest
import yaml

import image_correction.qwen_service as service_module
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.gpu_lease import VLM_LEASE_LABEL, GpuLeaseManager, GpuLeasePolicy
from image_correction.paths import ProjectPaths
from image_correction.qwen_service import (
    QwenServerConfig,
    QwenServerSupervisor,
    QwenServiceError,
    QwenSupervisorPool,
    managed_qwen_server_config,
    managed_qwen_server_configs,
    managed_qwen_supervisor_pool,
    qwen_replica_configs,
)
from image_correction.sam3_service import SAM3_LEASE_LABEL
from image_correction.vlm_selection import VlmSelectionSettings
from tests.config_factories import (
    make_execution_settings,
    make_qwen_server_config,
    make_runtime_settings,
    managed_segmentation_settings,
    managed_vision_on_gpus,
    managed_vision_payload,
    managed_vision_settings,
    verification_settings,
)
from tests.support.resource_profiles import gpu_resource_overrides


class FakeProcess:
    def __init__(
        self,
        *,
        running: bool = True,
        require_kill: bool = False,
        terminate_error: bool = False,
        survive_kill: bool = False,
    ) -> None:
        self.return_code: int | None = None if running else 1
        self.require_kill = require_kill
        self.terminate_error = terminate_error
        self.survive_kill = survive_kill
        self.events: list[str] = []
        self.pid = 12345

    def poll(self) -> int | None:
        return self.return_code

    def terminate(self) -> None:
        self.events.append("terminate")
        if self.terminate_error:
            raise OSError("private termination detail")
        if not self.require_kill:
            self.return_code = 0

    def wait(self, timeout: float) -> int:
        self.events.append(f"wait:{timeout}")
        if self.return_code is None:
            raise subprocess.TimeoutExpired("redacted", timeout)
        return self.return_code

    def kill(self) -> None:
        self.events.append("kill")
        if not self.survive_kill:
            self.return_code = -9


def vlm_selection_payload() -> dict[str, Any]:
    return cast(
        dict[str, Any],
        yaml.safe_load(
            (Path(__file__).resolve().parents[2] / "configs/dev.yaml").read_text(encoding="utf-8")
        )["vlm"],
    )


def service_config(project_tmp: Path) -> QwenServerConfig:
    root = project_tmp / "service-root"
    executable = root / "build" / "llama" / "llama-server.exe"
    model = root / "models" / "qwen" / "model.gguf"
    mmproj = root / "models" / "qwen" / "mmproj.gguf"
    for path in (executable, model, mmproj):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
        candidate.bind(("127.0.0.1", 0))
        port = candidate.getsockname()[1]
    return make_qwen_server_config(
        executable_path=executable,
        model_path=model,
        mmproj_path=mmproj,
        thinking=False,
        reasoning_budget_tokens=0,
        port=port,
        startup_timeout_seconds=1.0,
        shutdown_timeout_seconds=0.5,
        poll_interval_seconds=0.1,
    )


def project_paths(config: QwenServerConfig) -> ProjectPaths:
    return ProjectPaths(config.executable_path.parents[2])


def test_command_uses_only_local_artifacts_and_loopback(project_tmp: Path) -> None:
    config = service_config(project_tmp).validate(project_paths(service_config(project_tmp)))
    command = config.command()

    assert command[0].endswith("llama-server.exe")
    assert "--model" in command and "--mmproj" in command
    assert "-hf" not in command and "--model-url" not in command
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--reasoning") + 1] == "off"
    assert command[command.index("--reasoning-budget") + 1] == "0"


def test_managed_reasoning_controls_are_explicit_bounded_and_in_command(
    project_tmp: Path,
) -> None:
    base = service_config(project_tmp)
    selected = replace(base, thinking=True, reasoning_budget_tokens=256)
    command = selected.validate(project_paths(base)).command()
    assert command[command.index("--reasoning") + 1] == "on"
    assert command[command.index("--reasoning-budget") + 1] == "256"
    for invalid in (
        replace(base, thinking=True, reasoning_budget_tokens=0),
        replace(base, thinking=False, reasoning_budget_tokens=1),
        replace(base, reasoning_budget_tokens=65_537),
        replace(base, thinking=1),  # type: ignore[arg-type]
    ):
        with pytest.raises(ValueError):
            invalid.validate(project_paths(base))


def test_supervisor_starts_after_identified_readiness_and_stops(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    launches: list[tuple[str, ...]] = []

    def factory(command: tuple[str, ...], **_: object) -> FakeProcess:
        launches.append(command)
        return fake

    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=factory,  # type: ignore[arg-type]
        readiness_probe=lambda _url, alias, _timeout: alias == "qwen35-2b",
    )
    supervisor.start()
    supervisor.start()
    assert supervisor.running
    assert len(launches) == 1

    supervisor.stop()
    assert not supervisor.running
    assert fake.events == ["terminate", "wait:0.5"]


def test_start_failure_cleans_up_owned_process(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    ticks = iter((0.0, 0.0, 2.0))
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: False,
        clock=lambda: next(ticks),
        wait=lambda _seconds: None,
    )

    with pytest.raises(RuntimeError, match="deadline"):
        supervisor.start()
    assert not supervisor.running
    assert fake.events == ["terminate", "wait:0.5"]


def test_startup_obeys_caller_deadline_and_caps_probe_timeout(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    probe_timeouts: list[float] = []

    def probe(_url: str, _alias: str, timeout: float) -> bool:
        probe_timeouts.append(timeout)
        return False

    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=probe,
    )
    started = time.monotonic()

    with pytest.raises(QwenServiceError, match="deadline"):
        supervisor.start(deadline=started + 0.03)

    assert time.monotonic() - started < 0.08
    assert probe_timeouts and max(probe_timeouts) <= 0.031
    assert fake.events == ["terminate", "wait:0.5"]


def test_startup_cancel_event_stops_owned_process(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    cancel = Event()

    def probe(*_args: object) -> bool:
        cancel.set()
        return False

    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=probe,
        wait=lambda _seconds: None,
    )

    with pytest.raises(QwenServiceError, match="cancelled"):
        supervisor.start(cancel_event=cancel)

    assert not supervisor.running
    assert fake.events == ["terminate", "wait:0.5"]


def test_stop_escalates_only_after_bounded_wait(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess(require_kill=True)
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
    )
    assert supervisor.base_url == config.base_url
    supervisor.start()
    supervisor.stop()

    assert fake.events == ["terminate", "wait:0.5", "kill", "wait:0.5"]


def test_stop_clamps_both_wait_phases_to_remaining_absolute_deadline(
    project_tmp: Path,
) -> None:
    config = service_config(project_tmp)
    now = [10.0]

    class TimedProcess(FakeProcess):
        def __init__(self) -> None:
            super().__init__(require_kill=True)
            self.wait_timeouts: list[float] = []

        def wait(self, timeout: float) -> int:
            self.wait_timeouts.append(timeout)
            self.events.append(f"wait:{timeout}")
            if len(self.wait_timeouts) == 1:
                now[0] += 0.2
                raise subprocess.TimeoutExpired("redacted", timeout)
            assert self.return_code is not None
            return self.return_code

    fake = TimedProcess()
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
        clock=lambda: now[0],
    )
    supervisor.start()

    with supervisor.lease(shutdown_deadline=10.3):
        pass

    assert fake.wait_timeouts[0] == pytest.approx(0.3)
    assert fake.wait_timeouts[1] == pytest.approx(0.1)
    assert not supervisor.running


def test_stop_deadline_failure_preserves_unreaped_owned_process(
    project_tmp: Path,
) -> None:
    config = service_config(project_tmp)
    now = [20.0]

    class UnreapedProcess(FakeProcess):
        def __init__(self) -> None:
            super().__init__(require_kill=True, survive_kill=True)

        def wait(self, timeout: float) -> int:
            self.events.append(f"wait:{timeout}")
            if self.return_code is not None:
                return self.return_code
            now[0] += timeout
            raise subprocess.TimeoutExpired("redacted", timeout)

    fake = UnreapedProcess()
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
        clock=lambda: now[0],
    )
    supervisor.start()

    with pytest.raises(QwenServiceError, match="reaped"), supervisor.lease(shutdown_deadline=20.1):
        pass

    assert supervisor.running
    assert fake.events[0] == "terminate"
    assert fake.events[2] == "kill"
    assert float(fake.events[1].removeprefix("wait:")) <= 0.101
    fake.survive_kill = False
    supervisor.stop()
    assert not supervisor.running


def test_stop_failure_preserves_owned_handle_for_retry(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess(terminate_error=True)
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
    )
    supervisor.start()

    with pytest.raises(RuntimeError, match="could not be stopped") as captured:
        supervisor.stop()
    assert "private termination detail" not in str(captured.value)
    assert supervisor.running
    assert supervisor.owned_pid == fake.pid

    fake.terminate_error = False
    supervisor.stop()
    assert not supervisor.running
    assert supervisor.owned_pid is None


def test_second_wait_timeout_preserves_owned_handle(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess(require_kill=True, survive_kill=True)
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
    )
    supervisor.start()

    with pytest.raises(RuntimeError, match="could not be stopped"):
        supervisor.stop()
    assert supervisor.running
    assert supervisor.owned_pid == fake.pid

    fake.return_code = -9
    supervisor.stop()
    assert not supervisor.running


@pytest.mark.parametrize(
    "override",
    [
        {"host": "0.0.0.0"},
        {"port": True},
        {"parallel_slots": 1},
        {"parallel_slots": True},
        {"startup_timeout_seconds": 0},
        {"probe_timeout_seconds": float("nan")},
        {"context_size": 512},
        {"mmproj_offload": 1},
    ],
)
def test_config_rejects_unsafe_or_coerced_settings(
    project_tmp: Path, override: dict[str, object]
) -> None:
    base = service_config(project_tmp)
    values = {field: getattr(base, field) for field in base.__dataclass_fields__}
    values.update(override)
    with pytest.raises(ValueError):
        make_qwen_server_config(**values).validate(project_paths(base))  # type: ignore[arg-type]


def test_config_accepts_timeouts_above_the_former_source_ceiling(project_tmp: Path) -> None:
    # Decision 315: a timeout is a profile value; the source no longer caps it at 600 s.
    base = service_config(project_tmp)
    values = {field: getattr(base, field) for field in base.__dataclass_fields__}
    candidate = make_qwen_server_config(  # type: ignore[arg-type]
        **(values | {"startup_timeout_seconds": 1800, "shutdown_timeout_seconds": 900})
    )
    assert candidate.validate(project_paths(base)).startup_timeout_seconds == 1800


@pytest.mark.parametrize("parallel_slots", (2, 16, 32))
def test_config_accepts_parallel_slots_from_the_floor_up(
    project_tmp: Path, parallel_slots: int
) -> None:
    base = service_config(project_tmp)
    values = {field: getattr(base, field) for field in base.__dataclass_fields__}
    candidate = make_qwen_server_config(  # type: ignore[arg-type]
        **(values | {"parallel_slots": parallel_slots})
    )
    config = candidate.validate(project_paths(base))

    command = config.command()
    assert command[command.index("--parallel") + 1] == str(parallel_slots)


def test_managed_factory_selects_current_windows_runtime(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "managed-factory"
    root.mkdir(exist_ok=True)
    settings = make_runtime_settings(
        verification=verification_settings("model"),
        profile="managed-factory",
        segmentation=managed_segmentation_settings(),
        vlm=VlmSelectionSettings.model_validate(vlm_selection_payload()),
        vision=managed_vision_settings(server_failure_cooldown_seconds=2.5),
    )
    resolved = resolve_runtime_settings(settings, root)
    for name in ("vision_runtime_executable", "vision_gguf", "vision_mmproj"):
        path = resolved.component_paths[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    monkeypatch.setattr(service_module.platform, "system", lambda: "Windows")

    config = managed_qwen_server_config(resolved)

    assert config.executable_path.suffix == ".exe"
    assert config.base_url == settings.vision.base_url
    assert config.image_min_tokens == 1024
    assert config.command()[-1] == "--mmproj-offload"
    assert managed_qwen_supervisor_pool(resolved)._failure_cooldown_seconds == 2.5


def test_managed_vlm_publishes_the_lease_protocol_under_its_own_label(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R3 POLICY (320): a warm SAM beside the VLM finds ``protocol-vlm`` and may share."""

    root = project_tmp / "managed-vlm-lease"
    root.mkdir(exist_ok=True)
    settings = make_runtime_settings(
        verification=verification_settings("model"),
        profile="managed-vlm-lease",
        segmentation=managed_segmentation_settings(),
        vlm=VlmSelectionSettings.model_validate(vlm_selection_payload()),
        vision=managed_vision_settings(),
    )
    resolved = resolve_runtime_settings(settings, root)
    for name in ("vision_runtime_executable", "vision_gguf", "vision_mmproj"):
        path = resolved.component_paths[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    # The profile binds vision.runtime_os=windows; the lease behaviour is OS-neutral.
    monkeypatch.setattr(service_module.platform, "system", lambda: "Windows")
    sharing = settings.vision.gpu_sharing
    assert sharing is not None and sharing.mode == "host_lease"
    peer = GpuLeaseManager(
        GpuLeasePolicy("host_lease", root / ".tmp" / "gpu-leases", 1.0, label=SAM3_LEASE_LABEL)
    )
    assert peer.missing_protocol([VLM_LEASE_LABEL]) == (VLM_LEASE_LABEL,)

    managed_qwen_supervisor_pool(resolved)

    assert VLM_LEASE_LABEL == "vlm"
    assert peer.missing_protocol([VLM_LEASE_LABEL]) == ()


def test_managed_factory_honors_cpu_placement(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "managed-cpu-factory"
    root.mkdir(exist_ok=True)
    settings = RuntimeSettings.model_validate(
        {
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
            "execution": make_execution_settings(),
            "profile": "managed-cpu-factory",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": vlm_selection_payload(),
            "vision": managed_vision_payload()
            | {
                "server_gpu_layers": 0,
                "mmproj_offload": False,
                # B3: the CPU placement is a CPU resources block without a GPU lease.
                **gpu_resource_overrides(ram=4 << 30, cpu_threads=3),
            },
            "service_profile": None,
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
        }
    )
    resolved = resolve_runtime_settings(settings, root)
    for name in ("vision_runtime_executable", "vision_gguf", "vision_mmproj"):
        path = resolved.component_paths[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    monkeypatch.setattr(service_module.platform, "system", lambda: "Windows")

    config = managed_qwen_server_config(resolved)
    command = config.command()

    assert config.gpu_layers == 0
    assert "--device" not in command
    assert command[-1] == "--no-mmproj-offload"
    # A non-default resources.cpu_threads reaches llama-server as --threads.
    assert command[command.index("--threads") + 1] == "3"


def test_managed_factory_builds_all_replicas_without_starting_them(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "managed-replica-factory"
    root.mkdir(exist_ok=True)
    settings = RuntimeSettings.model_validate(
        {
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
            "profile": "managed-replicas",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": vlm_selection_payload(),
            "vision": managed_vision_on_gpus((0, 1))
            | {
                "readiness_poll_interval_seconds": 0.25,
                "readiness_probe_timeout_seconds": 3.5,
            },
            "execution": make_execution_settings(gpu_ids=(0, 1), max_gpu_workers=2).model_dump(
                mode="python"
            ),
            "service_profile": None,
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
        }
    )
    resolved = resolve_runtime_settings(settings, root)
    for name in ("vision_runtime_executable", "vision_gguf", "vision_mmproj"):
        path = resolved.component_paths[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    monkeypatch.setattr(service_module.platform, "system", lambda: "Windows")

    configs = managed_qwen_server_configs(resolved)
    pool = managed_qwen_supervisor_pool(resolved)

    assert [item.device for item in configs] == ["CUDA0", "CUDA1"]
    assert [item.base_url for item in configs] == [
        "http://127.0.0.1:8080/v1",
        "http://127.0.0.1:8081/v1",
    ]
    assert all(item.poll_interval_seconds == 0.25 for item in configs)
    assert all(item.probe_timeout_seconds == 3.5 for item in configs)
    assert [item.base_url for item in pool.supervisors] == [item.base_url for item in configs]
    assert not any(item.running for item in pool.supervisors)


def test_managed_factory_rejects_external_and_cross_os_profiles(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "managed-rejections"
    root.mkdir(exist_ok=True)
    paths = ProjectPaths(root)
    external = SimpleNamespace(
        settings=SimpleNamespace(vision=SimpleNamespace(deployment_mode="external")),
        component_paths={},
        project_paths=paths,
    )
    with pytest.raises(ValueError, match="external"):
        managed_qwen_server_config(external)

    resolved = resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="cross-os",
            segmentation=managed_segmentation_settings(),
            vlm=VlmSelectionSettings.model_validate(vlm_selection_payload()),
            vision=managed_vision_settings(),
        ),
        root,
    )
    monkeypatch.setattr(service_module.platform, "system", lambda: "Linux")
    with pytest.raises(ValueError, match="operating system"):
        managed_qwen_server_config(resolved)


def test_default_process_factory_runs_owned_child(project_tmp: Path) -> None:
    output = project_tmp / "owned-child.log"
    with output.open("wb") as log:
        process = service_module._default_process_factory(
            (sys.executable, "-c", "print('owned')"),
            env=dict(os.environ),
            stdout=log,
            stderr=log,
        )
        assert process.wait(timeout=10) == 0
    assert "owned" in output.read_text(encoding="utf-8")


def test_config_rejects_invalid_image_range_device_and_timeout(project_tmp: Path) -> None:
    base = service_config(project_tmp)
    values = {field: getattr(base, field) for field in base.__dataclass_fields__}
    for override in (
        {"image_min_tokens": 2_000, "image_max_tokens": 1_000},
        {"device": "CUDA 0"},
        {"startup_timeout_seconds": float("inf")},
        {"mmproj_offload": 1},
    ):
        with pytest.raises(ValueError):
            make_qwen_server_config(**(values | override)).validate(  # type: ignore[arg-type]
                project_paths(base)
            )


def test_managed_factory_rejects_unknown_os_and_missing_components(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "managed-invalid-host"
    root.mkdir(exist_ok=True)
    resolved = resolve_runtime_settings(
        make_runtime_settings(
            verification=verification_settings("model"),
            profile="invalid-host",
            segmentation=managed_segmentation_settings(),
            vlm=VlmSelectionSettings.model_validate(vlm_selection_payload()),
            vision=managed_vision_settings(),
        ),
        root,
    )
    monkeypatch.setattr(service_module.platform, "system", lambda: "Darwin")
    with pytest.raises(ValueError, match="operating system"):
        managed_qwen_server_config(resolved)

    monkeypatch.setattr(service_module.platform, "system", lambda: "Windows")
    incomplete = SimpleNamespace(
        settings=resolved.settings,
        component_paths={},
        project_paths=resolved.project_paths,
    )
    with pytest.raises(ValueError, match="incomplete"):
        managed_qwen_server_config(incomplete)


def test_default_readiness_probe_checks_health_and_model_identity() -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/health":
                payload = {"status": "ok"}
            elif self.path == "/v1/models":
                payload = {"data": [{"id": "qwen35-2b"}]}
            else:
                self.send_error(404)
                return
            encoded = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, _format: str, *_args: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}/v1"
        assert service_module._default_readiness_probe(base_url, "qwen35-2b", 2)
        assert not service_module._default_readiness_probe(base_url, "other-model", 2)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert not service_module._default_readiness_probe(base_url, "qwen35-2b", 0.1)


def test_concurrent_leases_share_server_and_stop_after_last_caller(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    launches: list[tuple[str, ...]] = []
    entered = Barrier(3)
    release = Barrier(3)
    observed: list[tuple[int, bool]] = []

    def factory(command: tuple[str, ...], **_: object) -> FakeProcess:
        launches.append(command)
        return fake

    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=factory,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
    )

    def caller() -> None:
        with supervisor.lease():
            entered.wait(timeout=2)
            observed.append((supervisor.active_leases, supervisor.running))
            release.wait(timeout=2)

    workers = [Thread(target=caller) for _ in range(2)]
    for worker in workers:
        worker.start()
    entered.wait(timeout=2)
    assert supervisor.active_leases == 2
    assert supervisor.running
    assert len(launches) == 1
    release.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=2)

    assert observed == [(2, True), (2, True)]
    assert not supervisor.running
    assert supervisor.active_leases == 0
    assert fake.events == ["terminate", "wait:0.5"]


def test_stop_cannot_interrupt_an_active_lease(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess()
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
    )

    with supervisor.lease():
        with pytest.raises(RuntimeError, match="active request"):
            supervisor.stop()
        assert supervisor.running

    assert not supervisor.running


def test_replica_configs_cover_one_two_four_devices_and_reject_port_overflow(
    project_tmp: Path,
) -> None:
    base = replace(service_config(project_tmp), port=65_532)
    for count in (1, 2, 4):
        devices = tuple(f"CUDA{index}" for index in range(count))
        replicas = qwen_replica_configs(base, devices)
        assert [item.device for item in replicas] == list(devices)
        assert [item.port for item in replicas] == list(range(base.port, base.port + count))
    with pytest.raises(ValueError, match="port range"):
        qwen_replica_configs(replace(base, port=65_534), ("CUDA0", "CUDA1", "CUDA2"))


def test_sharded_command_uses_only_verified_llama_device_split_flags(project_tmp: Path) -> None:
    base = service_config(project_tmp)
    config = replace(
        base,
        device="CUDA0,CUDA1",
        split_mode="tensor",
        tensor_split=(1.0, 2.0),
    ).validate(project_paths(base))
    command = config.command()

    assert command[command.index("--device") + 1] == "CUDA0,CUDA1"
    assert command[command.index("--split-mode") + 1] == "tensor"
    assert command[command.index("--tensor-split") + 1] == "1.0,2.0"
    assert "--main-gpu" not in command
    with pytest.raises(ValueError, match="tensor split"):
        replace(base, split_mode="tensor", tensor_split=(1.0,)).validate(project_paths(base))
    with pytest.raises(ValueError, match="none or row"):
        replace(
            base,
            device="CUDA0,CUDA1",
            split_mode="tensor",
            tensor_split=(1.0, 1.0),
            main_gpu=1,
        ).validate(project_paths(base))
    row = replace(base, device="CUDA0,CUDA1", split_mode="row", main_gpu=1).validate(
        project_paths(base)
    )
    assert row.command()[row.command().index("--main-gpu") + 1] == "1"


def test_replica_pool_uses_least_active_and_isolates_start_failure() -> None:
    class Supervisor:
        def __init__(self, name: str, *, fail: bool = False) -> None:
            self.name = name
            self.fail = fail
            self.active_leases = 0
            self.stops = 0

        @contextmanager
        def lease(self):
            if self.fail:
                raise QwenServiceError("simulated replica failure")
            self.active_leases += 1
            try:
                yield self
            finally:
                self.active_leases -= 1

        def stop(self) -> None:
            self.stops += 1

    replicas = tuple(Supervisor(f"gpu-{index}") for index in range(4))
    pool = QwenSupervisorPool(replicas)  # type: ignore[arg-type]
    with (
        pool.lease() as first,
        pool.lease() as second,
        pool.lease() as third,
        pool.lease() as fourth,
    ):
        assert {first.name, second.name, third.name, fourth.name} == {
            "gpu-0",
            "gpu-1",
            "gpu-2",
            "gpu-3",
        }
    assignments: list[str] = []
    entered = Barrier(9)

    def uneven(index: int) -> None:
        with pool.lease() as selected:
            assignments.append(selected.name)  # type: ignore[attr-defined]
            entered.wait(timeout=2)
            if index == 0:
                time.sleep(0.05)

    workers = [Thread(target=uneven, args=(index,)) for index in range(8)]
    for worker in workers:
        worker.start()
    entered.wait(timeout=2)
    for worker in workers:
        worker.join(timeout=2)
    assert set(assignments) == {f"gpu-{index}" for index in range(4)}
    assert all(replica.active_leases == 0 for replica in replicas)
    with pytest.raises(RuntimeError, match="cancelled"), pool.lease():
        raise RuntimeError("cancelled request")
    assert all(replica.active_leases == 0 for replica in replicas)
    pool.stop()
    assert pool.closed
    assert all(replica.stops == 1 for replica in replicas)
    with pytest.raises(QwenServiceError, match="closed"), pool.lease():
        pass

    failed = Supervisor("failed", fail=True)
    healthy = Supervisor("healthy")
    isolated = QwenSupervisorPool((failed, healthy))  # type: ignore[arg-type]
    with pytest.raises(QwenServiceError), isolated.lease():
        pass
    with isolated.lease() as selected:
        assert selected.name == "healthy"


def test_replica_pool_starts_cold_replicas_concurrently_without_double_assignment() -> None:
    start_barrier = Barrier(3)
    release = Event()
    assignments: list[str] = []

    class SlowSupervisor:
        def __init__(self, name: str) -> None:
            self.name = name
            self._active_leases = 0
            self._state_lock = Lock()

        @property
        def active_leases(self) -> int:
            with self._state_lock:
                return self._active_leases

        @contextmanager
        def lease(self):
            with self._state_lock:
                start_barrier.wait(timeout=1)
                assert release.wait(timeout=1)
                self._active_leases += 1
            try:
                yield self
            finally:
                with self._state_lock:
                    self._active_leases -= 1

        def stop(self) -> None:
            assert self.active_leases == 0

    replicas = (SlowSupervisor("gpu-0"), SlowSupervisor("gpu-1"))
    pool = QwenSupervisorPool(replicas)  # type: ignore[arg-type]

    def use_replica() -> None:
        with pool.lease() as selected:
            assignments.append(selected.name)  # type: ignore[attr-defined]

    workers = [Thread(target=use_replica) for _ in range(2)]
    for worker in workers:
        worker.start()
    start_barrier.wait(timeout=1)
    release.set()
    for worker in workers:
        worker.join(timeout=1)

    assert not any(worker.is_alive() for worker in workers)
    assert sorted(assignments) == ["gpu-0", "gpu-1"]


def test_replica_pool_recovers_after_cooldown_without_same_request_retry() -> None:
    now = [10.0]

    class TransientSupervisor:
        active_leases = 0

        def __init__(self) -> None:
            self.attempts = 0

        @contextmanager
        def lease(self):
            self.attempts += 1
            if self.attempts == 1:
                raise QwenServiceError("transient startup")
            self.active_leases += 1
            try:
                yield self
            finally:
                self.active_leases -= 1

        def stop(self) -> None:
            return None

    replica = TransientSupervisor()
    pool = QwenSupervisorPool(
        (replica,),  # type: ignore[arg-type]
        failure_cooldown_seconds=2.0,
        clock=lambda: now[0],
    )
    with pytest.raises(QwenServiceError, match="transient"), pool.lease():
        pass
    assert replica.attempts == 1
    with pytest.raises(QwenServiceError, match="healthy"), pool.lease():
        pass
    assert replica.attempts == 1
    now[0] = 12.0
    with pool.lease():
        pass
    assert replica.attempts == 2


def test_pool_stop_blocks_new_leases_without_stopping_active_replica() -> None:
    entered = Event()
    release = Event()
    stop_calls: list[str] = []
    guard = Lock()

    class ActiveSupervisor:
        active_leases = 0

        @contextmanager
        def lease(self):
            with guard:
                self.active_leases += 1
            entered.set()
            try:
                assert release.wait(timeout=1)
                yield self
            finally:
                with guard:
                    self.active_leases -= 1

        def stop(self) -> None:
            assert self.active_leases == 0
            stop_calls.append("stop")

    supervisor = ActiveSupervisor()
    pool = QwenSupervisorPool((supervisor,))  # type: ignore[arg-type]

    def hold_lease() -> None:
        with pool.lease():
            pass

    worker = Thread(target=hold_lease)
    worker.start()
    assert entered.wait(timeout=1)
    with pytest.raises(QwenServiceError, match="active request"):
        pool.stop()
    assert not stop_calls
    with pytest.raises(QwenServiceError, match="closed"), pool.lease():
        pass
    release.set()
    worker.join(timeout=1)
    pool.stop()
    assert stop_calls == ["stop"]
