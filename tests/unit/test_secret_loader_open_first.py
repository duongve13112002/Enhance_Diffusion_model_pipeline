"""The loader checks the file it holds open and reads that same file (R3-SECRETS-DACL, Q5).

Tests that patch ``secrets_module.os`` run on every platform; the real-file tests are gated.
Windows ACL reads are replaced by owned doubles: no real ACL is inspected here.
"""

from __future__ import annotations

import io
import logging
import os
import stat
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import secrets as secrets_module
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError

OWNER_SDDL = "O:SYG:SYD:P(A;;FA;;;SY)"
SID = "S-1-5-21-1000"


def _project(
    tmp_path: Path, value: bytes = b"original-value", mode: int = 0o600
) -> tuple[Path, Path]:
    root = tmp_path / "test-owned-root"
    (root / ".secrets").mkdir(parents=True)
    path = root / ".secrets" / "dummy.token"
    path.write_bytes(value)
    if os.name == "posix":
        path.chmod(mode)
    return root, path


def _fake_os(name: str, **overrides: Callable[..., Any]) -> SimpleNamespace:
    def refuse(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("the loader consulted the name instead of the held file")

    return SimpleNamespace(
        name=name, fstat=overrides.get("fstat", os.fstat), stat=overrides.get("stat", refuse)
    )


def _mode_of(mode: int) -> Callable[[int], SimpleNamespace]:
    return lambda _fd: SimpleNamespace(st_mode=stat.S_IFREG | mode, st_dev=1, st_ino=1)


@pytest.mark.parametrize(
    "mode,accepted",
    [(0o600, True), (0o400, True), (0o640, False), (0o604, False), (0o660, False), (0o777, False)],
)
def test_posix_mode_comes_from_the_held_descriptor_not_the_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int, accepted: bool
) -> None:
    root, _path = _project(tmp_path)
    monkeypatch.setattr(secrets_module, "os", _fake_os("posix", fstat=_mode_of(mode)))
    loader = SecretLoader(ProjectPaths(root))
    if accepted:
        assert loader.load(".secrets/dummy.token").value == "original-value"
    else:
        with pytest.raises(SecretLoadError):
            loader.load(".secrets/dummy.token")


def test_the_check_runs_on_the_same_open_handle_that_is_then_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _path = _project(tmp_path)
    monkeypatch.setattr(secrets_module, "os", _fake_os("posix", fstat=_mode_of(0o600)))
    events: list[tuple[str, int, bool]] = []
    real_check = SecretLoader._validate_open_file
    real_read = SecretLoader._read_one_line

    def check(path: Path, handle: Any) -> None:
        events.append(("check", id(handle), handle.closed))
        real_check(path, handle)

    def read(self: SecretLoader, handle: Any) -> str:
        events.append(("read", id(handle), handle.closed))
        return real_read(self, handle)

    monkeypatch.setattr(SecretLoader, "_validate_open_file", staticmethod(check))
    monkeypatch.setattr(SecretLoader, "_read_one_line", read)
    assert SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token").value == "original-value"
    assert [name for name, _id, _closed in events] == ["check", "read"]
    assert events[0][1] == events[1][1]  # one handle for both
    assert not events[0][2] and not events[1][2]  # still open at both points


def test_a_check_failure_logs_the_permissions_stage_and_the_handle_is_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    root, _path = _project(tmp_path)
    monkeypatch.setattr(secrets_module, "os", _fake_os("posix", fstat=_mode_of(0o644)))
    held: list[Any] = []
    real_check = SecretLoader._validate_open_file
    monkeypatch.setattr(
        SecretLoader,
        "_validate_open_file",
        staticmethod(lambda path, handle: (held.append(handle), real_check(path, handle))[1]),
    )
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.secrets"),
        pytest.raises(SecretLoadError) as error,
    ):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")
    assert error.value.__cause__ is None
    assert "stage=permissions exception_class=ValueError" in caplog.text
    assert "dummy.token" not in caplog.text and "original-value" not in caplog.text
    assert held and held[0].closed


def test_an_open_failure_has_its_own_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    root, _path = _project(tmp_path)

    def deny(self: Path, *_a: Any, **_kw: Any) -> io.BytesIO:
        raise PermissionError("private-detail")

    monkeypatch.setattr(Path, "open", deny)
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.secrets"),
        pytest.raises(SecretLoadError),
    ):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")
    assert "stage=open exception_class=PermissionError" in caplog.text
    assert "private-detail" not in caplog.text


def test_an_unknown_platform_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _path = _project(tmp_path)
    monkeypatch.setattr(secrets_module, "os", _fake_os("java"))
    with pytest.raises(SecretLoadError):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")


