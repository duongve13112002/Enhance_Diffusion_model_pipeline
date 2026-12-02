"""Crash-surviving Windows ownership of native Qwen processes and host GPU locks."""

from __future__ import annotations

import ctypes
import json
import math
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, cast

from image_correction.json_depth import loads_bounded

from .gpu_lease import (
    GpuLease,
    GpuLeaseConflictError,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
    GpuSharingMode,
    require_local_lease_directory,
)
from .paths import resolve_project_path, resolve_project_root
from .process_origin import child_origin_environment, require_parent_origin
from .sam3_process_ownership import ProcessOwnershipError, WindowsJob, WindowsOwnedProcess
from .wait_limits import bounded_wait

# Two Windows API text blocks of <32767 UTF-16 units, each with up to six JSON bytes per unit.
_FRAME_BYTES = 512 * 1024
_FRAME_DEPTH = 3


def _encode_custodian_frame(document: Mapping[str, object]) -> bytes:
    frame = json.dumps(document, ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"
    if len(frame) > _FRAME_BYTES:
        raise ProcessOwnershipError("Qwen custodian frame exceeds its wire bound")
    return frame


def _receive(pipe: BinaryIO) -> dict[str, Any] | None:
    raw = pipe.readline(_FRAME_BYTES + 1)
    if not raw:
        return None
    if len(raw) > _FRAME_BYTES or not raw.endswith(b"\n"):
        raise ProcessOwnershipError("Qwen custodian frame is incomplete or oversized")
    document = loads_bounded(raw, max_depth=_FRAME_DEPTH)
    if not isinstance(document, dict):
        raise ProcessOwnershipError("Qwen custodian frame is invalid")
    return document


def _write(pipe: BinaryIO, frame: bytes) -> None:
    remaining = memoryview(frame)
    while remaining:
        written = pipe.write(remaining)
        if not written:
            raise ProcessOwnershipError("Qwen custodian pipe closed during write")
        remaining = remaining[written:]
    pipe.flush()


@dataclass
class _Command:
    document: dict[str, object]
    accept: Callable[[dict[str, Any]], None] | None
    recovery: bool = False
    reply: queue.Queue[dict[str, Any] | None] = field(default_factory=queue.Queue)


class WindowsProcessMonitor:
    """A wait-only handle for the child still referenced by the custodian's own handle."""

    _kernel: ctypes.CDLL
    _lock: threading.Lock
    _handle: int | None

    def __init__(self, pid: int) -> None:
        if sys.platform != "win32":
            raise ProcessOwnershipError("Windows process monitoring is unavailable")
        from ctypes import wintypes

        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self._kernel.OpenProcess.restype = wintypes.HANDLE
        self._kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._kernel.WaitForSingleObject.restype = wintypes.DWORD
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel.CloseHandle.restype = wintypes.BOOL
        self._lock = threading.Lock()
        self._handle = self._kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only.
        if not self._handle:
            raise ProcessOwnershipError("Qwen owned process wait handle is unavailable")

    def poll(self) -> int | None:
        with self._lock:
            if self._handle is None:
                return 0
            state = self._kernel.WaitForSingleObject(self._handle, 0)
        if state == 0:
            return 0
        if state == 0x102:  # WAIT_TIMEOUT
            return None
        raise ProcessOwnershipError("Qwen child wait-handle query failed")

    def close(self) -> None:
        with self._lock:
            if self._handle is not None:
                if not self._kernel.CloseHandle(self._handle):
                    raise ProcessOwnershipError("Qwen child wait handle did not close")
                self._handle = None


class WindowsQwenCustody:
    """Own one actual host lease across all Qwen Jobs in a supervisor or replica pool."""

    _owner: subprocess.Popen[bytes]
    _requests: queue.Queue[_Command | None]
    _io: threading.Thread
    _lock: threading.Lock
    _closed: bool
    _registration_lock: threading.Lock
    _next_id: int
    _next_serial: int
    _shutdown: float
    _python: Path
    _lease_observation: tuple[GpuLeaseManager, Sequence[int]] | None

    def __init__(
        self,
        python: Path,
        root: Path,
        environment: Mapping[str, str],
        *,
        seconds: float,
        shutdown_seconds: float,
        poll_seconds: float,
        lease: tuple[GpuLeaseManager, Sequence[int]] | None = None,
        deadline: float | None = None,
    ) -> None:
        if sys.platform != "win32":
            raise ProcessOwnershipError("Windows Qwen custody is unavailable")
        limit = time.monotonic() + seconds
        if deadline is not None:
            limit = min(limit, deadline)
        policy = None
        if lease is not None:
            manager, ids = lease
            if manager.policy.budget is not None:
                raise ProcessOwnershipError("Qwen custody does not support budgeted GPU sharing")
            policy = {
                "mode": manager.policy.mode,
                "directory": str(manager.policy.directory),
                "timeout": manager.policy.timeout_seconds,
                "label": manager.policy.label,
                "ids": list(ids),
            }
        initial = {"lease": policy, "shutdown": shutdown_seconds, "poll": poll_seconds}
        if limit <= time.monotonic():
            raise GpuLeaseTimeoutError("Qwen custody startup budget expired")
        system = {
            name: value
            for name, value in environment.items()
            if name.upper() in {"SYSTEMROOT", "WINDIR"}
        }
        local = {
            name: environment[name] for name in ("TEMP", "TMP", "TMPDIR") if name in environment
        }
        child_env = {
            **system,
            **local,
            **child_origin_environment(),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self._owner = subprocess.Popen(
            [str(python), "-B", "-m", "image_correction.qwen_process_custody"],
            cwd=root,
            env=child_env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert self._owner.stdin is not None and self._owner.stdout is not None
        self._requests = queue.Queue()
        self._io = threading.Thread(target=self._exchange, daemon=True)
        self._lock = threading.Lock()
        self._closed = False
        self._registration_lock = threading.Lock()
        self._next_id = 0
        self._next_serial = 0
        self._shutdown = shutdown_seconds
        self._python = python
        self._lease_observation = None
        try:
            self._io.start()
            if lease is None:
                self._request(initial, limit)
            else:
                manager, ids = lease
                manager.observe_custodied_acquire(ids, lambda: self._acquire_reply(initial, limit))
                self._lease_observation = manager, tuple(ids)
        except BaseException:
            # Until this returns, the custodian has no permission to launch a worker.
            self._close_input()
            with suppress(subprocess.TimeoutExpired):
                self._owner.wait(timeout=bounded_wait(shutdown_seconds))
            raise

    def _acquire_reply(self, initial: Mapping[str, object], deadline: float) -> None:
        try:
            self._request(initial, deadline)
        except ProcessOwnershipError as error:
            if time.monotonic() >= deadline:
                raise GpuLeaseTimeoutError("Qwen custody startup budget expired") from error
            raise

    def _close_input(self) -> None:
        if not self._closed:
            self._closed = True
            self._requests.put(None)
            assert self._owner.stdin is not None
            self._owner.stdin.close()

    def _exchange(self) -> None:
        source, sink = self._owner.stdout, self._owner.stdin
        assert source is not None and sink is not None
        while (command := self._requests.get()) is not None:
            document = command.document
            now = time.monotonic()
            if command.recovery:
                document["deadline"] = now + self._shutdown * 2
            if cast(float, document["deadline"]) <= now:
                command.reply.put({"status": "error"})
                continue
            try:
                frame = _encode_custodian_frame(document)
            except (ValueError, ProcessOwnershipError):
                command.reply.put({"status": "error"})
                continue
            try:
                _write(cast(BinaryIO, sink), frame)
                reply = _receive(cast(BinaryIO, source))
                if reply is None or any(
                    reply.get(key) != document.get(key) for key in ("id", "serial")
                ):
                    raise ProcessOwnershipError("Qwen custodian returned an uncorrelated reply")
            except (OSError, ValueError, ProcessOwnershipError):
                command.reply.put(None)
                with self._lock:
                    self._close_input()
                return
            if reply.get("status") == "ok" and command.accept is not None:
                try:
                    # The custodian still holds the original process handle at this point.
                    command.accept(reply)
                except (OSError, ValueError, ProcessOwnershipError):
                    reply["status"] = "error"
            command.reply.put(reply)

    def _enqueue(self, command: _Command) -> None:
        if "id" in command.document:
            self._next_serial += 1
            command.document["serial"] = self._next_serial
        self._requests.put(command)

    def _request(
        self,
        document: Mapping[str, object],
        deadline: float,
        *,
        accept: Callable[[dict[str, Any]], None] | None = None,
        recover: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        command = _Command({**document, "deadline": deadline}, accept)
        with self._lock:
            if self._closed:
                raise ProcessOwnershipError("Qwen custodian is closed")
            self._enqueue(command)
        try:
            reply = command.reply.get(timeout=bounded_wait(max(0.0, deadline - time.monotonic())))
        except queue.Empty:
            reply = None
        status = None if reply is None else reply.get("status")
        if status == "ok":
            return
        if status == "timeout":
            raise GpuLeaseTimeoutError("GPU lease wait exceeded its configured timeout")
        if status == "conflict":
            raise GpuLeaseConflictError("a dedicated GPU is held by another process")
        if recover is not None:
            with self._lock:
                if not self._closed:
                    self._enqueue(
                        _Command({"kind": "stop", "id": document["id"]}, recover, recovery=True)
                    )
        raise ProcessOwnershipError("Qwen custodian command failed or exceeded its deadline")

    def register(self) -> WindowsQwenProcess:
        with self._registration_lock:
            if self._closed:
                raise ProcessOwnershipError("Qwen custodian is closed")
            self._next_id += 1
            return WindowsQwenProcess(self, self._next_id)

    def release(self) -> None:
        self.finish(seconds=self._shutdown * 2)

    def finish(self, *, seconds: float) -> None:
        limit = time.monotonic() + seconds
        if not self._lock.acquire(timeout=bounded_wait(seconds)):
            raise ProcessOwnershipError("Qwen custodian is still completing a command")
        try:
            self._close_input()
        finally:
            self._lock.release()
        try:
            code = self._owner.wait(timeout=bounded_wait(max(0.0, limit - time.monotonic())))
        except subprocess.TimeoutExpired as error:
            raise ProcessOwnershipError("Qwen custodian still owns its process trees") from error
        if code:
            raise ProcessOwnershipError("Qwen custodian exited without a complete cleanup proof")
        with self._lock:
            if self._lease_observation is not None:
                manager, ids = self._lease_observation
                manager.observe_custodied_release(ids)
                self._lease_observation = None
        assert self._owner.stdout is not None
        self._owner.stdout.close()


class WindowsQwenProcess:
    """One registration in a Windows custodian's process-tree inventory."""

    def __init__(self, custody: WindowsQwenCustody, identity: int) -> None:
        self._custody = custody
        self._id = identity
        self._monitor: WindowsProcessMonitor | None = None
        self.pid: int | None = None

    def start(
        self,
        command: Sequence[str],
        environment: Mapping[str, str],
        *,
        seconds: float,
    ) -> None:
        limit = time.monotonic() + seconds
        self._custody._request(
            {
                "kind": "spawn",
                "id": self._id,
                "argv": list(command),
                "env": dict(environment),
                "native": Path(command[0]) != self._custody._python,
            },
            limit,
            accept=self._monitor_spawn,
            recover=self._close_monitor,
        )

    def _monitor_spawn(self, reply: dict[str, Any]) -> None:
        pid = reply.get("pid")
        if type(pid) is not int or not 0 < pid <= 0xFFFFFFFF:
            raise ProcessOwnershipError("Qwen custodian returned an invalid child PID")
        self._monitor = WindowsProcessMonitor(pid)
        self.pid = pid

    def poll(self) -> int | None:
        monitor = self._monitor
        return 0 if monitor is None else monitor.poll()

    def stop(self, *, seconds: float) -> None:
        if self._custody._closed:
            self._custody.finish(seconds=seconds)
            self._close_monitor({})
            return
        self._custody._request(
            {"kind": "stop", "id": self._id},
            time.monotonic() + seconds,
            accept=self._close_monitor,
            recover=self._close_monitor,
        )

    def _close_monitor(self, _reply: dict[str, Any]) -> None:
        if self._monitor is not None:
            self._monitor.close()


def _bounded_seconds(value: object) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not (math.isfinite(value) and value > 0)
    ):
        raise ValueError("Qwen custodian timeout is invalid")
    return float(value)


def _acquire(root: Path, initial: dict[str, Any]) -> GpuLease | None:
    values = initial["lease"]
    if values is None:
        return None
    mode = values["mode"]
    if mode not in {"dedicated", "host_lease"}:
        raise ProcessOwnershipError("Qwen custodian lease mode is invalid")
    directory = resolve_project_path(root, values["directory"], approved_directories={".tmp"})
    require_local_lease_directory(directory)
    policy = GpuLeasePolicy(
        cast(GpuSharingMode, mode), directory, values["timeout"], values["label"]
    )
    return GpuLeaseManager(policy).acquire(values["ids"], deadline=initial["deadline"])


def _serve(source: BinaryIO, sink: BinaryIO, root: Path) -> None:
    initial = _receive(source)
    if initial is None:
        return
    shutdown = _bounded_seconds(initial["shutdown"])
    poll = _bounded_seconds(initial["poll"])
    lease: GpuLease | None = None
    jobs: dict[int, tuple[WindowsJob, WindowsOwnedProcess | None]] = {}

    def reap(identity: int, seconds: float) -> None:
        job, worker = jobs[identity]
        job.reap_tree(worker, seconds=seconds, poll_seconds=poll)
        del jobs[identity]

    try:
        try:
            lease = _acquire(root, initial)
        except GpuLeaseTimeoutError:
            _write(sink, _encode_custodian_frame({"status": "timeout"}))
            return
        except GpuLeaseConflictError:
            _write(sink, _encode_custodian_frame({"status": "conflict"}))
            return
        _write(sink, _encode_custodian_frame({"status": "ok"}))
        while (request := _receive(source)) is not None:
            response: dict[str, object] = {
                "status": "ok",
                "id": request.get("id"),
                "serial": request.get("serial"),
            }
            try:
                identity = request["id"]
                serial = request["serial"]
                remaining = max(0.0, request["deadline"] - time.monotonic())
                if (
                    type(identity) is not int
                    or identity < 1
                    or type(serial) is not int
                    or serial < 1
                ):
                    raise ValueError("Qwen custodian command or child identity is invalid")
                if request["kind"] == "spawn" and identity not in jobs:
                    if remaining <= 0:
                        raise ProcessOwnershipError("Qwen native launch deadline expired")
                    job = WindowsJob(retain_reap_handle=True)
                    jobs[identity] = job, None  # Registration precedes creation-time assignment.
                    owned = job.spawn_project_python(
                        project_root=root,
                        argv=request["argv"],
                        cwd=root,
                        env=request["env"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        cleanup_timeout_seconds=shutdown,
                        native_executable=request["native"],
                    )
                    jobs[identity] = job, owned
                    response["pid"] = owned.pid
                elif request["kind"] == "stop":
                    if identity in jobs:
                        reap(identity, min(remaining, shutdown * 2))
                else:
                    raise ValueError("Qwen custodian request is invalid")
            except (OSError, ValueError, ProcessOwnershipError, subprocess.SubprocessError):
                response["status"] = "error"
            _write(sink, _encode_custodian_frame(response))
    finally:
        # On EOF the supervisor is gone or done. A failed proof retries without releasing
        # the actual byte-range lock. Killing this custodian is not ordinary service shutdown.
        while jobs:
            for identity in tuple(jobs):
                try:
                    reap(identity, shutdown)
                except (OSError, ValueError, ProcessOwnershipError, subprocess.SubprocessError):
                    time.sleep(bounded_wait(poll))
        if lease is not None:
            lease.release()


def main() -> int:
    require_parent_origin()
    try:
        _serve(sys.stdin.buffer, sys.stdout.buffer, resolve_project_root(Path.cwd()))
    except BrokenPipeError:
        # The supervisor stopped reading. _serve has already verified/reaped all owned Jobs.
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
