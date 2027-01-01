"""Shared CPU live-run preflight (R3-GPU-PREFLIGHT, decision 337(2); R-254, R-255).

Every GPU run calls this first. It loads no model onto the GPU and makes no network call; it
reuses the runtime loader and the offline artifact verifiers (never a weaker copy) and reports
one table row per check with a named failure reason. Any ``fail`` row makes the report fail and
the entry point exit non-zero before it loads a model or makes a paid call.

Statuses: ``pass``; ``fail`` (blocks); ``not_checked`` (the check cannot be made here, with the
reason; it never counts as a pass of the thing it could not see).
"""

from __future__ import annotations

import ast
import contextlib
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO, Any, Final, Literal

from image_correction.wait_limits import bounded_wait

from . import model_artifacts
from .claude_call_ledger import StoreTransferWindowError, store_transfer_window_check
from .config import (
    REFERENCES_TRANSFER_READER_OFF,
    ConfigurationError,
    ResolvedRuntimeSettings,
    load_runtime_settings,
    references_without_store_reader,
)
from .gpu_lease import (
    DEFAULT_LEASE_LABEL,
    GpuLeaseConflictError,
    GpuLeaseError,
    GpuLeaseManager,
    GpuLeasePolicy,
)
from .gpu_preflight_profile import (
    OUTPUT_DIRECTORIES,
    RUNTIME_PROFILE_DIRECTORIES,
    ArtifactGroup,
    LoadedPreflightProfile,
    PreflightProfileError,
    load_preflight_profile,
)
from .paths import ProjectPathError, ProjectPaths

Status = Literal["pass", "fail", "not_checked"]
EXIT_REFUSED: Final = 2

# Protocol-bound: the owning function the precision check looks for in a run's owner modules.
PRECISION_OWNER_CALL: Final = "initialize_owned_torch_precision"
# Protocol-bound: the fixed vendor tool name; the profile decides whether it is required.
NVIDIA_SMI: Final = "nvidia-smi"


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    status: Status
    detail: str


@dataclass(frozen=True, slots=True)
class PreflightReport:
    run_kind: str
    profile_sha256: str | None
    artifact_check: str | None
    checks: tuple[CheckResult, ...]

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(item.status != "fail" for item in self.checks)

    @property
    def exit_code(self) -> int:
        return 0 if self.passed else EXIT_REFUSED

    def render(self) -> str:
        width = max([len(item.name) for item in self.checks] + [5])
        lines = [
            f"GPU preflight: run={self.run_kind} profile_sha256={self.profile_sha256 or 'none'}"
            f" artifact_check={self.artifact_check or 'none'}"
        ]
        lines.extend(
            f"  {item.name.ljust(width)}  {item.status.upper().ljust(11)}  {item.detail}"
            for item in self.checks
        )
        lines.append("PREFLIGHT " + ("PASS" if self.passed else "FAIL"))
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class RunKindSpec:
    """What a run kind may use; the preflight profile chooses within it."""

    local_gpu: bool
    groups: frozenset[ArtifactGroup]
    # Module names (in this package) whose source must call the precision owner function.
    precision_owners: tuple[str, ...]
    # Groups whose models load in the entry point's own process (one TF32 policy for them).
    in_process_groups: frozenset[ArtifactGroup]


_ALL_GROUPS: Final[frozenset[ArtifactGroup]] = frozenset({"sam3", "editor_local", "vlm_qwen_gguf"})
_NONE: Final[frozenset[ArtifactGroup]] = frozenset()

# Registry of run kinds wired this round; a kind is protocol vocabulary, its content a
# classification of what the entry point really starts (see
# tasks/archive/closed-20261231/R3_GPU_PREFLIGHT_TASK.md).
RUN_KINDS: Final[Mapping[str, RunKindSpec]] = {
    "sam_count_dump": RunKindSpec(
        True, frozenset({"sam3"}), ("sam_count_dump",), frozenset({"sam3"})
    ),
    "count_verifier_qualification": RunKindSpec(
        True, frozenset({"sam3", "vlm_qwen_gguf"}), ("sam3_worker",), _NONE
    ),
    "generation_batch_measure": RunKindSpec(False, _NONE, (), _NONE),
    "qwen21_generation_smoke": RunKindSpec(False, _NONE, (), _NONE),
    "qwen21_condition_size_compare": RunKindSpec(
        True, frozenset({"editor_local"}), ("editor_worker",), _NONE
    ),
    "wp10_vlm_live_requalification": RunKindSpec(True, frozenset({"vlm_qwen_gguf"}), (), _NONE),
    "wp13_qwen_live": RunKindSpec(True, frozenset({"vlm_qwen_gguf"}), (), _NONE),
    "wp8_editor_comparison": RunKindSpec(
        True, _ALL_GROUPS, ("sam3_worker", "editor_worker"), _NONE
    ),
    "r3_e2e_generation": RunKindSpec(False, _NONE, (), _NONE),
    "r3_e2e_count_sets": RunKindSpec(
        True, frozenset({"editor_local"}), ("managed_service_server",), _NONE
    ),
    # The reader workers set their own precision from the profile dtype; the entry point only
    # starts the standalone service and calls it over HTTP. The VLM reader also starts the
    # managed Qwen server of its runtime profile (group ``vlm_qwen_gguf``).
    "r3_ocr_readers_live": RunKindSpec(True, frozenset({"ocr_reader", "vlm_qwen_gguf"}), (), _NONE),
}


