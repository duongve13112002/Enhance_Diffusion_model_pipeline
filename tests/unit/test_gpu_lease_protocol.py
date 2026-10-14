"""Lease protocol gpu-lease/2: waiter markers and protocol files (R3 POLICY (b), decision 320)."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.gpu_lease import (
    GPU_LEASE_PROTOCOL,
    GpuLeaseManager,
    GpuLeasePolicy,
    GpuLeaseTimeoutError,
    SlotGpuLeases,
)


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
    stale = project_tmp / "gpu-0.want-editor-999999"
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
    assert (project_tmp / "protocol-editor").read_text(
        encoding="ascii"
    ) == GPU_LEASE_PROTOCOL + "\n"
    assert holder.missing_protocol(["editor", "vlm"]) == ("vlm",)
    (project_tmp / "protocol-vlm").write_text("gpu-lease/1\n", encoding="ascii")
    assert holder.missing_protocol(["editor", "vlm"]) == ("vlm",)
    assert not [p for p in os.listdir(project_tmp) if p.endswith(".tmp")]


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
        f"gpu-0.want-editor-{os.getpid()}"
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
    assert peer._markers[0][0] is None
    peer._marker_exit((0,))
    assert peer._markers == {}


def test_a_stopped_service_retracts_its_protocol_declaration(project_tmp: Path) -> None:
    editor = manager(project_tmp, "editor")
    holder = manager(project_tmp, "sam3")
    editor.publish_protocol()
    assert holder.missing_protocol(["editor"]) == ()
    editor.retract_protocol()
    assert holder.missing_protocol(["editor"]) == ("editor",)
    editor.retract_protocol()
    # A declaration in another protocol version is left alone.
    (project_tmp / "protocol-vlm").write_text("gpu-lease/1\n", encoding="ascii")
    manager(project_tmp, "vlm").retract_protocol()
    assert (project_tmp / "protocol-vlm").exists()
