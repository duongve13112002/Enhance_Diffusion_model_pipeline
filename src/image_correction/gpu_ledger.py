"""Per-GPU VRAM ledger of ``budgeted`` lease holders (``gpu-lease/3``; decisions 364, 366).

Files in the host's lease directory (task file, B2 Step 0):

* ``gpu-<i>.lock``: the phase lock. ``budgeted`` members hold it **shared**; a ``time_shared``
  or ``exclusive`` holder holds it exclusively (the ``gpu-lease/2`` primitive), so the OS
  makes the GPU run either one such holder or the budgeted group (PM answer Q4).
* ``ledger.lock``: the ledger mutex, held exclusively for one admission only.
* ``ledger.json``: ``{"protocol": "gpu-lease/3", "gpus": {"<i>": {"vram_total_bytes",
  "capacity_bytes", "entries": [{"holder", "label", "need_bytes"}]}}}``, replaced atomically.
  It holds no process id: liveness is never a PID probe (U4).
* ``holder-<token>.lock``: one per holder, exclusively locked by it for the whole hold.

Invariant (fail closed): a budgeted hold is granted only when, under the ledger mutex, the
ledger parses as ``gpu-lease/3`` within its size bound, every requested GPU's recorded total
and capacity equal the caller's (host-declared) values, every counted entry's holder lock is
held, the live needs plus the new need fit the capacity, and the caller holds a shared phase
lock on every requested GPU and an exclusive lock on its own holder file. Every other state
refuses. An entry leaves the ledger only when a prober takes its holder lock (the OS dropped
it: the holder released, exited or was killed); never by PID, age or clock. A holder file
that is missing while its entry exists cannot be proven dead and refuses admission until an
operator stops the members of this lease directory and removes the ledger. For that reason the
holder file of a dropped entry is deleted only after the pruned ledger is on disk (a refused or
interrupted write leaves both in place), and a released holder file is deleted only when the
ledger on disk does not list it.

Release needs no ledger write: the holder unlocks its holder file (the entry is dead from
then on and the next admission prunes it) and then its phase locks. A hold shared with an
inheriting guardian (Linux) closes only this process's descriptors, so the entry stays live
until the guardian exits.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from image_correction.json_depth import loads_bounded

from .os_file_locks import lock_file, same_file, unlock_file

# Wire-bound: the version of the ledger document (the waiter-marker protocol that services
# publish stays ``gpu-lease/2``, ``gpu_lease.GPU_LEASE_PROTOCOL``).
LEDGER_PROTOCOL = "gpu-lease/3"
# Protocol-bound: file names inside the lease directory.
LEDGER_NAME = "ledger.json"
LEDGER_LOCK_NAME = "ledger.lock"
_HOLDER_NAME = re.compile(r"holder-([0-9a-f]{32})\.lock")
_HOLDER_TOKEN = re.compile(r"[0-9a-f]{32}")
# Protocol-bound: a lease label as written in ledger entries and file names.
LABEL_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
# Protocol-bound: CUDA indices of the lease file grammar (``gpu-<i>`` and the ledger keys are
# one or two decimal digits, as in the ``gpu-lease/2`` marker names).
MAX_GPU_INDEX = 99
_GPU_KEY = re.compile(r"0|[1-9][0-9]?")
# Protocol-bound: parser bound of the ledger document. An entry is under 100 bytes, so this
# admits thousands of holders per host; a larger file is refused, never truncated.
LEDGER_MAX_BYTES = 1_048_576
# Protocol-bound: container depth of a ``gpu-lease/3`` document (root, gpus, record, entries,
# entry); a deeper file cannot be a valid ledger and is refused before the recursive parser.
LEDGER_MAX_JSON_DEPTH = 5
# Protocol-bound: Windows refuses ``os.replace`` over a file another process holds open (a
# sharing violation, ``PermissionError``); there it means "not now", elsewhere it is an error.
_REPLACE_MAY_BE_REFUSED = os.name == "nt"


class LedgerError(RuntimeError):
    """The ledger cannot be trusted or contradicts the caller; never a reason to reset it."""


@dataclass(frozen=True, slots=True)
class GpuCapacity:
    """One GPU as the host profile declares it, for the budgeted group.

    ``capacity_bytes`` is the board total minus what the members outside the budgeted group
    keep resident while idle (static admission, ``resource_admission``).
    """

    vram_total_bytes: int
    capacity_bytes: int

    def __post_init__(self) -> None:
        for value in (self.vram_total_bytes, self.capacity_bytes):
            if type(value) is not int or value < 1:
                raise ValueError("GPU capacity needs positive integer byte counts")
        if self.capacity_bytes > self.vram_total_bytes:
            raise ValueError("GPU budgeted capacity cannot exceed its total")


@dataclass(frozen=True, slots=True)
class BudgetedClaim:
    """What one budgeted holder needs on each of its GPUs, and those GPUs' capacities."""

    need_bytes: Mapping[int, int]
    capacity: Mapping[int, GpuCapacity]

    def __post_init__(self) -> None:
        if not self.need_bytes or set(self.need_bytes) != set(self.capacity):
            raise ValueError("budgeted claim needs a capacity for exactly its GPUs")
        for gpu, need in self.need_bytes.items():
            if type(gpu) is not int or not 0 <= gpu <= MAX_GPU_INDEX:
                raise ValueError("budgeted claim names an invalid GPU index")
            if type(need) is not int or need < 1:
                raise ValueError("budgeted claim needs positive integer bytes")
            if need > self.capacity[gpu].capacity_bytes:
                raise ValueError(f"budgeted need on GPU {gpu} exceeds its capacity")


