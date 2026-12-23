"""Two-phase live qualification for the managed SDXL editor.

The qualification child exercises the same capability-free SDXL inference core
used by normal editing. Only the report verifier may construct capabilities.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, Self, cast

from PIL import Image, ImageChops, ImageStat
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    model_validator,
)

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.safe_artifact_io import read_at_most
from image_correction.wait_limits import bounded_wait

from .concurrency import failure_cause
from .config import (
    LEGACY_SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS,
    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    SDXL_INPAINT_REVISION,
)
from .editor_artifacts import verify_sdxl_inpaint_snapshot
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CapabilityEvidenceBinding,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditorCapabilities,
    IdempotencySupport,
    MaskExecutionEvidence,
    MaskTransport,
    ReferenceSupport,
)
from .editor_process import EditorProcessConfig, project_editor_environment, project_editor_python
from .local_editor import (
    SDXL_BACKEND_ID,
    SDXL_MODEL_ID,
    SDXL_RUNTIME_REVISION,
    SdxlBackendConfig,
    SdxlDiffusersBackend,
    SdxlRawInferenceItem,
)
from .paths import ProjectPathError, ProjectPaths, resolve_project_path
from .process_origin import child_origin_refusal
from .qualification_settings import QualificationCriteria, qualification_from_runtime
from .qwen_smoke import MissedSamples, _gpu_memory_snapshot, _process_rss_bytes, required_sample
from .resource_envelope import ResourceInventoryProbe
from .runtime_pins import RuntimePinError, verify_pinned_diffusers
from .sam3_process_ownership import (
    WindowsJob,
    WindowsOwnedProcess,
    establish_linux_parent_death,
    linux_process_group_ids,
)


def _verify_configured_snapshot(paths: ProjectPaths, local: Any) -> Path:
    configured = getattr(local, "model_snapshot_path", SDXL_INPAINT_MODEL_SNAPSHOT_PATH)
    return verify_sdxl_inpaint_snapshot(
        paths,
        snapshot_path=configured,
        weights_variant=local.weights_variant,
        manifest_path=local.artifact_manifest_path,
        manifest_sha256=local.artifact_manifest_sha256,
    )


if TYPE_CHECKING:
    from .cli import EditorLiveSmokeResult


class _GpuBackendConfig(Protocol):
    @property
    def device(self) -> str: ...

    @property
    def gpu_id(self) -> int | None: ...


_REPORT_NAME = "sdxl-editor-qualification.json"
_FAILURE_REPORT_NAME = "sdxl-editor-qualification-failure.json"
_CHILD_REPORT_NAME = "sdxl-editor-qualification-child.json"
_CHILD_FAILURE_REPORT_NAME = "sdxl-editor-qualification-child-failure.json"
_MAX_REPORT_BYTES = 4 * 1024 * 1024
_CASE_NAMES = frozenset({"empty", "full", "partial", "batch_a", "batch_b"})
# The immutable v4 report predates the policy-only loader split below. Its
# backend core remains acceptable only while the separately pinned core bytes match.
_APPROVED_BASE_IMPLEMENTATION_CORES = {
    "bbba7a759776c964553401381c7c76848a3dffd1edbbd28b7f7c941667791265": (
        "e96cb9519dee8d9801f093f08dbcc8f2a30ee3cc8de9d838cdbc2f4315d03513"
    ),
}


class EditorLiveSmokeError(RuntimeError):
    """Redacted live-qualification failure with project-local evidence."""


class _SmokeModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class GpuRuntimeIdentity(_SmokeModel):
    index: StrictInt = Field(ge=0)
    name: str = Field(min_length=1, max_length=256)
    memory_total_mib: StrictInt = Field(ge=1)
    driver_version: str = Field(min_length=1, max_length=64)


class GpuBoardSample(GpuRuntimeIdentity):
    memory_used_mib: StrictInt = Field(ge=0)


class SdxlRuntimeIdentity(_SmokeModel):
    diffusers_version: Literal["0.41.0.dev0"]
    torch_version: str = Field(min_length=1, max_length=128)
    torch_cuda_version: str | None = Field(default=None, max_length=64)
    device: Literal["cpu", "cuda"]
    dtype: Literal["float16", "bfloat16", "float32"]
    gpu_ids: tuple[StrictInt, ...]
    gpu_devices: tuple[GpuRuntimeIdentity, ...]

    @model_validator(mode="after")
    def validate_device_identity(self) -> Self:
        if self.device == "cuda":
            if not self.gpu_ids or tuple(item.index for item in self.gpu_devices) != self.gpu_ids:
                raise ValueError("CUDA runtime identity is incomplete")
            if self.torch_cuda_version is None:
                raise ValueError("CUDA runtime identity lacks its Torch CUDA version")
        elif self.gpu_ids or self.gpu_devices:
            raise ValueError("CPU runtime identity cannot claim GPUs")
        return self


class QualificationCaseEvidence(_SmokeModel):
    name: Literal["empty", "full", "partial", "batch_a", "batch_b"]
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mask_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_file: str = Field(pattern=r"^candidate-[a-z_]+\.png$")
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    elapsed_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    mean_absolute_error: StrictFloat = Field(ge=0, le=255)
    inside_mask_mae: StrictFloat | None = Field(default=None, ge=0, le=255)
    outside_mask_mae: StrictFloat | None = Field(default=None, ge=0, le=255)
    raw_candidate_retained: Literal[True]


class QualificationCallEvidence(_SmokeModel):
    case_names: tuple[str, ...] = Field(min_length=1, max_length=8)
    batch_size: StrictInt = Field(ge=1)
    native_list_inputs: Literal[True]
    single_pipeline_call: Literal[True]
    started_monotonic: StrictFloat = Field(ge=0)
    ended_monotonic: StrictFloat = Field(ge=0)

    @model_validator(mode="after")
    def validate_call(self) -> Self:
        if len(self.case_names) != self.batch_size or self.ended_monotonic < self.started_monotonic:
            raise ValueError("qualification call evidence is inconsistent")
        return self


class QualificationChildEvidence(_SmokeModel):
    precision_owner: dict[str, object]
    runtime: SdxlRuntimeIdentity
    cases: tuple[QualificationCaseEvidence, ...]
    calls: tuple[QualificationCallEvidence, ...]
    inference_complete: Literal[True]

    @model_validator(mode="after")
    def require_complete_execution(self) -> Self:
        from .resources import validate_precision_owner

        validate_precision_owner(
            self.precision_owner, cast(bool, self.precision_owner.get("policy"))
        )
        if {item.name for item in self.cases} != _CASE_NAMES:
            raise ValueError("qualification child evidence is incomplete")
        batch_calls = [item for item in self.calls if item.batch_size == 2]
        if len(batch_calls) != 1 or set(batch_calls[0].case_names) != {"batch_a", "batch_b"}:
            raise ValueError("qualification did not execute one exact two-item list batch")
        return self


class ResourceEvidence(_SmokeModel):
    qualification: QualificationCriteria
    baseline_board_gpu: tuple[GpuBoardSample, ...]
    peak_board_used_mib: tuple[StrictInt, ...]
    after_board_gpu: tuple[GpuBoardSample, ...]
    child_peak_rss_bytes: StrictInt = Field(ge=1)
    child_rss_after_bytes: None = None
    process_reaped: Literal[True]
    resource_returned: Literal[True]
    # Board samples that did not answer; None in a record written before they were counted.
    missed_board_samples: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_resource_return(self) -> Self:
        baseline = {item.index: item for item in self.baseline_board_gpu}
        after = {item.index: item for item in self.after_board_gpu}
        if (
            baseline.keys() != after.keys()
            or len(self.peak_board_used_mib) != len(baseline)
            or any(
                after[index].name != item.name
                or after[index].driver_version != item.driver_version
                or after[index].memory_total_mib != item.memory_total_mib
                or after[index].memory_used_mib
                > item.memory_used_mib + self.qualification.vram_return_tolerance_mib
                for index, item in baseline.items()
            )
        ):
            raise ValueError("qualification resources did not return near baseline")
        ordered_ids = sorted(baseline)
        if any(
            peak
            < max(
                baseline[index].memory_used_mib,
                after[index].memory_used_mib,
            )
            for index, peak in zip(ordered_ids, self.peak_board_used_mib, strict=True)
        ):
            raise ValueError("qualification peak resource sample is inconsistent")
        return self


class SdxlQualificationReport(_SmokeModel):
    qualification: QualificationCriteria
    precision_owner: dict[str, object]
    schema_version: Literal["0.1"]
    evidence_type: Literal["gpu_live"]
    test: Literal["sdxl_editor_qualification"]
    passed: Literal[True]
    backend_id: Literal["sdxl_inpaint"]
    provider_id: Literal["diffusers"]
    model_id: Literal["sdxl-inpaint-0.1"]
    model_repository: Literal["diffusers/stable-diffusion-xl-1.0-inpainting-0.1"]
    model_revision: Literal["115134f363124c53c7d878647567d04daf26e41e"]
    runtime_revision: Literal["diffusers-0.41.0.dev0-e0118ade2f60"]
    artifact_manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    input_source_file: Literal["input-source.bin"]
    execution_source_file: Literal["source.png"]
    input_source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    execution_source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_width: StrictInt = Field(ge=1)
    source_height: StrictInt = Field(ge=1)
    runtime: SdxlRuntimeIdentity
    cases: tuple[QualificationCaseEvidence, ...]
    calls: tuple[QualificationCallEvidence, ...]
    mask_convention: Literal["white pixels identify editable source pixels"]
    empty_full_partial_tested: Literal[True]
    source_canvas_tested: Literal[True]
    compatible_two_item_list_batch_observed: Literal[True]
    compatible_batch_shared_call_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    resources: ResourceEvidence
    child_core_unloaded: Literal[True]
    process_teardown_complete: Literal[True]
    cloud_called: Literal[False]
    credential_loaded: Literal[False]

    @model_validator(mode="after")
    def require_qualifying_measurements(self) -> Self:
        from .resources import validate_precision_owner

        validate_precision_owner(
            self.precision_owner, cast(bool, self.precision_owner.get("policy"))
        )
        if {item.name for item in self.cases} != _CASE_NAMES:
            raise ValueError("qualification report has partial case evidence")
        if self.resources.qualification != self.qualification:
            raise ValueError("resource qualification criteria differ from the report")
        by_name = {item.name: item for item in self.cases}
        if by_name["empty"].mean_absolute_error > self.qualification.empty_mask_max_mae:
            raise ValueError("empty-mask no-op behavior exceeded its qualification bound")
        if by_name["full"].mean_absolute_error < self.qualification.edit_region_min_mae:
            raise ValueError("full-mask edit behavior was not observable")
        for name in ("partial", "batch_a", "batch_b"):
            item = by_name[name]
            if (
                item.inside_mask_mae is None
                or item.outside_mask_mae is None
                or item.inside_mask_mae < self.qualification.edit_region_min_mae
                or item.outside_mask_mae > self.qualification.outside_mask_max_mae
            ):
                raise ValueError("partial-mask behavior exceeded its qualification bounds")
        if any(
            item.width != self.source_width
            or item.height != self.source_height
            or item.source_sha256 != self.execution_source_sha256
            for item in self.cases
        ):
            raise ValueError("qualification did not retain exact source geometry")
        if not any(item.batch_size == 2 for item in self.calls):
            raise ValueError("qualification lacks native list-batch evidence")
        return self


@dataclass(frozen=True, slots=True)
class QualificationProcessEvidence:
    child: QualificationChildEvidence
    baseline_board_gpu: tuple[GpuBoardSample, ...]
    peak_board_used_mib: tuple[int, ...]
    after_board_gpu: tuple[GpuBoardSample, ...]
    child_peak_rss_bytes: int
    child_rss_after_bytes: int | None
    process_reaped: bool
    resource_returned: bool
    missed_board_samples: int


@dataclass(frozen=True, slots=True)
class SdxlQualificationPlan:
    qualification: QualificationCriteria
    project_root: Path
    output_directory: Path
    backend: SdxlBackendConfig
    source_path: Path
    source_sha256: str
    masks: Mapping[str, Path]
    prompt: str
    timeout_seconds: float


class QualificationRunner(Protocol):
    @property
    def teardown_complete(self) -> bool: ...

    def run(self) -> QualificationProcessEvidence: ...

    def close(self) -> None: ...


class SubprocessQualificationRunner:
    """Own one transient qualification child and reap it on every exit path."""

    def __init__(self, plan: SdxlQualificationPlan, process_config: EditorProcessConfig) -> None:
        self.plan = plan
        self.process_config = process_config
        self._process: subprocess.Popen[bytes] | WindowsOwnedProcess | None = None
        self._job: WindowsJob | None = None
        self._log: Any | None = None
        self._closed = False

    @property
    def teardown_complete(self) -> bool:
        return self._closed and self._process is None

    def run(self) -> QualificationProcessEvidence:
        if self._process is not None or self._closed:
            raise EditorLiveSmokeError("qualification runner cannot be reused")
        launch_path = self.plan.output_directory / "qualification-launch.json"
        _write_new_json(launch_path, _launch_payload(self.plan))
        log_path = self.plan.output_directory / "qualification-child.log"
        self._log = log_path.open("xb")
        misses = MissedSamples(self.plan.qualification.max_consecutive_missed_samples)
        baseline = _required_board_samples(self.process_config.backend, misses, _gpu_board_samples)
        samples: list[tuple[GpuBoardSample, ...]] = [baseline]
        rss_samples: list[int] = []
        child_pid: int | None = None
        try:
            if sys.platform == "win32":
                self._job = WindowsJob()
            elif sys.platform != "linux":
                raise EditorLiveSmokeError("qualification ownership supports Windows and Linux")
            argv = [
                str(project_editor_python(self.plan.project_root)),
                "-m",
                "image_correction.editor_smoke",
                "--qualification-child",
                "--parent-pid",
                str(os.getpid()),
                "--launch",
                str(launch_path),
            ]
            if self._job is not None:
                self._process = self._job.spawn_project_python(
                    project_root=self.plan.project_root,
                    argv=argv,
                    cwd=self.plan.project_root,
                    env=project_editor_environment(self.process_config),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=self._log,
                    creationflags=_creation_flags(),
                    cleanup_timeout_seconds=self.process_config.kill_seconds,
                )
            else:
                self._process = subprocess.Popen(
                    argv,
                    cwd=self.plan.project_root,
                    env=project_editor_environment(self.process_config),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=self._log,
                    shell=False,
                    close_fds=True,
                    start_new_session=True,
                )
            child_pid = self._process.pid
            observed_process_ids: set[int] = {child_pid}
            deadline = time.monotonic() + self.plan.timeout_seconds
            while self._process.poll() is None:
                if time.monotonic() >= deadline:
                    raise TimeoutError("SDXL qualification child exceeded its deadline")
                observed_process_ids.update(
                    self._job.process_ids()
                    if self._job is not None
                    else linux_process_group_ids(child_pid)
                )
                rss = _process_rss_bytes(self._process.pid)
                if rss is not None:
                    rss_samples.append(rss)
                samples.append(_gpu_board_samples(self.process_config.backend))
                time.sleep(0.2)
            exit_code = self._process.wait(timeout=bounded_wait(self.process_config.kill_seconds))
            if exit_code != 0:
                raise EditorLiveSmokeError("SDXL qualification child failed")
            fragment = _read_json_new_contract(
                self.plan.output_directory / _CHILD_REPORT_NAME,
                QualificationChildEvidence,
            )
            from .resources import precision_owner_in_tree, validate_precision_owner

            validate_precision_owner(fragment.precision_owner, self.plan.backend.allow_tf32)
            if not precision_owner_in_tree(fragment.precision_owner, observed_process_ids):
                raise EditorLiveSmokeError(
                    "SDXL ownership belongs to a process outside the child tree"
                )
        finally:
            self.close()
        after = _gpu_board_samples(self.process_config.backend)
        samples.append(after)
        return_deadline = (
            time.monotonic()
            + self.process_config.shutdown_seconds
            + self.process_config.kill_seconds
        )
        while (
            not _resources_returned(
                baseline,
                after,
                qualification=self.plan.qualification,
            )
            and time.monotonic() < return_deadline
        ):
            time.sleep(0.2)
            after = _gpu_board_samples(self.process_config.backend)
            samples.append(after)
        peak = _peak_gpu_used(samples)
        rss_after = _process_rss_bytes(child_pid)
        returned = (
            _resources_returned(
                baseline,
                after,
                qualification=self.plan.qualification,
            )
            and rss_after is None
        )
        return QualificationProcessEvidence(
            child=fragment,
            baseline_board_gpu=baseline,
            peak_board_used_mib=peak,
            after_board_gpu=after,
            child_peak_rss_bytes=max(rss_samples),
            child_rss_after_bytes=rss_after,
            process_reaped=self.teardown_complete and rss_after is None,
            resource_returned=returned,
            missed_board_samples=_missed_board_samples(
                self.process_config.backend, misses, samples
            ),
        )

    def close(self) -> None:
        if self._closed:
            return
        process = self._process
        failure: BaseException | None = None

        def record(error: BaseException, operation: str) -> None:
            nonlocal failure
            if failure is None:
                failure = error
            else:
                failure.add_note(f"Qualification {operation} also failed")

        try:
            if isinstance(process, WindowsOwnedProcess):
                process.close()
            elif process is not None and process.poll() is None:
                if self._job is not None:
                    self._job.terminate()
                elif sys.platform == "linux":
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGTERM)
                else:
                    process.terminate()
                try:
                    process.wait(timeout=bounded_wait(self.process_config.shutdown_seconds))
                except subprocess.TimeoutExpired:
                    if sys.platform == "linux":
                        with suppress(ProcessLookupError):
                            os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                    process.wait(timeout=bounded_wait(self.process_config.kill_seconds))
            if process is not None:
                process.wait(timeout=bounded_wait(self.process_config.kill_seconds))
        except BaseException as error:
            record(error, "process cleanup")
        if self._job is not None:
            try:
                self._job.close()
            except BaseException as error:
                record(error, "Job cleanup")
            else:
                self._job = None
        if self._log is not None:
            try:
                self._log.close()
            except BaseException as error:
                record(error, "log cleanup")
            else:
                self._log = None
        if failure is not None:
            raise failure.with_traceback(failure.__traceback__)
        self._process = None
        self._closed = True


RunnerFactory = Callable[[SdxlQualificationPlan, EditorProcessConfig], QualificationRunner]


def run_sdxl_editor_live_smoke(
    resolved: object,
    source_image: str | Path,
    output_directory: str | Path,
    *,
    runner_factory: RunnerFactory = SubprocessQualificationRunner,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorLiveSmokeResult:
    """Qualify the raw SDXL core and write evidence before minting capabilities."""

    from .cli import EditorLiveSmokeResult

    paths = getattr(resolved, "project_paths", None)
    settings = getattr(getattr(resolved, "settings", None), "editor", None)
    local = getattr(settings, "local", None)
    if paths is None or local is None or local.deployment_mode != "managed_local":
        raise EditorLiveSmokeError("SDXL qualification requires managed local settings")
    if local.device != "cuda":
        raise EditorLiveSmokeError("SDXL live qualification requires the configured CUDA runtime")
    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((local.allow_tf32,), "editor_qualification")
    from .editor_service import editor_resource_envelope_from_settings

    editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
    )
    try:
        source_path = resolve_project_path(
            paths.root, source_image, approved_directories={"runs"}, require_exists=True
        )
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise EditorLiveSmokeError("qualification paths must be under runs") from error
    if source_path.is_symlink() or not source_path.is_file():
        raise EditorLiveSmokeError("qualification source is not a regular project-local file")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise EditorLiveSmokeError("qualification output directory must be empty")
    snapshot = _verify_configured_snapshot(paths, local)
    backend = _backend_config(paths.root, snapshot, local)
    process_config = _process_config(paths.root, backend, local)
    try:
        input_bytes = _read_stable_bounded(source_path, local.max_image_bytes)
    except (OSError, ValueError) as error:
        raise EditorLiveSmokeError("qualification source exceeds its byte bound") from error
    if not input_bytes:
        raise EditorLiveSmokeError("qualification source exceeds its byte bound")
    execution_source, width, height = _normalize_source(input_bytes, backend)
    _write_new_bytes(output / "input-source.bin", input_bytes)
    normalized_path = output / "source.png"
    _write_new_bytes(normalized_path, execution_source)
    masks = _write_masks(output, width, height)
    plan = SdxlQualificationPlan(
        project_root=paths.root,
        output_directory=output,
        backend=backend,
        source_path=normalized_path,
        source_sha256=_sha256(execution_source),
        masks=masks,
        prompt="Improve local texture and color while preserving all unmasked source pixels.",
        # The one-call child imports, loads and edits: bound it by startup plus inference.
        timeout_seconds=float(local.end_to_end_deadline_seconds),
        qualification=qualification_from_runtime(resolved),
    )
    runner = runner_factory(plan, process_config)
    process_evidence: QualificationProcessEvidence | None = None
    failure: BaseException | None = None
    try:
        process_evidence = runner.run()
    except BaseException as error:
        failure = error
    finally:
        runner.close()
    if failure is not None:
        with suppress(Exception):
            _write_new_json(
                output / _FAILURE_REPORT_NAME,
                {
                    "schema_version": "0.1",
                    "evidence_type": "gpu_live",
                    "test": "sdxl_editor_qualification",
                    "passed": False,
                    "error_type": type(failure).__name__,
                    "failure_cause": failure_cause(failure),
                    "process_teardown_complete": runner.teardown_complete,
                    "cloud_called": False,
                    "credential_loaded": False,
                },
            )
        if isinstance(failure, Exception):
            raise EditorLiveSmokeError("SDXL qualification failed") from failure
        raise failure
    assert process_evidence is not None
    try:
        report = _build_report(
            process_evidence,
            input_source_sha256=_sha256(input_bytes),
            execution_source_sha256=plan.source_sha256,
            width=width,
            height=height,
            config_sha256=_config_sha256(backend),
            allow_tf32=backend.allow_tf32,
            artifact_manifest_sha256=backend.artifact_manifest_sha256,
            qualification=qualification_from_runtime(resolved),
        )
    except Exception as error:
        _write_new_json(
            output / _FAILURE_REPORT_NAME,
            {
                "schema_version": "0.1",
                "evidence_type": "gpu_live",
                "test": "sdxl_editor_qualification",
                "passed": False,
                "error_type": type(error).__name__,
                "failure_cause": failure_cause(error),
                "process_teardown_complete": runner.teardown_complete,
                "cloud_called": False,
                "credential_loaded": False,
            },
        )
        raise
    report_path = output / _REPORT_NAME
    _write_new_json(report_path, report.model_dump(mode="json"))
    # Re-read the immutable bytes and verify same-runtime identity before any
    # capability object can exist. The returned CLI summary contains no claim
    # beyond the verified report.
    load_sdxl_editor_capabilities(resolved, report_path)
    return EditorLiveSmokeResult(
        passed=True,
        case_count=len(report.cases),
        concurrent_overlap_observed=False,
        service_stopped=True,
    )


def load_sdxl_editor_capabilities(
    resolved: object,
    report_path: str | Path,
    service_concurrency_report_path: str | Path | None = None,
    *,
    report_bytes: bytes | None = None,
    service_concurrency_report_bytes: bytes | None = None,
    runtime_identity_provider: Callable[[SdxlBackendConfig], SdxlRuntimeIdentity] | None = None,
) -> EditorCapabilities:
    """Mint capacity one from base evidence or micro-batch from both live reports."""

    paths = getattr(resolved, "project_paths", None)
    local = getattr(getattr(getattr(resolved, "settings", None), "editor", None), "local", None)
    if paths is None or local is None or local.deployment_mode != "managed_local":
        raise EditorLiveSmokeError("SDXL capability evidence requires managed local settings")
    if local.device != "cuda":
        raise EditorLiveSmokeError("SDXL capability evidence requires the configured CUDA runtime")
    try:
        path = resolve_project_path(
            paths.root, report_path, approved_directories={"runs"}, require_exists=True
        )
    except ProjectPathError as error:
        raise EditorLiveSmokeError("capability evidence must be under runs") from error
    if path.is_symlink() or not path.is_file():
        raise EditorLiveSmokeError("capability evidence is not a regular file")
    snapshot = _verify_configured_snapshot(paths, local)
    backend = _backend_config(paths.root, snapshot, local)
    raw = (
        _validated_supplied_report_bytes(report_bytes)
        if report_bytes is not None
        else _read_bounded(path)
    )
    report = _validate_json(raw, SdxlQualificationReport)
    if report.qualification != qualification_from_runtime(resolved):
        raise EditorLiveSmokeError("qualification criteria differ from the configured profile")
    from .resources import validate_precision_owner

    try:
        validate_precision_owner(report.precision_owner, backend.allow_tf32)
    except ValueError as error:
        raise EditorLiveSmokeError("SDXL ownership differs from configured precision") from error
    if (
        report.config_sha256 != _config_sha256(backend)
        or report.artifact_manifest_sha256 != backend.artifact_manifest_sha256
    ):
        raise EditorLiveSmokeError("SDXL capability evidence is stale for this configuration")
    if not _base_implementation_is_current(report.implementation_sha256):
        raise EditorLiveSmokeError("SDXL capability evidence is stale for this implementation")
    current_runtime = (
        _runtime_identity(backend, report.qualification.max_consecutive_missed_samples)
        if runtime_identity_provider is None
        else runtime_identity_provider(backend)
    )
    if report.runtime != current_runtime:
        raise EditorLiveSmokeError("SDXL capability evidence belongs to a different runtime")
    input_source = resolve_project_path(
        paths.root,
        path.parent / report.input_source_file,
        approved_directories={"runs"},
        require_exists=True,
    )
    execution_source = resolve_project_path(
        paths.root,
        path.parent / report.execution_source_file,
        approved_directories={"runs"},
        require_exists=True,
    )
    try:
        input_data = _read_stable_bounded(input_source, local.max_image_bytes)
        execution_data = _read_stable_bounded(execution_source, local.max_image_bytes)
    except (OSError, ValueError) as error:
        raise EditorLiveSmokeError("SDXL qualification source evidence changed") from error
    if (
        _sha256(input_data) != report.input_source_sha256
        or _sha256(execution_data) != report.execution_source_sha256
    ):
        raise EditorLiveSmokeError("SDXL qualification source evidence changed")
    source = _open_image_bytes(execution_data, "RGB")
    if source.size != (report.source_width, report.source_height):
        raise EditorLiveSmokeError("SDXL qualification source geometry changed")
    for case in report.cases:
        candidate = resolve_project_path(
            paths.root,
            path.parent / case.output_file,
            approved_directories={"runs"},
            require_exists=True,
        )
        mask_path = resolve_project_path(
            paths.root,
            path.parent / f"mask-{case.name}.png",
            approved_directories={"runs"},
            require_exists=True,
        )
        try:
            candidate_data = _read_stable_bounded(candidate, local.max_output_bytes)
            mask_data = _read_stable_bounded(mask_path, local.max_image_bytes)
        except (OSError, ValueError) as error:
            raise EditorLiveSmokeError("SDXL raw candidate evidence changed") from error
        if _sha256(candidate_data) != case.output_sha256 or _sha256(mask_data) != case.mask_sha256:
            raise EditorLiveSmokeError("SDXL raw candidate evidence changed")
        candidate_image = _open_image_bytes(candidate_data, "RGB")
        mask = _open_image_bytes(mask_data, "L")
        _validate_mask_shape(case.name, mask)
        measured = _difference_metrics(source, candidate_image, mask)
        claimed = (case.mean_absolute_error, case.inside_mask_mae, case.outside_mask_mae)
        if measured != claimed:
            raise EditorLiveSmokeError("SDXL qualification measurements changed")
    base_report_sha256 = _sha256(raw)
    mask_binding = CapabilityEvidenceBinding(
        evidence_id=f"sdxl-live-{base_report_sha256[:24]}",
        report_sha256=base_report_sha256,
        backend_id=SDXL_BACKEND_ID,
        model_revision=SDXL_INPAINT_REVISION,
        runtime_revision=SDXL_RUNTIME_REVISION,
    )
    concurrency_evidence: ConcurrencyEvidence | None = None
    capability_digest = base_report_sha256
    if service_concurrency_report_path is not None:
        from .editor_concurrency_smoke import load_sdxl_service_concurrency_evidence

        concurrency_evidence = load_sdxl_service_concurrency_evidence(
            resolved,
            service_concurrency_report_path,
            base_report_path=path,
            base_report=report,
            base_report_sha256=base_report_sha256,
            backend=backend,
            current_runtime=current_runtime,
            report_bytes=service_concurrency_report_bytes,
        )
        capability_digest = _sha256(
            bytes.fromhex(base_report_sha256)
            + bytes.fromhex(concurrency_evidence.binding.report_sha256)
        )
    return EditorCapabilities(
        capability_id=f"sdxl-qualified-{capability_digest[:24]}",
        backend_id=SDXL_BACKEND_ID,
        provider_id="diffusers",
        model_id=SDXL_MODEL_ID,
        model_revision=SDXL_INPAINT_REVISION,
        runtime_revision=SDXL_RUNTIME_REVISION,
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=(
            ConcurrencyMode.MICRO_BATCH
            if concurrency_evidence is not None
            else ConcurrencyMode.CAPACITY_ONE
        ),
        max_concurrent_requests=2 if concurrency_evidence is not None else 1,
        raw_candidate_output=True,
        reference_manifest_required=local.reference_manifest_required,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=mask_binding,
            convention=report.mask_convention,
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
        concurrency_evidence=concurrency_evidence,
    )


def _backend_config(root: Path, snapshot: Path, settings: Any) -> SdxlBackendConfig:
    required = (
        settings.device,
        settings.dtype,
        settings.source_min_side,
        settings.source_max_side,
        settings.source_max_pixels,
        settings.source_size_multiple,
        settings.enable_model_cpu_offload,
        settings.enable_vae_tiling,
        settings.enable_vae_slicing,
    )
    if any(item is None for item in required):
        raise EditorLiveSmokeError("managed SDXL settings are incomplete")
    gpu_ids = settings.gpu_ids or ()
    gpu_id = gpu_ids[0] if settings.device == "cuda" and gpu_ids else None
    return SdxlBackendConfig(
        project_root=root,
        snapshot_path=snapshot,
        device=settings.device,
        dtype=settings.dtype,
        allow_tf32=settings.allow_tf32,
        weights_variant=settings.weights_variant,
        artifact_manifest_path=settings.artifact_manifest_path,
        artifact_manifest_sha256=settings.artifact_manifest_sha256,
        gpu_id=gpu_id,
        source_min_side=settings.source_min_side,
        source_max_side=settings.source_max_side,
        source_max_pixels=settings.source_max_pixels,
        source_size_multiple=settings.source_size_multiple,
        inference_steps=settings.inference_steps,
        guidance_scale=settings.guidance_scale,
        strength=settings.strength,
        max_output_bytes=settings.max_output_bytes,
        enable_model_cpu_offload=settings.enable_model_cpu_offload,
        enable_vae_tiling=settings.enable_vae_tiling,
        enable_vae_slicing=settings.enable_vae_slicing,
        max_prompt_characters=settings.max_prompt_characters,
        negative_prompt=settings.negative_prompt,
        max_negative_prompt_characters=settings.max_negative_prompt_characters,
        # The child caps its allocator from the same profile bytes as the service (B3).
        vram_budget_bytes=settings.vram_budget_bytes,
        vram_reserve_bytes=(
            settings.resources.gpu_reserve_bytes if settings.device == "cuda" else None
        ),
    )


def _process_config(root: Path, backend: SdxlBackendConfig, settings: Any) -> EditorProcessConfig:
    return EditorProcessConfig(
        project_root=root,
        backend=backend,
        max_image_bytes=settings.max_image_bytes,
        max_request_body_bytes=settings.max_request_body_bytes,
        max_frame_bytes=settings.worker_max_frame_bytes,
        max_output_bytes=settings.max_output_bytes,
        max_batch_size=settings.max_batch_size,
        startup_timeout_seconds=settings.worker_startup_timeout_seconds,
        request_timeout_seconds=settings.request_deadline_seconds,
        memory_poll_seconds=settings.worker_memory_poll_seconds,
        shutdown_seconds=settings.worker_shutdown_seconds,
        kill_seconds=settings.worker_kill_seconds,
        cpu_threads=settings.worker_cpu_threads,
    )


def _normalize_source(data: bytes, config: SdxlBackendConfig) -> tuple[bytes, int, int]:
    import io

    try:
        with Image.open(io.BytesIO(data)) as loaded:
            loaded.load()
            source = loaded.convert("RGB")
    except (OSError, ValueError) as error:
        raise EditorLiveSmokeError("qualification source cannot be decoded") from error
    width, height = source.size
    if (
        min(width, height) < config.source_min_side
        or max(width, height) > config.source_max_side
        or width * height > config.source_max_pixels
        or width % config.source_size_multiple
        or height % config.source_size_multiple
    ):
        raise EditorLiveSmokeError(
            "qualification source geometry is outside the configured envelope"
        )
    buffer = io.BytesIO()
    source.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue(), width, height


def _write_masks(output: Path, width: int, height: int) -> dict[str, Path]:
    masks: dict[str, Image.Image] = {
        "empty": Image.new("L", (width, height), 0),
        "full": Image.new("L", (width, height), 255),
    }
    partial = Image.new("L", (width, height), 0)
    left, top = width // 4, height // 4
    partial.paste(255, (left, top, width - left, height - top))
    masks.update(partial=partial, batch_a=partial.copy(), batch_b=partial.copy())
    paths: dict[str, Path] = {}
    for name, mask in masks.items():
        path = output / f"mask-{name}.png"
        _write_image_new(path, mask)
        paths[name] = path
    return paths


def _launch_payload(plan: SdxlQualificationPlan) -> dict[str, object]:
    backend = asdict(plan.backend)
    backend["project_root"] = str(plan.project_root)
    backend["snapshot_path"] = str(plan.backend.snapshot_path)
    return {
        "schema_version": "0.1",
        "project_root": str(plan.project_root),
        "output_directory": str(plan.output_directory),
        "source_path": str(plan.source_path),
        "source_sha256": plan.source_sha256,
        "masks": {name: str(path) for name, path in plan.masks.items()},
        "prompt": plan.prompt,
        "backend": backend,
        "max_consecutive_missed_samples": plan.qualification.max_consecutive_missed_samples,
    }


def _run_child(launch_path: Path, parent_pid: int) -> int:
    if sys.platform == "linux":
        establish_linux_parent_death(parent_pid)
    elif sys.platform != "win32":
        return 2
    core: SdxlDiffusersBackend | None = None
    output: Path | None = None
    completed_calls = 0
    failure_code = "post_inference_failed"
    try:
        launch = loads_bounded(
            _read_bounded(launch_path),
            object_pairs_hook=_unique_object,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        expected = {
            "schema_version",
            "project_root",
            "output_directory",
            "source_path",
            "source_sha256",
            "masks",
            "prompt",
            "backend",
            "max_consecutive_missed_samples",
        }
        if set(launch) != expected or launch["schema_version"] != "0.1":
            raise ValueError("invalid qualification launch")
        root = Path(launch["project_root"]).resolve(strict=True)
        resolved_launch = resolve_project_path(
            root, launch_path, approved_directories={"runs"}, require_exists=True
        )
        if resolved_launch != launch_path.resolve(strict=True) or launch_path.is_symlink():
            raise ValueError("qualification launch escaped project storage")
        if (
            Path(sys.prefix).resolve() != (root / ".venv").resolve()
            or sys.prefix == sys.base_prefix
        ):
            raise ValueError("qualification child is outside the project environment")
        output = resolve_project_path(
            root,
            launch["output_directory"],
            approved_directories={"runs"},
            require_exists=True,
        )
        source_path = resolve_project_path(
            root,
            launch["source_path"],
            approved_directories={"runs"},
            require_exists=True,
        )
        raw_backend = launch["backend"]
        raw_backend["project_root"] = root
        raw_backend["snapshot_path"] = Path(raw_backend["snapshot_path"])
        backend = SdxlBackendConfig(**raw_backend)
        from .resources import initialize_owned_torch_precision

        precision_owner = initialize_owned_torch_precision((backend.allow_tf32,), "editor_smoke")
        if precision_owner is None:
            raise RuntimeError("Qualification startup did not produce precision ownership")
        masks = {
            name: resolve_project_path(
                root, value, approved_directories={"runs"}, require_exists=True
            )
            for name, value in launch["masks"].items()
        }
        if set(masks) != _CASE_NAMES:
            raise ValueError("qualification masks are incomplete")
        source_bytes = _read_stable_bounded(source_path, backend.max_output_bytes)
        if _sha256(source_bytes) != launch["source_sha256"]:
            raise ValueError("qualification source identity changed")
        source = _open_image_bytes(source_bytes, "RGB")
        mask_bytes = {
            name: _read_stable_bounded(path, backend.max_output_bytes)
            for name, path in masks.items()
        }
        loaded_masks = {name: _open_image_bytes(data, "L") for name, data in mask_bytes.items()}
        failure_code = "runtime_identity_failed"
        runtime, core = _initialize_qualification_backend(
            backend, launch["max_consecutive_missed_samples"]
        )
        cases: list[QualificationCaseEvidence] = []
        calls: list[QualificationCallEvidence] = []
        groups: tuple[tuple[str, ...], ...] = (
            ("empty",),
            ("full",),
            ("partial",),
            ("batch_a", "batch_b"),
        )
        for group_index, names in enumerate(groups):
            started = time.monotonic()
            outputs = core.infer_raw_batch(
                tuple(
                    SdxlRawInferenceItem(
                        prompt=launch["prompt"],
                        source=source.copy(),
                        mask=loaded_masks[name].copy(),
                        seed=10_000 + group_index * 10 + index,
                    )
                    for index, name in enumerate(names)
                )
            )
            ended = time.monotonic()
            calls.append(
                QualificationCallEvidence(
                    case_names=names,
                    batch_size=len(names),
                    native_list_inputs=True,
                    single_pipeline_call=True,
                    started_monotonic=started,
                    ended_monotonic=ended,
                )
            )
            for name, candidate in zip(names, outputs, strict=True):
                candidate_path = output / f"candidate-{name}.png"
                candidate_bytes = _encode_png(candidate)
                if len(candidate_bytes) > backend.max_output_bytes:
                    raise ValueError("qualification candidate exceeds its byte bound")
                _write_new_bytes(candidate_path, candidate_bytes)
                overall, inside, outside = _difference_metrics(
                    source, candidate, loaded_masks[name]
                )
                cases.append(
                    QualificationCaseEvidence(
                        name=cast(
                            Literal["empty", "full", "partial", "batch_a", "batch_b"],
                            name,
                        ),
                        source_sha256=launch["source_sha256"],
                        mask_sha256=_sha256(mask_bytes[name]),
                        output_sha256=_sha256(candidate_bytes),
                        output_file=candidate_path.name,
                        width=candidate.width,
                        height=candidate.height,
                        elapsed_seconds=(ended - started) / len(names),
                        mean_absolute_error=overall,
                        inside_mask_mae=inside,
                        outside_mask_mae=outside,
                        raw_candidate_retained=True,
                    )
                )
            completed_calls += 1
        failure_code = "child_evidence_failed"
        child_evidence = QualificationChildEvidence(
            precision_owner=precision_owner,
            runtime=runtime,
            cases=tuple(cases),
            calls=tuple(calls),
            inference_complete=True,
        )
        _persist_child_evidence_then_release(output, child_evidence, core.unload)
        core = None
        return 0
    except BaseException:
        if output is not None:
            with suppress(Exception):
                _write_new_json(
                    output / _CHILD_FAILURE_REPORT_NAME,
                    _child_failure_payload(
                        failure_code=failure_code,
                        completed_calls=completed_calls,
                        candidate_count=len(tuple(output.glob("candidate-*.png"))),
                        qualification_invalidated=True,
                    ),
                )
        return 1
    finally:
        if core is not None:
            with suppress(Exception):
                core.unload()


def _persist_child_evidence_then_release(
    output: Path,
    evidence: QualificationChildEvidence,
    release: Callable[[], None],
) -> None:
    """Persist completed inference before best-effort in-process cache cleanup."""

    _write_new_json(output / _CHILD_REPORT_NAME, evidence.model_dump(mode="json"))
    try:
        release()
    except Exception:
        _write_new_json(
            output / _CHILD_FAILURE_REPORT_NAME,
            _child_failure_payload(
                failure_code="cache_cleanup_failed",
                completed_calls=4,
                candidate_count=len(evidence.cases),
                qualification_invalidated=False,
            ),
        )


def _child_failure_payload(
    *,
    failure_code: str,
    completed_calls: int,
    candidate_count: int,
    qualification_invalidated: bool,
) -> dict[str, object]:
    return {
        "schema_version": "0.1",
        "test": "sdxl_editor_qualification_child",
        "passed": False,
        "failure_code": failure_code,
        "completed_pipeline_calls": completed_calls,
        "expected_pipeline_calls": 4,
        "candidate_count": candidate_count,
        "qualification_invalidated": qualification_invalidated,
        "exception_message_recorded": False,
    }


def _runtime_identity(
    config: SdxlBackendConfig, max_consecutive_missed_samples: int
) -> SdxlRuntimeIdentity:
    diffusers = importlib.import_module("diffusers")
    try:
        verify_pinned_diffusers(diffusers)
    except RuntimePinError as error:
        raise EditorLiveSmokeError("Diffusers runtime is not the pinned identity") from error
    torch = importlib.import_module("torch")
    gpu_ids = (config.gpu_id,) if config.device == "cuda" and config.gpu_id is not None else ()
    cuda = getattr(torch, "cuda", None)
    if config.device == "cuda" and (
        cuda is None
        or not cuda.is_available()
        or config.gpu_id is None
        or config.gpu_id >= cuda.device_count()
    ):
        raise EditorLiveSmokeError("configured CUDA device is unavailable")
    return SdxlRuntimeIdentity.model_validate(
        {
            "diffusers_version": str(getattr(diffusers, "__version__", "")),
            "torch_version": str(getattr(torch, "__version__", "")),
            "torch_cuda_version": getattr(getattr(torch, "version", None), "cuda", None),
            "device": config.device,
            "dtype": config.dtype,
            "gpu_ids": gpu_ids,
            "gpu_devices": _gpu_identities(config, max_consecutive_missed_samples),
        }
    )


def _initialize_qualification_backend(
    config: SdxlBackendConfig,
    max_consecutive_missed_samples: int,
) -> tuple[SdxlRuntimeIdentity, SdxlDiffusersBackend]:
    """Capture immutable identity before model load can saturate the GPU."""

    runtime = _runtime_identity(config, max_consecutive_missed_samples)
    return runtime, SdxlDiffusersBackend(config)


def _gpu_identities(
    config: SdxlBackendConfig, max_consecutive_missed_samples: int
) -> tuple[GpuRuntimeIdentity, ...]:
    return tuple(
        GpuRuntimeIdentity(
            index=item.index,
            name=item.name,
            memory_total_mib=item.memory_total_mib,
            driver_version=item.driver_version,
        )
        for item in _required_board_samples(
            config, MissedSamples(max_consecutive_missed_samples), _gpu_board_samples
        )
    )


def _required_board_samples[Config: _GpuBackendConfig](
    config: Config,
    misses: MissedSamples,
    sampler: Callable[[Config], tuple[GpuBoardSample, ...]],
) -> tuple[GpuBoardSample, ...]:
    """Take a sample every later one is compared with; an empty one could never match."""

    def answered() -> tuple[GpuBoardSample, ...]:
        samples = sampler(config)
        if not samples and _board_expected(config):
            raise EditorLiveSmokeError("configured SDXL GPU did not answer")
        return samples

    return required_sample(answered, misses, EditorLiveSmokeError, poll_seconds=0.2)


def _board_expected(config: _GpuBackendConfig) -> bool:
    """Say whether an empty reading is a miss; a CPU configuration has no board to read."""

    return config.device == "cuda" and config.gpu_id is not None


def _missed_board_samples(
    config: _GpuBackendConfig,
    misses: MissedSamples,
    samples: Sequence[tuple[GpuBoardSample, ...]],
) -> int:
    """Count the baseline's misses and every later reading that a configured board left empty."""

    if not _board_expected(config):
        return 0
    return misses.total + sum(not sample for sample in samples)


