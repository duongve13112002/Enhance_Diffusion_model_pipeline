"""Rebuild the configured Knowledge index through its curator API (R-261)."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from image_correction.config import ResolvedRuntimeSettings, load_service_settings
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.knowledge_api import (
    INDEX_BUILD_FAILURE_CODES,
    IndexStatus,
    ReaderBudgetTransition,
)
from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings
from image_correction.paths import ProjectPaths
from image_correction.process_origin import child_origin_environment
from image_correction.sam3_process_ownership import linux_process_group_ids
from image_correction.service_boundary import load_inbound_security
from image_correction.service_drain import DRAIN_PATH

if TYPE_CHECKING or __package__:
    from scripts.r3_e2e.test_ui_launch import (
        LaunchError,
        RealOps,
        process_identity,
        project_environment,
        wait_healthy,
    )
else:
    from test_ui_launch import (
        LaunchError,
        RealOps,
        process_identity,
        project_environment,
        wait_healthy,
    )

INDEX_PATH = "/knowledge-v1/index"
IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
BUILD_ID = re.compile(r"build-[0-9a-f]{32}")
SNAPSHOT_ID = re.compile(r"snapshot-[0-9a-f]{24}")
ETAG = re.compile(r'"[0-9a-f]{64}"')
ERROR_CODES = frozenset(
    {
        "idempotency_conflict",
        "index_build_in_progress",
        "index_candidate_pending",
        "index_build_not_ready",
        "index_etag_mismatch",
        "index_candidate_missing",
        "index_candidate_invalid",
        "index_transition_pointer_changed",
        "store_transfer_reader_off_or_missing",
        "store_transfer_reader_unavailable",
    }
)


class RebuildError(RuntimeError):
    """Operator-safe errors contain fixed codes and validated operation IDs only."""


@dataclass(frozen=True)
class Listener:
    name: str
    profile: Path
    port: int
    request_seconds: float
    response_bytes: int
    graceful_seconds: float
    authorization: str | None = field(repr=False)
    reader_budget_transition: ReaderBudgetTransition | None = None

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def headers(self) -> dict[str, str]:
        return {} if self.authorization is None else {"Authorization": self.authorization}


@dataclass(frozen=True)
class Timeouts:
    startup: float
    poll: float
    shutdown: float
    build: float


@dataclass(frozen=True)
class Child:
    listener: Listener
    pid: int
    identity: str
    descendants: dict[int, str] = field(default_factory=dict, compare=False, repr=False)


@dataclass
class Operation:
    key: str
    build_id: str | None = None
    activated: str | None = None
    service_failure_code: str | None = None


class Http:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    def request(
        self,
        listener: Listener,
        method: str,
        path: str,
        headers: Mapping[str, str],
        seconds: float,
    ) -> tuple[int, bytes]:
        return asyncio.run(self._request(listener, method, path, headers, seconds))

    async def _request(
        self,
        listener: Listener,
        method: str,
        path: str,
        headers: Mapping[str, str],
        seconds: float,
    ) -> tuple[int, bytes]:
        try:
            async with (
                asyncio.timeout(seconds),
                httpx.AsyncClient(
                    follow_redirects=False, trust_env=False, transport=self._transport
                ) as client,
                client.stream(
                    method,
                    listener.origin + path,
                    headers={**headers, "Accept-Encoding": "identity"},
                    timeout=seconds,
                ) as response,
            ):
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise RebuildError("response_encoding_refused")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > listener.response_bytes:
                        raise RebuildError("response_too_large")
                    data.extend(chunk)
                return response.status_code, bytes(data)
        except (TimeoutError, httpx.TimeoutException):
            code = "mutation_timeout_check_status" if method == "POST" else "request_timeout"
            raise RebuildError(code) from None
        except httpx.HTTPError:
            code = "mutation_transport_check_status" if method == "POST" else "transport_failed"
            raise RebuildError(code) from None


class RebuildHost(RealOps):
    """Use the E2E launcher's ownership and teardown, with a bind-ownership check."""

    def port_free(self, port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if sys.platform == "win32":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                return False
            return True

    def owns_listener(self, child: Child, seconds: float) -> bool:
        if self.exited(child.pid) or process_identity(child.pid) != child.identity:
            return False
        port = child.listener.port
        if sys.platform == "win32":
            deadline = self.now() + seconds
            tree = self.windows_tree(child)
            if not tree:
                return False
            output = subprocess.run(
                [str(Path(os.environ["SYSTEMROOT"]) / "System32/netstat.exe"), "-ano", "-p", "TCP"],
                capture_output=True,
                timeout=_remaining(self, deadline, seconds, "ownership_timeout"),
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ).stdout
            endpoint = f"127.0.0.1:{port}".encode("ascii")
            found = False
            for line in output.splitlines():
                parts = line.split()
                if len(parts) == 5 and parts[:3] == [b"TCP", endpoint, b"0.0.0.0:0"]:
                    owner = int(parts[-1]) if parts[-1].isdigit() else 0
                    if owner not in tree or process_identity(owner) != tree[owner]:
                        return False
                    found = True
            return found and process_identity(child.pid) == child.identity
        proc = Path("/proc") / str(child.pid)
        address = f"0100007F:{port:04X}"
        try:
            with (proc / "net/tcp").open(encoding="ascii") as table:
                listening = {
                    f"socket:[{parts[9]}]"
                    for line in table
                    if len(parts := line.split()) >= 10 and parts[1] == address and parts[3] == "0A"
                }
            return bool(listening) and any(
                _linux_owns_socket(child, pid, listening)
                for pid in linux_process_group_ids(child.pid)
            )
        except FileNotFoundError:
            return False

    def windows_tree(self, child: Child) -> dict[int, str]:
        """Observe only live descendants of the recorded launcher generation."""
        if self.exited(child.pid) or process_identity(child.pid) != child.identity:
            return {}
        by_parent: dict[int, list[int]] = {}
        for pid, parent in _windows_parent_pids().items():
            by_parent.setdefault(parent, []).append(pid)
        tree = {child.pid: child.identity}
        pending = [child.pid]
        for parent in pending:
            for pid in by_parent.get(parent, ()):
                if pid in tree:
                    continue
                identity = process_identity(pid)
                # A child of an earlier generation can retain the same numeric parent PID.
                if identity is not None and int(identity) >= int(tree[parent]):
                    tree[pid] = identity
                    pending.append(pid)
        if process_identity(child.pid) != child.identity:
            return {}
        child.descendants.update((pid, tree[pid]) for pid in pending[1:])
        return tree

    def tree_exited(self, child: Child) -> bool:
        if not self.exited(child.pid):
            return False
        if sys.platform == "win32":
            return all(
                process_identity(pid) != identity for pid, identity in child.descendants.items()
            )
        return not self._group_alive(child.pid)

    def stop_windows_descendants(self, child: Child, deadline: float, poll: float) -> None:
        """Stop recorded generations still running after the launcher has been stopped."""
        failed = False
        for pid, identity in reversed(child.descendants.items()):
            try:
                if process_identity(pid) == identity:
                    seconds = deadline - self.now()
                    if seconds <= 0:
                        raise RebuildError("descendant_stop_timeout")
                    self.kill_tree(pid, identity, seconds, seconds / 2, min(poll, seconds / 2))
            except (LaunchError, OSError, RebuildError, subprocess.SubprocessError):
                failed = True
        if failed:
            raise RebuildError("owned_descendant_cleanup_failed")

    def stop_owned_process(self, child: Child, seconds: float) -> None:
        """Reap the recorded single-process service if the tree launcher cannot stop it."""
        process = self._children.get(child.pid)
        if process is None:
            raise RebuildError("owned_child_handle_missing")
        if process.poll() is None:
            process.kill()
        process.wait(timeout=seconds)


def _fd_target(path: Path) -> str:
    try:
        return os.readlink(path)
    except FileNotFoundError:
        return ""


def _linux_owns_socket(child: Child, pid: int, listening: set[str]) -> bool:
    try:
        group = os.getpgid(pid)  # type: ignore[attr-defined,unused-ignore]
        session = os.getsid(pid)  # type: ignore[attr-defined,unused-ignore]
        if group != child.pid or session != child.pid:
            return False
        identity = process_identity(pid)
        found = any(
            _fd_target(path) in listening for path in (Path("/proc") / str(pid) / "fd").iterdir()
        )
    except (FileNotFoundError, ProcessLookupError):
        return False
    return (
        found
        and identity is not None
        and process_identity(pid) == identity
        and process_identity(child.pid) == child.identity
    )


def _windows_parent_pids() -> dict[int, int]:
    """Enumerate process IDs and parents from one Win32 Toolhelp snapshot."""

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD),
            ("default_heap", ctypes.c_size_t),
            ("module", wintypes.DWORD),
            ("threads", wintypes.DWORD),
            ("parent_pid", wintypes.DWORD),
            ("priority", wintypes.LONG),
            ("flags", wintypes.DWORD),
            ("exe", wintypes.WCHAR * wintypes.MAX_PATH),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    snapshot.restype = wintypes.HANDLE
    first, following = kernel.Process32FirstW, kernel.Process32NextW
    for call in (first, following):
        call.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
        call.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if handle == ctypes.c_void_p(-1).value:
        raise OSError("Windows process snapshot failed")
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        if not first(handle, ctypes.byref(entry)):
            raise OSError("Windows process enumeration failed")
        parents: dict[int, int] = {}
        while True:
            parents[entry.pid] = entry.parent_pid
            if not following(handle, ctypes.byref(entry)):
                # ERROR_NO_MORE_FILES marks the end of the snapshot.
                if ctypes.get_last_error() != 18:  # type: ignore[attr-defined,unused-ignore]
                    raise OSError("Windows process enumeration was incomplete")
                return parents
    finally:
        kernel.CloseHandle(handle)