@dataclass(slots=True)
class BudgetedHold:
    """Descriptors of one granted budgeted hold (closed by :func:`release_hold`)."""

    holder: str
    gpu_ids: tuple[int, ...]
    phase_descriptors: list[int] = field(default_factory=list)
    holder_descriptor: int | None = None


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    holder: str
    label: str
    need_bytes: int


@dataclass(slots=True)
class GpuRecord:
    vram_total_bytes: int
    capacity_bytes: int
    entries: list[LedgerEntry]


def holder_path(directory: Path, holder: str) -> Path:
    return directory / f"holder-{holder}.lock"


def phase_path(directory: Path, gpu: int) -> Path:
    return directory / f"gpu-{gpu}.lock"


def try_admit(
    directory: Path, label: str, gpu_ids: Sequence[int], claim: BudgetedClaim
) -> BudgetedHold | None:
    """One non-blocking admission attempt; ``None`` means "not now" (poll again).

    Raises :class:`LedgerError` when the ledger is unreadable or contradicts ``claim``.
    """

    if LABEL_PATTERN.fullmatch(label) is None:
        raise ValueError("GPU lease label is invalid")
    ordered = tuple(sorted(set(gpu_ids)))
    if len(ordered) != len(gpu_ids) or not ordered or not set(ordered) <= set(claim.need_bytes):
        raise ValueError("budgeted lease GPUs must be distinct and claimed")
    directory.mkdir(parents=True, exist_ok=True)
    mutex = _open(directory / LEDGER_LOCK_NAME)
    try:
        if not lock_file(mutex):
            return None
        try:
            return _admit_locked(directory, label, ordered, claim)
        finally:
            unlock_file(mutex)
    finally:
        os.close(mutex)


def release_hold(hold: BudgetedHold, *, shared_with_child: bool) -> list[BaseException]:
    """Drop the holder lock, then the shared phase locks; return the errors met.

    Once shared with an inheriting process, the descriptors are only closed here (an
    explicit ``flock`` unlock would drop the lock for the inheritor too).
    """

    errors: list[BaseException] = []
    descriptors: list[tuple[int, bool]] = []
    if hold.holder_descriptor is not None:
        descriptors.append((hold.holder_descriptor, False))
    descriptors.extend((descriptor, True) for descriptor in hold.phase_descriptors)
    hold.holder_descriptor = None
    hold.phase_descriptors = []
    for descriptor, shared in descriptors:
        try:
            if not shared_with_child:
                unlock_file(descriptor, shared=shared)
        except OSError as error:
            errors.append(error)
        finally:
            try:
                os.close(descriptor)
            except OSError as error:
                errors.append(error)
    return errors


