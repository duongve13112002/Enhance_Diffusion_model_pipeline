"""Session runner for option (b): SSH tunnel supervision, remote phases, local E2E and teardown.

The pure, testable parts (profile, host-key pinning, ``ssh`` argument audit, identity checks, the
ledger) are in ``vast_remote``. This module starts processes: it pins the host key, pushes the
session service keys over ``ssh`` stdin, runs the remote hold scripts one phase at a time
(sequential residency), keeps one tunnel up with a bounded reconnect that re-verifies the host
key and every service identity, runs the local R3-E2E generation pass and always tears down
(stop services, verify the GPU is free, pull and verify evidence, scrub, close the tunnel, delete
local session keys). Every process start goes through an injectable executor so the tests run
with fakes. Host-contacting CLI actions (``run``, ``stage`` and ``collect-evidence``) require
explicit ``--confirm-live``.

Instance lifecycle (PM decision): no Vast API call and no Vast key. The session ends by printing
a prominent line that tells the operator to destroy the instance in the Vast console.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import json
import math
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

from image_correction import vast_evidence_pull as evidence_pull
from image_correction import vast_transfer_stage as transfer
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
from image_correction.vast_flow_profile import (
    MAX_JSON_FILE_BYTES,
    TRANSFER_ARCHIVE,
    TRANSFER_MANIFEST,
)
from image_correction.vast_host import (
    FOREIGN_ENV_PREFIXES,
    MAX_PROFILE_BYTES,
    MIB,
    NVIDIA_SMI_QUERY,
    SESSION_START_FILE,
    HostProfile,
    VastHostError,
    effective_cap_bytes,
    load_host_profile,
    parse_nvidia_smi_csv,
    parse_rental_boot_sample,
    parse_rental_start_epoch,
    rental_origin_required,
    resolve_in_root,
)
from image_correction.vast_remote import (
    ENDPOINT_KINDS,
    LABEL_TEST_DOUBLE,
    Endpoint,
    HostKey,
    HostKeyMismatchError,
    HostKeyPin,
    Ledger,
    RemoteProfile,
    ServiceSpec,
    VastRemoteError,
    audit_ssh_argv,
    generate_service_key,
    keyscan_argv,
    known_hosts_text,
    load_remote_profile,
    make_endpoint,
    parse_fingerprint,
    parse_keyscan_output,
    parse_remote_profile,
    pin_from_fingerprint,
    pin_from_scans,
    port_is_free,
    remote_background,
    remote_command,
    remote_deadline_minutes,
    remote_env,
    remote_exec_argv,
    render_local_profile,
    sha256_file,
    tunnel_argv,
    validate_against_host,
    validate_deadline_minutes,
    vast_host_argv,
    verify_endpoint_identity,
    write_local_key,
)

# protocol-bound: result labels of a session report besides the profile's live label.
LABEL_UNVERIFIED_HOST = "unverified-host"
REPORT_SCHEMA = "vast-remote-report-v1"
# protocol-bound: step outcomes.
OUTCOMES = ("passed", "failed", "not_run")
EXIT_INTERRUPTED = 130  # conventional exit status of a SIGINT-terminated command
# protocol-bound: the exit status ssh itself uses for a connection or authentication failure.
SSH_FAILURE_EXIT = 255
# protocol-bound: polling granularity of local waits (not a deployment choice).
_POLL_SECONDS = 0.5
# protocol-bound: how long a terminated child gets before it is killed, in poll intervals.
_STOP_GRACE_POLLS = 20
_RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,47}$")
_REMOTE_EVIDENCE_PATH = evidence_pull.EVIDENCE_PATH
_FIND_ROW = re.compile(r"^(\d{1,12}) (\S+)$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
# safety-bound: environment names that never reach an ssh child (agent socket and providers).
_DROPPED_ENV_NAMES = ("SSH_AUTH_SOCK", "SSH_ASKPASS")
_DROPPED_ENV_PREFIXES = (*FOREIGN_ENV_PREFIXES, "HF_", "HUGGING_FACE", "HUGGINGFACE")
_SESSION_START_REL = ".tmp/vast/session-start-{run_id}"
# Protocol-bound: the pinned holder command passes its absolute work cutoff to the host script.
_HOLD_CUTOFF_ENV = "VAST_HOLD_CUTOFF_EPOCH"
# protocol-bound: shapes accepted by the stage command (git ref, commit id, upload file names).
_BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")
_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{12,40}$")
_UPLOAD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UPLOAD_PATH = re.compile(r"^[A-Za-z0-9._-]{1,100}(?:/[A-Za-z0-9._-]{1,100}){0,8}$")
_TOKEN_PATTERN = re.compile(r"^[!-~]{8,512}$")
# artifact-bound: the host-side directory the plan inputs are read from.
_STAGE_INPUTS_REL = "runs/vast-inputs"
# protocol-bound: directory-name slug of each multipart reference field name.
_FIELD_SLUG = {"image": "single", "image[]": "array"}


def _last_json(text: str) -> dict[str, Any]:
    """The JSON object on the last non-empty line of a helper's output, or ``{}``."""

    lines = [line for line in text.strip().splitlines() if line.strip()]
    if not lines:
        return {}
    try:
        # Host output is wire data: a too-deep line is refused like a malformed one.
        value = loads_bounded(lines[-1], max_depth=MAX_REQUEST_JSON_DEPTH)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


Executor = Callable[[Sequence[str], bytes | None, float], tuple[int, bytes, bytes]]
StreamExecutor = Callable[[Sequence[str], BinaryIO, float], int]
ReceiveExecutor = Callable[[Sequence[str], BinaryIO, BinaryIO, int, float, float], int]
PopenFactory = Callable[[Sequence[str], Path, Mapping[str, str]], Any]


def child_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment of an ssh child: no provider credential variables, no agent socket."""

    source = os.environ if env is None else env
    return {
        name: value
        for name, value in source.items()
        if name.upper() not in _DROPPED_ENV_NAMES
        and not name.upper().startswith(_DROPPED_ENV_PREFIXES)
    }


def local_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment of the local E2E child: the caller's, without user site or bytecode."""

    source = dict(os.environ if env is None else env)
    source.update({"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"})
    return source


def default_executor(
    argv: Sequence[str], stdin: bytes | None, timeout: float
) -> tuple[int, bytes, bytes]:
    """Run one fixed argument vector (never a shell) with a time limit."""

    try:
        if stdin is None:
            done = subprocess.run(
                list(argv),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout,
                env=child_env(),
                check=False,
            )
        else:
            done = subprocess.run(
                list(argv),
                input=stdin,
                capture_output=True,
                timeout=timeout,
                env=child_env(),
                check=False,
            )
    except subprocess.TimeoutExpired:
        raise VastRemoteError(f"{Path(argv[0]).name} timed out after {timeout:.0f}s") from None
    except OSError as error:
        raise VastRemoteError(f"{Path(argv[0]).name} could not be started: {error}") from error
    return done.returncode, done.stdout, done.stderr


