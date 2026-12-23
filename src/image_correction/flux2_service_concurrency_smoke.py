"""Second-stage FLUX service-concurrency qualification.

This evidence proves independent admission and one compatible two-request
microbatch through a fresh qualification-only service. The FLUX route capability
is minted later from the base and this report together (``private_flux_evaluation``).
"""

from __future__ import annotations

import json
import math
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal, Protocol, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.wait_limits import bounded_wait

from .concurrency import (
    ConcurrencySnapshot,
    QualificationCheck,
    QualificationCheckError,
    failure_cause,
    qualification_failed_check,
)
from .config import ResolvedRuntimeSettings, loopback_test_security_identity
from .contracts import ImageSize
from .editor_concurrency_smoke import (
    ServiceBatchEvidence,
    ServiceCallerEvidence,
    ServiceCandidateEvidence,
    ServiceWorkerCleanupEvidence,
    _request,
)
from .editor_contracts import (
    CancellationSupport,
    CanvasMode,
    CapabilityEvidenceBinding,
    ConcurrencyMode,
    EditorCapabilities,
    EditorResult,
    EditRequest,
    IdempotencySupport,
    MaskExecutionEvidence,
    MaskTransport,
    ReferenceSupport,
)
from .editor_package_identity import EditorPackageIdentity, require_served_labels
from .editor_service import (
    EditorBatchObservation,
    EditorBatchObserver,
    editor_resource_envelope_from_settings,
    editor_service_config_from_settings,
    editor_service_for_concurrency_qualification_from_settings,
)
from .flux2_editor import FLUX2_BACKEND_ID
from .flux2_smoke import (
    Flux2QualificationError,
    Flux2QualificationReport,
    _read_bounded,
    _sha256,
    _write_new_bytes,
    _write_new_json,
    validate_flux2_qualification_report,
)
from .image_headers import validate_encoded_image_header
from .paths import ProjectPathError, resolve_project_path
from .resource_envelope import ResourceInventoryProbe

_REPORT = "flux2-service-concurrency.json"
_FAILURE = "flux2-service-concurrency-failure.json"
_MAX_REPORT_BYTES = 4 * 1024 * 1024
_HAPPY_IDS = frozenset({"flux-service-concurrency-a", "flux-service-concurrency-b"})


