from __future__ import annotations

import logging
import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError
from image_correction.windows_acl_adapter import encode_powershell_path

_READ_WINDOWS_SECURITY = SecretLoader._read_windows_security


@pytest.mark.parametrize("length", [0, 32768, 32769])
@pytest.mark.skipif(os.name != "nt", reason="Windows ctypes API adapter contract")
def test_native_system_directory_api_refuses_invalid_result(
    monkeypatch: pytest.MonkeyPatch, length: int
) -> None:
    import image_correction.windows_acl_adapter as adapter

    def query(buffer: object, capacity: int) -> int:
        assert capacity == 32768
        return length

    monkeypatch.setattr(
        adapter.ctypes, "WinDLL", lambda *a, **kw: SimpleNamespace(GetSystemDirectoryW=query)
    )
    with pytest.raises(ValueError, match="unavailable"):
        adapter._system_directory()


@pytest.mark.parametrize("redirect", ["resolved", "link", "junction"])
def test_native_acl_adapter_refuses_redirected_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, redirect: str
) -> None:
    import image_correction.windows_acl_adapter as adapter

    native = tmp_path / "WindowsPowerShell/v1.0/powershell.exe"
    native.parent.mkdir(parents=True)
    native.write_bytes(b"native-double")
    monkeypatch.setattr(adapter, "_system_directory", lambda: tmp_path)
    if redirect == "resolved":
        monkeypatch.setattr(Path, "resolve", lambda _p, **kw: tmp_path / "redirected.exe")
    elif redirect == "link":
        monkeypatch.setattr(Path, "is_symlink", lambda p: p == native.parent)
    else:
        monkeypatch.setattr(Path, "is_junction", lambda p: p == native.parent)
    with pytest.raises(ValueError):
        adapter.trusted_powershell()


@pytest.mark.parametrize("ambient", [None, "relative-root", "spoofed-absolute"])
def test_acl_probe_resolves_native_powershell_independently_of_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ambient: str | None
) -> None:
    import image_correction.windows_acl_adapter as adapter

    system = tmp_path / "native-system"
    native = system / "WindowsPowerShell/v1.0/powershell.exe"
    native.parent.mkdir(parents=True)
    native.write_bytes(b"labelled-native-double")
    planted = tmp_path / "powershell.exe"
    planted.write_bytes(b"must-not-run")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    for key in ("SYSTEMROOT", "SystemRoot"):
        if ambient is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(
                key, str(tmp_path / ambient) if ambient == "spoofed-absolute" else ambient
            )
    monkeypatch.setattr(adapter, "_system_directory", lambda: system)
    observed = []

    def run(argv: list[str], **kwargs: object) -> SimpleNamespace:
        observed.append(argv[0])
        return SimpleNamespace(
            returncode=0, stdout="O:SYG:SYD:(A;;FA;;;SY)\nS-1-5-21-1000\nS-1-5-21-1000\n"
        )

    monkeypatch.setattr(subprocess, "run", run)
    assert _READ_WINDOWS_SECURITY(tmp_path / "dummy-key") == (
        "O:SYG:SYD:(A;;FA;;;SY)",
        "S-1-5-21-1000",
        "S-1-5-21-1000",
    )
    assert observed == [str(native)]


@pytest.mark.parametrize("outcome", ["missing", "relative", "native_error", "malformed", "nonzero"])
def test_acl_adapter_never_falls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, outcome: str
) -> None:
    import image_correction.windows_acl_adapter as adapter

    system = tmp_path / "native-system"
    native = system / "WindowsPowerShell/v1.0/powershell.exe"
    native.parent.mkdir(parents=True)
    if outcome != "missing":
        native.write_bytes(b"labelled-native-double")
    monkeypatch.setattr(
        adapter, "_system_directory", lambda: Path("relative") if outcome == "relative" else system
    )
    if outcome == "relative":
        monkeypatch.setattr(
            Path, "is_file", lambda _p: pytest.fail("relative OS result reached filesystem")
        )
    calls = []

    def run(argv: list[str], **kwargs: object) -> SimpleNamespace:
        calls.append(argv[0])
        assert argv[0] == str(native)
        if outcome == "native_error":
            raise OSError("dummy-native-error")
        return SimpleNamespace(returncode=2 if outcome == "nonzero" else 0, stdout="invalid")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises((ValueError, OSError)):
        _READ_WINDOWS_SECURITY(tmp_path / "public-dummy")
    assert len(calls) == (0 if outcome in {"missing", "relative"} else 1)


