"""Generated dummy file ACLs; no real credentials, services or network."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.b3_cluster_smoke as driver
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError


def _restore_inherited_windows_acl(path: Path) -> None:
    """Fresh test files start with inherited ACLs; restore those without SACL writes."""
    subprocess.run(["icacls", str(path), "/reset"], capture_output=True, check=True, timeout=30)


@pytest.mark.skipif(os.name != "nt", reason="Real Windows DACL test")
@pytest.mark.parametrize("inherited", [False, True])
def test_windows_restriction_passes_real_loader_and_removes_broad_grants(
    tmp_path: Path, inherited: bool
) -> None:
    root = tmp_path / "test-owned-root"
    directory = root / ".secrets"
    directory.mkdir(parents=True)
    path = directory / "dummy ü ' key.token"
    path.write_text("dummy-test-owned-key", encoding="utf-8")
    try:
        target = directory if inherited else path
        grant = "*S-1-1-0:(OI)(CI)(R)" if inherited else "*S-1-5-11:(R)"
        subprocess.run(
            ["icacls", str(target), "/grant", grant], check=True, capture_output=True, timeout=30
        )
        loader = SecretLoader(ProjectPaths(root))
        with pytest.raises(SecretLoadError):
            loader.load(Path(".secrets") / path.name)
        driver.restrict_file_permissions(path)
        assert loader.load(Path(".secrets") / path.name).value == "dummy-test-owned-key"
        assert loader.validate_file(Path(".secrets") / path.name) == path
        sddl, sid = SecretLoader._read_windows_security(path)
        assert SecretLoader._windows_sddl_is_restricted(sddl, sid)
        assert "D:P" in sddl
    finally:
        _restore_inherited_windows_acl(directory)
        _restore_inherited_windows_acl(path)


@pytest.mark.parametrize(
    "error", [OSError("private"), ValueError("private"), subprocess.TimeoutExpired("private", 30)]
)
def test_permission_adapter_refuses_fixed_code_on_apply_or_verify_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    path = tmp_path / "dummy"
    path.write_bytes(b"dummy")
    monkeypatch.setattr(driver, "os", SimpleNamespace(name="nt"))

    def fail(_path: Path) -> None:
        raise error

    for stage in ("apply", "verify"):
        monkeypatch.setattr(
            driver,
            "_restrict_windows_file_permissions",
            fail if stage == "apply" else lambda _path: None,
        )
        monkeypatch.setattr(SecretLoader, "_validate_permissions", staticmethod(fail))
        with pytest.raises(driver.LauncherError, match=r"^credential_permissions_refused$"):
            driver.restrict_file_permissions(path)


def test_windows_adapter_uses_stdin_and_bounded_checked_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "dummy ' ü"
    monkeypatch.setattr(shutil, "which", lambda _name: "test-powershell")

    def run(command: list[str], **kwargs: Any) -> None:
        assert str(path) not in command
        assert kwargs["input"] == str(path) + "\n"
        assert kwargs["check"] is True and kwargs["capture_output"] is True
        assert kwargs["timeout"] == 30
        assert "shell" not in kwargs

    monkeypatch.setattr(subprocess, "run", run)
    driver._restrict_windows_file_permissions(path)


def test_windows_adapter_refuses_missing_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(ValueError, match="unavailable"):
        driver._restrict_windows_file_permissions(Path("test-owned"))


def test_posix_permission_adapter_keeps_owner_only_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "dummy"
    path.write_bytes(b"dummy")
    calls: list[int] = []
    monkeypatch.setattr(driver, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(Path, "chmod", lambda _self, mode: calls.append(mode))
    monkeypatch.setattr(SecretLoader, "_validate_permissions", staticmethod(lambda _path: None))
    driver.restrict_file_permissions(path)
    assert calls == [stat.S_IRUSR | stat.S_IWUSR]


def test_generated_material_restricts_every_sibling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    owned = driver.OwnedScratch.create(tmp_path)
    seen: list[Path] = []
    real_restrict = driver.restrict_file_permissions

    def restrict(path: Path) -> None:
        real_restrict(path)
        seen.append(path.relative_to(owned.run))

    monkeypatch.setattr(driver, "restrict_file_permissions", restrict)
    try:
        driver.generate_material(owned, "127.0.0.1")
        expected = {Path("ca.pem"), Path(".secrets/ca.key")}
        for service in driver.SERVICES:
            expected.update(
                Path(".secrets") / f"{service}{suffix}"
                for suffix in (".api-key", "-outbound.api-key", ".crt", ".key")
            )
        assert set(seen) == expected and len(seen) == 26
    finally:
        owned.remove()
