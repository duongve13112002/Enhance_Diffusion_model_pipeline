"""Owned llama.cpp server lifecycle for the local Qwen vision service."""

from __future__ import annotations

import json
import os
import platform
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from image_correction.paths import ProjectPaths


class QwenServiceError(RuntimeError):
    """A redacted lifecycle error that never exposes local paths or output."""


@dataclass(frozen=True, slots=True)
class QwenServerConfig:
    """Validated llama-server launch settings for one local model process."""

    executable_path: Path
    model_path: Path
    mmproj_path: Path
    host: str = "127.0.0.1"
    port: int = 8080
    model_alias: str = "qwen35-2b"
    context_size: int = 16_384
    parallel_slots: int = 2
    gpu_layers: int = 99
    device: str | None = "CUDA0"
    image_min_tokens: int = 1_024
    image_max_tokens: int = 1_024
    startup_timeout_seconds: float = 120.0
    shutdown_timeout_seconds: float = 10.0
    poll_interval_seconds: float = 0.1
    probe_timeout_seconds: float = 2.0
    mmproj_offload: bool = True

    def validate(self, paths: ProjectPaths) -> QwenServerConfig:
        """Return this config after proving its types, bounds and containment."""

        for candidate, approved in (
            (self.executable_path, {"build", "models"}),
            (self.model_path, {"models"}),
            (self.mmproj_path, {"models"}),
        ):
            paths.resolve(candidate, approved_directories=approved, require_exists=True)
        if self.host != "127.0.0.1":
            raise ValueError("Qwen service must bind to the IPv4 loopback address")
        if type(self.port) is not int or not 1_024 <= self.port <= 65_535:
            raise ValueError("Qwen service port is invalid")
        if not self.model_alias or len(self.model_alias) > 128:
            raise ValueError("Qwen model alias is invalid")
        integer_bounds = (
            (self.context_size, 1_024, 262_144),
            (self.parallel_slots, 2, 16),
            (self.gpu_layers, 0, 1_000),
            (self.image_min_tokens, 1, 16_384),
            (self.image_max_tokens, 1, 16_384),
        )
        if any(
            type(value) is not int or not minimum <= value <= maximum
            for value, minimum, maximum in integer_bounds
        ):
            raise ValueError("Qwen server resource setting is invalid")
        if self.image_min_tokens > self.image_max_tokens:
            raise ValueError("Qwen image token range is invalid")
        if self.device is not None and (
            not self.device or len(self.device) > 64 or any(char.isspace() for char in self.device)
        ):
            raise ValueError("Qwen device selector is invalid")
        for value in (
            self.startup_timeout_seconds,
            self.shutdown_timeout_seconds,
            self.poll_interval_seconds,
            self.probe_timeout_seconds,
        ):
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or value <= 0
                or value > 600
            ):
                raise ValueError("Qwen service timeout is invalid")
        if type(self.mmproj_offload) is not bool:
            raise ValueError("Qwen projector placement must be a boolean")
        return self

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}/v1"

    def command(self) -> tuple[str, ...]:
        """Build an argument-only command with no network download option."""

        command = [
            str(self.executable_path),
            "--model",
            str(self.model_path),
            "--mmproj",
            str(self.mmproj_path),
            "--alias",
            self.model_alias,
            "--host",
            self.host,
            "--port",
            str(self.port),
            "--ctx-size",
            str(self.context_size),
            "--parallel",
            str(self.parallel_slots),
            "--n-gpu-layers",
            str(self.gpu_layers),
            "--image-max-tokens",
            str(self.image_max_tokens),
            "--image-min-tokens",
            str(self.image_min_tokens),
            "--jinja",
            "--no-context-shift",
            "--reasoning",
            "off",
            "--reasoning-budget",
            "0",
        ]
        if self.device is not None:
            command.extend(("--device", self.device))
        command.append("--mmproj-offload" if self.mmproj_offload else "--no-mmproj-offload")
        return tuple(command)


