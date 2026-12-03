"""Lease signaling: OS-locked waiter markers and owner-bound declarations (decision 320)."""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from multiprocessing import get_context
from multiprocessing.connection import Connection
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.gpu_lease import (
    GPU_LEASE_PROTOCOL,
    WARM_REFUSED_LEGACY_DECLARATION,
    ExecutionGpuLeases,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
    LeasePeerProtocols,
    SlotGpuLeases,
)
from image_correction.os_file_locks import lock_file


def manager(directory: Path, label: str, timeout: float = 5.0) -> GpuLeaseManager:
    return GpuLeaseManager(GpuLeasePolicy("host_lease", directory, timeout, label=label))


def _wait_until(predicate: object, seconds: float = 5.0) -> None:
    assert callable(predicate)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached")


class _Waiter:
    """Run one blocking acquire on a thread; a labelled double of a competing service."""

    def __init__(self, waiting: GpuLeaseManager, gpu: int) -> None:
        self.error: BaseException | None = None
        self.lease_ready = threading.Event()
        self._manager = waiting
        self._thread = threading.Thread(target=self._run, args=(gpu,), daemon=True)
        self._thread.start()

    def _run(self, gpu: int) -> None:
        try:
            lease = self._manager.acquire((gpu,))
            self.lease_ready.set()
            lease.release()
        except BaseException as error:
            self.error = error

    def join(self) -> None:
        self._thread.join(timeout=10)
        assert not self._thread.is_alive()


def test_a_live_waiter_is_reported_to_the_holder_and_its_marker_is_deleted(
    project_tmp: Path,
) -> None:
    holder = manager(project_tmp, "sam3")
    peer = manager(project_tmp, "editor", timeout=0.4)
    lease = holder.acquire((0,))
    assert holder.waiting_peers((0,)) == ()
    waiter = _Waiter(peer, 0)
    _wait_until(lambda: holder.waiting_peers((0,)) == ("editor",))
    waiter.join()
    assert isinstance(waiter.error, GpuLeaseTimeoutError)
    assert holder.waiting_peers((0,)) == ()
    assert [p.name for p in project_tmp.iterdir() if ".want-" in p.name] == []
    lease.release()


def test_a_marker_for_another_gpu_is_not_contention(project_tmp: Path) -> None:
    holder = manager(project_tmp, "sam3")
    peer = manager(project_tmp, "editor", timeout=0.4)
    lease = holder.acquire((0,))
    peer_lease = peer.acquire((1,))
    other = _Waiter(manager(project_tmp, "vlm", timeout=0.4), 1)
    _wait_until(lambda: holder.waiting_peers((1,)) == ("vlm",))
    assert holder.waiting_peers((0,)) == ()
    other.join()
    peer_lease.release()
    lease.release()


def test_stale_marker_of_a_dead_waiter_is_ignored_and_removed(project_tmp: Path) -> None:
    holder = manager(project_tmp, "sam3")
    stale = manager(project_tmp, "editor")._marker_path(0)
    stale.write_bytes(b"")
    lease = holder.acquire((0,))
    assert holder.waiting_peers((0,)) == ()
    assert not stale.exists()
    lease.release()


def test_own_marker_is_never_contention(project_tmp: Path) -> None:
    solo = manager(project_tmp, "sam3", timeout=0.3)
    other = manager(project_tmp, "editor")
    held = other.acquire((0,))
    waiter = _Waiter(solo, 0)
    _wait_until(lambda: other.waiting_peers((0,)) == ("sam3",))
    assert solo.waiting_peers((0,)) == ()
    waiter.join()
    held.release()


def test_two_waiters_of_one_label_share_one_marker_and_the_last_removes_it(
    project_tmp: Path,
) -> None:
    holder = manager(project_tmp, "sam3")
    peer = manager(project_tmp, "editor", timeout=1.0)
    lease = holder.acquire((0,))
    first, second = _Waiter(peer, 0), _Waiter(peer, 0)
    _wait_until(lambda: holder.waiting_peers((0,)) == ("editor",))
    lease.release()
    first.join()
    second.join()
    assert first.error is None and second.error is None
    assert [p.name for p in project_tmp.iterdir() if ".want-" in p.name] == []


def test_slot_leases_report_waiters_by_slot(project_tmp: Path) -> None:
    holder = manager(project_tmp, "sam3")
    slots = SlotGpuLeases(holder, {0: (0,), 1: (1,)})
    lease = slots.acquire(0)
    waiter = _Waiter(manager(project_tmp, "editor", timeout=0.4), 0)
    _wait_until(lambda: slots.waiting_peers(0) == ("editor",))
    assert slots.waiting_peers(1) == ()
    waiter.join()
    lease.release()


