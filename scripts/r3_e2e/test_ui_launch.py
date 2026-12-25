"""Launcher of the R3 test UI stack (R-267): start the services in order, sample the host while a
job runs, stop everything by recorded PID.

Subcommands (all values come from one validated launch profile, ``--config``):

* ``up``: refuse unless the gates hold (ports free, GPU idle enough, enough free RAM), start each
  service of the profile in order with its own log files, wait for its health URL, then run its
  ``ready_probe`` (when it has one) to completion before the next service, and record every PID
  together with the process creation time in ``<log dir>/state.json`` inside the spawn call,
  before the launcher can be interrupted. A failure stops what was started and exits 2.
* ``sample``: while a job runs, append one JSON line per interval (GPU memory in use, free RAM,
  which watched ports listen) to ``<log dir>/samples.jsonl`` and write ``sample-summary.json``.
* ``down``: stop the recorded services in reverse order (process tree), each only when its PID
  still has the creation time recorded at spawn (a reused PID is never signalled), mark each one
  stopped in the state file (a second ``down`` stops nothing), keep going when one stop fails,
  then check that every port of the profile is free and report the GPU memory still in use.
  Exit 2 when a stop failed or a port stays busy.

The launcher starts only what the profile names (the page, the correction and editor services);
it never starts a model on its own and never signals a process it did not start in the run
whose state file it reads (the state file is schema-checked against the profile first). A command
token ``@path:<file>`` is a project path: it must resolve inside the project root and exist.
Each service states the environment variables it adds (its probe gets the same ones); only the
non-secret names listed in this file are accepted.
Exit codes: 0 ok, 2 setup or refusal (one JSON line with a fixed code), 3 unexpected error.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Final, Literal, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from image_correction.paths import ProjectPathError, ProjectPaths

# Protocol-bound: the profile's schema tag, the state file schema and name, the path-token prefix
# and the stop result words.
SCHEMA: Final = "r3-test-ui-launch/1"
STATE_SCHEMA: Final = "r3-test-ui-launch-state/1"
STATE_FILE: Final = "state.json"
STOP_STOPPED: Final = "stopped"
STOP_NOT_RUNNING: Final = "not_running"
STOP_PID_REUSED: Final = "pid_reused"
STOP_LEADER_GONE: Final = "leader_gone"
STOP_FAILED: Final = "failed"
# Protocol-bound (Windows API): PROCESS_QUERY_LIMITED_INFORMATION, STILL_ACTIVE, access denied.
_WIN_QUERY_LIMITED: Final = 0x1000
_WIN_STILL_ACTIVE: Final = 259
_WIN_ACCESS_DENIED: Final = 5
# Protocol-bound (Linux proc(5)): ``starttime`` is field 22 of ``/proc/<pid>/stat``; the fields
# after the closing parenthesis of the command name start at field 3.
_PROC_STARTTIME_INDEX: Final = 22 - 3
PATH_PREFIX: Final = "@path:"
_NAME: Final = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
# Safety-bound: the only variables a launch profile may set for a child. Each is a non-secret
# process setting; credentials, proxies, temp and interpreter search variables stay the
# launcher's.
_ENVIRONMENT_NAMES: Final = frozenset(
    {
        "PYTHONHASHSEED",
        "CUDA_VISIBLE_DEVICES",
        "CUDA_DEVICE_ORDER",
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
    }
)
# Safety-bound: a plain token or comma list (numbers, words, device ids): no path, URL, space,
# quote or control character reaches a child through a profile.
_ENVIRONMENT_VALUE: Final = re.compile(r"[A-Za-z0-9_,-]{0,512}")
# Safety-bound: credentials live there; no launch command names a file inside it.
_SECRETS_DIRECTORY: Final = ".secrets"
# Safety-bound: the page and its services bind loopback only (R-267), so a health URL must too.
_LOOPBACK_HOSTS: Final = frozenset({"127.0.0.1", "localhost", "::1"})


class LaunchError(RuntimeError):
    """A refusal with a fixed ``code`` (never a path, command line or service text)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ProbeSpec(_Strict):
    """A one-shot step after its service is healthy; it exits 0 when the stack may go on."""

    # Like a service command: the arguments after the interpreter, ``@path:`` tokens allowed.
    command: list[str] = Field(min_length=1)
    # The hard bound of the whole step: then the probe is stopped and the launch fails.
    timeout_seconds: float = Field(gt=0, allow_inf_nan=False)


