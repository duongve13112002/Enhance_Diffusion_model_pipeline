"""Isolated Linux subreaper ownership, including caller death and double forks."""

from __future__ import annotations

import argparse
import array
import ctypes
import errno
import json
import math
import os
import re
import select
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any, BinaryIO, cast

from image_correction.json_depth import loads_bounded
from image_correction.wait_limits import INT32_MAX, bounded_wait

from .process_origin import (
    PARENT_PACKAGE_ROOT,
    child_origin_environment,
    require_parent_origin,
)
from .sam3_process_ownership import MAX_OWNED_PROCESSES, ProcessOwnershipError

# Linux prctl ABI and bounded private IPC constants; not deployment defaults.
PR_SET_CHILD_SUBREAPER = 36
PR_GET_CHILD_SUBREAPER = 37
MAX_CONTROL_BYTES = 131_072
# Protocol-bound: the deepest valid private JSON frame ({"kind":"ids","ids":[...]})
# nests two containers. Deeper input is refused before the decoder recurses on it.
MAX_FRAME_NESTING = 2
# Safety-bound responsiveness to caller death/child exit, not an inference deadline.
# It is also the minimum reaper tick: custody traffic never shortens it.
REAPER_POLL_SECONDS = 0.01
# Safety-bound: GPU lease descriptors one guardian may inherit (one per configured GPU
# of a worker slot; the lease schema accepts CUDA indices 0..99). A custody root holds
# at most this many deposited lease descriptors for its whole tree.
MAX_INHERITED_DESCRIPTORS = 100
# Safety-bound: descriptors 0-2 are replaced by the guardian's and the worker's standard
# streams, so a lease lock passed through them would silently stop being held.
FIRST_INHERITABLE_DESCRIPTOR = 3
# Protocol-bound: names the inherited lease deposit endpoint (an AF_UNIX SOCK_SEQPACKET
# descriptor number) that a custody-offering guardian hands its worker tree.
LEASE_DEPOSIT_ENV = "IMAGE_CORRECTION_LINUX_LEASE_DEPOSIT_FD"
# Protocol-bound custody session frames between a nested guardian and its custody root.
HELD_FRAME = b'{"kind":"held"}\n'
WITHDRAW_FRAME = b'{"kind":"withdraw"}\n'
RELEASED_FRAME = b'{"kind":"released"}\n'
# Protocol-bound: the exact deposit bytes a guardian sends. The custody root matches
# them literally and never runs a JSON decoder on depositor input.
DEPOSIT_FRAME = re.compile(rb'\{"kind":"deposit","leases":([1-9][0-9]{0,2})\}\n')

# Bounded wire codes; host exception strings never cross the control boundary.
SETUP_REASONS = {
    "prctl_unavailable": (
        "Linux ownership requires PR_SET/GET_CHILD_SUBREAPER support and permission"
    ),
    "subreaper_not_set": "Linux PR_SET/GET_CHILD_SUBREAPER did not enable child adoption",
    "procfs_unavailable": "Linux ownership requires readable procfs children interfaces",
    "handshake_oversize": "Linux ownership handshake exceeded its bounded frame size",
    "worker_spawn_failed": "Linux owned worker could not be launched",
    "lease_custody_failed": (
        "Linux GPU lease custody could not be established with the owning guardian"
    ),
    "launch_abandoned": (
        "Linux guardian startup was abandoned or stopped before its worker was launched"
    ),
    "cleanup_unverified": "Linux descendant cleanup is unverified; guardian retains ownership",
    "guardian_error": "Linux guardian protocol or runtime prerequisite failed",
}
# Refusals reported before any worker exists. Only these may precede a terminal proof
# without latching the owner as unverified: the guardian then has no children to reap.
PRELAUNCH_REASONS = frozenset(
    {
        "prctl_unavailable",
        "subreaper_not_set",
        "procfs_unavailable",
        "worker_spawn_failed",
        "lease_custody_failed",
        "launch_abandoned",
    }
)


class LinuxSetupError(ProcessOwnershipError):
    def __init__(self, reason: object) -> None:
        # The type is checked before membership: a list or object reason is unhashable.
        self.reason = (
            reason if isinstance(reason, str) and reason in SETUP_REASONS else "guardian_error"
        )
        super().__init__(SETUP_REASONS[self.reason])


class LinuxDeadlineError(ProcessOwnershipError):
    """The configured total deadline passed; nothing is latched and nothing was certified."""


class LinuxLaunchError(ProcessOwnershipError):
    """Raised for every failure once a guardian may exist; carries its only owner.

    ``owner`` is ``None`` when no guardian process was created. A non-``None`` owner
    that is not ``cleanup_verified`` must be retained by the caller, never dropped.
    """

    def __init__(self, message: str, owner: LinuxOwnedProcess | None) -> None:
        self.owner = owner
        self.cleanup_verified = owner is None or owner.cleanup_verified
        super().__init__(message)


def _validated_inherited_descriptors(descriptors: Sequence[int]) -> tuple[int, ...]:
    """Accept only distinct integer descriptors above the standard streams, bounded."""

    if (
        isinstance(descriptors, (str, bytes))
        or len(descriptors) > MAX_INHERITED_DESCRIPTORS
        or any(
            type(value) is not int or value < FIRST_INHERITABLE_DESCRIPTOR for value in descriptors
        )
        or len(set(descriptors)) != len(descriptors)
    ):
        raise ValueError(
            "Linux inherited descriptors must be distinct integers above the standard "
            "streams (>= 3); a lease opened while a standard stream was closed cannot be "
            "inherited safely"
        )
    return tuple(descriptors)


def _upward_deposit_descriptor() -> int | None:
    """Return the lease deposit endpoint this process inherited from a custody root."""

    raw = os.environ.get(LEASE_DEPOSIT_ENV)
    if raw is None:
        return None
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 9) or (
        int(raw) < FIRST_INHERITABLE_DESCRIPTOR
    ):
        raise ValueError("Linux lease deposit endpoint is invalid")
    return int(raw)


def _require_seqpacket_endpoint(descriptor: int) -> None:
    """Fail unless ``descriptor`` is an open AF_UNIX SOCK_SEQPACKET socket; never closes it."""

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux lease custody is unavailable on this platform")
    probe = socket.socket(fileno=descriptor)
    try:
        if probe.family != socket.AF_UNIX or probe.type != socket.SOCK_SEQPACKET:
            raise OSError("Linux lease deposit endpoint is not an AF_UNIX SOCK_SEQPACKET socket")
    finally:
        probe.detach()


def validate_linux_ownership_bounds(*values: float) -> None:
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
        for value in values
    ):
        raise ValueError("Linux ownership deadlines must be finite positive seconds")


