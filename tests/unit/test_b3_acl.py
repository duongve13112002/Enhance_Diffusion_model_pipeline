"""Generated dummy file ACLs; no real credentials, services or network."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.b3_cluster_smoke as driver
from image_correction.paths import ProjectPaths
from image_correction.secrets import SecretLoader, SecretLoadError
from image_correction.windows_acl_adapter import encode_powershell_path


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
        sddl, sid, token = SecretLoader._read_windows_security(path)
        assert SecretLoader._windows_sddl_is_restricted(sddl, sid, token)
        assert "D:P" in sddl
    finally:
        _restore_inherited_windows_acl(directory)
        _restore_inherited_windows_acl(path)


@pytest.mark.skipif(os.name != "nt", reason="Real Windows DACL test")
@pytest.mark.parametrize("name", ["dummy-ascii.token", "dummy ü ' \U0001f600.token"])
def test_windows_restriction_writes_dacl_only_and_keeps_the_assigned_owner(
    tmp_path: Path, name: str
) -> None:
    """Each stage reports its own detail on a failing runner (dummy file, no secret)."""
    from image_correction.secrets import _SDDL_OWNER_PATTERN

    path = tmp_path / name
    path.write_text("dummy-test-owned-key", encoding="utf-8")
    try:
        before, _, _ = SecretLoader._read_windows_security(path)
        try:
            driver._restrict_windows_file_permissions(path)
        except subprocess.CalledProcessError as error:
            pytest.fail(f"DACL write failed ({error.returncode}): {error.stderr!r}")
        after, sid, token = SecretLoader._read_windows_security(path)
        owner_before = _SDDL_OWNER_PATTERN.search(before)
        owner_after = _SDDL_OWNER_PATTERN.search(after)
        assert owner_before is not None and owner_after is not None
        assert owner_after.group("owner") == owner_before.group("owner"), (before, after)
        assert SecretLoader._windows_sddl_is_restricted(after, sid, token), (
            f"validator refused {after} for {sid} / {token}"
        )
        # The ACE the OS wrote spells the current user the way the probe derived it.
        assert f"(A;;FA;;;{token})" in after, (after, sid, token)
        assert "D:P" in after and "(A;" in after
        driver.restrict_file_permissions(path)
    finally:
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
    monkeypatch.setattr(driver, "trusted_powershell", lambda: Path("native-test-double"))
    monkeypatch.setattr(
        driver, "trusted_powershell_environment", lambda: {"PSModulePath": "native"}
    )
    monkeypatch.setattr(driver, "trusted_powershell_working_directory", lambda: tmp_path)

    def run(command: list[str], **kwargs: Any) -> None:
        assert str(path) not in command
        assert kwargs["input"] == encode_powershell_path(path)
        assert kwargs["input"].isascii() and kwargs["encoding"] == "ascii"
        assert kwargs["check"] is True and kwargs["capture_output"] is True
        assert kwargs["timeout"] == 30
        assert "shell" not in kwargs
        assert kwargs.get("env") == {"PSModulePath": "native"}
        assert kwargs.get("cwd") == tmp_path

    monkeypatch.setattr(subprocess, "run", run)
    driver._restrict_windows_file_permissions(path)


def test_windows_adapter_refuses_missing_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> Path:
        raise ValueError("Windows ACL adapter is unavailable.")

    monkeypatch.setattr(driver, "trusted_powershell", unavailable)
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


@pytest.mark.skipif(os.name != "nt", reason="Real Windows child ACL credential preflight")
def test_qualifier_scrubbed_environment_loads_run_credentials(
    tmp_path: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real Python/PowerShell/ACL; no listener, model or network is started."""
    import json

    from image_correction.editor_process import project_editor_environment

    for directory in ("configs/services", "scripts"):
        (tmp_path / directory).mkdir(parents=True)
    for name in (
        "vlm",
        "sam3",
        "editor-sdxl",
        "embedding",
        "knowledge",
        "correction",
        "vlm-b3",
        "sam3-b3",
        "editor-sdxl-b3",
        "embedding-b3",
    ):
        shutil.copyfile(
            project_root / "configs/services" / f"{name}.example.yaml",
            tmp_path / "configs/services" / f"{name}.example.yaml",
        )
    settings = driver.LauncherSettings.model_validate(
        json.loads((project_root / "scripts/b3-launcher.example.json").read_text(encoding="utf-8"))
    )
    owned = driver.OwnedScratch.create(tmp_path)
    try:
        driver.generate_material(owned, settings.bind_host)
        overlay = driver.build_overlays(settings, owned)["editor"]
        monkeypatch.setattr(
            "image_correction.editor_process.project_editor_python",
            lambda _root: Path(sys.executable),
        )
        environment = project_editor_environment(
            SimpleNamespace(
                project_root=tmp_path, backend=SimpleNamespace(device="cpu"), cpu_threads=1
            )
        )
        environment.update(
            PYTHONPATH=str(Path(driver.__file__).resolve().parents[1]), PYTHONDONTWRITEBYTECODE="1"
        )
        program = """
import dataclasses, pathlib, sys, image_correction
from image_correction.config import load_service_settings
from image_correction.service_boundary import load_inbound_security, ServiceBoundaryError
assert pathlib.Path(image_correction.__file__).resolve().parent == pathlib.Path(sys.argv[3])
resolved = load_service_settings(sys.argv[2], sys.argv[1], 'editor')
api = resolved.settings.editor.local.service
security = load_inbound_security(
    resolved.project_paths, inbound_api_key_file=api.inbound_api_key_file,
    tls=api.tls, credential_context=resolved)
assert security.api_key is not None
try:
    missing = dataclasses.replace(resolved, service_credential_root=None)
    load_inbound_security(resolved.project_paths, inbound_api_key_file=api.inbound_api_key_file,
                         tls=api.tls, credential_context=missing)
except ServiceBoundaryError:
    print('missing_context_refused')
else:
    raise AssertionError('missing context accepted')
print('run_credentials_loaded')
import image_correction.cli as cli
from image_correction.owned_service_diagnostics import main
root = pathlib.Path(sys.argv[1])
config = sys.argv[2]
expected = ['editor-serve', '--project-root', str(root), '--config', config,
            '--service-id', api.service_id]
def serve(argv):
    assert argv == expected
    return 0  # Labelled serve boundary double: no model, bind or network.
cli.main = serve
sys.argv = ['owned-wrapper', '--log', str(root/'runs/wrapper.log'),
            '--require-test-security', *expected]
assert main() == 0
assert (root/'runs/wrapper.log').read_text(encoding='ascii').splitlines() == ['child_started']
print('wrapper_started')
"""
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                program,
                str(tmp_path),
                str(overlay.path),
                str(Path(driver.__file__).resolve().parent),
            ],
            env=environment,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.splitlines() == [
            "missing_context_refused",
            "run_credentials_loaded",
            "wrapper_started",
        ]
    finally:
        owned.remove()


@pytest.mark.parametrize("missing", [False, True])
def test_provisioner_shares_os_authority_and_never_searches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: bool
) -> None:
    import image_correction.windows_acl_adapter as adapter

    system = tmp_path / "native-system"
    native = system / "WindowsPowerShell/v1.0/powershell.exe"
    native.parent.mkdir(parents=True)
    if not missing:
        native.write_bytes(b"labelled-native-double")
    monkeypatch.setattr(adapter, "_system_directory", lambda: system)
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "powershell.exe").write_bytes(b"must-not-execute")
    (tmp_path / "pwsh.exe").write_bytes(b"must-not-execute")
    calls = []

    def run(argv: list[str], **kwargs: Any) -> None:
        calls.append(argv[0])
        assert argv[0] == str(native)
        assert kwargs["check"] is True
        raise subprocess.CalledProcessError(2, argv[0])

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        driver._restrict_windows_file_permissions(tmp_path / "public-dummy")
    assert calls == ([] if missing else [str(native)])