class ServiceSpec(_Strict):
    name: str
    # The arguments after the interpreter; the launcher adds ``-B``. ``@path:`` tokens are
    # project paths (checked to stay inside the root and to exist).
    command: list[str] = Field(min_length=1)
    # The port the service binds: it must be free before ``up`` and free again after ``down``.
    port: int = Field(ge=1, le=65535)
    health_url: str
    health_timeout_seconds: float = Field(gt=0)
    health_poll_seconds: float = Field(gt=0)
    # Variables set for this service and its probe on top of the launcher's own ({}: none).
    environment: dict[str, str]
    # ``null``: the health URL is enough.
    ready_probe: ProbeSpec | None

    @field_validator("environment")
    @classmethod
    def _allowed_environment(cls, value: dict[str, str]) -> dict[str, str]:
        if set(value) - _ENVIRONMENT_NAMES:
            raise ValueError("environment name is not allowed")
        if not all(_ENVIRONMENT_VALUE.fullmatch(item) for item in value.values()):
            raise ValueError("environment value is not a plain token")
        return value

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not _NAME.fullmatch(value):
            raise ValueError("service name")
        return value

    @field_validator("health_url")
    @classmethod
    def _loopback(cls, value: str) -> str:
        parsed = urllib.parse.urlsplit(value)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in _LOOPBACK_HOSTS:
            raise ValueError("health_url must be an http(s) loopback URL")
        return value


class GateSpec(_Strict):
    # Refuse ``up`` when another process already holds more GPU memory than this (MiB); the
    # check is skipped when ``sample.gpu_command`` is null (no GPU tool on this host).
    max_gpu_used_mib: int = Field(ge=0)
    min_free_ram_mb: int = Field(ge=0)


class SampleSpec(_Strict):
    interval_seconds: float = Field(gt=0)
    # Ports watched during a job beyond the services' own (for example the on-demand VLM and
    # SAM servers); they must be free at ``up`` and at the end of ``down``.
    ports: list[int]
    # A command printing one used-memory number in MiB per GPU line, or null for no GPU tool.
    gpu_command: list[str] | None
    gpu_timeout_seconds: float = Field(gt=0)
    probe_timeout_seconds: float = Field(gt=0)


class LaunchSettings(_Strict):
    schema_version: Literal["r3-test-ui-launch/1"]
    log_root: str
    # POSIX: how long a stopped group may take to exit before SIGKILL; both platforms: how long
    # ``down`` waits for the profile's ports to become free.
    stop_grace_seconds: float = Field(gt=0)
    # Bound of one stop command (``taskkill``) and of the wait for the process to disappear.
    stop_command_timeout_seconds: float = Field(gt=0)
    # Interval of the checks while waiting for a stopped process or group to disappear.
    stop_poll_seconds: float = Field(gt=0)
    gates: GateSpec
    sample: SampleSpec
    services: list[ServiceSpec] = Field(min_length=1)

    @field_validator("services")
    @classmethod
    def _unique(cls, value: list[ServiceSpec]) -> list[ServiceSpec]:
        names = [item.name for item in value]
        ports = [item.port for item in value]
        if len(set(names)) != len(names) or len(set(ports)) != len(ports):
            raise ValueError("service names and ports must be unique")
        return value

    def watched_ports(self) -> list[int]:
        return sorted({*(item.port for item in self.services), *self.sample.ports})


class StateEntry(_Strict):
    name: str
    pid: int = Field(gt=0)
    # ``None``: the ready probe of the service of that name (it binds no port).
    port: Annotated[int, Field(ge=1, le=65535)] | None
    # The creation-time token read right after the spawn ("" when it was unreadable: then a later
    # stop never matches a live process, so nothing is signalled).
    identity: str
    stopped: bool

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not _NAME.fullmatch(value):
            raise ValueError("service name")
        return value