ProcessFactory = Callable[..., subprocess.Popen[bytes]]
ReadinessProbe = Callable[[str, str, float], bool]


def _default_process_factory(
    command: tuple[str, ...],
    *,
    env: Mapping[str, str],
    stdout: int | BinaryIO,
    stderr: int | BinaryIO,
) -> subprocess.Popen[bytes]:
    creation_flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    return subprocess.Popen(
        command,
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=stderr,
        shell=False,
        creationflags=creation_flags,
    )


def _default_readiness_probe(base_url: str, model_alias: str, timeout: float) -> bool:
    opener = build_opener(ProxyHandler({}))
    try:
        health_request = Request(base_url.removesuffix("/v1") + "/health")
        with opener.open(health_request, timeout=timeout) as response:
            health = json.loads(response.read(4_096))
        with opener.open(Request(base_url + "/models"), timeout=timeout) as response:
            models = json.loads(response.read(65_536))
    except (
        HTTPError,
        URLError,
        OSError,
        TimeoutError,
        ValueError,
        json.JSONDecodeError,
    ):
        return False
    identifiers = (
        {item.get("id") for item in models.get("data", ()) if isinstance(item, dict)}
        if isinstance(models, dict)
        else set()
    )
    return isinstance(health, dict) and health.get("status") == "ok" and model_alias in identifiers