def establish_linux_subreaper() -> None:
    """Must run in the isolated supervisor before it creates its first child."""

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux subreaper ownership is unavailable on this platform")
    try:
        prctl = ctypes.CDLL(None, use_errno=True).prctl
        prctl.argtypes = [
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        prctl.restype = ctypes.c_int
        enabled = ctypes.c_int()
        if (
            prctl(PR_SET_CHILD_SUBREAPER, ctypes.c_void_p(1), 0, 0, 0) != 0
            or prctl(PR_GET_CHILD_SUBREAPER, ctypes.byref(enabled), 0, 0, 0) != 0
            or enabled.value != 1
        ):
            raise LinuxSetupError("subreaper_not_set")
    except (OSError, AttributeError) as error:
        raise LinuxSetupError("prctl_unavailable") from error
    try:
        _direct_children()
    except (OSError, ProcessOwnershipError) as error:
        raise LinuxSetupError("procfs_unavailable") from error


def _children(pid: int) -> tuple[int, ...]:
    """Enumerate every thread's children; fail rather than return a partial tree."""

    found: set[int] = set()
    for count, task in enumerate((Path("/proc") / str(pid) / "task").iterdir()):
        if count >= MAX_OWNED_PROCESSES:
            raise ProcessOwnershipError("Linux thread enumeration exceeded its bound")
        try:
            with (task / "children").open("rb") as stream:
                raw = stream.read(MAX_CONTROL_BYTES + 1)
        except FileNotFoundError:
            if task.exists():
                raise OSError("Linux procfs children interface is unavailable") from None
            continue  # A thread that exited cannot retain an unadopted child.
        if len(raw) > MAX_CONTROL_BYTES:
            raise ProcessOwnershipError("Linux children enumeration exceeded its bound")
        try:
            found.update(int(value) for value in raw.split())
        except ValueError as error:
            raise ProcessOwnershipError("Linux children enumeration is malformed") from error
        if len(found) > MAX_OWNED_PROCESSES or any(pid <= 0 for pid in found):
            raise ProcessOwnershipError("Linux children enumeration exceeded its bound")
    return tuple(sorted(found))


def _direct_children() -> tuple[int, ...]:
    return _children(os.getpid())


def _tree_ids() -> tuple[int, ...]:
    guardian = os.getpid()
    found = {guardian}
    pending = list(found)
    while pending:
        pid = pending.pop()
        try:
            children = _children(pid)
        except FileNotFoundError:
            continue
        pending.extend(child for child in children if child not in found)
        found.update(children)
        if len(found) > MAX_OWNED_PROCESSES:
            raise ProcessOwnershipError("Linux owned tree exceeded its bound")
    # Nested guardians identify themselves through this module's exact argv.
    # This is telemetry only; no snapshot is used as reaping proof or signal authority.
    workers = []
    for pid in sorted(found - {guardian}):
        try:
            with (Path("/proc") / str(pid) / "cmdline").open("rb") as stream:
                command = stream.read(MAX_CONTROL_BYTES + 1).split(b"\0")
        except FileNotFoundError:
            continue
        if b"image_correction.linux_process_ownership" not in command:
            workers.append(pid)
    return tuple(workers)


def _decode_frame(raw: bytes | bytearray | str) -> object:
    """Decode one private JSON frame after refusing nesting beyond the protocol bound.

    The structural check runs before ``json.loads``, so peer input never drives the
    decoder into deep recursion. Callers still treat every exception from here,
    ``RecursionError`` included, as a malformed frame.
    """

    data = raw.encode("utf-8", "surrogatepass") if isinstance(raw, str) else bytes(raw)
    # This wire protocol is ASCII, including escaped non-ASCII string contents.
    # Reject NUL too: otherwise UTF-16/32 ASCII bytes can look ASCII to this check.
    if not data.isascii() or b"\x00" in data:
        raise ValueError("Linux private frame must be ASCII")
    return loads_bounded(data, max_depth=MAX_FRAME_NESTING)


def _send(control: socket.socket, payload: dict[str, Any]) -> None:
    data = json.dumps(payload, separators=(",", ":")).encode("ascii") + b"\n"
    if len(data) > MAX_CONTROL_BYTES:
        raise ProcessOwnershipError("Linux ownership control frame exceeded its bound")
    control.sendall(data)


def _valid_ids(ids: object) -> bool:
    return (
        isinstance(ids, list)
        and len(ids) <= MAX_OWNED_PROCESSES
        and all(type(pid) is int and pid > 0 for pid in ids)
        and len(set(ids)) == len(ids)
    )


class LinuxOwnedProcess:
    """Popen-compatible pipes with teardown proof supplied by a dedicated reaper.

    The proof state is monotonic. Any guardian error report, EOF, malformed, oversize,
    unsolicited, duplicate or otherwise stale control frame, invalid terminal proof or
    non-zero guardian exit latches the owner as unverified for its whole lifetime: a
    later ``done`` frame never certifies it and every proof-bearing call keeps
    refusing. Only a missed deadline is transient. The guardian itself keeps ownership
    of the tree until the kernel reports ECHILD; restarting the owning service is the
    recovery for a latched owner.
    """

    def __init__(
        self,
        process: subprocess.Popen[bytes],
        control: socket.socket,
        shutdown_seconds: float,
        kill_seconds: float,
        *,
        native_worker: bool = False,
    ) -> None:
        self._process = process
        self._control = control
        self._buffer = bytearray()
        self._lock = threading.RLock()
        self._shutdown_seconds = shutdown_seconds
        self._kill_seconds = kill_seconds
        self.pid = process.pid
        self.worker_pid: int | None = None
        self._native_worker = native_worker
        self.stdin = process.stdin
        self.stdout = process.stdout
        self.returncode: int | None = None
        self.cleanup_verified = False
        self._done_received = False
        self._reset_seen = False
        self._ready_seen = False
        self._setup_refused = False
        # Reply kinds still owed for requests already sent, oldest first. The guardian
        # answers in request order, so each reply frame must match the head entry.
        self._pending_replies: list[str] = []
        self._replies_consumed = 0
        self._unverified_reason: str | None = None

    @classmethod
    def spawn(
        cls,
        *,
        argv: Sequence[str],
        cwd: Path,
        env: Mapping[str, str],
        stdin: int,
        stdout: int,
        stderr: int | BinaryIO,
        startup_timeout_seconds: float,
        shutdown_seconds: float,
        kill_seconds: float,
        inherit_fds: Sequence[int] = (),
        lease_custody: bool = False,
        guardian_python: Path | None = None,
    ) -> LinuxOwnedProcess:
        """Launch the guardian and its worker.

        Every failure raises ``LinuxLaunchError``. Its ``owner`` is ``None`` when no
        guardian was created (bounds, platform or socket failure), so the caller may
        recover; otherwise it is the only owner and must be retained unless
        ``cleanup_verified``. The one exception is an interrupt, which is re-raised
        unchanged, and only after the guardian's cleanup has been verified.

        ``inherit_fds`` are caller-owned descriptors (host GPU lease locks) that only the
        guardian inherits. An ``flock`` lock lives as long as any descriptor of its open
        file description, so the exclusion outlives a caller that exits before the
        guardian has reaped the tree. The worker never inherits them: the guardian
        launches it with ``close_fds=True``. Descriptors 0-2 are refused.

        ``lease_custody`` declares that the worker is a service that may itself launch
        lease-holding guardians. The guardian then gives the worker tree a deposit
        endpoint, so every nested guardian's lease is also held by this cleanup owner
        until its own ECHILD proof (see ``_LeaseCustody``). When this process already
        runs inside such a tree, the inherited endpoint is passed to the new guardian,
        which deposits its own lease descriptors before it launches its worker.
        """

        try:
            validate_linux_ownership_bounds(startup_timeout_seconds, shutdown_seconds, kill_seconds)
            inherited = _validated_inherited_descriptors(inherit_fds)
            upward = _upward_deposit_descriptor()
            if upward is not None and upward in inherited:
                raise ValueError("Linux lease deposit endpoint duplicates an inherited descriptor")
        except ValueError as error:
            raise LinuxLaunchError(str(error), None) from error
        if sys.platform != "linux":
            raise LinuxLaunchError("Linux subreaper launch is unavailable on this platform", None)
        try:
            for descriptor in inherited:
                os.fstat(descriptor)
        except OSError as error:
            raise LinuxLaunchError("Linux inherited descriptor is not open", None) from error
        try:
            if upward is not None:
                _require_seqpacket_endpoint(upward)
        except OSError as error:
            raise LinuxLaunchError("Linux lease deposit endpoint is invalid", None) from error
        # Message boundaries are kernel-preserved; stream fragments cannot be
        # mistaken for a complete teardown command.
        try:
            parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        except (OSError, AttributeError) as error:
            raise LinuxLaunchError(
                "Linux ownership requires AF_UNIX SOCK_SEQPACKET control sockets", None
            ) from error
        process: subprocess.Popen[bytes] | None = None
        owned: LinuxOwnedProcess | None = None
        startup_deadline = time.monotonic() + startup_timeout_seconds
        try:
            environment = dict(env)
            # The endpoint is named only by the explicit argument below, never inherited.
            environment.pop(LEASE_DEPOSIT_ENV, None)
            # Preserve the selected checkout even when the interpreter is shared read-only.
            environment.update(child_origin_environment())
            environment["PYTHONDONTWRITEBYTECODE"] = "1"
            command = [
                argv[0] if guardian_python is None else str(guardian_python),
                "-m",
                "image_correction.linux_process_ownership",
                "--control-fd",
                str(child.fileno()),
                "--shutdown-seconds",
                str(shutdown_seconds),
                "--kill-seconds",
                str(kill_seconds),
                "--argv",
                json.dumps(list(argv)),
            ]
            passed = (child.fileno(), *inherited)
            if inherited:
                command += ["--lease-fds", json.dumps(list(inherited))]
            if upward is not None:
                command += ["--deposit-fd", str(upward)]
                passed = (*passed, upward)
            if lease_custody:
                command.append("--lease-custody")
            if guardian_python is not None:
                command.append("--report-worker-pid")
            process = subprocess.Popen(
                command,
                cwd=cwd,
                env=environment,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                bufsize=0,
                close_fds=True,
                pass_fds=passed,
                start_new_session=True,
            )
            # From here a guardian exists; wrap it before any further step can fail.
            owned = cls(
                process,
                parent,
                shutdown_seconds,
                kill_seconds,
                native_worker=guardian_python is not None,
            )
            child.close()
            payload = owned._receive(deadline=startup_deadline)
            if payload.get("kind") == "error":
                raise LinuxSetupError(payload.get("reason", "guardian_error"))
            if payload.get("kind") != "ready":
                raise owned._latch("Linux subreaper setup failed before worker launch")
            return owned
        except BaseException as error:
            if owned is None and process is not None:
                owned = cls(
                    process,
                    parent,
                    shutdown_seconds,
                    kill_seconds,
                    native_worker=guardian_python is not None,
                )
            message = (
                str(error)
                if isinstance(error, ProcessOwnershipError)
                else "Linux subreaper setup/handshake is unavailable"
            )
            if owned is not None:
                # Keep the read half open for terminal proof after the caller abandons startup.
                try:
                    with suppress(OSError):
                        parent.shutdown(socket.SHUT_WR)
                    owned._finish(time.monotonic() + shutdown_seconds + kill_seconds)
                    owned.close()
                except BaseException as cleanup_error:
                    # Ownership is handed to the caller even when an interrupt arrives here.
                    raise LinuxLaunchError(
                        f"Linux failed launch cleanup is unverified after: {message}", owned
                    ) from cleanup_error
            else:
                parent.close()
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            raise LinuxLaunchError(message, owned) from error
        finally:
            child.close()

    def _remaining(self, deadline: float) -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LinuxDeadlineError("Linux ownership configured total deadline expired")
        return remaining

    def _latch(self, message: str) -> ProcessOwnershipError:
        """Record the permanent unverified state and return the error to raise."""

        if self._unverified_reason is None:
            self._unverified_reason = message
        self.cleanup_verified = False
        return ProcessOwnershipError(message)

    def _require_unlatched(self) -> None:
        if self._unverified_reason is not None:
            raise ProcessOwnershipError(
                "Linux ownership proof is permanently unverified: " + self._unverified_reason
            )

    def _receive(self, *, deadline: float | None = None) -> dict[str, Any]:
        self._require_unlatched()
        while b"\n" not in self._buffer:
            if deadline is not None:
                self._control.settimeout(bounded_wait(self._remaining(deadline)))
            try:
                data = self._control.recv(MAX_CONTROL_BYTES + 1 - len(self._buffer))
            except ConnectionResetError as error:
                # An AF_UNIX SEQPACKET peer that closes with a command of ours still unread
                # (a stop or ids sent as it exited) reports ECONNRESET once on the next recv,
                # ahead of the frames it had already queued. The reset proves nothing either
                # way: read on so the queued terminal proof can certify, and let a missing
                # proof latch as absent. A second reset is not a kernel report of that close.
                if self._reset_seen:
                    raise self._latch("Linux ownership control channel was reset twice") from error
                self._reset_seen = True
                continue
            if not data:
                raise self._latch("Linux ownership proof is absent")
            if len(self._buffer) + len(data) > MAX_CONTROL_BYTES:
                if self._ready_seen:
                    raise self._latch(
                        "Linux ownership teardown frame exceeded its bounded frame size"
                    )
                self._latch(SETUP_REASONS["handshake_oversize"])
                raise LinuxSetupError("handshake_oversize")
            self._buffer.extend(data)
        raw, _, remaining = self._buffer.partition(b"\n")
        self._buffer = bytearray(remaining)
        # The frame is consumed: from here it is either classified or the owner latches.
        try:
            payload = _decode_frame(raw)
            if not isinstance(payload, dict):
                raise ValueError("Linux ownership control frame is not an object")
            self._classify(payload)
        except ProcessOwnershipError as error:
            if self._unverified_reason is None:  # _classify latches; never rely on it alone.
                self._latch(str(error))
            raise
        except Exception as error:
            # No frame may escape decoding or classification without latching the owner;
            # this covers RecursionError and every other decoder failure (A5-N1).
            raise self._latch("Linux ownership control frame is malformed") from error
        except BaseException:
            # An interrupt leaves the consumed frame unexplained: latch, then re-raise.
            self._latch("Linux ownership control frame was interrupted before classification")
            raise
        return payload

    def _classify(self, payload: dict[str, Any]) -> None:
        """Latch the owner on any frame that this protocol state cannot explain."""

        kind = payload.get("kind")
        # Every field type is checked before a comparison or membership test: a list or
        # object kind is unhashable and must latch, not escape as a TypeError.
        if not isinstance(kind, str):
            raise self._latch("Linux ownership control frame kind is malformed")
        if kind == "done":
            return  # Validated against the proof requirements by _accept_done.
        if kind == "ready":
            fields = {"kind", "worker_pid"} if self._native_worker else {"kind"}
            if self._ready_seen or self._setup_refused or set(payload) != fields:
                raise self._latch("Linux ownership received an unexpected ready frame")
            if self._native_worker:
                worker_pid = payload["worker_pid"]
                if type(worker_pid) is not int or not 0 < worker_pid <= INT32_MAX:
                    raise self._latch("Linux native worker PID is invalid")
                self.worker_pid = worker_pid
            self._ready_seen = True
        elif kind == "error":
            reason = payload.get("reason")
            if (
                isinstance(reason, str)
                and reason in PRELAUNCH_REASONS
                and set(payload) == {"kind", "reaped", "reason"}
                and payload["reaped"] is False
                and not self._ready_seen
                and not self._setup_refused
            ):
                self._setup_refused = True  # A never-launched tree is still proven by done.
                return
            failure = LinuxSetupError(reason if isinstance(reason, str) else "guardian_error")
            self._latch(str(failure))
            raise failure
        elif kind in {"ids", "stopping"}:
            if not self._pending_replies:
                raise self._latch(f"Linux ownership received an unsolicited {kind} frame")
            expected = self._pending_replies.pop(0)
            self._replies_consumed += 1
            if kind != expected:
                raise self._latch(
                    f"Linux ownership received a {kind} frame where {expected} was expected"
                )
            if kind == "stopping" and set(payload) != {"kind"}:
                raise self._latch("Linux ownership stopping frame is malformed")
            if kind == "ids" and (
                set(payload) != {"kind", "ids"} or not _valid_ids(payload["ids"])
            ):
                raise self._latch("Linux owned tree identities are invalid")
        else:
            raise self._latch("Linux ownership received an unknown control frame")

    def _accept_done(self, payload: dict[str, Any]) -> None:
        if (
            payload.get("kind") != "done"
            or set(payload) != {"kind", "reaped", "code"}
            or payload.get("reaped") is not True
            or type(payload.get("code")) is not int
        ):
            raise self._latch("Linux descendant termination/reaping is unverified")
        self.returncode = payload["code"]
        self._done_received = True

    def _finish(self, deadline: float) -> None:
        """Wait for a valid terminal proof and a zero guardian exit before true proof."""

        self._require_unlatched()
        while not self._done_received:
            payload = self._receive(deadline=deadline)
            if payload.get("kind") == "done":
                self._accept_done(payload)
            # Other frames are protocol-valid precursors (a late ready, a stale reply
            # or the single never-launched refusal); _receive latched everything else.
        if self._process.wait(timeout=bounded_wait(self._remaining(deadline))) != 0:
            raise self._latch("Linux guardian exited without successful reaping proof")
        self.cleanup_verified = True

    def _request(
        self, kind: str, timeout: float | None = None, *, deadline: float | None = None
    ) -> dict[str, Any]:
        self._require_unlatched()
        if deadline is None:
            bound = self._shutdown_seconds + self._kill_seconds
            deadline = time.monotonic() + (bound if timeout is None else min(bound, timeout))
        if not self._lock.acquire(timeout=bounded_wait(self._remaining(deadline))):
            raise ProcessOwnershipError("Linux ownership lock exceeded configured total deadline")
        try:
            self._require_unlatched()
            if self.cleanup_verified:
                return {"kind": "done", "reaped": True, "code": self.returncode}
            if self._done_received:
                # A valid terminal proof was already consumed, so the socket is empty by design
                # (a deadline ended before the guardian's exit was observed). Finish from that
                # proof; reading again would mistake the emptied socket for an absent proof.
                self._finish(deadline)
                return {"kind": "done", "reaped": True, "code": self.returncode}
            self._control.settimeout(bounded_wait(self._remaining(deadline)))
            # A terminal proof may already be queued after normal worker exit.
            reply = "ids" if kind == "ids" else "stopping"
            own_reply: int | None = None  # Position of this request's reply in the stream.
            try:
                _send(self._control, {"kind": kind})
                self._pending_replies.append(reply)
                own_reply = self._replies_consumed + len(self._pending_replies)
            except (BrokenPipeError, ConnectionResetError):
                pass
            while True:
                payload = self._receive(deadline=deadline)
                frame = payload.get("kind")
                if frame == "done":
                    self._accept_done(payload)
                    self._finish(deadline)
                    return payload
                if frame == reply and own_reply is not None and self._replies_consumed >= own_reply:
                    return payload
                # Anything else was classified as a valid precursor or a stale reply to
                # an earlier request that timed out; keep reading for this reply.
        finally:
            self._lock.release()

    def process_ids(self) -> tuple[int, ...]:
        payload = self._request("ids")
        if payload.get("kind") == "done":
            return ()
        ids = payload.get("ids")
        if not isinstance(ids, list):  # Narrowing only; _classify latched invalid frames.
            raise self._latch("Linux owned tree identities are invalid")
        return tuple(ids)

    def poll(self) -> int | None:
        # One configured kill bound covers the lock and any terminal proof read.
        deadline = time.monotonic() + self._kill_seconds
        if not self._lock.acquire(timeout=bounded_wait(self._remaining(deadline))):
            raise ProcessOwnershipError("Linux ownership lock exceeded configured total deadline")
        try:
            self._require_unlatched()
            if self._process.poll() is None:
                return None
            if not self.cleanup_verified:
                self._finish(deadline)
            return self.returncode
        finally:
            self._lock.release()

    def running_without_wait(self) -> bool:
        """Snapshot the guardian without waiting for a terminal proof."""

        return self._process.poll() is None

    def wait(self, timeout: float | None = None) -> int:
        bound = self._shutdown_seconds + self._kill_seconds
        deadline = time.monotonic() + (bound if timeout is None else min(bound, timeout))
        try:
            return self._wait_until(deadline)
        except LinuxDeadlineError as error:
            if timeout is None or timeout >= bound:
                raise
            # Popen.wait contract: the caller's own, shorter timeout ended before the exit and its
            # terminal proof were both in hand. The graceful phase of an adapter treats this as
            # "not yet" and escalates to stop(), which certifies under a fresh configured bound.
            raise subprocess.TimeoutExpired("linux-owned-worker", timeout) from error

    def _wait_until(self, deadline: float) -> int:
        """Wait for guardian exit and terminal proof against one absolute deadline."""

        self._require_unlatched()
        if not self._lock.acquire(timeout=bounded_wait(self._remaining(deadline))):
            raise LinuxDeadlineError("Linux ownership lock exceeded configured total deadline")
        try:
            self._require_unlatched()
            self._process.wait(timeout=bounded_wait(self._remaining(deadline)))
            self._finish(deadline)
            if self.returncode is None:
                raise self._latch("Linux owned worker exit status is absent")
            return self.returncode
        finally:
            self._lock.release()

    def terminate(self) -> None:
        if self._request("stop").get("kind") not in {"stopping", "done"}:
            raise ProcessOwnershipError("Linux termination was not acknowledged")

    def kill(self) -> None:
        if self._request("kill").get("kind") not in {"stopping", "done"}:
            raise ProcessOwnershipError("Linux escalation was not acknowledged")

    def stop(self, *, timeout: float | None = None) -> None:
        if timeout is not None:
            validate_linux_ownership_bounds(timeout)
        bound = self._shutdown_seconds + self._kill_seconds
        bound = bound if timeout is None else min(bound, timeout)
        deadline = time.monotonic() + bound
        if self._request("stop", deadline=deadline).get("kind") not in {"stopping", "done"}:
            raise ProcessOwnershipError("Linux termination was not acknowledged")
        # The same absolute deadline covers the lock, send, every receive and this wait.
        self._wait_until(deadline)
        self.close()

    def close(self) -> None:
        if not self.cleanup_verified or self._process.poll() is None:
            raise ProcessOwnershipError("Linux owner cannot close before verified reaping")
        for pipe in (self.stdin, self.stdout):
            if pipe is not None:
                pipe.close()
        self._control.close()


def check_linux_ownership_setup(
    executable: Path, root: Path, startup_seconds: float, teardown_seconds: float
) -> None:
    """CPU-only prerequisite proof before a qualifier touches GPU/model setup."""

    process = LinuxOwnedProcess.spawn(
        argv=[str(executable), "-c", "pass"],
        cwd=root,
        env={"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startup_timeout_seconds=startup_seconds,
        shutdown_seconds=teardown_seconds / 2,
        kill_seconds=teardown_seconds / 2,
    )
    try:
        process.stop()
    except Exception as error:
        # Keep the owner attached to the failure instead of dropping it.
        raise LinuxLaunchError(
            "Linux ownership preflight cleanup is unverified", process
        ) from error


def _reap(
    worker_pid: int,
    code: int | None,
    known: set[int] | None = None,
    statuses: dict[int, int] | None = None,
) -> tuple[bool, int | None]:
    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux reaping is unavailable on this platform")
    for _ in range(MAX_OWNED_PROCESSES):
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError as error:
            if error.errno != errno.ECHILD:
                raise
            return True, code  # Kernel ECHILD: no descendant remains to be adopted/reaped.
        if pid == 0:
            return False, code
        if known is not None:
            known.discard(pid)
        if pid == worker_pid:
            code = os.waitstatus_to_exitcode(status)
            if statuses is not None:
                statuses[worker_pid] = code
    return False, code  # Yield to signalling/deadline checks during a rapid fork stream.


def _signal_direct(sig: int, known: set[int] | None = None) -> None:
    # Only this single-threaded supervisor reaps these direct children. Their PIDs
    # cannot be recycled between enumeration and signalling, even if they exit.
    failure: OSError | ProcessOwnershipError | None = None
    try:
        children = _direct_children()
    except (OSError, ProcessOwnershipError) as error:
        failure = error
        children = ()
    if known is None:
        known = set()
    known.update(children)
    for pid in sorted(known):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass  # Still wait for ECHILD; ESRCH is not completeness proof.
        except OSError as error:
            failure = error
    if failure is not None:
        raise failure


def _cleanup(
    worker_pid: int,
    code: int | None,
    grace: float,
    kill: float,
    known: set[int] | None = None,
    statuses: dict[int, int] | None = None,
    custody: _LeaseCustody | None = None,
) -> int:
    """Terminate and reap to ECHILD; any error on the way makes the outcome unverified.

    The loop keeps signalling and reaping after an error so the tree still empties,
    but the first error is raised once ECHILD is reached, so a failed cleanup attempt
    is never reported as a clean one.
    """

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux cleanup is unavailable on this platform")
    if known is None:
        known = {worker_pid} if code is None else set()
    if statuses is None:
        statuses = {}
    failure: OSError | ProcessOwnershipError | None = None
    deadline = time.monotonic()
    for sig, seconds in ((signal.SIGTERM, grace), (signal.SIGKILL, kill)):
        deadline += seconds
        while True:
            try:
                empty, code = _reap(worker_pid, statuses.get(worker_pid, code), known, statuses)
            except OSError as error:
                failure = failure or error
                empty = False
            if empty:
                if failure is not None:
                    raise ProcessOwnershipError(
                        "Linux descendant cleanup reported an error before reaping completed"
                    ) from failure
                if code is None:
                    raise ProcessOwnershipError("Linux owned worker exit status is absent")
                return code
            try:
                _signal_direct(sig, known)
            except (OSError, ProcessOwnershipError) as error:
                failure = failure or error
            if time.monotonic() >= deadline:
                break
            _pause(min(REAPER_POLL_SECONDS, max(0.0, deadline - time.monotonic())), custody)
    raise ProcessOwnershipError("Linux descendant cleanup exceeded its configured deadline")


def _retain_ownership(
    worker_pid: int,
    code: int | None,
    known: set[int],
    statuses: dict[int, int] | None = None,
    custody: _LeaseCustody | None = None,
) -> int | None:
    """After unverified reporting, never exit with outstanding adopted children."""

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux retained ownership is unavailable on this platform")
    if statuses is None:
        statuses = {}
    while True:
        try:
            empty, code = _reap(worker_pid, statuses.get(worker_pid, code), known, statuses)
            if empty:
                return code
        except OSError:
            pass
        with suppress(OSError, ProcessOwnershipError):
            _signal_direct(signal.SIGKILL, known)
        _pause(REAPER_POLL_SECONDS, custody)


def _pause(seconds: float, custody: _LeaseCustody | None) -> None:
    """Wait one full quantum; a custody root keeps answering its depositors meanwhile.

    No custody failure may escape cleanup or retained ownership (A5-N2): the guardian
    must keep reaping until ECHILD whatever a depositor sends.
    """

    if custody is None or not custody.sockets():
        time.sleep(bounded_wait(seconds))
        return
    deadline = time.monotonic() + seconds
    try:
        custody.pause(seconds)  # Paced itself: it always sleeps out the quantum.
    except Exception:
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(bounded_wait(remaining))


def _report_error(control: socket.socket, error: BaseException) -> bool:
    """Send a best-effort error frame and say whether it was delivered.

    Delivery is never the failure record: the guardian also exits non-zero.
    """

    reason = error.reason if isinstance(error, LinuxSetupError) else "guardian_error"
    try:
        _send(control, {"kind": "error", "reaped": False, "reason": reason})
    except OSError:
        return False
    return True


def _prove_no_children(control: socket.socket) -> bool:
    """Require kernel ECHILD for a guardian that never launched a worker.

    Returns False when an unexpected child had to be reaped first: the tree is then
    empty again, but the outcome is a failure.
    """

    try:
        empty, _ = _reap(-1, 0, set())
    except OSError:
        empty = False
    if not empty:
        # An unexpected child exists; report it, then keep ownership until ECHILD.
        _report_error(control, LinuxSetupError("cleanup_unverified"))
        _retain_ownership(-1, 0, set())
    return empty


def _seqpacket_pair() -> tuple[socket.socket, socket.socket]:
    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux lease custody is unavailable on this platform")
    return socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)


def _send_fds(sock: socket.socket, data: bytes, descriptors: Sequence[int]) -> None:
    """Send one SCM_RIGHTS frame without blocking; a full queue raises BlockingIOError.

    The upward endpoint's open file description is shared with the service and its other
    guardians, so its O_NONBLOCK flag is never changed: the per-call ``MSG_DONTWAIT``
    flag makes this one send non-blocking whatever that shared state is.

    ``sendmsg`` is called directly. CPython 3.12's ``socket.send_fds`` accepts a
    ``flags`` argument but never passes it to ``sendmsg``, so with that wrapper a full
    queue would block on the shared blocking endpoint (A6-N1).
    """

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux lease custody is unavailable on this platform")
    rights = array.array("i", descriptors)  # SCM_RIGHTS carries C ints.
    ancillary = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)]
    if sock.sendmsg([data], ancillary, socket.MSG_DONTWAIT) != len(data):
        raise OSError("Linux lease deposit frame was sent incompletely")


