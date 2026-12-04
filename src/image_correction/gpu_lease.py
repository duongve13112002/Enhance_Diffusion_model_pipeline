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
* ``budgeted`` (``gpu-lease/3``, decisions 364, 366) holds the same file **shared** and
  records its byte need in the host's GPU ledger under the ledger mutex (``gpu_ledger``):
  co-resident budgeted holders fit the GPU's capacity together, and any exclusive holder
  (``host_lease`` or ``dedicated``) excludes them all, and vice versa.

A lease is taken when a model is about to become resident and released after its owner
has unloaded; a failed unload keeps the lease held (fail closed) until process exit.

Waiter markers (decision 320) let a warm holder yield. The waiter locks its own named
file while polling for a GPU. A holder test-locks the markers for its GPUs to find live
waiters. Under ``gpu-lease/4`` both markers and lifetime-locked declarations have a separate
namespace from legacy scanners. The GPU lock and ``gpu-lease/3`` ledger are shared unchanged.

The lease directory must be provably local on every platform (``local_filesystem``).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import os
import re
import stat
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Literal

from . import gpu_ledger, os_file_locks
from .concurrency import ServiceBusyError
from .gpu_ledger import BudgetedClaim, BudgetedHold, LedgerError
from .local_filesystem import require_local_directory

# Protocol-bound: poll quantum of the bounded wait. It only trades wake-up latency for
# polling cost; the configured lease timeout is the wait bound.
_LEASE_POLL_SECONDS = 0.05
# Protocol-bound: CUDA indices of the lease file grammar (``gpu-<i>`` names, ledger keys and
# marker names carry one or two decimal digits; the config parsers accept 0..99).
_MAX_GPU_INDEX = gpu_ledger.MAX_GPU_INDEX

GpuSharingMode = Literal["dedicated", "host_lease", "budgeted"]

# Protocol-bound: marker and declaration namespace, distinct from the lease ledger version.
GPU_LEASE_PROTOCOL = "gpu-lease/4"
# Wire-bound: a service label as written in marker, protocol and ledger entries.
_LABEL_PATTERN = gpu_ledger.LABEL_PATTERN
# Protocol-bound: label of a service that does not name itself.
DEFAULT_LEASE_LABEL = "gpu-service"
# Protocol-bound: diagnostic and ledger labels. Host membership is bound separately.
VLM_LEASE_LABEL = "vlm"
EMBEDDING_LEASE_LABEL = "embedding"
DINO_LEASE_LABEL = "dino"
OCR_LEASE_LABEL = "ocr"
# Protocol-bound: the knowledge host's concept model pool is one lease participant for all its
# in-process members (the host-file kinds ``reranker`` and ``restorer`` map to this label).
CONCEPT_POOL_LEASE_LABEL = "concept-models"
# Protocol-bound: the in-process resource manager of a correction or evaluation run. It
# is a lease holder, not a standalone service, so it is no host-service-set member kind.
EXECUTION_LEASE_LABEL = "execution"
# Protocol-bound: bounded pathname/lock attempts per acquisition poll.
_MARKER_ATTEMPTS = 8
_WANT_MARKER = re.compile(
    rf"v4-gpu-([0-9]{{1,2}})\.want-({_LABEL_PATTERN.pattern})-[0-9]+-[0-9a-f]{{32}}"
)
_INSTANCE_TOKEN = re.compile(r"[0-9a-f]{32}")
_SIGNAL_OPEN = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)

# Wire-bound (QA P3-5): every service maps ``GpuLeaseConflictError`` to this documented
# HTTP status and error code. A lease timeout stays the busy 429/503 of each service.
GPU_LEASE_CONFLICT_STATUS = 503
GPU_LEASE_CONFLICT_CODE = "gpu_lease_conflict"