def test_protocol_publication_and_missing_peers(project_tmp: Path) -> None:
    holder = manager(project_tmp, "sam3")
    editor = manager(project_tmp, "editor")
    editor.publish_protocol()
    try:
        assert len(tuple(project_tmp.glob("protocol-v4-editor.*"))) == 1
        assert holder.missing_protocol(["editor", "vlm"]) == ("vlm",)
        (project_tmp / "protocol-vlm").write_text("gpu-lease/2\n", encoding="ascii")
        assert holder.missing_protocol(["editor", "vlm"]) == ("vlm",)
        assert not [p for p in os.listdir(project_tmp) if p.endswith(".tmp")]
    finally:
        editor.retract_protocol()


@pytest.mark.parametrize("held", [False, True])
def test_legacy_declaration_refuses_warmth_and_preserves_both_names(
    project_tmp: Path, held: bool
) -> None:
    holder = manager(project_tmp, "sam3")
    peer = GpuLeaseManager(
        GpuLeasePolicy("host_lease", project_tmp, 2.0, label="editor"),
        participant="a" * 64,
    )
    required = LeasePeerProtocols((peer.participant,), ("editor",))
    shared = ExecutionGpuLeases(holder, (0,), required)
    legacy = project_tmp / "protocol-editor"
    peer.publish_protocol()
    try:
        (current,) = project_tmp.glob("protocol-v4-*")
        assert shared.peers_ready()
        legacy.write_bytes(b"gpu-lease/2\n")
        with legacy.open("r+b") as handle:
            if held:
                assert lock_file(handle.fileno())
            assert not shared.peers_ready(), "legacy declaration did not refuse warmth"
            assert (
                holder.warm_protocol_refusal(
                    required.participants, legacy_labels=required.legacy_labels
                )
                == WARM_REFUSED_LEGACY_DECLARATION
            )
            assert legacy.exists() and current.exists()
        assert legacy.read_bytes() == b"gpu-lease/2\n"
    finally:
        peer.retract_protocol()
    assert legacy.read_bytes() == b"gpu-lease/2\n"


@pytest.mark.parametrize("record", [b"", b"\0gpu-lease/4", b"not a declaration"])
def test_unlocked_torn_declaration_is_reclaimed_beside_a_live_peer(
    project_tmp: Path, record: bytes
) -> None:
    holder = manager(project_tmp, "sam3")
    peer = manager(project_tmp, "editor")
    stale = project_tmp / ("protocol-v4-editor." + "e" * 32)
    stale.write_bytes(record)
    peer.publish_protocol()
    try:
        assert holder.missing_protocol(("editor",)) == (), (
            "a dead torn declaration hid a live replacement"
        )
        assert not stale.exists()
    finally:
        peer.retract_protocol()


def test_locked_torn_declaration_stays_fail_closed(project_tmp: Path) -> None:
    holder = manager(project_tmp, "sam3")
    peer = manager(project_tmp, "editor")
    torn = project_tmp / ("protocol-v4-editor." + "e" * 32)
    peer.publish_protocol()
    try:
        with torn.open("x+b") as handle:
            handle.write(b"\0gpu-lease")
            handle.flush()
            assert lock_file(handle.fileno())
            assert holder.missing_protocol(("editor",)) == ("editor",)
            assert torn.exists(), "the scan removed a locked declaration"
        assert holder.missing_protocol(("editor",)) == ()
        assert not torn.exists()
    finally:
        peer.retract_protocol()


@given(label=st.text(max_size=12))
def test_a_label_outside_the_grammar_is_never_read_as_a_path(label: str) -> None:
    probe = GpuLeaseManager(GpuLeasePolicy("host_lease", Path("."), 1.0))
    # Invariant: an unpublishable label is always reported missing, never opened.
    try:
        GpuLeasePolicy("host_lease", Path("."), 1.0, label=label)
    except ValueError:
        assert probe.missing_protocol([label]) == (label,)


@pytest.mark.parametrize("label", ["", "A", "x/y", "x y", "-x", "x" * 65, "a\x00b"])
def test_invalid_labels_are_refused(label: str) -> None:
    with pytest.raises(ValueError, match="label"):
        GpuLeasePolicy("host_lease", Path("."), 1.0, label=label)


