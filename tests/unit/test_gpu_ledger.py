"""The ``gpu-lease/3`` budget ledger (B2; decisions 364, 366; U4): admission, liveness, peers.

OS file locks conflict across separate opens even inside one process, so the in-process tests
exercise the real lock primitives; the multi-process tests run real holder processes
(``tests/support/ledger_holder.py``) and kill every one they start. Nothing touches a GPU.
"""

from __future__ import annotations

import ast
import errno
import json
import os
import queue
import subprocess
import sys
import threading
import uuid
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import image_correction.gpu_lease as lease_module
from image_correction import gpu_ledger, os_file_locks
from image_correction.gpu_lease import (
    GPU_LEASE_PROTOCOL,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
    GpuLedgerError,
)
from image_correction.gpu_ledger import (
    LEDGER_LOCK_NAME,
    LEDGER_MAX_BYTES,
    LEDGER_NAME,
    LEDGER_PROTOCOL,
    BudgetedClaim,
    GpuCapacity,
    LedgerError,
    holder_path,
    read_ledger,
    snapshot_ledger,
    try_admit,
)
from image_correction.json_depth import JsonDepthError

ROOT = Path(__file__).resolve().parents[2]
HOLDER = ROOT / "tests" / "support" / "ledger_holder.py"
GIB = 1 << 30
TOTAL = 8 * GIB
SRC = ROOT / "src" / "image_correction"


def claim(need: int, *, gpus: tuple[int, ...] = (0,), capacity: int = TOTAL) -> BudgetedClaim:
    return BudgetedClaim(
        need_bytes=dict.fromkeys(gpus, need),
        capacity={gpu: GpuCapacity(TOTAL, capacity) for gpu in gpus},
    )


def budgeted(directory: Path, need: int, *, timeout: float = 0.2, **kwargs: Any) -> GpuLeaseManager:
    policy = GpuLeasePolicy(
        "budgeted", directory, timeout, label="dino", budget=claim(need, **kwargs)
    )
    return GpuLeaseManager(policy, poll_seconds=0.02)


def host_lease(directory: Path, timeout: float = 0.2) -> GpuLeaseManager:
    return GpuLeaseManager(GpuLeasePolicy("host_lease", directory, timeout), poll_seconds=0.02)


def entries(directory: Path) -> dict[int, list[int]]:
    records = snapshot_ledger(directory)
    assert records is not None
    return {gpu: [entry.need_bytes for entry in record.entries] for gpu, record in records.items()}


# --- claim and policy shape -----------------------------------------------------------------


@pytest.mark.parametrize(
    "need, capacity",
    [
        ({}, {}),
        ({0: 1}, {}),
        ({0: 1}, {1: GpuCapacity(TOTAL, TOTAL)}),
        ({0: 0}, {0: GpuCapacity(TOTAL, TOTAL)}),
        ({0: True}, {0: GpuCapacity(TOTAL, TOTAL)}),
        ({0: 1.0}, {0: GpuCapacity(TOTAL, TOTAL)}),
        ({100: 1}, {100: GpuCapacity(TOTAL, TOTAL)}),
        ({0: TOTAL + 1}, {0: GpuCapacity(TOTAL, TOTAL)}),
    ],
)
def test_budgeted_claim_refusals(need: dict[Any, Any], capacity: dict[Any, Any]) -> None:
    with pytest.raises(ValueError):
        BudgetedClaim(need, capacity)


@pytest.mark.parametrize("total, capacity", [(0, 0), (1, 2), (True, 1), (TOTAL, 0), (1.0, 1)])
def test_gpu_capacity_refusals(total: Any, capacity: Any) -> None:
    with pytest.raises(ValueError):
        GpuCapacity(total, capacity)


def test_only_a_budgeted_policy_carries_a_claim(project_tmp: Path) -> None:
    with pytest.raises(ValueError, match="exactly a budgeted"):
        GpuLeasePolicy("budgeted", project_tmp, 1.0)
    with pytest.raises(ValueError, match="exactly a budgeted"):
        GpuLeasePolicy("host_lease", project_tmp, 1.0, budget=claim(GIB))
    with pytest.raises(ValueError, match="timeout is invalid"):
        GpuLeasePolicy("budgeted", project_tmp, None, budget=claim(GIB))
    with pytest.raises(ValueError, match="outside its claim"):
        budgeted(project_tmp, GIB).acquire((1,))


@pytest.mark.parametrize("timeout", [7_200.0, 86_400.0])
def test_lease_timeout_has_no_ceiling(project_tmp: Path, timeout: float) -> None:
    # Decision 315: the removed 3600 s bound; today's 30 s stays in every committed profile.
    assert GpuLeasePolicy("host_lease", project_tmp, timeout).timeout_seconds == timeout
    assert GpuLeasePolicy("budgeted", project_tmp, timeout, budget=claim(GIB)).timeout_seconds


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf"), float("nan"), None, True])
def test_lease_timeout_refusals(project_tmp: Path, timeout: Any) -> None:
    for mode in ("host_lease", "budgeted"):
        budget = claim(GIB) if mode == "budgeted" else None
        with pytest.raises(ValueError, match="timeout is invalid"):
            GpuLeasePolicy(mode, project_tmp, timeout, budget=budget)  # type: ignore[arg-type]


