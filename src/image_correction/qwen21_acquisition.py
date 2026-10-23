"""Deadline-bounded Qwen-Image-2.1 package acquisition in an owned child process.

The parent verifies every pinned manifest offline first. Only a missing manifest,
under an explicit download policy and an explicit command flag, is acquired, and
each acquisition runs in a fresh project-``.venv`` child that the parent owns
(a Windows Job Object or a Linux process group). The parent enforces the profile's
whole-operation deadline on that child's wall clock and terminates the complete
process tree when it expires; the Hub HEAD and read-idle timeouts only bound one
request or one stalled read inside the child.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal
from uuid import uuid4

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.wait_limits import bounded_wait

from .model_artifacts import (
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloadDisabledError,
    ArtifactManifestError,
    ArtifactVerificationError,
    DownloadAuthentication,
    DownloadPolicy,
    HuggingFaceHubDownloader,
    InterProcessArtifactLock,
    VerifiedArtifactSet,
)
from .paths import ProjectPaths, resolve_project_path
from .process_origin import child_origin_environment, child_origin_refusal
from .qwen21_artifacts import (
    Qwen21Component,
    Qwen21PackageError,
    Qwen21PackageSettings,
    ensure_qwen21_component,
    qwen21_component_manifest,
)
from .sam3_process_ownership import (
    ProcessOwnershipError,
    WindowsJob,
    WindowsOwnedProcess,
    establish_linux_parent_death,
)

# Bounded wire format of the child's single result file (parser-bound).
_MAX_RESULT_BYTES = 4_096
# Poll cadence of the parent's deadline loop; it only bounds reaction latency.
_POLL_SECONDS = 0.25
# Safety-bound, not configuration: the supervisor's own run records and child
# temporary files must stay inside the project (AGENTS.md section 6). The path is
# fixed under ``.tmp`` like ``.tmp/model-bootstrap`` and is resolved with project
# containment; artifact destinations stay configurable in the package profile.
_ACQUISITION_ROOT = ".tmp/qwen21-acquisition"


class Qwen21AcquisitionError(RuntimeError):
    """A pinned component could not be verified or acquired within policy."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Qwen21AcquisitionOutcome:
    component: Qwen21Component
    status: Literal["verified_local", "acquired"]
    manifest_sha256: str
    elapsed_seconds: float


ChildArgvFactory = Callable[[Path, Path, Qwen21Component, Path], list[str]]