class Flux2ServiceConcurrencyError(QualificationCheckError):
    """Redacted FLUX service-qualification failure."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Flux2ServiceResourceEvidence(_Model):
    scheduler_worker_count_after: Literal[0]
    model_resident_after: Literal[False]
    service_closed: Literal[True]
    cleanup_verified: Literal[True]
    resource_returned: Literal[True]
    workers: tuple[ServiceWorkerCleanupEvidence, ...] = Field(min_length=1, max_length=32)


class Flux2ServiceReport(_Model):
    schema_version: Literal["0.1"]
    evidence_type: Literal["gpu_live", "cpu_contract"]
    test: Literal["flux2_service_concurrency"]
    passed: Literal[True]
    production_capability_minted: Literal[False]
    backend_id: Literal["flux2_klein_native_mask"]
    # R2 P4a (D3): the labels are exactly the recorded package identity's labels.
    provider_id: str = Field(min_length=1, max_length=128)
    model_id: str = Field(min_length=1, max_length=128)
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime_revision: str = Field(min_length=1, max_length=128)
    package_identity: EditorPackageIdentity
    base_report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    base_implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    base_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    service_implementation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    service_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    callers: tuple[ServiceCallerEvidence, ...] = Field(min_length=2, max_length=2)
    batches: tuple[ServiceBatchEvidence, ...] = Field(min_length=1, max_length=1)
    candidates: tuple[ServiceCandidateEvidence, ...] = Field(min_length=2, max_length=2)
    independent_admission_observed: Literal[True]
    compatible_two_request_batch_observed: Literal[True]
    scheduler_admitted: Literal[2]
    scheduler_completed: Literal[2]
    scheduler_rejected: Literal[0]
    scheduler_max_active_batches: Literal[1]
    scheduler_max_batch_size: Literal[2]
    resources: Flux2ServiceResourceEvidence
    cloud_called: Literal[False]
    credential_loaded: Literal[False]

    @model_validator(mode="after")
    def validate_service_claim(self) -> Self:
        require_served_labels(
            self.package_identity,
            backend_id=self.backend_id,
            provider_id=self.provider_id,
            model_id=self.model_id,
            model_revision=self.model_revision,
            runtime_revision=self.runtime_revision,
        )
        callers = {item.request_id: item for item in self.callers}
        if set(callers) != _HAPPY_IDS or any(
            item.outcome != "completed" for item in callers.values()
        ):
            raise ValueError("FLUX callers are incomplete")
        overlap = min(item.completed_monotonic for item in callers.values()) - max(
            item.submitted_monotonic for item in callers.values()
        )
        if overlap <= 0:
            raise ValueError("FLUX callers did not overlap")
        if len(self.batches) != 1 or set(self.batches[0].request_ids) != _HAPPY_IDS:
            raise ValueError("FLUX service did not coalesce both requests")
        if {item.request_id for item in self.candidates} != _HAPPY_IDS:
            raise ValueError("FLUX raw candidates are incomplete")
        if len({item.candidate_image_id for item in self.candidates}) != 2:
            raise ValueError("FLUX candidates are not isolated")
        return self


class ServiceUnderQualification(Protocol):
    capabilities: EditorCapabilities

    def edit(
        self, request: EditRequest, *, timeout_seconds: float | None = None
    ) -> EditorResult: ...

    def snapshot(self) -> ConcurrencySnapshot: ...

    def lifecycle_snapshot(self) -> Mapping[str, Any]: ...

    @property
    def model_resident(self) -> bool: ...

    @property
    def closed(self) -> bool: ...

    def close(self, *, timeout_seconds: float | None = None) -> None: ...


ServiceFactory = Callable[
    [object, EditorCapabilities, EditorBatchObserver], ServiceUnderQualification
]


def _default_service_factory(
    resolved: object,
    capabilities: EditorCapabilities,
    observer: EditorBatchObserver,
    *,
    package_identity: EditorPackageIdentity,
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> ServiceUnderQualification:
    return editor_service_for_concurrency_qualification_from_settings(
        resolved,
        base_capabilities=capabilities,
        batch_observer=observer,
        package_identity=package_identity,
        resource_inventory_probe=resource_inventory_probe,
    )


def run_flux2_service_concurrency_qualification(
    resolved: object,
    base_report_path: str | Path,
    output_directory: str | Path,
    *,
    service_factory: ServiceFactory | None = None,
    evidence_type: Literal["gpu_live", "cpu_contract"] = "gpu_live",
    resource_inventory_probe: ResourceInventoryProbe | None = None,
) -> Flux2ServiceReport:
    """Exercise two independent requests through a fresh qualification-only service."""

    paths = getattr(resolved, "project_paths", None)
    local = getattr(getattr(getattr(resolved, "settings", None), "editor", None), "local", None)
    if paths is None or local is None or local.deployment_mode != "managed_local":
        raise Flux2ServiceConcurrencyError("FLUX service needs managed local settings")
    if (
        local.backend != "flux2_klein_native_mask"
        or local.max_concurrent_requests < 2
        or local.max_batch_size < 2
        or local.max_gpu_workers != 1
    ):
        raise Flux2ServiceConcurrencyError("FLUX service settings cannot form one microbatch")
    from .resources import initialize_owned_torch_precision

    initialize_owned_torch_precision((local.allow_tf32,), "flux2_qualification")
    editor_resource_envelope_from_settings(
        resolved,
        resource_inventory_probe=resource_inventory_probe,
    )
    caller_join_timeout, service_close_timeout = _qualification_timeouts(local)
    try:
        base_path = resolve_project_path(
            paths.root, base_report_path, approved_directories={"runs"}, require_exists=True
        )
        output = resolve_project_path(paths.root, output_directory, approved_directories={"runs"})
    except ProjectPathError as error:
        raise Flux2ServiceConcurrencyError("FLUX service paths must be under runs") from error
    if base_path.is_symlink() or not base_path.is_file():
        raise Flux2ServiceConcurrencyError("FLUX base evidence is not a regular file")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise Flux2ServiceConcurrencyError("FLUX service output must be empty")
    try:
        base = validate_flux2_qualification_report(resolved, base_path)
    except Flux2QualificationError as error:
        raise Flux2ServiceConcurrencyError("FLUX base evidence is invalid") from error
    base_raw = _read_bounded(base_path)
    base_sha256 = _sha256(base_raw)
    capabilities = _qualification_capabilities(
        base, base_sha256, reference_manifest_required=local.reference_manifest_required
    )
    source = resolve_project_path(
        paths.root,
        base_path.parent / base.source_file,
        approved_directories={"runs"},
        require_exists=True,
    )
    source_bytes = source.read_bytes()
    size = ImageSize(width=base.source_width, height=base.source_height)
    requests = {
        request_id: _request(
            request_id,
            source_bytes,
            resolve_project_path(
                paths.root,
                base_path.parent
                / f"mask-{'batch_a' if request_id.endswith('a') else 'batch_b'}.png",
                approved_directories={"runs"},
                require_exists=True,
            ).read_bytes(),
            size,
            capabilities,
        )
        for request_id in sorted(_HAPPY_IDS)
    }
    observations: list[EditorBatchObservation] = []
    lock = threading.Lock()

    def observe(observation: EditorBatchObservation) -> None:
        with lock:
            observations.append(observation)

    service: ServiceUnderQualification | None = None
    callers: tuple[ServiceCallerEvidence, ...] = ()
    results: dict[str, EditorResult] = {}
    failure: BaseException | None = None
    lifecycle: Mapping[str, Any] | None = None
    scheduler: ConcurrencySnapshot | None = None
    try:
        service = (
            _default_service_factory(
                resolved,
                capabilities,
                observe,
                # The validated base report's package (R2 P4a D3 gate).
                package_identity=base.package_identity,
                resource_inventory_probe=resource_inventory_probe,
            )
            if service_factory is None
            else service_factory(resolved, capabilities, observe)
        )
        _require_fresh_service(service.snapshot())
        callers, results = _run_callers(
            service,
            tuple(requests.values()),
            join_timeout_seconds=caller_join_timeout,
        )
        scheduler = service.snapshot()
    except BaseException as error:
        failure = error
    finally:
        if service is not None:
            try:
                service.close(timeout_seconds=service_close_timeout)
                lifecycle = service.lifecycle_snapshot()
                scheduler = scheduler or service.snapshot()
            except BaseException as error:
                failure = failure or error
    if failure is not None:
        _write_failure(output, failure, service, lifecycle)
        if isinstance(failure, Exception):
            raise Flux2ServiceConcurrencyError("FLUX service qualification failed") from failure
        raise failure
    assert service is not None and lifecycle is not None and scheduler is not None
    try:
        candidates = tuple(
            _retain_flux_candidate(output, results[item]) for item in sorted(results)
        )
        report = _build_report(
            base=base,
            base_sha256=base_sha256,
            callers=callers,
            observations=tuple(observations),
            candidates=candidates,
            scheduler=scheduler,
            lifecycle=lifecycle,
            service=service,
            resolved=resolved,
            evidence_type=evidence_type,
        )
        _write_new_json(output / _REPORT, report.model_dump(mode="json"))
        validate_flux2_service_concurrency_report(resolved, base_path, output / _REPORT)
        return report
    except Exception as error:
        with suppress(Exception):
            _write_failure(output, error, service, lifecycle)
        raise Flux2ServiceConcurrencyError("FLUX service evidence failed") from error


def validate_flux2_service_concurrency_report(
    resolved: object, base_report_path: str | Path, report_path: str | Path
) -> Flux2ServiceReport:
    """Validate the service report against its current base report and implementation."""

    paths = getattr(resolved, "project_paths", None)
    if paths is None:
        raise Flux2ServiceConcurrencyError("FLUX report lacks project paths")
    base = validate_flux2_qualification_report(resolved, base_report_path)
    try:
        base_path = resolve_project_path(
            paths.root, base_report_path, approved_directories={"runs"}, require_exists=True
        )
        path = resolve_project_path(
            paths.root, report_path, approved_directories={"runs"}, require_exists=True
        )
    except ProjectPathError as error:
        raise Flux2ServiceConcurrencyError("FLUX reports must be under runs") from error
    if path.is_symlink() or not path.is_file() or path == base_path:
        raise Flux2ServiceConcurrencyError("FLUX service report is not independent")
    report_parent = path.parent
    raw = _read_bounded(path)
    if len(raw) > _MAX_REPORT_BYTES:
        raise Flux2ServiceConcurrencyError("FLUX service report exceeds its bound")
    report = _read_report(raw)
    if (
        report.base_report_sha256 != _sha256(_read_bounded(base_path))
        or report.base_implementation_sha256 != base.implementation_sha256
        or report.base_config_sha256 != base.config_sha256
        or report.service_implementation_sha256 != _service_implementation_sha256()
        or report.service_config_sha256 != _service_config_sha256(resolved)
    ):
        raise Flux2ServiceConcurrencyError("FLUX service evidence is stale")
    if report.package_identity != base.package_identity:
        raise Flux2ServiceConcurrencyError("FLUX service evidence names another package")
    for candidate in report.candidates:
        path = resolve_project_path(
            paths.root,
            report_parent / candidate.output_file,
            approved_directories={"runs"},
            require_exists=True,
        )
        data = path.read_bytes()
        if (
            path.is_symlink()
            or len(data) != candidate.candidate_byte_count
            or _sha256(data) != candidate.candidate_sha256
        ):
            raise Flux2ServiceConcurrencyError("FLUX raw candidate changed")
        validate_encoded_image_header(
            data,
            expected_sha256=candidate.candidate_sha256,
            expected_width=candidate.width,
            expected_height=candidate.height,
            expected_media_type=candidate.media_type,
            max_image_pixels=candidate.width * candidate.height,
        )
    return report


def _qualification_capabilities(
    base: Flux2QualificationReport, base_sha256: str, *, reference_manifest_required: bool
) -> EditorCapabilities:
    binding = CapabilityEvidenceBinding(
        evidence_id=f"flux2-mask-{base_sha256[:24]}",
        report_sha256=base_sha256,
        backend_id=FLUX2_BACKEND_ID,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
    )
    return EditorCapabilities(
        capability_id=f"flux2-capacity-one-{base_sha256[:24]}",
        backend_id=FLUX2_BACKEND_ID,
        provider_id=base.provider_id,
        model_id=base.model_id,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        mask_transport=MaskTransport.NATIVE_MASK,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        canvas_modes=frozenset({CanvasMode.SOURCE_SIZE}),
        cancellation=CancellationSupport.BEST_EFFORT,
        idempotency=IdempotencySupport.NONE,
        concurrency_mode=ConcurrencyMode.CAPACITY_ONE,
        max_concurrent_requests=1,
        raw_candidate_output=True,
        reference_manifest_required=reference_manifest_required,
        mask_execution_evidence=MaskExecutionEvidence(
            binding=binding,
            convention=base.mask_convention,
            empty_full_partial_tested=True,
            source_canvas_tested=True,
        ),
    )


def _retain_flux_candidate(output: Path, result: EditorResult) -> ServiceCandidateEvidence:
    if result.candidate is None or result.provenance is None:
        raise Flux2ServiceConcurrencyError("FLUX service did not retain a raw candidate")
    candidate = result.candidate
    provenance = result.provenance
    if (
        provenance.request_id != result.request_id
        or provenance.raw_candidate_image_id != candidate.descriptor.image_id
        or provenance.raw_candidate_sha256 != candidate.descriptor.sha256
        or provenance.raw_candidate_byte_count != len(candidate.data)
        or provenance.client_postprocessing != "none"
    ):
        raise Flux2ServiceConcurrencyError("FLUX candidate ownership changed")
    suffix = result.request_id.removeprefix("flux-")
    output_file = f"candidate-service-{suffix}.png"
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


def _run_callers(
    service: ServiceUnderQualification,
    requests: Sequence[EditRequest],
    *,
    join_timeout_seconds: float,
) -> tuple[tuple[ServiceCallerEvidence, ...], dict[str, EditorResult]]:
    if (
        isinstance(join_timeout_seconds, bool)
        or not isinstance(join_timeout_seconds, (int, float))
        or not math.isfinite(join_timeout_seconds)
        or join_timeout_seconds <= 0
    ):
        raise ValueError("FLUX caller join timeout is invalid")
    barrier = threading.Barrier(len(requests))
    evidence: list[ServiceCallerEvidence] = []
    results: dict[str, EditorResult] = {}
    failures: list[BaseException] = []
    lock = threading.Lock()

    def call(request: EditRequest) -> None:
        try:
            barrier.wait(timeout=bounded_wait(join_timeout_seconds))
            started = time.monotonic()
            result = service.edit(request)
            ended = time.monotonic()
            if result.request_id != request.request_id or result.status.value != "completed":
                raise Flux2ServiceConcurrencyError("FLUX service result is invalid")
            with lock:
                evidence.append(
                    ServiceCallerEvidence(
                        request_id=request.request_id,
                        submitted_monotonic=started,
                        completed_monotonic=ended,
                        outcome="completed",
                    )
                )
                results[request.request_id] = result
        except BaseException as error:
            with lock:
                failures.append(error)

    threads = [
        threading.Thread(target=call, args=(request,), name=f"flux-{request.request_id}")
        for request in requests
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=bounded_wait(join_timeout_seconds))
    if failures:
        raise Flux2ServiceConcurrencyError("FLUX caller failed") from failures[0]
    if any(thread.is_alive() for thread in threads) or len(evidence) != len(requests):
        raise Flux2ServiceConcurrencyError("FLUX caller threads did not drain")
    return tuple(evidence), results


def _qualification_timeouts(local: object) -> tuple[float, float]:
    """Derive caller and close bounds from the selected service profile only."""

    # Callers may wait for a cold worker start plus inference.
    request = getattr(local, "end_to_end_deadline_seconds", None)
    shutdown = getattr(local, "worker_shutdown_seconds", None)
    kill = getattr(local, "worker_kill_seconds", None)
    window_milliseconds = getattr(local, "batch_window_milliseconds", None)
    positive_values = (request, shutdown, kill)
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
        for value in positive_values
    ) or (
        isinstance(window_milliseconds, bool)
        or not isinstance(window_milliseconds, (int, float))
        or not math.isfinite(window_milliseconds)
        or window_milliseconds < 0
    ):
        raise Flux2ServiceConcurrencyError("FLUX service timeout settings are invalid")
    request_seconds = cast(float, request)
    shutdown_seconds = cast(float, shutdown)
    kill_seconds = cast(float, kill)
    window_seconds = cast(float, window_milliseconds) / 1_000
    close_timeout = shutdown_seconds + kill_seconds
    join_timeout = request_seconds + close_timeout + window_seconds
    return join_timeout, close_timeout


def _require_fresh_service(snapshot: ConcurrencySnapshot) -> None:
    if any(
        (
            snapshot.admitted,
            snapshot.completed,
            snapshot.rejected,
            snapshot.active_batches,
            snapshot.queue_depth,
            snapshot.worker_count,
            snapshot.max_active_batches,
            snapshot.max_batch_size,
        )
    ):
        raise Flux2ServiceConcurrencyError("FLUX qualification needs a fresh service")


def _build_report(
    *,
    base: Flux2QualificationReport,
    base_sha256: str,
    callers: tuple[ServiceCallerEvidence, ...],
    observations: tuple[EditorBatchObservation, ...],
    candidates: tuple[ServiceCandidateEvidence, ...],
    scheduler: ConcurrencySnapshot,
    lifecycle: Mapping[str, Any],
    service: ServiceUnderQualification,
    resolved: object,
    evidence_type: Literal["gpu_live", "cpu_contract"],
) -> Flux2ServiceReport:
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
    for check, passed in (
        (QualificationCheck.HEALTHY, lifecycle.get("healthy") is True),
        (QualificationCheck.CLEANUP_VERIFIED, lifecycle.get("cleanup_verified") is True),
        (QualificationCheck.SERVICE_CLOSED, service.closed),
        (QualificationCheck.MODEL_RESIDENT, not service.model_resident),
        (QualificationCheck.WORKER_COUNT, service.snapshot().worker_count == 0),
        (QualificationCheck.ADMITTED, scheduler.admitted == 2),
        (QualificationCheck.COMPLETED, scheduler.completed == 2),
        (QualificationCheck.REJECTED, scheduler.rejected == 0),
        (QualificationCheck.MAX_ACTIVE_BATCHES, scheduler.max_active_batches == 1),
        (QualificationCheck.MAX_BATCH_SIZE, scheduler.max_batch_size == 2),
    ):
        if not passed:
            raise Flux2ServiceConcurrencyError("qualification check failed", failed_check=check)
    return Flux2ServiceReport(
        schema_version="0.1",
        evidence_type=evidence_type,
        test="flux2_service_concurrency",
        passed=True,
        production_capability_minted=False,
        backend_id=cast(Literal["flux2_klein_native_mask"], FLUX2_BACKEND_ID),
        provider_id=base.provider_id,
        model_id=base.model_id,
        model_revision=base.model_revision,
        runtime_revision=base.runtime_revision,
        package_identity=base.package_identity,
        base_report_sha256=base_sha256,
        base_implementation_sha256=base.implementation_sha256,
        base_config_sha256=base.config_sha256,
        service_implementation_sha256=_service_implementation_sha256(),
        service_config_sha256=_service_config_sha256(resolved),
        callers=callers,
        batches=batches,
        candidates=candidates,
        independent_admission_observed=True,
        compatible_two_request_batch_observed=True,
        scheduler_admitted=2,
        scheduler_completed=2,
        scheduler_rejected=0,
        scheduler_max_active_batches=1,
        scheduler_max_batch_size=2,
        resources=Flux2ServiceResourceEvidence(
            scheduler_worker_count_after=0,
            model_resident_after=False,
            service_closed=True,
            cleanup_verified=True,
            resource_returned=True,
            workers=tuple(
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
                for item in lifecycle.get("workers", ())
            ),
        ),
        cloud_called=False,
        credential_loaded=False,
    )


def _service_config_sha256(resolved: object) -> str:
    local = resolved.settings.editor.local  # type: ignore[attr-defined]
    payload = {
        "service": asdict(editor_service_config_from_settings(resolved)),
        "gpu_ids": local.gpu_ids,
        "gpu_count": local.gpu_count,
        "max_gpu_workers": local.max_gpu_workers,
        "max_cpu_workers": local.max_cpu_workers,
        "worker_shutdown_seconds": local.worker_shutdown_seconds,
        "worker_kill_seconds": local.worker_kill_seconds,
        "worker_max_frame_bytes": local.worker_max_frame_bytes,
        "worker_cpu_threads": local.worker_cpu_threads,
        # B3: the byte budgets (the pre-B3 GB floats are gone, so old digests are stale).
        "ram_budget_bytes": local.resources.ram_budget_bytes,
        "vram_budget_bytes": local.vram_budget_bytes,
        "vram_reserve_bytes": local.resources.gpu_reserve_bytes,
    }
    if isinstance(resolved, ResolvedRuntimeSettings):
        test_identity = loopback_test_security_identity(resolved)
        if test_identity is not None:
            payload["loopback_test_security"] = test_identity
    return _sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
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
    "flux2_service_concurrency_smoke.py",
    "prompt_contract.py",
    "prompt_budget.py",
    "qwen_prompt_contract.py",
    "qwen_prompt_tokens.py",
    "qwen_condition_size.py",
    "qwen_condition_diagnostic.py",
    "flux2_smoke.py",
    "editor_service.py",
    "images_edit_endpoint.py",
    "editor_process.py",
    "linux_process_ownership.py",
    "editor_worker.py",
    "concurrency.py",
    "editor_contracts.py",
    "flux2_editor.py",
    "editor_safetensors.py",
    "editor_package_identity.py",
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


def _write_failure(
    output: Path,
    failure: BaseException,
    service: ServiceUnderQualification | None,
    lifecycle: Mapping[str, Any] | None,
) -> None:
    _write_new_json(
        output / _FAILURE,
        {
            "schema_version": "0.1",
            "evidence_type": "gpu_live",
            "test": "flux2_service_concurrency",
            "passed": False,
            "failed_check": qualification_failed_check(failure),
            "error_type": type(failure).__name__,
            "failure_cause": failure_cause(failure),
            "service_closed": service.closed if service else False,
            "cleanup_verified": bool(lifecycle and lifecycle.get("cleanup_verified") is True),
            "production_capability_minted": False,
            "cloud_called": False,
            "credential_loaded": False,
        },
    )


def _read_report(data: bytes) -> Flux2ServiceReport:
    try:
        return Flux2ServiceReport.model_validate(
            loads_bounded(data, parse_constant=_reject_constant, max_depth=MAX_STORED_JSON_DEPTH)
        )
    except Exception as error:
        raise Flux2ServiceConcurrencyError("FLUX service report is invalid") from error


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value}")
