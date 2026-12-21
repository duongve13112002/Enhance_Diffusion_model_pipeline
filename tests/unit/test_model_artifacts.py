from __future__ import annotations

import errno
import hashlib
import json
import os
import time
import traceback
import zipfile
from dataclasses import FrozenInstanceError, replace
from io import BytesIO
from pathlib import Path
from threading import Barrier, Event, Lock, Thread, current_thread, main_thread
from types import SimpleNamespace
from uuid import uuid4

import pytest

from image_correction import model_artifacts
from image_correction.model_artifacts import (
    APPROVED_LLAMA_CPP_REPOSITORY,
    APPROVED_LLAMA_CPP_REVISION,
    APPROVED_QWEN_MODEL_FILENAME,
    APPROVED_QWEN_MODEL_SHA256,
    APPROVED_QWEN_PROJECTOR_FILENAME,
    APPROVED_QWEN_PROJECTOR_SHA256,
    APPROVED_QWEN_PROJECTOR_SIZE_BYTES,
    APPROVED_QWEN_REPOSITORY,
    APPROVED_QWEN_REVISION,
    AcceleratorRuntime,
    ArchiveMember,
    ArtifactArchive,
    ArtifactBootstrapError,
    ArtifactBootstrapper,
    ArtifactDownloadDisabledError,
    ArtifactDownloader,
    ArtifactDownloadRequest,
    ArtifactFile,
    ArtifactLockLostError,
    ArtifactLockTimeoutError,
    ArtifactManifest,
    ArtifactManifestError,
    ArtifactPlatform,
    ArtifactRole,
    ArtifactSource,
    ArtifactVerificationError,
    DownloadAuthentication,
    DownloadPolicy,
    GitHubReleaseDownloader,
    HuggingFaceHubDownloader,
    InterProcessArtifactLock,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
    approved_llama_cpp_manifest,
    approved_qwen_manifest,
    load_artifact_manifest,
)
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.secrets import LoadedSecret

REVISION = "a" * 40
# Test-only: equals the tracked ``model_setup.bootstrap_stale_lock_seconds``.
TEST_STALE_LOCK_SECONDS = 3600.0
# Test-only: equals the tracked ``model_setup.bootstrap_lock_timeout_seconds``.
TEST_LOCK_TIMEOUT_SECONDS = 30.0
WINDOWS_CUDA = ArtifactPlatform(
    RuntimeOperatingSystem.WINDOWS,
    RuntimeArchitecture.X86_64,
    AcceleratorRuntime.CUDA,
)
LINUX_CUDA = ArtifactPlatform(
    RuntimeOperatingSystem.LINUX,
    RuntimeArchitecture.X86_64,
    AcceleratorRuntime.CUDA,
)


class RecordingDownloader:
    def __init__(
        self,
        payloads: dict[str, bytes],
        *,
        fail_after: int | None = None,
        delay_seconds: float = 0.0,
    ) -> None:
        self.payloads = payloads
        self.fail_after = fail_after
        self.delay_seconds = delay_seconds
        self.requests: list[ArtifactDownloadRequest] = []
        self._lock = Lock()

    def download(self, request: ArtifactDownloadRequest) -> Path:
        with self._lock:
            self.requests.append(request)
            request_number = len(self.requests)
        request.cache_directory.mkdir(parents=True, exist_ok=True)
        request.destination_file.parent.mkdir(parents=True, exist_ok=True)
        request.destination_file.write_bytes(self.payloads[request.artifact.filename])
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        if self.fail_after == request_number:
            raise RuntimeError("simulated interrupted download")
        return request.destination_file


class FailingDownloader:
    def download(self, _request: ArtifactDownloadRequest) -> Path:
        raise AssertionError("downloader must not be called")


class RecordingSecretLoader:
    def __init__(self, paths: ProjectPaths) -> None:
        self.paths = paths
        self.loaded: list[str | Path] = []

    def load(self, configured_path: str | Path) -> LoadedSecret:
        self.loaded.append(configured_path)
        return LoadedSecret("dummy-token")


def _test_root(project_tmp: Path, name: str = "artifact-root") -> Path:
    root = project_tmp / ".tmp" / f"{name}-{uuid4().hex}"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _manifest(payloads: dict[str, bytes] | None = None) -> ArtifactManifest:
    payloads = payloads or {"model.gguf": b"model", "projector.gguf": b"projector"}
    files = tuple(
        ArtifactFile(
            role=role,
            filename=filename,
            sha256=hashlib.sha256(payloads[filename]).hexdigest(),
            size_bytes=len(payloads[filename]),
        )
        for role, filename in (
            (ArtifactRole.MODEL, "model.gguf"),
            (ArtifactRole.PROJECTOR, "projector.gguf"),
        )
    )
    return ArtifactManifest(
        source=ArtifactSource.HUGGING_FACE,
        repository="owner/repository",
        revision=REVISION,
        destination="models/test-model",
        files=files,
    )


def _enabled_bootstrapper(
    root: Path,
    downloader: ArtifactDownloader,
    **kwargs: object,
) -> ArtifactBootstrapper:
    # Acquisition needs an explicit stale-lock age (``model_setup``); tests use the
    # tracked-profile value unless they override it.
    kwargs.setdefault("stale_lock_seconds", TEST_STALE_LOCK_SECONDS)
    kwargs.setdefault("lock_timeout_seconds", TEST_LOCK_TIMEOUT_SECONDS)
    kwargs.setdefault("lock_poll_seconds", 0.1)
    kwargs.setdefault("max_extracted_bytes", 4294967296)
    return ArtifactBootstrapper(
        paths=ProjectPaths(root),
        downloader=downloader,
        policy=DownloadPolicy(enabled=True),
        **kwargs,  # type: ignore[arg-type]
    )