class QwenServerSupervisor:
    """Start one owned server on demand and stop it deterministically."""

    def __init__(
        self,
        paths: ProjectPaths,
        config: QwenServerConfig,
        *,
        process_factory: ProcessFactory = _default_process_factory,
        readiness_probe: ReadinessProbe = _default_readiness_probe,
        clock: Callable[[], float] = time.monotonic,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        self._paths = paths
        self._config = config.validate(paths)
        self._process_factory = process_factory
        self._readiness_probe = readiness_probe
        self._clock = clock
        self._wait = wait
        self._process: subprocess.Popen[bytes] | None = None
        self._lock = threading.RLock()
        self._leases = 0

    @property
    def running(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

    @property
    def owned_pid(self) -> int | None:
        """Return the currently owned child PID for internal lifecycle evidence."""

        with self._lock:
            return self._process.pid if self.running and self._process is not None else None

    @property
    def active_leases(self) -> int:
        """Return the number of in-flight callers sharing the owned service."""

        with self._lock:
            return self._leases

    @contextmanager
    def lease(self) -> Iterator[QwenServerSupervisor]:
        """Keep one shared server alive until the last concurrent caller exits."""

        with self._lock:
            if self._leases == 0:
                self.start()
            self._leases += 1
        try:
            yield self
        finally:
            with self._lock:
                self._leases -= 1
                if self._leases == 0:
                    self._stop_locked()

    def start(self) -> None:
        """Start and identify the configured service, or clean up on failure."""

        with self._lock:
            if self.running:
                return
            if self._process is not None:
                self._stop_locked()
            self._require_available_port()
            environment = self._runtime_environment()
            try:
                self._process = self._process_factory(
                    self._config.command(),
                    env=environment,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                deadline = self._clock() + self._config.startup_timeout_seconds
                while self._clock() < deadline:
                    if self._process.poll() is not None:
                        raise QwenServiceError("Qwen service exited before readiness")
                    if self._readiness_probe(
                        self._config.base_url,
                        self._config.model_alias,
                        self._config.probe_timeout_seconds,
                    ):
                        return
                    self._wait(self._config.poll_interval_seconds)
                raise QwenServiceError("Qwen service did not become ready before its deadline")
            except BaseException:
                self._stop_locked()
                raise

    def stop(self) -> None:
        """Terminate only the process created by this supervisor."""

        with self._lock:
            if self._leases:
                raise QwenServiceError("Qwen service still has active request leases")
            self._stop_locked()

    def _stop_locked(self) -> None:
        process = self._process
        if process is None:
            return
        if process.poll() is not None:
            self._process = None
            return
        try:
            process.terminate()
            try:
                process.wait(timeout=self._config.shutdown_timeout_seconds)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=self._config.shutdown_timeout_seconds)
        except (OSError, subprocess.SubprocessError) as error:
            if process.poll() is not None:
                self._process = None
                return
            raise QwenServiceError("Qwen service could not be stopped") from error
        if process.poll() is None:
            raise QwenServiceError("Qwen service did not stop after escalation")
        self._process = None

    def _require_available_port(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                candidate.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                candidate.bind((self._config.host, self._config.port))
            except OSError as error:
                raise QwenServiceError("Qwen service port is unavailable") from error

    def _runtime_environment(self) -> dict[str, str]:
        cache_root = self._paths.directory(".cache", create=True)
        temp_root = self._paths.directory(".tmp", create=True)
        environment = {
            "PATH": str(Path(self._config.executable_path).parent),
            "TEMP": str(temp_root),
            "TMP": str(temp_root),
            "TMPDIR": str(temp_root),
            "HF_HOME": str(cache_root / "huggingface"),
            "HUGGINGFACE_HUB_CACHE": str(cache_root / "huggingface" / "hub"),
            "HF_XET_CACHE": str(cache_root / "huggingface" / "xet"),
            "NO_PROXY": "127.0.0.1,localhost",
        }
        system_root = os.environ.get("SYSTEMROOT")
        if system_root:
            environment["SYSTEMROOT"] = system_root
            environment["WINDIR"] = system_root
        return environment

    def __enter__(self) -> QwenServerSupervisor:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()


def managed_qwen_server_config(resolved: object) -> QwenServerConfig:
    """Build a local supervisor config from validated runtime settings."""

    settings = getattr(resolved, "settings", None)
    components = getattr(resolved, "component_paths", None)
    paths = getattr(resolved, "project_paths", None)
    if settings is None or components is None or not isinstance(paths, ProjectPaths):
        raise ValueError("resolved runtime settings are invalid")
    vision = settings.vision
    if vision.deployment_mode != "managed_local":
        raise ValueError("external Qwen endpoints are not managed local processes")
    current_os = platform.system().casefold()
    if current_os == "windows":
        expected_os = "windows"
    elif current_os == "linux":
        expected_os = "linux"
    else:
        expected_os = None
    if expected_os is None or vision.runtime_os != expected_os:
        raise ValueError("Qwen runtime profile does not match the current operating system")
    parsed = urlsplit(vision.base_url)
    if parsed.hostname != "127.0.0.1" or parsed.port is None:
        raise ValueError("managed Qwen client endpoint must use loopback")
    executable = components.get("vision_runtime_executable")
    model = components.get("vision_gguf")
    mmproj = components.get("vision_mmproj")
    if not all(isinstance(item, Path) for item in (executable, model, mmproj)):
        raise ValueError("managed Qwen artifact paths are incomplete")
    if (
        vision.server_parallel_slots is None
        or vision.server_gpu_layers is None
        or vision.mmproj_offload is None
    ):
        raise ValueError("managed Qwen server settings are incomplete")
    if expected_os == "windows" and executable.suffix.casefold() != ".exe":
        raise ValueError("Windows Qwen runtime must use an executable file")
    if expected_os == "linux" and executable.suffix.casefold() == ".exe":
        raise ValueError("Linux Qwen runtime cannot use a Windows executable")
    return QwenServerConfig(
        executable_path=executable,
        model_path=model,
        mmproj_path=mmproj,
        host="127.0.0.1",
        port=parsed.port,
        model_alias=vision.model_alias,
        context_size=vision.context_size,
        parallel_slots=vision.server_parallel_slots,
        gpu_layers=vision.server_gpu_layers,
        device=vision.server_device,
        image_min_tokens=vision.image_min_tokens,
        image_max_tokens=vision.image_max_tokens,
        startup_timeout_seconds=vision.startup_timeout_seconds,
        shutdown_timeout_seconds=vision.shutdown_timeout_seconds,
        mmproj_offload=vision.mmproj_offload,
    ).validate(paths)