def _time_left(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Linux lease custody exchange exceeded its configured deadline")
    return remaining


def _send_fds_until(
    sock: socket.socket, data: bytes, descriptors: Sequence[int], deadline: float
) -> None:
    """Retry a full deposit queue at the reaper quantum, never past ``deadline``."""

    while True:
        _time_left(deadline)
        try:
            _send_fds(sock, data, descriptors)
            return
        except BlockingIOError:
            time.sleep(min(REAPER_POLL_SECONDS, max(0.0, deadline - time.monotonic())))


def _recv_fds(sock: socket.socket) -> tuple[bytes, list[int], int]:
    """Receive one deposit frame with at most one session and the bounded lease count.

    No flags are needed (``socket.recv_fds`` would drop them, as ``send_fds`` does): only
    the custody root reads this endpoint, and only after ``select`` reports it readable,
    so one SOCK_SEQPACKET message is already queued. ``MSG_CTRUNC`` comes back in the
    returned message flags and is refused by ``_deposit_count``.
    """

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux lease custody is unavailable on this platform")
    message, descriptors, flags, _address = socket.recv_fds(
        sock, MAX_CONTROL_BYTES + 1, MAX_INHERITED_DESCRIPTORS + 1
    )
    return message, descriptors, flags


def _adopt_session(descriptor: int) -> socket.socket:
    """Wrap a received session endpoint; refuse anything but AF_UNIX SOCK_SEQPACKET."""

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux lease custody is unavailable on this platform")
    session = socket.socket(fileno=descriptor)
    if session.family != socket.AF_UNIX or session.type != socket.SOCK_SEQPACKET:
        session.detach()  # The caller closes the raw descriptor with the rest.
        raise ValueError("Linux lease custody session is not a SOCK_SEQPACKET socket")
    # The root never blocks on a depositor: sends are tiny, reads follow select().
    session.setblocking(False)
    return session


def _deposit_count(message: bytes, flags: int, received: int) -> int:
    """Validate one deposit frame and its descriptor count (one session plus leases)."""

    if flags & getattr(socket, "MSG_CTRUNC", 0) or not message.endswith(b"\n"):
        raise ValueError("Linux lease deposit frame is truncated")
    # Exact wire bytes only: depositor input never reaches a JSON decoder (A5-N2).
    match = DEPOSIT_FRAME.fullmatch(message)
    if match is None:
        raise ValueError("Linux lease deposit frame is malformed")
    leases = int(match.group(1))
    if not 1 <= leases <= MAX_INHERITED_DESCRIPTORS or received != leases + 1:
        raise ValueError("Linux lease deposit frame is malformed")
    return leases


def _is_lease_file(descriptor: int) -> bool:
    return stat.S_ISREG(os.fstat(descriptor).st_mode)


class _LeaseCustody:
    """GPU lease exclusion that one guardian keeps until its own ECHILD proof.

    A guardian started with ``--lease-custody`` and no upward endpoint is a custody
    root: its worker tree inherits a deposit endpoint. A guardian that inherits lease
    descriptors together with an upward endpoint deposits duplicates of them with that
    root before it launches its worker, and withdraws them only after its own ECHILD.
    The root keeps every deposit that was not withdrawn (its depositor was killed or its
    session failed) until the root's own ECHILD. An ancestor that SIGKILLs a
    lease-holding guardian therefore still excludes the GPU while it adopts and reaps
    the orphaned compute tree, and every cleanup owner in the chain outlives the
    exclusion it needs. A nested guardian that also offers custody passes the same
    upward endpoint on, so every deposit in the tree reaches the root.
    """

    def __init__(
        self,
        *,
        upward: socket.socket | None = None,
        leases: tuple[int, ...] = (),
        offer: bool = False,
    ) -> None:
        self.upward = upward
        self.leases = leases
        self.offer = offer
        self.endpoint: socket.socket | None = None
        self.session: socket.socket | None = None
        self.held: dict[socket.socket, tuple[int, ...]] = {}
        self.orphaned: list[int] = []

    def worker_endpoint(self) -> socket.socket | None:
        """Return the endpoint the worker inherits: the root's own, or the one passed on."""

        if not self.offer:
            return None
        if self.upward is not None:
            return self.upward
        receive, send = _seqpacket_pair()
        self.endpoint = receive
        return send

    def deposit(self, seconds: float) -> None:
        """Before the worker exists: have the custody root hold this guardian's leases.

        One absolute deadline covers the SCM_RIGHTS send, its retries against a full
        queue and the ``held`` acknowledgement (A5-N5).
        """

        if self.upward is None or not self.leases:
            return
        deadline = time.monotonic() + seconds
        local: socket.socket | None = None
        try:
            local, remote = _seqpacket_pair()
            try:
                frame = b'{"kind":"deposit","leases":%d}\n' % len(self.leases)
                _send_fds_until(self.upward, frame, (remote.fileno(), *self.leases), deadline)
            finally:
                remote.close()
            local.settimeout(bounded_wait(_time_left(deadline)))
            reply = local.recv(MAX_CONTROL_BYTES + 1)
        except (OSError, ProcessOwnershipError) as error:
            if local is not None:
                local.close()
            raise LinuxSetupError("lease_custody_failed") from error
        if reply != HELD_FRAME:
            local.close()
            raise LinuxSetupError("lease_custody_failed")
        self.session = local

    def withdraw(self, seconds: float) -> bool:
        """After this guardian's ECHILD only: ask the root to drop its deposit.

        A failed withdrawal keeps the root's copy until the root's own ECHILD. That
        over-extends the exclusion; it never shortens it, so it is not a cleanup failure.
        """

        session, self.session = self.session, None
        if session is None:
            return True
        deadline = time.monotonic() + seconds  # One bound for the send and the reply.
        try:
            session.settimeout(bounded_wait(_time_left(deadline)))
            session.sendall(WITHDRAW_FRAME)
            session.settimeout(bounded_wait(_time_left(deadline)))
            return session.recv(MAX_CONTROL_BYTES + 1) == RELEASED_FRAME
        except OSError:
            return False
        finally:
            with suppress(OSError):
                session.close()

    def release_after_echild(self, seconds: float) -> None:
        """Give up every exclusion this guardian holds; only after its ECHILD proof."""

        if not self.withdraw(seconds):
            with suppress(OSError):
                # The guardian's stderr is the worker log; the root still holds the copy.
                os.write(2, b"Linux lease custody withdrawal was not acknowledged\n")
        for descriptor in (*self.orphaned, *(fd for held in self.held.values() for fd in held)):
            with suppress(OSError):
                os.close(descriptor)
        for session in self.held:
            with suppress(OSError):
                session.close()
        self.held.clear()
        self.orphaned.clear()
        if self.endpoint is not None:
            with suppress(OSError):
                self.endpoint.close()
            self.endpoint = None

    def sockets(self) -> list[socket.socket]:
        return ([] if self.endpoint is None else [self.endpoint]) + list(self.held)

    def held_count(self) -> int:
        return len(self.orphaned) + sum(len(leases) for leases in self.held.values())

    def pause(self, seconds: float) -> None:
        """Answer readable custody sockets, then sleep out the rest of the quantum.

        ``select`` returns as soon as any socket is readable; its timeout is only an
        upper bound. Sleeping the remainder keeps every tick at least ``seconds`` long,
        so a continuously readable endpoint cannot make cleanup or retention spin
        (A5-N4). One tick serves at most one message per readable custody socket.
        """

        deadline = time.monotonic() + seconds
        try:
            readable = select.select(self.sockets(), [], [], bounded_wait(seconds))[0]
        except (OSError, ValueError):
            readable = []
        self.service(readable)
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(bounded_wait(remaining))

    def service(self, readable: Sequence[object]) -> bool:
        """Answer each readable custody socket once; report whether any was custody traffic.

        Never raises: a malformed deposit is refused and a failed session is orphaned.
        """

        serviced = False
        for item in readable:
            if self.endpoint is not None and item is self.endpoint:
                self._accept()
                serviced = True
                continue
            for session in list(self.held):
                if item is session:
                    self._session_event(session)
                    serviced = True
                    break
        return serviced

    def _accept(self) -> None:
        """Hold one deposit or refuse it; a refusal closes every received descriptor."""

        endpoint = self.endpoint
        assert endpoint is not None
        try:
            message, descriptors, flags = _recv_fds(endpoint)
        except Exception:
            message, descriptors, flags = b"", [], 0
        if not message and not descriptors:
            # Every depositor endpoint closed, or the endpoint failed: stop accepting.
            # Deposits already held stay held until this guardian's ECHILD.
            self.endpoint = None
            with suppress(OSError):
                endpoint.close()
            return
        session: socket.socket | None = None
        try:
            _deposit_count(message, flags, len(descriptors))
            session = _adopt_session(descriptors[0])
            leases = tuple(descriptors[1:])
            if self.held_count() + len(leases) > MAX_INHERITED_DESCRIPTORS or not all(
                _is_lease_file(descriptor) for descriptor in leases
            ):
                raise ValueError("Linux lease deposit was refused")
            # Held before it is acknowledged, so an acknowledged deposit is never dropped.
            self.held[session] = leases
            try:
                session.sendall(HELD_FRAME)
            except BaseException:
                del self.held[session]
                raise
        except Exception:
            # Refused, whatever failed (A5-N2): the depositor keeps its own copies and
            # must not launch its worker; nothing received here may stay open.
            for descriptor in descriptors[1:] if session is not None else descriptors:
                with suppress(OSError):
                    os.close(descriptor)
            if session is not None:
                with suppress(OSError):
                    session.close()

    def _session_event(self, session: socket.socket) -> None:
        leases = self.held.pop(session)
        try:
            data = session.recv(MAX_CONTROL_BYTES + 1)
        except Exception:
            data = b""
        if data == WITHDRAW_FRAME:
            # The depositor proved its own ECHILD; its own copies still exclude until it exits.
            for descriptor in leases:
                with suppress(OSError):
                    os.close(descriptor)
            with suppress(OSError):
                session.sendall(RELEASED_FRAME)
        else:
            # EOF (the depositor died without withdrawing) or any other frame keeps the
            # exclusion until this guardian's own ECHILD.
            self.orphaned.extend(leases)
        with suppress(OSError):
            session.close()


def _custody_from_arguments(
    lease_fds: str, deposit_fd: int | None, offer: bool, control_fd: int
) -> _LeaseCustody:
    # The validator refuses strings and non-integers; a non-sequence raises TypeError.
    leases = _validated_inherited_descriptors(cast(Sequence[int], _decode_frame(lease_fds)))
    if control_fd in leases:
        raise ValueError("Linux inherited descriptors include the control endpoint")
    if deposit_fd is None:
        return _LeaseCustody(leases=leases, offer=offer)
    if deposit_fd < FIRST_INHERITABLE_DESCRIPTOR or deposit_fd in {control_fd, *leases}:
        raise ValueError("Linux lease deposit endpoint is invalid")
    _require_seqpacket_endpoint(deposit_fd)
    upward = socket.socket(fileno=deposit_fd)
    upward.set_inheritable(False)
    return _LeaseCustody(upward=upward, leases=leases, offer=offer)


def _detach_worker_pipes() -> None:
    # Popen already duplicated these fds into the worker. The guardian must not
    # keep stdin writers or stdout readers waiting for its own eventual exit.
    with open(os.devnull, "r+b", buffering=0) as null:
        os.dup2(null.fileno(), 0)
        os.dup2(null.fileno(), 1)


def _caller_closed(control: socket.socket) -> bool:
    """Whether the caller half-closed the control socket; a failed probe counts as closed."""

    try:
        return bool(select.select([control], [], [], 0)[0]) and not control.recv(1, socket.MSG_PEEK)
    except (OSError, ValueError):
        return True  # A reset or unusable control socket is never permission to launch.


def _supervise(
    control: socket.socket,
    argv: list[str],
    grace: float,
    kill: float,
    custody: _LeaseCustody | None = None,
    *,
    report_worker_pid: bool = False,
) -> int:
    """Run one worker to kernel ECHILD; exit status 0 only for a clean, verified tree.

    Every supervision or cleanup failure exits non-zero after reaping, so the failure
    is recorded by the guardian's own exit status even when no error frame could be
    delivered to the caller.
    """

    if sys.platform != "linux":
        raise ProcessOwnershipError("Linux supervision is unavailable on this platform")
    control.set_inheritable(False)
    establish_linux_subreaper()
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    # Existing project workers check PDEATHSIG against their immediate owning parent.
    if "--parent-pid" in argv:
        argv[argv.index("--parent-pid") + 1] = str(os.getpid())
    # A timed-out caller half-closes writes. Never start compute after that EOF.
    if select.select([control], [], [], 0)[0] and not control.recv(1, socket.MSG_PEEK):
        # No worker was launched; still require ECHILD, and an unexpected child fails.
        if not _prove_no_children(control):
            return 1
        with suppress(BrokenPipeError, ConnectionResetError):
            _send(control, {"kind": "done", "reaped": True, "code": 0})
        return 0
    if custody is not None:
        # The root must hold this guardian's leases before any compute can exist.
        custody.deposit(kill)
    try:
        offered = None if custody is None else custody.worker_endpoint()
    except (OSError, ProcessOwnershipError) as error:
        raise LinuxSetupError("lease_custody_failed") from error
    try:
        # The deposit acknowledgement may block for the kill bound (A5-N3). A caller that
        # abandoned startup meanwhile, or a pending stop signal, must never see compute
        # start; main() then proves ECHILD before it releases any custody deposit.
        if stopping.is_set() or (custody is not None and _caller_closed(control)):
            raise LinuxSetupError("launch_abandoned")
        if offered is None:
            worker = subprocess.Popen(argv, close_fds=True, start_new_session=True)
        else:
            environment = dict(os.environ)
            environment[LEASE_DEPOSIT_ENV] = str(offered.fileno())
            worker = subprocess.Popen(
                argv,
                close_fds=True,
                start_new_session=True,
                pass_fds=(offered.fileno(),),
                env=environment,
            )
    except OSError as error:
        raise LinuxSetupError("worker_spawn_failed") from error
    finally:
        if offered is not None and custody is not None and offered is not custody.upward:
            offered.close()  # Only the worker tree keeps the root's deposit endpoint.
    code: int | None = None
    known = {worker.pid}
    statuses: dict[int, int] = {}
    failed = False
    try:
        _detach_worker_pipes()
        ready: dict[str, object] = {"kind": "ready"}
        if report_worker_pid:
            ready["worker_pid"] = worker.pid
        _send(control, ready)
        while not stopping.is_set():
            tick = time.monotonic() + REAPER_POLL_SECONDS
            empty, code = _reap(worker.pid, code, known, statuses)
            if empty or code is not None:
                break
            watched = [control, *(() if custody is None else custody.sockets())]
            readable = select.select(watched, [], [], REAPER_POLL_SECONDS)[0]
            if not readable:
                continue
            if custody is not None:
                custody.service([item for item in readable if item is not control])
                if not any(item is control for item in readable):
                    # Only custody traffic: it never shortens the tick (A5-N4) and is
                    # never read as a command. Wait out the tick for the caller alone.
                    remaining = tick - time.monotonic()
                    if (
                        remaining <= 0
                        or not select.select([control], [], [], bounded_wait(remaining))[0]
                    ):
                        continue
            # Commands are fixed single words in a bounded JSON frame. No payloads.
            raw = control.recv(MAX_CONTROL_BYTES + 1)
            if not raw:
                break  # Caller died; no descendant inherited this endpoint.
            if len(raw) > MAX_CONTROL_BYTES or not raw.endswith(b"\n"):
                raise ProcessOwnershipError("Linux ownership command is malformed")
            request = _decode_frame(raw)
            if request == {"kind": "ids"}:
                _send(control, {"kind": "ids", "ids": _tree_ids()})
            elif request in ({"kind": "stop"}, {"kind": "kill"}):
                _send(control, {"kind": "stopping"})
                if request == {"kind": "kill"}:
                    _signal_direct(signal.SIGKILL, known)
                break
            else:
                raise ProcessOwnershipError("Linux ownership command is unsupported")
    except Exception as error:
        failed = True
        _report_error(control, error)
    finally:
        try:
            code = _cleanup(worker.pid, code, grace, kill, known, statuses, custody)
        except Exception:  # Any cleanup failure keeps ownership until ECHILD.
            failed = True
            _report_error(control, LinuxSetupError("cleanup_unverified"))
            code = _retain_ownership(worker.pid, code, known, statuses, custody)
        worker.returncode = code  # The supervisor, not Popen, performed waitpid.
    if custody is not None:
        # Only after this guardian's own ECHILD may any exclusion it holds end.
        custody.release_after_echild(kill)
    if code is None:
        return 1  # ECHILD without worker status is not valid proof.
    # Caller death still requires full cleanup; there may be no recipient.
    with suppress(BrokenPipeError, ConnectionResetError):
        _send(control, {"kind": "done", "reaped": True, "code": code})
    # A reported or unreported failure is never success, whatever reached the caller.
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--control-fd", type=int, required=True)
    parser.add_argument("--shutdown-seconds", type=float, required=True)
    parser.add_argument("--kill-seconds", type=float, required=True)
    parser.add_argument("--argv", required=True)
    parser.add_argument("--lease-fds", default="[]")
    parser.add_argument("--deposit-fd", type=int, default=None)
    parser.add_argument("--lease-custody", action="store_true")
    parser.add_argument("--report-worker-pid", action="store_true")
    args = parser.parse_args()
    # The deposit endpoint reaches a worker only through an explicit offer below.
    os.environ.pop(LEASE_DEPOSIT_ENV, None)
    control = socket.socket(fileno=args.control_fd)
    control.set_inheritable(False)
    control.settimeout(bounded_wait(args.kill_seconds))
    custody: _LeaseCustody | None = None
    try:
        # The guardian runs its parent's code (one source tree per process tree). Its only
        # launcher always names the root; in-process protocol tests name none.
        if PARENT_PACKAGE_ROOT in os.environ:
            require_parent_origin()
        validate_linux_ownership_bounds(args.shutdown_seconds, args.kill_seconds)
        try:
            custody = _custody_from_arguments(
                args.lease_fds, args.deposit_fd, args.lease_custody, args.control_fd
            )
        except (OSError, ValueError, TypeError, ProcessOwnershipError) as error:
            raise LinuxSetupError("lease_custody_failed") from error
        argv = _decode_frame(args.argv)
        if not isinstance(argv, list):
            raise ValueError("Linux guardian worker argv must be a JSON list")
        if getattr(args, "report_worker_pid", False):
            return _supervise(
                control,
                argv,
                args.shutdown_seconds,
                args.kill_seconds,
                custody,
                report_worker_pid=True,
            )
        return _supervise(control, argv, args.shutdown_seconds, args.kill_seconds, custody)
    except Exception as error:
        delivered = _report_error(control, error)
        # Setup/spawn failures also require ECHILD. No managed worker status
        # exists here; zero describes the verified empty, never-launched tree.
        code = _retain_ownership(-1, 0, set(), custody=custody)
        if custody is not None:
            custody.release_after_echild(args.kill_seconds)
        if code is None or not delivered:
            return 1  # An undelivered refusal must not look like a clean exit.
        if not isinstance(error, LinuxSetupError) or error.reason not in PRELAUNCH_REASONS:
            return 1  # Unexpected post-launch failures cannot forge worker status.
        with suppress(OSError):
            _send(control, {"kind": "done", "reaped": True, "code": code})
        return 0
    finally:
        control.close()


if __name__ == "__main__":
    raise SystemExit(main())