def _object(data: bytes) -> object:
    return loads_bounded(data, max_depth=MAX_REQUEST_JSON_DEPTH)


def _status(
    http: Http,
    listener: Listener,
    method: str,
    path: str,
    headers: Mapping[str, str],
    seconds: float,
) -> IndexStatus:
    status, data = http.request(
        listener, method, INDEX_PATH + path, {**listener.headers(), **headers}, seconds
    )
    if status != 200:
        try:
            body = _object(data)
            error = body.get("error") if isinstance(body, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
        except ValueError:
            code = None
        if isinstance(code, str) and code in ERROR_CODES:
            raise RebuildError(code)
        raise RebuildError(f"index_http_{status}")
    try:
        result = validate_json_bounded(IndexStatus, data, max_depth=MAX_REQUEST_JSON_DEPTH)
    except ValueError:
        raise RebuildError("index_status_invalid") from None
    if result.build_id is not None and not BUILD_ID.fullmatch(result.build_id):
        raise RebuildError("index_build_id_invalid")
    if any(
        value is not None and not SNAPSHOT_ID.fullmatch(value)
        for value in (result.active_revision, result.candidate_revision)
    ) or not ETAG.fullmatch(result.etag):
        raise RebuildError("index_status_invalid")
    return result


def _remaining(host: RealOps, deadline: float, ceiling: float, error: str) -> float:
    seconds = min(deadline - host.now(), ceiling)
    if seconds <= 0:
        raise RebuildError(error)
    return seconds


@contextmanager
def _defer_interrupt() -> Iterator[None]:
    """Record Ctrl-C while a process is being acquired or released."""
    interrupted = False

    def remember(_signum: int, _frame: FrameType | None) -> None:
        nonlocal interrupted
        interrupted = True

    previous = signal.signal(signal.SIGINT, remember)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)
        if interrupted and sys.exception() is None:
            raise KeyboardInterrupt


