"""Host-local GPU leases: OS-level per-GPU file locks shared by independent services.

Every GPU service on one host coordinates only through this lease (R2 WP12-A1). A
lease is one exclusive lock on ``<lease_directory>/gpu-<index>.lock`` per CUDA index:

* Windows uses ``msvcrt.locking(fd, LK_NBLCK, 1)`` on byte 0 and Linux uses
  ``fcntl.flock(fd, LOCK_EX | LOCK_NB)``. Both conflict across separate opens, including
  two opens in one process, and the operating system drops both when the owning process
  exits or is killed, so a crashed holder never strands a GPU (N037).
* Acquisition is all-or-nothing: a poll tries every requested GPU in ascending order
  without blocking and releases any partial set, so no holder waits while holding.
* ``host_lease`` waits a bounded, configured time; ``dedicated`` never waits, because
  another holder contradicts the declared host service set.

A lease is taken when a model is about to become resident and released after its owner
has unloaded; a failed unload keeps the lease held (fail closed) until process exit.

Protocol ``gpu-lease/2`` (R3 POLICY (b), decision 320) lets a warm holder yield: while a
waiter polls for a GPU it holds an OS-locked marker ``gpu-<i>.want-<label>-<pid>`` in the
same directory and deletes it on exit. A warm holder test-locks the markers of its GPUs:
a lockable marker belongs to a dead waiter (stale, ignored), a locked one to a live waiter.
Every service publishes ``protocol-<label>`` so a holder can refuse warmth beside a peer
that does not write markers.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .concurrency import ServiceBusyError

# Protocol-bound: poll quantum of the bounded wait. It only trades wake-up latency for
# polling cost; the configured lease timeout is the wait bound.
_LEASE_POLL_SECONDS = 0.05
# Safety-bound: CUDA indices the lease accepts (the config parsers accept 0..99).
_MAX_GPU_INDEX = 99
# Protocol-bound: errno values the OS lock APIs use for "held by another holder".
_HELD_ERRNOS = frozenset(
    {
        errno.EACCES,
        errno.EAGAIN,
        getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
        getattr(errno, "EDEADLOCK", errno.EDEADLK),
    }
)

GpuSharingMode = Literal["dedicated", "host_lease"]

# Wire-bound: the lease protocol version a service publishes in ``protocol-<label>``.
GPU_LEASE_PROTOCOL = "gpu-lease/2"
# Wire-bound: a service label as written in marker and protocol file names.
_LABEL_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
# Protocol-bound: label of a service that does not name itself.
DEFAULT_LEASE_LABEL = "gpu-service"
# Protocol-bound: the label of a host-service-set member kind (``host_service_set``); a warm
# peer looks for ``protocol-<kind>`` of each other member.
VLM_LEASE_LABEL = "vlm"
EMBEDDING_LEASE_LABEL = "embedding"
# Protocol-bound: the in-process resource manager of a correction or evaluation run. It
# is a lease holder, not a standalone service, so it is no host-service-set member kind.
EXECUTION_LEASE_LABEL = "execution"
# Protocol-bound: how often a waiter retries creating its marker while a holder's stale-marker
# probe briefly owns the lock, and the pause between tries (bounded so a start never stalls).
_MARKER_ATTEMPTS = 8
_MARKER_RETRY_SECONDS = 0.01
_WANT_MARKER = re.compile(r"gpu-(\d{1,2})\.want-(.+)-(\d+)")

# Wire-bound (QA P3-5): every service maps ``GpuLeaseConflictError`` to this documented
# HTTP status and error code. A lease timeout stays the busy 429/503 of each service.
GPU_LEASE_CONFLICT_STATUS = 503
GPU_LEASE_CONFLICT_CODE = "gpu_lease_conflict"

# Safety-bound: Linux filesystem types whose ``flock`` is emulated, client-local or
# not coherent between holders. A lease directory there would not give the host-local,
# inherited exclusion this module promises, so it is refused rather than trusted.
_NETWORK_FILESYSTEMS = frozenset(
    {
        "9p",
        "afs",
        "beegfs",
        "ceph",
        "cifs",
        "fuse.glusterfs",
        "fuse.sshfs",
        "gfs2",
        "glusterfs",
        "gpfs",
        "lustre",
        "ncpfs",
        "nfs",
        "nfs4",
        "ocfs2",
        "smb3",
        "smbfs",
    }
)
_MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")


class GpuLeaseError(RuntimeError):
    """A GPU lease could not be taken or released; never exposes the lease path."""


class GpuLeaseTimeoutError(ServiceBusyError, GpuLeaseError):
    """Another holder kept a requested GPU past the bounded lease wait."""


class GpuLeaseConflictError(GpuLeaseError):
    """A dedicated GPU is held by another process, contradicting the host service set."""


@dataclass(frozen=True, slots=True)
class GpuLeasePolicy:
    """Validated lease behaviour for one service process."""

    mode: GpuSharingMode
    directory: Path
    timeout_seconds: float | None
    label: str = DEFAULT_LEASE_LABEL

    def __post_init__(self) -> None:
        if self.mode not in ("dedicated", "host_lease"):
            raise ValueError("GPU sharing mode is invalid")
        if type(self.label) is not str or _LABEL_PATTERN.fullmatch(self.label) is None:
            raise ValueError("GPU lease label is invalid")
        if self.mode == "dedicated" and self.timeout_seconds is not None:
            raise ValueError("dedicated GPU leases never wait")
        if self.mode == "host_lease" and (
            self.timeout_seconds is None
            or isinstance(self.timeout_seconds, bool)
            or not 0 < float(self.timeout_seconds) <= 3_600
        ):
            raise ValueError("host GPU lease timeout is invalid")


def _lock_file(descriptor: int) -> bool:
    """Try one exclusive, non-blocking OS lock; return False when another holder has it."""

    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    except OSError as error:
        # msvcrt reports a held region as EACCES or EDEADLOCK; flock as EWOULDBLOCK.
        if error.errno in _HELD_ERRNOS:
            return False
        raise
    return True


def _same_file(descriptor: int, path: Path) -> bool:
    """Whether ``path`` still names the file behind ``descriptor`` (not unlinked or replaced)."""

    try:
        opened, named = os.fstat(descriptor), os.stat(path)
    except OSError:
        return False
    return (opened.st_dev, opened.st_ino) == (named.st_dev, named.st_ino)


def _unlock_file(descriptor: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)


class GpuLease:
    """Held locks for one set of GPUs; ``release`` is idempotent."""

    def __init__(self, manager: GpuLeaseManager, gpu_ids: tuple[int, ...], handles: list[int]):
        self._manager = manager
        self.gpu_ids = gpu_ids
        self._handles = handles
        self._released = False
        self._shared_with_child = False
        self._lock = threading.Lock()

    @property
    def released(self) -> bool:
        with self._lock:
            return self._released

    def inheritable_descriptors(self) -> tuple[int, ...]:
        """Return the lock descriptors a Linux owner process may inherit.

        ``flock`` locks belong to the open file description, so a guardian that inherits
        these descriptors keeps the exclusion after the service exits, until the guardian
        itself has reaped the tree and exited. Once shared, ``release`` closes this
        process's copies without an explicit unlock, so a still-living inheritor keeps
        the lock instead of having it dropped under it. Windows byte-range locks are not
        inheritable (the Job kills the tree with the service), so nothing is shared there.
        """

        with self._lock:
            if self._released:
                raise GpuLeaseError("GPU lease is already released")
            if sys.platform == "win32":
                return ()
            self._shared_with_child = True
            return tuple(self._handles)

    def release(self) -> None:
        with self._lock:
            if self._released:
                return
            self._released = True
            handles, self._handles = self._handles, []
            shared = self._shared_with_child
        errors: list[BaseException] = []
        for descriptor in handles:
            try:
                if not shared:
                    _unlock_file(descriptor)
            except OSError as error:
                errors.append(error)
            finally:
                try:
                    os.close(descriptor)
                except OSError as error:
                    errors.append(error)
        self._manager._record_release(self.gpu_ids)
        if errors:
            # Closing the descriptor drops the lock even when the explicit unlock failed.
            raise GpuLeaseError("GPU lease release failed") from errors[0]

    def __enter__(self) -> GpuLease:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


class GpuLeaseManager:
    """Take bounded, crash-safe GPU leases for one service process."""

    def __init__(
        self,
        policy: GpuLeasePolicy,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        poll_seconds: float = _LEASE_POLL_SECONDS,
    ) -> None:
        if not 0 < poll_seconds <= 1.0:
            raise ValueError("GPU lease poll interval is invalid")
        self.policy = policy
        self._clock = clock
        self._sleep = sleep
        self._poll = poll_seconds
        self._state = threading.Lock()
        self._held: dict[int, int] = {}
        self._acquired = 0
        self._timeouts = 0
        self._conflicts = 0
        self._waiting = 0
        # gpu index -> [marker descriptor or None, waiters in this process]
        self._markers: dict[int, list[Any]] = {}

    def acquire(self, gpu_ids: Sequence[int], *, deadline: float | None = None) -> GpuLease:
        """Block for a bounded time until every requested GPU is leased."""

        ordered = self._validated(gpu_ids)
        limit = self._limit(deadline)
        with self._state:
            self._waiting += 1
        marked = False
        try:
            while True:
                lease = self._try(ordered)
                if lease is not None:
                    return lease
                self._raise_if_exhausted(limit)
                if not marked:
                    marked = self._marker_enter(ordered)
                self._sleep(min(self._poll, max(0.0, limit - self._clock())))
        finally:
            if marked:
                self._marker_exit(ordered)
            with self._state:
                self._waiting -= 1

    async def acquire_async(
        self, gpu_ids: Sequence[int], *, deadline: float | None = None
    ) -> GpuLease:
        """Cancellation-safe asynchronous variant: each poll is an atomic try."""

        ordered = self._validated(gpu_ids)
        limit = self._limit(deadline)
        with self._state:
            self._waiting += 1
        marked = False
        try:
            while True:
                lease = self._try(ordered)
                if lease is not None:
                    return lease
                self._raise_if_exhausted(limit)
                if not marked:
                    marked = self._marker_enter(ordered)
                await asyncio.sleep(min(self._poll, max(0.0, limit - self._clock())))
        finally:
            if marked:
                self._marker_exit(ordered)
            with self._state:
                self._waiting -= 1

    def _marker_path(self, gpu: int) -> Path:
        label, pid = self.policy.label, os.getpid()
        return self.policy.directory / f"gpu-{gpu}.want-{label}-{pid}"

    def _marker_enter(self, ordered: tuple[int, ...]) -> bool:
        """Publish an OS-locked waiter marker per requested GPU (reference counted).

        A marker that cannot be created or locked leaves the waiter unannounced: the
        holder then keeps its lease until its own idle deadline, never a wrong release.
        """

        self.policy.directory.mkdir(parents=True, exist_ok=True)
        for gpu in ordered:
            # Check, create and register under one lock: two waiters of one label must share
            # one marker, never lock it twice or overwrite each other's entry.
            with self._state:
                entry = self._markers.get(gpu)
                if entry is not None:
                    entry[1] += 1
                    continue
                self._markers[gpu] = [self._open_locked_marker(self._marker_path(gpu)), 1]
        return True

    def _open_locked_marker(self, path: Path) -> int | None:
        """Create the marker, lock it, then prove the name still reaches the locked file.

        A holder scanning between create and lock can take the unlocked file's lock, judge it a
        dead waiter's and unlink it; the waiter would then lock an orphan nobody can see. The
        same sequence runs on every platform: lock, then verify the identity, else retry.
        """

        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
        for _ in range(_MARKER_ATTEMPTS):
            descriptor: int | None = None
            locked = False
            try:
                descriptor = os.open(path, flags, 0o600)
                locked = _lock_file(descriptor)
                if locked and _same_file(descriptor, path):
                    return descriptor
            except OSError:
                pass
            if descriptor is not None:
                if locked:
                    with contextlib.suppress(OSError):
                        _unlock_file(descriptor)
                with contextlib.suppress(OSError):
                    os.close(descriptor)
            # A holder's probe keeps the lock for an instant; let it finish, then retry.
            self._sleep(min(self._poll, _MARKER_RETRY_SECONDS))
        return None

    def _marker_exit(self, ordered: tuple[int, ...]) -> None:
        for gpu in ordered:
            with self._state:
                entry = self._markers.get(gpu)
                if entry is None:
                    continue
                entry[1] -= 1
                if entry[1] > 0:
                    continue
                del self._markers[gpu]
                descriptor = entry[0]
                if descriptor is None:
                    continue
                # Under the same lock as enter, so a new waiter never meets a half-removed
                # marker. The lock is dropped first: Windows refuses to delete an open locked file.
                with contextlib.suppress(OSError):
                    _unlock_file(descriptor)
                with contextlib.suppress(OSError):
                    os.close(descriptor)
                with contextlib.suppress(OSError):
                    self._marker_path(gpu).unlink()

    def waiting_peers(self, gpu_ids: Sequence[int]) -> tuple[str, ...]:
        """Return labels of live waiters from other services on any of ``gpu_ids``.

        A marker whose lock can be taken belongs to a dead waiter: it is removed and
        ignored. A marker of this very (label, process) is the caller's own.
        """

        ordered = self._validated(gpu_ids)
        directory = self.policy.directory
        if not directory.is_dir():
            return ()
        own = (self.policy.label, os.getpid())
        labels: list[str] = []
        for gpu in ordered:
            for path in sorted(directory.glob(f"gpu-{gpu}.want-*")):
                matched = _WANT_MARKER.fullmatch(path.name)
                if matched is None or int(matched.group(1)) != gpu:
                    continue
                label, pid = matched.group(2), int(matched.group(3))
                if (label, pid) == own:
                    continue
                try:
                    descriptor = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
                except OSError:
                    continue
                try:
                    stale = _lock_file(descriptor)
                    if stale:
                        _unlock_file(descriptor)
                except OSError:
                    stale = False
                finally:
                    with contextlib.suppress(OSError):
                        os.close(descriptor)
                if stale:
                    with contextlib.suppress(OSError):
                        path.unlink()
                elif label not in labels:
                    labels.append(label)
        return tuple(labels)

    def publish_protocol(self) -> None:
        """Declare that this service writes ``gpu-lease/2`` waiter markers."""

        directory = self.policy.directory
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"protocol-{self.policy.label}"
        staging = directory / f"protocol-{self.policy.label}.{os.getpid()}.tmp"
        staging.write_text(GPU_LEASE_PROTOCOL + "\n", encoding="ascii")
        os.replace(staging, target)

    def retract_protocol(self) -> None:
        """Remove this label's ``gpu-lease/2`` declaration when the service stops.

        Without it a decommissioned peer would stay "protocol-ready" forever. Only a file
        holding the current protocol is removed; a missing or foreign file is left alone.
        """

        target = self.policy.directory / f"protocol-{self.policy.label}"
        try:
            if target.read_text(encoding="ascii").strip() != GPU_LEASE_PROTOCOL:
                return
            target.unlink()
        except (OSError, UnicodeError):
            return

    def missing_protocol(self, labels: Iterable[str]) -> tuple[str, ...]:
        """Return the labels that have not published ``gpu-lease/2`` in this directory."""

        missing: list[str] = []
        for label in labels:
            if _LABEL_PATTERN.fullmatch(label) is None:
                missing.append(label)
                continue
            try:
                content = (self.policy.directory / f"protocol-{label}").read_text(encoding="ascii")
            except (OSError, UnicodeError):
                missing.append(label)
                continue
            if content.strip() != GPU_LEASE_PROTOCOL:
                missing.append(label)
        return tuple(missing)

    def snapshot(self) -> dict[str, Any]:
        """Return non-sensitive lease state for ``service-info`` (no paths)."""

        with self._state:
            return {
                "mode": self.policy.mode,
                "lease_timeout_seconds": self.policy.timeout_seconds,
                "held_gpu_ids": sorted(gpu for gpu, count in self._held.items() if count),
                "waiting": self._waiting,
                "acquired_total": self._acquired,
                "timeouts_total": self._timeouts,
                "conflicts_total": self._conflicts,
            }

    def _validated(self, gpu_ids: Sequence[int]) -> tuple[int, ...]:
        if not gpu_ids or any(
            type(gpu) is not int or not 0 <= gpu <= _MAX_GPU_INDEX for gpu in gpu_ids
        ):
            raise ValueError("GPU lease requires explicit CUDA indices")
        ordered = tuple(sorted(set(gpu_ids)))
        if len(ordered) != len(gpu_ids):
            raise ValueError("GPU lease names one GPU twice")
        return ordered

    def _limit(self, deadline: float | None) -> float:
        now = self._clock()
        if self.policy.mode == "dedicated":
            return now
        assert self.policy.timeout_seconds is not None
        limit = now + float(self.policy.timeout_seconds)
        return limit if deadline is None else min(limit, deadline)

    def _raise_if_exhausted(self, limit: float) -> None:
        if self._clock() < limit:
            return
        with self._state:
            if self.policy.mode == "dedicated":
                self._conflicts += 1
            else:
                self._timeouts += 1
        if self.policy.mode == "dedicated":
            raise GpuLeaseConflictError("a dedicated GPU is held by another process")
        raise GpuLeaseTimeoutError("GPU lease wait exceeded its configured timeout")

    def _try(self, ordered: tuple[int, ...]) -> GpuLease | None:
        self.policy.directory.mkdir(parents=True, exist_ok=True)
        handles: list[int] = []
        try:
            for gpu in ordered:
                path = self.policy.directory / f"gpu-{gpu}.lock"
                flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
                descriptor = os.open(path, flags, 0o600)
                try:
                    locked = _lock_file(descriptor)
                except BaseException:
                    # QA P3-6: an unexpected lock error must not leak the descriptor.
                    with contextlib.suppress(OSError):
                        os.close(descriptor)
                    raise
                if not locked:
                    os.close(descriptor)
                    self._close_all(handles)
                    return None
                handles.append(descriptor)
        except BaseException:
            self._close_all(handles)
            raise
        with self._state:
            self._acquired += 1
            for gpu in ordered:
                self._held[gpu] = self._held.get(gpu, 0) + 1
        return GpuLease(self, ordered, handles)

    @staticmethod
    def _close_all(handles: list[int]) -> None:
        for descriptor in handles:
            with contextlib.suppress(OSError):
                _unlock_file(descriptor)
            with contextlib.suppress(OSError):
                os.close(descriptor)

    def _record_release(self, gpu_ids: tuple[int, ...]) -> None:
        with self._state:
            for gpu in gpu_ids:
                self._held[gpu] = max(0, self._held.get(gpu, 0) - 1)


class SlotGpuLeases:
    """Map each worker slot of one service to its configured GPUs."""

    def __init__(self, manager: GpuLeaseManager, slot_gpu_ids: Mapping[int, Sequence[int]]):
        if not slot_gpu_ids:
            raise ValueError("slot GPU leases need at least one slot")
        self.manager = manager
        self._slots = {slot: tuple(ids) for slot, ids in slot_gpu_ids.items()}
        for ids in self._slots.values():
            manager._validated(ids)

    def acquire(self, slot: int, *, deadline: float | None = None) -> GpuLease:
        if slot not in self._slots:
            raise GpuLeaseError("worker slot has no configured GPU")
        return self.manager.acquire(self._slots[slot], deadline=deadline)

    def waiting_peers(self, slot: int) -> tuple[str, ...]:
        """Return the labels of live waiters for the GPUs of ``slot``."""

        if slot not in self._slots:
            raise GpuLeaseError("worker slot has no configured GPU")
        return self.manager.waiting_peers(self._slots[slot])

    def snapshot(self) -> dict[str, Any]:
        return {
            **self.manager.snapshot(),
            "slot_gpu_ids": {str(slot): list(ids) for slot, ids in sorted(self._slots.items())},
        }


class ExecutionGpuLeases:
    """The host-lease view of one execution warm pool (decision 320(2)).

    One lease covers every configured execution GPU while any pooled resource is loaded.
    ``peers_ready`` is false until every declared peer publishes ``gpu-lease/2``, because
    a peer that writes no waiter marker could starve behind a warm holder unobserved.
    """

    def __init__(
        self,
        manager: GpuLeaseManager,
        gpu_ids: Sequence[int],
        peer_labels: Sequence[str] | None,
    ) -> None:
        manager._validated(gpu_ids)
        self.manager = manager
        self.gpu_ids = tuple(gpu_ids)
        self.peer_labels = None if peer_labels is None else tuple(peer_labels)

    def acquire(self, *, deadline: float | None = None) -> GpuLease:
        return self.manager.acquire(self.gpu_ids, deadline=deadline)

    async def acquire_async(self) -> GpuLease:
        return await self.manager.acquire_async(self.gpu_ids)

    def peers_ready(self) -> bool:
        if self.peer_labels is None:
            return False
        return not self.manager.missing_protocol(self.peer_labels)

    def contended(self) -> bool:
        return bool(self.manager.waiting_peers(self.gpu_ids))


def earliest_deadline(deadlines: Iterable[float | None]) -> float | None:
    """Return the earliest monotonic deadline of one batch, or ``None`` when unbounded."""

    bounded = [value for value in deadlines if value is not None]
    return min(bounded) if bounded else None


def _read_mountinfo() -> str:
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as handle:
        return handle.read()


def mount_filesystem_type(target: str, mountinfo: str) -> str:
    """Return the filesystem type of the mount that contains absolute POSIX ``target``.

    The longest containing mount point wins; for equal mount points the later line
    (the overmount) wins. Any malformed line or a missing match is an error.
    """

    if not target.startswith("/"):
        raise ValueError("mount lookup requires an absolute POSIX path")
    best: str | None = None
    found: str | None = None
    for line in mountinfo.splitlines():
        left, separator, right = line.partition(" - ")
        fields = left.split()
        kinds = right.split()
        if not separator or len(fields) < 5 or not kinds:
            raise ValueError("mountinfo line is malformed")
        point = _MOUNT_ESCAPE.sub(lambda match: chr(int(match.group(1), 8)), fields[4])
        prefix = point.rstrip("/") + "/"
        if (target == point or target.startswith(prefix) or point == "/") and (
            best is None or len(point) >= len(best)
        ):
            best, found = point, kinds[0]
    if found is None:
        raise ValueError("no mount contains the GPU lease directory")
    return found


def require_local_lease_directory(directory: Path) -> None:
    """Refuse a Linux lease directory on a known network or cluster filesystem.

    An unreadable or malformed mount table fails closed: locality is then unproven.
    """

    try:
        kind = mount_filesystem_type(directory.as_posix(), _read_mountinfo())
    except (OSError, ValueError) as error:
        raise ValueError("GPU lease directory filesystem cannot be verified as local") from error
    if kind in _NETWORK_FILESYSTEMS:
        raise ValueError(
            f"GPU lease directory must be on a local filesystem, not {kind}: flock there "
            "does not give host-local, inherited exclusion"
        )


def gpu_lease_manager_from_settings(
    project_paths: object, sharing: Any | None, *, label: str = DEFAULT_LEASE_LABEL
) -> GpuLeaseManager | None:
    """Build the manager for one validated ``gpu_sharing`` block (``None`` when absent)."""

    if sharing is None:
        return None
    from .paths import ProjectPaths

    if not isinstance(project_paths, ProjectPaths):
        raise ValueError("GPU lease requires resolved project paths")
    directory = project_paths.resolve(str(sharing.lease_directory), approved_directories={".tmp"})
    if sys.platform == "linux":
        require_local_lease_directory(directory)
    return GpuLeaseManager(
        GpuLeasePolicy(
            mode=sharing.mode,
            directory=directory,
            timeout_seconds=sharing.lease_timeout_seconds,
            label=label,
        )
    )


_CUDA_DEVICE = re.compile(r"(?:CUDA|cuda:)(0|[1-9][0-9]?)")


def cuda_index_of(device_id: str) -> int | None:
    """Return the CUDA index of ``CUDA<n>`` or ``cuda:<n>``; ``None`` for other devices."""

    matched = _CUDA_DEVICE.fullmatch(device_id)
    return None if matched is None else int(matched.group(1))


class GpuLeaseStrandedError(GpuLeaseError):
    """A failed unload kept a GPU lease; the process must restart to release it."""


class _LeasedBackend:
    """Delegate to one loaded backend; release its GPU lease only after ``aclose``."""

    def __init__(self, backend: Any, lease: GpuLease, factory: LeasedBackendFactory) -> None:
        self._backend = backend
        self._lease = lease
        self._factory = factory

    async def encode(self, *args: Any, **kwargs: Any) -> Any:
        return await self._backend.encode(*args, **kwargs)

    async def aclose(self) -> None:
        # A failed close keeps the lease held (fail closed) until process exit. The
        # factory then refuses new loads and reports the service unhealthy (QA P3-13)
        # instead of letting the next load wait for its own stranded lease.
        try:
            await self._backend.aclose()
        except BaseException:
            self._factory._mark_stranded()
            raise
        self._lease.release()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._backend, name)


class LeasedBackendFactory:
    """Wrap an async per-device backend factory with a host GPU lease.

    The lease is taken before the inner factory loads a model and released after the
    backend closes, or immediately when loading fails. CPU devices take no lease.
    """

    def __init__(self, inner: Any, manager: GpuLeaseManager) -> None:
        self._inner = inner
        self.manager = manager
        self._state = threading.Lock()
        self._stranded = False

    @property
    def healthy(self) -> bool:
        """False once a failed unload stranded a lease; only a restart recovers."""

        with self._state:
            return not self._stranded

    def _mark_stranded(self) -> None:
        with self._state:
            self._stranded = True

    async def __call__(self, settings: Any, *, device_id: str) -> Any:
        index = cuda_index_of(device_id)
        if index is None:
            return await self._inner(settings, device_id=device_id)
        if not self.healthy:
            raise GpuLeaseStrandedError("a failed unload stranded a GPU lease; restart")
        lease = await self.manager.acquire_async((index,))
        try:
            backend = await self._inner(settings, device_id=device_id)
        except BaseException:
            lease.release()
            raise
        return _LeasedBackend(backend, lease, self)


def leased_embedding_backend_factory(resolved: Any, factory: Any) -> Any:
    """Apply the served embedding binding's ``resources.share`` lease to one managed factory."""

    settings = getattr(resolved, "settings", None)
    service = getattr(settings, "embedding", None)
    knowledge = getattr(settings, "knowledge", None)
    binding = (
        service.engine
        if service is not None
        else (None if knowledge is None else knowledge.embedding)
    )
    sharing = None if binding is None else binding.gpu_sharing
    manager = gpu_lease_manager_from_settings(
        getattr(resolved, "project_paths", None), sharing, label=EMBEDDING_LEASE_LABEL
    )
    if manager is None:
        return factory
    # The service writes ``gpu-lease/2`` waiter markers, so a warm peer may stay beside it.
    manager.publish_protocol()
    return LeasedBackendFactory(factory, manager)


