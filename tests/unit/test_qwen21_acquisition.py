"""CPU-only contracts of the deadline-bounded Qwen-Image-2.1 acquisition supervisor."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction import qwen21_acquisition as acquisition
from image_correction import qwen21_artifacts
from image_correction.model_artifacts import ArtifactRole, DownloadAuthentication
from image_correction.paths import ProjectPaths
from image_correction.process_origin import PARENT_PACKAGE_ROOT, package_root
from image_correction.qwen21_artifacts import (
    Qwen21AcquisitionSettings,
    Qwen21Component,
    Qwen21PackageSettings,
)
from tests.support.module_view import ModuleView

_PAYLOAD = b"test-owned qwen metadata"
_DEADLINES = {
    "head_timeout_seconds": 1,
    "read_idle_timeout_seconds": 1,
    "operation_deadline_seconds": 3.0,
    "lock_timeout_seconds": 1.0,
    "stale_lock_seconds": 1.0,
    "lock_poll_seconds": 0.05,
    "teardown_seconds": 10.0,
}


def _settings(root: Path, *, network: bool = False, token: bool = False) -> Qwen21PackageSettings:
    return Qwen21PackageSettings(
        paths=ProjectPaths(root),
        official_destination="models/q21/official",
        transformer_destination="models/q21/transformer",
        text_encoder_destination="models/q21/encoder",
        vae_destination="models/q21/vae",
        allow_network=network,
        download_missing=network,
        authentication=DownloadAuthentication.TOKEN if token else DownloadAuthentication.ANONYMOUS,
        # Test-owned path shape only; no test ever loads a credential.
        token_path=".secrets/test-owned-token" if token else None,
        acquisition=Qwen21AcquisitionSettings(**_DEADLINES),  # type: ignore[arg-type]
    )


def _write_profile(settings: Qwen21PackageSettings) -> str:
    profile = settings.paths.root / "configs" / "q21.json"
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "official_destination": settings.official_destination,
                "transformer_destination": settings.transformer_destination,
                "text_encoder_destination": settings.text_encoder_destination,
                "vae_destination": settings.vae_destination,
                "allow_network": settings.allow_network,
                "download_missing": settings.download_missing,
                "authentication": settings.authentication.value,
                "token_path": settings.token_path,
                "acquisition": _DEADLINES,
            }
        ),
        encoding="utf-8",
    )
    return "configs/q21.json"


@pytest.fixture
def tiny_official(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        qwen21_artifacts,
        "_OFFICIAL_FILES",
        (
            (
                ArtifactRole.MODEL_CONFIG,
                "model_index.json",
                len(_PAYLOAD),
                hashlib.sha256(_PAYLOAD).hexdigest(),
            ),
        ),
    )


def _place_official(settings: Qwen21PackageSettings) -> None:
    directory = settings.paths.resolve(
        settings.official_destination, approved_directories={"models"}
    )
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model_index.json").write_bytes(_PAYLOAD)


@pytest.mark.usefixtures("tiny_official")
def test_local_manifest_is_verified_before_any_acquisition(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    profile = _write_profile(settings)
    _place_official(settings)

    def forbidden(*_args: object) -> list[str]:
        raise AssertionError("verified local artifacts must not start a child")

    outcomes = acquisition.acquire_qwen21_package(
        settings,
        profile,
        allow_download=False,
        use_hf_token=False,
        components=(Qwen21Component.OFFICIAL,),
        child_argv=forbidden,
    )
    assert [item.status for item in outcomes] == ["verified_local"]
    assert outcomes[0].component is Qwen21Component.OFFICIAL


@pytest.mark.usefixtures("tiny_official")
def test_missing_manifest_requires_the_flag_and_the_profile_policy(project_tmp: Path) -> None:
    settings = _settings(project_tmp)
    profile = _write_profile(settings)
    with pytest.raises(acquisition.Qwen21AcquisitionError) as missing:
        acquisition.acquire_qwen21_package(
            settings,
            profile,
            allow_download=False,
            use_hf_token=False,
            components=(Qwen21Component.OFFICIAL,),
        )
    assert missing.value.code == "setup_required"
    with pytest.raises(acquisition.Qwen21AcquisitionError, match="does not permit") as policy:
        acquisition.acquire_qwen21_package(
            settings,
            profile,
            allow_download=True,
            use_hf_token=False,
            components=(Qwen21Component.OFFICIAL,),
        )
    assert policy.value.code == "setup_required"


@pytest.mark.usefixtures("tiny_official")
def test_acquired_manifest_is_reverified_offline(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(project_tmp, network=True)
    profile = _write_profile(settings)
    calls: list[Qwen21Component] = []

    def child(
        child_settings: Qwen21PackageSettings,
        _profile: Path,
        component: Qwen21Component,
        _argv: object,
    ) -> None:
        calls.append(component)
        _place_official(child_settings)

    monkeypatch.setattr(acquisition, "_run_acquisition_child", child)
    outcomes = acquisition.acquire_qwen21_package(
        settings,
        profile,
        allow_download=True,
        use_hf_token=False,
        components=(Qwen21Component.OFFICIAL,),
    )
    assert calls == [Qwen21Component.OFFICIAL]
    assert [item.status for item in outcomes] == ["acquired"]

    monkeypatch.setattr(acquisition, "_run_acquisition_child", lambda *_args: None)
    # The child "succeeds" but leaves nothing: the parent's offline re-check fails.
    shutil.rmtree(project_tmp / "models" / "q21" / "official")
    with pytest.raises(acquisition.Qwen21AcquisitionError) as failed:
        acquisition.acquire_qwen21_package(
            settings,
            profile,
            allow_download=True,
            use_hf_token=False,
            components=(Qwen21Component.OFFICIAL,),
        )
    assert failed.value.code == "verification_failed"


@pytest.fixture
def venv_root(project_tmp: Path) -> Path:
    """A test-owned project root whose ``.venv`` launches the running interpreter.

    The supervisor only accepts ``<root>/.venv``; a worktree does not carry one, so the
    real-child tests own a minimal one instead of depending on the checkout layout.
    """

    scripts = project_tmp / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")
    scripts.mkdir(parents=True)
    if sys.platform == "win32":
        # The venv launcher resolves the base interpreter through the adjacent pyvenv.cfg.
        shutil.copy2(Path(sys.prefix) / "Scripts" / "python.exe", scripts / "python.exe")
        shutil.copy2(Path(sys.prefix) / "pyvenv.cfg", project_tmp / ".venv" / "pyvenv.cfg")
    else:
        (scripts / "python").symlink_to(Path(sys.executable))
        (project_tmp / ".venv" / "pyvenv.cfg").write_text(
            "include-system-site-packages = false\n", encoding="utf-8"
        )
    return project_tmp


def test_child_environment_is_project_local_and_credential_free(venv_root: Path) -> None:
    settings = _settings(venv_root)
    environment = acquisition.acquisition_child_environment(settings)
    for name in ("TEMP", "TMP", "HF_HOME", "HF_HUB_CACHE", "USERPROFILE", "APPDATA"):
        assert Path(environment[name]).resolve().is_relative_to(venv_root.resolve())
    assert "HF_TOKEN" not in environment
    assert environment["HF_HUB_DISABLE_IMPLICIT_TOKEN"] == "1"
    assert environment["HF_HUB_ETAG_TIMEOUT"] == "1"
    assert environment["HF_HUB_DOWNLOAD_TIMEOUT"] == "1"
    assert environment["PYTHONNOUSERSITE"] == "1"


@pytest.fixture
def owned_run_records(venv_root: Path) -> Iterator[Path]:
    """Remove the run records a real-child test creates under its test-owned root."""

    runs = venv_root / ".tmp" / "qwen21-acquisition" / "runs"
    before = set(runs.iterdir()) if runs.is_dir() else set()
    yield runs
    if runs.is_dir():
        for created in set(runs.iterdir()) - before:
            shutil.rmtree(created, ignore_errors=True)


def _child_script(code: str) -> acquisition.ChildArgvFactory:
    def build(python: Path, _profile: Path, _component: Qwen21Component, result: Path) -> list[str]:
        return [str(python), "-c", code.replace("RESULT", repr(str(result)))]

    return build


@pytest.mark.skipif(sys.platform not in {"win32", "linux"}, reason="owned child platforms only")
@pytest.mark.usefixtures("owned_run_records")
def test_operation_deadline_terminates_the_owned_child(venv_root: Path) -> None:
    settings = _settings(venv_root)
    profile = venv_root / "configs" / "qwen21-package.example.json"
    started = time.monotonic()
    with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
        acquisition._run_acquisition_child(
            settings,
            profile,
            Qwen21Component.OFFICIAL,
            _child_script("import time; time.sleep(60)"),
        )
    assert caught.value.code == "deadline_exceeded"
    assert time.monotonic() - started < 30


@pytest.mark.skipif(sys.platform not in {"win32", "linux"}, reason="owned child platforms only")
@pytest.mark.usefixtures("owned_run_records")
def test_child_failure_code_is_reported(venv_root: Path) -> None:
    settings = replace(
        _settings(venv_root),
        acquisition=Qwen21AcquisitionSettings(**{**_DEADLINES, "operation_deadline_seconds": 60.0}),
    )
    profile = venv_root / "configs" / "qwen21-package.example.json"
    script = (
        "import json, sys; open(RESULT, 'w').write(json.dumps("
        "{'status': 'failed', 'code': 'setup_required'})); sys.exit(2)"
    )
    with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
        acquisition._run_acquisition_child(
            settings, profile, Qwen21Component.OFFICIAL, _child_script(script)
        )
    assert caught.value.code == "setup_required"
    with pytest.raises(acquisition.Qwen21AcquisitionError) as silent:
        acquisition._run_acquisition_child(
            settings, profile, Qwen21Component.OFFICIAL, _child_script("pass")
        )
    assert silent.value.code == "acquisition_failed"


def _stub_linux_ownership(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """In-process child calls must not arm PR_SET_PDEATHSIG on the pytest process itself."""

    owners: list[int] = []
    monkeypatch.setattr(acquisition, "establish_linux_parent_death", owners.append)
    return owners


@pytest.fixture
def child_cwd(project_tmp: Path) -> Iterator[Path]:
    """Run in the scratch directory and leave it before the scratch fixture removes it.

    ``monkeypatch.chdir`` is undone after ``project_tmp`` teardown here (an earlier
    autouse fixture owns the monkeypatch), so Windows refuses to remove the live cwd.
    """

    previous = Path.cwd()
    os.chdir(project_tmp)
    try:
        yield project_tmp
    finally:
        os.chdir(previous)


@pytest.mark.usefixtures("tiny_official", "child_cwd")
def test_child_entry_point_reports_disabled_download(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    owners = _stub_linux_ownership(monkeypatch)
    # As launched: the parent names its package root.
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    settings = _settings(project_tmp)
    profile = _write_profile(settings)
    (project_tmp / ".tmp").mkdir()
    status = acquisition.main(
        [
            "--child",
            "--parent-pid",
            str(os.getpid()),
            "--profile",
            profile,
            "--component",
            "official",
            "--result",
            ".tmp/result.json",
        ]
    )
    assert status == 2
    result = json.loads((project_tmp / ".tmp" / "result.json").read_text(encoding="utf-8"))
    assert result == {"status": "failed", "code": "setup_required"}
    assert owners == ([os.getpid()] if sys.platform == "linux" else [])

    _place_official(settings)
    assert (
        acquisition.main(
            [
                "--child",
                "--parent-pid",
                str(os.getpid()),
                "--profile",
                profile,
                "--component",
                "official",
                "--result",
                ".tmp/result.json",
            ]
        )
        == 0
    )
    result = json.loads((project_tmp / ".tmp" / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "acquired"


def test_result_reader_is_bounded(project_tmp: Path) -> None:
    path = project_tmp / "result.json"
    assert acquisition._read_result(path) == {}
    path.write_text("[]", encoding="utf-8")
    assert acquisition._read_result(path) == {}
    path.write_text("x" * 5_000, encoding="utf-8")
    assert acquisition._read_result(path) == {}
    path.write_text('{"status": "acquired"}', encoding="utf-8")
    assert acquisition._read_result(path) == {"status": "acquired"}


@pytest.mark.skipif(sys.platform not in {"win32", "linux"}, reason="owned child platforms only")
def test_successful_child_run_record_is_removed(venv_root: Path, owned_run_records: Path) -> None:
    settings = replace(
        _settings(venv_root),
        acquisition=Qwen21AcquisitionSettings(**{**_DEADLINES, "operation_deadline_seconds": 60.0}),
    )
    profile = venv_root / "configs" / "qwen21-package.example.json"
    before = set(owned_run_records.iterdir()) if owned_run_records.is_dir() else set()
    script = "import json; open(RESULT, 'w').write(json.dumps({'status': 'acquired'}))"
    acquisition._run_acquisition_child(
        settings, profile, Qwen21Component.OFFICIAL, _child_script(script)
    )
    assert set(owned_run_records.iterdir()) == before


def _no_child(*_args: object) -> list[str]:
    raise AssertionError("this path must fail before a child starts")


@pytest.mark.usefixtures("tiny_official")
def test_token_use_needs_the_flag_the_download_and_a_token_profile(project_tmp: Path) -> None:
    anonymous = _settings(project_tmp, network=True)
    profile = _write_profile(anonymous)
    cases: tuple[tuple[Qwen21PackageSettings, bool, bool], ...] = (
        (anonymous, False, True),  # --use-hf-token without --download
        (anonymous, True, True),  # anonymous profile with --use-hf-token
        (_settings(project_tmp, network=True, token=True), True, False),  # token profile, no flag
    )
    for settings, download, token in cases:
        with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
            acquisition.acquire_qwen21_package(
                settings,
                profile,
                allow_download=download,
                use_hf_token=token,
                components=(Qwen21Component.OFFICIAL,),
                child_argv=_no_child,
            )
        assert caught.value.code == "credential_not_authorized"
    with pytest.raises(acquisition.Qwen21AcquisitionError) as flags:
        acquisition.acquire_qwen21_package(
            anonymous,
            profile,
            allow_download=1,  # type: ignore[arg-type]
            use_hf_token=False,
            components=(Qwen21Component.OFFICIAL,),
        )
    assert flags.value.code == "setup_required"


@pytest.mark.usefixtures("tiny_official")
def test_token_flag_reaches_only_the_acquisition_child(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(project_tmp, network=True, token=True)
    profile = _write_profile(settings)
    argv: list[str] = []

    def child(
        child_settings: Qwen21PackageSettings,
        profile_path: Path,
        component: Qwen21Component,
        factory: acquisition.ChildArgvFactory,
    ) -> None:
        argv.extend(factory(Path("python"), profile_path, component, Path("result.json")))
        _place_official(child_settings)

    monkeypatch.setattr(acquisition, "_run_acquisition_child", child)
    outcomes = acquisition.acquire_qwen21_package(
        settings,
        profile,
        allow_download=True,
        use_hf_token=True,
        components=(Qwen21Component.OFFICIAL,),
    )
    assert [item.status for item in outcomes] == ["acquired"]
    assert argv[-1] == "--use-hf-token"
    anonymous_argv = acquisition._default_child_argv(
        Path("python"), Path("p.json"), Qwen21Component.OFFICIAL, Path("r.json")
    )
    assert "--use-hf-token" not in anonymous_argv


@pytest.mark.usefixtures("tiny_official")
def test_corrupt_local_component_is_reported_as_invalid_not_missing(project_tmp: Path) -> None:
    for network in (False, True):
        root = project_tmp / f"network-{network}"
        root.mkdir()
        settings = _settings(root, network=network)
        profile = _write_profile(settings)
        _place_official(settings)
        tampered = settings.paths.root / "models" / "q21" / "official" / "model_index.json"
        tampered.write_bytes(_PAYLOAD[:-1] + b"X")
        with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
            acquisition.acquire_qwen21_package(
                settings,
                profile,
                allow_download=network,
                use_hf_token=False,
                components=(Qwen21Component.OFFICIAL,),
                child_argv=_no_child,
            )
        assert caught.value.code == "invalid_local_artifact"
        assert "corrupt or unverified" in str(caught.value)
        assert "missing" not in str(caught.value)


def test_destination_content_probe_distinguishes_absent_empty_and_present(
    project_tmp: Path,
) -> None:
    settings = _settings(project_tmp)
    destination = project_tmp / "models" / "q21" / "vae"
    assert not acquisition._destination_has_content(settings, Qwen21Component.VAE)
    destination.mkdir(parents=True)
    assert not acquisition._destination_has_content(settings, Qwen21Component.VAE)
    (destination / "partial.bin").write_bytes(b"x")
    assert acquisition._destination_has_content(settings, Qwen21Component.VAE)
    shutil.rmtree(destination)
    destination.write_bytes(b"not a directory")
    assert acquisition._destination_has_content(settings, Qwen21Component.VAE)


class _FakeChild:
    """Test double for an owned child whose exit and teardown are scripted."""

    def __init__(
        self,
        *,
        running: bool = False,
        returncode: int = 0,
        wait_error: BaseException | None = None,
    ) -> None:
        self.running = running
        self.returncode = returncode
        self.wait_error = wait_error
        self.pid = 4242
        self.killed = False

    def poll(self) -> int | None:
        return None if self.running else self.returncode

    def kill(self) -> None:
        self.killed = True
        self.running = False

    def wait(self, timeout: float) -> int:
        assert timeout > 0
        if self.wait_error is not None:
            raise self.wait_error
        return self.returncode


class _FakeJob:
    def __init__(self, terminate_error: BaseException | None = None) -> None:
        self.terminate_error = terminate_error
        self.terminated = False
        self.closed = False

    def terminate(self) -> None:
        self.terminated = True
        if self.terminate_error is not None:
            raise self.terminate_error

    def close(self) -> None:
        self.closed = True


def test_reap_terminates_a_live_child_and_maps_teardown_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = _FakeJob()
    live = _FakeChild(running=True)
    acquisition._reap(live, job, 1.0)  # type: ignore[arg-type]
    assert job.terminated and job.closed

    monkeypatch.setattr(acquisition, "sys", SimpleNamespace(platform="darwin"))
    other = _FakeChild(running=True)
    acquisition._reap(other, None, 1.0)  # type: ignore[arg-type]
    assert other.killed

    killed: list[tuple[int, int]] = []

    def killpg(pid: int, signal_number: int) -> None:
        killed.append((pid, signal_number))
        raise ProcessLookupError

    monkeypatch.setattr(acquisition, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(acquisition, "signal", SimpleNamespace(SIGKILL=9))
    monkeypatch.setattr(acquisition, "os", ModuleView(acquisition.os, killpg=killpg))
    acquisition._reap(_FakeChild(running=True), None, 1.0)  # type: ignore[arg-type]
    assert killed == [(4242, 9)]

    stuck = _FakeChild(wait_error=subprocess.TimeoutExpired("child", 1.0))
    closing = _FakeJob()
    with pytest.raises(acquisition.Qwen21AcquisitionError) as timeout:
        acquisition._reap(stuck, closing, 1.0)  # type: ignore[arg-type]
    assert timeout.value.code == "teardown_failed"
    assert closing.closed
    failing = _FakeJob(terminate_error=OSError("job handle is gone"))
    with pytest.raises(acquisition.Qwen21AcquisitionError) as terminate:
        acquisition._reap(_FakeChild(running=True), failing, 1.0)  # type: ignore[arg-type]
    assert terminate.value.code == "teardown_failed"
    assert failing.closed
    acquisition._reap(None, None, 1.0)


def _fake_parent(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    monkeypatch.setattr(acquisition, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(acquisition, "_project_python", lambda _root: Path(sys.executable))


def _argv(_python: Path, _profile: Path, _component: Qwen21Component, result: Path) -> list[str]:
    return ["fake-child", str(result)]


def test_parent_rejects_an_unsupported_platform_before_any_child(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_parent(monkeypatch, "darwin")
    settings = _settings(project_tmp)
    with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
        acquisition._run_acquisition_child(
            settings, project_tmp / "profile.json", Qwen21Component.VAE, _argv
        )
    assert caught.value.code == "unsupported_runtime"


def test_parent_maps_job_creation_failure(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_parent(monkeypatch, "win32")

    def no_job() -> None:
        raise OSError("job objects are unavailable")

    monkeypatch.setattr(acquisition, "WindowsJob", no_job)
    with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
        acquisition._run_acquisition_child(
            _settings(project_tmp), project_tmp / "profile.json", Qwen21Component.VAE, _argv
        )
    assert caught.value.code == "unsupported_runtime"


def test_linux_parent_owns_a_session_child_and_removes_its_run_record(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_parent(monkeypatch, "linux")
    launched: list[dict[str, Any]] = []

    def popen(argv: list[str], **options: Any) -> _FakeChild:
        launched.append(options)
        Path(argv[1]).write_text(json.dumps({"status": "acquired"}), encoding="utf-8")
        return _FakeChild()

    monkeypatch.setattr(
        acquisition,
        "subprocess",
        SimpleNamespace(
            Popen=popen, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired
        ),
    )
    settings = _settings(project_tmp)
    acquisition._run_acquisition_child(
        settings, project_tmp / "profile.json", Qwen21Component.VAE, _argv
    )
    assert launched[0]["start_new_session"] is True
    assert launched[0]["shell"] is False
    runs = project_tmp / ".tmp" / "qwen21-acquisition" / "runs"
    assert list(runs.iterdir()) == []

    def failing_popen(argv: list[str], **_options: Any) -> _FakeChild:
        Path(argv[1]).write_text(json.dumps({"status": "failed", "code": "x"}), encoding="utf-8")
        return _FakeChild(returncode=2)

    monkeypatch.setattr(
        acquisition,
        "subprocess",
        SimpleNamespace(
            Popen=failing_popen,
            DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired,
        ),
    )
    with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
        acquisition._run_acquisition_child(
            settings, project_tmp / "profile.json", Qwen21Component.VAE, _argv
        )
    assert caught.value.code == "x"
    kept = list(runs.iterdir())
    assert len(kept) == 1 and (kept[0] / "child-vae.log").is_file()


def test_parent_reports_a_timeout_after_terminating_a_linux_child(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_parent(monkeypatch, "linux")
    child = _FakeChild(running=True)
    monkeypatch.setattr(
        acquisition,
        "subprocess",
        SimpleNamespace(
            Popen=lambda _argv, **_options: child,
            DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired,
        ),
    )
    monkeypatch.setattr(acquisition, "signal", SimpleNamespace(SIGKILL=9))

    def killpg(_pid: int, _signal: int) -> None:
        child.running = False

    monkeypatch.setattr(acquisition, "os", ModuleView(acquisition.os, killpg=killpg))
    monkeypatch.setattr(acquisition, "_POLL_SECONDS", 0.01)
    settings = replace(
        _settings(project_tmp),
        acquisition=Qwen21AcquisitionSettings(
            **{**_DEADLINES, "operation_deadline_seconds": 1.5, "read_idle_timeout_seconds": 1}
        ),
    )
    with pytest.raises(acquisition.Qwen21AcquisitionError) as caught:
        acquisition._run_acquisition_child(
            settings, project_tmp / "profile.json", Qwen21Component.VAE, _argv
        )
    assert caught.value.code == "deadline_exceeded"
    assert not child.running


@pytest.mark.usefixtures("child_cwd")
def test_child_entry_point_maps_package_and_bootstrap_failures(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_linux_ownership(monkeypatch)
    monkeypatch.setenv(PARENT_PACKAGE_ROOT, str(package_root()))
    settings = _settings(project_tmp)
    profile = _write_profile(settings)
    (project_tmp / ".tmp").mkdir()
    arguments = [
        "--child",
        "--parent-pid",
        str(os.getpid()),
        "--profile",
        profile,
        "--component",
        "vae",
        "--result",
        ".tmp/result.json",
    ]
    from image_correction.model_artifacts import ArtifactBootstrapError
    from image_correction.qwen21_artifacts import Qwen21PackageError

    for error, code in (
        (Qwen21PackageError("credential_not_authorized", "x"), "credential_not_authorized"),
        (ArtifactBootstrapError("x"), "acquisition_failed"),
    ):

        def raising(*_args: object, _error: BaseException = error, **_kwargs: object) -> None:
            raise _error

        monkeypatch.setattr(acquisition, "ensure_qwen21_component", raising)
        assert acquisition.main(arguments) == 2
        result = json.loads((project_tmp / ".tmp" / "result.json").read_text(encoding="utf-8"))
        assert result == {"status": "failed", "code": code}