# --- admission (in-process) -----------------------------------------------------------------


def test_co_resident_holders_fit_together_and_one_byte_over_waits(project_tmp: Path) -> None:
    first = budgeted(project_tmp, 3 * GIB).acquire((0,))
    second = budgeted(project_tmp, 5 * GIB).acquire((0,))  # 3 + 5 == 8 GiB: equality fits
    try:
        assert sorted(entries(project_tmp)[0]) == [3 * GIB, 5 * GIB]
        with pytest.raises(GpuLeaseTimeoutError):
            budgeted(project_tmp, 1).acquire((0,))
    finally:
        second.release()
    third = budgeted(project_tmp, 5 * GIB).acquire((0,))  # the released bytes are reusable
    try:
        with pytest.raises(GpuLeaseTimeoutError):
            budgeted(project_tmp, 5 * GIB + 1).acquire((0,))
    finally:
        third.release()
        first.release()
    assert entries(project_tmp) == {}
    assert not list(project_tmp.glob("holder-*.lock"))


def test_capacity_not_total_bounds_the_group(project_tmp: Path) -> None:
    # The capacity is the total minus idle residency outside the group (host profile).
    held = budgeted(project_tmp, 4 * GIB, capacity=6 * GIB).acquire((0,))
    try:
        with pytest.raises(GpuLeaseTimeoutError):
            budgeted(project_tmp, 2 * GIB + 1, capacity=6 * GIB).acquire((0,))
        budgeted(project_tmp, 2 * GIB, capacity=6 * GIB).acquire((0,)).release()
    finally:
        held.release()


def test_a_released_entry_is_dead_without_any_ledger_write(project_tmp: Path) -> None:
    lease = budgeted(project_tmp, 6 * GIB).acquire((0,))
    before = (project_tmp / LEDGER_NAME).read_bytes()
    lease.release()
    lease.release()  # idempotent
    assert (project_tmp / LEDGER_NAME).read_bytes() == before  # release wrote nothing
    budgeted(project_tmp, 6 * GIB).acquire((0,)).release()  # the next admission pruned it


def test_multi_gpu_admission_is_all_or_nothing(project_tmp: Path) -> None:
    blocker = budgeted(project_tmp, 7 * GIB, gpus=(1,)).acquire((1,))
    try:
        with pytest.raises(GpuLeaseTimeoutError):
            budgeted(project_tmp, 2 * GIB, gpus=(0, 1)).acquire((0, 1))
        assert entries(project_tmp) == {1: [7 * GIB]}  # nothing recorded for GPU 0
        # And no shared phase lock was left on GPU 0: an exclusive holder takes it at once.
        host_lease(project_tmp).acquire((0,)).release()
    finally:
        blocker.release()
    both = budgeted(project_tmp, 2 * GIB, gpus=(0, 1)).acquire((0, 1))
    try:
        assert entries(project_tmp) == {0: [2 * GIB], 1: [2 * GIB]}
    finally:
        both.release()


def test_budgeted_and_exclusive_holders_exclude_each_other(project_tmp: Path) -> None:
    exclusive = host_lease(project_tmp).acquire((0,))
    try:
        with pytest.raises(GpuLeaseTimeoutError):
            budgeted(project_tmp, GIB).acquire((0,))
    finally:
        exclusive.release()
    shared = budgeted(project_tmp, GIB).acquire((0,))
    try:
        with pytest.raises(GpuLeaseTimeoutError):
            host_lease(project_tmp).acquire((0,))
        dedicated = GpuLeaseManager(
            GpuLeasePolicy("dedicated", project_tmp, None), poll_seconds=0.02
        )
        with pytest.raises(lease_module.GpuLeaseConflictError):
            dedicated.acquire((0,))
    finally:
        shared.release()
    host_lease(project_tmp).acquire((0,)).release()