def test_acquisition_without_configured_stale_lock_age_fails_closed(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    downloader = RecordingDownloader(payloads)
    bootstrapper = ArtifactBootstrapper(
        ProjectPaths(root),
        downloader,
        policy=DownloadPolicy(enabled=True),
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    )

    with pytest.raises(ArtifactBootstrapError, match="configured lock age"):
        bootstrapper.ensure(_manifest(payloads))
    assert downloader.requests == []
    with pytest.raises(ValueError, match="timing values"):
        ArtifactBootstrapper(
            ProjectPaths(root),
            downloader,
            stale_lock_seconds=float("inf"),
            lock_poll_seconds=0.1,
            max_extracted_bytes=4294967296,
        )


def test_configured_stale_lock_age_reaches_the_acquisition_lock(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    seen: list[float] = []
    original = model_artifacts.InterProcessArtifactLock.__init__

    def recording_init(self: object, path: Path, **kwargs: float) -> None:
        seen.append(kwargs["stale_after_seconds"])
        original(self, path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(model_artifacts.InterProcessArtifactLock, "__init__", recording_init)
    _enabled_bootstrapper(root, RecordingDownloader(payloads), stale_lock_seconds=123.5).ensure(
        _manifest(payloads)
    )
    assert seen == [123.5]


def test_configured_lock_wait_reaches_the_lock_and_is_required(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA P3-9: ``model_setup.bootstrap_lock_timeout_seconds`` has no hidden default."""

    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    downloader = RecordingDownloader(payloads)
    missing = ArtifactBootstrapper(
        ProjectPaths(root),
        downloader,
        policy=DownloadPolicy(enabled=True),
        stale_lock_seconds=TEST_STALE_LOCK_SECONDS,
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    )
    with pytest.raises(ArtifactBootstrapError, match="configured lock wait"):
        missing.ensure(_manifest(payloads))
    assert downloader.requests == []
    for invalid in (-1.0, float("inf"), True):
        with pytest.raises(ValueError, match="timing values"):
            ArtifactBootstrapper(
                ProjectPaths(root),
                downloader,
                lock_timeout_seconds=invalid,
                lock_poll_seconds=0.1,
                max_extracted_bytes=4294967296,
            )
    seen: list[float] = []
    original = model_artifacts.InterProcessArtifactLock.__init__

    def recording_init(self: object, path: Path, **kwargs: float) -> None:
        seen.append(kwargs["timeout_seconds"])
        original(self, path, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(model_artifacts.InterProcessArtifactLock, "__init__", recording_init)
    _enabled_bootstrapper(root, downloader, lock_timeout_seconds=7.25).ensure(_manifest(payloads))
    assert seen == [7.25]


def test_approved_qwen_manifest_pins_exact_pair_and_rejects_moving_revision() -> None:
    manifest = approved_qwen_manifest()

    assert manifest.repository == APPROVED_QWEN_REPOSITORY
    assert manifest.revision == APPROVED_QWEN_REVISION
    assert [(item.filename, item.sha256) for item in manifest.files] == [
        (APPROVED_QWEN_MODEL_FILENAME, APPROVED_QWEN_MODEL_SHA256),
        (APPROVED_QWEN_PROJECTOR_FILENAME, APPROVED_QWEN_PROJECTOR_SHA256),
    ]
    assert manifest.files[1].size_bytes == APPROVED_QWEN_PROJECTOR_SIZE_BYTES
    with pytest.raises(ArtifactManifestError, match="immutable"):
        ArtifactManifest(
            source=manifest.source,
            repository=manifest.repository,
            revision="main",
            destination=manifest.destination,
            files=manifest.files,
        )


def test_llama_cpp_manifest_requires_official_runtime_and_one_executable() -> None:
    files = (
        ArtifactFile(ArtifactRole.RUNTIME_EXECUTABLE, "llama-server.exe", "1" * 64),
        ArtifactFile(ArtifactRole.RUNTIME_LIBRARY, "ggml.dll", "2" * 64),
        ArtifactFile(ArtifactRole.RUNTIME_LIBRARY, "cuda.dll", "3" * 64),
    )

    manifest = approved_llama_cpp_manifest(files, WINDOWS_CUDA)

    assert manifest.repository == APPROVED_LLAMA_CPP_REPOSITORY
    assert manifest.revision == APPROVED_LLAMA_CPP_REVISION
    assert manifest.source is ArtifactSource.GITHUB_RELEASE
    assert manifest.platform == WINDOWS_CUDA
    with pytest.raises(ArtifactManifestError, match="one runtime executable"):
        approved_llama_cpp_manifest(files[1:], WINDOWS_CUDA)


def test_linux_and_windows_runtime_manifests_are_distinct_and_suffix_checked() -> None:
    windows = approved_llama_cpp_manifest(
        (ArtifactFile(ArtifactRole.RUNTIME_EXECUTABLE, "llama-server.exe", "1" * 64),),
        WINDOWS_CUDA,
    )
    linux = approved_llama_cpp_manifest(
        (ArtifactFile(ArtifactRole.RUNTIME_EXECUTABLE, "llama-server", "1" * 64),),
        LINUX_CUDA,
    )

    assert windows.sha256 != linux.sha256
    with pytest.raises(ArtifactManifestError, match="Windows"):
        approved_llama_cpp_manifest(
            (ArtifactFile(ArtifactRole.RUNTIME_EXECUTABLE, "llama-server", "1" * 64),),
            WINDOWS_CUDA,
        )
    with pytest.raises(ArtifactManifestError, match="Linux"):
        approved_llama_cpp_manifest(
            (ArtifactFile(ArtifactRole.RUNTIME_EXECUTABLE, "llama-server.exe", "1" * 64),),
            LINUX_CUDA,
        )


def test_model_manifest_is_platform_neutral() -> None:
    manifest = approved_qwen_manifest()
    assert manifest.platform is None

    with pytest.raises(ArtifactManifestError, match="platform-neutral"):
        ArtifactManifest(
            source=manifest.source,
            repository=manifest.repository,
            revision=manifest.revision,
            destination=manifest.destination,
            files=manifest.files,
            platform=WINDOWS_CUDA,
        )


def test_manifest_is_deeply_immutable_and_has_stable_digest() -> None:
    manifest = _manifest()
    same = _manifest()

    assert manifest.sha256 == same.sha256
    with pytest.raises(FrozenInstanceError):
        manifest.revision = "b" * 40  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        manifest.files[0].sha256 = "b" * 64  # type: ignore[misc]


@pytest.mark.parametrize(
    "filename",
    ["../escape.gguf", "/absolute.gguf", "folder/../../escape", "C:/escape.gguf"],
)
def test_manifest_rejects_unsafe_artifact_paths(filename: str) -> None:
    with pytest.raises(ArtifactManifestError):
        ArtifactFile(ArtifactRole.MODEL, filename, "a" * 64)


@pytest.mark.parametrize("filename", ["CON", "folder/NUL.gguf", "model.gguf."])
def test_manifest_rejects_paths_unsafe_on_windows_or_linux(filename: str) -> None:
    with pytest.raises(ArtifactManifestError):
        ArtifactFile(ArtifactRole.MODEL, filename, "a" * 64)


def test_download_policy_requires_explicit_and_consistent_auth_configuration() -> None:
    assert not DownloadPolicy().enabled
    assert DownloadPolicy(enabled=True).authentication is DownloadAuthentication.ANONYMOUS
    with pytest.raises(ValueError, match="token_path"):
        DownloadPolicy(enabled=True, authentication=DownloadAuthentication.TOKEN)
    with pytest.raises(ValueError, match="anonymous"):
        DownloadPolicy(enabled=True, token_path=".secrets/dummy.token")
    policy = DownloadPolicy(
        enabled=True,
        authentication=DownloadAuthentication.TOKEN,
        token_path=".secrets/dummy.token",
    )
    assert "dummy.token" not in repr(policy)


def test_missing_artifacts_fail_when_download_is_disabled(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    bootstrapper = ArtifactBootstrapper(
        ProjectPaths(root),
        FailingDownloader(),
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    )

    with pytest.raises(ArtifactDownloadDisabledError, match="disabled"):
        bootstrapper.ensure(_manifest())


@pytest.mark.parametrize(
    ("profile", "filename"),
    [(WINDOWS_CUDA, "llama-server.exe"), (LINUX_CUDA, "llama-server")],
)
def test_runtime_bootstrap_supports_explicit_windows_and_linux_profiles(
    project_tmp: Path,
    profile: ArtifactPlatform,
    filename: str,
) -> None:
    root = _test_root(project_tmp)
    payloads = {filename: b"runtime"}
    manifest = approved_llama_cpp_manifest(
        (
            ArtifactFile(
                ArtifactRole.RUNTIME_EXECUTABLE,
                filename,
                hashlib.sha256(b"runtime").hexdigest(),
                len(b"runtime"),
            ),
        ),
        profile,
    )
    downloader = RecordingDownloader(payloads)

    result = _enabled_bootstrapper(
        root,
        downloader,
        target_platform=profile,
    ).ensure(manifest)

    assert result.downloaded
    assert result.manifest.platform == profile


def test_runtime_bootstrap_rejects_missing_or_cross_platform_target(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    manifest = approved_llama_cpp_manifest(
        (ArtifactFile(ArtifactRole.RUNTIME_EXECUTABLE, "llama-server.exe", "1" * 64),),
        WINDOWS_CUDA,
    )
    downloader = RecordingDownloader({"llama-server.exe": b"runtime"})

    with pytest.raises(ArtifactManifestError, match="explicit target"):
        _enabled_bootstrapper(root, downloader).ensure(manifest)
    with pytest.raises(ArtifactManifestError, match="does not match"):
        _enabled_bootstrapper(
            root,
            downloader,
            target_platform=LINUX_CUDA,
        ).ensure(manifest)
    assert not downloader.requests


def test_runtime_bootstrap_verifies_archive_then_extracts_allowlisted_members(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    executable = b"runtime-binary"
    member_path = "llama-b10883/bin/llama-server.exe"
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive_handle:
        archive_handle.writestr(member_path, executable)
        archive_handle.writestr("llama-b10883/unselected.txt", b"not-promoted")
    archive_payload = buffer.getvalue()
    archive = ArtifactArchive(
        filename="llama-b10883-bin-win-cuda.zip",
        sha256=hashlib.sha256(archive_payload).hexdigest(),
        size_bytes=len(archive_payload),
        members=(
            ArchiveMember(
                role=ArtifactRole.RUNTIME_EXECUTABLE,
                member_path=member_path,
                filename="llama-server.exe",
                sha256=hashlib.sha256(executable).hexdigest(),
                size_bytes=len(executable),
            ),
        ),
    )
    manifest = approved_llama_cpp_manifest((), WINDOWS_CUDA, archives=(archive,))

    result = _enabled_bootstrapper(
        root,
        RecordingDownloader({archive.filename: archive_payload}),
        target_platform=WINDOWS_CUDA,
    ).ensure(manifest)

    assert result.files == (result.directory / "llama-server.exe",)
    assert result.files[0].read_bytes() == executable
    assert not (result.directory / "llama-b10883" / "unselected.txt").exists()
    assert not (result.directory / ".downloads").exists()


def test_runtime_archive_rejects_ambiguous_or_unsafe_member(project_tmp: Path) -> None:
    with pytest.raises(ArtifactManifestError):
        ArchiveMember(
            ArtifactRole.RUNTIME_EXECUTABLE,
            "../llama-server.exe",
            "llama-server.exe",
            "a" * 64,
            1,
        )

    root = _test_root(project_tmp)
    buffer = BytesIO()
    with (
        pytest.warns(UserWarning, match="Duplicate name"),
        zipfile.ZipFile(buffer, "w") as archive_handle,
    ):
        archive_handle.writestr("bin/llama-server.exe", b"first")
        archive_handle.writestr("bin/llama-server.exe", b"second")
    payload = buffer.getvalue()
    archive = ArtifactArchive(
        "runtime.zip",
        hashlib.sha256(payload).hexdigest(),
        len(payload),
        (
            ArchiveMember(
                ArtifactRole.RUNTIME_EXECUTABLE,
                "bin/llama-server.exe",
                "llama-server.exe",
                hashlib.sha256(b"first").hexdigest(),
                len(b"first"),
            ),
        ),
    )
    manifest = approved_llama_cpp_manifest((), WINDOWS_CUDA, archives=(archive,))

    with pytest.raises(ArtifactVerificationError, match="ambiguous"):
        _enabled_bootstrapper(
            root,
            RecordingDownloader({archive.filename: payload}),
            target_platform=WINDOWS_CUDA,
        ).ensure(manifest)
    assert not (root / "models" / "llama.cpp").exists()


def test_bootstrap_downloads_anonymously_verifies_and_reuses_complete_set(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    downloader = RecordingDownloader(payloads)
    bootstrapper = _enabled_bootstrapper(root, downloader)

    result = bootstrapper.ensure(_manifest(payloads))

    assert result.downloaded
    assert result.directory == root / "models" / "test-model"
    assert all(path.is_file() for path in result.files)
    assert all(request.token is None for request in downloader.requests)
    assert all(
        request.cache_directory == root / ".cache" / "models" / _manifest(payloads).sha256
        for request in downloader.requests
    )
    assert not list((root / ".tmp" / "model-bootstrap" / "staging").glob("*.part"))

    reused = ArtifactBootstrapper(
        ProjectPaths(root),
        FailingDownloader(),
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    ).ensure(_manifest(payloads))
    assert not reused.downloaded


def test_authenticated_bootstrap_loads_only_the_explicit_token(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    paths = ProjectPaths(root)
    secret_loader = RecordingSecretLoader(paths)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    downloader = RecordingDownloader(payloads)
    bootstrapper = ArtifactBootstrapper(
        paths,
        downloader,
        policy=DownloadPolicy(
            enabled=True,
            authentication=DownloadAuthentication.TOKEN,
            token_path=".secrets/dummy.token",
        ),
        secret_loader=secret_loader,  # type: ignore[arg-type]
        stale_lock_seconds=TEST_STALE_LOCK_SECONDS,
        lock_timeout_seconds=30.0,
        lock_poll_seconds=0.1,
        max_extracted_bytes=4294967296,
    )

    bootstrapper.ensure(_manifest(payloads))

    assert secret_loader.loaded == [".secrets/dummy.token"]
    assert all(request.token is not None for request in downloader.requests)
    assert "dummy-token" not in repr(downloader.requests[0])


def test_hash_failure_removes_interrupted_staging_and_never_promotes(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"motel", "projector.gguf": b"projector"}
    expected = {"model.gguf": b"model", "projector.gguf": b"projector"}
    bootstrapper = _enabled_bootstrapper(root, RecordingDownloader(payloads))

    with pytest.raises(ArtifactVerificationError, match="sha256"):
        bootstrapper.ensure(_manifest(expected))

    assert not (root / "models" / "test-model").exists()
    assert not list((root / ".tmp" / "model-bootstrap" / "staging").glob("*.part"))


def test_bootstrap_rejects_downloader_returning_unrequested_path(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)

    class MisroutingDownloader:
        def download(self, request: ArtifactDownloadRequest) -> Path:
            request.destination_file.parent.mkdir(parents=True, exist_ok=True)
            request.destination_file.write_bytes(payloads[request.artifact.filename])
            return root / ".tmp" / "unrequested.gguf"

    with pytest.raises(ArtifactBootstrapError, match="unexpected staging destination"):
        _enabled_bootstrapper(root, MisroutingDownloader()).ensure(manifest)

    assert not (root / "models" / "test-model").exists()
    assert not list((root / ".tmp" / "model-bootstrap" / "staging").glob("*.part"))


def test_interrupted_download_cleans_current_and_abandoned_staging(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    abandoned = root / ".tmp" / "model-bootstrap" / "staging" / f"{manifest.sha256}-abandoned.part"
    abandoned.mkdir(parents=True)
    (abandoned / "partial").write_bytes(b"partial")
    abandoned_cache = root / ".cache" / "models" / manifest.sha256
    abandoned_cache.mkdir(parents=True)
    (abandoned_cache / "download.incomplete").write_bytes(b"partial")
    bootstrapper = _enabled_bootstrapper(
        root,
        RecordingDownloader(payloads, fail_after=1),
    )

    with pytest.raises(ArtifactBootstrapError, match="failed"):
        bootstrapper.ensure(manifest)

    assert not abandoned.exists()
    assert not list(abandoned.parent.glob("*.part"))
    assert not abandoned_cache.exists()
    assert not (root / "models" / "test-model").exists()


def test_bootstrap_refuses_to_replace_invalid_configured_destination(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    destination = root / "models" / "test-model"
    destination.mkdir(parents=True)
    (destination / "model.gguf").write_bytes(b"old-invalid")
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}

    downloader = RecordingDownloader(payloads)

    with pytest.raises(ArtifactBootstrapError, match="refusing to replace"):
        _enabled_bootstrapper(root, downloader).ensure(_manifest(payloads))

    assert not downloader.requests
    assert (destination / "model.gguf").read_bytes() == b"old-invalid"
    assert not list((root / ".tmp" / "model-bootstrap" / "staging").glob("*.previous"))


def _install_local_bundle(
    destination: Path, manifest: ArtifactManifest, payloads: dict[str, bytes], *, marked: bool
) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for item in manifest.files:
        target = destination / item.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payloads[item.filename])
    if marked:
        (destination / ".artifact-manifest.json").write_text(
            json.dumps(manifest.as_dict()), encoding="utf-8"
        )


@pytest.mark.parametrize("arrival", ["incompatible", "exact_unmarked", "exact_marked"])
def test_bootstrap_rechecks_local_custody_after_waiting_for_lock(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, arrival: str
) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    destination = root / manifest.destination
    downloader = RecordingDownloader(payloads)
    other_manifest = replace(manifest, revision="b" * 40)
    enter = InterProcessArtifactLock.__enter__

    def acquired(lock: InterProcessArtifactLock) -> InterProcessArtifactLock:
        result = enter(lock)
        _install_local_bundle(
            destination,
            other_manifest if arrival == "incompatible" else manifest,
            payloads,
            marked=arrival != "exact_unmarked",
        )
        return result

    monkeypatch.setattr(InterProcessArtifactLock, "__enter__", acquired)
    bootstrapper = _enabled_bootstrapper(root, downloader)
    if arrival == "incompatible":
        with pytest.raises(ArtifactBootstrapError, match="refusing to replace"):
            bootstrapper.ensure(manifest)
        assert bootstrapper.verify(other_manifest).manifest == other_manifest
    else:
        assert not bootstrapper.ensure(manifest).downloaded
        assert bootstrapper.verify(manifest).manifest == manifest
    assert not downloader.requests
    assert (destination / "model.gguf").read_bytes() == payloads["model.gguf"]


@pytest.mark.parametrize("compatible", [False, True])
def test_bootstrap_rechecks_destination_after_staging(project_tmp: Path, compatible: bool) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    concurrent = manifest if compatible else replace(manifest, revision="b" * 40)
    destination = root / manifest.destination

    class ArrivalDuringDownload(RecordingDownloader):
        def download(self, request: ArtifactDownloadRequest) -> Path:
            downloaded = super().download(request)
            if len(self.requests) == 1:
                _install_local_bundle(destination, concurrent, payloads, marked=True)
            return downloaded

    downloader = ArrivalDuringDownload(payloads)
    bootstrapper = _enabled_bootstrapper(root, downloader)
    if compatible:
        assert not bootstrapper.ensure(manifest).downloaded
    else:
        with pytest.raises(ArtifactBootstrapError, match="refusing to replace"):
            bootstrapper.ensure(manifest)
    assert bootstrapper.verify(concurrent).manifest == concurrent
    assert len(downloader.requests) == len(manifest.files)
    assert not list((root / ".tmp/model-bootstrap/staging").iterdir())


@pytest.mark.parametrize("arrival", ["file", "directory"])
def test_bootstrap_rename_refuses_unrelated_data_arriving_at_promotion(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, arrival: str
) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    destination = root / manifest.destination
    prior = b"locally owned synthetic content"
    rename = os.rename

    def late_writer(source: Path, target: Path) -> None:
        if target == destination:
            if arrival == "directory":
                target.mkdir()
                (target / "existing.txt").write_bytes(prior)
            else:
                target.write_bytes(prior)
        rename(source, target)

    monkeypatch.setattr(model_artifacts.os, "rename", late_writer)
    with pytest.raises(ArtifactBootstrapError):
        _enabled_bootstrapper(root, RecordingDownloader(payloads)).ensure(manifest)
    retained = destination / "existing.txt" if arrival == "directory" else destination
    assert retained.read_bytes() == prior
    assert not list((root / ".tmp/model-bootstrap/staging").iterdir())


@pytest.mark.parametrize("boundary", ["custody", "rmdir"])
def test_bootstrap_preserves_file_arriving_in_preexisting_empty_directory(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    destination = root / manifest.destination
    destination.mkdir(parents=True)
    prior = destination / "existing.txt"
    remove_empty = Path.rmdir
    ensure_held = InterProcessArtifactLock.ensure_held

    def late_writer(directory: Path) -> None:
        if directory == destination:
            prior.write_bytes(b"locally owned synthetic content")
        remove_empty(directory)

    def late_custody(lock: InterProcessArtifactLock) -> None:
        ensure_held(lock)
        prior.write_bytes(b"locally owned synthetic content")

    if boundary == "custody":
        monkeypatch.setattr(InterProcessArtifactLock, "ensure_held", late_custody)
    else:
        monkeypatch.setattr(Path, "rmdir", late_writer)
    with pytest.raises(ArtifactBootstrapError):
        _enabled_bootstrapper(root, RecordingDownloader(payloads)).ensure(manifest)
    assert prior.read_bytes() == b"locally owned synthetic content"
    assert not list((root / ".tmp/model-bootstrap/staging").iterdir())


def test_bootstrap_can_fill_an_existing_empty_directory(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    (root / manifest.destination).mkdir(parents=True)
    bootstrapper = _enabled_bootstrapper(root, RecordingDownloader(payloads))
    assert bootstrapper.ensure(manifest).downloaded
    assert not bootstrapper.ensure(manifest).downloaded


@pytest.mark.parametrize("compatible", [False, True])
def test_bootstrap_creates_marker_without_overwriting_a_concurrent_writer(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, compatible: bool
) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    destination = root / manifest.destination
    marker = destination / ".artifact-manifest.json"
    concurrent = manifest if compatible else replace(manifest, revision="b" * 40)
    marker_bytes = json.dumps(concurrent.as_dict()).encode("utf-8")
    _install_local_bundle(destination, manifest, payloads, marked=False)
    publish = model_artifacts._write_manifest_marker

    def late_marker(directory: Path, expected: ArtifactManifest) -> None:
        if directory == destination:
            marker.write_bytes(marker_bytes)
        publish(directory, expected)

    monkeypatch.setattr(model_artifacts, "_write_manifest_marker", late_marker)
    downloader = RecordingDownloader(payloads)
    bootstrapper = _enabled_bootstrapper(root, downloader)
    if compatible:
        assert not bootstrapper.ensure(manifest).downloaded
    else:
        with pytest.raises(ArtifactBootstrapError, match="refusing to replace"):
            bootstrapper.ensure(manifest)
    assert marker.read_bytes() == marker_bytes
    assert not downloader.requests
    assert bootstrapper.verify(concurrent).manifest == concurrent


def test_competing_manifests_share_a_destination_without_losing_winner_data(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    first_payload = {"model.gguf": b"first", "projector.gguf": b"projector"}
    second_payload = {"model.gguf": b"other", "projector.gguf": b"projector"}
    first_manifest = _manifest(first_payload)
    second_manifest = replace(_manifest(second_payload), revision="b" * 40)
    rendezvous = Barrier(2, timeout=4)

    class ConcurrentDownload(RecordingDownloader):
        def download(self, request: ArtifactDownloadRequest) -> Path:
            result = super().download(request)
            if len(self.requests) == 1:
                rendezvous.wait()
            return result

    results: dict[ArtifactManifest, object] = {}

    def run(manifest: ArtifactManifest, payload: dict[str, bytes]) -> None:
        try:
            results[manifest] = _enabled_bootstrapper(root, ConcurrentDownload(payload)).ensure(
                manifest
            )
        except BaseException as error:
            results[manifest] = error

    threads = [
        Thread(target=run, args=(first_manifest, first_payload)),
        Thread(target=run, args=(second_manifest, second_payload)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=6)
    assert all(not thread.is_alive() for thread in threads)
    assert len(results) == 2
    winners = [
        manifest for manifest, result in results.items() if not isinstance(result, Exception)
    ]
    assert len(winners) == 1
    winner = winners[0]
    loser = second_manifest if winner == first_manifest else first_manifest
    assert isinstance(results[loser], ArtifactBootstrapError)
    destination = root / winner.destination
    marker_bytes = (destination / ".artifact-manifest.json").read_bytes()
    verifier = ArtifactBootstrapper(ProjectPaths(root), FailingDownloader())
    assert verifier.verify(winner).manifest == winner
    assert (destination / "model.gguf").read_bytes() == (
        first_payload if winner == first_manifest else second_payload
    )["model.gguf"]
    with pytest.raises(ArtifactBootstrapError):
        _enabled_bootstrapper(root, FailingDownloader()).ensure(loser)
    assert (destination / ".artifact-manifest.json").read_bytes() == marker_bytes


def test_concurrent_bootstraps_download_only_one_complete_set(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    downloader = RecordingDownloader(payloads, delay_seconds=0.05)
    manifest = _manifest(payloads)
    results: list[object] = []

    def run() -> None:
        try:
            results.append(
                _enabled_bootstrapper(
                    root,
                    downloader,
                    lock_timeout_seconds=2.0,
                    stale_lock_seconds=1.0,
                    lock_poll_seconds=0.01,
                ).ensure(manifest)
            )
        except BaseException as error:
            results.append(error)

    threads = [Thread(target=run), Thread(target=run)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)

    for item in results:
        if isinstance(item, BaseException):
            traceback.print_exception(item)
    assert all(not isinstance(item, BaseException) for item in results), [
        "".join(traceback.format_exception(item)) if isinstance(item, BaseException) else item
        for item in results
    ]
    assert len(results) == 2
    assert len(downloader.requests) == len(manifest.files)


def test_fresh_lock_times_out_without_downloading(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    lock = root / ".tmp" / "model-bootstrap" / "locks" / f"{manifest.sha256}.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text('{"pid": 1, "token": "active"}', encoding="utf-8")
    downloader = RecordingDownloader(payloads)

    with pytest.raises(ArtifactLockTimeoutError, match="Timed out"):
        _enabled_bootstrapper(
            root,
            downloader,
            lock_timeout_seconds=0.02,
            stale_lock_seconds=60,
            lock_poll_seconds=0.005,
        ).ensure(manifest)
    assert not downloader.requests


def test_stale_lock_is_recovered_before_bootstrap(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    lock = root / ".tmp" / "model-bootstrap" / "locks" / f"{manifest.sha256}.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text('{"pid": 1, "token": "stale"}', encoding="utf-8")
    old = time.time() - 120
    os.utime(lock, (old, old))

    result = _enabled_bootstrapper(
        root,
        RecordingDownloader(payloads),
        lock_timeout_seconds=1,
        stale_lock_seconds=60,
        lock_poll_seconds=0.005,
    ).ensure(manifest)

    assert result.downloaded
    assert not lock.exists()


def test_lock_heartbeat_survives_a_transient_read_error(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P3-B regression: one transient OSError must not stop the heartbeat."""

    root = _test_root(project_tmp)
    lock_path = root / ".tmp" / "locks" / "transient.lock"
    failed = Event()
    refreshed_after_failure = Event()
    original_read_text = Path.read_text
    original_utime = os.utime

    def flaky_read_text(self: Path, *args: object, **kwargs: object) -> str:
        if self == lock_path and current_thread() is not main_thread() and not failed.is_set():
            failed.set()
            raise PermissionError("simulated sharing violation")
        return original_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

    def recording_utime(path: object, *args: object, **kwargs: object) -> None:
        if failed.is_set() and Path(os.fspath(path)) == lock_path:  # type: ignore[arg-type]
            refreshed_after_failure.set()
        original_utime(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", flaky_read_text)
    monkeypatch.setattr(os, "utime", recording_utime)
    with InterProcessArtifactLock(
        lock_path,
        timeout_seconds=0.0,
        stale_after_seconds=0.3,
        poll_interval_seconds=0.01,
    ):
        assert failed.wait(timeout=5.0)
        assert refreshed_after_failure.wait(timeout=5.0)
        with (
            pytest.raises(ArtifactLockTimeoutError),
            InterProcessArtifactLock(
                lock_path,
                timeout_seconds=0.0,
                stale_after_seconds=0.3,
                poll_interval_seconds=0.01,
            ),
        ):
            pass
    assert not lock_path.exists()


def _refuse_lock_creates(
    monkeypatch: pytest.MonkeyPatch, lock_path: Path, refusals: int | None
) -> list[int]:
    """Make the exclusive lock create fail with EACCES ``refusals`` times (None: always)."""

    original_open = os.open
    attempts: list[int] = []

    def delete_pending_open(path: object, flags: int, *args: object, **kwargs: object) -> int:
        if Path(os.fspath(path)) == lock_path and flags & os.O_EXCL:  # type: ignore[arg-type]
            attempts.append(flags)
            if refusals is None or len(attempts) <= refusals:
                raise PermissionError(errno.EACCES, "simulated delete-pending lock file")
        return original_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(model_artifacts.os, "open", delete_pending_open)
    return attempts


def test_lock_create_busy_errors_follow_the_platform() -> None:
    busy = model_artifacts._EXCLUSIVE_CREATE_BUSY_ERRORS
    assert FileExistsError in busy
    assert (PermissionError in busy) is (os.name == "nt")


@pytest.mark.skipif(os.name != "nt", reason="Windows delete-pending semantics only")
def test_windows_lock_create_retries_a_delete_pending_permission_error(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QA round 3 P3-C: EACCES from a just-deleted lock file is 'busy', not a crash."""

    lock_path = _test_root(project_tmp) / ".tmp" / "locks" / "delete-pending.lock"
    attempts = _refuse_lock_creates(monkeypatch, lock_path, refusals=2)

    with InterProcessArtifactLock(
        lock_path, timeout_seconds=5.0, stale_after_seconds=5.0, poll_interval_seconds=0.001
    ):
        assert lock_path.is_file()
    assert len(attempts) == 3
    assert not lock_path.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows delete-pending semantics only")
def test_windows_persistent_lock_create_permission_error_fails_closed(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock_path = _test_root(project_tmp) / ".tmp" / "locks" / "denied.lock"
    attempts = _refuse_lock_creates(monkeypatch, lock_path, refusals=None)

    with (
        pytest.raises(ArtifactLockTimeoutError, match="Timed out"),
        InterProcessArtifactLock(
            lock_path, timeout_seconds=0.05, stale_after_seconds=5.0, poll_interval_seconds=0.005
        ),
    ):
        pytest.fail("a lock whose file cannot be created must never be held")
    assert len(attempts) >= 2
    assert not lock_path.exists()


def test_lock_create_permission_error_propagates_when_it_is_not_a_busy_signal(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside Windows a PermissionError is a real setup error and is not retried."""

    lock_path = _test_root(project_tmp) / ".tmp" / "locks" / "posix-denied.lock"
    attempts = _refuse_lock_creates(monkeypatch, lock_path, refusals=None)
    monkeypatch.setattr(model_artifacts, "_EXCLUSIVE_CREATE_BUSY_ERRORS", (FileExistsError,))

    with (
        pytest.raises(PermissionError),
        InterProcessArtifactLock(
            lock_path, timeout_seconds=5.0, stale_after_seconds=5.0, poll_interval_seconds=0.001
        ),
    ):
        pytest.fail("the lock must not be held after a failed create")
    assert len(attempts) == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows delete-pending race regression")
def test_windows_contended_lock_never_leaks_a_permission_error_or_double_holds(
    project_tmp: Path,
) -> None:
    """Bounded CPU-only form of the QA round 3 stress script (threads, one lock file)."""

    lock_path = _test_root(project_tmp) / ".tmp" / "locks" / "contended.lock"
    threads, rounds = 4, 100
    guard = Lock()
    holders = {"current": 0, "maximum": 0, "acquired": 0}
    escapes: list[str] = []

    def worker() -> None:
        for _ in range(rounds):
            try:
                with InterProcessArtifactLock(
                    lock_path,
                    timeout_seconds=10.0,
                    stale_after_seconds=5.0,
                    poll_interval_seconds=0.001,
                ):
                    with guard:
                        holders["current"] += 1
                        holders["maximum"] = max(holders["maximum"], holders["current"])
                        holders["acquired"] += 1
                    with guard:
                        holders["current"] -= 1
            except Exception as error:  # Every escape is recorded as a failure.
                escapes.append(f"{type(error).__name__}: {error}")

    pool = [Thread(target=worker) for _ in range(threads)]
    for thread in pool:
        thread.start()
    for thread in pool:
        thread.join(timeout=60.0)
    assert not any(thread.is_alive() for thread in pool)
    assert escapes == []
    assert holders["acquired"] == threads * rounds
    assert holders["maximum"] == 1
    assert not lock_path.exists()


class _ManualClock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _manual_lock(lock_path: Path, clock: _ManualClock) -> InterProcessArtifactLock:
    lock = InterProcessArtifactLock(
        lock_path,
        timeout_seconds=0.0,
        stale_after_seconds=3.0,
        poll_interval_seconds=1.0,
        monotonic=clock,
    )
    # The test drives each heartbeat tick itself instead of a background thread.
    lock._heartbeat_loop = lambda: None  # type: ignore[method-assign]
    return lock


def test_lock_retries_transient_refresh_failures_within_the_stale_budget(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _test_root(project_tmp)
    lock_path = root / ".tmp" / "locks" / "budget.lock"
    clock = _ManualClock(100.0)
    lock = _manual_lock(lock_path, clock)
    original_utime = os.utime
    failing = {"active": False}

    def flaky_utime(path: object, *args: object, **kwargs: object) -> None:
        if failing["active"] and Path(os.fspath(path)) == lock_path:  # type: ignore[arg-type]
            raise PermissionError("simulated sharing violation")
        original_utime(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "utime", flaky_utime)
    with lock:
        failing["active"] = True
        # Stale age 3 s, heartbeat 1 s: the refresh budget is 2 s after the last refresh.
        clock.now = 101.0
        assert lock._heartbeat_tick() is True
        clock.now = 101.9
        assert lock._heartbeat_tick() is True
        lock.ensure_held()
        failing["active"] = False
        clock.now = 102.5
        assert lock._heartbeat_tick() is True
        failing["active"] = True
        clock.now = 104.4
        assert lock._heartbeat_tick() is True
        assert not lock.lost
        # 2 s without a refresh: lost before a waiter could see the 3 s stale age.
        clock.now = 104.5
        assert lock._heartbeat_tick() is False
        assert lock.lost
        with pytest.raises(ArtifactLockLostError, match="before promotion"):
            lock.ensure_held()
        failing["active"] = False
    assert not lock_path.exists()


def test_lock_ensure_held_fails_closed_on_an_expired_budget_without_a_tick(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    lock_path = root / ".tmp" / "locks" / "stalled.lock"
    clock = _ManualClock(10.0)
    lock = _manual_lock(lock_path, clock)
    with lock:
        clock.now = 11.99
        lock.ensure_held()
        # A stalled heartbeat thread must not keep a caller trusting the lock.
        clock.now = 12.0
        with pytest.raises(ArtifactLockLostError):
            lock.ensure_held()


@pytest.mark.parametrize("takeover", ["foreign_token", "removed"])
def test_lock_taken_over_or_removed_is_lost_immediately(project_tmp: Path, takeover: str) -> None:
    root = _test_root(project_tmp)
    lock_path = root / ".tmp" / "locks" / f"{takeover}.lock"
    clock = _ManualClock(50.0)
    lock = _manual_lock(lock_path, clock)
    with lock:
        if takeover == "removed":
            lock_path.unlink()
        else:
            lock_path.write_text('{"pid": 2, "token": "other"}', encoding="utf-8")
        clock.now = 50.5
        assert lock._heartbeat_tick() is False
        assert lock.lost
        with pytest.raises(ArtifactLockLostError):
            lock.ensure_held()
    if takeover == "foreign_token":
        # The new owner's lock file is never removed by the previous owner.
        assert json.loads(lock_path.read_text(encoding="utf-8"))["token"] == "other"
    else:
        assert not lock_path.exists()


def test_bootstrap_aborts_before_promotion_when_the_lock_is_lost(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    lock_path = root / ".tmp" / "model-bootstrap" / "locks" / f"{manifest.sha256}.lock"
    cache = root / ".cache" / "models" / manifest.sha256

    class TakeoverDownloader(RecordingDownloader):
        def download(self, request: ArtifactDownloadRequest) -> Path:
            path = super().download(request)
            if len(self.requests) == len(manifest.files):
                # Another bootstrap removed this lock as stale and now owns it.
                lock_path.write_text('{"pid": 2, "token": "other"}', encoding="utf-8")
            return path

    with pytest.raises(ArtifactLockLostError):
        _enabled_bootstrapper(
            root,
            TakeoverDownloader(payloads),
            lock_timeout_seconds=1,
            stale_lock_seconds=60,
            lock_poll_seconds=0.005,
        ).ensure(manifest)

    assert not (root / "models" / "test-model").exists()
    assert cache.is_dir()
    assert not list((root / ".tmp" / "model-bootstrap" / "staging").glob("*.part"))
    assert json.loads(lock_path.read_text(encoding="utf-8"))["token"] == "other"


@pytest.mark.parametrize("taken_over", [False, True], ids=["still_held", "taken_over"])
def test_failed_bootstrap_removes_the_shared_cache_only_while_the_lock_is_held(
    project_tmp: Path,
    taken_over: bool,
) -> None:
    """QA P2-2: an ordinary error after a takeover must not remove the new owner's cache."""

    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    lock_path = root / ".tmp" / "model-bootstrap" / "locks" / f"{manifest.sha256}.lock"
    cache = root / ".cache" / "models" / manifest.sha256

    class FailingDownloader(RecordingDownloader):
        def download(self, request: ArtifactDownloadRequest) -> Path:
            super().download(request)
            if taken_over:
                # Another bootstrap took the lock over as stale and uses the cache.
                lock_path.write_text('{"pid": 2, "token": "other"}', encoding="utf-8")
                (cache / "new-owner-partial.bin").write_bytes(b"in use by the new owner")
            raise OSError("simulated network failure")

    with pytest.raises(ArtifactBootstrapError):
        _enabled_bootstrapper(
            root,
            FailingDownloader(payloads),
            lock_timeout_seconds=1,
            stale_lock_seconds=60,
            lock_poll_seconds=0.005,
        ).ensure(manifest)

    assert not (root / "models" / "test-model").exists()
    assert not list((root / ".tmp" / "model-bootstrap" / "staging").glob("*.part"))
    if taken_over:
        assert (cache / "new-owner-partial.bin").read_bytes() == b"in use by the new owner"
        assert json.loads(lock_path.read_text(encoding="utf-8"))["token"] == "other"
    else:
        assert not cache.exists()
        assert not lock_path.exists()


def test_lock_still_held_reports_loss_without_raising(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _test_root(project_tmp)
    lock_path = root / ".tmp" / "locks" / "still-held.lock"
    clock = _ManualClock(20.0)
    lock = _manual_lock(lock_path, clock)
    with lock:
        assert lock.still_held()
        original_read_text = Path.read_text

        def unreadable(self: Path, *args: object, **kwargs: object) -> str:
            if self == lock_path:
                raise PermissionError("simulated sharing violation")
            return original_read_text(self, *args, **kwargs)  # type: ignore[arg-type]

        # An unreadable file is "not provably held" for cleanup, but not yet lost.
        monkeypatch.setattr(Path, "read_text", unreadable)
        assert lock.still_held() is False
        assert not lock.lost
        monkeypatch.setattr(Path, "read_text", original_read_text)
        assert lock.still_held()
        # An expired refresh budget is a loss, reported without an exception.
        clock.now = 22.0
        assert lock.still_held() is False
        assert lock.lost


@pytest.mark.parametrize("stale_after_seconds", [0.0, 0.005, 0.01])
def test_lock_rejects_a_stale_age_without_a_positive_refresh_budget(
    project_tmp: Path,
    stale_after_seconds: float,
) -> None:
    """QA P3-3: the stale age must leave a positive refresh budget after one interval."""

    lock_path = _test_root(project_tmp) / ".tmp" / "locks" / "short.lock"
    with pytest.raises(ValueError, match="lock"):
        InterProcessArtifactLock(
            lock_path,
            timeout_seconds=0.0,
            stale_after_seconds=stale_after_seconds,
            poll_interval_seconds=0.01,
        )
    with pytest.raises(ValueError, match=r"stale_lock_seconds|timing values"):
        _enabled_bootstrapper(
            _test_root(project_tmp),
            RecordingDownloader({}),
            stale_lock_seconds=stale_after_seconds,
            lock_timeout_seconds=30.0,
        )
    minimum = InterProcessArtifactLock(
        lock_path,
        timeout_seconds=0.0,
        stale_after_seconds=0.011,
        poll_interval_seconds=0.01,
    )
    assert minimum._refresh_budget > 0


def test_verification_detects_post_bootstrap_tampering(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    bootstrapper = _enabled_bootstrapper(root, RecordingDownloader(payloads))
    result = bootstrapper.ensure(manifest)
    result.files[0].write_bytes(b"tampered")

    with pytest.raises(ArtifactVerificationError, match="size mismatch"):
        bootstrapper.verify(manifest)


def test_verification_detects_same_size_hash_tampering(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    bootstrapper = _enabled_bootstrapper(root, RecordingDownloader(payloads))
    result = bootstrapper.ensure(manifest)
    result.files[0].write_bytes(b"m0del")

    with pytest.raises(ArtifactVerificationError, match="sha256 mismatch"):
        bootstrapper.verify(manifest)


@pytest.mark.parametrize(
    "identity_change",
    [
        {"repository": "other/repository"},
        {"revision": "b" * 40},
    ],
)
def test_verification_binds_artifact_bytes_to_recorded_repository_identity(
    project_tmp: Path,
    identity_change: dict[str, str],
) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    bootstrapper = _enabled_bootstrapper(root, RecordingDownloader(payloads))
    bootstrapper.ensure(manifest)

    changed_identity = replace(manifest, **identity_change)
    with pytest.raises(ArtifactVerificationError, match="marker does not match"):
        bootstrapper.verify(changed_identity)


def test_verification_rejects_unmanifested_files_and_directories(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    bootstrapper = _enabled_bootstrapper(root, RecordingDownloader(payloads))
    result = bootstrapper.ensure(manifest)

    (result.directory / "unexpected.dll").write_bytes(b"untrusted")
    with pytest.raises(ArtifactVerificationError, match="unexpected file"):
        bootstrapper.verify(manifest)
    (result.directory / "unexpected.dll").unlink()

    (result.directory / "unexpected-directory").mkdir()
    with pytest.raises(ArtifactVerificationError, match="unexpected directory"):
        bootstrapper.verify(manifest)


def test_huggingface_downloader_uses_pinned_revision_and_project_cache(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _test_root(project_tmp)
    cache = root / ".cache" / "models"
    cached = cache / "snapshots" / REVISION / "model.gguf"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"payload")
    calls: list[dict[str, object]] = []
    cache_environment: list[dict[str, str | None]] = []
    constants = SimpleNamespace(
        HF_HOME="outside-home",
        HF_HUB_CACHE="outside-hub",
        HUGGINGFACE_HUB_CACHE="outside-legacy-hub",
        HF_XET_CACHE="outside-xet",
        HF_ASSETS_CACHE="outside-assets",
        HF_HUB_DISABLE_XET=False,
    )
    monkeypatch.setenv("HF_XET_CACHE", "outside-sentinel")

    def hf_hub_download(**kwargs: object) -> str:
        calls.append(kwargs)
        assert constants.HF_HUB_DISABLE_XET is True
        assert Path(constants.HF_XET_CACHE).is_relative_to(root)
        cache_environment.append(
            {
                name: os.environ.get(name)
                for name in (
                    "HF_HOME",
                    "HF_HUB_CACHE",
                    "HUGGINGFACE_HUB_CACHE",
                    "HF_XET_CACHE",
                    "HF_ASSETS_CACHE",
                    "XDG_CACHE_HOME",
                    "TEMP",
                    "TMP",
                    "TMPDIR",
                    "HF_HUB_DISABLE_XET",
                )
            }
        )
        return str(cached)

    destination = root / ".tmp" / "staging" / "model.gguf"
    request = ArtifactDownloadRequest(
        source=ArtifactSource.HUGGING_FACE,
        repository="owner/repository",
        revision=REVISION,
        artifact=ArtifactFile(
            ArtifactRole.MODEL,
            "model.gguf",
            hashlib.sha256(b"payload").hexdigest(),
        ),
        project_root=root,
        destination_file=destination,
        cache_directory=cache,
        token=LoadedSecret("dummy-token"),
    )
    downloader = HuggingFaceHubDownloader(
        module_loader=lambda: SimpleNamespace(  # type: ignore[arg-type,return-value]
            hf_hub_download=hf_hub_download,
            constants=constants,
        )
    )

    assert downloader.download(request) == destination
    assert destination.read_bytes() == b"payload"
    assert calls == [
        {
            "repo_id": "owner/repository",
            "filename": "model.gguf",
            "repo_type": "model",
            "revision": REVISION,
            "cache_dir": cache,
            "token": "dummy-token",
            "force_download": False,
            "local_files_only": False,
        }
    ]
    assert "dummy-token" not in repr(request)
    assert str(root) not in repr(request)
    assert all(
        Path(value).is_relative_to(root)
        for name, value in cache_environment[0].items()
        if value is not None and name != "HF_HUB_DISABLE_XET"
    )
    assert cache_environment[0]["HF_HUB_DISABLE_XET"] == "1"
    assert os.environ["HF_XET_CACHE"] == "outside-sentinel"
    assert constants.HF_XET_CACHE == "outside-xet"
    assert constants.HF_HUB_DISABLE_XET is False


def test_huggingface_downloader_rejects_cache_escape(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    outside = root / ".tmp" / "outside.gguf"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(b"payload")
    cache = root / ".cache" / "models"
    request = ArtifactDownloadRequest(
        source=ArtifactSource.HUGGING_FACE,
        repository="owner/repository",
        revision=REVISION,
        artifact=ArtifactFile(ArtifactRole.MODEL, "model.gguf", "a" * 64),
        project_root=root,
        destination_file=root / ".tmp" / "staging" / "model.gguf",
        cache_directory=cache,
    )
    downloader = HuggingFaceHubDownloader(
        module_loader=lambda: SimpleNamespace(  # type: ignore[arg-type,return-value]
            hf_hub_download=lambda **_kwargs: str(outside)
        )
    )

    with pytest.raises(ArtifactBootstrapError, match="escaped"):
        downloader.download(request)


def test_download_request_rejects_destination_outside_project_staging(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)

    with pytest.raises(ProjectPathError, match="approved project directory"):
        ArtifactDownloadRequest(
            source=ArtifactSource.HUGGING_FACE,
            repository="owner/repository",
            revision=REVISION,
            artifact=ArtifactFile(ArtifactRole.MODEL, "model.gguf", "a" * 64),
            project_root=root,
            destination_file=root / "models" / "unsafe-stage.gguf",
            cache_directory=root / ".cache" / "models",
        )


def test_github_release_downloader_streams_exact_verified_asset(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    payload = b"verified-runtime-archive"
    archive = ArtifactArchive(
        filename="runtime.zip",
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        members=(
            ArchiveMember(
                ArtifactRole.RUNTIME_EXECUTABLE,
                "llama-server.exe",
                "llama-server.exe",
                "a" * 64,
                1,
            ),
        ),
    )
    request = ArtifactDownloadRequest(
        source=ArtifactSource.GITHUB_RELEASE,
        repository="owner/repository",
        revision=REVISION,
        artifact=archive,
        project_root=root,
        destination_file=root / ".tmp" / "runtime.zip",
        cache_directory=root / ".cache" / "runtime",
    )
    calls: list[tuple[str, str]] = []

    class Response:
        url = SimpleNamespace(scheme="https", host="release-assets.githubusercontent.com")

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self, chunk_size: int):
            assert chunk_size == 1024 * 1024
            yield payload

    class Client:
        def __init__(self, **kwargs: object) -> None:
            assert kwargs["follow_redirects"] is True
            assert kwargs["trust_env"] is False

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def stream(self, method: str, url: str) -> Response:
            calls.append((method, url))
            return Response()

    downloader = GitHubReleaseDownloader(
        "b123",
        module_loader=lambda: SimpleNamespace(Client=Client),
        timeout_seconds=600.0,
    )
    assert downloader.download(request) == request.destination_file
    assert request.destination_file.read_bytes() == payload
    assert calls == [
        ("GET", "https://github.com/owner/repository/releases/download/b123/runtime.zip")
    ]


def test_github_release_downloader_timeout_has_no_source_ceiling() -> None:
    # Decision 315: the former one-hour ceiling is gone; only a non-finite or non-positive
    # value is refused.
    assert GitHubReleaseDownloader("b123", timeout_seconds=7_200.0).timeout_seconds == 7_200.0
    for invalid in (0, -1.0, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="download timeout"):
            GitHubReleaseDownloader("b123", timeout_seconds=invalid)  # type: ignore[arg-type]


def test_github_release_downloader_rejects_unapproved_redirect(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    payload = b"archive"
    archive = ArtifactArchive(
        filename="runtime.zip",
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        members=(
            ArchiveMember(
                ArtifactRole.RUNTIME_EXECUTABLE,
                "llama-server.exe",
                "llama-server.exe",
                "a" * 64,
                1,
            ),
        ),
    )
    request = ArtifactDownloadRequest(
        source=ArtifactSource.GITHUB_RELEASE,
        repository="owner/repository",
        revision=REVISION,
        artifact=archive,
        project_root=root,
        destination_file=root / ".tmp" / "runtime.zip",
        cache_directory=root / ".cache" / "runtime",
    )

    class Response:
        url = SimpleNamespace(scheme="https", host="unapproved.example")

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def raise_for_status(self) -> None:
            return None

    class Client:
        def __init__(self, **_kwargs: object) -> None:
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def stream(self, _method: str, _url: str) -> Response:
            return Response()

    downloader = GitHubReleaseDownloader(
        "b123",
        module_loader=lambda: SimpleNamespace(Client=Client),
        timeout_seconds=600.0,
    )
    with pytest.raises(ArtifactBootstrapError, match="approved origins"):
        downloader.download(request)


def test_loads_bounded_platform_manifest_from_project_configs(project_tmp: Path) -> None:
    root = _test_root(project_tmp)
    config = root / "configs" / "runtime.json"
    config.parent.mkdir(parents=True)
    manifest = approved_llama_cpp_manifest(
        (),
        WINDOWS_CUDA,
        (
            ArtifactArchive(
                filename="runtime.zip",
                sha256="a" * 64,
                size_bytes=10,
                members=(
                    ArchiveMember(
                        ArtifactRole.RUNTIME_EXECUTABLE,
                        "llama-server.exe",
                        "llama-server.exe",
                        "b" * 64,
                        5,
                    ),
                ),
            ),
        ),
    )
    config.write_text(json.dumps(manifest.as_dict()), encoding="utf-8")

    loaded = load_artifact_manifest(ProjectPaths(root), "configs/runtime.json")

    assert loaded == manifest
    assert loaded.platform == WINDOWS_CUDA


def test_manifest_loader_rejects_unknown_fields_and_non_config_paths(
    project_tmp: Path,
) -> None:
    root = _test_root(project_tmp)
    config = root / "configs" / "invalid.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"schema_version":1,"unexpected":true}', encoding="utf-8")

    with pytest.raises(ArtifactManifestError):
        load_artifact_manifest(ProjectPaths(root), "configs/invalid.json")
    with pytest.raises(ArtifactManifestError):
        load_artifact_manifest(ProjectPaths(root), ".tmp/invalid.json")


def test_a_huge_finite_stale_age_does_not_overflow_the_heartbeat_join(project_tmp: Path) -> None:
    """``Thread.join`` raises OverflowError past the platform limit: the stale age is capped."""

    lock_path = _test_root(project_tmp) / ".tmp" / "locks" / "huge-stale.lock"

    with InterProcessArtifactLock(
        lock_path, timeout_seconds=5.0, stale_after_seconds=1e300, poll_interval_seconds=0.001
    ):
        assert lock_path.is_file()
    assert not lock_path.exists()


_OLD_MTIME_NS = 1_600_000_000 * 1_000_000_000


class _HashCounter:
    """Counts streaming SHA-256 objects (no initial data): one per hashed file pass."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.count = 0
        real = hashlib.sha256

        def counting(*args: object, **kwargs: object) -> object:
            self.count += 0 if args else 1
            return real(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(model_artifacts.hashlib, "sha256", counting)


def _settled_bundle(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ArtifactBootstrapper, ArtifactManifest, tuple[Path, ...]]:
    monkeypatch.setattr(model_artifacts, "_verified_files", set())
    root = _test_root(project_tmp)
    payloads = {"model.gguf": b"model", "projector.gguf": b"projector"}
    manifest = _manifest(payloads)
    bootstrapper = _enabled_bootstrapper(root, RecordingDownloader(payloads))
    files = bootstrapper.ensure(manifest).files
    for path in files:
        os.utime(path, ns=(_OLD_MTIME_NS, _OLD_MTIME_NS))
    return bootstrapper, manifest, files


def test_a_settled_bundle_is_hashed_once_per_process_however_often_it_is_verified(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrapper, manifest, files = _settled_bundle(project_tmp, monkeypatch)
    counter = _HashCounter(monkeypatch)

    for _ in range(4):
        bootstrapper.verify(manifest)

    assert counter.count == len(files)


def test_a_file_changed_after_a_memoized_pass_is_hashed_again_and_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrapper, manifest, files = _settled_bundle(project_tmp, monkeypatch)
    bootstrapper.verify(manifest)
    files[0].write_bytes(b"m0del")
    os.utime(files[0], ns=(_OLD_MTIME_NS + 1_000_000_000, _OLD_MTIME_NS + 1_000_000_000))

    with pytest.raises(ArtifactVerificationError, match="sha256 mismatch"):
        bootstrapper.verify(manifest)


def test_a_resized_file_after_a_memoized_pass_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrapper, manifest, files = _settled_bundle(project_tmp, monkeypatch)
    bootstrapper.verify(manifest)
    files[0].write_bytes(b"model-longer")

    with pytest.raises(ArtifactVerificationError, match="size mismatch"):
        bootstrapper.verify(manifest)


def test_a_memoized_file_is_still_checked_against_a_different_expected_digest(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrapper, manifest, files = _settled_bundle(project_tmp, monkeypatch)
    bootstrapper.verify(manifest)
    other = replace(manifest.files[0], sha256="0" * 64)

    with pytest.raises(ArtifactVerificationError, match="sha256 mismatch"):
        model_artifacts._verify_file(files[0], other, files[0].parent, reuse_verified=True)


def test_a_memoized_file_that_becomes_a_symlink_or_missing_is_refused(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrapper, manifest, files = _settled_bundle(project_tmp, monkeypatch)
    bootstrapper.verify(manifest)
    files[0].unlink()

    with pytest.raises(ArtifactVerificationError):
        bootstrapper.verify(manifest)


def test_a_freshly_written_file_is_never_remembered(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrapper, manifest, files = _settled_bundle(project_tmp, monkeypatch)
    for path in files:
        os.utime(path)
    counter = _HashCounter(monkeypatch)

    bootstrapper.verify(manifest)
    bootstrapper.verify(manifest)

    assert counter.count == 2 * len(files)


def test_a_check_that_does_not_ask_for_reuse_always_hashes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrapper, manifest, files = _settled_bundle(project_tmp, monkeypatch)
    bootstrapper.verify(manifest)
    counter = _HashCounter(monkeypatch)

    model_artifacts._verify_file(files[0], manifest.files[0], files[0].parent)
    model_artifacts._verify_file(files[0], manifest.files[0], files[0].parent)

    assert counter.count == 2