@dataclass(frozen=True, slots=True)
class RunBinding:
    """What the entry point really runs; the preflight profile must name the same things."""

    run_kind: str
    runtime_profiles: tuple[str, ...]
    outputs: tuple[str, ...] = ()
    # Groups this invocation needs (None: the run kind's whole set may be listed, none forced).
    groups: tuple[ArtifactGroup, ...] | None = None
    # The GPUs this invocation really uses (``runtime_gpu_ids``); required (None is refused) for
    # a local-GPU run kind, where it is compared with the preflight profile's list.
    gpu_ids: tuple[int, ...] | None = None
    # The entry point's own resume flag; ``resume_identity`` is its definition of "the same
    # run" for an existing output (reason string when it is not, None when it is).
    resume: bool = False
    resume_identity: Callable[[Path], str | None] | None = None


@dataclass(frozen=True, slots=True)
class GpuState:
    index: int
    uuid: str
    memory_used_mib: int


@dataclass(frozen=True, slots=True)
class ResidentProcess:
    gpu_uuid: str
    pid: str
    name: str


@dataclass(frozen=True, slots=True)
class SmiSnapshot:
    gpus: tuple[GpuState, ...]
    processes: tuple[ResidentProcess, ...]


class SmiUnavailableError(RuntimeError):
    """``nvidia-smi`` is absent, timed out or answered unparsably."""


class NotCheckedError(Exception):
    """A group verifier cannot see this configuration offline (for example an external one)."""