def test_a_busy_mutex_means_not_now(project_tmp: Path) -> None:
    project_tmp.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(project_tmp / LEDGER_LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        assert os_file_locks.lock_file(descriptor)
        assert try_admit(project_tmp, "dino", (0,), claim(GIB)) is None
        assert snapshot_ledger(project_tmp) is None
        with pytest.raises(GpuLeaseTimeoutError):
            budgeted(project_tmp, GIB).acquire((0,))
    finally:
        os_file_locks.unlock_file(descriptor)
        os.close(descriptor)
    budgeted(project_tmp, GIB).acquire((0,)).release()


def test_a_live_entry_with_another_total_or_capacity_refuses(project_tmp: Path) -> None:
    held = budgeted(project_tmp, GIB).acquire((0,))
    try:
        for other in (claim(GIB, capacity=TOTAL - 1),):
            with pytest.raises(LedgerError, match="differs from this service's host profile"):
                try_admit(project_tmp, "ocr", (0,), other)
        mismatched = BudgetedClaim({0: GIB}, {0: GpuCapacity(TOTAL + GIB, TOTAL)})
        with pytest.raises(GpuLedgerError):
            GpuLeaseManager(
                GpuLeasePolicy("budgeted", project_tmp, 0.2, label="ocr", budget=mismatched)
            ).acquire((0,))
    finally:
        held.release()
    # Once no entry is live, the new host values are recorded.
    relabelled = try_admit(project_tmp, "ocr", (0,), claim(GIB, capacity=TOTAL - 1))
    assert relabelled is not None
    assert read_ledger(project_tmp)[0].capacity_bytes == TOTAL - 1
    gpu_ledger.release_hold(relabelled, shared_with_child=False)


def test_a_missing_holder_file_refuses_until_an_operator_recovers(project_tmp: Path) -> None:
    hold = try_admit(project_tmp, "dino", (0,), claim(GIB))
    assert hold is not None
    gpu_ledger.release_hold(hold, shared_with_child=False)
    holder_path(project_tmp, hold.holder).unlink()
    with pytest.raises(LedgerError, match="no holder file"):
        try_admit(project_tmp, "dino", (0,), claim(GIB))
    with pytest.raises(GpuLedgerError):
        budgeted(project_tmp, GIB).acquire((0,))
    (project_tmp / LEDGER_NAME).unlink()  # the documented operator recovery
    budgeted(project_tmp, GIB).acquire((0,)).release()


def test_orphan_holder_files_are_removed_only_when_their_lock_is_free(project_tmp: Path) -> None:
    project_tmp.mkdir(parents=True, exist_ok=True)
    dead = holder_path(project_tmp, "a" * 32)
    dead.write_bytes(b"")
    live = holder_path(project_tmp, "b" * 32)
    descriptor = os.open(live, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        assert os_file_locks.lock_file(descriptor)
        budgeted(project_tmp, GIB).acquire((0,)).release()
        assert not dead.exists()
        assert live.exists()
    finally:
        os_file_locks.unlock_file(descriptor)
        os.close(descriptor)
    budgeted(project_tmp, GIB).acquire((0,)).release()
    assert not live.exists()


def test_ledger_view_reports_the_reservations_without_tokens_or_paths(
    project_tmp: Path,
) -> None:
    first = budgeted(project_tmp, 3 * GIB).acquire((0,))
    second = budgeted(project_tmp, 2 * GIB).acquire((0,))
    try:
        view = budgeted(project_tmp, GIB).ledger_view()
        view["gpus"]["0"]["holders"].sort(key=lambda entry: entry["need_bytes"])
        assert view == {
            "mode": "budgeted",
            "gpus": {
                "0": {
                    "vram_total_bytes": TOTAL,
                    "capacity_bytes": TOTAL,
                    "reserved_bytes": 5 * GIB,
                    "free_bytes": 3 * GIB,
                    "holders": [
                        {"label": "dino", "need_bytes": 2 * GIB},
                        {"label": "dino", "need_bytes": 3 * GIB},
                    ],
                }
            },
        }
    finally:
        second.release()
        first.release()
    # A GPU with no live holder has no record: the view lists none, not an empty reservation.
    assert budgeted(project_tmp, GIB).ledger_view() == {"mode": "budgeted", "gpus": {}}


def test_ledger_view_of_a_mode_without_a_budget_is_a_fixed_code(project_tmp: Path) -> None:
    policies = (
        GpuLeasePolicy("host_lease", project_tmp, 0.2),
        GpuLeasePolicy("dedicated", project_tmp, None),
    )
    for policy in policies:
        view = GpuLeaseManager(policy).ledger_view()
        assert view == {"mode": policy.mode, "error": "not_budgeted"}


def test_ledger_view_never_creates_the_directory_or_the_ledger(project_tmp: Path) -> None:
    directory = project_tmp / "never-created"
    view = budgeted(directory, GIB).ledger_view()
    assert view == {"mode": "budgeted", "error": "not_initialised"}
    assert not directory.exists()


def test_ledger_view_of_a_busy_mutex_does_not_wait(project_tmp: Path) -> None:
    budgeted(project_tmp, GIB).acquire((0,)).release()  # the ledger now exists
    descriptor = os.open(project_tmp / LEDGER_LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        assert os_file_locks.lock_file(descriptor)
        assert budgeted(project_tmp, GIB).ledger_view() == {"mode": "budgeted", "error": "busy"}
    finally:
        os_file_locks.unlock_file(descriptor)
        os.close(descriptor)
    assert "error" not in budgeted(project_tmp, GIB).ledger_view()


def test_ledger_view_of_an_unreadable_lease_directory_is_a_fixed_code(project_tmp: Path) -> None:
    """S1 fix round 1 (F8): a failing existence check is the fixed code, not an exception."""
    budgeted(project_tmp, GIB).acquire((0,)).release()
    real = Path.is_file

    def refused(self: Path) -> bool:
        if self.name == LEDGER_NAME:
            raise PermissionError("denied")
        return real(self)

    with patch.object(Path, "is_file", refused):
        view = budgeted(project_tmp, GIB).ledger_view()
    assert view == {"mode": "budgeted", "error": "unavailable"}


@pytest.mark.parametrize("remove", ["directory", "ledger"])
def test_ledger_view_does_not_recreate_what_is_removed_after_the_existence_check(
    project_tmp: Path, remove: str
) -> None:
    """S1 fix round 1 (F8): the check-then-read window creates and writes nothing."""
    import shutil

    directory = project_tmp / "raced"
    budgeted(directory, GIB).acquire((0,)).release()
    real = Path.is_file

    def racing(self: Path) -> bool:
        found = real(self)
        if self.name == LEDGER_NAME:
            if remove == "directory":
                shutil.rmtree(directory)
            else:
                self.unlink()
        return found

    with patch.object(Path, "is_file", racing):
        view = budgeted(directory, GIB).ledger_view()
    if remove == "directory":
        assert view == {"mode": "budgeted", "error": "unavailable"}
        assert not directory.exists()
    else:
        assert view == {"mode": "budgeted", "gpus": {}}
        assert not (directory / LEDGER_NAME).exists()


def test_ledger_view_writes_nothing_when_it_drops_a_dead_holder(project_tmp: Path) -> None:
    held = budgeted(project_tmp, 3 * GIB).acquire((0,))
    held.release()
    before = (project_tmp / LEDGER_NAME).read_bytes()
    files = sorted(path.name for path in project_tmp.iterdir())
    assert budgeted(project_tmp, GIB).ledger_view() == {"mode": "budgeted", "gpus": {}}
    # The dead entry and its holder file stay for the next admission to prune.
    assert (project_tmp / LEDGER_NAME).read_bytes() == before
    assert sorted(path.name for path in project_tmp.iterdir()) == files


def test_ledger_view_of_an_unreadable_ledger_leaks_no_detail(project_tmp: Path) -> None:
    project_tmp.mkdir(parents=True, exist_ok=True)
    (project_tmp / LEDGER_NAME).write_bytes(b"not json")
    view = budgeted(project_tmp, GIB).ledger_view()
    assert view == {"mode": "budgeted", "error": "unavailable"}


def _ledger(entries_: list[dict[str, Any]], **record: Any) -> dict[str, Any]:
    gpu = {"vram_total_bytes": TOTAL, "capacity_bytes": TOTAL, "entries": entries_}
    gpu.update(record)
    return {"protocol": LEDGER_PROTOCOL, "gpus": {"0": gpu}}


ENTRY = {"holder": "c" * 32, "label": "dino", "need_bytes": GIB}


@pytest.mark.parametrize(
    "document",
    [
        b"not json",
        b"\xff\xfe",
        json.dumps({"protocol": "gpu-lease/2", "gpus": {}}).encode(),
        json.dumps({"protocol": LEDGER_PROTOCOL}).encode(),
        json.dumps({"protocol": LEDGER_PROTOCOL, "gpus": [], "extra": 1}).encode(),
        json.dumps({"protocol": LEDGER_PROTOCOL, "gpus": {"00": {}}}).encode(),
        json.dumps({"protocol": LEDGER_PROTOCOL, "gpus": {"100": {}}}).encode(),
        json.dumps(_ledger([ENTRY], capacity_bytes=TOTAL + 1)).encode(),
        json.dumps(_ledger([ENTRY], vram_total_bytes=True)).encode(),
        json.dumps(_ledger([{**ENTRY, "need_bytes": 0}])).encode(),
        json.dumps(_ledger([{**ENTRY, "need_bytes": 1.5}])).encode(),
        json.dumps(_ledger([{**ENTRY, "holder": "C" * 32}])).encode(),
        json.dumps(_ledger([{**ENTRY, "label": "Bad Label"}])).encode(),
        json.dumps(_ledger([{**ENTRY, "pid": 4}])).encode(),
        json.dumps(_ledger([ENTRY, ENTRY])).encode(),
        b'{"protocol": "gpu-lease/3", "gpus": {"0": {"vram_total_bytes": NaN, '
        b'"capacity_bytes": 1, "entries": []}}}',
        b" " * (LEDGER_MAX_BYTES + 1),
    ],
    ids=lambda document: f"{len(document)}-bytes-{zlib.crc32(document):08x}",
)
def test_a_corrupt_or_foreign_ledger_refuses_and_is_never_reset(
    project_tmp: Path, document: bytes
) -> None:
    project_tmp.mkdir(parents=True, exist_ok=True)
    (project_tmp / LEDGER_NAME).write_bytes(document)
    with pytest.raises(LedgerError):
        try_admit(project_tmp, "dino", (0,), claim(GIB))
    with pytest.raises(GpuLedgerError):
        budgeted(project_tmp, GIB).acquire((0,))
    assert (project_tmp / LEDGER_NAME).read_bytes() == document


@pytest.mark.parametrize(
    "document",
    [
        json.dumps(_ledger([{**ENTRY, "label": [[]]}])).encode(),
        b"[" * 100_000 + b"]" * 100_000,
        b'{"a":' * 6 + b"0" + b"}" * 6,  # the gpu-lease/3 schema is five containers deep
    ],
    ids=["schema-shaped", "recursion-bomb", "just-over-the-ceiling"],
)
def test_a_ledger_nested_deeper_than_the_schema_is_refused_before_parsing(
    project_tmp: Path, document: bytes
) -> None:
    project_tmp.mkdir(parents=True, exist_ok=True)
    (project_tmp / LEDGER_NAME).write_bytes(document)
    with pytest.raises(LedgerError) as refused:
        read_ledger(project_tmp)
    assert isinstance(refused.value.__cause__, JsonDepthError)
    with pytest.raises(LedgerError):
        try_admit(project_tmp, "dino", (0,), claim(GIB))
    with pytest.raises(GpuLedgerError):
        budgeted(project_tmp, GIB).acquire((0,))
    assert (project_tmp / LEDGER_NAME).read_bytes() == document


def test_a_ledger_at_the_schema_depth_is_read(project_tmp: Path) -> None:
    project_tmp.mkdir(parents=True, exist_ok=True)
    (project_tmp / LEDGER_NAME).write_bytes(json.dumps(_ledger([ENTRY])).encode())
    assert read_ledger(project_tmp)[0].entries[0].holder == ENTRY["holder"]


def test_the_ledger_document_holds_no_process_identity(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A valid opaque token may contain the same digits as the process ID.
    token = f"{os.getpid():032d}"
    monkeypatch.setattr(
        gpu_ledger, "secrets", SimpleNamespace(token_hex=lambda nbytes: token[-2 * nbytes :])
    )
    lease = budgeted(project_tmp, GIB).acquire((0,))
    try:
        document = json.loads((project_tmp / LEDGER_NAME).read_text("ascii"))
        assert document == _ledger([{**ENTRY, "holder": token}])
        assert LEDGER_PROTOCOL == "gpu-lease/3"
    finally:
        lease.release()
    assert GPU_LEASE_PROTOCOL == "gpu-lease/4"


@pytest.mark.parametrize("refusable", [True, False])
def test_a_refused_replace_is_not_now_only_where_windows_refuses_it(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, refusable: bool
) -> None:
    # Windows refuses os.replace over a file a scanner holds open (sharing violation).
    def refuse(*_: Any) -> None:
        raise PermissionError("test-owned sharing violation")

    monkeypatch.setattr(gpu_ledger, "_REPLACE_MAY_BE_REFUSED", refusable)
    monkeypatch.setattr(gpu_ledger.os, "replace", refuse)
    if refusable:
        assert try_admit(project_tmp, "dino", (0,), claim(GIB)) is None
    else:
        with pytest.raises(PermissionError):
            try_admit(project_tmp, "dino", (0,), claim(GIB))
    monkeypatch.undo()
    # No staging file, holder file or phase lock was left behind.
    assert not list(project_tmp.glob("*.tmp"))
    assert not list(project_tmp.glob("holder-*.lock"))
    host_lease(project_tmp).acquire((0,)).release()


def test_only_windows_reads_a_refused_replace_as_not_now() -> None:
    # Both branches run above with the flag patched; the flag itself is bound to the platform.
    assert gpu_ledger._REPLACE_MAY_BE_REFUSED is (os.name == "nt")


# --- cleanup order: a dead holder's file outlives the ledger entry that lists it -----------


def kill(hold: gpu_ledger.BudgetedHold) -> None:
    """A killed holder: the OS drops its locks and nothing writes the ledger."""
    assert gpu_ledger.release_hold(hold, shared_with_child=True) == []


def refuse_replace_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Windows sharing violation on the next ``os.replace`` only."""
    real, calls = os.replace, []

    def refuse_first(source: Any, target: Any) -> None:
        calls.append(source)
        if len(calls) == 1:
            raise PermissionError("test-owned sharing violation")
        real(source, target)

    monkeypatch.setattr(gpu_ledger, "_REPLACE_MAY_BE_REFUSED", True)
    monkeypatch.setattr(gpu_ledger.os, "replace", refuse_first)


def dead_holder(directory: Path, need: int) -> str:
    hold = try_admit(directory, "dino", (0,), claim(need))
    assert hold is not None
    kill(hold)
    assert holder_path(directory, hold.holder).exists()
    return hold.holder


def test_a_refused_replace_after_a_prune_keeps_the_dead_holders_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dead = dead_holder(project_tmp, GIB)
    refuse_replace_once(monkeypatch)
    assert try_admit(project_tmp, "ocr", (0,), claim(GIB)) is None  # not now
    assert holder_path(project_tmp, dead).exists()  # the ledger on disk still lists it
    hold = try_admit(project_tmp, "ocr", (0,), claim(GIB))  # no LedgerError: retried and pruned
    assert hold is not None
    try:
        assert not holder_path(project_tmp, dead).exists()
        assert entries(project_tmp) == {0: [GIB]}
    finally:
        gpu_ledger.release_hold(hold, shared_with_child=False)


def test_a_capacity_refusal_commits_the_prune_before_deleting_the_dead_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = try_admit(project_tmp, "dino", (0,), claim(3 * GIB))
    assert live is not None
    dead = dead_holder(project_tmp, 2 * GIB)  # 3 + 2 GiB listed; the 2 GiB holder was killed
    try:
        refuse_replace_once(monkeypatch)
        assert try_admit(project_tmp, "ocr", (0,), claim(6 * GIB)) is None  # 3 + 6 > 8
        assert holder_path(project_tmp, dead).exists()
        assert try_admit(project_tmp, "ocr", (0,), claim(6 * GIB)) is None  # still full
        assert not holder_path(project_tmp, dead).exists()  # the prune committed this time
        assert entries(project_tmp) == {0: [3 * GIB]}
    finally:
        gpu_ledger.release_hold(live, shared_with_child=False)


def test_a_busy_phase_lock_commits_the_prune_before_deleting_the_dead_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dead = dead_holder(project_tmp, GIB)
    exclusive = host_lease(project_tmp).acquire((0,))
    try:
        refuse_replace_once(monkeypatch)
        assert try_admit(project_tmp, "ocr", (0,), claim(GIB)) is None  # phase lock busy
        assert holder_path(project_tmp, dead).exists()
        assert try_admit(project_tmp, "ocr", (0,), claim(GIB)) is None
        assert not holder_path(project_tmp, dead).exists()
        assert entries(project_tmp) == {}
    finally:
        exclusive.release()
    budgeted(project_tmp, GIB).acquire((0,)).release()


def test_a_refused_snapshot_write_keeps_the_dead_holders_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dead = dead_holder(project_tmp, GIB)
    refuse_replace_once(monkeypatch)
    assert snapshot_ledger(project_tmp) is None
    assert holder_path(project_tmp, dead).exists()
    assert snapshot_ledger(project_tmp) == {}
    assert not holder_path(project_tmp, dead).exists()


def interrupt_after_write(monkeypatch: pytest.MonkeyPatch, *, corrupt: bool = False) -> None:
    real = gpu_ledger._write

    def write_then_interrupt(directory: Path, records: Any) -> bool:
        if corrupt:
            (directory / LEDGER_NAME).write_bytes(b"not json")
        else:
            real(directory, records)
        raise KeyboardInterrupt

    monkeypatch.setattr(gpu_ledger, "_write", write_then_interrupt)


def test_an_interrupt_after_the_ledger_write_keeps_the_listed_holders_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    interrupt_after_write(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        try_admit(project_tmp, "dino", (0,), claim(GIB))
    monkeypatch.undo()
    (listed,) = read_ledger(project_tmp)[0].entries
    assert holder_path(project_tmp, listed.holder).exists()  # the committed entry has its file
    hold = try_admit(project_tmp, "dino", (0,), claim(GIB))  # the released entry is dead: pruned
    assert hold is not None
    try:
        assert not holder_path(project_tmp, listed.holder).exists()
        assert entries(project_tmp) == {0: [GIB]}
    finally:
        gpu_ledger.release_hold(hold, shared_with_child=False)


def test_an_interrupt_before_the_ledger_write_removes_the_unlisted_holders_file(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(*_: Any) -> bool:
        raise KeyboardInterrupt

    monkeypatch.setattr(gpu_ledger, "_write", interrupt)
    with pytest.raises(KeyboardInterrupt):
        try_admit(project_tmp, "dino", (0,), claim(GIB))
    assert not list(project_tmp.glob("holder-*.lock"))
    assert not (project_tmp / LEDGER_NAME).exists()


def test_an_unreadable_ledger_after_a_failed_write_proves_nothing_so_the_file_stays(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    interrupt_after_write(monkeypatch, corrupt=True)
    with pytest.raises(KeyboardInterrupt):
        try_admit(project_tmp, "dino", (0,), claim(GIB))
    assert len(list(project_tmp.glob("holder-*.lock"))) == 1


def test_an_unexpected_lock_error_keeps_the_entry_live_and_the_admission_waits(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = try_admit(project_tmp, "dino", (0,), claim(5 * GIB))
    assert held is not None
    real = gpu_ledger.lock_file
    path = holder_path(project_tmp, held.holder)

    def failing(descriptor: int, *, shared: bool = False) -> bool:
        if gpu_ledger.same_file(descriptor, path):
            raise OSError(errno.EBADF, "test-owned lock error")
        return real(descriptor, shared=shared)

    monkeypatch.setattr(gpu_ledger, "lock_file", failing)
    try:
        # The probe proves nothing, so the entry counts as live: 5 + 4 GiB does not fit 8.
        assert try_admit(project_tmp, "ocr", (0,), claim(4 * GIB)) is None
        with pytest.raises(GpuLeaseTimeoutError):
            budgeted(project_tmp, 4 * GIB).acquire((0,))
        assert read_ledger(project_tmp)[0].entries[0].holder == held.holder
        assert path.exists()
    finally:
        monkeypatch.undo()
        gpu_ledger.release_hold(held, shared_with_child=False)


def test_inheritable_descriptors_include_the_holder_lock_on_linux_only(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lease = budgeted(project_tmp, GIB).acquire((0,))
    try:
        monkeypatch.setattr(lease_module, "sys", SimpleNamespace(platform="win32"))
        assert lease.inheritable_descriptors() == ()
        monkeypatch.setattr(lease_module, "sys", SimpleNamespace(platform="linux"))
        shared = lease.inheritable_descriptors()
        assert len(shared) == 2  # the GPU 0 phase lock and the holder lock
    finally:
        monkeypatch.undo()
        lease.release()  # shared: close only; this process holds no other copy
    # Closing drops the locks (Windows: "depending on system resources"; bounded wait).
    budgeted(project_tmp, GIB, timeout=5.0).acquire((0,)).release()


def test_no_lock_module_probes_process_ids() -> None:
    # U4: liveness is the holder lock only; never a PID probe, a process handle or psutil.
    forbidden = {"kill", "OpenProcess", "getpgid", "waitpid", "pidfd_open", "psutil"}
    for name in ("gpu_lease.py", "gpu_ledger.py", "os_file_locks.py", "local_filesystem.py"):
        tree = ast.parse((SRC / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            used = (
                node.attr
                if isinstance(node, ast.Attribute)
                else node.id
                if isinstance(node, ast.Name)
                else None
            )
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = {alias.name.split(".")[0] for alias in node.names}
                module = getattr(node, "module", None)
                assert "psutil" not in names | {module}, (name, node.lineno)
            assert used not in forbidden, (name, node.lineno, used)
        assert "pid" not in gpu_ledger.LedgerEntry.__slots__


# --- property: the ledger equals a brute-force oracle --------------------------------------

_operation = st.one_of(
    st.tuples(
        st.just("admit"),
        st.frozensets(st.integers(0, 2), min_size=1, max_size=3),
        st.integers(1, 10),
    ),
    st.tuples(st.just("release"), st.integers(0, 7), st.just(0)),
)


@settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(capacity=st.integers(1, 12), operations=st.lists(_operation, max_size=12))
def test_admission_matches_a_brute_force_oracle(
    project_tmp: Path, capacity: int, operations: list[tuple[str, Any, int]]
) -> None:
    # Oracle: a hold is admitted iff, on every requested GPU, the live needs plus its own fit
    # the capacity; a release frees exactly that hold's bytes on its GPUs.
    directory = project_tmp / uuid.uuid4().hex
    capacities = {gpu: GpuCapacity(12, capacity) for gpu in range(3)}
    live: list[tuple[Any, frozenset[int], int]] = []
    try:
        for operation, argument, need in operations:
            if operation == "release":
                if live:
                    hold, _, _ = live.pop(argument % len(live))
                    assert gpu_ledger.release_hold(hold, shared_with_child=False) == []
                continue
            gpus = argument
            used = {g: sum(n for _, held, n in live if g in held) for g in gpus}
            expected = all(used[g] + need <= capacity for g in gpus)
            if need > capacity:
                with pytest.raises(ValueError):
                    BudgetedClaim(dict.fromkeys(gpus, need), {g: capacities[g] for g in gpus})
                continue
            request = BudgetedClaim(dict.fromkeys(gpus, need), {g: capacities[g] for g in gpus})
            hold = try_admit(directory, "dino", tuple(sorted(gpus)), request)
            assert (hold is not None) == expected, (used, need, capacity)
            if hold is not None:
                live.append((hold, gpus, need))
            recorded = snapshot_ledger(directory)
            assert recorded is not None
            for gpu in range(3):
                want = sorted(n for _, held, n in live if gpu in held)
                got = sorted(
                    e.need_bytes for e in recorded.get(gpu, SimpleNamespace(entries=[])).entries
                )
                assert got == want
    finally:
        for hold, _, _ in live:
            gpu_ledger.release_hold(hold, shared_with_child=False)


# --- property: every ledger entry on disk has its holder file ------------------------------

_fault_operation = st.one_of(
    st.tuples(
        st.just("admit"),
        st.frozensets(st.integers(0, 1), min_size=1, max_size=2),
        st.integers(1, 6),
        st.booleans(),
    ),
    st.tuples(st.just("release"), st.integers(0, 7), st.just(0), st.just(False)),
    st.tuples(st.just("kill"), st.integers(0, 7), st.just(0), st.just(False)),
    st.tuples(st.just("snapshot"), st.just(frozenset[int]()), st.just(0), st.booleans()),
)


@contextmanager
def replace_refused(refused: bool) -> Iterator[None]:
    if not refused:
        yield
        return
    with (
        patch.object(gpu_ledger, "_REPLACE_MAY_BE_REFUSED", True),
        patch.object(gpu_ledger.os, "replace", side_effect=PermissionError("sharing violation")),
    ):
        yield


def _every_entry_has_its_holder_file(directory: Path) -> None:
    for record in read_ledger(directory).values():
        for entry in record.entries:
            assert holder_path(directory, entry.holder).exists(), entry


@settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(operations=st.lists(_fault_operation, max_size=14))
def test_every_ledger_entry_keeps_its_holder_file_whatever_replace_is_refused(
    project_tmp: Path, operations: list[tuple[str, Any, int, bool]]
) -> None:
    # Steps: admit, release, kill (descriptors closed, no write) and a replace the OS refuses.
    # A dead holder's file may only go in the same committed write that drops its entry.
    directory = project_tmp / uuid.uuid4().hex
    capacities = {gpu: GpuCapacity(6, 6) for gpu in range(2)}
    live: list[gpu_ledger.BudgetedHold] = []
    try:
        for operation, argument, need, refused in operations:
            with replace_refused(refused):
                if operation == "admit":
                    request = BudgetedClaim(
                        dict.fromkeys(argument, need), {g: capacities[g] for g in argument}
                    )
                    admitted = try_admit(directory, "dino", tuple(sorted(argument)), request)
                    if admitted is not None:
                        assert not refused  # a refused replace never grants
                        live.append(admitted)
                elif operation == "snapshot":
                    assert snapshot_ledger(directory) is not None or refused
                elif live:
                    closing = live.pop(argument % len(live))
                    killed = operation == "kill"
                    assert gpu_ledger.release_hold(closing, shared_with_child=killed) == []
            _every_entry_has_its_holder_file(directory)
        for hold in live:
            gpu_ledger.release_hold(hold, shared_with_child=False)
        live.clear()
        # No lockout: with every holder gone, the next unrefused admission takes the full GPUs.
        full = BudgetedClaim({0: 6, 1: 6}, capacities)
        final = try_admit(directory, "dino", (0, 1), full)
        assert final is not None
        live.append(final)
        _every_entry_has_its_holder_file(directory)
    finally:
        for hold in live:
            gpu_ledger.release_hold(hold, shared_with_child=False)


# --- real processes ---------------------------------------------------------------------------


class Holder:
    """One ``ledger_holder.py`` process; always killed and reaped by :func:`holders`."""

    def __init__(self, directory: Path, mode: str, specs: list[str], timeout: float) -> None:
        environment = {
            **os.environ,
            "PYTHONPATH": str(ROOT / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        }
        self.process = subprocess.Popen(
            [sys.executable, "-B", str(HOLDER), str(directory), mode, "svc", str(timeout), *specs],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env=environment,
            cwd=ROOT,
        )
        self._lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self.grandchild: int | None = None

    def _pump(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self._lines.put(line)

    def state(self, seconds: float = 30.0) -> dict[str, Any]:
        value: dict[str, Any] = json.loads(self._lines.get(timeout=seconds))
        return value

    def send(self, command: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()

    def kill(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=30)


@contextmanager
def holders() -> Iterator[list[Holder]]:
    started: list[Holder] = []
    try:
        yield started
    finally:
        for holder in started:
            holder.kill()
            if holder.grandchild is not None:
                _kill_pid(holder.grandchild)
            for stream in (holder.process.stdin, holder.process.stdout):
                if stream is not None:
                    stream.close()


def _kill_pid(pid: int) -> None:
    # Only the recorded pid of a grandchild this test started (Linux inherit test).
    import signal

    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return


def spawn(
    started: list[Holder], directory: Path, mode: str, *specs: str, timeout: float = 0.5
) -> Holder:
    holder = Holder(directory, mode, list(specs), timeout)
    started.append(holder)
    return holder


def spec(need: int, capacity: int = TOTAL, gpu: int = 0) -> str:
    return f"{gpu}:{need}:{TOTAL}:{capacity}"


def test_processes_co_reside_overflow_waits_and_a_killed_holder_is_reclaimed(
    project_tmp: Path,
) -> None:
    with holders() as started:
        first = spawn(started, project_tmp, "budgeted", spec(3 * GIB))
        assert first.state() == {"state": "held"}
        second = spawn(started, project_tmp, "budgeted", spec(5 * GIB))
        assert second.state() == {"state": "held"}  # 3 + 5 == 8: equality fits
        over = spawn(started, project_tmp, "budgeted", spec(1))
        assert over.state() == {"state": "timeout"}  # one byte over; live holders kept
        assert sorted(entries(project_tmp)[0]) == [3 * GIB, 5 * GIB]
        second.kill()  # the OS drops its holder lock; no PID is consulted
        # Windows drops a dead process's locks "depending on system resources": wait, bounded.
        reclaimed = spawn(started, project_tmp, "budgeted", spec(5 * GIB), timeout=5.0)
        assert reclaimed.state() == {"state": "held"}
        assert sorted(entries(project_tmp)[0]) == [3 * GIB, 5 * GIB]
        first.send("release")
        assert first.state() == {"state": "released"}
        assert entries(project_tmp) == {0: [5 * GIB]}  # pruned, though the process lives


def test_processes_budgeted_and_exclusive_peers_exclude_each_other(project_tmp: Path) -> None:
    with holders() as started:
        exclusive = spawn(started, project_tmp, "host_lease", spec(GIB))
        assert exclusive.state() == {"state": "held"}
        assert spawn(started, project_tmp, "budgeted", spec(GIB)).state() == {"state": "timeout"}
        exclusive.kill()
        shared = spawn(started, project_tmp, "budgeted", spec(GIB), timeout=5.0)
        assert shared.state() == {"state": "held"}
        assert spawn(started, project_tmp, "host_lease", spec(GIB)).state() == {"state": "timeout"}
        assert spawn(started, project_tmp, "dedicated", spec(GIB)).state() == {"state": "conflict"}
        shared.kill()
        assert spawn(started, project_tmp, "host_lease", spec(GIB), timeout=5.0).state() == {
            "state": "held"
        }


def test_processes_see_a_total_mismatch_as_a_ledger_error(project_tmp: Path) -> None:
    with holders() as started:
        assert spawn(started, project_tmp, "budgeted", spec(GIB)).state() == {"state": "held"}
        other = spawn(started, project_tmp, "budgeted", spec(GIB, capacity=TOTAL - GIB))
        assert other.state() == {"state": "ledger_error"}


@pytest.mark.skipif(
    sys.platform != "linux",
    reason="Linux flock inheritance; locally not_run (paired: "
    "test_inheritable_descriptors_include_the_holder_lock_on_linux_only)",
)
def test_an_inheriting_guardian_keeps_the_entry_live(project_tmp: Path) -> None:
    with holders() as started:
        holder = spawn(started, project_tmp, "budgeted", spec(6 * GIB))
        assert holder.state() == {"state": "held"}
        holder.send("inherit")
        inherited = holder.state()
        assert inherited["state"] == "inherited"
        holder.grandchild = int(inherited["pid"])
        holder.kill()
        # The guardian still holds the descriptors: the bytes stay counted.
        assert spawn(started, project_tmp, "budgeted", spec(3 * GIB)).state() == {
            "state": "timeout"
        }
        _kill_pid(holder.grandchild)
        assert spawn(started, project_tmp, "budgeted", spec(3 * GIB), timeout=5.0).state() == {
            "state": "held"
        }