def acquire_qwen21_package(
    settings: Qwen21PackageSettings,
    profile_path: str | Path,
    *,
    allow_download: bool,
    use_hf_token: bool,
    components: Sequence[Qwen21Component] = tuple(Qwen21Component),
    child_argv: ChildArgvFactory | None = None,
) -> tuple[Qwen21AcquisitionOutcome, ...]:
    """Verify each selected manifest offline, acquiring only what is missing.

    ``allow_download`` and ``use_hf_token`` are the explicit command flags; the
    profile must also permit network access and download, and a credential is loaded
    only when the profile declares token authentication and ``use_hf_token`` is set.
    Offline verification never loads a credential. A failure never substitutes
    another artifact.
    """

    if type(allow_download) is not bool or type(use_hf_token) is not bool:
        raise Qwen21AcquisitionError("setup_required", "Qwen bootstrap flags must be boolean.")
    if use_hf_token and not allow_download:
        raise Qwen21AcquisitionError(
            "credential_not_authorized", "--use-hf-token is valid only with --download."
        )
    if allow_download and not (settings.allow_network and settings.download_missing):
        raise Qwen21AcquisitionError(
            "setup_required", "The Qwen package profile does not permit downloads."
        )
    if allow_download and use_hf_token != (settings.authentication is DownloadAuthentication.TOKEN):
        raise Qwen21AcquisitionError(
            "credential_not_authorized",
            "Qwen token use needs both a token-authentication profile and --use-hf-token.",
        )
    profile = settings.paths.resolve(
        profile_path, approved_directories={"configs"}, require_exists=True
    )
    outcomes: list[Qwen21AcquisitionOutcome] = []
    for component in components:
        started = time.monotonic()
        try:
            verified = _verify_offline(settings, component)
        except (ArtifactVerificationError, ArtifactDownloadDisabledError):
            verified = None
            if _destination_has_content(settings, component):
                # Present but not the pinned bytes: corrupt, partial or unverified.
                # It is never replaced automatically and is not reported as missing.
                raise Qwen21AcquisitionError(
                    "invalid_local_artifact",
                    f"Local Qwen {component.value} artifacts are present but corrupt or "
                    "unverified against the pinned manifest; restore the pinned files or "
                    "remove that directory, then rerun qwen21-bootstrap.",
                ) from None
        except (ArtifactBootstrapError, ArtifactManifestError, OSError):
            raise Qwen21AcquisitionError(
                "invalid_local_artifact",
                f"Local Qwen {component.value} artifacts are present but invalid.",
            ) from None
        if verified is not None:
            outcomes.append(
                Qwen21AcquisitionOutcome(
                    component,
                    "verified_local",
                    verified.manifest_sha256,
                    time.monotonic() - started,
                )
            )
            continue
        if not allow_download:
            raise Qwen21AcquisitionError(
                "setup_required",
                f"Qwen {component.value} artifacts are missing; run qwen21-bootstrap "
                "--download with a profile that permits network acquisition.",
            )
        _run_acquisition_child(
            settings,
            profile,
            component,
            child_argv or partial(_default_child_argv, use_hf_token=use_hf_token),
        )
        try:
            verified = _verify_offline(settings, component)
        except (ArtifactBootstrapError, ArtifactManifestError, OSError):
            raise Qwen21AcquisitionError(
                "verification_failed",
                f"Acquired Qwen {component.value} artifacts failed verification.",
            ) from None
        outcomes.append(
            Qwen21AcquisitionOutcome(
                component, "acquired", verified.manifest_sha256, time.monotonic() - started
            )
        )
    return tuple(outcomes)


def _verify_offline(
    settings: Qwen21PackageSettings, component: Qwen21Component
) -> VerifiedArtifactSet:
    manifest = qwen21_component_manifest(settings, component)
    return ArtifactBootstrapper(
        paths=settings.paths,
        downloader=HuggingFaceHubDownloader(),
        policy=DownloadPolicy(),
    ).ensure(manifest)


def _destination_has_content(settings: Qwen21PackageSettings, component: Qwen21Component) -> bool:
    manifest = qwen21_component_manifest(settings, component)
    destination = settings.paths.resolve(manifest.destination, approved_directories={"models"})
    if not destination.exists():
        return False
    if destination.is_symlink() or not destination.is_dir():
        return True
    return next(destination.iterdir(), None) is not None


def _default_child_argv(
    python: Path,
    profile: Path,
    component: Qwen21Component,
    result: Path,
    *,
    use_hf_token: bool = False,
) -> list[str]:
    return [
        str(python),
        "-m",
        "image_correction.qwen21_acquisition",
        "--child",
        "--parent-pid",
        str(os.getpid()),
        "--profile",
        str(profile),
        "--component",
        component.value,
        "--result",
        str(result),
        *(("--use-hf-token",) if use_hf_token else ()),
    ]