def read_ledger(directory: Path) -> dict[int, GpuRecord]:
    """Parse ``ledger.json`` (missing means empty); raise :class:`LedgerError` otherwise."""

    path = directory / LEDGER_NAME
    try:
        with open(path, "rb") as handle:
            raw = handle.read(LEDGER_MAX_BYTES + 1)
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise LedgerError("GPU ledger is unreadable") from error
    if len(raw) > LEDGER_MAX_BYTES:
        raise LedgerError("GPU ledger exceeds its size bound")
    try:
        document = loads_bounded(
            raw.decode("utf-8"), max_depth=LEDGER_MAX_JSON_DEPTH, parse_constant=_refuse_constant
        )
        return _parse(document)
    except (UnicodeError, ValueError, TypeError) as error:
        raise LedgerError("GPU ledger is unreadable or not gpu-lease/3") from error


def _refuse_constant(name: str) -> Any:
    raise ValueError(f"ledger holds a non-finite number {name}")


def _strict_int(value: Any, minimum: int) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError("ledger holds an invalid byte count")
    return value


def _parse(document: Any) -> dict[int, GpuRecord]:
    if not isinstance(document, dict) or set(document) != {"protocol", "gpus"}:
        raise ValueError("ledger document shape is invalid")
    if document["protocol"] != LEDGER_PROTOCOL:
        raise ValueError("ledger protocol is not gpu-lease/3")
    gpus = document["gpus"]
    if not isinstance(gpus, dict):
        raise ValueError("ledger gpus is not an object")
    records: dict[int, GpuRecord] = {}
    for key, record in gpus.items():
        if not isinstance(key, str) or _GPU_KEY.fullmatch(key) is None:
            raise ValueError("ledger GPU key is invalid")
        if not isinstance(record, dict) or set(record) != {
            "vram_total_bytes",
            "capacity_bytes",
            "entries",
        }:
            raise ValueError("ledger GPU record shape is invalid")
        total = _strict_int(record["vram_total_bytes"], 1)
        capacity = _strict_int(record["capacity_bytes"], 1)
        if capacity > total or not isinstance(record["entries"], list):
            raise ValueError("ledger GPU record is invalid")
        entries: list[LedgerEntry] = []
        for entry in record["entries"]:
            if not isinstance(entry, dict) or set(entry) != {"holder", "label", "need_bytes"}:
                raise ValueError("ledger entry shape is invalid")
            holder, label = entry["holder"], entry["label"]
            if not isinstance(holder, str) or _HOLDER_TOKEN.fullmatch(holder) is None:
                raise ValueError("ledger holder token is invalid")
            if not isinstance(label, str) or LABEL_PATTERN.fullmatch(label) is None:
                raise ValueError("ledger label is invalid")
            entries.append(LedgerEntry(holder, label, _strict_int(entry["need_bytes"], 1)))
        if len({entry.holder for entry in entries}) != len(entries):
            raise ValueError("ledger names one holder twice on a GPU")
        records[int(key)] = GpuRecord(total, capacity, entries)
    return records