def _start(
    host: RebuildHost,
    http: Http,
    children: list[Child],
    listener: Listener,
    timeouts: Timeouts,
    logs: Path,
) -> None:
    if not host.port_free(listener.port):
        raise RebuildError(f"{listener.name}_port_in_use")

    def record(pid: int, identity: str) -> None:
        if not identity:
            raise RebuildError("child_identity_unavailable")
        children.append(Child(listener, pid, identity))

    command = [
        "-m",
        "image_correction",
        listener.name,
        "--project-root",
        ".",
        "--config",
        str(listener.profile),
    ]
    transition = listener.reader_budget_transition
    if transition is not None:
        command.extend(
            (
                "--reader-budget-transition",
                f"{transition.snapshot_id}:{transition.previous_max_calls}",
            )
        )
    with _defer_interrupt():
        pid = host.spawn(
            command,
            logs / f"{listener.name}.out.log",
            logs / f"{listener.name}.err.log",
            record,
            {},  # nothing is added to the host's child environment
        )
    child = children[-1]

    def probe(seconds: float) -> bool:
        deadline = host.now() + seconds
        try:
            if not host.owns_listener(child, seconds):
                return False
            status, data = http.request(
                listener,
                "GET",
                "/health",
                {},
                _remaining(host, deadline, seconds, "health_timeout"),
            )
            body = _object(data) if status == 200 else None
        except (LaunchError, OSError, RebuildError, ValueError, subprocess.SubprocessError):
            return False
        embedding = listener.name == "embedding-serve"
        service = "managed-embedding" if embedding else "knowledge-curator"
        alive = ("alive",) if embedding else ("alive", "degraded")
        return (
            isinstance(body, dict)
            and body.get("service") == service
            and body.get("status") in alive
        )

    try:
        wait_healthy(
            host,
            pid,
            probe,
            timeout_seconds=timeouts.startup,
            probe_timeout_seconds=listener.request_seconds,
            poll_seconds=timeouts.poll,
        )
    except LaunchError as error:
        suffix = "exited" if error.code == "service_exited" else "startup_timeout"
        raise RebuildError(f"{listener.name}_{suffix}") from None