def _windows_flow(monkeypatch: pytest.MonkeyPatch, fstat: Any, stat_: Any) -> None:
    """Run the ``nt`` branch on any host with an owned ACL double and scripted identities."""

    monkeypatch.setattr(secrets_module, "os", _fake_os("nt", fstat=fstat, stat=stat_))
    monkeypatch.setattr(
        SecretLoader, "_read_windows_security", staticmethod(lambda _p: (OWNER_SDDL, SID, SID))
    )


def _identity(device: int, inode: int) -> Callable[..., SimpleNamespace]:
    return lambda *_a, **_kw: SimpleNamespace(st_dev=device, st_ino=inode, st_mode=stat.S_IFREG)


def test_windows_flow_accepts_the_same_identified_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _path = _project(tmp_path)
    _windows_flow(monkeypatch, _identity(7, 99), _identity(7, 99))
    assert SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token").value == "original-value"


@pytest.mark.parametrize(
    "held,named",
    [
        ((7, 99), (7, 100)),  # the name now points at another file
        ((7, 99), (8, 99)),  # another volume
        ((0, 0), (0, 0)),  # a filesystem that reports no identity cannot prove sameness
        ((7, 0), (7, 0)),
        ((0, 5), (0, 5)),
    ],
)
def test_windows_flow_refuses_a_swapped_or_unidentified_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: tuple[int, int], named: tuple[int, int]
) -> None:
    root, _path = _project(tmp_path)
    _windows_flow(monkeypatch, _identity(*held), _identity(*named))
    with pytest.raises(SecretLoadError):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")


def test_windows_flow_runs_the_acl_attest_after_the_open_and_before_the_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _path = _project(tmp_path)
    _windows_flow(monkeypatch, _identity(7, 1), _identity(7, 1))
    order: list[str] = []
    real_open = Path.open

    def open_spy(self: Path, *args: Any, **kwargs: Any) -> Any:
        order.append("open")
        return real_open(self, *args, **kwargs)

    def attest(_path: Path) -> tuple[str, str, str]:
        order.append("attest")
        return OWNER_SDDL, SID, SID

    real_read = SecretLoader._read_one_line

    def read(self: SecretLoader, handle: Any) -> str:
        order.append("read")
        return real_read(self, handle)

    monkeypatch.setattr(Path, "open", open_spy)
    monkeypatch.setattr(SecretLoader, "_read_windows_security", staticmethod(attest))
    monkeypatch.setattr(SecretLoader, "_read_one_line", read)
    SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")
    assert order == ["open", "attest", "read"]


def test_validate_file_stays_name_based_and_reads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path = _project(tmp_path)
    monkeypatch.setattr(secrets_module, "os", SimpleNamespace(name="nt", stat=os.stat))
    monkeypatch.setattr(
        SecretLoader, "_read_windows_security", staticmethod(lambda _p: (OWNER_SDDL, SID, SID))
    )
    monkeypatch.setattr(
        SecretLoader, "_read_one_line", lambda *_a: pytest.fail("validate_file read the file")
    )
    assert SecretLoader(ProjectPaths(root)).validate_file(".secrets/dummy.token") == path.resolve()


@pytest.mark.skipif(os.name != "posix", reason="real POSIX modes")
def test_real_posix_swap_during_the_check_cannot_redirect_the_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path = _project(tmp_path, b"original-value", 0o600)
    attacker = path.with_name("attacker.token")
    attacker.write_bytes(b"attacker-value")
    attacker.chmod(0o600)
    real_check = SecretLoader._validate_open_file

    def swap_then_check(checked: Path, handle: Any) -> None:
        os.replace(attacker, checked)  # the name now points at the attacker's file
        real_check(checked, handle)

    monkeypatch.setattr(SecretLoader, "_validate_open_file", staticmethod(swap_then_check))
    # The held descriptor is still the original file: its bytes are the ones returned.
    assert SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token").value == "original-value"


@pytest.mark.skipif(os.name != "posix", reason="real POSIX modes")
def test_real_posix_broad_file_is_refused_even_if_a_private_file_takes_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path = _project(tmp_path, b"broad-value", 0o644)
    private = path.with_name("private.token")
    private.write_bytes(b"private-value")
    private.chmod(0o600)
    real_check = SecretLoader._validate_open_file

    def swap_then_check(checked: Path, handle: Any) -> None:
        os.replace(private, checked)  # a name-based mode check would now see 0600
        real_check(checked, handle)

    monkeypatch.setattr(SecretLoader, "_validate_open_file", staticmethod(swap_then_check))
    with pytest.raises(SecretLoadError):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")


@pytest.mark.skipif(os.name != "posix", reason="real POSIX modes")
def test_real_posix_mode_change_after_open_is_seen_on_the_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _path = _project(tmp_path, b"original-value", 0o600)
    real_check = SecretLoader._validate_open_file

    def widen_then_check(checked: Path, handle: Any) -> None:
        checked.chmod(0o644)
        real_check(checked, handle)

    monkeypatch.setattr(SecretLoader, "_validate_open_file", staticmethod(widen_then_check))
    with pytest.raises(SecretLoadError):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")