def _gpu_board_samples(config: _GpuBackendConfig) -> tuple[GpuBoardSample, ...]:
    if config.device != "cuda" or config.gpu_id is None:
        return ()
    samples = _gpu_memory_snapshot((config.gpu_id,))
    identities: list[GpuBoardSample] = []
    for item in samples:
        identities.append(
            GpuBoardSample.model_validate(
                {
                    "index": item["index"],
                    "name": item["name"],
                    "memory_total_mib": item["memory_total_mib"],
                    "memory_used_mib": item["memory_used_mib"],
                    "driver_version": item["driver_version"],
                }
            )
        )
    return tuple(identities)


def _build_report(
    execution: QualificationProcessEvidence,
    *,
    input_source_sha256: str,
    execution_source_sha256: str,
    width: int,
    height: int,
    config_sha256: str,
    allow_tf32: bool,
    artifact_manifest_sha256: str = SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
    qualification: QualificationCriteria,
) -> SdxlQualificationReport:
    if (
        not execution.process_reaped
        or not execution.resource_returned
        or execution.child_rss_after_bytes is not None
    ):
        raise EditorLiveSmokeError("SDXL qualification resources did not return to baseline")
    resources = ResourceEvidence(
        baseline_board_gpu=execution.baseline_board_gpu,
        peak_board_used_mib=execution.peak_board_used_mib,
        after_board_gpu=execution.after_board_gpu,
        child_peak_rss_bytes=execution.child_peak_rss_bytes,
        child_rss_after_bytes=execution.child_rss_after_bytes,
        process_reaped=True,
        resource_returned=True,
        missed_board_samples=execution.missed_board_samples,
        qualification=qualification,
    )
    batch_call = next(item for item in execution.child.calls if item.batch_size == 2)
    from .resources import validate_precision_owner

    validate_precision_owner(execution.child.precision_owner, allow_tf32)
    return SdxlQualificationReport(
        precision_owner=execution.child.precision_owner,
        schema_version="0.1",
        evidence_type="gpu_live",
        test="sdxl_editor_qualification",
        passed=True,
        backend_id="sdxl_inpaint",
        provider_id="diffusers",
        model_id="sdxl-inpaint-0.1",
        model_repository="diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        model_revision="115134f363124c53c7d878647567d04daf26e41e",
        runtime_revision="diffusers-0.41.0.dev0-e0118ade2f60",
        artifact_manifest_sha256=artifact_manifest_sha256,
        implementation_sha256=_implementation_sha256(),
        config_sha256=config_sha256,
        input_source_file="input-source.bin",
        execution_source_file="source.png",
        input_source_sha256=input_source_sha256,
        execution_source_sha256=execution_source_sha256,
        source_width=width,
        source_height=height,
        runtime=execution.child.runtime,
        cases=execution.child.cases,
        calls=execution.child.calls,
        mask_convention="white pixels identify editable source pixels",
        empty_full_partial_tested=True,
        source_canvas_tested=True,
        compatible_two_item_list_batch_observed=True,
        compatible_batch_shared_call_seconds=(
            batch_call.ended_monotonic - batch_call.started_monotonic
        ),
        resources=resources,
        child_core_unloaded=True,
        process_teardown_complete=True,
        cloud_called=False,
        credential_loaded=False,
        qualification=qualification,
    )