def default_stream_executor(argv: Sequence[str], source: BinaryIO, timeout: float) -> int:
    """Send an approved snapshot descriptor through the owned SSH child."""

    try:
        result = subprocess.run(
            list(argv),
            stdin=source,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=child_env(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise VastRemoteError("the approved transfer stream timed out") from None
    except OSError as error:
        raise VastRemoteError("the approved transfer stream could not be started") from error
    return result.returncode


def default_receive_executor(
    argv: Sequence[str],
    source: BinaryIO,
    target: BinaryIO,
    max_bytes: int,
    timeout: float,
    cleanup_timeout: float,
) -> int:
    try:
        return evidence_pull.bounded_receive(
            argv, source, target, max_bytes, timeout, cleanup_timeout, child_env()
        )
    except OSError as error:
        raise VastRemoteError("the evidence stream could not be received") from error


def default_popen(argv: Sequence[str], log_path: Path, env: Mapping[str, str]) -> Any:
    """Start a long-running child whose output goes to ``log_path``."""

    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as log:
        try:
            return subprocess.Popen(
                list(argv),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=dict(env),
            )
        except OSError as error:
            raise VastRemoteError(f"{Path(argv[0]).name} could not be started: {error}") from error


def can_connect(port: int) -> bool:
    """True when something accepts a connection on ``127.0.0.1:<port>``."""

    return not port_is_free(port)


# ---------------------------------------------------------------------------------------
# Tunnel supervision
# ---------------------------------------------------------------------------------------


class TunnelSupervisor:
    """One ``ssh -N`` child with bounded reconnects that re-verify the host key first.

    ``argvs`` holds one audited argument vector per usable endpoint, in preference order; a start
    or reconnect that fails on one endpoint moves on to the next (direct, then proxy).
    """

    def __init__(
        self,
        argvs: Sequence[Sequence[str]],
        ports: Sequence[int],
        *,
        ready_seconds: float,
        max_attempts: int,
        backoff_seconds: float,
        verify_host: Callable[[], None],
        popen: Callable[[Sequence[str]], Any],
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        port_free: Callable[[int], bool] = port_is_free,
        connectable: Callable[[int], bool] = can_connect,
        work_deadline: Callable[[], float] | None = None,
    ) -> None:
        if not argvs:
            raise VastRemoteError("a tunnel needs at least one endpoint")
        self._argvs = [list(argv) for argv in argvs]
        self._index = 0
        self._ports = tuple(ports)
        self._ready_seconds = ready_seconds
        self._max_attempts = max_attempts
        self._backoff = backoff_seconds
        self._verify_host = verify_host
        self._popen = popen
        self._sleep = sleep
        self._monotonic = monotonic
        self._port_free = port_free
        self._connectable = connectable
        self._work_deadline = work_deadline
        self._process: Any = None
        self.reconnects = 0
        # Once closed (teardown began) no ssh child may be spawned again; the lock makes the
        # spawn-or-refuse decision atomic against `close()` running on another thread.
        self._lock = threading.Lock()
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _require_open(self) -> None:
        if self._closed:
            raise VastRemoteError("the tunnel supervisor is closed")

    def _require_free_ports(self) -> None:
        busy = [port for port in self._ports if not self._port_free(port)]
        if busy:
            raise VastRemoteError(f"local port(s) already in use: {sorted(busy)}")

    @property
    def endpoint_index(self) -> int:
        """Index (into ``argvs``) of the endpoint the current or last tunnel used."""

        return self._index

    def _spawn_and_wait(self, index: int) -> None:
        deadline = self._deadline(self._ready_seconds)
        with self._lock:
            self._require_open()
            if self._monotonic() >= deadline:
                raise VastRemoteError("no session time remains to open the tunnel")
            process = self._process = self._popen(self._argvs[index])
        while True:
            code = process.poll()
            if code is not None:
                self._forget(process)
                raise VastRemoteError(f"ssh exited with code {code} before the tunnel was ready")
            if self._closed:
                self._kill()
                raise VastRemoteError("the tunnel supervisor is closed")
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                self._kill()
                raise VastRemoteError("the tunnel did not listen in time")
            if all(self._connectable(port) for port in self._ports):
                # ExitOnForwardFailure ends ssh when a port is taken; a live child owns them.
                if process.poll() is None:
                    self._index = index
                    return
                continue
            self._sleep(min(_POLL_SECONDS, remaining))

    def _deadline(self, seconds: float) -> float:
        deadline = self._monotonic() + seconds
        return min(deadline, self._work_deadline()) if self._work_deadline else deadline

    def _forget(self, process: Any) -> None:
        with self._lock:
            if self._process is process:
                self._process = None

    def start(self) -> None:
        """Try each endpoint in order; the first tunnel that listens wins."""

        self._require_free_ports()
        last: VastRemoteError | None = None
        for index in range(len(self._argvs)):
            try:
                self._spawn_and_wait(index)
            except VastRemoteError as error:
                last = error
                self._require_free_ports()
                continue
            return
        raise VastRemoteError(f"no endpoint could open the tunnel: {last}")

    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def reconnect(self) -> None:
        """Bounded retry that rotates the endpoint; a host-key mismatch is never retried."""

        self._require_open()
        self._kill()
        last: VastRemoteError | None = None
        for attempt in range(1, self._max_attempts + 1):
            remaining = self._deadline(self._backoff * attempt) - self._monotonic()
            if remaining > 0:
                self._sleep(remaining)
            try:
                self._require_open()
                if self._work_deadline and self._monotonic() >= self._work_deadline():
                    raise VastRemoteError("no session time remains to reconnect")
                self._verify_host()
                self._require_free_ports()
                self._spawn_and_wait((self._index + attempt - 1) % len(self._argvs))
            except HostKeyMismatchError:
                raise
            except VastRemoteError as error:
                last = error
                continue
            self.reconnects += 1
            return
        raise VastRemoteError(f"the tunnel could not be re-established: {last}")

    def _kill(self) -> None:
        with self._lock:
            process, self._process = self._process, None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        for _ in range(_STOP_GRACE_POLLS):
            if process.poll() is not None:
                return
            remaining = self._deadline(_POLL_SECONDS) - self._monotonic()
            if remaining <= 0:
                break
            self._sleep(remaining)
        process.kill()

    def close(self) -> None:
        """Forbid any further spawn, then stop the current child (idempotent, any thread)."""

        with self._lock:
            self._closed = True
        self._kill()

    def stop(self) -> None:
        self.close()


class Watchdog(threading.Thread):
    """Enforces the session deadline and tunnel health; the only code that reconnects."""

    def __init__(
        self,
        supervisor: TunnelSupervisor,
        *,
        deadline_at: float,
        poll_seconds: float,
        on_reconnected: Callable[[], None],
        monotonic: Callable[[], float] = time.monotonic,
        halt_deadline: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(name="vast-watchdog", daemon=True)
        self._supervisor = supervisor
        self._deadline_at = deadline_at
        self._poll = poll_seconds
        self._on_reconnected = on_reconnected
        self._monotonic = monotonic
        self._halt_deadline = halt_deadline
        self.abort = threading.Event()
        self.reason = ""
        self._halt = threading.Event()
        self._lock = threading.Lock()

    def trip(self, reason: str) -> None:
        with self._lock:
            if not self.abort.is_set():
                self.reason = reason
                self.abort.set()

    def tick(self) -> None:
        if self._halt.is_set():
            return
        if self._monotonic() >= self._deadline_at:
            self.trip("the session deadline was reached")
            return
        if self._supervisor.alive():
            return
        try:
            self._supervisor.reconnect()
            self._on_reconnected()
        except VastRemoteError as error:
            # A reconnect that teardown cut short is not a lost tunnel.
            if not self._halt.is_set():
                self.trip(f"tunnel lost: {error}")

    def run(self) -> None:
        while not self._halt.wait(self._poll):
            self.tick()
            if self.abort.is_set():
                return

    def request_halt(self) -> None:
        """Ask the loop to stop without waiting; no further tick starts a reconnect."""

        self._halt.set()

    def halt(self) -> None:
        self.request_halt()
        if self.is_alive() and threading.current_thread() is not self:
            limit = self._poll * 4 + 5
            if self._halt_deadline:
                limit = min(limit, max(0.0, self._halt_deadline() - self._monotonic()))
            self.join(timeout=limit)


# ---------------------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Connection:
    """Run-time connection arguments (never committed).

    ``endpoints`` are the supplied routes in preference order. ``fingerprint`` is the optional
    user-supplied host key fingerprint; without it both endpoints are needed (cross-path pin).
    """

    endpoints: tuple[Endpoint, ...]
    identity: Path
    fingerprint: str | None = None

    def __post_init__(self) -> None:
        kinds = [endpoint.kind for endpoint in self.endpoints]
        if not kinds:
            raise VastRemoteError("at least one SSH endpoint is required")
        if len(set(kinds)) != len(kinds):
            raise VastRemoteError("each SSH endpoint kind may be given once")
        if self.fingerprint is None and set(kinds) != set(ENDPOINT_KINDS):
            raise VastRemoteError(
                "without --host-key-fingerprint both the direct and the proxy endpoint are "
                "required (the host key is pinned by comparing the two network paths)"
            )


@dataclass(slots=True)
class StepRecord:
    step_id: str
    outcome: str
    reason: str
    started_minute: float
    seconds: float


@dataclass(slots=True)
class Runtime:
    """Injection points; the defaults start real processes."""

    execute: Executor = default_executor
    popen: PopenFactory = default_popen
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    wall: Callable[[], float] = time.time
    port_free: Callable[[int], bool] = port_is_free
    connectable: Callable[[int], bool] = can_connect
    opener: Any = None
    live: bool = True
    execute_stream: StreamExecutor = default_stream_executor
    receive: ReceiveExecutor = default_receive_executor


@dataclass(slots=True)
class SessionResult:
    exit_code: int
    steps: list[StepRecord] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    label: str = ""
    report_path: str = ""


def new_run_id(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")


def validate_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not _RUN_ID_PATTERN.fullmatch(run_id):
        raise VastRemoteError("the run id must be 1-48 letters, digits or hyphens")
    return run_id


def _text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


class VastSession:
    """One option (b) rental session; ``run`` never raises for an expected failure."""

    def __init__(
        self,
        root: Path,
        profile: RemoteProfile,
        host_profile: HostProfile,
        connection: Connection,
        *,
        remote_profile_path: str,
        deadline_minutes: int,
        run_id: str,
        runtime: Runtime | None = None,
        evidence: tuple[str, str] | None = None,
        log: Callable[[str], None] = print,
        discard_stale_keys: bool = False,
        rental_start_epoch: str | None = None,
    ) -> None:
        self.root = root.resolve()
        self.profile = profile
        relative = _project_relative(self.root, remote_profile_path)
        self.remote_profile_path = (
            resolve_in_root(self.root, relative).relative_to(self.root).as_posix()
        )
        self.host = host_profile
        self.conn = connection
        self.deadline_minutes = deadline_minutes
        self._rental_start_epoch = rental_start_epoch
        self._strict_rental = rental_origin_required(host_profile)
        self.run_id = validate_run_id(run_id)
        self.rt = runtime or Runtime()
        self.evidence = evidence
        self._log = log
        self.discard_stale_keys = discard_stale_keys
        self.stale_keys_discarded: list[str] = []
        self.destroy_printed = False
        # A KeyboardInterrupt/SystemExit seen anywhere; re-raised only after teardown and report.
        self.interrupt: BaseException | None = None
        self.keys: dict[str, str] = {}
        self.written_keys: list[str] = []
        self.ready: dict[str, dict[str, str]] = {}
        self.holder_pids: dict[str, int] = {}
        self._unconfirmed_holder = False
        self.records: list[StepRecord] = []
        self.issues: list[str] = []
        self.ledger = Ledger()
        self.gpu_name = ""
        self.host_verified = False
        self.pull_ok = False
        self.remote_dirty = False
        self.supervisor: TunnelSupervisor | None = None
        self.watchdog: Watchdog | None = None
        self.pin: HostKeyPin | None = None
        order = {kind: index for index, kind in enumerate(profile.ssh.endpoint_order)}
        self.endpoints = tuple(sorted(connection.endpoints, key=lambda item: order[item.kind]))
        self.usable: tuple[Endpoint, ...] = ()
        self.route = 0
        self.cap_bytes: int | None = None
        self.last_used: dict[str, float] = {}
        self.owned_pids: dict[str, frozenset[int]] = {}
        self.pre_start: dict[str, tuple[int, frozenset[int]]] = {}
        self.reaped: list[str] = []
        self.tunnel_endpoint: str | None = None
        self.solo_peak_mib: dict[str, int] = {}
        self.fit_table: list[dict[str, Any]] = []
        self.weights_format: dict[str, str] = {}
        self.format_attempts: list[dict[str, str]] = []
        self.reference_results: list[dict[str, Any]] = []
        self.reference_field: str | None = None
        self.reference_cap: int | None = None
        self.started_at = 0.0
        self.deadline_at = 0.0
        self._clock_started = False
        self._finishing = False
        self._saving_key_cleanup_time = False
        self.session_dir = resolve_in_root(self.root, f"{profile.session.known_hosts_dir}/{run_id}")
        self.known_hosts = self.session_dir / "known_hosts"
        self.evidence_dir = resolve_in_root(self.root, f"{profile.session.evidence_dir}/{run_id}")

    # -- logging ----------------------------------------------------------------------

    def redact(self, text: str) -> str:
        for key in self.keys.values():
            if key:
                text = text.replace(key, "[redacted-service-key]")
        return text

    def log(self, message: str) -> None:
        self._log(self.redact(message))

    # -- time -------------------------------------------------------------------------

    def elapsed_minutes(self) -> float:
        return (self.rt.monotonic() - self.started_at) / 60.0

    def remaining_seconds(self) -> float:
        return self._work_deadline_at() - self.rt.monotonic()

    def _work_deadline_at(self) -> float:
        reserve = self.host.session.finish_reserve_minutes if self._strict_rental else 0.0
        return self.deadline_at - reserve * 60.0

    def _start_clock(self) -> None:
        started = self.rt.monotonic()
        if self._strict_rental or self._rental_start_epoch is not None:
            if self._rental_start_epoch is None:
                raise VastRemoteError(
                    "the L40S rental requires --rental-start-epoch from before staging"
                )
            now = self.rt.wall()
            origin = parse_rental_start_epoch(self._rental_start_epoch, now=now)
            started -= now - origin
        self.started_at = started
        limit: float = self.deadline_minutes
        if self._strict_rental:
            limit = min(limit, self.host.session.deadline_minutes)
        self.deadline_at = started + limit * 60.0
        self._clock_started = True
        if self._rental_start_epoch is not None:
            cutoff = int(self._rental_start_epoch) + math.floor(limit * 60.0)
            self.log(
                f"Operator must destroy the Vast instance by Unix UTC {cutoff}. "
                "Do not wait for evidence if the cutoff approaches."
            )
        self._work_timeout()

    def _phase_deadline_at(self) -> float:
        if not self._finishing:
            return self._work_deadline_at()
        deadline = self._finish_deadline_at()
        if self._saving_key_cleanup_time:
            deadline -= self.profile.ssh.remote_command_timeout_seconds
        return deadline

    def _finish_deadline_at(self) -> float:
        # Keep the configured stop-wait interval within the finish reserve for final shutdown.
        return self.deadline_at - min(
            self.host.session.finish_reserve_minutes * 60.0, self.profile.session.stop_wait_seconds
        )

    def _work_timeout(
        self, configured_seconds: float | None = None, *, deadline_at: float | None = None
    ) -> float:
        cutoff = self._phase_deadline_at()
        if deadline_at is not None:
            cutoff = min(cutoff, deadline_at)
        remaining = cutoff - self.rt.monotonic()
        if remaining <= 0:
            if deadline_at is not None:
                raise VastRemoteError("the applicable operation deadline was reached")
            raise VastRemoteError("no session work time remains before the finish reserve")
        return remaining if configured_seconds is None else min(configured_seconds, remaining)

    def _sleep_in_phase(self, seconds: float) -> None:
        if self._strict_rental and self._clock_started:
            seconds = self._work_timeout(seconds)
        self.rt.sleep(seconds)

    def remaining_minutes(self) -> int:
        return max(0, math.ceil(self.remaining_seconds() / 60.0))

    @property
    def aborted(self) -> bool:
        return self.watchdog is not None and self.watchdog.abort.is_set()

    @property
    def host_key(self) -> HostKey | None:
        return self.pin.key if self.pin is not None else None

    # -- remote commands --------------------------------------------------------------

    def _ssh_argv(self, endpoint: Endpoint, command: str) -> list[str]:
        assert self.pin is not None
        argv = remote_exec_argv(
            self.profile.ssh,
            command,
            host=endpoint.host,
            port=endpoint.port,
            user=endpoint.user,
            known_hosts=self.known_hosts,
            identity=self.conn.identity,
            key_type=self.pin.key.key_type,
        )
        audit_ssh_argv(argv, self.profile, tunnel=False, allowed_services=())
        return argv

    def _run_ssh(
        self,
        command: str,
        *,
        stdin: bytes | None = None,
        timeout: float | None = None,
        idempotent: bool = True,
        work_bound: bool = False,
        deadline_at: float | None = None,
    ) -> tuple[int, bytes, bytes]:
        """Run one remote command on the current endpoint.

        An ssh connection failure (exit 255) moves an *idempotent* command to the next usable
        endpoint once per endpoint; a non-idempotent command (service start, plan run) is never
        replayed, because the first attempt may already have reached the host.
        """

        if self.pin is None or not self.usable:
            raise VastRemoteError("the host key is not pinned yet")
        limit = float(
            timeout if timeout is not None else self.profile.ssh.remote_command_timeout_seconds
        )
        tries = len(self.usable) if idempotent else 1
        code, out, err = 255, b"", b""
        phase_bound = work_bound or (self._strict_rental and self._clock_started)
        bounded = phase_bound or deadline_at is not None
        for offset in range(tries):
            route = (self.route + offset) % len(self.usable)
            endpoint = self.usable[route]
            attempt_timeout = (
                self._work_timeout(limit, deadline_at=deadline_at) if bounded else limit
            )
            code, out, err = self.rt.execute(
                self._ssh_argv(endpoint, command), stdin, attempt_timeout
            )
            if code != SSH_FAILURE_EXIT:
                self.route = route
                return code, out, err
            if offset + 1 < tries:
                self.log(f"the {endpoint.kind} endpoint failed (ssh exit {code}); trying the next")
        return code, out, err

    def _remote_raw(
        self,
        command: str,
        *,
        stdin: bytes | None = None,
        timeout: float | None = None,
        idempotent: bool = True,
        work_bound: bool = False,
        deadline_at: float | None = None,
    ) -> tuple[int, str, str]:
        code, out, err = self._run_ssh(
            command,
            stdin=stdin,
            timeout=timeout,
            idempotent=idempotent,
            work_bound=work_bound,
            deadline_at=deadline_at,
        )
        return code, self.redact(_text(out)), self.redact(_text(err))

    def remote(
        self,
        words: Sequence[str],
        *,
        env: Mapping[str, str] | None = None,
        stdin: bytes | None = None,
        timeout: float | None = None,
        idempotent: bool = True,
        work_bound: bool = False,
        deadline_at: float | None = None,
    ) -> tuple[int, str, str]:
        command = remote_command(self.profile.ssh.remote_project_root, words, env=env)
        return self._remote_raw(
            command,
            stdin=stdin,
            timeout=timeout,
            idempotent=idempotent,
            work_bound=work_bound,
            deadline_at=deadline_at,
        )

    def helper(
        self,
        *args: str,
        timeout: float | None = None,
        idempotent: bool = True,
        work_bound: bool = False,
        deadline_at: float | None = None,
    ) -> tuple[int, str, str]:
        return self.remote(
            vast_host_argv(self.profile, *args),
            env=remote_env(),
            timeout=timeout,
            idempotent=idempotent,
            work_bound=work_bound,
            deadline_at=deadline_at,
        )

    def _require(self, result: tuple[int, str, str], what: str) -> str:
        code, out, err = result
        if code != 0:
            detail = (err.strip() or out.strip())[-300:]
            raise VastRemoteError(f"{what} failed (exit {code}): {detail}")
        return out

    # -- connect ----------------------------------------------------------------------

    def _services_in_order(self) -> list[ServiceSpec]:
        return [self.profile.services[name] for name in sorted(self.profile.services)]

    def _scan(
        self,
        endpoint: Endpoint,
        *,
        work_bound: bool = False,
        deadline_at: float | None = None,
    ) -> tuple[HostKey, ...]:
        """The host keys one endpoint presents; an unreachable endpoint presents none."""

        ssh = self.profile.ssh
        argv = keyscan_argv(ssh, host=endpoint.host, port=endpoint.port)
        limit = float(ssh.keyscan_timeout_seconds) + 5.0
        timeout = (
            self._work_timeout(limit, deadline_at=deadline_at)
            if work_bound or deadline_at is not None
            else limit
        )
        try:
            code, out, _ = self.rt.execute(argv, None, timeout)
        except VastRemoteError as error:
            self.log(f"{endpoint.kind}: ssh-keyscan failed ({error})")
            return ()
        if deadline_at is not None:
            self._work_timeout(deadline_at=deadline_at)
        if code != 0:
            self.log(f"{endpoint.kind}: ssh-keyscan failed (exit {code})")
            return ()
        return parse_keyscan_output(_text(out))

    def pin_host_key(
        self,
        *,
        work_bound: bool = False,
        exclusive: bool = False,
        deadline_at: float | None = None,
    ) -> None:
        """Pin the host key (user decision U2) and write the session ``known_hosts``.

        Without a user fingerprint the key must be presented identically by the direct and the
        proxy network path; with one, the key must match it. Anything else refuses.
        """

        ssh = self.profile.ssh
        scans = {
            endpoint.kind: self._scan(endpoint, work_bound=work_bound, deadline_at=deadline_at)
            for endpoint in self.endpoints
        }
        if deadline_at is not None:
            self._work_timeout(deadline_at=deadline_at)
        if self.conn.fingerprint is None:
            pin = pin_from_scans(scans, ssh.host_key_type_preference)
        else:
            pin = pin_from_fingerprint(scans, self.conn.fingerprint)
        self.pin = pin
        self.usable = tuple(item for item in self.endpoints if item.kind in pin.endpoints)
        self.route = 0
        self.session_dir.mkdir(parents=True, exist_ok=True)
        text = known_hosts_text(pin, {item.kind: item for item in self.endpoints})
        if exclusive:
            relative = self.known_hosts.relative_to(self.root).as_posix()
            target = transfer._inside(self.root, relative)
            with target.open("x", encoding="ascii", newline="\n") as handle:
                handle.write(text)
        else:
            self.known_hosts.write_text(text, encoding="ascii", newline="\n")
        self.ledger.add_bytes("input", "known_hosts", text.encode("ascii"))
        if deadline_at is not None:
            self._work_timeout(deadline_at=deadline_at)
        self.log(
            f"host key pinned by {pin.method} ({pin.key.key_type} {pin.fingerprint}) "
            f"for the {', '.join(pin.endpoints)} endpoint(s)"
        )

    def verify_host_again(self) -> None:
        """Reconnect gate: every answering endpoint must still present the pinned key."""

        if self.pin is None:
            raise VastRemoteError("the host key is not pinned yet")
        answered = 0
        for endpoint in self.usable:
            keys = self._scan(endpoint, work_bound=self._strict_rental and self._clock_started)
            if not keys:
                continue
            answered += 1
            if self.pin.key not in keys:
                raise HostKeyMismatchError(
                    f"the {endpoint.kind} endpoint no longer presents the pinned host key"
                )
        if not answered:
            raise VastRemoteError("no endpoint answered the host key scan")

    def check_gpu(self) -> None:
        command = remote_command(
            self.profile.ssh.remote_project_root,
            [
                "nvidia-smi",
                f"--query-gpu={NVIDIA_SMI_QUERY}",
                "--format=csv,noheader,nounits",
            ],
        )
        out = self._require(self._remote_raw(command), "nvidia-smi")
        gpus = parse_nvidia_smi_csv(out)
        needle = self.host.gpu.name_contains.casefold()
        if not gpus or any(needle not in gpu.name.casefold() for gpu in gpus):
            raise VastRemoteError(f"the host GPU is not a {self.host.gpu.name_contains}")
        self.gpu_name = gpus[0].name
        self.host_verified = True
        self.cap_bytes = effective_cap_bytes(
            self.host.vram.budget_bytes,
            min(gpu.memory_total_mib for gpu in gpus),
            self.host.vram.headroom_mib,
        )

    def prepare_local_keys(self) -> None:
        for service in self._services_in_order():
            if not self.rt.port_free(service.local_port):
                raise VastRemoteError(f"local port {service.local_port} is already in use")
            target = resolve_in_root(self.root, service.key_file)
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise VastRemoteError(f"{service.key_file} exists locally and is not a plain file")
            if target.exists() and not self.discard_stale_keys:
                raise VastRemoteError(
                    f"{service.key_file} already exists locally (left by an earlier session that "
                    "was killed); check it, then rerun with --discard-stale-keys to replace it "
                    "(a session never reuses a key)"
                )
        for service in self._services_in_order():
            target = resolve_in_root(self.root, service.key_file)
            if target.exists():
                target.unlink()
                self.stale_keys_discarded.append(service.key_file)
                self.log(f"discarded the stale local key file {service.key_file}")
            key = generate_service_key()
            self.keys[service.name] = key
            write_local_key(self.root, service.key_file, key)
            self.written_keys.append(service.key_file)

    def render_profile(self, reference_cap: int | None = None) -> None:
        """Write the local profile; ``reference_cap`` is the Vast-qualified reference count."""

        base = (resolve_in_root(self.root, self.profile.local_profile.base_config)).read_text(
            encoding="utf-8"
        )
        vision = (resolve_in_root(self.root, self.profile.local_profile.vision_config)).read_text(
            encoding="utf-8"
        )
        text = render_local_profile(
            self.profile, base, vision, evidence=self.evidence, reference_cap=reference_cap
        )
        target = resolve_in_root(self.root, self.profile.session.profile_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        self.ledger.add_file("input", self.root, self.profile.session.profile_out)

    def push_keys(self) -> None:
        for service in self._services_in_order():
            payload = (self.keys[service.name] + "\n").encode("ascii")
            # Set before the push: an interrupt may land after the host stored the key.
            self.remote_dirty = True
            self._require(
                self.remote(
                    vast_host_argv(
                        self.profile,
                        "store-token",
                        "--project-root",
                        ".",
                        "--file",
                        service.key_file,
                    ),
                    env=remote_env(),
                    stdin=payload,
                ),
                f"pushing the {service.name} service key",
            )

    def start_tunnel(self) -> None:
        assert self.pin is not None
        services = self._services_in_order()
        names = [service.name for service in services]
        argvs: list[list[str]] = []
        for endpoint in self.usable:
            argv = tunnel_argv(
                self.profile.ssh,
                services,
                host=endpoint.host,
                port=endpoint.port,
                user=endpoint.user,
                known_hosts=self.known_hosts,
                identity=self.conn.identity,
                key_type=self.pin.key.key_type,
            )
            audit_ssh_argv(argv, self.profile, tunnel=True, allowed_services=names)
            argvs.append(argv)
        log_path = self.session_dir / "tunnel.log"
        self.supervisor = TunnelSupervisor(
            argvs,
            [service.local_port for service in services],
            ready_seconds=float(self.profile.ssh.tunnel_ready_seconds),
            max_attempts=self.profile.ssh.reconnect_max_attempts,
            backoff_seconds=self.profile.ssh.reconnect_backoff_seconds,
            verify_host=self.verify_host_again,
            popen=lambda command: self.rt.popen(command, log_path, child_env()),
            sleep=self.rt.sleep,
            monotonic=self.rt.monotonic,
            port_free=self.rt.port_free,
            connectable=self.rt.connectable,
            work_deadline=self._phase_deadline_at if self._strict_rental else None,
        )
        self.supervisor.start()
        self.watchdog = Watchdog(
            self.supervisor,
            deadline_at=self._work_deadline_at(),
            poll_seconds=self.profile.ssh.watchdog_poll_seconds,
            on_reconnected=self.reverify_services,
            monotonic=self.rt.monotonic,
            halt_deadline=self._phase_deadline_at if self._strict_rental else None,
        )
        self.watchdog.start()

    def reverify_services(self) -> None:
        """After a reconnect every held service must still match its profile identity."""

        deadline_at = self._work_deadline_at() if self._strict_rental else None
        for name in list(self.ready):
            if self._finishing:
                return
            service = self.profile.services[name]
            record = self._read_ready(service, deadline_at=deadline_at)
            self._verify_endpoint(service, record, deadline_at=deadline_at)

    def _verify_endpoint(
        self, service: ServiceSpec, record: str, *, deadline_at: float | None = None
    ) -> dict[str, str]:
        budget = functools.partial(self._work_timeout, deadline_at=deadline_at)
        return verify_endpoint_identity(
            service,
            self.keys[service.name],
            record,
            opener=self.rt.opener,
            timeout_budget=budget if self._strict_rental else None,
        )

    def _verify_staged_origin(
        self, *, before_bootstrap: bool = False, deadline_at: float | None = None
    ) -> None:
        if self._rental_start_epoch is not None:
            self._work_timeout(deadline_at=deadline_at)
            requested_at = self.rt.monotonic()
            arguments = (
                "session-start",
                "--project-root",
                ".",
                "--verify",
                "--rental-start-epoch",
                self._rental_start_epoch,
            )
            if before_bootstrap:
                result = self.remote(
                    ["python3", "-B", "-m", "image_correction.vast_host", *arguments],
                    env=remote_env(),
                    work_bound=True,
                    deadline_at=deadline_at,
                )
            else:
                result = self.helper(*arguments, work_bound=True, deadline_at=deadline_at)
            self._work_timeout(deadline_at=deadline_at)
            receipt = self._require(result, "the staged rental start marker")
            proof = _last_json(receipt)
            age = proof.get("elapsed_seconds")
            if (
                proof.get("rental_start_epoch") != int(self._rental_start_epoch)
                or isinstance(age, bool)
                or not isinstance(age, (int, float))
                or not math.isfinite(age)
                or age < 0
            ):
                raise VastRemoteError("the staged rental clock proof is invalid")
            adjustment = max(0.0, self.started_at - (requested_at - age))
            self.started_at -= adjustment
            self.deadline_at -= adjustment
            self._work_timeout(deadline_at=deadline_at)

    def connect(self) -> None:
        self._start_clock()
        self.prepare_local_keys()
        self.pin_host_key(work_bound=self._strict_rental)
        self._verify_staged_origin()
        self.check_gpu()
        allowed: list[str] = []
        for service in self._services_in_order():
            allowed += ["--allow", PurePosixPath(service.key_file).name]
        self._require(
            self.helper("foreign-credentials", "--project-root", ".", *allowed),
            "the credential check",
        )
        self._require(
            self.helper(
                "preflight", "--project-root", ".", "--host-profile", self.profile.host_profile
            ),
            "the remote preflight",
        )
        self.remote_dirty = True
        if self._rental_start_epoch is None:
            self._require(
                self.helper("session-start", "--project-root", ".", "--file", self._marker_path()),
                "the session start marker",
            )
        self.render_profile()
        self.ledger.add_file("input", self.root, self.profile.e2e.plan_file)
        self.ledger.add_file("input", self.root, self.profile.e2e.script)
        self._work_timeout()
        self.push_keys()
        self.start_tunnel()

    def _marker_path(self) -> str:
        if self._rental_start_epoch is not None:
            return SESSION_START_FILE
        return _SESSION_START_REL.format(run_id=self.run_id)

    # -- stage ------------------------------------------------------------------------

    def _upload(self, parent: str, name: str, payload: bytes) -> None:
        """Write ``payload`` to ``<parent>/<name>`` on the host through stdin (never an argv)."""

        command = remote_command(parent, ["dd", f"of={name}", "status=none"])
        self._require(
            self._remote_raw(
                command,
                stdin=payload,
                timeout=float(self.profile.session.stage_timeout_seconds),
                work_bound=self._strict_rental,
            ),
            f"uploading {name}",
        )

    def _stage_files(self, inputs: Path) -> list[tuple[str, bytes]]:
        limits = self.profile.session
        found: list[tuple[str, bytes]] = []
        for path in sorted(inputs.rglob("*")):
            if path.is_symlink():
                raise VastRemoteError(f"{path.name}: links are not uploaded")
            if not path.is_file():
                continue
            relative = path.relative_to(inputs).as_posix()
            parts = PurePosixPath(relative).parts
            if not _UPLOAD_PATH.fullmatch(relative) or any(part in {".", ".."} for part in parts):
                raise VastRemoteError(f"input file name {relative!r} is not a plain portable name")
            if path.stat().st_size > limits.max_pull_file_bytes:
                raise VastRemoteError(f"input file {relative} exceeds session.max_pull_file_bytes")
            found.append((relative, path.read_bytes()))
            if len(found) > limits.max_pull_files:
                raise VastRemoteError("the inputs directory exceeds session.max_pull_files")
        return found

    def stage(
        self,
        *,
        bundle: str,
        branch: str,
        expect_commit: str,
        inputs_dir: str | None,
        token_file: str | None,
        transfer_dir: str | None = None,
        transfer_manifest_sha256: str | None = None,
    ) -> None:
        """Upload the checksummed bundle, clone it, copy the plan inputs and unpack.

        Everything travels over the pinned connection: the bundle and its checksum by ``dd``
        on stdin, the Hugging Face token (gated SAM 3 only) on stdin of the unpack script.
        """

        self._start_clock()
        if not _BRANCH_PATTERN.fullmatch(branch) or ".." in branch:
            raise VastRemoteError("--branch is not a plain git branch name")
        if not _COMMIT_PATTERN.fullmatch(expect_commit):
            raise VastRemoteError("--expect-commit needs 12-40 lowercase hexadecimal digits")
        if (transfer_dir is None) != (transfer_manifest_sha256 is None):
            raise VastRemoteError(
                "transfer staging requires both the pair directory and manifest approval"
            )
        if transfer_dir is None:
            self._stage(bundle, branch, expect_commit, inputs_dir, token_file, None)
            return
        if self._rental_start_epoch is None or transfer_manifest_sha256 is None:
            raise VastRemoteError("approved transfer staging requires the original rental epoch")
        if inputs_dir is not None:
            smoke = resolve_in_root(self.root, inputs_dir)
            source = resolve_in_root(self.root, transfer_dir)
            if smoke.is_relative_to(source) or source.is_relative_to(smoke):
                raise VastRemoteError(
                    "smoke inputs and the approved transfer pair must be separate"
                )
        deadline = min(
            self._work_deadline_at(),
            self.rt.monotonic() + self.profile.session.stage_timeout_seconds,
        )

        def check_time() -> None:
            self._work_timeout(deadline_at=deadline)

        with transfer.verified_snapshot(
            self.root,
            transfer_dir,
            transfer_manifest_sha256,
            self.profile.host_profile,
            self.host,
            self.session_dir,
            check_time,
        ) as snapshot:
            check_time()
            result = self._stage(
                bundle, branch, expect_commit, inputs_dir, token_file, snapshot, deadline
            )
        assert result is not None
        receipt, deadline_at, input_count = result
        self._record_registered_stage(receipt, deadline_at)
        self.log(f"staged approved transfer ({receipt['archive_bytes']} bytes)")
        self.log(f"staged {input_count} input file(s); checkout is {expect_commit}")

    def _stage(
        self,
        bundle: str,
        branch: str,
        expect_commit: str,
        inputs_dir: str | None,
        token_file: str | None,
        snapshot: transfer.TransferSnapshot | None,
        transfer_deadline: float | None = None,
    ) -> tuple[dict[str, Any], float, int] | None:
        limits = self.profile.session
        bundle_path = resolve_in_root(self.root, bundle)
        sidecar_path = bundle_path.with_name(bundle_path.name + ".sha256")
        if not _UPLOAD_NAME.fullmatch(bundle_path.name) or not bundle_path.is_file():
            raise VastRemoteError("--bundle must name an existing bundle file below the project")
        if bundle_path.stat().st_size > limits.max_pull_file_bytes:
            raise VastRemoteError("the bundle exceeds session.max_pull_file_bytes")
        payload = bundle_path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if not sidecar_path.is_file():
            raise VastRemoteError("the bundle has no .sha256 file next to it")
        sidecar = sidecar_path.read_bytes()
        fields = sidecar.decode("utf-8", errors="replace").split()
        if len(fields) != 2 or fields[0] != digest or fields[1].lstrip("*") != bundle_path.name:
            raise VastRemoteError("the bundle does not match its .sha256 file")
        files = self._stage_files(resolve_in_root(self.root, inputs_dir)) if inputs_dir else []
        token = ""
        if token_file is not None:
            secret = resolve_in_root(self.root, token_file)
            if secret.parent != resolve_in_root(self.root, ".secrets") or not secret.is_file():
                raise VastRemoteError("--hf-token-file must be a file directly in .secrets/")
            token = secret.read_text(encoding="utf-8").strip()
            if not _TOKEN_PATTERN.fullmatch(token):
                raise VastRemoteError("the token file must hold one printable token")
            self.keys["hf-token"] = token

        self.pin_host_key(work_bound=self._strict_rental)
        remote_root = PurePosixPath(self.profile.ssh.remote_project_root)
        parent = remote_root.parent.as_posix()
        if self._rental_start_epoch is not None:
            probe = self._remote_raw(
                remote_command(parent, ["test", "-e", f"{remote_root.name}/{SESSION_START_FILE}"]),
                work_bound=True,
            )
            if probe[0] == 0:
                raise VastRemoteError("the checkout already has a staged rental origin")
            if probe[0] != 1:
                self._require(probe, "checking for an existing rental origin")
        self.ledger.add_bytes("input", bundle_path.name, payload)
        self.ledger.add_bytes("input", sidecar_path.name, sidecar)
        self._upload(parent, bundle_path.name, payload)
        self._upload(parent, sidecar_path.name, sidecar)
        stage_timeout = float(limits.stage_timeout_seconds)
        for words, what in (
            (["sha256sum", "-c", sidecar_path.name], "the bundle checksum check"),
            (
                ["git", "clone", "--quiet", bundle_path.name, "-b", branch, remote_root.name],
                "cloning the bundle",
            ),
        ):
            self._require(
                self._remote_raw(
                    remote_command(parent, words),
                    timeout=stage_timeout,
                    work_bound=self._strict_rental,
                ),
                what,
            )
        made: set[str] = set()
        for relative, data in files:
            directory = PurePosixPath(relative).parent.as_posix()
            if directory not in made:
                self._require(
                    self.remote(
                        ["mkdir", "-p", f"{_STAGE_INPUTS_REL}/{directory}"],
                        work_bound=self._strict_rental,
                    ),
                    f"creating the input directory {directory}",
                )
                made.add(directory)
            self._upload(
                self.profile.ssh.remote_project_root + "/" + _STAGE_INPUTS_REL,
                relative,
                data,
            )
            self.ledger.add_bytes("input", f"{_STAGE_INPUTS_REL}/{relative}", data)
        words = [
            "bash",
            "scripts/vast/unpack_bundle.sh",
            "--expect-commit",
            expect_commit,
            "--host-profile",
            self.profile.host_profile,
        ]
        if self._rental_start_epoch is not None:
            head = self._require(
                self.remote(["git", "rev-parse", "HEAD"]), "verifying checkout"
            ).strip()
            if not _COMMIT_PATTERN.fullmatch(head) or not head.startswith(expect_commit):
                raise VastRemoteError("the cloned checkout does not match the expected commit")
            sample = self._require(
                self.remote(
                    ["python3", "-B", "-m", "image_correction.vast_host", "rental-boot-sample"],
                    env=remote_env(),
                    work_bound=True,
                ),
                "sampling the staged host boot clock",
            ).strip()
            parse_rental_boot_sample(sample)
            words += [
                "--rental-start-epoch",
                self._rental_start_epoch,
                "--minimum-rental-elapsed-seconds",
                str(math.ceil(self.rt.monotonic() - self.started_at)),
                "--rental-boot-sample",
                sample,
            ]
        if token:
            words.append("--hf-token-stdin")
        self._require(
            self.remote(
                words,
                stdin=(token + "\n").encode("ascii") if token else None,
                timeout=stage_timeout,
                work_bound=self._strict_rental,
            ),
            "the unpack step",
        )
        if snapshot is not None:
            assert transfer_deadline is not None
            self._verify_staged_origin(before_bootstrap=True, deadline_at=transfer_deadline)
            receipt, deadline_at = self._send_registered_transfer(snapshot, transfer_deadline)
            return receipt, deadline_at, len(files)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        with (self.evidence_dir / "stage-ledger.json").open(
            "x", encoding="utf-8", newline="\n"
        ) as handle:
            handle.write(self.ledger.as_json())
        self.log(f"staged {len(files)} input file(s); checkout is {expect_commit}")
        return None

    def _transfer_words(
        self,
        action: str,
        target: transfer.TransferTarget,
        deadline_at: float,
        *,
        staging_id: str | None = None,
        manifest_sha256: str | None = None,
    ) -> list[str]:
        if self._rental_start_epoch is None:
            raise VastRemoteError("transfer verification needs the original rental epoch")
        cutoff_epoch = int(self._rental_start_epoch) + math.floor(deadline_at - self.started_at)
        words = [
            "python3",
            "-B",
            "-m",
            "image_correction.vast_transfer_stage",
            action,
            "--project-root",
            ".",
            "--host-profile",
            self.profile.host_profile,
            "--host-sha256",
            target.host_sha256,
            "--spec-sha256",
            target.spec_sha256,
            "--rental-start-epoch",
            self._rental_start_epoch,
            "--cutoff-epoch",
            str(cutoff_epoch),
        ]
        if staging_id is not None:
            assert manifest_sha256 is not None
            words += ["--staging-id", staging_id, "--manifest-sha256", manifest_sha256]
        return words

    def _transfer_proof(
        self, target: transfer.TransferTarget, deadline_at: float, *, timeout: float | None = None
    ) -> dict[str, Any] | None:
        words = self._transfer_words("proof", target, deadline_at)
        text = self._require(
            self.remote(words, env=remote_env(), deadline_at=deadline_at, timeout=timeout),
            "verifying the approved transfer receipt",
        )
        self._work_timeout(deadline_at=deadline_at)
        assert self._rental_start_epoch is not None
        return transfer.parse_receipt(text.encode("utf-8"), target, self._rental_start_epoch)

    def _send_registered_transfer(
        self, snapshot: transfer.TransferSnapshot, deadline_at: float
    ) -> tuple[dict[str, Any], float]:
        assert self.pin is not None and self._rental_start_epoch is not None
        deadline_at = min(self._work_deadline_at(), deadline_at)
        self._work_timeout(deadline_at=deadline_at)
        manifest = snapshot.manifest
        target = snapshot.target
        receipt = manifest.receipt(target, self._rental_start_epoch)
        staging_id = uuid.uuid4().hex

        def command(action: str) -> list[str]:
            return self._transfer_words(
                action, target, deadline_at, staging_id=staging_id, manifest_sha256=manifest.sha256
            )

        try:
            prepared = self._require(
                self.remote(
                    command("prepare"),
                    env=remote_env(),
                    stdin=manifest.raw,
                    idempotent=False,
                    timeout=float(self.profile.session.stage_timeout_seconds),
                    deadline_at=deadline_at,
                ),
                "preparing the approved transfer",
            )
            self._work_timeout(deadline_at=deadline_at)
            if transfer._object(prepared.encode("utf-8")) == {"status": "prepared"}:
                remote = remote_command(
                    self.profile.ssh.remote_project_root, command("receive"), env=remote_env()
                )
                endpoint = self.usable[self.route]
                with snapshot.archive.open("rb") as source:
                    code = self.rt.execute_stream(
                        self._ssh_argv(endpoint, remote),
                        source,
                        self._work_timeout(deadline_at=deadline_at),
                    )
                self._work_timeout(deadline_at=deadline_at)
                if code != 0:
                    raise VastRemoteError("the approved transfer stream did not complete")
            elif (
                transfer.parse_receipt(prepared.encode("utf-8"), target, self._rental_start_epoch)
                != receipt
            ):
                raise VastRemoteError("the prepared transfer receipt differs from approval")
            if (
                self._transfer_proof(
                    target, deadline_at, timeout=float(self.profile.session.stage_timeout_seconds)
                )
                != receipt
            ):
                raise VastRemoteError("the received transfer receipt differs from approval")
        except BaseException:
            # Only this invocation's unique private scratch can be reclaimed.
            try:
                self._require(
                    self.remote(
                        command("abort"),
                        env=remote_env(),
                        deadline_at=deadline_at,
                        idempotent=False,
                    ),
                    "approved transfer scratch cleanup",
                )
            except (VastHostError, OSError):
                self.log("approved transfer cleanup could not be confirmed")
            raise
        for name, digest, size in (
            (TRANSFER_MANIFEST, manifest.sha256, len(manifest.raw)),
            (TRANSFER_ARCHIVE, manifest.archive_sha256, manifest.archive_bytes),
        ):
            self.ledger.entries.append(
                {
                    "kind": "input",
                    "name": f"{target.destination}/{name}",
                    "sha256": digest,
                    "bytes": size,
                }
            )
        self.ledger.add_bytes(
            "evidence", "approved-transfer-receipt", json.dumps(receipt, sort_keys=True).encode()
        )
        return receipt, deadline_at

    def _local_transfer_approval_path(self) -> Path:
        if self.pin is None or self._rental_start_epoch is None:
            raise VastRemoteError("the transfer approval has no pinned rental identity")
        fingerprint = hashlib.sha256(self.pin.key.fingerprint.encode("ascii")).hexdigest()
        relative = (
            f"{self.profile.session.evidence_dir}/"
            f"transfer-approval-{self._rental_start_epoch}-{fingerprint}.json"
        )
        return transfer._inside(self.root, relative)

    def _record_registered_stage(self, receipt: dict[str, Any], deadline_at: float) -> None:
        """Publish local approval evidence only after the pinned host's exact receipt."""

        assert self.pin is not None
        self._work_timeout(deadline_at=deadline_at)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        ledger_relative = (
            (self.evidence_dir / "stage-ledger.json").relative_to(self.root).as_posix()
        )
        ledger_path = transfer._inside(self.root, ledger_relative)
        approval_path = self._local_transfer_approval_path()
        approval = {"host_key_fingerprint": self.pin.key.fingerprint, "receipt": receipt}
        owned: dict[Path, os.stat_result] = {}
        try:
            transfer._write_exclusive(ledger_path, self.ledger.as_json().encode("utf-8"), owned)
            self._work_timeout(deadline_at=deadline_at)
            transfer._write_exclusive(
                approval_path, json.dumps(approval, sort_keys=True).encode("utf-8"), owned
            )
            self._work_timeout(deadline_at=deadline_at)
        except BaseException as error:
            transfer._cleanup_files(owned, error)
            if isinstance(error, OSError):
                raise VastRemoteError(
                    "the local transfer evidence could not be recorded"
                ) from error
            raise

    # -- steps ------------------------------------------------------------------------

    def _ready_rel(self, service: ServiceSpec) -> str:
        return f".tmp/vast/ready/{service.ready_name}.json"

    def _stop_rel(self, service: ServiceSpec) -> str:
        return f".tmp/vast/hold/{service.ready_name}.stop"

    def _read_ready(self, service: ServiceSpec, *, deadline_at: float | None = None) -> str:
        code, out, _ = self.remote(["cat", self._ready_rel(service)], deadline_at=deadline_at)
        if deadline_at is not None:
            self._work_timeout(deadline_at=deadline_at)
        if code != 0:
            raise VastRemoteError(f"{service.name}: the ready record is not readable")
        return out

    def _holder_alive(self, pid: int, *, deadline_at: float | None = None) -> bool:
        code, out, _ = self.helper("holder-state", "--pid", str(pid), deadline_at=deadline_at)
        if deadline_at is not None:
            self._work_timeout(deadline_at=deadline_at)
        if code != 0:
            raise VastRemoteError(f"holder {pid}: no verified process state (exit {code})")
        receipt = re.fullmatch(r"([1-9][0-9]{0,8}) (running|exited)", out.strip())
        if receipt is None or receipt[1] != str(pid):
            raise VastRemoteError(f"holder {pid}: invalid process-state receipt")
        return receipt[2] == "running"

    def _start_hold(
        self,
        service: ServiceSpec,
        probe: bool,
        weights_format: str | None,
        *,
        deadline_at: float | None = None,
    ) -> None:
        seconds = int(self.remaining_seconds())
        if seconds <= 0:
            raise VastRemoteError("no session time is left")
        words = [
            "bash",
            service.hold_script,
            "run",
            "--hold",
            "--key-provided",
            "--hold-seconds",
            str(seconds),
            "--deadline-minutes",
            str(self.remaining_minutes()),
            *self._hold_profile_args(),
        ]
        if probe:
            words.insert(3, "--probe")
        if weights_format is not None:
            words += ["--weights-format", weights_format]
        self._require(
            self.remote(
                ["rm", "-f", self._ready_rel(service), self._stop_rel(service)],
                deadline_at=deadline_at,
            ),
            "clearing the previous ready record",
        )
        log_rel = f".tmp/vast/session-{self.run_id}-{service.name}.log"
        env = None
        if self._rental_start_epoch is not None:
            cutoff_epoch = int(self._rental_start_epoch) + math.floor(
                self._work_deadline_at() - self.started_at
            )
            env = {_HOLD_CUTOFF_ENV: str(cutoff_epoch)}
        command = remote_background(self.profile.ssh.remote_project_root, words, log_rel, env=env)
        if deadline_at is not None:
            self._work_timeout(deadline_at=deadline_at)
        self._unconfirmed_holder = self._strict_rental
        out = self._require(
            self._remote_raw(command, idempotent=False, deadline_at=deadline_at),
            f"starting the {service.name} service",
        )
        if not re.fullmatch(r"[1-9][0-9]{0,8}", out.strip()):
            raise VastRemoteError(f"{service.name}: the hold script printed no process id")
        self.holder_pids[service.name] = int(out.strip())
        self._unconfirmed_holder = False

    def _hold_profile_args(self) -> list[str]:
        return [
            "--host-profile",
            self.profile.host_profile,
            "--remote-profile",
            self.remote_profile_path,
        ]

    # -- GPU measurement and the warm pool (user decision U3) --------------------------

    def sample_gpu(self, *, deadline_at: float | None = None) -> tuple[int, frozenset[int]] | None:
        """(highest used MiB, compute pids) from the host, or ``None`` when the query failed."""

        code, out, _ = self.helper("gpu-used", deadline_at=deadline_at)
        if deadline_at is not None:
            self._work_timeout(deadline_at=deadline_at)
        lines = out.strip().splitlines()
        if code != 0 or not lines:
            return None
        try:
            data = loads_bounded(lines[-1], max_depth=MAX_REQUEST_JSON_DEPTH)
            used, total = data["used_mib"], data["total_mib"]
            pids = frozenset(data["compute_pids"])
        except (KeyError, TypeError, ValueError):
            return None
        numbers = (used, total, *pids)
        if not total or any(
            isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in numbers
        ):
            return None
        if self.cap_bytes is None:
            self.cap_bytes = effective_cap_bytes(
                self.host.vram.budget_bytes, total, self.host.vram.headroom_mib
            )
        return used, pids

    def _fits(self, used_mib: int) -> bool | None:
        """Whether ``used_mib`` stays inside the cap; ``None`` while the cap is unknown."""

        return None if self.cap_bytes is None else used_mib * MIB <= self.cap_bytes

    def record_fit(self, members: Sequence[str], outcome: str, peak_mib: int, reason: str) -> None:
        cap_mib = None if self.cap_bytes is None else self.cap_bytes // MIB
        self.fit_table.append(
            {
                "set": sorted(members),
                "outcome": outcome,
                "peak_mib": peak_mib,
                "cap_mib": cap_mib,
                "reason": reason,
            }
        )
        label = "+".join(sorted(members))
        self.log(f"fit {label}: {outcome} (peak {peak_mib} MiB) {reason}".strip())

    def usable_sets(self) -> list[list[str]]:
        """Service sets whose latest measurement fit; the orchestrator may use only these."""

        latest = {tuple(entry["set"]): entry["outcome"] for entry in self.fit_table}
        return [list(members) for members, outcome in latest.items() if outcome == "fit"]

    def touch_held(self) -> None:
        now = self.rt.monotonic()
        for name in self.holder_pids:
            self.last_used[name] = now

    def reap_idle(self, keep: Sequence[str]) -> None:
        """Stop resident services unused for ``residency.idle_timeout_seconds`` (step boundary)."""

        limit = float(self.profile.residency.idle_timeout_seconds)
        now = self.rt.monotonic()
        for name in list(self.holder_pids):
            if name in keep or self.profile.services[name].pool != "resident":
                continue
            if name in self.last_used and now - self.last_used[name] >= limit:
                self.log(f"{name}: idle for {now - self.last_used[name]:.0f}s; stopping it")
                self.reaped.append(name)
                self.stop_service(name)

    def _wait_pids_gone(
        self, name: str, owned: frozenset[int] | None, baseline_mib: int | None
    ) -> bool:
        """Partial release check while other services stay resident: the service's own GPU
        processes must be gone from the compute-apps list.

        A container can hide compute pids, so an empty owned set proves nothing; the check is
        then the memory delta: used memory back within the host profile's headroom of the
        reading taken before the service started. Neither signal available means unverified.
        """

        if owned is None or (not owned and baseline_mib is None):
            self.issues.append(f"gpu-not-released: {name}: its GPU processes were not recorded")
            return False
        tolerance = self.host.vram.headroom_mib
        end = self.rt.monotonic() + self.profile.session.stop_wait_seconds
        while True:
            sample = self.sample_gpu()
            if sample is not None:
                if owned:
                    released = not owned & sample[1]
                else:
                    assert baseline_mib is not None
                    released = sample[0] <= baseline_mib + tolerance
                if released:
                    self.log(f"{name}: its GPU memory is released (used {sample[0]} MiB)")
                    return True
            if self.rt.monotonic() >= end:
                break
            self._sleep_in_phase(_POLL_SECONDS * 2)
        how = "processes are still running" if owned else "memory did not return to its baseline"
        self.issues.append(f"gpu-not-released: {name}: its GPU {how}")
        return False

    def stop_service(self, name: str) -> None:
        """Stop one held service, wait for its exit and verify its GPU memory was released.

        The last service to stop gets the full ``gpu-free`` check (idle memory, no compute
        process); while others stay resident the check is that this service's own processes
        are gone.
        """

        service = self.profile.services[name]
        pid = self.holder_pids.get(name)
        owned = self.owned_pids.get(name)
        baseline = self.pre_start.get(name)
        self.ready.pop(name, None)
        self.last_used.pop(name, None)
        try:
            if pid is not None:
                self._stop_holder(service, pid)
            if any(other != name for other in self.holder_pids):
                if not self._wait_pids_gone(name, owned, None if baseline is None else baseline[0]):
                    return
            else:
                code, out, _ = self.helper(
                    "gpu-free", "--project-root", ".", "--host-profile", self.profile.host_profile
                )
                if code != 0:
                    self.issues.append(f"gpu-not-released: {name}: {out.strip()[-200:]}")
                    return
                self.log(f"{name}: GPU released ({out.strip()})")
            if self._strict_rental:
                self._work_timeout()
        except (VastHostError, OSError) as error:
            self.issues.append(f"gpu-not-released: {name}: {self.redact(str(error))[:200]}")
            raise
        self.holder_pids.pop(name, None)
        self.owned_pids.pop(name, None)

    def _stop_holder(self, service: ServiceSpec, pid: int) -> None:
        name = service.name
        stop = self._stop_rel(service)
        self._require(
            self.remote(["mkdir", "-p", str(PurePosixPath(stop).parent)]),
            f"creating the {name} holder stop directory",
        )
        self._require(self.remote(["touch", stop]), f"signalling {name} stop")
        end = self.rt.monotonic() + self.profile.session.stop_wait_seconds
        alive = self._holder_alive(pid)
        while alive and (remaining := end - self.rt.monotonic()) > 0:
            self._sleep_in_phase(min(_POLL_SECONDS * 2, remaining))
            alive = self._holder_alive(pid)
        if alive:
            self.log(f"{name}: the hold did not stop in time; using the stop command")
            self._require(
                self.remote(
                    ["bash", service.hold_script, "stop", *self._hold_profile_args()],
                    timeout=float(self.profile.session.stop_wait_seconds),
                ),
                f"stopping {name}",
            )
            if self._holder_alive(pid):
                raise VastRemoteError(f"{name}: the hold script did not stop")

    def _abandon(self, name: str) -> None:
        """Stop a hold that never became ready; its GPU processes are those new since its start."""

        sample = self.sample_gpu()
        before = self.pre_start.get(name)
        if sample is not None and before is not None:
            self.owned_pids[name] = sample[1] - before[1]
        self.stop_service(name)

    def _make_room(self, service: ServiceSpec) -> None:
        """Before a start: keep the residents only when the measured solo peak still fits.

        An unmeasured or over-budget prediction stops the residents first when ``service`` is a
        diffusion service (user decision U3); a resident service is refused instead, because
        stopping the diffusion service would discard the work the plan is measuring.
        """

        held = [name for name in self.holder_pids if name != service.name]
        if not held:
            return
        sample = self.sample_gpu()
        solo = self.solo_peak_mib.get(service.name)
        if sample is not None and solo is not None and self._fits(sample[0] + solo):
            return
        reason = (
            "no solo peak measured for it yet"
            if solo is None or sample is None
            else f"predicted {sample[0] + solo} MiB is over the cap"
        )
        if service.pool != "diffusion":
            raise VastRemoteError(f"{service.name} is not started beside {held}: {reason}")
        peak = 0 if sample is None else sample[0] + (solo or 0)
        self.record_fit([*held, service.name], "not_fit" if solo else "unmeasured", peak, reason)
        for name in reversed(held):
            if self.profile.services[name].pool == "resident":
                self.stop_service(name)

    def _hold_once(self, service: ServiceSpec, probe: bool, weights_format: str | None) -> int:
        """Start the hold script once and wait for ready; returns the highest used MiB sampled."""

        name = service.name
        if self._unconfirmed_holder:
            raise VastRemoteError("a preceding holder launch has no confirmed process owner")
        if self.issues_block():
            raise VastRemoteError("an earlier service did not release the GPU")
        started = self.rt.monotonic()
        end = min(started + service.start_timeout_seconds, self._work_deadline_at())
        startup_cutoff = end if self._strict_rental else None
        before = self.sample_gpu(deadline_at=startup_cutoff)
        if before is not None:
            self.pre_start[name] = before
        peak = 0 if before is None else before[0]
        self._start_hold(service, probe, weights_format, deadline_at=startup_cutoff)
        pid = self.holder_pids[name]
        if startup_cutoff is None:
            started = self.rt.monotonic()
            end = min(started + service.start_timeout_seconds, self._work_deadline_at())
        limit = end - started
        while True:
            if self.aborted:
                raise VastRemoteError("aborted while waiting for the service")
            if self.rt.monotonic() >= end:
                raise VastRemoteError(f"{name}: not ready within {limit:.0f}s")
            sample = self.sample_gpu(deadline_at=startup_cutoff)
            if sample is not None:
                peak = max(peak, sample[0])
            code, out, _ = self.remote(
                ["cat", self._ready_rel(service)], deadline_at=startup_cutoff
            )
            if startup_cutoff is not None and self.rt.monotonic() >= startup_cutoff:
                raise VastRemoteError(f"{name}: not ready within {limit:.0f}s")
            if code == 0 and out.strip():
                break
            if not self._holder_alive(pid, deadline_at=startup_cutoff):
                raise VastRemoteError(f"{name}: the hold script ended before it was ready")
            remaining = end - self.rt.monotonic()
            if remaining <= 0:
                raise VastRemoteError(f"{name}: not ready within {limit:.0f}s")
            self._sleep_in_phase(min(self.profile.ssh.watchdog_poll_seconds, remaining))
        digests = self._verify_endpoint(service, out, deadline_at=startup_cutoff)
        after = self.sample_gpu(deadline_at=startup_cutoff)
        if after is not None:
            peak = max(peak, after[0])
            if before is not None:
                self.owned_pids[name] = after[1] - before[1]
        if startup_cutoff is not None:
            self._work_timeout(deadline_at=startup_cutoff)
        self.ready[name] = digests
        self.last_used[name] = self.rt.monotonic()
        self.ledger.add_bytes("evidence", f"{name}-ready-record", out.encode("utf-8"))
        for digest_name, digest in digests.items():
            self.ledger.entries.append(
                {"kind": "evidence", "name": f"{name}-{digest_name}", "sha256": digest}
            )
        return peak

    def run_hold(self, service: ServiceSpec, probe: bool) -> str:
        """Hold ``service`` (user decisions U3, U4): one diffusion service at a time, residents
        beside it only when the set fits, weights formats tried in profile order."""

        name = service.name
        if name in self.holder_pids:
            raise VastRemoteError(f"{name} is already held")
        if service.pool == "diffusion":
            for other in list(self.holder_pids):
                if self.profile.services[other].pool == "diffusion":
                    self.stop_service(other)
        self._make_room(service)
        formats: tuple[str | None, ...] = service.weights_formats or (None,)
        failures: list[str] = []
        index = 0
        while index < len(formats):
            weights_format = formats[index]
            try:
                peak = self._hold_once(service, probe, weights_format)
            except HostKeyMismatchError:
                raise
            except (VastRemoteError, VastHostError) as error:
                reason = self.redact(str(error))[:200]
                failures.append(f"{weights_format or 'default'}: {reason}")
                self.format_attempts.append(
                    {"service": name, "format": weights_format or "", "outcome": "failed"}
                )
                self._abandon(name)
                if name in self.holder_pids or self.aborted or self.remaining_seconds() <= 0:
                    break
                residents = list(self.holder_pids)
                if service.pool == "diffusion" and residents:
                    self.record_fit(
                        [*residents, name], "start_failed", 0, f"the start failed: {reason}"
                    )
                    for resident in reversed(residents):
                        self.stop_service(resident)
                    continue
                index += 1
                continue
            self.format_attempts.append(
                {"service": name, "format": weights_format or "", "outcome": "ready"}
            )
            if weights_format is not None:
                self.weights_format[name] = weights_format
            return self._finish_hold(service, peak, weights_format)
        raise VastRemoteError(f"{name} did not start: {'; '.join(failures)}")

    def _finish_hold(self, service: ServiceSpec, peak: int, weights_format: str | None) -> str:
        """Record the measured set; a set over the cap is not kept (the cap is a hard limit)."""

        name = service.name
        members = sorted(self.holder_pids)
        before = self.pre_start.get(name)
        fits = self._fits(peak) if peak > 0 else None
        outcome = "unmeasured" if fits is None else "fit" if fits else "not_fit"
        if len(members) == 1 and peak > 0 and before is not None:
            self.solo_peak_mib[name] = max(0, peak - before[0])
        self.record_fit(members, outcome, peak, "")
        suffix = f" ({weights_format} weights)" if weights_format else ""
        if outcome == "not_fit":
            if service.pool == "diffusion" and len(members) > 1:
                for resident in reversed([n for n in members if n != name]):
                    self.stop_service(resident)
                if self.issues_block():
                    raise VastRemoteError("resident GPU release could not be verified")
                suffix += "; the residents were stopped because the set exceeded the cap"
            else:
                self.stop_service(name)
                raise VastRemoteError(f"{name}: measured {peak} MiB exceeds the VRAM cap")
        self.touch_held()
        return f"{name} held and its identity matched{suffix}"

    def run_stop(self, service: ServiceSpec) -> str:
        if service.name not in self.holder_pids:
            raise VastRemoteError(f"{service.name} is not held")
        self.stop_service(service.name)
        if self.issues_block():
            raise VastRemoteError(f"{service.name}: the GPU memory was not released")
        return f"{service.name} stopped and its GPU memory released"

    def run_reference(self, service: ServiceSpec, count: int) -> str:
        """Probe the image endpoint with ``count`` real input images (user decision U5).

        ``image`` and ``image[]`` are tried in profile order until one is accepted; the accepted
        name is reused for the higher counts. ``ok`` means the endpoint accepted the images and
        returned an image, not that each reference influenced the result.
        """

        spec = self.profile.reference_qualification
        if service.name not in self.ready:
            raise VastRemoteError(f"{service.name} is not ready")
        fields = [self.reference_field] if self.reference_field else list(spec.field_names)
        attempts: list[dict[str, Any]] = []
        for field_name in fields:
            output = f"runs/vast-reference-probes/{self.run_id}/c{count}-{_FIELD_SLUG[field_name]}"
            timeout = self._work_timeout(spec.timeout_seconds)
            code, out, err = self.helper(
                "probe-references",
                "--project-root",
                ".",
                "--host-profile",
                self.profile.host_profile,
                "--base-url",
                f"http://127.0.0.1:{service.remote_proxy_port}",
                "--model",
                service.model,
                "--api-key-file",
                service.key_file,
                "--count",
                str(count),
                "--field-name",
                field_name,
                "--image-size",
                spec.image_size,
                "--timeout-seconds",
                repr(timeout),
                "--output-dir",
                output,
                timeout=self._work_timeout(timeout + 60.0),
                idempotent=False,
            )
            self.remote_dirty = True
            result = _last_json(out)
            accepted = (
                code == 0 and result.get("status") == "ok" and result.get("input_images") == count
            )
            detail = "ok" if accepted else str(result.get("error") or result.get("status") or err)
            attempts.append({"field": field_name, "ok": accepted, "detail": detail[:200]})
            if accepted:
                self.reference_field = field_name
                break
        self.last_used[service.name] = self.rt.monotonic()
        passed = bool(attempts) and attempts[-1]["ok"]
        self.reference_results.append({"count": count, "ok": passed, "attempts": attempts})
        self.reference_cap = self._qualified_cap()
        if not passed:
            raise VastRemoteError(
                f"{service.name} did not accept {count} reference images: "
                + "; ".join(f"{item['field']}: {item['detail']}" for item in attempts)
            )
        return f"{service.name} accepted {count} reference images (field {self.reference_field})"

    def _qualified_cap(self) -> int:
        """The highest qualified count whose lower counts all passed."""

        done = {row["count"]: row["ok"] for row in self.reference_results}
        cap = 0
        for count in self.profile.reference_qualification.counts:
            if not done.get(count):
                break
            cap = count
        return cap

    def run_remote_plan(self, remote_steps: Sequence[str]) -> str:
        args = ["run-plan", "--project-root", "."]
        for item in remote_steps:
            args += ["--only", item]
        remote_minutes = remote_deadline_minutes(self.deadline_minutes, self.profile)
        args += [
            "--run-id",
            f"{self.run_id}-plan",
            "--deadline-minutes",
            str(remote_minutes),
            "--session-start-file",
            self._marker_path(),
            "--host-profile",
            self.profile.host_profile,
        ]
        if self._rental_start_epoch is not None:
            args += ["--rental-start-epoch", self._rental_start_epoch]
        self.remote_dirty = True
        timeout = self._work_timeout(float(remote_minutes * 60))
        self._require(
            self.helper(*args, timeout=timeout, idempotent=False),
            "the remote plan steps",
        )
        return "remote plan steps passed"

    def run_local_e2e(self) -> str:
        profile = self.profile
        e2e_run_id = f"{self.run_id}-e2e"
        # Only a qualified run advertises references, and only the count the Vast probes passed.
        cap = self.reference_cap if self.evidence is not None and self.reference_cap else None
        self.render_profile(reference_cap=cap)
        self.touch_held()
        argv = [
            sys.executable,
            "-B",
            str(resolve_in_root(self.root, profile.e2e.script)),
            "--project-root",
            str(self.root),
            "--config",
            profile.session.profile_out,
            "--plan",
            profile.e2e.plan_file,
            "--run-id",
            e2e_run_id,
            "--confirm-live",
        ]
        log_path = self.session_dir / "e2e.log"
        limit = self._work_timeout(profile.e2e.run_timeout_minutes * 60.0)
        end = self.rt.monotonic() + limit
        process = self.rt.popen(argv, log_path, local_env())
        reason = ""
        try:
            while process.poll() is None:
                if self.aborted:
                    reason = "aborted: " + (self.watchdog.reason if self.watchdog else "")
                    break
                if self.rt.monotonic() >= end:
                    reason = "the local E2E run exceeded its time limit"
                    break
                self.rt.sleep(_POLL_SECONDS)
        finally:
            if process.poll() is None:
                process.terminate()
                for _ in range(_STOP_GRACE_POLLS):
                    if process.poll() is not None:
                        break
                    remaining = self._finish_deadline_at() - self.rt.monotonic()
                    if self._strict_rental and remaining <= 0:
                        process.kill()
                        break
                    self.rt.sleep(
                        min(_POLL_SECONDS, remaining) if self._strict_rental else _POLL_SECONDS
                    )
                else:
                    process.kill()
        self.ledger.add_tree("output", self.root, f"runs/{e2e_run_id}")
        if reason:
            raise VastRemoteError(reason)
        code = process.poll()
        if code != 0:
            raise VastRemoteError(f"the local E2E run exited with code {code}")
        return f"the local E2E run passed (runs/{e2e_run_id})"

    def execute_step(self, step: Any) -> tuple[str, str]:
        """Run one step; returns (outcome, reason). Never raises for an expected failure."""

        if self.aborted:
            return "not_run", "aborted: " + (self.watchdog.reason if self.watchdog else "")
        if self.issues_block():
            return "not_run", "an earlier stop did not release the GPU memory"
        missing = (
            []
            if step.kind in ("hold", "stop")
            else [name for name in step.requires_services if name not in self.ready]
        )
        if missing:
            return "not_run", f"required service(s) not ready: {', '.join(missing)}"
        if self.remaining_seconds() < step.estimate_minutes * 60.0:
            return "not_run", "the step does not fit before the deadline"
        skip = self.reference_skip(step)
        if skip:
            return "not_run", skip
        try:
            self.reap_idle(keep=self.keep_for(step))
            if self.issues_block():
                raise VastRemoteError("an idle service did not release the GPU memory")
            if step.kind == "hold":
                return "passed", self.run_hold(self.profile.services[step.service], step.probe)
            if step.kind == "stop":
                return "passed", self.run_stop(self.profile.services[step.service])
            if step.kind == "reference":
                return "passed", self.run_reference(self.profile.services[step.service], step.count)
            if step.kind == "remote_plan":
                return "passed", self.run_remote_plan(step.remote_steps)
            return "passed", self.run_local_e2e()
        except HostKeyMismatchError as error:
            self.watchdog_trip(str(error))
            return "failed", str(error)
        except (VastRemoteError, VastHostError, OSError) as error:
            return "failed", self.redact(str(error))

    def keep_for(self, step: Any) -> tuple[str, ...]:
        """Services the step uses, which an idle reap must not stop first."""

        names = list(getattr(step, "requires_services", ()))
        service = getattr(step, "service", "")
        if service:
            names.append(service)
        if step.kind == "local_e2e":
            names = list(self.holder_pids)
        return tuple(names)

    def reference_skip(self, step: Any) -> str:
        """A higher reference count is not run after a lower count failed (qualification order)."""

        if step.kind != "reference":
            return ""
        failed = [row["count"] for row in self.reference_results if not row["ok"]]
        lower = [count for count in failed if count < step.count]
        if lower:
            return f"{step.count} references not tried: {min(lower)} references already failed"
        return ""

    def watchdog_trip(self, reason: str) -> None:
        if self.watchdog is not None:
            self.watchdog.trip(reason)

    def issues_block(self) -> bool:
        return self._unconfirmed_holder or any(
            issue.startswith("gpu-not-released") for issue in self.issues
        )

    # -- evidence and teardown --------------------------------------------------------

    def _evidence_without_approved_transfer(self, rows: list[str]) -> list[str]:
        destination = {**self.host.inputs, **self.host.prompts}.get("transfer_dir")
        if destination is None or self._rental_start_epoch is None:
            return rows
        pair_names = {
            f"{destination}/{TRANSFER_MANIFEST}",
            f"{destination}/{TRANSFER_ARCHIVE}",
        }
        candidates = [
            (row, match)
            for row in rows
            if (match := _FIND_ROW.fullmatch(row.strip())) is not None and match[2] in pair_names
        ]
        if not candidates:
            return rows
        target = transfer.load_target(self.root, self.profile.host_profile)
        if target.host_profile != self.host:
            raise VastRemoteError("the selected host profile changed before evidence transfer")
        deadline = self._phase_deadline_at()
        receipt = self._transfer_proof(target, deadline)
        path = self._local_transfer_approval_path()
        approval = (
            transfer._object(transfer._bounded_file(path, MAX_JSON_FILE_BYTES))
            if path.exists()
            else None
        )
        if receipt is None:
            if approval is not None:
                raise VastRemoteError("the approved local transfer has no matching host receipt")
            self._work_timeout(deadline_at=deadline)
            return rows
        assert self.pin is not None
        if approval != {"host_key_fingerprint": self.pin.key.fingerprint, "receipt": receipt}:
            raise VastRemoteError("the host transfer receipt lacks the matching local approval")
        sizes = {
            f"{destination}/{TRANSFER_MANIFEST}": receipt["manifest_bytes"],
            f"{destination}/{TRANSFER_ARCHIVE}": receipt["archive_bytes"],
        }
        if (
            len(candidates) != len(pair_names)
            or {match[2]: int(match[1]) for _, match in candidates} != sizes
        ):
            raise VastRemoteError("the evidence listing differs from the approved transfer receipt")
        self._work_timeout(deadline_at=deadline)
        omitted = {row for row, _ in candidates}
        return [row for row in rows if row not in omitted]

    def _collection_cutoff(self) -> tuple[int, float]:
        assert self._rental_start_epoch is not None
        # Keep both the owned local receive cleanup and operator shutdown inside
        # the original finish reserve, on one whole-second epoch-relative cutoff.
        offset = math.floor(
            self._phase_deadline_at() - self.profile.session.stop_wait_seconds - self.started_at
        )
        return int(self._rental_start_epoch) + offset, self.started_at + offset

    def _collection_binding(
        self, expected_commit: str, limits: evidence_pull.Limits, cutoff_epoch: int
    ) -> tuple[dict[str, Any], transfer.TransferTarget, dict[str, Any] | None]:
        assert self.pin is not None and self._rental_start_epoch is not None
        cutoff = self.started_at + (cutoff_epoch - int(self._rental_start_epoch))
        head = self._require(
            self.remote(["git", "rev-parse", "HEAD"], work_bound=True, deadline_at=cutoff),
            "verifying the evidence checkout",
        ).strip()
        self._work_timeout(deadline_at=cutoff)
        if (
            len(head) != 40
            or not _COMMIT_PATTERN.fullmatch(head)
            or not head.startswith(expected_commit)
        ):
            raise VastRemoteError("the evidence checkout differs from the expected commit")
        target = transfer.load_target(self.root, self.profile.host_profile)
        if target.host_profile != self.host:
            raise VastRemoteError("the selected host profile changed before evidence collection")
        remote_path = transfer._portable(self.remote_profile_path, "remote profile", ("configs",))
        remote_raw = transfer._bounded_file(
            transfer._inside(self.root, remote_path), MAX_PROFILE_BYTES
        )
        if parse_remote_profile(transfer._object(remote_raw)) != self.profile:
            raise VastRemoteError("the selected remote profile changed before evidence collection")
        path = self._local_transfer_approval_path()
        approval: dict[str, Any] | None = None
        if path.exists():
            record = transfer._object(transfer._bounded_file(path, MAX_JSON_FILE_BYTES))
            if (
                set(record) != {"host_key_fingerprint", "receipt"}
                or record["host_key_fingerprint"] != self.pin.key.fingerprint
            ):
                raise VastRemoteError(
                    "the evidence transfer approval has a different host identity"
                )
            approval = transfer.parse_receipt(
                evidence_pull.encode(record["receipt"]), target, self._rental_start_epoch
            )
            if approval is None:
                raise VastRemoteError("the evidence transfer approval is missing its receipt")
        self._work_timeout(deadline_at=cutoff)
        binding = {
            "role": evidence_pull.ROLE,
            "epoch": self._rental_start_epoch,
            "cutoff_epoch": str(cutoff_epoch),
            "deadline_minutes": self.deadline_minutes,
            "commit": head,
            "host_profile": self.profile.host_profile,
            "host_sha256": target.host_sha256,
            "spec_sha256": target.spec_sha256,
            "remote_profile": remote_path,
            "remote_sha256": hashlib.sha256(remote_raw).hexdigest(),
            "limits": limits.document(),
        }
        self._work_timeout(deadline_at=cutoff)
        return binding, target, approval

    def _receive_collection(
        self,
        action: str,
        binding: dict[str, Any],
        approval: dict[str, Any] | None,
        scratch: Path,
        max_bytes: int,
        members: Sequence[evidence_pull.Member] | None = None,
    ) -> Path:
        request: dict[str, Any] = {"binding": binding, "approval": approval}
        if members is not None:
            request["files"] = [member.document() for member in members]
        fields = binding["limits"]
        words = [
            "python3",
            "-B",
            "-m",
            "image_correction.vast_evidence_pull",
            action,
            "--project-root",
            ".",
            "--rental-start-epoch",
            binding["epoch"],
            "--cutoff-epoch",
            binding["cutoff_epoch"],
            "--deadline-minutes",
            str(binding["deadline_minutes"]),
            "--expect-commit",
            binding["commit"],
            "--host-profile",
            binding["host_profile"],
            "--host-sha256",
            binding["host_sha256"],
            "--spec-sha256",
            binding["spec_sha256"],
            "--remote-profile",
            binding["remote_profile"],
            "--remote-sha256",
            binding["remote_sha256"],
            "--max-total-files",
            str(fields["total_files"]),
            "--max-total-bytes",
            str(fields["total_bytes"]),
            "--batch-files",
            str(fields["batch_files"]),
            "--batch-bytes",
            str(fields["batch_bytes"]),
        ]
        command = remote_command(self.profile.ssh.remote_project_root, words, env=remote_env())
        request_path = scratch / "request.json"
        result = scratch / "received"
        with request_path.open("xb") as handle:
            handle.write(evidence_pull.encode(request))
        cutoff = self.started_at + (int(binding["cutoff_epoch"]) - int(binding["epoch"]))
        cleanup = float(self.profile.session.stop_wait_seconds)
        self._work_timeout(deadline_at=cutoff)
        with request_path.open("rb") as source, result.open("xb") as output:
            code = self.rt.receive(
                self._ssh_argv(self.usable[self.route], command),
                source,
                output,
                max_bytes,
                self._work_timeout(
                    float(self.profile.ssh.remote_command_timeout_seconds),
                    deadline_at=cutoff,
                ),
                cleanup,
            )
        self._work_timeout(deadline_at=cutoff)
        if code != 0 or result.stat().st_size > max_bytes:
            raise VastRemoteError("the read-only evidence request did not complete")
        return result

    def collect_evidence(
        self,
        *,
        expected_commit: str,
        max_total_files: int,
        max_total_bytes: int,
        host_stopped: bool,
    ) -> int:
        """Return supervised host evidence without invoking the option (b) lifecycle."""
        if not host_stopped or self.conn.fingerprint is None or self._rental_start_epoch is None:
            raise VastRemoteError(
                "collection requires the original host and stopped-plan assertion"
            )
        if (
            not _COMMIT_PATTERN.fullmatch(expected_commit)
            or self.deadline_minutes > self.host.session.deadline_minutes
        ):
            raise VastRemoteError("the expected commit or original rental deadline is invalid")
        validate_deadline_minutes(self.deadline_minutes, self.profile)
        settings = self.profile.session
        limits = evidence_pull.Limits(
            max_total_files, max_total_bytes, settings.max_pull_files, settings.max_pull_file_bytes
        )
        scratch = transfer._inside(
            self.root,
            transfer._portable(
                f"{settings.known_hosts_dir}/{self.run_id}", "collection scratch", (".tmp",)
            ),
        )
        destination = transfer._inside(self.root, f"{settings.evidence_dir}/{self.run_id}")
        if scratch != self.session_dir or destination != self.evidence_dir:
            raise VastRemoteError("the evidence collection paths have changed")
        if scratch.exists() or destination.exists():
            raise VastRemoteError("the evidence collection run id already exists")
        self._finishing = True
        self._start_clock()
        cutoff_epoch, preliminary_cutoff = self._collection_cutoff()
        self._work_timeout(deadline_at=preliminary_cutoff)
        scratch.mkdir(parents=True, exist_ok=False)
        destination.mkdir(parents=True, exist_ok=False)
        identities = {path: path.lstat() for path in (scratch, destination)}

        def check_directories() -> None:
            for path, identity in identities.items():
                checked = transfer._inside(self.root, path.relative_to(self.root).as_posix())
                current = checked.lstat()
                if not stat.S_ISDIR(current.st_mode) or not os.path.samestat(identity, current):
                    raise VastRemoteError("the owned evidence collection directory changed")

        delivered: list[evidence_pull.Member] = []
        inventory_digest: str | None = None
        try:
            check_directories()
            self.pin_host_key(work_bound=True, exclusive=True, deadline_at=preliminary_cutoff)
            check_directories()
            assert self.pin is not None
            self._verify_staged_origin(before_bootstrap=True, deadline_at=preliminary_cutoff)
            # The trusted host age can shorten the monotonic cutoff.
            tightened_cutoff = self.started_at + (cutoff_epoch - int(self._rental_start_epoch))
            self._work_timeout(deadline_at=tightened_cutoff)
            binding, target, approval = self._collection_binding(
                expected_commit, limits, cutoff_epoch
            )
            cutoff = self.started_at + (int(binding["cutoff_epoch"]) - int(binding["epoch"]))

            def check_time() -> None:
                self._work_timeout(deadline_at=cutoff)

            check_directories()
            with transfer._private_write_directory(scratch) as temporary:
                payload = self._receive_collection(
                    "inventory", binding, approval, temporary, MAX_JSON_FILE_BYTES
                )
                raw = transfer._bounded_file(payload, MAX_JSON_FILE_BYTES)
            members = evidence_pull.parse_inventory(raw, binding, target, approval, limits)
            inventory_digest = hashlib.sha256(raw).hexdigest()
            total = sum(member.size for member in members)
            largest_batch = max(
                sum(item.size for item in batch) for batch in evidence_pull.batches(members, limits)
            )
            spool_bytes = max(largest_batch, len(raw)) + MAX_JSON_FILE_BYTES
            if (
                shutil.disk_usage(destination).free < total + len(raw) + spool_bytes
                or shutil.disk_usage(scratch).free < spool_bytes
            ):
                raise VastRemoteError("insufficient local disk for the evidence collection")
            check_time()
            check_directories()
            inventory_path = destination / "inventory.json"
            owned_inventory: dict[Path, os.stat_result] = {}
            transfer._write_exclusive(inventory_path, raw, owned_inventory)
            inventory_identity = owned_inventory[inventory_path]

            def check_published(
                path: Path, data: bytes, identity: os.stat_result, kind: str
            ) -> None:
                check_time()
                check_directories()
                checked = transfer._inside(self.root, path.relative_to(self.root).as_posix())
                try:
                    with transfer._regular_file(checked) as source:
                        verified = os.fstat(source.fileno())
                        if (
                            not stat.S_ISREG(verified.st_mode)
                            or verified.st_nlink != 1
                            or not os.path.samestat(identity, verified)
                        ):
                            raise VastRemoteError(
                                f"the persisted evidence {kind} was replaced or linked"
                            )
                        if verified.st_size != len(data) or source.read(len(data) + 1) != data:
                            raise VastRemoteError(f"the persisted evidence {kind} changed")
                    current = checked.lstat()
                    if (
                        not stat.S_ISREG(current.st_mode)
                        or current.st_nlink != 1
                        or not os.path.samestat(verified, current)
                        or current.st_size != verified.st_size
                        or current.st_mtime_ns != verified.st_mtime_ns
                        # POSIX ctime also detects metadata changes with restored mtime.
                        # Windows ctime is creation time and is not a change-time witness.
                        or (os.name == "posix" and current.st_ctime_ns != verified.st_ctime_ns)
                    ):
                        raise VastRemoteError(
                            f"the persisted evidence {kind} changed during verification"
                        )
                except OSError as error:
                    raise VastRemoteError(
                        f"the persisted evidence {kind} is unavailable"
                    ) from error
                check_directories()
                check_time()

            check_published(inventory_path, raw, inventory_identity, "inventory")
            output_dir = destination / "remote"
            output_dir.mkdir()
            for batch in evidence_pull.batches(members, limits):
                check_directories()
                size = sum(member.size for member in batch)
                with transfer._private_write_directory(scratch) as temporary:
                    payload = self._receive_collection(
                        "batch", binding, approval, temporary, size, batch
                    )
                    if payload.stat().st_size != size:
                        raise VastRemoteError("the evidence batch has the wrong size")
                    check_directories()
                    with transfer._regular_file(payload) as source:
                        evidence_pull.accept_batch(
                            self.root, output_dir, source, batch, delivered, check_time
                        )
                check_time()
            check_directories()
            with transfer._private_write_directory(scratch) as temporary:
                payload = self._receive_collection(
                    "inventory", binding, approval, temporary, MAX_JSON_FILE_BYTES
                )
                final = transfer._bounded_file(payload, MAX_JSON_FILE_BYTES)
            evidence_pull.parse_inventory(final, binding, target, approval, limits)
            if final != raw:
                raise VastRemoteError("the host evidence inventory changed during collection")
            check_directories()
            evidence_pull.verify_local(self.root, output_dir, members, check_time)
            if delivered != members:
                raise VastRemoteError("verified evidence delivery differs from its inventory")
            check_time()
            complete = {
                "schema": evidence_pull.SCHEMA,
                "role": evidence_pull.ROLE,
                "status": "complete",
                "inventory_sha256": inventory_digest,
                "host_key_fingerprint": self.pin.key.fingerprint,
                "files": len(delivered),
                "bytes": total,
            }
            owned: dict[Path, os.stat_result] = {}
            complete_path = destination / "collection-complete.json"
            complete_raw = evidence_pull.encode(complete)
            try:
                check_published(inventory_path, raw, inventory_identity, "inventory")
                transfer._write_exclusive(complete_path, complete_raw, owned)
                check_published(
                    complete_path, complete_raw, owned[complete_path], "completion receipt"
                )
                check_published(inventory_path, raw, inventory_identity, "inventory")
            except BaseException as error:
                transfer._cleanup_files(owned, error)
                raise
        except BaseException as error:
            incomplete = {
                "schema": evidence_pull.SCHEMA,
                "role": evidence_pull.ROLE,
                "status": "incomplete",
                "inventory_sha256": inventory_digest,
                "expected_host_key_fingerprint": self.conn.fingerprint,
                "rental_start_epoch": self._rental_start_epoch,
                "deadline_minutes": self.deadline_minutes,
                "limits": limits.document(),
                "files": len(delivered),
                "bytes": sum(member.size for member in delivered),
                "last_verified_path": delivered[-1].path if delivered else None,
            }
            # Retain successful members and the original failure even if local
            # storage cannot record a separate incomplete receipt.
            try:
                check_directories()
                transfer._write_exclusive(
                    destination / "collection-incomplete.json", evidence_pull.encode(incomplete), {}
                )
            except BaseException:
                transfer._note_cleanup_failure(error)
                self.log("the incomplete evidence receipt could not be recorded")
            raise
        return len(delivered)

    def pull_evidence(self) -> int:
        """Copy ``runs/`` from the host, verify every file by SHA-256, then record it."""

        session = self.profile.session
        self._require(self.remote(["mkdir", "-p", "runs"]), "creating the remote runs directory")
        # No backslash in the command (POSIX-only tokens): stat prints "<bytes> <path>" per file.
        code, out, _ = self.remote(
            ["find", "runs", "-type", "f", "-exec", "stat", "-c", "%s %n", "{}", "+"]
        )
        if code != 0:
            raise VastRemoteError("listing the remote evidence failed")
        rows = [line for line in out.splitlines() if line.strip()]
        rows = self._evidence_without_approved_transfer(rows)
        if len(rows) > session.max_pull_files:
            raise VastRemoteError("the remote evidence has more files than session.max_pull_files")
        pulled = 0
        for row in rows:
            match = _FIND_ROW.fullmatch(row.strip())
            if match is None or not _REMOTE_EVIDENCE_PATH.fullmatch(match.group(2)):
                raise VastRemoteError("a remote evidence path is not a plain runs/ path")
            relative = match.group(2)
            if (
                ".." in PurePosixPath(relative).parts
                or int(match.group(1)) > session.max_pull_file_bytes
            ):
                raise VastRemoteError(f"remote evidence file {relative} is unsafe or too large")
            hash_code, hash_out, _ = self.remote(["sha256sum", "--", relative])
            if hash_code != 0 or not _SHA256_PATTERN.fullmatch(
                hash_out.split()[0] if hash_out.split() else ""
            ):
                raise VastRemoteError(f"hashing remote evidence file {relative} failed")
            command = remote_command(self.profile.ssh.remote_project_root, ["cat", "--", relative])
            code, data, _ = self._run_ssh(command)
            expected = hash_out.split()[0]
            if code != 0 or hashlib.sha256(data).hexdigest() != expected:
                raise VastRemoteError(f"remote evidence file {relative} failed its hash check")
            target = resolve_in_root(
                self.root,
                f"{session.evidence_dir}/{self.run_id}/remote/{relative.removeprefix('runs/')}",
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as handle:
                handle.write(data)
            self.ledger.add_file("evidence", self.root, target.relative_to(self.root).as_posix())
            pulled += 1
        return pulled

    def teardown(self) -> None:
        """Idempotent; every action is attempted and its failure recorded, never raised.

        An interrupt inside an action is remembered and the remaining actions still run, so a
        second Ctrl-C cannot leave keys or a tunnel behind; run() re-raises it afterwards.
        """

        def attempt(label: str, action: Callable[[], Any]) -> None:
            try:
                action()
            except (KeyboardInterrupt, SystemExit) as error:
                self.interrupt = self.interrupt or error
                self.issues.append(f"{label}: interrupted")
            except (VastRemoteError, VastHostError, OSError, ValueError) as error:
                self.issues.append(f"{label}: {self.redact(str(error))[:300]}")
            except Exception as error:  # a cleanup step must never abort the rest
                text = self.redact(f"{type(error).__name__}: {error}")
                self.issues.append(f"{label}: unexpected {text[:300]}")

        self._finishing = True
        # No code path may start a tunnel child after this point: close the supervisor before the
        # watchdog is joined, so a reconnect in flight cannot spawn behind the final stop.
        if self.watchdog is not None:
            self.watchdog.request_halt()
        if self.supervisor is not None:
            self.tunnel_endpoint = self.usable[self.supervisor.endpoint_index].kind
            attempt("tunnel-close", self.supervisor.close)
        if self.watchdog is not None:
            attempt("watchdog-halt", self.watchdog.halt)
        # The remote steps need only the pinned host key; keys may be pushed before the tunnel.
        if self.pin is not None:
            # Last started, first stopped; the last stop runs the full gpu-free check.
            self._saving_key_cleanup_time = self.remote_dirty
            try:
                for name in reversed(list(self.holder_pids)):
                    attempt(f"stop {name}", functools.partial(self.stop_service, name))
            finally:
                self._saving_key_cleanup_time = False
            if self.remote_dirty:
                keys = ["scrub", "--project-root", "."]
                for service in self._services_in_order():
                    keys += ["--secret", PurePosixPath(service.key_file).name]
                attempt("remote-key-scrub", lambda: self._require(self.helper(*keys), "key scrub"))

                def pull() -> None:
                    self.pull_evidence()
                    self.pull_ok = True

                if self.holder_pids or self._unconfirmed_holder:
                    # Keep runtime state on the host for owned shutdown and log redaction.
                    self.issues.append("evidence-not-pulled: holder cleanup could not be verified")
                else:
                    attempt("evidence-pull", pull)
                    scrub = ["scrub", "--project-root", ".", "--path", ".tmp"]
                    if self.pull_ok:
                        scrub += ["--path", "runs"]
                    else:
                        self.issues.append("evidence-not-pulled: remote runs/ was kept")
                    attempt(
                        "remote-scrub",
                        lambda: self._require(self.helper(*scrub), "the remote scrub"),
                    )
        if self.supervisor is not None:
            attempt("tunnel-stop", self.supervisor.stop)
        for relative in list(self.written_keys):
            attempt(
                f"delete-key {relative}",
                functools.partial(resolve_in_root(self.root, relative).unlink, missing_ok=True),
            )
        self.written_keys.clear()

    # -- run ------------------------------------------------------------------------

    def label(self) -> str:
        if not self.rt.live:
            return LABEL_TEST_DOUBLE
        return self.profile.result_label if self.host_verified else LABEL_UNVERIFIED_HOST

    def run(self) -> SessionResult:
        steps = self.profile.e2e.steps
        connect_error = ""
        in_step = False
        try:
            try:
                self.connect()
            except HostKeyMismatchError as error:
                connect_error = f"host key refused: {error}"
            except (VastRemoteError, VastHostError, OSError) as error:
                connect_error = self.redact(str(error))
            except Exception as error:  # still tear down and report
                connect_error = self.redact(f"unexpected {type(error).__name__}: {error}")
            for step in steps:
                started = self.rt.monotonic()
                minute = round((started - self.started_at) / 60.0, 2) if self.started_at else 0.0
                if connect_error:
                    outcome, reason = "not_run", f"the session did not start: {connect_error}"
                else:
                    in_step = True
                    outcome, reason = self.execute_step(step)
                    in_step = False
                self.records.append(
                    StepRecord(
                        step.step_id,
                        outcome,
                        reason,
                        minute,
                        round(self.rt.monotonic() - started, 2),
                    )
                )
                self.log(f"{outcome.upper():8} {step.step_id}: {reason}")
        except (KeyboardInterrupt, SystemExit) as error:
            self.interrupt = self.interrupt or error
            self.issues.append("interrupted: the session was cancelled before it finished")
            connect_error = connect_error or "interrupted"
            for step in steps[len(self.records) :]:
                if in_step:
                    outcome, reason = "failed", "interrupted while the step was running"
                    in_step = False
                else:
                    outcome, reason = "not_run", "interrupted"
                self.records.append(StepRecord(step.step_id, outcome, reason, 0.0, 0.0))
        try:
            try:
                self.teardown()
            except (KeyboardInterrupt, SystemExit) as error:
                self.interrupt = self.interrupt or error
                self.issues.append("teardown: interrupted")
            self.print_destroy_line()
            result = self.finish(connect_error)
        finally:
            self.print_destroy_line()
        if self.interrupt is not None:
            raise self.interrupt
        return result

    def finish(self, connect_error: str) -> SessionResult:
        failed = any(record.outcome != "passed" for record in self.records)
        if self.issues:
            code = 4
        elif failed or connect_error:
            code = 3
        else:
            code = 0
        label = self.label()
        report = {
            "schema_version": REPORT_SCHEMA,
            "label": label,
            "result_label": self.profile.result_label,
            "live": self.rt.live,
            "host_verified": self.host_verified,
            "gpu_name": self.gpu_name,
            "host_key_fingerprint": self.pin.fingerprint if self.pin else None,
            "host_key_pin": (
                {
                    "method": self.pin.method,
                    "key_type": self.pin.key.key_type,
                    "endpoints": list(self.pin.endpoints),
                }
                if self.pin
                else None
            ),
            "tunnel_endpoint": self.tunnel_endpoint,
            "vram_cap_mib": None if self.cap_bytes is None else self.cap_bytes // MIB,
            "fit_table": list(self.fit_table),
            "usable_sets": self.usable_sets(),
            "solo_peak_mib": dict(self.solo_peak_mib),
            "weights_format": dict(self.weights_format),
            "format_attempts": list(self.format_attempts),
            "reference_cap": self.reference_cap,
            "reference_results": list(self.reference_results),
            "reaped_services": list(self.reaped),
            "run_id": self.run_id,
            "deadline_minutes": self.deadline_minutes,
            "elapsed_minutes": round(self.elapsed_minutes(), 1) if self.started_at else 0.0,
            "abort_reason": self.watchdog.reason if self.watchdog else "",
            "connect_error": connect_error,
            "exit_code": code,
            "steps": [
                {
                    "id": item.step_id,
                    "outcome": item.outcome,
                    "reason": item.reason,
                    "started_minute": item.started_minute,
                    "seconds": item.seconds,
                }
                for item in self.records
            ],
            "issues": list(self.issues),
            "reconnects": self.supervisor.reconnects if self.supervisor else 0,
            "stale_keys_discarded": list(self.stale_keys_discarded),
            "interrupted": self.interrupt is not None,
        }
        report_path = ""
        try:
            self.evidence_dir.mkdir(parents=True, exist_ok=True)
            ledger_target = self.evidence_dir / "ledger.json"
            with ledger_target.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(self.ledger.as_json())
            report["ledger_sha256"] = sha256_file(ledger_target)
            target = self.evidence_dir / "report.json"
            with target.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
            report_path = target.relative_to(self.root).as_posix()
        except OSError as error:
            self.issues.append(f"report: {error}")
            code = 4
        self.print_destroy_line()
        return SessionResult(code, list(self.records), list(self.issues), label, report_path)

    def print_destroy_line(self) -> None:
        if not self.destroy_printed:
            self.destroy_printed = True
            self.log(self.destroy_line())

    def destroy_line(self) -> str:
        minutes = self.elapsed_minutes() if self.started_at else 0.0
        return (
            "\n!!! DESTROY THE VAST INSTANCE IN THE VAST CONSOLE NOW "
            f"(session ran {minutes:.1f} minutes; the kit makes no Vast API call) !!!\n"
        )


# ---------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------


def _parse_evidence(
    root: Path, profile: RemoteProfile, path: str | None, digest: str | None
) -> tuple[str, str] | None:
    qualified = profile.local_profile.generation_mode == "qualified"
    if qualified != (path is not None) or qualified != (digest is not None):
        raise VastRemoteError(
            "--evidence-path and --evidence-sha256 are required for the qualified mode "
            "and refused otherwise"
        )
    if path is None or digest is None:
        return None
    if not _SHA256_PATTERN.fullmatch(digest):
        raise VastRemoteError("--evidence-sha256 must be 64 lowercase hex characters")
    if sha256_file(resolve_in_root(root, path)) != digest:
        raise VastRemoteError("the capability evidence file does not match its SHA-256")
    return path, digest


def _load(args: argparse.Namespace) -> tuple[Path, RemoteProfile, HostProfile]:
    root = Path(args.project_root).resolve()
    profile = load_remote_profile(root, args.remote_profile)
    host = load_host_profile(resolve_in_root(root, profile.host_profile))
    validate_against_host(profile, host)
    return root, profile, host


def _cmd_plan(args: argparse.Namespace) -> int:
    _, profile, _ = _load(args)
    print(
        f"label {profile.result_label}; one diffusion service at a time, resident services "
        f"beside it only for a measured-fit set (idle timeout "
        f"{profile.residency.idle_timeout_seconds} s)"
    )
    for name, service in sorted(profile.services.items()):
        formats = f" weights {'/'.join(service.weights_formats)}" if service.weights_formats else ""
        print(
            f"service {name} [{service.pool}]: 127.0.0.1:{service.local_port} -> remote proxy "
            f"{service.remote_proxy_port} ({service.service_id}, {service.model}){formats}"
        )
    for item in profile.residency.unsupported:
        print(f"unsupported {item.name}: {item.reason}")
    for step in profile.e2e.steps:
        target = f" {step.service}" if step.service else ""
        count = f" x{step.count}" if step.count else ""
        print(f"step {step.step_id}: {step.kind}{target}{count} ~{step.estimate_minutes} min")
    total = sum(step.estimate_minutes for step in profile.e2e.steps)
    session = profile.session
    print(
        f"estimated {total} min; recommended session {session.target_minutes} min; "
        f"hard maximum {session.max_deadline_minutes} min"
    )
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    root, profile, _ = _load(args)
    evidence = _parse_evidence(root, profile, args.evidence_path, args.evidence_sha256)
    base = resolve_in_root(root, profile.local_profile.base_config).read_text(encoding="utf-8")
    vision = resolve_in_root(root, profile.local_profile.vision_config).read_text(encoding="utf-8")
    text = render_local_profile(profile, base, vision, evidence=evidence)
    target = resolve_in_root(root, profile.session.profile_out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {profile.session.profile_out}")
    return 0


def _project_relative(root: Path, value: str) -> str:
    """A path argument as a root-relative POSIX string; an absolute path must sit inside root."""

    path = Path(value)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            raise VastRemoteError("a path argument resolves outside the project root") from None
    return value


def _connection(args: argparse.Namespace, root: Path) -> Connection:
    identity = resolve_in_root(root, _project_relative(root, args.identity_file))
    if not identity.is_file():
        raise VastRemoteError("--identity-file must name an existing file below .secrets/")
    if identity.parent != resolve_in_root(root, ".secrets"):
        raise VastRemoteError("--identity-file must sit directly in .secrets/")
    endpoints: list[Endpoint] = []
    for kind, prefix in (("direct", ""), ("proxy", "proxy_")):
        host, port, user = (getattr(args, f"{prefix}{field}") for field in ("host", "port", "user"))
        given = [value is not None for value in (host, port, user)]
        if any(given) and not all(given):
            flag = f"--{prefix.replace('_', '-')}"
            raise VastRemoteError(f"{flag}host, {flag}port and {flag}user are given together")
        if all(given):
            endpoints.append(make_endpoint(kind, host, port, user))
    return Connection(
        endpoints=tuple(endpoints),
        identity=identity,
        fingerprint=(
            parse_fingerprint(args.host_key_fingerprint) if args.host_key_fingerprint else None
        ),
    )


def _add_connection_arguments(item: argparse.ArgumentParser) -> None:
    """Run-time SSH inputs (never committed): the direct and the Vast proxy console forms."""

    forms = (("", "direct (root@<public IP>)"), ("proxy-", "Vast proxy (ssh<N>.vast.ai)"))
    for prefix, label in forms:
        item.add_argument(f"--{prefix}host", default=None, help=f"{label} host")
        item.add_argument(f"--{prefix}port", type=int, default=None, help=f"{label} port")
        item.add_argument(f"--{prefix}user", default=None, help=f"{label} user")
    item.add_argument("--identity-file", required=True, help="Project-relative key in .secrets/")
    item.add_argument(
        "--host-key-fingerprint",
        default=None,
        help="Optional SHA256:<43 chars>; without it the key is pinned by comparing both paths",
    )


def _cmd_stage(args: argparse.Namespace) -> int:
    if not args.confirm_live:
        raise VastRemoteError("stage contacts a real host; pass --confirm-live")
    root, profile, host = _load(args)
    session = VastSession(
        root,
        profile,
        host,
        _connection(args, root),
        remote_profile_path=args.remote_profile,
        deadline_minutes=profile.session.max_deadline_minutes,
        run_id=validate_run_id(args.run_id or f"stage-{new_run_id()}"),
        rental_start_epoch=args.rental_start_epoch,
    )
    try:
        session.stage(
            bundle=_project_relative(root, args.bundle),
            branch=args.branch,
            expect_commit=args.expect_commit,
            inputs_dir=_project_relative(root, args.inputs_dir) if args.inputs_dir else None,
            token_file=_project_relative(root, args.hf_token_file) if args.hf_token_file else None,
            transfer_dir=args.transfer_dir,
            transfer_manifest_sha256=args.transfer_manifest_sha256,
        )
    except HostKeyMismatchError as error:
        raise VastRemoteError(f"host key refused: {error}") from error
    return 0


def _cmd_collect_evidence(args: argparse.Namespace) -> int:
    if not args.confirm_live or not args.confirm_host_stopped or not args.host_key_fingerprint:
        raise VastRemoteError(
            "collection requires --confirm-live, --confirm-host-stopped and "
            "the original host fingerprint"
        )
    root, profile, host = _load(args)
    deadline = validate_deadline_minutes(args.deadline_minutes, profile)
    session = VastSession(
        root,
        profile,
        host,
        _connection(args, root),
        remote_profile_path=args.remote_profile,
        deadline_minutes=deadline,
        run_id=validate_run_id(args.run_id),
        rental_start_epoch=args.rental_start_epoch,
    )
    try:
        count = session.collect_evidence(
            expected_commit=args.expect_commit,
            max_total_files=args.max_total_files,
            max_total_bytes=args.max_total_bytes,
            host_stopped=args.confirm_host_stopped,
        )
    except OSError as error:
        raise VastRemoteError("supervised evidence storage could not be accessed") from error
    print(f"verified supervised host evidence files: {count}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    if not args.confirm_live:
        raise VastRemoteError("run starts a real session; pass --confirm-live")
    root, profile, host = _load(args)
    deadline = validate_deadline_minutes(args.deadline_minutes, profile)
    connection = _connection(args, root)
    evidence = _parse_evidence(root, profile, args.evidence_path, args.evidence_sha256)
    run_id = validate_run_id(args.run_id or new_run_id())
    session = VastSession(
        root,
        profile,
        host,
        connection,
        remote_profile_path=args.remote_profile,
        deadline_minutes=deadline,
        run_id=run_id,
        evidence=evidence,
        discard_stale_keys=args.discard_stale_keys,
        rental_start_epoch=args.rental_start_epoch,
    )
    try:
        result = session.run()
    except KeyboardInterrupt:
        print(
            "interrupted: cleanup ran; see report.json in the evidence directory",
            file=sys.stderr,
        )
        return EXIT_INTERRUPTED
    print(f"label={result.label} exit={result.exit_code} report={result.report_path}")
    for issue in result.issues:
        print(f"ISSUE {issue}", file=sys.stderr)
    return result.exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vast_remote_session", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(item: argparse.ArgumentParser) -> None:
        item.add_argument("--project-root", default=".")
        item.add_argument("--remote-profile", default="configs/vast/l40s-remote.json")

    plan = sub.add_parser("plan", help="Print the option (b) plan; offline")
    common(plan)
    plan.set_defaults(func=_cmd_plan)

    render = sub.add_parser("render-profile", help="Write the local tunnel runtime profile")
    common(render)
    render.add_argument("--evidence-path", default=None)
    render.add_argument("--evidence-sha256", default=None)
    render.set_defaults(func=_cmd_render)

    run = sub.add_parser("run", help="Run a live session against a rented host")
    common(run)
    run.add_argument("--confirm-live", action="store_true")
    _add_connection_arguments(run)
    run.add_argument("--deadline-minutes", type=int, required=True)
    run.add_argument("--rental-start-epoch", help="Original Unix rental start in UTC seconds")
    run.add_argument("--run-id", default=None)
    run.add_argument(
        "--discard-stale-keys",
        action="store_true",
        help="Delete session key files left by an earlier aborted run instead of refusing",
    )
    run.add_argument("--evidence-path", default=None)
    run.add_argument("--evidence-sha256", default=None)
    run.set_defaults(func=_cmd_run)

    stage = sub.add_parser("stage", help="Upload the bundle and plan inputs to a rented host")
    common(stage)
    stage.add_argument("--confirm-live", action="store_true")
    _add_connection_arguments(stage)
    stage.add_argument("--bundle", required=True)
    stage.add_argument("--branch", required=True)
    stage.add_argument("--expect-commit", required=True)
    stage.add_argument("--inputs-dir", default=None)
    stage.add_argument(
        "--transfer-dir", help="Project-relative directory containing the approved transfer pair"
    )
    stage.add_argument(
        "--transfer-manifest-sha256", help="Approved SHA-256 of the transfer MANIFEST.json"
    )
    stage.add_argument("--hf-token-file", default=None, help="Optional file in .secrets/")
    stage.add_argument("--run-id", default=None)
    stage.add_argument("--rental-start-epoch", help="Original Unix rental start in UTC seconds")
    stage.set_defaults(func=_cmd_stage)

    collect = sub.add_parser("collect-evidence", help="Return supervised host evidence read-only")
    common(collect)
    _add_connection_arguments(collect)
    collect.add_argument("--confirm-live", action="store_true")
    collect.add_argument("--confirm-host-stopped", action="store_true")
    collect.add_argument("--rental-start-epoch", required=True)
    collect.add_argument("--deadline-minutes", type=int, required=True)
    collect.add_argument("--expect-commit", required=True)
    collect.add_argument("--run-id", required=True)
    collect.add_argument("--max-total-files", type=int, required=True)
    collect.add_argument("--max-total-bytes", type=int, required=True)
    collect.set_defaults(func=_cmd_collect_evidence)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point; every expected failure prints one safe line and returns 2."""

    args = build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.func(args))
    except (VastRemoteError, VastHostError) as error:
        print(f"vast_remote_session: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    with contextlib.suppress(AttributeError):
        socket.setdefaulttimeout(None)
    raise SystemExit(main())
