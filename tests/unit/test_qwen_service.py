"""CPU-only process-double tests for the owned Qwen server supervisor."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Barrier, Thread
from types import SimpleNamespace

import pytest

import image_correction.qwen_service as service_module
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.paths import ProjectPaths
from image_correction.qwen_service import (
    QwenServerConfig,
    QwenServerSupervisor,
    managed_qwen_server_config,
)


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
    return QwenServerConfig(
        executable_path=executable,
        model_path=model,
        mmproj_path=mmproj,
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


def test_stop_escalates_only_after_bounded_wait(project_tmp: Path) -> None:
    config = service_config(project_tmp)
    fake = FakeProcess(require_kill=True)
    supervisor = QwenServerSupervisor(
        project_paths(config),
        config,
        process_factory=lambda *_args, **_kwargs: fake,  # type: ignore[arg-type]
        readiness_probe=lambda *_args: True,
    )
    supervisor.start()
    supervisor.stop()

    assert fake.events == ["terminate", "wait:0.5", "kill", "wait:0.5"]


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
        {"parallel_slots": 17},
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
        QwenServerConfig(**values).validate(project_paths(base))  # type: ignore[arg-type]


@pytest.mark.parametrize("parallel_slots", (2, 16))
def test_config_accepts_bounded_parallel_slots(project_tmp: Path, parallel_slots: int) -> None:
    base = service_config(project_tmp)
    values = {field: getattr(base, field) for field in base.__dataclass_fields__}
    candidate = QwenServerConfig(  # type: ignore[arg-type]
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
    settings = RuntimeSettings(profile="managed-factory")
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


def test_managed_factory_honors_cpu_placement(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "managed-cpu-factory"
    root.mkdir(exist_ok=True)
    settings = RuntimeSettings.model_validate(
        {
            "profile": "managed-cpu-factory",
            "vision": {
                "placement": "cpu",
                "server_gpu_layers": 0,
                "server_device": None,
                "mmproj_offload": False,
            },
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

    resolved = resolve_runtime_settings(RuntimeSettings(profile="cross-os"), root)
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
    assert "owned" in output.read_text()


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
            QwenServerConfig(**(values | override)).validate(  # type: ignore[arg-type]
                project_paths(base)
            )


def test_managed_factory_rejects_unknown_os_and_missing_components(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = project_tmp / "managed-invalid-host"
    root.mkdir(exist_ok=True)
    resolved = resolve_runtime_settings(RuntimeSettings(profile="invalid-host"), root)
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