def _difference_metrics(
    source: Image.Image, candidate: Image.Image, mask: Image.Image
) -> tuple[float, float | None, float | None]:
    if source.size != candidate.size or source.size != mask.size:
        raise ValueError("qualification output geometry changed")
    difference = ImageChops.difference(source.convert("RGB"), candidate.convert("RGB"))
    overall = sum(ImageStat.Stat(difference).mean) / 3
    extrema = mask.getextrema()
    if extrema == (0, 0):
        return round(overall, 6), None, round(overall, 6)
    if extrema == (255, 255):
        return round(overall, 6), round(overall, 6), None
    inside = sum(ImageStat.Stat(difference, mask=mask).mean) / 3
    outside_mask = ImageChops.invert(mask)
    outside = sum(ImageStat.Stat(difference, mask=outside_mask).mean) / 3
    return round(overall, 6), round(inside, 6), round(outside, 6)


def _validate_mask_shape(name: str, mask: Image.Image) -> None:
    values = set(mask.get_flattened_data())
    expected = {0} if name == "empty" else {255} if name == "full" else {0, 255}
    if values != expected:
        raise EditorLiveSmokeError("SDXL qualification mask convention changed")


def _config_sha256(config: SdxlBackendConfig) -> str:
    payload = asdict(config)
    # R3-A1: an unset negative prompt leaves the earlier configuration digest intact.
    if payload.get("negative_prompt") is None:
        payload.pop("negative_prompt", None)
    # Artifact-bound (decision 889): the pre-889 cap was implicit in qualification evidence, so a
    # profile at that value keeps the earlier configuration digest. Not a ceiling on the field.
    if config.max_negative_prompt_characters == LEGACY_SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS:
        del payload["max_negative_prompt_characters"]
    payload["project_root"] = "."
    payload["snapshot_path"] = config.snapshot_path.relative_to(config.project_root).as_posix()
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return _sha256(encoded)


