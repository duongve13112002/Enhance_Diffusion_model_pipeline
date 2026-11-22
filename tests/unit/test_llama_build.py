from __future__ import annotations

import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

import image_correction.llama_build as build_module
from image_correction.llama_build import (
    LlamaBuildError,
    LlamaSourceBuilder,
)
from image_correction.model_artifacts import (
    APPROVED_LLAMA_CPP_RELEASE_TAG,
    APPROVED_LLAMA_CPP_REVISION,
    AcceleratorRuntime,
    ArtifactPlatform,
    ArtifactSource,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
)
from image_correction.paths import ProjectPaths
from tests.config_factories import make_llama_build_config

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


def _root(project_tmp: Path) -> Path:
    root = project_tmp / f"llama-build-project-{uuid4().hex}"
    root.mkdir()
    return root


def test_build_config_has_no_source_ceiling_on_jobs_or_deadline() -> None:
    # Decision 315: the former 64-job and two-hour ceilings are the profile's to choose.
    config = make_llama_build_config(WINDOWS_CUDA, parallel_jobs=128, timeout_seconds=14_400)
    assert (config.parallel_jobs, config.timeout_seconds) == (128, 14_400)


def test_build_config_rejects_invalid_cuda_and_resource_values() -> None:
    with pytest.raises(ValueError):
        make_llama_build_config(WINDOWS_CUDA, parallel_jobs=0)
    with pytest.raises(ValueError):
        make_llama_build_config(WINDOWS_CUDA, timeout_seconds=0)
    with pytest.raises(ValueError):
        make_llama_build_config(WINDOWS_CUDA, timeout_seconds=float("inf"))
    with pytest.raises(ValueError):
        make_llama_build_config(WINDOWS_CUDA, cuda_architectures=("sm_90",))
    with pytest.raises(ValueError):
        make_llama_build_config(
            ArtifactPlatform(
                RuntimeOperatingSystem.LINUX,
                RuntimeArchitecture.X86_64,
                AcceleratorRuntime.CPU,
            ),
            cuda_architectures=("90",),
        )


def test_builder_rejects_cross_platform_profile(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(build_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(build_module.platform, "machine", lambda: "x86_64")

    with pytest.raises(LlamaBuildError, match="does not match"):
        LlamaSourceBuilder(ProjectPaths(_root(project_tmp)), make_llama_build_config(WINDOWS_CUDA))


def test_linux_cuda_build_uses_pinned_source_and_project_local_outputs(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp)
    calls: list[tuple[str, ...]] = []
    environments: list[Mapping[str, str]] = []

    monkeypatch.setattr(build_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(build_module.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(build_module.shutil, "which", lambda executable: executable)
    monkeypatch.setattr(
        build_module.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=APPROVED_LLAMA_CPP_REVISION + "\n",
        ),
    )

    def runner(
        command: Sequence[str],
        cwd: Path,
        environment: Mapping[str, str],
        log: Path,
        _timeout: float,
    ) -> None:
        assert cwd == root
        assert log.is_relative_to(root)
        calls.append(tuple(command))
        environments.append(environment)
        if tuple(command[:2]) == ("git", "init"):
            Path(command[2]).mkdir(parents=True, exist_ok=True)
        if tuple(command[:2]) == ("cmake", "--build"):
            executable = root / "build" / "llama.cpp" / "linux-x86_64-cuda-b10883"
            executable = executable / "bin" / "llama-server"
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(b"pinned-linux-runtime")

    result = LlamaSourceBuilder(
        ProjectPaths(root),
        make_llama_build_config(
            LINUX_CUDA,
            allow_network=True,
            parallel_jobs=4,
            cuda_architectures=("90",),
        ),
        command_runner=runner,
    ).build()

    configure = next(command for command in calls if command[:2] == ("cmake", "-S"))
    assert "-DGGML_CUDA=ON" in configure
    assert "-DCMAKE_CUDA_ARCHITECTURES=90" in configure
    assert "-DBUILD_SHARED_LIBS=OFF" in configure
    assert any(f"refs/tags/{APPROVED_LLAMA_CPP_RELEASE_TAG}" in command for command in calls)
    assert all(Path(env["TEMP"]).is_relative_to(root) for env in environments)
    assert result.executable == (
        root / "models" / "llama.cpp" / "linux-x86_64-cuda-b10883" / "llama-server"
    )
    assert result.executable.read_bytes() == b"pinned-linux-runtime"
    assert result.manifest.source is ArtifactSource.GITHUB_SOURCE
    assert result.manifest.platform == LINUX_CUDA
    assert not result.reused

    reused = LlamaSourceBuilder(
        ProjectPaths(root),
        make_llama_build_config(LINUX_CUDA),
        command_runner=lambda *_args: pytest.fail("exact promoted runtime should be reused"),
    ).build()
    assert reused.reused
    assert reused.manifest.sha256 == result.manifest.sha256


def test_source_build_requires_explicit_network_permission(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp)
    monkeypatch.setattr(build_module.platform, "system", lambda: "Windows")
    monkeypatch.setattr(build_module.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(build_module.shutil, "which", lambda executable: executable)

    with pytest.raises(LlamaBuildError, match="network is disabled"):
        LlamaSourceBuilder(
            ProjectPaths(root),
            make_llama_build_config(WINDOWS_CUDA),
            command_runner=lambda *_args: None,
        ).build()


def test_owned_command_records_success_failure_and_timeout(project_tmp: Path) -> None:
    root = _root(project_tmp)
    environment = dict(os.environ)
    success_log = root / "build" / "success.log"
    build_module._run_owned_command(
        (sys.executable, "-c", "print('ok')"),
        root,
        environment,
        success_log,
        10,
    )
    assert "ok" in success_log.read_text(encoding="utf-8")

    with pytest.raises(LlamaBuildError, match="failed"):
        build_module._run_owned_command(
            (sys.executable, "-c", "raise SystemExit(3)"),
            root,
            environment,
            root / "build" / "failure.log",
            10,
        )

    with pytest.raises(LlamaBuildError, match="did not complete"):
        build_module._run_owned_command(
            (sys.executable, "-c", "import time; time.sleep(10)"),
            root,
            environment,
            root / "build" / "timeout.log",
            0.01,
        )


def test_builder_reports_missing_tool_and_invalid_build_output(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp)
    monkeypatch.setattr(build_module.platform, "system", lambda: "Windows")
    monkeypatch.setattr(build_module.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(build_module.shutil, "which", lambda _executable: None)
    builder = LlamaSourceBuilder(ProjectPaths(root), make_llama_build_config(WINDOWS_CUDA))
    with pytest.raises(LlamaBuildError, match="tool"):
        builder.build()

    monkeypatch.setattr(build_module.shutil, "which", lambda executable: executable)
    empty_build = root / "build" / "empty"
    empty_build.mkdir(parents=True)
    with pytest.raises(LlamaBuildError, match="produce one"):
        builder._locate_executable(empty_build)


def test_cpu_source_configuration_disables_cuda(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(project_tmp)
    profile = ArtifactPlatform(
        RuntimeOperatingSystem.LINUX,
        RuntimeArchitecture.X86_64,
        AcceleratorRuntime.CPU,
    )
    monkeypatch.setattr(build_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(build_module.platform, "machine", lambda: "x86_64")
    builder = LlamaSourceBuilder(ProjectPaths(root), make_llama_build_config(profile))
    command = builder._configure_command(root / ".cache/source", root / "build/runtime")

    assert "-DGGML_CUDA=OFF" in command
    assert not any(item.startswith("-DCMAKE_CUDA_ARCHITECTURES=") for item in command)
