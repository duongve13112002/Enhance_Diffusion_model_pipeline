"""Project-local source build for pinned llama.cpp Windows and Linux runtimes."""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import subprocess
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded
from image_correction.model_artifacts import (
    APPROVED_LLAMA_CPP_RELEASE_TAG,
    APPROVED_LLAMA_CPP_REPOSITORY,
    APPROVED_LLAMA_CPP_REVISION,
    AcceleratorRuntime,
    ArtifactFile,
    ArtifactManifest,
    ArtifactPlatform,
    ArtifactRole,
    ArtifactSource,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
    approved_llama_cpp_manifest,
)
from image_correction.paths import ProjectPaths
from image_correction.wait_limits import bounded_wait


class LlamaBuildError(RuntimeError):
    """Redacted source-build failure with detailed logs kept in the project."""


CommandRunner = Callable[
    [Sequence[str], Path, Mapping[str, str], Path, float],
    None,
]


@dataclass(frozen=True, slots=True)
class LlamaBuildConfig:
    """Finite settings for one immutable project-local source build."""

    platform: ArtifactPlatform
    allow_network: bool
    parallel_jobs: int
    timeout_seconds: float
    cuda_architectures: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.platform, ArtifactPlatform):
            raise ValueError("llama.cpp build platform is invalid")
        if type(self.allow_network) is not bool:
            raise ValueError("llama.cpp network permission must be boolean")
        # No source ceiling on build jobs or the build deadline (decision 315): the profile
        # sizes both to the build host.
        if type(self.parallel_jobs) is not int or self.parallel_jobs < 1:
            raise ValueError("llama.cpp build parallelism is invalid")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("llama.cpp build timeout is invalid")
        if self.platform.accelerator not in {
            AcceleratorRuntime.CPU,
            AcceleratorRuntime.CUDA,
        }:
            raise ValueError("source build currently supports CPU or CUDA")
        if self.platform.accelerator is not AcceleratorRuntime.CUDA:
            if self.cuda_architectures:
                raise ValueError("CUDA architectures require a CUDA build")
        elif any(not re.fullmatch(r"[0-9]{2,3}", item) for item in self.cuda_architectures):
            raise ValueError("CUDA architecture identifiers are invalid")


@dataclass(frozen=True, slots=True)
class BuiltLlamaRuntime:
    """Promoted runtime and exact local build provenance."""

    directory: Path
    executable: Path
    manifest: ArtifactManifest
    reused: bool
    configure_log: Path
    build_log: Path