@pytest.mark.skipif(os.name != "nt", reason="native Windows OS authority")
def test_native_acl_ignores_spoofed_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import image_correction.windows_acl_adapter as adapter

    expected = adapter.trusted_powershell()
    public = tmp_path / "public-dummy"
    public.write_bytes(b"public-dummy")
    for key in ("SYSTEMROOT", "SystemRoot"):
        monkeypatch.setenv(key, str(tmp_path / "attacker"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "powershell.exe").write_bytes(b"unexecutable-planted-dummy")
    (tmp_path / "pwsh.exe").write_bytes(b"unexecutable-planted-dummy")
    assert adapter.trusted_powershell() == expected
    try:
        sddl, sid = _READ_WINDOWS_SECURITY(public)
    except (ValueError, OSError, subprocess.SubprocessError):
        return  # Native failure is allowed to refuse, never search for the planted tool.
    assert "D:" in sddl and sid.startswith("S-1-")


@pytest.fixture(autouse=True)
def use_test_owned_windows_acl_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid inspecting the host ACL while unit tests exercise dummy secrets."""

    if os.name == "nt":
        monkeypatch.setattr(
            SecretLoader,
            "_read_windows_security",
            staticmethod(
                lambda _path: ("O:SYG:SYD:(A;;FA;;;SY)", "S-1-5-21-1000", "S-1-5-21-1000")
            ),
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
        current_sid,
    )
    assert not SecretLoader._windows_sddl_is_restricted(
        f"O:{current_sid}G:SYD:(A;;FR;;;S-1-5-21-9999)",
        current_sid,
        current_sid,
    )
    assert not SecretLoader._windows_sddl_is_restricted(
        f"O:{current_sid}G:SYD:(ZA;;FR;;;S-1-5-21-9999)",
        current_sid,
        current_sid,
    )
    assert not SecretLoader._windows_sddl_is_restricted(
        f"O:{current_sid}G:SYD:NO_ACCESS_CONTROL",
        current_sid,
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
        assert kwargs["input"] == encode_powershell_path(path)
        assert kwargs["input"].isascii() and kwargs["encoding"] == "ascii"
        # A slow PowerShell cold start on a loaded host must not refuse a valid secret.
        assert kwargs["timeout"] == 30.0
        assert kwargs.get("env") == {"PSModulePath": "native"}
        assert kwargs.get("cwd") == project_tmp
        return SimpleNamespace(
            returncode=0,
            stdout=f"O:{current_sid}G:SYD:(A;;FA;;;{current_sid})\n{current_sid}\n{current_sid}\n",
        )

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(
        "image_correction.secrets.trusted_powershell", lambda: Path("native-test-double")
    )
    monkeypatch.setattr(
        "image_correction.secrets.trusted_powershell_environment",
        lambda: {"PSModulePath": "native"},
    )
    monkeypatch.setattr(
        "image_correction.secrets.trusted_powershell_working_directory", lambda: project_tmp
    )

    assert _READ_WINDOWS_SECURITY(path) == (
        f"O:{current_sid}G:SYD:(A;;FA;;;{current_sid})",
        current_sid,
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
        staticmethod(
            lambda _path: ("O:SYG:SYD:(A;;FA;;;S-1-5-21-9999)", "S-1-5-21-1000", "S-1-5-21-1000")
        ),
    )

    with pytest.raises(SecretLoadError):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")


@pytest.mark.skipif(os.name != "nt", reason="Windows DACL check applies only on Windows")
def test_windows_acl_probe_failures_are_redacted(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = _dummy_secret_root(project_tmp)
    _write_dummy(root, "dummy.token", b"dummy-value")

    def fail(_path: Path) -> tuple[str, str]:
        raise subprocess.TimeoutExpired("private-command", 5)

    monkeypatch.setattr(SecretLoader, "_read_windows_security", staticmethod(fail))
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.secrets"),
        pytest.raises(SecretLoadError) as error,
    ):
        SecretLoader(ProjectPaths(root)).load(".secrets/dummy.token")

    assert "private-command" not in str(error.value)
    assert "dummy.token" not in str(error.value)
    # R3-CI-FIX15: a stalled probe is told apart from a policy refusal, without any detail.
    assert "stage=permissions exception_class=TimeoutExpired" in caplog.text
    assert "private-command" not in caplog.text
    assert "dummy.token" not in caplog.text
    assert "dummy-value" not in caplog.text


def test_a_missing_secret_logs_only_its_stage_and_class(
    project_tmp: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = _dummy_secret_root(project_tmp)
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.secrets"),
        pytest.raises(SecretLoadError),
    ):
        SecretLoader(ProjectPaths(root)).load(".secrets/absent-dummy.token")

    assert "stage=path exception_class=ProjectPathError" in caplog.text
    assert "absent-dummy.token" not in caplog.text