class RunState(_Strict):
    schema_version: Literal["r3-test-ui-launch-state/1"]
    services: list[StateEntry]


def _resolve_in_project(paths: ProjectPaths, candidate: str | Path, **options: Any) -> Path:
    """``ProjectPaths.resolve`` where a ``~`` that cannot expand is a refusal, not a crash.

    ``Path.expanduser`` raises ``RuntimeError`` when no home directory is known (a service
    account or CI job without HOME); every launcher path that comes from a profile, an argument
    or a command token goes through here so it fails with the project-path error instead.
    """

    try:
        return paths.resolve(candidate, **options)
    except RuntimeError as error:
        raise ProjectPathError("A home-relative path cannot be resolved here.") from error


def load_settings(paths: ProjectPaths, config: Path) -> LaunchSettings:
    try:
        resolved = _resolve_in_project(
            paths, config, approved_directories={"configs"}, require_exists=True
        )
        raw = yaml.safe_load(resolved.read_text(encoding="utf-8"))
        return LaunchSettings.model_validate(raw)
    except (ProjectPathError, OSError, yaml.YAMLError, ValidationError, ValueError):
        raise LaunchError("launch_profile_invalid") from None


def resolve_command(paths: ProjectPaths, service: ServiceSpec | ProbeSpec) -> list[str]:
    """The argument list with every ``@path:`` token resolved inside the project root."""

    resolved: list[str] = []
    for token in service.command:
        if token.startswith(PATH_PREFIX):
            try:
                # Containment only (configs and scripts are outside the artifact directories).
                target = _resolve_in_project(
                    paths,
                    token[len(PATH_PREFIX) :],
                    approved_directories=None,
                    require_exists=True,
                )
                relative = target.relative_to(paths.root)
            except (ProjectPathError, ValueError):
                raise LaunchError("command_path_refused") from None
            if relative.parts[0] == _SECRETS_DIRECTORY:
                raise LaunchError("command_path_refused")
            resolved.append(relative.as_posix())
        else:
            resolved.append(token)
    return resolved