# Protocol-bound: a legacy declaration names a kind and supplies no owner proof.
WARM_REFUSED_LEGACY_DECLARATION = "warm_refused_legacy_declaration"
logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LeasePeerProtocols:
    """Current participant identities and legacy publisher labels on overlapping GPUs."""

    participants: tuple[str, ...]
    legacy_labels: tuple[str, ...]


class GpuLeaseError(RuntimeError):
    """A GPU lease could not be taken or released; never exposes the lease path."""


class GpuLeaseTimeoutError(ServiceBusyError, GpuLeaseError):
    """Another holder kept a requested GPU past the bounded lease wait."""


class GpuLeaseConflictError(GpuLeaseError):
    """A dedicated GPU is held by another process, contradicting the host service set."""


class GpuLedgerError(GpuLeaseError):
    """The host GPU ledger is unreadable or contradicts this service; never reset here."""


@dataclass(frozen=True, slots=True)
class GpuLeasePolicy:
    """Validated lease behaviour for one service process.

    ``budget`` is the per-GPU need and capacity of a ``budgeted`` holder and absent otherwise.
    The timeout is a profile value with no source ceiling (decision 315): positive and finite.
    """

    mode: GpuSharingMode
    directory: Path
    timeout_seconds: float | None
    label: str = DEFAULT_LEASE_LABEL
    budget: BudgetedClaim | None = None

    def __post_init__(self) -> None:
        if self.mode not in ("dedicated", "host_lease", "budgeted"):
            raise ValueError("GPU sharing mode is invalid")
        if type(self.label) is not str or _LABEL_PATTERN.fullmatch(self.label) is None:
            raise ValueError("GPU lease label is invalid")
        if self.mode == "dedicated" and self.timeout_seconds is not None:
            raise ValueError("dedicated GPU leases never wait")
        if self.mode != "dedicated" and (
            self.timeout_seconds is None
            or isinstance(self.timeout_seconds, bool)
            or not math.isfinite(float(self.timeout_seconds))
            or not float(self.timeout_seconds) > 0
        ):
            raise ValueError("host GPU lease timeout is invalid")
        if (self.mode == "budgeted") != (self.budget is not None):
            raise ValueError("exactly a budgeted GPU lease carries a budgeted claim")
        if self.budget is not None and not isinstance(self.budget, BudgetedClaim):
            raise ValueError("budgeted GPU lease claim is invalid")


# The OS lock primitives (``os_file_locks``) under the names this module and
# ``store_instance`` have always used; tests replace these names to inject lock failures.
def _lock_file(descriptor: int) -> bool:
    """Try one exclusive, non-blocking OS lock; return False when another holder has it."""

    return os_file_locks.lock_file(descriptor)


def _same_file(descriptor: int, path: Path) -> bool:
    """Whether ``path`` still names the file behind ``descriptor`` (not unlinked or replaced)."""

    return os_file_locks.same_file(descriptor, path)


def _unlock_file(descriptor: int) -> None:
    os_file_locks.unlock_file(descriptor)