class LlamaSourceBuilder:
    """Acquire a pinned source tree and build only llama-server locally."""

    def __init__(
        self,
        paths: ProjectPaths,
        config: LlamaBuildConfig,
        *,
        command_runner: CommandRunner | None = None,
    ) -> None:
        self._paths = paths
        self._config = config
        self._command_runner = command_runner or _run_owned_command
        self._require_host_platform()

    def build(self) -> BuiltLlamaRuntime:
        """Build and atomically promote one executable, or reuse an exact build."""

        source = self._source_directory()
        build = self._build_directory()
        destination = self._destination_directory()
        configure_log = build / "configure.log"
        build_log = build / "build.log"
        existing = self._reuse_existing(destination, configure_log, build_log)
        if existing is not None:
            return existing
        self._require_tool("git", source.parent / "git-version.log")
        self._require_tool("cmake", source.parent / "cmake-version.log")
        self._ensure_source(source)
        build.mkdir(parents=True, exist_ok=True)
        environment = self._environment()
        self._command_runner(
            self._configure_command(source, build),
            self._paths.root,
            environment,
            configure_log,
            self._config.timeout_seconds,
        )
        self._command_runner(
            (
                "cmake",
                "--build",
                str(build),
                "--config",
                "Release",
                "--target",
                "llama-server",
                "--parallel",
                str(self._config.parallel_jobs),
            ),
            self._paths.root,
            environment,
            build_log,
            self._config.timeout_seconds,
        )
        built_executable = self._locate_executable(build)
        return self._promote(
            built_executable,
            destination,
            configure_log,
            build_log,
        )

    def _require_host_platform(self) -> None:
        expected_os = {
            "windows": RuntimeOperatingSystem.WINDOWS,
            "linux": RuntimeOperatingSystem.LINUX,
        }.get(platform.system().casefold())
        machine = platform.machine().casefold()
        expected_arch = {
            "amd64": RuntimeArchitecture.X86_64,
            "x86_64": RuntimeArchitecture.X86_64,
            "arm64": RuntimeArchitecture.AARCH64,
            "aarch64": RuntimeArchitecture.AARCH64,
        }.get(machine)
        if (
            expected_os is None
            or expected_arch is None
            or self._config.platform.operating_system is not expected_os
            or self._config.platform.architecture is not expected_arch
        ):
            raise LlamaBuildError("llama.cpp build profile does not match this host")

    def _source_directory(self) -> Path:
        return self._paths.resolve(
            f".cache/sources/llama.cpp/{APPROVED_LLAMA_CPP_REVISION}",
            approved_directories={".cache"},
        )

    def _build_directory(self) -> Path:
        identity = _platform_identity(self._config.platform)
        return self._paths.resolve(
            f"build/llama.cpp/{identity}-{APPROVED_LLAMA_CPP_RELEASE_TAG}",
            approved_directories={"build"},
        )

    def _destination_directory(self) -> Path:
        identity = _platform_identity(self._config.platform)
        return self._paths.resolve(
            f"models/llama.cpp/{identity}-{APPROVED_LLAMA_CPP_RELEASE_TAG}",
            approved_directories={"models"},
        )

    def _require_tool(self, executable: str, log: Path) -> None:
        if shutil.which(executable) is None:
            raise LlamaBuildError("required llama.cpp build tool is unavailable")
        self._command_runner(
            (executable, "--version"),
            self._paths.root,
            self._environment(),
            log,
            30.0,
        )

    def _ensure_source(self, source: Path) -> None:
        if source.exists():
            self._verify_source_revision(source)
            return
        if not self._config.allow_network:
            raise LlamaBuildError("pinned llama.cpp source is missing and network is disabled")
        source.parent.mkdir(parents=True, exist_ok=True)
        staging = source.with_name(f".{source.name}.{uuid4().hex}.part")
        clone_log = source.parent / "source-acquisition.log"
        try:
            staging.mkdir()
            self._command_runner(
                ("git", "init", str(staging)),
                self._paths.root,
                self._environment(),
                clone_log,
                self._config.timeout_seconds,
            )
            self._command_runner(
                (
                    "git",
                    "-C",
                    str(staging),
                    "remote",
                    "add",
                    "origin",
                    f"https://github.com/{APPROVED_LLAMA_CPP_REPOSITORY}.git",
                ),
                self._paths.root,
                self._environment(),
                clone_log,
                self._config.timeout_seconds,
            )
            self._command_runner(
                (
                    "git",
                    "-C",
                    str(staging),
                    "-c",
                    "credential.helper=",
                    "fetch",
                    "--depth=1",
                    "origin",
                    f"refs/tags/{APPROVED_LLAMA_CPP_RELEASE_TAG}",
                ),
                self._paths.root,
                self._environment(),
                clone_log,
                self._config.timeout_seconds,
            )
            self._command_runner(
                (
                    "git",
                    "-C",
                    str(staging),
                    "checkout",
                    "--detach",
                    "FETCH_HEAD",
                ),
                self._paths.root,
                self._environment(),
                clone_log,
                self._config.timeout_seconds,
            )
            self._verify_source_revision(staging)
            os.replace(staging, source)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    def _verify_source_revision(self, source: Path) -> None:
        revision_log = source.parent / "source-revision.log"
        self._command_runner(
            (
                "git",
                "-C",
                str(source),
                "diff",
                "--quiet",
                "--ignore-submodules",
                "HEAD",
            ),
            self._paths.root,
            self._environment(),
            revision_log,
            30.0,
        )
        completed = subprocess.run(
            ("git", "-C", str(source), "rev-parse", "HEAD"),
            cwd=self._paths.root,
            env=self._environment(),
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
            shell=False,
        )
        if completed.returncode != 0 or completed.stdout.strip() != APPROVED_LLAMA_CPP_REVISION:
            raise LlamaBuildError("llama.cpp source revision did not match the pin")

    def _configure_command(self, source: Path, build: Path) -> tuple[str, ...]:
        command = [
            "cmake",
            "-S",
            str(source),
            "-B",
            str(build),
            "-DCMAKE_BUILD_TYPE=Release",
            "-DBUILD_SHARED_LIBS=OFF",
            "-DLLAMA_CURL=OFF",
            "-DLLAMA_BUILD_TESTS=OFF",
            "-DLLAMA_BUILD_EXAMPLES=OFF",
            "-DLLAMA_BUILD_TOOLS=OFF",
            "-DLLAMA_BUILD_SERVER=ON",
            "-DGGML_OPENMP=OFF",
            "-DCMAKE_C_COMPILER_LAUNCHER=",
            "-DCMAKE_CXX_COMPILER_LAUNCHER=",
        ]
        if self._config.platform.accelerator is AcceleratorRuntime.CUDA:
            command.append("-DGGML_CUDA=ON")
            if self._config.cuda_architectures:
                command.append(
                    "-DCMAKE_CUDA_ARCHITECTURES=" + ";".join(self._config.cuda_architectures)
                )
        else:
            command.append("-DGGML_CUDA=OFF")
        return tuple(command)

    def _environment(self) -> dict[str, str]:
        temp = self._paths.directory(".tmp", create=True)
        cache = self._paths.directory(".cache", create=True)
        environment = dict(os.environ)
        environment.update(
            {
                "TEMP": str(temp),
                "TMP": str(temp),
                "TMPDIR": str(temp),
                "XDG_CACHE_HOME": str(cache / "xdg"),
                "CCACHE_DIR": str(cache / "ccache"),
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_LFS_SKIP_SMUDGE": "1",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "CMAKE_BUILD_PARALLEL_LEVEL": str(self._config.parallel_jobs),
            }
        )
        return environment

    def _locate_executable(self, build: Path) -> Path:
        name = (
            "llama-server.exe"
            if self._config.platform.operating_system is RuntimeOperatingSystem.WINDOWS
            else "llama-server"
        )
        candidates = (build / "bin" / name, build / "bin" / "Release" / name)
        matches = [item for item in candidates if item.is_file() and not item.is_symlink()]
        if len(matches) != 1:
            raise LlamaBuildError("llama.cpp build did not produce one server executable")
        return matches[0]

    def _promote(
        self,
        source: Path,
        destination: Path,
        configure_log: Path,
        build_log: Path,
    ) -> BuiltLlamaRuntime:
        name = source.name
        size = source.stat().st_size
        digest = _sha256_file(source)
        manifest = approved_llama_cpp_manifest(
            (
                ArtifactFile(
                    role=ArtifactRole.RUNTIME_EXECUTABLE,
                    filename=name,
                    sha256=digest,
                    size_bytes=size,
                ),
            ),
            self._config.platform,
            source=ArtifactSource.GITHUB_SOURCE,
        )
        if destination.exists():
            existing = self._reuse_existing(destination, configure_log, build_log)
            if existing is not None and existing.manifest == manifest:
                return existing
            raise LlamaBuildError("runtime destination already exists with different provenance")
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = self._paths.resolve(
            f".tmp/runtime-build/{manifest.sha256}-{uuid4().hex}.part",
            approved_directories={".tmp"},
        )
        try:
            staging.mkdir(parents=True)
            target = staging / name
            shutil.copyfile(source, target)
            target.chmod(target.stat().st_mode | 0o111)
            (staging / ".artifact-manifest.json").write_text(
                json.dumps(manifest.as_dict(), sort_keys=True, separators=(",", ":")),
                encoding="utf-8",
            )
            os.replace(staging, destination)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return BuiltLlamaRuntime(
            directory=destination,
            executable=destination / name,
            manifest=manifest,
            reused=False,
            configure_log=configure_log,
            build_log=build_log,
        )

    def _reuse_existing(
        self,
        destination: Path,
        configure_log: Path,
        build_log: Path,
    ) -> BuiltLlamaRuntime | None:
        marker = destination / ".artifact-manifest.json"
        if not destination.is_dir() or not marker.is_file():
            return None
        try:
            raw = loads_bounded(marker.read_text(encoding="utf-8"), max_depth=MAX_STORED_JSON_DEPTH)
            if raw.get("source") != ArtifactSource.GITHUB_SOURCE.value:
                return None
            files = raw.get("files")
            if not isinstance(files, list) or len(files) != 1:
                return None
            record = files[0]
            executable = destination / record["filename"]
            if (
                raw.get("repository") != APPROVED_LLAMA_CPP_REPOSITORY
                or raw.get("revision") != APPROVED_LLAMA_CPP_REVISION
                or raw.get("platform") != self._config.platform.as_dict()
                or record.get("role") != ArtifactRole.RUNTIME_EXECUTABLE.value
                or executable.stat().st_size != record.get("size_bytes")
                or _sha256_file(executable) != record.get("sha256")
            ):
                return None
            manifest = approved_llama_cpp_manifest(
                (
                    ArtifactFile(
                        role=ArtifactRole.RUNTIME_EXECUTABLE,
                        filename=record["filename"],
                        sha256=record["sha256"],
                        size_bytes=record["size_bytes"],
                    ),
                ),
                self._config.platform,
                source=ArtifactSource.GITHUB_SOURCE,
            )
        except JsonDepthError:
            raise LlamaBuildError("build marker nesting is invalid") from None
        except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError):
            return None
        return BuiltLlamaRuntime(
            directory=destination,
            executable=executable,
            manifest=manifest,
            reused=True,
            configure_log=configure_log,
            build_log=build_log,
        )