class HostOps(Protocol):
    """Everything the launcher does to the host; tests replace it with a labelled double."""

    def spawn(
        self,
        argv: Sequence[str],
        stdout: Path,
        stderr: Path,
        record: Callable[[int, str], None],
        environment: Mapping[str, str],
    ) -> int:
        """Start the process with ``environment`` added to the host's child environment and call
        ``record(pid, identity)`` before returning; when ``record`` raises (or the caller is
        interrupted meanwhile) the child is stopped again."""
        ...

    def returncode(self, pid: int) -> int | None:
        """The exit code of a child this process started, or None while it runs."""
        ...

    def kill_tree(
        self,
        pid: int,
        identity: str,
        grace_seconds: float,
        command_timeout_seconds: float,
        poll_seconds: float,
    ) -> str:
        """Stop the process tree of ``pid`` only if it still has the recorded ``identity``:
        returns ``stopped``, ``not_running`` (the group vanished meanwhile), ``pid_reused`` or
        ``leader_gone`` (the last two signal nothing: ownership cannot be proven); raises when
        the stop did not work."""
        ...

    def http_ok(self, url: str, timeout_seconds: float) -> bool: ...

    def port_listening(self, port: int, timeout_seconds: float) -> bool: ...

    def gpu_used_mib(self, command: Sequence[str], timeout_seconds: float) -> int | None: ...

    def free_ram_mb(self) -> float: ...

    def exited(self, pid: int) -> bool: ...

    def now(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...


@dataclass(slots=True)
class RealOps:
    """The host operations on Windows and Linux (no psutil: only the standard library)."""

    root: Path
    environment: dict[str, str] = field(default_factory=dict)
    _children: dict[int, subprocess.Popen[bytes]] = field(default_factory=dict)

    def spawn(
        self,
        argv: Sequence[str],
        stdout: Path,
        stderr: Path,
        record: Callable[[int, str], None],
        environment: Mapping[str, str],
    ) -> int:
        flags = 0
        extra: dict[str, Any] = {}
        if sys.platform == "win32":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        else:
            extra["start_new_session"] = True
        child_environment = dict(self.environment)
        if sys.platform == "win32":
            # Names are case-insensitive there: an inherited spelling must not stay beside ours.
            replaced = {name.upper() for name in environment}
            child_environment = {
                key: value
                for key, value in child_environment.items()
                if key.upper() not in replaced
            }
        child_environment.update(environment)
        with stdout.open("wb") as out, stderr.open("wb") as err:
            child = subprocess.Popen(
                [sys.executable, "-B", *argv],
                cwd=self.root,
                env=child_environment,
                stdout=out,
                stderr=err,
                stdin=subprocess.DEVNULL,
                creationflags=flags,
                **extra,
            )
        try:
            self._children[child.pid] = child
            record(child.pid, process_identity(child.pid) or "")
        except BaseException:
            # Interrupted or failed to record: nothing else knows this child, so stop it here.
            with contextlib.suppress(OSError):
                if sys.platform == "win32":
                    child.kill()
                else:
                    os.killpg(child.pid, signal.SIGKILL)
            raise
        return child.pid

    def kill_tree(
        self,
        pid: int,
        identity: str,
        grace_seconds: float,
        command_timeout_seconds: float,
        poll_seconds: float,
    ) -> str:
        if pid <= 0:
            raise LaunchError("pid_invalid")
        current = process_identity(pid)
        if current is not None and current != identity:
            return STOP_PID_REUSED
        if current is None:
            # The leader is gone: a PID or group number is not proof of ownership any more (an
            # unrelated process may have reused it and left children in that group). Only the
            # leader's own parent, this process holding its ``Popen`` (the ``up`` cleanup), may
            # still signal the group. A later ``down`` runs in another process and signals nothing.
            if sys.platform != "win32" and pid in self._children:
                return self._kill_group(pid, grace_seconds, poll_seconds)
            return STOP_LEADER_GONE
        if sys.platform == "win32":
            return self._kill_windows(pid, identity, command_timeout_seconds, poll_seconds)
        return self._kill_group(pid, grace_seconds, poll_seconds)

    def _kill_windows(
        self, pid: int, identity: str, command_timeout_seconds: float, poll_seconds: float
    ) -> str:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            check=False,
            timeout=command_timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # decision 756; 0 off Windows
        )
        # The exit code alone is not trusted: the stop counts when the process is gone.
        deadline = self.now() + command_timeout_seconds
        while process_identity(pid) == identity:
            if self.now() >= deadline:
                raise LaunchError("stop_failed")
            self.sleep(poll_seconds)
        return STOP_STOPPED

    def _kill_group(self, pid: int, grace_seconds: float, poll_seconds: float) -> str:
        if sys.platform == "win32":
            raise LaunchError("posix_only")
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            return STOP_NOT_RUNNING
        deadline = self.now() + grace_seconds
        while self._group_alive(pid) and self.now() < deadline:
            self.sleep(poll_seconds)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGKILL)
        return STOP_STOPPED

    def _group_alive(self, pid: int) -> bool:
        if sys.platform == "win32":
            raise LaunchError("posix_only")
        self.exited(pid)  # reaps a child of this process, so a zombie leader does not count
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    def returncode(self, pid: int) -> int | None:
        child = self._children.get(pid)
        return None if child is None else child.poll()

    def http_ok(self, url: str, timeout_seconds: float) -> bool:
        try:
            with urllib.request.urlopen(url, timeout=timeout_seconds) as reply:
                return bool(reply.status == 200)
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
            return False

    def port_listening(self, port: int, timeout_seconds: float) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=timeout_seconds):
                return True
        except OSError:
            return False

    def gpu_used_mib(self, command: Sequence[str], timeout_seconds: float) -> int | None:
        try:
            done = subprocess.run(
                list(command),
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0
                ),  # decision 756; 0 off Windows
            )
        except (OSError, subprocess.SubprocessError):
            return None
        values = [int(item) for item in re.findall(r"^\s*(\d+)\s*$", done.stdout, re.MULTILINE)]
        return max(values) if values and done.returncode == 0 else None

    def free_ram_mb(self) -> float:
        if sys.platform == "win32":
            return _windows_free_ram_mb()
        with Path("/proc/meminfo").open(encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024
        raise LaunchError("free_ram_unreadable")

    def exited(self, pid: int) -> bool:
        child = self._children.get(pid)
        if child is not None:
            return child.poll() is not None
        if sys.platform == "win32":
            return process_identity(pid) is None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        return False

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def wait_healthy(
    ops: HostOps,
    pid: int,
    probe: Callable[[float], bool],
    *,
    timeout_seconds: float,
    probe_timeout_seconds: float,
    poll_seconds: float,
) -> float:
    """Poll a service under one deadline, including the probe and sleep durations."""
    started = ops.now()
    deadline = started + timeout_seconds
    while (remaining := deadline - ops.now()) > 0:
        if ops.exited(pid):
            raise LaunchError("service_exited")
        healthy = probe(min(probe_timeout_seconds, remaining))
        if ops.exited(pid):
            raise LaunchError("service_exited")
        remaining = deadline - ops.now()
        if healthy and remaining >= 0:
            return ops.now() - started
        if remaining > 0:
            ops.sleep(min(poll_seconds, remaining))
    raise LaunchError("service_not_healthy")


def _windows_free_ram_mb() -> float:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_uint32),
            ("load", ctypes.c_uint32),
            *((name, ctypes.c_uint64) for name in ("tp", "ap", "tpf", "apf", "tv", "av", "ae")),
        ]

    status = Status()
    status.length = ctypes.sizeof(Status)
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise LaunchError("free_ram_unreadable")
    return float(status.ap) / 1048576