class GpuLease:
    """Held locks for one set of GPUs; ``release`` is idempotent.

    A ``budgeted`` lease owns a ledger hold (shared phase locks plus its holder lock) instead
    of exclusive handles.
    """

    def __init__(
        self,
        manager: GpuLeaseManager,
        gpu_ids: tuple[int, ...],
        handles: list[int],
        hold: BudgetedHold | None = None,
    ):
        self._manager = manager
        self.gpu_ids = gpu_ids
        self._handles = handles
        self._hold = hold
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

        A budgeted lease also shares its ledger holder descriptor: its entry then stays live
        (counted) until the last inheritor exits, because the inheritor may still hold VRAM.
        """

        with self._lock:
            if self._released:
                raise GpuLeaseError("GPU lease is already released")
            if sys.platform == "win32":
                return ()
            self._shared_with_child = True
            if self._hold is not None:
                holder = self._hold.holder_descriptor
                extra = () if holder is None else (holder,)
                return (*self._hold.phase_descriptors, *extra)
            return tuple(self._handles)

    def release(self) -> None:
        with self._lock:
            if self._released:
                return
            self._released = True
            handles, self._handles = self._handles, []
            hold, self._hold = self._hold, None
            shared = self._shared_with_child
        errors: list[BaseException] = []
        if hold is not None:
            # Holder lock first: the entry is dead (prunable) from then on; phase locks last.
            errors.extend(gpu_ledger.release_hold(hold, shared_with_child=shared))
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
        participant: str | None = None,
    ) -> None:
        if not 0 < poll_seconds <= 1.0:
            raise ValueError("GPU lease poll interval is invalid")
        if policy.mode == "budgeted":
            # The ledger's mutex and holder locks exclude only on a local filesystem; checked
            # here too so no construction path can place a ledger on a share.
            require_local_lease_directory(policy.directory)
        self.policy = policy
        self.participant = policy.label if participant is None else participant
        if _LABEL_PATTERN.fullmatch(self.participant) is None:
            raise ValueError("GPU lease participant is invalid")
        self._marker_instance = uuid.uuid4().hex
        self._declaration: tuple[Path, BinaryIO] | None = None
        self._clock = clock
        self._sleep = sleep
        self._poll = poll_seconds
        self._state = threading.Lock()
        self._held: dict[int, int] = {}
        self._acquired = 0
        self._timeouts = 0
        self._conflicts = 0
        self._waiting = 0
        # gpu index -> (locked descriptor, waiters in this manager)
        self._marker_state = threading.Lock()
        self._markers: dict[int, tuple[int, int]] = {}

    def acquire(self, gpu_ids: Sequence[int], *, deadline: float | None = None) -> GpuLease:
        """Block for a bounded time until every requested GPU is leased."""

        ordered = self._validated(gpu_ids)
        limit = self._limit(deadline)
        with self._state:
            self._waiting += 1
        marked: list[int] = []
        try:
            while True:
                lease = self._try(ordered)
                if lease is not None:
                    return lease
                self._raise_if_exhausted(limit)
                self._marker_enter(ordered, marked)
                self._raise_if_exhausted(limit)
                self._sleep(min(self._poll, max(0.0, limit - self._clock())))
        finally:
            try:
                if marked:
                    self._marker_exit(marked)
            finally:
                with self._state:
                    self._waiting -= 1

    async def acquire_async(
        self, gpu_ids: Sequence[int], *, deadline: float | None = None
    ) -> GpuLease:
        """Cancellation-safe asynchronous variant: each poll is an atomic try."""

        from .resources import run_non_abandonable_thread

        ordered = self._validated(gpu_ids)
        limit = self._limit(deadline)
        with self._state:
            self._waiting += 1
        marked: list[int] = []
        lease: GpuLease | None = None
        try:
            while True:
                lease = self._try(ordered)
                if lease is not None:
                    return lease
                self._raise_if_exhausted(limit)
                if len(marked) != len(ordered):
                    # The worker records successful enrollments even if the caller is cancelled.
                    await run_non_abandonable_thread(self._marker_enter, ordered, marked)
                self._raise_if_exhausted(limit)
                await asyncio.sleep(min(self._poll, max(0.0, limit - self._clock())))
        finally:
            try:
                if marked:
                    await run_non_abandonable_thread(self._marker_exit, marked)
            except BaseException:
                # Cancellation while removing markers can interrupt the return of a new lease.
                if lease is not None:
                    lease.release()
                raise
            finally:
                with self._state:
                    self._waiting -= 1

    def observe_custodied_acquire[Lease](
        self, gpu_ids: Sequence[int], acquire: Callable[[], Lease]
    ) -> Lease:
        """Account for an acquisition that uses this policy in a surviving process."""

        ordered = self._validated(gpu_ids)
        with self._state:
            self._waiting += 1
        try:
            lease = acquire()
        except GpuLeaseTimeoutError:
            with self._state:
                self._timeouts += 1
            raise
        except GpuLeaseConflictError:
            with self._state:
                self._conflicts += 1
            raise
        else:
            with self._state:
                self._acquired += 1
                for gpu in ordered:
                    self._held[gpu] = self._held.get(gpu, 0) + 1
            return lease
        finally:
            with self._state:
                self._waiting -= 1

    def observe_custodied_release(self, gpu_ids: Sequence[int]) -> None:
        """Account for custody finishing after the actual lock has been released."""

        self._record_release(self._validated(gpu_ids))

    def _marker_path(self, gpu: int) -> Path:
        label, pid = self.policy.label, os.getpid()
        return self.policy.directory / f"v4-gpu-{gpu}.want-{label}-{pid}-{self._marker_instance}"

    @contextlib.contextmanager
    def _marker_gate(self, gpu: int) -> Iterator[bool]:
        """Windows serializes name changes across the close-before-unlink interval."""
        if sys.platform != "win32":
            yield True
            return
        gate = self.policy.directory / f"v4-gpu-{gpu}.waiter-lock"
        descriptor: int | None = None
        try:
            descriptor = os.open(gate, _SIGNAL_OPEN | os.O_CREAT, 0o600)
            locked = os_file_locks.lock_file(descriptor)
        except OSError:
            locked = False
        try:
            yield locked
        finally:
            if descriptor is not None:
                os.close(descriptor)

    def _marker_enter(self, ordered: tuple[int, ...], owned: list[int] | None = None) -> None:
        """Publish an OS-locked waiter marker per requested GPU (reference counted).

        An unsuccessful enrollment leaves no reference, so the next poll can retry it.
        """
        owned = [] if owned is None else owned
        self.policy.directory.mkdir(parents=True, exist_ok=True)
        for gpu in ordered:
            if gpu in owned:
                continue
            with self._marker_state:
                entry = self._markers.get(gpu)
                if entry is None:
                    with self._marker_gate(gpu) as permitted:
                        descriptor = (
                            self._open_locked_marker(self._marker_path(gpu)) if permitted else None
                        )
                    if descriptor is None:
                        continue
                    entry = (descriptor, 0)
                self._markers[gpu] = (entry[0], entry[1] + 1)
                owned.append(gpu)

    def _open_locked_marker(self, path: Path) -> int | None:
        """Create the marker, lock it, then prove the name still reaches the locked file.

        On POSIX the scanner can remove the name before this waiter locks the file.
        After locking, rediscover a pathname whose inode changed.
        """

        flags = _SIGNAL_OPEN | os.O_CREAT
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
        return None

    def _marker_exit(self, ordered: Sequence[int]) -> None:
        for gpu in ordered:
            with self._marker_state:
                entry = self._markers.get(gpu)
                if entry is None:
                    continue
                descriptor, count = entry
                if count > 1:
                    self._markers[gpu] = (descriptor, count - 1)
                    continue
                del self._markers[gpu]
                with self._marker_gate(gpu) as permitted:
                    self._finish_marker(self._marker_path(gpu), descriptor, remove=permitted)

    @staticmethod
    def _finish_marker(path: Path, descriptor: int, *, remove: bool) -> None:
        same = remove and _same_file(descriptor, path)
        if same and sys.platform != "win32":
            with contextlib.suppress(OSError):
                path.unlink()
        try:
            with contextlib.suppress(OSError):
                _unlock_file(descriptor)
        finally:
            with contextlib.suppress(OSError):
                os.close(descriptor)
        if same and sys.platform == "win32":
            with contextlib.suppress(OSError):
                path.unlink()

    def waiting_peers(self, gpu_ids: Sequence[int]) -> tuple[str, ...]:
        """Return labels of live waiters from other services on any of ``gpu_ids``.

        A marker whose lock can be taken belongs to a dead waiter: it is removed and
        ignored. Only this manager's marker is its own.
        """

        ordered = self._validated(gpu_ids)
        directory = self.policy.directory
        if not directory.is_dir():
            return ()
        labels: list[str] = []
        for gpu in ordered:
            own = self._marker_path(gpu)
            with self._marker_gate(gpu) as permitted:
                for path in sorted(directory.glob(f"v4-gpu-{gpu}.want-*")):
                    matched = _WANT_MARKER.fullmatch(path.name)
                    if matched is None or path == own:
                        continue
                    label = matched.group(2)
                    if self._live_marker(path, remove=permitted) and label not in labels:
                        labels.append(label)
        return tuple(labels)

    def _live_marker(self, path: Path, *, remove: bool) -> bool:
        try:
            descriptor = os.open(path, _SIGNAL_OPEN)
        except FileNotFoundError:
            return False
        stale = False
        try:
            stale = _lock_file(descriptor)
            return not stale and _same_file(descriptor, path)
        finally:
            if stale:
                self._finish_marker(path, descriptor, remove=remove)
            else:
                os.close(descriptor)

    def publish_protocol(self) -> None:
        """Publish an instance-owned declaration with a lock held for its lifetime."""
        with self._state:
            if self._declaration is not None:
                return
            directory = self.policy.directory
            directory.mkdir(parents=True, exist_ok=True)
            for _ in range(_MARKER_ATTEMPTS):
                path = directory / f"protocol-v4-{self.participant}.{uuid.uuid4().hex}"
                handle = path.open("x+b", buffering=0)
                try:
                    # A peer may reclaim this name between creation and locking.
                    if not _lock_file(handle.fileno()) or not _same_file(handle.fileno(), path):
                        continue
                    # Byte zero is locked on Windows. The version and identity sit after it.
                    record = self._protocol_record(path)
                    handle.seek(1)
                    if handle.write(record) != len(record):
                        raise GpuLeaseError("GPU lease declaration was not written")
                    self._declaration = (path, handle)
                    return
                finally:
                    if self._declaration is None:
                        self._finish_protocol(path, handle)
            raise GpuLeaseError("GPU lease declaration could not be locked")

    def retract_protocol(self) -> None:
        """Close and withdraw only the declaration created by this manager."""
        with self._state:
            if self._declaration is not None:
                path, handle = self._declaration
                self._declaration = None
                self._finish_protocol(path, handle)

    @staticmethod
    def _finish_protocol(path: Path, handle: BinaryIO) -> None:
        owned = _same_file(handle.fileno(), path)
        handle.close()
        if owned:
            # This instance name is never reused, including after an explicit re-publish.
            with contextlib.suppress(OSError):
                path.unlink()

    @staticmethod
    def _protocol_record(path: Path) -> bytes:
        return f"{GPU_LEASE_PROTOCOL} {path.name}\n".encode("ascii")

    def ledger_view(self) -> dict[str, Any]:
        """A read-only view of the budgeted ledger for the keyed service-info (blocking).

        It creates and writes nothing (no directory, no mutex file, no pruned ledger) and never
        waits for the mutex: a busy ledger, an unreadable one and one nobody has written answer
        with a fixed ``error`` code. Holders whose process died are left out of the answer; the
        next admission prunes them from disk. Holder tokens, paths and OS error text never leave
        this method. Call it off the event loop, never from ``/ready`` or ``/health``.
        """

        if self.policy.mode != "budgeted":
            return {"mode": self.policy.mode, "error": "not_budgeted"}
        directory = self.policy.directory
        try:
            if not (directory / gpu_ledger.LEDGER_NAME).is_file():
                return {"mode": "budgeted", "error": "not_initialised"}
            records = self._read_ledger_without_writing(directory)
        except (LedgerError, OSError):
            return {"mode": "budgeted", "error": "unavailable"}
        if records is None:
            return {"mode": "budgeted", "error": "busy"}
        gpus: dict[str, Any] = {}
        for gpu in sorted(records):
            record = records[gpu]
            reserved = sum(entry.need_bytes for entry in record.entries)
            gpus[str(gpu)] = {
                "vram_total_bytes": record.vram_total_bytes,
                "capacity_bytes": record.capacity_bytes,
                "reserved_bytes": reserved,
                "free_bytes": max(0, record.capacity_bytes - reserved),
                "holders": [
                    {"label": entry.label, "need_bytes": entry.need_bytes}
                    for entry in record.entries
                ],
            }
        return {"mode": "budgeted", "gpus": gpus}

    @staticmethod
    def _read_ledger_without_writing(directory: Path) -> dict[int, gpu_ledger.GpuRecord] | None:
        """The ledger with dead holders dropped in memory, or ``None`` while the mutex is busy.

        ``snapshot_ledger`` creates the directory and the mutex file and writes the pruned
        ledger, so a ledger removed after the caller's check would be recreated. Here the mutex
        file is opened without ``O_CREAT`` (a missing one is an ``OSError``), and nothing is
        written. A holder file the ledger lists but the host lost raises ``LedgerError``.
        """

        flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        mutex = os.open(directory / gpu_ledger.LEDGER_LOCK_NAME, flags)
        try:
            if not _lock_file(mutex):
                return None
            try:
                records = gpu_ledger.read_ledger(directory)
                alive: dict[str, bool] = {}
                for gpu in list(records):
                    kept = []
                    for entry in records[gpu].entries:
                        if entry.holder not in alive:
                            alive[entry.holder] = gpu_ledger._holder_alive(directory, entry.holder)
                        if alive[entry.holder]:
                            kept.append(entry)
                    records[gpu].entries = kept
                    if not kept:
                        del records[gpu]
                return records
            finally:
                _unlock_file(mutex)
        finally:
            os.close(mutex)

    def warm_protocol_refusal(
        self, labels: Sequence[str] | None, *, legacy_labels: Sequence[str] | None = None
    ) -> str | None:
        """Require compatible peers and hold cold beside any relevant legacy declaration."""
        if legacy_labels is None:
            legacy_labels = labels or ()
        for label in dict.fromkeys((*legacy_labels, self.policy.label)):
            if _LABEL_PATTERN.fullmatch(label) is None:
                continue
            path = self.policy.directory / f"protocol-{label}"
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                # An unreadable entry offers no proof of absence.
                pass
            logger.warning("reason=%s declaration=%s", WARM_REFUSED_LEGACY_DECLARATION, path.name)
            return WARM_REFUSED_LEGACY_DECLARATION
        if labels is None or self.missing_protocol(labels):
            return "warm_refused_peer_protocol"
        return None

    def missing_protocol(self, labels: Iterable[str]) -> tuple[str, ...]:
        """Return participants without exactly one live, verified declaration."""
        return tuple(label for label in labels if not self._has_live_protocol(label))

    def _has_live_protocol(self, label: str) -> bool:
        if _LABEL_PATTERN.fullmatch(label) is None:
            return False
        stem = f"protocol-v4-{label}"
        live = 0
        try:
            for path in self.policy.directory.glob(stem + ".*"):
                name, _, token = path.name.rpartition(".")
                if name != stem:
                    continue
                if not _INSTANCE_TOKEN.fullmatch(token):
                    return False
                live += self._read_protocol(path)
        except OSError:
            return False
        return live == 1

    def _read_protocol(self, path: Path) -> bool:
        if path.is_symlink():
            raise OSError("GPU lease declaration is a link")
        descriptor = os.open(path, _SIGNAL_OPEN)
        remove = False
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise OSError("GPU lease declaration is not a regular file")
            if not _same_file(descriptor, path):
                raise OSError("GPU lease declaration does not match its owner")
            # The scanner can prove a publisher is gone even if it left an incomplete record.
            remove = _lock_file(descriptor)
            if remove:
                return False
            expected = self._protocol_record(path)
            os.lseek(descriptor, 1, os.SEEK_SET)
            if os.read(descriptor, len(expected) + 1) != expected or not _same_file(
                descriptor, path
            ):
                raise OSError("GPU lease declaration does not match its owner")
            return True
        finally:
            if remove:
                self._finish_marker(path, descriptor, remove=True)
            else:
                os.close(descriptor)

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
        budget = self.policy.budget
        if budget is not None and not set(ordered) <= set(budget.need_bytes):
            raise ValueError("budgeted GPU lease names a GPU outside its claim")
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
        if self.policy.budget is not None:
            return self._try_budgeted(ordered, self.policy.budget)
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

    def _try_budgeted(self, ordered: tuple[int, ...], budget: BudgetedClaim) -> GpuLease | None:
        try:
            hold = gpu_ledger.try_admit(self.policy.directory, self.policy.label, ordered, budget)
        except LedgerError as error:
            raise GpuLedgerError(str(error)) from error
        if hold is None:
            return None
        with self._state:
            self._acquired += 1
            for gpu in ordered:
                self._held[gpu] = self._held.get(gpu, 0) + 1
        return GpuLease(self, ordered, [], hold)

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
    ``peers_ready`` is false until every declared peer publishes its current declaration, because
    a peer that writes no waiter marker could starve behind a warm holder unobserved.
    """

    def __init__(
        self,
        manager: GpuLeaseManager,
        gpu_ids: Sequence[int],
        peer_labels: LeasePeerProtocols | Sequence[str] | None,
    ) -> None:
        manager._validated(gpu_ids)
        self.manager = manager
        self.gpu_ids = tuple(gpu_ids)
        self.legacy_labels: tuple[str, ...] | None = None
        if isinstance(peer_labels, LeasePeerProtocols):
            self.legacy_labels = peer_labels.legacy_labels
            peer_labels = peer_labels.participants
        self.peer_labels = None if peer_labels is None else tuple(peer_labels)

    def acquire(self, *, deadline: float | None = None) -> GpuLease:
        return self.manager.acquire(self.gpu_ids, deadline=deadline)

    async def acquire_async(self) -> GpuLease:
        return await self.manager.acquire_async(self.gpu_ids)

    def peers_ready(self) -> bool:
        return (
            self.manager.warm_protocol_refusal(self.peer_labels, legacy_labels=self.legacy_labels)
            is None
        )

    def contended(self) -> bool:
        return bool(self.manager.waiting_peers(self.gpu_ids))


