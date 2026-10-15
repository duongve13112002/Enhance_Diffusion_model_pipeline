"""Lock-directory locality (B2): lease, ledger and store directories, on every platform.

The Linux and Windows branches run on both hosts with test-owned mount tables and drive-type
lookups (doubles of the OS facts, never of the rule); the real-host checks are paired below.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from image_correction import gpu_lease, local_filesystem, store_instance
from image_correction.gpu_lease import (
    GpuLeaseManager,
    GpuLeasePolicy,
    gpu_lease_manager_from_settings,
)
from image_correction.gpu_ledger import BudgetedClaim, GpuCapacity
from image_correction.local_filesystem import (
    LOCAL_LINUX_FILESYSTEMS,
    LocalFilesystemError,
    mount_filesystem_type,
    require_local_linux_mount,
    require_local_windows_volume,
)
from image_correction.paths import ProjectPaths
from image_correction.store_instance import StoreLocalityError
from tests.config_factories import host_lease_sharing

ROOT = Path(__file__).resolve().parents[2]
# Independent oracle: network, cluster, FUSE, virtual and unknown filesystem types (the
# pre-B2 denylist plus the review S4 F3 forms). None may hold a lock directory.
REMOTE_TYPES = (
    "9p",
    "afs",
    "beegfs",
    "ceph",
    "cifs",
    "fuse",
    "fuse.ceph-fuse",
    "fuse.gcsfuse",
    "fuse.glusterfs",
    "fuse.juicefs",
    "fuse.rclone",
    "fuse.s3fs",
    "fuse.sshfs",
    "fuseblk",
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
    "vboxsf",
    "virtiofs",
    "made-up-fs",
    "EXT4",
    "ext4.x",
)
MOUNTINFO = "\n".join(
    [
        "22 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw",
        "40 22 0:50 / /srv/project rw - {kind} server:/export rw",
        "41 40 8:2 / /srv/project/.tmp rw - ext4 /dev/sdb1 rw",
    ]
)
CAPACITY = GpuCapacity(vram_total_bytes=8 << 30, capacity_bytes=8 << 30)
CLAIM = BudgetedClaim(need_bytes={0: 1 << 30}, capacity={0: CAPACITY})


def _ledger_check(directory: Path) -> None:
    # The ledger lives in the lease directory; a budgeted manager refuses it at construction.
    GpuLeaseManager(GpuLeasePolicy("budgeted", directory, 5.0, label="dino", budget=CLAIM))


# Each lock directory kind with its wrapper and the error type its callers catch.
CHECKS: dict[str, tuple[Callable[[Path], Any], type[Exception], str]] = {
    "lease": (gpu_lease.require_local_lease_directory, LocalFilesystemError, "GPU lease"),
    "ledger": (_ledger_check, LocalFilesystemError, "GPU lease"),
    "store": (store_instance.require_local_store_directory, StoreLocalityError, "store"),
}


def _linux(monkeypatch: pytest.MonkeyPatch, mountinfo: str | Callable[[], str]) -> None:
    monkeypatch.setattr(local_filesystem.sys, "platform", "linux")
    reader = mountinfo if callable(mountinfo) else (lambda: mountinfo)
    monkeypatch.setattr(local_filesystem, "read_mountinfo", reader)


def _windows(monkeypatch: pytest.MonkeyPatch, lookup: Callable[[str], int]) -> None:
    monkeypatch.setattr(local_filesystem.sys, "platform", "win32")
    monkeypatch.setattr(local_filesystem, "windows_drive_type", lookup)


def test_mount_lookup_uses_the_longest_containing_mount_point() -> None:
    table = "\n".join(
        [
            "22 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw",
            "40 22 0:50 / /srv/project rw - nfs4 server:/export rw",
            "41 40 8:2 / /srv/project/.tmp rw - ext4 /dev/sdb1 rw",
            r"42 22 0:51 / /mnt/with\040space rw - cifs //host/share rw",
        ]
    )
    assert mount_filesystem_type("/srv/project/.tmp/gpu-leases", table) == "ext4"
    assert mount_filesystem_type("/srv/project/models", table) == "nfs4"
    assert mount_filesystem_type("/srv/project", table) == "nfs4"
    assert mount_filesystem_type("/srv/projectx/leases", table) == "ext4"  # Per component.
    assert mount_filesystem_type("/mnt/with space/leases", table) == "cifs"
    overmount = table + "\n44 22 0:53 / /srv/project rw - ext4 /dev/sdc1 rw"
    assert mount_filesystem_type("/srv/project/models", overmount) == "ext4"
    for malformed in ("garbage", "1 2 3 - ext4 x", "22 1 8:1 / / rw - ", ""):
        with pytest.raises(ValueError):
            mount_filesystem_type("/srv/project", malformed)
    with pytest.raises(ValueError, match="absolute"):
        mount_filesystem_type("relative/leases", table)


def test_the_allowlist_is_local_only() -> None:
    assert not LOCAL_LINUX_FILESYSTEMS & set(REMOTE_TYPES)
    assert not any(kind.startswith("fuse") for kind in LOCAL_LINUX_FILESYSTEMS)


@pytest.mark.parametrize("purpose", sorted(CHECKS))
@pytest.mark.parametrize("kind", REMOTE_TYPES)
def test_every_remote_linux_type_is_refused_for_every_lock_directory(
    monkeypatch: pytest.MonkeyPatch, purpose: str, kind: str
) -> None:
    check, error, label = CHECKS[purpose]
    _linux(monkeypatch, MOUNTINFO.format(kind=kind))
    with pytest.raises(error, match=f"{label} directory must be on a local filesystem, not "):
        check(Path("/srv/project/runs/locks"))
    check(Path("/srv/project/.tmp/locks"))  # the local overmount below it is admitted


@pytest.mark.parametrize("purpose", sorted(CHECKS))
@pytest.mark.parametrize("kind", sorted(LOCAL_LINUX_FILESYSTEMS))
def test_every_allowlisted_linux_type_is_admitted(
    monkeypatch: pytest.MonkeyPatch, purpose: str, kind: str
) -> None:
    _linux(monkeypatch, MOUNTINFO.format(kind=kind))
    CHECKS[purpose][0](Path("/srv/project/runs/locks"))


@pytest.mark.parametrize("purpose", sorted(CHECKS))
@pytest.mark.parametrize("failure", ["unreadable", "malformed", "empty"])
def test_unverifiable_linux_locality_fails_closed(
    monkeypatch: pytest.MonkeyPatch, purpose: str, failure: str
) -> None:
    def read() -> str:
        if failure == "unreadable":
            raise OSError("test-owned procfs denied")
        return "garbage" if failure == "malformed" else ""

    check, error, _ = CHECKS[purpose]
    _linux(monkeypatch, read)
    with pytest.raises(error, match="cannot be verified as local"):
        check(Path("/srv/project/.tmp/locks"))


@pytest.mark.parametrize(
    "target",
    [
        "\\\\server\\share\\runs",
        "\\\\?\\UNC\\server\\share\\runs",
        "\\\\?\\unc\\server\\share\\runs",
        "//server/share/runs",
        # Gemini review case B: mixed separators after the prefix are still a share.
        "\\\\?\\UNC/server/share/runs",
        "//?/UNC/server/share/runs",
        "\\\\.\\UNC\\server\\share\\runs",
    ],
)
def test_windows_network_share_is_refused_without_a_volume_lookup(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    def lookup(_: str) -> int:
        raise AssertionError("a share must be refused before any volume lookup")

    monkeypatch.setattr(local_filesystem, "windows_drive_type", lookup)
    with pytest.raises(LocalFilesystemError, match="lock directory must not be on a network"):
        require_local_windows_volume(target, purpose="lock directory")


@pytest.mark.parametrize(
    "drive_type, local",
    [(0, False), (1, False), (2, True), (3, True), (4, False), (5, False), (6, True)],
)
def test_windows_volume_must_be_local(
    monkeypatch: pytest.MonkeyPatch, drive_type: int, local: bool
) -> None:
    seen: list[str] = []

    def lookup(target: str) -> int:
        seen.append(target)
        return drive_type

    monkeypatch.setattr(local_filesystem, "windows_drive_type", lookup)
    if local:
        # Gemini review case A: the "\\?\" prefix reaches the Win32 call, which needs it
        # for a path longer than MAX_PATH.
        require_local_windows_volume("\\\\?\\D:\\project\\runs", purpose="lock directory")
        require_local_windows_volume("D:/project/runs", purpose="lock directory")
        assert seen == ["\\\\?\\D:\\project\\runs", "D:\\project\\runs"]
        return
    with pytest.raises(LocalFilesystemError, match="must be on a local volume"):
        require_local_windows_volume("D:\\project\\runs", purpose="lock directory")


@pytest.mark.parametrize("purpose", sorted(CHECKS))
@pytest.mark.parametrize("drive_type", [0, 1, 4, 5])
def test_every_non_local_windows_volume_is_refused_for_every_lock_directory(
    monkeypatch: pytest.MonkeyPatch, purpose: str, drive_type: int
) -> None:
    check, error, label = CHECKS[purpose]
    _windows(monkeypatch, lambda _: drive_type)
    with pytest.raises(error, match=f"{label} directory must be on a local volume"):
        check(ROOT / ".tmp" / "locks")


@pytest.mark.parametrize("purpose", sorted(CHECKS))
def test_a_failed_windows_volume_lookup_fails_closed(
    monkeypatch: pytest.MonkeyPatch, purpose: str
) -> None:
    def lookup(_: str) -> int:
        raise OSError("test-owned lookup failure")

    check, error, _ = CHECKS[purpose]
    _windows(monkeypatch, lookup)
    with pytest.raises(error, match="cannot be verified as local"):
        check(ROOT / ".tmp" / "locks")


@pytest.mark.parametrize("purpose", sorted(CHECKS))
@pytest.mark.parametrize("platform", ["darwin", "freebsd14", "cygwin"])
def test_an_unverifiable_platform_is_refused(
    monkeypatch: pytest.MonkeyPatch, purpose: str, platform: str
) -> None:
    check, error, _ = CHECKS[purpose]
    monkeypatch.setattr(local_filesystem.sys, "platform", platform)
    with pytest.raises(error, match="cannot be verified on this platform"):
        check(Path("/srv/project/.tmp/locks"))


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_a_budgeted_profile_refuses_a_remote_ledger_before_any_file_exists(
    monkeypatch: pytest.MonkeyPatch, project_tmp: Path, platform: str
) -> None:
    # The settings path checks the directory on every platform before the manager exists.
    if platform == "linux":
        monkeypatch.setattr(local_filesystem, "mount_filesystem_type", lambda *_: "nfs4")
        _linux(monkeypatch, "unused")
    else:
        _windows(monkeypatch, lambda _: 4)
    sharing = host_lease_sharing(
        lease_timeout_seconds=5.0, lease_directory="./.tmp/b2-remote-ledger"
    ).model_copy(update={"mode": "budgeted", "host_service_set": "./configs/hosts/h.yaml"})
    with pytest.raises(LocalFilesystemError, match="GPU lease directory"):
        gpu_lease_manager_from_settings(
            ProjectPaths(project_tmp), sharing, label="dino", budget=CLAIM
        )
    assert not (project_tmp / ".tmp" / "b2-remote-ledger").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux CPU CI mount table; locally not_run")
def test_the_real_linux_project_lock_directories_are_local(project_tmp: Path) -> None:
    require_local_linux_mount(str(project_tmp), purpose="test directory")
    for check, _, _ in CHECKS.values():
        check(project_tmp / "locks")


@pytest.mark.skipif(sys.platform != "win32", reason="real Win32 volume lookup")
def test_the_real_windows_project_lock_directories_are_local(project_tmp: Path) -> None:
    assert local_filesystem.windows_drive_type(str(project_tmp)) in {2, 3, 6}
    for check, _, _ in CHECKS.values():
        check(project_tmp / "locks")