def acquisition_child_environment(settings: Qwen21PackageSettings) -> dict[str, str]:
    """Build a credential-free child environment with project-local caches only."""

    root = settings.paths.root
    environment: dict[str, str] = {}
    for name in ("SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "LANG", "LC_ALL"):
        if name in os.environ and name.casefold() not in {key.casefold() for key in environment}:
            environment[name] = os.environ[name]
    locations = {
        "TEMP": f"{_ACQUISITION_ROOT}/tmp",
        "TMP": f"{_ACQUISITION_ROOT}/tmp",
        "TMPDIR": f"{_ACQUISITION_ROOT}/tmp",
        "HF_HOME": ".cache/qwen21-acquisition/hf-home",
        "HF_HUB_CACHE": ".cache/qwen21-acquisition/hub",
        "HF_XET_CACHE": ".cache/qwen21-acquisition/xet",
        "XDG_CACHE_HOME": ".cache/qwen21-acquisition/xdg",
        "PYTHONPYCACHEPREFIX": ".cache/qwen21-acquisition/pycache",
        "USERPROFILE": ".cache/qwen21-acquisition/home",
        "HOME": ".cache/qwen21-acquisition/home",
        "APPDATA": ".cache/qwen21-acquisition/appdata",
        "LOCALAPPDATA": ".cache/qwen21-acquisition/localappdata",
    }
    for name, configured in locations.items():
        path = resolve_project_path(root, configured)
        path.mkdir(parents=True, exist_ok=True)
        environment[name] = str(resolve_project_path(root, path, require_exists=True))
    executable = _project_python(root)
    search_path = [str(executable.parent)]
    if sys.platform == "win32" and environment.get("SystemRoot"):
        search_path.append(str(Path(environment["SystemRoot"]) / "System32"))
    elif sys.platform != "win32":
        search_path.extend(("/usr/bin", "/bin"))
    environment.update(
        PATH=os.pathsep.join(search_path),
        PYTHONNOUSERSITE="1",
        PYTHONUNBUFFERED="1",
        PYTHONUTF8="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        HF_HUB_DISABLE_XET="1",
        DO_NOT_TRACK="1",
        HF_HUB_ETAG_TIMEOUT=str(settings.acquisition.head_timeout_seconds),
        HF_HUB_DOWNLOAD_TIMEOUT=str(settings.acquisition.read_idle_timeout_seconds),
        **child_origin_environment(),
    )
    return environment


def _project_python(root: Path) -> Path:
    from .editor_process import project_editor_python

    return project_editor_python(root)


def _run_acquisition_child(
    settings: Qwen21PackageSettings,
    profile: Path,
    component: Qwen21Component,
    child_argv: ChildArgvFactory | None,
) -> None:
    """Run one owned child; its run record is removed on success, kept on failure."""

    root = settings.paths.root
    run_directory = resolve_project_path(root, f"{_ACQUISITION_ROOT}/runs/{uuid4().hex}")
    run_directory.mkdir(parents=True)
    result_path = run_directory / "result.json"
    log_path = run_directory / f"child-{component.value}.log"
    python = _project_python(root)
    argv = (child_argv or _default_child_argv)(python, profile, component, result_path)
    environment = acquisition_child_environment(settings)
    acquisition = settings.acquisition
    job: WindowsJob | None = None
    child: subprocess.Popen[bytes] | WindowsOwnedProcess | None = None
    timed_out = False
    with log_path.open("xb") as log:
        try:
            if sys.platform == "win32":
                job = WindowsJob()
                child = job.spawn_project_python(
                    project_root=root,
                    argv=argv,
                    cwd=root,
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=log,
                    creationflags=_creation_flags(),
                    cleanup_timeout_seconds=acquisition.teardown_seconds,
                )
            elif sys.platform == "linux":
                child = subprocess.Popen(
                    argv,
                    cwd=root,
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=log,
                    shell=False,
                    close_fds=True,
                    start_new_session=True,
                )
            else:
                raise Qwen21AcquisitionError(
                    "unsupported_runtime", "Qwen acquisition supports Windows and Linux."
                )
            deadline = time.monotonic() + acquisition.operation_deadline_seconds
            while child.poll() is None:
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                time.sleep(_POLL_SECONDS)
        except (ProcessOwnershipError, OSError):
            raise Qwen21AcquisitionError(
                "unsupported_runtime", "Qwen acquisition child ownership failed."
            ) from None
        finally:
            _reap(child, job, acquisition.teardown_seconds)
    if timed_out:
        raise Qwen21AcquisitionError(
            "deadline_exceeded",
            f"Qwen {component.value} acquisition exceeded "
            f"{acquisition.operation_deadline_seconds} s; the child tree was terminated. "
            "An interrupted staging directory is removed by the next locked bootstrap.",
        )
    assert child is not None
    result = _read_result(result_path)
    if child.returncode != 0 or result.get("status") != "acquired":
        code = result.get("code")
        raise Qwen21AcquisitionError(
            code if isinstance(code, str) and code else "acquisition_failed",
            f"Qwen {component.value} acquisition child failed; see {log_path.name}.",
        )
    shutil.rmtree(run_directory, ignore_errors=True)


def _reap(
    child: subprocess.Popen[bytes] | WindowsOwnedProcess | None,
    job: WindowsJob | None,
    teardown_seconds: float,
) -> None:
    try:
        if child is not None and child.poll() is None:
            if job is not None:
                job.terminate()
            elif sys.platform == "linux":
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
            else:
                child.kill()
        if child is not None:
            child.wait(timeout=bounded_wait(teardown_seconds))
    except subprocess.TimeoutExpired:
        raise Qwen21AcquisitionError(
            "teardown_failed",
            f"The Qwen acquisition child did not exit within {teardown_seconds} s.",
        ) from None
    except (ProcessOwnershipError, OSError):
        raise Qwen21AcquisitionError(
            "teardown_failed", "The Qwen acquisition child tree could not be terminated."
        ) from None
    finally:
        if isinstance(child, WindowsOwnedProcess):
            child.close()
        if job is not None:
            job.close()


def _read_result(path: Path) -> dict[str, object]:
    try:
        if not path.is_file() or path.stat().st_size > _MAX_RESULT_BYTES:
            return {}
        raw = loads_bounded(path.read_text(encoding="utf-8"), max_depth=MAX_STORED_JSON_DEPTH)
    except JsonDepthError:
        raise Qwen21AcquisitionError(
            "invalid_result", "acquisition result nesting is invalid"
        ) from None
    except (OSError, UnicodeError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _creation_flags() -> int:
    value = getattr(subprocess, "CREATE_NO_WINDOW", None)
    if type(value) is not int:
        raise ProcessOwnershipError("Windows hidden-child launch capability is unavailable")
    return value


def _remove_download_cache(settings: Qwen21PackageSettings, manifest_sha256: str) -> None:
    """Drop the Hub cache copy once the verified file has been promoted."""

    paths = settings.paths
    cache = paths.resolve(f".cache/models/{manifest_sha256}", approved_directories={".cache"})
    lock_path = paths.resolve(
        f".tmp/model-bootstrap/locks/{manifest_sha256}.lock", approved_directories={".tmp"}
    )
    acquisition = settings.acquisition
    with InterProcessArtifactLock(
        lock_path,
        timeout_seconds=acquisition.lock_timeout_seconds,
        stale_after_seconds=acquisition.stale_lock_seconds,
        poll_interval_seconds=acquisition.lock_poll_seconds,
    ):
        shutil.rmtree(cache, ignore_errors=True)


def _write_result(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8", newline="\n")


def _run_child(arguments: argparse.Namespace) -> int:
    if (refused := child_origin_refusal()) is not None:
        return refused
    if sys.platform == "linux":
        establish_linux_parent_death(arguments.parent_pid)
    paths = ProjectPaths(Path.cwd())
    result = paths.resolve(arguments.result, approved_directories={".tmp"})
    try:
        settings = Qwen21PackageSettings.from_file(paths, arguments.profile)
        component = Qwen21Component(arguments.component)
        verified = ensure_qwen21_component(
            settings, component, use_hf_token=bool(arguments.use_hf_token)
        )
        _remove_download_cache(settings, verified.manifest_sha256)
    except Qwen21PackageError as error:
        _write_result(result, {"status": "failed", "code": error.code})
        return 2
    except ArtifactDownloadDisabledError:
        _write_result(result, {"status": "failed", "code": "setup_required"})
        return 2
    except (ArtifactBootstrapError, ArtifactManifestError, ArtifactVerificationError, OSError):
        _write_result(result, {"status": "failed", "code": "acquisition_failed"})
        return 2
    _write_result(
        result,
        {
            "status": "acquired",
            "component": component.value,
            "manifest_sha256": verified.manifest_sha256,
        },
    )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m image_correction.qwen21_acquisition")
    parser.add_argument("--child", action="store_true", required=True)
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--component", choices=[item.value for item in Qwen21Component])
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--use-hf-token", action="store_true")
    return _run_child(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