def _stop(host: RebuildHost, http: Http, child: Child, timeouts: Timeouts) -> None:
    deadline = host.now() + timeouts.shutdown
    listener = child.listener
    grace = min(listener.graceful_seconds, timeouts.shutdown - timeouts.poll)
    if sys.platform == "win32":
        # A failed refresh still permits stopping the recorded root and known descendants.
        with suppress(LaunchError, OSError):
            host.windows_tree(child)
    if sys.platform == "win32" and grace > 0:
        drain_deadline = host.now() + grace
        try:
            if host.owns_listener(child, _remaining(host, drain_deadline, grace, "drain_timeout")):
                status, _ = http.request(
                    listener,
                    "POST",
                    DRAIN_PATH,
                    listener.headers(),
                    _remaining(host, drain_deadline, listener.request_seconds, "drain_timeout"),
                )
                if status == 202:
                    while not host.tree_exited(child) and host.now() < drain_deadline:
                        host.sleep(min(timeouts.poll, drain_deadline - host.now()))
        except (LaunchError, RebuildError, OSError, subprocess.SubprocessError):
            pass  # Fall through to the launcher's owned process-tree stop.
    stop_wait = max(0.0, deadline - host.now()) or min(timeouts.poll, timeouts.shutdown)
    try:
        host.kill_tree(
            child.pid,
            child.identity,
            max(0.0, min(grace, stop_wait)),
            stop_wait / 2 if sys.platform == "win32" else stop_wait,
            min(timeouts.poll, stop_wait),
        )
    except (LaunchError, OSError, subprocess.SubprocessError):
        host.stop_owned_process(child, min(timeouts.poll, stop_wait))
    finally:
        if sys.platform == "win32":
            host.stop_windows_descendants(child, deadline, timeouts.poll)
    while not host.tree_exited(child):
        host.sleep(_remaining(host, deadline, timeouts.poll, f"{listener.name}_cleanup_failed"))


def _failure_reason(status: IndexStatus) -> str | None:
    if status.state == "failed" and status.failure_code in INDEX_BUILD_FAILURE_CODES:
        return status.failure_code
    return None


def _rebuild(
    host: RebuildHost,
    http: Http,
    children: list[Child],
    operation: Operation,
    timeouts: Timeouts,
) -> IndexStatus:
    listener = children[-1].listener

    def request(method: str, path: str, headers: Mapping[str, str], deadline: float) -> IndexStatus:
        for child in children:
            if not host.owns_listener(
                child,
                _remaining(host, deadline, child.listener.request_seconds, "index_wait_timeout"),
            ):
                raise RebuildError(f"{child.listener.name}_ownership_lost")
        seconds = _remaining(host, deadline, listener.request_seconds, "index_wait_timeout")
        return _status(http, listener, method, path, headers, seconds)

    submitted = request(
        "POST",
        "/builds",
        {"Idempotency-Key": operation.key},
        host.now() + listener.request_seconds,
    )
    operation.build_id = submitted.build_id
    if operation.build_id is None:
        raise RebuildError("index_build_id_invalid")
    if submitted.state == "failed":
        operation.service_failure_code = _failure_reason(submitted)
        raise RebuildError("index_build_failed")
    if submitted.state == "idle" and submitted.active_revision is not None:
        operation.activated = submitted.active_revision
    else:
        deadline = host.now() + timeouts.build
        while True:
            status = request("GET", "/status", {}, deadline)
            if status.build_id != operation.build_id:
                raise RebuildError("index_build_changed")
            if status.state == "ready" and status.candidate_revision is not None:
                break
            if status.state != "building":
                if status.state == "failed":
                    operation.service_failure_code = _failure_reason(status)
                    raise RebuildError("index_build_failed")
                raise RebuildError("index_not_ready")
            host.sleep(_remaining(host, deadline, timeouts.poll, "index_wait_timeout"))
        activated = request(
            "POST",
            f"/builds/{operation.build_id}/activate",
            {"If-Match": status.etag},
            host.now() + listener.request_seconds,
        )
        if (
            activated.build_id != operation.build_id
            or activated.state != "idle"
            or activated.active_revision != status.candidate_revision
        ):
            raise RebuildError("activation_unconfirmed_check_status")
        operation.activated = activated.active_revision
    confirmed = request("GET", "/status", {}, host.now() + listener.request_seconds)
    if confirmed.active_revision != operation.activated:
        raise RebuildError("activated_revision_changed")
    if confirmed.catalogue_coverage is None:
        raise RebuildError("activated_coverage_unavailable")
    return confirmed