def process_identity(pid: int) -> str | None:
    """A token for the running process ``pid`` that differs for a later process reusing the same
    PID (Windows: creation FILETIME; Linux: ``starttime`` of ``/proc/<pid>/stat``), or None when
    no such process runs. Standard library only (``psutil`` is pinned only for the optional OCR
    profile)."""

    if sys.platform == "win32":
        return _windows_identity(pid)
    return _linux_identity(pid)


def _linux_identity(pid: int) -> str | None:
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="ascii", errors="replace")
    except (FileNotFoundError, ProcessLookupError):
        return None
    except OSError:
        raise LaunchError("pid_identity_unreadable") from None
    try:
        return text.rsplit(")", 1)[1].split()[_PROC_STARTTIME_INDEX]
    except IndexError:
        raise LaunchError("pid_identity_unreadable") from None


def _windows_identity(pid: int) -> str | None:
    import ctypes
    from ctypes import wintypes

    windll = ctypes.WinDLL  # type: ignore[attr-defined,unused-ignore]
    kernel32 = windll("kernel32", use_last_error=True)
    filetime_pointer = ctypes.POINTER(wintypes.FILETIME)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *([filetime_pointer] * 4)]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(_WIN_QUERY_LIMITED, False, pid)
    if not handle:
        last_error: int = ctypes.get_last_error()  # type: ignore[attr-defined,unused-ignore]
        if last_error == _WIN_ACCESS_DENIED:
            raise LaunchError("pid_identity_unreadable")
        return None
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise LaunchError("pid_identity_unreadable")
        if code.value != _WIN_STILL_ACTIVE:
            return None
        created, ended, kernel, user = (wintypes.FILETIME() for _ in range(4))
        times = (ctypes.byref(item) for item in (created, ended, kernel, user))
        if not kernel32.GetProcessTimes(handle, *times):
            raise LaunchError("pid_identity_unreadable")
        return str((created.dwHighDateTime << 32) | created.dwLowDateTime)
    finally:
        kernel32.CloseHandle(handle)


def project_environment(root: Path) -> dict[str, str]:
    """The child environment: project-only temp, no user site, no stale base URL."""

    scratch = root / ".tmp" / "test-ui-launch"
    scratch.mkdir(parents=True, exist_ok=True)
    environment = {key: value for key, value in os.environ.items() if key != "ANTHROPIC_BASE_URL"}
    environment.update(
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=str(root / "src"),
        TEMP=str(scratch),
        TMP=str(scratch),
        TMPDIR=str(scratch),
    )
    return environment