def _implementation_sha256() -> str:
    local_editor_path = Path(__file__).with_name("local_editor.py")
    material = b"editor_smoke.py\0" + Path(__file__).read_bytes()
    material += (
        b"qualification_settings.py\0"
        + (Path(__file__).parent / "qualification_settings.py").read_bytes()
    )
    material += b"\0local_editor.py\0" + local_editor_path.read_bytes()
    for name in ("resources.py", "editor_contracts.py"):
        material += b"\0" + name.encode() + b"\0" + Path(__file__).with_name(name).read_bytes()
    return _sha256(material)


def _base_implementation_is_current(report_sha256: str) -> bool:
    if report_sha256 == _implementation_sha256():
        return True
    expected_core = _APPROVED_BASE_IMPLEMENTATION_CORES.get(report_sha256)
    if expected_core is None:
        return False
    return _sha256(Path(__file__).with_name("local_editor.py").read_bytes()) == expected_core


def _resources_returned(
    baseline: Sequence[GpuBoardSample],
    after: Sequence[GpuBoardSample],
    *,
    qualification: QualificationCriteria,
) -> bool:
    before = {item.index: item for item in baseline}
    current = {item.index: item for item in after}
    return before.keys() == current.keys() and all(
        current[index].name == item.name
        and current[index].driver_version == item.driver_version
        and current[index].memory_total_mib == item.memory_total_mib
        and current[index].memory_used_mib
        <= item.memory_used_mib + qualification.vram_return_tolerance_mib
        for index, item in before.items()
    )