def _owned_rebuild(
    host: RebuildHost,
    http: Http,
    listeners: Sequence[Listener],
    timeouts: Timeouts,
    operation: Operation,
    logs: Path,
    cleanup_failures: list[str],
) -> IndexStatus:
    for listener in listeners:
        if not host.port_free(listener.port):
            raise RebuildError(f"{listener.name}_port_in_use")
    logs.mkdir()
    children: list[Child] = []
    try:
        for listener in listeners:
            _start(host, http, children, listener, timeouts, logs)
        return _rebuild(host, http, children, operation, timeouts)
    finally:
        with _defer_interrupt():
            for child in reversed(children):
                try:
                    _stop(host, http, child, timeouts)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    cleanup_failures.append(child.listener.name)


def _authorization(resolved: ResolvedRuntimeSettings, key: str | None, tls: object) -> str | None:
    if key is None:
        return None
    header = load_inbound_security(
        resolved.project_paths, inbound_api_key_file=key, tls=tls, credential_context=resolved
    ).bearer_authorization()
    return None if header is None else header.decode("ascii")


def _profiles(args: argparse.Namespace) -> tuple[Sequence[Listener], float]:
    resolved = load_service_settings(args.config, args.project_root, "knowledge")
    knowledge_settings = resolved.settings.knowledge
    if (
        not args.dry_run
        and knowledge_settings is not None
        and knowledge_settings.index.verification_reader_model_id is not None
    ):
        raise RebuildError("store_transfer_reader_unavailable")
    runtime = assemble_knowledge_runtime_settings(resolved)
    api = runtime.api
    if api.bind_host != "127.0.0.1" or api.tls.mode != "none" or not api.enable_index:
        raise RebuildError("knowledge_loopback_index_required")
    if api.gateway_actor_id is None and (
        api.trusted_gateway_required or api.development_actor_id is None
    ):
        raise RebuildError("curator_identity_unavailable")
    if api.gateway_actor_id is not None and api.inbound_api_key_file is None:
        raise RebuildError("curator_key_path_required")
    assert resolved.config_path is not None
    knowledge = Listener(
        "knowledge-serve",
        resolved.config_path,
        api.port,
        api.public_request_timeout_ms / 1000,
        api.max_response_bytes,
        api.server_graceful_shutdown_seconds,
        _authorization(resolved, api.inbound_api_key_file, api.tls),
        getattr(args, "reader_budget_transition", None),
    )
    if args.dry_run:
        return (knowledge,), runtime.build_timeout_seconds

    embedding = load_service_settings(args.embedding_profile, args.project_root, "embedding")
    external = runtime.external_embedding
    served = embedding.settings.embedding
    if external is None or served is None:
        raise RebuildError("external_embedding_profile_required")
    binding = external.config
    listener = served.api
    if (
        listener.bind_host != "127.0.0.1"
        or listener.port is None
        or listener.port == knowledge.port
        or listener.tls is None
        or listener.tls.mode != "none"
        or listener.request_timeout_seconds is None
        or listener.max_response_bytes is None
        or listener.server_graceful_shutdown_seconds is None
    ):
        raise RebuildError("embedding_loopback_listener_required")
    endpoint = urlsplit(binding.base_url)
    if (
        len(binding.endpoints) > 1
        or endpoint.scheme != "http"
        or endpoint.hostname != listener.bind_host
        or endpoint.port != listener.port
        or endpoint.path.rstrip("/") != "/v1"
        or external.family != served.engine.family
        or binding.model != served.engine.model
        or binding.dimensions != served.engine.dimensions
    ):
        raise RebuildError("embedding_profile_binding_mismatch")
    assert embedding.config_path is not None
    embed = Listener(
        "embedding-serve",
        embedding.config_path,
        listener.port,
        listener.request_timeout_seconds,
        listener.max_response_bytes,
        listener.server_graceful_shutdown_seconds,
        _authorization(embedding, listener.inbound_api_key_file, listener.tls),
    )
    return (embed, knowledge), runtime.build_timeout_seconds