def query_nvidia_smi(timeout_seconds: float) -> SmiSnapshot:
    """Read-only ``nvidia-smi`` queries; never signals or stops a process."""

    executable = shutil.which(NVIDIA_SMI)
    if executable is None:
        raise SmiUnavailableError("nvidia-smi was not found on PATH")

    def run(arguments: list[str], columns: tuple[str, ...]) -> list[list[str]]:
        # The last column (a process name) may hold a comma; it stays whole.
        try:
            completed = subprocess.run(
                [executable, *arguments, "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=bounded_wait(timeout_seconds),
                check=False,
                env=_smi_environment(),
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise SmiUnavailableError(f"nvidia-smi could not run: {type(error).__name__}") from None
        if completed.returncode != 0:
            raise SmiUnavailableError(f"nvidia-smi exited with {completed.returncode}")
        return [
            [cell.strip() for cell in line.split(",", maxsplit=len(columns) - 1)]
            for line in completed.stdout.splitlines()
            if line.strip()
        ]

    try:
        gpus = tuple(
            GpuState(int(row[0]), row[1], int(float(row[2])))
            for row in run(["--query-gpu=index,uuid,memory.used"], ("index", "uuid", "memory"))
        )
        processes = tuple(
            ResidentProcess(row[0], row[1], row[2])
            for row in run(
                ["--query-compute-apps=gpu_uuid,pid,process_name"], ("gpu_uuid", "pid", "name")
            )
        )
    except (IndexError, ValueError):
        raise SmiUnavailableError("nvidia-smi output could not be parsed") from None
    return SmiSnapshot(gpus, processes)


# Protocol-bound: the names nvidia-smi needs to initialise NVML. On Windows it finds the driver's
# NVML library through ProgramFiles; without it every query exits 255 ("Failed to initialize NVML",
# measured on the 8 GB laptop host, 2026-10-15). Nothing else is forwarded.
SMI_ENVIRONMENT_NAMES: Final = (
    "PATH",
    "SystemRoot",
    "SYSTEMROOT",
    "ProgramFiles",
    "ProgramW6432",
    "LD_LIBRARY_PATH",
)


def _smi_environment() -> dict[str, str]:
    return {name: os.environ[name] for name in SMI_ENVIRONMENT_NAMES if name in os.environ}


GroupVerifier = Callable[[ResolvedRuntimeSettings, bool], str]


@dataclass(frozen=True, slots=True)
class Probes:
    """Seams for the checks that touch the machine; the defaults are the real ones."""

    smi: Callable[[float], SmiSnapshot] = query_nvidia_smi
    group_verifiers: Mapping[str, GroupVerifier] = field(
        default_factory=lambda: dict(DEFAULT_GROUP_VERIFIERS)
    )
    # Takes and at once releases a zero-wait lease; raises GpuLeaseError when held.
    lease_probe: Callable[[Path, tuple[int, ...]], None] = field(
        default=lambda directory, gpu_ids: _probe_lease(directory, gpu_ids)
    )


def _probe_lease(directory: Path, gpu_ids: tuple[int, ...]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    manager = GpuLeaseManager(
        GpuLeasePolicy("dedicated", directory, None, label=DEFAULT_LEASE_LABEL)
    )
    # The context manager releases on every path, an interrupt included.
    with manager.acquire(gpu_ids):
        pass


_VERIFY_FILE_LOCK = threading.Lock()


@contextlib.contextmanager
def _size_only_file_verification() -> Iterator[None]:
    """Skip only the SHA-256 digest inside the shared verifier (profile ``size_and_manifest``).

    Every other check of ``model_artifacts`` (marker equality, closure, links, pinned size)
    still runs; the preflight runs before any worker thread exists.
    """

    original = model_artifacts._verify_file

    def size_only(path: Path, artifact: Any, root: Path, *, reuse_verified: bool = False) -> None:
        # ``reuse_verified`` only mirrors the real signature: this stand-in never hashes, so
        # it neither reads nor fills the verified-file memo.
        del reuse_verified
        try:
            if path.is_symlink() or not path.is_file():
                raise model_artifacts.ArtifactVerificationError(
                    f"artifact is missing: {artifact.filename}"
                )
            path.resolve(strict=True).relative_to(root.resolve(strict=True))
            if artifact.size_bytes is not None and path.stat().st_size != artifact.size_bytes:
                raise model_artifacts.ArtifactVerificationError(
                    f"artifact size mismatch: {artifact.filename}"
                )
        except (OSError, ValueError):
            raise model_artifacts.ArtifactVerificationError(
                f"artifact cannot be read: {artifact.filename}"
            ) from None

    with _VERIFY_FILE_LOCK:
        vars(model_artifacts)["_verify_file"] = size_only
        try:
            yield
        finally:
            vars(model_artifacts)["_verify_file"] = original


@contextlib.contextmanager
def verification_mode(artifact_check: str) -> Iterator[None]:
    if artifact_check == "full":
        yield
    elif artifact_check == "size_and_manifest":
        with _size_only_file_verification():
            yield
    else:
        raise ValueError(f"unknown artifact_check {artifact_check!r}")


def _hash_note(hashed: bool) -> str:
    return "hash verified" if hashed else "hash not verified"


def _verify_sam3(resolved: ResolvedRuntimeSettings, hashed: bool) -> str:
    from .sam3_artifacts import verify_sam3_snapshot

    segmentation = resolved.settings.require_segmentation()
    if segmentation.deployment_mode != "managed_local":
        raise NotCheckedError("segmentation is an external service; its artifacts are remote")
    directory = verify_sam3_snapshot(resolved)
    return f"SAM 3 snapshot {_relative(resolved, directory)} ({_hash_note(hashed)})"


def _local_editors(resolved: ResolvedRuntimeSettings) -> list[tuple[str, Any]]:
    editor = resolved.settings.editor
    found: list[tuple[str, Any]] = []
    if editor is not None:
        if editor.local is not None:
            found.append(("local", editor.local))
        found.extend(sorted(editor.local_services.items()))
    return found


def _verify_editor_local(resolved: ResolvedRuntimeSettings, hashed: bool) -> str:
    from .editor_artifacts import verify_sdxl_inpaint_snapshot
    from .editor_safetensors import preflight_safetensors_package
    from .editor_service import qwen21_bundle_from_settings
    from .flux2_artifacts import verify_flux2_artifact_bundle

    paths = resolved.project_paths
    notes: list[str] = []
    for name, local in _local_editors(resolved):
        if local.deployment_mode != "managed_local":
            notes.append(f"{name}: external")
            continue
        if local.safetensors_package is not None:
            preflight_safetensors_package(
                paths.root, local.safetensors_package, local.backend, local.dtype
            )
            notes.append(f"{name}: safetensors package (verifier always hashes)")
        elif local.backend == "qwen_image_2_1":
            qwen21_bundle_from_settings(paths, local)
            notes.append(f"{name}: qwen_image_2_1 ({_hash_note(hashed)})")
        elif local.backend == "flux2_klein_native_mask":
            verify_flux2_artifact_bundle(
                paths,
                component_snapshot_path=local.model_snapshot_path,
                transformer_gguf_path=local.transformer_gguf_path,
                text_encoder_gguf_path=local.text_encoder_gguf_path,
            )
            notes.append(f"{name}: flux2_klein_native_mask ({_hash_note(hashed)})")
        else:
            verify_sdxl_inpaint_snapshot(
                paths,
                snapshot_path=local.model_snapshot_path,
                weights_variant=local.weights_variant,
                manifest_path=local.artifact_manifest_path,
                manifest_sha256=local.artifact_manifest_sha256,
            )
            notes.append(f"{name}: sdxl_inpainting ({_hash_note(hashed)})")
    if not notes:
        raise ConfigurationError("the runtime profile configures no local editor")
    if all(note.endswith(": external") for note in notes):
        raise NotCheckedError("every editor is an external service; its artifacts are remote")
    return "; ".join(notes)


def _verify_vlm_qwen_gguf(resolved: ResolvedRuntimeSettings, hashed: bool) -> str:
    from .model_artifacts import (
        QWEN4_LMF691_MODEL_ID,
        approved_qwen_manifest,
        verify_qwen_artifact_pair,
    )

    vision = resolved.settings.require_vision()
    if vision.deployment_mode != "managed_local":
        raise NotCheckedError("the Qwen VLM is an external service; its artifacts are remote")
    if vision.model_alias == QWEN4_LMF691_MODEL_ID:
        if not hashed:
            raise ConfigurationError("the split measurement requires full artifact verification")
        from .qwen_service import verify_qwen_measurement_artifacts

        verify_qwen_measurement_artifacts(resolved)
        return "Qwen4 measurement shards, projector and launcher verified by hash"
    approved = approved_qwen_manifest(vision.model_alias)
    configured = (
        vision.artifact_repository,
        vision.artifact_revision,
        vision.gguf_sha256,
        vision.mmproj_sha256,
    )
    expected = (
        approved.repository,
        approved.revision,
        approved.files[0].sha256,
        approved.files[1].sha256,
    )
    if configured != expected:
        raise ConfigurationError("the Qwen profile does not match the approved immutable pair")
    model = resolved.component_paths.get("vision_gguf")
    projector = resolved.component_paths.get("vision_mmproj")
    if not isinstance(model, Path) or not isinstance(projector, Path):
        raise ConfigurationError("the Qwen model paths are incomplete")
    verify_qwen_artifact_pair(resolved.project_paths, model, projector, model_id=vision.model_alias)
    return f"Qwen GGUF and projector pair ({_hash_note(hashed)})"


def _verify_ocr_reader(resolved: ResolvedRuntimeSettings, _hashed: bool) -> str:
    from .ocr_artifacts import verify_reader_weights
    from .ocr_identity import reader_identity

    ocr = resolved.settings.ocr
    if ocr is None:
        raise ConfigurationError("the runtime profile configures no OCR reader")
    if ocr.weights_path is None:
        raise NotCheckedError("this OCR reader has no local weights; its model is a remote service")
    weights = resolved.project_paths.resolve(ocr.weights_path, approved_directories={"models"})
    verify_reader_weights(weights, reader_identity(ocr.reader))
    # The OCR verifier always hashes every pinned file, whatever the preflight's check mode.
    return f"{ocr.reader} weights {_relative(resolved, weights)} (hash verified)"


def _group_gpu_ids(resolved: ResolvedRuntimeSettings, group: str) -> set[int]:
    settings = resolved.settings
    if group == "ocr_reader":
        ocr = settings.ocr
        # Empty unless a local reader runs on CUDA (the VLM reader claims no GPU).
        if ocr is not None and ocr.resources.device == "cuda":
            return set(ocr.resources.gpu_ids)
    elif group == "sam3":
        segmentation = settings.segmentation
        if segmentation is not None and segmentation.deployment_mode == "managed_local":
            return set(segmentation.gpu_ids or ())
    elif group == "editor_local":
        return {
            index
            for _name, local in _local_editors(resolved)
            if local.deployment_mode == "managed_local"
            for index in local.gpu_ids or ()
        }
    elif group == "vlm_qwen_gguf":
        vision = settings.vision
        if vision is not None:
            # Empty unless the VLM is managed_local on CUDA (the production placement rule).
            return {index for group_ids in vision.replica_device_groups() for index in group_ids}
    return set()


def runtime_gpu_ids(
    project_root: str | Path, runtime_profiles: Sequence[str], groups: Sequence[str]
) -> tuple[int, ...] | None:
    """The GPUs the managed local sections of ``groups`` use in these runtime profiles.

    Entry points pass the result as ``RunBinding.gpu_ids``. ``None`` when a profile does not
    load (its ``runtime_profile:<p>`` row names why); external sections contribute nothing.
    """

    found: set[int] = set()
    try:
        for name in runtime_profiles:
            resolved = load_runtime_settings(name, Path(project_root))
            for group in groups:
                found |= _group_gpu_ids(resolved, group)
    except (ConfigurationError, ValueError, OSError, ProjectPathError):
        return None
    return tuple(sorted(found))


DEFAULT_GROUP_VERIFIERS: Final[Mapping[str, GroupVerifier]] = {
    "sam3": _verify_sam3,
    "editor_local": _verify_editor_local,
    "vlm_qwen_gguf": _verify_vlm_qwen_gguf,
    "ocr_reader": _verify_ocr_reader,
}


def _relative(resolved: ResolvedRuntimeSettings, path: Path) -> str:
    try:
        return path.relative_to(resolved.project_paths.root).as_posix()
    except ValueError:
        return path.name


def _norm(value: str) -> str:
    return PurePosixPath(value.replace("\\", "/")).as_posix()


def _error_text(error: BaseException) -> str:
    text = f"{type(error).__name__}: {error}"
    cause = error.__cause__ or error.__context__
    if cause is not None and cause is not error:
        text += f" (caused by {type(cause).__name__}: {cause})"
    return text


def _fail(name: str, reason: str, detail: str) -> CheckResult:
    return CheckResult(name, "fail", f"{reason}: {detail}")


def _check_binding(
    loaded: LoadedPreflightProfile, binding: RunBinding, spec: RunKindSpec
) -> list[CheckResult]:
    profile = loaded.profile
    results: list[CheckResult] = []
    if profile.run_kind != binding.run_kind:
        return [
            _fail(
                "binding",
                "run_kind_mismatch",
                f"the preflight profile is for {profile.run_kind!r}, this run is "
                f"{binding.run_kind!r}",
            )
        ]
    problems: list[str] = []
    if {_norm(v) for v in profile.runtime_profiles} != {_norm(v) for v in binding.runtime_profiles}:
        problems.append(
            "runtime_profiles differ (profile "
            f"{sorted(profile.runtime_profiles)}, run {sorted(binding.runtime_profiles)})"
        )
    if {_norm(v) for v in profile.outputs} != {_norm(v) for v in binding.outputs}:
        problems.append(
            f"outputs differ (profile {sorted(profile.outputs)}, run {sorted(binding.outputs)})"
        )
    unknown = set(profile.artifact_groups) - spec.groups
    if unknown:
        problems.append(f"artifact_groups {sorted(unknown)} do not apply to this run kind")
    missing = set(binding.groups or ()) - set(profile.artifact_groups)
    if missing:
        problems.append(f"artifact_groups lack {sorted(missing)}, which this run needs")
    if not spec.local_gpu and profile.gpu.gpu_ids:
        problems.append("gpu.gpu_ids must be empty for a run with no local model")
    if spec.local_gpu:
        needs_gpu = (
            bool(binding.groups) if binding.groups is not None else bool(profile.artifact_groups)
        )
        if binding.gpu_ids is None:
            problems.append(
                "the entry point did not declare the GPUs it runs on, so the lease and "
                "resident-process checks could not be bound to them"
            )
        elif needs_gpu and not (binding.gpu_ids and profile.gpu.gpu_ids):
            problems.append(
                "gpu_ids are empty for a run that loads a local model (profile "
                f"{list(profile.gpu.gpu_ids)}, run {list(binding.gpu_ids)}); the lease and "
                "resident-process checks would not run"
            )
    if binding.gpu_ids is not None and set(binding.gpu_ids) != set(profile.gpu.gpu_ids):
        problems.append(
            f"gpu_ids differ (profile {list(profile.gpu.gpu_ids)}, run {list(binding.gpu_ids)})"
        )
    if problems:
        results.append(_fail("binding", "binding_mismatch", "; ".join(problems)))
    else:
        results.append(
            CheckResult(
                "binding",
                "pass",
                "profile agrees with the binding the caller declared "
                "(the standalone script derives its binding from the profile)",
            )
        )
    return results


def _check_runtime_profiles(
    paths: ProjectPaths, profile_names: Sequence[str]
) -> tuple[list[CheckResult], list[ResolvedRuntimeSettings]]:
    results: list[CheckResult] = []
    resolved_all: list[ResolvedRuntimeSettings] = []
    for name in profile_names:
        label = f"runtime_profile:{name}"
        try:
            paths.resolve(
                name, approved_directories=RUNTIME_PROFILE_DIRECTORIES, require_exists=True
            )
        except ProjectPathError as error:
            results.append(
                _fail(
                    label,
                    "runtime_profile_unresolvable",
                    f"a runtime profile must be an existing file under configs/ inside the "
                    f"project root (a copy under .tmp or runs is refused by design): {error}",
                )
            )
            continue
        try:
            resolved = load_runtime_settings(name, paths.root)
        except (ConfigurationError, ValueError, OSError) as error:
            results.append(_fail(label, "runtime_profile_refused", _error_text(error)))
            continue
        resolved_all.append(resolved)
        results.append(CheckResult(label, "pass", "loaded and validated"))
        if references_without_store_reader(resolved.settings):
            results.append(
                _fail(
                    label,
                    REFERENCES_TRANSFER_READER_OFF,
                    "automatic references with the consumer reader not judge drop every store "
                    "reference (no receipt can be current); set "
                    "requirement_planner.language_fields.model_text_reader to a judge or turn "
                    "the automatic references off",
                )
            )
        window_check = store_transfer_window_check(resolved)
        if window_check is not None:
            try:
                window_check()
            except StoreTransferWindowError as error:
                results.append(_fail(label, error.code, str(error)))
    return results, resolved_all


def _check_paths(
    paths: ProjectPaths,
    resolved_all: Sequence[ResolvedRuntimeSettings],
    loaded: LoadedPreflightProfile,
) -> CheckResult:
    root = paths.root.resolve()
    bad: list[str] = []
    candidates: list[tuple[str, Path]] = []
    for resolved in resolved_all:
        for group in (resolved.managed_paths, resolved.component_paths):
            candidates.extend(
                (key, value) for key, value in group.items() if isinstance(value, Path)
            )
    for key, value in candidates:
        try:
            value.resolve().relative_to(root)
        except (OSError, ValueError):
            bad.append(key)
    try:
        paths.resolve(
            loaded.profile.gpu.lease_directory, approved_directories={".tmp"}, require_exists=False
        )
    except ProjectPathError as error:
        bad.append(f"gpu.lease_directory ({error})")
    if bad:
        return _fail("paths", "path_outside_root", ", ".join(sorted(set(bad))))
    return CheckResult(
        "paths", "pass", f"{len(candidates)} configured paths inside the project root"
    )


def _check_artifacts(
    loaded: LoadedPreflightProfile,
    resolved_all: Sequence[ResolvedRuntimeSettings],
    probes: Probes,
) -> list[CheckResult]:
    profile = loaded.profile
    if not profile.artifact_groups:
        return [CheckResult("artifacts", "pass", "this run kind loads no local model artifact")]
    if not resolved_all:
        return [
            CheckResult(f"artifacts:{group}", "not_checked", "no runtime profile loaded")
            for group in profile.artifact_groups
        ]
    hashed = profile.artifact_check == "full"
    results: list[CheckResult] = []
    for group in profile.artifact_groups:
        label = f"artifacts:{group}"
        verifier = probes.group_verifiers.get(group)
        if verifier is None:
            results.append(_fail(label, "artifact_group_unknown", f"no verifier for {group}"))
            continue
        details: list[str] = []
        failure: CheckResult | None = None
        for resolved in resolved_all:
            if group == "sam3" and resolved.settings.segmentation is None:
                continue
            if group == "vlm_qwen_gguf" and resolved.settings.vision is None:
                continue
            if group == "ocr_reader" and resolved.settings.ocr is None:
                continue
            if group == "editor_local" and not _local_editors(resolved):
                continue
            try:
                with verification_mode(profile.artifact_check):
                    details.append(verifier(resolved, hashed))
            except NotCheckedError as error:
                details.append(f"not checked: {error}")
            except (FileNotFoundError, NotADirectoryError):
                failure = _fail(
                    label, "artifact_missing", "a pinned artifact file or directory is absent"
                )
            except Exception as error:
                failure = _fail(label, "artifact_verification_failed", _error_text(error))
            if failure is not None:
                break
        if failure is not None:
            results.append(failure)
        elif not details:
            results.append(
                _fail(
                    label,
                    "artifact_group_not_configured",
                    "no listed runtime profile configures it",
                )
            )
        elif any(item.startswith("not checked") for item in details):
            # Partly verified is not verified: the row says so instead of passing.
            note = (
                "partly checked: " if not all(i.startswith("not checked") for i in details) else ""
            )
            results.append(CheckResult(label, "not_checked", note + "; ".join(details)))
        else:
            results.append(CheckResult(label, "pass", "; ".join(details)))
    return results


def _calls_precision_owner(source: str) -> bool:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            target = node.func
            name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
            if name == PRECISION_OWNER_CALL:
                return True
    return False


def _allow_tf32_values(
    resolved_all: Sequence[ResolvedRuntimeSettings], groups: frozenset[ArtifactGroup]
) -> set[bool]:
    values: set[bool] = set()
    for resolved in resolved_all:
        segmentation = resolved.settings.segmentation
        if (
            "sam3" in groups
            and segmentation is not None
            and segmentation.deployment_mode == "managed_local"
        ):
            values.add(bool(segmentation.allow_tf32))
        if "editor_local" in groups:
            for _, local in _local_editors(resolved):
                if local.deployment_mode == "managed_local":
                    values.add(bool(local.allow_tf32))
    return values


def _check_precision(
    spec: RunKindSpec,
    profile_groups: frozenset[ArtifactGroup],
    resolved_all: Sequence[ResolvedRuntimeSettings],
    module_directory: Path,
) -> CheckResult:
    if not spec.precision_owners:
        return CheckResult("precision", "pass", "no torch precision owner is needed by this run")
    missing: list[str] = []
    for owner in spec.precision_owners:
        try:
            source = (module_directory / f"{owner}.py").read_text(encoding="utf-8")
        except OSError:
            missing.append(f"{owner}.py (unreadable)")
            continue
        if not _calls_precision_owner(source):
            missing.append(f"{owner}.py")
    if missing:
        return _fail(
            "precision",
            "precision_not_owned",
            f"{', '.join(missing)} does not call {PRECISION_OWNER_CALL}; the run script must "
            "own the torch precision baseline (a test fixture never does)",
        )
    policies = _allow_tf32_values(resolved_all, spec.in_process_groups & profile_groups)
    if len(policies) > 1:
        return _fail(
            "precision",
            "precision_policy_mixed",
            "the in-process models configure different allow_tf32 values",
        )
    return CheckResult(
        "precision",
        "pass",
        f"owned by {', '.join(spec.precision_owners)} (module names); in-process allow_tf32="
        f"{sorted(policies) if policies else 'n/a'}",
    )


def _check_outputs(
    paths: ProjectPaths, loaded: LoadedPreflightProfile, binding: RunBinding
) -> CheckResult:
    if not loaded.profile.outputs:
        return CheckResult("outputs", "pass", "no output path is declared for this run")
    problems: list[str] = []
    for name in loaded.profile.outputs:
        try:
            target = paths.resolve(name, approved_directories=OUTPUT_DIRECTORIES)
        except ProjectPathError as error:
            problems.append(f"output_path_refused: {name!r}: {error}")
            continue
        try:
            if not target.exists() and not target.is_symlink():
                continue
            if target.is_dir() and not any(target.iterdir()):
                continue
        except OSError as error:
            problems.append(f"output_unreadable: {name!r}: {error}")
            continue
        if not binding.resume:
            problems.append(f"output_not_fresh: {name!r} exists and is not empty")
        elif binding.resume_identity is None:
            problems.append(f"resume_identity_unavailable: {name!r} has no identity definition")
        else:
            reason = binding.resume_identity(target)
            if reason is not None:
                problems.append(f"output_resume_identity_mismatch: {name!r}: {reason}")
    if problems:
        return CheckResult("outputs", "fail", "; ".join(problems))
    state = "resume allowed by the entry point" if binding.resume else "fresh"
    return CheckResult("outputs", "pass", f"{len(loaded.profile.outputs)} output(s) {state}")


def _check_credentials(
    loaded: LoadedPreflightProfile, resolved_all: Sequence[ResolvedRuntimeSettings]
) -> CheckResult:
    names = loaded.profile.required_credentials
    if not names:
        return CheckResult("credentials", "pass", "no key file is required")
    problems: list[str] = []
    for name in names:
        located = [r.credential_paths[name] for r in resolved_all if name in r.credential_paths]
        if not located:
            problems.append(f"credential_not_configured: {name}")
            continue
        for path in located:
            # Existence only: the content of a key file is never opened.
            try:
                present = path.is_file()
            except OSError:
                present = False
            if not present:
                problems.append(f"credential_missing: {name}")
                break
    if problems:
        return CheckResult("credentials", "fail", "; ".join(problems))
    return CheckResult("credentials", "pass", f"{len(names)} key file(s) exist (content not read)")


def _check_gpu(
    paths: ProjectPaths, loaded: LoadedPreflightProfile, probes: Probes
) -> list[CheckResult]:
    gpu = loaded.profile.gpu
    if not gpu.gpu_ids:
        reason = "no local GPU work in this run"
        return [
            CheckResult("gpu_lease", "not_checked", reason),
            CheckResult("gpu_processes", "not_checked", reason),
        ]
    results: list[CheckResult] = []
    try:
        directory = paths.resolve(
            gpu.lease_directory, approved_directories={".tmp"}, require_exists=False
        )
        probes.lease_probe(directory, gpu.gpu_ids)
        results.append(CheckResult("gpu_lease", "pass", f"GPUs {list(gpu.gpu_ids)} not leased"))
    except GpuLeaseConflictError:
        results.append(
            _fail(
                "gpu_lease",
                "gpu_lease_busy",
                f"a process holds a lease on GPUs {list(gpu.gpu_ids)}",
            )
        )
    except (GpuLeaseError, OSError, ValueError, ProjectPathError) as error:
        results.append(_fail("gpu_lease", "gpu_lease_unavailable", _error_text(error)))
    try:
        snapshot = probes.smi(gpu.nvidia_smi_timeout_seconds)
    except SmiUnavailableError as error:
        if gpu.nvidia_smi == "required":
            results.append(_fail("gpu_processes", "nvidia_smi_unavailable", str(error)))
        else:
            results.append(CheckResult("gpu_processes", "not_checked", str(error)))
        return results
    selected = {state.uuid: state for state in snapshot.gpus if state.index in gpu.gpu_ids}
    missing = sorted(set(gpu.gpu_ids) - {state.index for state in selected.values()})
    problems = [f"gpu_not_visible: index {index}" for index in missing]
    allowed = {name.casefold() for name in gpu.allowed_resident_processes}
    for state in selected.values():
        if state.memory_used_mib > gpu.max_used_memory_mib:
            problems.append(
                f"gpu_memory_in_use: GPU {state.index} uses {state.memory_used_mib} MiB "
                f"(limit {gpu.max_used_memory_mib})"
            )
    for process in snapshot.processes:
        if process.gpu_uuid not in selected:
            continue
        # Fail closed: a name the driver does not report ("[N/A]", empty) is never allowed.
        reported = process.name.strip()
        known = bool(reported) and not reported.startswith("[")
        base = PurePosixPath(reported.replace("\\", "/")).name.casefold() if known else reported
        if not known or base not in allowed:
            problems.append(
                f"gpu_process_resident: pid {process.pid} {base or '<no name>'} on GPU "
                f"{selected[process.gpu_uuid].index}"
            )
    if problems:
        results.append(CheckResult("gpu_processes", "fail", "; ".join(problems)))
    else:
        results.append(
            CheckResult(
                "gpu_processes", "pass", f"GPUs {list(gpu.gpu_ids)} idle within the profile limits"
            )
        )
    return results


def run_preflight(
    project_root: str | Path,
    preflight_profile: str | Path | None,
    binding: RunBinding,
    *,
    probes: Probes | None = None,
    module_directory: Path | None = None,
) -> PreflightReport:
    """Run every check; the report fails if any row failed. Raises nothing for a bad input."""

    probes = probes or Probes()
    directory = module_directory or Path(__file__).resolve().parent
    spec = RUN_KINDS.get(binding.run_kind)
    if spec is None:
        row = _fail("profile", "run_kind_unknown", f"{binding.run_kind!r} is not registered")
        return PreflightReport(binding.run_kind, None, None, (row,))
    if preflight_profile is None:
        row = _fail(
            "profile",
            "preflight_profile_required",
            "a GPU run needs --preflight-profile; the preflight is never skipped",
        )
        return PreflightReport(binding.run_kind, None, None, (row,))
    try:
        paths = ProjectPaths(Path(project_root))
        loaded = load_preflight_profile(paths, preflight_profile)
    except (PreflightProfileError, ProjectPathError, OSError, ValueError) as error:
        row = _fail("profile", "preflight_profile_refused", str(error))
        return PreflightReport(binding.run_kind, None, None, (row,))
    checks: list[CheckResult] = [CheckResult("profile", "pass", f"loaded {loaded.path.name}")]
    checks.extend(_check_binding(loaded, binding, spec))
    runtime_rows, resolved_all = _check_runtime_profiles(paths, binding.runtime_profiles)
    checks.extend(runtime_rows)
    checks.append(_check_paths(paths, resolved_all, loaded))
    checks.extend(_check_artifacts(loaded, resolved_all, probes))
    checks.append(
        _check_precision(spec, frozenset(loaded.profile.artifact_groups), resolved_all, directory)
    )
    checks.append(_check_outputs(paths, loaded, binding))
    checks.append(_check_credentials(loaded, resolved_all))
    checks.extend(_check_gpu(paths, loaded, probes))
    return PreflightReport(
        binding.run_kind, loaded.sha256, loaded.profile.artifact_check, tuple(checks)
    )


def enforce_preflight(
    project_root: str | Path,
    preflight_profile: str | Path | None,
    binding: RunBinding,
    *,
    probes: Probes | None = None,
    stream: IO[str] | None = None,
) -> int | None:
    """Entry-point gate: ``None`` to proceed, else the exit code after printing the table.

    Call before any model load, server start or paid call.
    """

    report = run_preflight(project_root, preflight_profile, binding, probes=probes)
    print(report.render(), file=stream or sys.stderr)
    return None if report.passed else report.exit_code


def add_preflight_argument(parser: Any, *, required: bool = True) -> None:
    """The ``--preflight-profile`` argument every GPU entry point carries.

    ``required=False`` only for a parser with a CPU-only mode before the GPU mode; the GPU mode
    then passes ``None`` to ``enforce_preflight``, which refuses it by name.
    """

    parser.add_argument(
        "--preflight-profile",
        required=required,
        help="project-relative gpu-preflight profile under configs/preflight/ "
        "(enabled: true is required; the preflight is never skipped)",
    )
