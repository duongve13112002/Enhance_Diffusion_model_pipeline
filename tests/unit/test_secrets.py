from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError

_READ_WINDOWS_SECURITY = SecretLoader._read_windows_security


@pytest.fixture(autouse=True)
def use_test_owned_windows_acl_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid inspecting the host ACL while unit tests exercise dummy secrets."""

    if os.name == "nt":
        monkeypatch.setattr(
            SecretLoader,
            "_read_windows_security",
            staticmethod(lambda _path: ("O:SYG:SYD:(A;;FA;;;SY)", "S-1-5-21-1000")),
        )


def _dummy_secret_root(tmp_path: Path) -> Path:
    root = tmp_path / ".tmp" / "test-owned-root"
    (root / ".secrets").mkdir(parents=True, exist_ok=True)
    return root


def _write_dummy(root: Path, name: str, value: bytes) -> Path:
    path = root / ".secrets" / name
    path.write_bytes(value)
    if os.name == "posix":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return path


def test_loads_only_test_owned_single_line_secret(project_tmp: Path) -> None:
    root = _dummy_secret_root(project_tmp)
    _write_dummy(root, "dummy.token", b"dummy-value\n")

    loaded = SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")

    assert loaded.value == "dummy-value"
    assert "dummy-value" not in repr(loaded)


@pytest.mark.parametrize("content", [b"", b"two\nlines\n", b" invalid", b"invalid ", b"\xff"])
def test_rejects_invalid_secret_content_without_echoing_it(
    project_tmp: Path,
    content: bytes,
) -> None:
    root = _dummy_secret_root(project_tmp)
    _write_dummy(root, "dummy.token", content)

    with pytest.raises(SecretLoadError) as error:
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")

    assert "dummy" not in str(error.value)


def test_rejects_non_secret_or_nested_paths(project_tmp: Path) -> None:
    root = _dummy_secret_root(project_tmp)
    _write_dummy(root, "dummy.token", b"dummy-value")

    loader = SecretLoader(ProjectPaths(root))
    for candidate in (".tmp/dummy.token", ".secrets/nested/dummy.token", "../.secrets/dummy.token"):
        with pytest.raises(SecretLoadError):
            loader.load(candidate)


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode checks are not reliable on Windows")
def test_rejects_group_readable_secret_on_posix(project_tmp: Path) -> None:
    root = _dummy_secret_root(project_tmp)
    path = _write_dummy(root, "dummy.token", b"dummy-value")
    path.chmod(stat.S_IRUSR | stat.S_IRGRP)

    with pytest.raises(SecretLoadError):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")


def test_windows_acl_parser_requires_an_explicit_principal_allowlist() -> None:
    current_sid = "S-1-5-21-1000"
    assert SecretLoader._windows_sddl_is_restricted(
        f"O:{current_sid}G:SYD:(A;;FA;;;SY)(A;;FR;;;{current_sid})",
        current_sid,
    )
    assert not SecretLoader._windows_sddl_is_restricted(
        f"O:{current_sid}G:SYD:(A;;FR;;;S-1-5-21-9999)",
        current_sid,
    )
    assert not SecretLoader._windows_sddl_is_restricted(
        f"O:{current_sid}G:SYD:(ZA;;FR;;;S-1-5-21-9999)",
        current_sid,
    )
    assert not SecretLoader._windows_sddl_is_restricted(
        f"O:{current_sid}G:SYD:NO_ACCESS_CONTROL",
        current_sid,
    )


def test_windows_acl_probe_passes_only_the_path_through_stdin(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = project_tmp / "dummy.token"
    current_sid = "S-1-5-21-1000"

    def run(command: list[str], **kwargs: object) -> object:
        assert str(path) not in command
        assert kwargs["input"] == str(path) + "\n"
        # A slow PowerShell cold start on a loaded host must not refuse a valid secret.
        assert kwargs["timeout"] == 30.0
        return SimpleNamespace(
            returncode=0,
            stdout=f"O:{current_sid}G:SYD:(A;;FA;;;{current_sid})\n{current_sid}\n",
        )

    monkeypatch.setattr(subprocess, "run", run)

    assert _READ_WINDOWS_SECURITY(path) == (
        f"O:{current_sid}G:SYD:(A;;FA;;;{current_sid})",
        current_sid,
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL check applies only on Windows")
def test_windows_loader_fails_closed_on_broad_acl(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _dummy_secret_root(project_tmp)
    _write_dummy(root, "dummy.token", b"dummy-value")
    monkeypatch.setattr(
        SecretLoader,
        "_read_windows_security",
        staticmethod(lambda _path: ("O:SYG:SYD:(A;;FA;;;S-1-5-21-9999)", "S-1-5-21-1000")),
    )

    with pytest.raises(SecretLoadError):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL check applies only on Windows")
def test_windows_acl_probe_failures_are_redacted(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _dummy_secret_root(project_tmp)
    _write_dummy(root, "dummy.token", b"dummy-value")

    def fail(_path: Path) -> tuple[str, str]:
        raise subprocess.TimeoutExpired("private-command", 5)

    monkeypatch.setattr(SecretLoader, "_read_windows_security", staticmethod(fail))
    with pytest.raises(SecretLoadError) as error:
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")

    assert "private-command" not in str(error.value)
    assert "dummy.token" not in str(error.value)
