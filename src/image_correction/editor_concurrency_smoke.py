"""Service-level live concurrency qualification for the managed SDXL editor."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, Self, cast

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, model_validator

from image_correction.wait_limits import milliseconds_to_seconds

from .concurrency import (
    ConcurrencySnapshot,
    QualificationCheck,
    QualificationCheckError,
    ServiceDeadlineError,
    failure_cause,
    qualification_failed_check,
)
from .config import (
    ResolvedRuntimeSettings,
    loopback_test_security_identity,
)
from .contracts import ImageSize
from .editor_artifacts import verify_sdxl_inpaint_snapshot
from .editor_contracts import (
    CanvasMode,
    CanvasRequest,
    ConcurrencyEvidence,
    ConcurrencyMode,
    EditBinding,
    EditorCapabilities,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    RegionBinding,
    RegionSupportKind,
    RequirementBinding,
    RequirementDisposition,
)
from .editor_service import (
    EditorBatchObservation,
    EditorBatchObserver,
    EditorManagedService,
    editor_resource_envelope_from_settings,
    editor_service_config_from_settings,
    editor_service_for_concurrency_qualification_from_settings,
)
from .editor_smoke import (
    GpuBoardSample,
    SdxlQualificationReport,
    SdxlRuntimeIdentity,
    _backend_config,
    _config_sha256,
    _gpu_board_samples,
    _missed_board_samples,
    _read_bounded,
    _read_stable_bounded,
    _required_board_samples,
    _resources_returned,
    _sha256,
    _validate_json,
    _write_new_bytes,
    _write_new_json,
    load_sdxl_editor_capabilities,
)
from .image_headers import validate_encoded_image_header
from .local_editor import SDXL_BACKEND_ID, LocalEditorError, SdxlBackendConfig
from .paths import ProjectPathError, resolve_project_path
from .qualification_settings import QualificationCriteria, qualification_from_runtime
from .qwen_smoke import MissedSamples
from .resource_envelope import ResourceInventoryProbe

if TYPE_CHECKING:
    from .cli import EditorLiveSmokeResult

_REPORT_NAME = "sdxl-editor-service-concurrency.json"
_FAILURE_REPORT_NAME = "sdxl-editor-service-concurrency-failure.json"
_MAX_REPORT_BYTES = 4 * 1024 * 1024
_HAPPY_REQUEST_IDS = frozenset({"service-concurrency-a", "service-concurrency-b"})


class EditorServiceConcurrencyError(QualificationCheckError):
    """Redacted service-level qualification failure."""


class _EvidenceModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class ServiceCallerEvidence(_EvidenceModel):
    request_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,127}$")
    submitted_monotonic: StrictFloat = Field(ge=0)
    completed_monotonic: StrictFloat = Field(ge=0)
    outcome: Literal["completed", "deadline_exceeded", "capability_mismatch"]

    @model_validator(mode="after")
    def validate_interval(self) -> Self:
        if self.completed_monotonic < self.submitted_monotonic:
            raise ValueError("service caller interval is invalid")
        return self


class ServiceBatchEvidence(_EvidenceModel):
    # The worker slot index of the deployed service (its worker count is a profile value), so
    # the record carries no topology ceiling (decision 315).
    slot: StrictInt = Field(ge=0)
    request_ids: tuple[str, ...] = Field(min_length=1, max_length=8)
    started_monotonic: StrictFloat = Field(ge=0)
    ended_monotonic: StrictFloat = Field(ge=0)
    outcome: Literal["completed"]
    # R2 P2-A: per-caller service admission times in ``request_ids`` order. Evidence
    # recorded before WP12-A2 has none; every new qualification report records them.
    admitted_monotonic: tuple[StrictFloat, ...] | None = Field(default=None, max_length=8)

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        if (
            len(self.request_ids) != len(set(self.request_ids))
            or self.ended_monotonic < self.started_monotonic
        ):
            raise ValueError("service batch evidence is invalid")
        if self.admitted_monotonic is not None and (
            len(self.admitted_monotonic) != len(self.request_ids)
            or any(not 0 <= value <= self.started_monotonic for value in self.admitted_monotonic)
        ):
            raise ValueError("service batch admission times are invalid")
        return self

    @property
    def admission_gap_seconds(self) -> float | None:
        """Return the spread of caller admissions the batch window had to cover."""

        if not self.admitted_monotonic:
            return None
        return max(self.admitted_monotonic) - min(self.admitted_monotonic)


class ServiceCandidateEvidence(_EvidenceModel):
    request_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,127}$")
    candidate_image_id: str = Field(min_length=1, max_length=128)
    candidate_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_byte_count: StrictInt = Field(ge=1)
    media_type: Literal["image/png"]
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    output_file: str = Field(pattern=r"^candidate-service-[a-z-]+\.png$")
    raw_candidate_retained: Literal[True]


class ServiceWorkerCleanupEvidence(_EvidenceModel):
    slot: StrictInt = Field(ge=0)
    generation: StrictInt = Field(ge=1)
    generations_reaped: StrictInt = Field(ge=1)
    compute_child_alive: Literal[False]
    compute_child_reaped: Literal[True]
    cleanup_verified: Literal[True]
    healthy: Literal[True]
    io_worker_alive: Literal[False]
    # Last child generation of this slot: spawn to ready, then ready to result.
    last_startup_seconds: StrictFloat | None = Field(ge=0)
    last_inference_seconds: StrictFloat | None = Field(ge=0)

    @model_validator(mode="after")
    def validate_reaped_generations(self) -> Self:
        if self.generations_reaped != self.generation:
            raise ValueError("service worker did not reap every child generation")
        return self


class ServiceResourceEvidence(_EvidenceModel):
    qualification: QualificationCriteria
    baseline_board_gpu: tuple[GpuBoardSample, ...]
    peak_board_used_mib: tuple[StrictInt, ...]
    after_board_gpu: tuple[GpuBoardSample, ...]
    # One item per deployed worker; the worker count is a profile value
    # (``resources.workers_per_gpu``), so the record carries no topology ceiling (decision 315).
    workers: tuple[ServiceWorkerCleanupEvidence, ...] = Field(min_length=1)
    scheduler_worker_count_after: Literal[0]
    model_resident_after: Literal[False]
    service_closed: Literal[True]
    resource_returned: Literal[True]
    # Board samples that did not answer; None in a record written before they were counted.
    missed_board_samples: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_resource_samples(self) -> Self:
        baseline = {item.index: item for item in self.baseline_board_gpu}
        after = {item.index: item for item in self.after_board_gpu}
        if baseline.keys() != after.keys() or len(self.peak_board_used_mib) != len(baseline):
            raise ValueError("service GPU resource evidence is incomplete")
        ordered_ids = sorted(baseline)
        if any(
            after[index].name != baseline[index].name
            or after[index].driver_version != baseline[index].driver_version
            or after[index].memory_total_mib != baseline[index].memory_total_mib
            or after[index].memory_used_mib
            > baseline[index].memory_used_mib + self.qualification.vram_return_tolerance_mib
            for index in ordered_ids
        ) or any(
            peak
            < max(
                baseline[index].memory_used_mib,
                after[index].memory_used_mib,
            )
            for index, peak in zip(ordered_ids, self.peak_board_used_mib, strict=True)
        ):
            raise ValueError("service GPU resource evidence is inconsistent")
        return self


class SdxlServiceConcurrencyReport(_EvidenceModel):
    schema_version: Literal["0.1"]
    evidence_type: Literal["gpu_live"]
    test: Literal["sdxl_editor_service_concurrency"]
    passed: Literal[True]
    backend_id: Literal["sdxl_inpaint"]
    provider_id: Literal["diffusers"]
    model_id: Literal["sdxl-inpaint-0.1"]
    model_revision: Literal["115134f363124c53c7d878647567d04daf26e41e"]
    runtime_revision: Literal["diffusers-0.41.0.dev0-e0118ade2f60"]
    base_report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    base_implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    service_implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    base_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    service_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    runtime: SdxlRuntimeIdentity
    base_capability_id: str = Field(pattern=r"^sdxl-qualified-[0-9a-f]{24}$")
    callers: tuple[ServiceCallerEvidence, ...] = Field(min_length=5, max_length=5)
    batches: tuple[ServiceBatchEvidence, ...] = Field(min_length=2, max_length=2)
    candidates: tuple[ServiceCandidateEvidence, ...] = Field(min_length=3, max_length=3)
    simultaneous_admission_observed: Literal[True]
    compatible_two_request_batch_observed: Literal[True]
    pre_admission_failure_isolated: Literal[True]
    queued_deadline_isolated: Literal[True]
    scheduler_admitted: Literal[4]
    scheduler_completed: Literal[3]
    scheduler_rejected: Literal[1]
    scheduler_max_active_batches: Literal[1]
    scheduler_max_batch_size: Literal[2]
    resources: ServiceResourceEvidence
    cloud_called: Literal[False]
    credential_loaded: Literal[False]

    @model_validator(mode="after")
    def validate_service_claim(self) -> Self:
        callers = {item.request_id: item for item in self.callers}
        if set(callers) != {
            *_HAPPY_REQUEST_IDS,
            "service-deadline",
            "service-deadline-sibling",
            "service-invalid-capability",
        }:
            raise ValueError("service concurrency caller evidence is incomplete")
        happy = [callers[request_id] for request_id in _HAPPY_REQUEST_IDS]
        if any(item.outcome != "completed" for item in happy):
            raise ValueError("independent service submissions did not complete")
        overlap = min(item.completed_monotonic for item in happy) - max(
            item.submitted_monotonic for item in happy
        )
        if overlap <= 0:
            raise ValueError("independent service submissions did not overlap")
        happy_batches = [
            item for item in self.batches if set(item.request_ids) == _HAPPY_REQUEST_IDS
        ]
        if len(happy_batches) != 1 or len(happy_batches[0].request_ids) != 2:
            raise ValueError("service did not form one exact two-request batch")
        if callers["service-deadline"].outcome != "deadline_exceeded":
            raise ValueError("service cancellation evidence is incomplete")
        if callers["service-deadline-sibling"].outcome != "completed":
            raise ValueError("service cancellation affected its sibling")
        if callers["service-invalid-capability"].outcome != "capability_mismatch":
            raise ValueError("service failure isolation evidence is incomplete")
        candidate_requests = [item.request_id for item in self.candidates]
        if set(candidate_requests) != _HAPPY_REQUEST_IDS | {"service-deadline-sibling"}:
            raise ValueError("service raw candidate evidence is incomplete")
        if len(candidate_requests) != len(set(candidate_requests)) or len(
            {item.candidate_image_id for item in self.candidates}
        ) != len(self.candidates):
            raise ValueError("service candidate ownership is not isolated")
        return self


class ServiceUnderQualification(Protocol):
    capabilities: EditorCapabilities

    def edit(
        self, request: EditRequest, *, timeout_seconds: float | None = None
    ) -> EditorResult: ...

    def snapshot(self) -> ConcurrencySnapshot: ...

    def lifecycle_snapshot(self) -> dict[str, Any]: ...

    @property
    def model_resident(self) -> bool: ...

    @property
    def closed(self) -> bool: ...

    def close(self, *, timeout_seconds: float = 5.0) -> None: ...


ServiceFactory = Callable[
    [object, EditorCapabilities, EditorBatchObserver],
    ServiceUnderQualification,
]
BoardSampler = Callable[[SdxlBackendConfig], tuple[GpuBoardSample, ...]]


def _default_service_factory(
    resolved: object,
    capabilities: EditorCapabilities,
    observer: EditorBatchObserver,
    *,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorManagedService:
    return editor_service_for_concurrency_qualification_from_settings(
        resolved,
        base_capabilities=capabilities,
        batch_observer=observer,
        resource_inventory_probe=resource_inventory_probe,
    )


def run_sdxl_editor_service_concurrency_smoke(
    resolved: object,
    base_report_path: str | Path,
    output_directory: str | Path,
    *,
    service_factory: ServiceFactory | None = None,
    runtime_identity_provider: Callable[[SdxlBackendConfig], SdxlRuntimeIdentity] | None = None,
    board_sampler: BoardSampler = _gpu_board_samples,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> EditorLiveSmokeResult:
    """Submit independent requests through the real managed service and retain evidence."""

    from .cli import EditorLiveSmokeResult

    paths = getattr(resolved, "project_paths", None)
    local = getattr(getattr(getattr(resolved, "settings", None), "editor", None), "local", None)
    if paths is None or local is None or local.deployment_mode != "managed_local":
        raise EditorServiceConcurrencyError("service qualification requires managed local settings")
    if local.device != "cuda" or local.max_batch_size < 2 or local.max_concurrent_requests < 2:
        raise EditorServiceConcurrencyError(
            "service qualification requires CUDA batch capacity two"
        )
    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((local.allow_tf32,), "editor_qualification")
    editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
    )
    try:
        base_path = resolve_project_path(
            paths.root, base_report_path, approved_directories={"runs"}, require_exists=True
        )
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise EditorServiceConcurrencyError(
            "service qualification paths must be under runs"
        ) from error
    if base_path.is_symlink() or not base_path.is_file():
        raise EditorServiceConcurrencyError("base qualification evidence is not a regular file")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise EditorServiceConcurrencyError("service qualification output must be empty")

    base_capabilities = load_sdxl_editor_capabilities(
        resolved,
        base_path,
        runtime_identity_provider=runtime_identity_provider,
    )
    if (
        base_capabilities.concurrency_mode is not ConcurrencyMode.CAPACITY_ONE
        or base_capabilities.concurrency_evidence is not None
        or base_capabilities.mask_execution_evidence is None
    ):
        raise EditorServiceConcurrencyError("base report made a circular concurrency claim")
    base_raw = _read_bounded(base_path)
    base_report = _validate_json(base_raw, SdxlQualificationReport)
    if base_report.qualification != qualification_from_runtime(resolved):
        raise EditorServiceConcurrencyError("base qualification criteria differ from the profile")
    base_sha256 = _sha256(base_raw)
    configured_snapshot = getattr(local, "model_snapshot_path", None)
    if not isinstance(configured_snapshot, (str, Path)):
        raise EditorServiceConcurrencyError("SDXL snapshot path is invalid")
    snapshot_path = verify_sdxl_inpaint_snapshot(
        paths,
        snapshot_path=configured_snapshot,
        weights_variant=local.weights_variant,
        manifest_path=local.artifact_manifest_path,
        manifest_sha256=local.artifact_manifest_sha256,
    )
    backend = _backend_config(paths.root, snapshot_path, local)
    source_path = resolve_project_path(
        paths.root,
        base_path.parent / base_report.execution_source_file,
        approved_directories={"runs"},
        require_exists=True,
    )
    if local.max_image_bytes is None:
        raise EditorServiceConcurrencyError("service input limit is unavailable")
    try:
        source_bytes = _read_stable_bounded(source_path, local.max_image_bytes)
    except (OSError, ValueError) as error:
        raise EditorServiceConcurrencyError("service source evidence changed") from error
    mask_paths = {
        name: resolve_project_path(
            paths.root,
            base_path.parent / f"mask-{name}.png",
            approved_directories={"runs"},
            require_exists=True,
        )
        for name in ("batch_a", "batch_b")
    }
    try:
        mask_bytes = {
            name: _read_stable_bounded(path, local.max_image_bytes)
            for name, path in mask_paths.items()
        }
    except (OSError, ValueError) as error:
        raise EditorServiceConcurrencyError("service mask evidence changed") from error
    source_size = ImageSize(width=base_report.source_width, height=base_report.source_height)
    requests = {
        "service-concurrency-a": _request(
            "service-concurrency-a",
            source_bytes,
            mask_bytes["batch_a"],
            source_size,
            base_capabilities,
        ),
        "service-concurrency-b": _request(
            "service-concurrency-b",
            source_bytes,
            mask_bytes["batch_b"],
            source_size,
            base_capabilities,
        ),
        "service-deadline": _request(
            "service-deadline",
            source_bytes,
            mask_bytes["batch_a"],
            source_size,
            base_capabilities,
        ),
        "service-deadline-sibling": _request(
            "service-deadline-sibling",
            source_bytes,
            mask_bytes["batch_b"],
            source_size,
            base_capabilities,
        ),
        "service-invalid-capability": _request(
            "service-invalid-capability",
            source_bytes,
            mask_bytes["batch_a"],
            source_size,
            _alternate_capabilities(base_capabilities),
        ),
    }
    observations: list[EditorBatchObservation] = []
    observation_lock = threading.Lock()

    def observe(batch: EditorBatchObservation) -> None:
        with observation_lock:
            observations.append(batch)

    misses = MissedSamples(qualification_from_runtime(resolved).max_consecutive_missed_samples)
    baseline = _required_board_samples(backend, misses, board_sampler)
    board_samples: list[tuple[GpuBoardSample, ...]] = [baseline]
    sample_stop = threading.Event()

    def sample_resources() -> None:
        while not sample_stop.wait(0.1):
            board_samples.append(board_sampler(backend))

    sampler = threading.Thread(target=sample_resources, name="editor-service-vram-sampler")
    sampler.start()
    service: ServiceUnderQualification | None = None
    callers: list[ServiceCallerEvidence] = []
    results: dict[str, EditorResult] = {}
    failure: BaseException | None = None
    lifecycle: dict[str, Any] | None = None
    scheduler_after: ConcurrencySnapshot | None = None
    after: tuple[GpuBoardSample, ...] = baseline
    try:
        service = (
            _default_service_factory(
                resolved,
                base_capabilities,
                observe,
                resource_inventory_probe=resource_inventory_probe,
            )
            if service_factory is None
            else service_factory(resolved, base_capabilities, observe)
        )
        initial = service.snapshot()
        if any(
            (
                initial.admitted,
                initial.completed,
                initial.rejected,
                initial.active_batches,
                initial.queue_depth,
                initial.worker_count,
                initial.max_active_batches,
                initial.max_batch_size,
            )
        ):
            raise EditorServiceConcurrencyError("service qualification requires a fresh service")
        happy_callers, happy_results = _run_callers(
            service,
            ((requests["service-concurrency-a"], None), (requests["service-concurrency-b"], None)),
        )
        callers.extend(happy_callers)
        results.update(happy_results)
        short_timeout = milliseconds_to_seconds(local.batch_window_milliseconds) / 4
        isolated_callers, isolated_results = _run_callers(
            service,
            (
                (requests["service-deadline"], short_timeout),
                (requests["service-deadline-sibling"], None),
                (requests["service-invalid-capability"], None),
            ),
        )
        callers.extend(isolated_callers)
        results.update(isolated_results)
        scheduler_after = service.snapshot()
    except BaseException as error:
        failure = error
    finally:
        if service is not None:
            try:
                service.close(timeout_seconds=float(local.request_deadline_seconds))
                lifecycle = service.lifecycle_snapshot()
                scheduler_after = scheduler_after or service.snapshot()
            except BaseException as error:
                failure = failure or error
        sample_stop.set()
        sampler.join(timeout=2)
        after = board_sampler(backend)
        deadline = time.monotonic() + local.worker_shutdown_seconds + local.worker_kill_seconds
        while (
            not _resources_returned(
                baseline,
                after,
                qualification=qualification_from_runtime(resolved),
            )
            and time.monotonic() < deadline
        ):
            time.sleep(0.2)
            after = board_sampler(backend)
        board_samples.append(after)
    if sampler.is_alive():
        failure = failure or RuntimeError("resource sampler did not stop")
    if failure is not None:
        _write_failure(output, failure, service, lifecycle)
        if isinstance(failure, Exception):
            raise EditorServiceConcurrencyError("SDXL service qualification failed") from failure
        raise failure
    assert service is not None and lifecycle is not None and scheduler_after is not None
    try:
        evidence = tuple(_retain_candidate(output, result) for _, result in sorted(results.items()))
        report = _build_report(
            base_report=base_report,
            base_report_sha256=base_sha256,
            base_capabilities=base_capabilities,
            service_config_sha256=_service_config_sha256(resolved),
            callers=tuple(callers),
            observations=tuple(observations),
            candidates=evidence,
            scheduler=scheduler_after,
            lifecycle=lifecycle,
            service=service,
            baseline=baseline,
            samples=board_samples,
            after=after,
            missed_board_samples=_missed_board_samples(backend, misses, board_samples),
            qualification=qualification_from_runtime(resolved),
        )
        report_path = output / _REPORT_NAME
        _write_new_json(report_path, report.model_dump(mode="json"))
        load_sdxl_editor_capabilities(
            resolved,
            base_path,
            report_path,
            runtime_identity_provider=runtime_identity_provider,
        )
    except Exception as error:
        with suppress(Exception):
            _write_failure(output, error, service, lifecycle)
        raise EditorServiceConcurrencyError("SDXL service qualification evidence failed") from error
    return EditorLiveSmokeResult(
        passed=True,
        case_count=2,
        concurrent_overlap_observed=True,
        service_stopped=True,
    )


def load_sdxl_service_concurrency_evidence(
    resolved: object,
    report_path: str | Path,
    *,
    base_report_path: Path,
    base_report: SdxlQualificationReport,
    base_report_sha256: str,
    backend: SdxlBackendConfig,
    current_runtime: SdxlRuntimeIdentity,
    report_bytes: bytes | None = None,
) -> ConcurrencyEvidence:
    """Validate the second evidence class before a production concurrency claim."""

    paths = resolved.project_paths  # type: ignore[attr-defined]
    try:
        path = resolve_project_path(
            paths.root, report_path, approved_directories={"runs"}, require_exists=True
        )
    except ProjectPathError as error:
        raise EditorServiceConcurrencyError("service evidence must be under runs") from error
    if path.is_symlink() or not path.is_file() or path == base_report_path:
        raise EditorServiceConcurrencyError("service evidence is not an independent regular file")
    raw = _read_bounded(path) if report_bytes is None else report_bytes
    if len(raw) > _MAX_REPORT_BYTES:
        raise EditorServiceConcurrencyError("service evidence exceeds its bound")
    report = cast(
        SdxlServiceConcurrencyReport,
        _validate_json(raw, cast(Any, SdxlServiceConcurrencyReport)),
    )
    if (
        report.resources.qualification != qualification_from_runtime(resolved)
        or report.resources.qualification != base_report.qualification
        or report.base_report_sha256 != base_report_sha256
        or report.base_implementation_sha256 != base_report.implementation_sha256
        or report.service_implementation_sha256 != _service_implementation_sha256()
        or report.base_config_sha256 != _config_sha256(backend)
        or report.service_config_sha256 != _service_config_sha256(resolved)
        or report.runtime != base_report.runtime
        or report.runtime != current_runtime
        or report.base_capability_id != f"sdxl-qualified-{base_report_sha256[:24]}"
    ):
        raise EditorServiceConcurrencyError("service concurrency evidence is stale")
    for candidate in report.candidates:
        candidate_path = resolve_project_path(
            paths.root,
            path.parent / candidate.output_file,
            approved_directories={"runs"},
            require_exists=True,
        )
        local = resolved.settings.editor.local  # type: ignore[attr-defined]
        if local is None or local.max_output_bytes is None:
            raise EditorServiceConcurrencyError("service output limit is unavailable")
        try:
            data = _read_stable_bounded(candidate_path, local.max_output_bytes)
        except (OSError, ValueError) as error:
            raise EditorServiceConcurrencyError("service candidate evidence changed") from error
        if len(data) != candidate.candidate_byte_count or _sha256(data) != (
            candidate.candidate_sha256
        ):
            raise EditorServiceConcurrencyError("service candidate evidence changed")
        try:
            validate_encoded_image_header(
                data,
                expected_sha256=candidate.candidate_sha256,
                expected_width=candidate.width,
                expected_height=candidate.height,
                expected_media_type=candidate.media_type,
                max_image_pixels=candidate.width * candidate.height,
            )
        except ValueError as error:
            raise EditorServiceConcurrencyError("service candidate evidence changed") from error
    report_sha256 = _sha256(raw)
    from .editor_contracts import CapabilityEvidenceBinding

    return ConcurrencyEvidence(
        binding=CapabilityEvidenceBinding(
            evidence_id=f"sdxl-service-live-{report_sha256[:24]}",
            report_sha256=report_sha256,
            backend_id=SDXL_BACKEND_ID,
            model_revision=base_report.model_revision,
            runtime_revision=base_report.runtime_revision,
        ),
        mode=ConcurrencyMode.MICRO_BATCH,
        observed_concurrent_requests=2,
    )


def _alternate_capabilities(base: EditorCapabilities) -> EditorCapabilities:
    payload = base.model_dump(mode="python")
    payload["capability_id"] = f"sdxl-rejected-{base.capability_id[-24:]}"
    return EditorCapabilities.model_validate(payload)


def _request(
    request_id: str,
    source_data: bytes,
    mask_data: bytes,
    size: ImageSize,
    capabilities: EditorCapabilities,
) -> EditRequest:
    suffix = request_id.removeprefix("service-")
    source = _payload(f"source-{suffix}", ImageRole.SOURCE, source_data, size)
    mask = _payload(f"mask-{suffix}", ImageRole.NATIVE_MASK, mask_data, size)
    requirement_id = f"requirement-{suffix}"
    preservation_id = f"preserve-{suffix}"
    region_id = f"region-{suffix}"
    edit_id = f"edit-{suffix}"
    return EditRequest(
        request_id=request_id,
        plan_id=f"plan-{suffix}",
        plan_sha256=hashlib.sha256(f"plan:{request_id}".encode()).hexdigest(),
        source=source,
        requirements=(
            RequirementBinding(
                requirement_id=requirement_id,
                text="Improve local texture and color inside the approved mask.",
                disposition=RequirementDisposition.REPAIR,
                mandatory=True,
            ),
        ),
        preservation=(
            PreservationBinding(
                preservation_id=preservation_id,
                text="Preserve every unmasked source region semantically.",
                mandatory=True,
            ),
        ),
        regions=(
            RegionBinding(
                region_id=region_id,
                support_kind=RegionSupportKind.VISIBLE,
                requirement_ids=(requirement_id,),
                edit_ids=(edit_id,),
                source_sha256=source.descriptor.sha256,
                description="Approved partial-mask qualification region.",
            ),
        ),
        edits=(
            EditBinding(
                edit_id=edit_id,
                requirement_ids=(requirement_id,),
                region_ids=(region_id,),
                preservation_ids=(preservation_id,),
                change_instruction="Improve texture and color inside this mask only.",
            ),
        ),
        selected_mask_transport=MaskTransport.NATIVE_MASK,
        native_mask=NativeMaskBinding(
            image=mask,
            region_ids=(region_id,),
            edit_ids=(edit_id,),
        ),
        preservation_mode=PreservationMode.SEMANTIC,
        canvas=CanvasRequest(mode=CanvasMode.SOURCE_SIZE),
        capabilities=capabilities,
    )


def _payload(image_id: str, role: ImageRole, data: bytes, size: ImageSize) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=_sha256(data),
            media_type=ImageMediaType.PNG,
            size=size,
            byte_count=len(data),
        ),
        data=data,
    )


def _run_callers(
    service: ServiceUnderQualification,
    work: Sequence[tuple[EditRequest, float | None]],
) -> tuple[tuple[ServiceCallerEvidence, ...], dict[str, EditorResult]]:
    barrier = threading.Barrier(len(work))
    evidence: list[ServiceCallerEvidence] = []
    results: dict[str, EditorResult] = {}
    lock = threading.Lock()

    def call(request: EditRequest, timeout_seconds: float | None) -> None:
        barrier.wait(timeout=5)
        started = time.monotonic()
        outcome: Literal["completed", "deadline_exceeded", "capability_mismatch"] = "completed"
        result: EditorResult | None = None
        try:
            result = service.edit(request, timeout_seconds=timeout_seconds)
            if (
                result.status is not EditorResultStatus.COMPLETED
                or result.request_id != request.request_id
                or result.capability_id != request.capabilities.capability_id
            ):
                raise EditorServiceConcurrencyError("service returned a non-completed candidate")
        except ServiceDeadlineError:
            outcome = "deadline_exceeded"
        except LocalEditorError as error:
            if error.code != "capability_mismatch":
                raise
            outcome = "capability_mismatch"
        ended = time.monotonic()
        record = ServiceCallerEvidence(
            request_id=request.request_id,
            submitted_monotonic=started,
            completed_monotonic=ended,
            outcome=outcome,
        )
        with lock:
            evidence.append(record)
            if result is not None:
                results[request.request_id] = result

    threads = [
        threading.Thread(target=call, args=item, name=f"caller-{item[0].request_id}")
        for item in work
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3_700)
    if any(thread.is_alive() for thread in threads) or len(evidence) != len(work):
        raise EditorServiceConcurrencyError("service caller threads did not drain")
    return tuple(evidence), results


def _retain_candidate(output: Path, result: EditorResult) -> ServiceCandidateEvidence:
    if result.candidate is None or result.provenance is None:
        raise EditorServiceConcurrencyError("service did not retain a raw candidate")
    candidate = result.candidate
    provenance = result.provenance
    if (
        provenance.request_id != result.request_id
        or provenance.raw_candidate_image_id != candidate.descriptor.image_id
        or provenance.raw_candidate_sha256 != candidate.descriptor.sha256
        or provenance.raw_candidate_byte_count != len(candidate.data)
        or provenance.client_postprocessing != "none"
        or candidate.descriptor.media_type is not ImageMediaType.PNG
    ):
        raise EditorServiceConcurrencyError("service candidate ownership changed")
    output_file = f"candidate-{result.request_id}.png"
    _write_new_bytes(output / output_file, candidate.data)
    return ServiceCandidateEvidence(
        request_id=result.request_id,
        candidate_image_id=candidate.descriptor.image_id,
        candidate_sha256=candidate.descriptor.sha256,
        candidate_byte_count=len(candidate.data),
        media_type="image/png",
        width=candidate.descriptor.size.width,
        height=candidate.descriptor.size.height,
        output_file=output_file,
        raw_candidate_retained=True,
    )


def _build_report(
    *,
    base_report: SdxlQualificationReport,
    base_report_sha256: str,
    base_capabilities: EditorCapabilities,
    service_config_sha256: str,
    callers: tuple[ServiceCallerEvidence, ...],
    observations: tuple[EditorBatchObservation, ...],
    candidates: tuple[ServiceCandidateEvidence, ...],
    scheduler: ConcurrencySnapshot,
    lifecycle: Mapping[str, Any],
    service: ServiceUnderQualification,
    baseline: tuple[GpuBoardSample, ...],
    samples: Sequence[tuple[GpuBoardSample, ...]],
    after: tuple[GpuBoardSample, ...],
    missed_board_samples: int,
    qualification: QualificationCriteria,
) -> SdxlServiceConcurrencyReport:
    workers = tuple(
        ServiceWorkerCleanupEvidence(
            slot=item["slot"],
            generation=item["generation"],
            generations_reaped=item["generations_reaped"],
            compute_child_alive=item["compute_child_alive"],
            compute_child_reaped=item["compute_child_reaped"],
            cleanup_verified=item["cleanup_verified"],
            healthy=item["healthy"],
            io_worker_alive=item["io_worker_alive"],
            last_startup_seconds=item.get("last_startup_seconds"),
            last_inference_seconds=item.get("last_inference_seconds"),
        )
        for item in lifecycle["workers"]
    )
    for check, passed in (
        (QualificationCheck.HEALTHY, lifecycle.get("healthy") is True),
        (QualificationCheck.CLEANUP_VERIFIED, lifecycle.get("cleanup_verified") is True),
        (QualificationCheck.SERVICE_CLOSED, service.closed),
        (QualificationCheck.MODEL_RESIDENT, not service.model_resident),
        (
            QualificationCheck.RESOURCE_RETURNED,
            _resources_returned(
                baseline,
                after,
                qualification=qualification,
            ),
        ),
        (QualificationCheck.MAX_BATCH_SIZE, scheduler.max_batch_size == 2),
        (QualificationCheck.ADMITTED, scheduler.admitted == 4),
        (QualificationCheck.COMPLETED, scheduler.completed == 3),
        (QualificationCheck.REJECTED, scheduler.rejected == 1),
        (QualificationCheck.MAX_ACTIVE_BATCHES, scheduler.max_active_batches == 1),
        (QualificationCheck.WORKER_COUNT, service.snapshot().worker_count == 0),
    ):
        if not passed:
            raise EditorServiceConcurrencyError("qualification check failed", failed_check=check)
    device_ids = sorted({item.index for sample in samples for item in sample})
    peak = tuple(
        max(
            (item.memory_used_mib for sample in samples for item in sample if item.index == index),
            default=0,
        )
        for index in device_ids
    )
    batches = tuple(
        ServiceBatchEvidence(
            slot=item.slot,
            request_ids=item.request_ids,
            started_monotonic=item.started_monotonic,
            ended_monotonic=item.ended_monotonic,
            admitted_monotonic=item.admitted_monotonic or None,
            outcome="completed",
        )
        for item in observations
        if item.outcome == "completed"
    )
    return SdxlServiceConcurrencyReport(
        schema_version="0.1",
        evidence_type="gpu_live",
        test="sdxl_editor_service_concurrency",
        passed=True,
        backend_id="sdxl_inpaint",
        provider_id="diffusers",
        model_id="sdxl-inpaint-0.1",
        model_revision=base_report.model_revision,
        runtime_revision=base_report.runtime_revision,
        base_report_sha256=base_report_sha256,
        base_implementation_sha256=base_report.implementation_sha256,
        service_implementation_sha256=_service_implementation_sha256(),
        base_config_sha256=base_report.config_sha256,
        service_config_sha256=service_config_sha256,
        runtime=base_report.runtime,
        base_capability_id=base_capabilities.capability_id,
        callers=callers,
        batches=batches,
        candidates=candidates,
        simultaneous_admission_observed=True,
        compatible_two_request_batch_observed=True,
        pre_admission_failure_isolated=True,
        queued_deadline_isolated=True,
        scheduler_admitted=4,
        scheduler_completed=3,
        scheduler_rejected=1,
        scheduler_max_active_batches=1,
        scheduler_max_batch_size=2,
        resources=ServiceResourceEvidence(
            baseline_board_gpu=baseline,
            peak_board_used_mib=peak,
            after_board_gpu=after,
            workers=workers,
            scheduler_worker_count_after=0,
            model_resident_after=False,
            service_closed=True,
            resource_returned=True,
            missed_board_samples=missed_board_samples,
            qualification=qualification,
        ),
        cloud_called=False,
        credential_loaded=False,
    )


# Artifact-bound: every module whose bytes the service concurrency evidence binds.
SERVICE_IMPLEMENTATION_FILES = (
    "qualification_settings.py",
    "flux2_image_backend.py",
    "flux2_operations.py",
    "image_generation.py",
    "image_generation_client.py",
    "reference_generation.py",
    "reference_dispatch.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    "concurrency.py",
    "editor_concurrency_smoke.py",
    "editor_contracts.py",
    "editor_process.py",
    "linux_process_ownership.py",
    "editor_service.py",
    "images_edit_endpoint.py",
    "editor_worker.py",
    "editor_failure.py",
    "editor_worker_protocol.py",
    "local_editor.py",
    "json_depth.py",
    "resources.py",
)


def _service_implementation_sha256() -> str:
    material = bytearray()
    for name in SERVICE_IMPLEMENTATION_FILES:
        material.extend(name.encode())
        material.extend(b"\0")
        material.extend(Path(__file__).with_name(name).read_bytes())
        material.extend(b"\0")
    return _sha256(bytes(material))


def _service_config_sha256(resolved: object) -> str:
    local = resolved.settings.editor.local  # type: ignore[attr-defined]
    if local is None:
        raise EditorServiceConcurrencyError("local editor is not configured")
    payload = {
        "service": asdict(editor_service_config_from_settings(resolved)),
        "gpu_ids": local.gpu_ids,
        "gpu_count": local.gpu_count,
        "max_gpu_workers": local.max_gpu_workers,
        "worker_shutdown_seconds": local.worker_shutdown_seconds,
        "worker_kill_seconds": local.worker_kill_seconds,
        "worker_max_frame_bytes": local.worker_max_frame_bytes,
        "worker_cpu_threads": local.worker_cpu_threads,
        "resource_residency": local.resource_residency,
        "idle_grace_seconds": local.idle_grace_seconds,
        "allow_warm_pool": local.allow_warm_pool,
        "warm_pool": (None if local.warm_pool is None else local.warm_pool.model_dump(mode="json")),
    }
    test_identity = (
        loopback_test_security_identity(resolved)
        if isinstance(resolved, ResolvedRuntimeSettings)
        else None
    )
    if test_identity is not None:
        payload["loopback_test_security"] = test_identity
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    return _sha256(encoded)


def _write_failure(
    output: Path,
    failure: BaseException,
    service: ServiceUnderQualification | None,
    lifecycle: Mapping[str, Any] | None,
) -> None:
    _write_new_json(
        output / _FAILURE_REPORT_NAME,
        {
            "schema_version": "0.1",
            "evidence_type": "gpu_live",
            "test": "sdxl_editor_service_concurrency",
            "passed": False,
            "failed_check": qualification_failed_check(failure),
            "error_type": type(failure).__name__,
            "failure_cause": failure_cause(failure),
            "service_closed": service.closed if service is not None else False,
            "cleanup_verified": bool(lifecycle and lifecycle.get("cleanup_verified") is True),
            "cloud_called": False,
            "credential_loaded": False,
        },
    )