def test_concurrent_marker_entries_of_one_label_share_one_locked_marker(
    project_tmp: Path,
) -> None:
    peer = manager(project_tmp, "editor")
    count = 8
    barrier = threading.Barrier(count)

    def enter() -> None:
        barrier.wait(timeout=10)
        peer._marker_enter((0,))

    threads = [threading.Thread(target=enter) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    holder = manager(project_tmp, "sam3")
    assert [p.name for p in project_tmp.iterdir() if ".want-" in p.name] == [
        peer._marker_path(0).name
    ]
    assert peer._markers[0][1] == count and peer._markers[0][0] is not None
    # The single entry holds the OS lock: a live waiter, not a stale marker.
    assert holder.waiting_peers((0,)) == ("editor",)
    for _ in range(count):
        peer._marker_exit((0,))
    assert [p.name for p in project_tmp.iterdir() if ".want-" in p.name] == []
    assert peer._markers == {}


def _fast_manager(directory: Path, label: str) -> GpuLeaseManager:
    return GpuLeaseManager(
        GpuLeasePolicy("host_lease", directory, 5.0, label=label), sleep=lambda _seconds: None
    )


def test_a_marker_whose_name_stopped_reaching_the_locked_file_is_created_again(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review F3: lock-then-verify; a holder probe may unlink the marker before it is locked."""

    import image_correction.gpu_lease as lease_module

    peer = _fast_manager(project_tmp, "editor")
    locks: list[int] = []
    real_lock, real_same = lease_module._lock_file, lease_module._same_file

    def counting_lock(descriptor: int) -> bool:
        locks.append(descriptor)
        return real_lock(descriptor)

    verdicts = iter([False])
    monkeypatch.setattr(lease_module, "_lock_file", counting_lock)
    monkeypatch.setattr(
        lease_module,
        "_same_file",
        lambda descriptor, path: next(verdicts, True) and real_same(descriptor, path),
    )
    peer._marker_enter((0,))
    holder = manager(project_tmp, "sam3")
    assert len(locks) == 2
    assert holder.waiting_peers((0,)) == ("editor",)
    peer._marker_exit((0,))


def test_a_holder_probe_between_create_and_lock_never_hides_the_waiter(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review F3 (Linux race): the holder scans after create and before the waiter lock."""

    import image_correction.gpu_lease as lease_module

    holder = manager(project_tmp, "sam3")
    peer = _fast_manager(project_tmp, "editor")
    real_lock = lease_module._lock_file
    scans: list[tuple[str, ...]] = []

    def scan_then_lock(descriptor: int) -> bool:
        if not scans:
            scans.append(())
            scans[0] = holder.waiting_peers((0,))
        return real_lock(descriptor)

    monkeypatch.setattr(lease_module, "_lock_file", scan_then_lock)
    peer._marker_enter((0,))
    assert scans == [()]
    assert holder.waiting_peers((0,)) == ("editor",)
    peer._marker_exit((0,))


def test_a_marker_that_stays_unlockable_leaves_the_waiter_unannounced_after_bounded_tries(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.gpu_lease as lease_module

    peer = _fast_manager(project_tmp, "editor")
    tries: list[int] = []

    def busy(descriptor: int) -> bool:
        tries.append(descriptor)
        return False

    monkeypatch.setattr(lease_module, "_lock_file", busy)
    peer._marker_enter((0,))
    assert len(tries) == lease_module._MARKER_ATTEMPTS
    assert peer._markers == {}
    peer._marker_exit((0,))
    assert peer._markers == {}


def test_a_stopped_service_retracts_its_protocol_declaration(project_tmp: Path) -> None:
    editor = manager(project_tmp, "editor")
    holder = manager(project_tmp, "sam3")
    try:
        editor.publish_protocol()
        assert holder.missing_protocol(["editor"]) == ()
    finally:
        editor.retract_protocol()
    editor.retract_protocol()
    assert holder.missing_protocol(["editor"]) == ("editor",)
    # A declaration in another protocol version is left alone.
    (project_tmp / "protocol-vlm").write_text("gpu-lease/1\n", encoding="ascii")
    manager(project_tmp, "vlm").retract_protocol()
    assert (project_tmp / "protocol-vlm").exists()


def test_marker_enrollment_recovers_after_a_transient_open_failure(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder = manager(project_tmp, "sam3")
    lease = holder.acquire((0,))
    observed: list[tuple[str, ...]] = []

    def advance(_seconds: float) -> None:
        observed.append(holder.waiting_peers((0,)))
        if len(observed) == 3:
            lease.release()

    peer = GpuLeaseManager(
        GpuLeasePolicy("host_lease", project_tmp, 5.0, label="editor"), sleep=advance
    )
    open_marker = peer._open_locked_marker
    attempts = iter([False])
    monkeypatch.setattr(
        peer,
        "_open_locked_marker",
        lambda path: open_marker(path) if next(attempts, True) else None,
    )
    try:
        with peer.acquire((0,)):
            assert ("editor",) in observed, (
                "failed enrollment prevented the waiter from announcing on later polls"
            )
        assert holder.waiting_peers((0,)) == ()
    finally:
        lease.release()


def test_an_old_publisher_cannot_retract_its_replacement(project_tmp: Path) -> None:
    old = manager(project_tmp, "editor")
    replacement = manager(project_tmp, "editor")
    viewer = manager(project_tmp, "sam3")
    old.publish_protocol()
    replacement.publish_protocol()
    try:
        assert viewer.missing_protocol(["editor"]) == ("editor",), (
            "ambiguous live owners enabled warmth"
        )
        old.retract_protocol()
        assert viewer.missing_protocol(["editor"]) == (), (
            "old publisher removed the live replacement declaration"
        )
    finally:
        old.retract_protocol()
        replacement.retract_protocol()


def test_an_unlocked_declaration_can_never_satisfy_a_live_peer(project_tmp: Path) -> None:
    viewer = manager(project_tmp, "sam3")
    stale = project_tmp / ("protocol-v4-editor." + "a" * 32)
    stale.write_bytes(f"\0{GPU_LEASE_PROTOCOL} {stale.name}\n".encode())
    assert viewer.missing_protocol(["editor"]) == ("editor",), (
        "an unlocked declaration enabled warmth"
    )
    assert not stale.exists()


def test_an_owner_cannot_erase_a_second_managers_waiter_marker(project_tmp: Path) -> None:
    holder = manager(project_tmp, "sam3")
    first, second = manager(project_tmp, "editor"), manager(project_tmp, "editor")
    first._marker_enter((0,))
    second._marker_enter((0,))
    try:
        first._marker_exit((0,))
        assert holder.waiting_peers((0,)) == ("editor",)
    finally:
        second._marker_exit((0,))
    assert holder.waiting_peers((0,)) == ()


@pytest.mark.asyncio
async def test_cancel_joins_an_off_loop_marker_enrollment(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, peer = manager(project_tmp, "sam3"), manager(project_tmp, "editor")
    entered = asyncio.Event()
    unblock = threading.Event()
    loop = asyncio.get_running_loop()
    enter = peer._open_locked_marker

    def block(path: Path) -> int | None:
        loop.call_soon_threadsafe(entered.set)
        assert unblock.wait(5)
        return enter(path)

    monkeypatch.setattr(peer, "_open_locked_marker", block)
    with holder.acquire((0,)):
        waiting = asyncio.create_task(peer.acquire_async((0,)))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            waiting.cancel()
            await asyncio.sleep(0)
            assert not waiting.done(), "cancellation abandoned owned marker I/O"
        finally:
            unblock.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(waiting, 5)
        assert not peer._markers and holder.waiting_peers((0,)) == ()


def _try_scanned_inode(marker: Path, control: Connection) -> None:
    import faulthandler

    from image_correction import os_file_locks

    faulthandler.enable()
    descriptor = os.open(marker, os.O_RDWR)
    try:
        control.send("opened")
        assert control.poll(10) and control.recv() == "lock"
        locked = os_file_locks.lock_file(descriptor)
        try:
            control.send(locked and os_file_locks.same_file(descriptor, marker))
            assert control.poll(10) and control.recv() == "finish"
        finally:
            if locked:
                os_file_locks.unlock_file(descriptor)
    finally:
        os.close(descriptor)
        control.close()


@pytest.mark.serial_lifecycle
@pytest.mark.skipif(sys.platform != "linux", reason="uses a native Linux flock/unlink interleaving")
def test_linux_scan_cannot_unlink_an_inode_a_waiter_has_just_claimed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import gpu_lease as lease_module

    scanner = manager(project_tmp, "sam3")
    marker = manager(project_tmp, "editor")._marker_path(0)
    marker.parent.mkdir(exist_ok=True)
    marker.touch()
    identity = marker.stat().st_ino
    context = get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_try_scanned_inode, args=(marker, child))
    process.start()
    child.close()
    real_unlock = lease_module._unlock_file
    claimed: list[bool] = []

    def after_unlock(descriptor: int) -> None:
        real_unlock(descriptor)
        if os.fstat(descriptor).st_ino == identity:
            parent.send("lock")
            assert parent.poll(10), "linux waiter did not answer the scanner barrier"
            claimed.append(parent.recv())

    try:
        assert parent.poll(10) and parent.recv() == "opened"
        monkeypatch.setattr(lease_module, "_unlock_file", after_unlock)
        assert scanner.waiting_peers((0,)) == ()
        assert claimed == [False], "waiter claimed the old inode before the scanner unlinked it"
    finally:
        if process.is_alive():
            parent.send("finish")
        parent.close()
        process.join(10)
        if process.is_alive():
            process.terminate()
            process.join(10)
    assert process.exitcode == 0