def _platform_identity(value: ArtifactPlatform) -> str:
    return f"{value.operating_system.value}-{value.architecture.value}-{value.accelerator.value}"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_owned_command(
    command: Sequence[str],
    cwd: Path,
    environment: Mapping[str, str],
    log_path: Path,
    timeout_seconds: float,
) -> None:
    """Run one owned process group and terminate it on every timeout or interrupt."""

    log_path.parent.mkdir(parents=True, exist_ok=True)
    creation_flags = 0
    start_new_session = os.name == "posix"
    if os.name == "nt":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    with log_path.open("ab") as log:
        process = subprocess.Popen(
            tuple(command),
            cwd=cwd,
            env=dict(environment),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            shell=False,
            creationflags=creation_flags,
            start_new_session=start_new_session,
        )
        try:
            return_code = process.wait(timeout=bounded_wait(timeout_seconds))
        except BaseException:
            _stop_process_group(process, log)
            raise LlamaBuildError("llama.cpp build command did not complete") from None
    if return_code != 0:
        raise LlamaBuildError("llama.cpp build command failed; inspect project-local logs")


def _stop_process_group(process: subprocess.Popen[bytes], log: BinaryIO) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ("taskkill", "/PID", str(process.pid), "/T", "/F"),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
                timeout=10,
                shell=False,
            )
        except (OSError, subprocess.SubprocessError):
            with suppress(OSError):
                process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
                process.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
        return
    kill_process_group = getattr(os, "killpg", None)
    if kill_process_group is None:
        raise LlamaBuildError("POSIX process-group cleanup is unavailable")
    try:
        kill_process_group(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        with suppress(OSError):
            kill_process_group(process.pid, getattr(signal, "SIGKILL", 9))
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=5)