def _serialise(records: Mapping[int, GpuRecord]) -> bytes:
    document = {
        "protocol": LEDGER_PROTOCOL,
        "gpus": {
            str(gpu): {
                "vram_total_bytes": record.vram_total_bytes,
                "capacity_bytes": record.capacity_bytes,
                "entries": [
                    {"holder": e.holder, "label": e.label, "need_bytes": e.need_bytes}
                    for e in record.entries
                ],
            }
            for gpu, record in sorted(records.items())
            if record.entries
        },
    }
    return (json.dumps(document, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _write(directory: Path, records: Mapping[int, GpuRecord]) -> bool:
    """Replace the ledger atomically; ``False`` when Windows refused the replace for now.

    A process outside this protocol (an indexer, a virus scanner) holding ``ledger.json`` open
    makes Windows refuse ``os.replace`` with a sharing violation; the caller then retries at
    its next poll instead of failing. Any other error raises.
    """

    payload = _serialise(records)
    if len(payload) > LEDGER_MAX_BYTES:
        raise LedgerError("GPU ledger would exceed its size bound")
    staging = directory / f"{LEDGER_NAME}.{secrets.token_hex(8)}.tmp"
    try:
        descriptor = os.open(
            staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
        )
        try:
            view = memoryview(payload)
            while view:
                view = view[os.write(descriptor, view) :]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(staging, directory / LEDGER_NAME)
    except PermissionError:
        _unlink_quietly(staging)
        if _REPLACE_MAY_BE_REFUSED:
            return False
        raise
    except BaseException:
        _unlink_quietly(staging)
        raise
    return True


def _open(path: Path, *, create: bool = True, exclusive: bool = False) -> int:
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    if create:
        flags |= os.O_CREAT
    if exclusive:
        flags |= os.O_EXCL
    return os.open(path, flags, 0o600)


def _holder_alive(directory: Path, holder: str) -> bool:
    """Whether the holder still keeps its lock. A lock taken here proves the OS dropped it.

    Raises :class:`LedgerError` when the holder file is missing (not provably dead).
    """

    path = holder_path(directory, holder)
    try:
        descriptor = _open(path, create=False)
    except FileNotFoundError:
        raise LedgerError(
            "a GPU ledger entry has no holder file; stop every member of this lease "
            "directory and remove the ledger"
        ) from None
    try:
        try:
            if not lock_file(descriptor):
                return True
        except OSError:
            # An unexpected lock error proves nothing: count the holder as live.
            return True
        with contextlib.suppress(OSError):
            unlock_file(descriptor)
        return False
    finally:
        os.close(descriptor)


@dataclass(frozen=True, slots=True)
class _Pruned:
    """What :func:`_prune` removed from the in-memory ledger.

    ``dead_files`` are the holder files of the dropped entries. The ledger on disk still lists
    those entries until the pruned ledger is committed, so only :func:`_commit` deletes them.
    """

    changed: bool
    dead_files: tuple[Path, ...]


def _prune(directory: Path, records: dict[int, GpuRecord]) -> _Pruned:
    """Drop entries whose holder lock this process can take; delete unlisted orphan files.

    A ledger entry without its holder file refuses every admission, so the holder files of the
    dropped entries are returned for :func:`_commit`, never deleted before the new ledger is
    on disk.
    """

    changed = False
    dead: set[str] = set()
    alive: set[str] = set()
    for record in records.values():
        kept: list[LedgerEntry] = []
        for entry in record.entries:
            if entry.holder not in alive and entry.holder not in dead:
                (alive if _holder_alive(directory, entry.holder) else dead).add(entry.holder)
            if entry.holder in alive:
                kept.append(entry)
            else:
                changed = True
        record.entries = kept
    for gpu in [gpu for gpu, record in records.items() if not record.entries]:
        del records[gpu]
    referenced = {entry.holder for record in records.values() for entry in record.entries}
    for path in directory.glob("holder-*.lock"):
        matched = _HOLDER_NAME.fullmatch(path.name)
        if matched is None or matched.group(1) in referenced:
            continue
        token = matched.group(1)
        if token in dead:
            continue
        # An orphan no ledger lists: its owner died between creating it and writing its entry,
        # or released and could not delete it. Delete it only once its lock proves the owner
        # gone.
        try:
            if not _holder_alive(directory, token):
                _unlink_quietly(path)
        except LedgerError:
            continue
    return _Pruned(changed, tuple(holder_path(directory, token) for token in sorted(dead)))


def _commit(
    directory: Path, records: Mapping[int, GpuRecord], pruned: _Pruned, *, force: bool = False
) -> bool:
    """Write the ledger when it changed (or ``force``), then delete the dead holder files.

    ``False`` means the write was refused for now; the dead holder files stay, because the
    ledger on disk still lists their entries.
    """

    if (force or pruned.changed) and not _write(directory, records):
        return False
    for path in pruned.dead_files:
        _unlink_quietly(path)
    return True


def _discard_unlisted_holder(directory: Path, holder: str) -> None:
    """Delete a released holder file only when the ledger on disk does not list it.

    An interrupt after ``os.replace`` leaves an entry for this holder; its file must stay so
    that the next admission prunes the entry by lock proof. An unreadable ledger proves nothing.
    """

    try:
        records = read_ledger(directory)
    except LedgerError:
        return
    if not any(entry.holder == holder for record in records.values() for entry in record.entries):
        _unlink_quietly(holder_path(directory, holder))


def _unlink_quietly(path: Path) -> None:
    # Windows refuses to delete a file another prober has open; a later prune retries.
    with contextlib.suppress(OSError):
        path.unlink()


def _admit_locked(
    directory: Path, label: str, ordered: tuple[int, ...], claim: BudgetedClaim
) -> BudgetedHold | None:
    records = read_ledger(directory)
    pruned = _prune(directory, records)
    for gpu in ordered:
        declared = claim.capacity[gpu]
        record = records.get(gpu)
        if record is None:
            continue
        if (record.vram_total_bytes, record.capacity_bytes) != (
            declared.vram_total_bytes,
            declared.capacity_bytes,
        ):
            raise LedgerError(
                f"GPU {gpu} ledger total or capacity differs from this service's host profile"
            )
        if sum(entry.need_bytes for entry in record.entries) + claim.need_bytes[gpu] > (
            declared.capacity_bytes
        ):
            _commit(directory, records, pruned)
            return None
    hold = BudgetedHold(holder=secrets.token_hex(16), gpu_ids=ordered)
    try:
        for gpu in ordered:
            descriptor = _open(phase_path(directory, gpu))
            try:
                locked = lock_file(descriptor, shared=True)
            except BaseException:
                os.close(descriptor)
                raise
            if not locked:
                os.close(descriptor)
                release_hold(hold, shared_with_child=False)
                _commit(directory, records, pruned)
                return None
            hold.phase_descriptors.append(descriptor)
        path = holder_path(directory, hold.holder)
        descriptor = _open(path, exclusive=True)
        hold.holder_descriptor = descriptor
        if not lock_file(descriptor) or not same_file(descriptor, path):
            raise LedgerError("GPU ledger holder file could not be locked")
        for gpu in ordered:
            declared = claim.capacity[gpu]
            record = records.setdefault(
                gpu, GpuRecord(declared.vram_total_bytes, declared.capacity_bytes, [])
            )
            record.entries.append(LedgerEntry(hold.holder, label, claim.need_bytes[gpu]))
        if not _commit(directory, records, pruned, force=True):
            release_hold(hold, shared_with_child=False)
            _discard_unlisted_holder(directory, hold.holder)
            return None
    except BaseException:
        release_hold(hold, shared_with_child=False)
        _discard_unlisted_holder(directory, hold.holder)
        raise
    return hold


def snapshot_ledger(directory: Path) -> dict[int, GpuRecord] | None:
    """The pruned ledger read under the mutex, or ``None`` while another process holds it.

    Readers take the mutex too: Windows refuses ``os.replace`` over a file another process
    has open, so an unsynchronised reader could fail a writer's admission.
    """

    directory.mkdir(parents=True, exist_ok=True)
    mutex = _open(directory / LEDGER_LOCK_NAME)
    try:
        if not lock_file(mutex):
            return None
        try:
            records = read_ledger(directory)
            if not _commit(directory, records, _prune(directory, records)):
                return None
            return records
        finally:
            unlock_file(mutex)
    finally:
        os.close(mutex)


__all__ = [
    "LEDGER_LOCK_NAME",
    "LEDGER_MAX_BYTES",
    "LEDGER_MAX_JSON_DEPTH",
    "LEDGER_NAME",
    "LEDGER_PROTOCOL",
    "MAX_GPU_INDEX",
    "BudgetedClaim",
    "BudgetedHold",
    "GpuCapacity",
    "GpuRecord",
    "LedgerEntry",
    "LedgerError",
    "holder_path",
    "phase_path",
    "read_ledger",
    "release_hold",
    "snapshot_ledger",
    "try_admit",
]