def _seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite duration")
    return seconds


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True, help="Knowledge service profile")
    parser.add_argument("--embedding-profile", type=Path, help="Standalone embedding profile")
    parser.add_argument("--log-root", type=Path, help="Existing project-local run log directory")
    parser.add_argument("--startup-timeout-seconds", type=_seconds)
    parser.add_argument("--poll-seconds", type=_seconds)
    parser.add_argument("--shutdown-timeout-seconds", type=_seconds)
    parser.add_argument("--idempotency-key")
    parser.add_argument(
        "--reader-budget-transition",
        type=ReaderBudgetTransition.parse,
        metavar="SNAPSHOT_ID:PREVIOUS_MAX_CALLS",
    )
    parser.add_argument("--dry-run", action="store_true", help="Read existing status via GET only")
    args = parser.parse_args(argv)
    if args.dry_run:
        if args.idempotency_key is not None:
            parser.error("--idempotency-key requires a rebuild")
        if args.reader_budget_transition is not None:
            parser.error("--reader-budget-transition requires a rebuild")
    else:
        for option in (
            "embedding_profile",
            "log_root",
            "startup_timeout_seconds",
            "poll_seconds",
            "shutdown_timeout_seconds",
        ):
            if getattr(args, option) is None:
                parser.error(f"--{option.replace('_', '-')} is required for a rebuild")
    if args.idempotency_key is not None and not IDEMPOTENCY_KEY.fullmatch(args.idempotency_key):
        parser.error("invalid --idempotency-key")
    return args


def child_environment(root: Path) -> dict[str, str]:
    """The child environment: project-only temp/site pinned to this process's package root."""

    return {**project_environment(root), **child_origin_environment()}


def run(argv: Sequence[str] | None = None) -> int:
    args = _parse(argv)
    cleanup_failures: list[str] = []
    operation = None if args.dry_run else Operation(args.idempotency_key or uuid4().hex)
    logs: Path | None = None
    try:
        paths = ProjectPaths(args.project_root)
        if Path(sys.prefix).resolve() != paths.resolve(".venv", approved_directories={".venv"}):
            raise RebuildError("project_venv_required")
        listeners, build_seconds = _profiles(args)
        http = Http()
        if operation is None:
            listener = listeners[0]
            status = _status(http, listener, "GET", "/status", {}, listener.request_seconds)
        else:
            base = paths.resolve(args.log_root, approved_directories={"runs"}, require_exists=True)
            if not base.is_dir():
                raise RebuildError("run_log_directory_required")
            logs = base / f"knowledge-index-rebuild-{uuid4().hex}"
            status = _owned_rebuild(
                RebuildHost(paths.root, child_environment(paths.root)),
                http,
                listeners,
                Timeouts(
                    args.startup_timeout_seconds,
                    args.poll_seconds,
                    args.shutdown_timeout_seconds,
                    build_seconds,
                ),
                operation,
                logs,
                cleanup_failures,
            )
            if cleanup_failures:
                raise RebuildError("owned_child_cleanup_failed")
    except KeyboardInterrupt:
        _print_failure("interrupted_check_status", operation, logs, cleanup_failures)
        return 130
    except RebuildError as error:
        _print_failure(str(error), operation, logs, cleanup_failures)
        return 2
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        _print_failure("setup_or_host_operation_failed", operation, logs, cleanup_failures)
        return 2
    payload = {
        "snapshot_id": status.active_revision,
        "state": status.state,
        "build_id": status.build_id,
        "service_failure_code": _failure_reason(status),
        "coverage": None
        if status.catalogue_coverage is None
        else status.catalogue_coverage.aggregate(),
    }
    print(json.dumps(payload))
    return 0


def _print_failure(
    code: str, operation: Operation | None, logs: Path | None, cleanup_failures: list[str]
) -> None:
    print(
        json.dumps(
            {
                "error": code,
                "build_id": None if operation is None else operation.build_id,
                "service_failure_code": None
                if operation is None
                else operation.service_failure_code,
                "idempotency_key": None if operation is None else operation.key,
                "activated_snapshot_id": None if operation is None else operation.activated,
                "log_directory": None if logs is None else logs.name,
                "cleanup_failed": cleanup_failures,
            }
        ),
        file=sys.stderr,
    )


if __name__ == "__main__":
    raise SystemExit(run())