def _peak_gpu_used(
    samples: Sequence[Sequence[GpuBoardSample]],
) -> tuple[int, ...]:
    device_ids = sorted({item.index for sample in samples for item in sample})
    return tuple(
        max(
            (item.memory_used_mib for sample in samples for item in sample if item.index == index),
            default=0,
        )
        for index in device_ids
    )


def _open_image(path: Path, mode: str) -> Image.Image:
    with Image.open(path) as loaded:
        loaded.load()
        return loaded.convert(mode)


def _open_image_bytes(data: bytes, mode: str) -> Image.Image:
    with Image.open(io.BytesIO(data)) as loaded:
        loaded.load()
        return loaded.convert(mode)


def _write_image_new(path: Path, image: Image.Image) -> None:
    _write_new_bytes(path, _encode_png(image))


def _encode_png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()


def _write_new_json(path: Path, payload: Mapping[str, object] | dict[str, object]) -> None:
    _write_new_bytes(path, json.dumps(payload, sort_keys=True, indent=2).encode() + b"\n")


def _write_new_bytes(path: Path, data: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _read_bounded(path: Path) -> bytes:
    try:
        return _read_stable_bounded(path, _MAX_REPORT_BYTES)
    except (OSError, ValueError) as error:
        raise EditorLiveSmokeError("qualification evidence exceeds its byte bound") from error


def _read_stable_bounded(path: Path, max_bytes: int) -> bytes:
    """Read one regular file from a stable handle without a stat/read/reopen gap."""

    if type(max_bytes) is not int or max_bytes < 1 or path.is_symlink():
        raise ValueError("bounded file input is invalid")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode) or not 0 < opened.st_size <= max_bytes:
            raise ValueError("bounded file input is invalid")
        current = path.stat()
        if (current.st_dev, current.st_ino) != (opened.st_dev, opened.st_ino):
            raise ValueError("bounded file path changed")
        data = read_at_most(handle, max_bytes + 1)
        after = os.fstat(handle.fileno())
    final = path.stat()
    if (
        len(data) != opened.st_size
        or len(data) > max_bytes
        or after.st_size != opened.st_size
        or (final.st_dev, final.st_ino) != (opened.st_dev, opened.st_ino)
    ):
        raise ValueError("bounded file changed during validation")
    if path.is_symlink():
        raise ValueError("bounded file path changed")
    return data