class Launcher:
    def __init__(self, settings: LaunchSettings, paths: ProjectPaths, ops: HostOps) -> None:
        self._settings, self._paths, self._ops = settings, paths, ops

    def _log_root(self) -> Path:
        try:
            return _resolve_in_project(self._paths, self._settings.log_root)
        except ProjectPathError:
            raise LaunchError("log_root_refused") from None

    def log_dir(self, value: str | Path) -> Path:
        """An existing run directory under the profile's log root (no other directory)."""

        root = self._log_root().resolve()
        candidate = (self._paths.root / value).resolve()
        if candidate.parent != root or not candidate.is_dir():
            raise LaunchError("log_dir_refused")
        return candidate

    def gates(self) -> dict[str, Any]:
        gates, sample = self._settings.gates, self._settings.sample
        busy = [
            port
            for port in self._settings.watched_ports()
            if self._ops.port_listening(port, sample.probe_timeout_seconds)
        ]
        if busy:
            raise LaunchError("port_in_use")
        used = None
        if sample.gpu_command is not None:
            used = self._ops.gpu_used_mib(sample.gpu_command, sample.gpu_timeout_seconds)
            if used is None:
                raise LaunchError("gpu_unreadable")
            if used > gates.max_gpu_used_mib:
                raise LaunchError("gpu_not_idle")
        free = self._ops.free_ram_mb()
        if free < gates.min_free_ram_mb:
            raise LaunchError("ram_too_low")
        return {"gpu_used_mib": used, "free_ram_mb": round(free)}

    def up(self, stamp: str) -> tuple[Path, list[dict[str, Any]]]:
        commands = {
            item.name: resolve_command(self._paths, item) for item in self._settings.services
        }
        probes = {
            item.name: resolve_command(self._paths, item.ready_probe)
            for item in self._settings.services
            if item.ready_probe is not None
        }
        self.gates()
        log_dir = self._log_root() / stamp
        log_dir.mkdir(parents=True, exist_ok=False)
        entries: list[StateEntry] = []
        report: list[dict[str, Any]] = []
        try:
            for service in self._settings.services:
                pid = self._ops.spawn(
                    commands[service.name],
                    log_dir / f"{service.name}.out.log",
                    log_dir / f"{service.name}.err.log",
                    self._recorder(log_dir, entries, service.name, service.port),
                    service.environment,
                )
                seconds = self._wait_healthy(service, pid)
                row = {"name": service.name, "pid": pid, "healthy_seconds": round(seconds, 1)}
                if service.ready_probe is not None:
                    waited = self._run_probe(service, pid, probes[service.name], log_dir, entries)
                    row["ready_probe_seconds"] = round(waited, 1)
                report.append(row)
        except BaseException:
            # The original error is what the caller sees: a failing teardown never replaces it
            # (``_stop`` reports each service it could not stop in the state file's ``stopped``).
            with contextlib.suppress(Exception):
                self._stop(log_dir)
            raise
        return log_dir, report

    def _run_probe(
        self,
        service: ServiceSpec,
        service_pid: int,
        command: list[str],
        log_dir: Path,
        entries: list[StateEntry],
    ) -> float:
        """Run the service's ready probe to its end under its own bound; the seconds it took.

        The probe is recorded like a service, so a failure or an interrupt stops it too."""

        probe = service.ready_probe
        if probe is None:
            raise LaunchError("ready_probe_missing")
        started = self._ops.now()
        pid = self._ops.spawn(
            command,
            log_dir / f"{service.name}.probe.out.log",
            log_dir / f"{service.name}.probe.err.log",
            self._recorder(log_dir, entries, service.name, None),
            service.environment,
        )
        index = len(entries) - 1
        deadline = started + probe.timeout_seconds
        while (code := self._ops.returncode(pid)) is None:
            if self._ops.exited(service_pid):
                raise LaunchError("service_exited")
            remaining = deadline - self._ops.now()
            if remaining <= 0:
                raise LaunchError("ready_probe_timeout")
            self._ops.sleep(min(service.health_poll_seconds, remaining))
        # It ended by itself: closed now, so no later stop reads it as a lost leader.
        entries[index] = entries[index].model_copy(update={"stopped": True})
        self._write_state(log_dir, RunState(schema_version=STATE_SCHEMA, services=entries))
        if code != 0:
            raise LaunchError("ready_probe_failed")
        return self._ops.now() - started

    def _recorder(
        self, log_dir: Path, entries: list[StateEntry], name: str, port: int | None
    ) -> Callable[[int, str], None]:
        def record(pid: int, identity: str) -> None:
            # Called by the host inside ``spawn``: the PID is on disk before the launcher can be
            # interrupted, and a failed write makes the host stop the child it just started.
            entries.append(
                StateEntry(name=name, pid=pid, port=port, identity=identity, stopped=False)
            )
            self._write_state(log_dir, RunState(schema_version=STATE_SCHEMA, services=entries))

        return record

    @staticmethod
    def _write_state(log_dir: Path, state: RunState) -> None:
        # Replace in one step: a reader never sees a half-written state file.
        temporary = log_dir / f"{STATE_FILE}.new"
        temporary.write_text(json.dumps(state.model_dump()), encoding="utf-8")
        os.replace(temporary, log_dir / STATE_FILE)

    def _wait_healthy(self, service: ServiceSpec, pid: int) -> float:
        return wait_healthy(
            self._ops,
            pid,
            lambda seconds: self._ops.http_ok(service.health_url, seconds),
            timeout_seconds=service.health_timeout_seconds,
            probe_timeout_seconds=self._settings.sample.probe_timeout_seconds,
            poll_seconds=service.health_poll_seconds,
        )

    def _read_state(self, log_dir: Path) -> RunState:
        try:
            state = RunState.model_validate(
                json.loads((log_dir / STATE_FILE).read_text(encoding="utf-8"))
            )
        except ValidationError:
            raise LaunchError("state_invalid") from None
        except (OSError, ValueError):
            raise LaunchError("state_unreadable") from None
        known: set[tuple[str, int | None]] = {
            (item.name, item.port) for item in self._settings.services
        }
        known |= {
            (item.name, None) for item in self._settings.services if item.ready_probe is not None
        }
        if any((item.name, item.port) not in known for item in state.services):
            # A recorded service the profile does not name is not this launcher's to stop.
            raise LaunchError("state_profile_mismatch")
        return state

    def _stop(self, log_dir: Path) -> list[dict[str, Any]]:
        """Stop every service not yet marked stopped, newest first. One failing stop never
        skips the rest; a service is marked stopped only after its stop worked."""

        state = self._read_state(log_dir)
        entries = list(state.services)
        results: list[dict[str, Any]] = []
        for index in reversed(range(len(entries))):
            item = entries[index]
            if item.stopped:
                continue
            name = item.name if item.port is not None else f"{item.name}.probe"
            try:
                status = self._ops.kill_tree(
                    item.pid,
                    item.identity,
                    self._settings.stop_grace_seconds,
                    self._settings.stop_command_timeout_seconds,
                    self._settings.stop_poll_seconds,
                )
            except Exception as error:
                results.append(
                    {
                        "name": name,
                        "pid": item.pid,
                        "status": STOP_FAILED,
                        "error": getattr(error, "code", type(error).__name__),
                    }
                )
                continue
            results.append({"name": name, "pid": item.pid, "status": status})
            entries[index] = item.model_copy(update={"stopped": True})
            self._write_state(log_dir, RunState(schema_version=STATE_SCHEMA, services=entries))
        return results

    def down(self, log_dir: Path) -> dict[str, Any]:
        results = self._stop(log_dir)
        # A gone leader counts as a failed stop: nothing was signalled and members of its group
        # may still run (a retry would give the same answer, so the entry stays marked stopped;
        # the port check below reports any survivor that holds a port).
        failed = [item for item in results if item["status"] in (STOP_FAILED, STOP_LEADER_GONE)]
        leader_gone = [item["name"] for item in results if item["status"] == STOP_LEADER_GONE]
        sample = self._settings.sample
        deadline = self._ops.now() + self._settings.stop_grace_seconds
        listening = self._listening()
        while listening and self._ops.now() < deadline:
            self._ops.sleep(sample.interval_seconds)
            listening = self._listening()
        used = (
            None
            if sample.gpu_command is None
            else self._ops.gpu_used_mib(sample.gpu_command, sample.gpu_timeout_seconds)
        )
        return {
            "message": (
                "no recorded service is left to stop (a second down stops nothing)"
                if not results
                else f"stop attempted for {len(results)} service(s), {len(failed)} failed"
            ),
            "stopped": results,
            "stop_failed": len(failed),
            "leader_gone_survivors_possible": leader_gone,
            "ports_still_listening": listening,
            "gpu_used_mib": used,
        }

    def _listening(self) -> list[int]:
        timeout = self._settings.sample.probe_timeout_seconds
        return [p for p in self._settings.watched_ports() if self._ops.port_listening(p, timeout)]

    def sample(self, log_dir: Path, duration_seconds: float) -> dict[str, Any]:
        spec = self._settings.sample
        ports = self._settings.watched_ports()
        peak_gpu: int | None = None
        low_ram: float | None = None
        seen: set[int] = set()
        count = 0
        end = self._ops.now() + duration_seconds
        with (log_dir / "samples.jsonl").open("a", encoding="utf-8") as handle:
            while True:
                gpu = (
                    None
                    if spec.gpu_command is None
                    else self._ops.gpu_used_mib(spec.gpu_command, spec.gpu_timeout_seconds)
                )
                ram = self._ops.free_ram_mb()
                up = [p for p in ports if self._ops.port_listening(p, spec.probe_timeout_seconds)]
                row = {
                    "at": datetime.now(UTC).isoformat(),
                    "gpu_used_mib": gpu,
                    "free_ram_mb": round(ram),
                    "ports_listening": up,
                }
                handle.write(json.dumps(row) + "\n")
                handle.flush()
                count += 1
                seen.update(up)
                peak_gpu = (
                    gpu if gpu is not None and (peak_gpu is None or gpu > peak_gpu) else peak_gpu
                )
                low_ram = ram if low_ram is None or ram < low_ram else low_ram
                if self._ops.now() >= end:
                    break
                self._ops.sleep(spec.interval_seconds)
        summary = {
            "samples": count,
            "peak_gpu_used_mib": peak_gpu,
            "min_free_ram_mb": None if low_ram is None else round(low_ram),
            "ports_seen_listening": sorted(seen),
        }
        (log_dir / "sample-summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--project-root", type=Path, default=Path("."))
    parser.add_argument("--config", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("up")
    sample = sub.add_parser("sample")
    sample.add_argument("--log-dir", type=Path, required=True)
    sample.add_argument("--duration-seconds", type=float, required=True)
    down = sub.add_parser("down")
    down.add_argument("--log-dir", type=Path, required=True)
    return parser


def run(argv: Sequence[str], ops_factory: Callable[[Path], HostOps] | None = None) -> int:
    args = _parser().parse_args(list(argv))
    root = args.project_root.resolve(strict=True)
    paths = ProjectPaths(root)
    try:
        settings = load_settings(paths, args.config)
        factory = ops_factory or (lambda base: RealOps(base, project_environment(base)))
        launcher = Launcher(settings, paths, factory(root))
        if args.command == "up":
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            log_dir, report = launcher.up(stamp)
            print(json.dumps({"log_dir": log_dir.relative_to(root).as_posix(), "services": report}))
        elif args.command == "sample":
            if args.duration_seconds <= 0:
                raise LaunchError("duration_invalid")
            print(
                json.dumps(launcher.sample(launcher.log_dir(args.log_dir), args.duration_seconds))
            )
        else:
            result = launcher.down(launcher.log_dir(args.log_dir))
            print(json.dumps(result))
            return 2 if result["ports_still_listening"] or result["stop_failed"] else 0
    except LaunchError as error:
        print(json.dumps({"error": error.code}))
        return 2
    return 0


def main() -> int:
    try:
        return run(sys.argv[1:])
    except Exception as error:
        print(json.dumps({"error": "unexpected", "type": type(error).__name__}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