def earliest_deadline(deadlines: Iterable[float | None]) -> float | None:
    """Return the earliest monotonic deadline of one batch, or ``None`` when unbounded."""

    bounded = [value for value in deadlines if value is not None]
    return min(bounded) if bounded else None


def require_local_lease_directory(directory: Path) -> None:
    """Refuse a lease (and ledger) directory that is not provably local, on every platform.

    The allowlist check of ``local_filesystem``: known local Linux types, local Windows
    volumes, nothing else; an unreadable mount table or volume lookup fails closed.
    """

    require_local_directory(directory, purpose="GPU lease directory")


def gpu_lease_manager_from_settings(
    project_paths: object,
    sharing: Any | None,
    *,
    label: str = DEFAULT_LEASE_LABEL,
    budget: BudgetedClaim | None = None,
    participant: str | None = None,
) -> GpuLeaseManager | None:
    """Build the manager for one validated ``gpu_sharing`` block (``None`` when absent).

    A ``budgeted`` block needs its claim (``host_service_set.budgeted_lease_claim``); any
    other mode refuses one.
    """

    if sharing is None:
        if budget is not None:
            raise ValueError("a budgeted claim needs a GPU sharing block")
        return None
    from .paths import ProjectPaths

    if not isinstance(project_paths, ProjectPaths):
        raise ValueError("GPU lease requires resolved project paths")
    directory = project_paths.resolve(str(sharing.lease_directory), approved_directories={".tmp"})
    require_local_lease_directory(directory)
    return GpuLeaseManager(
        GpuLeasePolicy(
            mode=sharing.mode,
            directory=directory,
            timeout_seconds=sharing.lease_timeout_seconds,
            label=label,
            budget=budget,
        ),
        participant=participant,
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

    def preload_libraries(self) -> None:
        """Forward the start-up library import to the inner factory; it takes no lease.

        The import loads no weights and touches no device, so nothing needs the GPU lease.
        """

        preload = getattr(self._inner, "preload_libraries", None)
        if not callable(preload):
            raise GpuLeaseError("the wrapped backend factory has no preload_libraries")
        preload()

    async def __call__(self, settings: Any, *, device_id: str) -> Any:
        index = cuda_index_of(device_id)
        if index is None:
            return await self._inner(settings, device_id=device_id)
        if not self.healthy:
            raise GpuLeaseStrandedError("a failed unload stranded a GPU lease; restart")
        lease = await self.manager.acquire_async((index,))
        try:
            backend = await self._inner(settings, device_id=device_id)
        except BaseException as error:
            if getattr(error, "code", None) == "managed_embedding_cleanup_failed":
                self._mark_stranded()
            else:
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
    paths = getattr(resolved, "project_paths", None)
    participant = None
    if paths is not None and service is not None and getattr(sharing, "host_service_set", None):
        from .host_service_set import lease_participant_label

        participant = lease_participant_label(paths.root, resolved.config_path, "embedding")
    manager = gpu_lease_manager_from_settings(
        paths, sharing, label=EMBEDDING_LEASE_LABEL, participant=participant
    )
    if manager is None:
        return factory
    return LeasedBackendFactory(factory, manager)


def slot_gpu_leases_from_settings(
    project_paths: object,
    sharing: object | None,
    *,
    gpu_ids: Sequence[int] | None,
    worker_count: int,
    label: str = DEFAULT_LEASE_LABEL,
    participant: str | None = None,
) -> SlotGpuLeases | None:
    """Bind worker slot ``i`` to configured GPU ``gpu_ids[i]`` (the adapters' mapping)."""

    manager = gpu_lease_manager_from_settings(
        project_paths, sharing, label=label, participant=participant
    )
    if manager is None:
        return None
    if gpu_ids is None or not 0 < worker_count <= len(gpu_ids):
        raise ValueError("GPU lease slots exceed the configured GPU IDs")
    return SlotGpuLeases(manager, {slot: (gpu_ids[slot],) for slot in range(worker_count)})


__all__ = [
    "CONCEPT_POOL_LEASE_LABEL",
    "DEFAULT_LEASE_LABEL",
    "DINO_LEASE_LABEL",
    "EMBEDDING_LEASE_LABEL",
    "EXECUTION_LEASE_LABEL",
    "GPU_LEASE_CONFLICT_CODE",
    "GPU_LEASE_CONFLICT_STATUS",
    "GPU_LEASE_PROTOCOL",
    "OCR_LEASE_LABEL",
    "VLM_LEASE_LABEL",
    "ExecutionGpuLeases",
    "GpuLease",
    "GpuLeaseConflictError",
    "GpuLeaseError",
    "GpuLeaseManager",
    "GpuLeasePolicy",
    "GpuLeaseStrandedError",
    "GpuLeaseTimeoutError",
    "GpuLedgerError",
    "LeasedBackendFactory",
    "SlotGpuLeases",
    "cuda_index_of",
    "earliest_deadline",
    "gpu_lease_manager_from_settings",
    "leased_embedding_backend_factory",
    "require_local_lease_directory",
    "slot_gpu_leases_from_settings",
]