def _validated_supplied_report_bytes(data: bytes) -> bytes:
    if type(data) is not bytes or not data or len(data) > _MAX_REPORT_BYTES:
        raise EditorLiveSmokeError("qualification evidence exceeds its byte bound")
    return data


def _read_json_new_contract(path: Path, model: type[_SmokeModel]) -> Any:
    return _validate_json(_read_bounded(path), model)


def _validate_json(data: bytes, model: type[_SmokeModel]) -> Any:
    try:
        payload = loads_bounded(
            data,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        return model.model_validate(payload)
    except Exception as error:
        raise EditorLiveSmokeError("qualification evidence is invalid") from error


def _unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _creation_flags() -> int:
    if sys.platform != "win32":
        return 0
    flags = getattr(subprocess, "CREATE_NO_WINDOW", None)
    if type(flags) is not int:
        raise EditorLiveSmokeError("Windows hidden child launch is unavailable")
    return flags


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qualification-child", action="store_true")
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--launch", type=Path)
    arguments = parser.parse_args()
    if (
        not arguments.qualification_child
        or arguments.parent_pid is None
        or arguments.launch is None
    ):
        return 2
    if (refused := child_origin_refusal()) is not None:
        return refused
    return _run_child(arguments.launch, arguments.parent_pid)


if __name__ == "__main__":
    raise SystemExit(main())