def slot_gpu_leases_from_settings(
    project_paths: object,
    sharing: object | None,
    *,
    gpu_ids: Sequence[int] | None,
    worker_count: int,
    label: str = DEFAULT_LEASE_LABEL,
) -> SlotGpuLeases | None:
    """Bind worker slot ``i`` to configured GPU ``gpu_ids[i]`` (the adapters' mapping)."""

    manager = gpu_lease_manager_from_settings(project_paths, sharing, label=label)
    if manager is None:
        return None
    if gpu_ids is None or not 0 < worker_count <= len(gpu_ids):
        raise ValueError("GPU lease slots exceed the configured GPU IDs")
    return SlotGpuLeases(manager, {slot: (gpu_ids[slot],) for slot in range(worker_count)})


__all__ = [
    "DEFAULT_LEASE_LABEL",
    "EMBEDDING_LEASE_LABEL",
    "EXECUTION_LEASE_LABEL",
    "GPU_LEASE_CONFLICT_CODE",
    "GPU_LEASE_CONFLICT_STATUS",
    "GPU_LEASE_PROTOCOL",
    "VLM_LEASE_LABEL",
    "ExecutionGpuLeases",
    "GpuLease",
    "GpuLeaseConflictError",
    "GpuLeaseError",
    "GpuLeaseManager",
    "GpuLeasePolicy",
    "GpuLeaseStrandedError",
    "GpuLeaseTimeoutError",
    "LeasedBackendFactory",
    "SlotGpuLeases",
    "cuda_index_of",
    "earliest_deadline",
    "gpu_lease_manager_from_settings",
    "leased_embedding_backend_factory",
    "slot_gpu_leases_from_settings",
]
